"""Tests for the rune trip's cycle, `RuneTrip.run` and `TripResult` in src/rune_solver/trip.py (plan task C18, build
unit U22, piece 1: tests 1-8, 10, 11 and 14, and a stop test for each wait the trip runs itself). The numbers are the
plan's (2026-10-27-p1c-runes.md, Task C18).

Rune 3 sits at (90, 60) on Fossil Foundry 2's floor: its ground point is (90, 63), 3 px below the floor line y 60, so
the floor read (90, 60) is in reach at the `same_platform_px` edge (RUNE223-C3). The trip builds its own `Approach` on
the real FF2 route graph over rune_fakes' `FakeWalker`, `ScriptedPositions` and `SpyLayer`; `ScriptedAttempts` stands
in for `attempt` and `read_outcome`; the clock is a `FakeClock`, so no test sleeps. No test sends a key to the board.
"""

import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from rune_fakes import (
    S,
    SENT_KEYS,
    FailingSink,
    FakeClock,
    FakeWalker,
    FakeWatch,
    ScriptedAttempts,
    ScriptedPositions,
    SpyLayer,
    attempt_result,
    outcome_read,
)

import src.rune_solver.trip as trip_module
from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.route.leg_log import LegOutcome
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.rune_solver.attempt_log import ATTEMPT_KEYS, AttemptOutcome, MemoryRuneSink, RuneAttempt, attempt_to_json
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import RuneTrip, TripResult, in_reach
from src.rune_solver.watch import RuneSighting

REPO = Path(__file__).resolve().parent.parent.parent
CSV = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"

RUNE = 3
RUNE_POS = (90, 60)  # ground (90, 63); target node (82, 60) on the floor
IN = (90, 60)  # |dx| 0, |dy| 3: in reach at the same_platform_px edge
OUT = (70, 60)  # on the floor, 20 px left of the ground point: out of reach
POLL_NS = int(MovementParams().poll_s * S)
WAIT_NS = int(RuneParams().retry_wait_s * S)
TICK_NS = 1_000  # FakeClock moves on 1 µs at every now_ns() read

O = AttemptOutcome


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    assert agent.pathGraph is not None
    result = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(result)
    return result.unwrap()


def sighting(rune: int = RUNE, pos: tuple[int, int] = RUNE_POS, *, present: bool = True,
             looks_absent: int = 0) -> RuneSighting:
    return RuneSighting(rune, pos, S, S, present, looks_absent, None)


class AlarmClock(FakeClock):
    """A `FakeClock` that keeps every sleep in `sleeps` and sets `stop` once a sleep takes its time to `alarm_ns` or
    past it (a test sets `alarm_ns`, e.g. from a sink callback). A trip that has not ended after `LIMIT_NS` of fake
    time fails its test (every retry waits retry_wait_s, so a cycle that never ends shows up here, not as a hang)."""

    LIMIT_NS = 600 * S

    def __init__(self, stop: threading.Event) -> None:
        super().__init__()
        self.stop = stop
        self.alarm_ns: int | None = None
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        super().sleep(seconds)
        if self.alarm_ns is not None and self.now >= self.alarm_ns:
            self.stop.set()
        assert self.now < S + self.LIMIT_NS, "the trip ran for 10 fake minutes without ending"


class HookSink(MemoryRuneSink):
    """A `MemoryRuneSink` that calls `on_write(rec)` after keeping each record."""

    def __init__(self, on_write=None) -> None:
        super().__init__()
        self.on_write = on_write

    def write_attempt(self, rec: RuneAttempt):
        written = super().write_attempt(rec)
        if self.on_write is not None:
            self.on_write(rec)
        return written


@dataclass
class Rig:
    trip: RuneTrip
    clock: AlarmClock
    stop: threading.Event
    positions: ScriptedPositions
    walker: FakeWalker
    layer: SpyLayer
    watch: FakeWatch
    sink: HookSink | FailingSink
    attempts: ScriptedAttempts
    reads: list


