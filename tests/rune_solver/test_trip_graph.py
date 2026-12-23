"""Tests for the trip graph and the trip walker (plan contract R9b; task C18b, build piece B1, tests G1-G10) in
src/rune_solver/trip_graph.py, on the Fossil Foundry 2 fixture map built through a `MapleAgent` as
`session._load_route` builds it. The numbers are the plan's (2026-10-27-p1c-runes.md, Task C18b, "Tests").

The sim test of G9 uses C15's rig (SimWorld, SimLink, SimPositionSource under one SimClock, a real InputLayer); the
other walker tests use rune_fakes' ScriptedPositions and SpyLayer on a clock that fails the test after too many reads
or too much fake time, so a broken stop cannot hang a test. No test sends a key to the board.
"""

import copy
import threading
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from rune_fakes import FakeClock, ScriptedPositions, SpyLayer

from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.controller.node import Node
from src.input.input_layer import InputLayer
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome
from src.route.locate import attach
from src.route.params import MovementParams
from src.route.planner import MoveKind, next_move
from src.route.ports import STALE
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain
from src.route.walker import WalkerConfig
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import ground_point
from src.rune_solver.trip_graph import TripGraph, TripMap, TripWalker, back_node, build_trip_graph

REPO = Path(__file__).resolve().parent.parent.parent
FIXTURES = REPO / "tests" / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"
TERRAIN = FIXTURES / "ff2_terrain.json"

# C15's synthetic rune icon centres (tests/rune_solver/test_trip_approach.py): floor, mid-left, top, mid-right, beyond
# the floor's first node, over a node.
RUNE_POSITIONS = ((90, 56), (52, 41), (95, 20), (110, 38), (34, 56), (65, 56))
ON_LINE = (90, 60)  # on the floor's line, between the map nodes (82, 60) and (99, 60)
UNLINKED = (150, 13)  # a point no link reaches (the plan's G2 and G5)
MAP_NODE = (65, 60)  # a map node's own position (G3)
NEAR_MAP_NODE = (66, 60)  # 1 px right of MAP_NODE: a new node exactly here, never the map node (orch240-1, G1)
FLOOR_READ = (82, 60)  # a map node on the floor
OFF_GRAPH = (5, 5)  # a read neither graph places
S = 1_000_000_000
POLL_S = MovementParams().poll_s


@dataclass
class FF2:
    agent: MapleAgent
    rg: RouteGraph
    rotation: list
    terrain: SimTerrain


@pytest.fixture(scope="module")
def ff2() -> FF2:
    agent = MapleAgent(characterClass=Kanna())
    assert is_successful(agent.loadMap(CSV))
    assert agent.pathGraph is not None
    built = RouteGraph.build(agent.pathGraph, MovementParams())
    assert is_successful(built)
    terrain = load_terrain(TERRAIN)
    assert is_successful(terrain)
    return FF2(agent, built.unwrap(), list(agent.map_rotation_order), terrain.unwrap())


def trip_map(ff2: FF2, *, build=None, config: WalkerConfig = WalkerConfig(), wait_frame=None, rng=None) -> TripMap:
    """The run's map as C20 hands it to a trip: the agent's graph, node_map and buildPathGraphFor."""
    return TripMap(ff2.rg, ff2.agent.node_map, ff2.agent.buildPathGraphFor if build is None else build,
                   np.random.default_rng(1) if rng is None else rng, config, wait_frame)


def built(tm: TripMap, point: tuple[int, int]) -> TripGraph:
    result = build_trip_graph(tm, point)
    assert is_successful(result), result
    return result.unwrap()


def map_nodes(ff2: FF2) -> list[Node]:
    return list(ff2.agent.node_map.values())


class CappedClock(FakeClock):
    """A `FakeClock` that keeps its sleeps and fails the test after 100 000 reads or 120 s of fake time."""

    def __init__(self) -> None:
        super().__init__()
        self.sleeps: list[float] = []
        self.reads = 0

    def now_ns(self) -> int:
        self.reads += 1
        assert self.reads < 100_000 and self.now < S + 120 * S, "the walk did not end"
        return super().now_ns()

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        super().sleep(seconds)


class HookClock(SimClock):
    """A `SimClock` that sets `event` once its time reaches `at_ns` (None: never) and fails the test after 120 s."""

    def __init__(self, event: threading.Event, at_ns: int | None) -> None:
        super().__init__()
        self.event = event
        self.at_ns = at_ns

    def advance(self, ns: int) -> None:
        super().advance(ns)
        now = self.now_ns()
        assert now < S + 120 * S, "the walk did not end"
        if self.at_ns is not None and now >= self.at_ns:
            self.event.set()


