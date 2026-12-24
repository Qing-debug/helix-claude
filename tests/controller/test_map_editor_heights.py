"""Heights in the map editor (OUTLINE spec 3 to 5, unit O4b): the points whose height the person chose himself, which the
file remembers in `# outline_kept=`, and the check against the minimap picture and against where the character stood: moved
at once, or asked. Shares the fixture of `test_map_editor_ropes.py` and the helpers of `test_map_editor_outline.py`."""
import shutil
from types import SimpleNamespace

import numpy as np
import pytest
from PIL import Image

import test_map_editor_ropes as ropes
from src.gui import outline_panel
from src.classes.classes import Kanna
from src.controller.map_csv import EditorNode
from src.controller.rope_file import RopeMark
from src.gui.map_editor import MapEditor
from src.gui.outline_panel import keptPlaces
from test_map_editor_outline import FIXTURES, answer_text, drawn, edited, move, no, put, rowOf, save_and_load

make_editor = ropes.make_editor  # the fixture, shared


def keep(editor: MapEditor, *local_ids: int) -> None:
    editor.state.kept.update({local_id: editor.state.nodes[local_id].pos[0] for local_id in local_ids})
    edited(editor)


@pytest.mark.parametrize("change, line, kept", [
    pytest.param(lambda e: None, "# outline_kept=(20, 50);(60, 50)", {(20, 50), (60, 50)}, id="as kept"),
    pytest.param(lambda e: move(e, 60, (60, 48)), "# outline_kept=(20, 50);(60, 48)", {(20, 50), (60, 48)}, id="up"),
    pytest.param(lambda e: move(e, 60, (61, 50)), "# outline_kept=(20, 50)", {(20, 50)}, id="sideways"),
    pytest.param(lambda e: (e.state.nodes.pop(2), edited(e)), "# outline_kept=(20, 50)", {(20, 50)}, id="deleted"),
])
def test_a_kept_height_belongs_to_its_point_and_is_in_the_file(make_editor, tmp_path, change, line, kept):
    rig = make_editor()  # T14
    put(rig.editor, rowOf(20, 60, 100))
    save_and_load(rig, tmp_path / "m.csv")
    no(rig.editor, (60, 50), (100, 50))
    keep(rig.editor, 1, 2)
    assert rig.editor.state.dirty
    change(rig.editor)
    save_and_load(rig, tmp_path / "m.csv")
    lines = (tmp_path / "m.csv").read_text().splitlines()
    assert lines[0].startswith("# minimap_size=") and lines[1] == line
    assert keptPlaces(rig.editor.state) == kept and not rig.editor.state.dirty


def test_a_bad_line_of_kept_heights_refuses_the_file_and_says_how_to_mend_it(make_editor, tmp_path):
    rig = make_editor()
    put(rig.editor, rowOf(20, 60))
    save_and_load(rig, tmp_path / "m.csv")
    before = dict(rig.editor.state.nodes)
    text = (tmp_path / "m.csv").read_text().split("\n")
    (tmp_path / "bad.csv").write_text("\n".join([text[0], "# outline_kept=20, 50", *text[1:]]))
    ropes.load(rig, tmp_path / "bad.csv")
    assert ("line 2: the \"# outline_kept=\" line is '# outline_kept=20, 50'; it must be points like \"# outline_kept="
            "(62, 1);(70, 0)\". Fix it, or delete the line; then Helix may move these points onto the floor line again."
            ) in rig.dialogs.errors[-1][1]
    assert rig.editor.state.nodes == before


# --- the check against the minimap picture --------------------------------------------------------------------------

LOWER = (18, 34, 43, 61, 67)    # x of the points on Wild Pig Land's lower floor


def picture(name):
    return np.array(Image.open(FIXTURES / name).convert("RGB"))


def wild_pig_land(make_editor, tmp_path, *changes):
    """The editor with a copy of the map as Hong saved it, after `changes` to its text, and the game showing it."""
    rig = make_editor(frame=picture("wpl_minimap.png"))
    rig.editor.controller.agent.setCharacterClass(Kanna())
    text = (FIXTURES / "wild_pig_land_outline.csv").read_text()
    for old, new in changes:
        assert old in text
        text = text.replace(old, new)
    (tmp_path / "w.csv").write_text(text)
    shutil.copy(FIXTURES / "wild_pig_land_outline.ropes.json", tmp_path / "w.ropes.json")
    ropes.load(rig, tmp_path / "w.csv")
    return rig


