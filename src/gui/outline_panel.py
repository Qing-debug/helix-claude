"""The outlined platforms in the map editor (OUTLINE spec 5, H213): what Helix makes of the points for the chosen class,
drawn on the minimap, and the panel `Check of the outline` that asks whether there is floor between two points (Q1) and
whether a platform belongs onto another floor, by the minimap picture or by where the character stood (Q2, spec 3).

The top half is pure. The answers about floors are kept as pairs of `EditorNode.local_id` (`state.gaps`, answered "gap", and
`state.still_open`, open in spite of the end marks), so an answer moves with its points. `settledOutline` turns them into
the positions the file holds and does what a save does to them; the preview and the save both go through it, so they agree.

`OutlineCheck` is the Tk half. `MapEditor` owns it, builds the preview graph for it and calls `schedule` after every
edit."""

import time
import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import networkx as nx
import numpy as np
from returns.pipeline import is_successful

from src.classes.table import class_data_of
from src.controller.controller import MapleAgent
from src.controller.map_csv import EditorNode
from src.controller.map_format import BLUE_NODE, ORANGE_NODE, WALK_LINK_PX, ordered_local_ids
from src.controller.node import Node
from src.controller.outline import (Completion, OutlineNode, Pair, Pos, Reach, RowRule, bare, complete, find_rows, floor_points,
                                    is_pair, mark_gap)
from src.controller.outline_heights import (MAX_CHANGE_PX, STAY_BESIDE_PX, Action, HeightCheck, HeightPoint, PlatformHeights,
                                            Source, check_heights, find_stays)
from src.controller.rope_file import near_rope_end
from src.gui.minimap_lost import read_minimap
from src.route.character import CharacterLocator
from src.route.leg_check import check_legs
from src.route.outline_notes import drawn_platforms, fill_numbers, leg_notes, platform_notes
from src.route.params import params_of
from src.route.position import foot_from_dot
from src.route.route_graph import RouteGraph

if TYPE_CHECKING:
    from src.gui.map_editor import MapEditor, MapEditorState

IdPair = tuple[int, int]  # two `EditorNode.local_id`s, in any order
PlatformKey = tuple[tuple[int, Pos], ...]  # the points of a platform, left to right: `local_id` and where it stands


# --- the points and the answers -------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Outline:
    """The editor's points in the order the file holds them, `nodes[k]` for `ids[k]`, and the answers that still stand, as
    positions with the left point first. `marked`: the answered gaps that became end marks on the way."""
    ids: tuple[int, ...]
    nodes: tuple[OutlineNode, ...]
    gaps: frozenset[Pair]
    still_open: frozenset[Pair]
    marked: tuple[Pair, ...] = ()

    def idsOf(self, pair: Pair) -> IdPair:
        """The points of `pair`; of two at one place the first, as in the fill."""
        places = [node.pos for node in self.nodes]
        return self.ids[places.index(pair[0])], self.ids[places.index(pair[1])]


def drawnOutline(state: "MapEditorState", rule: RowRule) -> Outline:
    """The points as they are drawn. An answer counts while both its points are there and next to each other."""
    ids = tuple(ordered_local_ids(state.nodes, state.rotation_order))
    drawn = [state.nodes[local_id] for local_id in ids]
    nodes = tuple(OutlineNode(node.pos, node.can_fall, node.is_left_platform_edge, node.is_right_platform_edge,
                              node.nodetype == BLUE_NODE) for node in drawn)

    def standing(answers: Iterable[IdPair]) -> frozenset[Pair]:
        found: set[Pair] = set()
        for a, b in answers:
            if a in state.nodes and b in state.nodes:
                left, right = sorted((state.nodes[a].pos, state.nodes[b].pos))
                if is_pair(nodes, (left, right), rule):
                    found.add((left, right))
        return frozenset(found)

    return Outline(ids, nodes, standing(state.gaps), standing(state.still_open))


def settledOutline(state: "MapEditorState", rule: RowRule) -> Outline:
    """What a save writes (spec 4): an answered gap whose points are now level and WALK_LINK_PX or less apart becomes the
    two end marks, because the walker would link them and does not read the answers."""
    drawn = drawnOutline(state, rule)
    nodes, gaps, still_open = list(drawn.nodes), drawn.gaps, drawn.still_open
    marked: list[Pair] = []
    for pair in sorted(drawn.gaps):
        answer = mark_gap(nodes, pair, gaps, rule, still_open)
        gaps, still_open = frozenset(answer.gaps), frozenset(answer.still_open)
        if answer.right_end is not None and answer.left_end is not None:
            nodes[answer.right_end] = replace(nodes[answer.right_end], right_end=True)
            nodes[answer.left_end] = replace(nodes[answer.left_end], left_end=True)
            marked.append(pair)
    return Outline(drawn.ids, tuple(nodes), gaps, still_open, tuple(marked))


def storeAnswers(state: "MapEditorState", outline: Outline) -> None:
    """Make `outline`'s marks and answers the editor's own (after a save)."""
    for local_id, node in zip(outline.ids, outline.nodes):
        state.nodes[local_id].is_left_platform_edge = node.left_end
        state.nodes[local_id].is_right_platform_edge = node.right_end
    state.gaps = {outline.idsOf(pair) for pair in outline.gaps}
    state.still_open = {outline.idsOf(pair) for pair in outline.still_open}


def isKept(state: "MapEditorState", local_id: int) -> bool:
    """Whether he chose this point's height himself, so Helix must not move it (spec 4, "Kept heights")."""
    return local_id in state.nodes and state.kept.get(local_id) == state.nodes[local_id].pos[0]


def keptPlaces(state: "MapEditorState") -> set[Pos]:
    """What a save writes into `# outline_kept=`, and what `check_heights` takes as `kept`."""
    return {state.nodes[local_id].pos for local_id in state.kept if isKept(state, local_id)}


# --- the heights ----------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class HeightQuestion:
    """Q2, or Q2-dot when `source` is "dot": whether the platform `key` belongs at `new_ys`, one per point. `change`: the
    largest, + = lower. It is asked as long as the platform stands as it stood at the check."""
    key: PlatformKey
    new_ys: tuple[int, ...]
    change: int
    source: Source


@dataclass(frozen=True)
class Correction:
    """The notice of one corrected platform. `to`: where Helix put its points."""
    to: dict[int, Pos]
    text: str
    source: Source


