"""The side rules (DES-B10 2.4): what a sideways move does is asked of the rule of its kind, and Kanna's teleport answers
as it did when the bodies were methods of `RouteGraph` (`tools/route_dump.py` compares the planner's answers too)."""
import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
from made_classes import TELEPORT15_MOVES, WALKER, WALKER_MOVES, Walker, number
from returns.pipeline import is_successful
from test_platform_ends import Built

from src.classes.classes import CharacterClass, Kanna
from src.classes.moves import MoveNumber, SideKind, UpKind
from src.classes.table import CLASS_TABLE
from src.controller.controller import MapleAgent
from src.controller.rope_file import RopeMark
from src.input.protocol import Key
from src.route import params as params_module
from src.route import planner, route_preview
from src.route.locate import attach
from src.route.params import MovementParams, params_for, validate, vertical_reach_px
from src.route.planner import Move, MoveKind, next_move
from src.route.route_graph import EdgeKind, RouteGraph, horizontal_cost_s
from src.route.side_rule import SIDE_RULES
from src.route.sim.run import run_sim
from src.route.sim.world import NoiseConfig, SimWorld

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


# The kinds: a class without a side move, and one whose side move has a number without a source
WALKS = params_for(WALKER_MOVES).value_or(None)  # up none, down 0
CLIMBS = params_for(dataclasses.replace(WALKER_MOVES, up=dataclasses.replace(TELEPORT15_MOVES.up, reach_px=number(23)))).value_or(None)
CLOSED = params_for(dataclasses.replace(TELEPORT15_MOVES, side=dataclasses.replace(
    TELEPORT15_MOVES.side, usual_px=number(19), shortest_px=number(18), longest_px=number(19),
    land_dy_px=MoveNumber(4, None)))).value_or(None)
SIDEWAYS = (Key.LEFT, Key.RIGHT)


def _moves(rg: RouteGraph, stops) -> dict:
    """(px, y, stop) -> the planner's move, None for no plan; from every x of every platform to every stop."""
    moves = {}
    for index, px in _every_x(rg, beyond=0):
        for y in {round(y) for y in planner._surface_ys(rg.terrain.platforms[index], px)}:
            for stop in stops:
                plan = next_move(rg, (px, y), stop, np.random.default_rng(0))
                moves[px, y, stop.minimap_position] = plan.unwrap().move if is_successful(plan) else None
    return moves


def _edges(rg: RouteGraph) -> dict:
    return {(u.minimap_position, v.minimap_position): (e["kind"], e["cost_s"]) for u, v, e in rg.graph.edges(data=True)}


@pytest.mark.parametrize("params", ["WALKS", "CLIMBS"])
@pytest.mark.parametrize("name", [FF2, MARKED, LIMITS])
def test_no_side_move_walks_everywhere(name, params):
    p = globals()[params]
    rg, stops = _route(FIXTURES / name, p, Walker())
    found = {(m.kind, m.direction) for m in _moves(rg, stops).values() if m is not None}
    up = {(MoveKind.TELEPORT, Key.UP)} if params == "CLIMBS" else set()
    drop = {(MoveKind.DROP, None)} if name != LIMITS else set()  # no cheapest way of that map goes down where one may fall
    assert found == {(MoveKind.WALK, Key.LEFT), (MoveKind.WALK, Key.RIGHT)} | drop | up
    assert rg.teleport_links == frozenset() and not [e for e, (kind, _) in _edges(rg).items() if kind == EdgeKind.GAP]


@pytest.mark.parametrize("name, up, missing", [  # the table of DES-B10 2.3, legs counted from 0
    (FF2, 0, [2, 3]), (MARKED, 0, [2, 3]), (FF2, 14, [2, 3]), (MARKED, 14, [3]), (FF2, 23, []), (MARKED, 23, []),
])
def test_the_legs_a_class_without_a_side_move_has_no_way_for(name, up, missing):
    p = WALKS if up == 0 else dataclasses.replace(CLIMBS, up_reach_px=up)
    rg, stops = _route(FIXTURES / name, p, Walker())
    legs = zip(stops, (*stops[1:], stops[0]))
    assert [i for i, (a, b) in enumerate(legs) if not is_successful(next_move(rg, a.minimap_position, b, np.random.default_rng(0)))] == missing


