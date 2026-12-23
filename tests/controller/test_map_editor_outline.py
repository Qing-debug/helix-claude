"""The outlined platforms in the map editor (OUTLINE spec 5 without heights): what is drawn, the question floor or gap, what
an answer writes, and that the preview is the map a run makes of the saved file. T and row names are the spec's section 6.

Shares `test_map_editor_ropes.py`'s fixture (a real `MapEditor` on a withdrawn Tk root, every box patched, `after` only
recorded): `refresh()` stands for the 200 ms timer."""
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import src.gui.outline_panel as outline_panel
import test_map_editor_ropes as ropes
from src.classes.classes import Kanna
from src.controller.controller import MapleAgent
from src.controller.map_csv import EditorNode
from src.controller.map_format import WALK_LINK_PX
from src.controller.rope_file import RopeMark
from src.gui.map_editor import RENDER_SCALE

make_editor = ropes.make_editor  # the fixture, shared

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
# x, y as saved, y of the floor: Wild Pig Land with its heights put right (T4), as in tests/route/test_outline_notes.py
HEIGHTS = ((61, 46, 49), (67, 45, 49), (43, 46, 49), (34, 46, 49), (18, 46, 49), (13, 2, 4), (46, 3, 4))


def put(editor, points):
    """Points as (x, y) or (x, y, marks) with "L", "R" or "LR"; the first is the one stop."""
    editor.state.nodes = {
        i: EditorNode(i, "blue_node" if i == 1 else "orange_node", (x, y), is_left_platform_edge="L" in "".join(marks),
                      is_right_platform_edge="R" in "".join(marks))
        for i, (x, y, *marks) in enumerate(points, start=1)}
    editor.state.rotation_order = [1]
    editor.state.next_local_id = len(points) + 1
    edited(editor)


def edited(editor):
    editor._recomputeDirty()
    editor._renderNodes()
    editor._outline.refresh()


def pick(editor, *characters):
    for character in characters or (Kanna(),):
        editor.controller.agent.setCharacterClass(character)
        editor.onCharacterClassChanged()
    editor._outline.refresh()


def ask(editor, left, right):
    """Have the panel ask about this pair, as a click on it does."""
    outline = outline_panel.drawnOutline(editor.state, outline_panel.fillNumbers(editor.controller.agent)[1])
    editor._outline._clicked = outline.idsOf((left, right))
    editor._outline._showPanel()
    assert editor._outline._asked() == (left, right)


def no(editor, left, right):
    ask(editor, left, right)
    editor._outline.no_button.invoke()


def yes(editor, left, right):
    ask(editor, left, right)
    editor._outline.yes_button.invoke()


def right_click(editor, x, y):
    editor._onCanvasRightClick(SimpleNamespace(x=x * RENDER_SCALE, y=y * RENDER_SCALE))


def questions(editor):
    return list(editor._outline.view.questions)


def answer_text(editor):
    return editor._outline._answer_label.cget("text")


def ends(editor):
    """x of each point with a mark -> its marks."""
    marks = {node.pos[0]: "L" * node.is_left_platform_edge + "R" * node.is_right_platform_edge
             for node in editor.state.nodes.values()}
    return {x: found for x, found in marks.items() if found}


def answers_line(path):
    return next((line for line in path.read_text().splitlines() if line.startswith("# outline_gaps=")), None)


def save_and_load(rig, path):
    rig.editor.state.current_file = str(path)
    rig.editor._save()
    assert rig.dialogs.errors == [] and not rig.editor.state.dirty
    ropes.load(rig, path)
    rig.editor._outline.refresh()


def move(editor, x, to):
    next(node for node in editor.state.nodes.values() if node.pos[0] == x).pos = to
    edited(editor)


def rowOf(*points):
    return [(p, 50) if isinstance(p, int) else (int(p[:-1]), 50, p[-1]) for p in points]


def pairs(*xs):
    return [((a, 50), (b, 50)) for a, b in xs]


# --- "No, a gap", then Save and load --------------------------------------------------------------------------------