def _span(numbers: Collection[int]) -> str:
    low, high = min(numbers), max(numbers)
    return f"{low}" if low == high else f"{low} to {high}"


def _points(count: int) -> str:
    return "1 point" if count == 1 else f"{count} points"


def _platformName(places: Sequence[Pos]) -> str:
    xs = [x for x, _ in places]
    return f"Platform at x {xs[0]}" if xs[0] == xs[-1] else f"Platform from x {xs[0]} to x {xs[-1]}"


def heightQuestionText(question: HeightQuestion) -> str:
    """Q2 or Q2-dot (spec 5) with the platform's name, both heights and what each answer does."""
    way = f"{abs(question.change)} px {'lower' if question.change > 0 else 'higher'} than your points here"
    places = [pos for _, pos in question.key]
    if question.source == "dot":
        asked, there = f"she stands {way}. Is she standing on this platform?", "Where she stands"
        answers = ("Yes: Helix moves the points there and then leaves the height of this platform alone. No: the points stay, "
                   "and Helix does not ask this again until you load a map.")
    else:
        asked, there = f"the minimap shows a floor {way}. Is it this platform?", "On that floor"
        answers = ("Yes: Helix moves them there. No: they stay, and Helix does not move this platform or ask about its height "
                   "again.")
    one = len(places) == 1
    return (f"{_platformName(places)} (ringed on the map): {asked}\n"
            f"Your {_points(len(places))} {'stands' if one else 'stand'} at y {_span([y for _, y in places])}. {there} (dashed "
            f"line) {'it' if one else 'they'} would stand at y {_span(question.new_ys)}. A larger y is lower on the map.\n"
            f"{answers}")


def hintTexts(hints: Sequence[tuple[PlatformKey, PlatformHeights]]) -> list[str]:
    """H-a and H-s (spec 5). H-a names all its platforms in one text for the wide ones and one for the narrow ones: on a map
    with many small platforms one text for each would bury the rest of the panel."""
    def named(key: PlatformKey) -> str:
        xs, ys = [x for _, (x, _) in key], [y for _, (_, y) in key]
        return f"x {_span(xs)} (y {_span(ys)})"

    texts: list[str] = []
    for narrow in (False, True):
        unread = [named(key) for key, result in hints if not result.uneven and result.narrow == narrow]
        if not unread:
            continue
        one = len(unread) == 1
        where = ("on it" if one else "on each") if narrow else ("near each end of it" if one else "near both ends of each")
        texts.append(
            f"Helix could not check the height of {'this platform' if one else f'these {len(unread)} platforms'}: "
            f"{', '.join(unread)}. That does not mean that {'it is' if one else 'they are'} wrong. Stand {where} for a second and "
            f"Helix reads it from your character. If {'this text stays' if one else 'a platform stays in this list'} although she "
            "stood there: when you see its points well above or below where she stands (more than 6 px), move them there; else "
            "leave them, a rope or another platform is too near for Helix to tell.")
    texts += [f"{_platformName([pos for _, pos in key])}: she stood at different heights along this platform, so Helix can't "
              "tell its height. If the floor has a step, put a point on each side of it, each on its own floor. If she stood on "
              "a ledge that is not on your map yet, outline it." for key, result in hints if result.uneven]
    return texts


def floorQuestionText(pair: Pair) -> str:
    """Q1 (spec 5) with its two points and what each answer means."""
    return (f"{QUESTION_TEXT}\nThe points are {pair[0]} and {pair[1]}, ringed on the map. Yes: one floor that the character can "
            "walk along. No: two platforms with a gap between them.")


FLOOR_WORDS: dict[Source, str] = {"picture": "the floor the minimap shows", "dot": "the floor she stands on"}


def _floorWords(sources: Collection[Source]) -> str:
    return " or ".join(words for source, words in FLOOR_WORDS.items() if source in sources)


def _correctionText(changes: Sequence[int], places: Sequence[Pos], source: Source) -> str:
    sizes = [abs(change) for change in changes]
    if min(changes) > 0 or max(changes) < 0:
        moved = f"{'down' if changes[0] > 0 else 'up'} by {_span(sizes)} px"
    else:
        moved = f"up or down by at most {max(sizes)} px"
    return f"{_platformName(places)}: moved {_points(len(changes))} {moved}, onto {FLOOR_WORDS[source]}."


def _keepHeights(state: "MapEditorState", local_ids: Iterable[int]) -> None:
    state.kept.update({local_id: state.nodes[local_id].pos[0] for local_id in local_ids})


def movedPx(state: "MapEditorState", saved: dict[int, EditorNode]) -> list[int]:
    """How far Helix moved each point that it moved since the last save (`saved`: the points then)."""
    return [abs(state.nodes[local_id].pos[1] - y) for local_id, y in state.placed.items()
            if local_id in state.nodes
            and (local_id not in saved or saved[local_id].pos != state.nodes[local_id].pos)]


def fillNumbers(agent: MapleAgent) -> tuple[Reach, RowRule]:
    """The reach and the level rule of a run with the chosen class; no reach when none is chosen."""
    level = agent.edge_y_tolerance_level
    character = agent.characterClass
    if character is None:
        return Reach(0, 0), RowRule(level_px=level)
    params = params_of(character)
    if not is_successful(params):  # Helix can't do a move of this class: the load fills by the class's number too
        px = character.max_vertical_traversal_dist
        return Reach(px, px), RowRule(level_px=level)
    reach, rule = fill_numbers(params.unwrap(), character)
    return reach, replace(rule, level_px=level)


def filledOutline(state: "MapEditorState", agent: MapleAgent) -> tuple[Outline, Completion]:
    """The outline a save would write and its fill, as `MapleAgent` makes it when that file is loaded for the class."""
    reach, rule = fillNumbers(agent)
    outline = settledOutline(state, rule)
    return outline, complete(outline.nodes, state.ropes, reach, rule, outline.gaps, (), outline.still_open)


# --- the answers to Q1 ----------------------------------------------------------------------------------------------

GAP_TEXT = "Gap: Helix remembers it. If one of the two floors goes on past its last point, put a point at its real end."
GAP_MARKED_TEXT = ("Gap: both points are now marked as platform ends. If one of them is not at the very end, move it "
                   "there.")
