"""DES-B10 unit c1: `check_legs` (which legs of a rotation have no way for a class) and `numbers_used` (which numbers of
a `MoveSet` the legs rest on, for DES-B6b's `not_measured`)."""
import dataclasses
from pathlib import Path

import numpy as np
import pytest
from made_classes import TELEPORT15_MOVES, WALKER_MOVES, Teleport15, Walker, number
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass, Kanna
from src.classes.kanna_moves import KANNA_MOVES
from src.classes.moves import NUMBER_NAMES, MoveSet, UpKind, UpMove, unsourced
from src.controller.controller import MapleAgent
from src.controller.node import Node
from src.input.protocol import Key
from src.route.leg_check import NoPath, check_legs, numbers_used
from src.route.params import params_for, vertical_reach_px
from src.route.planner import MoveKind, next_move
from src.route.route_graph import EdgeKind, RouteGraph

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FF2, MARKED = "fossil_foundry_2.csv", "ff2_marked.csv"
HEADER = ("nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,"
          "is_right_platform_edge\n")
KANNA = KANNA_MOVES[0]
CLIMBER_MOVES = dataclasses.replace(WALKER_MOVES, up=UpMove(UpKind.TELEPORT, number(23), number(0.55)))
SIDE = {"side.usual_px", "side.shortest_px", "side.longest_px", "side.time_s", "side.land_dy_px", "side.rise_px"}
WALK, UP, DOWN = {"walk_px_per_s"}, {"up.reach_px", "up.time_s"}, {"down_teleport_px"}


def _route(map_csv: Path, moves: MoveSet, character: CharacterClass) -> tuple[RouteGraph, tuple[Node, ...]]:
    """(route graph, rotation), built as `session._load_route` builds them."""
    params = params_for(moves).unwrap()
    agent = MapleAgent(characterClass=character, vertical_reach_px=vertical_reach_px(params))
    assert is_successful(agent.loadMap(map_csv))
    return RouteGraph.build(agent.pathGraph, params).unwrap(), tuple(agent.map_rotation_order)


def _map(tmp_path: Path, *nodes: tuple[int, int, str]) -> Path:
    """A map of `(x, y, flags)`: `s` = a stop, `f` = can fall, `l` / `r` = a marked left / right platform end."""
    path = tmp_path / "made_up.csv"
    path.write_text(HEADER + "".join(
        f'{"blue_node" if "s" in flags else "orange_node"},"({x}, {y})",' + ",".join(
            "TRUE" if on else "FALSE" for on in ("f" in flags, False, "l" in flags, "r" in flags)) + "\n"
        for x, y, flags in nodes), encoding="utf-8")
    return path


def _gap(tmp_path: Path) -> Path:
    """Two level platforms with a marked gap of 14 px between them, a stop on each."""
    return _map(tmp_path, (24, 50, "s"), (40, 50, "r"), (54, 50, "l"), (70, 50, "s"))


def _beside(tmp_path: Path) -> Path:
    """Two platforms whose facing ends are 4 px apart in x and 18 px in height: terrain links the ends, but neither
    platform lies above or below the other's end, so the planner has no place to teleport from (`planner._launch_x`)."""
    return _map(tmp_path, (10, 10, "s"), (25, 10, ""), (29, 28, ""), (45, 28, "s"))


def _legs(found: list[NoPath]) -> list[tuple[int, int]]:
    return [(leg.from_stop, leg.to_stop) for leg in found]


# ---- check_legs ------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("name", [FF2, MARKED])
def test_kanna_can_walk_both_fixtures(name):
    assert check_legs(*_route(FIXTURES / name, KANNA, Kanna()), "Kanna") == []


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_a_shorter_teleport_can_walk_both_fixtures(name):
    assert check_legs(*_route(FIXTURES / name, TELEPORT15_MOVES, Teleport15()), "Teleport15") == []


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_a_walker_cannot_do_3_to_4_and_4_to_5(name):
    """The table of DES-B10 2.3 (stops counted from 1 there, from 0 in `NoPath`)."""
    rg, stops = _route(FIXTURES / name, WALKER_MOVES, Walker())
    assert len(stops) == 7
    assert _legs(check_legs(rg, stops, "Walker")) == [(2, 3), (3, 4)]


