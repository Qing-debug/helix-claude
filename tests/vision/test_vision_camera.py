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

import pytest

if sys.platform != "win32":
    pytest.skip("bettercam and comtypes are Windows only", allow_module_level=True)

import numpy as np  # noqa: E402

import src.vision.camera as camera_mod  # noqa: E402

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
        burst = wrapper.burst_frame(REGION, 0.3)
        time.sleep(0.05)
    finally:
        stand_in.stop.set()
        loop.join(2.0)
    me = threading.get_ident()
    burst_calls = sorted((c for c in stand_in.calls if c[0] == me), key=lambda c: c[1])
    loop_calls = [c for c in stand_in.calls if c[0] != me]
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
            assert wrapper.burst_frame(REGION, 0.1) == []
            bursts.append((called, time.perf_counter()))
    finally:
        stand_in.stop.set()
        loop.join(2.0)
    me = threading.get_ident()
    calls = sorted(stand_in.calls, key=lambda c: c[1])
    assert not stand_in.overlap
    for called, returned in bursts:
        mine = [c for c in calls if c[0] == me and called <= c[1] <= returned]
        assert mine[0][1] - called < 0.15  # the burst's first grab: within one wait of the loop's
        last_end = mine[-1][2]
        loop_after = [c[1] for c in calls if c[0] != me and c[1] >= last_end]
        assert loop_after and loop_after[0] - last_end < 0.15  # the loop grabs again soon after the burst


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
    assert wrapper.burst_frame(REGION, 0.2) == []
    assert time.perf_counter() - start < 0.3
    assert len(stand_in.calls) <= 16
    assert not wrapper.lock.locked()


# Plan C7 test 5: a grab that raises in the middle of a burst.

def test_a_grab_error_inside_a_burst_propagates_and_frees_the_lock(rig):
    picture = frame(7)
    wrapper, _ = rig([(frame(1), 1), ValueError("region gone"), (picture, 3)], wait_s=0.001)
    with pytest.raises(ValueError, match="region gone"):
        wrapper.burst_frame(REGION, 1.0)
    assert not wrapper.lock.locked()
    assert wrapper.grab_frame() is picture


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
