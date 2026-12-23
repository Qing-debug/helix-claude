"""A walk on a map drawn as platform outlines (OUTLINE spec 1): the route is built on the filled map, and a farm run's
portals reach the fill."""
import pytest
import test_session
from returns.result import Failure
from test_session import env  # noqa: F401  (the fixture)

from src.classes.classes import Kanna
from src.controller.map_format import HEADER
from src.route import session
from src.route.leg_check import check_legs
from src.route.session import RunSession, _load_route

# two floors 20 px apart, each drawn as its two ends
ROWS = ('blue_node,"(10, 40)",TRUE,FALSE,TRUE,FALSE',
        'orange_node,"(100, 40)",TRUE,FALSE,FALSE,TRUE',
        'orange_node,"(10, 60)",FALSE,FALSE,TRUE,FALSE',
        'blue_node,"(100, 60)",FALSE,FALSE,FALSE,TRUE')


def route_of(folder, **more):
    path = folder / "outline.csv"
    path.write_text("\n".join((",".join(HEADER), *ROWS)) + "\n")
    return _load_route(path, Kanna(), **more).unwrap()


def ways(route) -> list[int]:
    """The x of the places where a point stands on both floors."""
    at = [node.minimap_position for node in route.node_map.values()]
    return sorted({x for x, y in at if y == 40} & {x for x, y in at if y == 60})


def test_an_outlined_map_is_walkable(tmp_path):
    rg, rotation, _ropes = route_of(tmp_path)
    assert check_legs(rg, rotation, "Kanna") == []


def test_no_way_is_added_beside_a_portal(tmp_path):
    assert [x for x in ways(route_of(tmp_path)) if 45 <= x <= 65] != []
    assert [x for x in ways(route_of(tmp_path, portals=((55, 60),))) if 45 <= x <= 65] == []


def test_a_runs_portals_reach_the_route_load(env, monkeypatch):  # noqa: F811
    seen: list[tuple] = []
    monkeypatch.setattr(session, "_load_route", lambda *args, **kwargs: seen.append(args) or Failure("bad map"))
    monkeypatch.setattr(test_session, "RunSession",
                        lambda settings, shared, **kwargs: RunSession(settings, shared, portals=((5, 5),), **kwargs))
    env.lines = []
    assert env.run() == 5
    assert seen[0][-1] == ((5, 5),)


def test_the_run_folder_gets_the_points_added_for_the_run(env, tmp_path):  # noqa: F811
    """`map_used.csv`: the file's nodes, then the added ones, their number on the first line."""
    env.map_csv = tmp_path / "outline.csv"
    env.map_csv.write_text("\n".join((",".join(HEADER), *ROWS)) + "\n")
    env.run()
    first, header, *rows = (env.out / "map_used.csv").read_text().splitlines()
    assert (header, rows[:4]) == (",".join(HEADER), list(ROWS))
    assert len(rows) > 4 and first == f"# helix_added={len(rows) - 4}"
    assert (env.out / "map.csv").read_bytes() == env.map_csv.read_bytes()


NO_ROOM = "There is no room for a way "  # the fill's own note, which names a portal among its reasons
# two floors 20 px apart, no two points above each other
PORTAL_ROWS = ('blue_node,"(10, 40)",TRUE,FALSE,TRUE,FALSE', 'orange_node,"(100, 40)",TRUE,FALSE,FALSE,TRUE',
               'orange_node,"(30, 60)",FALSE,FALSE,TRUE,FALSE', 'blue_node,"(80, 60)",FALSE,FALSE,FALSE,TRUE')
# one floor with a stretch of 30 px that nobody has answered
GAP_ROWS = ('blue_node,"(10, 40)",TRUE,FALSE,TRUE,FALSE', 'orange_node,"(28, 40)",TRUE,FALSE,FALSE,FALSE',
            'orange_node,"(58, 40)",TRUE,FALSE,FALSE,FALSE', 'blue_node,"(76, 40)",TRUE,FALSE,FALSE,TRUE')


@pytest.mark.parametrize("rows,portals,first,rest", [
    (GAP_ROWS, (), "No way from stop 1 to stop 2 for Kanna. The nearest places are (28, 40) and (58, 40): 30 px apart, "
                   "0 px different in height. If there is a step or a ledge between them, outline it.",
     ["No way from stop 2 to stop 1 for Kanna. The nearest places are (28, 40) and (58, 40): 30 px apart, 0 px "
      "different in height. If there is a step or a ledge between them, outline it.",
      "Helix does not know whether there is floor between (28, 40) and (58, 40), so this run takes it as a gap. Open "
      "the map in the map editor to answer."]),
    # two floors, and a portal under every place where a way between them could start
    (PORTAL_ROWS, tuple((x, 60) for x in (30, 45, 60, 75, 80)), "No way from stop 1 to stop 2 for Kanna. ", None),
])
def test_a_refused_run_says_where_and_what_is_still_open(env, tmp_path, rows, portals, first, rest):  # noqa: F811
    env.map_csv = tmp_path / "outline.csv"
    env.map_csv.write_text("\n".join((",".join(HEADER), *rows)) + "\n")
    env.more, env.lines = {"portals": portals}, []
    assert env.run() == 5
    lines = [text.removeprefix("error: ") for text, error in env.lines if error]
    assert [line.split(" at (")[0] for line in lines[:2]] == ["Kanna cannot get from stop 1", "Kanna cannot get from stop 2"]
    if rest is None:
        assert lines[2].startswith(first)
        assert any(line.startswith(NO_ROOM) and "portal" in line for line in lines[3:])
    else:
        assert lines[2:] == [first, *rest]
