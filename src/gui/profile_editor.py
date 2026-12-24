"""The editor of one profile in the app (DES-B7 2.9, unit E1): the level, which key each move and skill is on, which
skills are used and their two times, and the limits of a run, so that nobody changes a profile in its file.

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
from tkinter import messagebox

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import KitSkill, Role, rows_for
from src.classes.moves import moves_for
from src.classes.table import CLASS_TABLE
from src.profile.active_kit import kit_for
from src.profile.profile import (KEY_NAMES, MAX_LEVEL, Profile, SkillSetting, key_from_name, key_name, load_profile,
                                 move_keys_needed, save_profile)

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
               "hp_before_rune": "Before a rune, drink HP below"}
LOOT_WORDS = {"pet": "a pet picks up", "key": "Helix presses the Pick up key"}
NO_PICKUP_KEY = ("Loot: Helix is to pick up, so choose a key at Pick up, or choose that a pet picks up. "
                 "Nothing was saved.")
_NUMBER = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+")


def _shown(number: float | None) -> str:
    return "" if number is None else str(number).removesuffix(".0")


def _percent(part: float) -> str:
    return _shown(round(part * 100.0, 4))


def _number(text: str) -> float:
    """The number typed, nan when it is none (digits and at most one point)."""
    return float(text) if _NUMBER.fullmatch(text) else math.nan


def _dot(text: str) -> str:
    return " (use a point, not a comma)" if "," in text else ""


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
    """The window on the profile of `path`, which was read as `profile`. `on_saved` runs after every save."""

    def __init__(self, parent: tk.Misc, path: Path, profile: Profile, on_saved: Callable[[], None]) -> None:
        self.path, self._profile, self._on_saved = path, profile, on_saved
        self._asking = False
        data = self._data = CLASS_TABLE[profile.class_key]
        self._kit = data.kit
        self.window = tk.Toplevel(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        head = tk.Frame(self.window)
        head.pack(anchor=tk.W, padx=8, pady=(8, 4))
        tk.Label(head, text=f"Profile: {path.stem}    Class: {data.name}    Level").pack(side=tk.LEFT)
        self.level_var = tk.StringVar(master=self.window, value=str(profile.level))
        tk.Entry(head, textvariable=self.level_var, width=5).pack(side=tk.LEFT, padx=4)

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
        tk.Label(self.window, textvariable=self.later_var, justify=tk.LEFT, wraplength=900).pack(anchor=tk.W, padx=8)
        tk.Label(self.window, text=f"{TIMES_HINT}\nThe main attack has no times of its own: Helix presses it after "
                                   f"every {data.movement_skill}, or as a map's farm points say.",
                 justify=tk.LEFT).pack(anchor=tk.W, padx=8)
        self._limits()
        self._set_in_game = tk.LabelFrame(self.window, text="Set in the game", padx=4, pady=4)
        self.hints_var = tk.StringVar(master=self.window)
        tk.Label(self._set_in_game, textvariable=self.hints_var, justify=tk.LEFT, wraplength=900).pack(anchor=tk.W)

        bottom = self._bottom = tk.Frame(self.window)
        bottom.pack(fill=tk.X, padx=8, pady=8)
        self.close_button = tk.Button(bottom, text="Close", command=self.close)
        self.close_button.pack(side=tk.RIGHT)
        self.save_button = tk.Button(bottom, text="Save", command=self.save)
        self.save_button.pack(side=tk.RIGHT, padx=8)
        self.status_var = tk.StringVar(master=self.window)
        tk.Label(bottom, textvariable=self.status_var, justify=tk.LEFT, wraplength=420).pack(side=tk.LEFT)

        self._follow_level()
        self._saved = self._values()
        for var in self._vars():
            var.trace_add("write", self._on_edit)
        self.level_var.trace_add("write", self._follow_level)
        self._retitle()

    # -- building ------------------------------------------------------------------------------------------------------

    def _group(self, title: str) -> tk.LabelFrame:
        group = tk.LabelFrame(self.window, text=title, padx=4, pady=4)
        group.pack(fill=tk.X, padx=8, pady=4)
        return group

    def _picker(self, parent: tk.Misc, value: str, no_key: str | None) -> tuple[ttk.Combobox, tk.StringVar]:
        var = tk.StringVar(master=self.window, value=value)
        values = PICKABLE if no_key is None else (no_key, *PICKABLE)
        width = 18 if no_key == PET_DRINKS else 8
        picker = ttk.Combobox(parent, textvariable=var, values=values, state="readonly", width=width, height=20)
        picker.bind("<MouseWheel>", lambda _event: "break")  # Tk's own: a wheel turn over a closed box picks another key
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
            self._set_in_game.pack(fill=tk.X, padx=8, pady=4, before=self._bottom)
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
        if not 0 <= value <= 100:  # nan fails this too
            return Failure(f"{PART_LABELS[entry]}: write a percentage from 0 to 100{_dot(text)}. Nothing was saved.")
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

    def _plain(self, refusal: str) -> str:
        """`save_profile`'s refusal with the words of the window for the file's path and entries."""
        text = refusal.removeprefix(f"{self.path}: ")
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
            self.status_var.set(self._plain(written.failure()))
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

    def close(self) -> bool:
        """The close button and the window's X: with unsaved changes it asks first. False = the window stays: Cancel, a
        save that could not be, or this question is still open (its box does not hold the main window)."""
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
        self.window.destroy()
        return True
