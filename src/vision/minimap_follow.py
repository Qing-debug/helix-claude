"""Following the minimap (VIS162-FIX): the check, on every grab, that the minimap is still where it was found, and the
lost flag with its console lines. Only cv2 and numpy, no camera, so tests drive it with arrays (`vision.py` is the loop).
`LostTracker.publish_screen` also hands over the whole-monitor picture (DES-B1a 2.1).

A lock is made from the whole-screen picture the search just matched on. For each of the four border corners it keeps the
gray value of every pixel the corner's mask selects (the border line itself, never the minimap's inside). The loop then
grabs `lock.box`, the minimap plus its four corner templates, and `still_there` asks whether those pixels are still what
they were. Comparing with the pixels seen at lock time, and not scoring the templates again, is deliberate: the corner
score of 0.95 passes about 66% of the positions on a screen with no minimap (VIS161-DBG), so a score cannot tell "still
there" from "something flat is there". The border is drawn by the game and does not change while the minimap stays.
"""

from typing import NamedTuple

import numpy as np

from src.screen.types import Box, ScreenFrame

PIXEL_TOLERANCE = 8  # gray levels a masked corner pixel may differ from the pixel seen at lock time (capture noise)
MAX_CHANGED_FRACTION = 0.04  # share of a corner's masked pixels that may differ by more: one pixel of 37 to 49

NOT_FOUND_LINE = "Minimap not found yet: searching for it."
FOUND_LINE = "Minimap found."
LOST_LINE = "Minimap lost: searching for it."
FOUND_AGAIN_LINE = "Minimap found again."
SEARCH_LINES = (NOT_FOUND_LINE, FOUND_LINE, LOST_LINE, FOUND_AGAIN_LINE)  # the four the app also shows (STATUS261-T3a, `SharedInfo.minimap_lines`); the capture lines below are not among them
CAPTURE_BROKE_LINE = "Screen capture stopped working ({error}). Starting it again."  # CAPRST241: a stretch's first break
CAPTURE_BACK_LINE = "Screen capture is working again (try {n})."  # the first picture after it
CAPTURE_GAVE_UP_LINE = ("Screen capture could not be started again after {tries} tries ({error}). Helix no longer "
                        "sees the screen: close Helix and start it again.")  # the tries ran out


class _Corner(NamedTuple):
    rows: np.ndarray  # row of each masked pixel in the box's gray picture
    cols: np.ndarray  # column of each
    base: np.ndarray  # its gray value at lock time, int16


class MinimapLock(NamedTuple):
    box: tuple[int, int, int, int]  # (x1, y1, x2, y2) on the screen: what the loop grabs
    crop: tuple[int, int, int, int]  # the minimap itself, inside the box: the region the loop grabbed before the check
    corners: tuple[_Corner, ...]


def make_lock(screen_gray, matched, templates, masks, corners, region) -> MinimapLock:
    """`matched[corner]` has the top-left `x`, `y` of the corner's template on `screen_gray` (the whole-screen gray
    picture the match ran on); `region` is the minimap's (x1, y1, x2, y2), from the corner centres."""
    boxes = {c: (matched[c].x, matched[c].y, templates[c].shape[1], templates[c].shape[0]) for c in corners}  # x, y, w, h
    left = min(x for x, _, _, _ in boxes.values())
    top = min(y for _, y, _, _ in boxes.values())
    right = max(x + w for x, _, w, _ in boxes.values())
    bottom = max(y + h for _, y, _, h in boxes.values())
    parts = []
    for c in corners:
        x, y, _, _ = boxes[c]
        ys, xs = np.nonzero(masks[c] > 0)
        parts.append(_Corner(ys + (y - top), xs + (x - left), screen_gray[ys + y, xs + x].astype(np.int16)))
    x1, y1, x2, y2 = region
    return MinimapLock((left, top, right, bottom), (x1 - left, y1 - top, x2 - left, y2 - top), tuple(parts))


def minimap_box(lock: MinimapLock) -> Box:
    """The minimap in screen px: `lock.crop` moved by the top left of `lock.box`, so the `region` of `make_lock`."""
    left, top, _, _ = lock.box
    x1, y1, x2, y2 = lock.crop
    return x1 + left, y1 + top, x2 + left, y2 + top


def still_there(lock: MinimapLock, box_gray) -> bool:
    """True when every corner's masked pixels are (almost) what they were at lock time. `box_gray` is the gray picture
    of `lock.box`. Costs four small fancy-index reads, a few microseconds."""
    left, top, right, bottom = lock.box
    if box_gray.shape != (bottom - top, right - left):
        return False
    for corner in lock.corners:
        now = box_gray[corner.rows, corner.cols].astype(np.int16)
        if np.count_nonzero(np.abs(now - corner.base) > PIXEL_TOLERANCE) > MAX_CHANGED_FRACTION * now.size:
            return False
    return True


