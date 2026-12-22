"""The draft of a map (DES-B8 §2.4): what an agent writes by hand from a picture of the minimap, and what follows from it:
the map's nodes, the surfaces left without one, and the monsters' spawn points near each stop. Pure but for `load_draft`.

All lengths are minimap px. A surface's `points` are its node line (the ground row - 3), sorted by x, in the form of the
route simulator's ground file, so that file is written from the draft as it stands. The row of a surface at an x is that
line rounded to a whole px; a position lies on a surface when its y is that row. Ropes are not read here: the caller says
with `blocked(x, y)` where no node may be.

`draft.json`: {"stem", "minimap_size": [W, H], "surfaces": [{"name", "points": [[x, y], ...], "droppable", "spawns",
"seen", "node_xs"}], "ropes": [[x, top_y, bottom_y], ...], "portals": [[x, y], ...], "stops": [[x, y], ...]}. `spawns`
is null when nobody counted; `node_xs` may be absent and then means null; every other key is required."""
import json
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise
from pathlib import Path
from typing import TypeGuard, cast

from returns.result import Failure, Result, Success

from src.farm.plan import BLUE_NODE, MAX_LISTED_PROBLEMS

ORANGE_NODE = "orange_node"  # map_format.ORANGE_NODE (a test compares them)
END_INSET_PX = 2             # an end node sits this far inside its surface
SPAWN_EVERY_PX = 11          # a surface nobody counted has one spawn point per this many px of its length [first value]
WALK_RISE_PX = 6             # a walk link climbs at most this many rows (MovementParams.slope_max_dy_px; a test compares)
SEEN = ("trace", "picture", "both")


@dataclass(frozen=True)
class Surface:
    name: str
    points: tuple[tuple[int, int], ...]   # the node line, x strictly increasing
    droppable: bool
    spawns: int | None                    # the most monsters seen on it at once; None = not counted
    seen: str                             # one of SEEN
    node_xs: tuple[int, ...] | None = None   # None = by the rule of nodes_for; () = no node but its stops


@dataclass(frozen=True)
class MapDraft:
    stem: str                                     # the map's file name without ".csv"
    minimap_size: tuple[int, int]
    surfaces: tuple[Surface, ...]
    ropes: tuple[tuple[int, int, int], ...]       # (x as drawn, top_y, bottom_y)
    portals: tuple[tuple[int, int], ...]
    stops: tuple[tuple[int, int], ...]            # in the order of the rotation


@dataclass(frozen=True)
class DraftNode:
    """A row of the map CSV to be; `fall_dist_exceeds_vertical_tp` is always false for it."""
    nodetype: str                  # BLUE_NODE (a stop) or ORANGE_NODE
    pos: tuple[int, int]
    can_fall: bool
    is_left_platform_edge: bool
    is_right_platform_edge: bool


