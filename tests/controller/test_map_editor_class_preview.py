"""The map editor's edge preview for every class (DES-B10 2.7, unit c2): the preview names the class it is drawn for,
and an up or down link of the PathGraph that the class cannot make (no edge in the walker's graph) is drawn grey and
dashed with no arrowhead and does not connect its nodes, as a gap the walker does not cross.

A real `MapEditor` on a withdrawn Tk root, never shown, every box patched (the fixture of `test_map_editor_ropes.py`)."""

import sys
from pathlib import Path

import pytest

import src.gui.map_editor as map_editor
import test_map_editor_ropes as ropes
import test_map_editor_teleport_links as links
from src.classes.classes import Kanna
from src.classes.table import CLASS_TABLE
from src.controller.map_csv import EditorNode, read_editor_nodes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "route"))  # tests/route is not on the path yet when this folder is collected first
from made_classes import TELEPORT15, WALKER  # noqa: E402

make_editor = ropes.make_editor  # the fixture, shared

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"


def pick(editor, character) -> None:
    """What the main window's class picker does to an open editor."""
    editor.controller.agent.setCharacterClass(character)
    editor.onCharacterClassChanged()


def put_stack(editor, dy: int, *, can_fall: bool = False) -> None:
    """A floor of two nodes (24, 60) and (40, 60), and one node `dy` px above the first, linked to it only up and
    down."""
    rows = [(24, 60, False), (40, 60, False), (24, 60 - dy, can_fall)]
    editor.state.nodes = {
        i: EditorNode(i, "blue_node" if i == 1 else "orange_node", (x, y), can_fall=fall)
        for i, (x, y, fall) in enumerate(rows, start=1)
    }
    editor.state.rotation_order = [1]


def label(editor) -> str:
    return editor._show_edges_class_label.cget("text")


def test_the_preview_names_its_class(make_editor, monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    editor = make_editor().editor
    assert label(editor) == ""  # no class picked
    pick(editor, Kanna())
    assert label(editor) == "for Kanna"
    assert editor._show_edges_cb.cget("text") == "Show edges"  # the checkbox text stays
    pick(editor, WALKER.character())
    assert label(editor) == "for Walker"


def test_a_class_switch_redraws_the_shown_edges(make_editor, monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    editor = make_editor().editor
    pick(editor, Kanna())
    put_stack(editor, 20)
    editor._show_edges_var.set(True)
    editor._renderNodes()
    assert links.line_between(editor, (24, 60), (24, 40)).fill == "darkgreen"
    pick(editor, WALKER.character())  # no render of ours: the switch must redraw
    assert links.line_between(editor, (24, 60), (24, 40)).fill == "grey50"


def test_a_class_switch_redraws_the_orphan_marks_without_show_edges(make_editor, monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    editor = make_editor().editor
    pick(editor, Kanna())
    put_stack(editor, 20)
    editor._show_orphans_var.set(True)
    editor._renderNodes()
    assert links.orphan_xs(editor) == set()
    pick(editor, WALKER.character())
    assert links.orphan_xs(editor) == {(24, 40)}  # Walker cannot get up there


@pytest.mark.parametrize("fixture", ["fossil_foundry_2.csv", "ff2_marked.csv"])
def test_kanna_drops_no_up_or_down_link(make_editor, fixture):
    editor = make_editor().editor
    nodes, rotation, _ = read_editor_nodes(str(FIXTURES / fixture)).unwrap()
    editor.state.nodes = {n.local_id: n for n in nodes}
    editor.state.rotation_order = list(rotation)
    pick(editor, Kanna())
    path_graph, _ = editor._buildPreviewGraph()
    route = editor._buildPreviewRoute(path_graph)
    vertical = [(u, v) for u, v in path_graph.graph.edges()
                if abs(v.minimap_position[0] - u.minimap_position[0])
                < abs(v.minimap_position[1] - u.minimap_position[1])]
    assert vertical  # the case is not vacuous
    assert all(route.graph.has_edge(u, v) for u, v in vertical)
    assert not set(vertical) & editor._droppedPreviewEdges(path_graph, route)


@pytest.mark.parametrize("data, dy", [(WALKER, 20), (TELEPORT15, 22)], ids=["walker", "teleport15"])
def test_an_up_link_the_class_cannot_make_is_grey_and_does_not_connect(make_editor, monkeypatch, data, dy):
    monkeypatch.setitem(CLASS_TABLE, data.key, data)
    editor = make_editor().editor
    pick(editor, data.character())
    put_stack(editor, dy)
    editor._show_edges_var.set(True)
    editor._show_orphans_var.set(True)
    editor._renderNodes()
    line = links.line_between(editor, (24, 60), (24, 60 - dy))
    assert (line.fill, line.dash, line.arrow) == ("grey50", "2 2", "none")
    assert links.orphan_xs(editor) == {(24, 60 - dy)}
    verdict, message = editor._validateForSave()
    assert verdict == "warn" and f"  • #3 at (24, {60 - dy})" in message.split("\n")


def test_a_down_link_the_class_can_still_make_keeps_its_arrowhead(make_editor, monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    editor = make_editor().editor
    pick(editor, WALKER.character())
    put_stack(editor, 20, can_fall=True)  # she can drop from the upper node, but not get back up
    editor._show_edges_var.set(True)
    editor._show_orphans_var.set(True)
    editor._renderNodes()
    line = links.line_between(editor, (24, 60), (24, 40))
    assert (line.fill, line.dash) == ("darkgreen", "")
    assert links.directed(line) == {((24, 40), (24, 60))}
    assert links.orphan_xs(editor) == set()


def test_kanna_draws_the_same_stack_as_before(make_editor):
    editor = make_editor().editor
    pick(editor, Kanna())
    put_stack(editor, 20)
    editor._show_edges_var.set(True)
    editor._renderNodes()
    line = links.line_between(editor, (24, 60), (24, 40))
    assert (line.fill, line.dash, line.arrow) == ("darkgreen", "", "both")
    assert editor._buildPreviewRoute(editor._buildPreviewGraph()[0]) is not None
    assert map_editor.CANVAS_TAG_TELEPORT_LINK not in line.tags
