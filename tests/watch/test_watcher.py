"""The watcher thread (src/watch/watcher.py, Feature D plan Task 5).

A fake frame holder with a real `threading.Lock`, a fake `find` that returns scripted dots and a fake clock (ns). Tests
drive `step()` directly unless they say "thread". Those start the real thread with `TickingHolder`, whose every read is a
new frame 100 ms after the last on its own fake clock, so the watcher's schedule is never early and never sleeps; they
wait on `threading.Event`s with a bound that a passing test never reaches.
"""

import threading
from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest

from src.watch import dots
from src.watch.dots import Dot
from src.watch.presence import Presence, PresenceEvent
from src.watch.watcher import WATCH_FPS, Watcher

S = 1_000_000_000
STEP = S // 10  # one frame every 100 ms
WAIT_S = 5.0  # the most a test waits for a thread to reach a point

STRANGER = Dot("stranger", 40.0, 30.0, 7, 8, 50)
PARTY = Dot("party", 60.0, 30.0, 7, 8, 50)


def new_frame() -> np.ndarray:
    """A new array each call: equal content, a different object (the capture thread assigns a new array per frame)."""
    return np.zeros((8, 8, 3), np.uint8)


class Holder:
    """`SharedInfo`'s two names: a real lock and the frame reference."""

    def __init__(self, frame: np.ndarray | None = None) -> None:
        self.minimap_frame_lock = threading.Lock()
        self.minimap_frame = frame


class TickingHolder:
    """Like the capture thread at 10 frames a second, on a fake clock: every read of `minimap_frame` is a new frame,
    100 ms after the last. `clock` reads that time. After `MAX_READS` reads the frame and the clock stop (the same
    frame, the same time), so a thread that a broken `close` left running waits between polls instead of spinning: the
    test fails in seconds rather than hanging the run."""

    MAX_READS = 10_000  # far more than any test needs

    def __init__(self) -> None:
        self.minimap_frame_lock = threading.Lock()
        self.reads = 0
        self._frame = new_frame()

    @property
    def minimap_frame(self) -> np.ndarray:
        if self.reads < self.MAX_READS:
            self.reads += 1
            self._frame = new_frame()
        return self._frame

    def clock(self) -> int:
        return self.reads * STEP


class Clock:
    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


class Find:
    """A fake finder: `dots_for(i)` gives the dots of the i-th call (from 0); it keeps every frame it was given."""

    def __init__(self, dots_for: Callable[[int], list[Dot]]) -> None:
        self.dots_for = dots_for
        self.frames: list[np.ndarray] = []

    def __call__(self, frame: np.ndarray) -> list[Dot]:
        self.frames.append(frame)
        return list(self.dots_for(len(self.frames) - 1))


class Calls:
    """The `on_event` and `on_error` calls."""

    def __init__(self) -> None:
        self.events: list[PresenceEvent] = []
        self.errors: list[tuple[str, bool]] = []

    def on_event(self, event: PresenceEvent) -> None:
        self.events.append(event)

    def on_error(self, reason: str, stopped: bool) -> None:
        self.errors.append((reason, stopped))


def make(holder: object, find: Callable[[np.ndarray], list[Dot]], clock: Callable[[], int],
         calls: Calls, presence: Presence | None = None) -> Watcher:
    return Watcher(holder, on_event=calls.on_event, on_error=calls.on_error, find=find, clock=clock, presence=presence)


def step_new_frames(w: Watcher, holder: Holder, clock: Clock, ticks: range) -> list[PresenceEvent]:
    """One step per tick, each on a new frame at tick x 100 ms; the events `step` returned."""
    returned: list[PresenceEvent] = []
    for k in ticks:
        holder.minimap_frame = new_frame()
        clock.now = k * STEP
        event = w.step()
        if event is not None:
            returned.append(event)
    return returned


def watch_threads() -> set[threading.Thread]:
    return {t for t in threading.enumerate() if t.name == "watch"}


