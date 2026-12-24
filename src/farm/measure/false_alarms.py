"""`python -m src.farm.measure.false_alarms --set <set.json> --class-key K --hours 2.5 [--moving-hours 1.0] [--jobs N]`:
the false-alarm budget (DES-B6a 2.9). It plays recordings of the game through the same readers and rules as a run and
counts how often a farm run would have been ended, kept from starting, or left waiting for a person, for nothing. No key,
no board, no window; it deletes nothing.

`set.json` (keep it in the gitignored `data/`) is a list with one entry per recording:

    folder         relative to `set.json`, or absolute
    form           "recorder" (made by `record_game` or a run) or "old" (PNG files of the whole monitor, with `stamps.csv`
                   or named by their second)
    kind           "idle", "play" or "run"
    class_key      whose skills are on the pictures
    front          was the game the window with the keyboard: true, false, or null = it changed or nobody knows
    pictures       "old" only: "<first>-<last>", names without .png, both included; one folder may stand in several entries
    minimap_box    "old" only: [x1, y1, x2, y2] on the monitor
    needs_mp       false for a class without MP or a player without a key for an MP potion; default true
    true_events    [{"from_s", "to_s", "what"}]: somebody looked and the alarm there is right. Seconds from the first
                   picture of the entry, as in the output; default none
    found_here     a false alarm was found in it: it stays as a test and gives no hours; default false

Beside it the command writes `result.json` (the numbers, the alarms and the verdict), `played.json` (what each recording
showed, so that only a change of the code or of the recording plays it again, and a new `true_events` does not) and
`keep-<folder>.json` per recording (what `python -m src.screen.record keep` may not thin out).

Causes in `alarms`: those of `safety.StopCause`; `final_look` = a run that ended here would wait for a person;
`start_refused` = a run could not start here.

When all that has passed, the covered-window test runs (DES-B6a 2.10, `covered_window.py`): windows pasted into the
recordings of `kind` "play" and "run" with `front` true. It takes hours and runs anew in every call.

Exit 0 passed, 1 not passed, 2 wrong use.
"""

import argparse
import csv
import hashlib
import json
import math
import os
import re
import sys
import tempfile
import time
from bisect import bisect_left, bisect_right
from collections import deque
from collections.abc import Callable, Iterable, Iterator, Sequence
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, get_args

import cv2
import numpy as np

from src.farm.farm_log import FarmLog
from src.farm.needs_look import STATE_DIR, read_needs_look
from src.farm.run_end import FINAL_LOOK_S, HOLD_AFTER_S, LOOK_MORE_S, judge_look, look_open
from src.farm.safety import FOCUS_LOST_S, SafetyMonitor, WatchName, WatchRules, blind, can_start, unsure
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import load_expects, load_pictures
from src.screen.types import Box, HudState, ScreenFrame
from src.screen.watch import HudWatch

RESULT, PLAYED = "result.json", "played.json"
ROOT = Path(__file__).resolve().parents[3]  # the checkout the running code lies in

_S = 1_000_000_000
_HOUR = 3600 * _S
STRETCH_GAP_NS = 2 * _S  # a longer hole is one of the recording, not a dead capture: everything starts anew after it
PACE_GAP_NS = _S // 2  # pictures further apart add no hours
START_NS, START_FRESH_NS = 5 * _S, 1 * _S  # the start checks look for 5 s, at pictures 1 s after their first one
UNREAD_NS = 1 * _S
CLIPS_PER_HOUR = 40  # of `overlay` and of `unread`, each

Span = tuple[int, int]  # picture stamps, both ends included


class _WrongUse(Exception):
    """Exit 2, with this text."""


# --- set.json ----------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Entry:
    """One entry of `set.json`."""

    folder: Path
    form: str
    kind: str
    class_key: str
    front: bool | None
    pictures: str | None
    minimap_box: Box | None
    needs_mp: bool
    true_events: tuple[tuple[float, float], ...]
    found_here: bool

    @property
    def name(self) -> str:
        return self.folder.name if self.pictures is None else f"{self.folder.name} {self.pictures}"


