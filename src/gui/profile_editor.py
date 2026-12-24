"""The editor of one profile in the app (DES-B7 2.9, unit E1): the level, which key each move and skill is on, which
skills are used and their two times, and the limits of a run, so that nobody changes a profile in its file. It also
makes a new profile ("New") and a copy of one ("Copy"), neither ever over a file that is there.

What the window shows comes from the profile and the class data; no line knows a class or a skill (H198). What it does
not show (name, focus, order, measured numbers, rune numbers) is written back as it was. It is a window of its own:
Start is refused while it is open (`SetupRows.problem`), and the button that opens it is grey during a run."""
import math
import re
import tkinter as tk
import tkinter.ttk as ttk
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from tkinter import messagebox, simpledialog

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import KitSkill, Role, rows_for
from src.classes.moves import moves_for
from src.classes.table import CLASS_TABLE
from src.profile.active_kit import kit_for
from src.profile.profile import (KEY_NAMES, MAX_LEVEL, Profile, SkillSetting, key_from_name, key_name, load_profile,
                                 move_keys_needed, new_profile, save_profile)

NO_KEY = "(none)"
PET_DRINKS = "none (a pet drinks)"
PICKABLE = tuple(name for name in KEY_NAMES if name not in ("LEFT", "RIGHT", "UP", "DOWN"))  # the walker's arrows
TIMES_HINT = ("A skill is pressed again after its duration or its cooldown, whichever is longer. "
              "Empty a box to get the usual number back.")
CHANGED_OUTSIDE = ("This profile's file was changed or removed after this window opened, so nothing was saved. Close "
                   "this window without saving, then press Edit profile again.")
# entry of the profile file -> the words beside its box
MOVE_LABELS = {"jump": "Jump", "teleport": "Teleport", "up": "Up jump"}
OTHER_LABELS = {"interact_key": "Interact", "pickup_key": "Pick up", "hp_key": "HP potion", "mp_key": "MP potion"}
NO_KEY_WORDS = {"pickup_key": NO_KEY, "hp_key": PET_DRINKS, "mp_key": PET_DRINKS}  # the others must have a key
# entry of the profile file -> the words before its box, a percentage of the full bar
PART_LABELS = {"hp_low": "Drink the HP potion below", "mp_low": "Drink the MP potion below",
               "hp_before_rune": "Before a rune, drink the HP potion below"}
LOOT_WORDS = {"pet": "a pet picks up", "key": "Helix presses the Pick up key"}
NO_PICKUP_KEY = ("Loot: Helix is to pick up, so choose a key at Pick up, or choose that a pet picks up. "
                 "Nothing was saved.")
# names Windows keeps for devices, also with an extension (learn.microsoft.com, "Naming Files, Paths, and Namespaces")
_DEVICE_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"{device}{n}" for device in ("COM", "LPT") for n in "123456789¹²³")}
NEW_SAID = ("New profile. Choose the key of each skill, and of the potions if no pet drinks them. Check the move keys and "
            "Interact: they are guesses. Then press Save.")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+")
_SCREEN_USED = 85  # per cent of the screen's height the window takes at most; the rest is the title bar and the taskbar
_TITLE_BAR = 16  # about half its height: a point in it, below the window's y


def _shown(number: float | None) -> str:
    return "" if number is None else str(number).removesuffix(".0")


def _percent(part: float) -> str:
    return _shown(round(part * 100.0, 4))


def _number(text: str) -> float:
    """The number typed, nan when it is none (digits and at most one point)."""
    return float(text) if _NUMBER.fullmatch(text) else math.nan


def _dot(text: str) -> str:
    return " (use a point, not a comma)" if "," in text else ""


