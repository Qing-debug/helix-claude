"""A walk on a map drawn as platform outlines (OUTLINE spec 1): the route is built on the filled map, and a farm run's
portals reach the fill."""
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
