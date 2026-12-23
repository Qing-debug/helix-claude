"""What a sideways move does, one rule per `SideKind` (DES-B10 2.4): where it lands, from where it crosses a gap, what a
stretch of floor costs with it, and which gaps it links that no edge of the map crosses. `RouteGraph` asks the rule of
`params.side_kind`; planner, preview and tests ask the graph. Rules have no state, and find their kind by table, never with
`is`: a kind read from a log is a plain string."""

from collections.abc import Mapping
from typing import TYPE_CHECKING, Protocol

from src.classes.moves import SideKind
from src.controller.node import Node
from src.route.params import MovementParams

if TYPE_CHECKING:  # route_graph imports this module
    from src.route.route_graph import EdgeKind, RouteGraph

    Typed = list[tuple[Node, Node, EdgeKind]]


def _sign(dx: int) -> int:
    return (dx > 0) - (dx < 0)


class SideRule(Protocol):
    def landing(self, rg: "RouteGraph", platform: int, px: int, sign: int) -> tuple[int, int] | None:
        """`(x, platform index)` where one move from `px` on `platform` toward `sign` stops; None when it is not to be made
        from there."""
        ...

    def launch(self, rg: "RouteGraph", u: Node, v: Node) -> int | None:
        """The x on `u`'s platform to move from so that `landing` is on `v`'s platform, or None when none does."""
        ...

    def cost_s(self, dx_px: float, reach_h: int, p: MovementParams, *, to_end: bool) -> float:
        """Seconds for `dx_px` along a platform."""
        ...

    def links(self, rg: "RouteGraph", typed: "Typed") -> list[tuple[Node, Node]]:
        """(end node, near node of the platform it lands on) for each gap no edge in `typed` crosses. Not priced."""
        ...


class NoSideRule:
    """A class with no side move: it walks, and a gap is no way."""

    def landing(self, rg: "RouteGraph", platform: int, px: int, sign: int) -> None:
        return None

    def launch(self, rg: "RouteGraph", u: Node, v: Node) -> None:
        return None

    def cost_s(self, dx_px: float, reach_h: int, p: MovementParams, *, to_end: bool) -> float:
        return abs(dx_px) / p.walk_px_per_s

    def links(self, rg: "RouteGraph", typed: "Typed") -> list[tuple[Node, Node]]:
        return []


