"""The panel about a farm run whose end nobody has looked at (DES-B7 2.5; unit A4), on real notes of `src.farm.needs_look`
in a temporary folder (`note_dir`, conftest.py)."""
import json
import os
import re
from datetime import datetime
from pathlib import Path

import pytest
from PIL import Image
from returns.pipeline import is_successful
from returns.result import Failure

from src.farm import needs_look
from src.farm.needs_look import complete_needs_look, mark_running, read_needs_look, remove_needs_look
from src.gui import farm_panel, route_tab
from src.gui.route_tab import NOTE_CHANGED_TEXT, NOTE_STAYS_TEXT
from src.gui.run_texts import LOOK_BEFORE_START_TEXT, LOOK_FIRST_TEXT
from src.route.session import RunEvent
from test_farm_tab import RUNNING, farm, has_keyboard, messages, post, started  # noqa: F401
from test_gui_startup import _frame, make_gui  # noqa: F401
from test_gui_window import _make_all
from test_route_tab import make_rig  # noqa: F401

WINDOW = "Something Helix does not know lay over the game for 1.0 s, 420x310 pixels at (470, 210)."
LOOK = "not clear: window 420x310 at (470, 210)"


def write_note(note_dir: Path, folder: Path, *, detail=WINDOW, look=LOOK, code=21, reason="unknown_window") -> Path:
    """The note, stop.json, session.json and picture of a run that ended by itself, as `close_run` leaves them."""
    folder.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (960, 540), "red").save(folder / "end.png")
    (folder / "session.json").write_text(json.dumps({"start_utc": "2026-12-22T21:40:00+00:00"}), encoding="utf-8")
    (folder / "stop.json").write_text(json.dumps({"reason": reason, "detail": detail}), encoding="utf-8")
    os.utime(folder / "stop.json", (1_800_000_000,) * 2)
    assert is_successful(complete_needs_look(folder, code, reason, detail, look, folder / "end.png", note_dir))
    return note_dir / "needs_look.json"


def panel_text(rig) -> str:
    return rig.tab.look_panel.text_label.cget("text")


def shown(rig) -> bool:
    return rig.tab.look_panel.frame.winfo_manager() == "pack"


def start_state(rig) -> str:
    rig.tab.drainEvents()
    return rig.tab.start_button.cget("state")


def test_panel_shows_what_happened_the_look_the_times_and_the_picture(farm, note_dir, tmp_path):  # noqa: F811
    write_note(note_dir, tmp_path / "old")
    rig = farm()
    began = datetime.fromisoformat("2026-12-22T21:40:00+00:00").astimezone()
    assert shown(rig) and rig.tab.look_panel.frame.cget("text") == "The last farm run needs a look"
    assert panel_text(rig).split("\n") == [
        WINDOW, "In the 2 s after the end a window lay over the game.",
        f"Run: {began:%Y-%m-%d %H:%M}, ended {datetime.fromtimestamp(1_800_000_000):%H:%M}"]
    photo = rig.tab.look_panel._photo
    assert (photo.width(), photo.height()) == (352, 198)
    assert rig.tab.look_panel.picture_label.cget("image") == str(photo)


@pytest.mark.parametrize("kind", ["farm", "walk"])
def test_no_run_of_either_kind_starts_until_the_button_is_pressed(farm, note_dir, tmp_path, kind):  # noqa: F811
    note = write_note(note_dir, tmp_path / "old")
    rig = farm()
    rig.gui.rows.choose_kind(kind)
    assert start_state(rig) == "disabled" and shown(rig) and rig.tab.status_var.get() == LOOK_FIRST_TEXT
    rig.tab.startRun()
    assert rig.builds == rig.sessions == [] and note.exists()

    rig.tab.look_panel.button.invoke()
    assert not shown(rig) and not note.exists() and rig.tab.look_panel._photo is None
    copy = json.loads((tmp_path / "old" / "needs_look_cleared.json").read_text(encoding="utf-8"))
    assert (copy["cleared_by"], copy["detail"]) == ("person", WINDOW)
    assert start_state(rig) == "normal" and rig.tab.status_var.get().startswith("Ready.")
    rig.tab.startRun()
    assert len(rig.builds) + len(rig.sessions) == 1


def test_a_note_that_appears_before_start_blocks(farm, note_dir, tmp_path):  # noqa: F811
    rig = farm()
    write_note(note_dir, tmp_path / "old")
    assert start_state(rig) == "normal" and not shown(rig)  # not read in every drain
    rig.tab.startRun()
    assert rig.builds == [] and rig.tab.worker is None and shown(rig)
    assert start_state(rig) == "disabled" and rig.tab.status_var.get() == LOOK_BEFORE_START_TEXT


