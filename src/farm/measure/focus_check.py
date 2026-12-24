"""The proofs without which no farm run starts with nobody at the PC (DES-B6b 2.7).

    python -m src.farm.measure.focus_check link-loss --report data/probe/<run>/link_loss_hold/report.txt
    python -m src.farm.measure.focus_check windows [--second-monitor X,Y]
    python -m src.farm.measure.focus_check windows --person
    python -m src.farm.measure.focus_check pass --pictures data/farm/pictures/<recording> [--second-monitor X,Y]
    python -m src.farm.measure.focus_check title --active <recording>[:<first>-<last>] --inactive <recording>[:<first>-<last>]
                                                 [--minimap-box x1,y1,x2,y2]

`windows`, `windows --person` and `pass` SEND KEYS through the board: with MapleStory closed only (they ask once, H60, H66), on an
idle PC, as administrator, with a real Bluetooth link. They press Alt+Tab and hold the right arrow, and an arrow goes out
only while one of the tool's own windows is known to be in front. One exception: when the link breaks while a key is
down, the run's own repair taps that key once, wherever it goes, or it would stay down. `link-loss` and `title` send
nothing, ask nothing and open no window: they may run while the game is open.

Every subcommand first takes its old proof away, so a repeat that fails, is refused or is killed leaves none, and only a
full pass writes the new one (`start.write_proof`), with the sum of the code from before the test. What was measured goes
into <STATE_DIR>/focus_check/ either way. Exit codes: 0 passed and written, 1 not, 2 wrong use or an answer other than y,
3 none of the tool's windows in front, 11 not administrator.

`link-loss` starts BEFORE the probe `link_loss_hold` (or while a probe listed before it runs) and ends after it: the watch
for a person listens while the board is cut off five times, and must not take the board's last keys for a person's. Then
it reads the probe's verdict, which is about the run's own repair, reconnecting included.

`pass` shows a recorded game picture in a window of its own, whose character obeys the arrows, on the game's monitor, and lets
the real chain of a start (capture, `HudWatch`, `WatchRules`, `FocusKeeper`, board, watch for a person) bring it to the front
in the cases of 2.7: six in which it must succeed each time, three in which it never may.

`title` plays two recordings through the reader of the title bar: one in which the game had the keyboard, one in which
another program had it. Choose the pictures by what the character does, never by the title bar, or the test proves itself.
`<first>-<last>` are the names of two pictures (in a recording of `record_game`, two stamps `t_ns`), both included.

Who is in front is known from Tk's <FocusIn> of the tool's own windows alone; Windows is never asked (H56).
"""

import argparse
import json
import queue
import random
import re
import sys
import threading
import time
import traceback
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from functools import partial
from itertools import islice, pairwise
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result

from src.farm.farm_log import FarmLog
from src.farm.focus import SWITCH_PAUSE_S, FocusKeeper
from src.farm.human_input import HumanInputWatch, RawSource, WindowsRawSource, idle_seconds
from src.farm.needs_look import STATE_DIR, _now, _write
from src.farm.safety import SafetyMonitor, StopCause, WatchRules, blind
from src.farm.start import Part, ProofFile, forget_proof, proof_sum, write_proof
from src.input.actions import MAX_TABS
from src.input.input_layer import ActionRecord, InputLayer
from src.input.link import BleLink, InputError
from src.input.link_repair import ReconnectLink, lift_after_link_loss
from src.input.protocol import Key, key_name
from src.input.timing import TimingModel
from src.route.ports import RealClock
from src.route.position import DOT_TO_FOOT_PX
from src.route.runtime import SharedFrame, StopControl, is_elevated, make_positions, run_cleanup, start_capture, wait_first_frame
from src.screen.layout import DEFAULT_LAYOUT, HudLayout, load_layout
from src.screen.record import _frames, _recording, _records, load_pictures
from src.screen.types import SCREEN_PERIOD_S, Box, HudState, ScreenFrame
from src.screen.watch import HudWatch

if TYPE_CHECKING:
    import tkinter as tk

EXIT_OK, EXIT_NOT_PASSED, EXIT_REFUSED, EXIT_NOT_IN_FRONT, EXIT_NOT_ELEVATED = 0, 1, 2, 3, 11

FRONT_WAIT_S = 120.0  # so long the agent has to bring the window to the front (B4 2.8)

# link-loss
PASS_LINE = "link_loss_hold probe: PASS"  # these two lines are B4's (2.7), word for word
SLOWEST_LINE = re.compile(r"slowest up after LINK_LOST: ([0-9]+) ms")
PROBE_S = 1200.0  # [first value] for the probes `delivery` and `link_loss_hold`, with both waits for their windows
REPORT_MAX_AGE_S = 3600.0
SETTLE_S = 1.0  # after the report has appeared: until it is written to its end
CUTS_FILE = "link_loss.jsonl"  # beside the report, one row per cut (B4 2.7)
# After a cut Windows went on repeating the held keys for 0.35 to 0.48 s (probe run a6 of 2026-12-23), then it took the
# board off its list; the run's repair presses its first key more than 1 s after the cut (B4 2.7a).
REPEATS_END_S = 1.0

# windows
WINDOWS = ("Helix test window 1", "Helix test window 2", "Helix test window 3", "Helix test window 4")
MINIMISED = WINDOWS[2]
SECOND_MONITOR = (3840, 563)  # its top left corner on this PC (sitting of 2026-12-23)
PASSES = 10
REPEAT_MS = 1500.0  # a held key, long enough for Windows to repeat it
SLOW_S = 2.0  # [first value] a window that has not come up this long after the switch belongs to another program
QUIET_S = 600.0
IDLE_SLACK_S = 0.5

# --person
PERSON_WINDOW = "Helix input test"
HOLDS = 3  # per prompt
READY_S = 3.0
HOLD_MS = 3000.0
RELEASE_MAX_S = 0.2  # from the touch to the key up (H169)
LATE_S = 0.5  # after a hold: until the last events are in
LAST_WORD_S = 5.0  # so long the last sentence stays in the window

# pass
GAME = "MapleStory"  # the stand-in has the game's title: the reader of the title bar knows no other
OTHERS = tuple(f"Helix window {n}" for n in range(1, 7))
COVER = "Helix window over the minimap"
TRIES = 5  # per case (phase 0 gate)
WALK_PX_S = 12.5  # the character on the minimap
DOT_PX = 6  # from the dot's middle to the edge of the square that is cut out and moved
REDRAW_MS = 15
CAPTURE_S = 20.0  # [first value] until the capture has found the stand-in
PICTURES_MAX = 200  # of a recording: so many are looked at for one that serves

