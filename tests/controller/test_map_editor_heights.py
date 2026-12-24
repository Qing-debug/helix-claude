"""Heights in the map editor (OUTLINE spec 3 to 5, unit O4b): the points whose height the person chose himself, which the
file remembers in `# outline_kept=`. Shares the fixture of `test_map_editor_ropes.py` and the helpers of
`test_map_editor_outline.py`."""
import pytest

import test_map_editor_ropes as ropes
from src.gui.map_editor import MapEditor
from src.gui.outline_panel import keptPlaces
from test_map_editor_outline import edited, move, no, put, rowOf, save_and_load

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
