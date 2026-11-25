"""Tests for the rune trip's approach (plan task C15): `ground_point`, `target_node` and `in_reach` (build unit U15,
tests 1-2) and `Approach.run` (build unit U16, tests 3-13) in src/rune_solver/trip.py, on the Fossil Foundry 2 map. The
numbers are the plan's (2026-10-27-p1c-runes.md, Task C15); test 14 (`Approach.leave_rope`) comes with the next unit.

The rune positions are synthetic icon centres: no real rune position on FF2 is recorded. Each is a point of the sim
terrain's surface moved up by DOT_TO_FOOT_PX, so its ground point with the default rune_dy_px = 0 is the surface point.
Sim tests use the rig of tests/route/test_walker_leg.py (SimWorld, SimLink, SimPositionSource, a real InputLayer and
RouteWalker); fake tests use rune_fakes' FakeWalker, ScriptedPositions, SpyLayer and FakeClock. No test sends a key to
the board.
"""

import subprocess
import sys
import threading
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from rune_fakes import FakeClock, FakeWalker, ScriptedPositions, SpyLayer

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.controller.rope_file import read_ropes
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome, MemorySink
from src.route.locate import attach
from src.route.params import MovementParams
from src.route.ports import STALE
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain
from src.route.walker import RouteWalker, WalkerConfig
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import Approach, ApproachResult, ground_point, in_reach, target_node

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "tests" / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"
TERRAIN = FIXTURES / "ff2_terrain.json"
ROPES = FIXTURES / "fossil_foundry_2.ropes.json"

# Floor (surface y 60), mid-left (45), top (24), mid-right (42), then the two extra positions of the plan.
RUNE_POSITIONS = ((90, 57), (52, 42), (95, 21), (110, 39), (34, 57), (65, 57))
FLOOR_RUNE = (90, 57)  # ground (90, 60); target node (82, 60) on platform 0
S = 1_000_000_000
STANDING_NS = int(MovementParams().standing_s * S)
UNREACHED = AttemptOutcome.UNREACHED


@dataclass
class FF2:
    rg: RouteGraph
    terrain: SimTerrain
    rotation: list


@pytest.fixture(scope="module")
def ff2() -> FF2:
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    assert agent.pathGraph is not None
    result = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(result)
    terrain = load_terrain(TERRAIN)
    assert is_successful(terrain)
    return FF2(result.unwrap(), terrain.unwrap(), list(agent.map_rotation_order))


@pytest.fixture(scope="module")
def rg(ff2: FF2) -> RouteGraph:
    return ff2.rg


@pytest.fixture(scope="module")
def zones(rg: RouteGraph) -> RopeZones:
    # As session.py builds them: the rope at x 107 reads at x 106, zone x 104-108, y 44-61.
    return RopeZones.build(read_ropes(ROPES).unwrap().ropes, rg.params)


# ---- Test 1: ground point, target node and the loose attach ----


def test_burst_s_default_is_the_h133_ruling():
    # H133 ruled 1.2 s; the other defaults are unverified guesses that C22 measures, so only this one is pinned.
    assert RuneParams().burst_s == 1.2


def test_ground_point_is_three_px_below_the_icon_centre():
    assert ground_point((90, 57), RuneParams()) == (90, 60)


def test_each_rune_position_has_a_hand_checked_target_node_and_its_ground_point_attaches(rg: RouteGraph):
    # Expected nodes by hand: the nearest node by x on the platform the ground point attaches to (ties to platform order).
    expected = {
        (90, 57): ((82, 60), 0),  # floor: 8 px to (82, 60) against 9 px to (99, 60)
        (52, 42): ((48, 45), 1),  # mid-left: the ground point is 4 px from (48, 45) and 6 px from (58, 46)
        (95, 21): ((90, 24), 2),  # top: 5 px from (90, 24) and 6 px from (101, 24)
        (110, 39): ((105, 42), 3),  # mid-right: 5 px from (105, 42) and 8 px from (118, 43)
        (34, 57): ((37, 60), 0),  # beyond the floor's first node (A3): the only node on the floor near x 34
        (65, 57): ((65, 60), 0),  # over a node (A1)
    }
    assert set(expected) == set(RUNE_POSITIONS)
    for rune in RUNE_POSITIONS:
        assert is_successful(attach(rg, ground_point(rune, RuneParams()))), rune
        result = target_node(rg, rune, RuneParams())
        assert is_successful(result), (rune, result)
        node, platform = result.unwrap()
        assert (node.minimap_position, platform) == expected[rune], rune