# title
STRETCH = re.compile(r"(.+):([0-9]+-[0-9]+)")  # what follows the last ":", because "C:/" has one too
TITLE_PICTURES = 200  # at least so many of each kind

BOARD_KEYS = ("Alt_L", "Tab", "Right", "Left", "Down", "Up")  # the six that may go out here (B6b 2.2)

_clock = time.perf_counter_ns


def _ns(seconds: float) -> int:
    return round(seconds * 1e9)


class _End(Exception):
    """The test ends here without a proof."""

    def __init__(self, text: str, code: int = EXIT_NOT_PASSED) -> None:
        super().__init__(text)
        self.code = code


class Heard(SafetyMonitor):
    """What the watch for a person says, kept in order; no run hangs on it. `on_touch` is called at each touch."""

    def __init__(self) -> None:
        super().__init__(FarmLog())
        self.touches: list[tuple[int, str]] = []  # when, and the sentence for the user
        self.dead: str | None = None
        self.on_touch: Callable[[], None] = lambda: None

    def beat(self, watch: object) -> None:
        pass

    def report(self, cause: StopCause, detail: str) -> None:
        self.touches.append((_clock(), detail))
        self.on_touch()

    def hold(self, cause: StopCause, detail: str) -> None:
        self.dead = detail

    def end_if_dead(self) -> None:
        if self.dead is not None:
            raise _End(self.dead)

    def words(self) -> str:
        return "; ".join(dict.fromkeys(detail for _, detail in self.touches))


# --- the stand-in for the game -----------------------------------------------------------------------------------------

Kind = Literal["ground", "wall", "rope", "deaf"]


class GamePicture:
    """A recorded game picture whose character obeys the arrow keys. Pure: it is told each key and asked for the picture.
    `box` = the minimap in `bgr`, `dot` = the middle of her dot in the minimap."""

    def __init__(self, bgr: np.ndarray, box: Box, dot: tuple[int, int]) -> None:
        self.bgr, self.box, self._start = bgr, box, dot
        x1, y1, x2, y2 = box
        self._empty = bgr[y1:y2, x1:x2].copy()
        square = self._square(dot)
        self._dot = self._empty[square].copy()
        hole = np.zeros(self._empty.shape[:2], np.uint8)
        hole[square] = 255
        self._empty = cv2.inpaint(self._empty, hole, 3, cv2.INPAINT_TELEA)
        self.begin("ground")

    @staticmethod
    def _square(at: tuple[int, int]) -> tuple[slice, slice]:
        return slice(at[1] - DOT_PX, at[1] + DOT_PX), slice(at[0] - DOT_PX, at[0] + DOT_PX)

    def begin(self, kind: Kind) -> None:
        """She stands at her first place again: on the ground, right before a wall, or on a rope; "deaf" = she ignores every
        key."""
        self._kind = kind
        self._moves: tuple[float, float, int, frozenset[str]] = (*self._start, 0, frozenset())  # x, y, since when, the keys

    def key(self, what: Literal["back", "down", "up"], name: str, t_ns: int) -> None:
        """The window got this key, or lost the keyboard ("back"): then no key is down for the game."""
        x, y = self._place(t_ns)
        held = self._moves[3]
        held = frozenset() if what == "back" else held | {name} if what == "down" else held - {name}
        self._moves = (x, y, t_ns, held)

    def _place(self, t_ns: int) -> tuple[float, float]:
        x, y, since_ns, held = self._moves
        far = WALK_PX_S * (t_ns - since_ns) / 1e9
        if self._kind == "rope":
            y += far * (("Down" in held) - ("Up" in held))
        elif self._kind != "deaf":
            x += far * (("Right" in held) - ("Left" in held))
        height, width = self._empty.shape[:2]
        right = self._start[0] if self._kind == "wall" else width - DOT_PX
        return min(max(x, DOT_PX), right), min(max(y, DOT_PX), height - DOT_PX)

    def at(self, t_ns: int) -> tuple[int, int]:
        x, y = self._place(t_ns)
        return round(x), round(y)

    def minimap(self, t_ns: int) -> np.ndarray:
        """The minimap with her dot where she is, BGR."""
        picture = self._empty.copy()
        picture[self._square(self.at(t_ns))] = self._dot
        return picture


def _layout() -> HudLayout:
    return load_layout(DEFAULT_LAYOUT).unwrap()


def _reader(layout: HudLayout) -> HudWatch:
    """The reader of a run for recorded pictures: it is only stepped, never started."""
    return HudWatch(None, layout, on_state=lambda state: None, beat=lambda: None, on_error=lambda text: None)


def _recorded(folder: str) -> GamePicture:
    """The first picture of a recording that shows the game free, with her dot on the minimap."""
    layout = _layout()
    reader = _reader(layout)
    try:
        for frame in islice(load_pictures(Path(folder)), PICTURES_MAX):
            game = _stand_in(frame, layout, reader.step(frame))
            if game is not None:
                return game
    except OSError as error:
        raise argparse.ArgumentTypeError(f"{folder}: {error}") from error
    raise argparse.ArgumentTypeError(f"{folder}: no picture shows the whole game free, with the character on the minimap")


def _stand_in(frame: ScreenFrame, layout: HudLayout, state: HudState) -> GamePicture | None:
    width, height = layout.size
    if frame.bgr.shape != (layout.title_h + height, width, 3) or frame.minimap_box is None or blind(state, state.t_ns):
        return None
    x1, y1, x2, y2 = frame.minimap_box
    alone: Any = SharedFrame()
    alone.minimap_frame = cv2.cvtColor(frame.bgr[y1:y2, x1:x2], cv2.COLOR_BGR2RGB)
    positions = make_positions(alone)
    if isinstance(positions, Failure):
        raise OSError(positions.failure())
    read = positions.read()
    if not is_successful(read):
        return None
    x, foot_y = read.unwrap()
    y = foot_y - DOT_TO_FOOT_PX
    if not (DOT_PX <= x <= x2 - x1 - DOT_PX and DOT_PX <= y <= y2 - y1 - DOT_PX):
        return None
    return GamePicture(frame.bgr[layout.title_h:], (x1, y1 - layout.title_h, x2, y2 - layout.title_h), (x, y))


# --- the tool's own windows -------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Seen:
    what: Literal["front", "back", "down", "up"]
    window: str
    key: str  # Tk's keysym when it is one of `BOARD_KEYS`, "other" for a person's: never which; "" for front and back
    t_ns: int


