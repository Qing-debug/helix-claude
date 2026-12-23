"""Tests for src.rune_solver.watch (plan task C14, build unit U14): `RuneWatch` looks for the rune icon on the shared
minimap frame about once a second, numbers the runes it sees and keeps the latest sighting, on a daemon thread.

`look()` is driven directly (no thread) unless the test is about the thread. The fakes are `rune_fakes.py`'s:
`FakeShared` (the frame and its lock), `FakeLocator` (scripted `locate_all` results) and `FakeClock`. Test 12 uses
one real `RuneLocator` on a synthetic icon built with its constructor (ruling RUNE221-PLAN-D3 = A; the icon is
test_spawn.py's design), so nothing here says anything about the real icon.

Tests 1-14 are the plan's numbered tests; 15-17 pin what the plan's text states but no numbered test does: `log=None`
prints to stderr, a move on the y axis counts as a move, and a look that is not a look (a frozen frame or a locator
failure) neither ends a run of multi-match looks nor counts as the previous look.

The tests after them, named without a number, are DES-B5a 2.6's watch rule "hidden is not gone": the character's dot
(`dot`) covers the icon while she stands on a rune, so a look without a match then says nothing about the rune.
"""
import inspect
import subprocess
import sys
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success
from rune_fakes import FakeClock, FakeLocator, FakeShared

from src.rune_solver.spawn import RuneLocator, RuneMatch
from src.rune_solver.watch import THREAD_NAME, RuneSighting, RuneWatch

REPO = Path(__file__).resolve().parents[2]
NONE = Success(())


def _at(x: int, y: int, score: float = 0.95) -> Success:
    """`locate_all`'s result for one rune at (x, y)."""
    return Success((RuneMatch((x, y), score),))


def _frame() -> np.ndarray:
    """A new frame object (the capture thread publishes a new array for every picture)."""
    return np.zeros((8, 8, 3), np.uint8)


class _CopyProbe(np.ndarray):
    """A frame whose `copy()` records whether `lock` was held at that moment (`Lock.locked()`: held by anyone, so it
    means "held by the watch" only while no other thread takes the lock, as `FakeShared.reads_locked`)."""

    lock: threading.Lock
    copies_locked: list[bool]

    @classmethod
    def of(cls, array: np.ndarray, lock: threading.Lock) -> "_CopyProbe":
        probe = array.view(cls)
        probe.lock = lock
        probe.copies_locked = []
        return probe

    def copy(self, *args, **kwargs):
        self.copies_locked.append(self.lock.locked())
        return super().copy(*args, **kwargs)


class _Rig:
    """One watch over a `FakeShared`, a `FakeLocator` running `script` and a `FakeClock`; log lines go to `lines`."""

    def __init__(self, script=(), **kwargs) -> None:
        self.shared = FakeShared()
        self.locator = FakeLocator(self.shared, script)
        self.clock = FakeClock()
        self.lines: list[str] = []
        self.watch = RuneWatch(self.shared, self.locator, self.clock, log=self.lines.append, **kwargs)

    def look(self, new_frame: bool = True) -> RuneSighting | None:
        """One period later: a new frame (or the same one), then one look."""
        self.clock.sleep(1.0)
        if new_frame:
            self.shared.minimap_frame = _frame()
        return self.watch.look()

    @property
    def t(self) -> int:
        """The stamp the last look took (the look reads the clock once, `FakeClock.now`)."""
        return self.clock.now


@pytest.fixture
def watches():
    """Watches a test starts: stopped at teardown, and no `rune-watch` thread may be left alive."""
    made: list[RuneWatch] = []
    yield made
    for watch in made:
        watch.stop()
    assert not [t for t in threading.enumerate() if t.name == THREAD_NAME and t.is_alive()]