def test_the_sentence_names_class_and_stops():
    rg, stops = _route(FIXTURES / FF2, WALKER_MOVES, Walker())
    third, fourth = stops[2].minimap_position, stops[3].minimap_position
    assert check_legs(rg, stops, "Night Walker")[0] == NoPath(
        2, 3, f"Night Walker cannot get from stop 3 at {third} to stop 4 at {fourth} on this map")
    assert str(third) == "(48, 61)"  # a place as the app writes it


def test_the_sentence_names_the_unmeasured_side_move(tmp_path):
    guessed = dataclasses.replace(KANNA, side=dataclasses.replace(KANNA.side, usual_px=number(19, None)))
    assert check_legs(*_route(_gap(tmp_path), KANNA, Kanna()), "Kanna") == []
    rg, stops = _route(_gap(tmp_path), guessed, Kanna())
    assert not rg.params.cross_gaps
    why = " on this map (gaps are not crossed until its side move is measured)"
    assert [leg.text for leg in check_legs(rg, stops, "Kanna")] == [
        f"Kanna cannot get from stop 1 at (24, 50) to stop 2 at (70, 50){why}",
        f"Kanna cannot get from stop 2 at (70, 50) to stop 1 at (24, 50){why}"]


def test_a_class_without_a_side_move_is_not_told_to_measure_one(tmp_path):
    texts = [leg.text for leg in check_legs(*_route(_gap(tmp_path), WALKER_MOVES, Walker()), "Walker")]
    assert len(texts) == 2 and all(text.endswith(" on this map") for text in texts)


def test_last_stop_back_to_the_first_is_checked(tmp_path):
    """She falls from stop 1 to stop 2 and has no way up again: only the leg that closes the lap has no way."""
    drop = _map(tmp_path, (24, 40, "sf"), (40, 40, ""), (24, 54, "s"), (40, 54, ""))
    rg, stops = _route(drop, WALKER_MOVES, Walker())
    assert check_legs(rg, stops, "Walker") == [
        NoPath(1, 0, "Walker cannot get from stop 2 at (24, 54) to stop 1 at (24, 40) on this map")]


def test_one_stop_has_no_leg(tmp_path):
    rg, stops = _route(_map(tmp_path, (24, 50, "s"), (40, 50, "")), KANNA, Kanna())
    assert len(stops) == 1
    assert check_legs(rg, stops, "Kanna") == [] == check_legs(rg, (), "Kanna")


def test_agrees_with_the_planner_when_a_launch_is_missing(tmp_path):
    """The graph has a path, the walker would stand still."""
    rg, stops = _route(_beside(tmp_path), KANNA, Kanna())
    assert is_successful(rg.path(stops[0], stops[1])) and is_successful(rg.path(stops[1], stops[0]))
    assert _legs(check_legs(rg, stops, "Kanna")) == [(0, 1), (1, 0)]


@pytest.mark.parametrize("moves, character", [(KANNA, Kanna()), (WALKER_MOVES, Walker())])
def test_nothing_is_changed_or_drawn(moves, character, monkeypatch, capsys):
    rg, stops = _route(FIXTURES / MARKED, moves, character)
    graph = rg.graph

    def state():
        return ([repr(edge) for edge in graph.edges(data=True)], list(graph), rg.teleport_links, rg.split_ends,
                rg.params, Node.node_id_counter)

    before = state()
    real, made = np.random.default_rng, []
    monkeypatch.setattr(np.random, "default_rng", lambda seed: made.append(real(seed)) or made[-1])
    capsys.readouterr()
    first = check_legs(rg, stops, "X"), numbers_used(rg, stops)
    assert (check_legs(rg, stops, "X"), numbers_used(rg, stops)) == first
    assert rg.graph is graph and state() == before
    assert made and all(rng.bit_generator.state == real(0).bit_generator.state for rng in made)
    assert capsys.readouterr() == ("", "")


# ---- numbers_used ----------------------------------------------------------------------------------------------------

def test_numbers_used_by_kanna_on_ff2():
    """Her way up, her way down and her side move are all in the set, by the names a profile uses."""
    used = numbers_used(*_route(FIXTURES / FF2, KANNA, Kanna()))
    assert used == WALK | SIDE | UP | DOWN == set(NUMBER_NAMES)