def make(rg: RouteGraph, monkeypatch, reads, attempts=(), *, legs=(LegOutcome.REACHED,), leg_moves: int = 0,
         off_graph: int = 0, watch_script=None, rune_pos: tuple[int, int] = RUNE_POS, sink=None,
         on_write=None) -> Rig:
    """A `RuneTrip` on the FF2 graph with the fakes. The watch shows `rune_pos` from the start unless `watch_script`
    is given."""
    stop = threading.Event()
    clock = AlarmClock(stop)
    positions = ScriptedPositions(reads, clock=clock)
    walker = FakeWalker(legs, moves=leg_moves, off_graph=off_graph, clock=clock)
    layer = SpyLayer(clock=clock)
    watch = FakeWatch(clock, [(0, sighting(pos=rune_pos))] if watch_script is None else watch_script)
    sink = HookSink(on_write) if sink is None else sink
    scripted = ScriptedAttempts(attempts, clock=clock).install(monkeypatch, trip_module)
    trip = RuneTrip(rg, walker, layer, positions, object(), watch, object(), object(),  # pyright: ignore[reportArgumentType]
                    object(), object(), object(), clock, sink, stop)
    return Rig(trip, clock, stop, positions, walker, layer, watch, sink, scripted, list(reads))


def run(rig: Rig, rune_pos: tuple[int, int] = RUNE_POS, *, lost: str | None = None) -> tuple[TripResult, list]:
    """Runs the trip and checks what every trip keeps (tests 11 and 14): a `TripResult` back (no raise), records that
    keep R3, the last record's outcome as the trip's, `attempts == len(records)`, attempt numbers 1, 2, ..., no
    `release_all`, and `lost` as expected (None on every trip but test 8's lost ones)."""
    result = rig.trip.run(sighting(pos=rune_pos), 1, 2)
    records = list(rig.sink.attempts)
    assert isinstance(result, TripResult)
    assert result.rune == RUNE
    assert result.attempts == len(records)
    assert [rec.attempt for rec in records] == list(range(1, len(records) + 1))
    assert records[-1].outcome is result.outcome
    for rec in records:
        assert set(attempt_to_json(rec)) == ATTEMPT_KEYS
    assert result.lost == lost
    assert rig.layer.released == 0
    return result, records


def read_value(rig: Rig, stamp_ns: int):
    """The scripted read whose reader took the clock time `stamp_ns` (the reader stamps right after its read, one
    clock tick after the time `ScriptedPositions` keeps). For a script that `set` never replaced."""
    k = rig.positions.times.index(stamp_ns - TICK_NS)
    return rig.reads[min(k, len(rig.reads) - 1)]


def assert_attempts_follow_in_reach_reads(rig: Rig) -> None:
    for call in rig.attempts.attempts:
        assert in_reach(read_value(rig, call["t_arrived_ns"]), RUNE_POS, RuneParams())


# ---- Test 1: solved at once ----

def test_solved_at_once_after_one_approach(rg, monkeypatch):
    solved = (attempt_result(detail="arrow 2: spun", spinning_method="fake-spin", accuracy_unverified=True),
              outcome_read(O.SOLVED, "rune absent on 5 frames"))
    rig = make(rg, monkeypatch, [OUT, IN], [solved])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.SOLVED, IN)
    assert len(rig.walker.calls) == 1  # one Approach.run, one walk_leg
    call = rig.attempts.attempts[0]
    assert call["t_arrived_ns"] == rig.positions.times[1] + TICK_NS  # the approach's in-reach read
    assert len(rig.attempts.outcomes) == 1 and rig.attempts.outcomes[0]["rune_pos"] == RUNE_POS
    (rec,) = records
    assert (rec.rune, rec.attempt, rec.rune_pos, rec.char_pos) == (RUNE, 1, RUNE_POS, IN)
    assert (rec.read, rec.pressed, rec.spinning_method, rec.accuracy_unverified) == (SENT_KEYS, SENT_KEYS,
                                                                                       "fake-spin", True)
    assert rec.detail == "arrow 2: spun; rune absent on 5 frames"  # the attempt's and the outcome read's texts
    assert rec.burst_dir is None
    assert rec.start_ns <= rig.positions.times[0] < rec.end_ns
    assert_attempts_follow_in_reach_reads(rig)


# ---- Test 2: retries (DC5) ----

