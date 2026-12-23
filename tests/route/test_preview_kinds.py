"""The route preview draws a side move of any kind by the planner's landing rule, not as a walk (DES-B10 2.7, unit c2).
The kinds that are not built have no planner move, so a stand-in kind is used."""

from pathlib import Path
from types import SimpleNamespace

from returns.pipeline import is_successful

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.input.protocol import Key
from src.route import route_preview
from src.route.params import MovementParams
from src.route.planner import Move, MoveKind
from src.route.route_graph import RouteGraph

CSV = Path(__file__).resolve().parents[1] / "fixtures" / "fossil_foundry_2.csv"


def _floor():
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    rg = RouteGraph.build(agent.pathGraph, MovementParams()).unwrap()
    return rg, rg.terrain.platforms[0]


def test_a_side_move_of_a_kind_it_does_not_know_lands_like_a_side_move():
    rg, floor = _floor()
    start = (60, floor[0].minimap_position[1])
    aim = route_preview._Across(100, floor[0])

    def landing(kind):
        return route_preview._landing_horizontal(rg, start, Move(kind, Key.RIGHT, None), aim, (floor[0],), 0)

    walked, side = landing(MoveKind.WALK), landing(MoveKind.TELEPORT)
    assert (walked[0], side[0]) == (100, 60 + rg.reach_h)  # the two differ, so the test can tell them apart
    assert landing(SimpleNamespace(value="air_jump")) == side
