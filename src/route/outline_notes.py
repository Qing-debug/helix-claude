"""What a run tells the outline fill (`controller/outline.py`), which may not import `src.route` (OUTLINE spec 1), and
what it says about a filled map: the places the class can't reach (spec 2 F5), the start and refusal lines (spec 5) and,
at the start by the minimap picture and at the end by where she stood, a floor drawn too high or too low (spec 3)."""

import json
import math
from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass
from fractions import Fraction
from itertools import pairwise
from pathlib import Path
from statistics import median

import networkx as nx
import numpy as np

from src.classes.classes import CharacterClass
from src.classes.moves import UpKind
from src.controller.node import Node
from src.controller.outline import Completion, Pair, Pos, Reach, RowRule
from src.controller.outline_heights import ROPE_COLUMN_PX, HeightPoint, check_heights
from src.controller.rope_file import ON_ROPE_DX, RopeMark
from src.route.params import MovementParams
from src.route.planner import _offered
from src.route.route_graph import RouteGraph

# how `platform_notes` says how far up the class gets
_UP_WORDS = {UpKind.NONE: "she has no move up", UpKind.TELEPORT: "she teleports {} px up",
             UpKind.UP_JUMP: "she jumps {} px up"}
_FILL_KINDS = frozenset({"hole", "no_way"})  # the notes of the fill that can be why a way is missing
# the hint at the end of a run (spec 3): [first value], not measured
_HINT_MIN_READS = 5
_HINT_MIN_OFF_PX = 3  # the median of her reads; the walker places a read up to `attach_y_px` = 3 px off anyway
# `height_lines` names no floor narrower than this: the picture of a 15 px one was read wrong in 13 of 1,111 real pictures,
# that of the wider ones never [first value]
_HEIGHT_MIN_WIDE_PX = 24


def fill_numbers(params: MovementParams, character: CharacterClass) -> tuple[Reach, RowRule]:
    """The reach and the level rule of a run with `params`, for `MapleAgent(reach=..., row_rule=...)`. A vertical
    number that `params` leaves to the class is the class's. `RowRule.level_px` is the agent's own."""
    own = character.max_vertical_traversal_dist
    up = own if params.up_reach_px is None else params.up_reach_px
    down = own if params.down_teleport_px is None else params.down_teleport_px
    return Reach(up, down), RowRule(slope_px=params.slope_max_dy_px, slope_grade=params.slope_max_grade)


@dataclass(frozen=True)
class WayNote:
    """`kind`: "no_way" (a leg, spec 2 F5), "no_way_on" or "no_way_off" (a platform). `places`: the nearest pair of
    points between what is reached and what is not, left one first."""
    kind: str
    places: tuple[Pos, Pos]
    text: str


