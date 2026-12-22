"""Tests for the rune rotation, the `between_legs` hook that runs rune trips (rune plan task C19, contract R10).

The plan's tests 8 to 11 and 13 (piece b, RUNE249-C19b): the rotation is driven by hand with `BetweenLegs` events, a
`CappedWatch` (`rune_fakes.FakeWatch` on a `FakeClock`, with a read cap) gives `latest()`, and a `FakeTrip` records
each `run(sighting, lap, leg)` and returns scripted `TripResult`s. The plan's test 12 and test 12b (piece c,
RUNE249-C19c; 12b is Ruling RUNE249-C19-12B): a real `RouteWalker` with the rotation as its hook and a real `RuneTrip`
on the simulator, the rig of `test_between_legs.py` (whose tests 1 to 7 are the walker's side of the hook).

Caps, so no mutant can hang a test: `CappedWatch.latest` fails after `READ_CAP` reads, `SeqWatch.latest` when its
script is used up, `FakeTrip.run` on a trip past its script, test 13's child process has a 120 s timeout, and the
runs of tests 12 and 12b fail after `SIM_CAP_NS` of simulated time (`CappedSimClock`), `SIM_READ_CAP` watch reads
(`SimWatch`) or a trip's fourth record.
"""
import subprocess
import sys
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from rune_fakes import S, FakeClock, FakeWatch, ScriptedAttempts, ff2_trip_map

import src.rune_solver.trip as trip_module
from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.input.input_layer import InputLayer
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome, LegRecord, MemorySink
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain
from src.route.walker import BetweenLegs, RouteWalker, RunSummary, WalkerConfig
from src.rune_solver.attempt_log import AttemptOutcome as O
from src.rune_solver.attempt_log import MemoryRuneSink, RuneAttempt
from src.rune_solver.rotation import RuneRotation
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import RuneTrip, TripResult, in_reach
from src.rune_solver.watch import RuneSighting

REPO = Path(__file__).resolve().parents[2]
READ_CAP = 20
POS_1 = (90, 56)  # C15's floor icon
POS_2 = (120, 56)  # another place: a new rune number (R8)
STOPS = (O.STOPPED, O.LINK_DOWN, O.BAD_MINIMAP, O.NO_ROUTE)  # BAD_MINIMAP: H150; NO_ROUTE: H157


def sighting(rune: int = 1, last: int = S, *, present: bool = True, pos: tuple[int, int] = POS_1,
             first: int = S) -> RuneSighting:
    return RuneSighting(rune, pos, first, last, present, 0 if present else 1, None)


def event(lap: int = 1, leg: int = 2) -> BetweenLegs:
    record = LegRecord(lap, leg, (10, 60), (40, 60), 0, 0, LegOutcome.REACHED, (), 0, 0, 0)
    return BetweenLegs(lap, leg, record)


def result(outcome: O, rune: int = 1) -> TripResult:
    return TripResult(rune, 1, outcome, (90, 60))


class CappedWatch(FakeWatch):
    """`FakeWatch` whose `latest()` fails the test after `READ_CAP` reads."""

    def latest(self):
        if self.looks >= READ_CAP:
            raise AssertionError(f"latest() read more than {READ_CAP} times")
        return super().latest()


class SeqWatch:
    """`latest()` call k returns `script[k - 1]`; a call past the script fails the test."""

    def __init__(self, script: Sequence[RuneSighting | None]) -> None:
        self._script = list(script)
        self.looks = 0

    def latest(self):
        self.looks += 1
        if self.looks > len(self._script):
            raise AssertionError("latest() read past its script")
        return self._script[self.looks - 1]


class FakeTrip:
    """`run` call k appends `(sighting, lap, leg)` to `calls`, runs `during(k)` (e.g. to move the clock while the trip
    runs) and returns `results[k - 1]`; a call past the results fails the test."""

    def __init__(self, results: Sequence[TripResult], *, during: Callable[[int], None] | None = None) -> None:
        self._results = list(results)
        self._during = during
        self.calls: list[tuple[RuneSighting, int, int]] = []

    def run(self, sighting: RuneSighting, lap: int, leg: int) -> TripResult:
        self.calls.append((sighting, lap, leg))
        k = len(self.calls)
        if k > len(self._results):
            raise AssertionError(f"trip {k} run, only {len(self._results)} scripted")
        if self._during is not None:
            self._during(k)
        return self._results[k - 1]