def test_joined_after_two_seconds_of_new_frames():
    holder, clock, calls = Holder(), Clock(), Calls()
    find = Find(lambda i: [STRANGER])
    w = make(holder, find, clock, calls)
    returned = step_new_frames(w, holder, clock, range(21))  # t = 0.0 .. 2.0 s; equal frames, each a new object
    assert [(e.kind, e.t_ns, e.dots) for e in calls.events] == [("joined", 20 * STEP, (STRANGER,))]
    assert returned == calls.events
    assert len(find.frames) == 21
    assert calls.errors == []


def test_the_same_frame_object_is_fed_once():
    frame = new_frame()
    holder, clock, calls = Holder(frame), Clock(), Calls()
    find = Find(lambda i: [STRANGER])
    w = make(holder, find, clock, calls)
    for k in range(31):  # the holder keeps one array for 3 s (the minimap lost: no new frame)
        clock.now = k * STEP
        assert w.step() is None
    assert len(find.frames) == 1
    assert find.frames[0] is frame  # the reference itself, not a copy
    assert calls.events == [] and calls.errors == []


def test_no_frame_yet_is_quiet():
    holder, clock, calls = Holder(None), Clock(), Calls()
    find = Find(lambda i: [STRANGER])
    w = make(holder, find, clock, calls)
    for k in range(30):
        clock.now = k * STEP
        assert w.step() is None
    assert find.frames == []
    assert calls.events == [] and calls.errors == []


@pytest.mark.parametrize("holder", [
    object(),
    SimpleNamespace(minimap_frame_lock=threading.Lock()),
    SimpleNamespace(minimap_frame=None),
], ids=["nothing", "no frame name", "no lock"])
def test_a_holder_without_the_lock_reports_once(holder: object):
    calls = Calls()
    find = Find(lambda i: [STRANGER])
    clock_threads: list[threading.Thread] = []

    def clock() -> int:
        clock_threads.append(threading.current_thread())  # a started thread reads the clock first of all
        return 0

    w = make(holder, find, clock, calls)
    before = watch_threads()
    w.start()
    w.start()
    assert calls.errors == [("no minimap picture", True)]
    assert watch_threads() == before  # no thread
    assert w.step() is None
    w.close()
    assert calls.errors == [("no minimap picture", True)]
    assert clock_threads == []  # no thread ever ran
    assert find.frames == [] and calls.events == []


def test_a_raising_finder_reports_once_and_stops_watching():
    holder = TickingHolder()
    reported = threading.Event()
    threads: list[threading.Thread] = []
    errors: list[tuple[str, bool]] = []

    def find(frame: np.ndarray) -> list[Dot]:
        threads.append(threading.current_thread())
        raise RuntimeError("bad frame")

    def on_error(reason: str, stopped: bool) -> None:
        errors.append((reason, stopped))
        reported.set()

    w = Watcher(holder, on_event=lambda e: None, on_error=on_error, find=find, clock=holder.clock)
    try:
        w.start()
        assert reported.wait(WAIT_S)
        thread = threads[0]
        thread.join(WAIT_S)
        assert not thread.is_alive()  # the thread ended by itself, before any close
        assert thread.name == "watch" and thread.daemon
        assert errors == [("RuntimeError: bad frame", True)]
        assert len(threads) == 1  # no poll after the failure
        assert w.step() is None
        assert len(threads) == 1
    finally:
        w.close()  # a thread left running would spin through the rest of the run
    assert errors == [("RuntimeError: bad frame", True)]


