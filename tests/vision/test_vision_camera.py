"""`src/vision/camera.py`: one bettercam camera per monitor behind one lock (rune plan C7, contract R5).

No real camera and no screen grab: `frame_wait.grab_new_frame_stamped` is patched, on the name `camera.py` looks it
up by, with a stand-in that follows a script of `(frame, t_ns)` and None and sleeps to stand for the wait inside
Windows. The threads are real, so the lock's exclusion and hand-over are what CPython's `threading.Lock` does.
Windows only: `camera.py` imports `frame_wait` (comtypes) and bettercam at module level.
"""
import itertools
import sys
import threading
import time
import weakref
from types import SimpleNamespace

import pytest

if sys.platform != "win32":
    pytest.skip("bettercam and comtypes are Windows only", allow_module_level=True)

import numpy as np  # noqa: E402
from returns.pipeline import is_successful  # noqa: E402

import src.vision.camera as camera_mod  # noqa: E402
import src.vision.vision as vision_mod  # noqa: E402
from src.route import runtime  # noqa: E402

CAM = object()  # the bettercam camera the wrapper holds; the stand-in only checks it is passed through
REGION = (10, 20, 30, 40)


class Stop(Exception):
    """Raised by the stand-in, once its `stop` is set, to end a looping thread's `grab_frame`."""


class StandIn:
    """Stands in for `frame_wait.grab_new_frame_stamped`.

    Each call sleeps `wait_s` (the wait inside Windows), then gives the next script item, or `after` once the script
    is used up (`after` may be a function that makes the item); an exception item is raised. It records every call
    (thread, start, end on `perf_counter`), its arguments and whether the wrapper's lock was held at the call, and sets
    `overlap` if two callers are ever inside it at once.
    """

    def __init__(self, wrapper, script=(), *, after=None, wait_s=0.0):
        self.wrapper = wrapper
        self.script = list(script)
        self.after = after
        self.wait_s = wait_s
        self.calls = []
        self.args = []
        self.lock_held = []
        self.inside = 0
        self.overlap = False
        self.stop = threading.Event()
        self.started = threading.Event()
        self._guard = threading.Lock()

    def __call__(self, cam, region=None):
        with self._guard:
            self.inside += 1
            if self.inside > 1:
                self.overlap = True
        start = time.perf_counter()
        self.started.set()
        self.lock_held.append(self.wrapper.lock.locked())
        self.args.append((cam, region))
        try:
            if self.wait_s:
                time.sleep(self.wait_s)
            if self.stop.is_set():
                raise Stop()
            if self.script:
                item = self.script.pop(0)
            else:
                item = self.after() if callable(self.after) else self.after
            if isinstance(item, BaseException):
                raise item
            return item
        finally:
            with self._guard:
                self.inside -= 1
            self.calls.append((threading.get_ident(), start, time.perf_counter()))


@pytest.fixture
def rig(monkeypatch):
    def make(script=(), **kwargs):
        wrapper = camera_mod.CameraWrapper(CAM)
        stand_in = StandIn(wrapper, script, **kwargs)
        monkeypatch.setattr(camera_mod.frame_wait, "grab_new_frame_stamped", stand_in)
        return wrapper, stand_in

    return make


def frame(value, shape=(4, 6, 3)):
    return np.full(shape, value, dtype=np.uint8)


def grab_frame_loop(wrapper):
    """The minimap thread's part: `grab_frame` again and again, until the stand-in raises `Stop`."""
    try:
        while True:
            wrapper.grab_frame()
    except Stop:
        pass


