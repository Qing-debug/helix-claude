"""The draft of a map (DES-B8 §2.4, unit U3): its reader, the nodes made from it, the surfaces without a node, and the
monsters' spawn points near each stop. Every draft here is made up."""
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass
from src.classes.moves import MoveNumber, MoveSet, SideKind, SideMove, UpKind, UpMove
from src.controller import map_format
from src.controller.controller import MapleAgent
from src.controller.node import Node
from src.farm import plan as plan_module
from src.farm.map_draft import (
    ORANGE_NODE,
    DraftNode,
    WALK_RISE_PX,
    MapDraft,
    Surface,
    coverage_gaps,
    load_draft,
    nodes_for,
    open_gaps,
    spawn_points_for,
)
from src.route.params import MovementParams, params_for, vertical_reach_px
from src.route.route_graph import RouteGraph

SPACING = map_format.WALK_LINK_PX - 1   # what tools/map_setup.py hands in


def surface(name: str, x0: int, x1: int, y: int = 50, *, droppable: bool = True, spawns: int | None = None,
            seen: str = "both", node_xs: tuple[int, ...] | None = None) -> Surface:
    return Surface(name, ((x0, y), (x1, y)), droppable, spawns, seen, node_xs)


def draft(*surfaces: Surface, stops: tuple[tuple[int, int], ...] = (),
          size: tuple[int, int] = (200, 60)) -> MapDraft:
    return MapDraft("made_up", size, surfaces, (), (), stops)


def never(x: int, y: int) -> bool:
    return False


def within(*spans: tuple[int, int]) -> Callable[[int, int], bool]:
    """Blocked on every row in these spans of x, ends included."""
    return lambda x, y: any(low <= x <= high for low, high in spans)


def nodes_of(made: MapDraft, blocked: Callable[[int, int], bool] = never) -> list[DraftNode]:
    result = nodes_for(made, SPACING, blocked)
    assert is_successful(result), result
    return result.unwrap()


def xs_on(nodes: list[DraftNode], y: int) -> list[int]:
    return sorted(node.pos[0] for node in nodes if node.pos[1] == y)


def marks(nodes: list[DraftNode]) -> dict[int, str]:
    """x -> "L", "R" or "LR", of the nodes that carry an edge mark (one row only)."""
    out = {node.pos[0]: ("L" if node.is_left_platform_edge else "") + ("R" if node.is_right_platform_edge else "")
           for node in nodes}
    return {x: mark for x, mark in out.items() if mark}


def test_nodes_end_marks_and_spacing() -> None:
    made = draft(surface("floor", 0, 60, droppable=False), surface("roof", 80, 100, 20), stops=((95, 20), (30, 50)))

    nodes = nodes_of(made)

    # the stops first, in their own order, then each surface's other nodes from left to right
    assert [(node.nodetype, node.pos) for node in nodes] == [
        (plan_module.BLUE_NODE, (95, 20)), (plan_module.BLUE_NODE, (30, 50)),
        (ORANGE_NODE, (2, 50)), (ORANGE_NODE, (20, 50)), (ORANGE_NODE, (48, 50)), (ORANGE_NODE, (58, 50)),
        (ORANGE_NODE, (82, 20)), (ORANGE_NODE, (98, 20))]
    assert max(b - a for a, b in zip(xs_on(nodes, 50), xs_on(nodes, 50)[1:], strict=False)) <= SPACING
    assert marks([node for node in nodes if node.pos[1] == 50]) == {2: "L", 58: "R"}
    assert marks([node for node in nodes if node.pos[1] == 20]) == {82: "L", 98: "R"}
    assert {node.can_fall for node in nodes if node.pos[1] == 50} == {False}
    assert {node.can_fall for node in nodes if node.pos[1] == 20} == {True}
    assert open_gaps(made, nodes, SPACING) == []
    assert coverage_gaps(made, nodes) == []