def fake_walker(tg: TripGraph, tm: TripMap, reads, stop: threading.Event, *, ropes: RopeZones = RopeZones.EMPTY,
                log=None) -> tuple[TripWalker, CappedClock, SpyLayer, ScriptedPositions]:
    clock = CappedClock()
    layer = SpyLayer(clock=clock)
    positions = ScriptedPositions(reads, clock=clock)
    walker = TripWalker(tg, tm, layer, positions, clock, stop,  # pyright: ignore[reportArgumentType]
                        log=print if log is None else log, ropes=ropes)
    return walker, clock, layer, positions


def ledge(ff2: FF2) -> tuple[Node, tuple[int, int]]:
    """G7's point, computed from the map: straight above the first floor node (node_map order) by half the class's
    vertical reach, where the map's own graph places no read (off every platform line)."""
    floor_y = max(node.minimap_position[1] for node in map_nodes(ff2))
    for node in map_nodes(ff2):
        x, y = node.minimap_position
        point = (x, y - ff2.rg.reach_v // 2)
        if y == floor_y and not is_successful(attach(ff2.rg, point)):
            return node, point
    pytest.fail("no floor node has a point above it that the map cannot place")


# ---- G1: the rune's node ----


@pytest.mark.parametrize("point", [ON_LINE, (ON_LINE[0], ON_LINE[1] - 5), (ON_LINE[0], ON_LINE[1] + 6), NEAR_MAP_NODE],
                         ids=["on the line", "5 px above", "6 px below", "1 px from a map node"])
def test_rune_node_sits_exactly_at_the_point(ff2: FF2, point: tuple[int, int]):
    tg = built(trip_map(ff2), point)
    node = tg.node
    assert tg.added is True and tg.point == point
    assert node.minimap_position == point  # no attach, no snap, no rounding (orch240-1)
    assert node.nodetype == "orange_node"
    assert (node.can_fall, node.fall_dist_exceeds_vertical_tp, node.is_left_platform_edge,
            node.is_right_platform_edge) == (False, False, False, False)
    assert all(node is not other for other in map_nodes(ff2))
    assert node in tg.rg.graph and tg.platform == tg.rg.terrain.platform_index(node)


# ---- G2: the map is not changed ----


def snapshot(ff2: FF2) -> tuple:
    rg, path_graph = ff2.rg, ff2.agent.pathGraph
    assert path_graph is not None
    return (list(rg.graph.nodes), {(u, v): dict(data) for u, v, data in rg.graph.edges(data=True)},
            rg.terrain.platforms, rg.terrain.links, rg.split_ends, rg.teleport_links,
            list(path_graph.graph.nodes), [(u, v, k, dict(d)) for u, v, k, d in path_graph.graph.edges(keys=True, data=True)],
            list(ff2.agent.node_map.items()), len(ff2.agent.node_map), [dict(vars(node)) for node in map_nodes(ff2)])


def test_the_map_is_not_changed(ff2: FF2):
    before = snapshot(ff2)
    seen: list[tuple[dict, object]] = []

    def build(nodes: dict):
        made = ff2.agent.buildPathGraphFor(nodes)
        seen.append((nodes, made.unwrap()))
        return made

    tm = trip_map(ff2, build=build)
    for point in (ON_LINE, UNLINKED):
        tg = built(tm, point)
        nodes, path_graph = seen[-1]
        assert nodes is not ff2.agent.node_map
        assert list(nodes)[:-1] == list(ff2.agent.node_map) and len(nodes) == len(ff2.agent.node_map) + 1
        assert list(nodes.values())[-1] is tg.node and list(nodes)[-1] == tg.node.uuid
        assert tg.rg is not ff2.rg and tg.rg.graph.number_of_nodes() == ff2.rg.graph.number_of_nodes() + 1
        assert snapshot(ff2) == before
    # The unlinked point: the trip graph's edges are exactly the map graph's (the build is the runtime's build).
    trip_edges = {(u, v): dict(data) for u, v, data in tg.rg.graph.edges(data=True)}
    assert trip_edges == before[1]
    assert sorted(map(repr, path_graph.graph.edges(keys=True))) == sorted(repr((u, v, k)) for u, v, k, _ in before[7])


# ---- G3: a point on a map node ----


def test_a_point_on_a_map_node_reuses_it(ff2: FF2):
    calls: list[dict] = []

    def build(nodes: dict):
        calls.append(nodes)
        return Failure("build_path_graph must not be called")

    tg = built(trip_map(ff2, build=build), MAP_NODE)
    assert tg.added is False and tg.rg is ff2.rg and tg.point == MAP_NODE
    assert [node for node in map_nodes(ff2) if node.minimap_position == MAP_NODE] == [tg.node]
    assert tg.platform == ff2.rg.terrain.platform_index(tg.node)
    assert calls == []


# ---- G4: build failures ----


def test_build_failures_are_returned(ff2: FF2):
    # build_path_graph fails (MapleAgent's text when no class is picked)
    failed = build_trip_graph(trip_map(ff2, build=lambda nodes: Failure("No character selected.")), ON_LINE)
    assert not is_successful(failed) and failed.failure() == "No character selected."
    # buildGraph fails: a path graph of no nodes (its _createEdges refuses an empty node_map)
    expected = ff2.agent.buildPathGraphFor({}).unwrap().buildGraph()
    assert not is_successful(expected)
    failed = build_trip_graph(trip_map(ff2, build=lambda nodes: ff2.agent.buildPathGraphFor({})), ON_LINE)
    assert not is_successful(failed) and failed.failure() == expected.failure()

    # RouteGraph.build fails: a path graph whose buildGraph added nothing
    def unbuilt(nodes: dict):
        path_graph = ff2.agent.buildPathGraphFor(nodes).unwrap()
        path_graph.buildGraph = lambda: Success(None)
        return Success(path_graph)

    failed = build_trip_graph(trip_map(ff2, build=unbuilt), ON_LINE)
    assert not is_successful(failed) and failed.failure() == "path graph has no nodes; call buildGraph() first"


# ---- G5: no route to an unlinked node ----


def test_no_route_to_an_unlinked_node(ff2: FF2):
    rng = np.random.default_rng(7)
    tm = trip_map(ff2, rng=rng)
    tg = built(tm, UNLINKED)
    walker, _, layer, positions = fake_walker(tg, tm, [FLOOR_READ], threading.Event())
    state = copy.deepcopy(rng.bit_generator.state)
    assert walker.no_route(FLOOR_READ) == "no path from (82, 60) to (150, 13)"
    assert not is_successful(attach(tg.rg, OFF_GRAPH))
    assert walker.no_route(OFF_GRAPH) is None  # not a verdict: the walker's still and rope rules own it
    assert rng.bit_generator.state == state
    assert layer.calls == [] and positions.reads == 0  # the check reads nothing and sends nothing


# ---- G6: a route to every fixture rune ----


def test_a_route_to_every_fixture_rune(ff2: FF2):
    tm = trip_map(ff2)
    for rune in RUNE_POSITIONS:
        tg = built(tm, ground_point(rune, RuneParams()))
        walker, _, _, _ = fake_walker(tg, tm, [FLOOR_READ], threading.Event())
        for stop in ff2.rotation:
            pos = stop.minimap_position
            assert is_successful(attach(tg.rg, pos)), (rune, pos)
            assert walker.no_route(pos) is None, (rune, pos)


# ---- G7: a ledge a teleport reaches ----


def test_a_ledge_a_teleport_reaches_is_linked(ff2: FF2):
    floor, point = ledge(ff2)
    tm = trip_map(ff2)
    tg = built(tm, point)
    walker, _, _, _ = fake_walker(tg, tm, [FLOOR_READ], threading.Event())
    assert walker.no_route(floor.minimap_position) is None
    for stop in ff2.rotation:
        assert walker.no_route(stop.minimap_position) is None, stop.minimap_position
    decision = next_move(tg.rg, floor.minimap_position, tg.node, np.random.default_rng(0)).unwrap()
    assert decision.move is not None and decision.toward is tg.node  # the last move toward the rune's node
    assert decision.move.kind is MoveKind.TELEPORT and decision.move.direction is Key.UP


# ---- G8: back_node ----


class FlatCosts:
    """A stand-in for a trip graph's `RouteGraph` in which every node costs the same to reach."""

    def cost_to(self, src, dst):
        return Success(1.0)


def test_back_node(ff2: FF2):
    _, point = ledge(ff2)
    tm = trip_map(ff2)
    tg = built(tm, point)
    back = back_node(tg, tm)
    reached = [(cost.unwrap(), node) for node in map_nodes(ff2)
               if is_successful(cost := tg.rg.cost_to(tg.node, node))]
    assert reached
    cheapest = min(cost for cost, _ in reached)
    assert back is next(node for cost, node in reached if cost == cheapest)
    assert back is not tg.node and any(back is node for node in map_nodes(ff2))
    # ties go to node_map order
    nodes = map_nodes(ff2)
    flat = TripGraph(FlatCosts(), tg.node, tg.platform, point, True)  # pyright: ignore[reportArgumentType]
    assert back_node(flat, tm) is nodes[0]
    assert back_node(flat, replace(tm, node_map={node.uuid: node for node in reversed(nodes)})) is nodes[-1]
    # a rune node with no way out
    assert back_node(built(tm, UNLINKED), tm) is None


# ---- G9: the trip walker's stop, config and waiter ----


def test_trip_walker_stop(ff2: FF2):
    config = WalkerConfig(use_stimulus=False, leg_timeout_s=60.0)
    tm = trip_map(ff2, config=config)
    tg = built(tm, ground_point(RUNE_POSITIONS[0], RuneParams()))

    # The event set before walk_leg: STOPPED, nothing read, the layer got no call.
    stop = threading.Event()
    stop.set()
    walker, _, layer, positions = fake_walker(tg, tm, [FLOOR_READ], stop)
    assert walker.walk_leg(1, 2, None, tg.node).outcome is LegOutcome.STOPPED
    assert layer.calls == [] and layer.released == 0 and positions.reads == 0

    # Set by a SimClock hook during a leg: STOPPED; without the hook the same leg reaches the rune's node.
    for at_ns, outcome in ((None, LegOutcome.REACHED), (S + S // 2, LegOutcome.STOPPED)):
        stop = threading.Event()
        clock = HookClock(stop, at_ns)
        params = SimParams()
        noise = NoiseConfig.off()
        world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, noise, np.random.default_rng(1),
                         (101, 24))
        sim_layer = InputLayer(SimLink(world, clock, params), TimingModel(np.random.default_rng(2001)))
        sim_positions = SimPositionSource(world, clock, noise.miss_p, np.random.default_rng(1001))
        sim_walker = TripWalker(tg, tm, sim_layer, sim_positions, clock, stop, log=print, ropes=RopeZones.EMPTY)
        record = sim_walker.walk_leg(1, 2, None, tg.node)
        assert record.outcome is outcome, at_ns
        assert record.moves  # the leg was under way
        if at_ns is not None:
            assert all(move.t_ns < at_ns for move in record.moves)  # no move planned after the stop

    # stop_now: sets the event, releases the keys once, starts no thread.
    stop = threading.Event()
    walker, _, layer, _ = fake_walker(tg, tm, [FLOOR_READ], stop)
    threads = {thread.name for thread in threading.enumerate()}
    walker.stop_now()
    assert stop.is_set() and layer.released == 1 and layer.calls == []
    assert {thread.name for thread in threading.enumerate()} <= threads
    assert "route-stop-guard" not in {thread.name for thread in threading.enumerate()}

    # Built as R9b says: no rotation, the rotation walker's generator, its config without the between_legs hook, no
    # observer, the trip's log and the map's ropes.
    zones = RopeZones.build((), ff2.rg.params)
    hooked = replace(tm, config=replace(config, between_legs=lambda ev: None))
    lines: list[str] = []
    walker, _, _, _ = fake_walker(tg, hooked, [FLOOR_READ], threading.Event(), ropes=zones, log=lines.append)
    assert walker._config == replace(config, between_legs=None) and walker._config.between_legs is None
    assert walker._rotation == () and walker._rng is tm.rng and walker._observer is None
    assert walker._ropes is zones and walker._log_line == lines.append and walker._rg is tg.rg
    assert walker.tg is tg
    assert not vars(walker._sink)  # the sink keeps nothing (walk_leg writes no record; a trip's walks are not logged)
    assert walker._sink.write_leg(None) == Success(None) and walker._sink.write_lap(None) == Success(None)

    # The waiter: a leg that meets a stale read waits with trip_map.wait_frame; with None it sleeps poll_s.
    map_tg = built(tm, MAP_NODE)
    waits: list[float] = []
    for wait_frame in (waits.append, None):
        walker, clock, _, _ = fake_walker(map_tg, replace(tm, wait_frame=wait_frame), [STALE, MAP_NODE],
                                          threading.Event())
        assert walker.walk_leg(1, 2, None, map_tg.node).outcome is LegOutcome.REACHED
        if wait_frame is None:
            assert clock.sleeps == [POLL_S]
        else:
            assert waits == [POLL_S] and clock.sleeps == []


# ---- G10: map reads attach the same in the trip graph ----


@pytest.mark.parametrize("dy", [0, -1, -2, -3, 1, 2, 3, -5, 6])
def test_map_reads_attach_the_same_in_the_trip_graph(ff2: FF2, dy: int):
    tg = built(trip_map(ff2), (ON_LINE[0], ON_LINE[1] + dy))
    for node in map_nodes(ff2):
        pos = node.minimap_position
        mine, theirs = attach(tg.rg, pos), attach(ff2.rg, pos)
        assert is_successful(mine) == is_successful(theirs), pos
        if not is_successful(mine):
            continue
        a, b = mine.unwrap(), theirs.unwrap()
        assert (a.platform is None) == (b.platform is None), pos
        if a.platform is not None and b.platform is not None:
            in_trip = {id(n) for n in tg.rg.terrain.platforms[a.platform]} - {id(tg.node)}
            in_map = {id(n) for n in ff2.rg.terrain.platforms[b.platform]}
            assert in_trip == in_map, pos