@pytest.mark.parametrize("first", [O.FAILED, O.UNKNOWN, O.NO_PANEL, O.BAD_READ])
def test_retries_after_retry_wait(rg, monkeypatch, first):
    rig = make(rg, monkeypatch, [IN], [first, O.SOLVED])
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [first, O.SOLVED]
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    assert rig.clock.sleeps and all(s <= MovementParams().poll_s for s in rig.clock.sleeps)
    gap = records[1].start_ns - records[0].end_ns
    assert WAIT_NS <= gap < WAIT_NS + POLL_NS  # "8 s ± clock tick"
    sent = first in (O.FAILED, O.UNKNOWN)
    assert (records[0].read, records[0].pressed) == ((SENT_KEYS, SENT_KEYS) if sent else (None, None))
    assert len(rig.attempts.outcomes) == (2 if sent else 1)
    assert rig.walker.calls == []
    assert_attempts_follow_in_reach_reads(rig)


def test_three_failures_then_solved(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.UNKNOWN, O.NO_PANEL, O.SOLVED])
    result, records = run(rig)
    assert [rec.attempt for rec in records] == [1, 2, 3, 4]
    assert [rec.outcome for rec in records] == [O.FAILED, O.UNKNOWN, O.NO_PANEL, O.SOLVED]
    assert result.attempts == 4 and result.outcome is O.SOLVED
    for before, after in zip(records, records[1:]):
        assert WAIT_NS <= after.start_ns - before.end_ns < WAIT_NS + POLL_NS


def test_retry_wait_last_slice_is_the_time_left(rg, monkeypatch):
    """Step 1's slices are min(poll_s, time left): the wait ends at its deadline, not up to a poll later (mutant M3)."""
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED])
    _, records = run(rig)
    assert records[1].start_ns - records[0].end_ns <= WAIT_NS + 5 * TICK_NS
    assert rig.clock.sleeps[-1] < MovementParams().poll_s


def test_retry_wait_counts_from_the_end_of_the_last_cycle(rg, monkeypatch):
    """A cycle that ran long (here 5 s in the attempt) still waits the full retry_wait_s after it."""
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED])
    rig.attempts.on_attempt = lambda k: rig.clock.sleep(5.0) if k == 1 else None
    _, records = run(rig)
    assert WAIT_NS <= records[1].start_ns - records[0].end_ns < WAIT_NS + POLL_NS


# ---- Test 3: re-approach (Review Focus 4) ----

def test_out_of_reach_fresh_read_approaches_again(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN, OUT, IN], [O.FAILED, O.SOLVED])
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    assert len(rig.walker.calls) == 1
    assert rig.attempts.attempt_times[0] < rig.walker.times[0] < rig.attempts.attempt_times[1]
    assert rig.attempts.attempts[1]["t_arrived_ns"] == rig.positions.times[2] + TICK_NS  # the approach's read
    assert records[1].char_pos == IN
    assert_attempts_follow_in_reach_reads(rig)


def test_in_reach_fresh_read_needs_no_approach(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED])
    run(rig)
    assert rig.walker.calls == [] and rig.layer.calls == []
    assert rig.attempts.attempts[1]["t_arrived_ns"] == rig.positions.times[1] + TICK_NS  # the fresh read's time
    assert rig.positions.times[1] > rig.attempts.attempt_times[0]
    assert_attempts_follow_in_reach_reads(rig)


def test_rune_position_follows_the_watch(rg, monkeypatch):
    """Step 2: rune_pos is the watch's latest position of the same rune number (it moved 1 px, inside moved_px)."""
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED])
    rig.sink.on_write = lambda rec: rig.watch.add(rec.end_ns, sighting(pos=(91, 60)))  # pyright: ignore
    _, records = run(rig, RUNE_POS)
    assert records[0].rune_pos == RUNE_POS and records[1].rune_pos == (91, 60)
    assert rig.attempts.outcomes[1]["rune_pos"] == (91, 60)


# ---- Test 4: gone in the wait ----

def test_gone_in_the_wait(rg, monkeypatch):
    gone_at: list[int] = []

    def on_write(rec):
        if rec.attempt == 1:
            gone_at.append(rec.end_ns + 3 * S)
            rig.watch.add(gone_at[0], sighting(present=False, looks_absent=rig.watch.absent_looks))

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.RUNE_GONE, IN)
    rec = records[1]
    assert rec.outcome is O.RUNE_GONE and rec.detail == "rune gone during the retry wait"
    assert rec.start_ns == rec.end_ns
    assert 0 <= rec.start_ns - gone_at[0] <= POLL_NS + TICK_NS
    assert (rec.char_pos, rec.read, rec.pressed) == (None, None, None)
    assert len(rig.attempts.attempts) == 1


