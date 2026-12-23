"""What a run tells the outline fill (`controller/outline.py`), which may not import `src.route` (OUTLINE spec 1), and
what it says about a filled map: the places the class can't reach (spec 2 F5) and the refusal text (spec 5)."""

from collections.abc import Collection, Sequence
from dataclasses import dataclass

import networkx as nx

from src.classes.classes import CharacterClass
from src.classes.moves import UpKind
from src.controller.node import Node
from src.controller.outline import Completion, Pair, Pos, Reach, RowRule
from src.route.params import MovementParams
from src.route.planner import _offered
from src.route.route_graph import RouteGraph

# how `platform_notes` says how far up the class gets
_UP_WORDS = {UpKind.NONE: "she has no move up", UpKind.TELEPORT: "she teleports {} px up",
             UpKind.UP_JUMP: "she jumps {} px up"}
_FILL_KINDS = frozenset({"hole", "no_way"})  # the notes of the fill that can be why a way is missing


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