def test_a_stop_outside_the_end_nodes_carries_the_edge_mark() -> None:
    """A mark on an inner node would cut the walk link to the stop beyond it."""
    nodes = nodes_of(draft(surface("floor", 0, 20), stops=((0, 50), (20, 50))))

    assert xs_on(nodes, 50) == [0, 2, 18, 20]
    assert marks(nodes) == {0: "L", 20: "R"}


def test_a_stop_at_an_end_node_is_that_node() -> None:
    nodes = nodes_of(draft(surface("floor", 0, 30), stops=((2, 50),)))

    assert [(node.nodetype, node.pos) for node in nodes] == [(plan_module.BLUE_NODE, (2, 50)), (ORANGE_NODE, (20, 50)),
                                                             (ORANGE_NODE, (28, 50))]
    assert marks(nodes) == {2: "L", 28: "R"}


@pytest.mark.parametrize(("x1", "expected"), [(3, [0, 1, 2, 3]), (4, [2])])
def test_a_surface_under_5_px_wide_gets_the_free_x_it_has(x1: int, expected: list[int]) -> None:
    nodes = nodes_of(draft(surface("step", 0, x1)))

    assert xs_on(nodes, 50) == expected
    assert marks(nodes) == ({0: "L", 3: "R"} if x1 == 3 else {2: "LR"})


def test_blocked_node_moves_to_free_x() -> None:
    # both end places are blocked: the left node goes to the first free x to the right, the right one to the left
    nodes = nodes_of(draft(surface("floor", 0, 30)), within((0, 6), (25, 30)))

    assert xs_on(nodes, 50) == [7, 24]
    assert marks(nodes) == {7: "L", 24: "R"}


def test_a_filling_node_takes_the_largest_free_x_within_the_spacing() -> None:
    nodes = nodes_of(draft(surface("floor", 0, 40)), within((15, 21)))

    assert xs_on(nodes, 50) == [2, 14, 32, 38]


def test_gap_without_free_x_is_reported() -> None:
    made = draft(surface("floor", 0, 80))

    nodes = nodes_of(made, within((10, 40)))

    # no free x within 18 px of x 9: the blocked stretch stays a gap, and the floor beyond it gets its nodes
    assert xs_on(nodes, 50) == [2, 9, 41, 59, 77, 78]
    assert open_gaps(made, nodes, SPACING) == [("floor", 9, 41)]
    assert coverage_gaps(made, nodes) == []


def test_a_gap_with_nothing_free_up_to_the_end_node_stays() -> None:
    made = draft(surface("floor", 0, 60), stops=((55, 50),))

    nodes = nodes_of(made, within((8, 54)))

    assert xs_on(nodes, 50) == [2, 7, 55, 58]
    assert open_gaps(made, nodes, SPACING) == [("floor", 7, 55)]


def test_node_xs_are_used_as_given() -> None:
    made = draft(surface("floor", 0, 100, node_xs=(90, 10, 40)), surface("bare", 120, 160, node_xs=()),
                 stops=((60, 50),))

    nodes = nodes_of(made)

    assert [(node.nodetype, node.pos[0]) for node in nodes] == [
        (plan_module.BLUE_NODE, 60), (ORANGE_NODE, 10), (ORANGE_NODE, 40), (ORANGE_NODE, 90)]
    assert marks(nodes) == {10: "L", 90: "R"}
    assert open_gaps(made, nodes, SPACING) == [("floor", 10, 40), ("floor", 40, 60), ("floor", 60, 90)]
    assert coverage_gaps(made, nodes) == ["bare"]


def test_an_empty_node_xs_keeps_the_stops_of_the_surface() -> None:
    made = draft(surface("floor", 0, 100, node_xs=()), stops=((60, 50),))

    nodes = nodes_of(made)

    assert [(node.nodetype, node.pos) for node in nodes] == [(plan_module.BLUE_NODE, (60, 50))]
    assert marks(nodes) == {60: "LR"}
    assert coverage_gaps(made, nodes) == []


