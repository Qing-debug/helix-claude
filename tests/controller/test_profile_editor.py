"""The profile editor (DES-B7 2.9, unit E1) and its button in the main window."""
import tkinter as tk
from types import SimpleNamespace

import pytest

import src.gui.profile_editor as profile_editor
from src.gui.setup_rows import PROFILE_EDITOR_OPEN_TEXT
from src.input.protocol import Key
from src.profile.profile import SkillSetting, load_profile
from test_farm_tab import farm, write_profile  # noqa: F401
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
    monkeypatch.setattr(tk.Toplevel, "deiconify", lambda self: None)


@pytest.fixture
def answers(monkeypatch):
    """The "Save before closing?" box, never a real one: it gives `answers[0]` and counts the asks."""
    box = [None, 0]

    def ask(*_args, **_options):
        box[1] += 1
        return box[0]

    monkeypatch.setattr(profile_editor.messagebox, "askyesnocancel", ask)
    return box


@pytest.fixture
def boxes(monkeypatch):
    """The name and level boxes, never real ones: each gives the next of `answers`; `asked` holds what they said."""
    state = SimpleNamespace(answers=[], asked=[])

    def ask(_title, prompt, **_options):
        state.asked.append(prompt)
        return state.answers.pop(0)

    monkeypatch.setattr(profile_editor.simpledialog, "askstring", ask)
    monkeypatch.setattr(profile_editor.simpledialog, "askinteger", ask)
    return state


def opened(farm, **profile):  # noqa: F811
    rig = farm(keys=KEYS, skills={}, hp_key=Key.N1, **profile)
    rig.gui.rows.edit_profile_button.invoke()
    return rig, rig.gui.rows.profile_editor


def shown(boxes) -> bool:
    return all(widget.winfo_manager() == "grid" for widget in boxes.row)


def test_what_he_changes_is_saved_and_nothing_else(farm):  # noqa: F811
    rig, editor = opened(farm, minutes=30.0)
    before = load_profile(rig.profile).unwrap()
    assert [id for id, boxes in editor.skills.items() if shown(boxes)] == [
        "summon_oni", "peacocks_plumage", "order_spinning_strike", "evils_end", "soul_shatter_icon"]  # at level 53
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


def test_the_level_and_the_limits_are_saved_and_the_rows_follow(farm):  # noqa: F811
    rig, editor = opened(farm, minutes=30.0, pickup_key=Key.Z, mp_low=0.35)
    rows = rig.gui.rows
    tengu, icon = editor.skills["summon_tengu"], editor.skills["soul_shatter_icon"]
    assert not shown(tengu) and rows.minutes_var.get() == "30"
    assert editor.later_var.get() == "Later: Summon Tengu, Soul-Shatter Talisman: Spirit from level 60"
    editor.level_var.set("60")
    assert shown(tengu) and shown(icon) and editor.unsaved
    assert icon.name.cget("text").endswith("not a skill at level 60: set its key to (none)")
    editor.level_var.set("5")  # on the way to "54": the class cannot move at 5, so nothing on the window moves
    assert shown(tengu) and icon.name.cget("text").endswith("not a skill at level 60: set its key to (none)")
    editor.level_var.set("54")
    assert not shown(tengu)
    for entry, text in (("hp_low", "65"), ("mp_low", ""), ("hp_before_rune", "90")):
        editor.parts[entry].set(text)
    editor.solve_runes_var.set(False)
    editor.loot_var.set("key")
    editor.minutes_var.set("20")
    assert editor.save()
    saved = load_profile(rig.profile).unwrap()
    assert (saved.level, saved.hp_low, saved.mp_low, saved.hp_before_rune) == (54, 0.65, 0.2, 0.9)
    assert (saved.loot, saved.solve_runes, saved.minutes) == ("key", False, 20.0)
    assert editor.parts["mp_low"].get() == "20" and rows.minutes_var.get() == "20"  # the main window shows the new limit

    rows.minutes_var.set("5")  # typed by him: a save that leaves the profile's minutes alone leaves it too
    editor.keys["interact_key"].set("T")
    assert editor.save() and rows.minutes_var.get() == "5"


def test_a_level_or_a_limit_that_cannot_be_says_why(farm):  # noqa: F811
    rig, editor = opened(farm)
    file = rig.profile.read_bytes()
    for var, text, said in (
            (editor.level_var, "", "Level: write a whole number from 1 to 300. Nothing was saved."),
            (editor.level_var, "5", "Level: Kanna has no moves before level 10. Nothing was written."),
            (editor.parts["hp_low"], "0.5", "Drink the HP potion below: write a percentage from 1 to 100, for example "
                                            "50, or 0 for never. Nothing was saved."),
            (editor.parts["mp_low"], "12,5", "Drink the MP potion below: write a percentage from 1 to 100, for example "
                                             "50 (use a point, not a comma), or 0 for never. Nothing was saved."),
            (editor.minutes_var, "0", "Stop a farm run after: write a number of minutes above 0, or leave the box "
                                      "empty for no limit. Nothing was saved.")):
        before = var.get()
        var.set(text)
        assert not editor.save() and editor.status_var.get() == said
        var.set(before)
    editor.loot_var.set("key")  # this profile has no pick-up key
    assert not editor.save() and editor.status_var.get() == profile_editor.NO_PICKUP_KEY
    assert rig.profile.read_bytes() == file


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