_NEEDED = {"folder", "form", "kind", "class_key", "front"}
_OLD_ONLY = {"pictures", "minimap_box"}
_OPTIONAL = {"needs_mp", "true_events", "found_here"}


def _entry(raw: object, base: Path) -> Entry:
    if not isinstance(raw, dict):
        raise _WrongUse("an entry is not an object")
    where = f"entry {raw.get('folder')}"
    if missing := _NEEDED - raw.keys():
        raise _WrongUse(f"{where}: {', '.join(sorted(missing))} missing")
    if unknown := raw.keys() - _NEEDED - _OLD_ONLY - _OPTIONAL:  # a misspelt one would silently count for nothing
        raise _WrongUse(f"{where}: unknown: {', '.join(sorted(unknown))}")
    if raw["form"] not in ("recorder", "old") or raw["kind"] not in ("idle", "play", "run"):
        raise _WrongUse(f"{where}: form is recorder or old, kind is idle, play or run")
    needs_mp, found_here = raw.get("needs_mp", True), raw.get("found_here", False)
    if not (raw["front"] is None or isinstance(raw["front"], bool)) or not isinstance(needs_mp, bool) \
            or not isinstance(found_here, bool):
        raise _WrongUse(f"{where}: front is true, false or null; needs_mp and found_here are true or false")
    old = raw["form"] == "old"
    if not old and _OLD_ONLY & raw.keys():
        raise _WrongUse(f"{where}: pictures and minimap_box are only for the form old")
    try:
        box = tuple(int(value) for value in raw["minimap_box"]) if old else None
        events = tuple((float(event["from_s"]), float(event["to_s"])) for event in raw.get("true_events", []))
    except (KeyError, TypeError, ValueError) as error:
        raise _WrongUse(f"{where}: minimap_box or true_events: {type(error).__name__}: {error}") from None
    if (box is not None and len(box) != 4) or not all(0 <= start <= end < math.inf for start, end in events):
        raise _WrongUse(f"{where}: minimap_box has four numbers, and a true event ends after it began")
    folder = base / str(raw["folder"])
    if not folder.is_dir():
        raise _WrongUse(f"{where}: {folder} is not a folder")
    pictures = raw.get("pictures")
    entry = Entry(folder.resolve(), raw["form"], raw["kind"], str(raw["class_key"]), raw["front"],
                  None if pictures is None else str(pictures), box, needs_mp, events, found_here)  # type: ignore[arg-type]
    if old:
        _old_files(entry.folder, entry.pictures)  # an unknown name shows before anything is played
    return entry


def read_set(path: Path) -> list[Entry]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise _WrongUse(f"{path} cannot be read: {error}") from None
    if not isinstance(raw, list) or not raw:
        raise _WrongUse(f"{path} is not a list of recordings")
    entries = [_entry(one, path.parent) for one in raw]
    names = [entry.name for entry in entries]
    if twice := {name for name in names if names.count(name) > 1}:  # one keep file per name, and no hour counts twice
        raise _WrongUse(f"two entries are called {', '.join(sorted(twice))}")
    seen: set[Path] = set()
    for entry in entries:
        files = {path for path, _ in _old_files(entry.folder, entry.pictures)} if entry.form == "old" else set()
        if files & seen:
            raise _WrongUse(f"{entry.name}: another entry has some of these pictures too, so their time would count twice")
        seen |= files
    return entries


# --- the old form ------------------------------------------------------------------------------------------------------

def _old_files(folder: Path, pictures: str | None) -> list[tuple[Path, int]]:
    """The files of an old recording with their stamps, in the order of time."""
    stamps = folder / "stamps.csv"
    if stamps.is_file():
        with open(stamps, encoding="utf-8", newline="") as file:
            files = [(folder / f"{int(row['index']):05d}.png", int(row["t_ns"])) for row in csv.DictReader(file)]
        files = [one for one in files if one[0].is_file()]
    else:
        files = [(path, round(float(path.stem) * _S)) for path in folder.glob("*.png")
                 if re.fullmatch(r"\d+\.\d+", path.stem)]
    files.sort(key=lambda one: one[1])
    if pictures is None:
        return files
    names = [path.stem for path, _ in files]
    first, _, last = pictures.partition("-")
    if first not in names or last not in names or names.index(first) > names.index(last):
        raise _WrongUse(f"{folder}: there are no pictures {pictures}")
    return files[names.index(first):names.index(last) + 1]