def wait(rig, *names):
    """Time passes: the recorded timers of these names run, the newest of each only when it is still the current one."""
    look = rig.editor._outline
    if look._due:
        look.refresh()
    for func in [getattr(look, name) for name in names or ("_onSettled",)]:
        for item in [item for item in rig.scheduled if item[1] == func]:
            rig.scheduled.remove(item)
            func(*item[2])
    return ropes.run_scan(rig)


def heights(editor, *xs):
    at = {node.pos[0]: node.pos[1] for node in editor.state.nodes.values()}
    return [at[x] for x in xs]


def all_places(editor):
    return sorted(node.pos for node in editor.state.nodes.values())


def panel_lines(editor, hints=False):
    """What the panel says about the heights; with `hints` only what it could not check, else the rest."""
    found = []
    for widget in editor._outline._heights_frame.winfo_children():
        for part in (widget, *widget.winfo_children()):
            if part.winfo_class() == "Label":
                found.append(part.cget("text"))
    return [text for text in found if hints == ("could not check" in text or "different heights" in text)]


def arrow(editor, x, dx, dy):
    editor.state.selected_id = next(i for i, node in editor.state.nodes.items() if node.pos[0] == x)
    editor._onArrowKey(SimpleNamespace(), dx, dy)


def test_wild_pig_land_is_put_on_its_floors_and_put_back_holds_after_save_and_load(make_editor, tmp_path):
    rig = wild_pig_land(make_editor, tmp_path)  # T4, T14
    editor = rig.editor
    before = all_places(editor)
    assert wait(rig) == 30
    assert heights(editor, *LOWER) == [49] * 5 and heights(editor, 13, 29, 46) == [4, 4, 4]
    assert len(set(before) - set(all_places(editor))) == 7  # nothing else moved
    lines = panel_lines(editor)
    assert "Platform from x 18 to x 67: moved 5 points down by 3 to 4 px, onto the floor the minimap shows." in lines
    assert ropes.status(editor) == ("Helix moved 7 points onto the floor the minimap shows. Scroll down to \"Check of the "
                                    "outline\".")
    assert len(lines) == len(editor._outline.put_back_buttons) == 2 and editor.state.dirty
    assert len(drawn(editor, "editor_outline_cross")) == 2 * 7
    assert wait(rig) == 0  # nothing is due any more

    editor.state.current_file = str(tmp_path / "w.csv")
    editor._save()
    assert ("Helix moved 7 points onto the floor the minimap shows (at most 4 px). Put back works until you load another map "
            "or close the editor.") in rig.dialogs.infos[-1][1]
    editor._outline.put_back_buttons[lines.index(next(line for line in lines if "x 18" in line))].invoke()
    assert heights(editor, *LOWER) == [46, 46, 46, 46, 45] and heights(editor, 13, 46) == [4, 4]
    assert len(panel_lines(editor)) == 1 and answer_text(editor).startswith("Put back: 5 points stand where you had put them.")
    save_and_load(rig, tmp_path / "w.csv")
    assert "Helix moved" not in rig.dialogs.infos[-1][1]
    wait(rig)
    assert heights(editor, *LOWER) == [46, 46, 46, 46, 45] and heights(editor, 13, 46) == [4, 4]
    assert panel_lines(editor) == [] and not editor.state.dirty and drawn(editor, "editor_outline_cross") == []


def test_fossil_foundry_2_stands_right_and_the_wrong_map_moves_nothing(make_editor, tmp_path):
    rig = make_editor(frame=picture("ff2_minimap.png"))
    rig.editor.controller.agent.setCharacterClass(Kanna())
    for name in ("ff2_marked.csv", "ff2_marked.ropes.json"):
        shutil.copy(FIXTURES / name, tmp_path / name)
    ropes.load(rig, tmp_path / "ff2_marked.csv")
    assert wait(rig) == 30 and not rig.editor.state.dirty and panel_lines(rig.editor) == []
    rig.editor.sharedInfo.minimap_frame = np.roll(picture("ff2_minimap.png"), 41, axis=0)  # another map of the same size
    ropes.load(rig, tmp_path / "ff2_marked.csv")
    assert wait(rig) == 30 and not rig.editor.state.dirty
    assert [line[:39] for line in panel_lines(rig.editor)] == ["Helix does not recognise this map on th"]