class Desk:
    """The tool's windows. Tk lives on the thread that calls `run`; the test runs beside it on a thread of its own, and
    changes windows only through `do`."""

    def __init__(self) -> None:
        import tkinter as tk

        self._own_pixels()
        self._root = tk.Tk()
        self._root.withdraw()
        self._tops: dict[str, tk.Toplevel] = {}
        self._labels: dict[str, tk.Label] = {}
        self._todo: queue.SimpleQueue[Callable[[], None]] = queue.SimpleQueue()
        self.seen: list[Seen] = []  # written on Tk's thread only
        self._front: str | None = None
        self.stopping = threading.Event()  # the test shall end: no further key
        self._game: GamePicture | None = None

    def _own_pixels(self) -> None:
        """The places are pixels of the screen, whatever the scaling of a monitor, and each title bar has the size of its own
        monitor. Before the first window, on Tk's thread. For the thread, because python.exe already says for the process
        that it is "per monitor" of the first kind, and with that Windows gives a window on the second monitor (100 %) the
        title bar of the first one (150 %): 45 rows where the reader of the title bar wants 31."""
        import ctypes

        user32 = ctypes.WinDLL("user32")
        user32.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        if not user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4)):  # per monitor, the second kind
            raise _End("Windows refused the true size of the title bars")

    # --- on Tk's thread

    def run(self, test: Callable[[], None]) -> None:
        """Runs `test` on its thread until it has ended, and raises what it raised."""
        raised: list[BaseException] = []

        def broken(kind: type[BaseException], error: BaseException, trace: object) -> None:
            raised.append(error)
            self._root.quit()

        # Tk's own only prints the error and goes on: a Ctrl+C that lands in `turn` would then end `turn` and not the test
        self._root.report_callback_exception = broken

        def body() -> None:
            try:
                test()
            except BaseException as error:
                raised.append(error)

        thread = threading.Thread(target=body, name="focus-check", daemon=True)

        def turn() -> None:
            while not self._todo.empty():
                self._todo.get()()
            if thread.is_alive():
                self._root.after(5, turn)
            else:
                self._root.quit()

        thread.start()
        try:
            self._root.after(0, turn)
            self._root.mainloop()
        finally:  # after Ctrl+C the test still runs: it lets go of the keys before we leave
            self.stopping.set()
            thread.join()
            self._root.destroy()
        if raised:
            raise raised[0]

    def _open(self, name: str, at: tuple[int, int], size: tuple[int, int], text: str, letters: int) -> None:
        import tkinter as tk

        top = self._window(name, at, size)
        self._labels[name] = tk.Label(top, text=text, font=("Segoe UI", letters), wraplength=size[0] - 40)
        self._labels[name].pack(expand=True)

    def _window(self, name: str, at: tuple[int, int], size: tuple[int, int]) -> "tk.Toplevel":
        import tkinter as tk

        top = self._tops[name] = tk.Toplevel(self._root)
        top.title(name)
        top.geometry(f"{size[0]}x{size[1]}+{at[0]}+{at[1]}")
        top.protocol("WM_DELETE_WINDOW", lambda: None)
        top.bind("<FocusIn>", partial(self._event, name, "front"))
        top.bind("<FocusOut>", partial(self._event, name, "back"))
        top.bind("<KeyPress>", partial(self._event, name, "down"))
        top.bind("<KeyRelease>", partial(self._event, name, "up"))
        return top

    def _open_game(self, game: GamePicture, at: tuple[int, int]) -> None:
        import tkinter as tk

        from PIL import Image, ImageTk

        height, width = game.bgr.shape[:2]
        top = self._window(GAME, at, (width, height))
        top.resizable(False, False)
        canvas = tk.Canvas(top, width=width, height=height, highlightthickness=0, borderwidth=0)
        # At its left edge, as the game: Tk reckons with the first monitor's borders, so the window is a few px too large
        canvas.pack(anchor="nw")

        def picture(bgr: np.ndarray) -> Image.Image:
            return Image.fromarray(cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB))

        world, minimap = (ImageTk.PhotoImage(picture(bgr), master=top) for bgr in (game.bgr, game.minimap(_clock())))
        canvas.create_image(0, 0, image=world, anchor="nw")
        canvas.create_image(*game.box[:2], image=minimap, anchor="nw")
        spot = canvas.create_rectangle(width // 2, height // 2, width // 2 + 8, height // 2 + 8, width=0)

        def redraw(count: int = 0) -> None:
            assert world is not None  # Tk itself does not keep the pictures alive
            minimap.paste(picture(game.minimap(_clock())))
            # The game's picture never rests, and Windows hands over a picture only when something has changed (H77):
            # without this spot no new one would show that she stands still.
            canvas.itemconfigure(spot, fill=("#606060", "#707070")[count % 2])
            top.after(REDRAW_MS, redraw, count + 1)

        self._game = game
        redraw()

    def _cover(self, box: Box) -> None:
        self._open(COVER, (box[0], box[1]), (box[2] - box[0], box[3] - box[1]), COVER, 14)
        self._tops[COVER].attributes("-topmost", True)  # it stays over the game when that comes to the front

    def _event(self, name: str, what: Literal["front", "back", "down", "up"], event: "tk.Event[Any]") -> None:
        now = _clock()
        if what == "front":
            self._front = name
        elif what == "back" and self._front == name:
            self._front = None
        key = "" if what in ("front", "back") else event.keysym if event.keysym in BOARD_KEYS else "other"
        self.seen.append(Seen(what, name, key, now))
        if name == GAME and self._game is not None and what != "front":
            self._game.key(what, key, now)

    def _to_front(self, name: str) -> None:
        self._tops[name].deiconify()
        self._tops[name].lift()
        self._tops[name].focus_force()

    def _minimise(self, name: str) -> None:
        self._tops[name].iconify()

    def _is_open(self, name: str) -> bool:
        return self._tops[name].state() == "normal"

    def _handle(self, name: str) -> int:
        self._tops[name].update_idletasks()  # only then has Windows made the frame
        return int(self._tops[name].wm_frame(), 16)

    # --- on the test's thread

    def do[T](self, change: Callable[[], T]) -> T:
        """Runs `change` on Tk's thread and waits for it."""
        done = threading.Event()
        result: list[T] = []
        raised: list[Exception] = []

        def on_tk() -> None:
            try:
                result.append(change())
            except Exception as error:
                raised.append(error)
            done.set()

        self._todo.put(on_tk)
        while not done.wait(0.05):
            self.end_if_stopping()
        if raised:
            raise raised[0]
        return result[0]

    def end_if_stopping(self) -> None:
        if self.stopping.is_set():
            raise _End("broken off")

    def open(self, name: str, at: tuple[int, int], size: tuple[int, int] = (480, 240), text: str = "",
             letters: int = 14) -> None:
        self.do(lambda: self._open(name, at, size, text or name, letters))

    def open_game(self, game: GamePicture, at: tuple[int, int]) -> None:
        self.do(lambda: self._open_game(game, at))

    def cover(self, box: Box) -> None:
        """A window over this part of the screen, for the rest of the test."""
        self.do(lambda: self._cover(box))

    def show(self, name: str, text: str) -> None:
        self.do(lambda: self._labels[name].configure(text=text))

    def to_front(self, name: str) -> None:
        self.do(lambda: self._to_front(name))

    def minimise(self, name: str) -> None:
        self.do(lambda: self._minimise(name))

    def is_open(self, name: str) -> bool:
        return self.do(lambda: self._is_open(name))

    def handle(self, name: str) -> int:
        """Windows' own number of this window's frame. The agent raises the window by it from a second shell, so nobody
        has to look for a window by its title: the stand-in for the game has the game's (H56)."""
        return self.do(lambda: self._handle(name))

    def front(self) -> str | None:
        """Which of our windows has the keyboard; None = a window of another program."""
        return self._front

    def first(self, what: str, since_ns: int, key: str | None = None) -> Seen | None:
        return next((seen for seen in list(self.seen)
                     if seen.what == what and seen.t_ns >= since_ns and key in (None, seen.key)), None)


# --- what every subcommand does ---------------------------------------------------------------------------------------


class Board(ReconnectLink, Protocol):
    def close(self) -> None: ...


@dataclass(frozen=True)
class Parts:
    """What a test puts in the place of the PC."""

    state_dir: Path = STATE_DIR
    elevated: Callable[[], bool] = is_elevated
    link: Callable[[], Board] = BleLink
    source: Callable[[], RawSource] = WindowsRawSource
    idle: Callable[[], float | None] = idle_seconds
    desk: Callable[[], Desk] = Desk
    stop_control: Callable[..., StopControl] = StopControl
    capture: Callable[[SharedFrame], object] = start_capture
    sleep: Callable[[float], None] = time.sleep
    clock: Callable[[], int] = _clock


def _say(text: str) -> None:
    print(text, flush=True)


def _prove(name: ProofFile, part: Part, parts: Parts, test: Callable[[dict[str, object]], None]) -> int:
    """The order of 2.7: the old proof goes, the sum is taken, the test runs, the proof is written after a full pass."""
    forgotten = forget_proof(part, parts.state_dir)
    if not is_successful(forgotten):
        _say(f"NOT RUN: the old proof could not be taken away: {forgotten.failure()}")
        return EXIT_NOT_PASSED
    facts: dict[str, object] = {}
    code, text = EXIT_NOT_PASSED, "broken off"
    try:
        made_with = proof_sum(part)
        test(facts)
        written = write_proof(name, part, facts, parts.state_dir, made_with=made_with)
        code, text = (EXIT_OK, "") if is_successful(written) else (EXIT_NOT_PASSED, written.failure())
    except _End as end:
        code, text = end.code, str(end)
    except Exception as error:
        traceback.print_exc()
        text = f"{type(error).__name__}: {error}"
    finally:  # after Ctrl+C too
        _keep(part, parts.state_dir, {"part": part, "at": _now(), "exit": code, "why": text, "facts": facts})
    _say(f"{part}: PASS, the proof is written" if code == EXIT_OK else f"{part}: NOT PASSED: {text}")
    return code


def _keep(part: Part, state_dir: Path, result: dict[str, object]) -> None:
    folder = state_dir / "focus_check"
    path = folder / f"{datetime.now(UTC):%Y%m%d-%H%M%S-%f}-{part}.json"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _write(path, result, "xb")
        _say(f"measured: {path}")
    except OSError as error:
        _say(f"[review] the result could not be kept: {error}")


# --- link-loss --------------------------------------------------------------------------------------------------------


def _link_loss(report: Path, parts: Parts, facts: dict[str, object]) -> None:
    heard, human = _listen_before_the_probe(report, parts)
    try:
        _say("Listening. Start the probe link_loss_hold now, if it does not run yet; nobody touches this PC until this "
             "command has ended.")
        began = looked_ns = parts.clock()
        events, last_key_ns = 0, None  # the last key of the board that was heard came after `last_key_ns`
        while True:
            there, now = report.is_file(), parts.clock()
            if human.board_events() > events:
                events, last_key_ns = human.board_events(), looked_ns
            looked_ns = now
            if there:
                break
            heard.end_if_dead()
            if now >= began + _ns(PROBE_S):
                raise _End(f"no report within {PROBE_S / 60:.0f} minutes: {report}")
            parts.sleep(0.25)
        parts.sleep(SETTLE_S)
        heard.end_if_dead()
    finally:
        human.stop()
    facts.update(report=str(report), board_events=human.board_events(), touches=[text for _, text in heard.touches])
    facts["slowest_up_ms"] = _slowest_up_ms(report)
    if heard.touches:
        raise _End("the watch for a person heard input that is not the board's while it listened, from before the probe to "
                   "its report; if nobody touched this PC, a broken link would end a run as a person's touch: "
                   f"{heard.words()}")
    if last_key_ns is None or last_key_ns < _last_cut_ns(report) + _ns(REPEATS_END_S):
        raise _End("the watch for a person did not hear the board again after the last cut, though the run's repair pressed "
                   "keys then: it had gone deaf, so its silence proves nothing")


def _listen_before_the_probe(report: Path, parts: Parts) -> tuple[Heard, HumanInputWatch]:
    """The watch hears from before the first cut. Windows may list the board only once a probe has connected."""
    until = parts.clock() + _ns(PROBE_S)
    while True:
        _not_begun(report)
        heard = Heard()
        human = HumanInputWatch(heard, source=parts.source)
        started = human.start()
        if is_successful(started):
            break
        if parts.clock() >= until:
            raise _End(started.failure())
        parts.sleep(1.0)
    try:
        _not_begun(report)
    except _End:
        human.stop()
        raise
    return heard, human


def _not_begun(report: Path) -> None:
    if report.parent.exists():
        raise _End(f"the probe has already begun ({report.parent} is there), so nobody listened while it cut the link. "
                   "Start this command first, then the probe with a --run name that was never used")


def _last_cut_ns(report: Path) -> int:
    """When the probe saw its last lost link; `perf_counter_ns` is one clock for all programs of a PC."""
    path = report.with_name(CUTS_FILE)
    try:
        return max(int(json.loads(line)["lost_ns"]) for line in path.read_text(encoding="utf-8").splitlines())
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _End(f"the probe's list of the cuts cannot be read: {path}: {type(error).__name__}: {error}") from error


def _slowest_up_ms(report: Path) -> int:
    """The number after a PASS; everything else is no pass."""
    if time.time() - report.stat().st_mtime > REPORT_MAX_AGE_S:
        raise _End(f"the report is older than an hour: {report}")
    for line, after in pairwise(report.read_text(encoding="utf-8").splitlines()):
        slowest = SLOWEST_LINE.fullmatch(after)
        if line == PASS_LINE and slowest is not None:
            return int(slowest[1])
    raise _End(f"the report does not say PASS with a time: {report}")


# --- the board, for `windows` and `--person` --------------------------------------------------------------------------


@dataclass(frozen=True)
class _Tools:
    layer: InputLayer
    human: HumanInputWatch
    heard: Heard
    desk: Desk
    parts: Parts

    def pause(self, seconds: float) -> None:
        until = self.parts.clock() + _ns(seconds)
        while (left := until - self.parts.clock()) > 0:
            self.desk.end_if_stopping()
            self.heard.end_if_dead()
            self.parts.sleep(min(0.05, left / 1e9))

    def until(self, true: Callable[[], bool], seconds: float) -> bool:
        until = self.parts.clock() + _ns(seconds)
        while not true():
            if self.parts.clock() >= until:
                return False
            self.pause(0.01)
        return True

    def played(self, what: str, result: Result[ActionRecord, InputError]) -> ActionRecord:
        if not is_successful(result):
            self.desk.end_if_stopping()
            raise _End(f"{what}: the board answered {result.failure()}")
        return result.unwrap()

    def wait_for_front(self, name: str) -> None:
        _say(f">>> Bring this program's window '{name}' to the front, without a key and without the mouse. Its window "
             f"handle is {self.desk.handle(name)}: raise it by this number, never look for a window by its title. Waiting "
             f"up to {FRONT_WAIT_S:.0f} s; no key goes out before that.")

        def there() -> bool:
            front = self.desk.front()
            if front not in (None, name):
                self.desk.to_front(name)  # another window of ours is in front, so Windows lets us choose
            return front == name

        if not self.until(there, FRONT_WAIT_S):
            raise _End(f"the window '{name}' did not come to the front", EXIT_NOT_IN_FRONT)


@contextmanager
def _board(parts: Parts, desk: Desk, facts: dict[str, object], *, idle: bool) -> Iterator[_Tools]:
    """The board connected and the watch for a person listening; at the end no key is down. `idle`: also proves that
    neither the connection nor a release without a key resets Windows' idle time, or no start would ever be allowed."""
    link = parts.link()
    heard = Heard()
    human = HumanInputWatch(heard, source=parts.source)
    layer = InputLayer(link, TimingModel(np.random.default_rng()), stopped=desk.stopping.is_set)

    def connect() -> None:
        connected = link.connect()
        if not is_successful(connected):
            raise _End(f"the board did not connect: {connected.failure()}")

    def release() -> None:
        released = link.release_all()
        if not is_successful(released):
            raise _End(f"a release with no key down: the board answered {released.failure()}")

    try:
        _keeps_idle(parts, facts, "connecting the board", connect) if idle else connect()
        started = human.start()
        if not is_successful(started):
            raise _End(started.failure())
        if idle:
            _keeps_idle(parts, facts, "a release with no key down", release)
        yield _Tools(layer, human, heard, desk, parts)
    finally:
        # The layer's release, as in a run: only so does it learn of a link whose loss shows first here
        run_cleanup([("release", layer.release_all), ("keys left down", lambda: _lift(link, layer, desk)),
                     ("input watch", human.stop), ("link", link.close)])


def _lift(link: Board, layer: InputLayer, desk: Desk) -> None:
    """The run's own repair, with its limits (B4 2.7a): Windows keeps a key down whose board has gone. It does nothing
    unless the link was lost while a key may have been down."""
    repair = lift_after_link_loss(link, layer, stopped=desk.stopping.is_set)
    if repair is not None and repair.left:
        _say("[review] keys may still be down for Windows. Press and release each of them once on this PC's own keyboard: "
             f"{', '.join(key_name(key) for key in repair.left)} ({repair.why})")


def _keeps_idle(parts: Parts, facts: dict[str, object], what: str, do: Callable[[], None]) -> None:
    before, began = parts.idle(), parts.clock()
    do()
    after, took = parts.idle(), (parts.clock() - began) / 1e9
    facts[f"idle_s, {what}"] = [before, after]
    if before is None or after is None:
        raise _End("Windows did not say how long this PC has been idle")
    if after < before + took - IDLE_SLACK_S:
        raise _End(f"{what} reset Windows' idle time ({before:.1f} s before, {after:.1f} s after), so every unattended "
                   "start would be refused as if somebody were at the PC: `start.py` must read it before that")


def _question() -> None:
    from src.input.harness import soak  # it imports the question for the front window: only here, after the arguments

    ok, text = soak.maple_check()
    if not ok:
        raise _End(text, EXIT_REFUSED)
    _say(text)


def _with_keys(parts: Parts, facts: dict[str, object], test: Callable[[_Tools], None], *, idle: bool) -> None:
    if not parts.elevated():
        raise _End("the game and the runs that rest on this proof run as administrator: start this from an "
                   "administrator terminal", EXIT_NOT_ELEVATED)
    _question()
    desk = parts.desk()

    def body() -> None:
        with _board(parts, desk, facts, idle=idle) as tools:
            test(tools)

    desk.run(body)


# --- windows ----------------------------------------------------------------------------------------------------------


@dataclass
class Pass:
    """One way through the windows, from `start` with 1, 2, ... presses of Tab."""

    start: str
    came: list[str | None] = field(default_factory=list)  # per try: our window that came up, None = another program's
    slowest_ms: float = 0.0  # from the board's "done" to <FocusIn>
    opened: bool = True  # the minimised one, when it came
    touches: int = 0
    board_events: int = 0


def judge_pass(one: Pass) -> str | None:
    """Why this pass is none."""
    if one.touches:
        return "the watch for a person took the board for one"
    if not one.board_events:
        return "the watch for a person did not hear the board"
    left = set(WINDOWS) - {one.start}
    for name in one.came:
        if not left:
            break
        if name is not None and name not in left:
            return f"{name} came up again before every window had been there"
        left.discard(name or "")
    if left:
        return (f"{', '.join(sorted(left))} did not come up in {len(one.came)} tries: close some windows and browser "
                "tabs, the list of Alt+Tab is too long")
    if not one.opened:
        return f"{MINIMISED} came up but stayed minimised"
    if one.slowest_ms >= SWITCH_PAUSE_S * 1000:
        return (f"a window came up only {one.slowest_ms:.0f} ms after the switch: SWITCH_PAUSE_S in src/farm/focus.py "
                f"must become {one.slowest_ms / 1000 + 0.2:.1f} s")
    return None


def _windows(second: tuple[int, int], tools: _Tools, facts: dict[str, object]) -> None:
    desk = tools.desk
    for name, at in zip(WINDOWS, ((200, 200), (second[0] + 100, second[1] + 100), (900, 200),
                                  (second[0] + 800, second[1] + 100)), strict=True):
        desk.open(name, at)
    tools.wait_for_front(WINDOWS[0])
    passes: list[Pass] = []
    for number in range(1, PASSES + 1):
        one = _one_pass(tools)
        passes.append(one)
        facts["passes"] = [asdict(each) for each in passes]
        why = judge_pass(one)
        if why is not None:
            raise _End(f"pass {number}: {why}")
        _say(f"pass {number} of {PASSES}: all windows came, the slowest {one.slowest_ms:.0f} ms after the switch")
    facts["slowest_ms"] = max(one.slowest_ms for one in passes)
    _say(f"Now {QUIET_S / 60:.0f} minutes without a key. Nobody touches this PC.")
    before = len(tools.heard.touches)
    tools.pause(QUIET_S)
    facts["quiet_s"] = QUIET_S
    if len(tools.heard.touches) > before:
        raise _End(f"the watch for a person heard something while nobody was there: {tools.heard.words()}")


def _one_pass(tools: _Tools) -> Pass:
    desk, layer = tools.desk, tools.layer
    one = Pass(random.choice([name for name in WINDOWS if name != MINIMISED]))
    touches, events = len(tools.heard.touches), tools.human.board_events()
    _one_of_ours_in_front(tools)  # only then does Windows let us choose which of them is
    desk.to_front(one.start)
    desk.minimise(MINIMISED)  # only now: minimised in front, it would hand the front to another program
    if not tools.until(lambda: desk.front() == one.start, SLOW_S):
        raise _End(f"the window '{one.start}' did not come to the front", EXIT_NOT_IN_FRONT)
    began = tools.parts.clock()
    tools.played("the held arrow", layer.walk(Key.RIGHT, REPEAT_MS))
    if not tools.until(lambda: desk.first("down", began, "Right") is not None, SLOW_S):
        raise _End("the held arrow did not reach the test window, so another program was in front", EXIT_NOT_IN_FRONT)
    for n in range(1, MAX_TABS + 1):
        name, ms = _switch(tools, n)
        one.came.append(name)
        one.slowest_ms = max(one.slowest_ms, ms)
        if name == MINIMISED:
            one.opened = one.opened and desk.is_open(MINIMISED)
    one.touches = len(tools.heard.touches) - touches
    one.board_events = tools.human.board_events() - events
    return one


def _switch(tools: _Tools, n: int) -> tuple[str | None, float]:
    """One Alt+Tab with n Tabs: which of our windows came up, and how long after the board was done."""
    asked = tools.parts.clock()
    done_ns = tools.played("Alt+Tab", tools.layer.switch_window(n)).report.done_ns
    came = tools.until(lambda: tools.desk.first("front", asked) is not None, SLOW_S)
    tools.pause(max(0.0, SWITCH_PAUSE_S - (tools.parts.clock() - done_ns) / 1e9))  # not faster than a start does it
    seen = tools.desk.first("front", asked)
    if not came or seen is None:
        return None, 0.0
    return seen.window, max(0.0, (seen.t_ns - done_ns) / 1e6)


def _one_of_ours_in_front(tools: _Tools) -> None:
    """The last try of a pass may have ended at another program; the same way through the list leads back."""
    for n in range(1, MAX_TABS + 1):
        if tools.desk.front() is not None:
            return
        _switch(tools, n)
    if tools.desk.front() is None:
        raise _End("none of the test windows came back to the front")


# --- windows --person -------------------------------------------------------------------------------------------------

_SAYS = "Someone used the {} of this PC."  # `HumanInputWatch`
PROMPTS: tuple[tuple[str, str, tuple[str, ...]], ...] = (  # what, the words for the user, the devices that count
    ("mouse", "Move the mouse.", ("mouse",)),
    ("letter", "Press a letter key once, for example A.", ("keyboard",)),
    # many keyboards send their volume keys like any other key (sitting of 2026-12-23, A1)
    ("volume", "Press a volume key once.", ("volume or media keys", "keyboard")),
    ("F12", "Press F12 once.", ()),
)
FINISHED = "Finished, thank you. Please leave the mouse and keyboard alone."
FAILED = "It did not work. Please wait for the agent."


def _person(tools: _Tools, facts: dict[str, object]) -> None:
    desk = tools.desk
    desk.open(PERSON_WINDOW, (200, 200), (1200, 500), "Please click this window once. The test starts then.", 32)
    try:
        tools.wait_for_front(PERSON_WINDOW)
        for what, words, devices in PROMPTS:
            for _ in range(HOLDS):
                touched = _one_hold(tools, words, devices)
                if touched is not None:
                    break
            else:
                raise _End(f"{what}: nothing of that kind came in {HOLDS} holds")
            facts[what] = {"heard": touched[0], "release_ms": touched[1]}
            _say(f"{what}: {touched[0]}, the key was up {touched[1]:.0f} ms after it")
            if touched[1] >= RELEASE_MAX_S * 1000:
                raise _End(f"{what}: the key came up only {touched[1]:.0f} ms after the touch")
    except BaseException:
        with suppress(_End):
            desk.show(PERSON_WINDOW, FAILED)
            tools.parts.sleep(LAST_WORD_S)
        raise
    desk.show(PERSON_WINDOW, FINISHED)
    tools.pause(LAST_WORD_S)


def _one_hold(tools: _Tools, words: str, devices: tuple[str, ...]) -> tuple[str, float] | None:
    """The board holds the right arrow until the person's touch, as in a run: the touch triggers a `StopControl`, whose
    thread lets go. (what was heard, ms to the key up); None = nothing of the kind came, or before the arrow was down.
    No `devices` = F12: its hook must stop the hold, and the watch must not take it for a touch."""
    desk, heard = tools.desk, tools.heard
    desk.show(PERSON_WINDOW, f"Get ready, wait for the word NOW.\n\n{words}")
    tools.pause(READY_S)
    if desk.front() != PERSON_WINDOW:
        raise _End(f"the window '{PERSON_WINDOW}' is no longer in front", EXIT_NOT_IN_FRONT)
    stop = tools.parts.stop_control(tools.layer.release_all, log=_say)
    try:
        started = stop.start(sigint=False)
        if not is_successful(started):
            raise _End(f"F12 cannot be watched: {started.failure()}")
        began, touches = tools.parts.clock(), len(heard.touches)
        heard.on_touch = partial(stop.trigger, "human_input")
        desk.show(PERSON_WINDOW, f"NOW\n\n{words}")
        held = tools.layer.walk(Key.RIGHT, HOLD_MS)
        if not (is_successful(held) or held.failure() is InputError.ABORTED):
            tools.played("the held arrow", held)
        tools.pause(LATE_S)
    finally:
        heard.on_touch = lambda: None
        stop.close()
    said = heard.touches[touches:]
    if stop.trigger_source is None or stop.trigger_ns is None:
        return None
    if is_successful(held):
        return None  # the arrow came up by itself, at the hold's end: a touch that late shows nothing
    if not devices:
        if any(detail == _SAYS.format("keyboard") for _, detail in said):
            raise _End("F12 was heard as a person's key, so F12 would end a run as a person's touch")
        if stop.trigger_source != "hotkey":
            return None
    elif not said or stop.trigger_source == "hotkey" or said[0][1] not in [_SAYS.format(device) for device in devices]:
        return None
    touch_ns = said[0][0] if devices else stop.trigger_ns
    down, up = desk.first("down", began, "Right"), desk.first("up", touch_ns, "Right")
    if down is None or down.t_ns > touch_ns:
        return None
    if up is None:
        raise _End("the arrow did not come up after the touch")
    return said[0][1] if devices else "F12", (up.t_ns - touch_ns) / 1e6


# --- pass -------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Case:
    name: str
    others: int = 0  # so many of our windows were in front after the game, so it lies that far back for Alt+Tab
    kind: Kind = "ground"
    mode: Literal["auto", "manual"] = "auto"
    covered: bool = False
    refusal: str | None = None  # None: it must succeed; else it never may, and this part of the sentence is the right reason


CASES = (
    Case("already in front"),
    Case("1 window in front of it", others=1),
    Case("3 windows in front of it", others=3),
    Case("6 windows in front of it", others=6),
    Case("a wall on the right", kind="wall"),
    Case("on a rope", kind="rope"),
    Case("the window ignores all keys", kind="deaf", refusal="does not obey the arrow keys"),
    Case("a window of the other monitor is active", others=1, mode="manual", refusal="is not the active window"),
    Case("a window over the minimap that stays", covered=True, refusal="the minimap or the HP and MP bars are covered"),
)  # the covered one last: its window stays


def judge_try(case: Case, refusal: str | None, seen: Sequence[Seen], state: HudState | None) -> str | None:
    """Why this try is not what the case asks for. `refusal` = what `FocusKeeper` answered, None = Success; `seen` = what
    our windows got during it; `state` = the last picture's."""
    if any(one.key == "other" for one in seen):
        return "a window got a key that is not one of the six"
    if case.refusal is None:
        if refusal is not None:
            return refusal
        if case.others == 0 and any(one.key in ("Alt_L", "Tab") or one.what == "back" for one in seen):
            return "Alt+Tab went out although the game was in front already"
        return None
    if refusal is None:
        return "Helix took the game for ready"
    if case.refusal not in refusal:
        return f"refused for another reason, which proves nothing: {refusal}"
    if case.mode == "manual" and (state is None or not state.anchor_ok or state.title_active is not False):
        return "refused, but the picture did not show the game free with an inactive title bar, so it proves nothing"
    return None


def _pass(game: GamePicture, second: tuple[int, int], tools: _Tools, facts: dict[str, object]) -> None:
    desk, at = tools.desk, (second[0] + 100, second[1] + 100)
    for n, name in enumerate(OTHERS):
        desk.open(name, (100 + 60 * n, 100 + 60 * n))
    desk.open_game(game, at)
    tools.wait_for_front(GAME)
    shared = SharedFrame()
    shared.screen_period_s = SCREEN_PERIOD_S
    tools.parts.capture(shared)
    found = wait_first_frame(shared, CAPTURE_S)
    if not is_successful(found):
        raise _End(f"the capture did not find the stand-in for the game: {found.failure()}")
    tries: list[dict[str, object]] = []
    facts["tries"] = tries
    for case in CASES:
        if case.covered:
            x1, y1, x2, y2 = game.box
            desk.cover((at[0] + x1 - 10, at[1] + y1 - 10, at[0] + x2 + 40, at[1] + y2 + 70))  # both have a frame
        for n in range(1, TRIES + 1):
            began, refusal, state = _one_try(case, game, shared, tools)
            took_s = round((tools.parts.clock() - began) / 1e9, 1)
            tries.append({"case": case.name, "refusal": refusal, "s": took_s})
            why = judge_try(case, refusal, [one for one in list(desk.seen) if one.t_ns >= began], state)
            if why is not None:
                raise _End(f"{case.name}, try {n} of {TRIES}: {why}")
        _say(f"{case.name}: {TRIES} of {TRIES}")


def _one_try(case: Case, game: GamePicture, shared: SharedFrame, tools: _Tools) -> tuple[int, str | None, HudState | None]:
    """When it began, all windows in their places, and what it answers: `FocusKeeper`, wired as `FarmExtras.attach` does it, every part but the capture new as in a new run."""
    desk, heard = tools.desk, tools.heard
    desk.do(lambda: game.begin(case.kind))
    for name in (GAME, *OTHERS[:case.others], *([COVER] if case.covered else [])):  # so Alt+Tab has them in this order
        desk.to_front(name)
        if not tools.until(lambda name=name: desk.front() == name, SLOW_S):
            raise _End(f"the window '{name}' did not come to the front", EXIT_NOT_IN_FRONT)
    tools.pause(max(SWITCH_PAUSE_S, 2 * (shared.screen_period_s or 0)))  # the watch shall not begin with an older picture
    began = tools.parts.clock()
    touches, clock = len(heard.touches), RealClock()
    monitor = SafetyMonitor(FarmLog(), tools.parts.state_dir)
    monitor.use_clock(clock.now_ns)
    rules = WatchRules(monitor)
    hud = HudWatch(shared, _layout(), on_state=rules.on_state, beat=partial(monitor.beat, "hud-watch"),
                   on_error=partial(rules.on_watch_error, "hud-watch"))
    positions = make_positions(shared)
    if isinstance(positions, Failure):
        raise _End(positions.failure())
    keeper = FocusKeeper(
        tools.layer, hud, rules, positions,
        lambda: desk.stopping.is_set() or heard.dead is not None or len(heard.touches) > touches,  # a person ends it at once
        board_events=tools.human.board_events, clock=clock, log=lambda text, error: _say(text))
    started = hud.start()
    if not is_successful(started):
        raise _End(started.failure())
    try:
        done = keeper.bring_to_front(case.mode)
        state = hud.latest()
    finally:
        hud.stop()
    tools.pause(LATE_S)
    if len(heard.touches) > touches:
        raise _End(f"the watch for a person heard something: {heard.words()}")
    return began, None if is_successful(done) else done.failure(), state


# --- title ------------------------------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Stretch:
    """The pictures from one name to another, both included, or a whole recording."""

    folder: Path
    names: str | None = None  # "<first>-<last>"

    def __str__(self) -> str:
        return str(self.folder) if self.names is None else f"{self.folder}:{self.names}"


def _stretch(text: str) -> Stretch:
    found = STRETCH.fullmatch(text)
    return Stretch(Path(text)) if found is None else Stretch(Path(found[1]), found[2])


def _frames_of(stretch: Stretch, minimap_box: Box | None) -> Iterator[ScreenFrame]:
    """Its pictures. Raises OSError or ValueError, with a sentence for the user, before the first one when it names no
    pictures. A recording without `session.json` is one of the old form, pictures of the whole monitor (B6a 2.9)."""
    from src.farm.measure.false_alarms import _WrongUse, load_old

    if not (_recording(stretch.folder) / "session.json").is_file():
        if minimap_box is None:
            raise ValueError(f"{stretch.folder} has no session.json, so it is a recording of the old form: say with "
                             "--minimap-box where the minimap is on its pictures")
        try:
            yield from load_old(stretch.folder, minimap_box, stretch.names)
        except _WrongUse as error:
            raise ValueError(str(error)) from error
        return
    if stretch.names is None:
        yield from load_pictures(stretch.folder)
        return
    first, last = (int(name) for name in stretch.names.split("-"))
    if first > last or not {first, last} <= {header["t_ns"] for header, _ in _records(stretch.folder)}:
        raise ValueError(f"{stretch.folder}: there are no pictures {stretch.names}")
    yield from _frames(stretch.folder, lambda t_ns: first <= t_ns <= last)


def judge_titles(titles: Sequence[bool | None], active: bool) -> str | None:
    """Why the reader does not tell what these pictures show: the title bar of a game that is `active`, or is not. One
    wrong picture is no fault, because Helix acts only on two in a row."""
    if len(titles) < TITLE_PICTURES:
        return f"only {len(titles)} pictures, at least {TITLE_PICTURES} are needed"
    unread = sum(title is None for title in titles)
    if unread * 100 >= len(titles):
        return f"the title bar cannot be read on {unread} of {len(titles)} pictures"
    for number, two in enumerate(pairwise(titles), 1):
        if two == (not active, not active):
            return f"pictures {number} and {number + 1} of {len(titles)} read as {'inactive' if active else 'active'}"
    return None


def _title(active: Stretch, inactive: Stretch, minimap_box: Box | None, facts: dict[str, object]) -> None:
    faults: list[str] = []
    for name, stretch, wanted in (("active", active, True), ("inactive", inactive, False)):
        titles = _titles(_frames_of(stretch, minimap_box))
        count = {"pictures": len(titles), "active": titles.count(True), "inactive": titles.count(False),
                 "not readable": titles.count(None)}
        facts[name] = {"recording": str(stretch)} | count
        _say(f"--{name} {stretch}: {', '.join(f'{number} {what}' for what, number in count.items())}")
        why = judge_titles(titles, wanted)
        if why is not None:
            faults.append(f"--{name}: {why}")
    if faults:
        raise _End("; ".join(faults))


def _titles(frames: Iterable[ScreenFrame]) -> list[bool | None]:
    reader = _reader(_layout())
    return [reader.step(frame).title_active for frame in frames]


# --- the command ------------------------------------------------------------------------------------------------------


def _point(text: str) -> tuple[int, int]:
    x, y = text.split(",")
    return int(x), int(y)


def _box(text: str) -> Box:
    x1, y1, x2, y2 = (int(number) for number in text.split(","))
    if not (0 <= x1 < x2 and 0 <= y1 < y2):
        raise ValueError(text)
    return x1, y1, x2, y2


def _arguments(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.focus_check", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    link_loss = commands.add_parser("link-loss", help="listens through the probe link_loss_hold and reads its report")
    link_loss.add_argument("--report", type=Path, required=True, help="where the probe WILL write it")
    windows = commands.add_parser("windows", help="Alt+Tab, and that the board is no person; about 15 minutes; SENDS KEYS")
    windows.add_argument("--person", action="store_true", help="only the part for a person at the PC; SENDS KEYS")
    windows.add_argument("--second-monitor", type=_point, default=SECOND_MONITOR, metavar="X,Y",
                         help=f"its top left corner (default {SECOND_MONITOR[0]},{SECOND_MONITOR[1]})")
    focus = commands.add_parser("pass", help="brings a stand-in for the game to the front; about 12 minutes; SENDS KEYS")
    focus.add_argument("--pictures", type=_recorded, required=True, metavar="FOLDER", dest="game",
                       help="a recording of `python -m src.farm.measure.record_game`")
    focus.add_argument("--second-monitor", type=_point, default=SECOND_MONITOR, metavar="X,Y",
                       help="the top left corner of the game's monitor, the one the capture looks at")
    title = commands.add_parser("title", help="tells the game's active title bar from its inactive one, on recordings")
    title.add_argument("--active", type=_stretch, required=True, metavar="FOLDER[:FIRST-LAST]",
                       help="pictures of the game while it had the keyboard")
    title.add_argument("--inactive", type=_stretch, required=True, metavar="FOLDER[:FIRST-LAST]",
                       help="pictures of the game while another program had the keyboard")
    title.add_argument("--minimap-box", type=_box, metavar="X1,Y1,X2,Y2",
                       help="where the minimap is on the pictures of a recording of the old form (PNG files)")
    args = parser.parse_args(argv)
    if args.command == "title":
        for stretch in (args.active, args.inactive):
            try:
                if next(_frames_of(stretch, args.minimap_box), None) is None:
                    title.error(f"{stretch}: there are no pictures")
            except (OSError, ValueError) as error:
                title.error(str(error))
    return args


def main(argv: Sequence[str] | None = None, parts: Parts | None = None) -> int:
    args = _arguments(argv)  # wrong use ends here with 2 and changes nothing
    parts = parts or Parts()
    if args.command == "link-loss":
        return _prove("link_loss", "link_loss", parts, partial(_link_loss, args.report, parts))
    if args.command == "pass":
        return _prove("m2", "pass", parts, lambda facts: _with_keys(
            parts, facts, lambda tools: _pass(args.game, args.second_monitor, tools, facts), idle=False))
    if args.command == "title":
        return _prove("m2", "title", parts, partial(_title, args.active, args.inactive, args.minimap_box))
    if args.person:
        return _prove("m1", "person", parts,
                      lambda facts: _with_keys(parts, facts, lambda tools: _person(tools, facts), idle=False))
    return _prove("m1", "windows", parts, lambda facts: _with_keys(
        parts, facts, lambda tools: _windows(args.second_monitor, tools, facts), idle=True))


if __name__ == "__main__":
    sys.exit(main())
