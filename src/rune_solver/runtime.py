"""The rune solver's view of the screen: `FrameSource` and `CameraFrameSource` (rune plan C7, contract R5).

The rest of the rune solver sees capture only through `FrameSource`: one full frame, or one burst of a region, each a
`Result` that never raises for a failed grab. `CameraFrameSource` implements it over the shared camera of
`src/vision/camera.py` (`get_camera`'s `CameraWrapper`, one lock per monitor, shared with the minimap thread). The camera
is typed by the local `Camera` protocol, so this module imports no `src.vision` and no bettercam, and it imports here
off Windows: comtypes (`COMError`) is imported only inside `_capture_errors`, because comtypes raises `ImportError` on
import outside Windows (`comtypes/__init__.py:4-15`, comtypes 1.4.17 in `.venv`).

Every grab is the camera's: `grab_stamped` is one wait inside Windows for the next new desktop image (up to 100 ms,
`frame_wait.NEW_FRAME_TIMEOUT_MS`) under the camera's lock, giving `(BGR frame, t_ns)` or None; `burst_frame` holds the
lock for the whole burst. So `full_frame` asks again at once on a None, with no sleep of its own, and returns within
its time-out plus one try. The stamps are the camera's, passed on untouched: `perf_counter_ns` when Windows handed the
image over, the clock of `SharedInfo.minimap_frame_ns` (H104).

C20 (piece b, R11) adds the rune run's three small helpers, which `run.py`'s `RuneRunExtras` puts together:
- `HookSlot`: the late-bound `between_legs` hook. `WalkerConfig` is frozen and goes into `RouteWalker`'s constructor,
  but the rotation needs the walker, so the session passes a slot as `between_legs`, builds the walker, and the extras'
  `attach` sets the rotation into it before `walker.run()`. Set once; a call before `set` is a wiring bug and raises.
- `PrintingRuneSink`: a `RuneSink` that forwards each attempt record to the run's log file, then prints one line for it
  through the session's log, so the supervised session sees each attempt as it happens.
- `TripLog`: the `TripRunner` the rotation runs (R10): it prints the sighting, runs the trip and keeps one entry per
  trip with the rune's `first_seen_ns` and the trip's end, for `stop.json` (C22's spawn-to-solve time).
There is no lost-leg sink and no combined stop here: B's are the session's own (R11, ruling RUNE221-PLAN-D1 = A).

Where the plan is silent:
- `TripLog`'s start line goes to the log with the error flag false, as `PrintingRuneSink`'s does (it is news, not an
  error).
- A `TripLog` entry holds plain JSON values, as `stop.json` will: `pos` a list, `outcome` the outcome's text.
- The types the helpers take are imported for typing only, so importing this module still loads no route or rune
  module and no capture module (test 11 of `test_frame_source.py` pins the capture part).
"""
import time
from collections.abc import Callable
from numbers import Integral
from typing import TYPE_CHECKING, Protocol

import numpy as np
from returns.result import Failure, Result, Success

if TYPE_CHECKING:  # typing only: these pull in the route stack and cv2, which the frame source does not need
    from src.route.ports import Clock
    from src.route.walker import BetweenLegs
    from src.rune_solver.attempt_log import RuneAttempt, RuneSink
    from src.rune_solver.policy import VisitLimit
    from src.rune_solver.rotation import TripRunner
    from src.rune_solver.trip import TripResult
    from src.rune_solver.watch import RuneSighting


class Camera(Protocol):
    """What `CameraFrameSource` needs of the shared camera (`src.vision.camera.CameraWrapper`, R5)."""

    def grab_stamped(self, region_of_interest: tuple[int, int, int, int] | None = None) -> tuple[np.ndarray, int] | None:
        ...

    def burst_frame(self, region_of_interest: tuple[int, int, int, int], duration_s: float) -> list[tuple[np.ndarray, int]]:
        ...


class FrameSource(Protocol):
    """Capture as the rune solver sees it (R5). Frames are BGR; `t_ns` is the camera's stamp (`grab_stamped`'s)."""

    def full_frame(self) -> Result[tuple[np.ndarray, int], str]:
        ...

    def burst(self, region: tuple[int, int, int, int], duration_s: float) -> Result[tuple[tuple[np.ndarray, int], ...], str]:
        ...


