"""One reach became four numbers (DES-B10 2.3): how a map is drawn (`WALK_LINK_PX`, the same for every class), and how
far a class goes sideways, up and down. Kanna's graph is held by `test_params_for.py` and the frozen files' tests."""
import dataclasses
import json
from pathlib import Path

import numpy as np
import pytest
from made_classes import TELEPORT15, TELEPORT15_MOVES, Teleport15, Walker, number
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass, Kanna
from src.classes.table import CLASS_TABLE
from src.controller.controller import MapleAgent
from src.input.protocol import Key
from src.route import session
from src.route.sim import recovery as sim_recovery
from src.route.sim import run as sim_run
from src.route.locate import attach
from src.route.params import MovementParams, params_for, validate, vertical_reach_px
from src.route.route_graph import EdgeKind, RouteGraph
from src.route.sim.run import _load_agent, run_sim
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.step_log import MAP_COPY, STEPS_FILE, RunHeader
from src.route_view.model import RunModel

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FF2, MARKED = "fossil_foundry_2.csv", "ff2_marked.csv"
HEADER = ("nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,"
          "is_right_platform_edge\n")


def _route(map_csv: Path, character: CharacterClass, params: MovementParams):
    """(route graph, rotation), built as `session._load_route` builds them."""
    assert is_successful(validate(params))
    agent = MapleAgent(characterClass=character, vertical_reach_px=vertical_reach_px(params))
    assert is_successful(agent.loadMap(map_csv))
    return RouteGraph.build(agent.pathGraph, params).unwrap(), tuple(agent.map_rotation_order)


def _edges(rg: RouteGraph) -> dict:
    return {(u.minimap_position, v.minimap_position): (e["kind"], e["cost_s"]) for u, v, e in rg.graph.edges(data=True)}


def _dy(edge) -> int:
    (_, y0), (_, y1) = edge
    return y1 - y0


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_reach_15_keeps_the_4_platforms(name):
    """Before the split: 10 and 8 platforms, because nodes farther apart than one teleport were no floor."""
    rg, _ = _route(FIXTURES / name, Teleport15(), params_for(TELEPORT15_MOVES).unwrap())
    assert len(rg.terrain.platforms) == 4
    assert (rg.reach_h, rg.reach_v, rg.down_px) == (15, 20, 20)


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_reach_15_has_every_leg(name):
    rg, stops = _route(FIXTURES / name, Teleport15(), params_for(TELEPORT15_MOVES).unwrap())
    assert [i for i, (a, b) in enumerate(zip(stops, (*stops[1:], stops[0]))) if not is_successful(rg.path(a, b))] == []


def _up_to(reach: int, **more) -> MovementParams:
    return MovementParams(up_reach_px=reach, down_teleport_px=23, **more)


@pytest.mark.parametrize("name", [FF2, MARKED])
def test_an_up_reach_of_14_drops_longer_up_links_and_keeps_the_nearest(name):
    whole = _edges(_route(FIXTURES / name, Kanna(), MovementParams())[0])
    short = _edges(_route(FIXTURES / name, Kanna(), _up_to(14))[0])
    too_long = {e for e, (kind, _) in whole.items() if kind == EdgeKind.UP and -_dy(e) > 14}
    assert too_long
    assert any(kind == EdgeKind.UP for kind, _ in short.values()) == (name == MARKED)  # FF2 has no way up that short
    assert short == {e: v for e, v in whole.items() if e not in too_long}  # nothing takes their place


def test_down_0_leaves_only_drops():
    p = MovementParams(up_reach_px=23, down_teleport_px=0, rope_blink_tries=0)
    rg, _ = _route(FIXTURES / MARKED, Kanna(), p)
    whole = _route(FIXTURES / MARKED, Kanna(), MovementParams())[0]
    can_fall = {n.minimap_position for n in rg.graph.nodes if n.can_fall}
    downs = {e: cost for e, (kind, cost) in _edges(rg).items() if kind == EdgeKind.DOWN}
    assert downs.keys() == {e for e, (kind, _) in _edges(whole).items() if kind == EdgeKind.DOWN and e[0] in can_fall}
    for (u, v), cost in downs.items():
        assert cost == pytest.approx(p.drop_base_s + _dy((u, v)) / p.fall_px_per_s + abs(u[0] - v[0]) / p.walk_px_per_s)


def test_a_class_without_reach_keeps_the_drops_of_the_map():
    """The path graph looks 23 px down for every class: a drop needs no reach, and terrain does not find this one."""
    p = MovementParams(up_kind="none", up_reach_px=0, down_teleport_px=0, rope_blink_tries=0)
    edges = _edges(_route(FIXTURES / MARKED, Walker(), p)[0])
    assert edges[((100, 42), (99, 60))][0] == EdgeKind.DOWN
    assert not [e for e, (kind, _) in edges.items() if kind == EdgeKind.UP]