def test_a_tie_between_two_nodes_goes_to_the_first_in_platform_order(rg: RouteGraph):
    # Ground (102, 60): 3 px from (99, 60) and 3 px from (105, 60) on the floor; platform order is by x, so the left one.
    result = target_node(rg, (102, 57), RuneParams())
    assert is_successful(result), result
    node, platform = result.unwrap()
    assert (node.minimap_position, platform) == ((99, 60), 0)


def test_target_node_off_graph_is_a_failure_naming_off_graph(rg: RouteGraph):
    result = target_node(rg, (150, 10), RuneParams())
    assert not is_successful(result)
    assert "off-graph" in str(result.failure())


@pytest.mark.parametrize(
    ("rune", "rune_dy_px", "expected"),
    [
        ((90, 52), 0, (82, 60)),  # ground (90, 55): 5 px above the floor, the loose attach snaps it to (90, 60)
        ((90, 51), 0, (82, 60)),  # ground (90, 54): 6 px above, still within standing_band_px
        ((90, 63), 0, (82, 60)),  # ground (90, 66): 6 px below
    ],
)
def test_loose_attach_places_a_ground_point_within_the_standing_band(rg, rune, rune_dy_px, expected):
    result = target_node(rg, rune, RuneParams(rune_dy_px=rune_dy_px))
    assert is_successful(result), result
    node, platform = result.unwrap()
    assert node.minimap_position == expected
    assert platform == 0


def test_loose_attach_fails_beyond_the_standing_band(rg: RouteGraph):
    # Ground (90, 53): 7 px above the floor, one more than standing_band_px (6).
    result = target_node(rg, (90, 50), RuneParams(rune_dy_px=0))
    assert not is_successful(result)
    assert "off-graph" in str(result.failure())


def test_rune_dy_px_moves_the_ground_point_onto_the_strict_attach(rg: RouteGraph):
    # rune_dy_px 4: ground (90, 57), on the floor's segment (strict A2), so no loose attach is needed.
    assert ground_point((90, 50), RuneParams(rune_dy_px=4)) == (90, 57)
    result = target_node(rg, (90, 50), RuneParams(rune_dy_px=4))
    assert is_successful(result), result
    node, platform = result.unwrap()
    assert (node.minimap_position, platform) == ((82, 60), 0)


# ---- Test 2: in_reach ----


def test_in_reach_on_x_is_reach_px_inclusive_and_measured_from_the_ground_point():
    params = RuneParams()
    rune = (90, 57)
    gx, gy = ground_point(rune, params)
    assert in_reach((gx + params.reach_px, gy), rune, params)
    assert in_reach((gx - params.reach_px, gy), rune, params)
    assert not in_reach((gx + params.reach_px + 1, gy), rune, params)
    assert not in_reach((gx - params.reach_px - 1, gy), rune, params)


def test_in_reach_on_y_is_same_platform_px_inclusive_and_measured_from_the_ground_point():
    params = RuneParams()
    rune = (90, 57)
    gx, gy = ground_point(rune, params)
    assert in_reach((gx, gy + params.same_platform_px), rune, params)
    assert in_reach((gx, gy - params.same_platform_px), rune, params)
    assert not in_reach((gx, gy + params.same_platform_px + 1), rune, params)
    assert not in_reach((gx, gy - params.same_platform_px - 1), rune, params)


def test_in_reach_uses_reach_px_on_x_and_same_platform_px_on_y():
    # The two defaults are both 3, so they cannot tell the axes apart; these two differ (x limit 2, y limit 4).
    params = RuneParams(reach_px=2, same_platform_px=4)
    rune = (90, 57)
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
    # The icon centre is 3 px above the ground point (90, 60). A read at (90, 54) is 3 px from the icon centre (in on
    # y against the icon) but 6 px from the ground point (out), so the check is measured from the ground point.
    assert in_reach((90, 60), (90, 57), RuneParams()) is True
    assert in_reach((90, 54), (90, 57), RuneParams()) is False