def test_the_note_is_read_when_he_comes_back_to_the_window(farm, note_dir, tmp_path, monkeypatch):  # noqa: F811
    """Also when an agent has cleared it meanwhile."""
    rig = farm()
    note = write_note(note_dir, tmp_path / "old")
    has_keyboard(rig, monkeypatch, False)
    has_keyboard(rig, monkeypatch, True)
    assert shown(rig)
    note.unlink()
    has_keyboard(rig, monkeypatch, False)
    has_keyboard(rig, monkeypatch, True)
    assert not shown(rig) and start_state(rig) == "normal"


@pytest.mark.parametrize("folder, content, line", [
    ("run", None, None), ("", "{", "The note about the last run cannot be read.")], ids=["cut off", "damaged"])
def test_a_note_without_an_end_blocks_with_its_own_words(farm, note_dir, tmp_path, folder, content, line):  # noqa: F811
    assert is_successful(mark_running(tmp_path / "run", note_dir))
    if content is not None:
        (note_dir / "needs_look.json").write_text(content, encoding="utf-8")
    rig = farm()
    assert shown(rig) and rig.tab.look_panel.frame.cget("text") == "An earlier farm run did not end properly"
    noted = read_needs_look(note_dir)
    if line is None:  # which run it was: the next one that is cut off would else look the same
        line = f"Run: {datetime.fromisoformat(noted.written_at).astimezone():%Y-%m-%d %H:%M}"
    assert panel_text(rig) == f"{farm_panel.CUT_OFF_TEXT}\n{line}"
    assert any("the file cannot be read" in text for text in messages(rig)) == (content is not None)
    assert start_state(rig) == "disabled"
    rig.tab.look_panel.button.invoke()
    assert start_state(rig) == "normal"


def test_the_end_of_a_run_brings_the_panel_and_keeps_its_sentence(farm, note_dir):  # noqa: F811
    rig = farm()
    run = started(rig)
    assert is_successful(mark_running(run.settings.out, note_dir))
    post(rig, RUNNING)
    assert not shown(rig)
    write_note(note_dir, run.settings.out)
    post(rig, RunEvent("ended", "unknown_window/unknown_window", code=21))
    said = (f"Ended: {WINDOW} Look at the game now. If it shows a test, answer it yourself at once: Helix cannot do that. "
            'Then press "I have looked at the game".')
    assert shown(rig) and rig.tab.status_var.get() == said
    assert rig.tab.look_panel.button.cget("state") == "disabled"  # the worker is still there
    rig.threads[-1].alive = False
    assert start_state(rig) == "disabled" and start_state(rig) == "disabled"
    assert rig.tab.status_var.get() == said and rig.tab.look_panel.button.cget("state") == "normal"


def test_a_harmless_end_shows_no_panel(farm, note_dir):  # noqa: F811
    rig = farm()
    run = started(rig)
    assert is_successful(mark_running(run.settings.out, note_dir))
    post(rig, RUNNING)
    assert is_successful(remove_needs_look(run.settings.out, note_dir))
    post(rig, RunEvent("ended", "stopped/timer", code=0))
    rig.threads[-1].alive = False
    assert start_state(rig) == "normal" and not shown(rig)
    assert rig.tab.status_var.get() == "Ended: The time limit was reached."


def test_a_run_that_dies_without_a_word_shows_the_cut_off_note(farm, note_dir):  # noqa: F811
    rig = farm()
    assert is_successful(mark_running(started(rig).settings.out, note_dir))
    rig.threads[-1].alive = False
    assert start_state(rig) == "disabled" and shown(rig)
    assert rig.tab.status_var.get() == ("Ended: The run stopped unexpectedly. Press History to see the details. Look at the "
                                        'game, then press "I have looked at the game".')


def test_a_start_refused_for_the_note_says_look_first(farm, note_dir, tmp_path):  # noqa: F811
    """It appeared between the window's look and the session's own."""
    rig = farm()
    started(rig)
    write_note(note_dir, tmp_path / "other")
    rig.farms[-1].log("error: The last run's end has not been looked at: x. How to go on: python -m y", True)
    post(rig, RunEvent("ended", "none/", code=5))
    assert rig.tab.status_var.get() == LOOK_BEFORE_START_TEXT and shown(rig)


def test_failed_clear_keeps_the_panel(farm, note_dir, tmp_path, monkeypatch):  # noqa: F811
    note = write_note(note_dir, tmp_path / "old")
    rig = farm()
    monkeypatch.setattr(route_tab, "clear_after_person_looked", lambda state_dir: Failure("[WinError 32] in use"))
    rig.tab.look_panel.button.invoke()
    assert shown(rig) and note.exists() and "[WinError 32] in use" in messages(rig)
    assert start_state(rig) == "disabled" and rig.tab.status_var.get() == NOTE_STAYS_TEXT