def test_new_rune_number_in_the_wait_is_gone(rg, monkeypatch):
    def on_write(rec):
        rig.watch.add(rec.end_ns + 3 * S, sighting(rune=RUNE + 1, pos=(52, 42)))

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result.outcome is O.RUNE_GONE and len(records) == 2
    assert len(rig.attempts.attempts) == 1


def test_absent_but_not_long_enough_is_not_gone(rg, monkeypatch):
    def on_write(rec):
        if rec.attempt == 1:
            rig.watch.add(rec.end_ns + 3 * S, sighting(present=False, looks_absent=rig.watch.absent_looks - 1))

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    assert len(rig.attempts.attempts) == 2


# ---- Test 5: gone before the first cycle ----

@pytest.mark.parametrize("script", [
    [],  # latest() None
    [(0, sighting(rune=RUNE + 1))],  # another rune number
    [(0, sighting(present=False, looks_absent=3))],  # absent for absent_looks looks
], ids=["none", "other_rune", "absent"])
def test_gone_before_the_first_cycle(rg, monkeypatch, script):
    rig = make(rg, monkeypatch, [IN], [O.SOLVED], watch_script=script)
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.RUNE_GONE, None)
    (rec,) = records
    assert rec.start_ns == rec.end_ns and rec.detail == "rune gone before the attempt"
    assert rig.walker.calls == [] and rig.layer.calls == [] and rig.attempts.attempts == []
    assert rig.positions.reads == 0


# ---- Test 6: stops (Review Focus 5), one per wait kind the trip runs itself ----

def test_stop_in_the_retry_wait(rg, monkeypatch):
    def on_write(rec):
        if rec.attempt == 1:
            rig.clock.alarm_ns = rec.end_ns + 2 * S

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.STOPPED, IN)
    rec = records[1]
    assert rec.outcome is O.STOPPED and rec.detail == "stopped in the retry wait"
    assert rec.start_ns == rec.end_ns
    assert rig.clock.alarm_ns is not None
    assert 0 <= rec.start_ns - rig.clock.alarm_ns <= POLL_NS + TICK_NS
    assert len(rig.attempts.attempts) == 1


def test_stop_before_the_first_cycle(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [O.SOLVED])
    rig.stop.set()
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, None)
    assert records[0].start_ns == records[0].end_ns and records[0].detail == "stopped before the attempt"
    assert rig.positions.reads == 0 and rig.attempts.attempts == []


def test_stop_in_the_fresh_read(rg, monkeypatch):
    """No read comes (misses); the stop set during the third read ends the trip within a poll."""
    rig = make(rg, monkeypatch, ["miss"], [O.SOLVED])
    rig.positions.on_read = lambda k: rig.stop.set() if k == 3 else None
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, None)
    (rec,) = records
    assert rec.detail == "stopped"
    assert rig.positions.reads == 3
    assert rec.end_ns - rig.positions.times[2] <= POLL_NS + 2 * TICK_NS
    assert rig.walker.calls == [] and rig.attempts.attempts == []


def test_approach_stopped(rg, monkeypatch):
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.STOPPED,))
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, OUT)
    assert records[0].detail == "walk to (82, 60) stopped"
    assert rig.attempts.attempts == []


def test_attempt_stopped_reads_no_outcome(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [attempt_result(O.STOPPED, detail="stopped before Space")])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, IN)
    assert records[0].detail == "stopped before Space"
    assert rig.attempts.outcomes == []


def test_outcome_read_stopped(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [(attempt_result(), outcome_read(O.STOPPED, "stopped"))])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, IN)
    assert records[0].pressed == SENT_KEYS and records[0].detail == "stopped"
    assert len(rig.attempts.attempts) == 1


# ---- Test 7: link down ----

def test_approach_link_down_ends_the_trip(rg, monkeypatch):
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.LINK_DOWN,))
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.LINK_DOWN, OUT)
    assert len(rig.walker.calls) == 1 and rig.attempts.attempts == [] and rig.clock.sleeps == []


def test_attempt_link_down_ends_the_trip(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [O.LINK_DOWN, O.SOLVED])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.LINK_DOWN, IN)
    assert len(rig.attempts.attempts) == 1 and rig.attempts.outcomes == [] and rig.clock.sleeps == []


