"""The walker's failed-leg rule (Hong's H153, plan LEG237 row L1): a timed-out leg is retried at the same stop, and
the third failed leg in a row ends the run with reason `unreached`.

The rig is `test_walker_run`'s sim rig (a `SimWorld` on the FF2 fixture, `SimLink`, `SimPositionSource`, one
`SimClock`, a real `InputLayer`), with the walker's `log` captured and a sink that can switch the world's no-op knob
between legs: during a no-op leg the keys move nothing, so the leg runs out of its 20 s with moves sent.
"""

from dataclasses import replace

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from test_walker_run import CSV, FF2, FLOOR_MID, FLOOR_RIGHT, TERRAIN, Releases, _world

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.input.input_layer import InputLayer
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome, MemorySink
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import SimParams, load_terrain
from src.route.walker import RouteWalker, RunSummary, WalkerConfig

S =1_000_000_000
H153 = WalkerConfig(use_stimulus=False, leg_timeout_s=20.0, max_laps=1, failed_legs_stop=3)
ASK = " Is the game window in front, and is the character free to move?"


@pytest.fixture(scope="module")
def ff2():
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    assert agent.pathGraph is not None
    rg = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(rg)
    terrain = load_terrain(TERRAIN)
    assert is_successful(terrain)
    return FF2(rg.unwrap(), terrain.unwrap(), list(agent.map_rotation_order))


class NoOpSink(MemorySink):
    """A `MemorySink` that sets the world's no-op knob for each leg: the legs whose index (0-based, in write order) is
    in `no_op_legs` move nothing. `on_leg(record, index)`, when given, runs after each write (a sink's own action)."""

    def __init__(self, world, no_op_legs, on_leg=None):
        super().__init__()
        self.world = world
        self.no_op_legs = set(no_op_legs)
        self.on_leg = on_leg
        self._set(0)

    def _set(self, index):
        self.world.noise = replace(self.world.noise, no_op_p=1.0 if index in self.no_op_legs else 0.0)

    def write_leg(self, rec):
        written = super().write_leg(rec)
        if self.on_leg is not None:
            self.on_leg(rec, len(self.legs) - 1)
        self._set(len(self.legs))
        return written


class Misses:
    """A position source that misses (the dot not found) from `from_s` of the clock on, else reads the world."""

    def __init__(self, source, clock, from_s=0.0):
        self.source, self.clock, self.from_ns = source, clock, from_s * S

    def read(self):
        return Failure("miss") if self.clock.now_ns() >= self.from_ns else self.source.read()


class MissesAfterTheFirstMove:
    """A position source that, in every leg after the first (the one that reaches the first stop), reads the world until
    the leg's first move changes the world's position, then misses to the end of the leg: each such leg sends exactly 1
    move and times out."""

    def __init__(self, source, world, sink):
        self.source, self.world, self.sink = source, world, sink
        self.written = 0
        self.before = None

    def read(self):
        if len(self.sink.legs) != self.written:  # a new leg began: note where the world stands before its first move
            self.written = len(self.sink.legs)
            self.before = self.world.pos if self.written >= 1 else None
        if self.before is not None and self.world.pos != self.before:
            return Failure("miss")
        return self.source.read()


class TooManyLegs(AssertionError):
    pass


class Rig:
    def __init__(self, ff2, start, config=H153, no_op_legs=(), on_leg=None, misses_from_s=None, one_move_only=False,
                 leg_cap=None):
        self.lines = []
        self.world = _world(ff2, start)
        self.clock = SimClock()
        link = SimLink(self.world, self.clock, SimParams())
        positions = SimPositionSource(self.world, self.clock, miss_p=0, rng=np.random.default_rng(2))
        if misses_from_s is not None:
            positions = Misses(positions, self.clock, misses_from_s)
        self.layer = InputLayer(link, TimingModel(np.random.default_rng(3)))
        self.releases = Releases(self.layer)
        hook = on_leg
        if leg_cap is not None:  # fail fast: a walker that never stops raises here instead of hanging pytest

            def hook(rec, index):
                if index >= leg_cap:
                    raise TooManyLegs(f"{index + 1} legs written: the walker did not stop")
                if on_leg is not None:
                    on_leg(rec, index)

        self.sink = NoOpSink(self.world, no_op_legs, hook)
        if one_move_only:
            positions = MissesAfterTheFirstMove(positions, self.world, self.sink)
        self.rotation = [node.minimap_position for node in ff2.rotation]
        self.walker = RouteWalker(ff2.rg, ff2.rotation, self.layer, positions, self.clock, self.sink,
                                  np.random.default_rng(0), config, log=self.lines.append)

    def slots(self, legs):
        return [(r.lap, r.leg, r.src, r.dst) for r in legs]


