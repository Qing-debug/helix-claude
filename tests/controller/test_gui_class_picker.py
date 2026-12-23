"""The main window's character picker offers the classes of `CLASS_TABLE`, by the name the user sees (DES-B10 2.6), and
the map editor's preview uses the moves of the class that is picked (2.7). Real Tk root as in test_gui_startup.py."""
import dataclasses
from types import SimpleNamespace

import pytest

import test_gui_startup
import test_map_editor_ropes as ropes
from src.classes.classes import CharacterClass, Kanna
from src.classes.table import CLASS_TABLE
from src.controller.map_csv import EditorNode
from test_gui_startup import _console

make_gui = test_gui_startup.make_gui  # the fixtures, shared (no conftest.py under tests/)
make_editor = ropes.make_editor


class ShortTeleport(CharacterClass):
    movement_type = "teleport"
    max_horizontal_traversal_dist = 19
    max_vertical_traversal_dist = 14


@pytest.fixture
def two_classes(monkeypatch):
    row = CLASS_TABLE["kanna"].moves[0]
    fourteen = dataclasses.replace(row.up.reach_px, value=14)
    moves = dataclasses.replace(row, up=dataclasses.replace(row.up, reach_px=fourteen), down_teleport_px=fourteen)
    data = dataclasses.replace(CLASS_TABLE["kanna"], key="short", name="Short Teleport", character=ShortTeleport, moves=(moves,))
    monkeypatch.setitem(CLASS_TABLE, "short", data)


def test_the_picker_offers_the_table_and_no_other_class(make_gui, two_classes):
    gui, _, _ = make_gui()
    assert tuple(gui.character_picker.cget("values")) == ("Kanna", "Short Teleport")


def test_picking_the_class_that_is_set_builds_nothing_again(make_gui, two_classes, monkeypatch):
    gui, _, _ = make_gui()
    gui._character_picker_var.set("Short Teleport")
    gui._onCharacterPickerChange()
    assert type(gui.controller.agent.characterClass) is ShortTeleport
    assert "Character class set to Short Teleport" in _console(gui)

    calls = []
    monkeypatch.setattr(gui.controller, "setCharacterClass", calls.append)
    gui._onCharacterPickerChange()
    assert calls == []


def _ups(make_editor, character: CharacterClass) -> set:
    editor = make_editor().editor
    editor.controller.agent.setCharacterClass(character)
    editor.state.nodes = {i: EditorNode(i, "blue_node", pos) for i, pos in ((1, (20, 60)), (2, (20, 42)), (3, (80, 60)), (4, (80, 48)))}
    editor.state.rotation_order = [1, 2, 3, 4]
    path_graph, _ = editor._buildPreviewGraph()
    route = editor._buildPreviewRoute(path_graph)
    return {(u.minimap_position, v.minimap_position) for u, v, kind in route.graph.edges(data="kind") if kind == "up"}


def test_the_preview_has_the_reach_of_the_picked_class(make_editor, two_classes):
    assert _ups(make_editor, Kanna()) == {((20, 60), (20, 42)), ((80, 60), (80, 48))}
    assert _ups(make_editor, ShortTeleport()) == {((80, 60), (80, 48))}


def test_a_class_helix_cannot_move_has_no_route_preview(make_editor, two_classes, monkeypatch):
    jumping = CLASS_TABLE["short"].moves[0]
    jumping = dataclasses.replace(jumping, up=dataclasses.replace(jumping.up, kind="up_jump"))
    monkeypatch.setitem(CLASS_TABLE, "short", dataclasses.replace(CLASS_TABLE["short"], moves=(jumping,)))
    editor = make_editor().editor
    editor.controller.agent.setCharacterClass(ShortTeleport())
    assert editor._buildPreviewRoute(SimpleNamespace()) is None