def nodes_for(draft: MapDraft, spacing_px: int, blocked: Callable[[int, int], bool]) -> Result[list[DraftNode], str]:
    """The stops as blue nodes in their order, then every surface's other nodes from left to right (the order matters:
    `PathGraph` breaks a tie by it). A surface gets a node 2 px inside each end, moved inwards past blocked places (one
    under 5 px wide gets every free x it has), and between neighbours more than `spacing_px` or `WALK_RISE_PX` rows apart
    more nodes, each at the largest free x within both of the one before; a stretch with none stays a gap (`open_gaps`). A surface with
    `node_xs` gets its nodes exactly there and at its stops. The outermost node of a surface, stop or not, carries its
    edge mark. A stop on no surface, a blocked stop or `node_xs` entry, and two nodes at one place are a Failure that
    lists them all."""
    problems: list[str] = []
    for number, pos in enumerate(draft.stops, start=1):
        if draft.stops.index(pos) < number - 1:
            problems.append(f"stop {number} at {pos} is the same place as stop {draft.stops.index(pos) + 1}")
        elif not any(_lies_on(surface, pos) for surface in draft.surfaces):
            problems.append(f"stop {number} at {pos} lies on no surface")
        elif blocked(*pos):
            problems.append(f"stop {number} at {pos} is too near a rope")
    xs_of = [_node_xs(surface, [x for x, y in draft.stops if _lies_on(surface, (x, y))], spacing_px, blocked, problems)
             for surface in draft.surfaces]
    if problems:
        return _refused("The draft gives no nodes", problems)

    stops = set(draft.stops)
    others: dict[tuple[int, int], str] = {}   # position -> surface name, in the order the nodes are written
    can_fall: dict[tuple[int, int], bool] = {}
    left: set[tuple[int, int]] = set()
    right: set[tuple[int, int]] = set()
    for surface, xs in zip(draft.surfaces, xs_of, strict=True):
        places = [(x, cast(int, _row(surface, x))) for x in xs]
        for pos in places:
            can_fall.setdefault(pos, surface.droppable)
            if pos in others:
                problems.append(f'surfaces "{others[pos]}" and "{surface.name}" both have a node at {pos}')
            elif pos not in stops:
                others[pos] = surface.name
        left.update(places[:1])
        right.update(places[-1:])
    if problems:
        return _refused("The draft gives no nodes", problems)

    typed = [(BLUE_NODE, pos) for pos in draft.stops] + [(ORANGE_NODE, pos) for pos in others]
    return Success([DraftNode(nodetype, pos, can_fall[pos], pos in left, pos in right) for nodetype, pos in typed])


def coverage_gaps(draft: MapDraft, nodes: Sequence[DraftNode]) -> list[str]:
    """The names of the surfaces without a node: a character who lands there is off the map."""
    return [surface.name for surface in draft.surfaces if not any(_lies_on(surface, node.pos) for node in nodes)]


def open_gaps(draft: MapDraft, nodes: Sequence[DraftNode], spacing_px: int) -> list[tuple[str, int, int]]:
    """(surface name, x, x) of every two neighbouring nodes of a surface more than `spacing_px` or `WALK_RISE_PX` rows
    apart, where the path graph may not link them. The simulator decides whether the route still works."""
    gaps: list[tuple[str, int, int]] = []
    for surface in draft.surfaces:
        xs = sorted(node.pos[0] for node in nodes if _lies_on(surface, node.pos))
        gaps += [(surface.name, a, b) for a, b in pairwise(xs) if b - a > spacing_px or _steep(surface, a, b)]
    return gaps


def spawn_count(surface: Surface) -> int:
    """The counted spawns, else one per `SPAWN_EVERY_PX` of the surface's length, rounded."""
    if surface.spawns is not None:
        return surface.spawns
    return round((surface.points[-1][0] - surface.points[0][0]) / SPAWN_EVERY_PX)


def spawn_points_for(draft: MapDraft, reach_px: float) -> tuple[int, ...]:
    """One number per stop: the spawns of its surface within `reach_px` to either side, the spawns taken as evenly
    spread and each given to the nearest stop only (the first of two equally near ones)."""
    home = [next((surface for surface in draft.surfaces if _lies_on(surface, pos)), None) for pos in draft.stops]
    counts = [0] * len(draft.stops)
    for surface in draft.surfaces:
        first, last, spawns = surface.points[0][0], surface.points[-1][0], spawn_count(surface)
        for i in range(spawns):
            at = first + (i + 0.5) * (last - first) / spawns
            near = [(abs(x - at), index) for index, (x, _) in enumerate(draft.stops)
                    if home[index] is surface and abs(x - at) <= reach_px]
            if near:
                counts[min(near)[1]] += 1
    return tuple(counts)


class _KeyTwice(Exception):
    """A key written twice in one object of a draft file."""


def _each_key_once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise _KeyTwice(key)
        data[key] = value
    return data


