"""`params_for`: a class's moves become the walker's `MovementParams` (DES-B10 2.2)."""
import dataclasses
import json
from pathlib import Path

import pytest
from made_classes import TELEPORT15, TELEPORT15_MOVES, WALKER_MOVES, Teleport15, number
from returns.pipeline import is_successful

from src.classes.classes import Kanna
from src.classes.kanna_moves import KANNA_MOVES
from src.classes.moves import NO_SIDE, MoveNumber, SideKind, UpKind
from src.classes.table import CLASS_TABLE
from src.controller.controller import MapleAgent
from src.route.params import MovementParams, params_for, params_of, validate, vertical_reach_px
from src.route.route_graph import RouteGraph

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KANNA = KANNA_MOVES[0]
NEW_FIELDS = {"side_kind", "side_usual_px", "side_s", "up_kind", "up_reach_px", "up_s", "down_teleport_px", "cross_gaps"}


def _with_side(moves=KANNA, **numbers):
    return dataclasses.replace(moves, side=dataclasses.replace(moves.side, **numbers))


def _with_up(moves=KANNA, **numbers):
    return dataclasses.replace(moves, up=dataclasses.replace(moves.up, **numbers))


def _graph(name: str, params: MovementParams) -> RouteGraph:
    agent = MapleAgent(characterClass=Kanna(), vertical_reach_px=vertical_reach_px(params))
    assert is_successful(agent.loadMap(FIXTURES / name))
    return RouteGraph.build(agent.pathGraph, params).unwrap()


def _answers(rg: RouteGraph) -> tuple:
    return (
        [[n.minimap_position for n in p] for p in rg.terrain.platforms],
        [(u.minimap_position, v.minimap_position, e["kind"], repr(e["cost_s"])) for u, v, e in rg.graph.edges(data=True)],
        sorted((u.minimap_position, v.minimap_position) for u, v in rg.teleport_links),
        rg.split_ends,
        (rg.reach_h, rg.reach_v, rg.down_px, rg.align_px),
    )


def test_kanna_equals_the_defaults():
    params = params_for(KANNA).unwrap()
    old, new = dataclasses.asdict(MovementParams()), dataclasses.asdict(params)
    assert NEW_FIELDS < set(old)
    assert {k: repr(v) for k, v in new.items() if k not in NEW_FIELDS} == \
        {k: repr(v) for k, v in old.items() if k not in NEW_FIELDS}  # repr: 4 and 4.0 differ (trap T2)
    assert {k: v for k, v in new.items() if k in NEW_FIELDS} == {
        "side_kind": "teleport", "side_usual_px": 19, "side_s": None, "up_kind": "teleport", "up_reach_px": 23,
        "up_s": None, "down_teleport_px": 23, "cross_gaps": True}
    assert all(type(new[k]) is int for k in new if k.endswith("_px"))
    assert params_of(Kanna()).unwrap() == params


@pytest.mark.parametrize("name", ["fossil_foundry_2.csv", "ff2_marked.csv"])
def test_kanna_gives_the_default_graph(name):
    assert _answers(_graph(name, params_for(KANNA).unwrap())) == _answers(_graph(name, MovementParams()))


def test_a_class_with_no_entry_gets_the_defaults():
    assert params_of(Teleport15()).unwrap() == MovementParams()


def test_an_air_jump_is_refused_by_name_of_the_kind():
    assert params_for(_with_side(kind=SideKind.AIR_JUMP)).failure() == "Helix cannot do an air jump yet"
    assert params_for(_with_up(kind=UpKind.UP_JUMP)).failure() == "Helix cannot do an up jump yet"


def test_the_numbers_of_another_teleporter():
    slower = _with_up(TELEPORT15_MOVES, time_s=number(0.7))
    params = params_for(_with_side(slower, usual_px=number(15.5), shortest_px=number(14.9), longest_px=number(16),
                                   land_dy_px=number(3.9), time_s=number(0.8))).unwrap()
    assert (params.side_usual_px, params.shortest_side_teleport_px, params.side_teleport_land_dy_px) == (16, 14, 3)
    assert params.walk_under_px == 14  # the usual length less arrive_px
    assert (params.teleport_s, params.side_s, params.side_time_s, params.up_time_s, params.up_s) == (0.8, None, 0.8, 0.7, 0.7)
    assert vertical_reach_px(params) == 20
    assert vertical_reach_px(MovementParams()) is None


def test_a_class_without_a_side_move():
    params = params_for(dataclasses.replace(KANNA, side=NO_SIDE, up=dataclasses.replace(KANNA.up, time_s=number(0.7)))).unwrap()
    assert (params.side_kind, params.side_usual_px, params.cross_gaps) == ("none", 0, True)
    assert (params.teleport_s, params.up_s) == (0.7, None)  # the only teleports are up and down
    old = MovementParams()
    for name in ("walk_under_px", "shortest_side_teleport_px", "side_teleport_land_dy_px"):
        assert getattr(params, name) == getattr(old, name)
    walker = params_for(WALKER_MOVES).unwrap()
    assert (walker.teleport_s, walker.up_s, walker.up_reach_px, walker.down_teleport_px) == (old.teleport_s, None, 0, 0)
    assert walker.rope_blink_tries == 0