def test_node_xs_off_the_surface_or_blocked_fails() -> None:
    made = draft(surface("floor", 10, 60, node_xs=(9, 30, 61)))

    result = nodes_for(made, SPACING, within((30, 30)))

    assert not is_successful(result)
    message = result.failure()
    assert "floor" in message
    for part in ("x 9 is not on it", "x 61 is not on it", "x 30 is too near a rope"):
        assert part in message


def test_stop_off_surface_fails() -> None:
    made = draft(surface("floor", 0, 60), stops=((10, 50), (30, 49), (70, 50), (40, 50), (10, 50)))

    result = nodes_for(made, SPACING, within((40, 40)))

    assert not is_successful(result)
    message = result.failure()
    assert "stop 2 at (30, 49) lies on no surface" in message
    assert "stop 3 at (70, 50) lies on no surface" in message
    assert "stop 4 at (40, 50) is too near a rope" in message
    assert "stop 5 at (10, 50) is the same place as stop 1" in message


def test_two_surfaces_with_a_node_at_one_place_fail() -> None:
    made = draft(surface("left", 0, 30), surface("right", 26, 60, node_xs=(28, 50)))

    result = nodes_for(made, SPACING, never)

    assert not is_successful(result)
    assert '"left" and "right" both have a node at (28, 50)' in result.failure()


def test_a_sloped_surface_puts_each_node_on_its_row() -> None:
    made = draft(Surface("slope", ((0, 18), (5, 19), (20, 19)), True, None, "both"), stops=((3, 19),))

    nodes = nodes_of(made)

    assert {node.pos for node in nodes} == {(3, 19), (2, 18), (18, 19)}


def test_a_stop_takes_only_the_spawns_of_its_own_surface() -> None:
    made = draft(surface("floor", 0, 40, spawns=4), surface("roof", 0, 40, 20, spawns=2), stops=((10, 20),))

    assert spawn_points_for(made, 19.0) == (1,)


def test_a_node_above_or_below_a_surface_is_not_on_it() -> None:
    made = draft(surface("floor", 0, 60), surface("roof", 0, 60, 20, node_xs=(10, 50)),
                 surface("bare", 0, 60, 35, node_xs=()))

    nodes = nodes_of(made)

    assert coverage_gaps(made, nodes) == ["bare"]
    assert open_gaps(made, nodes, SPACING) == [("roof", 10, 50)]


def test_ropes_are_asked_at_the_row_of_each_x() -> None:
    nodes = nodes_of(draft(Surface("slope", ((0, 40), (40, 48)), True, None, "both")), lambda x, y: y >= 47)

    assert sorted(node.pos for node in nodes) == [(2, 40), (20, 44), (32, 46)]


def test_a_stop_on_two_surfaces_takes_the_first_ones_can_fall() -> None:
    made = draft(surface("a", 0, 30, droppable=False), surface("b", 30, 60), stops=((30, 50),))

    assert nodes_of(made)[0].can_fall is False


def test_the_nodes_go_on_from_the_first_free_x_beyond_a_blocked_stretch() -> None:
    nodes = nodes_of(draft(surface("floor", 0, 60)), within((10, 27)))

    assert xs_on(nodes, 50) == [2, 9, 28, 46, 58]


def test_surface_without_node_is_a_gap() -> None:
    made = draft(surface("floor", 0, 60), surface("under a rope", 92, 98, 20), surface("one px", 120, 121, 30))

    nodes = nodes_of(made, within((90, 100), (120, 121)))

    assert coverage_gaps(made, nodes) == ["under a rope", "one px"]


