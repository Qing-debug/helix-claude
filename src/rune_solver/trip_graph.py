"""The rune as a temporary destination node (plan contract R9b; task C18b, build piece B1; Hong's H157).

When a rune appears, the trip treats it as the next destination node: `build_trip_graph` puts a node exactly at the
rune's ground point (orch240-1: no attach, no snap, no rounding) and builds a graph of the map's nodes plus that one,
the way the runtime builds the map's own graph (`MapleAgent.buildPathGraphFor`, `PathGraph.buildGraph`,
`RouteGraph.build`). The map's graph, its `node_map` and its `Node` objects are shared and never changed: each graph
keeps its edges and terrain to itself. `back_node` is the map node the trip graph reaches most cheaply from the rune's
node (the walk back onto the map after a trip, C18b rule 6).

`TripWalker` is a `RouteWalker` on the trip graph, for `walk_leg` only: `walker.py` is frozen (hard rule 6) and a
walker plans on the graph it was built with, so a walk on another graph needs another walker. Its stop flag is the
trip's own stop event (C18b rule 7, the one private name hard rule 5 lets this module touch, H157), so F12, Ctrl+C and
the timer end a trip walk at its next check; `stop_now` sets that event and releases the keys once, and starts no guard
thread (the inherited one would run until a `run` that a trip walker never calls). `no_route` is the route check of
C18b rule 3. Pieces B2 (`Approach` on a `TripWalker`) and B3 (`RuneTrip`'s rules) use these names; this module changes
nothing in `trip.py`.
"""

import threading
from collections.abc import Callable, Hashable, Mapping
from dataclasses import dataclass, replace

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.node import Node
from src.controller.path_graph import PathGraph
from src.input.input_layer import InputLayer
from src.route.leg_log import LapRecord, LegRecord
from src.route.locate import attach
from src.route.planner import next_move
from src.route.ports import Clock, PositionSource
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.walker import FrameWaiter, RouteWalker, WalkerConfig


@dataclass(frozen=True)
class TripMap:
    """What a trip needs of the run's map and walker (C20 builds it from `RunParts`, R11)."""

    rg: RouteGraph  # the map's own graph: read, never changed
    node_map: Mapping[Hashable, Node]  # the map's nodes in the map's order, keyed by Node.uuid (the agent's node_map)
    build_path_graph: Callable[[dict], Result[PathGraph, str]]  # MapleAgent.buildPathGraphFor
    rng: np.random.Generator  # the rotation walker's own generator: a trip draws from the run's one stream
    config: WalkerConfig  # the rotation walker's config (use_stimulus, leg_timeout_s: H153's 20 s)
    wait_frame: FrameWaiter | None  # the rotation walker's frame waiter, or None: a trip walk wakes as a leg does


@dataclass(frozen=True)
class TripGraph:
    rg: RouteGraph  # the map's nodes plus the rune's node; trip_map.rg itself when `added` is False
    node: Node  # the rune's node
    platform: int  # rg.terrain.platform_index(node): "the rune's platform" of C15 steps 5-6
    point: tuple[int, int]  # the ground point the node was made for
    added: bool  # False: a map node already sat exactly at the point, and it is the rune's node


def build_trip_graph(trip_map: TripMap, point: tuple[int, int]) -> Result[TripGraph, str]:
    """The trip graph for a rune whose ground point is `point` (C18b rules 1 and 2). A map node exactly at `point` is
    the rune's node and the map's own graph is the trip graph; else a new intermediary node with no flag set sits
    exactly at `point`, last in a copy of the map's `node_map` (so on a tie the map's nodes keep their links), and the
    graph is built as the runtime builds the map's. `Failure` holds what `build_path_graph`, `buildGraph` or
    `RouteGraph.build` said. `trip_map`, its graph, its `node_map` and its nodes are never changed."""
    for node in trip_map.node_map.values():
        if node.minimap_position == point:  # two nodes at one point are never made (rule 1)
            return Success(TripGraph(trip_map.rg, node, trip_map.rg.terrain.platform_index(node), point, False))
    node = Node("orange_node", point, False, False, False, False)
    nodes = dict(trip_map.node_map)
    nodes[node.uuid] = node
    made = trip_map.build_path_graph(nodes)
    if not is_successful(made):
        return Failure(made.failure())
    path_graph = made.unwrap()
    graphed = path_graph.buildGraph()  # prints its four progress lines; left as they are (RDEST242-PF-D1 = A)
    if not is_successful(graphed):
        return Failure(graphed.failure())
    built = RouteGraph.build(path_graph, trip_map.rg.params)
    if not is_successful(built):
        return Failure(built.failure())
    rg = built.unwrap()
    return Success(TripGraph(rg, node, rg.terrain.platform_index(node), point, True))


def back_node(tg: TripGraph, trip_map: TripMap) -> Node | None:
    """The map node the trip graph reaches most cheaply from the rune's node (`cost_to`; ties: `node_map` order), or
    None when it reaches none (C18b rule 6)."""
    best: Node | None = None
    best_cost = float("inf")
    for node in trip_map.node_map.values():
        cost = tg.rg.cost_to(tg.node, node)
        if is_successful(cost) and cost.unwrap() < best_cost:
            best, best_cost = node, cost.unwrap()
    return best


class _KeepNothing:
    """The trip walker's sink: `walk_leg` writes no record (only `run` does, and a trip walker never runs), and a
    trip's walks are never in `legs.jsonl` (hard rule 6), so this keeps nothing and never fails."""

    def write_leg(self, rec: LegRecord) -> Result[None, str]:
        return Success(None)

    def write_lap(self, rec: LapRecord) -> Result[None, str]:
        return Success(None)


class TripWalker(RouteWalker):
    """A `RouteWalker` on the trip graph, for `walk_leg` only (`run` is never called on it). Built with no rotation,
    a sink that keeps nothing, the rotation walker's generator, its config without the `between_legs` hook, no step
    observer (a trip walk writes nothing to `steps.jsonl`, C18b rule 8), the map's ropes and the rotation walker's frame
    waiter; its stop flag is `stop`, the trip's own stop event (C18b rule 7)."""

    def __init__(self, tg: TripGraph, trip_map: TripMap, layer: InputLayer, positions: PositionSource, clock: Clock,
                 stop: threading.Event, *, log: Callable[[str], None], ropes: RopeZones) -> None:
        super().__init__(tg.rg, (), layer, positions, clock, _KeepNothing(), trip_map.rng,
                         replace(trip_map.config, between_legs=None), observer=None, log=log, ropes=ropes,
                         wait_frame=trip_map.wait_frame)
        self._stop = stop  # H157, hard rule 5's one exception: walk_leg reads this flag at each check
        self.tg = tg
        self._trip_rng = trip_map.rng
        self._trip_layer = layer

    def no_route(self, pos: tuple[int, int]) -> str | None:
        """The route check (C18b rule 3): the planner's text ("no path from (x, y) to (x, y)") when the trip graph
        places `pos` and has no route from it to the rune's node; None when it cannot place `pos` (the walker's still
        and rope rules own that read) or the planner finds a move or an arrival. Draws nothing from the generator
        (its rng reaches only `_go_down`, which draws nothing, H87)."""
        if not is_successful(attach(self.tg.rg, pos)):
            return None
        planned = next_move(self.tg.rg, pos, self.tg.node, self._trip_rng)
        return None if is_successful(planned) else planned.failure()

    def stop_now(self) -> None:
        """Sets the stop event and releases the keys once; starts no guard thread (a stray call is harmless)."""
        self._stop.set()
        self._trip_layer.release_all()