def _nearest(reached: Collection[Node], others: Collection[Node]) -> tuple[Node, Node]:
    """(the node of `reached`, the node of `others`) nearest to each other; ties go to the smaller places."""
    def rank(pair: tuple[Node, Node]) -> tuple[int, Pos, Pos]:
        a, b = (node.minimap_position for node in pair)
        return (a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2, a, b
    return min(((a, b) for a in reached for b in others), key=rank)


def _places(a: Node, b: Node) -> tuple[Pos, Pos]:
    first, second = sorted((a.minimap_position, b.minimap_position))
    return first, second


def _nearest_text(places: tuple[Pos, Pos]) -> str:
    (ax, ay), (bx, by) = places
    return (f"The nearest places are {places[0]} and {places[1]}: {abs(ax - bx)} px apart, {abs(ay - by)} px "
            "different in height. If there is a step or a ledge between them, outline it.")


def _onward(graph: nx.DiGraph, node: Node) -> set[Node]:
    return {node, *nx.descendants(graph, node)}


def _back(graph: nx.DiGraph, node: Node) -> set[Node]:
    return {node, *nx.ancestors(graph, node)}


def leg_notes(rg: RouteGraph, stops: Sequence[Node], legs: Sequence[tuple[int, int]],
              platforms: Sequence[Sequence[Node]], class_name: str) -> list[WayNote]:
    """Spec 2 F5: one note for each leg of `legs` (stop numbers from 0, as `check_legs` names them): the nearest places
    between what she reaches from the one stop and the platform of the next. Reached is by the links the planner may
    take."""
    graph = _offered(rg).graph
    notes: list[WayNote] = []
    for i, j in legs:
        reached = _onward(graph, stops[i])
        if stops[j] in reached:
            continue  # the graph has a way: the planner refused it for another reason, and no place names that
        wanted = next((platform for platform in platforms if stops[j] in platform), (stops[j],))
        places = _places(*_nearest(reached, [node for node in wanted if node not in reached]))
        notes.append(WayNote("no_way", places, f"No way from stop {i + 1} to stop {j + 1} for {class_name}. "
                             + _nearest_text(places)))
    return notes


def platform_notes(rg: RouteGraph, stops: Sequence[Node], platforms: Sequence[Sequence[Node]],
                   class_name: str) -> list[WayNote]:
    """Spec 2 F5: one note for each platform that no stop leads to, or that leads to no stop. A run is not refused for
    it."""
    graph = _offered(rg).graph
    from_stops = set().union(*(_onward(graph, stop) for stop in stops))
    to_stops = set().union(*(_back(graph, stop) for stop in stops))
    notes: list[WayNote] = []
    for platform in platforms:
        if from_stops.isdisjoint(platform):
            a, b = _nearest(from_stops, platform)
            places = _places(a, b)
            height = a.minimap_position[1] - b.minimap_position[1]  # y grows downward
            text = (f"{class_name} can't get onto this platform: it is {height} px above the nearest floor she can "
                    f"reach, and {_UP_WORDS[rg.params.up_kind].format(rg.reach_v)}." if height > rg.reach_v else
                    f"{class_name} can't get onto this platform. " + _nearest_text(places))
            notes.append(WayNote("no_way_on", places, text))
        elif to_stops.isdisjoint(platform):
            places = _places(*_nearest(to_stops, platform))
            notes.append(WayNote("no_way_off", places,
                                 f"{class_name} can't get from this platform back to a stop. " + _nearest_text(places)))
    return notes


def drawn_platforms(completion: Completion | None, drawn: Sequence[Node]) -> list[list[Node]]:
    """`Completion.platforms` as nodes: its numbers index `drawn`, the map file's nodes in file order. A map that was
    not filled has none."""
    return [] if completion is None else [[drawn[k] for k in members] for members in completion.platforms]


def open_line(open_pairs: Sequence[Pair], gaps_read: bool) -> str | None:
    """The line about the places without an answer (spec 5, "Start of a run"), or None when there are none.
    `gaps_read` False: the map's `# outline_gaps=` line could not be read."""
    if not open_pairs:
        return None
    if not gaps_read:
        return ("Helix can't read the \"# outline_gaps=\" line of this map, so this run takes every stretch without "
                "points as a gap. Open the map in the map editor: it says what is wrong with the line.")
    if len(open_pairs) == 1:
        a, b = open_pairs[0]
        asked, taken = f"between {a} and {b}", "it as a gap"
    else:
        asked = f"at {len(open_pairs)} places: " + ", ".join(f"{a} to {b}" for a, b in open_pairs)
        taken = "them as gaps"
    return (f"Helix does not know whether there is floor {asked}, so this run takes {taken}. Open the map in the map "
            "editor to answer.")


def start_lines(completion: Completion | None, gaps_read: bool, class_name: str) -> list[str]:
    """What a run says at its start about a filled map (spec 5, "Start of a run"): how many points were added for this
    run, then the places without an answer. Nothing for a map with neither, as one without an outline."""
    if completion is None:
        return []
    lines: list[str] = []
    if completion.added:
        count = len(completion.added)
        lines.append(f"Helix added {count} point{'' if count == 1 else 's'} to the map for {class_name}, for this run "
                     "only. Your map file is unchanged.")
    asked = open_line(completion.open_pairs, gaps_read)
    return lines if asked is None else [*lines, asked]


def height_lines(platforms: Sequence[Sequence[Node]], picture: np.ndarray, ropes: Sequence[RopeMark],
                 kept: Collection[Pos]) -> list[str]:
    """One line at the start of a run for each platform of the route graph that the minimap `picture` (RGB) shows 3 px or
    more higher or lower than the map draws it: she may stand where the walker finds no floor, which ends the run
    ("off_map"). Read by the map editor's own check, so the editor finds the same fault and mends it. Nothing when the
    picture does not look like this map, or for a platform with a point of `kept` (its height is the user's own choice)."""
    points = [[HeightPoint(x, y, y) for x, y in (node.minimap_position for node in platform)] for platform in platforms]
    lines: list[str] = []
    for platform, found in zip(points, check_heights(points, picture, (), ropes, kept).platforms):
        first, last = platform[0], platform[-1]
        if found.source is None or abs(found.change) < _HINT_MIN_OFF_PX or last.x - first.x < _HEIGHT_MIN_WIDE_PX:
            continue
        lines.append(f"This map draws the floor from {(first.x, first.y)} to {(last.x, last.y)} up to {abs(found.change)} px too "
                     f"{'high' if found.change > 0 else 'low'}: the minimap shows it {'lower' if found.change > 0 else 'higher'}. "
                     "Helix may lose the character there and end the run after a few seconds. To mend it, press F12, stay on "
                     "this map in the game and open the map in the map editor: it moves the points of that floor onto the "
                     "floor, or asks you first, and shows what else is missing. Then press Save and start again.")
    return lines


def _settled_reads(legs_path: Path) -> Iterator[tuple[int, int]]:
    """Her read after each move of a run (`settled` in `legs.jsonl`, before any snapping to a line), line by line. A
    read equal to the one before it counts once: a stuck character gives the same read dozens of times. A line that
    cannot be read is skipped, and a file that cannot be read gives nothing."""
    last = None
    try:
        with open(legs_path, encoding="utf-8") as file:
            for line in file:
                try:
                    found = (move["settled"] for move in json.loads(line)["moves"])
                    reads = [(x, y) for x, y in (read for read in found if read is not None)]
                except (ValueError, KeyError, TypeError):  # a torn last line, say
                    continue
                for read in reads:
                    if read != last:
                        last = read
                        yield read
    except (OSError, UnicodeDecodeError):
        return


def _below_line(platform: Sequence[Node], x: int, y: int) -> Fraction | None:
    """How far the read (x, y) lies below the platform's line (negative: above it), or None when x is not between the
    platform's first and last point."""
    found = [y - (ly + Fraction(ry - ly) * (x - lx) / (rx - lx))
             for (lx, ly), (rx, ry) in pairwise(node.minimap_position for node in platform)
             if rx != lx and lx <= x <= rx]
    return min(found, key=abs, default=None)


def standing_hints(legs_path: Path, platforms: Sequence[Sequence[Node]], ropes: Sequence[RopeMark],
                   band_px: int) -> list[str]:
    """Spec 3, "The hint at the end of a run": one line for each platform of the route graph on which she mostly stood
    3 px or more higher or lower than the map draws it. A read counts for a platform when it lies between its ends,
    within `band_px` of its line and of no other platform's, and outside the columns she reads at on a rope."""
    rope_columns = [mark.x + ON_ROPE_DX for mark in ropes]
    offsets: list[list[Fraction]] = [[] for _ in platforms]
    for x, y in _settled_reads(legs_path):
        if any(abs(x - column) <= ROPE_COLUMN_PX for column in rope_columns):
            continue
        near = [(i, below) for i, platform in enumerate(platforms)
                if (below := _below_line(platform, x, y)) is not None and abs(below) <= band_px]
        if len(near) == 1:
            i, below = near[0]
            offsets[i].append(below)
    lines: list[str] = []
    for platform, found in zip(platforms, offsets):
        if len(found) < _HINT_MIN_READS:
            continue
        below = median(found)
        if abs(below) < _HINT_MIN_OFF_PX:
            continue
        off = math.ceil(abs(below) - Fraction(1, 2))  # a half goes to the smaller number
        lines.append(f"On the floor from {platform[0].minimap_position} to {platform[-1].minimap_position} she stood "
                     f"{off} px {'lower' if below > 0 else 'higher'} than the map says. Open the map in the editor "
                     "and stand near both ends of that floor: Helix checks it there. If she stood on a floor that is not on "
                     "the map, outline it.")
    return lines


def refusal_lines(rg: RouteGraph, stops: Sequence[Node], legs: Sequence[tuple[int, int]],
                  platforms: Sequence[Sequence[Node]], completion: Completion | None, gaps_read: bool,
                  class_name: str) -> list[str]:
    """What follows the `check_legs` sentences of a refused run (spec 5, "Refusal"): F5's nearest places, the `hole`
    and `no_way` notes of this run's fill, then the open-question line."""
    lines = [note.text for note in leg_notes(rg, stops, legs, platforms, class_name)]
    if completion is not None:
        lines += [note.text for note in completion.notes if note.kind in _FILL_KINDS]
        asked = open_line(completion.open_pairs, gaps_read)
        lines += [] if asked is None else [asked]
    return lines