@pytest.mark.parametrize("raising_read", [1, 2, 3, 4], ids=["at start", "frame time", "wait", "late"])
def test_a_raising_clock_reports_once_and_stops_watching(raising_read: int):
    # The thread reads the clock at its start (1), for a new frame's time (2), for the wait to the next poll (3) and,
    # running late, to schedule the next poll (4). This clock moves 100 ms a read, so the first poll is late and every
    # read happens; the one numbered `raising_read` raises.
    holder = TickingHolder()
    started = threading.Event()
    threads: list[threading.Thread] = []
    clock_reads = [0]
    calls = Calls()
    find = Find(lambda i: [])

    def clock() -> int:
        clock_reads[0] += 1
        if clock_reads[0] == 1:
            threads.append(threading.current_thread())
            started.set()
        if clock_reads[0] == raising_read:
            raise RuntimeError("clock broke")
        return clock_reads[0] * STEP

    polls = 0 if raising_read == 1 else 1
    w = make(holder, find, clock, calls)
    try:
        w.start()
        assert started.wait(WAIT_S)
        threads[0].join(WAIT_S)
        assert not threads[0].is_alive()  # the thread ended by itself, before any close
        # Watching has ended, not only the thread (PD199-R7 m1): a failure that reports without ending it would let
        # `step` poll again here. Before `close`, which would end watching itself.
        assert w.step() is None
        assert holder.reads == 1 + polls  # `start` reads the frame once to check the holder; no poll after the failure
    finally:
        w.close()
    assert calls.errors == [("RuntimeError: clock broke", True)]
    assert holder.reads == 1 + polls
    assert len(find.frames) == (1 if raising_read >= 3 else 0)
    assert w.step() is None
    w.start()  # watching has ended: no poll, no thread
    assert holder.reads == 1 + polls
    assert calls.errors == [("RuntimeError: clock broke", True)]


def test_a_raising_on_event_is_reported_and_watching_goes_on():
    holder = TickingHolder()
    enough = threading.Event()
    threads: list[threading.Thread] = []
    attempted: list[str] = []
    calls = Calls()

    def find(frame: np.ndarray) -> list[Dot]:
        threads.append(threading.current_thread())
        if len(threads) >= 200:  # well past "left" (poll 42)
            enough.set()
        return [STRANGER] if len(threads) <= 21 else []  # joined at poll 21 (t 2.1 s), left at poll 42 (t 4.2 s)

    def on_event(event: PresenceEvent) -> None:
        attempted.append(event.kind)
        raise ValueError("sink full")

    w = Watcher(holder, on_event=on_event, on_error=calls.on_error, find=find, clock=holder.clock)
    try:
        w.start()
        assert enough.wait(WAIT_S)
    finally:
        w.close()
    assert not threads[0].is_alive()
    assert attempted == ["joined", "left"]  # both delivered, both raised
    assert calls.errors == [("ValueError: sink full", False)]  # the first failure only, and watching went on


def test_find_runs_outside_the_lock():
    holder, calls = Holder(), Calls()
    now = [0]

    def lock_is_free() -> bool:
        if holder.minimap_frame_lock.acquire(blocking=False):
            holder.minimap_frame_lock.release()
            return True
        return False

    free_in_find: list[bool] = []
    free_in_clock: list[bool] = []

    def find(frame: np.ndarray) -> list[Dot]:
        free_in_find.append(lock_is_free())
        return [STRANGER]

    def clock() -> int:
        free_in_clock.append(lock_is_free())
        return now[0]

    w = make(holder, find, clock, calls)
    for k in range(3):
        holder.minimap_frame = new_frame()
        now[0] = k * STEP
        w.step()
    assert free_in_find == [True, True, True]
    assert free_in_clock and all(free_in_clock)  # the frame's time is read after the lock is released


def test_close_ends_the_thread_and_is_idempotent():
    calls = Calls()
    seen: list[threading.Thread] = []
    polled = threading.Event()

    def clock() -> int:
        seen.append(threading.current_thread())
        polled.set()
        return 0  # never late: the thread waits between polls, and close wakes it

    w = make(Holder(None), Find(lambda i: []), clock, calls)
    try:
        w.start()
        w.start()  # no second thread
        assert polled.wait(WAIT_S)
        thread = seen[0]
        assert thread.name == "watch" and thread.daemon
    finally:
        w.close()
    w.close()
    assert not thread.is_alive()
    assert set(seen) == {thread}
    assert calls.events == [] and calls.errors == []