class Rig:
    def __init__(self, script: Sequence, results: Sequence[TripResult], *, trip_ends_at: int | None = None,
                 watch=None) -> None:
        self.clock = FakeClock()
        self.watch = CappedWatch(self.clock, script) if watch is None else watch
        during = None if trip_ends_at is None else self._end_trip_at(trip_ends_at)
        self.trip = FakeTrip(results, during=during)
        self.stops = 0
        self.rotation = RuneRotation(self.watch, self.trip, self._stop_walker)

    def _end_trip_at(self, t_ns: int) -> Callable[[int], None]:
        def during(k: int) -> None:  # the trip runs until t_ns; the watch's looks meanwhile are due as it returns
            self.clock.now = max(self.clock.now, t_ns)
        return during

    def _stop_walker(self) -> None:
        self.stops += 1

    def call_at(self, t_ns: int, lap: int = 1, leg: int = 2) -> None:
        self.clock.now = t_ns
        self.rotation(event(lap, leg))


# ---- test 8 ----

@pytest.mark.parametrize("script", [[], [(S, sighting(present=False))]], ids=["no_sighting", "present_false"])
def test_8_no_sighting_or_an_absent_rune_runs_no_trip(script):
    rig = Rig(script, [])
    rig.call_at(2 * S)
    assert rig.trip.calls == []
    assert rig.rotation.trips == ()
    assert rig.rotation.ended_by is None
    assert rig.stops == 0


# ---- test 9 ----

def test_9a_a_present_rune_runs_one_trip_with_the_events_lap_and_leg():
    seen = sighting()
    rig = Rig([(S, seen)], [result(O.UNREACHED)])
    rig.call_at(S, lap=1, leg=2)
    assert len(rig.trip.calls) == 1
    got, lap, leg = rig.trip.calls[0]
    assert got is seen
    assert (lap, leg) == (1, 2)


def test_9b_after_solved_a_larger_last_seen_ns_runs_a_second_trip():
    """N4 B2: the icon is still there after a SOLVED, so the read was wrong. The second SOLVED replaces the kept value
    (3 s, read as trip 2 returns), so a look at that value runs no third trip; the first kept value (2 s) would run one.
    A third result is scripted, so a rotation that runs it fails the assert below, not `FakeTrip`'s cap."""
    rig = Rig([(S, sighting(last=S)), (2 * S, sighting(last=2 * S)), (3 * S, sighting(last=3 * S))],
              [result(O.SOLVED), result(O.SOLVED), result(O.SOLVED)], trip_ends_at=2 * S)
    rig.call_at(S, lap=1, leg=2)
    rig.call_at(3 * S, lap=1, leg=3)
    rig.call_at(4 * S, lap=1, leg=4)  # latest() is still the 3 s look: the value kept at trip 2's end
    assert [(s.rune, s.last_seen_ns, lap, leg) for s, lap, leg in rig.trip.calls] == [(1, S, 1, 2), (1, 3 * S, 1, 3)]


def test_9c_after_solved_the_kept_last_seen_ns_or_an_absent_look_runs_no_trip():
    """The kept value is `latest().last_seen_ns` as the trip returns (2 s), not the sighting's own (1 s)."""
    rig = Rig([(S, sighting(last=S)), (2 * S, sighting(last=2 * S)), (4 * S, sighting(last=3 * S, present=False))],
              [result(O.SOLVED)], trip_ends_at=2 * S)
    rig.call_at(S)
    rig.call_at(3 * S, leg=3)  # present, last_seen_ns 2 s: the value kept at the trip's end
    rig.call_at(4 * S, leg=4)  # present=False, though its last_seen_ns (3 s) is larger
    assert len(rig.trip.calls) == 1


def test_9d_after_solved_with_latest_none_as_the_trip_returns_the_sightings_own_last_seen_ns_is_kept():
    watch = SeqWatch([sighting(last=S), None, sighting(last=S), sighting(last=2 * S), sighting(last=3 * S)])
    rig = Rig([], [result(O.SOLVED), result(O.UNREACHED), result(O.UNREACHED)], watch=watch)  # 3rd: see 9b's note
    rig.call_at(S)  # reads 1 and 2: the trip, then None as it returns, so S is kept
    rig.call_at(2 * S, leg=3)  # read 3: last_seen_ns S, the kept value: no trip
    rig.call_at(3 * S, leg=4)  # read 4: 2 s > S: the second trip (UNREACHED, so no read as it returns)
    rig.call_at(4 * S, leg=5)  # read 5: 3 s, larger still: that UNREACHED trip dropped the kept S, so no third trip
    assert [s.last_seen_ns for s, _, _ in rig.trip.calls] == [S, 2 * S]
    assert watch.looks == 5


