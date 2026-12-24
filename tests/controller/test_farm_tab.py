"""A farm run in the main window (DES-B7 2.3, 2.4, 2.6; unit A3): the rows, Start, the "hands off" texts, the keyboard
rule and the live numbers. No board and no capture: a stand-in takes the place of `make_farm_session`."""
import dataclasses
import json
import shutil
from pathlib import Path
from types import SimpleNamespace

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success

import src.gui.setup_rows as setup_rows
from src.classes.table import CLASS_TABLE
from src.farm.session import FarmStatus, Mode, make_farm_session
from src.farm.summary import SUMMARY
from src.gui import run_texts
from src.gui.farm_panel import OLD_COLOR, SUMMARY_FILE
from src.gui.profiles import list_profiles
from src.gui.route_tab import FARM_BUILD_FAULT_TEXT, FARM_RECORDING_TEXT, READY_TEXT, RECORDING_TEXT, savedRuns
from src.input.protocol import Key
from src.profile.profile import new_profile, save_profile
from src.route.session import RunEvent, RunSession
from src.rune_solver.policy import RuneView
from test_gui_startup import make_gui  # noqa: F401
from test_route_tab import FakeSession, make_rig  # noqa: F401

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
MAP = "wild_boar_land"
SECOND = 1_000_000_000
STARTING = RunEvent("status", "Starting: Helix checks the game picture. Leave the mouse and the keyboard alone.")
RUNNING = RunEvent("running", "Running.")
NO_RUNE = RuneView(None, False, None, 0, 0, None, None)
STATUS = FarmStatus(t_ns=0, mode=Mode.FARM, lap=12, hp=0.82, mp=0.64, level=53, exp_gained=1_058_200,
                    exp_per_hour=2_500_000.0, casts=412, drinks=6, runes_solved=1, rune=NO_RUNE)


def write_profile(folder: Path, name="main", class_key="kanna", **changes) -> Path:
    folder.mkdir(exist_ok=True)
    profile = dataclasses.replace(new_profile("kanna", name, 53).unwrap(), class_key=class_key, **changes)
    path = folder / f"{name}.json"
    assert is_successful(save_profile(profile, path))
    return path


@pytest.fixture
def farm(make_rig, monkeypatch, tmp_path):  # noqa: F811
    """`farm(**profile)`: the window with Kanna, a map with farm points and one profile; Ready for a farm run.
    `rig.builds` are the calls of the stand-in for `make_farm_session`, whose answer is `rig.answer(session)`."""
    profiles = tmp_path / "profiles"
    monkeypatch.setattr(setup_rows, "PROFILES_DIR", profiles)

    def make(*, auto_proved=False, **profile):
        monkeypatch.setattr(setup_rows, "ALT_TAB_PROVED", auto_proved)
        path = write_profile(profiles, **profile)
        builds, sessions = [], []

        def make_farm(settings, shared, **options):
            builds.append((settings, options))
            made = FakeSession(settings, shared, options["on_event"], options["may_walk"], options["log"])
            sessions.append(made)
            return rig.answer(made)

        rig = make_rig(kind="farm", drain=False, make_farm=make_farm)
        rig.answer, rig.builds, rig.farms, rig.profile, rig.profiles = Success, builds, sessions, path, profiles
        for suffix in (".csv", ".kanna.farm.json"):
            shutil.copy(FIXTURES / f"{MAP}{suffix}", tmp_path / f"{MAP}{suffix}")
        rig.csv = tmp_path / f"{MAP}.csv"
        assert is_successful(rig.gui.controller.loadMap(rig.csv))
        rig.tab.drainEvents()
        return rig

    return make


def started(rig):
    rig.tab.startRun()
    assert rig.tab.worker is not None, rig.tab.status_var.get()
    return rig.farms[-1]


def post(rig, *events):
    for event in events:
        rig.farms[-1].on_event(event)
    rig.tab.drainEvents()


def has_keyboard(rig, monkeypatch, value):
    monkeypatch.setattr(rig.gui.gui, "focus_get", lambda: rig.tab.start_button if value else None)
    rig.tab.rereadFocus()


def messages(rig):
    return [message.text for message in rig.gui.message_log.since(0)]


# -- the rows --------------------------------------------------------------------------------------------------------------

