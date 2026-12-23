"""Tests for the rune trip's cycle, `RuneTrip.run` and `TripResult` in src/rune_solver/trip.py (plan task C18, build
unit U22: piece 1's tests 1-8, 10, 11 and 14, and a stop test for each wait the trip runs itself; piece 2's tests 15
and 16, the rope parts of steps 3 and 4, with a stop test for each wait they add, an approach that ends BAD_MINIMAP
(review item I1) and the trip's `log`, RUNE235-U22R1-D1 = A; piece 3's tests 12 and 13, end to end with the real
attempt and outcome read and on the simulator, the two reviews' minors and the rope exit's texts, RUNE236-U22R2-D1 =
A); build unit U23a's test 9, step 5's saving, with a test for each refusal; build unit U23b's trip number in step
5's folders (RUNE246-U23aR-D1 = A) and the failed answers passed as `avoid` (DC9); task C18b's piece B2 (H157) put
the trip on its own trip graph: `RuneTrip(trip_map, ...)`, the rune's node as the target, and a trip graph that could
not be built ends the trip with one `no_route` record. The numbers are the plans' (2026-10-27-p1c-runes.md, Tasks C18
and C18b).

Rune 3 sits at (90, 59) on Fossil Foundry 2's floor: its ground point is (90, 63), 3 px below the floor line y 60, so
the floor read (90, 60) is in reach at the `same_platform_px` edge (RUNE223-C3). The trip builds its own trip graph
from the real FF2 map (`ff2_trip_map`) and its own `Approach` on it, over rune_fakes' `FakeWalker` (which `make` puts in
place of the trip's `TripWalker`), `ScriptedPositions` and `SpyLayer`; `ScriptedAttempts` stands
in for `attempt` and `RuneTrip._judge` (test 12 runs the real ones on `RuneWorld`; test 13 runs the trip on
the simulator rig of C15's sim tests, on a `SimClock`); the clock is a `FakeClock`, so no test sleeps. No test sends a
key to the board.
"""

import functools
import json
import subprocess
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure
from rune_fakes import (
    S,
    SENT_KEYS,
    FailingSink,
    FakeArrowDetector,
    FakeClock,
    FakeFrames,
    FakePanelDetector,
    FakeSpin,
    FakeWalker,
    FakeWatch,
    RuneWorld,
    ScriptedAttempts,
    ScriptedPositions,
    SpyLayer,
    attempt_result,
    ff2_trip_map,
    judged_as,
)

import src.rune_solver.trip as trip_module
from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.controller.rope_file import read_ropes
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome
from src.route.locate import attach, attach_standing
from src.route.params import MovementParams
from src.route.ports import STALE
from src.route.position import DOT_TO_FOOT_PX
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import MoveEffect, NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain
from src.route.walker import WalkerConfig
from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.attempt_log import ATTEMPT_KEYS, AttemptOutcome, MemoryRuneSink, RuneAttempt, attempt_to_json
from src.rune_solver.policy import VisitLimit
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.saved_frames import load_frames, load_outcome_cases, save_outcome_case
from src.rune_solver.trip import ApproachResult, RuneTrip, TripResult, ground_point, in_reach
from src.rune_solver.trip_graph import TripMap, TripWalker, back_node
from src.rune_solver.watch import RuneSighting

REPO = Path(__file__).resolve().parent.parent.parent
CSV = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
ROPES = REPO / "tests" / "fixtures" / "fossil_foundry_2.ropes.json"
TERRAIN = REPO / "tests" / "fixtures" / "ff2_terrain.json"

RUNE = 3
RUNE_POS = (90, 59)  # ground (90, 63): the rune's node on the trip graph
IN = (90, 60)  # |dx| 0, |dy| 3: in reach at the same_platform_px edge
OUT = (70, 60)  # on the floor, 20 px left of the ground point: out of reach
POLL_NS = int(MovementParams().poll_s * S)
WAIT_NS = int(RuneParams().retry_wait_s * S)
UNREACHED_NS = int(RuneParams().unreached_wait_s * S)
TICK_NS = 1_000  # FakeClock moves on 1 µs at every now_ns() read

O = AttemptOutcome


@dataclass
class FF2:
    rg: RouteGraph
    terrain: SimTerrain
    rotation: list
    agent: MapleAgent


@functools.cache
def _ff2() -> FF2:
    """FF2's route graph, its sim terrain, its rotation and the agent they come from (the rotation's nodes are the
    graph's), built once for the module (`make` needs the agent for the trip map)."""
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    assert agent.pathGraph is not None
    result = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(result)
    terrain = load_terrain(TERRAIN)
    assert is_successful(terrain)
    return FF2(result.unwrap(), terrain.unwrap(), list(agent.map_rotation_order), agent)


@pytest.fixture(scope="module")
def ff2() -> FF2:
    return _ff2()


def trip_map(rg: RouteGraph, **kwargs) -> TripMap:
    """The FF2 map as C20 hands it to a trip (R9b); `rg` must be FF2's graph. `kwargs` go to `ff2_trip_map`."""
    assert rg is _ff2().rg
    return ff2_trip_map(_ff2().agent, rg, **kwargs)


@pytest.fixture(scope="module")
def rg(ff2: FF2) -> RouteGraph:
    return ff2.rg


@pytest.fixture(scope="module")
def zones(rg: RouteGraph) -> RopeZones:
    """FF2's rope zones, as C15 test 13."""
    return RopeZones.build(read_ropes(ROPES).unwrap().ropes, rg.params)


def sighting(rune: int = RUNE, pos: tuple[int, int] = RUNE_POS, *, present: bool = True,
             looks_absent: int = 0) -> RuneSighting:
    return RuneSighting(rune, pos, S, S, present, looks_absent, None)


class AlarmClock(FakeClock):
    """A `FakeClock` that keeps every sleep in `sleeps` and sets `stop` once a sleep takes its time to `alarm_ns` or
    past it (a test sets `alarm_ns`, e.g. from a sink callback). A trip that has not ended after `LIMIT_NS` of fake
    time, checked at every sleep and every clock read, or after `LIMIT_READS` clock reads, fails its test: a cycle that
    never ends shows up here, not as a hang, whether it sleeps or not (review RUNE235-U22R1 m3; a loop that never
    sleeps moves the time on only 1 µs a read, so the read count is what stops it in seconds)."""

    LIMIT_NS = 600 * S
    LIMIT_READS = 200_000

    def __init__(self, stop: threading.Event) -> None:
        super().__init__()
        self.stop = stop
        self.alarm_ns: int | None = None
        self.sleeps: list[float] = []
        self.reads = 0

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        super().sleep(seconds)
        if self.alarm_ns is not None and self.now >= self.alarm_ns:
            self.stop.set()
        assert self.now < S + self.LIMIT_NS, "the trip ran for 10 fake minutes without ending"

    def now_ns(self) -> int:
        stamp = super().now_ns()
        self.reads += 1
        assert stamp < S + self.LIMIT_NS, "the trip ran for 10 fake minutes without ending"
        assert self.reads < self.LIMIT_READS, f"the trip read the clock {self.reads} times without ending"
        return stamp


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
    parts: tuple = ()  # what the trip got as frames, shared, locator, a, b, spin


def make(rg: RouteGraph, monkeypatch, reads, attempts=(), *, legs=(LegOutcome.REACHED,), leg_moves: int = 0,
         off_graph: int = 0, watch_script=None, rune_pos: tuple[int, int] = RUNE_POS, sink=None,
         on_write=None, ropes: RopeZones = RopeZones.EMPTY, log=None, parts=None, save_dir: Path | None = None,
         no_route=(), build=None, params: RuneParams = RuneParams()) -> Rig:
    """A `RuneTrip` on the FF2 map (`trip_map`, with `build` as its `build_path_graph` when given) with the fakes. The
    trip's `TripWalker` is the rig's `FakeWalker` (scripted `legs`, `no_route`), which gets the trip graph the trip
    built as its `tg`. The watch shows `rune_pos` from the start unless `watch_script` is given. `ropes`, `save_dir`
    and `params` go to the trip; `log` too when given (else the trip's default). `parts(clock)`, when given, builds
    the trip's frames, shared, locator, a, b and spin, and `ScriptedAttempts` is not installed, so the real `attempt`
    and `RuneTrip._judge` run on them (test 12)."""
    stop = threading.Event()
    clock = AlarmClock(stop)
    positions = ScriptedPositions(reads, clock=clock)
    walker = FakeWalker(legs, moves=leg_moves, off_graph=off_graph, clock=clock, no_route=no_route)

    def trip_walker(tg, tm, layer, positions, clock, stop, *, log, ropes):
        walker.tg = tg
        return walker

    monkeypatch.setattr(trip_module, "TripWalker", trip_walker)
    layer = SpyLayer(clock=clock)
    watch = FakeWatch(clock, [(0, sighting(pos=rune_pos))] if watch_script is None else watch_script)
    sink = HookSink(on_write) if sink is None else sink
    scripted = ScriptedAttempts(attempts, clock=clock)
    if parts is None:
        scripted.install(monkeypatch, trip_module)
        built = (object(),) * 6
    else:
        built = tuple(parts(clock))
    frames, shared, locator, a, b, spin = built
    logged = {} if log is None else {"log": log}
    tm = trip_map(rg) if build is None else trip_map(rg, build=build)
    trip = RuneTrip(tm, layer, positions, frames, watch, shared, locator,  # pyright: ignore[reportArgumentType]
                    a, b, spin, clock, sink, stop, params, save_dir=save_dir, ropes=ropes,  # pyright: ignore[reportArgumentType]
                    **logged)  # pyright: ignore[reportArgumentType]
    return Rig(trip, clock, stop, positions, walker, layer, watch, sink, scripted, list(reads), built)


def run(rig: Rig, rune_pos: tuple[int, int] = RUNE_POS, *, lost: str | None = None,
        limit: VisitLimit | None = None) -> tuple[TripResult, list]:
    """Runs the trip and checks what every trip keeps (`kept`) and that no path called `release_all`."""
    result = rig.trip.run(sighting(pos=rune_pos), 1, 2, limit)
    records = list(rig.sink.attempts)
    kept(result, records, lost)
    assert rig.layer.released == 0
    return result, records


def kept(result, records: list, lost: str | None = None) -> None:
    """What every trip keeps (tests 11 and 14): a `TripResult` back (no raise), records that keep R3, the last
    record's outcome as the trip's, `attempts == len(records)`, attempt numbers 1, 2, ..., and `lost` as expected
    (None on every trip but test 8's lost ones)."""
    assert isinstance(result, TripResult)
    assert result.rune == RUNE
    assert result.attempts == len(records)
    assert [rec.attempt for rec in records] == list(range(1, len(records) + 1))
    assert records[-1].outcome is result.outcome
    for rec in records:
        assert set(attempt_to_json(rec)) == ATTEMPT_KEYS
    assert result.lost == lost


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
              judged_as(O.SOLVED, "rune absent on 5 frames"))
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
    assert WAIT_NS <= gap < WAIT_NS + POLL_NS  # "2 s ± clock tick"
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
    """Step 2: rune_pos is the watch's latest position of the same rune number (it moved 1 px, inside moved_px); cycle
    2's fresh read is out of reach, so its approach gets that position too (review RUNE235-U22R1 m1)."""
    approached = []
    real_run = trip_module.Approach.run

    def spy(self, rune_pos, lap, leg, reach=None):
        approached.append(rune_pos)
        return real_run(self, rune_pos, lap, leg, reach)

    monkeypatch.setattr(trip_module.Approach, "run", spy)
    rig = make(rg, monkeypatch, [IN, OUT, IN], [O.FAILED, O.SOLVED])
    rig.sink.on_write = lambda rec: rig.watch.add(rec.end_ns, sighting(pos=(91, 59)))  # pyright: ignore
    _, records = run(rig, RUNE_POS)
    assert records[0].rune_pos == RUNE_POS and records[1].rune_pos == (91, 59)
    assert rig.attempts.outcomes[1]["rune_pos"] == (91, 59)
    assert approached == [(91, 59)] and len(rig.walker.calls) == 1


# ---- Test 4: gone in the wait ----

def test_gone_in_the_wait(rg, monkeypatch):
    gone_at: list[int] = []

    def on_write(rec):
        if rec.attempt == 1:
            gone_at.append(rec.end_ns + S)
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
        rig.watch.add(rec.end_ns + S, sighting(rune=RUNE + 1, pos=(52, 42)))

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result.outcome is O.RUNE_GONE and len(records) == 2
    assert len(rig.attempts.attempts) == 1


def test_absent_but_not_long_enough_is_not_gone(rg, monkeypatch):
    def on_write(rec):
        if rec.attempt == 1:
            rig.watch.add(rec.end_ns + S, sighting(present=False, looks_absent=rig.watch.absent_looks - 1))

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
            rig.clock.alarm_ns = rec.end_ns + S

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.STOPPED, IN)
    rec = records[1]
    assert rec.outcome is O.STOPPED and rec.detail == "stopped in the retry wait"
    assert rec.start_ns == rec.end_ns
    assert rig.clock.alarm_ns is not None
    assert 0 <= rec.start_ns - rig.clock.alarm_ns <= POLL_NS + TICK_NS
    assert len(rig.attempts.attempts) == 1