class BurstThread(threading.Thread):
    """`wrapper.burst_frame` on a daemon thread of its own, so the test can join it with a time-out.

    A lock someone else keeps for good (a `grab_frame` that holds it across its tries on a still screen) then fails the
    test through `result`, where a burst on the test's own thread would hang the suite. A burst still waiting then is
    ended by the test's `finally`: it sets the stand-in's `stop`, which ends the holder, and the burst's own grab raises
    `Stop`.
    """

    def __init__(self, wrapper, region, duration_s, timeout=3.0):
        super().__init__(daemon=True)
        self._call = (wrapper, region, duration_s)
        self._timeout = timeout
        self._frames = None
        self._error = None

    def run(self):
        wrapper, region, duration_s = self._call
        try:
            self._frames = wrapper.burst_frame(region, duration_s)
        except BaseException as exc:  # handed to the test's thread by `result`
            self._error = exc

    def result(self):
        self.join(self._timeout)
        if self.is_alive():
            pytest.fail(f"burst_frame did not end within {self._timeout} s: the camera's lock is held for good")
        if self._error is not None:
            raise self._error
        return self._frames


def run_burst(wrapper, region, duration_s):
    burst = BurstThread(wrapper, region, duration_s)
    burst.start()
    return burst.result()


# Plan C7 test 1: grab_stamped is one try under the lock; grab_frame retries, the lock let go between tries.

def test_grab_stamped_is_one_try_under_the_lock(rig):
    item = (frame(1), 123)
    wrapper, stand_in = rig([item, None])
    assert wrapper.grab_stamped(REGION) is item
    assert wrapper.grab_stamped() is None
    assert stand_in.args == [(CAM, REGION), (CAM, None)]
    assert stand_in.lock_held == [True, True]
    assert not wrapper.lock.locked()


def test_grab_frame_goes_past_nones_and_drops_the_stamp(rig):
    picture = frame(2)
    wrapper, stand_in = rig([None, None, (picture, 9)])
    assert wrapper.grab_frame(REGION) is picture
    assert stand_in.args == [(CAM, REGION)] * 3
    assert stand_in.lock_held == [True, True, True]
    assert not wrapper.lock.locked()


def test_grab_frame_lets_the_lock_go_between_tries(rig):
    picture = frame(3)
    wrapper, stand_in = rig([None, None, (picture, 9)], wait_s=0.05)
    got_lock_at = []

    def waiter():
        stand_in.started.wait(1.0)
        with wrapper.lock:
            got_lock_at.append(time.perf_counter())

    thread = threading.Thread(target=waiter)
    thread.start()
    assert wrapper.grab_frame() is picture
    returned_at = time.perf_counter()
    thread.join(1.0)
    assert len(got_lock_at) == 1
    assert got_lock_at[0] < returned_at


# Plan C7 test 2: exclusion and hand-over, with real threads.

def test_a_burst_and_a_grab_frame_loop_never_grab_at_once(rig):
    counter = itertools.count()

    def next_picture():  # a moving screen: a new picture every 5 ms, each different from the last
        return frame(next(counter) % 256), time.perf_counter_ns()

    wrapper, stand_in = rig(after=next_picture, wait_s=0.005)
    loop = threading.Thread(target=grab_frame_loop, args=(wrapper,))
    loop.start()
    try:
        time.sleep(0.05)
        burst = run_burst(wrapper, REGION, 0.3)
        time.sleep(0.05)
    finally:
        stand_in.stop.set()
        loop.join(2.0)
    burst_calls = sorted((c for c in stand_in.calls if c[0] != loop.ident), key=lambda c: c[1])
    loop_calls = [c for c in stand_in.calls if c[0] == loop.ident]
    first_start, last_end = burst_calls[0][1], burst_calls[-1][2]
    assert not stand_in.overlap
    assert len(burst) >= 10
    assert [c for c in loop_calls if first_start <= c[1] <= last_end] == []
    assert any(c[2] <= first_start for c in loop_calls)  # the loop grabbed before the burst
    assert any(c[1] >= last_end for c in loop_calls)  # and again after it


