"""Typed, costed route graph over PathGraph plus inferred terrain (plan contract C5).

Every PathGraph edge is kept and typed; the terrain links PathGraph lacks (slopes, near-aligned vertical moves)
are added. Each edge carries a `kind` and an estimated `cost_s` in seconds, so a shortest path is the fastest
route under the movement parameters.
"""

from enum import StrEnum

import networkx as nx
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.map_format import WALK_LINK_PX
from src.controller.node import Node
from src.controller.path_graph import PathGraph
from src.route.params import MovementParams
from src.route.side_rule import SIDE_RULES, _sign
from src.route.terrain import LinkKind, Terrain, infer_terrain


class EdgeKind(StrEnum):
    WALK = "walk"
    SLOPE = "slope"
    UP = "up"
    DOWN = "down"
    GAP = "gap"  # a sideways teleport from one platform onto another, across a platform-end mark (QB282)


_TERRAIN_KIND = {
    LinkKind.LEVEL: EdgeKind.WALK,
    LinkKind.SLOPE: EdgeKind.SLOPE,
    LinkKind.UP: EdgeKind.UP,
    LinkKind.DOWN: EdgeKind.DOWN,
}


def is_marked_end(node: Node, sign: int) -> bool:
    """The map marks `node` as the end of its platform toward `sign` (+1 right, otherwise left). A mark that is None
    (a `Node` built without the argument) is no mark."""
    return bool(node.is_right_platform_edge) if sign > 0 else bool(node.is_left_platform_edge)


def horizontal_cost_s(dx_px: float, reach_h: int, p: MovementParams, *, to_end: bool = False) -> float:
    """Seconds to cover `dx_px` horizontally with walks and side moves of the kind in `p`, as the planner's `_run` moves
    (`SideRule.cost_s`)."""
    return SIDE_RULES[p.side_kind].cost_s(dx_px, reach_h, p, to_end=to_end)


def _side_kind(terrain: Terrain, u: Node, v: Node) -> EdgeKind:
    """The kind of a side edge u -> v: GAP when `u` and `v` are on different terrain platforms and the end of `u`'s
    platform toward `v`, or the start of `v`'s platform, is a marked end; otherwise WALK, as before the marks. An edge
    between two platforms with no mark at either facing end stays WALK (review I4): terrain links only the nearest
    walkable node on each side and PathGraph chooses its edges by its own rule, so such an edge can exist."""
    sign = _sign(v.minimap_position[0] - u.minimap_position[0])
    pu, pv = terrain.platform_index(u), terrain.platform_index(v)
    if sign == 0 or pu == pv:
        return EdgeKind.WALK
    end_of_u = terrain.platforms[pu][-1 if sign > 0 else 0]
    start_of_v = terrain.platforms[pv][0 if sign > 0 else -1]
    if is_marked_end(end_of_u, sign) or is_marked_end(start_of_v, -sign):
        return EdgeKind.GAP
    return EdgeKind.WALK


def down_options(dy_px: float, src_can_fall: bool, reach_v: int, p: MovementParams) -> dict[str, float]:
    """Ways to go down `dy_px`, name -> seconds. A teleport needs the drop within `reach_v` (the callers pass
    `rg.down_px`); a drop needs the source node to allow falling. May be empty."""
    options: dict[str, float] = {}
    if dy_px <= reach_v:
        options["teleport"] = p.teleport_s
    if src_can_fall:
        options["drop"] = p.drop_base_s + dy_px / p.fall_px_per_s
    return options