def test_stop_and_gone_before_the_same_retry_slice_is_stopped(rg, monkeypatch):
    """The stop is checked before the gone rune (C18 step 1's order; review RUNE235-U22R1 m2)."""
    def on_write(rec):
        if rec.attempt == 1:
            rig.clock.alarm_ns = rec.end_ns + S
            rig.watch.add(rec.end_ns + S, sighting(present=False, looks_absent=rig.watch.absent_looks))

    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], on_write=on_write)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.STOPPED, IN)
    rec = records[1]
    assert rec.detail == "stopped in the retry wait" and rec.start_ns == rec.end_ns
    assert rig.clock.alarm_ns is not None and 0 <= rec.start_ns - rig.clock.alarm_ns <= POLL_NS + TICK_NS
    seen = rig.watch.latest()
    assert seen is not None and seen.present is False  # the rune was gone by then too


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
    assert records[0].detail == "walk to (90, 63) stopped"
    assert rig.attempts.attempts == []


def test_attempt_stopped_reads_no_outcome(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [attempt_result(O.STOPPED, detail="stopped before the interact key")])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED, IN)
    assert records[0].detail == "stopped before the interact key"
    assert rig.attempts.outcomes == []


def test_judging_stopped(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [(attempt_result(), judged_as(O.STOPPED, "stopped"))])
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


# ---- Test 8: UNREACHED; C18b piece B2: a trip graph that cannot be built, and a NO_ROUTE ends the trip ----

MOVED = (91, 59)  # RUNE_POS moved 1 px by the watch (inside moved_px, R8): ground (91, 63); IN is in reach of it
UNLINKED_RUNE = (150, 9)  # ground (150, 13): a point no link of the FF2 map reaches (tests G2 and G5)


def build_spy(fail_at: int = 0):
    """A `build_path_graph` for `make`'s `build`: the agent's own, keeping the rune's node's point (the last node) of
    every call in `points`; call `fail_at` (from 1; 0 never) fails with "no character class selected"."""
    points: list[tuple[int, int]] = []

    def build(nodes):
        points.append(list(nodes.values())[-1].minimap_position)
        if len(points) == fail_at:
            return Failure("no character class selected")
        return _ff2().agent.buildPathGraphFor(nodes)

    return build, points


def real_trip_walker(monkeypatch) -> None:
    """Puts the real `TripWalker` back in place of `make`'s FakeWalker (the trip builds it in `run`), so the route
    check is the trip graph's own."""
    monkeypatch.setattr(trip_module, "TripWalker", TripWalker)


def logging_sink() -> tuple[HookSink, list[tuple[str, int]], Callable[[str], None]]:
    """A sink for `make`'s `sink` and a `log` for its `log` that keeps each line with the number of records the sink
    held when it came (C18b rule 4: the line comes before its record)."""
    sink = HookSink()
    logged: list[tuple[str, int]] = []
    return sink, logged, lambda line: logged.append((line, len(sink.attempts)))


def line_4ab(rune_pos: tuple[int, int], ground: tuple[int, int], read: tuple[int, int], dy: int = 1, *,
             no_key: bool) -> str:
    """C18b rule 4's line a (`no_key`) or b, word for word as the plan writes it."""
    return (f"rune 3 at {rune_pos}: the map has no route from where the character stands, {read}, to the rune's "
            f"ground point, {ground}, so the bot cannot go to it; the run stops here"
            + (", and no key was pressed for this rune" if no_key else "")
            + f". {rune_pos} is the centre of the rune's icon on the minimap. {ground} is where the bot takes the rune "
            "to stand. If that point is on the platform under the rune, add a node near it in the map editor; if not, "
            f"the rune's height offset (rune_dy_px, now {dy}) is wrong and has to be measured.")


def line_4c(rune_pos: tuple[int, int], ground: tuple[int, int], text: str, *, no_key: bool) -> str:
    """C18b rule 4's line c, word for word as the plan writes it."""
    return (f"rune 3 at {rune_pos}: the rune's ground point, {ground}, could not be added to the map's routes "
            f"({text}); the run stops here" + (", and no key was pressed for this rune" if no_key else "")
            + f". {rune_pos} is the centre of the rune's icon on the minimap, and {ground} is where the bot takes the "
            "rune to stand on the ground.")


@pytest.mark.parametrize("cycle", [1, 2], ids=["first_cycle", "rebuild_after_a_move"])
def test_trip_graph_failure_stops_the_run(rg, monkeypatch, cycle):
    """T2 (C18b rules 2 and 4): a trip graph that cannot be built, in the first cycle or at the rebuild for a rune the
    watch moved in cycle 2, ends the trip with line 4c through `log`, then one `no_route` record `trip graph:
    <text>`: no read and no key in that cycle, no retry wait after it. The line says "no key was pressed for this
    rune" only in the first cycle (cycle 2 follows an attempt)."""
    build, points = build_spy(fail_at=cycle)
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [IN], [O.FAILED, O.SOLVED], build=build, sink=sink, log=log)
    rig.sink.on_write = lambda rec: rig.watch.add(rec.end_ns, sighting(pos=MOVED))  # pyright: ignore
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, cycle, O.NO_ROUTE, None if cycle == 1 else IN)
    rune_pos, ground = (RUNE_POS, (90, 63)) if cycle == 1 else (MOVED, (91, 63))
    assert logged == [(line_4c(rune_pos, ground, "no character class selected", no_key=cycle == 1), cycle - 1)]
    rec = records[-1]
    assert (rec.outcome, rec.detail) == (O.NO_ROUTE, "trip graph: no character class selected")
    assert (rec.char_pos, rec.read, rec.pressed) == (None, None, None)
    assert rec.rune_pos == (RUNE_POS if cycle == 1 else MOVED)
    assert points == [(90, 63), (91, 63)][:cycle]  # one build per ground point
    assert rig.positions.reads == cycle - 1 and len(rig.attempts.attempts) == cycle - 1  # nothing in the failing cycle
    assert rig.walker.calls == [] and rig.layer.calls == []
    if cycle == 1:
        assert rig.walker.tg is None and rig.clock.sleeps == []


@pytest.mark.parametrize("before", ["stop", "gone"])
def test_the_trip_graph_is_built_after_the_stop_and_gone_checks(rg, monkeypatch, before):
    """C18b rule 2: the first build comes after C18 step 2's stop and gone checks, so a stopped trip or a rune gone
    before the first cycle builds nothing (its record is step 2's, not a `no_route`)."""
    build, points = build_spy(fail_at=1)
    rig = make(rg, monkeypatch, [IN], [O.SOLVED], build=build, watch_script=[] if before == "gone" else None)
    if before == "stop":
        rig.stop.set()
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.STOPPED if before == "stop" else O.RUNE_GONE, None)
    assert points == [] and rig.positions.reads == 0


def test_an_approach_that_ends_no_route_ends_the_trip(rg, monkeypatch):
    """Step 3's end test (C18b rule 4, piece B2): the approach's NO_ROUTE (here rule 3c's: the read after a TIMED_OUT
    walk has no route to the rune's node) ends the trip with its one record, the planner's text as the detail, lost
    None, no attempt, no key and no retry wait."""
    text = "no route from (70, 60) to (90, 63)"
    # rule 3a's check of the fresh read finds a route (None), rule 3c's after the walk none
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1, no_route=[None, text])
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.NO_ROUTE, OUT)
    (rec,) = records
    assert (rec.outcome, rec.detail, rec.char_pos) == (O.NO_ROUTE, text, OUT)
    assert len(rig.walker.calls) == 1 and rig.walker.route_checks == [OUT, OUT]
    assert rig.attempts.attempts == [] and rig.layer.calls == [] and rig.clock.sleeps == []


def test_an_attempt_cycle_that_ends_no_route_ends_the_trip(rg, monkeypatch):
    """Step 7's end list (C18 step 7 with H157's NO_ROUTE, C18b rule 4; `_TRIP_ENDS`): a cycle whose outcome is
    NO_ROUTE ends the trip, with no retry wait. No attempt, outcome read or rope key gives NO_ROUTE in piece B2 (the
    approach's ends the trip at step 3, a build failure before the first cycle), so the attempt's outcome is scripted."""
    rig = make(rg, monkeypatch, [IN], [O.NO_ROUTE, O.SOLVED])
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.NO_ROUTE, IN)
    assert len(rig.attempts.attempts) == 1 and rig.attempts.outcomes == [] and rig.clock.sleeps == []


def test_no_route_before_any_key(rg, monkeypatch):
    """T1 (C18b rules 3a and 4): the fresh read is placed, out of reach and not on a rope, and the trip graph has no
    route from it to the rune's node (the real `TripWalker` on the real trip graph): line 4a once through `log`, then
    one `no_route` record with the planner's text, the read as `char_pos`, the trip ended with `lost` None; no
    walk_leg, no key, no wait."""
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], rune_pos=UNLINKED_RUNE, sink=sink, log=log)
    real_trip_walker(monkeypatch)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig, UNLINKED_RUNE)
    assert result == TripResult(RUNE, 1, O.NO_ROUTE, OUT)
    # the rune's number, both points named, the read, "no route", the no-key clause, the map editor, rune_dy_px's value;
    # before the record
    assert logged == [("rune 3 at (150, 9): the map has no route from where the character stands, (70, 60), to the "
                       "rune's ground point, (150, 13), so the bot cannot go to it; the run stops here, and no key was "
                       "pressed for this rune. (150, 9) is the centre of the rune's icon on the minimap. (150, 13) is "
                       "where the bot takes the rune to stand. If that point is on the platform under the rune, add a "
                       "node near it in the map editor; if not, the rune's height offset (rune_dy_px, now 1) is wrong "
                       "and has to be measured.", 0)]
    assert logged[0][0] == line_4ab(UNLINKED_RUNE, (150, 13), OUT, no_key=True)  # the helper the other tests use
    (rec,) = records
    assert (rec.outcome, rec.detail) == (O.NO_ROUTE, "no path from (70, 60) to (150, 13)")
    assert (rec.char_pos, rec.rune_pos, rec.read, rec.pressed) == (OUT, UNLINKED_RUNE, None, None)
    assert rig.positions.reads == 1 and rig.layer.calls == [] and rig.clock.sleeps == []
    assert rig.attempts.attempts == []


def test_in_reach_needs_no_route(rg, monkeypatch):
    """T3 (C18b rule 3, "in reach comes first"): a fresh read in reach of the rune gets the attempt with no route check,
    though the check (scripted here) would find no route."""
    ground = ground_point(UNLINKED_RUNE, RuneParams())
    rig = make(rg, monkeypatch, [ground], [O.SOLVED], rune_pos=UNLINKED_RUNE,
               no_route=["no path from (150, 13) to (150, 13)"])
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig, UNLINKED_RUNE)
    assert result == TripResult(RUNE, 1, O.SOLVED, ground)
    assert rig.walker.route_checks == [] and rig.walker.calls == []
    assert len(rig.attempts.attempts) == 1 and records[0].char_pos == ground


@pytest.mark.parametrize("bad", [STALE, "miss"])
def test_bad_pictures_are_not_a_verdict(rg, monkeypatch, bad):
    """T4 (C18b rule 3, H152): while the trip's fresh read gets no usable picture there is no route check, no record
    and no key; the good placed read after it gets the check (no route here: one `no_route` record from that read).
    Bad pictures for 10 s in a row end the trip BAD_MINIMAP with no route check, never NO_ROUTE."""
    text = "no path from (70, 60) to (90, 63)"
    rig = make(rg, monkeypatch, [bad, bad, bad, OUT], [O.SOLVED], no_route=[text])
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.NO_ROUTE, OUT)
    (rec,) = records
    assert (rec.outcome, rec.detail, rec.char_pos) == (O.NO_ROUTE, text, OUT)
    assert rig.positions.reads == 4 and rig.walker.route_checks == [OUT]  # the one good read, checked once
    assert rig.walker.calls == [] and rig.layer.calls == []

    logged: list[str] = []
    rig = make(rg, monkeypatch, [bad], [O.SOLVED], no_route=[text], log=logged.append)  # AlarmClock caps it
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, None)
    (rec,) = records
    assert rec.outcome is O.BAD_MINIMAP and [rec.detail] == logged
    assert rig.walker.route_checks == [] and rig.walker.calls == [] and rig.layer.calls == []
    assert 10 * S <= rig.positions.times[-1] - rec.start_ns < 10 * S + POLL_NS


@pytest.mark.parametrize("rule", ["3b", "3c"])
def test_no_route_later_in_the_trip(rg, monkeypatch, rule):
    """T9 (C18b rules 3b, 3c and 4): an approach that ends NO_ROUTE after its walk_leg (3b: the step-5 read, placed on
    another platform, sends the loop back and has no route; 3c: the read after a TIMED_OUT walk has none) → line 4b
    through `log`, without "no key was pressed for this rune", then one `no_route` record (the planner's text, the
    checked read as `char_pos`); the trip ends with no attempt, no key and no retry wait."""
    text = "no path from the read to (90, 63)"
    sink, logged, log = logging_sink()
    if rule == "3b":  # rule 3a passes the fresh read OUT; the walk_leg reaches; the step-3 read is on mid-right
        read = UP_THERE
        rig = make(rg, monkeypatch, [OUT, UP_THERE], [O.SOLVED], no_route=[None, text], sink=sink, log=log)
    else:  # rule 3a passes OUT; the walk times out with a move; rule 3c's read (OUT again) has no route
        read = OUT
        rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1,
                   no_route=[None, text], sink=sink, log=log)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.NO_ROUTE, read)
    assert logged == [(line_4ab(RUNE_POS, (90, 63), read, no_key=False), 0)]
    (rec,) = records
    assert (rec.outcome, rec.detail, rec.char_pos) == (O.NO_ROUTE, text, read)
    assert len(rig.walker.calls) == 1 and rig.walker.route_checks == [OUT, read]
    assert rig.attempts.attempts == [] and rig.layer.calls == [] and rig.clock.sleeps == []