def test_a_click_never_clears_a_note_he_has_not_seen(farm, note_dir, tmp_path):  # noqa: F811
    """The panel stands while the note was cleared elsewhere and a run from the command line wrote its own."""
    write_note(note_dir, tmp_path / "old").unlink()
    write_note(note_dir, tmp_path / "old")
    rig = farm()
    (note_dir / "needs_look.json").unlink()
    write_note(note_dir, tmp_path / "new", detail="She died.", code=20, reason="died", look="clear")
    rig.tab.look_panel.button.invoke()
    assert read_needs_look(note_dir).detail == "She died." and panel_text(rig).startswith("She died.\n")
    assert start_state(rig) == "disabled" and rig.tab.status_var.get() == NOTE_CHANGED_TEXT
    rig.tab.look_panel.button.invoke()
    assert read_needs_look(note_dir) is None and not shown(rig)


@pytest.mark.parametrize("cut_off", [False, True], ids=["another run's end", "the end of a run that was going"])
def test_a_note_that_came_up_under_the_click_is_not_cleared_by_it(farm, note_dir, tmp_path, monkeypatch, cut_off):  # noqa: F811
    """He presses the button from another window: the click first gives Helix the keyboard, which reads the note anew
    (`rereadFocus`), so the panel changes before the button is let go."""
    if cut_off:
        assert is_successful(mark_running(tmp_path / "new", note_dir))
    else:
        write_note(note_dir, tmp_path / "old")
    rig = farm()
    has_keyboard(rig, monkeypatch, False)
    (note_dir / "needs_look.json").unlink(missing_ok=cut_off)
    write_note(note_dir, tmp_path / "new", detail="She died.", code=20, reason="died", look="clear")
    has_keyboard(rig, monkeypatch, True)
    assert panel_text(rig).startswith("She died.\n")
    rig.tab.look_panel.button.invoke()
    assert read_needs_look(note_dir).detail == "She died." and shown(rig)
    assert rig.tab.status_var.get() == NOTE_CHANGED_TEXT
    rig.tab.look_panel.button.invoke()
    assert read_needs_look(note_dir) is None and not shown(rig)


def test_ctrl_c_in_a_command_line_run_has_a_sentence(farm, note_dir, tmp_path):  # noqa: F811
    folder = tmp_path / "cli"
    write_note(note_dir, folder, detail="The run ended with stopped (exit 0).", code=0, reason="stopped")
    (folder / "stop.json").write_text(json.dumps({"reason": "stopped", "trigger_source": "sigint"}), encoding="utf-8")
    assert panel_text(farm()).startswith("The run was stopped with Ctrl+C in its console.\n")


@pytest.mark.parametrize("damage", [Path.unlink, lambda path: path.write_bytes(b"\x89PNG broken")], ids=["gone", "damaged"])
def test_missing_picture_is_said(farm, note_dir, tmp_path, damage):  # noqa: F811
    write_note(note_dir, tmp_path / "old")
    damage(tmp_path / "old" / "end.png")
    rig = farm()
    label = rig.tab.look_panel.picture_label
    assert (label.cget("text"), label.cget("image")) == ("There is no picture of the end.", "") and shown(rig)


def test_nothing_but_the_button_clears():
    sources = {path.name: path.read_text(encoding="utf-8") for path in Path(route_tab.__file__).parent.glob("*.py")}
    calls = [name for name, text in sources.items() for _ in re.findall(r"clear_after_person_looked\(", text)]
    assert calls == ["route_tab.py"]
    others = r"clear_after_agent_look|remove_needs_look|complete_needs_look|_clear\b|\.unlink\(|os\.remove"
    assert not [name for name in ("route_tab.py", "farm_panel.py") if re.search(others, sources[name])]
    assert len(re.findall(r"self\._looked\b", sources["route_tab.py"])) == 1  # handed to the panel's button alone


def test_the_tests_never_look_at_the_real_note(farm, note_dir):  # noqa: F811
    assert farm().tab._state_dir == note_dir != needs_look.STATE_DIR


def test_a_low_window_keeps_the_button_whole(make_gui, note_dir, tmp_path):  # noqa: F811
    """Without it nobody could free Start."""
    write_note(note_dir, tmp_path / "old")
    gui, _, _ = make_gui(frame=_frame())
    tab, main = gui.route_tab, gui.main_frame
    tab.live_minimap.canvas.configure(width=648, height=1200)
    _make_all(main)
    main.pack_forget()
    main.pack_propagate(False)
    for height in (800, 1000):  # a low screen, and the window as it opens
        main.place(x=0, y=0, width=1120, height=height)
        gui.gui.update()
        for widget in (tab.look_panel.button, tab.runs_list, tab.stop_button):
            bottom = widget.winfo_rooty() + widget.winfo_height() - main.winfo_rooty()
            assert bottom <= height and widget.winfo_height() >= widget.winfo_reqheight(), widget
    assert tab.live_minimap.canvas.winfo_height() > 150  # he sees the game now beside its end