def test_starts_and_walk_price_accept_no_landing():
    rg, _ = _route(FIXTURES / MARKED, WALKS, Walker())
    ends = [(nodes[-1 if sign > 0 else 0], sign) for nodes in rg.terrain.platforms for sign in (1, -1)]
    ends = [(node, sign) for node, sign in ends if rg.is_stop_end(node, sign)]
    assert len(ends) >= 6
    for (u, v), (kind, cost) in _edges(rg).items():
        if kind == EdgeKind.WALK:
            assert cost == abs(u[0] - v[0]) / rg.params.walk_px_per_s
    for node, sign in ends:
        px = node.minimap_position[0] - 8 * sign
        index = rg.terrain.platform_index(node)
        assert rg.side_landing(index, px, sign) is None
        pos = (px, round(planner._surface_ys(rg.terrain.platforms[index], px)[0]))
        starts = dict(planner._starts(rg, pos, attach(rg, pos).unwrap(), False))
        assert starts.get(node, 8 / rg.params.walk_px_per_s) == 8 / rg.params.walk_px_per_s
        assert planner._run(rg, px, node.minimap_position[0], index).kind == MoveKind.WALK


def test_on_no_platform_only_a_teleport_is_taken_at_its_full_length():
    kanna, _ = _route(FIXTURES / FF2, MovementParams())
    from_a_log, _ = _route(FIXTURES / FF2, MovementParams(side_kind="teleport"))  # a plain string there
    walks, _ = _route(FIXTURES / FF2, WALKS, Walker())
    assert planner._run(kanna, 60, 90, None).kind == planner._run(from_a_log, 60, 90, None).kind == MoveKind.TELEPORT
    assert planner._run(walks, 60, 90, None).kind == MoveKind.WALK
    with_a_reach, _ = _route(FIXTURES / FF2, MovementParams(side_kind=SideKind.NONE))
    assert with_a_reach.reach_h == 19  # the path graph's, which is not hers to use
    assert planner._run(with_a_reach, 60, 90, None).kind == MoveKind.WALK


def test_both_ends_of_a_link_become_split_ends():
    """(49, 57), marked left, links to (43, 54). The way back lands on (44, 50), which the path graph links already, so no
    second link adds the far end: only the first link makes it a stop."""
    built = Built([(44, 50, False, False), (43, 54, False, False), (49, 57, True, False)])
    assert built.rg.teleport_links == {(built.n[49], built.n[43])}
    assert built.rg.split_ends == {(built.p(49), -1), (built.p(43), +1)}
    assert built.rg.side_landing(built.p(43), 43, +1) == (44, built.p(44))


@pytest.mark.parametrize("name", [MARKED, LIMITS])
def test_gaps_closed_without_sources(name):
    assert CLOSED.cross_gaps is False
    wide = dataclasses.replace(CLOSED, cross_gaps=True)
    rg, stops = _route(FIXTURES / name, CLOSED)
    crosses, _ = _route(FIXTURES / name, wide)
    gaps = {e for e, (kind, _) in _edges(crosses).items() if kind == EdgeKind.GAP}
    assert gaps and not [e for e, (kind, _) in _edges(rg).items() if kind == EdgeKind.GAP]
    assert rg.teleport_links == frozenset()
    assert rg.split_ends == crosses.split_ends  # a closed gap's ends still stop her
    node = {n.minimap_position: n for n in rg.graph.nodes}
    assert {rg.gap_launch(node[u], node[v]) for u, v in gaps} == {None}
    for index, px in _every_x(rg):
        for sign in (1, -1):
            assert rg.side_landing(index, px, sign) == crosses.side_landing(index, px, sign)
    sideways = {m.kind for m in _moves(rg, stops).values() if m is not None and m.direction in SIDEWAYS}
    assert sideways == {MoveKind.WALK, MoveKind.TELEPORT}  # on her platform she teleports as ever


def test_a_walker_keeps_the_drops_of_the_map():
    """As `test_a_class_without_reach_keeps_the_drops_of_the_map`, with the class's own numbers."""
    edges = _edges(_route(FIXTURES / MARKED, WALKS, Walker())[0])
    assert edges[((100, 42), (99, 60))] == (EdgeKind.DOWN, pytest.approx(0.35 + 18 / 60 + 1 / 12.5))


def test_built_kinds_match_the_tables():
    assert params_module._BUILT_SIDE == set(SIDE_RULES)
    assert params_module._BUILT_UP == set(planner._UP_MOVES) | {UpKind.NONE}
    assert set(planner._SIDE_MOVES) == set(SIDE_RULES) - {SideKind.NONE}


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_the_kind_of_a_move_comes_from_the_tables(monkeypatch, name):
    rg, stops = _route(FIXTURES / name, MovementParams())
    before = _moves(rg, stops)
    monkeypatch.setitem(planner._SIDE_MOVES, SideKind.TELEPORT, "side")
    monkeypatch.setitem(planner._UP_MOVES, UpKind.TELEPORT, "up")

    def renamed(move):
        if move is None or move.kind != MoveKind.TELEPORT or move.direction == Key.DOWN:
            return move
        return Move("up" if move.direction == Key.UP else "side", move.direction, None)

    after = _moves(rg, stops)
    assert after == {k: renamed(m) for k, m in before.items()}
    assert {"side", "up"} <= {m.kind for m in after.values() if m is not None}


