"""The guard that lets go of all keys after a stop while no walker does it (`ReleaseGuard`, src/farm/extras.py,
DES-B2b 2.3). Real threads and the real clock: the threads are the subject."""

import threading
import time

import pytest

from src.farm import extras
from src.farm.extras import ReleaseGuard

WAIT_S = 5.0  # only a broken guard waits this long


class Keys:
    """The board's `release_all`. Counts and stamps the calls; `hang()` makes the calls from now on wait until `let_go`."""

    def __init__(self) -> None:
        self.stamps: list[float] = []
        self.threads: list[threading.Thread] = []
        self.let_go = threading.Event()
        self.let_go.set()
        self._news = threading.Condition()

    def release_all(self) -> None:
        with self._news:
            self.stamps.append(time.perf_counter())
            self.threads.append(threading.current_thread())
            self._news.notify_all()
        assert self.let_go.wait(WAIT_S)

    def hang(self) -> None:
        self.let_go.clear()

    def wait_for(self, calls: int) -> bool:
        with self._news:
            return self._news.wait_for(lambda: len(self.stamps) >= calls, WAIT_S)


def guard_for(keys: Keys, log: list[str] | None = None, period_s: float = 0.005) -> ReleaseGuard:
    return ReleaseGuard(keys.release_all, (log if log is not None else []).append, period_s)


@pytest.mark.alone
def test_first_release_within_20_ms_of_stop():
    late = []
    for _ in range(5):  # the best of five: a busy PC may hold up one, a wait before the first release holds up all
        keys = Keys()
        guard = guard_for(keys, period_s=0.05)
        with guard:
            assert keys.stamps == []  # no stop, no release: it would cut a move that is allowed
            asked = time.perf_counter()
            guard.stop()
            assert keys.wait_for(1)
        late.append(keys.stamps[0] - asked)
    assert min(late) < 0.020


def test_repeats_until_the_phase_ends():
    # a key that InputLayer sends after its reaction wait goes down after the first release: only a later one lets it go
    keys = Keys()
    guard = guard_for(keys)
    with guard:
        guard.stop()
        assert keys.wait_for(4)
        guard.stop()  # the session calls on_stop every time a stop is asked for: still one thread
        assert keys.wait_for(8)
    sent = len(keys.stamps)
    assert len(set(keys.threads)) == 1 and not keys.threads[0].is_alive()
    time.sleep(0.03)
    assert len(keys.stamps) == sent


@pytest.mark.parametrize("phase_before", [False, True])
def test_stop_before_the_phase_releases_at_its_start(phase_before):
    # the stop comes between `ready()` and `body()`: the body runs all the same, and its keys must go up
    keys = Keys()
    guard = guard_for(keys)
    if phase_before:
        with guard:
            pass
    guard.stop()
    time.sleep(0.03)
    assert keys.stamps == []  # between the phases nobody sends
    with guard:
        assert keys.wait_for(3)


@pytest.mark.alone
def test_stop_returns_at_once_while_a_release_hangs():
    # a Bluetooth write may hang for 0.8 s, and `walker.stop_now` comes after `on_stop`
    keys = Keys()
    keys.hang()
    guard = guard_for(keys)
    took = []
    with guard:
        for _ in range(5):
            asked = time.perf_counter()
            guard.stop()
            took.append(time.perf_counter() - asked)
            assert keys.wait_for(1)
        assert len(keys.stamps) == 1  # the first release has been hanging all the time
        keys.let_go.set()
    assert max(took) < 0.1  # a stop that waits for the release takes the whole hang


def test_second_phase_does_not_wake_the_first_thread(monkeypatch):
    # the first phase ends with its release still hanging: its thread must end when it comes back, not go on in phase two
    monkeypatch.setattr(extras, "_JOIN_S", 0.02)  # 1 s: how long leaving a phase waits for the thread
    keys = Keys()
    keys.hang()
    guard = guard_for(keys)
    with guard:
        guard.stop()
        assert keys.wait_for(1)
    first = keys.threads[0]
    assert first.is_alive()
    with guard:
        assert keys.wait_for(2)
        keys.let_go.set()
        first.join(WAIT_S)
        assert not first.is_alive() and keys.threads.count(first) == 1
        assert keys.wait_for(5)


@pytest.mark.parametrize("log_fails", [False, True])
def test_release_that_raises_goes_on(log_fails):
    keys, said = Keys(), []

    def release() -> None:
        keys.release_all()
        if len(keys.stamps) <= 3:
            raise OSError("no link")

    def log(text: str) -> None:
        said.append(text)
        if log_fails:
            raise ValueError("I/O operation on closed file")  # what `print` raises once the console is gone

    guard = ReleaseGuard(release, log, 0.005)
    with guard:
        guard.stop()
        assert keys.wait_for(5)
    assert said == ["releasing the keys failed: OSError: no link"]  # once, not at every try