def five_too_high(make_editor, tmp_path):
    return wild_pig_land(make_editor, tmp_path, *((f"({x}, {y})", f"({x}, 44)") for x, y in
                                                  ((18, 46), (34, 46), (43, 46), (61, 46), (67, 45))))


def to_height_question(editor):
    """Answer the questions about floor that come first."""
    while editor._outline.view.questions:
        editor._outline.no_button.invoke()


@pytest.mark.parametrize("yes, after", [(True, 49), (False, 44)])
def test_a_larger_change_is_asked_and_both_answers_hold(make_editor, tmp_path, yes, after):
    rig = five_too_high(make_editor, tmp_path)
    editor, look = rig.editor, rig.editor._outline
    wait(rig)
    count = len(look.view.questions) + 1
    assert heights(editor, *LOWER) == [44] * 5 and look._count_label.cget("text") == f"Question 1 of {count}"
    to_height_question(editor)
    assert look._question_label.cget("text") == (
        "Platform from x 18 to x 67 (ringed on the map): the minimap shows a floor 5 px lower than your points here. Is it "
        "this platform?\nYour 5 points stand at y 44. On that floor (dashed line) they would stand at y 49. A larger y is lower "
        "on the map.\n"
        "Yes: Helix moves them there. No: they stay, and Helix does not move this platform or ask about its height again.")
    assert look.yes_button.cget("text") == "Yes, move the points" and look.no_button.cget("text") == "No, leave them"
    (look.yes_button if yes else look.no_button).invoke()
    assert heights(editor, *LOWER) == [after] * 5 and look._asked() is None
    save_and_load(rig, tmp_path / "w.csv")
    wait(rig)
    assert heights(editor, *LOWER) == [after] * 5 and look._asked() is None and not editor.state.dirty


def test_an_edit_right_before_the_answer_ends_the_question_about_the_height(make_editor, tmp_path):
    rig = five_too_high(make_editor, tmp_path)
    wait(rig)
    to_height_question(rig.editor)
    next(node for node in rig.editor.state.nodes.values() if node.pos == (18, 44)).pos = (20, 44)
    rig.editor._renderNodes()
    rig.editor._outline.yes_button.invoke()
    assert heights(rig.editor, 20, 34) == [44, 44] and rig.editor.state.kept == {}


def test_a_question_that_a_check_puts_under_his_mouse_takes_no_answer_at_once(make_editor, tmp_path):
    upper = ((91, 23, 28), (107, 22, 27), (121, 22, 27), (135, 22, 27), (146, 23, 28))
    rig = wild_pig_land(make_editor, tmp_path, *((f"({x}, {y})", f"({x}, {new})") for x, y, new in (
        *upper, (18, 46, 44), (34, 46, 44), (43, 46, 44), (61, 46, 44), (67, 45, 44))))
    editor, look = rig.editor, rig.editor._outline
    wait(rig)
    to_height_question(editor)
    first = look._shown
    assert look._count_label.cget("text") == "Question 1 of 2"
    covered = picture("wpl_minimap.png")
    x0, x1 = first.key[0][1][0], first.key[-1][1][0]
    y0 = min(first.new_ys)
    covered[y0 - 1:y0 + 8, x0:x1 + 1] = 40  # something of the game stands before that floor
    editor.sharedInfo.minimap_frame = covered
    editor._findRopes()
    ropes.run_scan(rig)
    assert look._shown not in (first, None)
    before = all_places(editor)
    look.yes_button.invoke()
    assert all_places(editor) == before
    wait(rig, "_onRead")
    look.yes_button.invoke()
    assert all_places(editor) != before


