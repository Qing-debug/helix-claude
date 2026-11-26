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
image over, the clock of `SharedInfo.minimap_frame_ns` (H104). C20 adds the run's wiring to this file.
"""
import time
from numbers import Integral
from typing import Protocol

import numpy as np
from returns.result import Failure, Result, Success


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
