"""The profile editor (DES-B7 2.9, unit E1) and its button in the main window."""
import tkinter as tk

import pytest

import src.gui.profile_editor as profile_editor
from src.gui.setup_rows import PROFILE_EDITOR_OPEN_TEXT
from src.input.protocol import Key
from src.profile.profile import SkillSetting, load_profile
from test_farm_tab import farm  # noqa: F401
from test_gui_startup import make_gui  # noqa: F401
from test_route_tab import make_rig  # noqa: F401

KEYS = {"summon_oni": Key.W, "evils_end": Key.R, "soul_shatter_icon": Key.Q}


@pytest.fixture(autouse=True)
def no_window_on_the_screen(monkeypatch):
    """The editor is a window of its own, which the withdrawn root does not hide: withdraw it before Tk shows it."""
    made = tk.Toplevel.__init__

    def withdrawn(self, *args, **options):
        made(self, *args, **options)
        self.withdraw()

    monkeypatch.setattr(tk.Toplevel, "__init__", withdrawn)


@pytest.fixture
def answers(monkeypatch):
    """The "Save before closing?" box, never a real one: it gives `answers[0]` and counts the asks."""
    box = [None, 0]

    def ask(*_args, **_options):
        box[1] += 1
        return box[0]

    monkeypatch.setattr(profile_editor.messagebox, "askyesnocancel", ask)
    return box


def opened(farm, **profile):  # noqa: F811
    rig = farm(keys=KEYS, skills={}, hp_key=Key.N1, **profile)
    rig.gui.rows.edit_profile_button.invoke()
    return rig, rig.gui.rows.profile_editor


def test_what_he_changes_is_saved_and_nothing_else(farm):  # noqa: F811
    rig, editor = opened(farm, minutes=30.0)
    before = load_profile(rig.profile).unwrap()
    assert list(editor.skills) == ["summon_oni", "peacocks_plumage", "order_spinning_strike", "evils_end",
                                   "soul_shatter_icon"]  # Kanna's skills at level 53
    assert not {"LEFT", "RIGHT", "UP", "DOWN"} & set(profile_editor.PICKABLE)
    oni = editor.skills["summon_oni"]
    assert (oni.key.get(), oni.duration.get(), oni.cooldown.get()) == ("W", "55", "60")
    editor.keys["mp_key"].set("1")  # one potion for both bars (H260)
    editor.skills["peacocks_plumage"].key.set("2")
    editor.skills["evils_end"].on.set(False)
    oni.cooldown.set("90")
    assert editor.window.title() == "Profile: main *"
    editor.save_button.invoke()
    assert editor.status_var.get() == "Saved." and editor.window.title() == "Profile: main"
    saved = load_profile(rig.profile).unwrap()
    assert saved.keys == KEYS | {"peacocks_plumage": Key.N2}
    assert saved.skills == {"summon_oni": SkillSetting(cooldown_s=90.0), "evils_end": SkillSetting(on=False)}
    assert (saved.hp_key, saved.mp_key) == (Key.N1, Key.N1)
    assert (saved.level, saved.minutes, saved.move_keys, saved.rune) == (
        before.level, 30.0, before.move_keys, before.rune)

    oni.cooldown.set("")  # back to the usual number: the file says nothing again, the box shows 60
    assert editor.save() and oni.cooldown.get() == "60"
    assert load_profile(rig.profile).unwrap().skills["summon_oni"] == SkillSetting()


def test_a_save_that_cannot_be_says_why_and_keeps_the_file(farm):  # noqa: F811
    rig, editor = opened(farm)
    file = rig.profile.read_bytes()
    editor.skills["evils_end"].key.set("W")
    assert not editor.save()
    assert editor.status_var.get() == ("Evil's End Talisman: the key W is also bound at Summon Oni; give one of the two "
                                       "another key. Nothing was written.")
    editor.skills["evils_end"].key.set("R")
    for text in ("soon", "-1"):
        editor.skills["evils_end"].cooldown.set(text)
        assert not editor.save()
        assert editor.status_var.get() == (
            "Evil's End Talisman, cooldown: write a number of seconds, 0 or more. Nothing was saved.")
    editor.skills["evils_end"].cooldown.set("8")
    editor.skills["summon_oni"].duration.set("0")
    assert not editor.save()
    assert editor.status_var.get() == "Summon Oni, duration: write a number of seconds above 0. Nothing was saved."
    assert rig.profile.read_bytes() == file and editor.unsaved


def test_closing_with_unsaved_changes_asks(farm, answers):  # noqa: F811
    rig, editor = opened(farm)
    editor.close_button.invoke()
    assert not editor.window.winfo_exists() and answers[1] == 0  # nothing changed: no question

    rig.gui.rows.edit_profile_button.invoke()
    editor, file = rig.gui.rows.profile_editor, rig.profile.read_bytes()
    editor.keys["interact_key"].set("T")
    editor.close()  # Cancel
    assert editor.window.winfo_exists() and answers[1] == 1
    answers[0] = False
    editor.close()
    assert not editor.window.winfo_exists() and rig.profile.read_bytes() == file

    rig.gui.rows.edit_profile_button.invoke()
    editor, answers[0] = rig.gui.rows.profile_editor, True
    editor.keys["interact_key"].set("T")
    editor.close()
    assert not editor.window.winfo_exists() and load_profile(rig.profile).unwrap().interact_key == Key.T


def test_start_waits_for_the_editor_and_a_broken_profile_opens_none(farm, monkeypatch):  # noqa: F811
    rig, editor = opened(farm)
    tab, rows = rig.tab, rig.gui.rows
    tab.drainEvents()
    assert tab.status_var.get() == PROFILE_EDITOR_OPEN_TEXT and tab.start_button.cget("state") == "disabled"
    shown = []
    monkeypatch.setattr(editor, "show", lambda: shown.append(True))
    rows.edit_profile_button.invoke()
    assert rows.profile_editor is editor and shown == [True]  # one window
    editor.close()
    tab.drainEvents()
    assert tab.start_button.cget("state") == "normal"

    rig.profile.write_text("{", encoding="utf-8")
    rows.edit_profile_button.invoke()
    assert not rows.profile_editor.window.winfo_exists()
    assert tab.status_var.get().startswith("This profile cannot be used: this is not a UTF-8 JSON file")