def test_each_side_gets_the_lock_within_one_wait_of_the_other(rig):
    wrapper, stand_in = rig(after=None, wait_s=0.05)  # a screen where nothing changes: every grab waits, then None
    loop = threading.Thread(target=grab_frame_loop, args=(wrapper,))
    loop.start()
    bursts = []
    try:
        stand_in.started.wait(1.0)
        for _ in range(10):
            called = time.perf_counter()
            assert run_burst(wrapper, REGION, 0.1) == []
            bursts.append((called, time.perf_counter()))
    finally:
        stand_in.stop.set()
        loop.join(2.0)
    calls = sorted(stand_in.calls, key=lambda c: c[1])
    assert not stand_in.overlap
    for called, returned in bursts:
        mine = [c for c in calls if c[0] != loop.ident and called <= c[1] <= returned]
        assert mine[0][1] - called < 0.15  # the burst's first grab: within one wait of the loop's
        last_end = mine[-1][2]
        loop_after = [c[1] for c in calls if c[0] == loop.ident and c[1] >= last_end]
        assert loop_after and loop_after[0] - last_end < 0.15  # the loop grabs again soon after the burst


def test_a_burst_counts_its_duration_from_when_it_gets_the_lock(rig):
    counter = itertools.count()
    wrapper, _ = rig(after=lambda: (frame(next(counter) % 256), time.perf_counter_ns()), wait_s=0.01)
    burst = BurstThread(wrapper, REGION, 0.1)
    with wrapper.lock:  # another caller holds the camera for 0.2 s, longer than the burst asks for
        burst.start()
        time.sleep(0.2)
    # the deadline is taken inside the lock, so the burst still lasts its 0.1 s once it has it (about 10 grabs of
    # 10 ms; with the deadline taken before the lock it is already past, and the burst keeps none)
    assert len(burst.result()) >= 5


# Plan C7 test 3: adjacent repeats dropped; kept frames are copies that hold only the region.

def test_burst_drops_adjacent_repeats_and_keeps_copies(rig):
    def cut(value):  # a region's frame is a column view of a strip as wide as the screen (C7 "Ground")
        strip = np.full((4, 12, 3), value, dtype=np.uint8)
        return strip[:, 3:7]

    sources = [cut(1), cut(1), cut(2), cut(2), cut(1), cut(3)]  # A A B B A C, each its own array
    wrapper, stand_in = rig([(s, t) for s, t in zip(sources, [1, 2, 3, 4, 5, 6])], wait_s=0.002)
    kept = wrapper.burst_frame(REGION, 0.05)
    assert stand_in.script == []
    assert [t for _, t in kept] == [1, 3, 5, 6]
    assert [int(f.max()) for f, _ in kept] == [1, 2, 1, 3]
    for source in sources:
        source.base[:] = 200
    assert [int(f.max()) for f, _ in kept] == [1, 2, 1, 3]
    assert all(f.base is None for f, _ in kept)
    assert all(f.shape == (4, 4, 3) for f, _ in kept)


# Plan C7 test 4: bounded, and no poll: the wait inside the grab is the only pacing.

def test_a_burst_on_a_still_screen_ends_within_one_wait_and_never_polls(rig):
    wrapper, stand_in = rig(after=None, wait_s=0.02)
    start = time.perf_counter()
    assert run_burst(wrapper, REGION, 0.2) == []
    assert 0.2 <= time.perf_counter() - start < 0.3  # it lasts its duration, and ends within one wait after it
    calls = sorted(stand_in.calls, key=lambda c: c[1])
    assert len(calls) <= 16  # about 10 grabs of 20 ms in 0.2 s
    # No poll, bounded from below: the grabs follow each other with next to nothing between them, so nearly all the
    # burst's time is inside the stand-in's wait. A sleep of the burst's own after a None leaves a gap on every call
    # (a 10 ms one: two thirds of the time inside, a 50 ms one: under a third). A count of calls would be slower
    # under load (about 4 on a PC running twice as many busy loops as it has cores); this share does not move.
    inside = sum(end - begin for _, begin, end in calls)
    assert inside >= 0.85 * (calls[-1][2] - calls[0][1])
    assert not wrapper.lock.locked()


