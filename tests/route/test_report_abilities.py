"""The simulator report's `abilities` check for every class (DES-B10 2.7, unit c2): a teleport down is asked for only
when a leg's cheapest path has a DOWN edge a teleport reaches, and a way up or a side move the path needs but no move
made is named. Kanna's line and the report's repr are as before. No key, no board, no window."""

import dataclasses
import json
from pathlib import Path

import pytest
from returns.pipeline import is_successful

from made_classes import WALKER
from src.classes.classes import Kanna
from src.classes.table import CLASS_TABLE
from src.controller.controller import MapleAgent
from src.controller.node import Node
from src.route.leg_log import MoveEntry
from src.route.params import MovementParams
from src.route.route_graph import EdgeKind, RouteGraph
from src.route.sim import report as report_module
from src.route.sim.run import SimReport, judge, main, run_sim
from src.route.sim.world import NoiseConfig, SimWorld

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"
TERRAIN = FIXTURES / "ff2_terrain.json"
KANNA_LINE = "1 drops, 1 teleports down (need teleports > 0, and drops > 0 when 0 drop-only edges > 0)"
NEW_FIELDS = ("teleport_down_needed", "moves_missing")


def _report(**changes):
    report = SimReport(
        laps_requested=10, laps_completed=10, legs=71, legs_reached=71, stalls=0, timeouts=0, link_down=0,
        known_cases={}, single_error_legs=100, single_error_within_bound=99, multi_error_legs=0,
        multi_error_within_bound=0, moves=1000, no_ops=50, drops=1, teleport_downs=1, sim_seconds=1.0,
        mean_lap_s=0.1,
    )
    return dataclasses.replace(report, **changes)


def _abilities(report):
    return next(check for check in judge(report) if check.name == "abilities")


def _node(x, y, *, can_fall=False, left=False, right=False):
    return Node("blue_node", (x, y), can_fall, False, left, right)


def _graph(nodes):
    """A RouteGraph over `nodes` (name -> Node), built the way the runtime builds it for Kanna."""
    path_graph = MapleAgent(characterClass=Kanna()).buildPathGraphFor(dict(enumerate(nodes))).unwrap()
    assert is_successful(path_graph.buildGraph())
    return RouteGraph.build(path_graph, MovementParams()).unwrap()


def _entry(kind, direction):
    return MoveEntry(0, (0, 0), kind, direction, None, 0.0, "ok", None)


def test_kanna_s_line_is_unchanged():
    assert _abilities(_report()).detail == KANNA_LINE and _abilities(_report()).ok
    report = run_sim(CSV, TERRAIN, 2, 1, noise=NoiseConfig.off()).unwrap()
    assert report.teleport_down_needed and report.moves_missing == ()
    assert _abilities(report).ok and "never used" not in _abilities(report).detail


def test_repr_is_unchanged():
    report = _report(teleport_down_needed=False, moves_missing=("way up",))
    assert repr(report) == repr(_report())
    names = [field.name for field in dataclasses.fields(report) if field.repr]
    assert names == [field.name for field in dataclasses.fields(report) if field.name not in NEW_FIELDS]
    assert not any(name in repr(report) for name in NEW_FIELDS)


def test_the_cli_prints_no_new_line(capsys):
    main(["--laps", "2", "--seed", "1", "--min-single-error-legs", "0"])
    out = capsys.readouterr().out
    assert "jump_offs: " in out and not any(line.startswith(NEW_FIELDS) for line in out.splitlines())


def test_no_teleport_down_is_asked_for_when_no_leg_needs_one():
    check = _abilities(_report(teleport_downs=0, teleport_down_needed=False))
    assert check.ok
    assert check.detail == "1 drops, 0 teleports down (need teleports > 0, and drops > 0 when 0 drop-only edges > 0)"
    assert not _abilities(_report(teleport_downs=0)).ok  # needed by default, as before


def test_a_missing_way_up_is_named():
    check = _abilities(_report(moves_missing=("way up",)))
    assert not check.ok and check.detail == KANNA_LINE + "; never used: way up"
    both = _abilities(_report(moves_missing=("way up", "side move")))
    assert both.detail == KANNA_LINE + "; never used: way up, side move"


def test_a_way_up_the_path_needs_is_missing_until_one_is_made():
    bottom, top = _node(50, 60), _node(50, 40)
    rg = _graph([bottom, top])
    assert rg.graph.edges[bottom, top]["kind"] == EdgeKind.UP
    missing = report_module._moves_missing
    assert missing(rg, (bottom, top), []) == ("way up",)
    assert missing(rg, (bottom, top), [_entry("teleport", "DOWN"), _entry("teleport", "LEFT")]) == ("way up",)
    assert missing(rg, (bottom, top), [_entry("teleport", "UP")]) == ()


def test_a_side_move_the_path_needs_is_missing_until_one_is_made():
    a, b = _node(24, 50), _node(40, 50, right=True)
    c, d = _node(50, 50, left=True), _node(66, 50)
    rg = _graph([a, b, c, d])
    assert rg.graph.edges[b, c]["kind"] == EdgeKind.GAP
    missing = report_module._moves_missing
    assert missing(rg, (a, d), []) == ("side move",)
    assert missing(rg, (a, d), [_entry("walk", "RIGHT"), _entry("teleport", "UP")]) == ("side move",)
    assert missing(rg, (a, d), [_entry("teleport", "LEFT")]) == ()
    assert missing(rg, (a, b), []) == ()  # walking along one platform needs no side move


def test_a_teleport_down_is_needed_only_for_an_edge_it_reaches():
    near = [_node(10, 10, can_fall=True), _node(10, 30)]      # 20 px: a teleport reaches
    far = [_node(10, 10, can_fall=True), _node(10, 40)]       # 30 px: only a drop
    needed = report_module._teleport_down_needed
    assert needed(_graph(near), tuple(near))
    rg = _graph(far)
    assert rg.graph.edges[far[0], far[1]]["kind"] == EdgeKind.DOWN
    assert not needed(rg, tuple(far))


def test_a_class_without_a_teleport_down_can_pass(monkeypatch, tmp_path):
    """A class that walks and drops, on a flat floor: no teleport down, no way up and no side move are asked for."""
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
    report = run_sim(flat, terrain, laps=2, seed=1, noise=NoiseConfig.off(), character=WALKER.character()).unwrap()
    assert (report.teleport_downs, report.drops, report.teleport_down_needed, report.moves_missing) == (0, 0, False, ())
    assert _abilities(report).ok
