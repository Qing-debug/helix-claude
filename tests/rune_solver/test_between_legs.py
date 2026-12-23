"""Tests for the route walker's `between_legs` hook (rune plan task C19, contract R10, N3PC67-D5).

`WalkerConfig.between_legs` is called in `RouteWalker._run_laps` with `BetweenLegs(lap, leg, record)` right after a
leg's record is written, before the next leg, only for a leg that ended `REACHED` or `TIMED_OUT` and only when the
stop flag is not set. With the hook unset the walker is as before: the rest of the plan's test 1 is run, not pinned
here (`python -m pytest -q tests/route` passes with `git diff --stat -- tests/route` empty, which includes
`tests/route/test_walker_trace.py`'s ten digests), and the byte-identical simulator check is the T6 procedure (N4 B11).

The rig is `tests/route/test_walker_run.py`'s: SimWorld + SimLink + SimPositionSource (miss_p 0) under one SimClock, a
real InputLayer and a MemorySink, on Fossil Foundry 2.
"""

import threading
from dataclasses import FrozenInstanceError, dataclass, fields, replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Success

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome, LegRecord, MemorySink
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.route.ropes import RopeZones
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import BetweenLegs, HookDid, RouteWalker, RunSummary, WalkerConfig
from src.rune_solver.trip_graph import TripWalker

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"
TERRAIN = FIXTURES / "ff2_terrain.json"

FLOOR_RIGHT = (113, 60)  # rotation[0]
FLOOR_MID = (82, 60)     # rotation[1]
OFF_THE_MAP = (150, 10)  # off the graph and more than standing_band_px from every platform line

# A virtual-time guard: a leg that never arrives ends TIMED_OUT and fails the assertions instead of hanging the suite.
SIM = WalkerConfig(use_stimulus=False, leg_timeout_s=120.0, max_laps=2)


@dataclass
class FF2:
    rg: RouteGraph
    terrain: object
    rotation: list
    nodes: dict  # minimap position -> Node


@pytest.fixture(scope="module")
def ff2():
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    rg = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(rg)
    terrain = load_terrain(TERRAIN)
    assert is_successful(terrain)
    nodes = {n.minimap_position: n for n in agent.node_map.values()}
    return FF2(rg.unwrap(), terrain.unwrap(), list(agent.map_rotation_order), nodes)


@dataclass
class Rig:
    walker: RouteWalker
    world: SimWorld
    link: SimLink
    sink: MemorySink
    releases: list  # one entry per `layer.release_all` call
    lines: list     # the walker's `log` lines


class ConstSource:
    """A position source that always reads the same position."""

    def __init__(self, pos):
        self.pos = pos

    def read(self):
        return Success(self.pos)


def _rig(ff2, start, config, noise=None, sink=None, positions=None):
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, SimParams(),
                     NoiseConfig.off() if noise is None else noise, np.random.default_rng(1), start)
    clock = SimClock()
    link = SimLink(world, clock, SimParams())
    if positions is None:
        positions = SimPositionSource(world, clock, miss_p=0, rng=np.random.default_rng(2))
    layer = InputLayer(link, TimingModel(np.random.default_rng(3)))
    releases = []
    real_release = layer.release_all

    def counting():
        releases.append(threading.get_ident())
        return real_release()

    layer.release_all = counting
    sink = MemorySink() if sink is None else sink
    lines = []
    walker = RouteWalker(ff2.rg, ff2.rotation, layer, positions, clock, sink, np.random.default_rng(0), config,
                         log=lines.append)
    return Rig(walker, world, link, sink, releases, lines)


def _rotation_legs(ff2, laps):
    return [(0, 0)] + [(lap, i) for lap in range(1, laps + 1) for i in range(len(ff2.rotation))]


# --- test 1 ---------------------------------------------------------------------------------------------------


def test_1_the_hook_is_the_first_added_field_and_leaves_the_config_as_it_was():
    # the merged order (LEG237-PLAN 2.3): the hook, then bad_picture and failed_legs_stop, after the first three fields;
    # then the farming engine's two hooks (DES-B2a 2.1)
    assert [f.name for f in fields(WalkerConfig)] == [
        "use_stimulus", "leg_timeout_s", "max_laps", "between_legs", "bad_picture", "failed_legs_stop",
        "between_moves", "next_rotation",
    ]
    assert WalkerConfig().between_legs is None
    # positional construction and the repr the trace test writes into every pinned trace are unchanged
    assert repr(WalkerConfig(False, 30.0, 20)) == "WalkerConfig(use_stimulus=False, leg_timeout_s=30.0, max_laps=20)"
    assert repr(WalkerConfig()) == "WalkerConfig(use_stimulus=True, leg_timeout_s=None, max_laps=None)"
    assert repr(WalkerConfig(between_legs=print)) == repr(WalkerConfig())
    event = BetweenLegs(1, 2, LegRecord(1, 2, (48, 61), (58, 46), 0, 0, LegOutcome.REACHED, (), 0, 0, 0))
    with pytest.raises(FrozenInstanceError):
        event.lap = 3  # pyright: ignore[reportAttributeAccessIssue]