# ---- The rigs of tests 3-13 ----


@dataclass
class Sim:
    approach: Approach
    world: SimWorld
    link: SimLink


def _sim(ff2: FF2, start: tuple[int, int], noise: NoiseConfig | None = None, seed: int = 1) -> Sim:
    """tests/route/test_walker_leg.py's rig (SimWorld, SimLink, SimPositionSource under one SimClock, a real
    InputLayer, a RouteWalker with a 60 s leg timeout and a MemorySink), with one seed for every random draw."""
    noise = NoiseConfig.off() if noise is None else noise
    params = SimParams()
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, noise, np.random.default_rng(seed), start)
    clock = SimClock()
    link = SimLink(world, clock, params)
    positions = SimPositionSource(world, clock, noise.miss_p, np.random.default_rng(seed + 1000))
    layer = InputLayer(link, TimingModel(np.random.default_rng(seed + 2000)))
    walker = RouteWalker(ff2.rg, ff2.rotation, layer, positions, clock, MemorySink(),
                         np.random.default_rng(seed + 3000), WalkerConfig(use_stimulus=False, leg_timeout_s=60.0))
    approach = Approach(ff2.rg, walker, layer, positions, clock, threading.Event(), use_stimulus=False)
    return Sim(approach, world, link)


@dataclass
class Fakes:
    clock: FakeClock
    positions: ScriptedPositions
    walker: FakeWalker
    layer: SpyLayer
    stop: threading.Event
    approach: Approach


def _fakes(rg: RouteGraph, reads, *, outcomes=(LegOutcome.REACHED,), moves: int = 0, off_graph: int = 0,
           ropes: RopeZones = RopeZones.EMPTY, use_stimulus: bool = False) -> Fakes:
    clock = FakeClock()
    positions = ScriptedPositions(reads, clock=clock)
    walker = FakeWalker(outcomes, moves=moves, off_graph=off_graph, clock=clock)
    layer = SpyLayer(clock=clock)
    stop = threading.Event()
    approach = Approach(rg, walker, layer, positions, clock, stop, RuneParams(),  # pyright: ignore[reportArgumentType]
                        use_stimulus=use_stimulus, ropes=ropes)
    return Fakes(clock, positions, walker, layer, stop, approach)


def _run(approach: Approach, rune: tuple[int, int]) -> ApproachResult:
    """Test 11: every path returns an ApproachResult (run never raises)."""
    result = approach.run(rune, 3, 4)
    assert isinstance(result, ApproachResult)
    return result


def _keys(f: Fakes) -> list[tuple]:
    """The layer calls as (name, args), without the stimulus."""
    return [(name, args) for name, args, _ in f.layer.calls]


# ---- Test 3: in reach on every rune position, noise off ----


@pytest.mark.parametrize("rune", RUNE_POSITIONS)
def test_sim_noise_off_reaches_every_rune_position(ff2: FF2, rune):
    sim = _sim(ff2, ff2.rotation[0].minimap_position)
    result = _run(sim.approach, rune)
    assert result.outcome is None, result
    assert result.legs == 1
    assert result.walks <= 2
    assert result.char_pos is not None and in_reach(result.char_pos, rune, RuneParams())
    x, y = sim.world.pos
    assert in_reach((round(x), round(y)), rune, RuneParams()), sim.world.pos


# ---- Test 4: B's default noise ----


def test_sim_with_b_noise_ends_in_reach_at_least_95_percent_of_the_time(ff2: FF2):
    start = ff2.rotation[0].minimap_position

    def seed_results(seed: int) -> list[ApproachResult]:
        return [_run(_sim(ff2, start, NoiseConfig(), seed).approach, rune) for rune in RUNE_POSITIONS]

    by_seed = {seed: seed_results(seed) for seed in range(1, 21)}
    results = [r for rs in by_seed.values() for r in rs]
    reached = sum(r.outcome is None for r in results)
    print(f"C15 test 4: {reached}/{len(results)} approaches in reach with B's default noise (seeds 1-20)")
    for r in results:
        assert r.outcome in (None, UNREACHED), r
    assert reached >= 0.95 * len(results)
    assert seed_results(1) == by_seed[1]  # deterministic per seed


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
    assert result.detail == "off the rune's platform after 2 walks to (82, 60)"
    assert result.target == (82, 60) and result.char_pos == (100, 24)