def test_a_file_that_was_changed_meanwhile_is_not_overwritten(farm):  # noqa: F811
    rig, editor = opened(farm)
    editor.keys["interact_key"].set("T")
    assert editor.save() and editor.save()  # its own save is no change from outside
    write_profile(rig.profiles, level=54)
    file = rig.profile.read_bytes()
    editor.keys["interact_key"].set("Y")
    assert not editor.save() and editor.status_var.get() == profile_editor.CHANGED_OUTSIDE
    assert rig.profile.read_bytes() == file


def test_the_wheel_over_a_closed_box_picks_no_other_key(farm):  # noqa: F811
    _, editor = opened(farm)
    jump = next(box for group in editor.body.winfo_children() for box in group.winfo_children()
                if box.winfo_class() == "TCombobox")
    jump.event_generate("<MouseWheel>", delta=-120)
    assert jump.get() == "ALT" and not editor.unsaved


@pytest.mark.parametrize("height", [768, 1080])
def test_save_is_on_the_screen_when_the_rows_are_not(farm, monkeypatch, height):  # noqa: F811
    monkeypatch.setattr(tk.Toplevel, "winfo_screenheight", lambda self: height)
    _, editor = opened(farm, level=200)
    editor.window.update_idletasks()
    assert editor.body.winfo_reqheight() > height * 0.85  # else this shows nothing
    assert editor.window.winfo_reqheight() <= height * 0.87  # the buttons' own margins
    assert not str(editor.save_button).startswith(str(editor.body))
    editor.body.master.configure(yscrollincrement=20)  # a hidden canvas is 1 px high, and a step is a tenth of that
    editor.window.event_generate("<MouseWheel>", delta=-120)
    assert editor.body.master.yview()[0] > 0.0


@pytest.mark.parametrize("at, place", [
    ((200, 10, 1120), (200, 10)),  # there is room: at Helix's place
    ((200, 700, 1120), (200, 18)),  # up, until the lower edge is on the screen, also from far down
    ((900, 10, 1120), (873, 10)),  # and left
    ((-8, -8, 1936), (0, 0)),  # a maximized window
    ((2000, 300, 1120), (2000, 300)),  # a monitor to the right, whose size Tk does not know
    ((200, 1100, 1120), (200, 1100)),  # and one below
])
def test_the_editor_opens_at_helix_and_on_the_screen(at, place):
    assert profile_editor.opening_place(at, (1047, 900), (1920, 1080)) == place


def test_it_opens_over_helix_and_moves_up_when_its_rows_grow(farm, monkeypatch):  # noqa: F811
    places = []
    monkeypatch.setattr(tk.Toplevel, "geometry", lambda self, new=None: places.append(new))
    monkeypatch.setattr(tk.Toplevel, "winfo_screenwidth", lambda self: 1920)
    monkeypatch.setattr(tk.Toplevel, "winfo_screenheight", lambda self: 1080)
    rig = farm(keys=KEYS, skills={}, hp_key=Key.N1)
    for name, value in (("winfo_x", 300), ("winfo_y", 700), ("winfo_width", 1120)):
        monkeypatch.setattr(rig.gui.gui, name, lambda value=value: value)
    rig.gui.rows.edit_profile_button.invoke()
    editor = rig.gui.rows.profile_editor
    y = max(0, 918 - editor.window.winfo_reqheight())  # 918 = the 85 % of 1080 lines that the window takes at most
    assert places == [f"+300+{y}"]
    for name, value in (("winfo_x", 300), ("winfo_y", y), ("winfo_width", 1000)):
        monkeypatch.setattr(editor.window, name, lambda value=value: value)  # as if it stood there
    editor.level_var.set("200")
    assert places[-1] == f"+300+{max(0, 918 - editor.window.winfo_reqheight())}" and places[-1] != places[0]


def test_a_copy_holds_what_the_window_shows_and_takes_no_name_that_will_not_do(farm, boxes):  # noqa: F811
    rig, editor = opened(farm)
    file = rig.profile.read_bytes()
    editor.keys["interact_key"].set("T")
    boxes.answers = ["a/b", "nul", "MAIN", " second "]  # Windows takes none of the first three as a new file
    editor.copy_button.invoke()
    assert [prompt.split("\n")[0] for prompt in boxes.asked[1:]] == [
        "A name is 1 to 60 letters, digits, spaces, - or _. Write such a name.",
        "Windows keeps the name nul for itself. Write another name.",
        "There is a profile file of the name MAIN already. Write another name."]
    assert rig.profile.read_bytes() == file
    copy = load_profile(rig.profiles / "second.json").unwrap()
    assert (copy.interact_key, copy.keys, copy.level) == (Key.T, KEYS, 53)
    second, rows = rig.gui.rows.profile_editor, rig.gui.rows
    assert not editor.window.winfo_exists() and second.path.stem == rows.profile_var.get() == "second"
    assert not second.unsaved
    assert second.status_var.get() == "This is the copy, with your unsaved changes; main is as you last saved it."