# Plan C7 test 5: a grab that raises in the middle of a burst.

def test_a_grab_error_inside_a_burst_propagates_and_frees_the_lock(rig):
    picture = frame(7)
    wrapper, _ = rig([(frame(1), 1), ValueError("region gone"), (picture, 3)], wait_s=0.001)
    with pytest.raises(ValueError, match="region gone"):
        wrapper.burst_frame(REGION, 1.0)
    assert not wrapper.lock.locked()
    assert wrapper.grab_frame() is picture


def test_a_grab_error_in_grab_stamped_propagates_and_frees_the_lock(rig):
    wrapper, _ = rig([ValueError("region outside the output")])  # what a bad region gives, before any wait
    with pytest.raises(ValueError, match="outside"):
        wrapper.grab_stamped(REGION)
    assert not wrapper.lock.locked()


# Plan C7 test 6: one wrapper per monitor.

def test_get_camera_keeps_one_wrapper_per_monitor(monkeypatch):
    made = []

    def fake_create(**kwargs):
        made.append(kwargs)
        return object()

    monkeypatch.setattr(camera_mod.bettercam, "create", fake_create)
    monkeypatch.setattr(camera_mod, "_cameras", {})
    first = camera_mod.get_camera(0, 1)
    assert camera_mod.get_camera(0, 1) is first
    assert camera_mod.get_camera() is first
    assert made == [{"device_idx": 0, "output_idx": 1, "output_color": "BGR"}]
    other = camera_mod.get_camera(0, 0)
    assert other is not first
    assert other.lock is not first.lock
    assert made[1:] == [{"device_idx": 0, "output_idx": 0, "output_color": "BGR"}]


# Plan C7 tests 7 and 8: the capture loop and `start_capture` take the camera.

class Sentinel(Exception):
    """Raised by the fake camera's first grab: it ends the loop and shows that the camera passed in is the one used."""


def test_the_capture_loop_uses_the_camera_it_is_given(monkeypatch):
    def no_get_camera(*_args, **_kwargs):
        raise AssertionError("get_camera must not be called when a camera is passed")

    class FakeCamera:
        def grab_frame(self, region_of_interest=None):
            raise Sentinel  # the loop's first grab: the whole-screen search

        def grab_stamped(self, region_of_interest=None):
            raise AssertionError("the loop searches the whole screen before any minimap grab")

    monkeypatch.setattr(vision_mod, "get_camera", no_get_camera)  # the name vision.py looks it up by
    shared = runtime.SharedFrame()
    with pytest.raises(Sentinel):
        vision_mod.capture_and_process_minimap(shared, camera=FakeCamera())


def test_start_capture_passes_the_camera_only_when_given_one(monkeypatch):
    """`start_capture` runs the capture with its restarts (H156) and hands the camera on as `camera=` only when given one
    (INT1: the rune run's capture restarts too)."""
    calls = []
    monkeypatch.setattr(vision_mod, "capture_with_restarts", lambda *args, **kwargs: calls.append((args, kwargs)))
    shared, cam = runtime.SharedFrame(), object()
    for args in ((shared,), (shared, cam)):
        thread = runtime.start_capture(*args)
        thread.join(timeout=5)  # one at a time, so the calls come in this order
        assert not thread.is_alive() and thread.daemon and thread.name == "minimap-capture"
    assert calls == [((shared,), {}), ((shared,), {"camera": cam})]


# INT1: the capture's restart (H156) makes a new camera inside the one shared wrapper (`CameraWrapper.renew`).

class EndLoop(BaseException):
    """Ends `capture_with_restarts` from a fake loop: a `BaseException` passes the supervisor, as Ctrl+C does."""