FLOOR_TEXT = "Floor."
UNMARKED_TEXT = "Floor: the two end marks between these points are gone."
ASKED_AGAIN_TEXT = (" Helix now asks about the floor beside it, because only an end mark that is gone said there is floor.")
HOLE_TEXT = ("Helix can't put points there (a rope is too near, or the slope is too steep for single steps), so this "
             "place stays a gap. Answer \"No, a gap\" to end the question.")


def _withoutPair(answers: Iterable[IdPair], ids: IdPair) -> set[IdPair]:
    return {pair for pair in answers if set(pair) != set(ids)}


def answerGap(state: "MapEditorState", pair: Pair, rule: RowRule) -> str:
    """"No, a gap" for `pair`: changes `state` and returns what the panel says."""
    outline = drawnOutline(state, rule)
    left, right = ids = outline.idsOf(pair)
    answer = mark_gap(outline.nodes, pair, outline.gaps, rule, outline.still_open)
    state.gaps = _withoutPair(state.gaps, ids)
    state.still_open = _withoutPair(state.still_open, ids)
    state.still_open |= {outline.idsOf(other) for other in set(answer.still_open) - outline.still_open}
    if answer.right_end is None:
        state.gaps.add(ids)
        return GAP_TEXT
    state.nodes[left].is_right_platform_edge = True
    state.nodes[right].is_left_platform_edge = True
    return GAP_MARKED_TEXT


def answerFloor(state: "MapEditorState", pair: Pair, rule: RowRule) -> str:
    """"Yes, floor" for `pair`: changes `state` and returns what the panel says. The end marks of the two points that
    face each other go: they say the opposite."""
    outline = drawnOutline(state, rule)
    ids = outline.idsOf(pair)
    left, right = (state.nodes[local_id] for local_id in ids)
    k, m = outline.ids.index(ids[0]), outline.ids.index(ids[1])
    nodes = list(outline.nodes)
    nodes[k], nodes[m] = replace(nodes[k], right_end=False), replace(nodes[m], left_end=False)
    gaps, still_open = outline.gaps - {pair}, outline.still_open - {pair}
    points = floor_points(nodes, pair, state.ropes, rule, gaps, still_open)
    floors_before = set(find_rows(outline.nodes, rule, outline.gaps, outline.still_open).floors)
    rows = find_rows(nodes, rule, gaps, still_open)
    is_floor = (k, m) in rows.floors
    asked_again = any((nodes[a].pos, nodes[b].pos) in rows.open_pairs for a, b in floors_before)
    state.gaps = _withoutPair(state.gaps, ids)
    state.still_open = _withoutPair(state.still_open, ids)
    if points is None:
        if is_floor:  # by its two outer marks: without the entry nobody would be asked again
            state.still_open.add(ids)
        return HOLE_TEXT
    unmarked = left.is_right_platform_edge or right.is_left_platform_edge
    left.is_right_platform_edge = False
    right.is_left_platform_edge = False
    if is_floor:  # nothing to store: the fill places what the class needs
        return (UNMARKED_TEXT if unmarked else FLOOR_TEXT) + (ASKED_AGAIN_TEXT if asked_again else "")
    for pos in points:
        state.nodes[state.next_local_id] = EditorNode(state.next_local_id, ORANGE_NODE, pos,
                                                      can_fall=left.can_fall and right.can_fall)
        state.next_local_id += 1
    if len(points) == 1:
        return "Floor: Helix put 1 point between them. Delete it to be asked again."
    return f"Floor: Helix put {len(points)} points between them. Delete them to be asked again."


# --- what the box after a save says ---------------------------------------------------------------------------------


def savedText(path: str, outline: Outline, open_count: int, height_count: int = 0,
              moved_px: Collection[int] = (), moved_onto: str = FLOOR_WORDS["picture"]) -> str:
    """The box after a save (spec 4 and 5). `open_count`: the pairs without an answer; `height_count`: the open Q2;
    `moved_px`: `movedPx`; `moved_onto`: `OutlineCheck.movedOnto`."""
    parts = [f"Saved to {path}"]
    if moved_px:
        parts.append(f"Helix moved {_points(len(moved_px))} onto {moved_onto} (at most {max(moved_px)} px). "
                     "Put back works until you load another map or close the editor.")
    parts += [f"The gap {a} to {b} is now marked with platform ends. If one of them is not at the very end, move it "
              "there." for a, b in outline.marked]
    if open_count == 1:
        parts.append("1 question is still open (marked ? on the map). Until you answer it, a run takes this place as a "
                     "gap.")
    elif open_count:
        parts.append(f"{open_count} questions are still open (marked ? on the map). Until you answer them, a run takes "
                     "these places as gaps.")
    if height_count:
        parts.append("1 question about the height of a platform is still open. Until you answer it, its points stay where "
                     "they are." if height_count == 1 else
                     f"{height_count} questions about the height of a platform are still open. Until you answer them, the "
                     "points stay where they are.")
    return "\n\n".join(parts)


# --- what is drawn --------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlaceNote:
    places: tuple[Pos, ...]
    text: str


@dataclass(frozen=True)
class OutlineView:
    """One look at the outline, in minimap px. `platforms`: the points of each, left to right, and whether nothing leads
    onto it. `floors`: the pairs joined by floor."""
    platforms: tuple[tuple[tuple[OutlineNode, ...], bool], ...] = ()
    floors: tuple[Pair, ...] = ()
    gaps: tuple[Pair, ...] = ()
    questions: tuple[Pair, ...] = ()
    added: tuple[Pos, ...] = ()
    ways: tuple[Pair, ...] = ()
    notes: tuple[PlaceNote, ...] = ()


def _answeredGaps(outline: Outline, rule: RowRule) -> list[Pair]:
    """The entries, and the short pairs whose two marks say "gap" (what a "No" writes there)."""
    nodes = outline.nodes
    short = [(nodes[a].pos, nodes[b].pos) for a, b in find_rows(bare(nodes), rule, (), ()).floors
             if nodes[a].right_end and nodes[b].left_end and nodes[b].pos[0] - nodes[a].pos[0] <= WALK_LINK_PX]
    return sorted(outline.gaps | set(short))


def _addedWays(graph: "nx.MultiDiGraph | nx.DiGraph") -> list[Pair]:
    """The up and down links with a point Helix added at one end or both."""
    ways: set[Pair] = set()
    for u, v in graph.edges():
        a, b = sorted((u.minimap_position, v.minimap_position))
        if (u.added or v.added) and abs(a[0] - b[0]) < abs(a[1] - b[1]):
            ways.add((a, b))
    return sorted(ways)