# ---- Test 6: a rune that does not attach ----


def test_sim_off_graph_rune_is_unreached_with_no_walk_and_no_key(ff2: FF2):
    sim = _sim(ff2, ff2.rotation[0].minimap_position)
    result = _run(sim.approach, (150, 10))
    assert result.outcome is UNREACHED
    assert result.target is None
    assert result.legs == result.walks == 0
    assert sim.link.plays == 0
    assert "off-graph" in result.detail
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


@pytest.mark.parametrize(("moves", "off_graph", "lost", "source"), [(0, 0, True, "no_position"),
                                                                    (0, 1, True, "off_graph"),
                                                                    (2, 0, False, None)])
def test_walk_leg_timed_out_is_unreached_and_lost_only_with_no_move(rg: RouteGraph, moves, off_graph, lost, source):
    f = _fakes(rg, [(86, 60)], outcomes=(LegOutcome.TIMED_OUT,), moves=moves, off_graph=off_graph)
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.detail == "walk to (82, 60) timed out"
    assert result.target == (82, 60)
    assert (result.lost, result.lost_source) == (lost, source)
    assert result.legs == 1 and f.layer.calls == []


@pytest.mark.parametrize("failed", [STALE, "miss"])
def test_no_position_read_within_settle_timeout_is_unreached_and_not_lost(rg: RouteGraph, failed):
    f = _fakes(rg, [failed])
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.detail == "no position read"
    assert result.target == (82, 60)
    assert result.lost is False and result.lost_source is None
    assert f.layer.calls == []
    # polled for settle_timeout_s (2 s) at poll_s, not given up early
    assert f.positions.times[-1] - f.positions.times[0] >= (MovementParams().settle_timeout_s - 0.1) * S


def test_walk_leg_off_map_is_unreached_lost_off_map_with_no_final_walk(rg: RouteGraph):
    f = _fakes(rg, [(86, 60)], outcomes=(LegOutcome.OFF_MAP,))
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert (result.lost, result.lost_source) == (True, "off_map")
    assert result.detail == "walk to (82, 60) ended off the map"
    assert result.target == (82, 60)
    assert f.layer.calls == [] and f.positions.reads == 0


# ---- Test 8: final-walk failures (sim) ----


@pytest.mark.parametrize(("error", "expected"), [(InputError.ABORTED, AttemptOutcome.STOPPED),
                                                 (InputError.LINK_LOST, AttemptOutcome.LINK_DOWN),
                                                 (InputError.NOT_CONNECTED, AttemptOutcome.LINK_DOWN),
                                                 (InputError.TOO_LONG, UNREACHED)])
def test_sim_final_walk_failure_maps_to_an_outcome(ff2: FF2, error, expected):
    sim = _sim(ff2, (82, 60))  # at the target node: walk_leg sends nothing, so the first play is the final walk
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
    result = _run(f.approach, (99, 57))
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
    sim = _sim(ff2, (82, 60), replace(NoiseConfig.off(), no_op_p=1.0))
    result = _run(sim.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.walks == RuneParams().approach_walks == sim.link.plays
    assert result.legs == 1
    assert result.detail == "not in reach after 5 walks: char (82, 60), rune (90, 57)"
    assert result.lost is False


# ---- Test 11: imports (the "never raises" half is `_run`, used by every test of `run`) ----


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_importing_trip_imports_no_model_capture_or_vision_module():
    code = ("import sys; import src.rune_solver.trip; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- Test 12: reach before platform, and the still check ----


def test_a_read_in_reach_is_done_before_any_platform_check(rg: RouteGraph):
    # Rune (90, 52): ground (90, 55), loose; the read (90, 56) is 4 px off the floor line, so attach cannot place it.
    f = _fakes(rg, [(90, 56)])
    result = _run(f.approach, (90, 52))
    assert result.outcome is None
    assert f.positions.reads == 1
    assert result.t_arrived_ns is not None and f.positions.times[0] < result.t_arrived_ns <= f.clock.now
    assert f.clock.now - f.positions.times[0] < STANDING_NS
    assert result.legs == 1 and result.walks == 0


@pytest.mark.parametrize("reads", [[(80, 65)], [(80, 65), STALE, STALE, STALE, (80, 65)]])
def test_a_still_unplaced_read_is_walked_from_after_standing_s(rg: RouteGraph, reads):
    # (80, 65): 5 px below the floor line, out of reach; STALE reads inside the hold neither restart nor end it.
    f = _fakes(rg, reads)
    f.layer.on_call = lambda name, args: f.positions.set([(90, 60)])
    result = _run(f.approach, FLOOR_RUNE)
    assert _keys(f) == [("walk", (Key.RIGHT, 800.0))]
    assert f.layer.times[0] - f.positions.times[0] >= STANDING_NS
    assert result.outcome is None and result.legs == 1 and result.walks == 1


@pytest.mark.parametrize("second", [(81, 65), "miss"])
def test_the_hold_ends_on_a_moving_read_or_a_miss(rg: RouteGraph, second):
    f = _fakes(rg, [(80, 65), second])
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] < STANDING_NS
    assert result.outcome is None and result.legs == 2


def test_a_still_read_7_px_off_every_line_walks_again_then_is_unreached(rg: RouteGraph):
    f = _fakes(rg, [(80, 67)])
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == RuneParams().approach_legs and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] >= STANDING_NS
    assert result.outcome is UNREACHED
    assert result.detail == "off the rune's platform after 2 walks to (82, 60)"


