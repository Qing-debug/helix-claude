"""Tests for the rune trip's approach (plan task C15): `ground_point` and `in_reach` (build unit U15, tests 1-2) and
`Approach.run` with `Approach.leave_rope` (build unit U16, tests 3-14; the rope hold on a bad minimap, H150, unit U16F)
in src/rune_solver/trip.py, on the Fossil Foundry 2 map. Task C18b's piece B2 (H157) put the approach on the trip's own
walker and trip graph: the target is the rune's node, made exactly at the rune's ground point (`trip_graph.py`), and
the route check of C18b rules 3b and 3c can end a run `NO_ROUTE` (tests A3, A4); tests A5 and A6 put C15 tests 12-14
on it and A7 a rune beside a rope (orch240-4). The numbers are the plans'
(2026-10-27-p1c-runes.md, Tasks C15 and C18b).

The rune positions are synthetic icon centres: no real rune position on FF2 is recorded. Each is a point of the sim
terrain's surface moved up by DOT_TO_FOOT_PX and the default rune_dy_px (1), so its ground point is the surface point.
The fake rig (`_fakes`) runs with a reach of 3 px (REACH_3): its reads stand 4 px and more from the rune, where the
default reach (7.5 px, test_trip_reach.py) needs no final walk.
Sim tests use the rig of tests/route/test_walker_leg.py (SimWorld, SimLink, SimPositionSource, a real InputLayer and
TripWalker on the rune's trip graph); fake tests use rune_fakes' FakeWalker (holding the rune's trip graph as its `tg`),
ScriptedPositions, SpyLayer and FakeClock. No test sends a key to the board.
"""

import functools
import math
import subprocess
import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from rune_fakes import FakeClock, FakeWalker, ScriptedPositions, SpyLayer, ff2_trip_map

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.controller.node import Node
from src.controller.rope_file import near_rope_end, read_ropes
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.bad_picture import BAD_PICTURE_STOP_S
from src.route.leg_log import LegOutcome
from src.route.locate import attach, attach_standing
from src.route.params import MovementParams
from src.route.ports import STALE
from src.route.position import DOT_TO_FOOT_PX
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain
from src.route.walker import WalkerConfig
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import Approach, ApproachResult, RopeExit, ground_point, in_reach
from src.rune_solver.trip_graph import TripGraph, TripWalker, back_node, build_trip_graph

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "tests" / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"
TERRAIN = FIXTURES / "ff2_terrain.json"
ROPES = FIXTURES / "fossil_foundry_2.ropes.json"

# Floor (surface y 60), mid-left (45), top (24), mid-right (42), then the two extra positions of the plan.
RUNE_POSITIONS = ((90, 56), (52, 41), (95, 20), (110, 38), (34, 56), (65, 56))
FLOOR_RUNE = (90, 56)  # ground (90, 60): the rune's node, on the floor between the map nodes (82, 60) and (99, 60)
S = 1_000_000_000
STANDING_NS = int(MovementParams().standing_s * S)
REACH_3 = RuneParams(reach_px=3)  # the fake rig's
UNREACHED = AttemptOutcome.UNREACHED


@dataclass
class FF2:
    rg: RouteGraph
    terrain: SimTerrain
    rotation: list
    agent: MapleAgent


@functools.cache
def _ff2() -> FF2:
    """FF2's graph, sim terrain and rotation and the agent they come from, built once (the trip graphs need the
    agent's node_map and buildPathGraphFor)."""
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


@functools.cache
def _trip_graph(point: tuple[int, int]) -> TripGraph:
    """The trip graph of a rune whose ground point is `point`, on the FF2 map (built once per point: a trip graph is
    never changed by a walk)."""
    built = build_trip_graph(ff2_trip_map(_ff2().agent, _ff2().rg), point)
    assert is_successful(built), built
    return built.unwrap()


def _rune_node(rune: tuple[int, int], params: RuneParams = RuneParams()) -> Node:
    """The rune's node: the trip graph's node at the rune's ground point (C18b rule 1)."""
    return _trip_graph(ground_point(rune, params)).node


@functools.cache
def _ledge_rune() -> tuple[int, int]:
    """The rune whose ground point is G7's ledge point, computed from the map as test_trip_graph.py's `ledge` does:
    straight above the first floor node (node_map order) by half the class's vertical reach, where the map's own graph
    places no read. The icon centre is DOT_TO_FOOT_PX + rune_dy_px above that point."""
    ff2 = _ff2()
    nodes = list(ff2.agent.node_map.values())
    floor_y = max(node.minimap_position[1] for node in nodes)
    for node in nodes:
        x, y = node.minimap_position
        point = (x, y - ff2.rg.reach_v // 2)
        if y == floor_y and not is_successful(attach(ff2.rg, point)):
            return (point[0], point[1] - DOT_TO_FOOT_PX - RuneParams().rune_dy_px)
    pytest.fail("no floor node has a point above it that the map cannot place")


LEDGE = "ledge"  # stands for _ledge_rune() in a parametrize list (the point is computed from the map, not typed in)


def _fixture_rune(rune: tuple[int, int] | str) -> tuple[int, int]:
    assert isinstance(rune, tuple) or rune == LEDGE, rune
    return rune if isinstance(rune, tuple) else _ledge_rune()


@pytest.fixture(scope="module")
def rg(ff2: FF2) -> RouteGraph:
    return ff2.rg


@pytest.fixture(scope="module")
def zones(rg: RouteGraph) -> RopeZones:
    # As session.py builds them: the rope at x 107 reads at x 106, zone x 104-108, y 44-61.
    return RopeZones.build(read_ropes(ROPES).unwrap().ropes, rg.params)


# ---- Test 1: the ground point ----


def test_burst_s_default_is_the_h133_ruling():
    # H133 ruled 1.2 s; the other defaults are unverified guesses that C22 measures, so only this one is pinned.
    assert RuneParams().burst_s == 1.2


def test_ground_point_is_four_px_below_the_icon_centre():
    # The dot 1 px below the icon (H166), the read 3 px below the dot (H85).
    assert ground_point((90, 56), RuneParams()) == (90, 60)


def test_rune_dy_px_moves_the_ground_point_by_its_value():
    # The rune_dy_px term alone (C18b B2's rework of the strict-attach test; G1 pins that the rune's node sits at the
    # ground point): the ground point is rune_dy_px + DOT_TO_FOOT_PX below the icon's centre, for either sign.
    assert ground_point((90, 50), RuneParams(rune_dy_px=4)) == (90, 57)
    assert ground_point((90, 50), RuneParams(rune_dy_px=0)) == (90, 53)
    assert ground_point((90, 50), RuneParams(rune_dy_px=-3)) == (90, 50)


# ---- Test 2: in_reach ----


def test_in_reach_on_x_is_reach_px_inclusive_and_measured_from_the_ground_point():
    params = REACH_3
    rune = (90, 56)
    gx, gy = ground_point(rune, params)
    assert in_reach((gx + params.reach_px, gy), rune, params)
    assert in_reach((gx - params.reach_px, gy), rune, params)
    assert not in_reach((gx + params.reach_px + 1, gy), rune, params)
    assert not in_reach((gx - params.reach_px - 1, gy), rune, params)


def test_in_reach_on_y_is_same_platform_px_inclusive_and_measured_from_the_ground_point():
    params = RuneParams()
    rune = (90, 56)
    gx, gy = ground_point(rune, params)
    assert in_reach((gx, gy + params.same_platform_px), rune, params)
    assert in_reach((gx, gy - params.same_platform_px), rune, params)
    assert not in_reach((gx, gy + params.same_platform_px + 1), rune, params)
    assert not in_reach((gx, gy - params.same_platform_px - 1), rune, params)


def test_in_reach_uses_reach_px_on_x_and_same_platform_px_on_y():
    # The two defaults are both 3, so they cannot tell the axes apart; these two differ (x limit 2, y limit 4).
    params = RuneParams(reach_px=2, same_platform_px=4)
    rune = (90, 56)
    gx, gy = ground_point(rune, params)
    assert in_reach((gx + 2, gy), rune, params)
    assert in_reach((gx - 2, gy), rune, params)
    assert not in_reach((gx + 3, gy), rune, params)
    assert not in_reach((gx - 3, gy), rune, params)
    assert in_reach((gx, gy + 4), rune, params)
    assert in_reach((gx, gy - 4), rune, params)
    assert not in_reach((gx, gy + 5), rune, params)
    assert not in_reach((gx, gy - 5), rune, params)


def test_in_reach_uses_the_ground_point_not_the_icon_centre():
    # The icon centre is 4 px above the ground point (90, 60). A read at (90, 53) is 3 px from the icon centre (in on
    # y against the icon) but 6 px from the ground point (out), so the check is measured from the ground point.
    assert in_reach((90, 60), (90, 56), RuneParams()) is True
    assert in_reach((90, 53), (90, 56), RuneParams()) is False


# ---- The rigs of tests 3-14 ----


@dataclass
class Sim:
    approach: Approach
    world: SimWorld
    link: SimLink


REACH_1 = RuneParams(reach_px=1)  # tests 8 and 10: a reach smaller than the walker's arrive_px (2)
SIM_CAP_NS = 300 * S  # a sim run's simulated-time cap (two 60 s legs and their settles take far less)


class _CappedSimClock(SimClock):
    """A `SimClock` that sets the run's `stop` once SIM_CAP_NS of simulated time has passed, so a sim run that never
    ends fails as STOPPED instead of hanging."""

    def __init__(self, stop: threading.Event) -> None:
        super().__init__()
        self._start_ns = self.now_ns()
        self._stop = stop

    def advance(self, ns: int) -> None:
        super().advance(ns)
        if self.now_ns() - self._start_ns >= SIM_CAP_NS:
            self._stop.set()


def _sim(ff2: FF2, start: tuple[int, int], noise: NoiseConfig | None = None, seed: int = 1, *,
         rune: tuple[int, int] = FLOOR_RUNE, rune_params: RuneParams = RuneParams(),
         ropes: RopeZones = RopeZones.EMPTY) -> Sim:
    """tests/route/test_walker_leg.py's rig (SimWorld, SimLink, SimPositionSource under one SimClock, a real
    InputLayer), with the trip's own walker: a `TripWalker` on `rune`'s trip graph with a 60 s leg timeout (C18b), and
    one seed for every random draw. The clock caps the run (`_CappedSimClock`)."""
    noise = NoiseConfig.off() if noise is None else noise
    params = SimParams()
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, noise, np.random.default_rng(seed), start)
    stop = threading.Event()
    clock = _CappedSimClock(stop)
    link = SimLink(world, clock, params)
    positions = SimPositionSource(world, clock, noise.miss_p, np.random.default_rng(seed + 1000))
    layer = InputLayer(link, TimingModel(np.random.default_rng(seed + 2000)))
    tm = ff2_trip_map(ff2.agent, ff2.rg, rng=np.random.default_rng(seed + 3000),
                      config=WalkerConfig(use_stimulus=False, leg_timeout_s=60.0))
    walker = TripWalker(_trip_graph(ground_point(rune, rune_params)), tm, layer, positions, clock, stop,
                        log=print, ropes=ropes)
    approach = Approach(walker, layer, positions, clock, stop, rune_params, use_stimulus=False, ropes=ropes)
    return Sim(approach, world, link)