def test_new_makes_a_profile_with_no_skill_keys(farm, boxes, answers):  # noqa: F811
    rig, editor = opened(farm)
    rows = rig.gui.rows
    editor.keys["interact_key"].set("T")
    editor.new_button.invoke()  # "Save before closing?": Cancel, so no name is asked
    assert answers[1] == 1 and boxes.asked == [] and editor.window.winfo_exists()

    answers[0] = False
    editor.close()
    rig.profile.unlink()
    rows.recheck_files()  # as at a start with no profile file
    boxes.answers = [None]
    rows.edit_profile_button.invoke()  # Cancel: nothing is made
    assert list(rig.profiles.iterdir()) == []
    boxes.answers = ["first", 5, 54]  # Kanna has no moves at level 5
    rows.edit_profile_button.invoke()
    assert boxes.asked[-1].split("\n")[0] == "Kanna has no moves before level 10."
    made = load_profile(rig.profiles / "first.json").unwrap()
    assert (made.level, made.keys) == (54, {})
    assert rows.profile_editor.path.stem == rows.profile_var.get() == "first"

    boxes.answers = ["other", 60]
    rows.profile_editor.new_button.invoke()  # from the editor too
    assert load_profile(rig.profiles / "other.json").unwrap().level == 60
    assert rows.profile_editor.path.stem == rows.profile_var.get() == "other"


def test_with_only_a_broken_profile_he_reads_why_and_can_make_a_new_one(farm, boxes):  # noqa: F811
    rig = farm(keys=KEYS, skills={})
    rows = rig.gui.rows
    rig.profile.write_text("{", encoding="utf-8")
    rows._profile = None  # as at a start of Helix: none was chosen before
    rows.recheck_files()
    rig.tab.drainEvents()
    assert rig.tab.status_var.get().startswith("This profile cannot be used: this is not a UTF-8 JSON file")
    boxes.answers = [None]
    rows.edit_profile_button.invoke()
    assert boxes.asked[0].replace("\n", " ").startswith(
        "The file main.json in Helix's folder profiles cannot be used: this is not a UTF-8 JSON file")
    assert boxes.asked[0].endswith("\n\nName of the new profile:") and max(map(len, boxes.asked[0].split("\n"))) <= 90
    assert [path.name for path in rig.profiles.iterdir()] == ["main.json"]


def test_a_long_text_beside_save_does_not_push_it_off_the_screen_and_saved_moves_nothing(farm, monkeypatch):  # noqa: F811
    monkeypatch.setattr(tk.Toplevel, "winfo_screenheight", lambda self: 1080)
    _, editor = opened(farm, level=200)
    before = editor._bottom.winfo_reqheight()
    editor.parts["mp_low"].set("12,5")
    assert not editor.save()
    assert editor._bottom.winfo_reqheight() > before  # else this shows nothing
    assert editor.window.winfo_reqheight() <= 1080 * 0.87
    places = []
    monkeypatch.setattr(tk.Toplevel, "geometry", lambda self, new=None: places.append(new))
    editor.parts["mp_low"].set("12")  # which takes the long text away
    editor.status_var.set("Saved.")
    assert places == []  # it stays where he dragged it


def test_another_profile_chosen_takes_the_place_of_the_first(farm, answers, monkeypatch):  # noqa: F811
    rig, first = opened(farm)
    rows, shown = rig.gui.rows, []
    monkeypatch.setattr(first, "show", lambda: shown.append(True))
    write_profile(rig.profiles, "other")
    rows.recheck_files()
    rows.profile_picker.current(1)
    rows._on_profile_picked()
    first.keys["interact_key"].set("T")
    rows.edit_profile_button.invoke()  # Cancel
    assert rows.profile_editor is first and shown == [True]
    answers[0] = False
    rows.edit_profile_button.invoke()
    assert not first.window.winfo_exists() and rows.profile_editor.path.stem == "other"


def test_closing_helix_asks_for_the_unsaved_changes_of_both_editors(farm, answers, monkeypatch):  # noqa: F811
    rig, editor = opened(farm)
    gui, closed = rig.gui, []
    monkeypatch.setattr(rig.tab, "onAppClose", closed.append)
    editor.keys["interact_key"].set("T")
    gui._onClose()  # Cancel
    assert editor.window.winfo_exists() and answers[1] == 1 and closed == []

    answers[0] = False
    map_window = tk.Toplevel(gui.gui)
    says = [False, True]
    gui.map_editor = SimpleNamespace(window=map_window, _okToClose=lambda: says.pop(0))
    gui._onClose()  # the profile editor goes, Cancel in the map editor
    assert not editor.window.winfo_exists() and map_window.winfo_exists() and closed == []
    gui._onClose()
    assert not map_window.winfo_exists() and gui.map_editor is None and closed == [gui.gui.destroy]