def test_spawn_points_are_spread_and_go_to_the_nearest_stop() -> None:
    made = draft(
        surface("counted", 0, 40, spawns=4),                    # spawns at x 5, 15, 25, 35
        surface("by width", 50, 105, 20),                       # 55 px: 5 spawns at x 55.5, 66.5, 77.5, 88.5, 99.5
        surface("no stop", 120, 180, 30, spawns=9),
        stops=((10, 50), (20, 50), (77, 20), (90, 50)))

    # x 15 is as far from the stop at 10 as from the one at 20: the first has it
    assert spawn_points_for(made, 19.0) == (2, 2, 3, 0)
    assert spawn_points_for(made, 5.0) == (2, 1, 1, 0)


def test_a_step_too_short_for_a_spawn_has_none() -> None:
    made = draft(surface("step", 0, 5), surface("ledge", 10, 16, 20), stops=((2, 50), (13, 20)))

    assert spawn_points_for(made, 19.0) == (0, 1)


GOOD = {"stem": "made_up", "minimap_size": [200, 60],
        "surfaces": [{"name": "floor", "points": [[0, 50], [60, 50]], "droppable": False, "spawns": 4, "seen": "both"},
                     {"name": "roof", "points": [[80, 20], [90, 21], [100, 21]], "droppable": True, "spawns": None,
                      "seen": "picture", "node_xs": []}],
        "ropes": [[55, 5, 19]], "portals": [[5, 47]], "stops": [[30, 50]]}


def written(tmp_path: Path, data: object) -> Path:
    path = tmp_path / "draft.json"
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def test_load_draft(tmp_path: Path) -> None:
    assert load_draft(written(tmp_path, GOOD)).unwrap() == MapDraft(
        "made_up", (200, 60),
        (Surface("floor", ((0, 50), (60, 50)), False, 4, "both", None),
         Surface("roof", ((80, 20), (90, 21), (100, 21)), True, None, "picture", ())),
        ((55, 5, 19),), ((5, 47),), ((30, 50),))


def changed(**top: Any) -> dict[str, Any]:
    return {**GOOD, **top}


def with_surface(**entries: Any) -> dict[str, Any]:
    return changed(surfaces=[{**GOOD["surfaces"][0], **entries}])


@pytest.mark.parametrize(("data", "said"), [
    ("{", "not JSON"),
    ('{"stem": "a", "stem": "b"}', 'the key "stem" is written twice'),
    ([], "not a JSON object"),
    (changed(stop=[]), 'unknown key "stop"'),
    ({key: value for key, value in GOOD.items() if key != "ropes"}, '"ropes" is missing'),
    (changed(stem="a/b"), "stem must be"),
    (changed(minimap_size=[200]), "minimap_size must be"),
    (changed(surfaces=[]), "surfaces must be"),
    (changed(surfaces=[3]), "surface 1 is not an object"),
    (changed(surfaces=[GOOD["surfaces"][0]] * 2), 'two surfaces are named "floor"'),
    (with_surface(point=[]), 'surface "floor": unknown key "point"'),
    (with_surface(points=[[0, 50]]), "points must be"),
    (with_surface(points=[[60, 50], [0, 50]]), "points must be"),
    (with_surface(points=[[0, 50], [0, 50]]), "points must be"),
    (with_surface(points=[[0, 50], [200, 50]]), "points must be"),
    (with_surface(droppable=1), "droppable must be"),
    (with_surface(spawns=-1), "spawns must be"),
    (with_surface(spawns=True), "spawns must be"),
    (with_surface(seen="guess"), "seen must be"),
    (with_surface(node_xs=[3, 3]), "node_xs must be"),
    (changed(ropes=[[55, 19, 5]]), "ropes must be"),
    (changed(portals=[[5, 60]]), "portals must be"),
    (changed(stops=[[30.0, 50]]), "stops must be"),
])
def test_load_draft_refuses(tmp_path: Path, data: object, said: str) -> None:
    result = load_draft(written(tmp_path, data))

    assert not is_successful(result)
    assert said in result.failure()
    assert str(tmp_path / "draft.json") in result.failure()