class NumberedCam:
    """A stand-in bettercam camera: a number, and `__del__` notes its release (bettercam's `__del__` calls `release`)."""

    def __init__(self, n, released):
        self.n, self._released = n, released

    def __del__(self):
        self._released.append(self.n)


@pytest.fixture
def factory(monkeypatch):
    """`bettercam.create` as bettercam 1.0.0 behaves (`bettercam/__init__.py:22`, :57-68): the live camera for the same
    device and output comes back while it is alive (a `WeakValueDictionary`), else a new one. `get_camera`'s table
    starts empty, and the patched grab answers `(frame, n)` and notes only the number of the camera it was given, so
    the test keeps no camera alive."""
    got = SimpleNamespace(made=[], released=[], grabbed=[])
    live, numbers = weakref.WeakValueDictionary(), itertools.count(1)

    def create(**kwargs):
        key = (kwargs["device_idx"], kwargs["output_idx"])
        cam = live.get(key)
        if cam is None:
            cam = live[key] = NumberedCam(next(numbers), got.released)
        got.made.append((cam.n, list(got.released)))  # the camera handed out, and those released before it
        return cam

    def grab(cam, region=None):
        got.grabbed.append(cam.n)
        return frame(cam.n), cam.n

    monkeypatch.setattr(camera_mod, "_cameras", {})
    monkeypatch.setattr(camera_mod.bettercam, "create", create)
    monkeypatch.setattr(camera_mod.frame_wait, "grab_new_frame_stamped", grab)
    return got


def test_renew_drops_the_old_camera_before_it_makes_the_new_one(factory):
    wrapper = camera_mod.get_camera(0, 1)
    assert wrapper.grab_stamped()[1] == 1
    wrapper.renew()
    assert camera_mod.get_camera(0, 1) is wrapper  # the same wrapper, so the same lock, for every holder
    assert factory.made == [(1, []), (2, [1])]  # camera 1 was released before camera 2 was made, so 2 is new
    assert wrapper.grab_stamped()[1] == 2
    assert wrapper.burst_frame(REGION, 0.01)[0][1] == 2
    assert not wrapper.lock.locked()


def test_renew_waits_for_a_burst_in_flight(rig):
    """A rune burst holds the lock (rune plan R5); a restart's `renew` waits for it to end, the burst's frames all come
    from the old camera, and the next grab uses the new one."""
    old, new = NumberedCam(1, []), NumberedCam(2, [])
    wrapper, stand_in = rig(after=lambda: (frame(1), 1), wait_s=0.01)
    wrapper._cam, made_at = old, []

    def make():
        made_at.append(time.perf_counter())
        return new

    wrapper._make = make
    burst = BurstThread(wrapper, REGION, 0.2)
    burst.start()
    assert stand_in.started.wait(2)
    wrapper.renew()
    assert burst.result()
    in_burst = len(stand_in.args)
    assert {cam for cam, _ in stand_in.args} == {old}
    assert max(end for _, _, end in stand_in.calls) <= made_at[0]  # every grab of the old camera ended before the swap
    wrapper.grab_stamped(REGION)
    assert stand_in.args[in_burst:] == [(new, REGION)]


def test_a_failed_renew_fails_every_grab_until_the_next_renew(factory, monkeypatch):
    from src.rune_solver.runtime import CameraFrameSource

    wrapper = camera_mod.get_camera(0, 1)
    good_make = wrapper._make

    def broken_make():
        raise OSError("no output")

    wrapper._make = broken_make
    with pytest.raises(OSError, match="no output"):
        wrapper.renew()
    with pytest.raises(OSError, match=camera_mod.NO_CAMERA_TEXT):
        wrapper.grab_stamped()
    with pytest.raises(OSError, match=camera_mod.NO_CAMERA_TEXT):
        wrapper.burst_frame(REGION, 0.01)
    failed = CameraFrameSource(wrapper).full_frame()  # the rune side: a failed grab is a Failure, never a raise
    assert not is_successful(failed) and camera_mod.NO_CAMERA_TEXT in failed.failure()
    assert not wrapper.lock.locked()
    wrapper._make = good_make
    wrapper.renew()
    assert wrapper.grab_stamped()[1] == 2 and factory.released == [1]