def _tall(folder: Path) -> Path:
    """Pairs one above the other: 30 px straight up, 30 px with 3 px aside and 22 px, which terrain finds; and 30 px
    straight up with a nearer node 4 px aside between them, where terrain takes the nearer one and only the path graph
    finds the long link."""
    spots = ((20, 60), (20, 30), (80, 60), (83, 30), (140, 60), (140, 38), (200, 60), (200, 30), (204, 45))
    csv = folder / "tall.csv"
    csv.write_text(HEADER + "".join(f'blue_node,"{spot}",FALSE,FALSE,FALSE,FALSE\n' for spot in spots), encoding="utf-8")
    return csv


FAR_UPS = {((20, 60), (20, 30)), ((80, 60), (83, 30)), ((200, 60), (200, 30))}
NEAR_UPS = {((140, 60), (140, 38)), ((200, 60), (204, 45)), ((204, 45), (200, 30))}


def test_a_class_with_a_longer_reach_gets_its_longer_links(tmp_path):
    """The 23 px the path graph looks for every class is a lower limit."""
    def links(up: int, down: int, kind: EdgeKind) -> set:
        params = MovementParams(up_reach_px=up, down_teleport_px=down)
        return {e for e, (k, _) in _edges(_route(_tall(tmp_path), Kanna(), params)[0]).items() if k == kind}

    down_far, down_near = ({(v, u) for u, v in ups} for ups in (FAR_UPS, NEAR_UPS))
    assert links(30, 30, EdgeKind.UP) == FAR_UPS | NEAR_UPS
    assert links(30, 30, EdgeKind.DOWN) == down_far | down_near
    assert links(30, 23, EdgeKind.DOWN) == down_near
    assert links(23, 30, EdgeKind.UP) == NEAR_UPS
    assert links(23, 30, EdgeKind.DOWN) == down_far | down_near


@pytest.mark.parametrize("usual, shortest", [(15, 14), (30, 28)])
@pytest.mark.parametrize("name", [FF2, MARKED, "limits.csv"])
def test_the_length_of_a_side_move_changes_no_path_graph_link(name, usual, shortest):
    """The path graph links nodes sideways as the map is drawn, 19 px, for a class that goes 15 or 30 px."""
    class Other(CharacterClass):
        movement_type = "teleport"
        max_horizontal_traversal_dist = usual
        max_vertical_traversal_dist = 23

    def links(character: CharacterClass) -> list:
        agent = MapleAgent(characterClass=character)
        assert is_successful(agent.loadMap(FIXTURES / name))
        return [(u.minimap_position, v.minimap_position) for u, v in agent.pathGraph.graph.edges()]

    assert links(Other()) == links(Kanna())
    p = MovementParams(side_usual_px=usual, shortest_side_teleport_px=shortest)
    same = [[n.minimap_position for n in platform] for platform in _route(FIXTURES / name, Kanna(), MovementParams())[0].terrain.platforms]
    assert [[n.minimap_position for n in platform] for platform in _route(FIXTURES / name, Other(), p)[0].terrain.platforms] == same


@pytest.mark.parametrize("usual, shortest", [(15, 14), (19, 18), (30, 28)])
def test_beyond_an_end_is_19_for_every_reach(usual, shortest):
    p = MovementParams(side_usual_px=usual, shortest_side_teleport_px=shortest)
    rg, _ = _route(FIXTURES / FF2, Kanna(), p)
    last_x, y = max((platform[-1].minimap_position for platform in rg.terrain.platforms), key=lambda pos: pos[0])
    assert is_successful(attach(rg, (last_x + 19, y)))
    assert not is_successful(attach(rg, (last_x + 20, y)))


def test_the_time_of_each_move_is_its_own():
    p = MovementParams(side_s=0.8, up_s=0.7)
    before = _edges(_route(FIXTURES / "limits.csv", Kanna(), MovementParams())[0])
    after = _edges(_route(FIXTURES / "limits.csv", Kanna(), p)[0])
    extra = {EdgeKind.GAP: 0.25, EdgeKind.UP: 0.15, EdgeKind.DOWN: 0.0}
    seen = set()
    for edge, (kind, cost) in before.items():
        if kind in extra:
            seen.add(kind)
            assert after[edge][1] == pytest.approx(cost + extra[kind])
    assert seen == set(extra)


@pytest.mark.parametrize("reach, ups", [(21, NEAR_UPS - {((140, 60), (140, 38))}), (30, FAR_UPS | NEAR_UPS)])
def test_a_replay_with_other_numbers_gives_the_run_s_edges(tmp_path, reach, ups):
    """The header alone rebuilds the run's graph, whatever numbers the run had: 30 needs a path graph that looks 30 px
    up, which the class of the header (23) does not give."""
    params = _up_to(reach)
    rg, stops = _route(_tall(tmp_path), Kanna(), params)
    (tmp_path / MAP_COPY).write_bytes((tmp_path / "tall.csv").read_bytes())
    header = RunHeader(source="sim", clock="sim_ns", map=MAP_COPY, map_sha256="", character="kanna",
                       params=json.loads(json.dumps(dataclasses.asdict(params))),
                       rotation=tuple(n.minimap_position for n in stops), git_head=None, wall_ns=None, perf_ns=None)
    model = RunModel.open(tmp_path, header, "steps", repo_root=tmp_path, current_git_head=None)
    assert model.rg is not None, model.warnings
    assert {e for e, (kind, _) in _edges(model.rg).items() if kind == EdgeKind.UP} == ups
    assert _edges(model.rg) == _edges(rg)