def _capture_errors() -> tuple[type[BaseException], ...]:
    """What a grab may raise and the two methods turn into a `Failure`: a bad region's `ValueError`, `OSError`, and COM
    errors (`frame_wait` raises any COM error but the ones it maps to None). Imported here, never at module scope."""
    try:
        from comtypes import COMError  # Windows only: ImportError elsewhere
    except ImportError:
        return (ValueError, OSError)  # no COM off Windows, so no COMError can be raised
    return (ValueError, OSError, COMError)


class CameraFrameSource:
    """`FrameSource` over the shared camera (R5, C7). Neither method raises for a grab that fails."""

    def __init__(self, camera: Camera, grab_timeout_s: float = 0.5) -> None:
        self._camera = camera
        self._grab_timeout_s = grab_timeout_s
        self._frame_wh: tuple[int, int] | None = None  # (width, height) of the last full frame, for `burst`'s check

    def full_frame(self) -> Result[tuple[np.ndarray, int], str]:
        """The next new whole-screen picture and its stamp, or a `Failure` when none came within the time-out.

        A None from the camera is normal (nothing new on the screen within 100 ms, or only the pointer moved), so it
        asks again at once until `grab_timeout_s` has passed: it returns within the time-out plus one try.
        """
        errors = _capture_errors()
        deadline = time.perf_counter() + self._grab_timeout_s
        while True:
            try:
                got = self._camera.grab_stamped()
            except errors as error:
                return Failure(f"screen grab failed: {error}")
            if got is not None:
                frame, t_ns = got
                self._frame_wh = (frame.shape[1], frame.shape[0])
                return Success((frame, t_ns))
            if time.perf_counter() >= deadline:
                return Failure(f"no new screen frame within {self._grab_timeout_s:g} s")

    def burst(self, region: tuple[int, int, int, int], duration_s: float) -> Result[tuple[tuple[np.ndarray, int], ...], str]:
        """Every new picture of `region` (x1, y1, x2, y2, frame px) for `duration_s`, as the camera's `burst_frame` gives.

        A region that is not four whole numbers with `x2 > x1`, `y2 > y1`, all at least 0 and inside the last full
        frame (when one was taken) is a `Failure` before the camera is called; so are a failed grab and an empty burst.
        A whole number may be a numpy integer (not a bool); the camera always gets plain Python ints.
        """
        bad = self._region_problem(region)
        if bad is not None:
            return Failure(f"bad burst region {region!r}: {bad}")
        # bettercam 1.0.0's crop does ctypes pointer arithmetic with the region (`NumpyProcessor.process`,
        # `bettercam/processor/numpy_processor.py:43, :54`), where a numpy y1 raises TypeError or OverflowError, neither
        # caught here, so numpy integers become Python ints before the camera sees them (RUNE230-U12R I1).
        x1, y1, x2, y2 = (int(v) for v in region)
        errors = _capture_errors()
        try:
            frames = self._camera.burst_frame((x1, y1, x2, y2), duration_s)
        except errors as error:
            return Failure(f"burst failed: {error}")
        if not frames:
            return Failure("burst got no frames")
        return Success(tuple(frames))

    def _region_problem(self, region: object) -> str | None:
        if not isinstance(region, tuple) or len(region) != 4:
            return "it must be four numbers (x1, y1, x2, y2)"
        if not all(isinstance(v, Integral) and not isinstance(v, bool) for v in region):
            return "every value must be a whole number"
        x1, y1, x2, y2 = region
        if min(x1, y1) < 0:
            return "a value is below 0"
        if x2 <= x1 or y2 <= y1:
            return "x2 must be above x1 and y2 above y1"
        if self._frame_wh is not None and (x2 > self._frame_wh[0] or y2 > self._frame_wh[1]):
            return f"it reaches past the last full frame ({self._frame_wh[0]} x {self._frame_wh[1]})"
        return None