# --- test 2 ---------------------------------------------------------------------------------------------------


def test_2_one_call_per_leg_after_its_record_is_written_on_the_walkers_thread(ff2):
    seen = []

    def hook(ev):
        seen.append((ev, len(rig.sink.legs), len(rig.sink.laps), rig.sink.legs[-1], threading.get_ident()))

    rig = _rig(ff2, FLOOR_RIGHT, replace(SIM, between_legs=hook))
    out = {}

    def body():
        out["ident"] = threading.get_ident()
        out["result"] = rig.walker.run()

    thread = threading.Thread(target=body, name="walker-under-test")
    thread.start()
    thread.join(timeout=60.0)
    assert not thread.is_alive()

    n = len(ff2.rotation)
    assert out["result"] == Success(RunSummary(2, 1 + 2 * n, "max_laps"))
    assert len(seen) == 1 + 2 * n
    assert [(ev.lap, ev.leg) for ev, *_ in seen] == _rotation_legs(ff2, 2)
    for index, (ev, legs_written, _, last_written, ident) in enumerate(seen):
        assert legs_written == index + 1  # the call comes after its record is in the sink
        assert ev.record is last_written and ev.record is rig.sink.legs[index]
        assert ident == out["ident"] != threading.get_ident()
    laps_written = {(ev.lap, ev.leg): laps for ev, _, laps, _, _ in seen}
    assert laps_written[(1, n - 1)] == 0  # lap 1's record is written after its last leg's call
    assert laps_written[(2, 0)] == 1
    assert laps_written[(2, n - 1)] == 1
    assert [lap.lap for lap in rig.sink.laps] == [1, 2]


# --- test 3 ---------------------------------------------------------------------------------------------------


def test_3a_a_leg_that_times_out_is_followed_by_the_hook(ff2):
    calls = []
    config = WalkerConfig(use_stimulus=False, leg_timeout_s=1.0, max_laps=0,
                          between_legs=lambda ev: calls.append((ev.lap, ev.leg, ev.record.outcome)))
    rig = _rig(ff2, FLOOR_MID, config, noise=replace(NoiseConfig.off(), no_op_p=1.0))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 1, "max_laps"))
    assert calls == [(0, 0, LegOutcome.TIMED_OUT)]


def test_3b_a_leg_that_ends_link_down_is_not(ff2):
    calls = []
    rig = _rig(ff2, FLOOR_RIGHT, replace(SIM, between_legs=lambda ev: calls.append((ev.lap, ev.leg))))
    rig.link.fail_next = [InputError.LINK_LOST]  # the first play: the approach leg is reached with none, leg (1, 0)

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 2, "link_down"))
    assert [(r.lap, r.leg, r.outcome) for r in rig.sink.legs] == [(0, 0, LegOutcome.REACHED),
                                                                  (1, 0, LegOutcome.LINK_DOWN)]
    assert calls == [(0, 0)]


def test_3c_an_approach_leg_that_ends_off_map_is_not(ff2):
    calls = []
    rig = _rig(ff2, FLOOR_RIGHT, replace(SIM, between_legs=lambda ev: calls.append((ev.lap, ev.leg))),
               positions=ConstSource(OFF_THE_MAP))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 1, "off_map"))
    assert [(r.lap, r.leg, r.outcome) for r in rig.sink.legs] == [(0, 0, LegOutcome.OFF_MAP)]
    assert len(rig.lines) == 1  # the still rule's off-map line
    assert calls == []


class StopOnFirstLeg(MemorySink):
    """A sink whose first `write_leg` stops the walker: the stop lands between the leg's end and the hook."""

    def __init__(self):
        super().__init__()
        self.walker = None

    def write_leg(self, rec):
        written = super().write_leg(rec)
        if len(self.legs) == 1:
            self.walker.stop_now()
        return written


def test_3d_a_stop_between_the_legs_end_and_the_hook_skips_the_hook(ff2):
    calls = []
    sink = StopOnFirstLeg()
    rig = _rig(ff2, FLOOR_MID, replace(SIM, between_legs=lambda ev: calls.append((ev.lap, ev.leg))), sink=sink)
    sink.walker = rig.walker

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 2, "stopped"))
    assert [(r.lap, r.leg, r.outcome) for r in rig.sink.legs] == [(0, 0, LegOutcome.REACHED),
                                                                  (1, 0, LegOutcome.STOPPED)]
    assert calls == []


# --- test 4 ---------------------------------------------------------------------------------------------------


def test_4_a_hook_that_stops_the_walker_ends_the_run_with_no_move_after_it(ff2):
    calls, plays_at_stop = [], []

    def hook(ev):
        calls.append((ev.lap, ev.leg))
        plays_at_stop.append(rig.link.plays)
        rig.walker.stop_now()

    rig = _rig(ff2, FLOOR_MID, replace(SIM, between_legs=hook))

    result = rig.walker.run()

    assert result == Success(RunSummary(0, 2, "stopped"))
    assert calls == [(0, 0)]
    assert plays_at_stop[0] > 0 and rig.link.plays == plays_at_stop[0]
    assert [(r.lap, r.leg, r.outcome) for r in rig.sink.legs] == [(0, 0, LegOutcome.REACHED),
                                                                  (1, 0, LegOutcome.STOPPED)]
    assert rig.sink.legs[1].moves == ()
    assert rig.sink.laps == []