def load_old(folder: Path, minimap_box: Box, pictures: str | None = None) -> Iterator[ScreenFrame]:
    """The pictures of an old recording like live ones, with the minimap always at `minimap_box`: nothing here looks for
    it. A file that is no picture is left out."""
    for path, t_ns in _old_files(folder, pictures):
        bgr = cv2.imdecode(np.fromfile(path, np.uint8), cv2.IMREAD_COLOR)
        if bgr is not None:
            yield ScreenFrame(bgr, t_ns, minimap_box)


# --- playing back ------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Found:
    """Something that would have ended a run or kept one from starting."""

    from_ns: int
    to_ns: int
    t_ns: int  # what `second` in the result means
    cause: str
    detail: str


@dataclass
class Played:
    """What a recording showed, before `true_events` and `found_here` are looked at. All of it goes into `played.json`."""

    first_ns: int = 0
    last_ns: int = 0
    pictures: int = 0
    took_s: float = 0.0
    tested: list[Span] = field(default_factory=list)  # pictures at the pace of a run, with the rules on
    rules: list[Found] = field(default_factory=list)  # from the last good picture before to the first one after it
    looks: list[Found] = field(default_factory=list)  # each final look that is not clear
    starts: list[Found] = field(default_factory=list)  # a span of moments at which the start checks would begin and refuse
    passed_over: list[Span] = field(default_factory=list)  # looks that passed over one bad picture
    misreads: list[Span] = field(default_factory=list)  # the title bar looked active while the game was not in front
    overlays: list[Span] = field(default_factory=list)  # the life of each unknown overlay that would have held her keys
    unread: list[int] = field(default_factory=list)  # when a number began to be unreadable for 1 s or more
    runes: list[Span] = field(default_factory=list)  # the announced rune panels


def make_watch(class_key: str) -> HudWatch:
    """The reader as a run has it, with its default window finder; it is only stepped, never started."""
    layout = load_layout(DEFAULT_LAYOUT).unwrap().for_class(class_key)
    return HudWatch(None, layout, on_state=lambda _: None, beat=lambda: None, on_error=lambda _: None)


def armed_rules(state_dir: Path, now_ns: Callable[[], int], *, in_front: bool) -> tuple[SafetyMonitor, WatchRules]:
    """New ones for each use: a monitor cannot be used twice, and rules belong to one monitor. Without `in_front` the title
    bar proves nothing, and the rules stay as before the focus pass."""
    monitor = SafetyMonitor(FarmLog(), state_dir)  # a log that is not open writes nothing
    monitor.use_clock(now_ns)
    monitor.bind(lambda _: None)
    rules = WatchRules(monitor)
    for watch in get_args(WatchName):
        monitor.beat(watch)
    if in_front:
        rules.focus_pass(False)
    refusal = monitor.arm()
    assert refusal is None, refusal
    return monitor, rules


def play(entry: Entry) -> Played:
    """One recording through the readers and the rules, by the stamps of its pictures."""
    began = time.perf_counter()
    played = Played()
    if entry.form == "old":
        assert entry.minimap_box is not None
        frames, calls = load_old(entry.folder, entry.minimap_box, entry.pictures), deque()
    else:
        frames, calls = load_pictures(entry.folder), deque(load_expects(entry.folder))
    played.runes = [(call.t_ns, call.until_ns) for call in calls]
    stretch: _Stretch | None = None
    with tempfile.TemporaryDirectory(prefix="helix-false-alarms-") as state_dir:
        for frame in frames:
            if stretch is None or frame.t_ns - played.last_ns > STRETCH_GAP_NS:
                if stretch is not None:
                    stretch.end()
                stretch = _Stretch(entry, played, Path(state_dir))
            while calls and calls[0].t_ns < frame.t_ns:
                call = calls.popleft()
                stretch.hud.expect(call.kind, call.box, call.until_ns)  # a saved cut's px are its frame's px
            stretch.add(stretch.hud.step(frame))
            played.first_ns = played.first_ns if played.pictures else frame.t_ns
            played.last_ns = frame.t_ns
            played.pictures += 1
        if stretch is not None:
            stretch.end()
    played.took_s = time.perf_counter() - began
    return played


