"""The row of live numbers of a farm run (DES-B7 2.6): `numbers_text` and `ended_text` are pure, `FarmNumbers` is the label.
And `NeedsLookPanel` (2.5), which shows how a run ended that nobody has looked at yet. The widgets on the Tk thread only."""
import json
import time
import tkinter as tk
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PIL import Image, ImageTk

from src.farm.needs_look import NeedsLook
from src.farm.session import FarmStatus, Mode
from src.gui.run_texts import LOOKED_BUTTON_TEXT, happenedText, lookText

SUMMARY_FILE = "farm_summary.json"  # `src.farm.summary.SUMMARY`, which this package may not import (contract p)
OLD_NEWS_NS = 5_000_000_000  # [first value] news come up to twice a second; a rune solve keeps the run busy for a while
OLD_COLOR = "gray50"
_BETWEEN = " · "
NEEDS_LOOK_TITLE = "The last farm run needs a look"
CUT_OFF_TITLE = "An earlier farm run did not end properly"
CUT_OFF_TEXT = ("Helix was closed, crashed or lost power during that run, or the run is still going in another window. Look at the "
                "game, and at other Helix windows, before you go on.")
UNREADABLE_TEXT = "The note about the last run cannot be read."
NO_PICTURE_TEXT = "There is no picture of the end."
_PICTURE_SIZE = (352, 198)  # whole in a window 800 px high, with a status line of four rows
_MODES = {Mode.FARM: "Farming", Mode.RUNE: "Solving a rune"}


def _percent(value: float | None) -> str:
    return "?" if value is None else f"{value * 100:.0f} %"


def _exp(gained: float | None, per_hour: float | None) -> str:
    if gained is None:
        return "EXP: cannot be read"
    if per_hour is None:
        return f"EXP {gained:+,.0f}{_BETWEEN}EXP per hour: not known yet"
    rate = f"{per_hour / 1e6:.1f} million" if per_hour >= 1e6 else f"{per_hour:,.0f}"
    return f"EXP {gained:+,.0f} ({rate} per hour)"


def _row(head: str, status: FarmStatus, exp: str, runes: int) -> str:
    level = "?" if status.level is None else str(status.level)
    potions = "1 potion" if status.drinks == 1 else f"{status.drinks} potions"
    return _BETWEEN.join((head, f"HP {_percent(status.hp)}", f"MP {_percent(status.mp)}", f"level {level}", exp,
                          f"{status.casts} attacks and skills", potions, f"runes solved: {runes}"))


def numbers_text(status: FarmStatus) -> str:
    """The row while the run goes on; what is not known shows as "?"."""
    text = _row(f"{_MODES[status.mode]}{_BETWEEN}lap {status.lap}", status, _exp(status.exp_gained, status.exp_per_hour),
                status.runes_solved)
    if status.rune.present and status.mode is Mode.FARM:
        text += f"{_BETWEEN}a rune is on the map"
    return text