def test_a_still_read_that_snaps_onto_another_platform_walks_again(rg: RouteGraph):
    # (60, 51): about 5 px below the mid-left line (58, 46)-(74, 45), 9 px above the floor.
    f = _fakes(rg, [(60, 51)])
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] >= STANDING_NS
    assert result.outcome is None


def test_no_successful_read_in_the_hold_is_unreached_and_not_lost(rg: RouteGraph):
    f = _fakes(rg, [(80, 65), STALE])
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is UNREACHED
    assert result.detail == "no position read"
    assert result.target == (82, 60) and result.lost is False
    assert f.layer.calls == []


def test_a_stop_in_the_hold_is_stopped_with_no_walk(rg: RouteGraph):
    f = _fakes(rg, [(80, 65)])
    f.positions.on_read = lambda k: f.stop.set() if k == 3 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert result.outcome is AttemptOutcome.STOPPED
    assert f.layer.calls == [] and len(f.walker.calls) == 1


# ---- Test 13: rope zones ----


def test_an_unplaced_read_in_a_rope_zone_walks_again_at_once(rg: RouteGraph, zones: RopeZones):
    # (106, 52): 8 px above the floor, about 10 px below the mid-right line, inside the zone of the rope at x 107.
    f = _fakes(rg, [(106, 52)], ropes=zones)
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] < STANDING_NS
    assert result.outcome is None


def test_with_no_zones_the_same_read_waits_standing_s_first(rg: RouteGraph):
    f = _fakes(rg, [(106, 52)])
    f.walker.on_call = lambda k: f.positions.set([(90, 60)]) if k == 2 else None
    result = _run(f.approach, FLOOR_RUNE)
    assert len(f.walker.calls) == 2 and f.layer.calls == []
    assert f.walker.times[1] - f.positions.times[0] >= STANDING_NS
    assert result.outcome is None


def test_a_placed_read_inside_a_zone_is_not_a_rope_read(rg: RouteGraph, zones: RopeZones):
    assert is_successful(attach(rg, (106, 60)))
    f = _fakes(rg, [(106, 60)], ropes=zones)
    result = _run(f.approach, (106, 57))
    assert result.outcome is None and result.legs == 1 and result.walks == 0


def test_the_rope_test_comes_before_the_reach_check(rg: RouteGraph, zones: RopeZones):
    # Rune (106, 52): ground (106, 55), loose. The read (106, 52) is in reach (|dy| 3), in the zone and not placed.
    f = _fakes(rg, [(106, 52)], ropes=zones)
    result = _run(f.approach, (106, 52))
    assert result.outcome is UNREACHED and result.legs == 2 and f.layer.calls == []
    f = _fakes(rg, [(106, 52)])
    result = _run(f.approach, (106, 52))
    assert result.outcome is None and result.legs == 1 and f.positions.reads == 1