def test_an_arrow_up_on_a_moved_point_is_a_no_and_sideways_is_not(make_editor, tmp_path):
    rig = wild_pig_land(make_editor, tmp_path)
    editor = rig.editor
    editor.state.nodes[90] = EditorNode(90, "orange_node", (43, 46))  # two points at one place go together
    edited(editor)
    wait(rig)
    assert [node.pos for node in editor.state.nodes.values() if node.pos[0] == 43] == [(43, 33), (43, 49), (43, 49)]
    arrow(editor, 34, 0, -1)
    assert keptPlaces(editor.state) == {(34, 48)}
    arrow(editor, 13, 1, 0)
    assert keptPlaces(editor.state) == {(34, 48)}
    wait(rig, "_onSettled", "_onIdle")
    assert heights(editor, *LOWER) == [49, 48, 49, 49, 49]
    assert len(drawn(editor, "editor_outline_cross")) == 2 * 6
    editor.state.ropes.append(RopeMark(18, 25, 49))
    edited(editor)
    assert any(line.endswith("minimap shows. 1 point is now too near a rope: move it sideways.") for line in panel_lines(editor))


def test_a_platform_is_left_alone_while_he_is_at_work_on_it(make_editor, tmp_path):
    rig = wild_pig_land(make_editor, tmp_path)
    editor = rig.editor
    ropes.click(editor, 61, 46)  # selects the stop on the lower floor
    editor.window.update()
    editor._status_label.event_generate("<Button-1>")
    assert not editor._outline._idle  # a click anywhere counts
    wait(rig)
    assert heights(editor, *LOWER) == [46, 46, 46, 46, 45] and heights(editor, 13, 46) == [4, 4]
    assert wait(rig, "_onSettled", "_onIdle") == 30  # 3 s without a click or a key
    assert heights(editor, *LOWER) == [49] * 5


def test_an_edit_while_the_picture_is_taken_waits_for_a_new_picture(make_editor, tmp_path):
    rig = wild_pig_land(make_editor, tmp_path)
    editor = rig.editor
    editor._outline.refresh()
    for item in [item for item in rig.scheduled if item[1] == editor._outline._onSettled]:
        item[1](*item[2])
    ropes.run_scan(rig, limit=10)
    move(editor, 34, (35, 46))
    ropes.run_scan(rig)
    assert heights(editor, 18, 35) == [46, 46] and heights(editor, 13, 46) == [4, 4]
    assert wait(rig) == 30 and heights(editor, 18, 35) == [49, 49]


def test_heights_wait_until_the_minimap_is_there(make_editor, tmp_path):
    rig = wild_pig_land(make_editor, tmp_path)
    editor = rig.editor
    editor.sharedInfo.minimap_lost = True
    assert wait(rig) == 0 and panel_lines(editor) == ["Heights are checked when the game shows this map."]
    editor.sharedInfo.minimap_lost = False
    assert wait(rig, "_onRetry") == 30
    assert heights(editor, *LOWER) == [49] * 5 and len(panel_lines(editor)) == 2
    ropes.load(rig, tmp_path / "w.csv")
    editor._findRopes()  # the button: its picture serves the heights too
    assert ropes.run_scan(rig) == 30 and heights(editor, *LOWER) == [49] * 5


# --- where she stood ------------------------------------------------------------------------------------------------