class _Publisher:
    """A thread that publishes a new frame under the lock every millisecond, as the capture thread does."""

    def __init__(self, shared: FakeShared) -> None:
        self._shared = shared
        self._done = threading.Event()
        self._thread = threading.Thread(target=self._run, name="test-publisher", daemon=True)

    def _run(self) -> None:
        while not self._done.is_set():
            with self._shared.minimap_frame_lock:
                self._shared.minimap_frame = _frame()
            self._done.wait(0.001)

    def __enter__(self) -> "_Publisher":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._done.set()
        self._thread.join(5.0)
        assert not self._thread.is_alive()


def _wait_for(condition, timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    while not condition():
        assert time.monotonic() < deadline, "timed out"
        time.sleep(0.002)


def test_1_no_frame_is_not_a_look_and_the_same_frame_object_is_looked_at_once():
    rig = _Rig([_at(50, 40)])
    assert rig.watch.look() is None
    assert rig.watch.latest() is None
    assert rig.locator.calls == 0
    rig.look()
    first = rig.look(new_frame=False)
    assert rig.locator.calls == 1
    assert first is rig.watch.latest()
    assert first is not None and first.rune == 1


def test_2_the_first_present_look_and_prev_look_ns():
    rig = _Rig([_at(50, 40)])
    sighting = rig.look()
    assert sighting == RuneSighting(rune=1, pos=(50, 40), first_seen_ns=rig.t, last_seen_ns=rig.t, present=True,
                                    looks_absent=0, prev_look_ns=None)
    assert sighting is rig.watch.latest()

    rig = _Rig([NONE, _at(50, 40)])
    assert rig.look() is None  # an absent look with no current sighting changes nothing
    t0 = rig.t
    sighting = rig.look()
    assert sighting is not None
    assert (sighting.rune, sighting.first_seen_ns, sighting.prev_look_ns) == (1, rig.t, t0)


def test_3_numbering_after_absent_looks():
    rig = _Rig([_at(50, 40), NONE, NONE, _at(50, 40), NONE, NONE, NONE, _at(50, 40)], absent_looks=3)
    first = rig.look()
    assert first is not None
    for count in (1, 2):
        absent = rig.look()
        assert absent == RuneSighting(1, (50, 40), first.first_seen_ns, first.last_seen_ns, False, count, None)
    again = rig.look()
    assert again == RuneSighting(1, (50, 40), first.first_seen_ns, rig.t, True, 0, None)
    for count in (1, 2, 3):
        absent = rig.look()
        assert absent == RuneSighting(1, (50, 40), first.first_seen_ns, again.last_seen_ns, False, count, None)
    t_before = rig.t
    second = rig.look()
    assert second == RuneSighting(2, (50, 40), rig.t, rig.t, True, 0, t_before)
    assert second.first_seen_ns > first.first_seen_ns


def test_4_a_move_of_more_than_moved_px_is_a_new_rune():
    rig = _Rig([_at(50, 40), _at(54, 40), _at(59, 40)], moved_px=4)
    first = rig.look()
    assert first is not None
    moved = rig.look()
    assert moved == RuneSighting(1, (54, 40), first.first_seen_ns, rig.t, True, 0, None)
    t_before = rig.t
    assert rig.look() == RuneSighting(2, (59, 40), rig.t, rig.t, True, 0, t_before)


def test_5_a_frozen_minimap_is_not_absence():
    rig = _Rig([_at(50, 40), _at(50, 40)])
    first = rig.look()
    for _ in range(10):  # as during a burst: the same frame object
        assert rig.look(new_frame=False) == first
    assert rig.locator.calls == 1
    after = rig.look()
    assert after == RuneSighting(1, (50, 40), first.first_seen_ns, rig.t, True, 0, None)


def test_6_two_matches_use_the_strongest_and_log_once_per_run():
    two = Success((RuneMatch((50, 40), 0.93), RuneMatch((80, 20), 0.71)))
    three = Success((RuneMatch((51, 40), 0.96), RuneMatch((80, 20), 0.712), RuneMatch((10, 60), 0.905)))
    rig = _Rig([two, two, three, _at(50, 40), two])
    sighting = rig.look()
    assert sighting is not None and sighting.pos == (50, 40)
    rig.look()
    assert rig.look() == RuneSighting(1, (51, 40), sighting.first_seen_ns, rig.t, True, 0, None)
    assert rig.lines == ["rune watch: 2 matches (50, 40) s=0.93, (80, 20) s=0.71; using the strongest"]
    rig.look()  # one match: the run ends
    rig.look()
    assert rig.lines == ["rune watch: 2 matches (50, 40) s=0.93, (80, 20) s=0.71; using the strongest"] * 2


def test_7_a_locator_failure_is_not_a_look_and_is_logged_once_per_text():
    rig = _Rig([_at(50, 40), NONE, Failure("bad frame: one"), Failure("bad frame: one"), Failure("bad frame: one"),
                Failure("bad frame: two")])
    rig.look()
    absent = rig.look()
    for _ in range(4):
        assert rig.look() == absent
    assert absent is not None and absent.looks_absent == 1
    assert rig.lines == ["rune watch: bad frame: one", "rune watch: bad frame: two"]
    rig.look(new_frame=False)  # the frame that failed is not looked at again
    assert rig.locator.calls == 6


def test_8_the_locator_runs_outside_the_frame_lock_on_a_copy():
    rig = _Rig([_at(50, 40), NONE, _at(50, 40)])
    frame = _CopyProbe.of(np.full((8, 8, 3), 7, np.uint8), rig.shared.minimap_frame_lock)
    rig.shared.minimap_frame = frame
    rig.watch.look()
    rig.look()
    rig.look()
    assert rig.locator.locked == [False, False, False]
    assert rig.shared.reads_locked and all(rig.shared.reads_locked)  # the frame is read under the lock
    assert frame.copies_locked == [True]  # and copied under it (C14 step 1), once: the first look took this frame
    frame[:] = 200  # the capture thread never does this; the matched copy must not change if it did
    matched = rig.locator.frames[0]
    assert matched is not frame
    assert (matched == 7).all()


@pytest.mark.slow  # about 1.8 s: the reader's tight loop holds the GIL while the watch makes 20 looks
def test_9_the_thread_latest_from_another_thread_and_the_start_stop_rules(watches):
    shared = FakeShared()
    script = ([_at(50, 40)] * 3 + [NONE] * 4 + [_at(70, 20)] * 2 + [_at(90, 30), _at(91, 30)]) * 40
    locator = FakeLocator(shared, script)
    lines: list[str] = []
    watch = RuneWatch(shared, locator, FakeClock(), period_s=0.01, log=lines.append)
    watches.append(watch)
    seen: list[RuneSighting | None] = []

    def read() -> None:
        while len(seen) < 10_000 or locator.calls < 20:
            seen.append(watch.latest())

    with _Publisher(shared):
        watch.start()
        thread = next(t for t in threading.enumerate() if t.name == "rune-watch")  # the literal: C14 names the thread
        assert thread.daemon
        reader = threading.Thread(target=read, name="test-reader", daemon=True)
        reader.start()
        reader.join(10.0)
        assert not reader.is_alive()
        started = time.monotonic()
        watch.stop()
        assert time.monotonic() - started < 1.0
        assert not thread.is_alive()
        calls = locator.calls
        time.sleep(0.1)  # frames keep coming; a stopped watch does not look at them
        assert locator.calls == calls
    assert len(seen) >= 10_000
    runes = []
    for value in seen:
        assert value is None or (isinstance(value, RuneSighting) and value.rune >= 1
                                 and value.first_seen_ns <= value.last_seen_ns)
        if value is not None:
            runes.append(value.rune)
    assert runes == sorted(runes)  # rune numbers never go back
    assert lines == []
    watch.stop()  # twice
    RuneWatch(shared, locator, FakeClock()).stop()  # before start
    with pytest.raises(RuntimeError):
        watch.start()
    running = RuneWatch(shared, FakeLocator(shared), FakeClock(), period_s=0.01)
    watches.append(running)
    running.start()
    with pytest.raises(RuntimeError):
        running.start()


def test_10_an_exception_in_a_look_is_logged_once_and_the_thread_goes_on(watches):
    shared = FakeShared()
    boom = RuntimeError("locator bug")
    locator = FakeLocator(shared, [NONE, boom, boom, NONE])
    lines: list[str] = []
    watch = RuneWatch(shared, locator, FakeClock(), period_s=0.01, log=lines.append)
    watches.append(watch)
    with _Publisher(shared):
        watch.start()
        _wait_for(lambda: locator.calls >= 6)
        watch.stop()
    assert lines == ["rune watch: look failed: RuntimeError: locator bug"]


@pytest.mark.parametrize("kwargs", [
    {"period_s": 0}, {"period_s": -1.0}, {"period_s": float("nan")}, {"period_s": float("inf")}, {"period_s": "1"},
    {"absent_looks": 0}, {"absent_looks": 1.5}, {"absent_looks": True},
    {"moved_px": -1}, {"moved_px": 2.5}, {"moved_px": False},
    {"clear_px": -1}, {"clear_px": 2.5}, {"clear_px": True},
])
def test_11_constructor_rejects_arguments_that_cannot_work(kwargs):
    shared = FakeShared()
    with pytest.raises(ValueError):
        RuneWatch(shared, FakeLocator(shared), FakeClock(), **kwargs)


def test_11b_defaults_and_the_read_only_absent_looks():
    defaults = {name: p.default for name, p in inspect.signature(RuneWatch).parameters.items()
                if p.default is not inspect.Parameter.empty}
    assert defaults == {"period_s": 1.0, "absent_looks": 3, "moved_px": 4, "log": None, "dot": None, "clear_px": 9}
    shared = FakeShared()
    watch = RuneWatch(shared, FakeLocator(shared), FakeClock(), absent_looks=5)
    assert watch.absent_looks == 5
    with pytest.raises(AttributeError):
        watch.absent_looks = 2  # type: ignore[misc]
    assert watch.absent_looks == 5


# Test 12: test_spawn.py's synthetic icon (13 x 11, an ellipse mask, a colour gradient, a bright ring, a dark centre
# and an off-centre dark mark) on its 162 x 82 seeded-noise minimap with three grey platform lines.
ICON_W, ICON_H = 13, 11


def _icon() -> tuple[np.ndarray, np.ndarray]:
    cx, cy = ICON_W // 2, ICON_H // 2
    yy, xx = np.mgrid[0:ICON_H, 0:ICON_W]
    on = ((xx - cx) / 6.3) ** 2 + ((yy - cy) / 5.3) ** 2 <= 1.0
    grey = (40 + 9 * xx + 6 * yy).astype(np.int32)
    distance = np.hypot(xx - cx, yy - cy)
    grey[(distance > 2.5) & (distance < 3.6)] = 245
    grey[cy, cx] = 10
    grey[8:10, 2:5] = 15
    rgb = np.stack([grey, grey // 2 + 20, 255 - grey // 2], axis=2).clip(0, 255).astype(np.uint8)
    return rgb, on


def _minimap(seed: int) -> np.ndarray:
    noise = np.random.default_rng(seed).integers(-10, 11, size=(82, 162, 1))
    frame = np.repeat(30 + noise, 3, axis=2).astype(np.uint8)
    frame[[28, 45, 60], :, :] = 120
    return frame


def test_12_a_real_locator_on_a_synthetic_icon_gives_the_icon_centre():
    icon_rgb, on = _icon()
    locator = RuneLocator(cv2.cvtColor(icon_rgb, cv2.COLOR_RGB2GRAY), on.astype(np.uint8) * 255)
    shared = FakeShared(_minimap(3))
    clock = FakeClock()
    watch = RuneWatch(shared, locator, clock, log=lambda line: pytest.fail(line))
    assert watch.look() is None  # no icon: an absent look
    x, y = 97, 31
    frame = _minimap(4)
    frame[y:y + ICON_H, x:x + ICON_W][on] = icon_rgb[on]
    shared.minimap_frame = frame
    sighting = watch.look()
    assert sighting is not None and sighting.pos == (x + ICON_W // 2, y + ICON_H // 2) == watch.latest().pos


@pytest.mark.slow
def test_13_importing_watch_never_imports_ultralytics_torch_bettercam_or_src_vision():
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "import src.rune_solver.watch\n"
        "print(sorted(m for m in ('ultralytics', 'torch', 'bettercam', 'src.vision') if m in sys.modules))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


def test_14_sightings_keep_each_rune_as_first_seen(watches):
    rig = _Rig([_at(50, 40), NONE, NONE, _at(50, 40), NONE, NONE, NONE, _at(50, 40)], absent_looks=3)
    assert rig.watch.sightings() == ()
    stamps = []
    for index in range(8):
        rig.look()
        stamps.append(rig.t)
        if index == 3:
            rig.look(new_frame=False)  # frozen: adds nothing
    expected = (RuneSighting(1, (50, 40), stamps[0], stamps[3], True, 0, None),
                RuneSighting(2, (50, 40), stamps[7], stamps[7], True, 0, stamps[6]))
    assert rig.watch.sightings() == expected
    assert rig.watch.latest() == expected[1]

    rig = _Rig([_at(50, 40), _at(54, 40), _at(59, 40)], moved_px=4)
    for _ in range(3):
        rig.look()
    assert [(s.rune, s.pos) for s in rig.watch.sightings()] == [(1, (50, 40)), (2, (59, 40))]
    watches.append(rig.watch)
    rig.watch.start()
    rig.watch.stop()
    assert [(s.rune, s.pos) for s in rig.watch.sightings()] == [(1, (50, 40)), (2, (59, 40))]


def test_15_log_none_prints_one_line_to_stderr(capsys):
    shared = FakeShared(_frame())
    watch = RuneWatch(shared, FakeLocator(shared, [Failure("bad frame: x")]), FakeClock())
    watch.look()
    captured = capsys.readouterr()
    assert (captured.out, captured.err) == ("", "rune watch: bad frame: x\n")


def test_16_a_move_on_the_y_axis_is_a_move():
    rig = _Rig([_at(50, 40), _at(50, 44), _at(50, 49)], moved_px=4)
    rig.look()
    same = rig.look()
    assert same is not None and (same.rune, same.pos) == (1, (50, 44))
    t_before = rig.t
    assert rig.look() == RuneSighting(2, (50, 49), rig.t, rig.t, True, 0, t_before)


def test_17_a_look_that_is_not_a_look_ends_no_run_and_is_not_the_previous_look():
    two = Success((RuneMatch((50, 40), 0.93), RuneMatch((80, 20), 0.71)))
    rig = _Rig([two, Failure("bad frame: x"), two])
    rig.look()
    rig.look(new_frame=False)  # frozen
    rig.look()  # a locator failure
    rig.look()
    assert rig.lines == ["rune watch: 2 matches (50, 40) s=0.93, (80, 20) s=0.71; using the strongest",
                         "rune watch: bad frame: x"]

    rig = _Rig([NONE, Failure("bad frame: x"), _at(50, 40)])
    rig.look()
    t_absent = rig.t
    rig.look(new_frame=False)
    rig.look()  # the failure
    sighting = rig.look()
    assert sighting is not None and sighting.prev_look_ns == t_absent


class _Dot:
    """A `dot` for the watch: says `at` (set it between looks) and keeps each frame it was asked about, with whether
    the frame lock and the watch's own lock were held then."""

    def __init__(self, at: tuple[int, int] | None = None, rig: "_Rig | None" = None) -> None:
        self.at = at
        self.rig = rig
        self.frames: list[np.ndarray] = []
        self.locked: list[tuple[bool, bool]] = []

    def __call__(self, frame: np.ndarray) -> tuple[int, int] | None:
        self.frames.append(frame)
        if self.rig is not None:
            self.locked.append((self.rig.shared.minimap_frame_lock.locked(), self.rig.watch._lock.locked()))
        return self.at


def test_hidden_under_the_dot_keeps_number_and_present():
    rig = _Rig([_at(50, 40)] + [NONE] * 30 + [_at(50, 40)], dot=_Dot((50, 40)))  # she stands on the rune
    first = rig.look()
    assert first is not None and first.present
    for _ in range(30):  # without the dot the third of these loses the rune, and it comes back as rune 2
        assert rig.look() == first
    assert rig.look() == replace(first, last_seen_ns=rig.t)
    assert rig.watch.sightings() == (replace(first, last_seen_ns=rig.t),)


@pytest.mark.parametrize(("at", "absent"), [
    ((50, 40), False), ((58, 40), False), ((42, 40), False), ((50, 48), False), ((50, 32), False), ((58, 48), False),
    ((59, 40), True), ((41, 40), True), ((50, 49), True), ((50, 31), True), ((59, 48), True), ((300, 40), True),
])
def test_absent_counts_from_9_px(at, absent):
    """A look without a match is an absent look only with the dot at least `clear_px` (9) from the rune on x or y."""
    rig = _Rig([_at(50, 40), NONE], dot=_Dot(at))
    first = rig.look()
    assert first is not None
    sighting = rig.look()
    assert sighting == (replace(first, present=False, looks_absent=1) if absent else first)


def test_clear_px_is_the_distance_that_counts():
    rig = _Rig([_at(50, 40), NONE, NONE], dot=_Dot((53, 40)), clear_px=3)
    first = rig.look()
    assert first is not None
    assert rig.look() == replace(first, present=False, looks_absent=1)
    rig = _Rig([_at(50, 40), NONE], dot=_Dot((52, 42)), clear_px=3)
    first = rig.look()
    assert rig.look() == first


def test_no_dot_is_no_look():
    """The dot not found: no look, so present, looks_absent, last_seen_ns and prev_look_ns keep their values."""
    rig = _Rig([_at(50, 40), NONE, NONE, NONE, NONE, _at(80, 20)], dot=_Dot(None))
    first = rig.look()
    assert first is not None
    t_first = rig.t
    for _ in range(4):
        assert rig.look() == first
    second = rig.look()  # another place: a new rune, whose look before it is the last look that counted
    assert second == RuneSighting(2, (80, 20), rig.t, rig.t, True, 0, t_first)


def test_without_dot_as_before():
    rig = _Rig([_at(50, 40), NONE, NONE, NONE, _at(50, 40)], dot=None)
    first = rig.look()
    assert first is not None
    for count in (1, 2, 3):
        absent = rig.look()
        assert absent == replace(first, present=False, looks_absent=count)
    t_before = rig.t
    assert rig.look() == RuneSighting(2, (50, 40), rig.t, rig.t, True, 0, t_before)


def test_a_recent_rune_keeps_its_count_while_the_dot_hides_its_place():
    """The rule holds for a rune that is present or recent (fewer than `absent_looks` absent looks): the count neither
    grows nor resets while she covers the place, and goes on once she is clear."""
    dot = _Dot((80, 40))
    rig = _Rig([_at(50, 40), NONE], dot=dot)
    first = rig.look()
    assert first is not None
    one = replace(first, present=False, looks_absent=1)
    assert rig.look() == one
    dot.at = (50, 40)
    assert [rig.look(), rig.look(), rig.look()] == [one, one, one]
    dot.at = (80, 40)
    assert rig.look() == replace(one, looks_absent=2)


def test_a_gone_rune_is_not_hidden():
    """After `absent_looks` absent looks the rune is gone: a look without a match counts again wherever the dot is."""
    dot = _Dot((100, 40))
    rig = _Rig([_at(50, 40), NONE, NONE, NONE, NONE, _at(20, 30)], dot=dot)
    rig.look()
    for _ in range(3):
        rig.look()
    dot.at = None
    gone = rig.look()
    assert gone is not None and (gone.present, gone.looks_absent) == (False, 4)
    t_gone = rig.t
    second = rig.look()
    assert second is not None and (second.rune, second.prev_look_ns) == (2, t_gone)


def test_a_hidden_look_ends_no_run_of_multi_match_looks():
    two = Success((RuneMatch((50, 40), 0.93), RuneMatch((80, 20), 0.71)))
    rig = _Rig([two, NONE, two], dot=_Dot((50, 40)))
    for _ in range(3):
        rig.look()
    assert rig.lines == ["rune watch: 2 matches (50, 40) s=0.93, (80, 20) s=0.71; using the strongest"]


def test_the_dot_is_looked_for_on_the_matched_copy_outside_both_locks():
    rig = _Rig([_at(50, 40), NONE])
    dot = _Dot((90, 40), rig)
    rig.watch = RuneWatch(rig.shared, rig.locator, rig.clock, log=rig.lines.append, dot=dot)
    frame = _CopyProbe.of(np.full((8, 8, 3), 7, np.uint8), rig.shared.minimap_frame_lock)
    rig.shared.minimap_frame = frame
    rig.watch.look()
    assert dot.frames == []  # a match needs no dot
    rig.look()
    assert len(dot.frames) == 1 and dot.frames[0] is rig.locator.frames[1]  # the matcher's copy
    assert dot.locked == [(False, False)]


# --- a watch that has stopped working (DES-B5b 2.8)


def test_five_failed_looks_in_a_row_are_a_fault_for_good():
    bad = Failure("bad frame")
    rig = _Rig([bad] * 4 + [Success(())] + [bad] * 5 + [_at(3, 3)])
    for _ in range(9):
        rig.look()
    rig.look(new_frame=False)  # a frozen picture neither counts nor ends the row
    assert rig.watch.fault() is None
    rig.look()
    assert rig.watch.fault() == "every look failed: bad frame"
    rig.look()  # it works again, but the farm has been told
    assert rig.watch.fault() == "every look failed: bad frame"


def test_a_thread_that_ended_is_a_fault_and_a_stopped_one_is_not(watches, monkeypatch):
    stopped, dead = _Rig(period_s=0.005).watch, _Rig(period_s=0.005).watch
    watches += [stopped, dead]
    monkeypatch.setattr(dead, "_run", lambda: None)
    assert dead.fault() is None  # not started yet
    for watch in (stopped, dead):
        watch.start()
    assert stopped.fault() is None
    assert dead._thread is not None
    dead._thread.join(5.0)
    for watch in (stopped, dead):
        watch.stop()  # `stop.json` asks only after this
    assert (stopped.fault(), dead.fault()) == (None, "its thread has ended")


def test_looks_that_raise_are_a_fault(watches):
    rig = _Rig(period_s=0.005, dot=lambda frame: 1 / 0)  # the first look sees a rune, every later one asks for her dot
    rig.locator = rig.watch._locator = SimpleNamespace(  # pyright: ignore[reportAttributeAccessIssue]
        locate_all=lambda frame, found=iter([_at(3, 3)]): next(found, Success(())))
    watches.append(rig.watch)
    with _Publisher(rig.shared):
        rig.watch.start()
        _wait_for(lambda: rig.watch.fault() is not None)
    assert rig.watch.fault() == "every look failed: ZeroDivisionError: division by zero"