def test_left_is_reported():
    holder, clock, calls = Holder(), Clock(), Calls()
    w = make(holder, Find(lambda i: [STRANGER] if i <= 20 else []), clock, calls)
    step_new_frames(w, holder, clock, range(46))  # dots 0.0-2.0 s, none from 2.1 s
    assert [(e.kind, e.t_ns, e.dots) for e in calls.events] == [("joined", 20 * STEP, (STRANGER,)),
                                                                 ("left", 41 * STEP, ())]
    assert calls.errors == []


@pytest.mark.parametrize("counted_classes, joins", [
    (frozenset({"stranger"}), False),  # COUNTED patched to strangers only: a party dot does not count
    (frozenset({"stranger", "party"}), True),  # the default (H124)
], ids=["strangers only", "both"])
def test_the_watcher_counts_with_COUNTED_as_it_is_when_it_runs(monkeypatch: pytest.MonkeyPatch,
                                                               counted_classes: frozenset[str], joins: bool):
    holder, clock, calls = Holder(), Clock(), Calls()
    w = make(holder, Find(lambda i: [PARTY]), clock, calls)
    monkeypatch.setattr(dots, "COUNTED", counted_classes)  # after the watcher was made
    step_new_frames(w, holder, clock, range(21))
    assert [e.kind for e in calls.events] == (["joined"] if joins else [])


def test_the_default_counts_strangers_and_party_members():
    # H124: no `count_party` given: avoid anyone, a lone stranger and a lone party member each make "joined".
    for only in ([STRANGER], [PARTY]):
        holder, clock, calls = Holder(), Clock(), Calls()
        w = make(holder, Find(lambda i, only=only: only), clock, calls)
        step_new_frames(w, holder, clock, range(21))
        assert [(e.kind, e.dots) for e in calls.events] == [("joined", tuple(only))]


@pytest.mark.parametrize("count_party, joins", [(True, True), (False, False)], ids=["party counted", "party off"])
def test_count_party_decides_whether_a_party_dot_counts(count_party: bool, joins: bool):
    holder, clock, calls = Holder(), Clock(), Calls()
    w = Watcher(holder, on_event=calls.on_event, on_error=calls.on_error, find=Find(lambda i: [PARTY]), clock=clock,
                count_party=count_party)
    step_new_frames(w, holder, clock, range(21))
    assert [e.kind for e in calls.events] == (["joined"] if joins else [])


def test_with_party_off_a_stranger_still_counts_beside_a_party_member():
    holder, clock, calls = Holder(), Clock(), Calls()
    w = Watcher(holder, on_event=calls.on_event, on_error=calls.on_error, find=Find(lambda i: [PARTY, STRANGER]),
                clock=clock, count_party=False)
    step_new_frames(w, holder, clock, range(21))
    assert [(e.kind, e.dots) for e in calls.events] == [("joined", (STRANGER,))]  # the party dot is not reported


OWN_RGB = (226, 206, 48)  # Helix's own dot, a solid 6x6 core
DIAMOND_PART_RGB = (230, 172, 24)  # frame_000400.png: the party-range part of the orange diamond the own dot leaves
PARTY_CORE_RGB = (210, 146, 44)


def own_dot_frame(with_party_member: bool = False) -> np.ndarray:
    img = np.empty((90, 120, 3), np.uint8)
    img[:] = (20, 24, 30)
    img[30:36, 30:36] = OWN_RGB
    img[30:38, 36:40] = DIAMOND_PART_RGB  # 4x8, against the own dot (the shape that fills 1,821 of 2,044 real frames)
    if with_party_member:
        img[57:72, 77:92] = (190, 190, 190)  # an orange dot far from the own dot: its grey ring,
        img[59:70, 79:90] = (95, 95, 95)  # its dark outline
        img[60:69, 80:89] = PARTY_CORE_RGB  # and its 9x9 core
    return img