def stand(rig, *places, frame=None):
    """She stands at each place in turn, for 0.6 s, on the picture of the game; at the last one she stays."""
    icon, mask = (np.array(Image.open(f"assets/chr/{name}.png").convert(mode)) for name, mode in (("chr", "RGB"),
                                                                                                   ("chr_mask", "L")))
    clock = rig.clock
    while wait(rig):  # the checks after the last edit are over
        pass
    for x, y in places:
        shown = (picture("wpl_minimap.png") if frame is None else frame).copy()
        height, width = mask.shape
        there = shown[y - 3 - height // 2:, x - width // 2:][:height, :width]
        there[mask > 0] = icon[mask > 0]
        rig.editor.sharedInfo.minimap_frame = shown
        for _ in range(3):
            clock[0] += 0.3
            rig.editor._outline._watch()


@pytest.fixture
def pig(make_editor, tmp_path, monkeypatch):
    """Wild Pig Land after the check that follows its load."""
    clock = [100.0]
    monkeypatch.setattr(outline_panel, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    rig = wild_pig_land(make_editor, tmp_path)
    rig.clock = clock
    wait(rig)
    return rig


def test_a_platform_the_picture_cannot_read_is_put_where_she_stands_at_both_ends(pig, tmp_path):
    editor = pig.editor
    assert [line.split(". ")[0] for line in panel_lines(editor, hints=True)] == [
        "Helix could not check the height of these 2 platforms: x 44 to 60 (y 16 to 17), x 43 to 70 (y 32 to 34)",
        "Helix could not check the height of these 2 platforms: x 33 (y 29), x 17 (y 25)"]
    assert all("That does not mean that they are wrong." in line and "else leave them" in line
               for line in panel_lines(editor, hints=True))  # a step beside others can't be read wherever she stands
    stand(pig, (45, 20))
    assert ropes.run_scan(pig) == 30 and heights(editor, 44) == [17] and "x 44" in panel_lines(editor, hints=True)[0]
    stand(pig, (58, 19))
    assert ropes.run_scan(pig) == 30  # no click and no edit
    assert [pos for pos in all_places(editor) if pos[0] in (44, 60)] == [(44, 20), (60, 19), (60, 32)]
    assert ("Platform from x 44 to x 60: moved 2 points down by 3 px, onto the floor she stands on.") in panel_lines(editor)
    assert "x 44" not in panel_lines(editor, hints=True)[0]
    editor.state.current_file = str(tmp_path / "w.csv")
    editor._save()
    assert "onto the floor the minimap shows or the floor she stands on (at most 4 px)" in pig.dialogs.infos[-1][1]


def test_different_heights_at_the_two_ends_are_told_and_nothing_moves(pig):
    stand(pig, (45, 20), (58, 16))
    before = all_places(pig.editor)
    ropes.run_scan(pig)
    assert all_places(pig.editor) == before
    assert panel_lines(pig.editor, hints=True)[-1].startswith(
        "Platform from x 44 to x 60: she stood at different heights along this platform, so Helix can't tell its height.")


@pytest.mark.parametrize("yes", [True, False])
def test_after_a_wrong_correction_she_is_asked_about_and_both_answers_hold(pig, tmp_path, yes):
    editor, look = pig.editor, pig.editor._outline  # T11, last row; T14
    stand(pig, (20, 46), (66, 46))
    ropes.run_scan(pig)
    assert heights(editor, *LOWER) == [49] * 5
    to_height_question(editor)
    assert look._question_label.cget("text").startswith(
        "Platform from x 18 to x 67 (ringed on the map): she stands 4 px higher than your points here. Is she standing on this "
        "platform?\nYour 5 points stand at y 49. Where she stands (dashed line) they would stand at y 45 to 46.")
    assert look.no_button.cget("text") == "No, on another floor"
    (look.yes_button if yes else look.no_button).invoke()
    after = [46, 46, 46, 46, 45] if yes else [49] * 5
    assert heights(editor, *LOWER) == after and look._asked() is None
    assert len(keptPlaces(editor.state)) == (5 if yes else 0)
    if not yes:
        assert answer_text(editor).endswith("If that floor is not on your map yet, outline it.")
    stand(pig, (21, 46))
    ropes.run_scan(pig)
    assert heights(editor, *LOWER) == after and look._asked() is None  # nor does another stay ask again
    save_and_load(pig, tmp_path / "w.csv")
    wait(pig)  # the picture says 49
    assert heights(editor, *LOWER) == after and look._asked() is None and not editor.state.dirty


def test_on_an_unknown_map_she_is_asked_about_and_what_she_told_there_ends_with_it(pig, tmp_path):
    editor, look = pig.editor, pig.editor._outline
    other = np.roll(picture("wpl_minimap.png"), 31, axis=0)
    stand(pig, (45, 20))
    pig.editor.sharedInfo.minimap_frame = other
    ropes.load(pig, tmp_path / "w.csv")
    wait(pig)
    to_height_question(editor)
    assert panel_lines(editor)[0].startswith("Helix does not recognise this map") and look._asked() is None
    stand(pig, (20, 49), (66, 49), (45, 20), frame=other)
    ropes.run_scan(pig)
    assert heights(editor, *LOWER) == [46, 46, 46, 46, 45] and look._asked().source == "dot"
    pig.editor.sharedInfo.minimap_frame = picture("wpl_minimap.png")
    editor._findRopes()
    ropes.run_scan(pig)
    assert look._asked() is None and heights(editor, *LOWER) == [49] * 5 and heights(editor, 13) == [4]
    stand(pig, (58, 19))
    ropes.run_scan(pig)
    assert "x 44" in panel_lines(editor, hints=True)[0]  # the stay at the other end was on the other map