@pytest.mark.parametrize("first", ["walk_leg", "attempt"])
def test_no_route_in_a_later_cycle_drops_the_no_key_claim(rg, monkeypatch, first):
    """T11 (RDEST242-PR m8; C18b rules 3a and 4): cycle 1 made a walk_leg (its approach ended UNREACHED, not lost), or
    no walk_leg but an attempt (its fresh read was in reach, Space went out, FAILED); in cycle 2 the fresh read is
    placed, out of reach and has no route (rule 3a) → line 4b, without "no key was pressed for this rune"."""
    text = "no path from (70, 60) to (90, 63)"
    sink, logged, log = logging_sink()
    if first == "walk_leg":  # cycle 1: rule 3a passes OUT, the walk times out with a move, rule 3c's read passes too
        rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1,
                   no_route=[None, None, text], sink=sink, log=log)
        outcomes, checks, walks, tries = [O.UNREACHED, O.NO_ROUTE], [OUT] * 3, 1, 0
    else:  # cycle 1: the fresh read is in reach, the attempt FAILED
        rig = make(rg, monkeypatch, [IN, OUT], [O.FAILED, O.SOLVED], no_route=[text], sink=sink, log=log)
        outcomes, checks, walks, tries = [O.FAILED, O.NO_ROUTE], [OUT], 0, 1
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.NO_ROUTE, OUT)
    assert [rec.outcome for rec in records] == outcomes
    assert (records[1].detail, records[1].char_pos) == (text, OUT)
    assert logged == [(line_4ab(RUNE_POS, (90, 63), OUT, no_key=False), 1)]
    assert rig.walker.route_checks == checks
    assert len(rig.walker.calls) == walks and len(rig.attempts.attempts) == tries


def test_the_no_route_line_names_the_rune_where_the_watch_last_saw_it(rg, monkeypatch):
    """B3Ra O2 (C18b rules 2, 3a and 4): the rune moved 1 px after cycle 1's attempt (MOVED, ground (91, 63)); in cycle 2
    rule 3a's line 4b and its record name the rune's new position and ground point, not the first sighting's."""
    text = "no path from (70, 60) to (91, 63)"
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [IN, OUT], [O.FAILED, O.SOLVED], no_route=[text], sink=sink, log=log)
    rig.sink.on_write = lambda rec: rig.watch.add(rec.end_ns, sighting(pos=MOVED))  # pyright: ignore
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.NO_ROUTE, OUT)
    assert [rec.outcome for rec in records] == [O.FAILED, O.NO_ROUTE]
    assert logged == [(line_4ab(MOVED, (91, 63), OUT, no_key=False), 1)]
    assert records[1].rune_pos == MOVED and rig.walker.route_checks == [OUT]


def test_an_approach_that_made_no_walk_keeps_the_no_key_claim(rg, monkeypatch):
    """C18b rule 4's flag (review of RUNE247-C18bB3a2): with approach_legs 0 the approach ends UNREACHED (not lost)
    before any walk_leg, so in cycle 2, after the retry wait, rule 3a's no route still gives line 4a: the trip has
    made no walk_leg and no attempt, and no key went out."""
    text = "no path from (70, 60) to (90, 63)"
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], no_route=[None, text], sink=sink, log=log,
               params=RuneParams(approach_legs=0))
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.NO_ROUTE, OUT)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.NO_ROUTE]
    assert records[0].detail == "off the rune's platform after 0 walks to (90, 63)"
    assert logged == [(line_4ab(RUNE_POS, (90, 63), OUT, no_key=True), 1)]
    assert rig.walker.calls == [] and rig.attempts.attempts == [] and rig.layer.calls == []


@pytest.mark.parametrize("line", ["4a", "4c"])
def test_a_second_trip_of_the_rune_drops_the_no_key_claim(rg, monkeypatch, line):
    """Ruling RUNE248-NOKEY-D1 = B (C18b rule 4): the flag is kept per rune number in the run, not per trip. Rune 3's
    trip 1 pressed keys (its fresh read in reach, the attempt SOLVED); trip 2 of the same rune (C19's test 9: the rune
    still shown after SOLVED) ends at a no-route line before any walk_leg or attempt of its own, from rule 3a's check
    of its placed, out-of-reach fresh read (4a) or from a trip graph that cannot be built (4c), and the line has no
    "no key was pressed for this rune". A flag kept per trip would print the clause, which trip 1's keys make false."""
    text = "no path from (70, 60) to (90, 63)"
    build, points = build_spy(fail_at=2 if line == "4c" else 0)  # 4c: trip 2's build, the second, fails
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [IN, OUT], [O.SOLVED], no_route=[text], build=build, sink=sink, log=log)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    first, records = run(rig)
    assert first == TripResult(RUNE, 1, O.SOLVED, IN)
    assert len(rig.attempts.attempts) == 1 and logged == []  # trip 1: one attempt (Space and the arrows), no line
    second = rig.trip.run(sighting(), 1, 3)
    later = list(rig.sink.attempts)[len(records):]
    kept(second, later)
    if line == "4a":
        expected = line_4ab(RUNE_POS, (90, 63), OUT, no_key=False)
        assert second == TripResult(RUNE, 1, O.NO_ROUTE, OUT)
        assert (later[0].detail, later[0].char_pos) == (text, OUT)
    else:
        expected = line_4c(RUNE_POS, (90, 63), "no character class selected", no_key=False)
        assert second == TripResult(RUNE, 1, O.NO_ROUTE, None)
        assert (later[0].detail, later[0].char_pos) == ("trip graph: no character class selected", None)
    assert logged == [(expected, 1)]  # trip 2's line, after trip 1's one record, without the no-key clause
    assert points == [(90, 63), (90, 63)]  # trip 2 built its own trip graph
    assert rig.walker.route_checks == ([OUT] if line == "4a" else [])
    assert rig.walker.calls == [] and len(rig.attempts.attempts) == 1  # trip 2: no walk_leg and no attempt


def test_a_second_trip_after_a_walk_with_no_attempt_drops_the_no_key_claim(rg, monkeypatch):
    """NOKEYB's survivor M_leg (C18b rule 4, Ruling RUNE248-NOKEY-D1 = B): trip 1 of rune 3 made a walk_leg and no attempt
    (a stop came with the walk_leg and ended it STOPPED); trip 2 of the same rune number, after the stop is cleared,
    ends at rule 3a's no route, and its line 4b says nothing of "no key was pressed for this rune": the walk_leg site
    keeps the per-rune flag too, not only the attempt site."""
    text = "no path from (70, 60) to (90, 63)"
    sink, logged, log = logging_sink()
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], no_route=[None, text], sink=sink, log=log)
    rig.walker.on_call = lambda k: rig.stop.set()  # the stop comes with trip 1's first walk_leg
    rig.positions.on_read = lambda k: rig.stop.set() if k == 60 else None  # read cap: a looping trip ends STOPPED
    first, records = run(rig)
    assert first.outcome is O.STOPPED and len(rig.walker.calls) == 1
    assert rig.attempts.attempts == [] and logged == []  # trip 1: a walk_leg, no attempt, no line
    rig.stop.clear()
    rig.walker.on_call = None
    second = rig.trip.run(sighting(), 1, 3)
    assert second == TripResult(RUNE, 1, O.NO_ROUTE, OUT)
    assert logged == [(line_4ab(RUNE_POS, (90, 63), OUT, no_key=False), len(records))]  # trip 1's records, then the line
    assert rig.walker.route_checks == [OUT, OUT] and len(rig.walker.calls) == 1 and rig.attempts.attempts == []