def read_summary(folder: Path) -> dict[str, float]:
    """The numbers of a farm run's summary by name; empty for a walk's folder and for a file that cannot be read."""
    try:
        document = json.loads((folder / SUMMARY_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(document, dict):
        return {}
    return {name: value for name, value in document.items() if isinstance(value, int | float) and not isinstance(value, bool)}


def minutes_text(minutes: float) -> str:
    return f"{minutes:.1f}".removesuffix(".0") + " min"


def ended_text(status: FarmStatus, summary: dict[str, float]) -> str:
    """The row after the end: the last values, with time, laps, EXP and runes from the run's summary where it has them."""
    head = f"Farmed for {minutes_text(summary['minutes'])}" if "minutes" in summary else "The last numbers"
    laps = f"{summary['laps']:.0f} {'lap' if summary['laps'] == 1 else 'laps'}" if "laps" in summary else f"lap {status.lap}"
    gained, per_hour = status.exp_gained, status.exp_per_hour
    if "exp_gained" in summary:
        gained, per_hour = summary["exp_gained"], summary.get("exp_per_hour")
    return _row(f"{head}{_BETWEEN}{laps}", status, _exp(gained, per_hour), int(summary.get("runes_solved", status.runes_solved)))


class FarmNumbers:
    """The row in the window: hidden until the first numbers of a run, then shown until the next Start."""

    def __init__(self, parent: tk.Misc, now_ns: Callable[[], int] = time.perf_counter_ns) -> None:
        self.now_ns = now_ns  # the clock of `FarmStatus.t_ns`
        self.label = tk.Label(parent, anchor="w", justify=tk.LEFT)
        self.label.bind("<Configure>", lambda event: self.label.configure(wraplength=max(event.width - 8, 1)))
        self._color = self.label.cget("fg")

    def show(self, status: FarmStatus, *, running: bool) -> None:
        """While `running`, numbers older than 5 s turn grey and say how old they are."""
        text = numbers_text(status)
        age_ns = self.now_ns() - status.t_ns if running else 0
        if age_ns > OLD_NEWS_NS:
            text += f"{_BETWEEN}last news {age_ns // 1_000_000_000} s ago"
        self._write(text, OLD_COLOR if age_ns > OLD_NEWS_NS else self._color)

    def ended(self, status: FarmStatus, folder: Path | None) -> None:
        self._write(ended_text(status, {} if folder is None else read_summary(folder)), self._color)

    def hide(self) -> None:
        self.label.pack_forget()

    def _write(self, text: str, color: str) -> None:
        if (text, color) != (self.label.cget("text"), str(self.label.cget("fg"))):
            self.label.configure(text=text, fg=color)
        if not self.label.winfo_manager():
            self.label.pack(side=tk.TOP, fill=tk.X)


class NeedsLookPanel:
    """Above the picture area while a needs-a-look note is there: what happened, the last picture and the button, which is
    the only thing in the app that takes the note away (`on_looked`). It reads no note itself."""

    def __init__(self, parent: tk.Misc, *, after: tk.Misc, on_looked: Callable[[], None]) -> None:
        self._after = after  # packed behind it, so on a low window the picture area gives way and not what stands before
        self.frame = tk.LabelFrame(parent, padx=8, pady=4)
        self.picture_label = tk.Label(self.frame)
        self.picture_label.pack(side=tk.LEFT, anchor="n", padx=(0, 12))
        self.text_label = tk.Label(self.frame, anchor="w", justify=tk.LEFT)
        self.text_label.pack(side=tk.TOP, fill=tk.X)
        self.text_label.bind("<Configure>", lambda event: self.text_label.configure(wraplength=max(event.width - 8, 1)))
        # for the mouse alone: a key that lands in this window must never press it
        self.button = tk.Button(self.frame, text=LOOKED_BUTTON_TEXT, command=on_looked, takefocus=0)
        self.button.pack(side=tk.TOP, anchor="w", pady=(6, 0))
        self._photo: ImageTk.PhotoImage | None = None  # the shown picture, kept so Tk does not drop it

    def show(self, needs: NeedsLook, times: str) -> None:
        """`times` is the line with the run's start and end, "" for none."""
        if needs.state == "ended":
            title, lines = NEEDS_LOOK_TITLE, [happenedText(needs), lookText(needs.look), times]
            self._photo = self._load(needs.picture)
            picture_text = "" if self._photo is not None else NO_PICTURE_TEXT
        else:
            title, lines = CUT_OFF_TITLE, [CUT_OFF_TEXT, UNREADABLE_TEXT if needs.detail else "", times]
            self._photo, picture_text = None, ""
        self.frame.configure(text=title)
        self.text_label.configure(text="\n".join(line for line in lines if line))
        self._show_picture(picture_text)
        self.frame.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(0, 6), after=self._after)

    def hide(self) -> None:
        self.frame.pack_forget()
        self._photo = None  # dropped here on the Tk thread: garbage is not collected during a run
        self._show_picture("")

    def _show_picture(self, text: str) -> None:
        image: Any = "" if self._photo is None else self._photo
        self.picture_label.configure(image=image, text=text)

    def _load(self, path: str | None) -> ImageTk.PhotoImage | None:
        if path is None:
            return None
        try:
            with Image.open(path) as picture:
                small = picture.convert("RGB")
            small.thumbnail(_PICTURE_SIZE)
            return ImageTk.PhotoImage(small, master=self.frame)
        except Exception:  # the file is gone or damaged; the note counts without its picture
            return None