class _Stretch:
    """The pictures between two holes, as a run that starts with the first of them would see them."""

    def __init__(self, entry: Entry, played: Played, state_dir: Path) -> None:
        self.hud = make_watch(entry.class_key)
        self._entry, self._played, self._state_dir = entry, played, state_dir
        self._states: list[HudState] = []
        self._monitor: SafetyMonitor | None = None  # None: after an alarm, until nothing is wrong any more
        self._rules: WatchRules | None = None
        self._now_ns = 0
        self._fine_ns = 0  # the newest picture with nothing wrong
        self._active_ns: int | None = None
        self._overlays: dict[int, Span] = {}
        self._unread_ns: dict[str, int] = {}
        self._said: set[int] = set()  # what `unread` has of this stretch

    def add(self, state: HudState) -> None:
        t, fine = state.t_ns, self._fine(state)
        self._now_ns = t
        if not self._states:
            self._fine_ns = t
        elif self._rules is not None and t - self._states[-1].t_ns <= PACE_GAP_NS:
            self._count(self._states[-1].t_ns, t)
        if self._rules is None and (fine or not self._states):
            self._end_trouble()
            self._start_rules()
        self._states.append(state)
        if fine:
            self._fine_ns = t
        if self._rules is not None and self._monitor is not None:
            self._rules.on_state(state)
            first = self._monitor.first()
            if first is not None:
                self._played.rules.append(Found(self._fine_ns, t, t, str(first.reason), first.detail))
                self._monitor = self._rules = None
        self._note(state)

    def end(self) -> None:
        if self._rules is None:
            self._end_trouble()
        self._played.overlays += self._overlays.values()
        looks, passed_over = _looks(self._states, self._entry.form == "old")
        self._played.looks += looks
        self._played.passed_over += passed_over
        self._played.starts += _refused_starts(self._states, self._entry.needs_mp)

    def _fine(self, state: HudState) -> bool:
        doubt = unsure if self._entry.front is True else blind
        return doubt(state, state.t_ns) is None and state.title_active is not None

    def _start_rules(self) -> None:
        self._monitor, self._rules = armed_rules(self._state_dir, lambda: self._now_ns, in_front=self._entry.front is True)

    def _end_trouble(self) -> None:
        if self._states and self._played.rules:
            self._played.rules[-1] = replace(self._played.rules[-1], to_ns=self._now_ns)

    def _count(self, from_ns: int, to_ns: int) -> None:
        tested = self._played.tested
        if tested and tested[-1][1] == from_ns:
            tested[-1] = tested[-1][0], to_ns
        else:
            tested.append((from_ns, to_ns))

    def _note(self, state: HudState) -> None:
        """What the counting needs besides the alarms."""
        t = state.t_ns
        if self._entry.front is False and state.title_active is True:
            if self._active_ns is None:
                self._active_ns = t
            if t - self._active_ns >= FOCUS_LOST_S * _S:
                if self._played.misreads and self._played.misreads[-1][0] == self._active_ns:
                    self._played.misreads.pop()
                self._played.misreads.append((self._active_ns, t))
        else:
            self._active_ns = None
        for over in state.overlays:
            if over.kind == "unknown" and t - over.first_seen_ns >= HOLD_AFTER_S * _S:
                self._overlays[over.first_seen_ns] = over.first_seen_ns, t
        for name in ("hp", "exp", "exp_points", "level"):
            if not state.anchor_ok or getattr(state, name) is not None:
                self._unread_ns.pop(name, None)
                continue
            since = self._unread_ns.setdefault(name, t)
            if t - since >= UNREAD_NS and since not in self._said:  # numbers that went together are one
                self._said.add(since)
                self._played.unread.append(since)