def test_a_new_watch_number_of_the_rune_drops_the_no_key_claim(rg, monkeypatch):
    """The watch gave one rune the numbers 3, 4 and 5, and only number 4's trip pressed keys. The claim is about the rune,
    so number 5's no-route line must not make it."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [IN, OUT], [O.SOLVED], no_route=["no path"], log=logged.append)
    rig.trip.see(sighting())
    ends = []
    for number in (4, 5):
        seen = replace(sighting(number), last_seen_ns=rig.clock.now + S)
        rig.watch.add(rig.clock.now, seen)
        ends.append(rig.trip.run(seen, 1, 3).outcome)
    assert ends == [O.SOLVED, O.NO_ROUTE]
    assert "the run stops here" in logged[-1] and "no key was pressed" not in logged[-1]


T12_RUNE = (90, 56)  # with rune_dy_px 4 its ground point is (90, 63), 7 px below the icon's centre


@pytest.mark.parametrize("line", ["4a", "4c"])
def test_the_no_route_line_names_both_points(rg, monkeypatch, line):
    """T12 (ruling RDEST242-ADJREV (a)): with rune_dy_px 4, line 4a (rule 3a's check, before any key) and line 4c (a
    trip graph that cannot be built) name `rune_pos` as the centre of the rune's icon and `ground_point(rune_pos,
    params)`, 7 px lower, as where the bot takes the rune to stand; line 4a gives "rune_dy_px" with its value, 4.
    Line 4c, as the plan words it, has no rune_dy_px: its ground point carries the offset."""
    params = RuneParams(rune_dy_px=4)
    ground = ground_point(T12_RUNE, params)
    assert ground == (90, 63)
    sink, logged, log = logging_sink()
    if line == "4a":
        rig = make(rg, monkeypatch, [OUT], [O.SOLVED], rune_pos=T12_RUNE, no_route=["no path"], sink=sink, log=log,
                   params=params)
        want = line_4ab(T12_RUNE, ground, OUT, 4, no_key=True)
        assert "(90, 56) is the centre of the rune's icon on the minimap. (90, 63) is where the bot takes" in want
        assert "(rune_dy_px, now 4)" in want
    else:
        build, _ = build_spy(fail_at=1)
        rig = make(rg, monkeypatch, [OUT], [O.SOLVED], rune_pos=T12_RUNE, build=build, sink=sink, log=log,
                   params=params)
        want = line_4c(T12_RUNE, ground, "no character class selected", no_key=True)
        assert "(90, 56) is the centre of the rune's icon on the minimap, and (90, 63) is where the bot takes" in want
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig, T12_RUNE)
    assert result.outcome is O.NO_ROUTE and records[0].rune_pos == T12_RUNE
    assert logged == [(want, 0)]
    assert want.startswith("rune 3 at (90, 56): ")


@pytest.mark.parametrize("moved", [False, True], ids=["same_rune_pos", "moved_1_px_in_cycle_2"])
def test_graph_kept_and_rebuilt(rg, monkeypatch, moved):
    """T6 (C18b rule 2): over 3 cycles the trip graph is built once for the rune's ground point and kept (the two
    walk_legs go to the same node object); a rune the watch moved 1 px in cycle 2 gets a second build, once, and
    the next walk_leg aims at the new point's node."""
    build, points = build_spy()
    rig = make(rg, monkeypatch, [IN, OUT, IN, OUT, IN], [O.FAILED, O.FAILED, O.SOLVED], build=build)
    if moved:
        rig.sink.on_write = lambda rec: rig.watch.add(rec.end_ns, sighting(pos=MOVED))  # pyright: ignore
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.FAILED, O.FAILED, O.SOLVED]
    assert points == ([(90, 63), (91, 63)] if moved else [(90, 63)])
    dsts = [call[3] for call in rig.walker.calls]  # cycles 2 and 3 approach (their fresh reads are OUT)
    assert [dst.minimap_position for dst in dsts] == [(91, 63) if moved else (90, 63)] * 2
    tg = rig.walker.tg
    assert tg is not None and dsts[0] is dsts[1] and dsts[0] is tg.node
    assert rig.walker.route_checks == [OUT, OUT]  # rule 3a in cycles 2 and 3, on the graph of that cycle


# ---- T7: the walk back onto the map (C18b rule 6) ----

@functools.cache
def _ledge() -> tuple[tuple[int, int], tuple[int, int]]:
    """G7's ledge point and the floor node under it, computed from the map as test_trip_graph.py's `ledge` does:
    straight above the first floor node (node_map order) by half the class's vertical reach, where the map's `attach`
    places no read."""
    ff2 = _ff2()
    nodes = list(ff2.agent.node_map.values())
    floor_y = max(node.minimap_position[1] for node in nodes)
    for node in nodes:
        x, y = node.minimap_position
        point = (x, y - ff2.rg.reach_v // 2)
        if y == floor_y and not is_successful(attach(ff2.rg, point)):
            return point, node.minimap_position
    pytest.fail("no floor node has a point above it that the map cannot place")


def _icon(ground: tuple[int, int]) -> tuple[int, int]:
    """The rune whose ground point is `ground`."""
    return ground[0], ground[1] - DOT_TO_FOOT_PX - RuneParams().rune_dy_px


BACK, NODE = "back_node", "the rune's node"  # where a walk_leg went: rule 6's walk back, or the approach's walk


@pytest.mark.parametrize("case", ["solved_off_the_map", "solved_where_the_standing_rule_places",
                                  "solved_where_attach_places", "solved_at_the_rune_node", "gone_in_the_retry_wait",
                                  "gone_before_the_attempt", "stopped_in_the_retry_wait", "link_down", "no_route",
                                  "lost", "walk_back_timed_out", "rune_node_is_a_map_node", "no_back_node"])
def test_walk_back_onto_the_map(rg, monkeypatch, case):
    """T7 (C18b rule 6): a trip at G7's ledge that ends SOLVED, or RUNE_GONE (in the retry wait, or at the look before
    cycle 2's attempt, just after the wait), from a last read the map's own graph places by neither `attach` nor
    `attach_standing` makes one more walk_leg, to `back_node`, with no record and no line; its result stays as it was,
    also when that walk times out with no move. The same for a SOLVED trip whose read is the rune's own node, 2 px
    below G7's point, which the trip graph places by `attach`: the map's own graph decides, not the trip graph. No
    walk back from a read one of the two places (G7's point itself, which the standing rule snaps onto the platform
    above it; a read just beyond a platform's end, which `attach` places), after STOPPED, LINK_DOWN, NO_ROUTE or a
    lost end, for a rune whose ground point is a map node (`added` False), or when `back_node` finds no map node."""
    ledge, floor = _ledge()
    lx, ly = ledge
    off_map = (lx - int(RuneParams().reach_px), ly)  # in reach of the ledge rune, at the reach_px edge
    beyond_end = (lx - 1, ly - 3)
    for read, by_attach, by_standing in ((off_map, False, False), (ledge, False, True), (beyond_end, True, False)):
        assert in_reach(read, _icon(ledge), RuneParams())
        assert (is_successful(attach(rg, read)), is_successful(attach_standing(rg, read))) == (by_attach, by_standing)
    at_node = (lx, ly + 2)  # (48, 52) on FF2: the rune's own node and the read on it; the map places it by neither
    assert not is_successful(attach(rg, at_node)) and not is_successful(attach_standing(rg, at_node))
    unlinked = (150, 13)  # UNLINKED_RUNE's ground point: no link reaches it, and the map places no read there
    assert not is_successful(attach(rg, unlinked)) and not is_successful(attach_standing(rg, unlinked))
    timed_out = {"legs": (LegOutcome.TIMED_OUT,), "leg_moves": 1}  # rule 3c's read after a walk with a move
    # case: (ground point, reads, attempts, make's kwargs, then, (attempts, outcome, end_pos, lost), walks)
    table = {
        "solved_off_the_map": (ledge, [off_map], [O.SOLVED], {}, None, (1, O.SOLVED, off_map, None), [BACK]),
        "solved_where_the_standing_rule_places": (ledge, [ledge], [O.SOLVED], {}, None, (1, O.SOLVED, ledge, None),
                                                  []),
        "solved_where_attach_places": (ledge, [beyond_end], [O.SOLVED], {}, None, (1, O.SOLVED, beyond_end, None), []),
        "solved_at_the_rune_node": (at_node, [at_node], [O.SOLVED], {}, None, (1, O.SOLVED, at_node, None), [BACK]),
        "gone_in_the_retry_wait": (ledge, [off_map], [O.FAILED, O.SOLVED], {}, "gone",
                                   (2, O.RUNE_GONE, off_map, None), [BACK]),
        "gone_before_the_attempt": (ledge, [off_map], [O.FAILED, O.SOLVED], {}, "gone_after_the_wait",
                                    (2, O.RUNE_GONE, off_map, None), [BACK]),
        "stopped_in_the_retry_wait": (ledge, [off_map], [O.FAILED, O.SOLVED], {}, "stop",
                                      (2, O.STOPPED, off_map, None), []),
        "link_down": (ledge, [off_map], [O.LINK_DOWN, O.SOLVED], {}, None, (1, O.LINK_DOWN, off_map, None), []),
        "no_route": (ledge, [OUT, (lx - 8, ly)], [O.SOLVED], {**timed_out, "no_route": [None, "no path"]}, None,
                     (1, O.NO_ROUTE, (lx - 8, ly), None), [NODE]),  # 1 px out of reach: in reach needs no route
        "lost": (ledge, [OUT, off_map], [O.SOLVED], {"legs": (LegOutcome.TIMED_OUT,)}, None,
                 (1, O.UNREACHED, off_map, "no_position"), [NODE]),
        "walk_back_timed_out": (ledge, [off_map], [O.SOLVED], {"legs": (LegOutcome.TIMED_OUT,)}, None,
                                (1, O.SOLVED, off_map, None), [BACK]),
        "rune_node_is_a_map_node": (floor, [OUT, off_map], [O.SOLVED], timed_out, "gone",
                                    (2, O.RUNE_GONE, off_map, None), [NODE]),
        "no_back_node": (unlinked, [unlinked], [O.SOLVED], {}, None, (1, O.SOLVED, unlinked, None), []),
    }
    ground, reads, attempts, kwargs, then, (n, outcome, end_pos, lost), walks = table[case]
    rune = _icon(ground)
    sink, logged, log = logging_sink()

    def on_write(rec):  # 0.25 s into the retry wait after cycle 1: the rune goes, or the stop comes
        if rec.attempt == 1 and then == "gone":
            rig.watch.add(rec.end_ns + S // 4, sighting(pos=rune, present=False, looks_absent=rig.watch.absent_looks))
        elif rec.attempt == 1 and then == "stop":
            rig.clock.alarm_ns = rec.end_ns + S

    sink.on_write = on_write
    rig = make(rg, monkeypatch, reads, attempts, rune_pos=rune, sink=sink, log=log, **kwargs)
    if then == "gone_after_the_wait":  # the retry wait ends with the rune still there; step 2's look finds it gone
        wait = rig.trip._retry_wait

        def wait_then_gone(trip, prev_end_ns, wait_s):
            ended = wait(trip, prev_end_ns, wait_s)
            if ended is None:
                rig.watch.add(rig.clock.now, sighting(pos=rune, present=False, looks_absent=rig.watch.absent_looks))
            return ended

        monkeypatch.setattr(rig.trip, "_retry_wait", wait_then_gone)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 20 else None  # read cap: a looping trip ends STOPPED
    result, records = run(rig, rune, lost=lost)
    if then is not None and then.startswith("gone"):
        assert records[-1].detail == ("rune gone before the attempt" if then == "gone_after_the_wait"
                                      else "rune gone during the retry wait")
    assert result == TripResult(RUNE, n, outcome, end_pos, lost)  # the walk back changes nothing in the result
    assert len(records) == n and records[-1].outcome is outcome  # and writes no record
    tg = rig.walker.tg
    assert tg is not None and tg.added is (case != "rune_node_is_a_map_node")
    if case == "solved_at_the_rune_node":  # the trip graph places the read, so only the map's own graph says walk back
        assert is_successful(attach(tg.rg, at_node))
    back = back_node(tg, trip_map(rg))
    assert (back is None) is (case == "no_back_node")
    if BACK in walks:
        assert back is not None and back is not tg.node and any(back is node for node in _ff2().agent.node_map.values())
    want = [back if walk == BACK else tg.node for walk in walks]
    assert [call[:3] for call in rig.walker.calls] == [(1, 2, None)] * len(want)
    assert len(rig.walker.calls) == len(want) and all(call[3] is node for call, node in zip(rig.walker.calls, want))
    assert [line for line, _ in logged] == ([line_4ab(rune, ground, result.end_pos, no_key=False)] if case == "no_route"
                                            else [])  # no line of the walk back's own


def test_unreached_with_a_target_retries(rg, monkeypatch):
    rig = make(rg, monkeypatch, [OUT, IN], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.SOLVED]
    assert records[0].detail == "walk to (90, 63) timed out" and records[0].read is None
    assert UNREACHED_NS <= records[1].start_ns - records[0].end_ns < UNREACHED_NS + POLL_NS
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)


def test_unreached_is_retried_with_no_limit(rg, monkeypatch):
    """C18b test T5 (DC5, orch240-3: "Keep trying every 8 seconds with no limit"; H193 made the 8 s 0.5 s): every walk_leg times out after a
    move and every read is OUT, which the route check passes (rule 3c), so each cycle ends UNREACHED, not lost. Twelve
    such records, 0.5 s apart, and the trip still runs: record 12's write sets the alarm, so cycle 13's retry wait is
    the one that ends it, STOPPED. Read cap: a stop at read 40 (the 12 cycles read 24 times)."""
    def on_write(rec):
        if rec.attempt == 12:
            rig.clock.alarm_ns = rec.end_ns + S // 4

    rig = make(rg, monkeypatch, [OUT], [O.SOLVED], legs=(LegOutcome.TIMED_OUT,), leg_moves=1, on_write=on_write)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 40 else None
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.UNREACHED] * 12 + [O.STOPPED]
    unreached, last = records[:12], records[12]
    assert [(rec.outcome, rec.detail, rec.char_pos, rec.read) for rec in unreached] == (
        [(O.UNREACHED, "walk to (90, 63) timed out", OUT, None)] * 12)
    for before, after in zip(unreached, unreached[1:]):
        assert UNREACHED_NS <= after.start_ns - before.end_ns < UNREACHED_NS + POLL_NS
    assert (last.outcome, last.detail) == (O.STOPPED, "stopped in the retry wait")
    assert rig.clock.alarm_ns == unreached[-1].end_ns + S // 4 <= last.start_ns < unreached[-1].end_ns + UNREACHED_NS  # in cycle 13's wait
    assert result == TripResult(RUNE, 13, O.STOPPED, OUT)
    assert len(rig.walker.calls) == 12 and all(call[3] is rig.walker.tg.node for call in rig.walker.calls)
    assert rig.walker.route_checks == [OUT] * 24  # the fresh read (3a) and the read after the timed-out walk (3c)
    assert rig.positions.reads == 24 and not rig.attempts.attempts and rig.layer.calls == []


@pytest.mark.parametrize("legs, moves, off_graph, source", [
    ((LegOutcome.TIMED_OUT,), 0, 0, "no_position"),
    ((LegOutcome.TIMED_OUT,), 0, 1, "off_graph"),
    ((LegOutcome.OFF_MAP,), 0, 0, "off_map"),
])
def test_lost_character_ends_the_trip(rg, monkeypatch, legs, moves, off_graph, source):
    rig = make(rg, monkeypatch, [OUT, IN], [O.SOLVED], legs=legs, leg_moves=moves, off_graph=off_graph)
    result, records = run(rig, lost=source)
    # C18b rule 3a checks the fresh read OUT before the approach; rule 3c: after a TIMED_OUT walk the approach reads
    # once more (IN here) and asks the route check, which passes it, so the trip still ends lost; an OFF_MAP walk ends
    # with no read
    timed_out = legs[0] is LegOutcome.TIMED_OUT
    assert result == TripResult(RUNE, 1, O.UNREACHED, IN if timed_out else OUT, source)
    assert rig.walker.route_checks == ([OUT, IN] if timed_out else [OUT])
    assert len(records) == 1 and rig.attempts.attempts == [] and rig.clock.sleeps == []


def test_bad_pictures_in_the_approach_end_the_trip_bad_minimap_at_10_s(rg, monkeypatch):
    """H152 replaced H44's 2 s give-up and retry (a bad picture is still not a lost character): an approach whose
    reads stay bad for 10 s in a row after its walk_leg ends the trip, and the run, BAD_MINIMAP, its end line logged
    once and kept as the record's detail; no retry wait and no attempt."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [OUT, "miss"], [O.SOLVED], log=logged.append)
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, OUT)
    (rec,) = records
    assert rec.outcome is O.BAD_MINIMAP and [rec.detail] == logged
    assert "while the bot was walking to the rune at (90, 59) on the minimap" in rec.detail
    assert rig.attempts.attempts == [] and len(rig.walker.calls) == 1
    assert 10 * S <= rig.positions.times[-1] - rig.walker.times[0] < 10 * S + POLL_NS


@pytest.mark.parametrize("bad", [STALE, "miss"])
def test_bad_pictures_at_the_fresh_read_end_the_trip_bad_minimap_at_10_s(rg, monkeypatch, bad):
    """Step 3's fresh read waits for a good read, with no 2 s give-up and no approach after it (H152): 10 s of bad
    pictures in a row from the step's start end the trip BAD_MINIMAP, the end line in the record; no walk_leg, no
    Space."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [bad], [O.SOLVED], log=logged.append)
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, None)
    (rec,) = records
    assert (rec.outcome, rec.char_pos) == (O.BAD_MINIMAP, None) and [rec.detail] == logged
    assert rec.detail.startswith("minimap problem: the minimap picture was bad for 10 s in a row while the bot was "
                                 "walking to the rune at (90, 59) on the minimap")
    assert rig.walker.calls == [] and rig.attempts.attempts == [] and rig.layer.calls == []
    assert 10 * S <= rig.positions.times[-1] - rec.start_ns < 10 * S + POLL_NS


@pytest.mark.parametrize("n_stale, min_span_s", [(1, 0.0), (60, 2.5)], ids=["one_stale_read", "3_s_of_stale_reads"])
def test_a_stale_fresh_read_after_an_attempt_and_the_retry_wait_does_not_stop_the_trip(rg, monkeypatch, n_stale,
                                                                                      min_span_s):
    """BADPIC235 PLANR C1 (PLANRR m-e): the fresh read starts a new wait. Cycle 2's first read is STALE after the
    attempt (panel_wait_s 2 s + burst_s 1.2 s + outcome_window_s 3 s here) and the 2 s retry wait, 8.2 s with no
    approach read: it adds microseconds, not those 8.2 s, and the good read after it goes on. The second case keeps
    the picture STALE for 3 s after the retry wait (BADPIC245-R2b1R m1): the restart must come at step 3's read, not
    before the retry wait, which would count the wait's 2 s too."""
    logged: list[str] = []
    p = RuneParams()
    rig = make(rg, monkeypatch, [IN, *[STALE] * n_stale, IN], [O.FAILED, O.SOLVED], log=logged.append)
    rig.attempts.on_attempt = lambda k: rig.clock.sleep(p.panel_wait_s + p.burst_s + p.outcome_window_s) if k == 1 \
        else None
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    assert [rec.outcome for rec in records] == [O.FAILED, O.SOLVED] and logged == []
    assert rig.positions.reads == n_stale + 2
    times = rig.positions.times
    assert times[1] - records[0].end_ns >= round(p.retry_wait_s * S)  # the first STALE read came after the retry wait
    assert times[n_stale] - times[1] >= round(min_span_s * S)  # and the STALE reads span at least min_span_s


def test_a_long_walk_leg_in_the_trips_approach_then_a_stale_read_does_not_stop_the_trip(rg, monkeypatch):
    """BADPIC235 PLANR C1 (row R2b): the approach's wait starts again when its walk_leg returns. The fresh read is out
    of reach, so the trip's approach walks; its walk_leg takes 30 s of fake time here, longer than any can (H153's
    20 s leg limit), and the approach's first read after it is STALE: that read adds microseconds, not the walker's
    30 s, and the good read after it is in reach and goes on to the attempt."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [OUT, STALE, IN], [O.SOLVED], log=logged.append)
    rig.walker.on_call = lambda k: rig.clock.sleep(30.0)
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.SOLVED, IN) and logged == []
    (rec,) = records
    assert (rec.outcome, rec.char_pos) == (O.SOLVED, IN)
    assert len(rig.walker.calls) == 1 and rig.positions.reads == 3 and len(rig.attempts.attempts) == 1
    assert rig.positions.times[1] - rig.walker.times[0] >= 30 * S  # the STALE read came after the 30 s walk_leg


# ---- Test 9: saving bursts and outcome cases (C18 step 5, build unit U23a) ----
# Every trip here runs on `make`'s AlarmClock, which fails the test after 10 fake minutes or 200 000 clock reads, so
# a mutant that loops cannot hang it. Every file goes into pytest's tmp_path, and the tests chdir there too, so a
# write to a relative path (a default `data/`) lands where the test sees it.

def picture(seed: int, shape: tuple[int, int, int] = (6, 8, 3)) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, shape, dtype=np.uint8)


BURST = ((picture(1), 11 * S), (picture(2), 12 * S), (picture(3), 13 * S))  # BGR full frames, as C16 takes them
MINIMAPS = ((picture(4, (5, 7, 3)), 21 * S), (picture(5, (5, 7, 3)), 22 * S))  # RGB, as C17 copies them
PANEL = (picture(6, (200, 400, 3)), 31 * S)  # the BGR full frame at the window's end
PANEL_XYXY = (100, 100, 300, 140)


def saving(outcome: AttemptOutcome = O.FAILED, **fields) -> tuple:
    """A `ScriptedAttempts` entry: an attempt that took a burst and sent its keys, and its judging with two minimaps,
    the second a look, and a panel frame. `fields` replace any field of the attempt."""
    values: dict = dict(detail="arrow 1: spun", burst=BURST, panel_xyxy=PANEL_XYXY, t_space_ns=5 * S,
                        t_panel_ns=6 * S, t_keys_done_ns=7 * S)
    values.update(fields)
    return (attempt_result(**values),
            judged_as(outcome, "panel still shown", minimaps=MINIMAPS, first_clear=1, dots=((9, 4),), panel_frame=PANEL))


def same_frames(got, want) -> bool:
    return [t for _, t in got] == [t for _, t in want] and all(np.array_equal(a, b) for (a, _), (b, _) in zip(got, want))


def files_under(root: Path) -> list[str]:
    """Every file under `root`, as its path relative to `root` with `/`, sorted."""
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if p.is_file())


def spy_case_saves(monkeypatch) -> list[Path]:
    """Wraps the real `save_outcome_case` in `trip`'s namespace; the list gets the folder of every call."""
    calls: list[Path] = []

    def spy(directory, *args):
        calls.append(Path(directory))
        return save_outcome_case(directory, *args)

    monkeypatch.setattr(trip_module, "save_outcome_case", spy)
    return calls


def test_saves_the_burst_and_the_outcome_case(rg, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "data" / "runes"
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED), saving(O.SOLVED)], save_dir=save_dir)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    for n, rec in enumerate(records, start=1):
        burst = save_dir / f"rune003_trip01_attempt{n:03d}" / "burst"
        assert rec.burst_dir == str(burst)
        assert same_frames(load_frames(burst, rgb=False).unwrap(), BURST)
        assert rec.detail == "arrow 1: spun; panel still shown"  # no save text: both saves worked
    cases = load_outcome_cases(save_dir).unwrap()
    assert [case.name for case in cases] == ["rune003_trip01_attempt001/outcome",
                                             "rune003_trip01_attempt002/outcome"]
    for case, read_as in zip(cases, ("failed", "solved")):
        assert (case.rune_pos, case.panel_xyxy, case.t_keys_done_ns, case.t_space_ns, case.t_panel_ns) == (
            RUNE_POS, PANEL_XYXY, 7 * S, 5 * S, 6 * S)
        assert (case.read_as, case.detail, case.expected) == (read_as, "panel still shown", None)
        assert case.read_params == {"outcome_window_s": 3.0, "gone_frames": 5, "outcome_poll_s": 0.02,
                                    "outcome_spot_px": 4, "clear_px": 9, "clear_look_s": 1.5,
                                    "look_limit_s": 4.0}  # the defaults: this trip ran with them
        assert same_frames(case.minimaps, MINIMAPS)
        assert (case.first_clear, case.dots) == (1, ((9, 4),))
        assert np.array_equal(case.panel_frame, PANEL[0][60:180, 60:340])  # PANEL_XYXY and 40 px around it
    # Nothing written anywhere but the two attempt folders under save_dir (hard rule 8: C20's save_dir is in data/).
    written = files_under(tmp_path)
    assert written and all(path.startswith(("data/runes/rune003_trip01_attempt001/",
                                            "data/runes/rune003_trip01_attempt002/"))
                           for path in written)
    assert sorted(p.name for p in save_dir.iterdir()) == ["rune003_trip01_attempt001", "rune003_trip01_attempt002"]
    assert all(sorted(p.name for p in (save_dir / name).iterdir()) == ["burst", "outcome"]
               for name in ("rune003_trip01_attempt001", "rune003_trip01_attempt002"))


def test_panel_picture_is_cut_and_saved_without_a_burst(rg, monkeypatch, tmp_path):
    """Without it a round with four still arrows, or one that typed nothing, leaves no picture of its arrows. A folder that
    cannot be written costs the picture, not the trip."""
    cut = np.full((120, 280, 3), 7, np.uint8)
    read = attempt_result(O.BAD_READ, read=("UP", "LEFT", "DOWN"), panel_xyxy=PANEL_XYXY, panel_picture=cut, t_picture_ns=6 * S)
    save_dir, a_file = tmp_path / "runes", tmp_path / "a file"
    a_file.write_text("")
    for place in (save_dir, a_file):
        rig = make(rg, monkeypatch, [IN], [read, saving(O.SOLVED, panel_picture=cut, t_picture_ns=8 * S, burst=())],
                   save_dir=place)
        _, records = run(rig)
        assert [rec.outcome for rec in records] == [O.BAD_READ, O.SOLVED]
        assert [rec.detail.count("save: ") for rec in records] == ([0, 0] if place == save_dir else [1, 2])
    folders = [save_dir / f"rune003_trip01_attempt00{n}" for n in (1, 2)]
    assert [sorted(p.name for p in folder.iterdir()) for folder in folders] == [
        ["panel.json", "panel.png"], ["outcome", "panel.json", "panel.png"]]
    assert np.array_equal(cv2.imread(str(folders[0] / "panel.png")), cut)
    assert [json.loads((folder / "panel.json").read_text(encoding="utf-8")) for folder in folders] == [
        {"panel_xyxy": list(PANEL_XYXY), "t_ns": 6 * S, "read": ["UP", "LEFT", "DOWN"], "pressed": None},
        {"panel_xyxy": list(PANEL_XYXY), "t_ns": 8 * S, "read": list(SENT_KEYS), "pressed": list(SENT_KEYS)}]


def test_the_outcome_case_records_the_outcome_settings_the_trip_ran_with(rg, monkeypatch, tmp_path):
    """M1254A (ADJ254-M1-D1 = A1): `case.json` holds the settings an answer is judged with, taken from the trip's own
    params as a `--param` run gives them (run.py builds them with `dataclasses.replace(RuneParams(), **overrides)`)."""
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    params = replace(RuneParams(), outcome_window_s=4.5, gone_frames=3, outcome_poll_s=0.04, outcome_spot_px=6,
                     clear_px=10, clear_look_s=2.0, look_limit_s=5.5)
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED), saving(O.SOLVED)], save_dir=save_dir, params=params)
    result, _ = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    cases = load_outcome_cases(save_dir).unwrap()
    assert [case.read_params for case in cases] == [
        {"outcome_window_s": 4.5, "gone_frames": 3, "outcome_poll_s": 0.04, "outcome_spot_px": 6,
         "clear_px": 10, "clear_look_s": 2.0, "look_limit_s": 5.5}] * 2


def test_saves_only_what_the_attempt_made(rg, monkeypatch, tmp_path):
    """`res.burst` only when it is not empty; the outcome case only when the outcome was read; the folder is named by
    the cycle's number, the record's `attempt`."""
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    burst_only = attempt_result(O.BAD_READ, burst=BURST)  # a burst, no keys sent, so no outcome read
    rig = make(rg, monkeypatch, [IN], [burst_only, O.NO_PANEL, saving(O.SOLVED)], save_dir=save_dir)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.BAD_READ, O.NO_PANEL, O.SOLVED] and result.outcome is O.SOLVED
    assert [rec.burst_dir for rec in records] == [str(save_dir / "rune003_trip01_attempt001" / "burst"), None,
                                                  str(save_dir / "rune003_trip01_attempt003" / "burst")]
    assert not (save_dir / "rune003_trip01_attempt002").exists()  # no burst, no outcome read: nothing to save
    assert not (save_dir / "rune003_trip01_attempt001" / "outcome").exists()
    assert [case.name for case in load_outcome_cases(save_dir).unwrap()] == ["rune003_trip01_attempt003/outcome"]
    assert all(path.startswith("runes/rune003_trip01_attempt00") for path in files_under(tmp_path))


def test_no_save_dir_writes_nothing(rg, monkeypatch, tmp_path):
    """With no save_dir neither save function is called, so nothing is written anywhere, not only in the current
    folder (review RUNE246-U23aR's minor): both are replaced by spies that write nothing."""
    monkeypatch.chdir(tmp_path)
    calls: list[str] = []

    def spy(name: str):
        def called(*args, **kwargs):
            calls.append(name)
            return Failure(f"{name} was called")
        return called

    for name in ("save_frames", "save_outcome_case"):
        monkeypatch.setattr(trip_module, name, spy(name))
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED), saving(O.SOLVED)])
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    assert [rec.burst_dir for rec in records] == [None, None]
    assert [rec.detail for rec in records] == ["arrow 1: spun; panel still shown"] * 2
    assert calls == [] and list(tmp_path.iterdir()) == []


def test_a_save_dir_that_is_a_file_is_told_and_the_trip_goes_on(rg, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    save_dir.write_text("not a folder", encoding="utf-8")
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED), saving(O.SOLVED)], save_dir=save_dir)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)  # the trip went on to attempt 2 and ended as scripted
    assert [rec.outcome for rec in records] == [O.FAILED, O.SOLVED]  # both records written
    for n, rec in enumerate(records, start=1):
        folder = save_dir / f"rune003_trip01_attempt{n:03d}"
        assert rec.burst_dir is None
        assert rec.detail.startswith("arrow 1: spun; panel still shown; save: ")
        burst_text, case_text = rec.detail.split("; ")[2:]
        assert burst_text.startswith("save: ") and str(folder / "burst") in burst_text
        assert case_text.startswith("save: ") and str(folder / "outcome") in case_text
    assert files_under(tmp_path) == ["runes"] and save_dir.read_text(encoding="utf-8") == "not a folder"


@pytest.mark.parametrize("missing", [{"panel_xyxy": None}, {"t_keys_done_ns": None},
                                     {"panel_xyxy": None, "t_keys_done_ns": None}], ids=["panel", "keys", "both"])
def test_an_outcome_case_with_no_panel_box_or_keys_time_is_refused_before_the_save(rg, monkeypatch, tmp_path,
                                                                                    missing):
    """RUNE232-U20R's fyi: `AttemptResult` allows None where `save_outcome_case` needs a value. The trip refuses the
    case itself, before the call, and writes no file of it; the burst is still saved, the record is still written and
    the trip goes on to the next attempt."""
    monkeypatch.chdir(tmp_path)
    calls = spy_case_saves(monkeypatch)
    save_dir = tmp_path / "runes"
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED, **missing), saving(O.SOLVED)], save_dir=save_dir)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)
    first = save_dir / "rune003_trip01_attempt001"
    names = " and ".join(name for name in ("panel_xyxy", "t_keys_done_ns") if name in missing)
    assert records[0].detail == ("arrow 1: spun; panel still shown; save: cannot save the outcome case in "
                                 f"{first / 'outcome'}: the attempt has no {names}")
    assert not (first / "outcome").exists()  # nothing of the refused case written
    assert records[0].burst_dir == str(first / "burst")  # the burst is saved all the same
    assert calls == [save_dir / "rune003_trip01_attempt002" / "outcome"]  # save_outcome_case never saw the None
    assert records[1].detail == "arrow 1: spun; panel still shown"
    assert [case.name for case in load_outcome_cases(save_dir).unwrap()] == ["rune003_trip01_attempt002/outcome"]


def test_a_second_trip_of_the_same_rune_saves_in_its_own_folders(rg, monkeypatch, tmp_path):
    """RUNE246-U23aR-D1 = A: a second trip of the same rune (C19's test 9: the rune still shown after SOLVED) counts
    its attempts from 1 again; the folder names carry the trip number, so its burst and outcome case are saved and no
    file of the first trip is touched. The records' `attempt` numbers and `TripResult.attempts` are as before."""
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    rig = make(rg, monkeypatch, [IN], [saving(O.FAILED), saving(O.SOLVED), saving(O.SOLVED)], save_dir=save_dir)
    first, records = run(rig)
    assert first == TripResult(RUNE, 2, O.SOLVED, IN)
    before = {path: (save_dir / path).read_bytes() for path in files_under(save_dir)}
    assert before and all(path.startswith("rune003_trip01_attempt00") for path in before)
    second = rig.trip.run(sighting(), 1, 3)
    later = list(rig.sink.attempts)[len(records):]
    kept(second, later)
    assert second == TripResult(RUNE, 1, O.SOLVED, IN)  # attempt 1 again, as before the fix
    folder = save_dir / "rune003_trip02_attempt001"
    assert later[0].burst_dir == str(folder / "burst")
    assert later[0].detail == "arrow 1: spun; panel still shown"  # no save text: neither save was refused
    assert same_frames(load_frames(folder / "burst", rgb=False).unwrap(), BURST)
    assert [case.name for case in load_outcome_cases(save_dir).unwrap()] == [
        "rune003_trip01_attempt001/outcome", "rune003_trip01_attempt002/outcome", "rune003_trip02_attempt001/outcome"]
    assert all((save_dir / path).read_bytes() == data for path, data in before.items())  # the first trip's, unchanged
    new = sorted(set(files_under(save_dir)) - set(before))
    assert new and all(path.startswith("rune003_trip02_attempt001/") for path in new)
    assert all(path.startswith("runes/") for path in files_under(tmp_path))


def test_the_trip_number_is_counted_per_rune_number(rg, monkeypatch, tmp_path):
    """Plan C18 step 5 (review RUNE246-U23bR m1): the trip number counts each rune number's trips on its own, so rune 3,
    then rune 5, then rune 3 again save in `rune003_trip01_...`, `rune005_trip01_...` and `rune003_trip02_...`. One
    counter for every rune would pass the test above (one rune, two trips) and give `rune005_trip02_...` here."""
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    rig = make(rg, monkeypatch, [IN], [saving(O.SOLVED), saving(O.SOLVED), saving(O.SOLVED)], save_dir=save_dir)
    first, _ = run(rig)
    assert first == TripResult(RUNE, 1, O.SOLVED, IN)
    rig.watch.add(rig.clock.now, sighting(5))
    assert rig.trip.run(sighting(5), 1, 3) == TripResult(5, 1, O.SOLVED, IN)
    rig.watch.add(rig.clock.now, sighting(RUNE))
    assert rig.trip.run(sighting(RUNE), 1, 4) == TripResult(RUNE, 1, O.SOLVED, IN)
    names = ["rune003_trip01_attempt001", "rune005_trip01_attempt001", "rune003_trip02_attempt001"]
    assert [rec.rune for rec in rig.sink.attempts] == [RUNE, 5, RUNE]
    assert [rec.burst_dir for rec in rig.sink.attempts] == [str(save_dir / name / "burst") for name in names]
    assert sorted(p.name for p in save_dir.iterdir()) == sorted(names)


# ---- The failed answers (DC9, PC201; C18's failed-answers bullet, build unit U23b) ----
# Every trip here runs on `make`'s AlarmClock (10 fake minutes or 200 000 clock reads at most), so a mutant that loops
# cannot hang a test.

READ_1 = ("LEFT", "SPINNING", "UP", "DOWN")  # arrow names as read; the trip never looks inside them
KEYS_1 = ("LEFT", "RIGHT", "UP", "DOWN")
KEYS_2 = ("LEFT", "LEFT", "UP", "DOWN")  # another answer to the same read
READ_3 = ("RIGHT", "SPINNING", "SPINNING", "UP")
KEYS_3 = ("RIGHT", "UP", "DOWN", "UP")


def tried(read: tuple[str, ...], pressed: tuple[str, ...], outcome: AttemptOutcome) -> tuple:
    """A `ScriptedAttempts` entry: an attempt that sent `pressed` for `read`, and its outcome read of `outcome`."""
    return attempt_result(read=read, pressed=pressed), judged_as(outcome)


def test_a_failed_answer_reaches_every_later_attempt_as_avoid(rg, monkeypatch):
    """After an attempt that sent its keys and ended FAILED or UNKNOWN, every later attempt of the trip gets its
    `(read, pressed)` in `avoid`, as a frozenset; a cycle that sent no keys adds nothing, not even a read it made."""
    no_keys = attempt_result(O.BAD_READ, read=READ_3)  # a read (a WRONG_COUNT one, say) and no key sent
    rig = make(rg, monkeypatch, [IN], [tried(READ_1, KEYS_1, O.FAILED), O.NO_PANEL, no_keys,
                                       tried(READ_1, KEYS_2, O.UNKNOWN), tried(READ_3, KEYS_3, O.SOLVED)])
    result, records = run(rig)
    assert result == TripResult(RUNE, 5, O.SOLVED, IN)
    assert [rec.outcome for rec in records] == [O.FAILED, O.NO_PANEL, O.BAD_READ, O.UNKNOWN, O.SOLVED]
    avoid = [call["avoid"] for call in rig.attempts.attempts]
    assert all(isinstance(pairs, frozenset) for pairs in avoid)
    one = frozenset({(READ_1, KEYS_1)})
    assert avoid == [frozenset(), one, one, one, one | {(READ_1, KEYS_2)}]


@pytest.mark.parametrize("number, pos, seen_after, known, lines", [
    (RUNE, RUNE_POS, False, {(READ_1, KEYS_1)}, []),
    (RUNE, RUNE_POS, True, {(READ_1, KEYS_1), (READ_1, KEYS_2)}, []),  # so the answer judged SOLVED was wrong too
    (4, (91, 59), True, {(READ_1, KEYS_1), (READ_1, KEYS_2)}, ["rune 4 is rune 3 again (same place)"]),
    (4, (100, 59), True, set(), []),
], ids=["same_rune", "same_rune_seen_after_solved", "same_place_new_number", "other_place"])
def test_failed_answers_stay_with_the_rune(rg, monkeypatch, number, pos, seen_after, known, lines):
    """DES-B5b 2.2: the answers that failed in one trip are avoided in every later trip of the same rune, also when the
    watch gave it a new number, which is told once; a rune at another place starts with none."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [IN], [tried(READ_1, KEYS_1, O.FAILED), tried(READ_1, KEYS_2, O.SOLVED),
                                       tried(READ_3, KEYS_3, O.FAILED)], log=logged.append)
    first, _ = run(rig)
    assert first == TripResult(RUNE, 2, O.SOLVED, IN)
    seen = replace(sighting(number, pos), last_seen_ns=rig.clock.now + S if seen_after else S)
    rig.watch.add(rig.clock.now, seen)
    rig.positions.set([(pos[0], pos[1] + 1)])
    for _ in range(2):
        assert rig.trip.run(seen, 1, 3, VisitLimit(1, 60.0)).outcome is O.FAILED
    assert [call["avoid"] for call in rig.attempts.attempts] == [
        frozenset(), {(READ_1, KEYS_1)}, known, known | {(READ_3, KEYS_3)}]
    assert [line for line in logged if "again" in line] == lines


# ---- H154: arrows the board refused, or played in part, rule out no answer (DES-B5a 2.2) ----


@pytest.mark.parametrize("error", [InputError.REJECTED, InputError.TOO_LONG])
def test_refused_arrows_rule_out_no_answer_and_save_no_case(rg, monkeypatch, tmp_path, error):
    monkeypatch.chdir(tmp_path)
    save_dir = tmp_path / "runes"
    rig = make(rg, monkeypatch, [IN], rune_pos=FLOOR_RUNE, parts=real_parts, save_dir=save_dir)
    RuneWorld(rig.clock, FLOOR_RUNE, IN).enter(rig)
    real = trip_module.attempt
    avoids: list[frozenset] = []

    def spy(*args, **kwargs):
        avoids.append(kwargs["avoid"])
        return real(*args, **kwargs)

    monkeypatch.setattr(trip_module, "attempt", spy)
    rig.layer.fail_next["sequence"] = [error]
    result, records = run(rig, FLOOR_RUNE)
    assert result.outcome is O.SOLVED
    assert [rec.outcome for rec in records] == [O.ARROWS_IGNORED, O.SOLVED]
    assert records[0].pressed is None and records[0].detail.startswith(f"arrow keys: {error}; chose ")
    assert avoids == [frozenset(), frozenset()]  # a refused send rules out no answer
    assert [case.name for case in load_outcome_cases(save_dir).unwrap()] == ["rune003_trip01_attempt002/outcome"]


def test_arrows_played_in_part_rule_out_no_answer(rg, monkeypatch):
    """NOTIFY_FAILED: the board played part of the list, so it is a try (the outcome is read) but the whole answer was
    never typed and stays allowed."""
    cut = attempt_result(read=READ_1, pressed=KEYS_1, arrows_cut=True)
    rig = make(rg, monkeypatch, [IN], [(cut, judged_as(O.FAILED)), tried(READ_1, KEYS_2, O.SOLVED)])
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.FAILED, O.SOLVED] and result.outcome is O.SOLVED
    assert records[0].pressed == KEYS_1
    assert [call["avoid"] for call in rig.attempts.attempts] == [frozenset(), frozenset()]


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
    # The first record is an approach whose walk_leg timed out with a move (PLANRR m-c: no longer a 2 s no-read).
    rig = make(rg, monkeypatch, [OUT, IN], [O.NO_PANEL, O.FAILED, O.SOLVED], legs=(LegOutcome.TIMED_OUT,),
               leg_moves=1)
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


# ---- Review item I1 (RUNE235-U22R1): an approach that ends BAD_MINIMAP ends the trip (H150) ----

def test_approach_bad_minimap_ends_the_trip(rg, monkeypatch):
    """One record with the approach's detail, the trip BAD_MINIMAP, no attempt and no sleep (no retry wait)."""
    text = "minimap problem: the minimap picture was bad for 10 s in a row; the run stops here"
    calls = []

    def bad_minimap(self, rune_pos, lap, leg, reach=None):
        calls.append(rune_pos)
        return ApproachResult(O.BAD_MINIMAP, OUT, (90, 63), 1, 1, None, text, False, None)

    monkeypatch.setattr(trip_module.Approach, "run", bad_minimap)
    rig = make(rg, monkeypatch, [OUT], [O.SOLVED])
    result, records = run(rig)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, OUT)
    (rec,) = records
    assert (rec.outcome, rec.detail, rec.char_pos, rec.read, rec.pressed) == (O.BAD_MINIMAP, text, OUT, None, None)
    assert calls == [RUNE_POS] and rig.attempts.attempts == [] and rig.clock.sleeps == []


# ---- Test 15: a Space that opened no panel on a rope (RUNE225-U05-ADJ-D1 = A) ----

ROPE_RUNE = (108, 38)  # ground (108, 42) on mid-right: the rune's node, right of the rope at x 107
HANGING = (106, 45)  # placed, inside the zone of the rope at x 107; |dx| 2, |dy| 3 from the ground point: in reach
UP_THERE = (106, 42)  # on mid-right's line after the teleport up: |dx| 2, |dy| 0
ROPE_STILL_NS = int(MovementParams().rope_still_s * S)
MIN_SETTLE_NS = int(MovementParams().min_settle_s * S)
NO_PANEL = attempt_result(O.NO_PANEL, detail="no panel", t_space_ns=0)  # Space sent (space_failed False), no panel came


def rope_trip(rg, monkeypatch, zones, first=NO_PANEL, **kwargs) -> Rig:
    """Test 15's rig: the fresh read HANGING (no Approach.run), attempt 1 `first`, attempt 2 SOLVED."""
    return make(rg, monkeypatch, [HANGING], [first, O.SOLVED], rune_pos=ROPE_RUNE, ropes=zones, **kwargs)


def layer_calls(rig: Rig) -> list[tuple]:
    return [(name, args) for name, args, _ in rig.layer.calls]


def test_a_space_that_opened_no_panel_on_a_rope_gets_the_rope_order(rg, monkeypatch, zones):
    targets = []
    real_leave_rope = trip_module.Approach.leave_rope

    def spy(self, sent_from, target):
        targets.append(target)
        return real_leave_rope(self, sent_from, target)

    monkeypatch.setattr(trip_module.Approach, "leave_rope", spy)
    rig = rope_trip(rg, monkeypatch, zones)
    rig.layer.on_call = lambda name, args: rig.positions.set([UP_THERE]) if name == "teleport" else None
    result, records = run(rig, ROPE_RUNE)
    assert layer_calls(rig) == [("teleport", (Key.UP,))]  # Space and the arrows are ScriptedAttempts'
    assert rig.walker.calls == []  # placed, so step 3's rope test does not fire: no Approach.run
    after = rig.positions.times[1]  # the first read after attempt 1 (leave_rope's)
    assert rig.attempts.attempt_times[0] < after
    assert rig.layer.times[0] - after >= ROPE_STILL_NS
    first, second = records
    assert first.outcome is O.NO_PANEL and first.detail == "no panel; off the rope: teleport UP"
    assert first.char_pos == HANGING and first.end_ns > rig.layer.times[0]
    assert second.start_ns - first.end_ns >= WAIT_NS
    assert second.outcome is O.SOLVED and second.char_pos == UP_THERE
    assert result == TripResult(RUNE, 2, O.SOLVED, UP_THERE)
    assert rig.attempts.attempts[1]["t_arrived_ns"] > rig.layer.times[0]
    # The rune's node on the trip graph (C18b rule 5), made at the rune's ground point, not at the read Space was sent
    # from (review RUNE236-U22R2 m2)
    assert len(targets) == 1 and targets[0] is rig.walker.tg.node
    assert targets[0].minimap_position == ground_point(ROPE_RUNE, RuneParams())


def test_rope_keys_that_move_nothing_are_all_in_the_detail(rg, monkeypatch, zones):
    """The reads stay HANGING through every rope key, so the order runs out: C15's order from (106, 45) toward the
    rune's node (108, 42), so the jump off goes right (C18b rule 5; before H157 it went left, toward the map node
    (105, 42)), the keys joined by ", " (review RUNE236-U22R2 m1). Cycle 2's fresh read takes the shortcut again."""
    rig = rope_trip(rg, monkeypatch, zones)
    result, records = run(rig, ROPE_RUNE)
    assert layer_calls(rig) == [("teleport", (Key.UP,)), ("teleport", (Key.UP,)), ("jump_off", (Key.RIGHT,))]
    assert records[0].detail == "no panel; off the rope: teleport UP, teleport UP, jump_off RIGHT"
    assert [rec.outcome for rec in records] == [O.NO_PANEL, O.SOLVED]
    assert result == TripResult(RUNE, 2, O.SOLVED, HANGING)


@pytest.mark.parametrize("case", ["moved", "floor", "no_zones", "failed", "space_failed"])
def test_a_space_on_a_rope_not_triggered(rg, monkeypatch, zones, case):
    """No layer call and record 1 as without the rope branch: the first read after attempt 1 moved; a floor read
    outside every zone; RopeZones.EMPTY; a FAILED attempt; a NO_PANEL whose Space tap failed (RUNE225-F1R-m1). (The
    case of a rune with no target node went with C18b: the rune's node always exists.)"""
    first = {"failed": attempt_result(detail="arrow 2: spun"),
             "space_failed": attempt_result(O.NO_PANEL, detail="no panel", t_space_ns=0, space_failed=True)}.get(case, NO_PANEL)
    if case == "failed":
        first = (first, judged_as(O.FAILED, "panel gone, rune still there"))
    rune, read = ((90, 56), (90, 60)) if case == "floor" else (ROPE_RUNE, HANGING)
    rig = make(rg, monkeypatch, [read], [first, O.SOLVED], rune_pos=rune,
               ropes=RopeZones.EMPTY if case == "no_zones" else zones)
    if case == "moved":
        rig.attempts.on_attempt = lambda k: rig.positions.set([(105, 45), HANGING]) if k == 1 else None
    result, records = run(rig, rune)
    assert rig.layer.calls == [] and rig.walker.calls == []
    assert [rec.outcome for rec in records] == [O.FAILED if case == "failed" else O.NO_PANEL, O.SOLVED]
    assert "off the rope" not in records[0].detail
    assert records[0].detail == ("arrow 2: spun; panel gone, rune still there" if case == "failed" else "no panel")
    assert records[0].end_ns - rig.attempts.attempt_times[0] < POLL_NS  # no rope hold
    assert rig.positions.reads == (3 if case == "moved" else 2)
    assert result.outcome is O.SOLVED


def test_a_stop_in_the_rope_hold_after_space_ends_the_trip(rg, monkeypatch, zones):
    rig = rope_trip(rg, monkeypatch, zones)
    # Reads 1-3: the fresh read, leave_rope's first read, then the hold's first re-read.
    rig.positions.on_read = lambda k: rig.stop.set() if k == 3 else None
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.STOPPED, HANGING)
    (rec,) = records
    assert rec.detail == "no panel; stopped" and rig.layer.calls == []  # Approach.run's text (RUNE236-U22R2-D1 = A)
    assert 0 <= rec.end_ns - rig.positions.times[2] <= POLL_NS + 3 * TICK_NS
    assert len(rig.attempts.attempts) == 1


def test_a_stop_in_the_first_read_after_space_ends_the_trip(rg, monkeypatch, zones):
    """leave_rope's first read (C15 step 3's reader) misses; the stop set at its second poll ends it within a poll."""
    rig = rope_trip(rg, monkeypatch, zones)
    rig.attempts.on_attempt = lambda k: rig.positions.set(["miss"]) if k == 1 else None
    rig.positions.on_read = lambda k: rig.stop.set() if k == 3 else None  # read 1: the fresh read; 2, 3: misses
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.STOPPED, HANGING)
    (rec,) = records
    assert rec.detail == "no panel; stopped" and rig.layer.calls == [] and rig.positions.reads == 3
    assert 0 <= rec.end_ns - rig.positions.times[2] <= POLL_NS + 3 * TICK_NS


def test_a_stop_in_the_settle_after_a_rope_key_ends_the_trip(rg, monkeypatch, zones):
    rig = rope_trip(rg, monkeypatch, zones)
    rig.layer.on_call = lambda name, args: rig.positions.set([UP_THERE]) if name == "teleport" else None
    # The settle's first read after the teleport sets the stop; the settle sees it before its next read.
    rig.positions.on_read = lambda k: rig.stop.set() if rig.layer.calls else None
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.STOPPED, UP_THERE)  # end_pos: leave_rope's last read
    (rec,) = records
    assert rec.detail == "no panel; off the rope: teleport UP; stopped" and rec.char_pos == HANGING
    assert layer_calls(rig) == [("teleport", (Key.UP,))]
    assert MIN_SETTLE_NS <= rig.positions.times[-1] - rig.layer.times[0] < MIN_SETTLE_NS + POLL_NS
    assert 0 <= rec.end_ns - rig.positions.times[-1] <= POLL_NS + 3 * TICK_NS
    assert len(rig.attempts.attempts) == 1


def test_a_rope_key_on_a_link_down_ends_the_trip(rg, monkeypatch, zones):
    rig = rope_trip(rg, monkeypatch, zones)
    rig.layer.fail_next["teleport"] = [InputError.LINK_LOST]
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.LINK_DOWN, HANGING)
    assert records[0].detail == "no panel; rope key: link down"  # no key was sent; Approach.run's text (U22R2-D1)
    assert layer_calls(rig) == [("teleport", (Key.UP,))] and len(rig.attempts.attempts) == 1


@pytest.mark.parametrize("given", [True, False], ids=["given_log", "default_stderr"])
def test_the_rope_holds_minimap_notices_go_to_the_trips_log(rg, monkeypatch, zones, capsys, given):
    """RUNE235-U22R1-D1 = A: `RuneTrip(log=...)` reaches its Approach. The rope hold after Space sees only STALE reads
    for bad_minimap_stop_s, so the cycle ends BAD_MINIMAP (H150) with the end line in its detail."""
    logged: list[str] = []
    rig = rope_trip(rg, monkeypatch, zones, log=logged.append if given else None)
    rig.attempts.on_attempt = lambda k: rig.positions.set([HANGING, STALE]) if k == 1 else None
    rig.positions.on_read = lambda k: rig.stop.set() if k == 1000 else None  # a broken limit fails (BADPIC238-R1R m2)
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, HANGING)
    lines = logged if given else capsys.readouterr().err.splitlines()
    assert len(lines) == 2
    assert lines[0].startswith("minimap problem: the minimap picture stopped updating")
    assert lines[1].startswith("minimap problem: the minimap picture was bad for 10 s in a row")
    (rec,) = records
    assert rec.outcome is O.BAD_MINIMAP and rec.detail == f"no panel; {lines[1]}"
    assert rig.layer.calls == [] and len(rig.attempts.attempts) == 1
    if given:
        assert capsys.readouterr().err == ""


@pytest.mark.parametrize("bad", [STALE, "miss"])
def test_bad_pictures_at_the_first_read_after_space_on_a_rope_end_the_trip_bad_minimap_at_10_s(rg, monkeypatch, zones,
                                                                                                 bad):
    """BADPIC235 PLANR I2 (row R2b): after a NO_PANEL on a rope every read of the post-solve leave_rope is bad, so its
    first read (read b, C15 step 3's reader) never gets one. 10 s of bad pictures in a row, counted from the restart
    just before leave_rope, end the cycle, and the trip, BAD_MINIMAP: the RopeExit's detail, the end line logged once,
    follows the attempt's text in the record's detail. No rope key, no attempt 2. (The test above covers the rope
    hold's bad pictures after a good read b.)"""
    logged: list[str] = []
    rig = rope_trip(rg, monkeypatch, zones, log=logged.append)
    rig.attempts.on_attempt = lambda k: rig.positions.set([bad]) if k == 1 else None
    rig.positions.on_read = lambda k: rig.stop.set() if k == 1000 else None  # a read cap: a broken limit ends STOPPED
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 1, O.BAD_MINIMAP, HANGING)  # end_pos: the fresh read, the last good one
    (rec,) = records
    assert (rec.outcome, rec.char_pos) == (O.BAD_MINIMAP, HANGING)
    assert len(logged) == 1 and rec.detail == f"no panel; {logged[0]}"
    assert logged[0].startswith("minimap problem: the minimap picture was bad for 10 s in a row while the bot waited "
                                "to get the character off the rope at (106, 45)")
    assert rig.layer.calls == [] and rig.walker.calls == [] and len(rig.attempts.attempts) == 1
    assert 10 * S <= rig.positions.times[-1] - rig.attempts.attempt_times[0] < 10 * S + POLL_NS


ATTEMPT_S = RuneParams().panel_wait_s + RuneParams().burst_s + RuneParams().outcome_window_s  # 6.2 s: Space to outcome


@pytest.mark.parametrize("attempt_s, bad_s", [(RuneParams().bad_minimap_stop_s, 0.0), (ATTEMPT_S, 4.0)],
                         ids=["10_s_attempt_one_stale_read", "6.2_s_attempt_4_s_of_stale_reads"])
def test_stale_reads_after_a_long_attempt_on_a_rope_do_not_stop_the_trip(rg, monkeypatch, zones, attempt_s, bad_s):
    """BADPIC235 PLANR C1 (row R2b) and BADPIC244-R2aR m1: the post-solve leave_rope starts a new wait, since the
    attempt read no position. Attempt 1, a NO_PANEL on a rope, takes `attempt_s` of fake time (10 s, or panel_wait_s
    2 + burst_s 1.2 + outcome_window_s 3); leave_rope's first reads are then STALE for `bad_s` (one read for 0 s) and
    a good read of HANGING follows. Counted from the restart that is under 10 s, so the trip does not stop and the
    rope order runs; counted from the fresh read before the attempt it would reach 10 s at a STALE read (the attempt's
    time added to the first one) and end the trip BAD_MINIMAP."""
    logged: list[str] = []
    rig = rope_trip(rg, monkeypatch, zones, log=logged.append)
    n_bad = round(bad_s / MovementParams().poll_s) + 1  # STALE reads poll_s apart, spanning bad_s

    def slow_attempt(k: int) -> None:
        if k == 1:
            rig.clock.sleep(attempt_s)
            rig.positions.set([STALE] * n_bad + [HANGING])

    rig.attempts.on_attempt = slow_attempt
    rig.layer.on_call = lambda name, args: rig.positions.set([UP_THERE]) if name == "teleport" else None
    result, records = run(rig, ROPE_RUNE)
    assert result == TripResult(RUNE, 2, O.SOLVED, UP_THERE) and logged == []
    first, second = records
    assert first.outcome is O.NO_PANEL and first.detail == "no panel; off the rope: teleport UP"
    assert layer_calls(rig) == [("teleport", (Key.UP,))]
    after = rig.positions.times[1]  # leave_rope's first read (STALE), the first read after attempt 1
    assert after - rig.attempts.attempt_times[0] >= round(attempt_s * S)
    assert rig.positions.times[1 + n_bad] - after >= round(bad_s * S)  # the good read that ends the STALE reads


# ---- Test 16: the trip's fresh read on a rope (RUNE225-F1R-D1 = A) ----

@pytest.mark.parametrize("with_zones", [True, False], ids=["zones", "no_zones"])
def test_a_fresh_read_on_a_rope_goes_to_the_approach(rg, monkeypatch, zones, with_zones):
    rune = (108, 39)  # ground (108, 43) beside mid-right: the rune's node
    hanging = (106, 46)  # not placed (3.92 px off mid-right), inside the x-107 zone; in reach: |dx| 2, |dy| 3
    rig = make(rg, monkeypatch, [hanging], [O.SOLVED], rune_pos=rune,
               ropes=zones if with_zones else RopeZones.EMPTY, no_route=["no path from (106, 46) to (108, 43)"])
    rig.walker.on_call = lambda k: rig.positions.set([(108, 43)])
    result, records = run(rig, rune)
    assert rig.walker.route_checks == []  # C18b rule 3a: a rope read gets no route check (the fake's would fail it)
    (call,) = rig.attempts.attempts
    if with_zones:  # Approach.run ran, the shortcut did not
        assert len(rig.walker.calls) == 1 and rig.walker.times[0] < rig.attempts.attempt_times[0]
        assert call["t_arrived_ns"] == rig.positions.times[1] + TICK_NS  # the (108, 43) read, not the fresh one
        assert result == TripResult(RUNE, 1, O.SOLVED, (108, 43)) and records[0].char_pos == (108, 43)
    else:  # C15 test 12a's rule: an unplaced read in reach is done
        assert rig.walker.calls == [] and rig.layer.calls == []
        assert call["t_arrived_ns"] == rig.positions.times[0] + TICK_NS
        assert result == TripResult(RUNE, 1, O.SOLVED, hanging)


# ---- C18b test T10: the rope branch aims at the rune's node ----

def test_rope_branch_aims_at_the_rune_node(rg, monkeypatch, zones):
    """C18b test T10 (rule 5, C18 step 3's rope read and step 4). The rope-branch tests of C18 step 4 already take the
    rune's node: `test_a_space_that_opened_no_panel_on_a_rope_gets_the_rope_order` (leave_rope gets `tg.node`, at the
    ground point) and `test_rope_keys_that_move_nothing_are_all_in_the_detail` (the jump off goes right, toward it).
    This one completes them with the trip walker's own rope rule, the real `TripWalker` the trip builds: test 16's rope
    read (unplaced, inside the x-107 zone, in reach) goes to the approach, and its walk_leg to the rune's node (108, 43),
    right of the rope, finds every read unchanged; the rope rule's last key, the jump off, goes right, toward the rune's
    node (the map's node (105, 42) is left of the rope), and then the leg ends OFF_MAP, which ends the trip lost
    `off_map` (H149), with the walker's own line in the trip's log. Read cap: a stop at read 400."""
    rune = (108, 39)  # ground (108, 43) beside mid-right: the rune's node
    hanging = (106, 46)  # not placed (3.92 px off mid-right), inside the x-107 zone; in reach: |dx| 2, |dy| 3
    logged: list[str] = []
    rig = make(rg, monkeypatch, [hanging], [O.SOLVED], rune_pos=rune, ropes=zones, log=logged.append)
    walkers: list[TripWalker] = []

    def kept_walker(*args, **kwargs) -> TripWalker:
        walkers.append(TripWalker(*args, **kwargs))
        return walkers[-1]

    monkeypatch.setattr(trip_module, "TripWalker", kept_walker)
    rig.positions.on_read = lambda k: rig.stop.set() if k == 400 else None
    result = rig.trip.run(sighting(pos=rune), 1, 2)  # not `run`: the result is asserted first, then what it keeps
    assert result == TripResult(RUNE, 1, O.UNREACHED, hanging, "off_map")
    records = list(rig.sink.attempts)
    kept(result, records, "off_map")
    assert rig.layer.released == 0
    (walker,) = walkers
    assert walker.tg.added and walker.tg.node.minimap_position == ground_point(rune, RuneParams()) == (108, 43)
    (rec,) = records
    assert (rec.outcome, rec.detail, rec.char_pos) == (O.UNREACHED, "walk to (108, 43) ended off the map", hanging)
    assert layer_calls(rig) == [("teleport", (Key.UP,)), ("teleport", (Key.UP,)), ("jump_off", (Key.RIGHT,))]
    assert not rig.attempts.attempts  # never Space from a rope read
    assert logged == ["the character is on the rope at x 107, at (106, 46), and could not get off it; ending the run"]


# ---- Test 12: end to end with the real attempt and the real judging ----

E2E_PANEL = (40, 20, 160, 60)  # full-frame px on a 200 x 100 frame, as C16's tests
E2E_ARROWS = (Arrow.UP, Arrow.LEFT, Arrow.DOWN, Arrow.RIGHT)


def real_parts(clock):
    """Parts for the real attempt: C16's static panel on the second frame (FakeFrames, FakePanelDetector), four arrows from
    FakeArrowDetector, FakeSpin unused; no minimap."""
    boxes = tuple(ArrowBox(cls=c, conf=0.9, xyxy=(10.0 + 25 * i, 10.0, 30.0 + 25 * i, 30.0))
                  for i, c in enumerate(E2E_ARROWS))
    return (FakeFrames([np.zeros((100, 200, 3), np.uint8)], clock=clock), None, None,
            FakePanelDetector([None, E2E_PANEL]), FakeArrowDetector([boxes]), FakeSpin())


def test_end_to_end_with_the_real_attempt_and_judging(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], rune_pos=FLOOR_RUNE, parts=real_parts)
    world = RuneWorld(rig.clock, FLOOR_RUNE, IN).enter(rig)
    result, records = run(rig, FLOOR_RUNE)
    assert result == TripResult(RUNE, 1, O.SOLVED, (104, 60))  # she looked from 14 px beside the rune
    assert [(name, args) for name, args, _ in rig.layer.calls] == [
        ("tap", (Key.SPACE,)), ("sequence", ((Key.UP, Key.LEFT, Key.DOWN, Key.RIGHT),)), ("walk", (Key.RIGHT, 1120.0))]
    assert all(stimulus is not None and stimulus <= sent
               for (_, _, stimulus), sent in zip(rig.layer.calls, rig.layer.times))
    (rec,) = records
    names = ("UP", "LEFT", "DOWN", "RIGHT")
    assert (rec.outcome, rec.read, rec.pressed) == (O.SOLVED, names, names)
    assert rec.detail.startswith("rune absent on ") and rec.detail.endswith(" pictures in 1.5 s")
    assert (rec.char_pos, rec.spinning_method, rec.accuracy_unverified) == (IN, None, False)
    assert world.typed == [] and rig.walker.calls == []
    assert rig.attempts.attempts == []  # ScriptedAttempts was not installed: the real ones ran


# ---- Test 13: the sim, the rig of C15's sim tests: a knock-off between the attempts ----

FLOOR_RUNE = (90, 56)  # C15's floor rune: ground (90, 60) on the floor line, the rune's node
TOP = (101.0, 24.0)  # on the top platform (C15 test 5 starts there)


def knock_off(world: SimWorld, clock: SimClock) -> None:
    """Moves the character to TOP at once: `world.pos`, and a "knockback" effect ending there, because the sim's reads
    follow the last effect (`SimWorld.position_at`), not `pos`."""
    world.effects.append(MoveEffect("knockback", world.pos, TOP, clock.now_ns(), 0.0, ()))
    world.pos = TOP


def test_sim_a_knock_off_between_attempts_walks_to_the_node_again(ff2, monkeypatch):
    """NoiseConfig.off(), use_stimulus=False, ScriptedAttempts FAILED then SOLVED; once record 1 is written the test
    knocks the character to the top platform, so cycle 2's fresh read is out of reach: one more walk_leg, to the rune's
    own node on the trip graph (C18b), and in reach before attempt 2."""
    params = SimParams()
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, NoiseConfig.off(), np.random.default_rng(1),
                     ff2.rotation[0].minimap_position)
    clock = SimClock()
    layer = InputLayer(SimLink(world, clock, params), TimingModel(np.random.default_rng(2001)))
    positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1001))
    tm = trip_map(ff2.rg, rng=np.random.default_rng(3001), config=WalkerConfig(use_stimulus=False, leg_timeout_s=60.0))
    legs: list[int] = []
    walkers: list[TripWalker] = []
    dsts: list = []

    def counting(*args, **kwargs) -> TripWalker:
        """The trip's real `TripWalker`, its `walk_leg` timed and its destinations kept."""
        walker = TripWalker(*args, **kwargs)
        walkers.append(walker)
        walk_leg = walker.walk_leg

        def counted(lap, leg, src, dst):
            legs.append(clock.now_ns())
            dsts.append(dst)
            return walk_leg(lap, leg, src, dst)

        walker.walk_leg = counted
        return walker

    released: list[int] = []
    monkeypatch.setattr(trip_module, "TripWalker", counting)
    monkeypatch.setattr(layer, "release_all", lambda: released.append(1))
    at_attempt: list[tuple[int, tuple[float, float]]] = []
    scripted = ScriptedAttempts([O.FAILED, O.SOLVED]).install(monkeypatch, trip_module)
    scripted.on_attempt = lambda k: at_attempt.append((clock.now_ns(), world.pos))

    def on_write(rec):
        assert rec.attempt <= 4, "the sim trip did not end"
        if rec.attempt == 1:
            knock_off(world, clock)

    sink = HookSink(on_write)
    watch = FakeWatch(FakeClock(), [(0, sighting(pos=FLOOR_RUNE))])  # its own clock: the one entry is always due
    trip = RuneTrip(tm, layer, positions, object(), watch, object(), object(),  # pyright: ignore[reportArgumentType]
                    object(), object(), object(), clock, sink, threading.Event(), use_stimulus=False)  # pyright: ignore[reportArgumentType]
    result = trip.run(sighting(pos=FLOOR_RUNE), 1, 2)
    records = list(sink.attempts)
    kept(result, records)
    assert [rec.outcome for rec in records] == [O.FAILED, O.SOLVED]
    (t1, pos1), (t2, pos2) = at_attempt
    assert len(legs) == 2 and legs[0] < t1 < legs[1] < t2  # cycle 2 walked to the node again
    (walker,) = walkers  # one trip walker for the trip (piece B2)
    assert dsts == [walker.tg.node] * 2 and walker.tg.added  # the rune's own node, both times
    assert walker.tg.node.minimap_position == ground_point(FLOOR_RUNE, RuneParams())
    for pos in (pos1, pos2):
        assert in_reach((round(pos[0]), round(pos[1])), FLOOR_RUNE, RuneParams()), pos
    assert records[1].char_pos is not None and in_reach(records[1].char_pos, FLOOR_RUNE, RuneParams())
    assert scripted.attempts[1]["t_arrived_ns"] > legs[1]
    assert result.end_pos == records[1].char_pos and released == []


# ---- C18b test T8: a stop inside a trip walk (rule 7) ----

class StopClock(SimClock):
    """A `SimClock` that sets `stop` once its time reaches `at_ns` (None: not yet) and fails the test after 120 s of
    simulated time."""

    def __init__(self, stop: threading.Event) -> None:
        super().__init__()
        self.stop = stop
        self.at_ns: int | None = None

    def advance(self, ns: int) -> None:
        super().advance(ns)
        now = self.now_ns()
        assert now < S + 120 * S, "the trip did not end"
        if self.at_ns is not None and now >= self.at_ns:
            self.stop.set()


def test_stop_in_a_trip_walk(ff2, monkeypatch):
    """C18b test T8 (rule 7): the trip's `stop` event is its walker's stop flag. On the sim (test 13's rig, from the top
    platform to the floor rune), the event is set 0.5 s into the trip walker's walk_leg, by the clock, as F12 or the
    timer would set it: the leg ends STOPPED with keys sent before the stop and none after it, the trip writes one
    `stopped` record with the approach's text and ends, with no attempt, no walk back (rule 6) and no `release_all`
    of its own (R7: the rotation walker's `stop_now` releases the keys). The trip's other stops stay test 6's: in the
    retry wait `test_stop_in_the_retry_wait` and `test_stop_and_gone_before_the_same_retry_slice_is_stopped`, before
    the attempt `test_stop_before_the_first_cycle`, in the fresh read `test_stop_in_the_fresh_read`, and a walk_leg
    that returns STOPPED `test_approach_stopped`. Time cap: the clock's 120 s."""
    params = SimParams()
    stop = threading.Event()
    clock = StopClock(stop)
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, NoiseConfig.off(), np.random.default_rng(1),
                     TOP)
    link = SimLink(world, clock, params)
    plays: list[int] = []
    real_play = link.play

    def play(steps):
        plays.append(clock.now_ns())
        return real_play(steps)

    monkeypatch.setattr(link, "play", play)
    layer = InputLayer(link, TimingModel(np.random.default_rng(2001)))
    positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1001))
    tm = trip_map(ff2.rg, rng=np.random.default_rng(3001), config=WalkerConfig(use_stimulus=False, leg_timeout_s=60.0))
    dsts: list = []
    walkers: list[TripWalker] = []

    def stopping(*args, **kwargs) -> TripWalker:
        """The trip's real `TripWalker`; its walk_leg sets the clock's alarm 0.5 s after it starts."""
        walker = TripWalker(*args, **kwargs)
        walkers.append(walker)
        walk_leg = walker.walk_leg

        def alarmed(lap, leg, src, dst):
            dsts.append(dst)
            clock.at_ns = clock.now_ns() + S // 2
            return walk_leg(lap, leg, src, dst)

        walker.walk_leg = alarmed
        return walker

    released: list[int] = []
    monkeypatch.setattr(trip_module, "TripWalker", stopping)
    monkeypatch.setattr(layer, "release_all", lambda: released.append(1))
    scripted = ScriptedAttempts([O.SOLVED]).install(monkeypatch, trip_module)
    sink = MemoryRuneSink()
    watch = FakeWatch(FakeClock(), [(0, sighting(pos=FLOOR_RUNE))])  # its own clock: the one entry is always due
    trip = RuneTrip(tm, layer, positions, object(), watch, object(), object(),  # pyright: ignore[reportArgumentType]
                    object(), object(), object(), clock, sink, stop, use_stimulus=False)  # pyright: ignore[reportArgumentType]
    result = trip.run(sighting(pos=FLOOR_RUNE), 1, 2)
    records = list(sink.attempts)
    kept(result, records)
    (walker,) = walkers
    assert dsts == [walker.tg.node]  # one walk_leg, to the rune's node; no walk back after a stop (rule 6)
    assert stop.is_set() and clock.at_ns is not None
    (rec,) = records
    assert (rec.outcome, rec.detail) == (O.STOPPED, "walk to (90, 60) stopped")
    assert result.outcome is O.STOPPED and result.end_pos == rec.char_pos
    assert plays and all(t < clock.at_ns for t in plays)  # the walk sent keys, and none after the stop
    assert scripted.attempts == [] and released == []