def test_a_farm_run_is_ready_with_one_profile_and_farm_points(farm):
    rig = farm(minutes=30.0)
    rows = rig.gui.rows
    assert rig.tab.state == "ready" and rig.tab.start_button.cget("state") == "normal"
    assert rig.tab.status_var.get() == run_texts.farmText("ready", False)
    assert rows.farm_points_var.get() == "Farm points: 6 stops, made for Kanna. Attacks: as the farm points say"
    assert (rows.profile_var.get(), rows.minutes_var.get(), rows.laps_var.get()) == ("main", "30", "")
    assert rows.minutes_hint_var.get() == "(empty = 30, from the profile)"


def test_the_window_says_that_he_brings_the_game_to_the_front(farm):
    """The profile says "auto", but nobody has proved the Alt+Tab yet."""
    rig = farm(focus="auto")
    assert rig.gui.rows.focus_var.get() == setup_rows.CLICK_YOURSELF_TEXT
    rig.gui.rows.choose_kind("walk")
    assert rig.gui.rows.focus_var.get() == ""


def test_only_walk_needs_no_profile_and_no_farm_points(farm):
    rig = farm()
    rig.profile.write_text("{", encoding="utf-8")
    rig.gui.rows.recheck_files()
    rig.gui.rows.choose_kind("walk")
    rig.tab.drainEvents()
    assert rig.tab.status_var.get() == READY_TEXT and rig.gui.rows.laps_var.get() == "1"
    assert rig.tab.recording_label.cget("text") == RECORDING_TEXT != FARM_RECORDING_TEXT
    rig.tab.startRun()
    assert len(rig.sessions) == 1 and rig.builds == []


def test_profiles_of_another_class_are_left_out_and_broken_ones_stay(tmp_path, monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(CLASS_TABLE["kanna"], key="hero", name="Hero"))
    folder = tmp_path / "profiles"
    write_profile(folder, "her")
    write_profile(folder, "his", class_key="hero")
    (folder / "half.json").write_text("{", encoding="utf-8")
    entries = list_profiles(folder, "kanna")
    assert [entry.label for entry in entries] == ["half (cannot be used)", "her"]
    assert entries[0].error and str(folder) not in entries[0].error
    assert list_profiles(tmp_path / "missing", "kanna") == []


def test_what_is_wrong_with_the_profile_stands_on_the_status_line(farm):
    rig = farm()
    rows, tab = rig.gui.rows, rig.tab
    write_profile(rig.profiles, "second")
    rows._choose_profile(None)
    rows.recheck_files()
    tab.drainEvents()
    assert tab.status_var.get() == setup_rows.NO_PROFILE_CHOSEN_TEXT
    (rig.profiles / "second.json").write_text("{", encoding="utf-8")
    rows._read_profiles()  # the box opens
    rows.profile_picker.current(1)
    rows.profile_picker.event_generate("<<ComboboxSelected>>")
    rows._on_profile_picked()
    tab.drainEvents()
    assert tab.status_var.get().startswith("This profile cannot be used: this is not a UTF-8 JSON file")
    rig.profile.unlink()
    (rig.profiles / "second.json").unlink()
    rows.recheck_files()
    tab.drainEvents()
    assert tab.status_var.get() == (
        "There is no profile for Kanna yet: the file that says which key each skill is on belongs in the folder "
        f"{rig.profiles}. Ask Claude to make it there.")
    assert tab.start_button.cget("state") == "disabled"


def test_a_typed_time_stays_when_the_profile_is_read_again(farm):
    rig = farm(minutes=30.0)
    rig.gui.rows.minutes_var.set("5")
    rig.gui.rows.recheck_files()
    assert rig.gui.rows.minutes_var.get() == "5"


def test_a_chosen_profile_whose_file_is_gone_is_not_replaced_at_start(farm, monkeypatch):
    """The click on Start reads the files twice (the keyboard comes back, Start itself)."""
    rig = farm(minutes=30.0)
    has_keyboard(rig, monkeypatch, False)
    write_profile(rig.profiles, "other")
    rig.profile.unlink()
    has_keyboard(rig, monkeypatch, True)
    rig.tab.startRun()
    assert rig.builds == [] and rig.gui.rows.minutes_var.get() == "30"
    assert rig.tab.status_var.get() == f"This profile cannot be used: {setup_rows.PROFILE_GONE_TEXT}"
    rig.gui.rows.profile_picker.current(0)
    rig.gui.rows._on_profile_picked()
    started(rig)
    assert rig.builds[0][0].profile.name == "other.json"


