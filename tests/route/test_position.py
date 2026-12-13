"""Tests for src.route.position (plan task B16): the position source reads the shared minimap frame under its lock,
reports a missing or stale frame, and runs the locator on a copy of each new frame outside the lock.

The shared object is a fake: `threading.Lock` cannot be subclassed on Python 3.14, so `TrackingLock` wraps one,
counts its acquires and says whether it is held. `SpyLocator` records whether that lock was held when `locate` ran.
Test 3 runs the real `CharacterLocator` on a synthetic frame built as in test_character.py; it says nothing about
accuracy on a real minimap. Tests 1-5 are the plan's five; 6 and 7 pin the copy and the result (a failure comes back as it
was, a Success is moved to the foot, `foot_from_dot`: OFFP141 Task 4); 8 pins the choice the module docstring documents
(a None read keeps the last frame). Tests 3 and 6 are parametrised.
"""

import threading
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.route.character import CharacterLocator
from src.route.position import SIZE_CHANGED, MinimapPositionSource, foot_from_dot
from src.route.walker import STALE

ASSETS = Path(__file__).resolve().parent.parent.parent / "assets" / "chr"
ICON_PATH = ASSETS / "chr.png"
MASK_PATH = ASSETS / "chr_mask.png"

FRAME_W, FRAME_H = 162, 82
FOOT_OF_SPY_ANSWER = Success(foot_from_dot((1, 2)))  # what `SpyLocator` answers by default, as the source reports it


def _load_icon():
    icon_bgr = cv2.imread(str(ICON_PATH), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(MASK_PATH), cv2.IMREAD_GRAYSCALE)
    assert icon_bgr is not None and mask is not None
    return cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2RGB), mask > 0


ICON_RGB, ICON_ON = _load_icon()
ICON_H, ICON_W = ICON_ON.shape
CENTRE_DX, CENTRE_DY = ICON_W // 2, ICON_H // 2


def _frame(seed: int, x: int | None = None, y: int | None = None) -> np.ndarray:
    """A noisy (30, 30, 30) RGB frame; with (x, y), the icon pasted wholly inside it with its top-left there."""
    noise = np.random.default_rng(seed).integers(-10, 11, size=(FRAME_H, FRAME_W, 1))
    frame = np.repeat(30 + noise, 3, axis=2).astype(np.uint8)
    if x is not None:
        frame[y:y + ICON_H, x:x + ICON_W][ICON_ON] = ICON_RGB[ICON_ON]
    return frame