@pytest.mark.parametrize("points, clicked, marks, asked, line", [
    pytest.param(rowOf("70L", "110R"), pairs((70, 110)), {70: "L", 110: "R"}, [], "(70, 50)-(110, 50)", id="D"),
    pytest.param(rowOf(25, 40, 55, "100R"), pairs((40, 55)), {40: "R", 55: "L", 100: "R"}, pairs((55, 100)),
                 "(55, 50)-(100, 50)?", id="E"),
    pytest.param(rowOf(10, 40, 55, 100, 115, 150), pairs((40, 55), (100, 115)), {40: "R", 55: "L", 100: "R", 115: "L"},
                 pairs((10, 40), (55, 100), (115, 150)), "(55, 50)-(100, 50)?", id="G"),
    pytest.param(rowOf("10L", 40, 55, "100R"), pairs((40, 55)), {10: "L", 40: "R", 55: "L", 100: "R"},
                 pairs((10, 40), (55, 100)), "(10, 50)-(40, 50)?;(55, 50)-(100, 50)?", id="H"),
    pytest.param([*rowOf(25, 40, 55), (100, 60)], pairs((40, 55)), {40: "R", 55: "L"}, [((55, 50), (100, 60))], None,
                 id="I"),
])
def test_a_gap_answer_closes_only_its_own_pair_also_after_save_and_load(make_editor, tmp_path, points, clicked, marks,
                                                                         asked, line):
    rig = make_editor()
    put(rig.editor, points)
    for pair in clicked:
        no(rig.editor, *pair)
    for _ in range(2):
        assert ends(rig.editor) == marks
        assert questions(rig.editor) == asked
        assert len(rig.editor.state.nodes) == len(points)
        save_and_load(rig, tmp_path / "m.csv")
        assert answers_line(tmp_path / "m.csv") == (line and f"# outline_gaps={line}")


def test_the_question_an_answer_left_open_can_be_answered_after_a_load(make_editor, tmp_path):
    rig = make_editor()
    pick(rig.editor)
    put(rig.editor, rowOf(25, 40, 55, "100R"))
    no(rig.editor, (40, 50), (55, 50))
    save_and_load(rig, tmp_path / "m.csv")
    rig.editor._outline.yes_button.invoke()  # T15 E: the panel asks by itself
    assert answer_text(rig.editor) == "Floor." and questions(rig.editor) == []
    assert {(70, 50), (85, 50)} <= set(rig.editor._outline.view.added)
    save_and_load(rig, tmp_path / "m.csv")
    assert answers_line(tmp_path / "m.csv") is None and len(rig.editor.state.nodes) == 4


def test_two_points_moved_together_become_two_end_marks_at_save(make_editor, tmp_path):
    rig = make_editor()  # T15 F
    editor = rig.editor
    put(editor, rowOf(10, 40, 62, "110R"))
    no(editor, (40, 50), (62, 50))
    assert ends(editor) == {110: "R"} and answer_text(editor).startswith("Gap: Helix remembers it.")
    move(editor, 62, (58, 50))
    assert questions(editor) == pairs((10, 40), (58, 110))  # the preview is what the save will write
    save_and_load(rig, tmp_path / "m.csv")
    assert ends(editor) == {40: "R", 58: "L", 110: "R"}
    assert answers_line(tmp_path / "m.csv") == "# outline_gaps=(58, 50)-(110, 50)?"
    assert questions(editor) == pairs((10, 40), (58, 110))
    assert rig.dialogs.infos[-1][1].split("\n\n") == [
        f"Saved to {tmp_path / 'm.csv'}",
        "The gap (40, 50) to (58, 50) is now marked with platform ends. If one of them is not at the very end, move it there.",
        "2 questions are still open (marked ? on the map). Until you answer them, a run takes these places as gaps."]