def _looks(states: Sequence[HudState], old: bool) -> tuple[list[Found], list[Span]]:
    """A final look every 2 s: those that are not clear, and those that passed over a bad picture."""
    stamps = [state.t_ns for state in states]
    found: list[Found] = []
    passed_over: list[Span] = []
    start = stamps[0]
    while (look := _one_look(states, stamps, start, old)) is not None:
        end, clear, text = look
        if clear and text != "clear":
            passed_over.append((start, end))
        elif not clear and not (old and text.startswith("not clear: no fresh picture")):
            found.append(Found(start, end, start, "final_look", text))
        start += round(FINAL_LOOK_S * _S)
    return found, passed_over


def _one_look(states: Sequence[HudState], stamps: Sequence[int], start: int, old: bool) -> tuple[int, bool, str] | None:
    """The end and the answer of a final look that begins at `start`; None when the recording ends first. How far the
    pictures of an old recording lie apart says nothing about the capture of a run, so there the look ends with its last
    picture: what that one shows still counts."""
    end, last = start + round(FINAL_LOOK_S * _S), start + round((FINAL_LOOK_S + LOOK_MORE_S) * _S)
    if stamps[-1] < end:
        return None
    begin, count = bisect_right(stamps, start), bisect_right(stamps, end)
    while look_open(states[begin:count], start, end):
        if count == len(states):
            return None
        end = min(stamps[count], last)
        count += stamps[count] <= last
    judged_to = stamps[count - 1] if old and count > begin else end
    return end, *judge_look(states[begin:count], start, judged_to)


def _refused_starts(states: Sequence[HudState], needs_mp: bool) -> list[Found]:
    """The start checks begun at every picture; refusals of neighbours are one."""
    stamps = [state.t_ns for state in states]
    why = [can_start(state, state.t_ns, needs_mp) for state in states]
    good = [t for t, reason in zip(stamps, why) if reason is None]
    found: list[Found] = []
    before = False
    for start in stamps:
        if stamps[-1] < start + START_NS:
            break
        at = bisect_left(good, start + START_FRESH_NS)
        refused = at == len(good) or good[at] > start + START_NS
        if refused and before:
            found[-1] = replace(found[-1], to_ns=start)
        elif refused:
            text = str(why[bisect_right(stamps, start + START_NS) - 1])
            found.append(Found(start, start, start, "start_refused", f"No start for 5 s: {text}."))
        before = refused
    return found


# --- counting ----------------------------------------------------------------------------------------------------------

def _meets(from_ns: int, to_ns: int, spans: Iterable[Span]) -> bool:
    return any(from_ns <= end and start <= to_ns for start, end in spans)


def _without(span: Span, cuts: Iterable[Span]) -> list[Span]:
    """What is left of `span`."""
    left = [span]
    for start, end in cuts:
        left = [part for a, b in left for part in ((a, min(b, start - 1)), (max(a, end + 1), b)) if part[0] <= part[1]]
    return left


def _events(entry: Entry, played: Played) -> list[Span]:
    return [(played.first_ns + round(start * _S), played.first_ns + round(end * _S)) for start, end in entry.true_events]


def alarms_of(played: Played, events: Sequence[Span]) -> list[Found]:
    """The alarms outside `events`. What lasts is one alarm; and what has already ended the run is not counted again as a
    final look or a refused start."""
    rules = [alarm for alarm in played.rules if not _meets(alarm.t_ns, alarm.t_ns, events)]
    cuts = [*events, *((alarm.from_ns, alarm.to_ns) for alarm in rules)]
    looks: list[Found] = []
    for look in played.looks:
        if _meets(look.from_ns, look.to_ns, cuts):
            continue
        if looks and look.from_ns <= looks[-1].to_ns:
            looks[-1] = replace(looks[-1], to_ns=look.to_ns)
        else:
            looks.append(look)
    starts = [replace(start, from_ns=a, to_ns=b, t_ns=a) for start in played.starts
              for a, b in _without((start.from_ns, start.to_ns), [(a - START_NS, b) for a, b in cuts])]
    return sorted([*rules, *looks, *starts], key=lambda alarm: alarm.t_ns)