@dataclass
class Fakes:
    clock: FakeClock
    positions: ScriptedPositions
    walker: FakeWalker
    layer: SpyLayer
    stop: threading.Event
    approach: Approach
    exits: list[RopeExit]  # every leave_rope return, from run or called directly
    lines: list[str]  # every line the approach logged (its `log`)


def _fakes(rg: RouteGraph, reads, *, outcomes=(LegOutcome.REACHED,), moves: int = 0, off_graph: int = 0,
           ropes: RopeZones = RopeZones.EMPTY, use_stimulus: bool = False, rune: tuple[int, int] = FLOOR_RUNE,
           no_route=()) -> Fakes:
    """The fake rig on FF2's map (`rg`): the FakeWalker holds `rune`'s trip graph (`_run` gives it the trip graph of
    the rune it runs for, as `RuneTrip` builds one per rune) and answers the route check with `no_route`."""
    assert rg is _ff2().rg
    clock = FakeClock()
    positions = ScriptedPositions(reads, clock=clock)
    walker = FakeWalker(outcomes, moves=moves, off_graph=off_graph, clock=clock,
                        tg=_trip_graph(ground_point(rune, RuneParams())), no_route=no_route)
    layer = SpyLayer(clock=clock)
    stop = threading.Event()
    lines: list[str] = []
    approach = Approach(walker, layer, positions, clock, stop, REACH_3,  # pyright: ignore[reportArgumentType]
                        use_stimulus=use_stimulus, ropes=ropes, log=lines.append)
    exits: list[RopeExit] = []
    leave_rope = approach.leave_rope

    def checked(sent_from: tuple[int, int], target: Node) -> RopeExit:
        """Test 11: every leave_rope path returns a RopeExit (run's calls included: the instance attribute wins)."""
        left = leave_rope(sent_from, target)
        assert isinstance(left, RopeExit)
        exits.append(left)
        return left

    approach.leave_rope = checked
    return Fakes(clock, positions, walker, layer, stop, approach, exits, lines)


def _run(approach: Approach, rune: tuple[int, int]) -> ApproachResult:
    """Test 11: every path returns an ApproachResult (run never raises). The walker holds `rune`'s trip graph: a fake
    one is given it here, a real `TripWalker` must have been built on it."""
    walker = approach._walker
    point = ground_point(rune, approach._params)
    if isinstance(walker, FakeWalker):
        walker.tg = _trip_graph(point)
    assert walker.tg.point == point, (walker.tg.point, point)
    result = approach.run(rune, 3, 4)
    assert isinstance(result, ApproachResult)
    return result


def _keys(f: Fakes) -> list[tuple]:
    """The layer calls as (name, args), without the stimulus."""
    return [(name, args) for name, args, _ in f.layer.calls]


# ---- Test A1 (C18b; C15 tests 3 and 4 on the trip graph): in reach on every fixture rune ----


@pytest.mark.parametrize("rune", RUNE_POSITIONS)
def test_in_reach_on_every_fixture_rune(ff2: FF2, rune):
    # Noise off, from the first rotation node: every RUNE_POSITIONS entry ends in reach. G7's ledge point is not run
    # here: the sim terrain has no ground at it (RUNE247-C18bB2p2a-D1).
    sim = _sim(ff2, ff2.rotation[0].minimap_position, rune=rune)
    result = _run(sim.approach, rune)
    assert result.outcome is None, result
    assert result.legs == 1
    assert result.walks <= 2
    assert result.char_pos is not None and in_reach(result.char_pos, rune, RuneParams())
    x, y = sim.world.pos
    assert in_reach((round(x), round(y)), rune, RuneParams()), sim.world.pos


def test_in_reach_on_every_fixture_rune_in_95_of_100_runs_with_b_noise(ff2: FF2):
    # B's default noise (no-ops, overshoots, landing offsets, misses), 100 seeded runs: seed k walks to the fixture
    # runes of the test above in turn. At least 95 end in reach, every other one UNREACHED (never STOPPED, which the
    # sim cap would give, LINK_DOWN or NO_ROUTE); a run is the same on its seed again.
    start = ff2.rotation[0].minimap_position
    runes = RUNE_POSITIONS

    def seeded(seed: int) -> ApproachResult:
        rune = runes[(seed - 1) % len(runes)]
        return _run(_sim(ff2, start, NoiseConfig(), seed, rune=rune).approach, rune)

    results = [seeded(seed) for seed in range(1, 101)]
    reached = sum(r.outcome is None for r in results)
    print(f"C18b A1: {reached}/100 approaches in reach with B's default noise (seeds 1-100, the fixture runes in turn)")
    for r in results:
        assert r.outcome in (None, UNREACHED), r
    assert reached >= 95
    assert [seeded(seed) for seed in range(1, len(runes) + 1)] == results[:len(runes)]  # deterministic per seed


# ---- Test A2 (C18b): the target is the rune's node ----


@pytest.mark.parametrize("rune", [*RUNE_POSITIONS, LEDGE])
def test_target_is_the_rune_node(rg: RouteGraph, rune):
    # ApproachResult.target is the rune's ground point, and the first walk_leg goes to the trip graph's node there
    # (C18b rule 1; (65, 57)'s ground point (65, 60) is a map node's own, which is then the rune's node).
    rune = _fixture_rune(rune)
    point = ground_point(rune, RuneParams())
    f = _fakes(rg, [point], rune=rune)  # in reach at the ground point after the walk_leg
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, rune)
    assert result.outcome is None, result
    assert result.target == point
    tg = f.walker.tg
    assert tg.point == point and tg.node.minimap_position == point
    assert len(f.walker.calls) == 1
    _, _, src, dst = f.walker.calls[0]
    assert src is None and dst is tg.node


# ---- Test 5: knock-off ----


def test_sim_from_the_top_platform_to_a_floor_rune_is_one_walk_leg(ff2: FF2):
    sim = _sim(ff2, (101, 24))
    result = _run(sim.approach, FLOOR_RUNE)
    assert result.outcome is None, result
    assert result.legs == 1


def test_a_character_left_off_the_rune_platform_after_every_walk_leg_is_unreached(rg: RouteGraph):
    f = _fakes(rg, [(100, 24)])  # on the top platform after every walk_leg
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert len(f.walker.calls) == RuneParams().approach_legs == result.legs
    assert result.walks == 0 and f.layer.calls == []
    assert result.detail == "off the rune's platform after 2 walks to (90, 60)"
    assert result.target == (90, 60) and result.char_pos == (100, 24)
    assert f.walker.route_checks == [(100, 24)]  # rule 3b before the second walk_leg; the fake's check finds a route


# ---- Test A3 (C18b rule 3b): no route from a placed read before a second walk_leg ----


