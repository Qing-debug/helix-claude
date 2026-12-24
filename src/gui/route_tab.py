"""The run control of the main window (DES-B7 2.1; spec 5.2-5.5 and contract C5 of
docs/superpowers/plans/2026-10-31-route-tab.md): everything under the setup rows.

This module is `src.gui`'s one door to the run driver: it imports `src.route.session`, which reaches the input layer
(import-linter contract "gui reaches input only through the run driver"). The pure helpers below hold the words and the
rules it shows (the countdown line, the saved runs); none of them touches Tk. The sentences about the end of a run are
in `run_texts.py`, the rows with the character, the map and the limits in `setup_rows.py`.
`RouteTab` is the control row with Start and Stop, the readiness line, the run's worker thread, the 100 ms drain of its
event queue with the dead-worker watchdog, the close handler that waits for a live run's cleanup (RT-8a), the
hosted route view: the run's live view (RT-8b), kept in place and frozen at the end with a "Back to live minimap" button
(no replay opens, H68, H69, RT-8c), and the idle live minimap shown when no view is (`src/gui/live_minimap.py`, RT-8c,
H70). Every line a run in the app prints (the worker's traceback, the session's lines, the live view's and the idle
minimap's errors) goes to the message list (`MapleGUI.note`), not the terminal, through `_toConsole` (H71; RDO110-D3 A),
and so do the capture's minimap-search lines (H196). A refused Start, a warning and every end are in the list too
(DES-B7 2.2). The bottom area shows the saved runs or, after a press on History, the message list in their place.
Also here: the app-focus flag and its stop (RT-9), and the saved-run list (spec 5.11, RT-10): its rows (`savedRuns`,
`formatSize`), filled by `startPolling`, Refresh and the end of every run (H83), with each folder's size summed off the
Tk thread (`folderSize`, the `saved-run-sizes` thread) and drained like the run's events, and Open, which hosts the
selected run's replay in place of the idle minimap or a kept run view.
While a farm run's end waits for a person (`src/farm/needs_look.py`), `NeedsLookPanel` says so and no run starts
(DES-B7 2.5).
"""
import contextlib
import gc
import os
import queue
import threading
import time
import tkinter as tk
import traceback
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal, NamedTuple

from returns.pipeline import is_successful
from returns.result import Result

from src.farm.needs_look import STATE_DIR, NeedsLook, clear_after_person_looked, read_needs_look
from src.farm.session import FarmSettings, FarmStatus, make_farm_session
from src.farm.plan import farm_path_for
from src.gui.farm_panel import FarmNumbers, NeedsLookPanel, minutes_text, read_summary
from src.gui.live_minimap import LiveMinimap
from src.gui.messages import MessageList
from src.gui.minimap_lost import clear_lost, is_lost, read_minimap, show_lost
from src.gui.run_texts import (COUNT_PARTY_TEXT, DETAILS_STEP, FARM_CLICK_TEXT, LOOK_BEFORE_START_TEXT, LOOK_FIRST_TEXT,
                               SESSION_FILE, STOP_FILE, detailText, endedText, farmText, readRecord, savedEndText,
                               unexpectedEndText)
from src.gui.setup_rows import SetupRows, validate_settings
from src.route import runtime, session
from src.route.leg_log import LAPS_FILE, LEGS_FILE
from src.route.session import FrameHolder, RunEvent, RunSession, RunSettings
from src.route.step_log import STEPS_FILE
from src.route_view.follow import LiveController
from src.route_view.model import RunModel, load_folder
from src.route_view.window import RouteViewWindow
from src.vision.minimap_follow import FOUND_AGAIN_LINE, FOUND_LINE
from src.watch.watcher import Watcher

if TYPE_CHECKING:  # gui.py imports RouteTab, so a runtime import of MapleGUI here would be a cycle
    import numpy as np

    from src.gui.gui import MapleGUI

def statusText(text: str) -> str:
    """`text` as the status line shows it (DES-B7 2.2): a text of several lines, such as a map file's bad lines (H16),
    is its first line and where the rest is."""
    lines = text.rstrip("\n").split("\n")
    if len(lines) == 1:
        return lines[0]
    return f"{lines[0]} ({DETAILS_STEP[0].lower()}{DETAILS_STEP[1:]} to see all {len(lines)} lines)"


def countdownText(first: int, left: int, click: str = "Click the game now.") -> str:
    """The countdown status line when `left` steps remain of `first` (spec 5.2, choice 4): only the last five counts
    so far are shown, so a countdown of up to 60 still fits the line."""
    counts = [str(n) for n in range(first, left - 1, -1)][-5:]
    ending = ". F12 stops." if left == 1 else " ... F12 stops."
    return f"{click} Starting in " + " ... ".join(counts) + ending


# spec 5.11 and plan choice 13: the saved-run list
SIZE_PENDING_TEXT = "size ..."  # a row's size until the size thread has summed its folder
_UNREAD = "?"  # a field of a row that cannot be read
# H72's line ("Replay not opened: <the reason>") for an Open that would otherwise say nothing; the reason's
# words are RT-10's (RT-10-D1, provisional)
NO_ROW_SELECTED_TEXT = "Replay not opened: no saved run is selected"


class SavedRun(NamedTuple):
    """One run of the saved-run list: its folder and its row's label without the size (choice 13)."""
    folder: Path
    label: str


def savedRuns(run_root: Path) -> list[SavedRun]:
    """The run folders directly under `run_root` that hold `steps.jsonl` or `legs.jsonl` (spec 5.11), newest first
    (their names are UTC stamps), each labelled `<local start time>  <map file stem>  <N> laps` (plan choice 13): the
    start time from `session.json`'s `start_utc` in local time, the map from its `map`, N the lines of `laps.jsonl`,
    and `?` for what cannot be read. A missing or unreadable `run_root` gives an empty list. No sizes: the size
    thread sums those. Never raises."""
    try:
        children = list(run_root.iterdir())
    except OSError:
        return []
    runs = [child for child in children if (child / STEPS_FILE).is_file() or (child / LEGS_FILE).is_file()]
    return [SavedRun(folder, _runLabel(folder)) for folder in sorted(runs, key=lambda folder: folder.name, reverse=True)]


def _runLabel(folder: Path) -> str:
    map_stem = laps = _UNREAD
    info = readRecord(folder / SESSION_FILE)
    start = _localStart(info.get("start_utc"))
    map_path = info.get("map")
    if isinstance(map_path, str) and Path(map_path).stem:
        map_stem = Path(map_path).stem
    try:
        laps = str((folder / LAPS_FILE).read_bytes().count(b"\n"))  # whole lines: one per lap done
    except OSError:
        pass
    summary = read_summary(folder)  # of a farm run; what it does not have is left out
    farm = ["farm"] if summary else []
    if "minutes" in summary:
        farm.append(minutes_text(summary["minutes"]))
    if "exp_gained" in summary:
        farm.append(f"{summary['exp_gained']:+,.0f} EXP")
    return f"{start}  {map_stem}  {laps} {'lap' if laps == '1' else 'laps'}{' · ' if farm else ''}{', '.join(farm)}"


def _runTimes(folder: Path, written_at: str) -> str:
    """The needs-a-look panel's line with a run's local start and end; what cannot be read is left out. `written_at`:
    when the run wrote its note, for one that ended before it wrote its session file."""
    start = _localStart(readRecord(folder / SESSION_FILE).get("start_utc", written_at))
    known = [] if start == _UNREAD else [start]
    try:
        ended = datetime.fromtimestamp((folder / STOP_FILE).stat().st_mtime)
        known.append(f"ended {ended:%H:%M}" if known else f"ended {ended:%Y-%m-%d %H:%M}")
    except (OSError, OverflowError, ValueError):
        pass
    return f"Run: {', '.join(known)}" if known else ""


def _localStart(value: object) -> str:
    """`start_utc` (an ISO time; one with no zone is read as UTC) as local `%Y-%m-%d %H:%M`, else `?`."""
    if not isinstance(value, str):
        return _UNREAD
    try:
        when = datetime.fromisoformat(value)
        if when.tzinfo is None:
            when = when.replace(tzinfo=UTC)
        return when.astimezone().strftime("%Y-%m-%d %H:%M")
    except (ValueError, OverflowError, OSError):  # not a time, or out of the local clock's range
        return _UNREAD