def _hours(entry: Entry, played: Played, thinned: dict[str, Any] | None, reader_sum: str) -> float:
    if entry.found_here:
        return 0.0
    if thinned is not None:  # its clips are only a part of the hours that were judged
        return float(thinned["hours"]) if thinned["sha256"] == reader_sum else 0.0
    events = _events(entry, played)
    return sum(b - a for span in played.tested for a, b in _without(span, events)) / _HOUR


def _spread(clips: Sequence[Any], hours: float) -> list[Any]:
    """At most 40 per hour, evenly over the recording."""
    limit = max(1, math.ceil(CLIPS_PER_HOUR * hours))
    if len(clips) <= limit:
        return list(clips)
    return [clips[round(i * (len(clips) - 1) / max(1, limit - 1))] for i in range(limit)]


def keep_windows(entry: Entry, played: Played) -> list[dict[str, Any]]:
    """What must stay when the recording is thinned out."""
    events = _events(entry, played)
    windows: list[tuple[int, int, str]] = []

    def add(why: str, from_ns: int, to_ns: int, before_s: int, after_s: int) -> None:
        windows.append((from_ns - before_s * _S, to_ns + after_s * _S, why))

    # With and without the events, because an alarm in an event can hide a false one beside it.
    for alarm in {*alarms_of(played, ()), *alarms_of(played, events)}:
        ends_ns = alarm.t_ns if alarm in played.rules else alarm.to_ns
        add("alarm", alarm.t_ns, ends_ns, 10, 5)
    if entry.kind == "run":
        add("stop", played.last_ns, played.last_ns, 60, 0)
    for start, end in events:
        add("event", start, end, 10, 5)
    length = (played.last_ns - played.first_ns) / _HOUR
    for start, end in _spread(played.overlays, length):
        add("overlay", start, end, 2, 2)
    for start, end in played.runes:
        add("rune", start, end, 5, 0)
    for start in _spread(played.unread, length):
        add("unread", start, start, 2, 8)
    return [{"from_ns": a, "to_ns": b, "why": why} for a, b, why in sorted(windows)]


# --- files -------------------------------------------------------------------------------------------------------------

def _files_sum(root: Path, files: Iterable[Path]) -> str:
    """Path and content of each file; the line ends of an editor or of git change nothing."""
    total = hashlib.sha256()
    for name, path in sorted((path.relative_to(root).as_posix(), path) for path in files):
        total.update(name.encode())
        total.update(path.read_bytes().replace(b"\r\n", b"\n"))
    return total.hexdigest()


def reader_sum(root: Path) -> str:
    """Which readers and rules judged: a changed one voids the verdict."""
    files = [path for folder in ("src/screen", "assets/hud") for path in (root / folder).rglob("*")
             if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".md"]
    return _files_sum(root, [*files, root / "src/farm/safety.py", root / "src/farm/run_end.py"])


def _write(path: Path, data: object) -> None:
    part = path.with_name(f"{path.name}.part")
    part.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    os.replace(part, path)  # never half a file


def _thinned(entry: Entry) -> dict[str, Any] | None:
    """What `record keep` wrote about a recording it has thinned out."""
    folder = entry.folder / "pictures" if (entry.folder / "pictures").is_dir() else entry.folder
    try:
        thinned = json.loads((folder / "session.json").read_text(encoding="utf-8")).get("thinned")
        return None if thinned is None else {"sha256": str(thinned["sha256"]), "hours": float(thinned["hours"])}
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        raise _WrongUse(f"{folder / 'session.json'} cannot be read: {type(error).__name__}: {error}") from None