class TrackingLock:
    """A wrapper around a `threading.Lock` that counts its acquires and says whether it is held."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.acquires = 0

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        got = self._lock.acquire(blocking, timeout)
        if got:
            self.acquires += 1
        return got

    def release(self) -> None:
        self._lock.release()

    def held(self) -> bool:
        return self._lock.locked()

    def __enter__(self) -> "TrackingLock":
        self.acquire()
        return self

    def __exit__(self, *exc_info) -> None:
        self.release()


class FakeShared:
    """Duck-types `SharedInfo` (src/main.py): `minimap_frame_lock`, `minimap_frame` and its stamp `minimap_frame_ns`."""

    def __init__(self) -> None:
        self.minimap_frame_lock = TrackingLock()
        self.minimap_frame = None
        self.minimap_frame_ns = None


class SpyLocator:
    """Records each frame `locate` gets and whether the shared lock was held at that moment; answers with the real
    locator when given one, else with `result`."""

    def __init__(self, lock: TrackingLock, real: CharacterLocator | None = None, result=Success((1, 2))) -> None:
        self._lock = lock
        self._real = real
        self._result = result
        self.frames = []
        self.held = []

    def locate(self, minimap_rgb):
        self.frames.append(minimap_rgb)
        self.held.append(self._lock.held())
        return self._real.locate(minimap_rgb) if self._real is not None else self._result


@pytest.fixture(scope="module")
def locator() -> CharacterLocator:
    result = CharacterLocator.from_files(ICON_PATH, MASK_PATH)
    assert is_successful(result)
    return result.unwrap()


def _source(real: CharacterLocator | None = None, result=Success((1, 2))):
    shared = FakeShared()
    spy = SpyLocator(shared.minimap_frame_lock, real, result)
    return shared, spy, MinimapPositionSource(shared, spy)


def test_1_no_frame_is_a_failure_and_the_locator_is_not_called():
    shared, spy, source = _source()
    assert source.read() == Failure("no frame")
    assert source.read() == Failure("no frame")
    assert spy.frames == []


def test_2_the_same_array_twice_is_stale_the_second_time():
    shared, spy, source = _source()
    shared.minimap_frame = _frame(0)
    assert source.read() == FOOT_OF_SPY_ANSWER
    assert STALE == "stale"
    assert source.read() == Failure(STALE)
    assert source.read() == Failure(STALE)
    assert len(spy.frames) == 1
    # identity, not content, makes a frame new: an equal array published as a new object is read
    shared.minimap_frame = shared.minimap_frame.copy()
    assert source.read() == FOOT_OF_SPY_ANSWER
    assert len(spy.frames) == 2


@pytest.mark.parametrize("seed", range(10))
def test_3_a_new_array_with_the_icon_pasted_gives_its_position(locator, seed):
    shared, spy, source = _source(real=locator)
    rng = np.random.default_rng([3, seed])
    x, y = int(rng.integers(0, FRAME_W - ICON_W + 1)), int(rng.integers(0, FRAME_H - ICON_H + 1))
    shared.minimap_frame = _frame(seed, x, y)
    assert source.read() == Success(foot_from_dot((x + CENTRE_DX, y + CENTRE_DY))), f"icon at {(x, y)}"
    assert len(spy.frames) == 1


def test_4_locate_never_runs_while_the_lock_is_held(locator):
    shared, spy, source = _source(real=locator)
    with shared.minimap_frame_lock:  # the spy does see a held lock
        spy.locate(_frame(99, 10, 10))
    assert spy.held == [True]
    spy.held.clear()
    first, second = _frame(1, 20, 30), _frame(2, 100, 5)
    for frame in (None, first, first, second, second, _frame(3), _frame(4, 0, 0)):
        shared.minimap_frame = frame
        source.read()
    assert spy.held == [False, False, False, False]


def test_5_one_lock_acquire_per_read():
    shared, spy, source = _source()
    lock = shared.minimap_frame_lock
    first = _frame(1)
    for n, frame in enumerate((None, first, first, _frame(2), None, _frame(3)), start=1):
        shared.minimap_frame = frame
        source.read()
        assert lock.acquires == n
        assert not lock.held()


@pytest.mark.parametrize("answer", [Success((7, 9)), Failure("miss"), Failure("ambiguous")], ids=str)
def test_6_locate_gets_a_copy_and_a_failure_is_returned_unchanged(answer):
    shared, spy, source = _source(result=answer)
    frame = _frame(6, 50, 40)
    shared.minimap_frame = frame
    got_back = source.read()
    assert got_back == answer.map(foot_from_dot)
    if isinstance(answer, Failure):
        assert got_back is answer
    (got,) = spy.frames
    assert got is not frame
    assert not np.shares_memory(got, frame)
    assert np.array_equal(got, frame)


def test_7_the_copy_is_taken_under_the_lock():
    shared, spy, source = _source()
    lock = shared.minimap_frame_lock
    held_at_copy = []

    class CopyRecordingFrame(np.ndarray):  # a real array, so a type check in `read` would not break this test
        def copy(self, *args, **kwargs):
            held_at_copy.append(lock.held())
            return np.asarray(self).copy()

    shared.minimap_frame = _frame(7).view(CopyRecordingFrame)
    source.read()
    assert held_at_copy == [True]
    assert spy.held == [False]


def test_8_a_none_read_does_not_forget_the_last_frame():
    shared, spy, source = _source()
    frame = _frame(8)
    shared.minimap_frame = frame
    assert source.read() == FOOT_OF_SPY_ANSWER
    shared.minimap_frame = None
    assert source.read() == Failure("no frame")
    shared.minimap_frame = frame  # the same object coming back after a None is still stale
    assert source.read() == Failure(STALE)
    assert len(spy.frames) == 1
    shared.minimap_frame = _frame(9)
    assert source.read() == FOOT_OF_SPY_ANSWER
    assert len(spy.frames) == 2


# ---- the capture's state (CAPRST241-D8, H156): what a run learns about Helix's screen capture -----------------------

class CaptureShared(FakeShared):
    """`FakeShared` plus the two capture fields the position source reads (`LostTracker` writes them under the lock)."""

    def __init__(self) -> None:
        super().__init__()
        self.capture_down: str | None = None
        self.capture_restarts = 0


def test_on_capture_is_called_once_per_change_and_outside_the_lock():
    """Every read takes the capture's state in the same `with` as the frame (one acquire per read), also when there is no
    frame or no new one (while the capture is down none comes), and calls `on_capture(down, restarts)` once per change,
    after the lock is released and after `capture_seen` is updated."""
    shared = CaptureShared()
    lock = shared.minimap_frame_lock
    source = MinimapPositionSource(shared, SpyLocator(lock))
    calls = []
    source.on_capture = lambda down, restarts: calls.append((down, restarts, lock.held(), source.capture_seen))
    first, second = _frame(1), _frame(2)
    steps = [  # (frame, capture_down, capture_restarts, what read() gives)
        (None, None, 0, Failure("no frame")),
        (None, "ValueError: x", 0, Failure("no frame")),     # it broke before the first frame (case 4)
        (None, "ValueError: x", 0, Failure("no frame")),     # the same state: no second call
        (first, None, 1, FOOT_OF_SPY_ANSWER),                # the restart delivered a picture
        (first, None, 1, Failure(STALE)),
        (first, "COMError: y", 1, Failure(STALE)),           # it broke again: no new frame, the state is still read
        (first, "COMError: y", 1, Failure(STALE)),
        (second, None, 2, FOOT_OF_SPY_ANSWER),
    ]
    for n, (frame, down, restarts, expected) in enumerate(steps, start=1):
        shared.minimap_frame, shared.capture_down, shared.capture_restarts = frame, down, restarts
        assert source.read() == expected, n
        assert lock.acquires == n
    assert calls == [("ValueError: x", 0, False, ("ValueError: x", 0)), (None, 1, False, (None, 1)),
                     ("COMError: y", 1, False, ("COMError: y", 1)), (None, 2, False, (None, 2))]


def test_a_holder_without_the_capture_fields_reads_as_working():
    """A holder that does not declare the fields (the simulator's, the recorder's, older fakes) reads as a working
    capture with no restart: `capture_seen` stays `(None, 0)` and `on_capture` is never called."""
    shared, spy, source = _source()
    calls = []
    source.on_capture = lambda down, restarts: calls.append((down, restarts))
    for frame in (None, _frame(1), _frame(2)):
        shared.minimap_frame = frame
        source.read()
    assert calls == [] and source.capture_seen == (None, 0) and len(spy.frames) == 2



def test_a_picture_of_another_size_is_a_failed_read():
    """CAPRST241-D2 = A (Hong's orch241-2): the source keeps the size of the first picture it copied; a later picture of
    another size is `Failure(SIZE_CHANGED)` with no locator run and no stamp kept, and `size_changed` holds both sizes,
    each (width, height); a picture of the first size again reads and clears it."""
    shared, spy, source = _source()
    shared.minimap_frame, shared.minimap_frame_ns = _frame(1), 100
    assert source.read() == FOOT_OF_SPY_ANSWER and source.size_changed is None and source.frame_ns == 100
    shared.minimap_frame, shared.minimap_frame_ns = np.zeros((FRAME_H + 8, FRAME_W + 6, 3), np.uint8), 200
    assert SIZE_CHANGED == "size" and source.read() == Failure(SIZE_CHANGED)
    assert source.size_changed == ((FRAME_W, FRAME_H), (FRAME_W + 6, FRAME_H + 8))
    assert len(spy.frames) == 1 and source.frame_ns == 100
    assert source.read() == Failure(STALE)  # the same picture again
    shared.minimap_frame, shared.minimap_frame_ns = _frame(2), 300
    assert source.read() == FOOT_OF_SPY_ANSWER and source.size_changed is None and source.frame_ns == 300