def lookAt(outline: Outline, completion: Completion, rule: RowRule, class_name: str | None, drawn: Sequence[Node],
           stops: Sequence[Node], route: RouteGraph | None) -> OutlineView:
    """`drawn`: the preview's node of each point, in the order of `outline.ids`. Without a class only the floors and the
    questions; `route` None: the walker's graph could not be built, so no way and no note about one."""
    nodes = outline.nodes
    floors = tuple(sorted((nodes[a].pos, nodes[b].pos)
                          for a, b in find_rows(nodes, rule, outline.gaps, outline.still_open).floors))
    unreached: set[int] = set()
    notes: list[PlaceNote] = []
    if route is not None and class_name is not None and stops:
        platforms = drawn_platforms(completion, drawn)
        legs = [(leg.from_stop, leg.to_stop) for leg in check_legs(route, stops, class_name)]
        notes += [PlaceNote(note.places, note.text) for note in leg_notes(route, stops, legs, platforms, class_name)]
        for k, platform in enumerate(platforms):
            for note in platform_notes(route, stops, [platform], class_name):
                notes.append(PlaceNote(note.places, note.text))
                if note.kind == "no_way_on":
                    unreached.add(k)
    if class_name is not None:
        notes += [PlaceNote((note.place,), note.text) for note in completion.notes]
    return OutlineView(
        tuple((tuple(nodes[i] for i in members), k in unreached) for k, members in enumerate(completion.platforms)),
        floors, tuple(_answeredGaps(outline, rule)), completion.open_pairs,
        () if class_name is None else tuple(point.pos for point in completion.added),
        () if route is None else tuple(_addedWays(route.graph)), tuple(notes))


def _distance(pos: Pos, pair: Pair) -> float:
    """From `pos` to the line between the two points."""
    (ax, ay), (bx, by) = pair
    dx, dy = bx - ax, by - ay
    along = 0.0 if (dx, dy) == (0, 0) else ((pos[0] - ax) * dx + (pos[1] - ay) * dy) / (dx * dx + dy * dy)
    along = min(max(along, 0.0), 1.0)
    return ((pos[0] - ax - along * dx) ** 2 + (pos[1] - ay - along * dy) ** 2) ** 0.5


def middle(places: Collection[Pos]) -> tuple[float, float]:
    return sum(x for x, _ in places) / len(places), sum(y for _, y in places) / len(places)


LINE_CLICK_PX = 3       # native px; a right click this near a floor line or a grey dashed line opens the question [first value]
QUESTION_CLICK_PX = 4   # native px around the middle of a `?` [first value]


def pairAt(view: OutlineView, pos: Pos, lines: bool) -> Pair | None:
    """The pair a click at `pos` asks about: a `?`, and with `lines` (a right click) else the nearest floor line or grey
    dashed line. A plain click on a line places a point there, so it asks nothing."""
    for pair in view.questions:
        x, y = middle(pair)
        if (pos[0] - x) ** 2 + (pos[1] - y) ** 2 <= QUESTION_CLICK_PX ** 2:
            return pair
    if not lines:
        return None
    near = [(_distance(pos, pair), pair) for pair in (*view.floors, *view.gaps)]
    best = min(near, default=None)
    return best[1] if best is not None and best[0] <= LINE_CLICK_PX else None


# --- the Tk half ----------------------------------------------------------------------------------------------------

UPDATE_MS = 200                 # the outline is worked out this long after the last edit
CANVAS_TAG_OUTLINE = "editor_outline"         # everything this file draws; the parts carry one of these too
CANVAS_TAG_FLOOR = "editor_outline_floor"
CANVAS_TAG_CAP = "editor_outline_cap"
CANVAS_TAG_ADDED = "editor_outline_added"
CANVAS_TAG_WAY = "editor_outline_way"
CANVAS_TAG_GAP = "editor_outline_gap"
CANVAS_TAG_QUESTION = "editor_outline_question"
CANVAS_TAG_RING = "editor_outline_ring"
CANVAS_TAG_NOTE = "editor_outline_note"
CANVAS_TAG_CROSS = "editor_outline_cross"          # where he had put a point that Helix moved
CANVAS_TAG_NEW_HEIGHT = "editor_outline_new_height"  # where Q2 would put the platform
FLOOR_COLOR, UNREACHED_COLOR, ADDED_COLOR, QUESTION_COLOR = "white", "red", "gray70", "orange"
QUESTION_TEXT = "Is there floor all the way between these two points?"
Q1_BUTTONS = ("Yes, floor", "No, a gap")
Q2_BUTTONS: dict[Source, tuple[str, str]] = {"picture": ("Yes, move the points", "No, leave them"),
                                             "dot": ("Yes, move the points", "No, on another floor")}
UNKNOWN_MAP_TEXT = ("Helix does not recognise this map on the minimap, so it moved no points. If the game shows another map, go "
                    "to this map and press Find ropes. If this is the right map, stand near both ends of a platform for a "
                    "second each: Helix then asks before it moves anything.")
# when the heights of a platform are checked (spec 3) [first values]
SETTLED_MS = 1000 - UPDATE_MS   # after the outline was worked out, so 1 s after the last edit
IDLE_MS = 3000                  # no click and no key this long: he is not at work on the selected point's platform either
BLOCKED_RETRY_MS = 2000         # the minimap was not to be seen: look again after this long
UNREAD_MS = 700                 # a question that a check put in the place of another takes no answer this long
WATCH_MS = 100                  # how often Helix looks where the character stands
LINE_HINT_TEXT = ("If a floor line runs across a gap, right-click the line. To change an answer, right-click the grey dashed "
                  "line.")
# screen px
CAP_INSIDE_PX, CAP_OUTSIDE_PX, CAP_HALF_HEIGHT_PX = 8, 12, 7   # a cap stands just outside the dot of the end point
ADDED_RADIUS_PX = 3
CROSS_PX = 4
PUT_BACK_WIDTH_PX = 90          # the button beside the line of a correction
RING_PAD_PX = 12