class RouteGraph:
    graph: nx.DiGraph
    terrain: Terrain
    align_px: int
    reach_h: int  # one side move
    reach_v: int  # up
    down_px: int  # down without a drop
    params: MovementParams
    split_ends: frozenset[tuple[int, int]]
    teleport_links: frozenset[tuple[Node, Node]]

    def __init__(
        self,
        graph: nx.DiGraph,
        terrain: Terrain,
        align_px: int,
        reach_h: int,
        reach_v: int,
        params: MovementParams,
        split_ends: frozenset[tuple[int, int]] = frozenset(),
        teleport_links: frozenset[tuple[Node, Node]] = frozenset(),
    ) -> None:
        self.graph = graph
        self.terrain = terrain
        self.align_px = align_px
        self.reach_h = reach_h
        self.reach_v = reach_v
        self.down_px = reach_v if params.down_teleport_px is None else params.down_teleport_px
        self.params = params
        # (platform index, sign) for both ends of every gap a mark types GAP (re-review N1), collected before pricing,
        # so also the ends of a GAP edge that `_edge_cost` then drops for having no launch (T2R m2)
        self.split_ends = split_ends
        # (end node, near node of the landing platform) for every teleport link `build` added (H111), collected before
        # pricing, so also a link the gap cap (H112) leaves with no edge; the map editor draws only the ones with an edge
        self.teleport_links = teleport_links

    @classmethod
    def build(cls, path_graph: PathGraph, params: MovementParams) -> Result["RouteGraph", str]:
        if path_graph.graph.number_of_nodes() == 0:
            return Failure("path graph has no nodes; call buildGraph() first")
        nodes = list(path_graph.node_map.values())
        if set(path_graph.graph.nodes()) != set(nodes):
            return Failure("path graph nodes do not match its node_map")
        if params.side_kind not in SIDE_RULES:
            return Failure(f"there is no rule for side_kind {str(params.side_kind)!r}")

        align_px = path_graph.edge_y_alignment_allowance
        # the class's own reach, else (params with their defaults) the path graph's numbers, which were one with it
        reach_h = path_graph.max_horizontal_traversal_dist if params.side_usual_px is None else params.side_usual_px
        reach_v = path_graph.max_vertical_traversal_dist if params.up_reach_px is None else params.up_reach_px
        terrain_result = infer_terrain(nodes, align_px, WALK_LINK_PX, reach_v, params, params.down_teleport_px)
        if not is_successful(terrain_result):
            return Failure(f"terrain inference failed: {terrain_result.failure()}")
        terrain = terrain_result.unwrap()

        # a first pass types the PathGraph edges and collects both platform ends of every gap typed GAP (an edge that
        # pricing later drops for having no launch point still counts: the ends stay stops, T2R m2); the teleport links
        # of Hong's anymap182-1 (H111, `_teleport_links`) and both ends of each are added to them; the graph is built with
        # them, and only then are the edges priced, because the GAP and WALK costs call `side_landing`
        typed: list[tuple[Node, Node, EdgeKind]] = []
        seen: set[tuple[Node, Node]] = set()
        split: set[tuple[int, int]] = set()
        for u, v in path_graph.graph.edges():
            if (u, v) in seen:
                continue
            seen.add((u, v))
            dx = abs(v.minimap_position[0] - u.minimap_position[0])
            dy = v.minimap_position[1] - u.minimap_position[1]
            if dx >= abs(dy):
                kind = _side_kind(terrain, u, v)
                if kind == EdgeKind.GAP:
                    sign = _sign(v.minimap_position[0] - u.minimap_position[0])
                    split.add((terrain.platform_index(u), sign))
                    split.add((terrain.platform_index(v), -sign))
            else:
                kind = EdgeKind.UP if dy < 0 else EdgeKind.DOWN
            typed.append((u, v, kind))

        graph = nx.DiGraph()
        graph.add_nodes_from(nodes)
        first = cls(graph, terrain, align_px, reach_h, reach_v, params, frozenset(split))
        links = first._teleport_links(typed)
        for u, v in links:
            sign = _sign(v.minimap_position[0] - u.minimap_position[0])  # a link leaves its platform by the end node
            split.update({(terrain.platform_index(u), sign), (terrain.platform_index(v), -sign)})
        if not params.cross_gaps:
            links = []  # the gaps are closed, but their ends still stop a side move
        typed += [(u, v, EdgeKind.GAP) for u, v in links]
        rg = cls(graph, terrain, align_px, reach_h, reach_v, params, frozenset(split), frozenset(links))
        for u, v, kind in typed:
            rg._add_edge(u, v, kind)
        for link in terrain.links:
            if not graph.has_edge(link.src, link.dst):
                rg._add_edge(link.src, link.dst, _TERRAIN_KIND[link.kind])
        return Success(rg)

    def with_split_ends(self, split_ends: frozenset[tuple[int, int]]) -> "RouteGraph":
        """The same graph object, terrain and numbers with other split ends."""
        return RouteGraph(self.graph, self.terrain, self.align_px, self.reach_h, self.reach_v, self.params, split_ends,
                          self.teleport_links)

    def _teleport_links(self, typed: list[tuple[Node, Node, EdgeKind]]) -> list[tuple[Node, Node]]:
        """The gaps no edge in `typed` crosses and a side move does (H111), in the order found (`SideRule.links`)."""
        return SIDE_RULES[self.params.side_kind].links(self, typed)

    def is_stop_end(self, node: Node, sign: int) -> bool:
        """`node` is the end of its terrain platform toward `sign` and that end stops a sideways teleport: it is marked
        (`is_marked_end`) or it is an end of a gap a mark types GAP (`split_ends`, so the unmarked end of a gap whose
        other side is marked counts too, re-review N1; also when no teleport launch lands across that gap, T2R m2:
        the teleport still stops at the end of the platform it is on). The one test of "a platform's end" that
        `side_landing`, the WALK cost's `to_end` and the planner use."""
        p = self.terrain.platform_index(node)
        platform = self.terrain.platforms[p]
        if node is not (platform[-1] if sign > 0 else platform[0]):
            return False
        return is_marked_end(node, sign) or (p, sign) in self.split_ends

    def side_landing(self, platform: int, px: int, sign: int) -> tuple[int, int] | None:
        """`(x, platform index)` where one side move from `px` on `platform` toward `sign` (+1 right, -1 left) stops: the
        one landing rule that the graph, the planner and the preview share (`SideRule.landing`). None: no side move is
        made from there, so walk."""
        return SIDE_RULES[self.params.side_kind].landing(self, platform, px, sign)

    def gap_launch(self, u: Node, v: Node) -> int | None:
        """The x on `u`'s platform to make the side move from so that it lands on `v`'s platform, or None when none does
        (`SideRule.launch`). While `cross_gaps` is False no gap is crossed, whatever the rule says: a number that decides
        where the side move lands has no source."""
        if not self.params.cross_gaps:
            return None
        return SIDE_RULES[self.params.side_kind].launch(self, u, v)

    def _edge_cost(self, u: Node, v: Node, kind: EdgeKind) -> float | None:
        """Seconds for the move u -> v, or None when no ability can make it."""
        p = self.params
        dx = abs(v.minimap_position[0] - u.minimap_position[0])
        dy = abs(v.minimap_position[1] - u.minimap_position[1])
        if kind == EdgeKind.GAP:
            launch = self.gap_launch(u, v)
            if launch is None:
                return None
            sign = _sign(v.minimap_position[0] - u.minimap_position[0])
            landing = self.side_landing(self.terrain.platform_index(u), launch, sign)
            if landing is None:  # not from a launch a rule gave
                return None
            walked = abs(u.minimap_position[0] - launch) + abs(landing[0] - v.minimap_position[0])
            return walked / p.walk_px_per_s + p.side_time_s
        if kind == EdgeKind.WALK:
            sign = _sign(v.minimap_position[0] - u.minimap_position[0])
            platform = self.terrain.platform_index(u)
            to_end = False
            # T2R m1: a walk onto another platform stops on no end
            if sign != 0 and self.terrain.platform_index(v) == platform and self.is_stop_end(v, sign):
                # review m1: a teleport from `u` that would carry onto the next platform is not a stop on the end
                landing = self.side_landing(platform, u.minimap_position[0], sign)
                to_end = landing is not None and landing[1] == platform
            return horizontal_cost_s(dx, self.reach_h, p, to_end=to_end)
        if kind == EdgeKind.SLOPE:
            return dx / p.walk_px_per_s
        if kind == EdgeKind.UP:
            if dy > self.reach_v:
                return None  # the path graph looks at least VERTICAL_LINK_PX up for every class
            return p.up_time_s + dx / p.walk_px_per_s
        options = down_options(dy, bool(u.can_fall), self.down_px, p)  # H87: the teleport's cost when it reaches
        if "teleport" in options:
            return options["teleport"] + dx / p.walk_px_per_s
        if "drop" in options:
            return options["drop"] + dx / p.walk_px_per_s
        return None

    def _add_edge(self, u: Node, v: Node, kind: EdgeKind) -> None:
        cost = self._edge_cost(u, v, kind)
        if cost is not None:
            self.graph.add_edge(u, v, kind=kind, cost_s=cost)

    def _check_nodes(self, src: Node, dst: Node) -> str | None:
        for name, node in (("src", src), ("dst", dst)):
            if node not in self.graph:
                return f"{name} node {getattr(node, 'minimap_position', node)!r} is not in the route graph"
        return None

    def path(self, src: Node, dst: Node) -> Result[tuple[Node, ...], str]:
        """Minimum total `cost_s` path, including `src` and `dst`."""
        problem = self._check_nodes(src, dst)
        if problem is not None:
            return Failure(problem)
        try:
            return Success(tuple(nx.shortest_path(self.graph, src, dst, weight="cost_s")))
        except nx.NetworkXNoPath:
            return Failure(f"no path from {src.minimap_position} to {dst.minimap_position}")

    def cost_to(self, src: Node, dst: Node) -> Result[float, str]:
        """Total `cost_s` of the minimum-cost path from `src` to `dst`."""
        problem = self._check_nodes(src, dst)
        if problem is not None:
            return Failure(problem)
        try:
            return Success(float(nx.shortest_path_length(self.graph, src, dst, weight="cost_s")))
        except nx.NetworkXNoPath:
            return Failure(f"no path from {src.minimap_position} to {dst.minimap_position}")