class _PlayedFile:
    """`played.json`: what each entry showed and what it was played with."""

    def __init__(self, path: Path, sum_: str) -> None:
        self._path = path
        self._with = {"sha256": sum_, "tool": _files_sum(Path(__file__).parent, [Path(__file__)])}
        try:
            self._all: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):  # none yet, or a damaged one: everything is played again
            self._all = {}

    def _made_with(self, entry: Entry) -> dict[str, Any]:
        """Everything that `play` depends on; the files, because a recording may still grow or be thinned out."""
        folder = entry.folder / "pictures" if (entry.folder / "pictures").is_dir() else entry.folder
        sizes = [path.stat().st_size for path in folder.iterdir() if path.suffix in (".hxp", ".jsonl", ".png", ".csv")]
        return {**self._with, "files": [len(sizes), sum(sizes)], "class_key": entry.class_key, "front": entry.front,
                "needs_mp": entry.needs_mp, "minimap_box": None if entry.minimap_box is None else list(entry.minimap_box)}

    @staticmethod
    def _key(entry: Entry) -> str:
        return f"{entry.folder} {entry.pictures or ''}".rstrip()

    def get(self, entry: Entry) -> Played | None:
        saved = self._all.get(self._key(entry))
        if saved is None or saved["with"] != self._made_with(entry):
            return None
        raw = dict(saved["played"])
        for name in ("tested", "passed_over", "misreads", "overlays", "runes"):
            raw[name] = [(start, end) for start, end in raw[name]]
        for name in ("rules", "looks", "starts"):
            raw[name] = [Found(**one) for one in raw[name]]
        return Played(**raw)

    def began_ns(self, entry: Entry) -> int | None:
        """The first picture an earlier call saw: a recording that is thinned out may have lost it, and the seconds of
        `true_events` count from there."""
        saved = self._all.get(self._key(entry))
        return None if saved is None else saved["played"]["first_ns"]

    def put(self, entry: Entry, played: Played) -> None:
        self._all[self._key(entry)] = {"with": self._made_with(entry), "played": asdict(played)}
        _write(self._path, self._all)


# --- the command -------------------------------------------------------------------------------------------------------

def _play_all(entries: Sequence[Entry], jobs: int) -> Iterator[tuple[Entry, Played]]:
    if jobs == 1 or len(entries) < 2:
        for entry in entries:
            yield entry, play(entry)
        return
    with ProcessPoolExecutor(jobs) as pool:
        futures = {pool.submit(play, entry): entry for entry in entries}
        for future in as_completed(futures):
            yield futures[future], future.result()


def _write_keep_files(folder: Path, judged: Sequence[tuple[Entry, Played, float]], sum_: str, state_dir: Path) -> None:
    """None for a recording that is thinned already, and none for a run whose end somebody still has to look at."""
    for entry, played, hours in judged:
        if entry.form != "recorder" or _thinned(entry) is not None:
            continue
        note = read_needs_look(state_dir)
        if note is not None and (note.run_folder == "" or entry.folder.is_relative_to(Path(note.run_folder).resolve())):
            print(f"no keep file for {entry.name}: the needs-a-look file "
                  + (f"names its run {note.run_folder}" if note.run_folder else "cannot be read"))
            continue
        _write(folder / f"keep-{entry.folder.name}.json",
               {"sha256": sum_, "hours": hours, "windows": keep_windows(entry, played)})