def test_no_route_from_a_placed_read_before_a_second_walk(rg: RouteGraph):
    text = "no path from (100, 24) to (90, 60)"
    f = _fakes(rg, [(100, 24)], no_route=[text])  # on the top platform after the walk_leg: step 5 sends the loop back
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None  # read cap: a looping run ends STOPPED
    result = _run(f.approach, FLOOR_RUNE)
    assert (result.outcome, result.detail) == (AttemptOutcome.NO_ROUTE, text)
    assert len(f.walker.calls) == result.legs == 1 and f.walker.route_checks == [(100, 24)]
    assert f.layer.calls == [] and result.walks == 0  # no key after the read
    assert result.char_pos == (100, 24) and result.target == (90, 60) and f.positions.reads == 1
    assert result.lost is False and result.lost_source is None


# ---- Test 7: stops and walk_leg outcomes ----


def test_stop_set_before_run_is_stopped_with_no_walk_leg(rg: RouteGraph):
    f = _fakes(rg, [(86, 60)])
    f.stop.set()
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.STOPPED
    assert f.walker.calls == [] and f.layer.calls == []


def test_stop_set_inside_walk_leg_is_stopped_with_no_final_walk(rg: RouteGraph):
    f = _fakes(rg, [(86, 60)])  # placed on the floor, 4 px short: a walk would follow
    f.walker.on_call = lambda k: f.stop.set()
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.STOPPED
    assert len(f.walker.calls) == 1 and f.layer.calls == []


@pytest.mark.parametrize(("leg", "expected"), [(LegOutcome.STOPPED, AttemptOutcome.STOPPED),
                                               (LegOutcome.LINK_DOWN, AttemptOutcome.LINK_DOWN)])
def test_walk_leg_stopped_or_link_down_is_the_same_outcome(rg: RouteGraph, leg, expected):
    f = _fakes(rg, [(86, 60)], outcomes=(leg,))
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is expected
    assert result.legs == 1 and f.layer.calls == []
    assert result.lost is False and result.lost_source is None


# ---- Test A4 (C18b rule 3c, reworking C15 test 7's TIMED_OUT rows): the read after a timed-out walk_leg ----

TIMED_OUT_ROWS = pytest.mark.parametrize(("moves", "off_graph", "lost", "source"), [(0, 0, True, "no_position"),
                                                                                   (0, 1, True, "off_graph"),
                                                                                   (2, 0, False, None)])


@TIMED_OUT_ROWS
def test_no_route_after_a_timed_out_walk(rg: RouteGraph, moves, off_graph, lost, source):
    # A placed read with no path: NO_ROUTE with the planner's text, never UNREACHED and never lost; no key.
    text = "no path from (100, 24) to (90, 60)"
    f = _fakes(rg, [(100, 24)], outcomes=(LegOutcome.TIMED_OUT,), moves=moves, off_graph=off_graph, no_route=[text])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None  # read cap: a looping run ends STOPPED
    result = _run(f.approach, FLOOR_RUNE)
    assert (result.outcome, result.detail) == (AttemptOutcome.NO_ROUTE, text)
    assert result.lost is False and result.lost_source is None
    assert f.walker.route_checks == [(100, 24)] and result.char_pos == (100, 24) and f.positions.reads == 1
    assert result.legs == 1 and f.layer.calls == [] and result.target == (90, 60)


@TIMED_OUT_ROWS
@pytest.mark.parametrize("read", [(86, 60), (5, 5)], ids=["a route", "unplaced"])
def test_a_timed_out_walk_whose_next_read_passes_the_route_check_is_unreached(rg, moves, off_graph, lost, source,
                                                                            read):
    # The read the check passes (a route, or a read the trip graph cannot place: the fake answers None for both, as
    # TripWalker.no_route does, G5): UNREACHED, lost only with no move, by the rule of `_leg_end` (H153, N4 B6).
    f = _fakes(rg, [read], outcomes=(LegOutcome.TIMED_OUT,), moves=moves, off_graph=off_graph)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None  # read cap: a looping run ends STOPPED
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.detail == "walk to (90, 60) timed out"
    assert result.target == (90, 60) and result.char_pos == read and f.walker.route_checks == [read]
    assert (result.lost, result.lost_source) == (lost, source)
    assert result.legs == 1 and f.layer.calls == [] and f.positions.reads == 1


def test_a_stop_in_the_read_after_a_timed_out_walk_is_stopped(rg: RouteGraph):
    f = _fakes(rg, [STALE], outcomes=(LegOutcome.TIMED_OUT,))
    f.positions.on_read = lambda k: f.stop.set() if k == 3 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert (result.outcome, result.detail) == (AttemptOutcome.STOPPED, "stopped")
    assert result.lost is False and f.walker.route_checks == [] and f.layer.calls == [] and f.positions.reads == 3


@pytest.mark.parametrize(("bad", "kinds"), [(STALE, "it stopped updating for 10.0 s"),
                                            ("miss", "the character's dot could not be found on it for 10.0 s")])
def test_bad_pictures_for_10_s_in_the_read_after_a_timed_out_walk_end_the_run_bad_minimap(rg, bad, kinds):
    # H152: never NO_ROUTE and never UNREACHED; the end line logged once, counted from walk_leg's return.
    f = _fakes(rg, [bad], outcomes=(LegOutcome.TIMED_OUT,))
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP
    assert result.detail == _walk_end(kinds) and f.lines == [result.detail]
    assert result.lost is False and result.lost_source is None and f.walker.route_checks == []
    assert f.layer.calls == [] and len(f.walker.calls) == 1
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.walker.times[0] < BAD_LIMIT_NS + POLL_NS


@pytest.mark.parametrize(("bad", "kinds"), [(STALE, "it stopped updating for 10.0 s"),
                                            ("miss", "the character's dot could not be found on it for 10.0 s")])
def test_bad_pictures_for_10_s_in_a_row_at_step_3_end_the_run_bad_minimap(rg: RouteGraph, bad, kinds):
    # H152 replaced H44's 2 s give-up: step 3 reads until a good read, or until the picture has been bad for 10 s in a
    # row, counted from walk_leg's return; the end line is logged once and is the detail. Not lost, no key.
    f = _fakes(rg, [bad])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP
    assert result.detail == _walk_end(kinds) and f.lines == [result.detail]
    assert result.target == (90, 60) and result.lost is False and result.lost_source is None
    assert f.layer.calls == [] and len(f.walker.calls) == 1
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.walker.times[0] < BAD_LIMIT_NS + POLL_NS


def test_walk_leg_off_map_is_unreached_lost_off_map_with_no_final_walk(rg: RouteGraph):
    f = _fakes(rg, [(86, 60)], outcomes=(LegOutcome.OFF_MAP,))
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert (result.lost, result.lost_source) == (True, "off_map")
    assert result.detail == "walk to (90, 60) ended off the map"
    assert result.target == (90, 60)
    assert f.layer.calls == [] and f.positions.reads == 0


# ---- Test 8: final-walk failures (sim) ----


@pytest.mark.parametrize(("error", "expected"), [(InputError.ABORTED, AttemptOutcome.STOPPED),
                                                 (InputError.LINK_LOST, AttemptOutcome.LINK_DOWN),
                                                 (InputError.NOT_CONNECTED, AttemptOutcome.LINK_DOWN),
                                                 (InputError.TOO_LONG, UNREACHED)])
def test_sim_final_walk_failure_maps_to_an_outcome(ff2: FF2, error, expected):
    # 2 px left of the rune's node (90, 60): walk_leg arrives (arrive_px 2) and sends nothing, and with reach_px 1 the
    # character is out of reach, so the first play is the final walk (C18b: a walk_leg to the rune's node leaves only
    # a gap smaller than the default reach_px, rule 5)
    sim = _sim(ff2, (88, 60), rune_params=REACH_1)
    sim.link.fail_next.append(error)
    result = _run(sim.approach, FLOOR_RUNE)
    assert result.outcome is expected
    assert sim.link.plays == 1
    assert result.legs == 1
    if error is InputError.TOO_LONG:
        assert "TOO_LONG" in result.detail


# ---- Test 9: walk arguments ----


@pytest.mark.parametrize("use_stimulus", [False, True])
def test_final_walk_length_direction_and_stimulus(rg: RouteGraph, use_stimulus):
    f = _fakes(rg, [(86, 60)], use_stimulus=use_stimulus)  # 4 px left of the ground point (90, 60)
    f.layer.on_call = lambda name, args: f.positions.set([(90, 60)])
    result = _run(f.approach, FLOOR_RUNE)
    assert _keys(f) == [("walk", (Key.RIGHT, 320.0))]  # 4 px at 12.5 px/s
    stimulus = f.layer.calls[0][2]
    if use_stimulus:
        # the clock time of the (86, 60) read: after that read, before the walk
        assert stimulus is not None and f.positions.times[0] < stimulus <= f.layer.times[0]
    else:
        assert stimulus is None
    assert result.outcome is None and result.walks == 1 and result.legs == 1
    assert result.char_pos == (90, 60)
    assert result.t_arrived_ns is not None and f.positions.times[-1] < result.t_arrived_ns <= f.clock.now


def test_a_long_final_walk_is_capped_at_max_walk_ms(rg: RouteGraph):
    f = _fakes(rg, [(39, 60)])  # 60 px left of the ground point (99, 60): the formula gives 4800 ms
    f.layer.on_call = lambda name, args: f.positions.set([(99, 60)])
    result = _run(f.approach, (99, 56))
    assert _keys(f) == [("walk", (Key.RIGHT, 4000.0))]
    assert result.outcome is None


