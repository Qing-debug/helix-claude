"""Whether a class can walk every leg of a rotation, asked before a run starts (DES-B10 2.5).

`check_legs` names the legs without a way: a run (`session.py`) refuses such a map, the farm validator (B8) turns each
into a problem of the farm file. `numbers_used` names the numbers of the class's `MoveSet` that the legs rest on: with
`src.classes.moves.unsourced` it tells an unattended run (B6b) whether it would rest on a number nobody has measured.

Pure: nothing is printed, changed or drawn. `stops` are nodes of `rg`, in the order of the rotation. Ropes are never a
way (H91), and `rg` knows none.
"""

from collections.abc import Iterator, Sequence
from dataclasses import dataclass

import numpy as np
from returns.pipeline import is_successful

from src.classes.moves import NUMBER_NAMES, SideKind
from src.controller.node import Node
from src.route.planner import _offered, next_move
from src.route.route_graph import EdgeKind, RouteGraph, down_options

_SIDE_NUMBERS = frozenset(name for name in NUMBER_NAMES if name.startswith("side."))
_UP_NUMBERS = frozenset(name for name in NUMBER_NAMES if name.startswith("up."))


@dataclass(frozen=True)
class NoPath:
    from_stop: int  # stops from 0, in the order of the map CSV
    to_stop: int
    text: str       # a sentence for the user; it counts the stops from 1, as the app does


def _legs(stops: Sequence[Node]) -> Iterator[tuple[int, int]]:
    """The two stop numbers of every leg, the one from the last stop back to the first included."""
    return ((i, (i + 1) % len(stops)) for i in range(len(stops)))


def check_legs(rg: RouteGraph, stops: Sequence[Node], class_name: str) -> list[NoPath]:
    """The legs without a way, in the order of the rotation; empty = she can walk all of it. It asks the planner from
    each stop's place, not `rg`: the planner leaves out an up or down link that it has no place to launch from."""
    why = "" if rg.params.cross_gaps else " (gaps are not crossed until its side move is measured)"
    found: list[NoPath] = []
    for i, j in _legs(stops):
        a, b = stops[i].minimap_position, stops[j].minimap_position
        # `next_move` draws nothing (H87); a generator of its own keeps the run's streams out of this anyway
        if not is_successful(next_move(rg, a, stops[j], np.random.default_rng(0))):
            found.append(NoPath(
                i, j, f"{class_name} cannot get from stop {i + 1} at {a} to stop {j + 1} at {b} on this map{why}"))
    return found


def numbers_used(rg: RouteGraph, stops: Sequence[Node]) -> frozenset[str]:
    """The names (`NUMBER_NAMES`) of the numbers the planned ways of the legs rest on. A leg without a way adds nothing:
    `check_legs` refuses it before anyone asks this."""
    p = rg.params
    ways = _offered(rg)
    used = {"walk_px_per_s"}
    for i, j in _legs(stops):
        for u, v, kind in _steps(ways, stops[i], stops[j]):
            if kind in (EdgeKind.UP, EdgeKind.DOWN) and p.side_kind != SideKind.NONE and (
                    u.minimap_position[0] != v.minimap_position[0]):
                # she lines up for the move, or goes on from where it lands: a side move when a marked end stops it there
                # (`planner._run`, rule 1). Any px counts, because she stands up to `arrive_px` beside a stop
                used |= _SIDE_NUMBERS
            if kind == EdgeKind.UP:
                used |= _UP_NUMBERS
            elif kind == EdgeKind.DOWN:
                dy = abs(v.minimap_position[1] - u.minimap_position[1])
                if "teleport" in down_options(dy, bool(u.can_fall), rg.down_px, p):
                    used.add("down_teleport_px")
            elif kind in (EdgeKind.WALK, EdgeKind.GAP) and p.side_kind != SideKind.NONE:
                used |= _SIDE_NUMBERS  # she makes side moves along a platform too
    return frozenset(used)


def _steps(rg: RouteGraph, a: Node, b: Node) -> list[tuple[Node, Node, EdgeKind]]:
    path = rg.path(a, b).value_or(())
    return [(u, v, rg.graph.edges[u, v]["kind"]) for u, v in zip(path, path[1:])]
