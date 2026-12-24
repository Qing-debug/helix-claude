"""The rows across the top of the main window (DES-B7 2.1, 2.3): the character and the profile, the map and its farm
points, what to run and its limits.

`SetupRows` keeps the widgets and their variables; the run control (`RouteTab`) reads them only as one frozen `Choice`
and asks `problem()` what is still missing. The map's buttons call `MapleGUI`, which loads the map, sets the class and
opens the map editor; "Edit profile" opens the profile editor, which is kept here. It is the only file of the tab with a
`ttk.Combobox` (spec route-tab 5.12).
"""
import math
import re
import textwrap
import threading
import tkinter as tk
import tkinter.ttk as ttk
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from returns.pipeline import is_successful

from src.classes.table import CLASS_TABLE, class_data_of
from src.farm.plan import farm_path_for, load_farm_file, plan_of_map
from src.gui.profile_editor import NEW_SAID, ProfileEditor, make_profile
from src.gui.profiles import PROFILES_DIR, ProfileEntry, list_profiles
from src.gui.run_texts import farmSentence
from src.profile.profile import load_profile

if TYPE_CHECKING:  # gui.py imports this module
    from src.classes.classes import CharacterClass
    from src.gui.gui import MapleGUI

LAPS_ERROR = "Laps must be a whole number of 1 or more"
MINUTES_ERROR = f"Minutes must be a number above 0 and at most {threading.TIMEOUT_MAX / 60:g}"
COUNTDOWN_ERROR = "Countdown must be a whole number of seconds from 1 to 60"
NO_CLASS_TEXT = "Choose a character first."
NO_KEY_TEXT = "This character cannot walk a route yet."
NO_MAP_TEXT = "Choose a map first."
EDITOR_OPEN_TEXT = "Close the map editor before Start."
PROFILE_EDITOR_OPEN_TEXT = "Close the profile editor before Start."
NO_MAP_NAME = "(none)"  # the Map row before a map is loaded
NO_PROFILE_CHOSEN_TEXT = "Choose a profile first."
PROFILE_GONE_TEXT = "its file is gone, or it is for another character now. Choose another one."
# Nobody has proved yet that the board's Alt+Tab brings the game to the front (measurement M2 of DES-B6b). Until then the
# app runs a profile with focus "auto" as "manual", like `--watched` of src/farm/run.py, and says so beside "Farm".
ALT_TAB_PROVED = False
CLICK_YOURSELF_TEXT = "Helix does not bring the game to the front yet: click the game in the countdown."
LAPS_HINT = "(empty = until stopped)"
MINUTES_HINT = "(empty = no limit)"

RunKind = Literal["farm", "walk"]

_WHOLE_NUMBER = re.compile(r"[0-9]+")  # ASCII digits only: int() would also take "+2", "1_0" and other Unicode digits
_DECIMAL_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+")  # Minutes: ASCII digits and at most one point


def _whole_number(text: str) -> int | None:
    """`text` (already stripped) as an int when it is ASCII digits only, else None. Past Python's int-digit limit (4300
    digits by default) int() raises ValueError; that is None too, so the 100 ms drain never raises."""
    if not _WHOLE_NUMBER.fullmatch(text):
        return None
    try:
        return int(text)
    except ValueError:
        return None


def _number(value: float) -> str:
    return str(value).removesuffix(".0")


def validate_settings(laps: str, minutes: str, countdown: str
                      ) -> tuple[tuple[int | None, float | None, int] | None, str | None]:
    """The three field strings as `((laps, minutes, countdown), None)`, or `(None, error text)` naming the first bad
    field. Spaces around a value are ignored; an empty Laps or Minutes means no limit (None)."""
    laps = laps.strip()
    laps_value = None
    if laps:
        laps_value = _whole_number(laps)
        if laps_value is None or laps_value < 1:
            return None, LAPS_ERROR
    minutes = minutes.strip()
    minutes_value = None
    if minutes:
        minutes_value = float(minutes) if _DECIMAL_NUMBER.fullmatch(minutes) else math.nan
        # nan fails both comparisons; digits past the float range ("9" * 400) read as inf and fail the upper one
        if not (math.isfinite(minutes_value) and 0 < minutes_value <= threading.TIMEOUT_MAX / 60):
            return None, MINUTES_ERROR
    countdown_value = _whole_number(countdown.strip())
    if countdown_value is None or not 1 <= countdown_value <= 60:
        return None, COUNTDOWN_ERROR
    return (laps_value, minutes_value, countdown_value), None