def test_in_reach_on_x_but_not_on_y_is_unreached_with_no_walk(rg: RouteGraph):
    # (90, 65): 5 px below the floor line, |dy| = same_platform_px + 2; placed only by the loose attach after standing_s.
    f = _fakes(rg, [(90, 65)])
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.detail == "in reach on x, |dy| = 5 > same_platform_px"
    assert f.layer.calls == []
    assert f.clock.now - f.positions.times[0] >= STANDING_NS


# ---- Test 10: the walk budget (sim) ----


def test_sim_every_walk_a_no_op_is_unreached_after_approach_walks(ff2: FF2):
    sim = _sim(ff2, (88, 60), replace(NoiseConfig.off(), no_op_p=1.0), rune_params=REACH_1)  # as test 8's start
    result = _run(sim.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.walks == RuneParams().approach_walks == sim.link.plays
    assert result.legs == 1
    assert result.detail == "not in reach after 5 walks: char (88, 60), rune (90, 56)"
    assert result.lost is False


# ---- Test 11: imports (the "never raises" half is `_run`, used by every test of `run`, and `_fakes`' check of every
# `leave_rope` return) ----


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_importing_trip_imports_no_model_capture_or_vision_module():
    code = ("import sys; import src.rune_solver.trip; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- Test A6 (C18b step 5; C15 test 12 on the trip graph): reach before platform, and the still check ----


def _held_platform(tg: TripGraph, read: tuple[int, int]) -> int | None:
    """The platform a read held still gets on the trip graph: H85's loose attach snaps it to the nearest line within
    standing_band_px and the strict attach places the snapped point; None with no line that close."""
    snapped = attach_standing(tg.rg, read)
    placed = attach(tg.rg, snapped.unwrap()) if is_successful(snapped) else snapped
    return placed.unwrap().platform if is_successful(placed) else None


def test_still_check_on_the_trip_graph_comes_after_the_reach_check(rg: RouteGraph):
    # Rune (90, 51): ground (90, 55), 5 px above the floor line. The read (91, 52), 3 px above that point, is in reach
    # and the trip graph cannot place it (it places the old read (90, 56), beside the rune's node): done at once, with
    # no hold and no platform check.
    read = (91, 52)
    f = _fakes(rg, [read])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, (90, 51))
    assert not is_successful(attach(f.walker.tg.rg, read)) and in_reach(read, (90, 51), REACH_3)
    assert result.outcome is None
    assert f.positions.reads == 1
    assert result.t_arrived_ns is not None and f.positions.times[0] < result.t_arrived_ns <= f.clock.now
    assert f.clock.now - f.positions.times[0] < STANDING_NS
    assert result.legs == 1 and result.walks == 0


@pytest.mark.parametrize(("reads", "held_on"),
                         [([(80, 65)], "rune"), ([(80, 65), STALE, STALE, STALE, (80, 65)], "rune"),
                          ([(80, 67)], None), ([(60, 51)], "other")],
                         ids=["the rune's platform", "the rune's platform, STALE in the hold", "7 px off every line",
                              "another platform"])
def test_still_check_on_the_trip_graph(rg: RouteGraph, reads, held_on):
    # Step 5: a read out of reach that the trip graph cannot place is held still for standing_s, and the platform its
    # loose attach gives is compared with tg.platform, the rune's platform. (80, 65), 5 px below the floor line, snaps
    # onto the floor, the rune's platform: one final walk from it (STALE reads in the hold neither restart nor end it).
    # (80, 67) is 7 px off every line, and (60, 51), about 5 px below the mid-left line (58, 46)-(74, 45) and 9 px above
    # the floor, snaps onto mid-left: both go back to walk_leg after standing_s, with the route check on that read
    # (rule 3b), and end UNREACHED after approach_legs walk_legs.
    f = _fakes(rg, reads)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    f.layer.on_call = lambda name, args: f.positions.set([(90, 60)])
    tg, read = f.walker.tg, reads[0]
    platform = _held_platform(tg, read)
    assert not is_successful(attach(tg.rg, read)) and not in_reach(read, FLOOR_RUNE, REACH_3)
    if held_on == "rune":
        assert platform == tg.platform
    elif held_on is None:
        assert platform is None
    else:
        assert platform is not None and platform != tg.platform
    result = _run(f.approach, FLOOR_RUNE)
    if held_on == "rune":
        assert _keys(f) == [("walk", (Key.RIGHT, 800.0))]
        assert f.layer.times[0] - f.positions.times[0] >= STANDING_NS
        assert result.outcome is None and result.legs == 1 and result.walks == 1
        assert f.walker.route_checks == []
    else:
        assert len(f.walker.calls) == RuneParams().approach_legs and f.layer.calls == []
        assert f.walker.times[1] - f.positions.times[0] >= STANDING_NS
        assert result.outcome is UNREACHED
        assert result.detail == "off the rune's platform after 2 walks to (90, 60)"
        assert f.walker.route_checks == [read]


@pytest.mark.parametrize("read", [(60, 51), (80, 67)], ids=["another platform", "7 px off every line"])
def test_a_no_route_after_the_still_check_names_the_read_it_checked(rg: RouteGraph, read):
    # B3Ra (C18b rule 3b): the step-3 read is out of reach and the trip graph cannot place it, so step 5 holds it still
    # for standing_s, then the loop goes back to walk_leg with the route check on that read; its verdict (scripted
    # here) ends the run NO_ROUTE, and `char_pos`, the position rule 4's line names, is that read: not None and not
    # a read the hold took over.
    text = "no path from the read to (90, 60)"
    f = _fakes(rg, [read], no_route=[text])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    assert not is_successful(attach(f.walker.tg.rg, read)) and not in_reach(read, FLOOR_RUNE, REACH_3)
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.NO_ROUTE and result.detail == text
    assert result.char_pos == read and f.walker.route_checks == [read]
    assert len(f.walker.calls) == 1 and f.layer.calls == [] and result.legs == 1
    assert f.positions.times[-1] - f.positions.times[0] >= STANDING_NS  # the hold ran before the route check


@pytest.mark.parametrize("then", [[(81, 65)], ["miss", (80, 65)]], ids=["moved", "miss"])
def test_still_check_on_the_trip_graph_ends_on_a_moving_read_or_a_miss(rg: RouteGraph, then):
    # The hold ends at once on a read that moved or on a miss: back to walk_leg, with no final walk. After the miss a
    # good read comes before the walk_leg (orch236-1 = A: test_a_miss_that_ends_the_hold_waits_for_a_good_read_...).
    f = _fakes(rg, [(80, 65), *then])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] < STANDING_NS
    assert result.outcome is None and result.legs == 2


# A6's hold under bad pictures (H152) and stops: as R2a and R2b left them, on the trip graph through FakeWalker.tg.

def test_bad_pictures_for_10_s_in_the_hold_end_the_run_bad_minimap(rg: RouteGraph):
    # H152 replaced the hold's 2 s give-up: STALE reads count from the step-3 read, the hold's last good read.
    f = _fakes(rg, [(80, 65), STALE])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP and result.lost is False
    assert result.detail == _walk_end("it stopped updating for 10.0 s") and f.lines == [result.detail]
    assert result.target == (90, 60) and result.char_pos == (80, 65)
    assert f.layer.calls == [] and len(f.walker.calls) == 1
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[0] < BAD_LIMIT_NS + POLL_NS


def test_a_miss_that_ends_the_hold_waits_for_a_good_read_before_walking_again(rg: RouteGraph):
    # Hong, orch236-1 = A (QB432): after 9.9 s of STALE reads in the hold a miss ends it, and the approach reads on
    # (step 3's read, the same count) instead of going back to walk_leg, whose leg restarts its own count: the stop
    # comes 10 s after the last good read, not up to 20 s, with no second walk_leg; the end line names the miss too
    # (the hold hands it to the count, PLANR m6).
    stale_reads = round(9.9 / MovementParams().poll_s)
    f = _fakes(rg, [(80, 65)] + [STALE] * stale_reads + ["miss", STALE])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP
    assert len(f.walker.calls) == 1 and f.layer.calls == []
    assert "it stopped updating for " in result.detail
    assert "the character's dot could not be found on it for 0.1 s" in result.detail
    assert f.lines == [result.detail]
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[0] < BAD_LIMIT_NS + POLL_NS


@pytest.mark.parametrize("reads", [[STALE], [(80, 65), STALE]], ids=["step_3", "hold"])
def test_a_stop_while_the_picture_is_bad_is_stopped_with_detail_stopped(rg: RouteGraph, reads):
    f = _fakes(rg, reads)
    f.positions.on_read = lambda k: f.stop.set() if k == 5 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert (result.outcome, result.detail) == (AttemptOutcome.STOPPED, "stopped")
    assert f.lines == [] and f.layer.calls == [] and len(f.walker.calls) == 1


def test_a_stop_in_the_hold_is_stopped_with_no_walk(rg: RouteGraph):
    f = _fakes(rg, [(80, 65)])
    f.positions.on_read = lambda k: f.stop.set() if k == 3 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.STOPPED
    assert f.layer.calls == [] and len(f.walker.calls) == 1