@pytest.mark.parametrize("change, line, asked", [
    pytest.param(lambda e: move(e, 60, (64, 51)), "(20, 50)-(64, 51)", [], id="moved"),
    pytest.param(lambda e: move(e, 60, (29, 45)), "(20, 50)-(29, 45)", [], id="near but not level"),
    pytest.param(lambda e: (e.state.nodes.pop(2), edited(e)), None, [], id="deleted"),
    pytest.param(lambda e: (e.state.nodes.update({3: EditorNode(3, "orange_node", (35, 50))}), edited(e)), None,
                 pairs((35, 60)), id="a point between"),
])
def test_an_answer_belongs_to_its_two_points(make_editor, tmp_path, change, line, asked):
    rig = make_editor()  # T14
    put(rig.editor, rowOf(20, 60))
    no(rig.editor, (20, 50), (60, 50))
    change(rig.editor)
    assert questions(rig.editor) == asked
    save_and_load(rig, tmp_path / "m.csv")
    assert answers_line(tmp_path / "m.csv") == (line and f"# outline_gaps={line}")
    assert questions(rig.editor) == asked and ends(rig.editor) == {}


@pytest.mark.parametrize("line, says", [
    ("# outline_gaps=(20, 50)", "it must be pairs of points like"),
    ("# outline_gaps=(20, 50)-(61, 50)", "names (61, 50), but this map has no point there."),
])
def test_a_line_that_cannot_be_read_refuses_the_file(make_editor, tmp_path, line, says):
    rig = make_editor()
    put(rig.editor, rowOf(20, 60))
    save_and_load(rig, tmp_path / "m.csv")
    before = dict(rig.editor.state.nodes)
    text = (tmp_path / "m.csv").read_text().split("\n")
    (tmp_path / "bad.csv").write_text("\n".join([text[0], line, *text[1:]]))
    ropes.load(rig, tmp_path / "bad.csv")
    title, message = rig.dialogs.errors[-1]
    assert title == "Could not load map" and 'line 2: the "# outline_gaps=" line' in message and says in message
    assert rig.editor.state.nodes == before


def test_an_answer_makes_the_map_unsaved_and_the_next_load_forgets_it(make_editor, tmp_path):
    rig = make_editor()
    put(rig.editor, rowOf(20, 60))
    save_and_load(rig, tmp_path / "m.csv")
    no(rig.editor, (20, 50), (60, 50))
    assert rig.editor.state.dirty and answer_text(rig.editor)
    ropes.load(rig, tmp_path / "m.csv")  # the box about unsaved changes answers "discard"
    rig.editor._outline.refresh()
    assert questions(rig.editor) == pairs((20, 60)) and not rig.editor.state.dirty
    assert not rig.editor._outline._answer_label.winfo_manager()


# --- "Yes, floor" ---------------------------------------------------------------------------------------------------


def test_floor_puts_points_that_can_be_deleted_to_be_asked_again(make_editor):
    editor = make_editor().editor
    put(editor, rowOf(20, 70))
    yes(editor, (20, 50), (70, 50))
    new = [node for node in editor.state.nodes.values() if node.local_id > 2]
    xs = sorted(node.pos[0] for node in editor.state.nodes.values())
    assert len(new) == 2 and all(node.nodetype == "orange_node" and node.pos[1] == 50 for node in new)
    assert all(b - a <= WALK_LINK_PX for a, b in zip(xs, xs[1:]))
    assert answer_text(editor) == "Floor: Helix put 2 points between them. Delete them to be asked again."
    assert questions(editor) == []
    editor.state.selected_id = new[0].local_id
    editor._deleteSelected()
    editor._outline.refresh()
    assert len(questions(editor)) == 1


def test_floor_on_a_marked_short_gap_takes_the_two_marks_back(make_editor):
    editor = make_editor().editor
    put(editor, rowOf(20, 35))
    no(editor, (20, 50), (35, 50))
    assert ends(editor) == {20: "R", 35: "L"}
    assert answer_text(editor) == ("Gap: both points are now marked as platform ends. If one of them is not at the very "
                                   "end, move it there.")
    yes(editor, (20, 50), (35, 50))
    assert ends(editor) == {} and answer_text(editor) == outline_panel.UNMARKED_TEXT and len(editor.state.nodes) == 2