def _failed_line(rec, stop, tries=3):
    x, y = rec.dst
    sent = "1 move was" if len(rec.moves) == 1 else f"{len(rec.moves)} moves were"
    return (f"leg to stop {stop + 1} at ({x}, {y}): not reached in 20 s although {sent} sent (try {tries} of 3); "
            "trying the same stop again")


def _end_line(dst, stop):
    return (f"the character did not reach stop {stop + 1} at ({dst[0]}, {dst[1]}) in 3 tries of 20 s each; the run "
            "stops here." + ASK)


def test_three_failed_legs_at_one_stop_end_the_run_unreached(ff2):
    rig = Rig(ff2, FLOOR_RIGHT, no_op_legs=range(100))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 4, "unreached"))
    legs = rig.sink.legs
    assert legs[0].outcome == LegOutcome.REACHED
    assert rig.slots(legs[1:]) == [(1, 0, FLOOR_RIGHT, rig.rotation[1])] * 3
    assert [r.outcome for r in legs[1:]] == [LegOutcome.TIMED_OUT] * 3
    assert all(r.moves for r in legs[1:])
    assert rig.sink.laps == []
    assert rig.releases.count == 1
    assert rig.lines == [_failed_line(legs[1], 1, 1), _failed_line(legs[2], 1, 2), _end_line(rig.rotation[1], 1)]


def test_a_reached_leg_sets_the_count_back_to_zero(ff2):
    # stop 2 fails once then is reached; stop 3 fails twice then is reached: 3 failed legs, never 3 in a row
    rig = Rig(ff2, FLOOR_RIGHT, no_op_legs={1, 3, 4})

    result = rig.walker.run()

    assert result == Success(RunSummary(1, 11, "max_laps"))
    legs = rig.sink.legs
    assert [r.outcome for r in legs[1:6]] == [LegOutcome.TIMED_OUT, LegOutcome.REACHED, LegOutcome.TIMED_OUT,
                                              LegOutcome.TIMED_OUT, LegOutcome.REACHED]
    assert [(r.lap, r.leg) for r in legs[1:]] == [(1, 0), (1, 0), (1, 1), (1, 1), (1, 1)] + [(1, i) for i in range(2, 7)]
    assert rig.lines == [_failed_line(legs[1], 1, 1), _failed_line(legs[3], 2, 1), _failed_line(legs[4], 2, 2)]


def test_the_approach_slot_is_retried_at_the_first_stop(ff2):
    rig = Rig(ff2, FLOOR_MID, no_op_legs=range(100))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 3, "unreached"))
    assert rig.slots(rig.sink.legs) == [(0, 0, None, FLOOR_RIGHT)] * 3
    assert [r.outcome for r in rig.sink.legs] == [LegOutcome.TIMED_OUT] * 3
    assert rig.lines[-1] == _end_line(FLOOR_RIGHT, 0) and len(rig.lines) == 3


def test_the_last_stop_of_a_lap_is_retried_inside_its_lap_and_the_lap_is_not_written(ff2):
    rig = Rig(ff2, FLOOR_RIGHT, no_op_legs={7, 8, 9})

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 10, "unreached"))
    assert rig.slots(rig.sink.legs[7:]) == [(1, 6, rig.rotation[6], FLOOR_RIGHT)] * 3
    assert rig.sink.laps == []
    assert rig.lines[-1] == _end_line(FLOOR_RIGHT, 0)


def test_a_lap_record_counts_every_try_of_the_lap(ff2):
    # LEG237-D3 A: the lap whose last stop needed 2 tries has n + 1 leg records; the next lap, with no retry, has n
    rig = Rig(ff2, FLOOR_RIGHT, config=replace(H153, max_laps=2), no_op_legs={7})
    n = len(rig.rotation)

    result = rig.walker.run()

    assert result == Success(RunSummary(2, 1 + n + 1 + n, "max_laps"))
    legs = rig.sink.legs
    assert [r.outcome for r in legs[7:9]] == [LegOutcome.TIMED_OUT, LegOutcome.REACHED]
    first, second = rig.sink.laps
    assert (first.lap, first.legs, first.all_reached) == (1, n + 1, False)
    assert (first.start_ns, first.end_ns) == (legs[1].start_ns, legs[8].end_ns)
    assert (second.lap, second.legs, second.all_reached) == (2, n, True)