# ---- Test A5 (C18b; C15 tests 13 and 14 on the trip graph): a rope read goes back to the trip walker ----

ROPE_READ = (106, 52)  # 8 px above the floor, about 10 px below the mid-right line, in the zone of the rope at x 107


@pytest.mark.parametrize("with_zones", [True, False], ids=["in a zone", "no zones"])
def test_rope_read_goes_back_to_the_trip_walker(rg: RouteGraph, zones: RopeZones, with_zones):
    # Step 4: a read the trip graph cannot place, inside a marked rope's zone, goes back to walk_leg at once (the trip
    # walker's rope rule gets the character off the rope) and is never checked for a route: an unplaced read gets no
    # verdict (rule 3b). With no zones the same read is step 5's: held still for standing_s first, then the route check
    # is asked about it before the second walk_leg.
    f = _fakes(rg, [ROPE_READ], ropes=zones if with_zones else RopeZones.EMPTY)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    tg = f.walker.tg
    assert not is_successful(attach(tg.rg, ROPE_READ)) and zones.at(ROPE_READ) is not None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is None and f.layer.calls == []
    assert len(f.walker.calls) == 2 and all(call[3] is tg.node for call in f.walker.calls)
    if with_zones:
        assert f.walker.route_checks == []
        assert f.walker.times[1] - f.positions.times[0] < STANDING_NS
    else:
        assert f.walker.route_checks == [ROPE_READ]
        assert f.walker.times[1] - f.positions.times[0] >= STANDING_NS


def test_rope_read_goes_back_to_the_trip_walker_only_when_unplaced(rg: RouteGraph, zones: RopeZones):
    # A read the trip graph places inside a zone is not a rope read: (106, 60), on the floor, is in reach of the rune
    # (106, 57) at once.
    f = _fakes(rg, [(106, 60)], ropes=zones)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, (106, 56))
    assert zones.at((106, 60)) is not None and is_successful(attach(f.walker.tg.rg, (106, 60)))
    assert result.outcome is None and result.legs == 1 and result.walks == 0


def test_rope_read_goes_back_to_the_trip_walker_before_the_reach_check(rg: RouteGraph, zones: RopeZones):
    # Rune (106, 52): ground (106, 55). The read (106, 52) is in reach (|dy| 3), in the zone and not placed: the rope
    # test comes first, so it goes back to walk_leg each time, with no route check, and the run ends UNREACHED; with
    # no zones it is in reach at once.
    rune = (106, 51)
    f = _fakes(rg, [ROPE_READ], ropes=zones)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, rune)
    assert not is_successful(attach(f.walker.tg.rg, ROPE_READ)) and in_reach(ROPE_READ, rune, REACH_3)
    assert result.outcome is UNREACHED and result.legs == 2 and f.layer.calls == []
    assert f.walker.route_checks == []
    f = _fakes(rg, [ROPE_READ])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, rune)
    assert result.outcome is None and result.legs == 1 and f.positions.reads == 1


# ---- Test 14: a key that did nothing on a rope (step 7, Approach.leave_rope) ----

MID_RIGHT_RUNE = (110, 38)  # ground (110, 42) on mid-right: the rune's node, right of the rope at x 107
ROPE_STILL_NS = int(MovementParams().rope_still_s * S)


def _move_reads(f: Fakes, *, at: str, then: tuple[int, int], last: tuple[int, int]) -> None:
    """The scripted reads become `then` at the first `at` layer call, and `last` at the next `walk` call."""
    moved = []

    def on_call(name: str, args: tuple) -> None:
        if not moved and name == at:
            moved.append(name)
            f.positions.set([then])
        elif moved and name == "walk":
            f.positions.set([last])

    f.layer.on_call = on_call


@pytest.mark.parametrize("hanging", [(106, 45), (106, 44)])
def test_a_final_walk_that_leaves_a_placed_rope_read_unchanged_gets_the_rope_order(rg, zones, hanging):
    # FF2's real case (RUNE224-U05 I1): hanging at the top rows of the rope at x 107, which the map places, so walk_leg
    # ends REACHED with no move. Up gap 2 (or 1) < down gap 16 (or 17), within reach_v 23: a teleport up.
    f = _fakes(rg, [hanging], ropes=zones)
    _move_reads(f, at="teleport", then=(106, 42), last=(110, 42))
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [("walk", (Key.RIGHT, 320.0)), ("teleport", (Key.UP,)), ("walk", (Key.RIGHT, 320.0))]
    # Reads 0-3: the step-3 read, the walk's two settle reads, then leave_rope's first read, which starts the hold.
    assert f.layer.times[0] < f.positions.times[1]
    assert f.layer.times[1] - f.positions.times[3] >= ROPE_STILL_NS
    assert result.outcome is None and result.legs == 1 and result.walks == 2
    assert result.detail == "in reach at (110, 42); rope keys: 1"
    assert result.t_arrived_ns is not None and f.positions.times[-1] < result.t_arrived_ns <= f.clock.now


def test_an_unplaced_hanging_read_walks_again_at_once_with_no_rope_key(rg: RouteGraph, zones: RopeZones):
    # (106, 46): 3.92 px off mid-right, not placed: step 4 (as test 13) and the walker's own rope rule, not leave_rope.
    f = _fakes(rg, [(106, 46)], ropes=zones)
    f.walker.on_call = lambda k: f.positions.set([(110, 42)]) if k == 2 else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] < ROPE_STILL_NS
    assert result.outcome is None and "rope keys" not in result.detail


WALK_320 = ("walk", (Key.RIGHT, 320.0))
# From (106, 45) toward the rune's node (110, 42): two blinks up, then the jump off right (C18b: before H157 it went
# left, toward the nearest map node (105, 42))
ORDER_UP_RIGHT = [("teleport", (Key.UP,)), ("teleport", (Key.UP,)), ("jump_off", (Key.RIGHT,))]
ORDER_UP_RIGHT_KEYS = ("teleport UP", "teleport UP", "jump_off RIGHT")


def test_a_character_no_key_moves_gets_one_rope_order_per_final_walk_then_is_unreached(rg, zones, capsys):
    # 14b: two blinks up, then the jump off toward the rune node's x (110 > 106), after each of the 5 final walks.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == ([WALK_320] + ORDER_UP_RIGHT) * 5
    assert result.outcome is UNREACHED
    assert result.detail == "not in reach after 5 walks: char (106, 45), rune (110, 38); rope keys: 15"
    assert result.walks == 5 and result.legs == 1 and result.lost is False
    assert f.exits == [RopeExit(None, ORDER_UP_RIGHT_KEYS)] * 5
    assert capsys.readouterr().out == ""  # the approach writes no console line


def test_rope_read_goes_back_to_the_trip_walker_and_leave_rope_aims_at_the_rune_node(rg: RouteGraph, zones: RopeZones):
    # Step 7 on the trip graph: each final walk that left the placed read (106, 45) on the rope unchanged calls
    # leave_rope with tg.node, and its jump off goes toward that node's x. The rune's node (110, 42) is right of the
    # rope's read x 106, while the map node nearest the ground point, (105, 42), where the order went before H157, is
    # left of it: the jump off goes right.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    targets: list[Node] = []
    checked = f.approach.leave_rope

    def spied(sent_from: tuple[int, int], target: Node) -> RopeExit:
        targets.append(target)
        return checked(sent_from, target)

    f.approach.leave_rope = spied
    result = _run(f.approach, MID_RIGHT_RUNE)
    tg = f.walker.tg
    nearest = min(_ff2().agent.node_map.values(), key=lambda node: math.dist(node.minimap_position, tg.point))
    assert tg.added and nearest.minimap_position[0] < 106 < tg.node.minimap_position[0]
    assert len(targets) == result.walks == 5 and all(target is tg.node for target in targets)
    assert [key for key in _keys(f) if key[0] == "jump_off"] == [("jump_off", (Key.RIGHT,))] * 5
    assert result.outcome is UNREACHED and result.detail.endswith("; rope keys: 15")


@pytest.mark.parametrize(("read", "rune", "with_zones"), [((106, 45), MID_RIGHT_RUNE, False),
                                                          ((86, 60), FLOOR_RUNE, True)])
def test_outside_every_zone_a_walk_that_did_nothing_gets_no_rope_key(rg, zones, read, rune, with_zones):
    # 14c: RopeZones.EMPTY, or a read outside every zone.
    f = _fakes(rg, [read], ropes=zones if with_zones else RopeZones.EMPTY)
    result = _run(f.approach, rune)
    assert _keys(f) == [WALK_320] * 5
    assert result.outcome is UNREACHED and "rope keys" not in result.detail