def folderSize(folder: Path) -> int:
    """The bytes of every file under `folder`, summed with `os.scandir` (spec 5.11; no Tk: the size thread runs it).
    An entry or a folder that cannot be read (OSError) is skipped; links are not followed."""
    total = 0
    pending = [os.fspath(folder)]
    while pending:
        try:
            with os.scandir(pending.pop()) as entries:
                for entry in entries:
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            pending.append(entry.path)
                        else:
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def formatSize(n: int) -> str:
    """Plan choice 13: `<n> MB` (2^20 bytes, rounded) below 1000 MB, else `<x.y> GB` (2^30 bytes), as Explorer."""
    megabytes = round(n / 2**20)
    if megabytes < 1000:
        return f"{megabytes} MB"
    return f"{n / 2**30:.1f} GB"


# ---- the tab ------------------------------------------------------------------------------------------------------

# spec 5.2 (the Ready row) and 5.4 (the checks). The texts of checks 3 and 5 are the plan's (RT-7), check 4's is LOST181's;
# the rest are the spec's (those of checks 1 and 2 are in `setup_rows.py`). The Ready row is DES-B7 2.3's, for a walk.
READY_TEXT = ("Ready. Press Start, then click the game. Stay at the PC: a walk does not see windows over the game, and it "
              "does not stop when you use the mouse.")
NO_MINIMAP_TEXT = ("The minimap has not been found yet. Show the game with its minimap on the captured monitor "
                   "(the second monitor, not the main display).")
# LOST181 (Hong's lost172-1 = B): the capture has lost the minimap, so the frame the checks would read is the last one
# before it. Past tense, because a refusal stays on the status line after the minimap is back.
MINIMAP_LOST_TEXT = ("The minimap was lost when you pressed Start. Show the game with its minimap on the captured monitor "
                     "(the second monitor), wait until the app shows the minimap again, then press Start again.")
NO_CHARACTER_TEXT = ("The character was not found on the minimap. Check that the character is on the minimap, then "
                     "press Start again.")
RUN_FOLDER_EXISTS_TEXT = "A run folder for this second already exists. Press Start again."
# RT-FIX-1 (H82): a walk that sends keys is refused while Helix is not elevated, because F12 would not stop it
NOT_ELEVATED_START_TEXT = f"Not started: {runtime.NOT_ELEVATED_TEXT}"
# CAPRST241-D7: a Start after Helix's screen capture gave up is refused as the elevation one is (its CLI twin is `session.py`'s
# exit 3 with `runtime.CAPTURE_GAVE_UP_TEXT`)
CAPTURE_GAVE_UP_START_TEXT = f"Not started: {runtime.CAPTURE_GAVE_UP_TEXT}."
RECORDING_TEXT = f"Recording: on (about {session.RECORD_GB_PER_HOUR:.1f} GB per hour)"  # spec 5.2; information only
_GAME_PICTURES_GB_PER_HOUR = 4.6  # a farm run's pictures of the whole game, 5 a second (DES-B1a 2.8)
FARM_RECORDING_TEXT = f"Recording: on (about {session.RECORD_GB_PER_HOUR + _GAME_PICTURES_GB_PER_HOUR:.1f} GB per hour)"
NOTE_STAYS_TEXT = "The note about the last run could not be removed. Press the button again."
NOTE_CHANGED_TEXT = "The note about the last run has just changed. Read it again before you press the button."
FARM_BUILD_FAULT_TEXT = f"Could not start: Helix has a fault. {DETAILS_STEP} to see the details."
# spec 5.2's run states. Connecting's text is also the session's own `status` event (C1).
CONNECTING_TEXT = "Connecting to the board..."
RUNNING_TEXT = "Running. F12 or Stop ends the run. Clicking this app also stops it."
STOPPING_TEXT = "Stopping: releasing keys..."
STOPPING_CONNECT_TEXT = "Stopping: waiting for the board connection attempt to end (up to 30 s)..."
# spec 5.5 "Closing the app mid-run" (H79): the status line while the window waits for the run's cleanup. The first is
# Hong's mockup word for word (QB182); the second says what the wait is when the run is still connecting.
CLOSING_TEXT = "Closing - waiting for the run to finish cleaning up..."
CLOSING_CONNECT_TEXT = "Closing - waiting for the board connection attempt to end (up to 30 s)..."
BACK_TEXT = "Back to live minimap"  # spec 5.2, H69: shown with a kept run view
HISTORY_TEXT = "History"  # H155: shows the messages in place of the saved runs; the button is then the way back
SAVED_RUNS_TEXT = "Saved runs"

FOUND_SHOWN_S = 5  # [first value] how long the status line says that the minimap is found (H161)
POLL_MS = 100  # the drain's period, and the close handler's (spec 5.5, 5.7)
CLOSE_WAIT_S = 10  # a press on the close button this long after the first asks "Close anyway?" (5.5, H79)
# Python's cycle collector runs on whichever thread allocates past its threshold. On the worker it could free a Tk
# object (a Variable's or an image's `__del__` calls Tcl), which waits for the Tk thread with no timeout and can deadlock
# it on a lock both take (the event queue's). So while a worker lives automatic collection is off and every collection
# runs on the Tk thread: one just before the worker starts, then one every GC_EVERY_POLLS drains (RT-8a I1). The
# objects that exist at Start are frozen (`gc.freeze()`) until the worker is cleared, so the periodic collection walks
# only what the run made since, not the whole app (about 1.5 ms instead of about 23 ms; ruling orch 108).
GC_EVERY_POLLS = 10  # about once a second at POLL_MS
_REPO = Path(__file__).resolve().parents[2]  # the repo root the run model checks the map and the code against
RouteState = Literal["not_ready", "ready", "connecting", "countdown", "starting", "running", "stopping", "ended"]
_LIVE_STATES: tuple[RouteState, ...] = ("connecting", "countdown", "starting", "running", "stopping")  # Start pressed, cleanup not done
_IDLE_STATES: tuple[RouteState, ...] = ("not_ready", "ready", "ended")  # the readiness line is kept up to date here
_STOPPABLE_STATES: tuple[RouteState, ...] = ("connecting", "countdown", "starting", "running")

RunLog = Callable[[str, bool], None]  # one line a run prints and its error flag (H71; RDO110-D3 A)
SessionFactory = Callable[[RunSettings, FrameHolder, Callable[[RunEvent], None], Callable[[], bool], RunLog], RunSession]
FarmFactory = Callable[..., Result[RunSession, str]]  # `make_farm_session`


def defaultSession(settings: RunSettings, shared: FrameHolder, on_event: Callable[[RunEvent], None],
                   may_walk: Callable[[], bool], log: RunLog) -> RunSession:
    """The run's session as the app builds it (spec 5.6): its own defaults for everything else, no SIGINT handler, its
    lines to `log` (the tab's line queue, so they reach the message list; H71, RDO110-D3 A) and a `Watcher` that notices
    another player on the map (Feature D: its `players` events reach the status line, `_runningLine`)."""
    return RunSession(settings, shared, on_event=on_event, may_walk=may_walk, sigint=False, log=log,
                      make_watcher=Watcher)


def _free_space_text(run_root: Path) -> str:
    return (f"Less than {session.START_FREE_BYTES / 2**30:g} GB free on {session.drive_name(run_root)}. "
            "Delete old runs in data/route, then press Start.")