class LostTracker:
    """The capture thread's one writer of both pictures, of the lost flag, of the capture's state and of their lines. `shared` is the
    `SharedInfo` (anything with `minimap_frame_lock`, `minimap_frame`, `minimap_frame_ns`, `minimap_frame_new` and
    `minimap_lost`; the capture's `capture_down`, `capture_gave_up` and `capture_restarts` are written here and read
    elsewhere with `getattr` defaults None, False and 0, so a holder need not declare them). A failed search says so once
    per stretch, not once per failed search; the first picture published after it says the minimap is back. One tracker
    lives across the capture's restarts (`capture_restart.run`), so "lost" and "found again" stay right after one."""

    def __init__(self, shared, say=print):
        self._shared = shared
        self._say = say
        self._searching = False  # a search failed and nothing has been published since
        self._published_before = False
        self._breaks = 0  # times the capture broke in a row with no picture in between; 0 while it works (CAPRST241)

    def capture_broke(self, error: str) -> int:
        """The capture loop broke with `error` ("<ErrorType>: <message>"). `capture_restart.run` calls this at every
        break and starts the try it returns: how many times in a row the capture broke with no picture in between (1 at
        the first break of a stretch). Only that first break writes `capture_down` (under the lock) and says so, so the
        field and the line keep the error the stretch began with."""
        self._breaks += 1
        if self._breaks == 1:
            with self._shared.minimap_frame_lock:
                self._shared.capture_down = error
            self._say(CAPTURE_BROKE_LINE.format(error=error))
        return self._breaks

    def capture_gave_up(self, error: str) -> None:
        """The last try broke too: raise `capture_gave_up` under the lock (never cleared: the thread ends) and say so with
        `error`, the last break's. `capture_down` stays set, since no picture came."""
        with self._shared.minimap_frame_lock:
            self._shared.capture_gave_up = True
        self._say(CAPTURE_GAVE_UP_LINE.format(tries=self._breaks - 1, error=error))

    def _capture_back(self) -> int:
        """The capture delivered after a break; the caller holds the lock and, once it is released, says
        `CAPTURE_BACK_LINE` with the try this returns. Clears `capture_down` and counts the restart."""
        tried, self._breaks = self._breaks, 0
        self._shared.capture_down = None
        self._shared.capture_restarts = getattr(self._shared, "capture_restarts", 0) + 1
        return tried

    def search_failed(self) -> None:
        """The whole-screen search found no minimap. The picture in `shared` stays as it was (the walker reads it as no
        new frame); the lost flag is raised only if a picture was published before, so the window's "not found yet"
        before the first picture is left alone. After a break it first marks the capture as working: a whole screen
        came."""
        if self._breaks:
            with self._shared.minimap_frame_lock:
                tried = self._capture_back()
            self._say(CAPTURE_BACK_LINE.format(n=tried))
        if self._searching:
            return
        self._searching = True
        if self._published_before:
            with self._shared.minimap_frame_lock:
                self._shared.minimap_lost = True
            self._say(LOST_LINE)
        else:
            self._say(NOT_FOUND_LINE)

    def publish(self, frame_rgb, frame_ns: int) -> None:
        """Store the new picture with its stamp (`frame_ns`, `time.perf_counter_ns()` when Windows handed the picture
        over, QB283 2d) and clear the lost flag, together under the lock (the window and the walker read them), then wake
        whoever waits for a new picture (`minimap_frame_new`, a condition on that lock, QB283 2a; `notify_all` needs the
        lock held, so it is inside the `with`). The first picture after a break also marks the capture as working, in
        the same `with`; a healthy publish pays one attribute test for that."""
        tried = 0
        with self._shared.minimap_frame_lock:
            self._shared.minimap_frame = frame_rgb
            self._shared.minimap_frame_ns = frame_ns
            self._shared.minimap_lost = False
            if self._breaks:
                tried = self._capture_back()
            self._shared.minimap_frame_new.notify_all()
        if tried:
            self._say(CAPTURE_BACK_LINE.format(n=tried))
        if self._searching:
            self._searching = False
            self._say(FOUND_AGAIN_LINE if self._published_before else FOUND_LINE)
        self._published_before = True

    def publish_screen(self, frame: ScreenFrame | None) -> None:
        """Hand over the whole-monitor picture, or None when the period was switched off, and wake whoever waits on
        `screen_new`. Never waits for a reader: while one holds `screen_lock` nothing is stored, and the caller sees that
        in `shared.screen`. Only the capture thread writes `screen`, so it reads it without the lock. No copy: nobody
        writes into the array. Never call this with `minimap_frame_lock` held, nor `publish` with `screen_lock` held.
        A holder without the fields is left alone."""
        new = getattr(self._shared, "screen_new", None)
        if new is None or not new.acquire(blocking=False):
            return
        try:
            self._shared.screen = frame
            new.notify_all()
        finally:
            new.release()