def test_floor_between_his_own_end_marks_says_what_else_is_asked_now(make_editor):
    editor = make_editor().editor
    put(editor, [(10, 50, "L"), (50, 50, "R"), (62, 50, "L"), (100, 50, "R")])
    assert questions(editor) == []
    yes(editor, (50, 50), (62, 50))
    assert questions(editor) == [((10, 50), (50, 50)), ((62, 50), (100, 50))]
    assert answer_text(editor) == outline_panel.UNMARKED_TEXT + outline_panel.ASKED_AGAIN_TEXT
    editor.state.nodes[4].pos = (99, 50)
    edited(editor)
    assert not editor._outline._answer_label.winfo_manager()  # the text goes with the next change of the points


@pytest.mark.parametrize("marks", ["", "LR"])
def test_floor_where_a_rope_leaves_no_room_stays_a_question(make_editor, marks):
    editor = make_editor().editor
    editor.state.ropes = [RopeMark(x, 50, 70) for x in (45, 55, 65)]
    put(editor, [(20, 50, marks[:1]), (90, 50, marks[1:])])
    if marks:
        no(editor, (20, 50), (90, 50))
    yes(editor, (20, 50), (90, 50))
    assert answer_text(editor) == (
        "Helix can't put points there (a rope is too near, or the slope is too steep for single steps), so this place "
        "stays a gap. Answer \"No, a gap\" to end the question.")
    assert questions(editor) == pairs((20, 90)) and len(editor.state.nodes) == 2


# --- the preview is the run's map -----------------------------------------------------------------------------------


def graph_of(nodes, graph):
    places = [(node.minimap_position, node.added) for node in nodes.values()]
    return places, sorted((u.minimap_position, v.minimap_position) for u, v in graph.edges())


def test_wild_pig_land_asks_once_and_the_preview_is_what_a_run_loads(make_editor, tmp_path):
    rig = make_editor(frame=np.zeros((62, 162, 3), dtype=np.uint8))  # T5, T6 (heights are O4b's)
    editor = rig.editor
    pick(editor)
    lines = (FIXTURES / "wild_pig_land_outline.csv").read_text()
    for x, y, on_floor in HEIGHTS:
        lines = lines.replace(f"({x}, {y})", f"({x}, {on_floor})")
    (tmp_path / "w.csv").write_text(lines)
    (tmp_path / "w.ropes.json").write_bytes((FIXTURES / "wild_pig_land_outline.ropes.json").read_bytes())
    ropes.load(rig, tmp_path / "w.csv")
    editor._outline.refresh()
    assert questions(editor) == [((60, 16), (86, 12))]
    assert editor._outline._count_label.cget("text") == "Question 1 of 1"
    assert ((67, 49), (82, 41)) in [note.places for note in editor._outline.view.notes
                                    if note.text.startswith("No way from stop 2 to stop 3 for Kanna.")]
    ways = set(editor._outline.view.ways)
    marks = {local_id: (n.is_left_platform_edge, n.is_right_platform_edge) for local_id, n in editor.state.nodes.items()}

    editor._outline.no_button.invoke()
    assert questions(editor) == [] and ways <= set(editor._outline.view.ways) and ways
    assert marks == {i: (n.is_left_platform_edge, n.is_right_platform_edge) for i, n in editor.state.nodes.items()}
    editor._save()
    assert rig.dialogs.errors == [] and answers_line(tmp_path / "w.csv") == "# outline_gaps=(60, 16)-(86, 12)"

    agent = MapleAgent(characterClass=Kanna())
    agent.loadMap(str(tmp_path / "w.csv")).unwrap()
    preview, _ = editor._buildPreviewGraph()
    assert graph_of(preview.node_map, preview.graph) == graph_of(agent.node_map, agent.pathGraph.graph)
    assert any(node.added for node in preview.node_map.values())


def test_fossil_foundry_2_needs_nothing(make_editor):
    rig = make_editor()  # T1
    pick(rig.editor)
    ropes.load(rig, FIXTURES / "ff2_marked.csv")
    rig.editor._outline.refresh()
    view = rig.editor._outline.view
    assert (view.questions, view.added, view.ways, view.notes) == ((), (), (), ())
    assert not any(unreached for _, unreached in view.platforms) and len(view.platforms) > 1