# --- test 5 ---------------------------------------------------------------------------------------------------


def test_5_after_a_hook_that_moves_the_character_the_rotation_goes_on(ff2):
    n = len(ff2.rotation)
    rot = [node.minimap_position for node in ff2.rotation]
    trip = []

    def hook(ev):
        if (ev.lap, ev.leg) == (1, 2):
            # Move the character onto another platform the way a trip does, with the walker's own walk_leg (its
            # record is not written: only `_run_laps` writes records).
            trip.append(rig.walker.walk_leg(ev.lap, ev.leg, None, ff2.nodes[FLOOR_RIGHT]))

    rig = _rig(ff2, FLOOR_RIGHT, replace(SIM, between_legs=hook))
    plain = _rig(ff2, FLOOR_RIGHT, SIM)

    result = rig.walker.run()
    plain_result = plain.walker.run()

    assert rot[3] != FLOOR_RIGHT and len(trip) == 1 and trip[0].outcome == LegOutcome.REACHED
    assert trip[0].moves  # the character really moved, from rot[3] to the floor
    legs = rig.sink.legs
    assert [(r.lap, r.leg) for r in legs] == _rotation_legs(ff2, 2)  # the trip's own record is not in the sink
    after = legs[legs.index(next(r for r in legs if (r.lap, r.leg) == (1, 2))) + 1]
    assert (after.lap, after.leg, after.src, after.dst, after.outcome) == (1, 3, rot[3], rot[4], LegOutcome.REACHED)
    assert after.moves[0].pos == trip[0].moves[-1].settled  # the next leg planned from where the trip left it
    assert result == plain_result == Success(RunSummary(2, 1 + 2 * n, "max_laps"))
    assert [(lap.lap, lap.legs, lap.all_reached) for lap in rig.sink.laps] == \
           [(lap.lap, lap.legs, lap.all_reached) for lap in plain.sink.laps]


# --- test 6 ---------------------------------------------------------------------------------------------------


def test_6_a_hook_that_does_nothing_leaves_every_record_as_with_no_hook(ff2):
    calls = []
    hooked = _rig(ff2, FLOOR_MID, replace(SIM, between_legs=lambda ev: calls.append((ev.lap, ev.leg))))
    plain = _rig(ff2, FLOOR_MID, SIM)

    hooked_result = hooked.walker.run()
    plain_result = plain.walker.run()

    assert calls == _rotation_legs(ff2, 2)
    assert hooked_result == plain_result
    assert hooked.sink.legs == plain.sink.legs
    assert hooked.sink.laps == plain.sink.laps
    assert hooked.link.plays == plain.link.plays


# --- test 7 ---------------------------------------------------------------------------------------------------


def test_7_a_hook_that_raises_leaves_run_through_its_finally(ff2):
    releases_at_hook = []

    def hook(ev):
        releases_at_hook.append(len(rig.releases))
        raise RuntimeError("the hook failed")

    rig = _rig(ff2, FLOOR_MID, replace(SIM, between_legs=hook))

    with pytest.raises(RuntimeError, match="the hook failed"):
        rig.walker.run()

    assert releases_at_hook == [0]
    assert len(rig.releases) == 1  # run's finally released the keys once
    assert [(r.lap, r.leg) for r in rig.sink.legs] == [(0, 0)]


# --- the farming engine's hook on a trip (DES-B2a 1.3 point 4) --------------------------------------------------


def test_a_trip_walker_asks_between_moves_and_not_between_legs(ff2):
    asked = []

    def between_moves(ev):
        asked.append((ev.lap, ev.leg, ev.moves_sent, ev.settled))
        return HookDid.NOTHING

    config = replace(SIM, between_moves=between_moves, between_legs=print)
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, SimParams(), NoiseConfig.off(),
                     np.random.default_rng(1), FLOOR_MID)
    clock = SimClock()
    trip_map = SimpleNamespace(rng=np.random.default_rng(0), config=config, wait_frame=None)
    walker = TripWalker(SimpleNamespace(rg=ff2.rg), trip_map,  # pyright: ignore[reportArgumentType]
                        InputLayer(SimLink(world, clock, SimParams()), TimingModel(np.random.default_rng(3))),
                        SimPositionSource(world, clock, miss_p=0, rng=np.random.default_rng(2)), clock,
                        threading.Event(), log=print, ropes=RopeZones.EMPTY)

    record = walker.walk_leg(1, 2, None, ff2.nodes[FLOOR_RIGHT])

    assert record.outcome == LegOutcome.REACHED and record.moves
    # one question per move, and none settled before the trip's first one: it is a new walker
    assert asked == [(1, 2, i, i > 0) for i in range(len(record.moves))]
    assert walker._config == replace(config, between_legs=None) and walker._config.between_legs is None
