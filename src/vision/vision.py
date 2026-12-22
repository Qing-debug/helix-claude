import cv2
import numpy as np
from pathlib import Path
import src.vision.vision_helper_lib as vision
import src.vision.minimap_follow as follow
from src.screen.types import ScreenFrame
from src.vision.camera import get_camera
import time
from collections import namedtuple
# Constants
MINIMAP_POSITION_RECALC_S = 22.0  # the minimap is searched for again after this many seconds (WALKFIX Task 8, QB283 2c)
_monotonic = time.monotonic  # the clock of that re-find; a seam, so the tests fake it and not the global time.monotonic
THREAD_SLEEP_DURATION_S = 0.0  # pause between pictures: none (Hong QB283 2b, lifts H80's 20 ms); the key-timing check (Task 10B, 2026-11-18) found 0 ms: no pause is needed to keep the keys on time (H104 (b))
FOREGROUND_CHECK_SLEEP_S = 5
MINIMAP_DETECTION_RETRY_DELAY_S = 1
WINDOW_HANDLE_RETRY_DELAY_S = 3
MINIMAP_TEMPLATE_MATCH_CONFIDENCE_THRESHOLD = 0.95

MatchedTemplateInfo = namedtuple("MatchedTemplateInfo", ["x", "y", "conf_score"])

def _grab_stamped(camera, region):
    """The retry loop over `camera.grab_stamped` (`frame_wait.grab_new_frame_stamped` under the camera's lock, one wait
    per try): the next picture of `region` (None = the whole monitor) and the time Windows handed it over (QB283 2d)."""
    while True:
        got = camera.grab_stamped(region)
        if got is not None:
            return got

def _still_there(lock, box_picture):
    """`follow.still_there` for a BGR cut of `lock.box`. A cut of a whole picture is empty when the monitor became smaller
    than the minimap's old place."""
    return box_picture.size > 0 and follow.still_there(lock, cv2.cvtColor(box_picture, cv2.COLOR_BGR2GRAY))


class _ScreenPictures:
    """The whole-monitor pictures the loop hands over beside the minimap (DES-B1a 2.1): one every
    `shared.screen_period_s` seconds. None there, or a holder without the field, = off: then nothing is grabbed or
    published here. Capture thread only."""

    def __init__(self, shared, tracker):
        self._shared, self._tracker = shared, tracker
        self._at = None  # `_monotonic()` when the last one was handed over
        self._ns = None  # and its stamp

    def _period(self):
        return getattr(self._shared, "screen_period_s", None)

    def due(self):
        """Is it time for the next one? The period is read here every time, so it can be switched while the loop runs."""
        period = self._period()
        if period is None:
            if getattr(self._shared, "screen", None) is not None:
                self._tracker.publish_screen(None)  # switched off: the last picture is not kept
            return False
        return self._at is None or _monotonic() - self._at >= period

    def publish(self, whole, ns, box):
        """Hand over `whole` unless it is older than the last one. One that a reader's hold on the lock kept back leaves
        the next one due at once."""
        if self._period() is None or (self._ns is not None and ns <= self._ns):
            return
        frame = ScreenFrame(whole, ns, box)
        self._tracker.publish_screen(frame)
        if getattr(self._shared, "screen", None) is frame:
            self._at, self._ns = _monotonic(), ns

    def between_corners(self, camera, lock):
        """During a search, before its next template match (each takes about 0.1 s): when one is due, a fresh picture, so
        that a window over the minimap is seen as it comes. One try: on a monitor where nothing changes the search
        goes on without it. The search and the minimap do not use it. `lock` = where the minimap was last found."""
        if not self.due():
            return
        got = camera.grab_stamped(None)
        if got is None:
            return
        whole, ns = got
        box = None
        if lock is not None:
            x1, y1, x2, y2 = lock.box
            if _still_there(lock, whole[y1:y2, x1:x2]):
                box = follow.minimap_box(lock)
        self.publish(whole, ns, box)