def opening_place(at: tuple[int, int, int], size: tuple[int, int], screen: tuple[int, int]) -> tuple[int, int]:
    """The x and y for a window of `size` over the window `at` (x, y, width): at its x and y, moved up and left as far
    as needed for the lower right corner, where Save stands, to be on the screen. Tk knows the size of the main screen
    only, so with the middle of `at`'s title bar on another one it is the x and y of `at`."""
    x, y, width = at
    if not (0 <= x + width // 2 < screen[0] and 0 <= y + _TITLE_BAR < screen[1]):
        return x, y
    return max(0, min(x, screen[0] - size[0])), max(0, min(y, screen[1] * _SCREEN_USED // 100 - size[1]))


def _file_for(folder: Path, class_key: str, name: str) -> Result[Path, str]:
    """The file of a new profile `name`, or why it cannot be that and what to write."""
    # at the highest level every class moves, so `new_profile` can refuse the name only
    if not is_successful(new_profile(class_key, name, MAX_LEVEL)):
        return Failure("A name is 1 to 60 letters, digits, spaces, - or _. Write such a name.")
    if name.upper() in _DEVICE_NAMES:
        return Failure(f"Windows keeps the name {name} for itself. Write another name.")
    path = folder / f"{name}.json"
    if path.exists():
        return Failure(f"There is a profile file of the name {name} already. Write another name.")
    return Success(path)


def _ask_file(parent: tk.Misc, title: str, folder: Path, class_key: str, why: str = "") -> Path | None:
    """Asks for the name of a new profile until its file can be made; None = Cancel. `why` stands above the question."""
    name = ""
    while True:
        name = simpledialog.askstring(title, f"{why}Name of the new profile:", initialvalue=name, parent=parent)
        if name is None:
            return None
        name = name.strip()
        made = _file_for(folder, class_key, name)
        if is_successful(made):
            return made.unwrap()
        why = f"{made.failure()}\n\n"


def _write_new(profile: Profile, path: Path) -> Result[None, str]:
    """`save_profile`, but never over a file that is there."""
    if path.exists():  # looked at again: a box may have stood open for long
        return Failure(f"{path}: there is such a file already; nothing was written")
    return save_profile(profile, path)


def make_profile(parent: tk.Misc, folder: Path, class_key: str, level: int | None = None,
                 why: str = "") -> Result[Path | None, str]:
    """"New": asks for a name and a level (`level` stands in its box) and writes a profile with no skill keys yet.
    Success(None) = Cancel. `why` stands above the first question."""
    path = _ask_file(parent, "New profile", folder, class_key, why)
    if path is None:
        return Success(None)
    why = ""
    while True:
        level = simpledialog.askinteger("New profile", f"{why}Level of the character:", initialvalue=level,
                                        minvalue=1, maxvalue=MAX_LEVEL, parent=parent)
        if level is None:
            return Success(None)
        made = new_profile(class_key, path.stem, level)
        if is_successful(made):
            break
        why = f"{made.failure()}.\n\n"
    written = _write_new(made.unwrap(), path)
    return Success(path) if is_successful(written) else Failure(written.failure())


@dataclass
class SkillBoxes:
    skill: KitSkill
    on: tk.BooleanVar
    key: tk.StringVar
    duration: tk.StringVar
    cooldown: tk.StringVar
    name: tk.Label
    row: tuple[tk.Widget, ...]  # all of the row's widgets: hidden together at a level without the skill


class ProfileEditor:
    """The window on the profile of `path`, which was read as `profile`. `on_saved` runs after every save. After "New"
    or "Copy" wrote a file, the window is gone and `on_made(its path, what to say)` runs."""

    def __init__(self, parent: tk.Misc, path: Path, profile: Profile, on_saved: Callable[[], None],
                 on_made: Callable[[Path, str], None]) -> None:
        self.path, self._profile, self._on_saved, self._on_made = path, profile, on_saved, on_made
        self._asking = False
        data = self._data = CLASS_TABLE[profile.class_key]
        self._kit = data.kit
        self.window = tk.Toplevel(parent)
        self.window.withdraw()  # shown at the end, in its size
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        # packed first, so Save and Close keep their place in a window that is too low for all of its rows
        bottom = self._bottom = tk.Frame(self.window)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=8)
        self.close_button = tk.Button(bottom, text="Close", command=self.close)
        self.close_button.pack(side=tk.RIGHT)
        self.save_button = tk.Button(bottom, text="Save", command=self.save)
        self.save_button.pack(side=tk.RIGHT, padx=8)
        self.status_var = tk.StringVar(master=self.window)
        self.status_var.trace_add("write", self._on_said)  # before the label: Tcl runs the newest trace first
        tk.Label(bottom, textvariable=self.status_var, justify=tk.LEFT, wraplength=420).pack(side=tk.LEFT)

        self._view = tk.Canvas(self.window, highlightthickness=0)  # all the rest scrolls in it
        scrollbar = tk.Scrollbar(self.window, command=self._view.yview)
        self._view.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self._view.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        bottom.lift()  # made first, but the Tab key comes to it last
        self.body = tk.Frame(self._view)
        self._view.create_window(0, 0, anchor=tk.NW, window=self.body)
        self.body.bind("<Configure>", self._fit)
        self.window.bind("<MouseWheel>", self._wheel)

        head = tk.Frame(self.body)
        head.pack(anchor=tk.W, padx=8, pady=(8, 4))
        tk.Label(head, text=f"Profile: {path.stem}    Class: {data.name}    Level").pack(side=tk.LEFT)
        self.level_var = tk.StringVar(master=self.window, value=str(profile.level))
        tk.Entry(head, textvariable=self.level_var, width=5).pack(side=tk.LEFT, padx=4)
        self.new_button = tk.Button(head, text="New", command=self.new)
        self.new_button.pack(side=tk.LEFT, padx=(16, 0))
        self.copy_button = tk.Button(head, text="Copy", command=self.copy)
        self.copy_button.pack(side=tk.LEFT, padx=(4, 0))

        self.keys: dict[str, tk.StringVar] = {}  # entry -> the key in its box
        moves = self._group("Moves")
        self._move_widgets: dict[str, tuple[tk.Widget, ...]] = {}
        for column, (entry, label) in enumerate(MOVE_LABELS.items()):
            key = getattr(profile.move_keys, entry)
            self._move_widgets[entry] = self._key_box(moves, column, entry, label,
                                                      NO_KEY if key is None else key_name(key))
        self._needed = {entry: getattr(profile.move_keys, entry) is not None for entry in MOVE_LABELS}
        others = self._group("Other keys")
        for column, (entry, label) in enumerate(OTHER_LABELS.items()):
            key = getattr(profile, entry)
            self._key_box(others, column, entry, label, NO_KEY_WORDS[entry] if key is None else key_name(key))

        table = self._group("Skills")
        for column, text in enumerate(("On", "Skill", "Key", "Duration (s)", "Cooldown (s)")):
            tk.Label(table, text=text).grid(row=0, column=column, sticky=tk.W, padx=4)
        self.skills: dict[str, SkillBoxes] = {}
        for row, skill in enumerate(data.kit, start=1):
            self._skill_row(table, row, skill)
        self.later_var = tk.StringVar(master=self.window)
        tk.Label(self.body, textvariable=self.later_var, justify=tk.LEFT, wraplength=900).pack(anchor=tk.W, padx=8)
        tk.Label(self.body, text=f"{TIMES_HINT}\nThe main attack has no times of its own: Helix presses it after "
                                 f"every {data.movement_skill}, or as a map's farm points say.",
                 justify=tk.LEFT).pack(anchor=tk.W, padx=8)
        self._limits()
        self._set_in_game = tk.LabelFrame(self.body, text="Set in the game", padx=4, pady=4)
        self.hints_var = tk.StringVar(master=self.window)
        tk.Label(self._set_in_game, textvariable=self.hints_var, justify=tk.LEFT, wraplength=900).pack(anchor=tk.W)

        self._follow_level()
        self._saved = self._values()
        for var in self._vars():
            var.trace_add("write", self._on_edit)
        self.level_var.trace_add("write", self._on_level)
        self._retitle()
        self._settle(parent.winfo_toplevel())
        self.window.deiconify()

    # -- building ------------------------------------------------------------------------------------------------------

    def _settle(self, at: tk.Misc) -> None:
        """The window takes the size of its rows and stands at `at`'s place, moved so that Save is on the screen."""
        self.window.update_idletasks()  # the sizes of the rows, which `_fit` reads
        self._fit()
        self.window.update_idletasks()  # the size the window asks for then
        x, y = opening_place((at.winfo_x(), at.winfo_y(), at.winfo_width()),
                             (self.window.winfo_reqwidth(), self.window.winfo_reqheight()),
                             (self.window.winfo_screenwidth(), self.window.winfo_screenheight()))
        self.window.geometry(f"+{x}+{y}")

    def _on_level(self, *_trace: str) -> None:
        self._follow_level()
        self._settle(self.window)  # more rows: it moves up where it stands, so that Save stays on the screen

    def _on_said(self, *_trace: str) -> None:
        """A text of several lines makes the row of Save higher, so the window settles again. A text that needs no more
        room ("Saved.") leaves it where he put it."""
        before = self._bottom.winfo_reqheight()
        self.window.update_idletasks()
        if self._bottom.winfo_reqheight() > before:
            self._settle(self.window)

    def _fit(self, _event: tk.Event | None = None) -> None:
        """The window asks for the size of its rows, but never for more than the screen has (`_SCREEN_USED`)."""
        width, height = self.body.winfo_reqwidth(), self.body.winfo_reqheight()
        most = self.window.winfo_screenheight() * _SCREEN_USED // 100 - self._bottom.winfo_reqheight()
        self._view.configure(scrollregion=(0, 0, width, height), height=min(height, most),
                             width=min(width, self.window.winfo_screenwidth() * 95 // 100))

    def _wheel(self, event: tk.Event) -> str:
        """Scrolls the window, also over a closed key box, where Tk's own binding would pick another key."""
        if self._view.yview() != (0.0, 1.0):
            self._view.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _group(self, title: str) -> tk.LabelFrame:
        group = tk.LabelFrame(self.body, text=title, padx=4, pady=4)
        group.pack(fill=tk.X, padx=8, pady=4)
        return group

    def _picker(self, parent: tk.Misc, value: str, no_key: str | None) -> tuple[ttk.Combobox, tk.StringVar]:
        var = tk.StringVar(master=self.window, value=value)
        values = PICKABLE if no_key is None else (no_key, *PICKABLE)
        width = 18 if no_key == PET_DRINKS else 8
        picker = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width, height=20)
        picker.bind("<MouseWheel>", self._wheel)
        return picker, var

    def _key_box(self, parent: tk.Misc, column: int, entry: str, label: str,
                 value: str) -> tuple[tk.Widget, ...]:
        words = tk.Label(parent, text=label)
        words.grid(row=0, column=2 * column, padx=(8, 2))
        picker, self.keys[entry] = self._picker(parent, value, NO_KEY_WORDS.get(entry))
        picker.grid(row=0, column=2 * column + 1)
        return words, picker

    def _skill_row(self, table: tk.Misc, row: int, skill: KitSkill) -> None:
        setting = self._profile.skills.get(skill.id, SkillSetting())
        key = self._profile.keys.get(skill.id)
        picker, key_var = self._picker(table, NO_KEY if key is None else key_name(key), NO_KEY)
        on = tk.BooleanVar(master=self.window, value=setting.on)
        duration, cooldown = tk.StringVar(master=self.window), tk.StringVar(master=self.window)
        check = tk.Checkbutton(table, variable=on)
        check.grid(row=row, column=0)
        name = tk.Label(table)
        name.grid(row=row, column=1, sticky=tk.W, padx=4)
        picker.grid(row=row, column=2, padx=4, pady=1)
        main = skill.role is Role.FILLER  # it follows the movement skill: it has no times of its own
        times = []
        for column, var, none in ((3, duration, skill.duration_s is None), (4, cooldown, False)):
            entry = tk.Entry(table, textvariable=var, width=8, state="disabled" if main or none else "normal")
            entry.grid(row=row, column=column, padx=4)
            times.append(entry)
        boxes = self.skills[skill.id] = SkillBoxes(skill, on, key_var, duration, cooldown, name,
                                                   (check, name, picker, *times))
        self._show_times(boxes)

    def _limits(self) -> None:
        group = self._group("Limits of a run")
        rows = [tk.Frame(group) for _ in range(3)]
        for row in rows:
            row.pack(anchor=tk.W, pady=1)
        self.parts: dict[str, tk.StringVar] = {}  # entry -> the percentage in its box
        for row, entry in zip((rows[0], rows[0], rows[1]), PART_LABELS, strict=True):
            tk.Label(row, text=PART_LABELS[entry]).pack(side=tk.LEFT)
            var = self.parts[entry] = tk.StringVar(master=self.window, value=_percent(getattr(self._profile, entry)))
            tk.Entry(row, textvariable=var, width=6).pack(side=tk.LEFT, padx=(4, 2))
            tk.Label(row, text="%").pack(side=tk.LEFT, padx=(0, 16))
        self.solve_runes_var = tk.BooleanVar(master=self.window, value=self._profile.solve_runes)
        tk.Checkbutton(rows[1], text="Solve runes", variable=self.solve_runes_var).pack(side=tk.LEFT)
        tk.Label(rows[2], text="Loot:").pack(side=tk.LEFT)
        self.loot_var = tk.StringVar(master=self.window, value=self._profile.loot)
        for value, words in LOOT_WORDS.items():
            tk.Radiobutton(rows[2], text=words, variable=self.loot_var, value=value).pack(side=tk.LEFT)
        tk.Label(rows[2], text="Stop a farm run after").pack(side=tk.LEFT, padx=(16, 0))
        self.minutes_var = tk.StringVar(master=self.window, value=_shown(self._profile.minutes))
        tk.Entry(rows[2], textvariable=self.minutes_var, width=6).pack(side=tk.LEFT, padx=4)
        tk.Label(rows[2], text="minutes (empty = no limit)").pack(side=tk.LEFT)

    # -- what follows the level -----------------------------------------------------------------------------------------

    def _level(self) -> int | None:
        text = self.level_var.get().strip()
        return int(text) if re.fullmatch("[0-9]{1,3}", text) and 1 <= int(text) <= MAX_LEVEL else None

    def _follow_level(self, *_trace: str) -> None:
        """The rows, the move keys and the in-game settings of the level in the box. While the box holds no level the
        class can move at (empty, or the "5" on the way to "54"), those of the last one stay. What is typed in a row
        that goes out of sight stays in it."""
        level = self._level()
        if level is None:
            return
        moves = moves_for(self._data, level, self._profile.move_numbers)
        if not is_successful(moves):
            return  # Save says so
        of_level = rows_for(self._kit, level)
        for boxes in self.skills.values():
            skill = boxes.skill
            # a key on a skill the level does not have is shown too, so that it can be taken away
            shown = skill in of_level or boxes.key.get() != NO_KEY
            text = f"{skill.name} (main attack)" if skill.role is Role.FILLER else skill.name
            if skill not in of_level:
                text += f" - not a skill at level {level}: set its key to {NO_KEY}"
            boxes.name.configure(text=text)
            for widget in boxes.row:
                widget.grid() if shown else widget.grid_remove()
        coming = min((s.from_level for s in self._kit if s.from_level > level), default=None)
        names = ", ".join(s.name for s in self._kit if s.from_level == coming)
        self.later_var.set("" if coming is None else f"Later: {names} from level {coming}")
        self._needed = move_keys_needed(moves.unwrap())
        for entry, widgets in self._move_widgets.items():
            for widget in widgets:
                widget.grid() if self._needed[entry] else widget.grid_remove()
        self.hints_var.set("\n".join(moves.unwrap().game_settings))
        if self.hints_var.get():
            self._set_in_game.pack(fill=tk.X, padx=8, pady=4)
        else:
            self._set_in_game.pack_forget()

    def _show_times(self, boxes: SkillBoxes) -> None:
        """The times in force: the profile's, else the usual ones of the class."""
        if boxes.skill.role is Role.FILLER:
            return
        setting = self._profile.skills.get(boxes.skill.id, SkillSetting())
        boxes.duration.set(_shown(boxes.skill.duration_s if setting.duration_s is None else setting.duration_s))
        boxes.cooldown.set(_shown(boxes.skill.cooldown_s if setting.cooldown_s is None else setting.cooldown_s))

    # -- what was changed ----------------------------------------------------------------------------------------------

    def _vars(self) -> list[tk.Variable]:
        return [*self.keys.values(), self.level_var, *self.parts.values(), self.solve_runes_var, self.loot_var,
                self.minutes_var,
                *(var for boxes in self.skills.values()
                  for var in (boxes.on, boxes.key, boxes.duration, boxes.cooldown))]

    def _values(self) -> tuple:
        return tuple(var.get() for var in self._vars())

    @property
    def unsaved(self) -> bool:
        return self._values() != self._saved

    def _on_edit(self, *_trace: str) -> None:
        self.status_var.set("")
        self._retitle()

    def _retitle(self) -> None:
        self.window.title(f"Profile: {self.path.stem}{' *' if self.unsaved else ''}")

    def show(self) -> None:
        """A second press of "Edit profile": the window that is open comes to the top."""
        self.window.deiconify()
        self.window.lift()
        self.window.focus_set()

    # -- saving and closing --------------------------------------------------------------------------------------------

    def _seconds(self, name: str, var: tk.StringVar, stored: float | None, usual: float | None,
                 zero: bool) -> Result[float | None, str]:
        """A time box as the profile's entry: None = the usual number. A box nobody touched keeps the entry."""
        text = var.get().strip()
        if text == _shown(usual if stored is None else stored):
            return Success(stored)
        if not text:
            return Success(None)
        value = _number(text)
        if not (math.isfinite(value) and (value > 0 or (zero and value == 0))):
            return Failure(f"{name}: write a number of seconds{', 0 or more' if zero else ' above 0'}{_dot(text)}. "
                           "Nothing was saved.")
        return Success(None if value == usual else value)

    def _part(self, entry: str) -> Result[float, str]:
        """A percent box as the profile's part of a full bar; an emptied box = the usual number."""
        text, stored = self.parts[entry].get().strip(), getattr(self._profile, entry)
        if text == _percent(stored):
            return Success(stored)
        if not text:
            return Success(getattr(Profile, entry))
        value = _number(text)
        if not (value == 0 or 1 <= value <= 100):  # nan fails this too; 0.5 is somebody's word for 50 %
            return Failure(f"{PART_LABELS[entry]}: write a percentage from 1 to 100, for example 50{_dot(text)}, or 0 "
                           "for never. Nothing was saved.")
        return Success(value / 100)

    def _minutes(self) -> Result[float | None, str]:
        text = self.minutes_var.get().strip()
        if text == _shown(self._profile.minutes):
            return Success(self._profile.minutes)
        if not text:
            return Success(None)
        value = _number(text)
        if not (math.isfinite(value) and value > 0):
            return Failure(f"Stop a farm run after: write a number of minutes above 0{_dot(text)}, or leave the box "
                           "empty for no limit. Nothing was saved.")
        return Success(value)

    def _edited(self) -> Result[Profile, str]:
        """The profile with what the boxes hold, or why a box cannot be read."""
        before, level = self._profile, self._level()
        if level is None:
            return Failure(f"Level: write a whole number from 1 to {MAX_LEVEL}. Nothing was saved.")
        keys, skills = dict(before.keys), dict(before.skills)
        for skill_id, boxes in self.skills.items():
            chosen = boxes.key.get()
            if chosen == NO_KEY:
                keys.pop(skill_id, None)
            else:
                keys[skill_id] = key_from_name(chosen).unwrap()
            setting = replace(skills.get(skill_id, SkillSetting()), on=boxes.on.get())
            skill = boxes.skill
            if skill.role is not Role.FILLER:
                duration = self._seconds(f"{skill.name}, duration", boxes.duration, setting.duration_s,
                                         skill.duration_s, zero=False)
                cooldown = self._seconds(f"{skill.name}, cooldown", boxes.cooldown, setting.cooldown_s,
                                         skill.cooldown_s, zero=True)
                for read in (duration, cooldown):
                    if not is_successful(read):
                        return Failure(read.failure())
                setting = replace(setting, duration_s=duration.unwrap(), cooldown_s=cooldown.unwrap())
            if skill_id in skills or setting != SkillSetting():
                skills[skill_id] = setting
        picked = {entry: None if var.get() == NO_KEY_WORDS.get(entry, NO_KEY) else key_from_name(var.get()).unwrap()
                  for entry, var in self.keys.items()}
        # a move key the level has no use for is left out, as the loader wants it
        move_keys = replace(before.move_keys,
                            **{entry: picked[entry] if self._needed[entry] else None for entry in MOVE_LABELS})
        other_keys = {entry: picked[entry] for entry in OTHER_LABELS}
        parts: dict[str, float] = {}
        for entry in PART_LABELS:
            part = self._part(entry)
            if not is_successful(part):
                return Failure(part.failure())
            parts[entry] = part.unwrap()
        minutes = self._minutes()
        if not is_successful(minutes):
            return Failure(minutes.failure())
        loot = "key" if self.loot_var.get() == "key" else "pet"
        if loot == "key" and picked["pickup_key"] is None:
            return Failure(NO_PICKUP_KEY)
        return Success(replace(before, level=level, keys=keys, skills=skills, move_keys=move_keys, loot=loot,
                               solve_runes=self.solve_runes_var.get(), minutes=minutes.unwrap(), **parts, **other_keys))

    def _plain(self, refusal: str, path: Path) -> str:
        """`save_profile`'s refusal with the words of the window for the file's path and entries."""
        text = refusal.removeprefix(f"{path}: ")
        if text.startswith("level: "):
            text = "Level" + text.removeprefix("level")
        names = {f"move_keys.{entry}": label for entry, label in MOVE_LABELS.items()} | OTHER_LABELS
        names |= {f"keys.{skill.id}": skill.name for skill in self._kit}
        for entry in sorted(names, key=len, reverse=True):
            text = text.replace(entry, names[entry])
        return text

    def save(self) -> bool:
        """Write the file. False, with the reason at the bottom and the file unchanged, when it cannot be."""
        edited = self._edited()
        if not is_successful(edited):
            self.status_var.set(edited.failure())
            return False
        on_disk = load_profile(self.path)
        if not is_successful(on_disk) or on_disk.unwrap() != self._profile:  # it would undo what was written there
            self.status_var.set(CHANGED_OUTSIDE)
            return False
        profile = edited.unwrap()
        written = save_profile(profile, self.path)
        if not is_successful(written):
            self.status_var.set(self._plain(written.failure(), self.path))
            return False
        self._profile = profile
        for boxes in self.skills.values():
            self._show_times(boxes)  # an emptied box shows the usual number again
        for entry, var in self.parts.items():
            var.set(_percent(getattr(profile, entry)))
        self._follow_level()  # a row whose key he took away, for a skill the level has not, goes
        self._saved = self._values()
        self._retitle()
        kit = kit_for(self._kit, profile)  # saved all the same: such a file loads and can be repaired here
        self.status_var.set("Saved." if is_successful(kit) else f"Saved. A farm run cannot use it yet: {kit.failure()}")
        self._on_saved()
        return True

    def new(self) -> None:
        """"New": another profile of this class, with no skill keys yet, takes this window's place."""
        if not self._may_leave():
            return
        made = make_profile(self.window, self.path.parent, self._profile.class_key, self._level())
        if not is_successful(made):
            self.status_var.set(made.failure())
        elif (path := made.unwrap()) is not None:
            self._hand_over(path, NEW_SAID)

    def copy(self) -> None:
        """"Copy": what the window shows, unsaved changes too, under another name; this profile's file stays."""
        edited = self._edited()
        if not is_successful(edited):
            self.status_var.set(edited.failure())
            return
        path = _ask_file(self.window, f"Copy of {self.path.stem}", self.path.parent, self._profile.class_key)
        if path is None:
            return
        written = _write_new(replace(edited.unwrap(), name=path.stem), path)
        if not is_successful(written):
            self.status_var.set(self._plain(written.failure(), path))
            return
        said = (f"This is the copy, with your unsaved changes; {self.path.stem} is as you last saved it." if self.unsaved
                else f"This is the copy. The file of {self.path.stem} stays as it was.")
        self._hand_over(path, said)

    def _hand_over(self, path: Path, said: str) -> None:
        self.window.destroy()
        self._on_made(path, said)

    def close(self) -> bool:
        """The close button and the window's X: with unsaved changes it asks first. False = the window stays."""
        if not self._may_leave():
            return False
        self.window.destroy()
        return True

    def _may_leave(self) -> bool:
        """With unsaved changes it asks first. False = stay: Cancel, a save that could not be, or this question is still
        open (its box does not hold the main window)."""
        if self._asking:
            return False
        if self.unsaved:
            self._asking = True
            self.window.deiconify()  # Helix closing with this window minimised: the question must be seen
            answer = messagebox.askyesnocancel(
                "Unsaved changes", f"You have unsaved changes to {self.path.stem}.\nSave before closing?",
                parent=self.window)
            self._asking = False
            if answer is None or (answer and not self.save()):
                return False
        return True