def test_unknown_kind_is_a_failure_of_build():
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(FIXTURES / FF2))
    refused = RouteGraph.build(agent.pathGraph, MovementParams(side_kind="glide"))
    assert not is_successful(refused) and "side_kind 'glide'" in refused.failure()


@pytest.mark.parametrize("params", ["WALKS", "CLIMBS", "CLOSED"])
def test_a_kind_read_from_a_log_plans_the_same(params):
    p = globals()[params]
    loaded = MovementParams(**json.loads(json.dumps(dataclasses.asdict(p))))
    assert type(loaded.side_kind) is str
    (rg, stops), (again, same_stops) = _route(FIXTURES / MARKED, p), _route(FIXTURES / MARKED, loaded)
    assert _edges(again) == _edges(rg) and _moves(again, same_stops) == _moves(rg, stops)


def test_a_slow_side_move_is_weighed_with_its_own_time():
    """20 px: 1.6 s to walk, one teleport and 1 px 0.08 s more than the teleport's time."""
    for side_s, kind, cost in ((None, MoveKind.TELEPORT, 0.63), (1.5, MoveKind.TELEPORT, 1.58), (1.6, MoveKind.WALK, 1.6)):
        p = MovementParams(side_s=side_s)
        rg, _ = _route(FIXTURES / FF2, p)
        assert planner._run(rg, 60, 80, 0).kind == kind
        assert horizontal_cost_s(20, rg.reach_h, p) == pytest.approx(cost)


def test_the_preview_draws_a_class_without_a_side_move():
    rg, stops = _route(FIXTURES / MARKED, CLIMBS, Walker())
    for a, b in zip(stops, (*stops[1:], stops[0])):
        assert route_preview.preview(rg, a.minimap_position, b).unwrap().complete
    floor = rg.terrain.platforms[0]
    aim = route_preview._Across(80, floor[0])
    drawn = [route_preview._landing_horizontal(rg, (60, 60), Move(kind, Key.RIGHT, None), aim, (floor[0],), 0)
             for kind in (MoveKind.WALK, MoveKind.TELEPORT)]
    assert drawn[0] == drawn[1] == (80, 60)


def test_walker_without_moves_walks_a_flat_map(monkeypatch, tmp_path):
    """Proof 5 of the unit: data alone, no side move, no way up, no teleport down."""
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    for name in ("teleport", "drop", "jump_off"):
        monkeypatch.setattr(SimWorld, name, lambda *_, name=name: pytest.fail(f"a class that only walks made a {name}"))
    flat, terrain = tmp_path / "flat.csv", tmp_path / "flat.json"
    flat.write_text("nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,"
                    "is_right_platform_edge\n" + "".join(
                        f'{kind},"({x}, 60)",FALSE,FALSE,{left},{right}\n' for kind, x, left, right in (
                            ("blue_node", 40, "TRUE", "FALSE"), ("blue_node", 100, "FALSE", "TRUE"),
                            ("orange_node", 55, "FALSE", "FALSE"), ("orange_node", 70, "FALSE", "FALSE"),
                            ("orange_node", 85, "FALSE", "FALSE"))), encoding="utf-8")
    terrain.write_text(json.dumps({"minimap_size": [162, 82], "platforms": [
        {"name": "floor", "droppable": False, "points": [[30, 60], [110, 60]]}]}), encoding="utf-8")
    report = run_sim(flat, terrain, laps=2, seed=1, noise=NoiseConfig.off(), character=Walker()).unwrap()
    assert (report.laps_completed, report.legs_reached) == (2, report.legs)
    assert report.moves >= report.legs >= 4


def test_rope_exit_without_a_teleport_is_a_jump_off():
    mark, target = RopeMark(107, 43, 61), _route(FIXTURES / FF2, WALKS, Walker())[1][0]
    for p in (WALKS, CLIMBS):
        for y in (45, 52, 59):
            first = planner.rope_move(mark, (107, y), target, 0, 23, p.rope_blink_tries)
            assert first is not None and first.kind == MoveKind.JUMP_OFF
            assert planner.rope_move(mark, (107, y), target, 1, 23, p.rope_blink_tries) is None