# ---- Test 8: UNREACHED ----

def test_off_graph_rune_ends_unreached_with_no_wait(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [O.SOLVED], rune_pos=(150, 10))
    result, records = run(rig, (150, 10))
    assert result == TripResult(RUNE, 1, O.UNREACHED, IN)
    assert rig.walker.calls == [] and rig.attempts.attempts == [] and rig.clock.sleeps == []
    assert records[0].char_pos == IN


def test_unreached_with_a_target_retries(rg, monkeypatch):
    rig = make(rg, monkeypatch, [OUT, IN], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.SOLVED]
    assert records[0].detail == "walk to (82, 60) timed out" and records[0].read is None
    assert WAIT_NS <= records[1].start_ns - records[0].end_ns < WAIT_NS + POLL_NS
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)


@pytest.mark.parametrize("legs, moves, off_graph, source", [
    ((LegOutcome.TIMED_OUT,), 0, 0, "no_position"),
    ((LegOutcome.TIMED_OUT,), 0, 1, "off_graph"),
    ((LegOutcome.OFF_MAP,), 0, 0, "off_map"),
])
def test_lost_character_ends_the_trip(rg, monkeypatch, legs, moves, off_graph, source):
    rig = make(rg, monkeypatch, [OUT, IN], [O.SOLVED], legs=legs, leg_moves=moves, off_graph=off_graph)
    result, records = run(rig, lost=source)
    assert result == TripResult(RUNE, 1, O.UNREACHED, OUT, source)
    assert len(records) == 1 and rig.attempts.attempts == [] and rig.clock.sleeps == []


def test_no_position_read_in_the_approach_retries(rg, monkeypatch):
    """H44: a 2 s no-position read is not a lost character; the trip waits and tries again."""
    def on_write(rec):
        rig.positions.set([IN])

    rig = make(rg, monkeypatch, [OUT, "miss"], [O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.SOLVED]
    assert "no position read" in records[0].detail
    assert WAIT_NS <= records[1].start_ns - records[0].end_ns < WAIT_NS + POLL_NS
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)


def test_no_fresh_read_goes_to_the_approach(rg, monkeypatch):
    """Step 3's "(or no read)": no read in settle_timeout_s, then the approach."""
    rig = make(rg, monkeypatch, ["miss"], [O.SOLVED])
    rig.walker.on_call = lambda k: rig.positions.set([IN])  # the walk_leg brings the character in reach
    result, _ = run(rig)
    assert result == TripResult(RUNE, 1, O.SOLVED, IN)
    assert len(rig.walker.calls) == 1
    assert rig.walker.times[0] - rig.positions.times[0] >= MovementParams().settle_timeout_s * S


# ---- Test 10: the sink ----

def test_failing_sink_prints_once_per_trip(rg, monkeypatch, capsys):
    expected = run(make(rg, monkeypatch, [IN], [O.FAILED, O.UNKNOWN, O.SOLVED]))[0]
    capsys.readouterr()
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.UNKNOWN, O.SOLVED], sink=FailingSink("disk full"))
    result, records = run(rig)
    assert result == expected and len(records) == 3
    assert capsys.readouterr().err.splitlines() == ["rune log: disk full"]
    rig2 = make(rg, monkeypatch, [IN], [O.SOLVED], sink=FailingSink("disk full"))
    run(rig2)
    assert capsys.readouterr().err.splitlines() == ["rune log: disk full"]  # once per trip, again for a new trip


# ---- Test 11: records keep R3 (run() checks every trip of this file; this one shows the mix) ----

def test_records_keep_r3_across_a_mixed_trip(rg, monkeypatch):
    def on_write(rec):
        if rec.attempt == 1:
            rig.positions.set([IN])

    rig = make(rg, monkeypatch, [OUT, "miss"], [O.NO_PANEL, O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.NO_PANEL, O.FAILED, O.SOLVED]
    assert result.attempts == len(records) == 4
    for rec in records:
        assert set(attempt_to_json(rec)) == ATTEMPT_KEYS
    assert records[-1].outcome is result.outcome


# ---- Test 14: run never raises (run() above), and the import stays light ----

@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_importing_trip_imports_no_model_capture_or_vision_module():
    code = ("import sys; import src.rune_solver.trip; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
