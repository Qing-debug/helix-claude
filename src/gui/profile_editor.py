"""The editor of one profile in the app (DES-B7 2.9, unit E1): which key each move and skill is on, which skills are
used, and their two times, so that nobody changes a profile in its file.

What the window shows comes from the profile and the class data; no line knows a class or a skill (H198). What it does
not show (name, level, limits, order, measured numbers) is written back as it was. It is a window of its own: Start is
refused while it is open (`SetupRows.problem`), and the button that opens it is grey during a run."""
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
from src.classes.table import CLASS_TABLE
from src.profile.active_kit import kit_for
from src.profile.profile import (KEY_NAMES, Profile, SkillSetting, key_from_name, key_name, load_profile,
                                 save_profile)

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
_SECONDS = re.compile(r"[0-9]+(?:\.[0-9]*)?|\.[0-9]+")


def _shown(seconds: float | None) -> str:
    return "" if seconds is None else str(seconds).removesuffix(".0")


@dataclass
class SkillBoxes:
    skill: KitSkill
    on: tk.BooleanVar
    key: tk.StringVar
    duration: tk.StringVar
    cooldown: tk.StringVar


class ProfileEditor:
    """The window on the profile of `path`, which was read as `profile`. `on_saved` runs after every save."""

    def __init__(self, parent: tk.Misc, path: Path, profile: Profile, on_saved: Callable[[], None]) -> None:
        self.path, self._profile, self._on_saved = path, profile, on_saved
        self._asking = False
        data = CLASS_TABLE[profile.class_key]
        self._kit = data.kit
        self.window = tk.Toplevel(parent)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        tk.Label(self.window, text=f"Profile: {path.stem}    Class: {data.name}    Level {profile.level}").pack(
            anchor=tk.W, padx=8, pady=(8, 4))

        self.keys: dict[str, tk.StringVar] = {}  # entry -> the key in its box
        moves = self._group("Moves")
        for column, (entry, label) in enumerate(MOVE_LABELS.items()):
            key = getattr(profile.move_keys, entry)
            if key is not None:  # a profile that loads has exactly the move keys its class needs
                self._key_box(moves, column, entry, label, key_name(key))
        others = self._group("Other keys")
        for column, (entry, label) in enumerate(OTHER_LABELS.items()):
            key = getattr(profile, entry)
            self._key_box(others, column, entry, label, NO_KEY_WORDS[entry] if key is None else key_name(key))

        table = self._group("Skills")
        for column, text in enumerate(("On", "Skill", "Key", "Duration (s)", "Cooldown (s)")):
            tk.Label(table, text=text).grid(row=0, column=column, sticky=tk.W, padx=4)
        level_rows = rows_for(data.kit, profile.level)
        # a key on a skill the level does not have is shown too, so that it can be taken away
        others_with_a_key = tuple(s for s in data.kit if s.id in profile.keys and s not in level_rows)
        self.skills: dict[str, SkillBoxes] = {}
        for row, skill in enumerate((*level_rows, *others_with_a_key), start=1):
            self._skill_row(table, row, skill, skill in level_rows)
        tk.Label(self.window, text=TIMES_HINT).pack(anchor=tk.W, padx=8)

        bottom = tk.Frame(self.window)
        bottom.pack(fill=tk.X, padx=8, pady=8)
        self.close_button = tk.Button(bottom, text="Close", command=self.close)
        self.close_button.pack(side=tk.RIGHT)
        self.save_button = tk.Button(bottom, text="Save", command=self.save)
        self.save_button.pack(side=tk.RIGHT, padx=8)
        self.status_var = tk.StringVar(master=self.window)
        tk.Label(bottom, textvariable=self.status_var, justify=tk.LEFT, wraplength=420).pack(side=tk.LEFT)

        self._saved = self._values()
        for var in self._vars():
            var.trace_add("write", self._on_edit)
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

    def _key_box(self, parent: tk.Misc, column: int, entry: str, label: str, value: str) -> None:
        tk.Label(parent, text=label).grid(row=0, column=2 * column, padx=(8, 2))
        picker, self.keys[entry] = self._picker(parent, value, NO_KEY_WORDS.get(entry))
        picker.grid(row=0, column=2 * column + 1)

    def _skill_row(self, table: tk.Misc, row: int, skill: KitSkill, of_level: bool) -> None:
        setting = self._profile.skills.get(skill.id, SkillSetting())
        key = self._profile.keys.get(skill.id)
        picker, key_var = self._picker(table, NO_KEY if key is None else key_name(key), NO_KEY)
        boxes = self.skills[skill.id] = SkillBoxes(skill, tk.BooleanVar(master=self.window, value=setting.on), key_var,
                                                   tk.StringVar(master=self.window), tk.StringVar(master=self.window))
        self._show_times(boxes)
        name = skill.name
        if skill.role is Role.FILLER:
            name += " (main attack)"
        if not of_level:
            name += f" - not a skill at level {self._profile.level}: set its key to {NO_KEY}"
        tk.Checkbutton(table, variable=boxes.on).grid(row=row, column=0)
        tk.Label(table, text=name).grid(row=row, column=1, sticky=tk.W, padx=4)
        picker.grid(row=row, column=2, padx=4, pady=1)
        main = skill.role is Role.FILLER  # it follows the movement skill: it has no times of its own
        for column, var, none in ((3, boxes.duration, skill.duration_s is None), (4, boxes.cooldown, False)):
            tk.Entry(table, textvariable=var, width=8, state="disabled" if main or none else "normal").grid(
                row=row, column=column, padx=4)

    def _show_times(self, boxes: SkillBoxes) -> None:
        """The times in force: the profile's, else the usual ones of the class."""
        if boxes.skill.role is Role.FILLER:
            return
        setting = self._profile.skills.get(boxes.skill.id, SkillSetting())
        boxes.duration.set(_shown(boxes.skill.duration_s if setting.duration_s is None else setting.duration_s))
        boxes.cooldown.set(_shown(boxes.skill.cooldown_s if setting.cooldown_s is None else setting.cooldown_s))

    # -- what was changed ----------------------------------------------------------------------------------------------

    def _vars(self) -> list[tk.Variable]:
        return [*self.keys.values(),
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
        value = float(text) if _SECONDS.fullmatch(text) else math.nan
        if not (math.isfinite(value) and (value > 0 or (zero and value == 0))):
            return Failure(f"{name}: write a number of seconds{', 0 or more' if zero else ' above 0'}. Nothing was saved.")
        return Success(None if value == usual else value)

    def _edited(self) -> Result[Profile, str]:
        """The profile with what the boxes hold, or why a box cannot be read."""
        before = self._profile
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
        picked = {entry: None if var.get() == NO_KEY_WORDS.get(entry) else key_from_name(var.get()).unwrap()
                  for entry, var in self.keys.items()}
        move_keys = replace(before.move_keys, **{entry: picked[entry] for entry in MOVE_LABELS if entry in picked})
        other_keys = {entry: picked[entry] for entry in OTHER_LABELS}
        return Success(replace(before, keys=keys, skills=skills, move_keys=move_keys, **other_keys))

    def _plain(self, refusal: str) -> str:
        """`save_profile`'s refusal with the words of the window for the file's path and entries."""
        text = refusal.removeprefix(f"{self.path}: ")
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
