"""`HudWatch`: the thread `hud-watch`, which turns every whole-monitor picture of the capture into a `HudState` (B1a spec
2.3 and 2.7). It reads `shared.screen` only: it grabs nothing, presses nothing and asks Windows nothing.

Threads: `step`, the window finder's `look` and the three callbacks run on hud-watch; `latest`, `cut`, `picture`,
`wait_newer` and `expect` may be called from any thread. The two locks (the holder's `screen_lock` and the watch's own
condition) are never held together, and none is held during `step` or a callback: the capture throws a picture away
rather than wait for `screen_lock`.

Every time here is a picture's stamp (`ScreenFrame.t_ns`), so recorded pictures given to `step` in order of time make the
same states as live ones. `step` needs no thread; it feeds `latest`, `cut` and `wait_newer` too, and calls no callback.
"""
from __future__ import annotations

import threading
import time
import traceback
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import Any, Literal

import numpy as np
from returns.result import Failure, Result, Success

from src.screen.bars import ReadMemory, Readings, read_hud
from src.screen.known_windows import DEFAULT_WINDOWS, load_windows
from src.screen.layout import BarSpec, HudLayout
from src.screen.types import Box, HudState, Overlay, ScreenFrame
from src.screen.windows import GameCut, NoWindows, OverlayFinder, WindowFinder

PICTURE_WAIT_S = 0.5         # the longest wait for a picture, so that `beat` comes at least once per second without any
JOIN_S = 1.0                 # the longest `stop` waits for the thread
SCAN_ROWS = 140              # an unknown style of the minimap: its top is at most this far below the game's
SCAN_MIN = 0.98              # a place found by the scan needs a better landmark than one the layout knows
SCAN_EVERY_NS = 1_000_000_000      # between two scans: one takes about 17 ms, and a covered landmark would ask for it always
BAR_ABOVE, BAR_BELOW = 7, 5  # a bar's place reaches this far over its upper and under its lower row (HP: y 709 to 732)

NOT_READ = Readings(None, None, None, None, None, None)


@dataclass(frozen=True)
class ExpectCall:
    """One `HudWatch.expect` call, for the recorder."""

    t_ns: int                # perf_counter_ns of the call
    kind: Literal["rune_panel"]
    box: Box                 # px of the cut that was the newest at the call
    until_ns: int


def _moved(box: Box, by: tuple[int, int]) -> Box:
    return box[0] + by[0], box[1] + by[1], box[2] + by[0], box[3] + by[1]


def _bar_place(spec: BarSpec) -> Box:
    return spec.scale[0], min(spec.bar_rows) - BAR_ABOVE, spec.scale[1], max(spec.bar_rows) + BAR_BELOW


def _lies_over(overlays: tuple[Overlay, ...], box: Box) -> bool:
    """Whether a window other than the death window overlaps `box` (screen px)."""
    x1, y1, x2, y2 = box
    return any(over.kind != "death" and over.box[0] < x2 and x1 < over.box[2] and over.box[1] < y2 and y1 < over.box[3]
               for over in overlays)


def _finder_of_a_run(layout: HudLayout) -> tuple[WindowFinder, str | None]:
    """The finder, and why the watch must not start with it."""
    known = load_windows(DEFAULT_WINDOWS)
    if isinstance(known, Failure):
        return NoWindows(), known.failure()
    try:
        return OverlayFinder([box for boxes in layout.masks.values() for box in boxes], layout, known.unwrap()), None
    except ValueError as error:
        return NoWindows(), str(error)


