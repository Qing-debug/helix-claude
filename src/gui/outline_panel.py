"""The outlined platforms in the map editor (OUTLINE spec 5, H213): what Helix makes of the points for the chosen class,
drawn on the minimap, and the panel `Check of the outline` that asks whether there is floor between two points.

The top half is pure. The answers about floors are kept as pairs of `EditorNode.local_id` (`state.gaps`, answered "gap", and
`state.still_open`, open in spite of the end marks), so an answer moves with its points. `settledOutline` turns them into
the positions the file holds and does what a save does to them; the preview and the save both go through it, so they agree.

`OutlineCheck` is the Tk half. `MapEditor` owns it, builds the preview graph for it and calls `schedule` after every
edit."""

import tkinter as tk
import tkinter.font as tkfont
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import networkx as nx
from returns.pipeline import is_successful

from src.classes.table import class_data_of
from src.controller.controller import MapleAgent
from src.controller.map_csv import EditorNode
from src.controller.map_format import BLUE_NODE, ORANGE_NODE, WALK_LINK_PX, ordered_local_ids
from src.controller.node import Node
from src.controller.outline import (Completion, OutlineNode, Pair, Pos, Reach, RowRule, _Fill, _find_rows, _platforms,
                                    _Rows, complete, mark_gap)
from src.controller.rope_file import RopeMark
from src.route.leg_check import check_legs
from src.route.outline_notes import drawn_platforms, fill_numbers, leg_notes, platform_notes
from src.route.params import params_of
from src.route.route_graph import RouteGraph

if TYPE_CHECKING:
    from src.gui.map_editor import MapEditor, MapEditorState

IdPair = tuple[int, int]  # two `EditorNode.local_id`s, in any order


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


def _bare(nodes: Iterable[OutlineNode]) -> list[OutlineNode]:
    return [replace(node, left_end=False, right_end=False) for node in nodes]


def _areNeighbours(nodes: Sequence[OutlineNode], pair: Pair, rule: RowRule) -> bool:
    """Whether no other point stands between the two on their row: the fill takes them as a pair (spec 2 F1), whatever
    their marks say. Two points he moved to heights that are no pair any more (their answer stays, spec 4) have a row too:
    the box around them."""
    rows = _find_rows(_bare(nodes), rule, (), (pair,))
    if pair in rows.open_pairs or any((nodes[a].pos, nodes[b].pos) == pair for a, b in rows.floors):
        return True
    (ax, ay), (bx, by) = pair
    low, high = min(ay, by) - rule.level_px, max(ay, by) + rule.level_px
    return not rule.level(*pair) and not any(ax < n.pos[0] < bx and low <= n.pos[1] <= high for n in nodes)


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
                if _areNeighbours(nodes, (left, right), rule):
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


def _floorPoints(outline: Outline, pair: Pair, ropes: Sequence[RopeMark], rule: RowRule) -> list[Pos] | None:
    """The points F2 places between the two when there is floor; None when there is no room for them (a `hole`)."""
    nodes = outline.nodes
    first = dict[Pos, int]()
    for k, node in enumerate(nodes):
        first.setdefault(node.pos, k)
    rows = _find_rows(nodes, rule, outline.gaps, outline.still_open)
    floors = tuple(dict.fromkeys((*rows.floors, (first[pair[0]], first[pair[1]]))))
    fill = _Fill(nodes, _Rows(floors, (), _platforms(nodes, first, floors)), ropes, Reach(0, 0), rule, ())
    fill.stretches = [stretch for stretch in fill.stretches if (stretch.left, stretch.right) == pair]
    fill.fill_floors()
    return None if fill.notes else sorted(added.pos for added in fill.added)


def answerFloor(state: "MapEditorState", pair: Pair, rule: RowRule) -> str:
    """"Yes, floor" for `pair`: changes `state` and returns what the panel says. The end marks of the two points that
    face each other go: they say the opposite."""
    outline = drawnOutline(state, rule)
    ids = outline.idsOf(pair)
    left, right = (state.nodes[local_id] for local_id in ids)
    k, m = outline.ids.index(ids[0]), outline.ids.index(ids[1])
    nodes = list(outline.nodes)
    nodes[k], nodes[m] = replace(nodes[k], right_end=False), replace(nodes[m], left_end=False)
    joined = Outline(outline.ids, tuple(nodes), outline.gaps - {pair}, outline.still_open - {pair})
    points = _floorPoints(joined, pair, state.ropes, rule)
    floors_before = set(_find_rows(outline.nodes, rule, outline.gaps, outline.still_open).floors)
    rows = _find_rows(nodes, rule, joined.gaps, joined.still_open)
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


def savedText(path: str, outline: Outline, open_count: int) -> str:
    """The box after a save (spec 4 and 5)."""
    parts = [f"Saved to {path}"]
    parts += [f"The gap {a} to {b} is now marked with platform ends. If one of them is not at the very end, move it "
              "there." for a, b in outline.marked]
    if open_count == 1:
        parts.append("1 question is still open (marked ? on the map). Until you answer it, a run takes this place as a "
                     "gap.")
    elif open_count:
        parts.append(f"{open_count} questions are still open (marked ? on the map). Until you answer them, a run takes "
                     "these places as gaps.")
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
    short = [(nodes[a].pos, nodes[b].pos) for a, b in _find_rows(_bare(nodes), rule, (), ()).floors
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
                          for a, b in _find_rows(nodes, rule, outline.gaps, outline.still_open).floors))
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
FLOOR_COLOR, UNREACHED_COLOR, ADDED_COLOR, QUESTION_COLOR = "white", "red", "gray70", "orange"
QUESTION_TEXT = "Is there floor all the way between these two points?"
LINE_HINT_TEXT = ("If a floor line runs across a gap, right-click the line. To change an answer, right-click the grey dashed "
                  "line.")