class HookSlot:
    """The late-bound hook behind `RuneRunExtras.between_legs` (R11): holds one hook, set once.

    The walker calls it on its own thread after a hooked leg (R10). A call before `set` raises `RuntimeError`: that is
    a wiring bug, and the exception leaves `RouteWalker.run` through its `finally` (keys released), so the session
    exits 7.
    """

    def __init__(self) -> None:
        self._hook: Callable[["BetweenLegs"], None] | None = None

    def set(self, hook: Callable[["BetweenLegs"], None]) -> None:
        """Hold `hook`; a second `set` raises `RuntimeError` and keeps the first hook."""
        if self._hook is not None:
            raise RuntimeError("between_legs hook already set")
        self._hook = hook

    def __call__(self, ev: "BetweenLegs") -> None:
        """Pass `ev` to the hook; `RuntimeError` if no hook was set."""
        hook = self._hook
        if hook is None:
            raise RuntimeError("between_legs hook not set")
        hook(ev)


_SAME_LINE_S = 60.0  # how long `PrintingRuneSink` keeps a repeated line back


class PrintingRuneSink:
    """A `RuneSink` (R3) that forwards each record to `inner`, then logs one line for it (R11).

    The line is `rune <rune> attempt <n>: <outcome>`, plus ` (<detail>)` when the detail is not empty, with the error
    flag false. It is logged whatever `inner` returns, and `inner`'s result is returned unchanged: the record is the
    log's, the line only lets the supervised session see each attempt as it happens. A round in which no arrow key was
    pressed and that says the same as the last line of its rune is logged again only `_SAME_LINE_S` later: a rune she
    cannot reach is tried again every 1 to 2 s with no limit (H193), and its lines would push every other line, the
    one with the measured height too, off the console. Every round is in the log file.
    """

    def __init__(self, inner: "RuneSink", log: Callable[[str, bool], None]) -> None:
        self._inner = inner
        self._log = log
        self._said: tuple[int, str] | None = None  # the rune and the text of the last logged line
        self._said_ns = 0  # that round's end

    def write_attempt(self, rec: "RuneAttempt") -> Result[None, str]:
        written = self._inner.write_attempt(rec)
        text = rec.outcome.value + (f" ({rec.detail})" if rec.detail else "")
        if (rec.pressed is None and self._said == (rec.rune, text)
                and rec.end_ns - self._said_ns < _SAME_LINE_S * 1_000_000_000):
            return written
        self._said, self._said_ns = (rec.rune, text), rec.end_ns
        self._log(f"rune {rec.rune} attempt {rec.attempt}: {text}", False)
        return written


class TripLog:
    """The `TripRunner` (R10) the rotation runs: notes the sighting, prints it, runs the trip (R11).

    `run` logs `rune <n> at (x, y): trip starts after leg (<lap>, <leg>)`, calls `trip.run`, then keeps one entry and
    returns the trip's `TripResult` unchanged. `entries` has one per trip, in order (a rune tripped again after
    `SOLVED`, R10, has two): `{"rune", "pos", "first_seen_ns", "prev_look_ns", "lap", "leg", "outcome", "attempts",
    "lost", "end_ns"}`, with `end_ns` read on `clock` after the trip. `stop.json` carries them, because no record holds
    the rune's `first_seen_ns` (R3 stays as it is) and C22's sign-off needs the time from spawn to solve.
    With a `limit` the trip is a farm's visit (DES-B5b 2.3), one entry per visit.
    One thread only: the walker's runs it; `entries` is read on the same thread or after the walk.
    """

    def __init__(self, trip: "TripRunner", clock: "Clock", log: Callable[[str, bool], None]) -> None:
        self._trip = trip
        self._clock = clock
        self._log = log
        self._entries: list[dict] = []

    @property
    def entries(self) -> tuple[dict, ...]:
        """One entry per trip, in order."""
        return tuple(self._entries)

    def run(self, sighting: "RuneSighting", lap: int, leg: int, limit: "VisitLimit | None" = None) -> "TripResult":
        x, y = sighting.pos
        self._log(f"rune {sighting.rune} at ({x}, {y}): trip starts after leg ({lap}, {leg})", False)
        if limit is None:
            result = self._trip.run(sighting, lap, leg)
        else:
            result = self._trip.run(sighting, lap, leg, limit)
        self._entries.append({
            "rune": sighting.rune,
            "pos": [x, y],
            "first_seen_ns": sighting.first_seen_ns,
            "prev_look_ns": sighting.prev_look_ns,
            "lap": lap,
            "leg": leg,
            "outcome": result.outcome.value,
            "attempts": result.attempts,
            "lost": result.lost,
            "end_ns": self._clock.now_ns(),
        })
        return result