class OutlineCheck:
    """Draws the outline on the editor's canvas and asks Q1 and Q2 in its panel section, one question at a time. It also says
    when the heights are checked: `MapEditor` takes the picture (`_collectForHeights`) and gives it to `checkHeights`."""

    def __init__(self, editor: "MapEditor", parent: tk.Misc, scale: int, header_color: str, wraplength: int) -> None:
        self._editor = editor
        self._scale = scale
        self._edits = 0            # numbers the edits, so only the timer of the last one acts
        self._due = False          # an edit is not worked out yet
        self._clicked: IdPair | None = None  # the pair he clicked on; None: the first open question is asked
        self._shown: IdPair | HeightQuestion | None = None  # what the panel's question is about
        self._outline: Outline | None = None  # what `view` was made from
        self._answer = ""
        self._answer_places: set[Pos] = set()  # where the points stood after the answer; another place ends its text
        self._notes_shown: list[tk.Label] = []
        self.view = OutlineView()
        # the heights
        self._platforms: tuple[PlatformKey, ...] = ()       # as last worked out
        self._judged: set[PlatformKey] = set()              # checked since the load as they stood; the others are due
        self._wanted: set[PlatformKey] = set()              # what the picture now being taken is for
        self._questions: dict[PlatformKey, HeightQuestion] = {}
        self._corrections: list[Correction] = []
        self._hints: dict[PlatformKey, PlatformHeights] = {}
        self._map_shown: bool | None = None  # whether the last check that could tell recognised the map
        self._other_floor: set[int] = set()  # points of platforms with a "No" to Q2-dot since the load
        # where she stood since the load: what `check_heights` takes as `stays`
        self._stays: set[Pos] = set()
        self._still: tuple[float, Pos] | None = None  # since when she has been where the last look found her
        self._locator: CharacterLocator | None = None
        self._locator_tried = False
        editor.window.after(WATCH_MS, self._watch)
        self._blocked = ""         # why due platforms are not checked now
        self._retrying = False
        self._settled = -1         # the edit (`_edits`) that was SETTLED_MS ago
        self._inputs = 0           # numbers his clicks and keys
        self._idle = True
        self._unread = False       # `UNREAD_MS`
        self.put_back_buttons: list[tk.Button] = []

        background = "lightblue"
        self._mark_font = tkfont.Font(family=editor._font_section.cget("family"), size=11, weight="bold")
        tk.Label(parent, text="Check of the outline", bg=background, fg=header_color,
                 font=editor._font_section).pack(anchor="w", pady=(0, 4))
        tk.Label(parent, text=LINE_HINT_TEXT, bg=background, font=editor._font_body, justify=tk.LEFT,
                 wraplength=wraplength).pack(anchor="w", pady=(0, 4))

        def line(font: tkfont.Font) -> tk.Label:
            return tk.Label(parent, bg=background, font=font, justify=tk.LEFT, wraplength=wraplength)

        self._answer_label = line(editor._font_body)
        self._count_label = line(editor._font_section)
        self._question_label = line(editor._font_body)
        self._buttons = tk.Frame(parent, bg=background)
        self.yes_button = tk.Button(self._buttons, font=editor._font_body, command=lambda: self._reply(True))
        self.no_button = tk.Button(self._buttons, font=editor._font_body, command=lambda: self._reply(False))
        self.yes_button.pack(side=tk.LEFT, padx=(0, 8), pady=2)
        self.no_button.pack(side=tk.LEFT, pady=2)
        self._heights_frame = tk.Frame(parent, bg=background)
        self._notes_frame = tk.Frame(parent, bg=background)
        self._wraplength = wraplength

    # -- when it is worked out

    def schedule(self) -> None:
        """After every edit: the outline is worked out `UPDATE_MS` after the last one."""
        self._edits += 1
        self._due = True
        self._editor.window.after(UPDATE_MS, self._onTimer, self._edits)

    def _onTimer(self, edit: int) -> None:
        if edit == self._edits and self._due and self._editor.window.winfo_exists():
            self.refresh()

    def refresh(self) -> None:
        """Work the outline out now, draw it and show the question and the notes."""
        self._due = False
        editor = self._editor
        agent = editor.controller.agent
        rule = fillNumbers(agent)[1]
        outline, completion = filledOutline(editor.state, agent)
        path_graph, id_to_node = editor._previewGraphOf(outline, completion)
        character = agent.characterClass
        data = None if character is None else class_data_of(character)
        self._outline = outline
        self._platforms = tuple(tuple((outline.ids[i], outline.nodes[i].pos) for i in members)
                                for members in completion.platforms)
        if {node.pos for node in outline.nodes} != self._answer_places:
            self._answer = ""
        self.view = lookAt(outline, completion, rule, None if data is None else data.name,
                           [id_to_node[local_id] for local_id in outline.ids],
                           [id_to_node[local_id] for local_id in editor.state.rotation_order],
                           editor._buildPreviewRoute(path_graph))
        self._showPanel()
        self.draw()
        editor.window.after(SETTLED_MS, self._onSettled, self._edits)

    def forget(self) -> None:
        """Another map is loaded: nothing said about the last one stays."""
        self._clicked = self._shown = None
        self._answer = self._blocked = ""
        self._judged, self._wanted, self._questions, self._corrections = set(), set(), {}, []
        self._hints, self._map_shown, self._other_floor = {}, None, set()
        self._stays, self._still = set(), None

    # -- where she stands (spec 3, H1)

    def _watch(self) -> None:
        window = self._editor.window
        if not window.winfo_exists():
            return
        try:
            self._sheIsAt(time.monotonic(), self._findHer())
        finally:
            window.after(WATCH_MS, self._watch)  # also after a look that raised, as `MapEditor._updateCanvas`

    def _findHer(self) -> Pos | None:
        """Where a point under the character would sit, None when the minimap is not this map's or she is not found on it."""
        frame, message = read_minimap(self._editor.sharedInfo)
        if frame is None or message is not None or self._editor._heightsBlocked(frame):
            return None
        if not self._locator_tried:
            self._locator_tried = True
            # Imported here: gui.py imports map_editor, which imports this module, so a top-level import is a cycle.
            from src.gui.gui import CHARACTER_ICON_PATH, CHARACTER_MASK_PATH
            self._locator = CharacterLocator.from_files(CHARACTER_ICON_PATH, CHARACTER_MASK_PATH).value_or(None)
        return None if self._locator is None else self._locator.locate(frame).map(foot_from_dot).value_or(None)

    def _sheIsAt(self, now_s: float, pos: Pos | None) -> None:
        """One look. A new place where she stands makes the platforms there due, like an edit."""
        if pos is None or self._still is None or self._still[1] != pos:
            self._still = None if pos is None else (now_s, pos)
            return
        if pos in self._stays or not find_stays([self._still, (now_s, pos)]):
            return
        self._stays.add(pos)
        self._judged = {key for key in self._judged if not self._stoodOn(key, pos)}
        self._startCheck()

    def _stoodOn(self, key: PlatformKey, stay: Pos) -> bool:
        """Whether the stay can count for the platform, by where he had put its points (as `check_heights` looks at it)."""
        xs = [x for _, (x, _) in key]
        ys = [self._editor.state.placed.get(local_id, y) for local_id, (_, y) in key]
        return (xs[0] - STAY_BESIDE_PX <= stay[0] <= xs[-1] + STAY_BESIDE_PX
                and abs(stay[1] - float(np.interp(stay[0], xs, ys))) <= MAX_CHANGE_PX)

    # -- when the heights are checked (spec 3)

    def onInput(self, event: object = None) -> None:
        """A click or a key anywhere in the editor."""
        self._inputs += 1
        self._idle = False
        self._editor.window.after(IDLE_MS, self._onIdle, self._inputs)

    def _onIdle(self, number: int) -> None:
        if number == self._inputs and self._editor.window.winfo_exists():
            self._idle = True
            self._startCheck()

    def _onSettled(self, edit: int) -> None:
        if edit == self._edits and self._editor.window.winfo_exists():
            self._settled = edit
            self._startCheck()

    def _onRetry(self) -> None:
        self._retrying = False
        if self._editor.window.winfo_exists():
            self._startCheck()

    def _hasLeft(self, key: PlatformKey) -> bool:
        return self._idle or self._editor.state.selected_id not in dict(key)

    def _startCheck(self) -> None:
        """Have a picture taken for the platforms that are due and that he has left."""
        if self._due or self._settled != self._edits:
            return  # an edit is younger than 1 s: its own timer comes
        wanted = {key for key in self._platforms if key not in self._judged and self._hasLeft(key)}
        blocked = self._editor._heightsBlocked() if wanted else ""
        if blocked != self._blocked:
            self._blocked = blocked
            self._showPanel()
        if blocked:
            self._retryLater()
        elif wanted and self._editor._collectForHeights():
            self._wanted = wanted

    def _retryLater(self) -> None:
        if not self._retrying:
            self._retrying = True
            self._editor.window.after(BLOCKED_RETRY_MS, self._onRetry)

    def pictureDropped(self) -> None:
        """A collection ended without a picture, so the platforms are still due."""
        self._retryLater()

    def checkHeights(self, picture: np.ndarray, after_rope_find: bool = False) -> None:
        """Check the platforms this picture was taken for, after a rope find all of them: correct them at once or ask. One
        that he changed meanwhile, or is at work on, stays due."""
        if after_rope_find and self._editor._heightsBlocked(picture):
            return
        if self._due:
            self.refresh()
        if after_rope_find:
            self._judged = set()
            self._wanted = set(self._platforms)
        state = self._editor.state

        def point(local_id: int, pos: Pos) -> HeightPoint:
            return HeightPoint(*pos, state.placed.get(local_id, pos[1]))

        # All platforms go in, because each is judged beside the others; only the wanted ones are acted on.
        def judged() -> HeightCheck:
            return check_heights([[point(*entry) for entry in key] for key in self._platforms], picture, self._stays,
                                 state.ropes, keptPlaces(state), loaded=self._editor._loaded_map is not None)

        check = judged()
        if check.recognised is not None:
            if self._map_shown is (not check.recognised):
                # The game went to another map or came back: she stood somewhere else, and what the platforms were told no
                # longer holds.
                self._stays, self._still, self._judged = set(), None, set()
                check = judged()
            self._map_shown = check.recognised
        shown, moved, asked = self._shown, 0, 0
        sources: set[Source] = set()
        for key, result in zip(self._platforms, check.platforms):
            if key not in self._wanted or key in self._judged or not self._hasLeft(key):
                continue
            self._judged.add(key)
            self._questions.pop(key, None)
            self._hints.pop(key, None)
            if result.action is Action.HINT:
                self._hints[key] = result
            if result.source is None or (result.source == "dot" and self._other_floor & dict(key).keys()):
                continue  # nothing to move, or he said that she stands on another floor
            if result.action is Action.MOVE:
                moved += self._move(key, result.new_ys, result.source)
                sources.add(result.source)
            else:
                self._questions[key] = HeightQuestion(key, result.new_ys, result.change, result.source)
                asked += 1
        self._wanted = set()
        if moved:
            self._changed(self._answer)
        else:
            self._showPanel()
            self.draw()
        if moved or asked:  # the panel may be scrolled out of sight
            said = [f"Helix moved {_points(moved)} onto {_floorWords(sources)}."] if moved else []
            said += [f"Helix has {'a question' if asked == 1 else f'{asked} questions'} about the height of "
                     f"{'a platform' if asked == 1 else 'platforms'}."] if asked else []
            self._editor._setStatus(" ".join([*said, "Scroll down to \"Check of the outline\"."]))
        if shown is not None and self._shown != shown:  # another question under his mouse, and he did nothing for it
            self._unread = True
            self._editor.window.after(UNREAD_MS, self._onRead)
        self._startCheck()

    def _onRead(self) -> None:
        self._unread = False

    # -- the heights change

    def _move(self, key: PlatformKey, new_ys: Sequence[int], source: Source) -> int:
        """Put the platform's points at `new_ys`, remember where he had put them, and write the notice. Returns how many
        points stand elsewhere now than where he had put them."""
        state = self._editor.state
        to = dict[int, Pos]()
        for (local_id, (x, old_y)), y in zip(key, new_ys):
            state.nodes[local_id].pos = (x, y)
            if state.placed.setdefault(local_id, old_y) == y:
                del state.placed[local_id]
            else:
                to[local_id] = (x, y)
        self._judged.add(tuple((local_id, state.nodes[local_id].pos) for local_id, _ in key))
        self._corrections = [earlier for earlier in self._corrections if not earlier.to.keys() & dict(key).keys()]
        if to:
            changes = [y - state.placed[local_id] for local_id, (_, y) in to.items()]
            self._corrections.append(Correction(to, _correctionText(changes, [pos for _, pos in key], source), source))
        return len(to)

    def _stillMoved(self, correction: Correction) -> list[int]:
        """The points that still stand where Helix put them."""
        state = self._editor.state
        return [local_id for local_id, pos in correction.to.items()
                if local_id in state.placed and local_id in state.nodes and state.nodes[local_id].pos == pos]

    def movedOnto(self) -> str:
        """What the box after a save says about where Helix moved points."""
        return _floorWords({correction.source for correction in self._corrections if self._stillMoved(correction)}) \
            or FLOOR_WORDS["picture"]

    def _putBack(self, correction: Correction) -> None:
        """`Put back`: these points go where he had put them, and Helix leaves the height of the whole platform alone."""
        if self._due:
            self.refresh()
        state = self._editor.state
        back = self._stillMoved(correction)
        if not back:
            return
        whole = {local_id for key in self._platforms if any(local_id in back for local_id, _ in key) for local_id, _ in key}
        for local_id in back:
            state.nodes[local_id].pos = (state.nodes[local_id].pos[0], state.placed.pop(local_id))
        _keepHeights(state, whole)
        self._corrections.remove(correction)
        self._changed(f"Put back: {_points(len(back))} {'stands' if len(back) == 1 else 'stand'} where you had put "
                      f"{'it' if len(back) == 1 else 'them'}. Helix does not move this platform or ask about its height again.")

    def arrowed(self, local_id: int, up_or_down: bool) -> None:
        """He moved this point with an arrow key. Up or Down on a point that Helix had moved is a "no" to that correction."""
        state = self._editor.state
        if local_id in state.placed:
            del state.placed[local_id]
            if up_or_down:
                state.kept[local_id] = state.nodes[local_id].pos[0]

    def heightQuestionCount(self) -> int:
        return sum(key in self._questions for key in self._platforms)

    # -- the questions

    def _queue(self) -> list[Pair | HeightQuestion]:
        """What is open, Q1 before Q2: an answer about floor changes the platforms."""
        return [*self.view.questions, *(self._questions[key] for key in self._platforms if key in self._questions)]

    def _nameOf(self, question: Pair | HeightQuestion) -> IdPair | HeightQuestion | None:
        if isinstance(question, HeightQuestion):
            return question
        return None if self._outline is None else self._outline.idsOf(question)

    def _asked(self) -> Pair | HeightQuestion | None:
        """What the panel asks about: the pair he clicked while it is still drawn, else the question it shows already while
        that is open, else the first open one."""
        nodes = self._editor.state.nodes
        if self._clicked is not None and all(local_id in nodes for local_id in self._clicked):
            left, right = sorted(nodes[local_id].pos for local_id in self._clicked)
            if (left, right) in (*self.view.questions, *self.view.floors, *self.view.gaps):
                return left, right
        queue = self._queue()
        return next((question for question in queue if self._nameOf(question) == self._shown), queue[0] if queue else None)

    def click(self, x: int, y: int, lines: bool = False) -> bool:
        """A click on the map that hit no point and no rope, or with `lines` a right click anywhere on it. True: it was on a
        `?` (with `lines` also a floor line or a grey dashed line), and the panel now asks about that stretch. Any other
        click ends a question opened this way."""
        if self._due:
            self.refresh()
        pair = pairAt(self.view, (x, y), lines)
        if pair is None:
            self.dropClicked()
            return False
        self._clicked = None if self._outline is None else self._outline.idsOf(pair)
        self._answer = ""
        self._showPanel()
        self.draw()
        return True

    def dropClicked(self) -> None:
        if self._clicked is not None:
            self._clicked = self._shown = None
            self._showPanel()
            self.draw()

    def _reply(self, yes: bool) -> None:
        if self._unread:
            return
        shown = self._shown
        if self._due:
            self.refresh()
        asked = self._asked()
        if asked is None or self._shown != shown:  # an edit right before the click ended the question he read
            return
        self._clicked = None
        state = self._editor.state
        if not isinstance(asked, HeightQuestion):
            answer = answerFloor if yes else answerGap
            self._changed(answer(state, asked, fillNumbers(self._editor.controller.agent)[1]))
            return
        del self._questions[asked.key]
        local_ids = dict(asked.key).keys()
        if yes:
            self._move(asked.key, asked.new_ys, asked.source)
            if asked.source == "dot":  # so the picture can't move it away again
                _keepHeights(state, local_ids)
            self._changed("")
        elif asked.source == "dot":
            self._other_floor |= local_ids
            self._changed("The points stay where they are. If that floor is not on your map yet, outline it.")
        else:
            _keepHeights(state, local_ids)
            self._changed("The points stay where they are. Helix does not move this platform or ask about its height again.")

    def _changed(self, answer: str) -> None:
        """An answer or a check changed the points: `answer` is what the panel says until a point moves."""
        editor = self._editor
        self._answer = answer
        self._answer_places = {node.pos for node in editor.state.nodes.values()}
        editor._recomputeDirty()
        editor._refreshInspector()
        editor._refreshRotation()  # a stop's row shows its position
        editor._renderNodes()
        self.refresh()

    def _showPanel(self) -> None:
        for widget in (self._answer_label, self._count_label, self._question_label, self._buttons, self._heights_frame,
                       self._notes_frame):
            widget.pack_forget()
        if self._answer:
            self._answer_label.config(text=self._answer)
            self._answer_label.pack(anchor="w")
        asked = self._asked()
        self._shown = None if asked is None else self._nameOf(asked)
        if asked is not None:
            queue = self._queue()
            if asked in queue:
                self._count_label.config(text=f"Question {queue.index(asked) + 1} of {len(queue)}")
                self._count_label.pack(anchor="w")
            self._question_label.config(text=heightQuestionText(asked) if isinstance(asked, HeightQuestion)
                                        else floorQuestionText(asked))
            texts = Q2_BUTTONS[asked.source] if isinstance(asked, HeightQuestion) else Q1_BUTTONS
            for button, text in zip((self.yes_button, self.no_button), texts):
                button.config(text=text)
            self._question_label.pack(anchor="w")
            self._buttons.pack(anchor="w")
        self._showHeights()
        for label in self._notes_shown:
            label.destroy()
        self._notes_shown = [
            tk.Label(self._notes_frame, text=text, bg="lightblue", font=self._editor._font_body, justify=tk.LEFT,
                     wraplength=self._wraplength)
            for text in dict.fromkeys(note.text for note in self.view.notes)]
        for label in self._notes_shown:
            label.pack(anchor="w", pady=(4, 0))
        if self._notes_shown:
            self._notes_frame.pack(anchor="w")

    def _showHeights(self) -> None:
        """What Helix did about the heights, one line and one `Put back` per platform, why it did nothing, and which heights
        it could not check."""
        frame, state, font = self._heights_frame, self._editor.state, self._editor._font_body
        for widget in frame.winfo_children():
            widget.destroy()
        self.put_back_buttons = []

        def line(parent: tk.Misc, text: str, wraplength: int) -> tk.Label:
            return tk.Label(parent, text=text, bg="lightblue", font=font, justify=tk.LEFT, wraplength=wraplength)

        for text in (self._blocked, UNKNOWN_MAP_TEXT if self._map_shown is False else ""):
            if text:
                line(frame, text, self._wraplength).pack(anchor="w", pady=(4, 0))
        for correction in self._corrections:
            moved = self._stillMoved(correction)
            text = correction.text
            near = sum(near_rope_end(state.nodes[local_id].pos, state.ropes) is not None for local_id in moved)
            if near:
                text += (" 1 point is now too near a rope: move it sideways." if near == 1 else
                         f" {near} points are now too near a rope: move them sideways.")
            row = tk.Frame(frame, bg="lightblue")
            row.pack(anchor="w", pady=(4, 0))
            if moved:
                button = tk.Button(row, text="Put back", font=font, command=lambda c=correction: self._putBack(c))
                button.pack(side=tk.LEFT, anchor="n", padx=(0, 8))
                self.put_back_buttons.append(button)
            line(row, text, self._wraplength - PUT_BACK_WIDTH_PX).pack(side=tk.LEFT, anchor="w")
        for text in hintTexts([(key, self._hints[key]) for key in self._platforms if key in self._hints]):
            line(frame, text, self._wraplength).pack(anchor="w", pady=(4, 0))
        if frame.winfo_children():
            frame.pack(anchor="w")

    # -- the picture

    def draw(self) -> None:
        """Draw the last look under the dots, the ropes and the edges, over the minimap picture."""
        canvas = self._editor.minimap_canvas
        if canvas is None:
            return
        canvas.delete(CANVAS_TAG_OUTLINE)
        s, view = self._scale, self.view

        def line(pair: Iterable[Pos], tag: str, color: str, width: int = 1, dash: tuple[int, ...] = ()) -> None:
            canvas.create_line(*(c * s for pos in pair for c in pos), fill=color, width=width, dash=dash,
                               tags=(tag, CANVAS_TAG_OUTLINE))

        for way in view.ways:
            line(way, CANVAS_TAG_WAY, ADDED_COLOR)
        for pair in view.gaps:
            line(pair, CANVAS_TAG_GAP, ADDED_COLOR, dash=(4, 4))
        for pair in view.questions:
            line(pair, CANVAS_TAG_QUESTION, QUESTION_COLOR, 2, dash=(6, 4))
        for points, unreached in view.platforms:
            color = UNREACHED_COLOR if unreached else FLOOR_COLOR
            first, last = points[0], points[-1]
            if len(points) > 1:
                line([node.pos for node in points], CANVAS_TAG_FLOOR, color, 2)
            for node, side, closed in ((first, -1, first.left_end), (last, 1, last.right_end)):
                x, y = node.pos[0] * s, node.pos[1] * s
                canvas.create_rectangle(
                    x + side * CAP_INSIDE_PX, y - CAP_HALF_HEIGHT_PX, x + side * CAP_OUTSIDE_PX, y + CAP_HALF_HEIGHT_PX,
                    outline=color, fill=color if closed else "", tags=(CANVAS_TAG_CAP, CANVAS_TAG_OUTLINE))
        nodes = self._editor.state.nodes
        for local_id, old_y in self._editor.state.placed.items():
            if local_id in nodes:
                x, y = nodes[local_id].pos[0] * s, old_y * s
                for end in (CROSS_PX, -CROSS_PX):
                    canvas.create_line(x - CROSS_PX, y - end, x + CROSS_PX, y + end, fill=ADDED_COLOR, width=2,
                                       tags=(CANVAS_TAG_CROSS, CANVAS_TAG_OUTLINE))
        for x, y in view.added:
            canvas.create_oval(x * s - ADDED_RADIUS_PX, y * s - ADDED_RADIUS_PX, x * s + ADDED_RADIUS_PX,
                               y * s + ADDED_RADIUS_PX, outline=ADDED_COLOR, fill="",
                               tags=(CANVAS_TAG_ADDED, CANVAS_TAG_OUTLINE))
        for pair in view.questions:
            x, y = middle(pair)
            canvas.create_text(x * s, y * s, text="?", fill=QUESTION_COLOR, font=self._mark_font,
                               tags=(CANVAS_TAG_QUESTION, CANVAS_TAG_OUTLINE))
        for places in dict.fromkeys(note.places for note in view.notes):
            x, y = middle(places)
            canvas.create_text(x * s, y * s, text="!", fill=UNREACHED_COLOR, font=self._mark_font,
                               tags=(CANVAS_TAG_NOTE, CANVAS_TAG_OUTLINE))
        asked = self._asked()
        if asked is not None:
            places = [pos for _, pos in asked.key] if isinstance(asked, HeightQuestion) else list(asked)
            if isinstance(asked, HeightQuestion):
                offered = [(x, y) for (x, _), y in zip(places, asked.new_ys)]
                line(offered, CANVAS_TAG_NEW_HEIGHT, QUESTION_COLOR, 2, (6, 4))
                places += offered  # the ring holds both heights
            xs, ys = [x for x, _ in places], [y for _, y in places]
            canvas.create_oval(min(xs) * s - RING_PAD_PX, min(ys) * s - RING_PAD_PX, max(xs) * s + RING_PAD_PX,
                               max(ys) * s + RING_PAD_PX, outline=QUESTION_COLOR, width=2,
                               tags=(CANVAS_TAG_RING, CANVAS_TAG_OUTLINE))
        canvas.tag_lower(CANVAS_TAG_OUTLINE)
        if self._editor.minimap_canvas_bg_img_id is not None:
            canvas.tag_lower(self._editor.minimap_canvas_bg_img_id)