def test_the_first_row_of_a_class_counts(monkeypatch):
    late = dataclasses.replace(TELEPORT15_MOVES, from_level=60, down_teleport_px=number(17))
    monkeypatch.setitem(CLASS_TABLE, TELEPORT15.key, dataclasses.replace(TELEPORT15, moves=(TELEPORT15_MOVES, late)))
    assert params_of(Teleport15()).unwrap() == params_for(TELEPORT15_MOVES).unwrap() != params_for(late).unwrap()


def test_a_whole_number_of_px_is_not_lost_to_rounding():
    assert 0.29 * 100 < 29
    assert params_for(_with_up(reach_px=number(0.29 * 100))).unwrap().up_reach_px == 29


def test_one_number_without_a_source_closes_the_gaps():
    for name in ("usual_px", "shortest_px", "longest_px", "land_dy_px"):
        unknown = MoveNumber(getattr(KANNA.side, name).value, None)
        params = params_for(_with_side(**{name: unknown})).unwrap()
        assert params == dataclasses.replace(params_for(KANNA).unwrap(), cross_gaps=False), name
    assert params_for(_with_side(rise_px=MoveNumber(6, None))).unwrap().cross_gaps is False
    # a wrong time costs time only, and the other numbers do not say where a side move lands
    assert params_for(_with_side(time_s=MoveNumber(0.55, None))).unwrap().cross_gaps is True
    assert params_for(_with_up(reach_px=MoveNumber(23, None))).unwrap().cross_gaps is True


def test_an_old_header_loads():
    old = {k: v for k, v in dataclasses.asdict(MovementParams()).items() if k not in NEW_FIELDS}
    assert MovementParams(**old) == MovementParams()
    assert is_successful(validate(MovementParams(**old)))


def test_a_header_round_trip_through_json():
    params = params_for(TELEPORT15_MOVES).unwrap()
    loaded = MovementParams(**json.loads(json.dumps(dataclasses.asdict(params))))
    assert loaded == params
    assert is_successful(validate(loaded))  # its kinds are plain strings (trap T1)
    assert _answers(_graph("ff2_marked.csv", loaded)) == _answers(_graph("ff2_marked.csv", params))


def test_blinks_only_with_a_teleport_up_and_down():
    params = params_for(dataclasses.replace(KANNA, down_teleport_px=number(0))).unwrap()
    assert (params.up_reach_px, params.down_teleport_px, params.rope_blink_tries) == (23, 0, 0)
    assert is_successful(validate(params))
    assert params_for(KANNA).unwrap().rope_blink_tries == 2
    refused = validate(dataclasses.replace(params_for(KANNA).unwrap(), rope_blink_tries=0))
    assert "rope_blink_tries" in refused.failure()


def test_one_vertical_number_without_the_other_is_refused():
    assert is_successful(validate(MovementParams(up_reach_px=23, down_teleport_px=23)))
    for kwargs in ({"up_reach_px": 23}, {"down_teleport_px": 23}):
        text = validate(MovementParams(**kwargs)).failure()
        assert "up_reach_px" in text and "down_teleport_px" in text


@pytest.mark.parametrize("field, kwargs", [
    ("side_kind", {"side_kind": "glide"}),
    ("side_kind", {"side_kind": None}),
    ("up_kind", {"up_kind": 1}),
    ("cross_gaps", {"cross_gaps": 1}),
    ("side_s", {"side_s": 0.0}),
    ("up_s", {"up_s": float("nan")}),
    ("side_usual_px", {"side_usual_px": 19.0}),
    ("side_usual_px", {"side_usual_px": -1}),
    ("side_usual_px", {"side_usual_px": 17}),                                   # under the shortest teleport, 18
    ("shortest_side_teleport_px", {"side_usual_px": 19, "shortest_side_teleport_px": 2}),  # no more than arrive_px
    ("up_reach_px", {"up_reach_px": True, "down_teleport_px": 23}),
    ("up_reach_px", {"up_reach_px": 0, "down_teleport_px": 23}),                # a teleport up that goes nowhere
    ("up_reach_px", {"up_kind": "none", "up_reach_px": 14, "down_teleport_px": 0}),
    ("up_reach_px", {"up_kind": "none"}),                                       # None is the path graph's reach
])
def test_validate_names_the_new_field(field, kwargs):
    refused = validate(MovementParams(**kwargs))
    assert not is_successful(refused)
    assert field in refused.failure()


@pytest.mark.parametrize("moves, name", [
    (_with_side(longest_px=number(18)), "side.longest_px"),
    (_with_side(usual_px=number(float("nan"))), "side.usual_px"),
    (_with_up(reach_px=number(-1)), "up.reach_px"),
    (_with_side(shortest_px=number(20)), "side_usual_px"),
    (dataclasses.replace(KANNA, walk_px_per_s=number(0)), "walk_px_per_s"),
    # the names of `NUMBER_NAMES`, not the fields they fill (B10aR m5)
    (_with_side(land_dy_px=number(0)), "side.land_dy_px"),
    (_with_side(land_dy_px=number(0.9)), "side.land_dy_px"),
    (_with_side(usual_px=number(0), shortest_px=number(0)), "side.usual_px"),
    (_with_side(usual_px=number(2.4), shortest_px=number(1)), "side.usual_px"),
])
def test_numbers_that_do_not_fit_are_refused(moves, name):
    refused = params_for(moves)
    assert not is_successful(refused)
    assert name in refused.failure()