def test_the_own_dot_never_counts_with_party_members_counted():
    # H124 binding condition (PD196-ADJ concern 1): the real finder, the defaults, 4 s of new frames showing only the
    # own dot and its diamond: no "joined". The same frames with a real party member in them do join, so a pass is
    # not the watcher being blind to orange.
    for member, joins in ((False, False), (True, True)):
        holder, clock, calls = Holder(), Clock(), Calls()
        w = Watcher(holder, on_event=calls.on_event, on_error=calls.on_error, clock=clock)
        for k in range(41):
            holder.minimap_frame = own_dot_frame(member)
            clock.now = k * STEP
            w.step()
        assert [(e.kind, [d.cls for d in e.dots]) for e in calls.events] == ([("joined", ["party"])] if joins else [])
        assert calls.errors == []


def test_the_presence_given_is_the_one_fed():
    holder, clock, calls = Holder(), Clock(), Calls()
    w = make(holder, Find(lambda i: [STRANGER]), clock, calls, presence=Presence(join_s=1.0))
    step_new_frames(w, holder, clock, range(11))
    assert [(e.kind, e.t_ns) for e in calls.events] == [("joined", 10 * STEP)]


def test_a_closed_watcher_starts_nothing():
    calls = Calls()
    clock_threads: list[threading.Thread] = []

    def clock() -> int:
        clock_threads.append(threading.current_thread())
        return 0

    w = make(Holder(new_frame()), Find(lambda i: [STRANGER]), clock, calls)
    before = watch_threads()
    w.close()
    w.start()
    assert watch_threads() == before
    assert w.step() is None
    assert clock_threads == [] and calls.errors == []


def test_watch_fps_is_ten():
    assert WATCH_FPS == 10.0


class StillHolder(TickingHolder):
    """The minimap is lost: the clock goes on, the frame stays the same object."""

    @property
    def minimap_frame(self) -> np.ndarray:
        self.reads = min(self.reads + 1, self.MAX_READS)
        return self._frame


def run_with_beat(holder: TickingHolder, find: Find, beat: Callable[[], None], calls: Calls,
                  until: Callable[[], bool]) -> None:
    """Runs the real thread until `until()`, then closes it; fails when that takes longer than `WAIT_S`."""
    polled = threading.Event()

    def clock() -> int:
        if until():
            polled.set()
        return holder.clock()

    w = Watcher(holder, on_event=calls.on_event, on_error=calls.on_error, find=find, clock=clock, beat=beat)
    try:
        w.start()
        if not polled.wait(WAIT_S):
            assert until()  # the thread ended by itself and reads no clock any more
    finally:
        w.close()


def test_beat_comes_with_every_poll_also_without_new_pictures():
    """Else a minimap that is covered for 3 s ends a farm run with "the watch does not answer"."""
    beats: list[int] = []
    find = Find(lambda i: [])
    run_with_beat(holder := StillHolder(), find, lambda: beats.append(holder.reads), Calls(), lambda: len(beats) >= 20)
    assert len(find.frames) == 1  # one picture, looked at once
    assert beats[:20] == list(range(2, 22))  # `start` reads the holder once itself; then one beat per poll


def test_a_beat_that_raises_ends_watching():
    calls = Calls()

    def beat() -> None:
        raise RuntimeError("no monitor")

    run_with_beat(TickingHolder(), Find(lambda i: []), beat, calls, lambda: bool(calls.errors))
    assert calls.errors == [("RuntimeError: no monitor", True)]


def test_no_beat_once_watching_has_ended():
    """A watch that is dead must fall silent, or the run goes on with nobody looking for players."""
    calls = Calls()
    beats: list[int] = []

    def dots_for(i: int) -> list[Dot]:
        if i == 3:
            raise ValueError("bad picture")
        return []

    run_with_beat(TickingHolder(), Find(dots_for), lambda: beats.append(1), calls, lambda: bool(calls.errors))
    assert calls.errors == [("ValueError: bad picture", True)]
    assert len(beats) == 3