@pytest.mark.parametrize("at", [1, 3])
def test_a_sink_that_stops_the_run_on_a_failure_gets_no_line_from_the_walker(ff2, at):
    # B19-D1's path: the session's sink logs its own line and stops the run inside write_leg (I-1)
    def lost(rec, index):
        if rec.outcome == LegOutcome.TIMED_OUT and index == at:
            rig.lines.append("character lost")
            rig.walker.stop_now()

    rig = Rig(ff2, FLOOR_RIGHT, no_op_legs=range(100), on_leg=lost)

    result = rig.walker.run()

    assert result == Success(RunSummary(0, at + 2, "stopped"))
    legs = rig.sink.legs
    assert [r.outcome for r in legs[1:]] == [LegOutcome.TIMED_OUT] * at + [LegOutcome.STOPPED]
    assert rig.slots(legs[1:]) == [(1, 0, FLOOR_RIGHT, rig.rotation[1])] * (at + 1)
    assert rig.lines == [_failed_line(legs[i], 1, i) for i in range(1, at)] + ["character lost"]


def test_a_failed_leg_with_one_move_says_1_move_was_sent(ff2):
    # the leg sends 1 move, then every read misses: 20 s on, TIMED_OUT with 1 move. The second try's leg ends the run
    # from the sink (a third try would read the world where the move left the character and be reached)
    def stop_after_second_try(rec, index):
        if index == 2:
            rig.walker.stop_now()

    rig = Rig(ff2, FLOOR_RIGHT, one_move_only=True, on_leg=stop_after_second_try, leg_cap=10)

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 4, "stopped"))
    first = rig.sink.legs[1]
    assert (first.outcome, len(first.moves)) == (LegOutcome.TIMED_OUT, 1)
    assert rig.lines == [f"leg to stop 2 at ({first.dst[0]}, {first.dst[1]}): not reached in 20 s although 1 move was "
                         "sent (try 1 of 3); trying the same stop again"]


def test_a_failed_leg_with_no_move_is_counted_and_retried_with_only_the_end_line(ff2):
    # leg_cap: if the walker stopped counting no-move legs it would retry forever; this fails at the 10th leg instead
    rig = Rig(ff2, FLOOR_MID, misses_from_s=0.0, leg_cap=10)

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 3, "unreached"))
    assert [(r.outcome, r.moves) for r in rig.sink.legs] == [(LegOutcome.TIMED_OUT, ())] * 3
    assert rig.lines == [_end_line(FLOOR_RIGHT, 0)]


def test_with_the_rule_off_a_timed_out_leg_goes_on_to_the_next_stop_and_nothing_is_logged(ff2):
    rig = Rig(ff2, FLOOR_RIGHT, config=replace(H153, failed_legs_stop=None), no_op_legs=range(1, 7))

    result = rig.walker.run()

    assert result == Success(RunSummary(1, 8, "max_laps"))
    assert [r.outcome for r in rig.sink.legs[1:7]] == [LegOutcome.TIMED_OUT] * 6
    assert [r.leg for r in rig.sink.legs[1:]] == list(range(7))
    (lap,) = rig.sink.laps
    assert (lap.legs, lap.all_reached) == (7, False)
    assert rig.lines == []


def test_a_retry_starts_the_bad_picture_stretch_again(ff2):
    # the first try's bad stretch (from 8 s to its 15 s timeout) does not carry into the retry: the retry stops 10 s in
    config = replace(H153, leg_timeout_s=15.0, bad_picture=10.0)
    rig = Rig(ff2, FLOOR_RIGHT, config=config, no_op_legs=range(100), misses_from_s=8.0)

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 3, "bad_minimap"))
    first, retry = rig.sink.legs[1:]
    assert first.outcome == LegOutcome.TIMED_OUT and retry.outcome == LegOutcome.BAD_MINIMAP
    assert (retry.lap, retry.leg, retry.dst) == (first.lap, first.leg, first.dst)
    assert 10 * S <= retry.end_ns - retry.start_ns < 11 * S
    assert len(rig.lines) == 2 and rig.lines[0].startswith("leg to stop 2 ") and "15 s" in rig.lines[0]


def test_the_between_legs_hook_runs_after_the_approach_and_tries_1_and_2_but_not_after_the_try_that_ends_the_run(ff2):
    # the merged walker's hook (LEG237-PLAN 2.3): after each leg that goes on, not after the third failed leg (the end)
    calls = []
    rig = Rig(ff2, FLOOR_RIGHT, config=replace(H153, between_legs=calls.append), no_op_legs=range(100))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 4, "unreached"))
    legs = rig.sink.legs
    assert [c.record for c in calls] == legs[:3]
    assert [(c.lap, c.leg) for c in calls] == [(0, 0), (1, 0), (1, 0)]
    assert legs[3].outcome == LegOutcome.TIMED_OUT