def test_a_rune_grab_after_a_capture_restart_uses_the_new_camera(factory, monkeypatch):
    """The rune run's wiring (`run.py`: one `get_camera` wrapper, handed to the capture and to `CameraFrameSource`):
    the capture loop breaks once, `capture_with_restarts` starts it again, and a grab the rune side makes from its own
    thread after the restart comes from camera 2, the old camera released first."""
    from src.rune_solver.runtime import CameraFrameSource

    wrapper = camera_mod.get_camera(0, 1)
    rune_side = CameraFrameSource(wrapper)
    tries, rune_got = [], []

    def fake_loop(shared, tracker, camera):
        assert camera is wrapper
        tries.append(camera.grab_frame()[0, 0, 0])  # the loop's whole-screen search, from the camera's number
        if len(tries) == 1:
            raise ValueError("Invalid Region")  # a break: the supervisor starts the loop again
        rune = threading.Thread(target=lambda: rune_got.append(rune_side.full_frame()), daemon=True)
        rune.start()
        rune.join(5)
        raise EndLoop

    monkeypatch.setattr(vision_mod, "capture_and_process_minimap", fake_loop)
    with pytest.raises(EndLoop):
        vision_mod.capture_with_restarts(runtime.SharedFrame(), say=lambda _line: None, camera=wrapper)
    assert tries == [1, 2]
    assert factory.made == [(1, []), (2, [1])]
    (got,) = rune_got
    assert is_successful(got) and got.unwrap()[1] == 2
    assert factory.grabbed == [1, 2, 2]


# INT1R's minors: the old camera handed back (M1), a half-rebuilt camera (M2), the first camera failing (M3, M4).

def test_renew_refuses_the_old_camera_when_another_thread_still_holds_it(factory, monkeypatch):
    """A rune grab that failed on the same broken camera holds it in its traceback while the capture renews, so
    `bettercam.create` hands the old one back. `renew` lets it go and raises, and no grab reaches it again."""
    def broken_grab(cam, region=None):
        raise ValueError(f"camera {cam.n} is broken")

    good_grab = camera_mod.frame_wait.grab_new_frame_stamped
    wrapper = camera_mod.get_camera(0, 1)
    monkeypatch.setattr(camera_mod.frame_wait, "grab_new_frame_stamped", broken_grab)
    with pytest.raises(ValueError, match="camera 1 is broken") as rune_side:  # it keeps the traceback, so camera 1
        wrapper.grab_stamped()
    monkeypatch.setattr(camera_mod.frame_wait, "grab_new_frame_stamped", good_grab)
    with pytest.raises(OSError, match=camera_mod.OLD_CAMERA_TEXT) as refused:
        wrapper.renew()
    with pytest.raises(OSError, match=camera_mod.NO_CAMERA_TEXT):
        wrapper.grab_stamped()
    assert factory.released == [] and factory.grabbed == [] and not wrapper.lock.locked()
    del rune_side  # the rune thread's handler ends; `refused` is kept: the refusal itself must hold no camera
    assert factory.released == [1]
    wrapper.renew()
    assert wrapper.grab_stamped()[1] == 2
    assert factory.made == [(1, []), (1, []), (2, [1])]
    assert refused.type is OSError