def test_missing_and_unusable_farm_points_have_their_own_sentence(farm, monkeypatch):
    rig = farm()
    tab, rows = rig.tab, rig.gui.rows
    farm_file = rig.csv.with_name(f"{MAP}.kanna.farm.json")
    good = farm_file.read_bytes()
    has_keyboard(rig, monkeypatch, False)
    farm_file.write_text("{", encoding="utf-8")
    has_keyboard(rig, monkeypatch, True)  # he comes back to the window
    has_keyboard(rig, monkeypatch, False)
    has_keyboard(rig, monkeypatch, True)
    tab.drainEvents()
    text = tab.status_var.get()
    assert text.startswith("The farm points of this map cannot be used: ") and text.endswith("Ask Claude to repair them.")
    assert "python" not in text and str(rig.csv.parent) not in text
    assert rows.farm_points_var.get() == "Farm points: not usable"
    assert len([line for line in messages(rig) if "How to fix it" in line]) == 1  # the whole text, once
    farm_file.unlink()
    rows.recheck_files()
    tab.drainEvents()
    assert tab.state == "not_ready" and tab.status_var.get().startswith("The farm points of this map are gone since you")
    assert is_successful(rig.gui.controller.loadMap(rig.csv))  # he chooses the map again: farmed without them (H260)
    tab.drainEvents()
    assert tab.state == "ready"
    assert rows.farm_points_var.get() == "Farm points: none. Attacks: once after every teleport"
    rig.csv.write_text(rig.csv.read_text(encoding="utf-8").replace("# minimap_size=", "# "), encoding="utf-8")
    rows.recheck_files()
    tab.drainEvents()
    assert tab.state == "not_ready" and "Open it in the map editor" in tab.status_var.get()
    shutil.copy(FIXTURES / f"{MAP}.csv", rig.csv)
    farm_file.write_bytes(good)
    rows.recheck_files()
    tab.drainEvents()
    assert tab.state == "ready"


# -- Start -----------------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("focus", ["auto", "manual"])
def test_farm_start_passes_the_settings(farm, focus):
    rig = farm(focus=focus, minutes=30.0)
    rig.gui.rows.minutes_var.set("")
    rig.gui.rows.count_party_var.set(False)
    started(rig)
    settings, options = rig.builds[0]
    assert (settings.profile, settings.map_csv, settings.out) == (rig.profile, rig.csv, rig.out)
    assert settings.farm_file == rig.csv.with_name(f"{MAP}.kanna.farm.json")
    assert (settings.laps, settings.minutes, settings.seed, settings.count_party) == (None, None, None, False)
    assert settings.unattended is False and settings.looked_at is None
    assert (settings.focus, settings.countdown_s) == ("manual", 5)  # no Alt+Tab before it is proved
    assert options["capture_running"] is True and options["sigint"] is False
    assert rig.sessions == []


def test_a_proved_alt_tab_goes_by_the_profile_and_has_no_countdown(farm):
    rig = farm(auto_proved=True, focus="auto")
    assert rig.gui.rows.focus_var.get() == ""
    started(rig)
    assert (rig.builds[0][0].focus, rig.builds[0][0].countdown_s) == (None, 0.0)


@pytest.mark.parametrize("farm_file", [True, False])
def test_the_real_factory_takes_what_the_window_gives(farm, farm_file):
    """`make_farm_session` itself builds the run (it opens no link and starts nothing); the worker is a fake."""
    rig = farm(keys={"soul_shatter_icon": Key.S})
    if not farm_file:
        rig.csv.with_name(f"{MAP}.kanna.farm.json").unlink()
        assert is_successful(rig.gui.controller.loadMap(rig.csv))  # chosen again, without its farm points
    rig.shared.screen_period_s = 0.2
    rig.tab._make_farm = make_farm_session
    rig.tab.startRun()
    assert isinstance(rig.tab.session, RunSession), rig.tab.status_var.get()