@dataclass(frozen=True)
class Choice:
    """What the rows hold, read on the Tk thread. `class_key` is None with no character and with one that has no entry
    in `CLASS_TABLE`. `auto_focus`: a farm run that brings the game to the front itself."""
    kind: RunKind
    class_key: str | None
    profile: Path | None
    map_csv: Path | None
    minutes: str
    laps: str
    countdown: str
    count_party: bool
    auto_focus: bool


class SetupRows:
    """The four rows, in `frame`, which the window packs. The map and the class themselves live in the controller's
    agent (`CSV_file`, `characterClass`), so there is one truth for "a map is loaded" (src/controller/CLAUDE.md)."""

    def __init__(self, parent: tk.Misc, gui: "MapleGUI") -> None:
        self._gui = gui
        self.frame = tk.Frame(parent)

        row = self._row()
        tk.Label(row, text="Character").pack(side=tk.LEFT)
        character = self._character()
        data = class_data_of(character) if character is not None else None
        self.character_var = tk.StringVar(master=parent, value=data.name if data is not None else "")
        self.character_picker = ttk.Combobox(row, textvariable=self.character_var, state="readonly", width=20,
                                             values=[data.name for data in CLASS_TABLE.values()])
        self.character_picker.pack(side=tk.LEFT, padx=4)
        self.character_picker.bind("<<ComboboxSelected>>", gui.onCharacterPicked)
        tk.Label(row, text="Profile").pack(side=tk.LEFT, padx=(12, 0))
        self._profiles: list[ProfileEntry] = []
        self._profile: ProfileEntry | None = None  # the one chosen
        self._listed_for: str | None = None  # the class the list was read for
        self.profile_var = tk.StringVar(master=parent)
        self.profile_picker = ttk.Combobox(row, textvariable=self.profile_var, state="readonly", width=24,
                                           postcommand=self._read_profiles)
        self.profile_picker.pack(side=tk.LEFT, padx=4)
        self.profile_picker.bind("<<ComboboxSelected>>", self._on_profile_picked)
        self.profile_editor: ProfileEditor | None = None  # the last one opened; its window may be closed
        self.edit_profile_button = tk.Button(row, text="Edit profile", command=self.edit_profile)
        self.edit_profile_button.pack(side=tk.LEFT, padx=(4, 0))

        row = self._row()
        self.map_var = tk.StringVar(master=parent)
        tk.Label(row, textvariable=self.map_var).pack(side=tk.LEFT)
        self.choose_map_button = tk.Button(row, text="Choose map...", command=gui.chooseMap)
        self.choose_map_button.pack(side=tk.LEFT, padx=(8, 0))
        self.edit_map_button = tk.Button(row, text="Edit map", command=gui.openMapEditor)
        self.edit_map_button.pack(side=tk.LEFT, padx=8)
        self._farm_for: tuple | None = None  # the map as loaded and the class the farm points were read for
        self._farm_problem: str | None = None  # why a farm run has no usable farm points
        self._farm_noted: str | None = None  # the refusal that the messages have already
        self._had_points = False  # farm points were seen since this map was loaded for this class
        self.farm_points_var = tk.StringVar(master=parent)
        tk.Label(row, textvariable=self.farm_points_var).pack(side=tk.LEFT, padx=(8, 0))

        row = self._row()
        tk.Label(row, text="What to run:").pack(side=tk.LEFT)
        self.kind_var = tk.StringVar(master=parent, value="farm")
        self.farm_button = tk.Radiobutton(row, text="Farm", variable=self.kind_var, value="farm", command=self._on_kind)
        self.farm_button.pack(side=tk.LEFT)
        self.walk_button = tk.Radiobutton(row, text="Only walk the route", variable=self.kind_var, value="walk",
                                          command=self._on_kind)
        self.walk_button.pack(side=tk.LEFT)
        self.focus_var = tk.StringVar(master=parent)
        tk.Label(row, textvariable=self.focus_var).pack(side=tk.LEFT, padx=(16, 0))

        row = self._row()  # a row of its own: with the kind before them the limits would be wider than the window
        self.minutes_var = tk.StringVar(master=parent, value="")  # empty: no limit
        self.minutes_hint_var = tk.StringVar(master=parent, value=MINUTES_HINT)
        self.minutes_entry = self._field(row, "Minutes", self.minutes_var, self.minutes_hint_var)
        self.laps_var = tk.StringVar(master=parent, value="")  # empty: until stopped; a walk starts with 1 (`_on_kind`)
        self.laps_entry = self._field(row, "Laps", self.laps_var, tk.StringVar(master=parent, value=LAPS_HINT))
        tk.Label(row, text="Countdown").pack(side=tk.LEFT)
        self.countdown_var = tk.StringVar(master=parent, value="5")
        self.countdown_spinbox = tk.Spinbox(row, from_=1, to=60, width=4, textvariable=self.countdown_var)
        self.countdown_spinbox.pack(side=tk.LEFT, padx=4)
        tk.Label(row, text="s").pack(side=tk.LEFT)
        # Its box stands in the control row, beside Start. A party member counts as another player unless it is unticked
        # (PD194-D1, H124); like the fields, back to its default at each app start (PD201-NOSAVE: no settings file)
        self.count_party_var = tk.BooleanVar(master=parent, value=True)
        self.refresh()

    def _row(self) -> tk.Frame:
        row = tk.Frame(self.frame)
        row.pack(side=tk.TOP, fill=tk.X, pady=2)
        return row

    @staticmethod
    def _field(row: tk.Frame, name: str, var: tk.StringVar, hint: tk.StringVar) -> tk.Entry:
        tk.Label(row, text=name).pack(side=tk.LEFT)
        entry = tk.Entry(row, textvariable=var, width=6)
        entry.pack(side=tk.LEFT, padx=4)
        tk.Label(row, textvariable=hint).pack(side=tk.LEFT, padx=(0, 16))
        return entry

    def _character(self) -> "CharacterClass | None":
        controller = self._gui.controller
        return None if controller is None else controller.agent.characterClass

    def _map_csv(self) -> Path | None:
        controller = self._gui.controller
        return None if controller is None else controller.agent.CSVParser.CSV_file

    def _node_map(self) -> dict:
        controller = self._gui.controller
        return {} if controller is None else controller.agent.node_map

    def _class_key(self) -> str | None:
        character = self._character()
        data = class_data_of(character) if character is not None else None
        return data.key if data is not None else None

    def choose_kind(self, kind: RunKind) -> None:
        """What a click on one of the two "What to run" buttons does."""
        self.kind_var.set(kind)
        self._on_kind()

    def _on_kind(self) -> None:
        self.laps_var.set("1" if self.kind_var.get() == "walk" else "")  # a walk is one lap (H83), a farm run goes on
        self.refresh()

    def refresh(self) -> None:
        """Bring the rows up to date with the class and the map in the controller; the readiness check calls it ten times
        a second while no run is live. The files are read only when the class or the loaded map changed."""
        csv, class_key = self._map_csv(), self._class_key()
        self._set(self.map_var, f"Map: {csv.name if csv is not None else NO_MAP_NAME}")
        if class_key != self._listed_for:
            self._read_profiles()
        # the node ids are new with every load, so a map that was saved and loaded again is read again
        loaded = (csv, class_key, tuple(self._node_map())) if csv is not None and class_key else None
        if loaded != self._farm_for:
            self._farm_for = loaded
            self._had_points = False
            self._read_farm_points()
        profile = self._profile.profile if self._profile is not None else None
        farm = self.kind_var.get() == "farm"
        by_hand = farm and profile is not None and profile.focus == "auto" and not ALT_TAB_PROVED
        self._set(self.focus_var, CLICK_YOURSELF_TEXT if by_hand else "")
        minutes = profile.minutes if farm and profile is not None else None
        self._set(self.minutes_hint_var,
                  MINUTES_HINT if minutes is None else f"(empty = {_number(minutes)}, from the profile)")

    def recheck_files(self) -> None:
        """Read the profiles and the farm points again, which Claude's tools may have written meanwhile: when the window
        gets the keyboard back while no run is live, and at Start. Never during a run."""
        self._read_profiles()
        self._read_farm_points()
        self.refresh()

    @staticmethod
    def _set(var: tk.StringVar, text: str) -> None:
        if text != var.get():
            var.set(text)

    def _read_profiles(self) -> None:
        """The profiles of the class. The chosen one stays chosen; with none chosen, the only usable one is taken. A
        chosen one whose file is gone stays too, as one that cannot be used: Start reads the files again, and would
        else run with a profile, and a time limit, that he has not seen."""
        listed_before, class_key = self._listed_for, self._class_key()
        self._listed_for = class_key
        self._profiles = list_profiles(PROFILES_DIR, class_key) if class_key is not None else []
        self.profile_picker.configure(values=[entry.label for entry in self._profiles])
        before = self._profile.path if self._profile is not None else None
        chosen = next((entry for entry in self._profiles if entry.path == before), None)
        if chosen is None and before is not None and self._profiles and class_key == listed_before:
            chosen = ProfileEntry(before, before.stem, None, PROFILE_GONE_TEXT)
        # with none usable the only one is taken all the same: the status line then says what is wrong with it
        usable = [entry for entry in self._profiles if entry.profile is not None] or self._profiles
        if chosen is None and len(usable) == 1:
            chosen = usable[0]
        self._choose_profile(chosen)

    def edit_profile(self) -> None:
        """The button "Edit profile": the editor of the chosen profile, as its file is now; one window at a time, so that
        of another profile closes first. A broken one says why; with no usable one at all it asks for a new one, and says
        above the question what is wrong with those that are there."""
        class_key, entry, editor = self._class_key(), self._profile, self.profile_editor
        if editor is not None and editor.window.winfo_exists() and (
                entry is None or entry.path == editor.path or not editor.close()):
            editor.show()
            return
        if class_key is None:
            self._gui.tell(NO_CLASS_TEXT if self._character() is None else NO_KEY_TEXT, error=True)
            return
        if (entry is None or entry.profile is None) and all(other.profile is None for other in self._profiles):
            why = "".join(textwrap.fill(f"The file {other.path.name} in Helix's folder {PROFILES_DIR.name} cannot be "
                                        f"used: {other.error}", 90) + "\n\n" for other in self._profiles)
            made = make_profile(self._gui.gui, PROFILES_DIR, class_key, why=why)
            if not is_successful(made):
                self._gui.tell(made.failure(), error=True)
            elif (path := made.unwrap()) is not None:
                self._open_made(path, NEW_SAID)
            return
        if entry is None or entry.profile is None:
            self._gui.tell(self._profile_missing(CLASS_TABLE[class_key].name) or NO_PROFILE_CHOSEN_TEXT, error=True)
            return
        read = load_profile(entry.path)
        if not is_successful(read):
            self._gui.tell(f"This profile cannot be used: {read.failure().removeprefix(f'{entry.path}: ')}", error=True)
            return
        self.profile_editor = ProfileEditor(self._gui.gui, entry.path, read.unwrap(), self._after_save, self._open_made)

    def _open_made(self, path: Path, said: str) -> None:
        """A profile that was just written becomes the chosen one, and its editor opens, saying `said`."""
        self._read_profiles()
        self._choose_profile(next((entry for entry in self._profiles if entry.path == path), None))
        self.refresh()
        self.edit_profile()
        editor = self.profile_editor
        if editor is not None and editor.path == path:
            editor.status_var.set(said)

    def _after_save(self) -> None:
        """The editor saved: read the files again, and show a time limit that the save changed (`_choose_profile`
        refills Minutes for another profile only)."""
        before = self._profile
        self.recheck_files()
        after = self._profile
        if (before is not None and before.profile is not None and after is not None and after.profile is not None
                and before.path == after.path and after.profile.minutes != before.profile.minutes):
            self._fill_minutes(after.profile.minutes)

    def _fill_minutes(self, minutes: float | None) -> None:
        self.minutes_var.set("" if minutes is None else _number(minutes))

    def _on_profile_picked(self, _event: tk.Event | None = None) -> None:
        self._choose_profile(self._profiles[self.profile_picker.current()])
        self.refresh()

    def _choose_profile(self, entry: ProfileEntry | None) -> None:
        """Another profile than before fills Minutes with its own value; the same one leaves what is typed there."""
        before, self._profile = self._profile, entry
        self._set(self.profile_var, entry.label if entry is not None else "")
        if entry is not None and entry.profile is not None and (
                before is None or before.profile is None or before.path != entry.path):
            self._fill_minutes(entry.profile.minutes)

    def _read_farm_points(self) -> None:
        """The farm points beside the map for this class: the text in the row, and the sentence for the status line."""
        self._farm_problem = None
        csv, class_key = self._map_csv(), self._class_key()
        if csv is None or class_key is None:
            self._set(self.farm_points_var, "")
            return
        path, data = farm_path_for(csv, class_key), CLASS_TABLE[class_key]
        if not path.exists():  # farmed all the same (H260)
            if self._had_points:  # shown to him and gone since: the way of attacking does not change unseen
                self._farm_problem = (f"The farm points of this map are gone since you chose it. Put {path.name} back, or "
                                      "choose the map again to farm without them.")
                self._set(self.farm_points_var, "Farm points: gone")
                return
            planned = plan_of_map(path, class_key)
            if is_successful(planned):
                self._set(self.farm_points_var, f"Farm points: none. Attacks: once after every {data.movement_skill}")
            else:
                self._farm_problem = (f"This map cannot be farmed yet: {farmSentence(planned.failure())} Open it in the map "
                                      "editor with the minimap open in the game, and save it.")
                self._set(self.farm_points_var, "Farm points: none")
            return
        self._had_points = True
        read = load_farm_file(path, self._node_map(), class_key)
        if is_successful(read):
            count = len(read.unwrap().stops)
            self._farm_noted = None
            self._set(self.farm_points_var, f"Farm points: {count} {'stop' if count == 1 else 'stops'}, made for "
                                            f"{data.name}. Attacks: as the farm points say")
        else:
            said = farmSentence(read.failure())
            self._farm_problem = (f"The farm points of this map cannot be used: {said}{'' if said.endswith('.') else '.'} "
                                  "Ask Claude to repair them.")
            self._set(self.farm_points_var, "Farm points: not usable")
            if read.failure() != self._farm_noted:
                self._farm_noted = read.failure()
                self._gui.note(read.failure(), error=True)

    def choice(self) -> Choice:
        entry = self._profile
        farm = self.kind_var.get() == "farm"
        auto = farm and ALT_TAB_PROVED and entry is not None and entry.profile is not None and entry.profile.focus == "auto"
        return Choice(kind="farm" if farm else "walk", class_key=self._class_key(),
                      profile=entry.path if entry is not None else None, map_csv=self._map_csv(),
                      minutes=self.minutes_var.get(), laps=self.laps_var.get(), countdown=self.countdown_var.get(),
                      count_party=self.count_party_var.get(), auto_focus=auto)

    def problem(self) -> str | None:
        """The first thing that is missing or wrong, as a sentence (DES-B7 2.3); None = Start may be tried."""
        choice = self.choice()
        error = validate_settings(choice.laps, choice.minutes, choice.countdown)[1]
        if error is not None:
            return error
        if choice.class_key is None:
            return NO_CLASS_TEXT if self._character() is None else NO_KEY_TEXT
        if choice.map_csv is None:
            return NO_MAP_TEXT
        editor = self._gui.map_editor
        if editor is not None and editor.window.winfo_exists():
            return EDITOR_OPEN_TEXT
        if self.profile_editor is not None and self.profile_editor.window.winfo_exists():
            return PROFILE_EDITOR_OPEN_TEXT
        return self._farm_missing(CLASS_TABLE[choice.class_key].name) if choice.kind == "farm" else None

    def _farm_missing(self, class_name: str) -> str | None:
        return self._profile_missing(class_name) or self._farm_problem

    def _profile_missing(self, class_name: str) -> str | None:
        """Why there is no profile to run with, as a sentence; None with one."""
        if self._profile is not None:
            return None if self._profile.error is None else f"This profile cannot be used: {self._profile.error}"
        if self._profiles:
            return NO_PROFILE_CHOSEN_TEXT
        return (f"There is no profile for {class_name} yet. A profile says which key each skill is on. Press Edit profile "
                "to make one.")

    def lock(self, locked: bool) -> None:
        """Grey everything out for a run, or bring it back (H64)."""
        state: Literal["normal", "disabled"] = "disabled" if locked else "normal"
        for widget in (self.choose_map_button, self.edit_map_button, self.edit_profile_button, self.minutes_entry,
                       self.laps_entry, self.countdown_spinbox, self.farm_button, self.walk_button):
            widget.configure(state=state)
        for picker in (self.character_picker, self.profile_picker):
            picker.configure(state="disabled" if locked else "readonly")