def test_the_old_camera_stays_refused_until_a_different_one_is_made(factory):
    """INT2R m1: the holder still has the old camera at the second `renew` and at an `ensure`, when the wrapper holds none.
    Each refuses it; when the holder lets go, the next try makes a new camera, and that one can be renewed in turn."""
    wrapper = camera_mod.get_camera(0, 1)
    holder = [wrapper._cam]
    for again in (wrapper.renew, wrapper.renew, wrapper.ensure):
        with pytest.raises(OSError, match=camera_mod.OLD_CAMERA_TEXT):
            again()
        with pytest.raises(OSError, match=camera_mod.NO_CAMERA_TEXT):
            wrapper.grab_stamped()
    holder.clear()
    wrapper.ensure()
    assert wrapper.grab_stamped()[1] == 2
    wrapper.renew()
    assert wrapper.grab_stamped()[1] == 3 and factory.released == [1, 2] and factory.grabbed == [2, 3]


def test_a_grab_on_a_half_rebuilt_camera_is_a_failure(monkeypatch):
    """bettercam's rebuild after a lost output dropped the duplicator and then broke: until the capture renews the camera
    a grab is an `OSError`, so the rune side gets a `Failure`, not an AttributeError that ends the run. The real
    `frame_wait` grab runs here, on a camera that has only what it reads first."""
    from src.rune_solver.runtime import CameraFrameSource

    half = SimpleNamespace(_duplicator=SimpleNamespace(duplicator=None), region=(0, 0, 100, 100),
                           _validate_region=lambda region: None)
    wrapper = camera_mod.CameraWrapper(half)
    rune_side = CameraFrameSource(wrapper)
    for got in (rune_side.full_frame(), rune_side.burst(REGION, 0.01)):
        assert not is_successful(got) and camera_mod.NO_CAMERA_TEXT in got.failure()
    assert not wrapper.lock.locked()


@pytest.mark.parametrize("rune_run", [True, False], ids=["the rune run's camera", "no camera given"])
def test_a_first_camera_that_cannot_be_made_gets_the_captures_tries(factory, monkeypatch, rune_run):
    """`bettercam.create` refuses twice: nothing raises on the caller's thread, each refusal is a break of the capture
    thread, and the third try makes one camera, not one to throw away and one to keep."""
    from src.rune_solver import run

    good_create, refusals, said, caller = camera_mod.bettercam.create, [], [], threading.get_ident()

    def create(**kwargs):
        if len(refusals) < 2:
            refusals.append(threading.get_ident())
            raise OSError("DuplicateOutput refused")
        return good_create(**kwargs)

    def fake_loop(shared, tracker, camera):
        camera.grab_frame()
        raise EndLoop

    def capture():
        try:
            vision_mod.capture_with_restarts(runtime.SharedFrame(), said.append, camera)
        except EndLoop:
            said.append("the loop ran")

    monkeypatch.setattr("src.vision.capture_restart.RESTART_WAITS_S", (0.0, 0.0, 0.0, 0.0))
    monkeypatch.setattr(camera_mod.bettercam, "create", create)
    monkeypatch.setattr(vision_mod, "capture_and_process_minimap", fake_loop)
    camera = run._make_camera() if rune_run else None
    thread = threading.Thread(target=capture, daemon=True)
    thread.start()
    thread.join(5)
    assert said[-1] == "the loop ran"
    assert len(refusals) == 2 and caller not in refusals
    assert factory.made == [(1, [])] and factory.grabbed == [1]


def test_two_threads_that_ask_first_make_one_camera(factory, monkeypatch):
    """`ensure` looks and makes under the camera's lock, so the second thread waits and finds the first one's camera."""
    good_create, both = camera_mod.bettercam.create, threading.Barrier(2)

    def slow_create(**kwargs):
        time.sleep(0.05)  # bettercam's own create sleeps 0.1 s
        return good_create(**kwargs)

    def ask():
        both.wait(5)
        got.append(camera_mod.get_camera(0, 1))

    monkeypatch.setattr(camera_mod.bettercam, "create", slow_create)
    got, threads = [], [threading.Thread(target=ask, daemon=True) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(5)
    assert len(got) == 2 and got[0] is got[1]
    assert factory.made == [(1, [])]