# screen px
CAP_INSIDE_PX, CAP_OUTSIDE_PX, CAP_HALF_HEIGHT_PX = 8, 12, 7   # a cap stands just outside the dot of the end point
ADDED_RADIUS_PX = 3
RING_PAD_PX = 12


class OutlineCheck:
    """Draws the outline on the editor's canvas and asks Q1 in its panel section, one question at a time."""

    def __init__(self, editor: "MapEditor", parent: tk.Misc, scale: int, header_color: str, wraplength: int) -> None:
        self._editor = editor
        self._scale = scale
        self._edits = 0            # numbers the edits, so only the timer of the last one acts
        self._due = False          # an edit is not worked out yet
        self._clicked: IdPair | None = None  # the pair he clicked on; None: the first open question is asked
        self._shown: IdPair | None = None    # the pair the panel's question is about
        self._outline: Outline | None = None  # what `view` was made from
        self._answer = ""
        self._answer_places: set[Pos] = set()  # where the points stood after the answer; another place ends its text
        self._notes_shown: list[tk.Label] = []
        self.view = OutlineView()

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
        self._question_label.config(text=QUESTION_TEXT)
        self._buttons = tk.Frame(parent, bg=background)
        self.yes_button = tk.Button(self._buttons, text="Yes, floor", font=editor._font_body,
                                    command=lambda: self._reply(answerFloor))
        self.no_button = tk.Button(self._buttons, text="No, a gap", font=editor._font_body,
                                   command=lambda: self._reply(answerGap))
        self.yes_button.pack(side=tk.LEFT, padx=(0, 8), pady=2)
        self.no_button.pack(side=tk.LEFT, pady=2)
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
        if {node.pos for node in outline.nodes} != self._answer_places:
            self._answer = ""
        self.view = lookAt(outline, completion, rule, None if data is None else data.name,
                           [id_to_node[local_id] for local_id in outline.ids],
                           [id_to_node[local_id] for local_id in editor.state.rotation_order],
                           editor._buildPreviewRoute(path_graph))
        self._showPanel()
        self.draw()

    def forget(self) -> None:
        """Another map is loaded: nothing said about the last one stays."""
        self._clicked = None
        self._answer = ""

    # -- Q1

    def _asked(self) -> Pair | None:
        """The pair the panel asks about: the one he clicked while it is still drawn, else the first open question."""
        nodes = self._editor.state.nodes
        if self._clicked is not None and all(local_id in nodes for local_id in self._clicked):
            left, right = sorted(nodes[local_id].pos for local_id in self._clicked)
            if (left, right) in (*self.view.questions, *self.view.floors, *self.view.gaps):
                return left, right
        return self.view.questions[0] if self.view.questions else None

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
            self._clicked = None
            self._showPanel()
            self.draw()

    def _reply(self, answer: Callable[["MapEditorState", Pair, RowRule], str]) -> None:
        shown = self._shown
        if self._due:
            self.refresh()
        pair = self._asked()
        if pair is None or self._shown != shown:  # an edit right before the click ended the question he read
            return
        self._clicked = None
        self._answer = answer(self._editor.state, pair, fillNumbers(self._editor.controller.agent)[1])
        self._answer_places = {node.pos for node in self._editor.state.nodes.values()}
        self._editor._recomputeDirty()
        self._editor._refreshInspector()
        self._editor._renderNodes()
        self.refresh()

    def _showPanel(self) -> None:
        for widget in (self._answer_label, self._count_label, self._question_label, self._buttons, self._notes_frame):
            widget.pack_forget()
        if self._answer:
            self._answer_label.config(text=self._answer)
            self._answer_label.pack(anchor="w")
        asked = self._asked()
        self._shown = None if asked is None or self._outline is None else self._outline.idsOf(asked)
        if asked is not None:
            if asked in self.view.questions:
                number = self.view.questions.index(asked) + 1
                self._count_label.config(text=f"Question {number} of {len(self.view.questions)}")
                self._count_label.pack(anchor="w")
            self._question_label.pack(anchor="w")
            self._buttons.pack(anchor="w")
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
            (ax, ay), (bx, by) = asked
            canvas.create_oval(ax * s - RING_PAD_PX, min(ay, by) * s - RING_PAD_PX, bx * s + RING_PAD_PX,
                               max(ay, by) * s + RING_PAD_PX, outline=QUESTION_COLOR, width=2,
                               tags=(CANVAS_TAG_RING, CANVAS_TAG_OUTLINE))
        canvas.tag_lower(CANVAS_TAG_OUTLINE)
        if self._editor.minimap_canvas_bg_img_id is not None:
            canvas.tag_lower(self._editor.minimap_canvas_bg_img_id)