def test_a_failed_build_is_said_and_no_worker_starts(farm):
    rig = farm()
    rig.answer = lambda session: Failure("the profile has no key for the jump")
    rig.tab.startRun()
    rig.tab.drainEvents()
    assert rig.tab.status_var.get() == "Could not start: the profile has no key for the jump"
    assert rig.tab.worker is None and rig.threads == [] and rig.tab.start_button.cget("state") == "normal"

    def broken(session):
        raise RuntimeError("no luck")
    rig.answer = broken
    rig.tab.startRun()
    assert rig.tab.status_var.get() == FARM_BUILD_FAULT_TEXT and rig.tab.worker is None
    assert any("RuntimeError: no luck" in line for line in messages(rig))


def test_farm_points_that_went_after_the_last_look_refuse_the_start(farm):
    rig = farm()
    rig.csv.with_name(f"{MAP}.kanna.farm.json").unlink()
    rig.tab.startRun()
    assert rig.builds == [] and rig.tab.status_var.get() == (
        f"The farm points of this map are gone since you chose it. Put {MAP}.kanna.farm.json back, or choose the map "
        "again to farm without them.")


@pytest.mark.parametrize("auto", [True, False])
def test_hands_off_stands_from_the_click_on_start_to_the_end(farm, auto):
    rig = farm(auto_proved=True, focus="auto" if auto else "manual")
    tab = rig.tab
    started(rig)
    said = [tab.status_var.get()]
    post(rig, RunEvent("status", "Connecting to the board..."))
    assert tab.state == "connecting" and tab.status_var.get() == said[0] == run_texts.farmText("connecting", auto)
    if not auto:
        post(rig, RunEvent("countdown", "Starting in 5 s", seconds_left=5))
        said.append(tab.status_var.get())
        assert tab.state == "countdown" and said[-1].endswith("Starting in 5 ... F12 stops.")
    post(rig, STARTING)
    assert tab.state == "starting" and tab.stop_button.cget("state") == "normal"
    said.append(tab.status_var.get())
    post(rig, RUNNING)
    assert tab.state == "running"
    said.append(tab.status_var.get())
    assert all("any touch stops the bot" in text for text in (said if auto else said[1:]))
    assert "Lie Detector" in said[-1]
    assert not any("History" in text for text in said)  # that button is grey during a run


def test_stop_works_while_starting(farm):
    rig = farm()
    run = started(rig)
    post(rig, STARTING)
    rig.tab.stop_button.invoke()
    assert run.stops == ["button"] and rig.tab.state == "stopping"


# -- the keyboard in the app (H64) -------------------------------------------------------------------------------------------

def test_alt_tab_over_helix_does_not_stop_an_auto_run_before_it_runs(farm, monkeypatch):
    rig = farm(auto_proved=True, focus="auto")
    has_keyboard(rig, monkeypatch, False)
    run = started(rig)
    has_keyboard(rig, monkeypatch, True)
    post(rig, STARTING)
    has_keyboard(rig, monkeypatch, False)
    has_keyboard(rig, monkeypatch, True)
    assert run.stops == [] and run.may_walk() is False
    has_keyboard(rig, monkeypatch, False)
    post(rig, RUNNING)
    assert run.stops == []  # the pass was over before `running`
    has_keyboard(rig, monkeypatch, True)
    assert run.stops == ["app_focus"]


def test_the_keyboard_taken_just_before_running_stops_an_auto_run(farm, monkeypatch):
    rig = farm(auto_proved=True, focus="auto")
    has_keyboard(rig, monkeypatch, False)
    run = started(rig)
    post(rig, STARTING)
    has_keyboard(rig, monkeypatch, True)
    assert run.stops == []
    post(rig, RUNNING)
    assert run.stops == ["app_focus"]


def test_a_running_that_waits_in_the_queue_counts_for_a_click(farm, monkeypatch):
    rig = farm(auto_proved=True, focus="auto")
    has_keyboard(rig, monkeypatch, False)
    run = started(rig)
    post(rig, STARTING)
    run.on_event(RUNNING)  # not drained yet
    has_keyboard(rig, monkeypatch, True)
    assert run.stops and set(run.stops) == {"app_focus"}