def run(args: argparse.Namespace, state_dir: Path) -> int:
    from src.farm.measure import covered_window  # here, because it imports this module

    entries = read_set(args.set)
    folder = args.set.resolve().parent
    sum_ = reader_sum(ROOT)
    file = _PlayedFile(folder / PLAYED, sum_)
    thinned = {entry.name: _thinned(entry) for entry in entries}
    began = {entry.name: file.began_ns(entry) for entry in entries}
    for entry in entries:
        if thinned[entry.name] is not None and entry.true_events and began[entry.name] is None:
            raise _WrongUse(f"{entry.name} is thinned out and {PLAYED} does not say when it began, so nobody knows where "
                            "its true_events lie")
    played = {entry.name: found for entry in entries if (found := file.get(entry)) is not None}
    for entry, new in _play_all([entry for entry in entries if entry.name not in played], args.jobs):
        if not new.pictures:
            raise _WrongUse(f"{entry.folder} holds no picture")
        known = began[entry.name]
        if known is not None and thinned[entry.name] is not None:  # else the folder may hold another recording now
            new.first_ns = min(known, new.first_ns)
        file.put(entry, new)
        played[entry.name] = new
        print(f"{entry.name}: {new.pictures} pictures played, {new.pictures / new.took_s:.1f} per second", flush=True)

    judged = [(entry, played[entry.name], _hours(entry, played[entry.name], thinned[entry.name], sum_)) for entry in entries]
    alarms, passed_over, misreads = [], 0, 0
    for entry, one, _ in judged:
        events = _events(entry, one)
        alarms += [{"recording": entry.name, "second": round((alarm.t_ns - one.first_ns) / _S, 2), "cause": alarm.cause,
                    "detail": alarm.detail} for alarm in alarms_of(one, events)]
        # Of two bad pictures in a row the end of a look can fall between them: then the second is no single one.
        faults = [*events, *((found.from_ns, found.to_ns) for found in (*one.rules, *one.looks))]
        passed_over += sum(not _meets(*span, faults) for span in one.passed_over)
        misreads += sum(not _meets(*span, events) for span in one.misreads)
    hours = sum(h for _, _, h in judged)
    moving = sum(h for entry, _, h in judged if entry.kind in ("play", "run") and entry.class_key == args.class_key)
    front = sum(h for entry, _, h in judged if entry.front is True)
    wrong = [text for text, is_wrong in (
        (f"{len(alarms)} false alarms", bool(alarms)),
        (f"{hours:.2f} of {args.hours:g} hours", hours < args.hours),
        (f"{moving:.2f} of {args.moving_hours:g} moving hours of {args.class_key}", moving < args.moving_hours)) if is_wrong]
    covered_passed, covered = False, []
    if wrong:  # it takes hours, and nothing passes any more
        wrong.append("the covered-window test was not run, because the rest has not passed")
    else:
        spans = [(entry, one.first_ns, span) for entry, one, _ in judged
                 if entry.front is True and entry.kind in ("play", "run") and entry.class_key == args.class_key
                 for whole in one.tested for span in _without(whole, _events(entry, one))]
        covered_passed, covered = covered_window.run_cases(spans, args.class_key, jobs=args.jobs)
        covered_window.print_table(covered)
        if not covered_passed:
            wrong.append("the covered-window test has not passed")
    _write(folder / RESULT, {
        "alarms": alarms, "covered_passed": covered_passed, "hours": hours,
        "covered": covered_window.as_json([row for row in covered if row.case.decides]),
        "see_through": covered_window.as_json([row for row in covered if not row.case.decides]),
        "moving_hours": moving, "front_hours": front, "passed_over": passed_over, "misreads": misreads, "sha256": sum_,
        "verdict": "not passed" if wrong else "passed"})
    _write_keep_files(folder, judged, sum_, state_dir)

    for entry, one, h in judged:
        if thinned[entry.name] is None and not entry.found_here:
            print(f"{entry.name}: {h * 3600:.0f} of its {(one.last_ns - one.first_ns) / _S:.0f} s were tested")
    for alarm in alarms:
        print(f"ALARM {alarm['recording']} at {alarm['second']:.1f} s: {alarm['cause']}: {alarm['detail']}")
    print(f"{hours:.2f} hours, {moving:.2f} of them moving, {front:.2f} with the game in front; {passed_over} single bad "
          f"pictures passed over; the title bar looked active {misreads} times while the game was not in front")
    print("PASSED" if not wrong else f"NOT PASSED: {'; '.join(wrong)}")
    return int(bool(wrong))


def _number(text: str) -> float:
    value = float(text)
    if not 0 <= value < math.inf:  # False for nan too
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of hours")
    return value


def _jobs(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("at least 1")
    return value


def main(argv: Sequence[str] | None = None, state_dir: Path = STATE_DIR) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.false_alarms", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--set", type=Path, required=True, help="the list of recordings")
    parser.add_argument("--class-key", required=True, help="the class whose moving hours count")
    parser.add_argument("--hours", type=_number, required=True, help="the hours without a false alarm that are needed")
    parser.add_argument("--moving-hours", type=_number, default=0.0, help="how many of them moving; default 0")
    parser.add_argument("--jobs", type=_jobs, default=1, help="recordings played at the same time")
    try:
        args = parser.parse_args(argv)
    except SystemExit as done:  # argparse's own exit: 2, or 0 after --help
        return done.code if isinstance(done.code, int) else 2
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # a console that cannot show a folder's name
    try:
        return run(args, state_dir)
    except _WrongUse as wrong:
        print(wrong, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