def test_load_route_takes_the_moves_of_the_run():
    kanna = session._load_route(FIXTURES / FF2, Kanna()).unwrap()[0]
    assert kanna.params == params_for(CLASS_TABLE["kanna"].moves[0]).unwrap()
    other = session._load_route(FIXTURES / FF2, Teleport15(), TELEPORT15_MOVES).unwrap()[0]
    assert (other.reach_h, other.reach_v, len(other.terrain.platforms)) == (15, 20, 4)


def test_every_builder_looks_as_far_as_the_run_reaches(tmp_path):
    """The session and the simulator, for a run that reaches farther than its class (the viewer: the replay test above)."""
    row = CLASS_TABLE["kanna"].moves[0]
    far = dataclasses.replace(row, up=dataclasses.replace(row.up, reach_px=number(30)))
    rg = session._load_route(_tall(tmp_path), Kanna(), far).unwrap()[0]
    assert {e for e, (kind, _) in _edges(rg).items() if kind == EdgeKind.UP} == FAR_UPS | NEAR_UPS
    agent = _load_agent(_tall(tmp_path), Kanna(), _up_to(30)).unwrap()
    assert agent.pathGraph.max_vertical_traversal_dist == 30


def test_load_route_names_the_class_that_it_refuses():
    jumping = dataclasses.replace(TELEPORT15_MOVES, up=dataclasses.replace(TELEPORT15_MOVES.up, kind="up_jump"))
    assert session._load_route(FIXTURES / FF2, Kanna(), jumping).failure() == "Kanna: Helix cannot do an up jump yet"


def test_a_made_up_class_walks_two_laps(monkeypatch, tmp_path):
    """Proof 5 of the unit: a class that is data alone walks Fossil Foundry 2, and its run replays."""
    monkeypatch.setitem(CLASS_TABLE, TELEPORT15.key, TELEPORT15)
    out = tmp_path / "run"
    out.mkdir()
    report = run_sim(FIXTURES / FF2, FIXTURES / "ff2_terrain.json", laps=2, seed=1, noise=NoiseConfig.off(),
                     out_dir=out, character=Teleport15()).unwrap()
    assert (report.laps_completed, report.legs, report.legs_reached) == (2, 15, 15)
    header = json.loads((out / STEPS_FILE).read_text(encoding="utf-8").splitlines()[0])
    assert header["class"] == "teleport15"
    assert (header["params"]["side_usual_px"], header["params"]["up_reach_px"]) == (15, 20)


def test_a_class_that_teleports_up_but_not_down_drops():
    """Planner, simulator and report use the reach down, 0 here, and not the reach up: only drops, and each is needed."""
    report = run_sim(FIXTURES / MARKED, FIXTURES / "ff2_marked_terrain.json", laps=2, seed=1, noise=NoiseConfig.off(),
                     params=MovementParams(up_reach_px=23, down_teleport_px=0, rope_blink_tries=0)).unwrap()
    assert (report.laps_completed, report.legs_reached) == (2, report.legs)
    assert report.teleport_downs == 0
    assert report.drops > 0
    assert report.drop_only_edges > 0


def test_the_world_lets_a_teleport_down_fall_past_its_own_reach():
    terrain = load_terrain(FIXTURES / "ff2_terrain.json").unwrap()

    def seconds(**reach_down) -> float:
        params = SimParams()
        world = SimWorld(terrain, 19, 23, params, NoiseConfig.off(), np.random.default_rng(0), (101.0, 24.0), **reach_down)
        effect = world.teleport(Key.DOWN, 0)
        fell = effect.end[1] - effect.start[1]
        assert 5 < fell <= 23
        return effect.settle_s - params.teleport_settle_s - max(0, fell - reach_down.get("reach_down", 23)) / params.fall_px_per_s

    assert seconds() == pytest.approx(0)
    assert seconds(reach_down=5) == pytest.approx(0)


def test_the_simulated_worlds_get_the_reach_down_of_the_run(monkeypatch):
    """The world of the run, and those of the recovery check, which replays the legs that had an error (B10aR m4)."""
    made = {sim_run: [], sim_recovery: []}
    for module, worlds in made.items():
        class Noted(SimWorld):
            def __init__(self, *args, worlds=worlds, **kwargs):
                super().__init__(*args, **kwargs)
                worlds.append((self.reach_v, self.reach_down))

        monkeypatch.setattr(module, "SimWorld", Noted)
    params = MovementParams(up_reach_px=20, down_teleport_px=23)
    assert is_successful(run_sim(FIXTURES / FF2, FIXTURES / "ff2_terrain.json", laps=3, seed=1, params=params))
    assert {module.__name__: set(worlds) for module, worlds in made.items()} == {
        sim_run.__name__: {(20, 23)}, sim_recovery.__name__: {(20, 23)}}