#could convert to a class if it makes more sense later on.
def capture_and_process_minimap(sharedInfo, tracker=None, camera=None):
    # Get the project root directory
    project_root = Path(__file__).parent.parent.parent

    # nested dictionary for accessing minimap images easily
    corners = ["left_top", "right_top", "right_bot", "left_bot"]
    minimap_paths = {corner: {
        "border": project_root / "assets" / "brds" / f"{corner}_grayscale.png",
        "mask": project_root / "assets" / "brds" / f"{corner}_mask.png"
    } for corner in corners}

    # instantiate camera and find maplestory pixel location
    output_idx = 1
    print(f"target monitor for screen grab is currently monitor {output_idx}. main monitor = 0.")
    if camera is None:  # the one camera of this monitor, shared with the rune solver behind its lock (rune plan C7, R5)
        camera = get_camera(0, output_idx)

    minimap_border_templates = {}
    minimap_border_masks = {}
    for corner in corners:
        minimap_border_templates[corner] = cv2.imread(str(minimap_paths[corner]["border"]), cv2.IMREAD_GRAYSCALE)
        minimap_border_masks[corner] = cv2.imread(str(minimap_paths[corner]["mask"]), cv2.IMREAD_GRAYSCALE)

    print("Beginning minimap capture process...")
    tracker = tracker or follow.LostTracker(sharedInfo)  # capture_with_restarts passes one tracker for every restart
    screen = _ScreenPictures(sharedInfo, tracker)
    lock = None  # where the minimap was last found
    while True:
        entire_monitor_frame, searched_ns = _grab_stamped(camera, None)  # waits inside Windows for a new image, one try per lock (H77)
        screen_height, screen_width = entire_monitor_frame.shape[:2]
        minimap_gray = cv2.cvtColor(entire_monitor_frame, cv2.COLOR_BGR2GRAY)

        #try to find minimap from frame of entire monitor
        matched_template_loc_and_conf_score = {}
        for corner in corners:
            if matched_template_loc_and_conf_score:  # not before the first: the searched picture is fresh then
                screen.between_corners(camera, lock)
            matched_loc = cv2.matchTemplate(minimap_gray, minimap_border_templates[corner], cv2.TM_CCORR_NORMED,
                                              mask=minimap_border_masks[corner])
            # masked TM_CCORR_NORMED can emit inf/nan and >1 scores where the masked image patch
            # has ~zero energy (e.g. pure-black screen regions); scrub them so a real match (<=1) wins.
            matched_loc[~np.isfinite(matched_loc) | (matched_loc > 1.0)] = -1.0
            _, max_val, _, max_loc = cv2.minMaxLoc(matched_loc)
            x,y = max_loc
            matched_template_loc_and_conf_score[corner] = MatchedTemplateInfo(x = x, y = y, conf_score=max_val)

        #retry from beginning if computed template location for minimap borders is not valid (could be due to invalid minimap image)
        if not vision.isMatchedTemplateLocValid(matched_template_loc_and_conf_score, corners, MINIMAP_TEMPLATE_MATCH_CONFIDENCE_THRESHOLD, verbose=False):
            tracker.search_failed()  # one console line and the lost flag, not a line per failed search; the last frame stays in sharedInfo (VIS162-FIX)
            screen.publish(entire_monitor_frame, searched_ns, None)
            continue

        minimap_border_locations = vision.findInGameMinimapBorder(matched_template_loc_and_conf_score, minimap_border_templates, corners)
        top_left, bottom_right = minimap_border_locations["left_top"], minimap_border_locations["right_bot"]
        lock = follow.make_lock(minimap_gray, matched_template_loc_and_conf_score, minimap_border_templates,
                                minimap_border_masks, corners, (*top_left, *bottom_right))
        minimap_valid, locked_at = True, _monotonic()
        screen.publish(entire_monitor_frame, searched_ns, follow.minimap_box(lock))

        while minimap_valid and _monotonic() - locked_at < MINIMAP_POSITION_RECALC_S:
            if not vision.isProposedMinimapRegionValid(lock.box, screen_width, screen_height):
                break
            whole = None
            if screen.due():  # the whole monitor in place of the box: one grab for both pictures, so the minimap loses none
                whole, frame_ns = _grab_stamped(camera, None)
                box_x1, box_y1, box_x2, box_y2 = lock.box
                box_frame = whole[box_y1:box_y2, box_x1:box_x2]
            else:
                box_frame, frame_ns = _grab_stamped(camera, lock.box)  # the minimap and its four corner templates (VIS162-FIX), with the time Windows handed it over
            if not _still_there(lock, box_frame):
                if whole is not None:
                    screen.publish(whole, frame_ns, None)  # the first picture that shows a cover
                break  # moved, covered or gone: publish no minimap from this grab and search the whole screen at once
            crop_x1, crop_y1, crop_x2, crop_y2 = lock.crop
            minimap_frame = box_frame[crop_y1:crop_y2, crop_x1:crop_x2]

            if vision.isMinimapBlack(minimap_frame):
                if whole is not None:
                    screen.publish(whole, frame_ns, None)  # before the pause below
                print("Minimap frame is detected to be black. Retrying minimap detection...")
                minimap_valid = False
                time.sleep(MINIMAP_DETECTION_RETRY_DELAY_S)
                break

            tracker.publish(cv2.cvtColor(minimap_frame, cv2.COLOR_BGR2RGB), frame_ns)  # the one writer of minimap_frame and minimap_lost, under the lock
            if whole is not None:
                screen.publish(whole, frame_ns, follow.minimap_box(lock))
            time.sleep(THREAD_SLEEP_DURATION_S)  # pause between pictures: none (QB283 2b, the setting); _grab_stamped itself waits in Windows for a new image (H77)


def capture_with_restarts(sharedInfo, say=print, camera=None):
    """The capture thread's target (CAPRST241-C1, H156): the loop above, started again by `capture_restart.run` when it
    breaks (4 tries, then the thread ends). `say` is where every console line of the capture goes (by default `print`;
    the app hands one that also queues the four search lines, STATUS261-T3a). `src/route/harness/record_minimap.py`
    keeps the bare loop: a recording ends when the capture breaks.

    `camera` is the shared camera (`camera.get_camera`'s wrapper; the rune run hands its own, rune plan C7, R5); with
    None each try takes the monitor's, which is the same wrapper. The first try makes the wrapper's camera if it has none
    yet (`CameraWrapper.ensure`), so a first camera that cannot be made gets the same tries. Every try after it makes a
    new bettercam camera inside that wrapper before the loop starts (`CameraWrapper.renew`), so a restart still gets a
    new camera (H156) and whoever else holds the wrapper (the rune solver) grabs with the new one from then on."""
    import src.vision.capture_restart as capture_restart

    tries = 0

    def capture(shared, tracker):
        nonlocal tries
        tries += 1
        held = camera if camera is not None else get_camera(0, 1, make=False)  # the loop's monitor (`output_idx = 1`)
        if tries == 1:  # a raise here or in `renew` is a break like any other: the next try renews
            held.ensure()
        else:
            held.renew()
        capture_and_process_minimap(shared, tracker, camera=held)

    capture_restart.run(sharedInfo, capture, say=say)