def load_draft(path: Path) -> Result[MapDraft, str]:
    """The `draft.json` at `path`, checked whole: a Failure names the file and lists what is wrong in it."""
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_each_key_once)
    except OSError as error:
        return Failure(f"{path} could not be read: {error.strerror or error}")
    except _KeyTwice as error:
        return Failure(f'{path} cannot be used: the key "{error}" is written twice')
    except (ValueError, RecursionError) as error:   # not UTF-8, not JSON, or nested too deep
        return Failure(f"{path} is not JSON: {error}")
    if not isinstance(data, dict):
        return Failure(f"{path} is not a JSON object")
    problems: list[str] = []
    _check_draft(data, problems)
    if problems:
        return _refused(f"{path} cannot be used", problems)
    surfaces = tuple(Surface(entry["name"], _tuples(entry["points"]), entry["droppable"], entry["spawns"],
                             entry["seen"], None if entry.get("node_xs") is None else tuple(entry["node_xs"]))
                     for entry in data["surfaces"])
    width, height = data["minimap_size"]
    return Success(MapDraft(data["stem"], (width, height), surfaces, _tuples(data["ropes"]), _tuples(data["portals"]),
                            _tuples(data["stops"])))


# --- nodes ----------------------------------------------------------------------------------------------------------

def _row(surface: Surface, x: int) -> int | None:
    """The node row of the surface at x; None off it."""
    if not surface.points[0][0] <= x <= surface.points[-1][0]:
        return None
    (x0, y0), (x1, y1) = next(pair for pair in pairwise(surface.points) if x <= pair[1][0])
    return round(y0 + (y1 - y0) * (x - x0) / (x1 - x0))


def _steep(surface: Surface, a: int, b: int) -> bool:
    """Too many rows between the surface at x `a` and at x `b` (both on it) for a walk link."""
    return abs(cast(int, _row(surface, b)) - cast(int, _row(surface, a))) > WALK_RISE_PX


def _lies_on(surface: Surface, pos: tuple[int, int]) -> bool:
    return _row(surface, pos[0]) == pos[1]


def _node_xs(surface: Surface, stop_xs: Sequence[int], spacing_px: int, blocked: Callable[[int, int], bool],
             problems: list[str]) -> list[int]:
    """The x of every node of one surface, its stops included, sorted."""
    first, last = surface.points[0][0], surface.points[-1][0]

    def free(x: int) -> bool:
        row = _row(surface, x)
        return row is not None and not blocked(x, row)

    if surface.node_xs is not None:
        for x in sorted(surface.node_xs):
            if not first <= x <= last:
                problems.append(f'surface "{surface.name}": node_xs x {x} is not on it (x {first} to {last})')
            elif not free(x):
                problems.append(f'surface "{surface.name}": node_xs x {x} is too near a rope')
        return sorted({*surface.node_xs, *stop_xs})

    narrow = last - first < 2 * END_INSET_PX   # no place lies that far inside both ends
    inset = 0 if narrow else END_INSET_PX
    ends = [x for x in range(first + inset, last - inset + 1) if free(x)]
    if not narrow:
        ends = ends[:1] + ends[-1:]
    xs = sorted({*ends, *stop_xs})
    i = 0
    while i < len(xs) - 1:
        left, right = xs[i], xs[i + 1]
        if right - left > spacing_px or _steep(surface, left, right):
            # with no free x within the spacing that stretch stays a gap, and the nodes go on from the first one beyond
            within = range(min(left + spacing_px, right - 1), left, -1)
            new = next((x for x in within if free(x) and not _steep(surface, left, x)), None)
            if new is None:
                new = next((x for x in range(left + 1, right) if free(x)), None)
            if new is not None:
                xs.insert(i + 1, new)
        i += 1
    return xs


# --- the checks of a draft file -------------------------------------------------------------------------------------

