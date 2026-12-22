"""The side rules (DES-B10 2.4): what a sideways move does is asked of the rule of its kind, and Kanna's teleport answers
as it did when the bodies were methods of `RouteGraph` (`tools/route_dump.py` compares the planner's answers too)."""
from pathlib import Path

import pytest
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass, Kanna
from src.classes.moves import SideKind
from src.controller.controller import MapleAgent
from src.route.params import MovementParams, validate, vertical_reach_px
from src.route.route_graph import RouteGraph
from src.route.side_rule import SIDE_RULES

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FF2, MARKED, LIMITS = "fossil_foundry_2.csv", "ff2_marked.csv", "limits.csv"

# Recorded at daa5ce4, before the move: every x from 3 px left to 3 px right of each platform where a teleport does not
# simply go 19 px on its own platform, as runs (platform, sign, px first, px last, landing x of the first, landing x per
# px, landing platform). `fossil_foundry_2.csv` has no marks, so none.
NOT_THE_FULL_REACH = {
    FF2: (),
    MARKED: (
        (1, 1, 60, 68, 78, 0, 1), (1, 1, 69, 81, 88, 1, 3), (1, -1, 29, 50, 32, 0, 1), (2, 1, 106, 127, 124, 0, 2),
        (2, -1, 36, 57, 39, 0, 2), (3, 1, 111, 132, 129, 0, 3), (3, -1, 85, 97, 66, 1, 1), (3, -1, 98, 106, 88, 0, 3),
    ),
}


def _route(map_csv: Path, params: MovementParams, character: CharacterClass | None = None):
    """(route graph, rotation), built as `session._load_route` builds them."""
    assert is_successful(validate(params)), validate(params)
    agent = MapleAgent(characterClass=character or Kanna(), vertical_reach_px=vertical_reach_px(params))
    assert is_successful(agent.loadMap(map_csv))
    return RouteGraph.build(agent.pathGraph, params).unwrap(), tuple(agent.map_rotation_order)


def _every_x(rg: RouteGraph, beyond: int = 3):
    for index, nodes in enumerate(rg.terrain.platforms):
        for px in range(nodes[0].minimap_position[0] - beyond, nodes[-1].minimap_position[0] + beyond + 1):
            yield index, px


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_teleport_rule_is_the_graph_s_answer(name):
    rg, _ = _route(FIXTURES / name, MovementParams())
    expected = {(p, px, sign): (px + 19 * sign, p) for p, px in _every_x(rg) for sign in (1, -1)}
    for p, sign, first, last, x, step, q in NOT_THE_FULL_REACH[name]:
        expected.update({(p, px, sign): (x + step * (px - first), q) for px in range(first, last + 1)})
    assert {(p, px, sign): rg.side_landing(p, px, sign) for p, px, sign in expected} == expected
    rule = SIDE_RULES[SideKind.TELEPORT]
    assert {(p, px, sign): rule.landing(rg, p, px, sign) for p, px, sign in expected} == expected


@pytest.mark.parametrize("name", [MARKED, LIMITS])
def test_other_split_ends_change_nothing_else(name):
    rg, _ = _route(FIXTURES / name, MovementParams())
    other = rg.with_split_ends(frozenset({(0, 1)}))
    assert rg.split_ends != frozenset({(0, 1)}) == other.split_ends
    rest = vars(rg).keys() - {"split_ends"}
    assert rest == vars(other).keys() - {"split_ends"} and all(getattr(other, k) is getattr(rg, k) for k in rest)