def test_9e_after_solved_a_new_rune_number_runs_a_trip():
    rig = Rig([(S, sighting(1, last=S)), (3 * S, sighting(2, last=3 * S, pos=POS_2, first=3 * S))],
              [result(O.SOLVED), result(O.SOLVED, rune=2)])
    rig.call_at(S)
    rig.call_at(3 * S, leg=3)
    assert [(s.rune, s.pos) for s, _, _ in rig.trip.calls] == [(1, POS_1), (2, POS_2)]


# ---- test 10 ----

@pytest.mark.parametrize("outcome", [O.UNREACHED, O.RUNE_GONE])
def test_10_a_rune_not_solved_runs_no_trip_again_and_the_same_rune_at_a_new_place_does(outcome):
    """A handled number gets no second trip after anything but SOLVED, even with a larger last_seen_ns; the rune seen at
    a new position is a new number (R8) and gets its trip."""
    rig = Rig([(S, sighting(1, last=S)), (2 * S, sighting(1, last=2 * S)),
               (3 * S, sighting(2, last=3 * S, pos=POS_2, first=3 * S))],
              [result(outcome), result(O.UNREACHED, rune=2)])
    rig.call_at(S)
    rig.call_at(2 * S, leg=3)  # rune 1 still present, seen later: no trip
    assert len(rig.trip.calls) == 1
    rig.call_at(3 * S, leg=4)
    assert [s.rune for s, _, _ in rig.trip.calls] == [1, 2]


# ---- test 11 ----

@pytest.mark.parametrize("outcome", STOPS)
def test_11a_a_trip_that_ends_the_run_stops_the_walker_once(outcome):
    done = result(outcome)
    rig = Rig([(S, sighting())], [done])
    rig.call_at(S)
    assert rig.stops == 1
    assert rig.rotation.ended_by is outcome
    assert rig.rotation.trips == (done,)


@pytest.mark.parametrize("outcome", [O.SOLVED, O.RUNE_GONE, O.UNREACHED, O.ARROWS_IGNORED, O.GUARDED])
def test_11b_any_other_trip_end_leaves_the_walker_going(outcome):
    done = result(outcome)
    rig = Rig([(S, sighting())], [done])
    rig.call_at(S)
    assert rig.stops == 0
    assert rig.rotation.ended_by is None
    assert rig.rotation.trips == (done,)


def test_11c_trips_holds_the_results_in_order():
    first, second, third = result(O.UNREACHED, 1), result(O.SOLVED, 2), result(O.LINK_DOWN, 3)
    rig = Rig([(S, sighting(1)), (2 * S, sighting(2, last=2 * S, pos=POS_2, first=2 * S)),
               (3 * S, sighting(3, last=3 * S, pos=POS_1, first=3 * S))], [first, second, third])
    rig.call_at(S)
    assert rig.rotation.trips == (first,)
    rig.call_at(2 * S, leg=3)
    rig.call_at(3 * S, leg=4)
    assert rig.rotation.trips == (first, second, third)
    assert rig.rotation.ended_by is O.LINK_DOWN
    assert rig.stops == 1
    with pytest.raises(AttributeError):
        rig.rotation.trips = ()  # read-only


# ---- tests 12 and 12b: the walker, a real RuneTrip and the rotation on the simulator ----

FIXTURES = REPO / "tests" / "fixtures"
SIM12 = WalkerConfig(use_stimulus=False, leg_timeout_s=120.0, max_laps=2)  # leg_timeout_s: a virtual-time guard
SIM_CAP_NS = 600 * S  # two laps and a trip take well under it
SIM_READ_CAP = 500
GROUND_1 = (90, 60)  # POS_1's ground point (U03-D1), the floor line; no map node sits there, so the trip adds one
NO_CLASS = "no character class selected"


def line_4c(*, no_key: bool) -> str:
    """C18b rule 4's line c for rune 1 at POS_1 with a trip graph that could not be built, word for word."""
    return ("rune 1 at (90, 56): the rune's ground point, (90, 60), could not be added to the map's routes "
            f"({NO_CLASS}); the run stops here" + (", and no key was pressed for this rune" if no_key else "")
            + ". (90, 56) is the centre of the rune's icon on the minimap, and (90, 60) is where the bot takes the "
            "rune to stand on the ground.")