def test_numbers_used_on_one_platform(tmp_path):
    flat = _map(tmp_path, (24, 50, "s"), (40, 50, "s"))
    assert numbers_used(*_route(flat, KANNA, Kanna())) == WALK | SIDE  # she teleports along a platform too
    assert numbers_used(*_route(flat, WALKER_MOVES, Walker())) == WALK


def test_numbers_used_on_a_slope(tmp_path):
    """A slope is walked, whatever side move the class has."""
    rg, stops = _route(_map(tmp_path, (24, 50, "s"), (36, 55, "s")), KANNA, Kanna())
    assert {kind for _, _, kind in rg.graph.edges(data="kind")} == {EdgeKind.SLOPE}
    assert numbers_used(rg, stops) == WALK


def test_numbers_used_across_a_gap(tmp_path):
    rg, stops = _route(_map(tmp_path, (40, 50, "sr"), (54, 50, "sl")), KANNA, Kanna())
    assert {kind for _, _, kind in rg.graph.edges(data="kind")} == {EdgeKind.GAP}
    assert numbers_used(rg, stops) == WALK | SIDE


def test_numbers_used_going_down(tmp_path):
    """A drop rests on no reach; where a teleport reaches as well, the planner takes it."""
    tower = _map(tmp_path, (24, 40, "sf"), (24, 54, "s"))
    assert numbers_used(*_route(tower, CLIMBER_MOVES, Walker())) == WALK | UP
    down_too = dataclasses.replace(CLIMBER_MOVES, down_teleport_px=number(23))
    assert numbers_used(*_route(tower, down_too, Walker())) == WALK | UP | DOWN
    assert numbers_used(*_route(tower, KANNA, Kanna())) == WALK | UP | DOWN  # straight above: nothing to line up


@pytest.mark.parametrize("x", [27, 29])
def test_numbers_used_beside_an_up_move(tmp_path, x):
    """No WALK edge on the way, but up at x she lands beside the stop at the marked end, and a side move takes her to it.
    From 29 that is so when she stood 2 px beside the lower stop, which counts as at the stop."""
    tower = _map(tmp_path, (15, 17, "f"), (30, 17, "sfr"), (x, 36, "s"))
    rg, stops = _route(tower, KANNA, Kanna())
    assert check_legs(rg, stops, "Kanna") == []
    after_up = next_move(rg, (27, 17), stops[0], np.random.default_rng(0)).unwrap().move
    assert after_up is not None and (after_up.kind, after_up.direction) == (MoveKind.TELEPORT, Key.RIGHT)
    assert numbers_used(rg, stops) == WALK | SIDE | UP | DOWN
    assert numbers_used(*_route(tower, CLIMBER_MOVES, Walker())) == WALK | UP  # a class with no side move walks there


def test_numbers_used_leaves_out_a_leg_without_a_way(tmp_path):
    tower = _map(tmp_path, (24, 40, "s"), (24, 54, "s"))
    rg, stops = _route(tower, WALKER_MOVES, Walker())
    assert _legs(check_legs(rg, stops, "Walker")) == [(0, 1), (1, 0)]
    assert numbers_used(rg, stops) == WALK == numbers_used(rg, ())


def test_numbers_used_follows_the_paths_the_planner_offers(tmp_path):
    """The graph's own way goes down at the facing ends, which the planner never does."""
    rg, stops = _route(_beside(tmp_path), KANNA, Kanna())
    path = rg.path(stops[0], stops[1]).unwrap()
    assert EdgeKind.DOWN in [rg.graph.edges[u, v]["kind"] for u, v in zip(path, path[1:])]
    assert numbers_used(rg, stops) == WALK


def test_numbers_used_names_what_an_unattended_run_is_refused_for(tmp_path):
    """B6b's rule: an unsourced number counts only when a leg of the rotation rests on it."""
    guessed = dataclasses.replace(KANNA, up=dataclasses.replace(KANNA.up, reach_px=number(23, None)))
    flat = _map(tmp_path, (24, 50, "s"), (40, 50, "s"))
    assert unsourced(guessed) == ("up.reach_px",)
    assert set(unsourced(guessed)) & numbers_used(*_route(FIXTURES / FF2, guessed, Kanna())) == {"up.reach_px"}
    assert not set(unsourced(guessed)) & numbers_used(*_route(flat, guessed, Kanna()))