def _is_whole(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_whole_list(value: object, count: int) -> TypeGuard[list[int]]:
    return isinstance(value, list) and len(value) == count and all(_is_whole(item) for item in value)


def _is_point(value: object, size: tuple[int, int]) -> TypeGuard[list[int]]:
    return _is_whole_list(value, 2) and 0 <= value[0] < size[0] and 0 <= value[1] < size[1]


def _is_points(value: object, size: tuple[int, int]) -> TypeGuard[list[list[int]]]:
    return isinstance(value, list) and all(_is_point(item, size) for item in value)


def _is_line(value: object, size: tuple[int, int]) -> bool:
    return _is_points(value, size) and len(value) >= 2 and all(a[0] < b[0] for a, b in pairwise(value))


def _is_rope(value: object, size: tuple[int, int]) -> bool:
    return _is_whole_list(value, 3) and 0 <= value[0] < size[0] and 0 <= value[1] < value[2] < size[1]


def _is_xs(value: object) -> bool:
    return value is None or (isinstance(value, list) and all(_is_whole(x) for x in value)
                             and len(set(value)) == len(value))


def _tuples[T](items: Sequence[Sequence[T]]) -> tuple[tuple[T, ...], ...]:
    return tuple(tuple(item) for item in items)


# key: its check and the rule in words
_Rules = Mapping[str, tuple[Callable[[object], bool], str]]


def _check_keys(data: Mapping[str, object], rules: _Rules, optional: tuple[str, ...], where: str,
                problems: list[str]) -> None:
    problems.extend(f'{where}unknown key "{key}"' for key in data if key not in rules)
    for key, (good, rule) in rules.items():
        if key not in data:
            if key not in optional:
                problems.append(f'{where}"{key}" is missing')
        elif not good(data[key]):
            problems.append(f"{where}{key} must be {rule}, not {json.dumps(data[key])[:60]}")


def _check_draft(data: Mapping[str, object], problems: list[str]) -> None:
    given = data.get("minimap_size")
    size, sized = (10**9, 10**9), False   # a bad size is told once, not for every position
    if _is_whole_list(given, 2) and min(given) > 0:
        size, sized = (given[0], given[1]), True
    in_it = "inside the minimap"
    _check_keys(data, {
        "stem": (lambda v: isinstance(v, str) and v not in ("", ".", "..") and not {"/", "\\"} & set(v),
                 "a file name without a folder"),
        "minimap_size": (lambda v: sized, "two whole numbers above 0, like [162, 61]"),
        "surfaces": (lambda v: isinstance(v, list) and len(v) > 0, "a list of at least one surface"),
        "ropes": (lambda v: isinstance(v, list) and all(_is_rope(item, size) for item in v),
                  f"a list of [x, top_y, bottom_y] {in_it}, top above bottom"),
        "portals": (lambda v: _is_points(v, size), f"a list of positions {in_it}"),
        "stops": (lambda v: _is_points(v, size), f"a list of positions {in_it}"),
    }, (), "", problems)
    surfaces = data.get("surfaces")
    names: set[str] = set()
    for number, entry in enumerate(surfaces if isinstance(surfaces, list) else [], start=1):
        if not isinstance(entry, dict):
            problems.append(f"surface {number} is not an object")
            continue
        name = entry.get("name")
        where = f'surface "{name}": ' if isinstance(name, str) and name else f"surface {number}: "
        _check_keys(entry, {
            "name": (lambda v: isinstance(v, str) and v != "", "a text"),
            "points": (lambda v: _is_line(v, size), f"at least two positions {in_it}, from left to right"),
            "droppable": (lambda v: isinstance(v, bool), "true or false"),
            "spawns": (lambda v: v is None or (_is_whole(v) and v >= 0), "a whole number of 0 or more, or null"),
            "seen": (lambda v: v in SEEN, '"trace", "picture" or "both"'),
            "node_xs": (_is_xs, "a list of x without a repeat, or null"),
        }, ("node_xs",), where, problems)
        if isinstance(name, str):
            if name in names:
                problems.append(f'two surfaces are named "{name}"')
            names.add(name)


def _refused(subject: str, problems: Sequence[str]) -> Failure[str]:
    lines = [f"{subject}:"] + [f"  - {problem}" for problem in problems[:MAX_LISTED_PROBLEMS]]
    if len(problems) > MAX_LISTED_PROBLEMS:
        lines.append(f"  - ... and {len(problems) - MAX_LISTED_PROBLEMS} more")
    return Failure("\n".join(lines))