class RouteTab:
    """The run control: the control row, the status line, the picture, the saved runs or the messages, and one run at a
    time (spec 5.2 to 5.5).

    Everything here runs on the Tk thread. `parent` is the window's frame, which it fills under the rows; `gui` is the
    `MapleGUI`, whose `rows` hold the map, the class and the limits. The keywords are the seams C5 names: tests
    and the simulator tool pass fakes, and nothing here patches a module name. The constructor calls no `after`, no git
    and no disk probe; `MapleGUI.start` calls `startPolling()`, and Start does the rest."""

    state: RouteState
    status_var: tk.StringVar
    start_button: tk.Button
    stop_button: tk.Button
    open_button: tk.Button
    refresh_button: tk.Button
    rows: SetupRows
    count_party_check: tk.Checkbutton
    history_button: tk.Button
    message_list: MessageList
    runs_list: tk.Listbox
    view_frame: tk.Frame
    back_button: tk.Button
    live_minimap: LiveMinimap
    view: RouteViewWindow | None
    live: LiveController | None
    worker: threading.Thread | None
    app_has_keyboard: threading.Event
    size_thread: threading.Thread | None

    def __init__(self, parent: tk.Misc, gui: "MapleGUI", *, make_session: SessionFactory = defaultSession,
                 make_farm: FarmFactory = make_farm_session,
                 run_root: Path = session.RUN_ROOT, disk_free: Callable[[Path], int] = session.free_bytes,
                 new_out: Callable[[], Path] = session.new_out,
                 make_thread: Callable[..., threading.Thread] = threading.Thread,
                 clock: Callable[[], float] = time.monotonic,
                 make_view: Callable[..., RouteViewWindow] = RouteViewWindow,
                 make_live: Callable[..., LiveController] = LiveController,
                 load_run: Callable[..., Result[RunModel, str]] = load_folder,
                 git_head: Callable[[], str | None] = session._git_head,
                 make_minimap: Callable[..., LiveMinimap] = LiveMinimap,
                 frame_checks: bool = True, sends_keys: bool = True,
                 elevated: Callable[[], bool] = runtime.is_elevated, state_dir: Path | None = None) -> None:
        self._gui = gui
        self.rows = gui.rows
        self._make_session = make_session
        self._make_farm = make_farm
        self._run_root = run_root
        self._disk_free = disk_free
        self._new_out = new_out
        self._make_thread = make_thread  # RT-8a: builds the run's worker only
        self._clock = clock  # RT-8a: the close handler's 10 s wait
        self._make_view = make_view  # RT-8b, RT-10: the hosted view and the replays
        self._make_live = make_live
        self._load_run = load_run
        self._git_head = git_head
        self._make_minimap = make_minimap  # RT-8c: the idle live minimap (H70)
        self._frame_checks = frame_checks
        self._sends_keys = sends_keys  # False only for the sim tool, whose SimLink sends no key (RT-FIX-1)
        self._elevated = elevated  # RT-FIX-1: `runtime.is_elevated`; a fake in the tests
        self._state_dir = STATE_DIR if state_dir is None else state_dir  # where the needs-a-look note lies
        self._needs: NeedsLook | None = None  # the note as last read (`_readNote`); while there is one, no run starts
        self._needs_replaced = False  # the panel took another note in place of the one it showed; no click since
        self._head: str | None = None  # git's HEAD, read once by startPolling and handed to every live view and replay
        self._events: queue.Queue[RunEvent] = queue.Queue()  # the session's on_event (the worker's put), drained here
        # Lines for the message list from other threads (the worker's traceback, the session's `log`), drained here
        # before the events (spec 5.5 "Where the details go", H71)
        self._lines: queue.SimpleQueue[tuple[str, bool]] = queue.SimpleQueue()
        self._out: Path | None = None  # the run folder of the run in progress or last ended
        self._ended_seen = False  # this run's `ended` event has been drained (the watchdog's test)
        self._ran = False  # this run's `running` event has been drained: an end is no failed start (`endedText`)
        self._farm = False  # the run in progress or last ended is a farm run
        self._auto = False  # ... that brings the game to the front itself, so the board sends Alt+Tab before `running`
        self._farm_status: FarmStatus | None = None  # this run's newest numbers, None before the first and after the end
        self._first_error = ""  # this run's first "error: ..." line, "" for none (`endedText`)
        self._countdown_first: int | None = None  # this run's first countdown count (plan choice 4)
        self._players_text = ""  # this run's last `players` text; "" when nobody is there (Feature D Task 7)
        self._warnings: list[str] = []  # this run's `warning` texts in arrival order; `_runningLine` keeps them visible
        self._run_seq = 0  # the message log's `seq` at this run's Start: a warning it already logged is listed once
        self._written: tuple | None = None  # (inputs, text) of the readiness line's last write (plan choice 8)
        self._status = ""  # the status line without the minimap-search line (`_showStatus`)
        self._search = ""  # the capture's last minimap-search line while it is worth showing
        self._search_until: float | None = None  # when a "found" line goes; None: a searching line stays until found
        self._closing: tuple[Callable[[], None], float] | None = None  # (destroy, clock at the press) while it waits
        self._asking = False  # the "Close anyway?" box is open: the close poll must not destroy the window under it
        self._collector_off = False  # Start turned automatic garbage collection off and nothing has turned it back on
        self._polls_alive = 0  # drains that found this run's worker alive (the periodic collection's count)
        self._saved: list[SavedRun] = []  # the saved-run list's runs, one per row, in its order (RT-10)
        # (generation, folder, bytes) from the size thread, drained here; a fill bumps the generation (RT-10)
        self._size_results: queue.SimpleQueue[tuple[int, Path, int]] = queue.SimpleQueue()
        self._size_generation = 0
        self.state = "not_ready"
        self.view = None
        self.live = None
        self.session: RunSession | None = None  # annotated here: a class-level `session:` would hide the module
        self.worker = None
        self.size_thread = None
        self.app_has_keyboard = threading.Event()  # spec 9: set and cleared by rereadFocus on the Tk thread only
        self.status_var = tk.StringVar(master=parent)  # written by `_showStatus` alone
        self._build(parent)
        self._showMinimap()
        self._readNote()
        self._refreshReadiness()

    def _build(self, parent: tk.Misc) -> None:
        """The widgets of DES-B7 2.1 under the rows: the control row and the status line at the top, the saved runs or
        the messages at the bottom, and between them the container of the view, with the idle live minimap built (not
        packed) in it. The container is packed last, so on a low window it is what gets smaller. The "Back to live
        minimap" button has a frame of its own, packed above the container only while a kept run view is shown
        (`_showBack`). No dialog, no Toplevel, no Combobox (spec 5.12)."""
        top = tk.Frame(parent)
        top.pack(side=tk.TOP, fill=tk.X, padx=8, pady=(0, 6))
        control = tk.Frame(top)
        control.pack(side=tk.TOP, fill=tk.X, pady=2)
        self.start_button = tk.Button(control, text="Start", command=self.startRun)
        self.start_button.pack(side=tk.LEFT)
        self.stop_button = tk.Button(control, text="Stop", state="disabled", command=self.stopRun)
        self.stop_button.pack(side=tk.LEFT, padx=8)
        self.count_party_check = tk.Checkbutton(control, text=COUNT_PARTY_TEXT, variable=self.rows.count_party_var)
        self.count_party_check.pack(side=tk.LEFT)
        self.recording_label = tk.Label(control, text=FARM_RECORDING_TEXT)
        self.recording_label.pack(side=tk.RIGHT)

        status = tk.Frame(top)
        status.pack(side=tk.TOP, fill=tk.X)
        self.history_button = tk.Button(status, text=HISTORY_TEXT, command=self.toggleHistory)
        self.history_button.pack(side=tk.RIGHT, anchor="n")  # before the text, which would else push it out
        tk.Label(status, text="Status:").pack(side=tk.LEFT, anchor="n")
        line = tk.Label(status, textvariable=self.status_var, anchor="w", justify=tk.LEFT)
        line.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=4)
        # wraps at the width that the History button leaves, whatever the button's word, the zoom and the window's width
        line.bind("<Configure>", lambda event: line.configure(wraplength=max(event.width - 8, 1)))
        self.numbers = FarmNumbers(top)  # packed under the status line with a farm run's first numbers

        bottom = tk.Frame(parent)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, padx=8, pady=6)
        self.message_list = MessageList(bottom, self._gui.message_log)
        saved = self._saved_frame = tk.Frame(bottom)
        saved.pack(side=tk.TOP, fill=tk.X)
        header = tk.Frame(saved)
        header.pack(side=tk.TOP, fill=tk.X)
        tk.Label(header, text=SAVED_RUNS_TEXT).pack(side=tk.LEFT)
        self.refresh_button = tk.Button(header, text="Refresh", command=self.refreshSavedRuns)
        self.refresh_button.pack(side=tk.RIGHT)
        self.open_button = tk.Button(header, text="Open", command=self.openSavedRun)
        self.open_button.pack(side=tk.RIGHT, padx=8)
        listing = tk.Frame(saved)
        listing.pack(side=tk.TOP, fill=tk.X)
        self.runs_list = tk.Listbox(listing, height=4, exportselection=False)
        scrollbar = tk.Scrollbar(listing, orient=tk.VERTICAL, command=self.runs_list.yview)
        self.runs_list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side=tk.RIGHT, fill=tk.Y)
        self.runs_list.pack(side=tk.LEFT, fill=tk.X, expand=True)

        self.look_panel = NeedsLookPanel(parent, after=bottom, on_looked=self._looked)
        self.view_frame = tk.Frame(parent)
        self.view_frame.pack(side=tk.TOP, fill=tk.BOTH, expand=True)
        self.live_minimap = self._make_minimap(self.view_frame, self._gui, report=self._errorToConsole)
        self._back_frame = tk.Frame(parent)  # packed only while shown, so the view area loses no height otherwise
        self.back_button = tk.Button(self._back_frame, text=BACK_TEXT, command=self.backToLive)
        self.back_button.pack(side=tk.LEFT)

    # -- the messages (H155) ------------------------------------------------------------------------------------------

    def toggleHistory(self) -> None:
        """The History button: the messages in place of the saved runs, or the saved runs again. No window opens (spec
        5.12). Grey during a run like every button but Stop (H64); messages open at Start stay open and go on."""
        if self._historyShown():
            self.message_list.pack_forget()
            self._saved_frame.pack(side=tk.TOP, fill=tk.X)
        else:
            self._saved_frame.pack_forget()
            self.message_list.pack(side=tk.TOP, fill=tk.X)
            self.message_list.refresh()
        self.history_button.configure(text=SAVED_RUNS_TEXT if self._historyShown() else HISTORY_TEXT)

    def _historyShown(self) -> bool:
        return self.message_list.winfo_manager() == "pack"

    def refreshMessages(self) -> None:
        """`MapleGUI.note` wrote a message: the list takes it now if it shows, else when History opens it."""
        if self._historyShown():
            self.message_list.refresh()

    # -- what has to be there before Start ----------------------------------------------------------------------------

    def _captureGaveUp(self) -> bool:
        """The capture's tries ran out (`capture_gave_up`, read under the frame lock with a `getattr` default False: a
        holder without the field, such as the simulator tool's, has a working capture)."""
        shared = self._gui.sharedInfo
        if shared is None:
            return False
        with shared.minimap_frame_lock:
            return bool(getattr(shared, "capture_gave_up", False))

    def _firstMissing(self) -> str | None:
        """The first thing that is missing before Start (DES-B7 2.3), or None: a look at how the last farm run ended, for
        both kinds of run (H186), what the rows ask for, then the minimap."""
        if self._needs is not None:
            return LOOK_FIRST_TEXT
        problem = self.rows.problem()
        if problem is None and self._frame_checks and not self._gui.minimap_seen:
            return NO_MINIMAP_TEXT
        return problem

    # -- the end of a farm run that nobody has looked at (DES-B7 2.5) --------------------------------------------------

    def _readNote(self) -> None:
        """Read the needs-a-look note and show or hide its panel: when the tab is built, after every end, when the window
        gets the keyboard back while no run is live, at Start and around the button's click. Never in every drain: on
        Windows an open file makes the farm run's own write of it fail. Never raises."""
        needs = read_needs_look(self._state_dir)
        if needs == self._needs:
            return
        # He may be about to press the button for the old one: the click that brings the window back reads the note
        # (`rereadFocus`, an idle call) before the button is let go
        self._needs_replaced = self._needs is not None and needs is not None
        self._needs = needs
        if needs is None:
            self.look_panel.hide()
            return
        if needs.detail and (not needs.run_folder or detailText(needs.detail) != needs.detail):
            self._toConsole(needs.detail, True)  # the panel leaves out what this has more
        self.look_panel.show(needs, _runTimes(Path(needs.run_folder), needs.written_at) if needs.run_folder else "")

    def _looked(self) -> None:
        """The button "I have looked at the game": the only thing in the app that takes the note away. He has looked at
        what the panel shows; a note that is another one by now, or that took another's place on the panel since his
        last click, is shown and stays: the next click clears it."""
        self._readNote()
        if self._needs is None:
            return
        if self._needs_replaced:
            self._needs_replaced = False
            self._gui.tell(NOTE_CHANGED_TEXT, error=True)
            return
        answer = clear_after_person_looked(self._state_dir)
        self._readNote()
        if self._needs is not None and not is_successful(answer):
            self._toConsole(answer.failure(), True)
            self._gui.tell(NOTE_STAYS_TEXT, error=True)

    # -- readiness (spec 5.2 Not ready / Ready, plan choice 8) ---------------------------------------------------------

    def _refreshReadiness(self) -> None:
        """Set Start from the field checks and checks 1-3; write the status line only when what it is computed from
        or its text changed since the last write, so a Start refusal (checks 4-7) or an Ended text stays until a
        field, the map, the class or the minimap state changes."""
        self.rows.refresh()
        recording = FARM_RECORDING_TEXT if self.rows.choice().kind == "farm" else RECORDING_TEXT
        if recording != self.recording_label.cget("text"):
            self.recording_label.configure(text=recording)
        problem = self._firstMissing()
        text = problem or self._readyText()
        self.start_button.configure(state="disabled" if problem else "normal")
        written = (self._readinessInputs(), text)
        if written != self._written:
            self._written = written
            self._setStatus(text)
            self.state = "not_ready" if problem else "ready"

    def _readyText(self) -> str:
        choice = self.rows.choice()
        return farmText("ready", choice.auto_focus) if choice.kind == "farm" else READY_TEXT

    def _readinessInputs(self) -> tuple:
        """What the readiness line is computed from: `_refreshReadiness` and `startRun` both record it in `_written`, so
        the two cannot drift. Not the party box: Start does not depend on it, so ticking it must not wipe an end."""
        c = self.rows.choice()
        return (c.kind, c.laps, c.minutes, c.countdown, c.map_csv, c.class_key, c.profile,
                self.rows.farm_points_var.get(), self._gui.minimap_seen, self._needs is not None)

    def _setStatus(self, text: str) -> None:
        """The one way to the status line: its own text, which `_showStatus` shows."""
        self._status = text
        self._showStatus()

    def _showStatus(self) -> None:
        """The status line's text, and while no run is live and no close waits the capture's search line (H161, H196):
        in place of the ready text, also where that stands behind a message (`showMessage`), and behind any other text, so an
        end, a refusal or what is missing stays."""
        text = self._status
        if self._search and not self.isRunLive() and self._closing is None:
            text = f"{text.removesuffix(self._readyText()).rstrip()} {self._search}".lstrip()
        if text != self.status_var.get():
            self.status_var.set(text)

    def showMessage(self, text: str, error: bool = False) -> None:
        """The status line of `MapleGUI.tell` (DES-B7 2.2). While a run is live, and while the window waits to close,
        only the run writes that line, so nothing changes. With no worker the readiness line is brought up to date
        first, so the next drain keeps `text` until a readiness input changes (a map load changes them just before it
        tells). Behind a text that is no error stands the readiness text: "Loaded map" must not hide why Start is grey,
        nor that all is ready."""
        if self.isRunLive() or self._closing is not None:
            return
        text = statusText(text)
        if self.worker is None:
            self._refreshReadiness()
            if not error and self._written is not None:
                text = f"{text} {self._written[1]}"
        self._setStatus(text)

    def startPolling(self) -> None:
        """Read git's HEAD once, fill the saved-run list (RT-10) and start the 100 ms drain. Only `MapleGUI.start`
        calls it, so a test that builds the window never runs git, lists `data/route` or schedules a drain."""
        self._head = self._git_head()
        self.refreshSavedRuns()
        self._gui.gui.after(POLL_MS, self.drainEvents)

    def drainEvents(self) -> None:
        """One 100 ms step on the Tk thread (spec 5.5, 5.7): the run's queued lines (`_drainLines`), the capture's
        minimap-search lines (`_drainMinimapLines`), the run's queued
        events, the saved-run sizes queued so far (`_drainSizes`, RT-10), then the watchdog, then the
        readiness refresh (only with no worker, no close waiting and an idle state), then one redraw of the idle live
        minimap while it is shown (spec 5.2, 5.7). It reschedules itself in a `finally`, so a
        step that raises does not end the loop.

        The watchdog (spec 5.5): a worker found dead is read as ended only after one more drain of the queue finds no
        `ended`, so an `ended` put between the first drain and `is_alive()` is still read as itself. A dead worker is
        cleared (automatic garbage collection comes back on) and gives the controls back, whether its run ended with
        an `ended` event or not, except while the window waits to close: then nothing comes back (RT-8a m1). The same
        step re-reads the saved-run list (`refreshSavedRuns`): the run just ended shows with no press (H83). While the
        worker lives, every `GC_EVERY_POLLS`-th step collects garbage here, on the Tk thread (RT-8a I1)."""
        try:
            self._gui.watchMinimap()
            self._drainLines()
            self._drainMinimapLines()
            self._dropSearchLine()
            self._drainQueue()
            if self._farm_status is not None:  # the newest of this step, or an older one that may turn grey
                self.numbers.show(self._farm_status, running=self.state in ("running", "stopping"))
            self._drainSizes()
            worker = self.worker
            if worker is not None and not worker.is_alive():
                try:
                    self._drainLines()
                    self._drainQueue()
                    if not self._ended_seen:
                        self._endWithoutEnded()
                finally:  # an `_onEnded` that raises must not leave the worker set and the collector off for good
                    self._clearWorker()
                    if self._closing is None:
                        self._lockControls(False)
                        self.refreshSavedRuns()  # the run's folder is complete and no thread writes it now (H83)
            elif worker is not None:
                self._polls_alive += 1
                if self._polls_alive % GC_EVERY_POLLS == 0:
                    gc.collect()
            if self.worker is None and self._closing is None and self.state in _IDLE_STATES:
                self._refreshReadiness()
            if self._minimapShown():
                self.live_minimap.draw()
            self._markRunViewLost()
        finally:
            self._gui.gui.after(POLL_MS, self.drainEvents)

    def _markRunViewLost(self) -> None:
        """While a run's live view is followed and the capture has lost the minimap, or broke (H156), say so over the
        view's canvas, in the words of the other windows (`read_minimap`'s message, where the capture's text wins over
        the lost one; `minimap_lost.py`; LOST171, Hong's sweep165-1 = B): drawn once and raised over
        what the view draws, so it is no new window and takes no focus (spec 5.12). The view's own redraw deletes every
        item of its canvas, so the message goes off with it and the next drain puts it back; the first frame after the
        flag drops takes it off. Only the live view carries it: the kept view of a run that ended and a replay are
        records, and `_onEnded` takes the message off. On the Tk thread, from the drain; the flag and the frame are read
        under the lock, the Tk calls come after."""
        shared = self._gui.sharedInfo
        if self.live is None or self.view is None or shared is None:
            return
        frame, message = read_minimap(shared)
        canvas = self.view.canvas
        if frame is not None and message is not None:
            show_lost(canvas, int(canvas.cget("width")), int(canvas.cget("height")), message)
        else:
            clear_lost(canvas)

    def _endWithoutEnded(self) -> None:
        """The run's end on the tab when no `ended` came (the watchdog, or a worker that could not start): Ended,
        `_onEnded(None, "")`, then spec 5.5's "stopped unexpectedly" text, in the message list too."""
        self.state = "ended"
        self._onEnded(None, "")
        said = unexpectedEndText(self._needs is not None)
        self._say(said)
        self._toConsole(said, True)

    def _clearWorker(self) -> None:
        """The worker has ended or never started: forget it and, if Start turned automatic garbage collection off,
        unfreeze what Start froze, collect it here on the Tk thread (a view kept from Start and destroyed during the
        run is garbage the drain's collections skipped; since H70 Start drops that view before its own collection, so
        what is left is anything frozen at Start that becomes cyclic garbage during the run) and turn automatic
        collection back on, once per run (RT-8a I1, ruling orch 108)."""
        self.worker = None
        if self._collector_off:
            self._collector_off = False
            gc.unfreeze()
            gc.collect()
            gc.enable()

    def _say(self, text: str) -> None:
        """Write the status line for a drained event or the watchdog, except while the window waits to close: the
        close's Stopping text stays until the window goes (RT-8a m1)."""
        if self._closing is None:
            self._setStatus(text)

    def _toConsole(self, text: str, error: bool) -> None:
        """The tab's one writer of the app's message list (spec 5.5 "Where the details go", H71; DES-B7 2.2), on the Tk
        thread. `error` marks an error line, where a colour goes later (Hong's note to H71)."""
        self._gui.note(text, error)

    def _errorToConsole(self, text: str) -> None:
        """An error line from the Tk thread (the live view's `report`, the idle minimap's) into the message list."""
        self._toConsole(text, True)

    def _postLine(self, text: str, error: bool) -> None:
        """The session's `log`, from any thread: the line waits on the tab's queue for the drain (the worker never
        touches Tk)."""
        self._lines.put((text, error))

    def _drainMinimapLines(self) -> None:
        """The capture thread's minimap-search lines (`SharedInfo.minimap_lines`) into the message list, and the last one
        onto the status line while no run is live (`_showStatus`; H161, H196). A holder without the queue has none."""
        lines: queue.SimpleQueue[str] | None = getattr(self._gui.sharedInfo, "minimap_lines", None)
        if lines is None:
            return
        while True:
            try:
                line = lines.get_nowait()
            except queue.Empty:
                return
            self._toConsole(line, False)
            self._search = line
            self._search_until = self._clock() + FOUND_SHOWN_S if line in (FOUND_LINE, FOUND_AGAIN_LINE) else None
            self._showStatus()

    def _dropSearchLine(self) -> None:
        """Take the search line off the status line when a "found" was shown long enough, or when the capture gave up:
        nothing searches any more."""
        if self._search and ((self._search_until is not None and self._clock() >= self._search_until)
                             or self._captureGaveUp()):
            self._search = ""
            self._showStatus()

    def _drainLines(self) -> None:
        """Write every queued line into the message list, in order."""
        while True:
            try:
                text, error = self._lines.get_nowait()
            except queue.Empty:
                return
            # not the link's own "Bluetooth: ..." line, which comes before it (a board with other firmware)
            if error and not self._first_error and text.startswith("error: "):
                self._first_error = text
            self._toConsole(text, error)

    def _drainQueue(self) -> None:
        """Show every event queued so far, in order. Before an `ended` or a `warning` is shown the queued lines are
        written again: the run puts its last lines before `ended`, and a watcher's failure as a line before its
        `warning`, and one may have arrived after this step's line drain (RDO110-R m2)."""
        while True:
            try:
                event = self._events.get_nowait()
            except queue.Empty:
                return
            if event.kind in ("ended", "warning"):
                self._drainLines()
            self._showEvent(event)

    def _runningLine(self) -> str:
        """The status line while Running, built in one place so that no event wipes another's text: the kind's own, then
        the players text when someone is there, then each of the run's warnings, joined by single spaces."""
        parts = [farmText("running", self._auto) if self._farm else RUNNING_TEXT, *([self._players_text] if self._players_text else []), *self._warnings]
        return " ".join(parts)

    def _showEvent(self, event: RunEvent) -> None:
        """One event to spec 5.2's state and status line. A `warning` is kept for the run and, in any state, appended
        after one space (choice 5); while Running the status line is rebuilt by `_runningLine` instead, so a warning
        stays beside the players text; it goes to the message list too, unless the run already logged the same words.
        A `players` text is kept for the run and shown only while Running: after Stop or
        the end a late one changes nothing. `ended` sets the state, calls `_onEnded` (the run's view is kept, frozen), then writes `endedText`,
        to the message list too (DES-B7 2.2).
        While Stopping its text stays until the end: an earlier `status` or `countdown` read late changes nothing,
        and a `running` still reaches `_onRunning` (the walk did start). While the window waits to close no event
        writes the status line (`_say`).

        A farm run (DES-B7 2.4, 2.6): its `status` and `countdown` tell only the state, the words are the app's own
        ("hands off", `farmText`); its numbers (`farm`) are kept, the drain shows the newest; a `rune` text goes to the
        messages. A `running` that finds the keyboard in the app ends an auto-focus run at once: the rise came before it
        and did not count (`rereadFocus`), and no second one comes."""
        if event.kind == "farm":
            if isinstance(event.data, FarmStatus):
                self._farm_status = event.data
            return
        if event.kind == "rune":
            self._toConsole(event.text, False)
            return
        if event.kind == "running":
            self._ran = True
            if self._auto and self.app_has_keyboard.is_set() and self.session is not None:
                self.session.stop("app_focus")
        if event.kind == "warning":
            self._warnings.append(event.text)
            self._say(self._runningLine() if self.state == "running" else f"{self._status} {event.text}")
            if all(message.text != event.text for message in self._gui.message_log.since(self._run_seq)):
                self._toConsole(event.text, True)
        elif event.kind == "players":
            self._players_text = event.text
            if self.state == "running":
                self._say(self._runningLine())
        elif event.kind == "ended":
            self._ended_seen = True
            self.state = "ended"
            self._onEnded(event.code, event.text)
            said = endedText(event.code, event.text, self._out, self._first_error, looks=self._needs is not None,
                             ran=self._ran, farm=self._farm, auto=self._auto)
            self._say(said)
            if said:  # "" while the window closes
                self._toConsole(said, event.code != 0)
        elif self.state == "stopping":
            if event.kind == "running":
                self._onRunning()
        elif event.kind == "status":
            starting = self._farm and event.text.startswith("Starting")
            self.state = "starting" if starting else "connecting"
            self._say(farmText(self.state, self._auto) if self._farm else event.text)
        elif event.kind == "countdown":
            left = event.seconds_left if event.seconds_left is not None else 0
            first = self._countdown_first if self._countdown_first is not None else left
            self._countdown_first = first
            self.state = "countdown"
            self._say(countdownText(first, left, FARM_CLICK_TEXT) if self._farm else countdownText(first, left))
        elif event.kind == "running":
            self.state = "running"
            self._say(self._runningLine())
            self._onRunning()

    def _onRunning(self) -> None:
        """Called once per drained `running`, after the state and the status line are set: the run's live view (spec
        5.2 Hosting, 5.8). Any view shown so far goes first, its controller stopped, and the idle live minimap Start
        showed is hidden (H78: Hong's answer A to RDO110-D1); then a new view is built in `view_frame` on
        the run folder, with a `LiveController` whose first poll runs now and which then polls every 100 ms (its error
        lines go to the message list). Built
        here and not at the countdown: the steps start now, and a view built earlier would say it has had no step for
        10 s during a countdown of up to 60 s."""
        out = self._out
        if out is None or self._closing is not None:
            return
        self._dropView()
        self._hideMinimap()
        view = self._make_view(self.view_frame, out, None, live=True)
        self.view = view
        live = self._make_live(self._gui.gui, view, out, repo_root=_REPO, current_git_head=self._head,
                               live_frame=self._liveFrame, report=self._errorToConsole)
        self.live = live
        live.tick()

    def _liveFrame(self) -> "np.ndarray | None":
        """The live view's picture (spec 5.8, plan choice 12): the shared minimap frame, read under its lock and
        returned as the reference; the view scales it after the lock is released."""
        shared = self._gui.sharedInfo
        if shared is None:
            return None
        with shared.minimap_frame_lock:
            return shared.minimap_frame

    def _onEnded(self, code: int | None, text: str) -> None:
        """Called once per end (an `ended` event's code and text, or `(None, "")` from the watchdog), after the state
        is set and before the status line. No replay opens (H68): the run's live view stays in place, frozen (H69).
        `ended` comes after the walk's cleanup, so the run's files are complete: the live view reads the lines no tick
        has read yet (`update()`), then its controller stops. The view stays live, so it shows no replay bar and keeps
        its last live picture, panel and why lines; its title's mode reads `ended`, set by `follow.py` once
        its `end` line was read, else here. Its zoom buttons show now, at the right end of its title line: hidden while
        the bot walked, shown after the run (Hong's zoom205-1 = B and zoom205-2 = A, 2026-11-18). Then "Back to live
        minimap" shows. A run that ended before `running` has no run view, so the idle minimap Start showed stays, with
        no button (H78: Hong's answer A to RDO110-D1). While the window waits to close nothing changes: the close takes
        the view down (RT-8a fix round)."""
        if self._closing is None:
            self._readNote()  # the run has written it, or taken it away, before its `ended`
            if self._needs is not None:  # the readiness line must not take the place of the end's sentence
                self._written = (self._readinessInputs(), self._firstMissing() or self._readyText())
        if self._farm_status is not None:
            self.numbers.ended(self._farm_status, self._out)
            self._farm_status = None  # the row stays as it is now until the next Start
        live, view = self.live, self.view
        if self._closing is not None or live is None or view is None:
            return
        live.update()
        live.stop()
        self.live = None
        clear_lost(view.canvas)  # a record of the run, not the live minimap: a lost message would not come off by itself
        if not live.ended:
            view.set_mode("ended")
        view.set_zoom_shown(True)
        self._showBack()

    def backToLive(self) -> None:
        """The "Back to live minimap" button (spec 5.2, H69, RDO110-D2 answer A): the kept run view or the saved run's
        replay goes and the idle live minimap shows; the button hides with the view (`_dropView`). The status line keeps
        the run's Ended text."""
        self._showMinimap()

    def _showBack(self) -> None:
        """Show "Back to live minimap" above the view area, while a kept run view is shown (H69) or a saved run's replay
        (RDO110-D2, answer A; RT-10's Open hosts its replay the same way and calls this)."""
        if not self._backShown():
            self._back_frame.pack(side=tk.TOP, fill=tk.X, padx=8, before=self.view_frame)

    def _backShown(self) -> bool:
        return self._back_frame.winfo_manager() == "pack"

    def _showMinimap(self) -> None:
        """Show the idle live minimap (spec 5.2, H70): any hosted view goes (and with it the Back button), then the
        minimap with its row of buttons is packed."""
        self._dropView()
        if not self._minimapShown():
            self.live_minimap.frame.pack(side=tk.TOP, anchor=tk.NW)

    def _hideMinimap(self) -> None:
        """Hide the idle live minimap before a view takes the view area; it is not drawn while hidden."""
        self.live_minimap.frame.pack_forget()

    def _minimapShown(self) -> bool:
        return self.live_minimap.frame.winfo_manager() == "pack"

    def _dropView(self) -> None:
        """Stop the live view's polling and destroy the hosted view, if there is one; no view is left in `view_frame`,
        and the Back button, which shows only with a kept view or a replay, hides."""
        live, view = self.live, self.view
        self.live = None
        self.view = None
        self._back_frame.pack_forget()
        if live is not None:
            live.stop()
        if view is not None:
            view.destroy()

    def isRunLive(self) -> bool:
        """Start pressed and the cleanup not finished: only the run writes the status line."""
        return self.state in _LIVE_STATES

    def onAppClose(self, destroy: Callable[[], None]) -> None:
        """The window's close button (spec 5.5 "Closing the app mid-run", H79). With no worker the window goes at once.
        With one: `session.stop("window_close")`, a status line that says what the window waits for (`CLOSING_TEXT`)
        with nothing enabled, then a close poll every 100 ms (`_pollClose`) that destroys the window the moment the
        worker has ended, however long that takes. A press while it waits is `_closePressedAgain`."""
        if self._closing is not None:
            self._closePressedAgain()
            return
        if self.worker is None:
            self._closeWindow(destroy)
            return
        self._closing = (destroy, self._clock())
        if self.session is not None:
            self.session.stop("window_close")  # first call wins: after Stop or an end it changes nothing
        text = CLOSING_CONNECT_TEXT if self.state == "connecting" else CLOSING_TEXT
        self.state = "stopping"
        self._setStatus(text)
        self.stop_button.configure(state="disabled")
        self._gui.gui.after(POLL_MS, self._pollClose)

    def _closePressedAgain(self) -> None:
        """A press on the close button while the window already waits (H79): within `CLOSE_WAIT_S` of the first press, or
        once the worker has ended (the poll closes the window within 100 ms), it does nothing, so there is one poll
        loop and one stop. Later it asks "Close anyway?" through `MapleGUI.askCloseAnyway`: Yes destroys the window
        now (the worker is a daemon and dies with the process, so automatic garbage collection stays off and frozen);
        No changes nothing, and the next press asks again. While the box is open a press does nothing, so there is
        never a nested box: a program that posts `WM_CLOSE` to the main window reaches here inside the box's own loop
        (RDO110-5-R m1)."""
        assert self._closing is not None
        if self._asking:
            return
        destroy, pressed = self._closing
        if self._clock() - pressed < CLOSE_WAIT_S or not self._workerAlive():
            return
        self._asking = True
        try:
            close_anyway = self._gui.askCloseAnyway()
        finally:
            self._asking = False
        if close_anyway:
            self._closeWindow(destroy)

    def _workerAlive(self) -> bool:
        worker = self.worker
        return worker is not None and worker.is_alive()

    def _pollClose(self) -> None:
        """One close poll: the worker gone (dead, or already cleared by a drain) → the window goes; else the next poll in
        100 ms, with no time limit (H79). While the "Close anyway?" box is open the window is not destroyed under it:
        the poll waits for the answer first (the box's loop runs it: Tk timers run inside `askyesno`, RDO110-5-R)."""
        assert self._closing is not None  # only onAppClose schedules it
        destroy, _ = self._closing
        if self._asking or self._workerAlive():
            self._gui.gui.after(POLL_MS, self._pollClose)
            return
        self._clearWorker()
        self._closeWindow(destroy)

    def _closeWindow(self, destroy: Callable[[], None]) -> None:
        """The view first, then its host (RT-4 m3: `RouteViewWindow.destroy()` after its host is gone raises
        TclError): the live view's polling stops, the view goes, then `destroy()`, which runs even if the view
        raised."""
        try:
            self._dropView()
        finally:
            destroy()

    # -- Start (spec 5.4) ---------------------------------------------------------------------------------------------

    def startRun(self) -> None:
        """The Start button: the field checks, then the seven checks of spec 5.4 in order, stopping at the first that
        fails and telling its text: the status line and the message list (never a dialog). Check 4 is the minimap-lost refusal
        (`MINIMAP_LOST_TEXT`, LOST181): while the capture has lost the minimap the shared frame is the last one before
        it, so check 5 would find the character on a picture that no longer comes. With all of them passed it builds the run's
        session from the settings, reads the app-focus flag once (spec 9), locks the controls, shows Connecting and
        starts the worker. A press while a worker exists (Start greyed out but pressed anyway, or pressed again while
        Stopping) does nothing: one worker at most. Nor does one while the window waits to close (a drain may give
        Start back before the close poll runs).

        Just before the worker starts, garbage is collected here and automatic collection is turned off until the
        worker is cleared (RT-8a I1). A worker that cannot be built or started ends the run on the tab at once, with
        the watchdog's text and the controls back, and the error goes on to Tk's callback handler (RT-8a m2). Once
        every check has passed, the view shown before Start (the last run's kept view) goes with its Back button and
        the idle live minimap shows until `running` (spec 5.2, H69, H70).

        A walk that sends keys is refused first of all while Helix is not running as administrator (RT-FIX-1, H82): its
        F12 stop would not hear F12 with MapleStory in front. The refusal is told like every other and changes nothing
        else (`sends_keys=False`, the sim tool, skips it).

        A farm run (DES-B7 2.4) takes the same road; only its session is built by `make_farm_session`, always as a run
        that a person watches (`unattended=False`: a click is a person). A refusal of it is told, and no worker starts."""
        if self.worker is not None or self._closing is not None:
            return
        if self._sends_keys and not self._elevated():
            self._gui.tell(NOT_ELEVATED_START_TEXT, error=True)
            return
        if self._captureGaveUp():  # CAPRST241-D7: nothing in this window can start the capture again
            self._gui.tell(CAPTURE_GAVE_UP_START_TEXT, error=True)
            return
        self.rows.recheck_files()
        self._readNote()
        refusal = LOOK_BEFORE_START_TEXT if self._needs is not None else self._firstMissing()
        if refusal is None and self._frame_checks and is_lost(self._gui.sharedInfo):  # check 4, before the frozen frame is read
            refusal = MINIMAP_LOST_TEXT
        if refusal is None and self._frame_checks and self._gui._findCharacter() is None:
            refusal = NO_CHARACTER_TEXT
        if refusal is None and self._disk_free(self._run_root) < session.START_FREE_BYTES:
            refusal = _free_space_text(self._run_root)
        if refusal is not None:
            self._gui.tell(refusal, error=True)
            return
        out = self._new_out()
        if not is_successful(session.check_out(out)):
            self._gui.tell(RUN_FOLDER_EXISTS_TEXT, error=True)
            return
        choice = self.rows.choice()
        settings, _ = validate_settings(choice.laps, choice.minutes, choice.countdown)
        shared = self._gui.sharedInfo
        assert settings is not None and choice.map_csv is not None and choice.class_key is not None  # `_firstMissing`
        assert shared is not None  # the app has a holder
        laps, minutes, countdown = settings
        if choice.kind == "farm":
            assert choice.profile is not None  # `_firstMissing`
            run = self._farmSession(FarmSettings(
                profile=choice.profile, map_csv=choice.map_csv, farm_file=farm_path_for(choice.map_csv, choice.class_key),
                out=out, laps=laps, minutes=minutes, countdown_s=0.0 if choice.auto_focus else countdown, seed=None,
                unattended=False, looked_at=None, count_party=choice.count_party,
                focus=None if choice.auto_focus else "manual"), shared)
            if run is None:
                return
        else:
            run = self._make_session(
                RunSettings(map_csv=choice.map_csv, character=choice.class_key, laps=laps, minutes=minutes,
                            countdown_s=countdown, seed=None, out=out, count_party=choice.count_party),
                shared, self._events.put, self._mayWalk, self._postLine)
        self.session = run
        self._farm, self._auto = choice.kind == "farm", choice.auto_focus
        self._farm_status = None
        self.numbers.hide()
        self._written = (self._readinessInputs(), self._readyText())  # the inputs this Start used
        self._out = out
        self._ended_seen = False
        self._ran = False
        self._first_error = ""
        self._countdown_first = None
        self._players_text = ""
        self._warnings = []
        self._run_seq = self._gui.message_log.seq
        self._polls_alive = 0
        self.rereadFocus(files=False)  # spec 9: the flag is read once at Start (still idle here, and no worker: no stop)
        self._lockControls(True)
        self._showMinimap()  # before the collection below, so the dropped view is collected on this thread
        self.state = "connecting"
        self._setStatus(farmText("connecting", self._auto) if self._farm else CONNECTING_TEXT)
        try:
            worker = self._make_thread(target=self._work, args=(run,), name="route-run", daemon=True)
            gc.collect()
            gc.disable()
            gc.freeze()
            self._collector_off = True
            worker.start()
        except BaseException:
            self._clearWorker()
            self._endWithoutEnded()
            self._lockControls(False)
            raise
        self.worker = worker

    def _farmSession(self, settings: FarmSettings, shared: FrameHolder) -> RunSession | None:
        """The farm run, or None after telling why there is none."""
        try:
            made = self._make_farm(settings, shared, capture_running=True, on_event=self._events.put, log=self._postLine,
                                   may_walk=self._mayWalk, sigint=False)
        except Exception:
            self._toConsole(traceback.format_exc(), True)
            self._gui.tell(FARM_BUILD_FAULT_TEXT, error=True)
            return None
        if not is_successful(made):
            self._gui.tell(f"Could not start: {made.failure()}", error=True)
            return None
        return made.unwrap()

    def _work(self, run: RunSession) -> None:
        """The worker thread's body (spec 5.7): the walk and nothing that touches Tk; its events reach the tab through
        the queue. `run()` turns an exception into its own `ended` event (5.6); one that still escapes is caught here, so
        it never reaches `threading.excepthook`: its traceback goes on the line queue for the message list, not to the
        terminal (H71), and the drain's watchdog ends the run on the tab."""
        try:
            run.run()
        except BaseException:
            self._postLine(traceback.format_exc(), True)

    def stopRun(self) -> None:
        """The Stop button (spec 5.5): `session.stop("button")`, which returns at once, then Stopping with nothing
        enabled (5.2). Its text says when the board connection attempt has to end first (5.6)."""
        run = self.session
        if run is None or self.worker is None or self.state not in _STOPPABLE_STATES:
            return
        run.stop("button")
        text = STOPPING_CONNECT_TEXT if self.state == "connecting" else STOPPING_TEXT
        self.state = "stopping"
        self._setStatus(text)
        self.stop_button.configure(state="disabled")

    def _lockControls(self, locked: bool) -> None:
        """During a run only Stop works (H64); at the end everything else comes back, Stop goes grey and Start is left to
        the readiness refresh that follows in the drain."""
        self.rows.lock(locked)
        self.live_minimap.lock(locked)
        state: Literal["normal", "disabled"] = "disabled" if locked else "normal"
        for widget in (self.count_party_check, self.open_button, self.refresh_button, self.runs_list,
                       self.history_button, self.message_list.clear_button, self.look_panel.button):
            widget.configure(state=state)
        if locked:
            self.start_button.configure(state="disabled")
        self.stop_button.configure(state="normal" if locked else "disabled")

    def _mayWalk(self) -> bool:
        """The session's `may_walk` (spec 9), called on the worker at the countdown's end: the walk starts unless the
        app has the keyboard. It only reads the flag (a `threading.Event`, set and cleared by `rereadFocus` on the Tk
        thread) and makes no Tk call."""
        return not self.app_has_keyboard.is_set()

    def rereadFocus(self, files: bool = True) -> None:
        """The app-focus re-read (spec 9, H64), on the Tk thread only: the root's `<FocusIn>` and `<FocusOut>` bindings
        schedule it with `after_idle` (`MapleGUI._setupGUI`) and Start calls it once. `focus_get()` reads Tk's own
        record of which of our widgets has the keyboard (no Windows call): a widget sets `app_has_keyboard`, None
        clears it. A KeyError from it means the record names a widget Tk made itself (a Combobox drop-down's list,
        which tkinter's `nametowidget` does not know), still one of ours. Focus moving between two of our widgets
        reads a widget both times, so it is no rise. On a rise (clear, then set) in the countdown or while walking the
        user clicked the app: `session.stop("app_focus")`, which returns at once, after the flag is set (a worker
        that reads the flag after the stop sees it set); the state and the status line wait for the `ended`, so a
        press on Stop that follows still sends `button` (H73). Connecting is left alone: no key is sent yet, and
        the countdown's end reads the flag (`_mayWalk`). But a rise that finds the tab still connecting first shows
        the events queued so far (`_drainQueue`) and tests the state again (RT-9-R m1): a drain step that blocked the
        Tk thread for the whole countdown schedules the next step only once it returns, so the click's idle re-read
        runs first, while the worker's `countdown` and `running` still wait on the queue; the state is tested again
        even if showing them raises.

        A farm run is `starting` between the countdown and `running`: a rise then stops it like one in the countdown.
        But where the board brings the game to the front with Alt+Tab (`_auto`), Helix itself may get the keyboard for a
        moment on the way, so there a rise counts only while `running`; before that it only sets the flag, a real click
        is caught by the watch for a person, and `running` looks at the flag once more (`_showEvent`; DES-B7 2.4).

        A rise while nothing runs reads the profiles, the farm points and the needs-a-look note again: he comes back to
        the window. Not in Start (`files=False`), which has read them just before and built the run from them."""
        try:
            has_keyboard = self._gui.gui.focus_get() is not None
        except KeyError:
            has_keyboard = True
        rose = has_keyboard and not self.app_has_keyboard.is_set()
        if has_keyboard:
            self.app_has_keyboard.set()
        else:
            self.app_has_keyboard.clear()
        run = self.session
        if files and rose and self.worker is None and self._closing is None:
            self.rows.recheck_files()
            self._readNote()
        if not rose or run is None or self.worker is None:
            return
        try:
            if self.state in ("connecting", "starting"):
                self._drainQueue()
        finally:
            if self.state in (("running",) if self._auto else ("countdown", "starting", "running")):
                run.stop("app_focus")

    # -- saved runs (spec 5.11, RT-10) ----------------------------------------------------------------------------------

    def refreshSavedRuns(self) -> None:
        """Refresh, the first fill from `startPolling` and the refill when a run ends (spec 5.11, H83): list the run folders again (`savedRuns`, on
        the Tk thread: one directory listing and two small reads per run), every row ending "size ...", and start a
        `saved-run-sizes` daemon thread that sums their sizes off the Tk thread. Each fill is a new generation: what an
        older size thread still posts is dropped (`_drainSizes`), and that thread stops before its next folder. The
        thread is always a real `threading.Thread`, never `make_thread` (the run's worker only: a test's inline thread
        would sum on the Tk thread), kept in `size_thread`."""
        self._size_generation += 1
        generation = self._size_generation
        self._saved = savedRuns(self._run_root)
        with self._editableList() as listbox:
            listbox.delete(0, tk.END)
            listbox.insert(tk.END, *(f"{run.label}  {SIZE_PENDING_TEXT}" for run in self._saved))
        thread = threading.Thread(target=self._sumSizes, args=(generation, [run.folder for run in self._saved]),
                                  name="saved-run-sizes", daemon=True)
        self.size_thread = thread
        thread.start()

    def _sumSizes(self, generation: int, folders: list[Path]) -> None:
        """The size thread's body: no Tk. Each folder's `folderSize` goes on `_size_results` as `(generation, folder,
        bytes)`; that queue is a `queue.SimpleQueue`, whose `put` runs in C and holds no lock the Tk thread's drain
        waits on. Before each folder it reads the tab's generation (an int only the Tk thread sets) and ends once a
        newer fill has begun."""
        for folder in folders:
            if generation != self._size_generation:
                return
            self._size_results.put((generation, folder, folderSize(folder)))

    def _drainSizes(self) -> None:
        """Write each queued size of the current generation into its row; an older generation's are dropped."""
        while True:
            try:
                generation, folder, size = self._size_results.get_nowait()
            except queue.Empty:
                return
            if generation != self._size_generation:
                continue
            for index, run in enumerate(self._saved):
                if run.folder == folder:
                    with self._editableList() as listbox:
                        selected = index in listbox.curselection()
                        listbox.delete(index)
                        listbox.insert(index, f"{run.label}  {formatSize(size)}")
                        if selected:
                            listbox.selection_set(index)
                    break

    @contextlib.contextmanager
    def _editableList(self) -> Iterator[tk.Listbox]:
        """The list, enabled for one edit and set back after it: a disabled Listbox ignores insert, delete and selection
        changes (Tk), and a run disables it while sizes may still arrive."""
        listbox = self.runs_list
        state = listbox.cget("state")
        listbox.configure(state="normal")
        try:
            yield listbox
        finally:
            listbox.configure(state=state)

    def openSavedRun(self) -> None:
        """Open (spec 5.11): load the selected run with `load_run` (`load_folder`, with the HEAD `startPolling` read)
        and host it as a replay in place of the idle live minimap or a kept run view (spec 5.2, H69, H70): the shown
        view goes (`_dropView`), the minimap is hidden, the replay is built in `view_frame` and "Back to live minimap"
        shows over it (`_showBack`, RDO110-D2 answer A). The replay's own status line, under it, says why that run ended
        (H151); the tab's keeps its text. A load that fails and
        a press with no row selected are told (H72: no press is silent) and leave the view as it was. While the run's worker exists it does nothing, even if
        called directly (the list and Open are greyed out then): `load_folder` redirects stdout process-wide, as the
        run's map load on the worker does, and two overlapping redirects leave stdout on a dead buffer (DBG115). Start
        drops a replay before its worker starts, so no run ends while one is shown (`_onEnded` never sees it)."""
        if self.worker is not None:
            return
        selected = self.runs_list.curselection()
        if not selected:
            self._gui.tell(NO_ROW_SELECTED_TEXT, error=True)
            return
        folder = self._saved[selected[0]].folder
        loaded = self._load_run(folder, repo_root=_REPO, current_git_head=self._head)
        if not is_successful(loaded):
            self._gui.tell(loaded.failure(), error=True)
            return
        self._dropView()
        self._hideMinimap()
        model = loaded.unwrap()
        self.view = self._make_view(self.view_frame, folder, model, live=False)
        if model.ended and model.origin != "legs":  # a legs-only run has no `end` line to tell from
            self.view.set_status(savedEndText(model.end_code, model.end_reason, folder))
        self._showBack()