class TeleportRule:
    def landing(self, rg: "RouteGraph", platform: int, px: int, sign: int) -> tuple[int, int]:
        """`(x, platform index)` where a sideways teleport from `px` on `platform` toward `sign` (+1 right, -1 left)
        stops (Hong, QB282): it goes the full reach, unless the end of the platform toward `sign` is a stop
        (`is_stop_end`) that the full reach passes. Then it stops at that end, or, when another platform starts within
        the reach in that direction and within `side_teleport_land_dy_px` of the end's height, it lands on that
        platform (the full reach, clamped into that platform's span); with several the nearest to `px` wins, a tie goes
        to the lower platform index. A much lower platform does not count: the teleport stops at the edge."""
        nodes = rg.terrain.platforms[platform]
        end = nodes[-1] if sign > 0 else nodes[0]
        end_x, end_y = end.minimap_position
        full = px + sign * rg.reach_h
        if not rg.is_stop_end(end, sign) or sign * (full - end_x) <= 0:
            return full, platform
        best: tuple[int, int] | None = None  # (distance from px, platform index)
        for index, other in enumerate(rg.terrain.platforms):
            if index == platform:
                continue
            near_x, near_y = (other[0] if sign > 0 else other[-1]).minimap_position
            distance = sign * (near_x - px)
            if (
                sign * (near_x - end_x) > 0
                and 0 < distance <= rg.reach_h
                and abs(near_y - end_y) <= rg.params.side_teleport_land_dy_px
                and (best is None or distance < best[0])
            ):
                best = (distance, index)
        if best is None:
            return end_x, platform
        landing = rg.terrain.platforms[best[1]]
        return min(max(full, landing[0].minimap_position[0]), landing[-1].minimap_position[0]), best[1]

    def launch(self, rg: "RouteGraph", u: Node, v: Node) -> int | None:
        """The x on `u`'s platform to teleport from so that the teleport lands on `v`'s platform, or None when none does.

        This is the one place where the launch-point question (WALKFIX169-D1, QB284) is answered: Hong's option A2
        (walkfix170-1, "A with a margin: line up 3 px nearer the gap, so the teleport lands on the node or up to 5 px
        past it"). The launch is `v.x - sign * (reach_h - margin)`, with margin = `arrive_px` (the planner counts the
        character lined up within it) + `reach_h` - `shortest_side_teleport_px` (the shortest recorded teleport),
        3 px for Kanna (WALKFIX172-D1). The target is clamped into `u`'s platform.

        The gap cap (Hong's anymap182-2, H112: "Offer a gap only when an 18 px teleport crosses it from anywhere counted
        as lined up"): None when, from the far edge of the lined-up range (`arrive_px` short of the target), the
        shortest recorded teleport would not reach the start of `v`'s platform (its near node, not `v`, which may lie
        deeper in that platform). For an unclamped target that always reaches, so only a gap of more than
        `shortest_side_teleport_px - arrive_px` (16 px for Kanna) between the end of `u`'s platform and the start of
        `v`'s loses its launch, and with it its GAP edge (`_edge_cost`). Otherwise the target is checked with
        `side_landing`."""
        sign = _sign(v.minimap_position[0] - u.minimap_position[0])
        platform = rg.terrain.platform_index(u)
        nodes = rg.terrain.platforms[platform]
        first_x, last_x = nodes[0].minimap_position[0], nodes[-1].minimap_position[0]
        margin = rg.params.arrive_px + rg.reach_h - rg.params.shortest_side_teleport_px
        target = v.minimap_position[0] - sign * (rg.reach_h - margin)  # A2
        target = min(max(target, first_x), last_x)
        far = rg.terrain.platforms[rg.terrain.platform_index(v)]
        near_x = (far[0] if sign > 0 else far[-1]).minimap_position[0]
        if sign * (near_x - (target - sign * rg.params.arrive_px)) > rg.params.shortest_side_teleport_px:
            return None  # the gap cap (H112)
        if self.landing(rg, platform, target, sign)[1] == rg.terrain.platform_index(v):
            return target
        return None

    def cost_s(self, dx_px: float, reach_h: int, p: MovementParams, *, to_end: bool) -> float:
        """Seconds to cover `dx_px` horizontally, hop by hop as the planner's `_run` moves: a distance under
        `walk_under_px` (QB266) is walked; otherwise one teleport is taken when it plus the walk of what is left beats
        walking all of it, and the rule applies again from where it lands. A teleport that overshoots is walked back from,
        never preferred to walking a short distance, so there is no "overshoot and walk back" option below the limit.

        `to_end` (QB282): the run ends on a platform end that stops a teleport, so the last hop, when what is left is
        within `reach_h`, is a teleport that stops there, even under `walk_under_px`. Callers pass `to_end` only when a
        teleport from the start x stops on the own platform (`RouteGraph.side_landing`), which is exact for a single hop
        (`dx_px <= reach_h`); for a longer run, whether the last hop would carry over is not priced (the planner's move
        choice is exact, the graph cost stays a heuristic, as it always was across a walk run).

        The price is of one edge, so it cannot see the run the planner decides over (`planner._walk_run_end`, T1R m2):
        two 15 px WALK edges in a row cost 2 x 1.20 s here, while the planner teleports once and walks the rest of the 30 px
        (0.55 s + 0.88 s, 1.43 s). The same edge would have to cost 1.20 s as a run of one and about 0.72 s in a run of two,
        so no price of the edge matches both; the cost of a run of walk edges can be above or below what the planner plays
        (above for edges under `walk_under_px`; below for e.g. two 17 px edges: 1.42 s here, 1.75 s played)."""
        d, total = abs(dx_px), 0.0
        v, t = p.walk_px_per_s, p.side_time_s
        while d > 0:
            if to_end and d <= reach_h:
                total += t
                d = 0.0
                break
            if d >= p.walk_under_px and t + abs(d - reach_h) / v < d / v:
                total += t
                d = abs(d - reach_h)
            else:
                break
        return total + d / v

    def links(self, rg: "RouteGraph", typed: "Typed") -> list[tuple[Node, Node]]:
        """The teleport links (Hong's anymap182-1, H111: "Add teleport links in the walker's own route step, using your
        4 px rule"), in the order found.

        From every platform end that stops a sideways teleport (`is_stop_end`: marked, or an end of a gap), the teleport
        from that end lands where `side_landing` says; when that is another platform and no edge in `typed` goes from
        the end node to a node of it, the link is `(end node, that platform's near node)`, a GAP edge to the caller, and
        both its ends become split ends. Passes repeat until one adds nothing, so the far platform's facing end, a stop
        now, gets the link back by the same rule (ANYMAP194-D3, as re-review N1 does for a gap with one marked side).
        Nothing is priced here: a link the gap cap (H112) leaves with no launch is still returned."""
        links: list[tuple[Node, Node]] = []
        split_ends = set(rg.split_ends)
        linked = {(u, rg.terrain.platform_index(v)) for u, v, _ in typed}
        added = True
        while added:
            added = False
            ends = rg.with_split_ends(frozenset(split_ends))
            for p, platform in enumerate(rg.terrain.platforms):
                for sign in (+1, -1):
                    end = platform[-1] if sign > 0 else platform[0]
                    if not ends.is_stop_end(end, sign):
                        continue
                    q = self.landing(ends, p, end.minimap_position[0], sign)[1]
                    if q == p or (end, q) in linked:
                        continue
                    links.append((end, rg.terrain.platforms[q][0 if sign > 0 else -1]))
                    linked.add((end, q))
                    split_ends.update({(p, sign), (q, -sign)})
                    added = True
        return links


SIDE_RULES: Mapping[SideKind, SideRule] = {SideKind.NONE: NoSideRule(), SideKind.TELEPORT: TeleportRule()}
