"""`CameraFrameSource` over a fake camera (rune plan C7, tests 9-12; contract R5). They run off Windows.

The fake camera has the two methods the source uses (`grab_stamped`, `burst_frame`). Its `grab_stamped` follows a
script of `(frame, t_ns)`, None, or an exception to raise (the last entry repeats) and can sleep to stand for the wait
inside Windows; its `burst_frame` returns or raises what it was given and records each call.
"""
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful

from src.rune_solver import runtime
from src.rune_solver.runtime import CameraFrameSource

REPO = Path(__file__).resolve().parents[2]


class FakeCamera:
    def __init__(self, script=(None,), wait_s: float = 0.0, burst_frames=(), burst_error: BaseException | None = None):
        self.script = list(script)
        self.wait_s = wait_s
        self.grab_regions: list[object] = []
        self.burst_frames = list(burst_frames)
        self.burst_error = burst_error
        self.bursts: list[tuple[object, float]] = []

    def grab_stamped(self, region_of_interest=None):
        self.grab_regions.append(region_of_interest)
        if self.wait_s:
            time.sleep(self.wait_s)
        item = self.script[min(len(self.grab_regions), len(self.script)) - 1]
        if isinstance(item, BaseException):
            raise item
        return item

    def burst_frame(self, region_of_interest, duration_s):
        self.bursts.append((region_of_interest, duration_s))
        if self.burst_error is not None:
            raise self.burst_error
        return list(self.burst_frames)


def _frame(w: int = 100, h: int = 60, value: int = 7) -> np.ndarray:
    return np.full((h, w, 3), value, dtype=np.uint8)


# ---- Test 9: full_frame ----


def _check_full_frame_success() -> None:
    frame = _frame()
    camera = FakeCamera([None, None, (frame, 123_456_789)])
    got = CameraFrameSource(camera).full_frame()
    assert is_successful(got)
    out_frame, t_ns = got.unwrap()
    assert out_frame is frame and t_ns == 123_456_789  # the camera's frame and stamp, untouched
    assert camera.grab_regions == [None, None, None]  # the whole screen, asked again past each None


def test_full_frame_gives_the_cameras_frame_and_stamp_unchanged():
    _check_full_frame_success()


@pytest.mark.slow  # about 0.5 s: the default time-out (tests/CLAUDE.md, Speed)
def test_full_frame_on_a_still_screen_fails_naming_the_time_out_within_0_6_s():
    camera = FakeCamera([None], wait_s=0.02)  # each try waits 20 ms inside "Windows" and gets nothing
    start = time.perf_counter()
    got = CameraFrameSource(camera).full_frame()
    elapsed = time.perf_counter() - start
    assert not is_successful(got)
    assert got.failure() == "no new screen frame within 0.5 s"
    assert 0.5 <= elapsed < 0.6
    assert len(camera.grab_regions) >= 15  # the wait inside the grab is the only pacing: no sleep of its own


# ---- Test 10: burst's region check, the camera's errors, an empty burst ----


def _check_burst_cases() -> None:
    bad_regions = [
        (10, 10, 10, 20),   # x2 == x1
        (10, 10, 5, 20),    # x2 < x1
        (10, 20, 30, 20),   # y2 == y1
        (-1, 0, 10, 10),    # a negative value
        (0, 0, 10.0, 10),   # a float
        (0, 0, 10),         # not four values
    ]
    for region in bad_regions:
        camera = FakeCamera(burst_frames=[(_frame(), 1)])
        got = CameraFrameSource(camera).burst(region, 1.2)
        assert not is_successful(got), region
        assert camera.bursts == [], region  # refused before the camera is called

    # Inside the last full frame, once one was taken: 100 x 60 here.
    frames = [(_frame(10, 10, 1), 11), (_frame(10, 10, 2), 22)]
    camera = FakeCamera([(_frame(100, 60), 5)], burst_frames=frames)
    source = CameraFrameSource(camera)
    assert is_successful(source.full_frame())
    assert not is_successful(source.burst((0, 0, 101, 60), 1.2))
    assert not is_successful(source.burst((0, 0, 100, 61), 1.2))
    assert camera.bursts == []
    got = source.burst((90, 50, 100, 60), 1.2)
    assert is_successful(got)
    kept = got.unwrap()
    assert isinstance(kept, tuple) and len(kept) == 2 and all(a is b for a, b in zip(kept, frames))
    assert camera.bursts == [((90, 50, 100, 60), 1.2)]

    camera = FakeCamera(burst_error=ValueError("Invalid Region: Region should be in 1920x1080"))
    got = CameraFrameSource(camera).burst((0, 0, 10, 10), 1.2)
    assert not is_successful(got)
    assert "Invalid Region: Region should be in 1920x1080" in got.failure()

    got = CameraFrameSource(FakeCamera(burst_frames=[])).burst((0, 0, 10, 10), 1.2)
    assert not is_successful(got)
    assert got.failure() == "burst got no frames"

    for error in (ValueError("bad region"), OSError("device lost")):
        got = CameraFrameSource(FakeCamera([error])).full_frame()
        assert not is_successful(got)
        assert str(error) in got.failure()


def test_burst_refuses_a_bad_region_and_turns_errors_and_an_empty_burst_into_failures():
    _check_burst_cases()


# ---- Test 11: no capture module on import ----


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_importing_runtime_imports_no_bettercam_comtypes_or_vision_module():
    code = ("import sys; import src.rune_solver.runtime; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('bettercam', 'comtypes') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- Test 12: comtypes absent (RR71a N1) ----


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_runtime_imports_where_comtypes_cannot_be_imported():
    code = ("import sys; sys.modules['comtypes'] = None; import src.rune_solver.runtime as r; "
            "print([e.__name__ for e in r._capture_errors()])")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "['ValueError', 'OSError']"


def test_without_comtypes_both_methods_still_return_results(monkeypatch):
    monkeypatch.setitem(sys.modules, "comtypes", None)  # a later import raises ModuleNotFoundError, an ImportError
    assert runtime._capture_errors() == (ValueError, OSError)
    _check_full_frame_success()
    # Test 9's time-out case, with a shorter time-out: what is checked here is that it returns, not how long it takes.
    got = CameraFrameSource(FakeCamera([None], wait_s=0.02), grab_timeout_s=0.1).full_frame()
    assert not is_successful(got)
    assert got.failure() == "no new screen frame within 0.1 s"
    _check_burst_cases()


@pytest.mark.skipif(sys.platform != "win32", reason="comtypes imports only on Windows")
def test_a_com_error_from_the_camera_is_a_failure():
    from comtypes import COMError

    error = COMError(-2147467259, "Unspecified error", (None, None, None, 0, None))  # E_FAIL
    got = CameraFrameSource(FakeCamera([error])).full_frame()
    assert not is_successful(got)
    assert "Unspecified error" in got.failure()
    got = CameraFrameSource(FakeCamera(burst_error=error)).burst((0, 0, 10, 10), 1.2)
    assert not is_successful(got)
    assert "Unspecified error" in got.failure()