class HudWatch:
    def __init__(self, shared: object, layout: HudLayout, *, on_state: Callable[[HudState], None],
                 beat: Callable[[], None], on_error: Callable[[str], None],
                 windows: WindowFinder | None = None) -> None:
        self._shared: Any = shared               # SharedInfo or runtime.SharedFrame
        self._layout = layout
        self._on_state, self._beat, self._on_error = on_state, beat, on_error
        self.windows, self._fault = _finder_of_a_run(layout) if windows is None else (windows, None)
        self._places = {"hp": _bar_place(layout.hp), "mp": _bar_place(layout.mp), "exp": _bar_place(layout.exp),
                        "level": layout.level_box}         # game px: a window over one makes what is read there unknown

        self._origin: tuple[int, int] | None = None        # the game's top left in screen px, the last known one
        self._dy: int | None = None                        # how far under the game's top the minimap was then
        self._scanned_ns: int | None = None
        self._memory = ReadMemory()

        self._new = threading.Condition()                  # guards the three below; notified after every state
        self._state: HudState | None = None
        self._cut: GameCut | None = None
        self._expects: list[ExpectCall] = []
        self._ended = threading.Event()                    # stopped or failed: no state comes any more
        self._thread: threading.Thread | None = None

    # --- the thread ------------------------------------------------------------------------------------------------

    def start(self) -> Result[None, str]:
        if self._thread is not None or self._ended.is_set():
            return Failure("the HUD watch can be started only once")
        if self._fault is not None:
            return Failure(self._fault)
        if getattr(self._shared, "screen_new", None) is None:
            return Failure("the screen capture hands over no whole-monitor picture")
        if getattr(self._shared, "screen_period_s", None) is None:
            return Failure("the whole-monitor picture is switched off")
        self._thread = threading.Thread(target=self._run, name="hud-watch", daemon=True)
        self._thread.start()
        return Success(None)

    def stop(self) -> None:
        """Ends the watch and wakes everybody who waits. Any thread, a callback too, and more than once."""
        self._end()
        new = getattr(self._shared, "screen_new", None)
        if new is not None:
            with new:
                new.notify_all()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(JOIN_S)

    def _end(self) -> None:
        self._ended.set()
        with self._new:
            self._new.notify_all()

    def _run(self) -> None:
        last_ns = None
        try:
            while not self._ended.is_set():
                last_ns = self._turn(last_ns)
        except Exception as error:
            self._end()
            try:
                self._on_error(f"{type(error).__name__}: {error}")
            except Exception:
                traceback.print_exc()
            traceback.print_exc()            # last: on a broken console it raises, and the end would go unreported

    def _turn(self, last_ns: int | None) -> int | None:
        """Waits for one picture and hands its state on. A method of its own, so that nothing keeps the picture (6 MB)
        alive while the next one is waited for."""
        def is_new() -> bool:
            return self._shared.screen is not None and self._shared.screen.t_ns != last_ns

        with self._shared.screen_new:
            self._shared.screen_new.wait_for(lambda: self._ended.is_set() or is_new(), PICTURE_WAIT_S)
            frame: ScreenFrame | None = self._shared.screen if is_new() else None
        if self._ended.is_set():
            return last_ns
        if frame is not None:
            last_ns = frame.t_ns
            self._on_state(self.step(frame))
        self._beat()
        return last_ns

    # --- one picture -----------------------------------------------------------------------------------------------

    def step(self, frame: ScreenFrame) -> HudState:
        """The state of one picture; the pictures must come in order of time. While the thread runs only it may call
        this."""
        score = self._find_game(frame)
        cut, readings = None, NOT_READ
        if self._origin is not None:
            cut = self._cut_of(frame, self._origin)
            readings, self._memory = read_hud(cut.bgr[cut.game_y:], self._layout, self._memory)
        minimap_seen = frame.minimap_box is not None
        # From the reading, not from the guarded `hp` below: an overlay box that only reaches the bar's place (a skill
        # effect) covers nothing when the number still reads, and must not count as "the game is covered".
        hud_seen = score >= self._layout.landmark_min and readings.hp is not None
        anchored = minimap_seen and hud_seen
        if cut is not None:
            cut = replace(cut, anchored=anchored)
        look = self.windows.look(cut, anchored=anchored)

        # What a window hides reads as a shorter bar or a number without its first digits: too low, or "dead".
        over = {name: self._origin is not None and _lies_over(look.overlays, _moved(place, self._origin))
                for name, place in self._places.items()}
        hp = None if over["hp"] else readings.hp
        width, height = self._layout.size
        state = HudState(
            t_ns=frame.t_ns, minimap_seen=minimap_seen, hud_seen=hud_seen,
            game_box=None if self._origin is None else _moved((0, 0, width, height), self._origin),
            title_active=look.title_active, hp=hp, mp=None if over["mp"] else readings.mp,
            exp=None if over["exp"] else readings.exp, level=None if over["level"] else readings.level,
            exp_points=None if over["exp"] else readings.exp_points,
            dead=True if look.death_window else None if over["hp"] else readings.dead,
            overlays=look.overlays, summons={})
        with self._new:
            self._state, self._cut = state, cut
            self._new.notify_all()
        return state

    def _find_game(self, frame: ScreenFrame) -> float:
        """Moves the origin to where the minimap says the game is, when the landmark agrees; else it stays. Returns the
        landmark's score at the origin, 0 without one."""
        if frame.minimap_box is not None:
            x, minimap_y = frame.minimap_box[0] - self._layout.minimap_dx, frame.minimap_box[1]
            known = self._layout.minimap_dy if self._dy is None else (self._dy, *self._layout.minimap_dy)
            for dy in known:
                score = self._score(frame.bgr, (x, minimap_y - dy))
                if score >= self._layout.landmark_min:
                    self._origin, self._dy = (x, minimap_y - dy), dy
                    return score
            if self._scanned_ns is None or frame.t_ns - self._scanned_ns >= SCAN_EVERY_NS:
                self._scanned_ns = frame.t_ns
                score, dy = max((self._score(frame.bgr, (x, minimap_y - dy)), dy) for dy in range(SCAN_ROWS + 1))
                if score >= SCAN_MIN:
                    self._origin, self._dy = (x, minimap_y - dy), dy
                    return score
        if self._origin is not None and not self._inside(frame.bgr, self._origin):
            self._origin = None                  # the monitor became smaller: that place is not there any more
        return 0.0 if self._origin is None else self._score(frame.bgr, self._origin)

    def _inside(self, bgr: np.ndarray, origin: tuple[int, int]) -> bool:
        x, y = origin
        width, height = self._layout.size
        return x >= 0 and y >= 0 and y + height <= bgr.shape[0] and x + width <= bgr.shape[1]

    def _score(self, bgr: np.ndarray, origin: tuple[int, int]) -> float:
        """The landmark's score with the game's top left at `origin`; 0 when the game would not lie inside the picture."""
        x, y = origin
        width, height = self._layout.size
        return self._layout.landmark_score(bgr[y:y + height, x:x + width]) if self._inside(bgr, origin) else 0.0

    def _cut_of(self, frame: ScreenFrame, origin: tuple[int, int]) -> GameCut:
        x, y = origin
        width, height = self._layout.size
        top = max(0, y - self._layout.title_h)
        box = None
        if frame.minimap_box is not None:
            moved = _moved(frame.minimap_box, (-x, -top))
            if 0 <= moved[0] and 0 <= moved[1] and moved[2] <= width and moved[3] <= y + height - top:
                box = moved                      # else the minimap is at a new place and the HUD there is covered
        return GameCut(bgr=frame.bgr[top:y + height, x:x + width].copy(), t_ns=frame.t_ns, origin=(x, top),
                       game_y=y - top, minimap_box=box, anchored=False)

    # --- for the readers, any thread ---------------------------------------------------------------------------------

    def latest(self) -> HudState | None:
        return self._state

    def cut(self) -> GameCut | None:
        """The newest game picture with its title bar; nobody writes into it. None = the game was not found yet."""
        return self._cut

    def picture(self) -> np.ndarray | None:
        """A copy of the newest cut's picture."""
        cut = self._cut
        return None if cut is None else cut.bgr.copy()

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        """The newest state once there is one after `after_ns`. None: none came in time, or the watch has ended (then at
        once). Not on hud-watch, which makes the states."""
        def newer() -> HudState | None:
            return self._state if self._state is not None and self._state.t_ns > after_ns else None

        with self._new:
            self._new.wait_for(lambda: self._ended.is_set() or newer() is not None, timeout_s)
            return None if self._ended.is_set() else newer()

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        """Tells the window finder of a window that is about to open; `box` in screen px. Replaces the call before."""
        self.windows.expect(kind, box, until_ns)
        with self._new:
            if self._cut is not None:
                x, y = self._cut.origin
                self._expects.append(ExpectCall(time.perf_counter_ns(), kind, _moved(box, (-x, -y)), until_ns))

    def take_expects(self) -> list[ExpectCall]:
        """The `expect` calls since the last time, for the recorder, the one caller."""
        with self._new:
            calls, self._expects = self._expects, []
        return calls