@dataclass
class FF2:
    agent: MapleAgent
    rg: RouteGraph
    terrain: SimTerrain
    rotation: list


@pytest.fixture(scope="module")
def ff2() -> FF2:
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(FIXTURES / "fossil_foundry_2.csv"))
    assert agent.pathGraph is not None
    rg = RouteGraph.build(agent.pathGraph, MovementParams())
    terrain = load_terrain(FIXTURES / "ff2_terrain.json")
    assert is_successful(rg) and is_successful(terrain)
    return FF2(agent, rg.unwrap(), terrain.unwrap(), list(agent.map_rotation_order))


def rotation_legs(n: int, laps: int) -> list[tuple[int, int]]:
    return [(0, 0)] + [(lap, i) for lap in range(1, laps + 1) for i in range(n)]


def map_state(ff2: FF2) -> tuple:
    """The map's graph (nodes, edges with their data, teleport links, split ends) and its `node_map` (keys, nodes and
    their points), to compare."""
    graph = ff2.rg.graph
    return (list(graph.nodes), [(u, v, repr(data)) for u, v, data in graph.edges(data=True)], ff2.rg.teleport_links,
            ff2.rg.split_ends, [(key, node, node.minimap_position) for key, node in ff2.agent.node_map.items()])


class CappedSimClock(SimClock):
    """A `SimClock` that fails the test once the run has taken `SIM_CAP_NS` of simulated time."""

    def advance(self, ns: int) -> None:
        super().advance(ns)
        assert self.now_ns() < S + SIM_CAP_NS, "the run did not end in 600 s of simulated time"


class SimNow:
    """`FakeWatch`'s clock on the simulator's time: `now` is the `SimClock`'s `now_ns()`."""

    def __init__(self, clock: SimClock) -> None:
        self._clock = clock

    @property
    def now(self) -> int:
        return self._clock.now_ns()


class SimWatch(FakeWatch):
    """`FakeWatch` on the simulator's time; `latest()` fails the test after `SIM_READ_CAP` reads."""

    def __init__(self, clock: SimClock) -> None:
        super().__init__(SimNow(clock))

    def latest(self):
        if self.looks >= SIM_READ_CAP:
            raise AssertionError(f"latest() read more than {SIM_READ_CAP} times")
        return super().latest()


class LegSink(MemorySink):
    """The walker's sink; `on_leg(rec)` runs after each leg record is kept."""

    def __init__(self, on_leg: Callable[[LegRecord], None]) -> None:
        super().__init__()
        self._on_leg = on_leg

    def write_leg(self, rec: LegRecord):
        written = super().write_leg(rec)
        self._on_leg(rec)
        return written


class TripSink(MemoryRuneSink):
    """The trip's sink; `on_write(rec)` runs after each record is kept."""

    def __init__(self, on_write: Callable[[RuneAttempt], None]) -> None:
        super().__init__()
        self._on_write = on_write

    def write_attempt(self, rec: RuneAttempt):
        written = super().write_attempt(rec)
        self._on_write(rec)
        return written


@dataclass
class Sim12:
    result: object  # what `run` returned
    rotation: RuneRotation | None
    sink: MemorySink
    trip_sink: MemoryRuneSink
    lines: list  # the trip's log lines, each with the number of leg records written when it came
    builds: list  # each trip graph build: (its node's point, leg records written, the last one's (lap, leg))
    plays: list  # the link's play count at each trip graph build
    attempt_plays: list  # the link's play count at each attempt