def test_at_the_ropes_foot_a_walk_that_did_nothing_gets_two_teleports_down_and_a_jump_off(rg, zones):
    # 14d, QB243's accepted false trigger: (106, 60) is on the floor (A1, node (105, 60)) and in the zone's foot rows.
    # Down gap 1 < up gap 17; the jump off goes right, toward the target node's x 113.
    f = _fakes(rg, [(106, 60)], ropes=zones)
    _move_reads(f, at="jump_off", then=(109, 60), last=(113, 60))
    result = _run(f.approach, (113, 56))  # ground (113, 60), target node (113, 60)
    assert _keys(f) == [("walk", (Key.RIGHT, 560.0)), ("teleport", (Key.DOWN,)), ("teleport", (Key.DOWN,)),
                        ("jump_off", (Key.RIGHT,)), WALK_320]
    assert result.outcome is None and result.walks == 2 and result.legs == 1
    assert result.detail == "in reach at (113, 60); rope keys: 3"


def test_a_stop_inside_the_rope_hold_is_stopped_with_no_rope_key(rg: RouteGraph, zones: RopeZones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    # Reads 1-5: the step-3 read, two settle reads, leave_rope's first read, then the hold's first re-read.
    f.positions.on_read = lambda k: f.stop.set() if k == 5 else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert result.outcome is AttemptOutcome.STOPPED
    assert _keys(f) == [WALK_320]


@pytest.mark.parametrize(("error", "expected", "detail"),
                         [(InputError.ABORTED, AttemptOutcome.STOPPED, "stopped"),
                          (InputError.LINK_LOST, AttemptOutcome.LINK_DOWN, "rope key: link down"),
                          (InputError.NOT_CONNECTED, AttemptOutcome.LINK_DOWN, "rope key: link down")])
def test_a_rope_key_aborted_or_with_the_link_down_ends_the_run(rg, zones, error, expected, detail):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.fail_next["teleport"] = [error]
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert result.outcome is expected and result.detail == detail  # the failed key pressed nothing: no count
    assert f.exits == [RopeExit(expected, ())]
    assert _keys(f) == [WALK_320, ("teleport", (Key.UP,))]


def test_a_link_down_on_a_later_rope_key_counts_the_keys_sent_before_it(rg: RouteGraph, zones: RopeZones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.fail_next["jump_off"] = [InputError.LINK_LOST]
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert result.outcome is AttemptOutcome.LINK_DOWN
    assert result.detail == "rope key: link down; rope keys: 2"
    assert _keys(f) == [WALK_320] + ORDER_UP_RIGHT


def test_a_rope_key_that_fails_otherwise_ends_its_order_and_the_next_key_is_a_final_walk(rg, zones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.fail_next["teleport"] = [InputError.TOO_LONG]
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [WALK_320, ("teleport", (Key.UP,))] + ([WALK_320] + ORDER_UP_RIGHT) * 4
    assert result.outcome is UNREACHED and result.detail.endswith("; rope keys: 12")


def test_a_failed_final_walk_never_reaches_leave_rope(rg: RouteGraph, zones: RopeZones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.fail_next["walk"] = [InputError.TOO_LONG]
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [WALK_320] and f.exits == []
    assert result.outcome is UNREACHED and result.detail == "final walk failed: TOO_LONG"


@pytest.mark.parametrize(("read", "rune", "order"),
                         [((106, 45), (114, 40), [("teleport", Key.UP), ("teleport", Key.UP), ("jump_off", Key.RIGHT)]),
                          ((106, 60), (113, 57),
                           [("teleport", Key.DOWN), ("teleport", Key.DOWN), ("jump_off", Key.RIGHT)])])
def test_the_rope_keys_after_a_walk_are_the_walkers_own(ff2: FF2, zones: RopeZones, read, rune, order):
    # 14f, the drift guard (RUNE224-U05-ADJ cost (i)): leave_rope's trigger, hold and counter are a copy of walk_leg's,
    # so the same reads through a real RouteWalker and through the approach give the same rope keys.
    rg = ff2.rg
    tg = _trip_graph(ground_point(rune, RuneParams()))  # the rune's node (114, 43) for (i), the map's (113, 60) for (ii)
    clock = FakeClock()
    positions = ScriptedPositions([read], clock=clock)
    layer = SpyLayer(clock=clock)
    tm = ff2_trip_map(ff2.agent, rg, config=WalkerConfig(use_stimulus=False, leg_timeout_s=3.0))
    walker = TripWalker(tg, tm, layer, positions, clock, threading.Event(),  # pyright: ignore[reportArgumentType]
                        log=print, ropes=zones)
    walker.walk_leg(0, 0, None, tg.node)
    f = _fakes(rg, [read], ropes=zones)
    _run(f.approach, rune)
    holds = []
    for spy, reads in ((layer, positions), (f.layer, f.positions)):
        names = [name for name, _, _ in spy.calls]
        assert names[0] == "walk" and spy.calls[0][1][0] is Key.RIGHT  # walk lengths are not compared
        assert [(name, args[0]) for name, args, _ in spy.calls[1:names.index("walk", 1)]] == order
        # Every read equals the one the walk was sent from: the first rope key comes rope_still_s after the read that
        # started the hold, and as many reads after the walk in both.
        walk_t, key_t = spy.times[0], spy.times[1]
        between = [t for t in reads.times if walk_t < t < key_t]
        assert key_t - between[-3] >= ROPE_STILL_NS
        holds.append((len(between), key_t - walk_t))
    print(f"C15 test 14f: reads and ns from the walk to the first rope key, walker then approach: {holds}")
    assert holds[0][0] == holds[1][0]
    assert abs(holds[0][1] - holds[1][1]) < 1_000_000  # 1 ms: only FakeClock's 1 us per clock read differs


def test_the_rope_key_count_is_per_run(rg: RouteGraph, zones: RopeZones):
    # 14g (RUNE225-F1R-m3): C18 step 4's leave_rope call between two runs adds nothing to the next run's count.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    assert _run(f.approach, MID_RIGHT_RUNE).detail.endswith("; rope keys: 15")
    node = _rune_node(MID_RIGHT_RUNE)  # (110, 42)
    left = f.approach.leave_rope((106, 45), node)
    assert left == RopeExit(None, ORDER_UP_RIGHT_KEYS)
    assert _run(f.approach, MID_RIGHT_RUNE).detail.endswith("; rope keys: 15")


# leave_rope called on its own (as C18 step 4 calls it): step 7's paths one by one.


def _leave(rg: RouteGraph, reads, *, ropes: RopeZones, sent_from=(106, 45), use_stimulus: bool = False):
    f = _fakes(rg, reads, ropes=ropes, use_stimulus=use_stimulus, rune=MID_RIGHT_RUNE)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None  # a broken limit fails, not hangs (BADPIC244)
    node = f.walker.tg.node  # the rune's node (110, 42): the jump off goes right
    return f, f.approach.leave_rope(sent_from, node)


@pytest.mark.parametrize(("sent_from", "with_zones"), [((86, 60), True), ((106, 52), True), ((106, 45), False)])
def test_leave_rope_with_no_trigger_returns_at_once_and_reads_nothing(rg, zones, sent_from, with_zones):
    # Outside every zone; in a zone but not placed (step 4's, and the walker's); no zones at all.
    f, left = _leave(rg, [sent_from], ropes=zones if with_zones else RopeZones.EMPTY, sent_from=sent_from)
    assert (left.outcome, left.keys) == (None, ())
    assert f.positions.reads == 0 and f.layer.calls == []


@pytest.mark.parametrize("reads", [[(106, 46)], [(106, 45), (106, 46)]])
def test_leave_rope_ends_with_no_key_on_a_read_that_moved(rg: RouteGraph, zones: RopeZones, reads):
    # A different first read (b, step 3's read), a different read in the hold. Bad pictures at b or in the hold are
    # H150's and H152's (the tests below).
    f, left = _leave(rg, reads, ropes=zones)
    assert (left.outcome, left.keys) == (None, ())
    assert f.layer.calls == []


def test_a_stale_read_in_the_rope_hold_neither_restarts_nor_ends_it(rg: RouteGraph, zones: RopeZones):
    f, left = _leave(rg, [(106, 45), STALE, (106, 45)], ropes=zones)
    assert left.keys == ORDER_UP_RIGHT_KEYS
    poll_ns = int(MovementParams().poll_s * S)
    assert ROPE_STILL_NS <= f.layer.times[0] - f.positions.times[0] < ROPE_STILL_NS + poll_ns


def test_a_miss_in_the_rope_hold_restarts_it_from_the_next_read_and_keeps_the_order(rg, zones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)

    def after_the_first_key(name: str, args: tuple) -> None:
        # Then: two settle reads, leave_rope's read, a miss, and the read that starts the hold again (read 8).
        if len(f.layer.calls) == 1:
            f.positions.set([(106, 45)] * 3 + ["miss", (106, 45)])

    f.layer.on_call = after_the_first_key
    node = _rune_node(MID_RIGHT_RUNE)
    left = f.approach.leave_rope((106, 45), node)
    assert left.keys == ORDER_UP_RIGHT_KEYS  # tries kept: not a third teleport
    assert f.positions.times[6] - f.positions.times[5] < ROPE_STILL_NS  # the miss came inside the hold
    assert f.layer.times[1] - f.positions.times[7] >= ROPE_STILL_NS


def test_a_stop_in_the_settle_after_a_rope_key_returns_stopped_with_the_keys_sent(rg, zones):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.positions.on_read = lambda k: f.stop.set() if k == 4 else None  # read 4: the settle's first after the teleport
    node = _rune_node(MID_RIGHT_RUNE)
    left = f.approach.leave_rope((106, 45), node)
    assert (left.outcome, left.keys) == (AttemptOutcome.STOPPED, ("teleport UP",))


@pytest.mark.parametrize("use_stimulus", [False, True])
def test_a_rope_keys_stimulus_is_the_held_reads_clock_time(rg: RouteGraph, zones: RopeZones, use_stimulus):
    f, _ = _leave(rg, [(106, 45)], ropes=zones, use_stimulus=use_stimulus)
    stimulus = f.layer.calls[0][2]
    if use_stimulus:  # read 3 ends the hold: its stamp is after it and before the teleport
        assert stimulus is not None and f.positions.times[2] < stimulus <= f.layer.times[0] < f.positions.times[3]
    else:
        assert stimulus is None


def test_leave_rope_after_a_final_walk_starts_from_the_read_the_walk_was_sent_from(rg: RouteGraph, zones: RopeZones):
    # RUNE229-U16R m1 (its mutant M10 gave leave_rope the settled read): the step-3 read (104, 60) and the read the
    # walk leaves, (107, 60), are both placed and in the zone. From (104, 60) the walk moved the character, so the next
    # key is a walk; from the settled read it would be a rope key.
    f = _fakes(rg, [(104, 60)], ropes=zones)
    _move_reads(f, at="walk", then=(107, 60), last=(113, 60))
    result = _run(f.approach, (113, 56))  # ground (113, 60), target node (113, 60)
    assert _keys(f) == [("walk", (Key.RIGHT, 720.0)), ("walk", (Key.RIGHT, 480.0))]
    assert result.outcome is None and "rope keys" not in result.detail


def test_a_stop_after_a_rope_key_that_moved_the_character_returns_the_moved_read_as_char_pos(rg, zones):
    # RUNE229-U16R m2: char_pos is the last position read, leave_rope's reads included.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.on_call = lambda name, args: f.positions.set([(106, 42)]) if name == "teleport" else None
    f.positions.on_read = lambda k: f.stop.set() if k == 7 else None  # read 7: the settle's first after the teleport
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [WALK_320, ("teleport", (Key.UP,))]
    assert result.outcome is AttemptOutcome.STOPPED and result.char_pos == (106, 42)


# H150: the rope hold on a bad minimap picture (a STALE read or a miss) sends no key and ends the run once the picture
# has been bad for bad_minimap_stop_s in a row (H152); H151: the notice at its start and the end line say what is wrong.

BAD_LIMIT_NS = int(RuneParams().bad_minimap_stop_s * S)
POLL_NS = int(MovementParams().poll_s * S)
CAP = 1000  # at this read a stop is set, so a hold that never ends fails as STOPPED instead of hanging (U16R m3)


def _notice(what: str) -> str:
    return (f"minimap problem: {what}, while the bot waited to get the character off the rope at (106, 45); it sends "
            "no key until the minimap shows the character again, and stops the run if the picture stays bad for 10 s "
            "in a row")


CHECK = ("Check that the game is shown on the captured monitor (the second monitor, not the main display) with its "
         "minimap open")


def _end_line(kinds: str) -> str:
    """The rope's end line: `BadStretch.end_text` with leave_rope's place (BADPIC235 R2a)."""
    return ("minimap problem: the minimap picture was bad for 10 s in a row while the bot waited to get the character off "
            f"the rope at (106, 45) ({kinds}); the run stops here, and no key was sent while the picture was bad. "
            + CHECK)


def _walk_end(kinds: str, rune: tuple[int, int] = FLOOR_RUNE) -> str:
    """The end line of the walk to a rune: step 3's read and the step-5 hold."""
    return ("minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to the rune at "
            f"({rune[0]}, {rune[1]}) on the minimap ({kinds}); the run stops here, and no key was sent while the "
            "picture was bad. " + CHECK)


def test_bad_minimap_stop_s_default_is_the_h150_ruling():
    # H150's 10 s, and the walker's constant (BADPIC235 PLANR m5: one place for it).
    assert RuneParams().bad_minimap_stop_s == 10.0 == BAD_PICTURE_STOP_S


@pytest.mark.parametrize(("bad", "what", "kinds"),
                         [(STALE, "the minimap picture stopped updating", "it stopped updating for 10.0 s"),
                          ("miss", "the character's dot could not be found on the minimap",
                           "the character's dot could not be found on it for 10.0 s")])
def test_a_bad_picture_for_10_s_in_the_rope_hold_ends_the_run_with_no_rope_key(rg, zones, bad, what, kinds):
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    # Reads 1-4: the step-3 read, the walk's two settle reads, leave_rope's read that starts the hold; then bad only.
    f.positions.on_read = lambda k: f.positions.set([bad]) if k == 5 else f.stop.set() if k == CAP else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [WALK_320]  # the final walk only: no rope key and no walk after it
    assert result.outcome is AttemptOutcome.BAD_MINIMAP and result.lost is False
    assert result.detail == _end_line(kinds) and result.char_pos == (106, 45)
    assert f.exits == [RopeExit(AttemptOutcome.BAD_MINIMAP, (), _end_line(kinds))]
    assert f.lines == [_notice(what), _end_line(kinds)]
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[3] < BAD_LIMIT_NS + POLL_NS


def test_good_reads_and_misses_that_alternate_in_the_rope_hold_never_end_the_run(rg, zones):
    # RUNE229-U16R I1's demo (each miss restarts the hold and each good read keeps it alive), now under H152: a good
    # read sets the bad time back to 0, so no stretch of bad pictures builds and only the stop (read CAP, 50 s) ends the
    # hold, with one notice for the whole hold (BADPIC236 PLANR I1: not one per miss).
    f = _fakes(rg, [(106, 45), "miss"] * CAP, ropes=zones)
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    node = _rune_node(MID_RIGHT_RUNE)
    left = f.approach.leave_rope((106, 45), node)
    assert left == RopeExit(AttemptOutcome.STOPPED, ())
    assert f.layer.calls == [] and f.positions.reads == CAP
    assert f.lines == [_notice("the character's dot could not be found on the minimap")]
    assert f.clock.now - f.positions.times[0] >= 3 * BAD_LIMIT_NS  # bad pictures well past 10 s in all, never in a row


def test_stale_and_good_reads_that_alternate_end_the_rope_hold_as_with_no_bad_picture(rg, zones):
    # A STALE read does not restart the hold (PLANR m1), so the hold ends at the first read of the held position at
    # least rope_still_s after its start and sends the order's first key; one notice. Then only good reads.
    f = _fakes(rg, [(106, 45)] + [STALE, (106, 45)] * CAP, ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.on_call = lambda name, args: f.positions.set([(106, 45)]) if len(f.layer.calls) == 1 else None
    node = _rune_node(MID_RIGHT_RUNE)
    left = f.approach.leave_rope((106, 45), node)
    assert (left.outcome, left.keys, left.detail) == (None, ORDER_UP_RIGHT_KEYS, "")
    assert f.lines == [_notice("the minimap picture stopped updating")]
    assert f.layer.times[0] - f.positions.times[2] < POLL_NS  # the key follows read 3, the hold's second poll
    assert ROPE_STILL_NS <= f.positions.times[2] - f.positions.times[0] < ROPE_STILL_NS + POLL_NS


def test_a_good_read_at_9_95_s_starts_the_count_again(rg, zones):
    # 9.9 s of bad pictures ending in a miss (a STALE run would let the good read end the hold), the held read at
    # 9.95 s, then only STALE reads: the stop comes 10 s after that good read, and the end line names only the bad
    # pictures after it (the misses before it are gone); one notice for the hold.
    bad_reads = round(9.9 / MovementParams().poll_s)
    f, left = _leave(rg, [(106, 45)] + [STALE] * (bad_reads - 1) + ["miss", (106, 45), STALE], ropes=zones)
    good = bad_reads + 1  # the index in positions.times of the good read at 9.95 s
    end = _end_line("it stopped updating for 10.0 s")
    assert left == RopeExit(AttemptOutcome.BAD_MINIMAP, (), end)
    assert f.lines == [_notice("the minimap picture stopped updating"), end]
    assert f.layer.calls == []
    assert 9.95 * S <= f.positions.times[good] - f.positions.times[0] < 9.95 * S + POLL_NS
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[good] < BAD_LIMIT_NS + POLL_NS


def test_stale_reads_then_misses_in_a_row_end_the_rope_hold_naming_both(rg, zones):
    # 6 s of STALE reads, then misses: 10 s in a row stops the run, and the end line names both kinds.
    stale_reads = round(6.0 / MovementParams().poll_s)
    f, left = _leave(rg, [(106, 45)] + [STALE] * stale_reads + ["miss"], ropes=zones)
    end = _end_line("it stopped updating for 6.0 s and the character's dot could not be found on it for 4.0 s")
    assert left == RopeExit(AttemptOutcome.BAD_MINIMAP, (), end)
    assert f.lines == [_notice("the minimap picture stopped updating"), end]
    assert f.layer.calls == []
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[0] < BAD_LIMIT_NS + POLL_NS


@pytest.mark.parametrize(("bad", "polls"), [(STALE, 1), ("miss", 3)])
def test_a_good_read_before_10_s_of_bad_pictures_ends_the_rope_hold_as_before(rg, zones, bad, polls):
    # 9.5 s of bad pictures, then the held read again: the order as with no bad picture, and only the start notice.
    # After STALE reads the first good read ends the hold (a STALE read never restarts it); after a miss the hold starts
    # again at the next read, so it ends rope_still_s later.
    bad_reads = round(9.5 / MovementParams().poll_s)
    f, left = _leave(rg, [(106, 45)] + [bad] * bad_reads + [(106, 45)], ropes=zones)
    assert (left.outcome, left.keys, left.detail) == (None, ORDER_UP_RIGHT_KEYS, "")
    assert len(f.lines) == 1 and f.lines[0].startswith("minimap problem: ")
    first_key = f.layer.times[0] - f.positions.times[0]
    assert bad_reads * POLL_NS <= first_key < (bad_reads + polls + 1) * POLL_NS


# ---- H152 on the whole approach (BADPIC235 row R2a): one bad-picture count, restarted where a new wait starts ----


def test_a_walk_leg_that_ends_bad_minimap_ends_the_run_bad_minimap_and_not_lost(rg: RouteGraph):
    # The walker logged its own end line (H152); the approach logs none and reads nothing after it.
    f = _fakes(rg, [(90, 60)], outcomes=(LegOutcome.BAD_MINIMAP,))
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP
    assert result.detail == "walk to (90, 60): the minimap picture was bad for 10 s in a row"
    assert result.lost is False and result.lost_source is None
    assert f.positions.reads == 0 and f.layer.calls == [] and f.lines == []


@pytest.mark.parametrize(("bad", "kinds"), [(STALE, "it stopped updating for 10.0 s"),
                                            ("miss", "the character's dot could not be found on it for 10.0 s")])
def test_bad_pictures_for_10_s_at_leave_ropes_first_read_end_the_run_bad_minimap(rg, zones, bad, kinds):
    # U16FR fyi: no good read at b used to end leave_rope with nothing after 2 s; now the run stops at 10 s in a row
    # (H152), counted on from the settle's last good read (read 3), with the rope's place in the end line; no hold ran,
    # so no start notice.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.positions.on_read = lambda k: f.positions.set([bad]) if k == 4 else f.stop.set() if k == CAP else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert _keys(f) == [WALK_320]
    assert f.exits == [RopeExit(AttemptOutcome.BAD_MINIMAP, (), _end_line(kinds))]
    assert result.outcome is AttemptOutcome.BAD_MINIMAP and result.detail == _end_line(kinds)
    assert f.lines == [_end_line(kinds)]
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[2] < BAD_LIMIT_NS + POLL_NS


def test_a_stop_at_leave_ropes_first_read_while_the_picture_is_bad_has_no_detail(rg, zones):
    f = _fakes(rg, [STALE], ropes=zones)
    f.positions.on_read = lambda k: f.stop.set() if k == 3 else None
    node = _rune_node(MID_RIGHT_RUNE)
    assert f.approach.leave_rope((106, 45), node) == RopeExit(AttemptOutcome.STOPPED, (), "")
    assert f.lines == [] and f.layer.calls == []


WALK_LEG_LONGEST_S = 11.48  # LEG238-RM1: the longest of 5880 sim trip walks, all reached; a slower real character
#   may reach the 20 s limit (H153)


def test_a_long_walk_leg_then_one_stale_read_does_not_stop_the_run(rg: RouteGraph):
    # PLANR C1: the walker's reads are its own, so the approach's wait starts again when walk_leg returns; a STALE read
    # right after an 11.48 s walk_leg adds microseconds, not the walk, and the good read after it goes on.
    f = _fakes(rg, [STALE, (90, 60)])
    f.walker.on_call = lambda k: f.clock.sleep(WALK_LEG_LONGEST_S)
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is None and result.detail == "in reach at (90, 60)"
    assert f.positions.reads == 2 and f.lines == []


def test_a_settle_of_misses_then_stale_reads_stop_10_s_after_the_settles_start(rg, zones):
    # The settle is a new wait: it restarts the count at its start (after the final walk, which takes 1 s here) and
    # hands on its bad reads, by kind, without ending on them; leave_rope's read b carries the count on and stops the run
    # 10 s after the settle's start, naming both kinds (the settle's misses, read b's STALE reads).
    settle_reads = 37  # min_settle_s 0.15 s, then a read every 0.05 s until settle_timeout_s 2 s
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.on_call = lambda name, args: (f.clock.sleep(1.0), f.positions.set(["miss"] * settle_reads + [STALE]))
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP and _keys(f) == [WALK_320]
    assert "it stopped updating for " in result.detail and "could not be found on it for " in result.detail
    assert "off the rope at (106, 45)" in result.detail and f.lines == [result.detail]
    settle_start = f.layer.times[0] + 1 * S
    assert BAD_LIMIT_NS <= f.positions.times[-1] - settle_start < BAD_LIMIT_NS + POLL_NS


def test_a_good_read_in_the_settle_starts_the_count_again(rg, zones):
    # One good read 1.5 s into the settle (no second one, so the settle runs its 2 s), then only STALE reads: the stop
    # comes 10 s after that read, not after the settle's start.
    f = _fakes(rg, [(106, 45)], ropes=zones, rune=MID_RIGHT_RUNE)
    f.layer.on_call = lambda name, args: f.positions.set([STALE] * 27 + [(106, 45), STALE])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, MID_RIGHT_RUNE)
    assert result.outcome is AttemptOutcome.BAD_MINIMAP
    good = 1 + 27  # the index in positions.times of the settle's good read
    assert 1.5 * S <= f.positions.times[good] - f.layer.times[0] < 1.5 * S + POLL_NS
    assert BAD_LIMIT_NS <= f.positions.times[-1] - f.positions.times[good] < BAD_LIMIT_NS + POLL_NS


@pytest.mark.parametrize("case", ["step_3", "hold"])
def test_good_reads_end_the_count_at_step_3_and_in_the_hold(rg: RouteGraph, case):
    # 12 s of STALE reads around one good read never stop the run: 6 s before the step-3 read and 6 s in the hold; or,
    # in the hold, 0.25 s, a good read of the held place before standing_s, then 9.8 s. Then the walk as with good
    # pictures.
    if case == "step_3":
        reads = [STALE] * 120 + [(80, 65)] + [STALE] * 120 + [(80, 65)]
    else:
        reads = [(80, 65)] + [STALE] * 5 + [(80, 65)] + [STALE] * 196 + [(80, 65)]
    f = _fakes(rg, reads)
    f.layer.on_call = lambda name, args: f.positions.set([(90, 60)])
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is None and f.lines == []
    assert _keys(f) == [("walk", (Key.RIGHT, 800.0))]


def test_bad_pictures_on_both_sides_of_a_walk_leg_return_never_stop_the_run(rg: RouteGraph):
    # 6 s of STALE reads, a good read on another platform (back to walk_leg), 6 s of STALE reads after it: 12 s, never
    # 10 s in a row.
    f = _fakes(rg, [STALE] * 120 + [(106, 45)])
    f.walker.on_call = lambda k: f.positions.set([STALE] * 120 + [(90, 60)]) if k == 2 else None
    f.positions.on_read = lambda k: f.stop.set() if k == CAP else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is None and len(f.walker.calls) == 2 and f.lines == []


# ---- Test A7 (C18b, orch240-4): a rune's node beside a rope gets no special rule ----


@pytest.mark.parametrize("rune", [(110, 38), (107, 56), (45, 24)],
                         ids=["mid-right, top of the rope at x 107", "floor, foot of the rope at x 107",
                              "top-left, top of the rope at x 46"])
def test_a_node_beside_a_rope_gets_no_special_rule(ff2: FF2, zones: RopeZones, rune):
    # Each ground point is inside a marked rope's keep-out, where the map editor refuses a node (H91: within 5 px
    # sideways of the rope's read x and 6 px of an end). The trip graph builds a node exactly there, every rotation
    # stop has a route to it and it has a way back to a map node, and the sim walks to it in one walk_leg with the map's
    # zones given to the trip walker and the approach, like any other rune (orch240-4 = B: "No special rule: rely on
    # the rope rule to get the character off if it grabs the rope").
    point = ground_point(rune, RuneParams())
    assert near_rope_end(point, read_ropes(ROPES).unwrap().ropes) is not None
    tg = _trip_graph(point)
    assert tg.added and tg.node.minimap_position == point
    assert back_node(tg, ff2_trip_map(ff2.agent, ff2.rg)) is not None
    sim = _sim(ff2, ff2.rotation[0].minimap_position, rune=rune, ropes=zones)
    walker = sim.approach._walker
    assert walker.tg is tg
    assert [walker.no_route(stop.minimap_position) for stop in ff2.rotation] == [None] * len(ff2.rotation)
    result = _run(sim.approach, rune)
    assert result.outcome is None, result
    assert result.legs == 1 and result.walks <= 2
    x, y = sim.world.pos
    assert in_reach((round(x), round(y)), rune, RuneParams()), sim.world.pos