def test_load_draft_lists_every_problem_and_a_missing_file(tmp_path: Path) -> None:
    both = load_draft(written(tmp_path, changed(stem="", stops=[[30, 99]]))).failure()
    missing = load_draft(tmp_path / "nothing.json").failure()

    assert "stem must be" in both
    assert "stops must be" in both
    assert "nothing.json" in missing


class Leaper(CharacterClass):
    """A made-up class whose side move is 30 px."""

    movement_type = "teleport"
    max_horizontal_traversal_dist = 30
    max_vertical_traversal_dist = 23


def number(value: float) -> MoveNumber:
    return MoveNumber(value, "made up")


LEAPER_MOVES = MoveSet(
    from_level=1,
    side=SideMove(SideKind.TELEPORT, usual_px=number(30), shortest_px=number(29), longest_px=number(30),
                  time_s=number(0.55), land_dy_px=number(4)),
    up=UpMove(UpKind.TELEPORT, reach_px=number(23), time_s=number(0.55)),
    down_teleport_px=number(23),
    walk_px_per_s=number(12.5),
)


def test_spacing_is_the_same_for_a_class_with_a_longer_move() -> None:
    """The maps are drawn for the path graph's walk links, whatever the class's own move is (B10 §2)."""
    nodes = nodes_of(draft(surface("floor", 0, 150), stops=((10, 50), (140, 50))))
    assert max(b - a for a, b in zip(xs_on(nodes, 50), xs_on(nodes, 50)[1:], strict=False)) <= SPACING

    node_map = {}
    for made in nodes:
        node = Node(made.nodetype, made.pos, made.can_fall, False, made.is_left_platform_edge,
                    made.is_right_platform_edge)
        node_map[node.uuid] = node
    params = params_for(LEAPER_MOVES).unwrap()
    agent = MapleAgent(characterClass=Leaper(), vertical_reach_px=vertical_reach_px(params))
    path_graph = agent.buildPathGraphFor(node_map).unwrap()
    assert is_successful(path_graph.buildGraph())
    rg = RouteGraph.build(path_graph, params).unwrap()

    assert len({rg.terrain.platform_index(node) for node in node_map.values()}) == 1


@pytest.mark.parametrize("rise", [24, 30])
def test_a_sloped_floor_stays_one_platform(rise: int) -> None:
    """The path graph does not link two nodes that are too many rows apart, so a slope needs them closer."""
    made = draft(Surface("slope", ((0, 50), (60, 50 - rise)), True, None, "both"))
    nodes = nodes_of(made)
    node_map = {}
    for row in nodes:
        node = Node(row.nodetype, row.pos, row.can_fall, False, row.is_left_platform_edge, row.is_right_platform_edge)
        node_map[node.uuid] = node
    params = params_for(LEAPER_MOVES).unwrap()
    agent = MapleAgent(characterClass=Leaper(), vertical_reach_px=vertical_reach_px(params))
    path_graph = agent.buildPathGraphFor(node_map).unwrap()
    assert is_successful(path_graph.buildGraph())
    rg = RouteGraph.build(path_graph, params).unwrap()

    assert len(rg.terrain.platforms) == 1
    assert open_gaps(made, nodes, SPACING) == []


def test_the_rise_of_a_walk_link_is_the_walkers() -> None:
    assert WALK_RISE_PX == MovementParams().slope_max_dy_px


def test_the_node_types_are_the_maps() -> None:
    assert ORANGE_NODE == map_format.ORANGE_NODE


def test_no_class_names_in_these_files() -> None:
    """Class facts come from the class's data alone (H198); DES-B8 §2.9. U4 adds `tools/map_setup.py`."""
    farm = Path(plan_module.__file__).parent
    for name in ("plan.py", "map_draft.py", "plan_score.py"):
        assert re.findall("kanna|teleport", (farm / name).read_text(encoding="utf-8"), re.IGNORECASE) == [], name
