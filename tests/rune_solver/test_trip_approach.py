"""Tests for the pure part of the rune trip's approach (plan task C15, build unit U15): `ground_point`, `target_node`
and `in_reach` in src/rune_solver/trip.py, on the Fossil Foundry 2 map. Tests 1-2 are the plan's numbered tests 1 and 2
(2026-10-27-p1c-runes.md, Task C15); the simulator and fake-walker tests (3-15) come with `Approach` (U16).

The rune positions are synthetic icon centres: no real rune position on FF2 is recorded. Each is a point of the sim
terrain's surface moved up by DOT_TO_FOOT_PX, so its ground point with the default rune_dy_px = 0 is the surface point.
"""

from pathlib import Path

import pytest
from returns.pipeline import is_successful

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.route.locate import attach
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import ground_point, in_reach, target_node

CSV = Path(__file__).resolve().parent.parent / "fixtures" / "fossil_foundry_2.csv"

# Floor (surface y 60), mid-left (45), top (24), mid-right (42), then the two extra positions of the plan.
RUNE_POSITIONS = ((90, 57), (52, 42), (95, 21), (110, 39), (34, 57), (65, 57))


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    result = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(result)
    return result.unwrap()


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
