"""The rows across the top of the main window (DES-B7 2.1, 2.3): the character, the map, and the limits of a run.

`SetupRows` keeps the widgets and their variables; the run control (`RouteTab`) reads them only as one frozen `Choice`
and asks `problem()` what is still missing. The buttons call `MapleGUI`, which loads the map, sets the class and opens
the editor. It is the only file of the tab with a `ttk.Combobox` (spec route-tab 5.12).
"""
import math
import re
import threading
import tkinter as tk
import tkinter.ttk as ttk
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from src.classes.table import CLASS_TABLE, class_data_of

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
NO_MAP_NAME = "(none)"  # the Map row before a map is loaded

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
    in `CLASS_TABLE`."""
    class_key: str | None
    map_csv: Path | None
    minutes: str
    laps: str
    countdown: str
    count_party: bool


class SetupRows:
    """The three rows, in `frame`, which the window packs. The map and the class themselves live in the controller's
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

        row = self._row()
        self.map_var = tk.StringVar(master=parent)
        tk.Label(row, textvariable=self.map_var).pack(side=tk.LEFT)
        self.choose_map_button = tk.Button(row, text="Choose map...", command=gui.chooseMap)
        self.choose_map_button.pack(side=tk.LEFT, padx=(8, 0))
        self.edit_map_button = tk.Button(row, text="Edit map", command=gui.openMapEditor)
        self.edit_map_button.pack(side=tk.LEFT, padx=8)

        row = self._row()
        self.minutes_var = tk.StringVar(master=parent, value="")  # empty: no limit
        self.minutes_entry = self._field(row, "Minutes", self.minutes_var, "(empty = no limit)")
        self.laps_var = tk.StringVar(master=parent, value="1")  # one lap (H83); empty: until stopped
        self.laps_entry = self._field(row, "Laps", self.laps_var, "(empty = until stopped)")
        tk.Label(row, text="Countdown").pack(side=tk.LEFT)
        self.countdown_var = tk.StringVar(master=parent, value="5")
        self.countdown_spinbox = tk.Spinbox(row, from_=1, to=60, width=4, textvariable=self.countdown_var)
        self.countdown_spinbox.pack(side=tk.LEFT, padx=4)
        tk.Label(row, text="s").pack(side=tk.LEFT)
        # Its box stands in the control row, beside Start. A party member counts as another player unless it is unticked
        # (PD194-D1, H124); like the fields, back to its default at each app start (PD201-NOSAVE: no settings file)
        self.count_party_var = tk.BooleanVar(master=parent, value=True)
        self.refresh_map()

    def _row(self) -> tk.Frame:
        row = tk.Frame(self.frame)
        row.pack(side=tk.TOP, fill=tk.X, pady=2)
        return row

    @staticmethod
    def _field(row: tk.Frame, name: str, var: tk.StringVar, hint: str) -> tk.Entry:
        tk.Label(row, text=name).pack(side=tk.LEFT)
        entry = tk.Entry(row, textvariable=var, width=6)
        entry.pack(side=tk.LEFT, padx=4)
        tk.Label(row, text=hint).pack(side=tk.LEFT, padx=(0, 16))
        return entry

    def _character(self) -> "CharacterClass | None":
        controller = self._gui.controller
        return None if controller is None else controller.agent.characterClass

    def _map_csv(self) -> Path | None:
        controller = self._gui.controller
        return None if controller is None else controller.agent.CSVParser.CSV_file

    def refresh_map(self) -> None:
        """The Map row's file name; the readiness check calls it, so it follows every load, also a refused one."""
        csv = self._map_csv()
        text = f"Map: {csv.name if csv is not None else NO_MAP_NAME}"
        if text != self.map_var.get():
            self.map_var.set(text)

    def choice(self) -> Choice:
        character = self._character()
        data = class_data_of(character) if character is not None else None
        return Choice(class_key=data.key if data is not None else None, map_csv=self._map_csv(),
                      minutes=self.minutes_var.get(), laps=self.laps_var.get(), countdown=self.countdown_var.get(),
                      count_party=self.count_party_var.get())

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
        return None

    def lock(self, locked: bool) -> None:
        """Grey everything out for a run, or bring it back (H64)."""
        state: Literal["normal", "disabled"] = "disabled" if locked else "normal"
        for widget in (self.choose_map_button, self.edit_map_button, self.minutes_entry, self.laps_entry,
                       self.countdown_spinbox):
            widget.configure(state=state)
        self.character_picker.configure(state="disabled" if locked else "readonly")