def test_a_click_on_the_app_stops_a_manual_start(farm, monkeypatch):
    rig = farm()
    has_keyboard(rig, monkeypatch, False)
    run = started(rig)
    post(rig, STARTING)
    has_keyboard(rig, monkeypatch, True)
    assert run.stops == ["app_focus"]


def test_arrow_keys_change_nothing_after_start(farm):
    """The proof of the focus taps arrow keys; one that lands in Helix must not change a setting."""
    rig = farm(minutes=30.0)
    write_profile(rig.profiles, "second")
    rig.gui.rows.recheck_files()
    before = rig.gui.rows.choice()
    started(rig)
    rows = rig.gui.rows
    for widget in (rows.character_picker, rows.profile_picker, rows.minutes_entry, rows.laps_entry, rows.countdown_spinbox,
                   rows.farm_button, rows.walk_button, rig.tab.count_party_check):
        assert str(widget.cget("state")) == "disabled"
        for key in ("<Left>", "<Right>", "<Up>", "<Down>"):
            widget.event_generate(key)
    assert rows.choice() == before


# -- the numbers -------------------------------------------------------------------------------------------------------------

def test_newest_status_wins_and_none_shows_a_question_mark(farm):
    rig = farm()
    rig.tab.numbers.now_ns = lambda: 0
    started(rig)
    assert rig.tab.numbers.label.winfo_manager() == ""
    post(rig, STARTING, RUNNING, RunEvent("farm", "", data="something else"))
    assert rig.tab.numbers.label.winfo_manager() == ""
    post(rig, RunEvent("farm", "", data=dataclasses.replace(STATUS, lap=11)), RunEvent("farm", "", data=STATUS))
    assert rig.tab.numbers.label.cget("text") == (
        "Farming · lap 12 · HP 82 % · MP 64 % · level 53 · EXP +1,058,200 (2.5 million per hour) · 412 attacks and skills "
        "· 6 potions · runes solved: 1")
    unknown = dataclasses.replace(STATUS, hp=None, mp=None, level=None, exp_gained=None, exp_per_hour=None,
                                  rune=dataclasses.replace(NO_RUNE, rune=1, present=True))
    post(rig, RunEvent("farm", "", data=unknown))
    text = rig.tab.numbers.label.cget("text")
    assert "HP ? · MP ? · level ? · EXP: cannot be read" in text and text.endswith("a rune is on the map")
    post(rig, RunEvent("farm", "", data=dataclasses.replace(STATUS, mode=Mode.RUNE, exp_per_hour=None)))
    text = rig.tab.numbers.label.cget("text")
    assert text.startswith("Solving a rune") and "EXP per hour: not known yet" in text


def test_old_news_turns_the_row_grey(farm):
    rig = farm()
    clock = SimpleNamespace(now=5 * SECOND)
    rig.tab.numbers.now_ns = lambda: clock.now
    started(rig)
    post(rig, STARTING, RUNNING, RunEvent("farm", "", data=STATUS))
    label = rig.tab.numbers.label
    assert "last news" not in label.cget("text") and str(label.cget("fg")) != OLD_COLOR
    clock.now = 7 * SECOND
    rig.tab.drainEvents()
    assert label.cget("text").endswith("last news 7 s ago") and str(label.cget("fg")) == OLD_COLOR


def test_a_rune_is_told_in_the_messages(farm):
    rig = farm()
    started(rig)
    post(rig, STARTING, RUNNING, RunEvent("rune", "Rune 1 is on the map."))
    assert "Rune 1 is on the map." in messages(rig)
    assert rig.tab.status_var.get() == run_texts.farmText("running", False)