# --- what is drawn and clicked --------------------------------------------------------------------------------------


def drawn(editor, tag, option=None):
    canvas = editor.minimap_canvas
    return [canvas.itemcget(item, option) if option else item for item in canvas.find_withtag(tag)]


def test_the_picture_with_and_without_a_class(make_editor):
    editor = make_editor().editor
    put(editor, [(20, 60, "L"), (50, 60, "R"), (90, 60), (20, 45), (50, 45), (120, 20, "L"), (150, 20, "R")])
    look = editor._outline
    assert (look.view.added, look.view.ways, look.view.notes) == ((), (), ())  # no class: floors and Q1 only
    assert questions(editor) == [((20, 45), (50, 45))]
    pick(editor)
    yes(editor, (20, 45), (50, 45))
    assert look.view.added and look.view.ways
    assert set(drawn(editor, outline_panel.CANVAS_TAG_ADDED, "fill")) == {""}
    floors = dict(zip(((p[0].pos) for p, _ in look.view.platforms), look.view.platforms))
    assert floors[(120, 20)][1] and not floors[(20, 60)][1]  # nothing leads up to the ledge on the right
    caps = drawn(editor, outline_panel.CANVAS_TAG_CAP, "fill")
    assert caps.count("white") == 2 and caps.count("red") == 2 and "" in caps
    canvas = editor.minimap_canvas
    order = canvas.find_all()  # bottom to top: the dots stay on top
    assert max(map(order.index, drawn(editor, outline_panel.CANVAS_TAG_OUTLINE))) < min(
        map(order.index, drawn(editor, "editor_node")))


def test_a_right_click_on_a_line_asks_and_a_plain_click_places_a_point(make_editor):
    editor = make_editor().editor
    put(editor, rowOf(20, 35, 90))
    look = editor._outline
    right_click(editor, 28, 53)  # the floor line, from 3 px
    assert look._asked() == ((20, 50), (35, 50)) and not look._count_label.winfo_manager()
    assert len(drawn(editor, outline_panel.CANVAS_TAG_RING)) == 1
    ropes.click(editor, 62, 52)  # the `?`
    assert look._asked() == ((35, 50), (90, 50)) and look._count_label.winfo_manager()
    look.no_button.invoke()
    assert questions(editor) == [] and look._asked() is None
    right_click(editor, 75, 50)  # the grey dashed line
    assert look._asked() == ((35, 50), (90, 50)) and len(editor.state.nodes) == 3
    right_click(editor, 28, 40)  # no line there
    assert len(editor.state.nodes) == 3 and look._clicked is None
    yes(editor, (35, 50), (90, 50))
    put(editor, rowOf(20, 35))
    ropes.click(editor, 28, 50)  # a plain click on the floor line
    assert editor.state.nodes[3].pos == (28, 50) and look._asked() is None
    put(editor, rowOf(20, 90))
    ropes.click(editor, 30, 50)  # beside a `?` a point can be put on the orange line
    assert len(editor.state.nodes) == 3


def test_an_answer_never_goes_to_a_question_he_has_not_read(make_editor):
    editor = make_editor().editor
    put(editor, [(20, 50), (60, 50), (20, 20), (60, 20)])
    assert editor._outline._asked() == ((20, 20), (60, 20))
    del editor.state.nodes[3]  # an edit less than 200 ms before the click on the button
    editor._renderNodes()
    editor._outline.no_button.invoke()
    assert editor.state.gaps == set() and questions(editor) == pairs((20, 60))
    editor._outline.no_button.invoke()
    assert questions(editor) == []


def test_only_the_timer_of_the_last_edit_works_it_out(make_editor, monkeypatch):
    rig = make_editor()
    done = []
    monkeypatch.setattr(rig.editor._outline, "refresh", lambda: done.append(1))
    rig.scheduled.clear()
    rig.editor._renderNodes()
    rig.editor._renderNodes()
    for ms, func, args in list(rig.scheduled):
        assert ms == 200
        func(*args)
    assert len(done) == 1
