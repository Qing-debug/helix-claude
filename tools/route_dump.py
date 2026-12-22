"""Everything the route planner answers on a map, as text, to prove that a change left it as it was (DES-B10, proof 3).

    python tools/route_dump.py MAP.csv [MAP.csv ...] --out DUMP.json

Run it from the repo root before a change and after it, with the same map arguments: the two JSON files, and the sha-256
printed per map, must be equal. It loads each map for Kanna through `session._load_route`, as a walk does, and writes
per map the platforms, the nodes with their predecessors, the edges with `repr(cost_s)`, the teleport links, the split
ends, the first move of every rotation leg, and `next_move` to every stop from every x between 22 px left of a
platform's first node and 22 px right of its last one (past an end: at the end node's height).

Nodes, edges and predecessors are in the graph's own order, because the path search reads both and order decides ties.
`teleport_links` and `split_ends` are sets and are sorted: a `Node`'s hash is its memory address, so the first one's own
order changes from process to process. No key, no board, no window. Exit 2 when a map does not load.
"""
import argparse
import hashlib
import json
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np
from returns.pipeline import is_successful

_REPO = Path(__file__).resolve().parents[1]
if str(_REPO) not in sys.path:
    sys.path.insert(0, str(_REPO))

from src.classes.classes import Kanna  # noqa: E402
from src.controller.node import Node  # noqa: E402
from src.route import session  # noqa: E402
from src.route.planner import _surface_ys, next_move  # noqa: E402
from src.route.route_graph import RouteGraph  # noqa: E402

PAST_END_PX = 22


def _answer(rg: RouteGraph, pos: tuple[int, int], stop: Node) -> list:
    """`next_move`'s answer in a form JSON keeps exactly: the kind, the direction, the walk, the cost, the next node."""
    asked = next_move(rg, pos, stop, np.random.default_rng(0))
    if not is_successful(asked):
        return [pos, stop.minimap_position, asked.failure()]
    decision = asked.unwrap()
    move = decision.move
    planned = None if move is None else [str(move.kind), str(move.direction), repr(move.walk_ms)]
    toward = None if decision.toward is None else decision.toward.minimap_position
    return [pos, stop.minimap_position, planned, repr(decision.cost_to_go_s), toward]


def dump_map(map_csv: Path) -> dict:
    """The dump of one map. Raises ValueError with the reason when it does not load."""
    loaded = session._load_route(map_csv, Kanna())
    if not is_successful(loaded):
        raise ValueError(loaded.failure())
    rg, stops, _ropes = loaded.unwrap()
    first_moves = [_answer(rg, a.minimap_position, b) for a, b in zip(stops, (*stops[1:], stops[0]))]
    moves = []
    for platform in rg.terrain.platforms:
        first_x, last_x = platform[0].minimap_position[0], platform[-1].minimap_position[0]
        for x in range(first_x - PAST_END_PX, last_x + PAST_END_PX + 1):
            for y in _surface_ys(platform, min(max(x, first_x), last_x)):
                moves += [_answer(rg, (x, round(y)), stop) for stop in stops]
    return {
        "platforms": [[n.minimap_position for n in platform] for platform in rg.terrain.platforms],
        "nodes": [[n.minimap_position, [p.minimap_position for p in rg.graph.pred[n]]] for n in rg.graph.nodes],
        "edges": [[u.minimap_position, v.minimap_position, str(e["kind"]), repr(e["cost_s"])]
                  for u, v, e in rg.graph.edges(data=True)],
        "teleport_links": sorted([u.minimap_position, v.minimap_position] for u, v in rg.teleport_links),
        "split_ends": sorted(rg.split_ends),
        "first_moves": first_moves,
        "moves": moves,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Dump the route graph and the planner's answers for each map.")
    parser.add_argument("maps", nargs="+", type=Path, metavar="MAP.csv")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    lines = []
    for map_csv in args.maps:
        try:
            text = json.dumps(dump_map(map_csv), separators=(",", ":"))
        except ValueError as error:
            print(f"error: {error}", file=sys.stderr)
            return 2
        lines.append(f"{json.dumps(map_csv.as_posix())}: {text}")
        print(f"{hashlib.sha256(text.encode()).hexdigest()}  {map_csv.as_posix()}")
    args.out.write_text("{\n" + ",\n".join(lines) + "\n}\n", encoding="utf-8", newline="\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