def test_a_farm_run_from_start_to_its_time_limit(farm):
    rig = farm(minutes=30.0)
    run = started(rig)
    run.script = [RunEvent("status", "Connecting to the board..."), STARTING, RUNNING, RunEvent("farm", "", data=STATUS),
                  RunEvent("ended", "stopped/timer", code=0)]
    rig.out.mkdir(parents=True)
    (rig.out / SUMMARY_FILE).write_text(json.dumps({
        "minutes": 29.98, "laps": 80, "exp_gained": 1_300_000, "exp_per_hour": 2_600_000.0, "runes_solved": 2}),
        encoding="utf-8")
    (rig.out / "steps.jsonl").write_text("", encoding="utf-8")
    rig.threads[-1].finish()
    rig.tab.drainEvents()
    rig.tab.drainEvents()
    assert rig.tab.status_var.get().startswith("Ended: The time limit was reached.")
    numbers = rig.tab.numbers.label.cget("text")
    assert numbers.startswith("Farmed for 30 min · 80 laps · HP 82 %")
    assert "EXP +1,300,000 (2.6 million per hour)" in numbers and numbers.endswith("runes solved: 2")
    assert savedRuns(rig.run_root)[0].label.endswith(" · farm, 30 min, +1,300,000 EXP")
    assert rig.gui.rows.profile_picker.instate(["readonly", "!disabled"])
    rig.out = rig.run_root / "next"
    started(rig)
    assert rig.tab.numbers.label.winfo_manager() == ""  # the next Start takes the row away


def test_without_a_summary_the_last_numbers_stay(farm):
    rig = farm()
    started(rig)
    post(rig, STARTING, RUNNING, RunEvent("farm", "", data=STATUS), RunEvent("ended", "stopped/button", code=0))
    assert rig.tab.numbers.label.cget("text").startswith("The last numbers · lap 12 · HP 82 %")


def test_the_summary_file_has_the_name_the_farm_gives_it():
    assert SUMMARY_FILE == SUMMARY


def test_a_made_up_class_runs_through(farm, monkeypatch):
    rig = farm()
    made_up = type("Hero", (CLASS_TABLE["kanna"].character,), {})
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(CLASS_TABLE["kanna"], key="hero", name="Hero",
                                                                character=made_up))
    rig.gui.controller.agent.characterClass = made_up()
    rig.tab.drainEvents()
    assert rig.tab.status_var.get().startswith("There is no profile for Hero yet:")
    path = write_profile(rig.profiles, "his", class_key="hero")
    rig.gui.rows.recheck_files()
    rig.tab.drainEvents()
    assert rig.gui.rows.farm_points_var.get().startswith("Farm points: none.")
    plan = json.loads(rig.csv.with_name(f"{MAP}.kanna.farm.json").read_text(encoding="utf-8"))
    plan["class_key"] = "hero"
    rig.csv.with_name(f"{MAP}.hero.farm.json").write_text(json.dumps(plan), encoding="utf-8")
    rig.gui.rows.recheck_files()
    rig.tab.drainEvents()
    assert rig.tab.state == "ready", rig.tab.status_var.get()
    started(rig)
    assert rig.builds[0][0].profile == path


def test_the_rows_fit_the_window(farm):
    """The window opens 1120 px wide; what is wider is cut at the right."""
    rig = farm(focus="auto", minutes=30.0)
    rig.gui.gui.update_idletasks()
    assert rig.gui.rows.frame.winfo_reqwidth() <= 1120 - 16


def test_a_stop_while_starting_does_not_say_that_no_key_went_out(farm):
    """The proof's arrow keys go out while `starting`, also when he clicks the game himself."""
    rig = farm()
    started(rig)
    post(rig, STARTING, RunEvent("ended", "cancelled/hotkey", code=0))
    assert rig.tab.status_var.get() == "Ended: You pressed F12 before the bot began to farm."


def test_start_reads_the_files_once(farm, monkeypatch):
    """A change found after the run was built would not be in the run."""
    rig = farm()
    reads = []
    monkeypatch.setattr(rig.gui.rows, "recheck_files", lambda: reads.append(len(rig.builds)))
    rig.tab.app_has_keyboard.clear()
    monkeypatch.setattr(rig.gui.gui, "focus_get", lambda: rig.tab.start_button)  # the click's rise, not read yet
    started(rig)
    assert reads == [0] and rig.tab.app_has_keyboard.is_set()


def test_old_numbers_stay_grey_while_the_run_is_stopping(farm):
    rig = farm()
    started(rig)
    post(rig, STARTING, RUNNING, RunEvent("farm", "", data=STATUS))
    rig.tab.numbers.now_ns = lambda: 20 * SECOND
    rig.tab.stopRun()
    rig.tab.drainEvents()
    assert str(rig.tab.numbers.label.cget("fg")) == OLD_COLOR