def sim12(ff2: FF2, monkeypatch, *, hooked: bool = True, fail_build: int = 0, retrip: bool = False) -> Sim12:
    """One run of `SIM12` on FF2 from rotation[0] (the rig of test_between_legs.py, NoiseConfig.off()). The watch shows
    rune 1 at POS_1 from the end of leg (1, 2); the trip's SOLVED record (its end) adds `present=False`, unless
    `retrip`: then rune 1 is seen again, later (a larger `last_seen_ns`), at the end of leg (1, 3). `hooked`:
    `between_legs` is a `RuneRotation` over a real `RuneTrip` built with a `TripMap` of the map (R9b: the walker's own
    generator and config) and `ScriptedAttempts` SOLVED; else no hook. Build call `fail_build` of the trip map (from 1;
    0 never) fails with `NO_CLASS`."""
    params = SimParams()
    clock = CappedSimClock()
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, NoiseConfig.off(), np.random.default_rng(1),
                     ff2.rotation[0].minimap_position)
    link = SimLink(world, clock, params)
    layer = InputLayer(link, TimingModel(np.random.default_rng(3)))
    positions = SimPositionSource(world, clock, miss_p=0, rng=np.random.default_rng(2))
    watch = SimWatch(clock)
    first: list[int] = []

    def on_leg(rec: LegRecord) -> None:
        now = clock.now_ns()
        if (rec.lap, rec.leg) == (1, 2):
            first.append(now)
            watch.add(now, RuneSighting(1, POS_1, now, now, True, 0, None))
        elif (rec.lap, rec.leg) == (1, 3) and retrip:  # still shown after the SOLVED, seen later (N4 B2)
            watch.add(now, RuneSighting(1, POS_1, first[0], now, True, 0, None))

    def on_write(rec: RuneAttempt) -> None:
        assert rec.attempt <= 3, "the trip did not end"
        if rec.outcome is O.SOLVED and not retrip:
            watch.add(clock.now_ns(), RuneSighting(1, POS_1, first[0], first[0], False, 1, None))

    sink = LegSink(on_leg)
    trip_sink = TripSink(on_write)
    lines: list[tuple[str, int]] = []
    builds: list[tuple[tuple[int, int], int, tuple[int, int]]] = []
    plays: list[int] = []
    attempt_plays: list[int] = []

    def build(nodes):
        builds.append((list(nodes.values())[-1].minimap_position, len(sink.legs),
                       (sink.legs[-1].lap, sink.legs[-1].leg)))
        plays.append(link.plays)
        return Failure(NO_CLASS) if len(builds) == fail_build else ff2.agent.buildPathGraphFor(nodes)

    rng = np.random.default_rng(0)
    rotation = None
    config = SIM12
    if hooked:
        scripted = ScriptedAttempts([O.SOLVED]).install(monkeypatch, trip_module)
        scripted.on_attempt = lambda k: attempt_plays.append(link.plays)
        tm = ff2_trip_map(ff2.agent, ff2.rg, build=build, rng=rng, config=SIM12)
        trip = RuneTrip(tm, layer, positions, object(), watch, object(), object(),  # pyright: ignore[reportArgumentType]
                        object(), object(), object(), clock, trip_sink, threading.Event(),  # pyright: ignore[reportArgumentType]
                        use_stimulus=False, log=lambda line: lines.append((line, len(sink.legs))))
        rotation = RuneRotation(watch, trip, lambda: walker.stop_now())  # pyright: ignore[reportArgumentType]
        config = replace(SIM12, between_legs=rotation)
    walker = RouteWalker(ff2.rg, ff2.rotation, layer, positions, clock, sink, rng, config, log=lambda line: None)
    result = walker.run()
    return Sim12(result, rotation, sink, trip_sink, lines, builds, plays, attempt_plays)


def test_12_a_rune_trip_between_two_legs_on_the_simulator(ff2, monkeypatch):
    """Plan test 12 with H157's amendment: rune 1 shown at (90, 56) from the end of leg (1, 2) and `present=False` once
    the trip ends → exactly one trip, run after leg (1, 2)'s record is written, which walks to the rune (keys sent)
    and ends SOLVED; the next record is leg (1, 3); the sink holds only rotation legs (hard rule 6); `run` completes
    its `max_laps`; the map's graph, its `node_map` and the legs after the trip are as in a run with no trip."""
    before = map_state(ff2)
    run = sim12(ff2, monkeypatch)
    after_trip = map_state(ff2)
    plain = sim12(ff2, monkeypatch, hooked=False)
    n = len(ff2.rotation)
    rot = [node.minimap_position for node in ff2.rotation]

    assert [(r.lap, r.leg) for r in run.sink.legs] == rotation_legs(n, 2)  # no trip walk record (hard rule 6)
    assert run.rotation is not None
    assert [(t.rune, t.attempts, t.outcome) for t in run.rotation.trips] == [(1, 1, O.SOLVED)]
    assert run.rotation.ended_by is None
    assert run.builds == [(GROUND_1, 4, (1, 2))]  # one trip, after leg (1, 2)'s record: (0, 0), (1, 0), (1, 1), (1, 2)
    assert not in_reach(rot[3], POS_1, RuneParams()) and run.attempt_plays[0] > run.plays[0]  # the trip walked
    assert [rec.outcome for rec in run.trip_sink.attempts] == [O.SOLVED] and run.lines == []
    after = run.sink.legs[4]
    assert (after.lap, after.leg, after.src, after.dst, after.outcome) == (1, 3, rot[3], rot[4], LegOutcome.REACHED)
    assert in_reach(after.moves[0].pos, POS_1, RuneParams())  # leg (1, 3) planned from where the trip left it (DC3)
    assert run.result == plain.result == Success(RunSummary(2, 1 + 2 * n, "max_laps"))
    assert after_trip == before == map_state(ff2)
    assert [(r.lap, r.leg, r.src, r.dst, r.outcome) for r in run.sink.legs[4:]] == \
           [(r.lap, r.leg, r.src, r.dst, r.outcome) for r in plain.sink.legs[4:]]
    assert [(lap.lap, lap.legs, lap.all_reached) for lap in run.sink.laps] == \
           [(lap.lap, lap.legs, lap.all_reached) for lap in plain.sink.laps]


def test_12b_a_second_trip_of_the_rune_has_no_no_key_clause_where_a_first_trip_has_it(ff2, monkeypatch):
    """Ruling RUNE249-C19-12B (not in the plan), on Ruling RUNE248-NOKEY-D1 = B: test 12's rig, but after the SOLVED
    trip rune 1 is shown again, later, at the end of leg (1, 3), so the rotation runs a second trip of rune 1 through
    the same `RuneTrip`. Its trip graph cannot be built (build call 2), so it ends NO_ROUTE with rule 4's line c
    without "no key was pressed for this rune" (trip 1 pressed keys), and the rotation stops the walker (H157): `run`
    ends "stopped" at leg (1, 4). The contrast, word for word: the same failure in rune 1's first trip (build call 1)
    gives the line with the clause. Only a NO_ROUTE trip says the clause or leaves it out, and NO_ROUTE ends the run
    (R10), so the run with the second trip ends stopped, not at `max_laps`."""
    second = sim12(ff2, monkeypatch, fail_build=2, retrip=True)
    first = sim12(ff2, monkeypatch, fail_build=1)

    assert second.rotation is not None and first.rotation is not None
    assert [(t.rune, t.attempts, t.outcome, t.end_pos) for t in second.rotation.trips][1:] == \
           [(1, 1, O.NO_ROUTE, None)]
    assert [t.outcome for t in second.rotation.trips] == [O.SOLVED, O.NO_ROUTE]
    assert second.builds == [(GROUND_1, 4, (1, 2)), (GROUND_1, 5, (1, 3))]  # trip 2 after leg (1, 3)'s record
    assert second.lines == [(line_4c(no_key=False), 5)]  # trip 1 (SOLVED) printed none; trip 2 no clause
    assert first.lines == [(line_4c(no_key=True), 4)]  # a first trip ending the same way says it
    assert [(rec.outcome, rec.detail) for rec in second.trip_sink.attempts] == \
           [(O.SOLVED, ""), (O.NO_ROUTE, f"trip graph: {NO_CLASS}")]
    assert second.rotation.ended_by is O.NO_ROUTE and first.rotation.ended_by is O.NO_ROUTE
    assert second.result == Success(RunSummary(0, 6, "stopped"))
    assert first.result == Success(RunSummary(0, 5, "stopped"))
    assert [(r.lap, r.leg, r.outcome) for r in second.sink.legs][-2:] == [(1, 3, LegOutcome.REACHED),
                                                                          (1, 4, LegOutcome.STOPPED)]


# ---- test 13 ----

@pytest.mark.slow
def test_13_importing_rotation_imports_no_model_capture_or_vision_module_and_the_walker_none_of_rune_solver():
    """The walker first: it must load no `src.rune_solver` module (contract g also checks it); then the rotation, which
    must load no `ultralytics`, `torch`, `bettercam` or `src.vision` module."""
    code = ("import sys; import src.route.walker; "
            "print(sorted(m for m in sys.modules if m.split('.')[:2] == ['src', 'rune_solver'])); "
            "import src.rune_solver.rotation; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    walker_line, rotation_line = done.stdout.strip().splitlines()
    assert walker_line == "[]"
    assert rotation_line == "[]"
