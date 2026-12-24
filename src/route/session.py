"""The walk's run driver (route-tab spec 5.6): `RunSession.run()` is the body `walk.main` had, behind seams.

`python -m src.route.walk` (walk.py, argument parsing and the seams) and the app's Route tab both run a `RunSession`.
`run()` loads the route, starts the capture when it was given one, checks the first frame and the character, connects
the link, builds the walker and the stop control (F12, Ctrl+C, the `--minutes` timer), writes the run files, counts
down, records the minimap, then runs the walker. One `finally` does the cleanup in the plan's order (timer,
release_all, the repair after a lost link, recorder, watcher, stop.json, step log, leg log, link.close, stop control
close); a failing step prints `cleanup failed: <step>: ...` and never changes the exit code. Exit codes are walk.py's.

What a run says about its map (OUTLINE spec 3 and 5), as ordinary lines, never beside "Running." (H160): before the
countdown, how many points were added to an outlined map and which places without an answer it takes as gaps
(`start_lines`; no line for a map with neither), then, marked as an error, each floor that the first minimap picture
shows 3 px or more off the map's line (`height_lines`; the run goes on); as the very last cleanup step, after the link is
closed, one line per floor on which `legs.jsonl` shows her mostly 3 px or more above or below the map's line
(`standing_hints`; only a run that had a leg log, and no line when the file cannot be read).

Watching for other players (Feature D plan Task 6; PD194-D2 and PD194-D3 made provisionally): with a `make_watcher`
(walk.py passes `src.watch.watcher.Watcher`; the simulator and `tools/route_tab_sim.py` pass none) the
watcher is built and started right after the recorder thread, and closed by the cleanup step `watch` right after
`record` (no step when building it raised: there is no watcher to close). Its "joined" and "left" reach `_on_players` on
the watcher's thread: a console line (two on "joined"), a `players` event and a `players.jsonl` line (`PLAYERS_FILE`, not in
`OUT_FILES`: written only on a detection). Every watcher failure, a build or start exception included, reaches
`_on_watch_error`: one line and a `warning` event, as the recorder's failure does; it never raises.
A "joined" ends the walk (H164, which amends H109): before it reports anything, `_on_players` asks for a stop with source
`OTHER_PLAYER` through `stop()`, the path of F12 and the tab's Stop, so the stop control's worker stops the walker and
lets the keys go; the watcher's thread never calls the link. The run ends with `stop.json` reason `other_player`, exit
15. The first stop asked for keeps its source: F12 before the "joined" ends the run `stopped`, exit 0. The walker's own
ends (`link_down`, `off_map`, `bad_minimap`, `max_laps`) win over it; it wins over `unreached`, as a user's stop does. A
watcher that cannot watch does not end the walk (H195).

Rulings this builds on top of the plan text:
- B19-D1 (lost character), amended by H153: every leg has a `LEG_TIMEOUT_S` (20 s since H153; 60 s before) timeout,
  written into `session.json`. A leg that times out with no move ends the run: the leg-log wrapper `_LostLegSink`
  calls `trigger("off_graph")` when the leg counted an off-graph position (the walker's `off_graph` counter also
  counts "no path to the target", `plan_move` in planner.py), else `trigger("no_position")` (only misses, or no new
  frame at all), and then calls `walker.stop_now()` itself on the walker thread, so no move follows the lost leg
  (`trigger` only sets an event, runtime.py:90-98): the walker's retry of that stop ends `stopped` at once, before any
  read or key. `stop.json` reason is that source and the exit is 10, also when the lost leg was the last leg of the
  last lap (that lap then has no record in `laps.jsonl`, and `legs.jsonl` ends with the retry's `stopped` record).
  With the bad-picture rule on (H152, `WalkerConfig.bad_picture=BAD_PICTURE_STOP_S`) a leg can no longer end lost
  `no_position`: a timed-out leg with no move and no off-graph count has only bad reads (every good read sends a move,
  ends the leg reached or counts off-graph, walker.py `_pass`), and 10 s of those in a row end the run first, with the
  walker's one end line, `stop.json` reason `bad_minimap` and exit 12 (the session adds none); `off_graph` stays, and
  `no_position` stays in `_LostLegSink` as a guard no RunSession reaches (the simulator has no lost-leg sink).
- H153 (failed legs; LEG237-D1 = A, LEG237-D2 = A): a leg that sent moves and then timed out is retried at the same
  stop (`WalkerConfig.failed_legs_stop=FAILED_LEGS_STOP`, the walker's rule); a leg that reaches its stop starts the
  count again, so a stop is tried at most 3 times. The third failed leg in a row ends the run with the walker's one end
  line, reason `unreached`, `stop.json` reason `unreached` and exit 13 (the session adds no line); `stop.json` then has
  `stop`, the number of that stop counted from 1 (DES-B2b 2.1, every run), and `session.json` records
  `failed_legs_stop`. A user's stop (F12, Ctrl+C, the `--minutes` timer, the tab's Stop, a click on the app)
  that lands after the walker's last stop-flag check on that third leg wins: `stop.json` reason `stopped`, exit 0
  (the end line has already printed).
- Off the map (QB213, QB215): a walker that ends `off_map` (the character stood still, 0.5 s, more than 6 px from every
  platform of the map) makes `stop.json` reason `off_map` and exit 10. The walker has already printed its one line, so
  the session adds none; the Route tab keeps its exit-10 text.
- Helix's screen capture (H156, Hong's orch230-1 = B: "Restart the capture by itself and carry on, as you suggested;
  say it and stop only if restarting keeps failing"; CAPRST241-D1, D3, D4, D7, D8). The capture thread restarts itself
  when it breaks (src/vision/CLAUDE.md, the restart bullet). The run learns of it through the position source's
  `on_capture` (position.py), which `_on_capture` turns into lines on the walker's thread: one error line each time the
  capture stops working (with its error) and one line each time it works again. They are console lines only: the
  one `warning` event CAPRST241-D3 posted when the capture first worked again is gone (Hong's orch230-3 = B, H160:
  only the warnings that mean the bot is not doing its job stay beside "Running"). A run that starts with the capture
  down says so the same way. The capture never stops the run (D4): while it is down no new picture comes and the
  walker sends no key, and the walker's 10 s rule (H152) is the only stop. When that rule ends the run (`stop.json`
  reason `bad_minimap` after the end mapping) while the capture is down as the walker's source last saw it, the
  session adds one error line after the walker's end line and records `stop.json` reason `capture_broken` with the
  capture's `error` text, exit 12 (D1 = A); the walker's leg outcome and `RunSummary.reason` stay `bad_minimap`. After
  the capture gave up (its tries ran out), `run()` refuses to start right after the first-frame wait (which ends early
  then): exit 3 with `runtime.CAPTURE_GAVE_UP_TEXT` (D7), before connect.
- The minimap's size (CAPRST241-D2 = A, Hong's orch241-2): a picture of another size than the run's first is a bad read
  (position.py, `size_changed`). When the 10 s rule ends the run while the source still holds a size change (and the
  capture is up), the session adds one error line naming both sizes after the walker's end line, and `stop.json` keeps
  reason `bad_minimap` with an `error` text naming both sizes (exit 12).
- The warnings beside "Running" (Hong's orch230-3 = B, "Show only warnings that mean the bot is not doing its job";
  H160): `_warn(kind, text)` posts a `warning` event at most once per kind per run, and only from the `running` event on
  (the tab rewrites its whole line at `running`, which would wipe an earlier one). A warning asked for before that is
  dropped and does not use up its kind. The kinds: `stuck`, which `_LostLegSink` asks for when a leg that sent moves
  ran out of `LEG_TIMEOUT_S`, and the link's `refused` and `missed` (STATUS261-T2b): for the length of `run()`
  (installed before connect, removed after the cleanup's last step) `_LinkWarnings` sits on the `src.input.link` logger
  at level WARNING, writes every link warning as one `Bluetooth: ...` console line and asks `_warn` for a record that
  `link.py` tagged `refused` or `missed` (`link.WARNING_KIND`: a REJECTED PLAY or RELEASE_ALL, a missed ACCEPTED or
  DONE, a DONE with a status it cannot use, a keepalive soft miss). A record tagged `quiet` (the PONG log is full,
  harmless) gets no line and no warning (STATUS263-R-D1). The recorder's "Recording stopped" warning does not go
  through `_warn`.
- B19-D2 (re-run into a used --out): the CLI refuses with exit 2, before capture starts or any file is written, when
  `--out` is an existing file or holds any of `OUT_FILES`'s eight names (`check_out`).

Where the plan is silent:
- `make_positions` returns the position source, or a `Failure` (exit 5) when the character icon does not load.
- Without a seed one is drawn from the OS (`secrets.randbits(64)`) and written into `session.json`; the timing and
  planner generators are `SeedSequence(seed).spawn(2)`.
- A leg log that cannot be opened (a permission error, say) returns 2, like the other bad-`--out` cases.
- `session.json` also holds the class, `laps`, `minutes`, `record` (always true: every walk records, H62), the
  walker's leg timeout, the failed legs that stop the run (`failed_legs_stop`, H153), the bad-picture stop seconds
  (`bad_minimap_stop_s`) and `count_party` (the watcher's `count_party`, PD194-D1, H124: a party dot counts).
- Every walk writes `map.csv` (a byte copy of the map), `map_used.csv` (every node of the run's graph, the added
  ones of an outlined map last), `minimap.png` (the first frame it waited for) and
  `steps.jsonl` (the step log, the walker's observer) once the stop control has started (spec 5.9 step 1).
- A step-1 failure prints one line (`step log unavailable: ...; walking without the route view`) and walks on with
  no step log; the files that did write stay (RV3-D2 A, A1).
- In the step log's `end` line, `code` is null when an exception leaves `run()`.

The class and its moves (DES-B10): `RunSettings.character` is a key of `CLASS_TABLE`, and `RunSession(..., moves=)` takes
what this character can do (None: the first row of its class); `_load_route` gets the moves only when they are given,
because the tests replace it by two-argument functions. Right after the route has loaded, `leg_check.check_legs` asks
the planner for every leg of the rotation, the one from the last stop back to the first included. A leg without a way
refuses the run before the position source, the extras, the capture, the link and any key: one `error: ...` line per
such leg (it names the class and both stops), `stop.json` reason `no_way` with the first line's text under `error`,
exit 5. A route that does not load is exit 5 with no stop.json, as before.

Every line the session prints goes through its `log` keyword (route tab H71, RDO110-D3 A): the default,
`_print_line`, prints it as walk always has (an error line on stderr, the rest on stdout), so the CLI is unchanged; the
Route tab passes its own, which queues the line for the app's message list. The components below the session (runtime's
`run_cleanup` and stop control, the walker, the step log) get `_error_line`, the same `log` with the error flag set,
through their own `log` keyword (RT-8c piece 4b, ruling orch 111).

Feature C's seam (plan C20 piece a, contract R11; ruling RUNE221-PLAN-D1 = A): `RunSession(..., extras=)` takes one
optional `RunExtras`, which the rune run's CLI passes and the Route tab does not. With `extras=None`, `run()` does
exactly what it did before the seam: no extras call, the same files, lines and exit codes. With extras, `run()` calls
`prepare()` once the position source is made (a `Failure`: `error: <text>`, exit 5, before capture and the link),
`open(out)` right after the leg log opened (a `Failure`: exit 2), passes `between_legs` as the walker config's hook,
calls `attach(RunParts(...))` right after the walker is built (the walker's own generator, config and frame waiter,
and the map agent's `node_map` and `buildPathGraphFor`, H157), merges `session_keys()` into `session.json`, calls
`before_countdown()` before the "Focus the game window" line, `after_walk()` right after `walker.run()` returns or
raises, and `end_reason(summary)` in the exit mapping (`link_down` 1, `no_route` 14 (H157, ruling RDEST242-D1 = A),
`bad_minimap` 12, a lost source or `off_map` 10). The cleanup adds the `cleanup("after_keys")` steps right after
release_all and the `cleanup("after_logs")` steps right after the leg log, and `stop.json` merges `stop_keys()`.
`_on_stop` calls `extras.on_stop()` first, every time it runs. A raise in `on_stop` or `cleanup` is one error line
(`on_stop failed: extras: ...`, `cleanup failed: extras: ...`) and the run goes on, so the walker is still stopped
and the cleanup still runs. `src/route` imports nothing from `src.rune_solver`: the seam's types are `src.route`'s.

The farm run (DES-B2b 2.1; `src/route` imports nothing from `src.farm` either). The last seven members of `RunExtras`
are for it, and two keywords of `RunSession`, both off by default. A rune run's seven change nothing; without extras
`_NoFarm` has them, which changes nothing either.
- `ready()` runs after the countdown and before `may_walk`, when nothing has asked for a stop: a `StopReport` as its
  `Failure` ends the run with that code and reason. A stop that came meanwhile wins over the refusal: the check may
  have failed because of it.
- `stop_report(source)` is asked first wherever a stop becomes an exit code (the countdown's end, after `ready()`, after
  the walk): its report wins over every other end, a crash included (whose text stays under `error`). The source is
  read once, after `after_walk()`, so a cause that comes later cannot change the code. `stop.json` gets the report's
  `detail`, the console the same sentence as an error line, and the `ended` event the report as `data`.
- `body()` may give a callable that runs in place of `walker.run()` (reason `plan_done` when it returns with no stop).
  The walker is not handed over then: `stop_now` would start a guard thread that ends only with `walker.run()`.
- `ended(code, reason, source)` is called once when `prepare()` succeeded, after `link.close` (no key can reach the game
  any more) and before `stop.close` (Ctrl+C is still caught), and before the `ended` event.
- `gate_sends`: `InputLayer` asks `_ending()` before each send, so an action still in its reaction wait sends nothing
  once a stop has been asked for, and `_FirstRelease` keeps the first release after the stop that the board confirmed
  (`RunParts.trigger` and `.released`).
- `use_stimulus=False` leaves out the reaction wait, which `InputLayer` waits on the real clock (the simulator).
"""

import contextlib
import functools
import hashlib
import io
import json
import logging
import math
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable, Collection, Hashable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.classes import CharacterClass
from src.classes.moves import MoveSet
from src.classes.table import CLASS_TABLE, class_data_of
from src.controller.controller import BuildOutcome, MapleAgent
from src.controller.map_format import MAP_USED, write_used_map
from src.controller.node import Node
from src.controller.outline import Completion
from src.controller.path_graph import PathGraph
from src.controller.rope_file import RopeMark, read_ropes, rope_file_for
from src.input.input_layer import InputError, InputLayer, Link
from src.input.link import MISSED, QUIET, REFUSED, WARNING_KIND, BleLink, SendReport
from src.input.link_repair import LinkRepair, lift_after_link_loss
from src.input.protocol import Key, MoveKeys, Step, key_name
from src.input.timing import TimingModel
from src.route import runtime
from src.route.bad_picture import BAD_PICTURE_STOP_S
from src.route.harness.record_minimap import INDEX_NAME, record, shared_frames
from src.route.leg_check import check_legs
from src.route.outline_notes import drawn_platforms, fill_numbers, height_lines, refusal_lines, standing_hints, start_lines
from src.route.leg_log import LAPS_FILE, LEGS_FILE, JsonlLegLog, LapRecord, LegOutcome, LegRecord, LegSink
from src.route.params import params_for, params_of, vertical_reach_px
from src.route.position import MinimapPositionSource
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.step_log import MAP_COPY, SNAPSHOT, STEPS_FILE, RunHeader, StepLog
from src.route.walker import (
    BetweenLegs,
    BetweenMoves,
    Clock,
    FrameWaiter,
    HookDid,
    LapStep,
    PositionSource,
    RealClock,
    RouteWalker,
    RunSummary,
    WalkerConfig,
)
from src.watch.dots import Dot
from src.watch.presence import JOIN_S, PresenceEvent

_REPO = Path(__file__).resolve().parents[2]
RUN_ROOT = _REPO / "data" / "route"
# The keys and types for the callers that list them; a copy made at import, so `_run` reads CLASS_TABLE itself
CLASSES: dict[str, type[CharacterClass]] = {key: data.character for key, data in CLASS_TABLE.items()}
LEG_TIMEOUT_S = 20.0      # H153 (B19-D1's 60 s before); the simulator's is `sim/recovery.py`'s `_LEG_TIMEOUT_S`
FAILED_LEGS_STOP = 3      # H153: failed legs in a row that end the run (`WalkerConfig.failed_legs_stop`)
FIRST_FRAME_S = 30.0
RECORD_FPS = 10.0
RECORD_JOIN_S = 2.0
DISK_CHECK_FRAMES = 600
START_FREE_BYTES = 5 * 2**29     # 2.5 GB, spec 5.4 check 6: 4 h at RECORD_GB_PER_HOUR (2.4 GB) up to 0.5 GB (choice 15)
RECORD_FLOOR_BYTES = 3 * 2**29   # 1.5 GB, spec 5.6: 2 h at RECORD_GB_PER_HOUR (1.2 GB) up to 0.5 GB (choice 15)
RECORD_GB_PER_HOUR = 0.6         # spec 5.2's Recording line: H-1's 10 minutes, 0.558 GB per hour, to one decimal (RT-13)
_SESSION = "session.json"
_STOP = "stop.json"
_FRAMES = "frames"
# Every file a run writes into its folder, in the order the B19-D2 check reports the first one found (RV-9's step log,
# map copy and snapshot after the old ones, so the message for an old run folder is unchanged). `map_used.csv` is not
# listed: no run leaves it in a folder without the files above.
OUT_FILES = (_SESSION, _STOP, LEGS_FILE, LAPS_FILE, f"{_FRAMES}/{INDEX_NAME}", STEPS_FILE, MAP_COPY, SNAPSHOT)
_LOST_SOURCES = frozenset({"off_graph", "no_position"})
# One line per "joined" or "left" (PD194-D3). Not in OUT_FILES: it is written only on a detection, and a folder holding
# only this file is not a run's.
PLAYERS_FILE = "players.jsonl"
OTHER_PLAYER = "other_player"  # H164: the stop a "joined" asks for; its trigger source and stop.json's reason
NO_WAY = "no_way"  # stop.json's reason for a map with a leg that the class has no way for (DES-B10); exit 5
# the console line after "joined"'s own; it states the rule, so it is also true when the walk had already ended (H208)
OTHER_PLAYER_STOP_LINE = "Helix ends the walk when another player is on this map, and lets go of the keys."
_LINK_LOG = logging.getLogger("src.input.link")  # link.py's logger, by its name (the harness tools use it too)
# The words of the warning beside "Running" for a leg that sent moves and ran out of its time (H160, wording W2 of
# STATUS261). Past tense: the line stays after the character recovers. The kind is the key of `RunSession._warn`.
STUCK = "stuck"
STUCK_WARNING = f"The character did not reach a stop in {LEG_TIMEOUT_S:g} s and tried the same stop again."
# The link's two kinds (the tag on its records, `link.WARNING_KIND`) and their words beside "Running" (H160, wordings W3
# and W4 of STATUS261; W3 is the example Hong read in the question).
REFUSED_WARNING = "The board refused a key press."
MISSED_WARNING = "The Bluetooth link missed an answer from the board."
# Every WARNING (or worse) record of the link gets one console line: "Bluetooth: <sentence> (<the record's text>)",
# except one tagged `QUIET` (the PONG log is full), which gets none (STATUS263-R-D1).
_LINK_SENTENCES = {REFUSED: "the board refused a key press", MISSED: "the link missed an answer from the board"}
_LINK_OTHER = "the link reported a problem"
_LINK_WARNINGS = {REFUSED: REFUSED_WARNING, MISSED: MISSED_WARNING}
_KEY_WORDS = {Key.LEFT: "left arrow", Key.RIGHT: "right arrow", Key.UP: "up arrow", Key.DOWN: "down arrow",
              Key.ALT: "left Alt", Key.CTRL: "left Ctrl", Key.SHIFT: "left Shift"}  # of the PC's keyboard, for Hong
# `_keys_left`'s words around the keys; it ends a `detail`, and the app takes it off again (`src/gui/run_texts.py`)
KEYS_LEFT = "These keys may still be down for Windows: "
PRESS_KEYS = "Press and release each of them once on this PC's own keyboard."


def _key_words(keys: Sequence[Key]) -> str:
    return ", ".join(_KEY_WORDS.get(key) or key_name(key) for key in keys)


def size_change_error(was: tuple[int, int], now: tuple[int, int]) -> str:
    """The `error` text of stop.json for a run that ended because the minimap picture changed size (CAPRST241-D2). The
    Route tab reads both sizes back out of it (`run_texts.endedText`, STATUS262-T1), so the two share this one wording."""
    return ("the minimap picture changed size during the run: "
            f"it was {was[0]}x{was[1]} pixels, it is now {now[0]}x{now[1]}")


def _user_stopped(source: str | None) -> bool:
    """True when the stop control holds a stop that is not the lost-leg sink's own: F12, Ctrl+C, the timer, a cancel,
    another player seen (`OTHER_PLAYER`, which the end mapping has already dealt with when it asks this)."""
    return source is not None and source not in _LOST_SOURCES


def _capture_gave_up(shared: "FrameHolder") -> bool:
    """The capture's tries ran out (`capture_gave_up`, written by `LostTracker` under the lock; a holder without the
    field has a working capture). CAPRST241-D7."""
    with shared.minimap_frame_lock:
        return bool(getattr(shared, "capture_gave_up", False))


class RunLink(Link, Protocol):
    """What `run()` needs of a link: `InputLayer`'s two methods (`Link`) plus connect and close (`BleLink`)."""

    def connect(self, timeout_s: float = 30.0) -> Result[object, str]: ...

    def close(self) -> None: ...


class FrameHolder(Protocol):
    """`runtime.SharedFrame` and the app's `SharedInfo` match. Read-only members, so a narrower holder still matches."""

    @property
    def minimap_frame_lock(self) -> threading.Lock: ...

    @property
    def minimap_frame(self) -> object: ...

    @property
    def minimap_frame_ns(self) -> int | None: ...


class MakeStop(Protocol):
    """How `run()` builds its stop control: `runtime.StopControl` matches; `log` is the session's error line."""

    def __call__(self, on_stop: Callable[[], None], *, log: Callable[[str], None]) -> runtime.StopControl: ...


class WatcherLike(Protocol):
    """What `run()` needs of a watcher: `src.watch.watcher.Watcher` matches (its `close` has a defaulted `join_s`)."""

    def start(self) -> None: ...

    def close(self) -> None: ...


class MakeWatcher(Protocol):
    """How `run()` builds its watcher (Feature D plan Task 6): the class `Watcher` matches; walk.py passes it."""

    def __call__(self, shared: object, *, on_event: Callable[[PresenceEvent], None],
                 on_error: Callable[[str, bool], None], count_party: bool) -> WatcherLike: ...


@dataclass(frozen=True)
class RunParts:
    """What `run()` hands `RunExtras.attach` once the walker exists (R11, C20 piece a): the run's own objects, not
    copies. `rng`, `config` and `wait_frame` are the ones the walker was built with (H157: a rune trip walks with them,
    R9b's `TripMap`); `node_map` and `build_path_graph` are the map agent's (`_load_route`)."""

    rg: RouteGraph
    ropes: RopeZones
    node_map: Mapping[Hashable, Node]                           # the map's nodes in the map's order (the agent's)
    build_path_graph: Callable[[dict], Result[PathGraph, str]]  # MapleAgent.buildPathGraphFor, the one PathGraph maker
    rng: np.random.Generator                                    # the walker's planner generator
    config: WalkerConfig
    wait_frame: FrameWaiter | None                              # the frame waiter the walker got, or None
    walker: RouteWalker
    layer: InputLayer
    positions: PositionSource
    clock: Clock
    shared: FrameHolder
    log: Callable[[str, bool], None]                            # the session's log: (text, error)
    # the stop asked for, `(perf_counter_ns, source)`, as it is when called; any thread
    trigger: Callable[[], tuple[int | None, str | None]] = lambda: (None, None)
    # the board's answer from which on all keys were up after that stop: the first release it confirmed, or the last tap of
    # the repair after a lost link; None before it, and without `gate_sends`
    released: Callable[[], SendReport | None] = lambda: None
    # which keys a person has to press once, because the link broke and the repair could not lift them; "" for none
    keys_left: Callable[[], str] = lambda: ""


@dataclass(frozen=True)
class StopReport:
    """Why the extras ended the run: `code` is the exit code, `reason` goes into stop.json, `detail` is the sentence for
    the user (H151)."""

    code: int
    reason: str
    detail: str


class RunExtras(Protocol):
    """Feature C's seam in `run()` (R11, C20 piece a). Every method is called on `run()`'s thread, `between_legs` too
    (the walker runs inline in `run()`), except `on_stop` (the stop control's, or any thread that stops the run)."""

    def prepare(self) -> Result[None, str]:
        """After the position source is made, before capture: a `Failure` is `error: <text>` and exit 5."""
        ...

    def open(self, out: Path) -> Result[None, str]:
        """Right after the leg log opened: a `Failure` is `error: <text>` and exit 2."""
        ...

    def between_legs(self, ev: BetweenLegs) -> None:
        """Passed as `WalkerConfig.between_legs` (C19, R10); runs on the walker's thread."""
        ...

    def attach(self, parts: RunParts) -> None:
        """Right after `RouteWalker(...)` is built, before the stop control."""
        ...

    def on_stop(self) -> None:
        """First thing in `_on_stop`, every time it runs; must be idempotent and return at once. A raise is logged and
        the walker is still stopped."""
        ...

    def session_keys(self) -> dict:
        """Merged into `session.json` after the walk's own keys (no key may repeat one of them)."""
        ...

    def before_countdown(self) -> None:
        """After `session.json`, before the "Focus the game window" line."""
        ...

    def after_walk(self) -> None:
        """Right after `walker.run()` returns or raises."""
        ...

    def end_reason(self, summary: RunSummary) -> str | None:
        """`"link_down"`, `"no_route"`, `"bad_minimap"`, a lost source (`"off_graph"`, `"no_position"`, `"off_map"`) or
        None; read by the exit mapping when the walk returned a summary."""
        ...

    def stop_keys(self) -> dict:
        """Merged into `stop.json` by the cleanup's stop.json step. Also called on extras that were never prepared (a map
        the class cannot walk ends the run before `prepare`); it must not raise, or `stop.json` is lost."""
        ...

    def cleanup(self, phase: Literal["after_keys", "after_logs"]) -> list[tuple[str, Callable[[], object]]]:
        """Steps for `run_cleanup`: the `"after_keys"` ones go right after release_all, the `"after_logs"` ones right
        after the leg log. A raise is logged and adds no steps. Also called on extras that were never prepared."""
        ...

    # The farm run's seven members (DES-B2b 2.1); a rune run's change nothing, and a plain walk has `_NoFarm`'s.

    def move_keys(self) -> MoveKeys:
        """The keys of this class's moves; asked when the `InputLayer` is built."""
        ...

    @property
    def between_moves(self) -> Callable[[BetweenMoves], HookDid] | None:
        """`WalkerConfig.between_moves`; read once, when the config is built."""
        ...

    @property
    def next_rotation(self) -> Callable[[BetweenLegs], LapStep] | None:
        """`WalkerConfig.next_rotation`; read once, when the config is built."""
        ...

    def ready(self) -> Result[None, StopReport]:
        """After the countdown, before `may_walk`; not called once a stop has been asked for. It may send keys. A stop
        meanwhile releases no key by itself (no walker has been handed over): from `on_stop()` until this returns the
        extras repeat `layer.release_all()`, and this returns soon."""
        ...

    def body(self) -> Callable[[], None] | None:
        """What runs in place of `walker.run()` (a measurement plan), or None for the walk. The callable also runs when a
        stop came after the countdown's last check. As in `ready()`, the extras release the keys after a stop, until it
        has returned."""
        ...

    def stop_report(self, trigger_source: str | None) -> StopReport | None:
        """The report of the stop with this source, or None for a source that is not the extras' own."""
        ...

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        """Once, when `prepare` had succeeded: after `link.close`, before `stop.close`. The reason and source are those
        of stop.json; the reason is None when the run ended without one, and `(7, None, source)` means an exception
        left `run()`."""
        ...


class _NoFarm:
    """`RunExtras`' last seven members for a run without extras: each changes nothing."""

    between_moves = None
    next_rotation = None

    def move_keys(self) -> MoveKeys:
        return MoveKeys()

    def ready(self) -> Result[None, StopReport]:
        return Success(None)

    def body(self) -> Callable[[], None] | None:
        return None

    def stop_report(self, trigger_source: str | None) -> StopReport | None:
        return None

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        pass


def _with(detail: str, more: str) -> str:
    return f"{detail} {more}" if detail else more


class _FirstRelease:
    """The `Link` between a gated run's `InputLayer` and its link: it hands everything on and keeps the first release
    sent after the stop that worked (DES-B2b 2.1). Nothing in it can hold up, change or lose a release: before the link's
    call stands only `ending`, which waits for nothing; the lock is taken after the link has answered, for one
    comparison. `play` runs on `run()`'s thread, `release_all` on any."""

    def __init__(self, link: Link, ending: Callable[[], bool]) -> None:
        self._link = link
        self._ending = ending
        self._lock = threading.Lock()
        self._first: SendReport | None = None

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
        return self._link.play(steps)

    def release_all(self) -> Result[SendReport, InputError]:
        counts = self._ending()  # asked before the call: a release sent before the stop does not count
        answer = self._link.release_all()
        if counts:
            with contextlib.suppress(Exception):
                self._keep(answer)
        return answer

    def first(self) -> SendReport | None:
        with self._lock:
            return self._first

    def _keep(self, answer: Result[SendReport, InputError]) -> None:
        if not is_successful(answer):
            return
        report = answer.unwrap()
        with self._lock:
            if self._first is None or report.done_ns < self._first.done_ns:
                self._first = report


@dataclass(frozen=True)
class RunSettings:
    map_csv: Path
    character: str              # a key of CLASSES; written to session.json and RunHeader
    laps: int | None
    minutes: float | None
    countdown_s: float
    seed: int | None            # None: drawn from the OS, written to session.json
    out: Path
    count_party: bool = True    # PD194-D1, H124: a party member's dot counts as another player (the Route tab's box)


@dataclass(frozen=True)
class RunEvent:
    kind: Literal["status", "countdown", "running", "warning", "ended", "players", "farm", "rune"]
    text: str  # for "players": "" when nobody is there, else "Another player is on this map (since HH:MM:SS)."
    seconds_left: int | None = None
    code: int | None = None
    # what a "farm" or "rune" event of the farm run's extras carries; for "ended" the `StopReport` that ended the run
    data: object | None = None


def new_out() -> Path:
    return RUN_ROOT / datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")


def check_out(out: Path) -> Result[None, str]:
    """B19-D2: refuse an --out that is a file or already holds one of the run's files."""
    return runtime.check_out(out, OUT_FILES)


def free_bytes(path: Path) -> int:
    """Free bytes on the drive of the nearest existing ancestor of `path` (the folder may not exist yet)."""
    probe = path
    while not probe.exists() and probe.parent != probe:
        probe = probe.parent
    return shutil.disk_usage(probe).free


def drive_name(path: Path) -> str:
    """`path.resolve().anchor` without the slash: "C:" for C:\\... and for a relative path (its own anchor is "")."""
    return path.resolve().anchor.rstrip("\\/")


def _print_line(text: str, error: bool) -> None:
    """`RunSession`'s default `log`: one line, on stderr when `error`, else on stdout (walk's output as before)."""
    print(text, file=sys.stderr if error else sys.stdout)


def _wall_now() -> datetime:
    """The wall clock of a players report: `players.jsonl`'s `wall_utc` and the lines' HH:MM:SS (the tests patch it)."""
    return datetime.now(UTC)


def _joined_line(dots: Sequence[Dot], clock: str) -> str:
    """The console line of a "joined" (spec "What Hong sees"): the counted dots per class, a lower bound."""
    counts = Counter(dot.cls for dot in dots)
    seen = ", ".join(f"{n} {cls}" for cls, n in sorted(counts.items()))
    return f"Another player is on this map: {seen}, seen for {JOIN_S:g} s ({clock})."


class _LostLegSink:
    """Passes every record to `inner`. A leg that timed out with no move ends the run (B19-D1): after the record is
    written it triggers the stop control with `off_graph` or `no_position` and calls `walker.stop_now()` itself. A leg
    that timed out after it sent moves is a failed leg the walker tries again (H153): it asks `warn` for the `stuck`
    warning (`RunSession._warn` keeps it to one per run and to the time after `running`). `last_leg` is the lap and leg
    of the last record, whatever its outcome (for stop.json's `stop`)."""

    def __init__(self, inner: LegSink, log: Callable[[str, bool], None] = _print_line,
                 warn: Callable[[str, str], None] | None = None) -> None:
        self._inner = inner
        self._log = log
        self._warn = warn
        self._trigger: Callable[[str], None] | None = None
        self._stop_now: Callable[[], None] | None = None
        self.last_leg: tuple[int, int] | None = None

    def arm(self, trigger: Callable[[str], None], stop_now: Callable[[], None]) -> None:
        """`trigger` is the stop control's `trigger`, `stop_now` the walker's; set once both exist."""
        self._trigger = trigger
        self._stop_now = stop_now

    def write_leg(self, rec: LegRecord) -> Result[None, str]:
        self.last_leg = (rec.lap, rec.leg)
        written = self._inner.write_leg(rec)
        if rec.outcome == LegOutcome.TIMED_OUT and not rec.moves:
            source = "off_graph" if rec.off_graph else "no_position"
            self._log(f"character lost: a leg timed out after {LEG_TIMEOUT_S:g} s with no move ({source}); "
                      "ending the run", True)
            if self._trigger is not None:
                self._trigger(source)
            if self._stop_now is not None:
                self._stop_now()  # on this (the walker's) thread, before the walker starts the next leg
        elif rec.outcome == LegOutcome.TIMED_OUT and self._warn is not None:  # it sent moves: a failed leg (H153)
            self._warn(STUCK, STUCK_WARNING)
        return written

    def write_lap(self, rec: LapRecord) -> Result[None, str]:
        return self._inner.write_lap(rec)


class _LinkWarnings(logging.Handler):
    """The link's warnings for one run (H160, STATUS261-T2b): installed on the `src.input.link` logger for the length
    of `RunSession.run()`, at level WARNING (the logger's own level is left alone: the harness tools set it). Each
    record is one console line through the session's `log`, as an error; a record tagged `refused` or `missed`
    (`link.WARNING_KIND`) also asks `RunSession._warn` for its warning beside "Running", and one tagged `quiet` gets
    no line and no warning (STATUS263-R-D1). It runs on the link's thread, only when the link logs a warning; `log`
    and `on_event` are queue puts in the app. With this handler on the logger, Python's last-resort handler no longer
    prints the record to the terminal, so the CLI shows each line once."""

    def __init__(self, log: Callable[[str, bool], None], warn: Callable[[str, str], None]) -> None:
        super().__init__()
        self.setLevel(logging.WARNING)
        self._line = log
        self._warn = warn

    def emit(self, record: logging.LogRecord) -> None:
        try:
            kind = str(getattr(record, WARNING_KIND, ""))
            if kind == QUIET:
                return
            self._line(f"Bluetooth: {_LINK_SENTENCES.get(kind, _LINK_OTHER)} ({record.getMessage()})", True)
            if kind in _LINK_WARNINGS:
                self._warn(kind, _LINK_WARNINGS[kind])
        except Exception:  # noqa: BLE001 - never into the link's loop (logging's own rule for a handler)
            self.handleError(record)


class _Route(tuple[RouteGraph, tuple, RopeZones]):
    """What `_load_route` gives: it unpacks as `(rg, rotation, ropes)`, as every caller outside `run()` reads it, and
    also holds the map agent's `node_map` and `buildPathGraphFor` for `RunParts` (H157; plan C20, amendment (1))."""

    node_map: Mapping[Hashable, Node]
    build_path_graph: Callable[[dict], Result[PathGraph, str]]
    completion: Completion | None  # what the fill of an outlined map found
    platforms: Sequence[Sequence[Node]]  # `completion.platforms` as nodes
    gaps_read: bool  # False: the map's `# outline_gaps=` line could not be read
    kept: Collection[tuple[int, int]]  # places of the points whose height the person chose himself
    rope_marks: Sequence[RopeMark]  # the rope file's marks, for the lines about a floor's height

    def __new__(cls, rg: RouteGraph, rotation: tuple, ropes: RopeZones, agent: MapleAgent) -> "_Route":
        route = super().__new__(cls, (rg, rotation, ropes))
        route.node_map = agent.node_map
        route.build_path_graph = agent.buildPathGraphFor
        route.completion = agent.completion
        route.platforms = drawn_platforms(agent.completion, list(agent.outlined_nodes.values()))
        route.gaps_read = agent.outline_gaps is not None
        route.kept = agent.outline_kept
        route.rope_marks = agent.ropes
        return route


def _load_route(map_csv: Path, character: CharacterClass, moves: MoveSet | None = None,
                portals: Sequence[tuple[int, int]] = ()) -> Result[_Route, str]:
    """The route of a run: `character` with `moves` (None = the first row of its class). An outlined map is filled in
    for this run's numbers; `portals` (a farm run's) are places no added way may start beside."""
    data = class_data_of(character)
    if moves is None and data is None:  # `params_of` would give Kanna's reach without a word
        return Failure(f"{type(character).__name__} has no entry in the class table")
    numbers = params_of(character) if moves is None else params_for(moves)
    if not is_successful(numbers):
        return Failure(f"{type(character).__name__ if data is None else data.name}: {numbers.failure()}")
    params = numbers.unwrap()
    reach, row_rule = fill_numbers(params, character)
    agent = MapleAgent(characterClass=character, vertical_reach_px=vertical_reach_px(params), reach=reach,
                       row_rule=row_rule, portals=portals)
    with contextlib.redirect_stdout(io.StringIO()):  # the CSV parser prints its progress
        loaded = agent.loadMap(map_csv)
    if not is_successful(loaded):
        return Failure(f"cannot load map {map_csv}: {loaded.failure()}")
    if loaded.unwrap() is not BuildOutcome.BUILT or agent.pathGraph is None:
        return Failure(f"map {map_csv} loaded but no graph was built: {loaded.unwrap().name}")
    rotation = tuple(agent.map_rotation_order)
    if not rotation:
        return Failure(f"map {map_csv} has no blue node: the rotation is empty")
    built = RouteGraph.build(agent.pathGraph, params)
    if not is_successful(built):
        return Failure(f"route graph: {built.failure()}")
    rg = built.unwrap()
    roped = read_ropes(rope_file_for(map_csv))  # a bad rope file refuses the walk like a bad map (C11, H88)
    if not is_successful(roped):
        return Failure(roped.failure())
    return Success(_Route(rg, rotation, RopeZones.build(roped.unwrap().ropes, rg.params), agent))


def _git_head() -> str | None:
    try:
        done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=_REPO, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    head = done.stdout.strip()
    return head if done.returncode == 0 and head else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _report_payload(report: StopReport, error: str | None = None) -> dict:
    """The stop.json keys of a run that `report` ended; `error` is the text of a crash it won over."""
    return {"reason": report.reason, "detail": report.detail, **({} if error is None else {"error": error})}


def _failed_stop(last_leg: tuple[int, int] | None, stops: int) -> dict:
    """stop.json's `stop` for a run that ended `unreached`: the number, from 1 and as the walker's end line counts, of
    the stop the last leg led to. Lap 0 walks to stop 1; leg i of a later lap walks from stop i + 1 to the next one, the
    last leg back to stop 1. No leg seen: no key."""
    if last_leg is None:
        return {}
    lap, leg = last_leg
    return {"stop": 1 if lap == 0 else (leg + 1) % stops + 1}


def _write_json(path: Path, payload: dict) -> None:
    path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def _write_run_files(out: Path, map_path: Path, node_map: Mapping[Hashable, Node], frame: np.ndarray | None,
                     step_log: StepLog,
                     header: Callable[[str], RunHeader]) -> Result[None, str]:
    """Spec 5.9 step 1 minus session.json (V7 step 4): `map.csv` (the bytes of `map_path`), `map_used.csv` (the nodes of
    `node_map`, the points added to an outlined map included), then `minimap.png`
    (`frame` is RGB, record_minimap.py:96; written to `minimap.png.tmp`, then `os.replace`), each tried even when the
    other failed, so one that writes stays (RV3-D2 A1); only when both wrote, `step_log.start(out, header(sha256 of
    the copied bytes))`. Every error joins the Failure with "; "; never raises."""
    errors: list[str] = []
    sha = ""
    try:
        data = map_path.read_bytes()
        (out / MAP_COPY).write_bytes(data)
        sha = hashlib.sha256(data).hexdigest()
    except Exception as exc:
        errors.append(f"{MAP_COPY}: {type(exc).__name__}: {exc}")
    try:
        write_used_map(out / MAP_USED, node_map.values())
    except Exception as exc:
        errors.append(f"{MAP_USED}: {type(exc).__name__}: {exc}")
    try:
        if frame is None:  # only possible through the test seams
            errors.append("no first frame to save")
        else:
            ok, png = cv2.imencode(".png", cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))  # (retval, buf)
            if not ok:
                errors.append(f"{SNAPSHOT}: cv2.imencode failed")
            else:
                tmp = out / f"{SNAPSHOT}.tmp"
                tmp.write_bytes(png.tobytes())
                os.replace(tmp, out / SNAPSHOT)
    except Exception as exc:
        errors.append(f"{SNAPSHOT}: {type(exc).__name__}: {exc}")
    if errors:
        return Failure("; ".join(errors))
    try:
        return step_log.start(out, header(sha))
    except Exception as exc:
        return Failure(f"{STEPS_FILE}: {type(exc).__name__}: {exc}")


def _record_guarded(shared: FrameHolder, out_dir: Path, stop: threading.Event,
                    on_event: Callable[[RunEvent], None], log: Callable[[str, bool], None] = _print_line) -> None:
    """The recorder thread's target (spec 5.6, H62): `record` the shared frames into `out_dir` until `stop` is set.
    An exception or a `Failure` from `record` ends the recording with one `warning` event, and so does free space
    below `RECORD_FLOOR_BYTES` on the run folder's drive, checked every `DISK_CHECK_FRAMES` polls: that check sets
    `stop`, so `record` saves that poll's frame and returns. The walk goes on. `frames()` passes the `(frame, stamp)`
    pair of `shared_frames` through to `record`, which writes the stamp as `frame_ns` in each index line (QB283 2d); the
    constants and `free_bytes` are read from this module when called (the tests patch them). Its one line goes to
    `log`."""
    read = shared_frames(shared)
    polls = 0
    low_on: str | None = None  # the drive, once its free space fell below the floor

    def frames() -> tuple[np.ndarray, int | None] | None:
        nonlocal polls, low_on
        polls += 1
        if polls % DISK_CHECK_FRAMES == 0 and free_bytes(out_dir) < RECORD_FLOOR_BYTES:
            low_on = drive_name(out_dir)
            stop.set()
        return read()

    try:
        recorded = record(frames, out_dir, None, RECORD_FPS, stop=stop)
    except Exception as exc:  # e.g. OSError from index.write on a full disk (record_minimap.py:99-100)
        reason = f"{type(exc).__name__}: {exc}"
        log(f"record failed: {reason}", True)
    else:
        if not is_successful(recorded):
            reason = str(recorded.failure())
            log(f"record failed: {reason}", True)
        elif low_on is not None:
            reason = f"less than {RECORD_FLOOR_BYTES / 2**30:g} GB free on {low_on}"
            log(f"record stopped: {reason}", True)
        else:
            return
    on_event(RunEvent("warning", f"Recording stopped: {reason}. The walk goes on."))


class RunSession:
    """One run, from the route load to the cleanup. `run()` blocks and returns the walk's exit code."""

    def __init__(self, settings: RunSettings, shared: FrameHolder, *,
                 on_event: Callable[[RunEvent], None],
                 make_positions: Callable[[FrameHolder], PositionSource | Failure[str]] = runtime.make_positions,
                 wait_first_frame: Callable[[FrameHolder, float], Result[None, str]] = runtime.wait_first_frame,
                 make_link: Callable[[], RunLink] = BleLink, make_clock: Callable[[], Clock] = RealClock,
                 make_stop: MakeStop = runtime.StopControl,
                 start_capture: Callable[[FrameHolder], object] | None = None,
                 may_walk: Callable[[], bool] | None = None,
                 sleep: Callable[[float], None] = time.sleep, sigint: bool = False,
                 log: Callable[[str, bool], None] = _print_line, extras: RunExtras | None = None,
                 make_watcher: MakeWatcher | None = None, moves: MoveSet | None = None,
                 gate_sends: bool = False, use_stimulus: bool = True,
                 portals: Sequence[tuple[int, int]] = ()) -> None:
        self._settings = settings
        self._shared = shared
        self._on_event = on_event
        self._make_positions = make_positions
        self._wait_first_frame = wait_first_frame
        self._make_link = make_link
        self._make_clock = make_clock
        self._make_stop = make_stop
        self._start_capture = start_capture
        self._may_walk = may_walk
        self._sleep = sleep
        self._sigint = sigint
        self._log = log  # every line the run prints, with its error flag (route tab H71, RDO110-D3 A)
        self._extras = extras  # Feature C's seam (R11); None: run() is exactly the walk's
        self._farm = _NoFarm() if extras is None else extras  # who has the farm run's seven members
        self._gate_sends = gate_sends      # no send once a stop has been asked for, and the first release after it kept
        self._use_stimulus = use_stimulus  # WalkerConfig's: False where time is not the real clock's (the simulator)
        self._report: StopReport | None = None  # the extras' report that ended the run
        self._make_watcher = make_watcher
        self._moves = moves  # what the character can do (DES-B10); None: the first row of its class
        self._portals = tuple(portals)  # a farm run's: no point added to an outlined map starts a way beside one
        self._players_unwritable = False  # a players.jsonl write failed; only the watcher's thread reads or sets it
        # Spec 5.6: one lock for the cancel flag (its stamp and source), the "started" bit and the hand-over of the
        # walker to `_on_stop`. Reentrant: `run()` triggers the stop control under it, and a stop control whose
        # `trigger` calls `on_stop` on the caller's thread (the tests' fake) then re-enters it from `_on_stop`.
        self._stop_lock = threading.RLock()
        self._cancel: tuple[int, str] | None = None        # (perf_counter_ns, source) of the first stop() before start
        self._control: runtime.StopControl | None = None   # the "started" bit: the stop control once start() succeeded
        self._stop_asked = False                           # the stop control's on_stop has run
        self._walking: RouteWalker | None = None           # the walker, once the walk begins
        self._repair: LinkRepair | None = None  # what the clean-up did about keys that a lost link left down
        # stop.json's reason and trigger source, once the cleanup's stop.json step ran (even if its write failed)
        self._stopped: tuple[str, str | None] | None = None
        # The screen capture as the walker's position source last saw it (`_on_capture`, H156): `(capture_down,
        # capture_restarts)`; when the run saw it go down (its clock's ns, None while it works or when the run did not
        # see the break). Only the walker's thread uses them.
        self._capture: tuple[str | None, int] = (None, 0)
        self._capture_down_ns: int | None = None
        # `_warn`'s state (H160): whether the `running` event has been posted, and the kinds already warned of. One small
        # lock for both; no callback and no log runs under it (callers: the walker's thread, and the link's through
        # `_LinkWarnings`).
        self._warn_lock = threading.Lock()
        self._running_posted = False
        self._warned: set[str] = set()

    def stop(self, source: str) -> None:
        """Ask the run to stop; any thread, returns at once (spec 5.6). Before `StopControl.start()` has succeeded
        this sets the cancel flag (first call only: its source and `perf_counter_ns` stamp), which `run()` checks
        after each step; from then on it is `trigger(source)` on the started stop control. Both under one lock, so a
        call never falls between the two paths."""
        with self._stop_lock:
            control = self._control
            if control is None:
                if self._cancel is None:
                    self._cancel = (time.perf_counter_ns(), source)
                return
        control.trigger(source)

    def _flagged(self) -> bool:
        with self._stop_lock:
            return self._cancel is not None

    def _ending(self) -> bool:
        """A stop has been asked for: True from the moment of the trigger, so before the first `release_all`. Any thread;
        plain reads without `_stop_lock`, because every release asks this too and must not wait for a lock. Not
        `_stop_asked`: that is set only after `extras.on_stop()`, when the first release has already gone out."""
        control = self._control
        return self._cancel is not None or (control is not None and control.trigger_source is not None)

    def _error_line(self, text: str) -> None:
        """The `log` the walker, the step log, the stop control and `run_cleanup` get: the session's own, as an error."""
        self._log(text, True)

    def _on_players(self, event: PresenceEvent) -> None:
        """The watcher's `on_event`, called on its thread. "joined" asks for the stop first (H164), so a report that
        fails cannot keep the walk going; then the console lines, a `players` event, a `players.jsonl` line. An
        exception from `log` or `on_event` goes back to the watcher, which reports it through `_on_watch_error`."""
        if event.kind == "joined":
            self.stop(OTHER_PLAYER)
        now = _wall_now()
        clock = now.astimezone().strftime("%H:%M:%S")  # local, as the Saved runs list shows times
        if event.kind == "joined":
            self._log(_joined_line(event.dots, clock), False)
            self._log(OTHER_PLAYER_STOP_LINE, False)
            self._on_event(RunEvent("players", f"Another player is on this map (since {clock})."))
        else:
            self._log(f"The other player has left the map ({clock}).", False)
            self._on_event(RunEvent("players", ""))
        self._write_players(event, now)

    def _write_players(self, event: PresenceEvent, now: datetime) -> None:
        """Append one line to the run folder's `players.jsonl`, closed (so flushed) at once. An `OSError` logs one
        error line and stops the writes for the rest of the run; no warning event (the report itself was shown)."""
        if self._players_unwritable:
            return
        line = json.dumps({"event": event.kind, "t_ns": event.t_ns, "wall_utc": now.isoformat(),
                           "dots": [{"class": dot.cls, "x": dot.x, "y": dot.y} for dot in event.dots]})
        try:
            with open(self._settings.out / PLAYERS_FILE, "a", encoding="utf-8") as file:
                file.write(line + "\n")
        except OSError as exc:
            self._players_unwritable = True
            self._log(f"cannot write {PLAYERS_FILE}: {type(exc).__name__}: {exc}; other players are not recorded in "
                      "the run folder from here on", True)

    def _on_watch_error(self, reason: str, stopped: bool) -> None:
        """The one place a watcher failure is reported: a build or start exception, the watcher's own `on_error` (no
        minimap picture, a finder error: `stopped` True; the walk goes on unwatched, H195) and an `on_event` failure
        inside it (`stopped` False: a "joined" has asked for the stop before anything in it can fail, so the line says
        that the walk stops). One line and a `warning` event, as the recorder's failure.
        Never raises: an `on_error` that raises leaves the watcher's thread dead with its end unset (PD199-R5)."""
        if stopped:
            line = (f"Not watching for other players: {reason}. The walk goes on, but it will not stop if another "
                    "player comes.")
        else:
            line = f"Could not report another player: {reason}. The walk stops all the same."
        with contextlib.suppress(Exception):
            self._log(line, True)
        with contextlib.suppress(Exception):
            self._on_event(RunEvent("warning", line))

    def _on_stop(self) -> None:
        """The stop control's `on_stop`. It stops the walker only once `_hand_over` has handed it over:
        `walker.stop_now()` starts a guard thread that ends only when `walker.run()` has finished
        (`RouteWalker.stop_now` and `_guard_loop` in walker.py), and a run cancelled before the walk, or left by an
        exception before `walker.run()`, never calls it. With extras, `extras.on_stop()` runs first, before it takes the
        lock (a synchronous fake already holds it: RLock), every time; a raise there is one error line and the walker is
        still stopped (the stop control calls this once, with no `try` around it, runtime.py `StopControl._work`).
        Once the repair after a lost link has begun, the walk is over and `stop_now` would only send a `release_all` that
        cuts the repair's tap: the next keys would stay down (B4 2.7a)."""
        extras = self._extras
        if extras is not None:
            try:
                extras.on_stop()
            except Exception as exc:
                self._error_line(f"on_stop failed: extras: {type(exc).__name__}: {exc}")
        with self._stop_lock:
            self._stop_asked = True
            walker = self._walking
        if walker is not None and self._repair is None:
            walker.stop_now()

    def _stop_asked_now(self) -> bool:
        """`on_stop` has run: the countdown's end cancels (the real stop control runs it later than `trigger`)."""
        with self._stop_lock:
            return self._stop_asked

    def _hand_over(self, walker: RouteWalker) -> None:
        """Hand `walker` to `_on_stop`, right before `walker.run()`. If `on_stop` ran since the countdown's end, stop
        the walker here instead, so `run()` stops at its first check. Under the lock, exactly one of the two calls
        `stop_now`."""
        with self._stop_lock:
            self._walking = walker
            asked = self._stop_asked
        if asked:
            walker.stop_now()

    def _warn(self, kind: str, text: str) -> None:
        """Post `RunEvent("warning", text)` at most once per `kind` per run, and only once `running` has been posted
        (H160, Hong's orch230-3 = B). They are warnings about the walk itself, so one asked for before that is dropped and
        does not use up its kind. The Route tab keeps the run's warnings and rebuilds its line at `running`
        (`RouteTab._runningLine`). Any thread. Decided under `_warn_lock`; the event is posted after
        the lock is released. The flag is set by `_post_running`, after the `running` event has been posted, so every
        warning that passes is posted after it."""
        with self._warn_lock:
            if not self._running_posted or kind in self._warned:
                return
            self._warned.add(kind)
        self._on_event(RunEvent("warning", text))

    def _post_running(self) -> None:
        """Post the `running` event, then, and only then, let `_warn` post (under `_warn_lock`, so a warning that is
        deciding on another thread sees either "not yet" or "after `running`")."""
        self._on_event(RunEvent("running", "Running."))
        with self._warn_lock:
            self._running_posted = True

    def _on_capture(self, clock: Clock, down: str | None, restarts: int) -> None:
        """The position source's `on_capture` (position.py; H156, CAPRST241-D3): called on the walker's thread when a
        read sees the capture's state change, and once by `run()` with the state the run's first read saw. A restart
        that delivered (`restarts` went up) logs that the capture works again; a break (`down` set where it was not, or
        set again after a restart) logs it with its error. Console lines only: the status line gets no sentence for
        the capture (H160 removed CAPRST241-D3's one `warning`). Durations are on the run's `clock`."""
        prev_down, prev_restarts = self._capture
        self._capture = (down, restarts)
        now = clock.now_ns()
        came_back = restarts > prev_restarts
        if came_back:
            if self._capture_down_ns is not None:
                after = f"working again after {(now - self._capture_down_ns) / 1e9:.1f} s"
            else:  # the break and the restart both fell between two reads
                after = "it stopped and was started again"
            self._log(f"screen capture: {after}; the walk goes on from the next good picture", False)
            self._capture_down_ns = None
        if down is not None and (prev_down is None or came_back):
            self._capture_down_ns = now
            self._log(f"screen capture: it stopped working ({down}); Helix is starting it again, and no key is sent "
                      "until a new picture comes", True)

    def _lift_after_link_loss(self, link: RunLink, layer: InputLayer) -> None:
        """The cleanup step right after release_all: the one key a run sends after its end (B4 2.7a). It does nothing
        unless the link was lost while keys may have been down; `lift_after_link_loss` has the limits. What ended the run
        makes no difference, a person's touch included: a stop means "hands off the keys", and a key that Windows holds is
        the bot's hand still on it. A stop that a person asks for from here on (F12 or Stop again, `runtime.AT_THE_PC`)
        ends the repair: who presses it is at the PC and is told which keys to press. Another player does not."""
        keys = layer.left_down()
        if not keys:
            return
        asked = self._stops_asked()
        self._log(f"The Bluetooth link to the board broke while keys may have been down ({_key_words(keys)}), and Windows "
                  "keeps such a key down. Helix connects once more and taps each of them once.", True)
        self._repair = LinkRepair((), keys, "the repair broke off", None)  # stays if the call below raises
        try:
            self._repair = lift_after_link_loss(link, layer, stopped=lambda: self._stops_asked() != asked,
                                                sleep=self._sleep)
        finally:
            left = self._keys_left()
            self._log(left or f"The keys are up again: {_key_words(keys)}.", bool(left))
            if left and self._report is not None:
                self._report = replace(self._report, detail=_with(self._report.detail, left))

    def _stops_asked(self) -> int:
        control = self._control
        return 0 if control is None else control.asked

    def _keys_left(self) -> str:
        """What a person has to do about keys that the repair could not lift; empty when there are none."""
        repair = self._repair
        if repair is None or not repair.left:
            return ""
        return f"{KEYS_LEFT}{_key_words(repair.left)} ({repair.why}). {PRESS_KEYS}"

    def _keys_up(self, kept: _FirstRelease | None) -> SendReport | None:
        """`RunParts.released`: the board's answer from which on all keys were up after the stop. After a repair that is
        the last tap, never a release: one after a reconnect lifts nothing (B4 2.7a). None while a key may be down."""
        if kept is None:
            return None
        repair = self._repair
        if repair is None:
            return kept.first()
        return None if repair.left else repair.report

    def _stop_stamp(self, stop: runtime.StopControl | None) -> tuple[int | None, str | None]:
        """stop.json's `trigger_ns` and `trigger_source`: the cancel flag's if it was set (spec 5.6), else the stop
        control's as they read now."""
        with self._stop_lock:
            flag = self._cancel
        if flag is not None:
            return flag
        if stop is None:
            return None, None
        return stop.trigger_ns, stop.trigger_source

    def run(self) -> int:
        """Everything from the route load to the cleanup; returns the walk's exit code. Posts exactly one `ended`
        event, after the cleanup: with the code and `"<stop.json reason, or none>/<trigger source, or empty>"` (plan
        choice 3), or with `code=None` and the exception's text when one leaves `run()`, which re-raises it."""
        code: int | None = None
        text = ""
        try:
            code = self._run()
            reason, source = self._stopped if self._stopped is not None else ("none", None)
            text = f"{reason}/{source or ''}"
            return code
        except BaseException as exc:
            code = None
            text = f"the run stopped unexpectedly: {type(exc).__name__}: {exc}"
            raise
        finally:
            self._on_event(RunEvent("ended", text, code=code, data=self._report))

    def _extras_steps(self, phase: Literal["after_keys", "after_logs"]) -> list[tuple[str, Callable[[], object]]]:
        """The extras' cleanup steps for `phase`, or none. Called while the cleanup builds its list, outside
        `run_cleanup`'s per-step guard, so a raise is one error line here and adds no steps (C20a step 10)."""
        extras = self._extras
        if extras is None:
            return []
        try:
            return list(extras.cleanup(phase))
        except Exception as exc:
            self._error_line(f"cleanup failed: extras: {type(exc).__name__}: {exc}")
            return []

    def _run(self) -> int:
        s = self._settings
        out = s.out
        shared = self._shared
        extras = self._extras
        farm = self._farm
        code = 0
        refused = 0  # what an early return without a stop.json returned, for `ended` (`code` is the step log's)
        prepared = False  # `extras.prepare()` succeeded: only then is `ended` called
        link = layer = log = stop = walker = timer = rec_thread = rec_stop = None
        link_warnings: _LinkWarnings | None = None  # on the link's logger from before connect to the cleanup's end
        watcher: WatcherLike | None = None
        connected = stop_started = False
        stop_payload: dict | None = None
        run_log: tuple[StepLog, Clock] | None = None  # the step log and its clock, once step 1 started it
        read_hints: Callable[[], list[str]] | None = None  # the end hint's lines, once the run has a leg log
        raised = False  # an exception but an early Ctrl+C is leaving run() (sys.exc_info() would show one a caller handles)
        try:
            # A stop() before StopControl.start() (the cancel flag) is checked after each step; it ends the run with
            # exit 0 and the cancel payload, unless the step itself failed (spec 5.6).
            data = CLASS_TABLE[s.character]
            character = data.character()
            # Keep this route load before the first event (the "status" below): its redirect_stdout must end before
            # the Tk thread can react to an event and start its own (the live view's RunModel.open), or the two
            # swaps overlap and stdout is left on a dead buffer (DBG115).
            if self._portals:
                route = _load_route(s.map_csv, character, self._moves, self._portals)
            elif self._moves is None:
                route = _load_route(s.map_csv, character)
            else:
                route = _load_route(s.map_csv, character, self._moves)
            if not is_successful(route):
                self._log(f"error: {route.failure()}", True)
                return 5
            loaded = route.unwrap()
            rg, rotation, ropes = loaded
            no_way = check_legs(rg, rotation, data.name)
            if no_way:  # refused before capture, link and key: she would stand still on such a leg (DES-B10 2.6)
                more = refusal_lines(rg, rotation, [(leg.from_stop, leg.to_stop) for leg in no_way], loaded.platforms,
                                     loaded.completion, loaded.gaps_read, data.name)
                for line in [leg.text for leg in no_way] + more:
                    self._log(f"error: {line}", True)
                stop_payload = {"reason": NO_WAY, "error": no_way[0].text}
                return 5
            seed = s.seed if s.seed is not None else secrets.randbits(64)
            rng_timing, rng_planner = (np.random.default_rng(x) for x in np.random.SeedSequence(seed).spawn(2))
            positions = self._make_positions(shared)
            if isinstance(positions, Failure):
                self._log(f"error: {positions.failure()}", True)
                return 5
            if extras is not None:  # C20a step 1: the rune models load here, before capture and the link
                loaded_extras = extras.prepare()
                if not is_successful(loaded_extras):
                    self._log(f"error: {loaded_extras.failure()}", True)
                    return 5
                prepared = True
            if self._flagged():
                stop_payload = {"reason": "cancelled"}
                return 0

            if self._start_capture is not None:
                self._start_capture(shared)
            first = self._wait_first_frame(shared, FIRST_FRAME_S)
            if _capture_gave_up(shared):  # CAPRST241-D7: also when the wait ended early on it
                self._log(f"error: {runtime.CAPTURE_GAVE_UP_TEXT}", True)
                refused = 3
                return refused
            if not is_successful(first):
                self._log(f"error: no first frame: {first.failure()}", True)
                refused = 3
                return refused
            if self._flagged():
                stop_payload = {"reason": "cancelled"}
                return 0
            got_frame = shared_frames(shared)()  # (frame, stamp) or None
            first_frame = None if got_frame is None else got_frame[0]  # the frame just waited for, held for minimap.png (spec 5.2)
            found = positions.read()
            if not is_successful(found):
                self._log(f"error: character not found on the minimap: {found.failure()}", True)
                refused = 3
                return refused
            if self._flagged():
                stop_payload = {"reason": "cancelled"}
                return 0

            self._on_event(RunEvent("status", "Connecting to the board..."))
            link_warnings = _LinkWarnings(self._log, self._warn)
            _LINK_LOG.addHandler(link_warnings)
            link = self._make_link()
            connect = link.connect()  # not interrupted: a stop() meanwhile takes effect when it returns
            if not is_successful(connect):
                self._log(f"error: connect failed: {connect.failure()}", True)
                refused = 4
                return refused
            connected = True
            kept = _FirstRelease(link, self._ending) if self._gate_sends else None
            layer = InputLayer(link if kept is None else kept, TimingModel(rng_timing), farm.move_keys(),
                               stopped=self._ending if self._gate_sends else None)
            if self._flagged():  # after `connected` and `layer`, so the cleanup releases the keys first
                stop_payload = {"reason": "cancelled"}
                return 0
            opened = JsonlLegLog.open(out)
            if not is_successful(opened):
                self._log(f"error: {opened.failure()}", True)
                refused = 2
                return refused
            log = opened.unwrap()
            read_hints = functools.partial(standing_hints, out / LEGS_FILE, rg.terrain.platforms, loaded.rope_marks,
                                           rg.params.standing_band_px)
            if extras is not None:  # C20a step 2
                opened_extras = extras.open(out)
                if not is_successful(opened_extras):
                    self._log(f"error: {opened_extras.failure()}", True)
                    refused = 2
                    return refused
            if self._flagged():
                stop_payload = {"reason": "cancelled"}
                return 0
            sink = _LostLegSink(log, self._log, self._warn)
            config = WalkerConfig(use_stimulus=self._use_stimulus, leg_timeout_s=LEG_TIMEOUT_S, max_laps=s.laps,
                                  between_legs=None if extras is None else extras.between_legs,
                                  bad_picture=BAD_PICTURE_STOP_S, failed_legs_stop=FAILED_LEGS_STOP,
                                  between_moves=farm.between_moves, next_rotation=farm.next_rotation)
            clock = self._make_clock()
            if hasattr(positions, "on_capture"):  # a minimap source (H156); the simulator's has no capture
                seen_down, seen_restarts = getattr(positions, "capture_seen", (None, 0))  # what the first read saw
                self._capture = (None, seen_restarts)
                self._on_capture(clock, seen_down, seen_restarts)  # a run that starts with the capture down says so
                setattr(positions, "on_capture", lambda down, restarts: self._on_capture(clock, down, restarts))
            # no I/O; every walk passes it (V7 step 3). A minimap position source has the stamp of its last good read
            # (QB283 2d): the log asks it live, on the walker's thread. Another source (the simulator's) has none.
            stamp = (lambda: positions.frame_ns) if isinstance(positions, MinimapPositionSource) else None
            step_log = StepLog(log=self._error_line, frame_ns=stamp)
            # the walker wakes on a new picture when its source can wait for one (QB283 2a); another source (the
            # simulator's) has no pictures to wait for, so its walker sleeps `poll_s` as before
            wait_frame = positions.wait_new if isinstance(positions, MinimapPositionSource) else None
            walker = RouteWalker(rg, rotation, layer, positions, clock, sink, rng_planner, config, observer=step_log,
                                 log=self._error_line, ropes=ropes, wait_frame=wait_frame)
            if extras is not None:  # C20a step 4: the walker's own generator, config and frame waiter (H157)
                extras.attach(RunParts(rg=rg, ropes=ropes, node_map=loaded.node_map,
                                       build_path_graph=loaded.build_path_graph, rng=rng_planner, config=config,
                                       wait_frame=wait_frame, walker=walker, layer=layer, positions=positions,
                                       clock=clock, shared=shared, log=self._log,
                                       trigger=lambda: self._stop_stamp(self._control),
                                       released=lambda: self._keys_up(kept), keys_left=self._keys_left))
            stop = self._make_stop(self._on_stop, log=self._error_line)
            sink.arm(stop.trigger, walker.stop_now)
            if self._flagged():
                stop_payload = {"reason": "cancelled"}
                return 0
            stop_started = True
            started = stop.start(sigint=self._sigint)
            if not is_successful(started):
                self._log(f"stop control failed: {started.failure()}", True)
                refused = 9
                return refused
            with self._stop_lock:  # the "started" bit; a stop() after the last flag check reaches the countdown
                self._control = stop
                if self._cancel is not None:
                    stop.trigger(self._cancel[1])

            # Spec 5.9 step 1 (V7 step 4); from here on the only returns are the cancel at the countdown's end and
            # `return code`.
            head = _git_head()
            wrote = _write_run_files(out, s.map_csv, loaded.node_map, first_frame, step_log, lambda sha: RunHeader(
                source="walk", clock="perf_counter_ns", map=MAP_COPY, map_sha256=sha, character=s.character,
                params=asdict(rg.params), rotation=tuple(n.minimap_position for n in rotation), git_head=head,
                wall_ns=time.time_ns(), perf_ns=clock.now_ns()))  # RV4-D2 A: read back to back, wall clock first
            if is_successful(wrote):
                run_log = (step_log, clock)
            else:  # RV3-D2 A with A1: no step log; the exit code does not change
                self._log(f"step log unavailable: {wrote.failure()}; walking without the route view", True)
                step_log.close()  # at once: from here every observer call is dropped (V3, A2)
            walk_keys = {
                "seed": seed,
                "params": asdict(rg.params),
                "leg_timeout_s": LEG_TIMEOUT_S,
                "failed_legs_stop": FAILED_LEGS_STOP,
                "bad_minimap_stop_s": BAD_PICTURE_STOP_S,
                "map": str(s.map_csv),
                "map_sha256": _sha256(s.map_csv),
                "git_head": head,
                "start_utc": datetime.now(UTC).isoformat(),
                "class": s.character,
                "laps": s.laps,
                "minutes": s.minutes,
                "record": True,
                "count_party": s.count_party,
            }
            if extras is not None:  # C20a step 6: after the walk's own keys
                walk_keys = {**walk_keys, **extras.session_keys()}
            _write_json(out / _SESSION, walk_keys)
            if extras is not None:  # C20a step 7
                extras.before_countdown()
            for line in start_lines(loaded.completion, loaded.gaps_read, data.name):
                self._log(line, False)
            if first_frame is not None:
                for line in height_lines(rg.terrain.platforms, first_frame, loaded.rope_marks, loaded.kept):
                    self._log(line, True)
            if self._gate_sends and s.countdown_s == 0:  # the farm run brings the game to the front itself, in ready()
                self._log("Bringing the game to the front. F12 stops.", False)
            else:
                self._log(f"Focus the game window. Starting in {s.countdown_s:g} s. F12 stops.", False)
            remaining = s.countdown_s
            for left in range(math.ceil(s.countdown_s), 0, -1):
                self._on_event(RunEvent("countdown", f"Starting in {left} s", seconds_left=left))
                pause = min(1.0, remaining)
                self._sleep(pause)
                remaining -= pause
                if stop.trigger_source is not None:
                    break
            if stop.trigger_source is None and not self._stop_asked_now():
                answer = farm.ready()
                # the source first, the answer second: a stop that came meanwhile wins over the refused check (B6a R6)
                if stop.trigger_source is None and not self._stop_asked_now() and not is_successful(answer):
                    self._report = answer.failure()
                    stop_payload = _report_payload(self._report)
                    code = self._report.code
                    return code
            if stop.trigger_source is None and self._may_walk is not None and not self._may_walk():
                stop.trigger("countdown_focus")  # section 9: the app still had the keyboard
            # The countdown's last check, also at 0 s (no step). `trigger_source` covers a trigger whose `on_stop` has
            # not run yet (the real stop control runs it later, on its worker); `_stop_asked_now` covers the reverse.
            if stop.trigger_source is not None or self._stop_asked_now():
                self._report = farm.stop_report(self._stop_stamp(stop)[1])
                if self._report is not None:
                    stop_payload = _report_payload(self._report)
                    code = self._report.code
                    return code
                stop_payload = {"reason": "cancelled"}  # stopped before the walk: no recorder, timer or walk
                return 0

            rec_stop = threading.Event()
            rec_thread = threading.Thread(target=_record_guarded,
                                          args=(shared, out / _FRAMES, rec_stop, self._on_event, self._log),
                                          name="record", daemon=True)
            rec_thread.start()
            if self._make_watcher is not None:  # Feature D Task 6: beside the recorder; the walk goes on without it
                try:
                    watcher = self._make_watcher(shared, on_event=self._on_players, on_error=self._on_watch_error,
                                                 count_party=s.count_party)
                    watcher.start()
                except Exception as exc:
                    self._on_watch_error(f"{type(exc).__name__}: {exc}", True)
            if s.minutes is not None:
                timer = threading.Timer(60 * s.minutes, stop.trigger, args=("timer",))
                timer.daemon = True
                timer.name = "walk-timer"
                timer.start()
            self._post_running()

            error: str | None = None
            summary: RunSummary | None = None
            body = farm.body()
            if body is None:
                self._hand_over(walker)  # last, so an exception before walker.run() leaves no stop guard behind
            try:
                if body is None:
                    ran = walker.run()
                else:  # not handed over: the guard that `stop_now` starts ends only with walker.run()
                    body()
                    ran = None
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
                self._log(f"walk crashed: {error}", True)
                code = 7
            else:
                if ran is None:
                    pass  # a body that returned; the mapping below asks for the source
                elif is_successful(ran):
                    summary = ran.unwrap()
                else:
                    error = str(ran.failure())
                    self._log(f"walk failed: {error}", True)
                    code = 6
            if extras is not None:  # C20a step 8
                extras.after_walk()

            # C20a step 9: the extras' end (a rune trip's) is read only when the walk returned a summary
            end = extras.end_reason(summary) if extras is not None and summary is not None else None
            # Read once: a stop that lands on another thread while the end is worked out must not mix two ends (H164)
            source = self._stop_stamp(stop)[1]
            self._report = farm.stop_report(source)
            if self._report is not None:  # the extras' own cause wins over every other end
                stop_payload = _report_payload(self._report, error)
                code = self._report.code
            elif error is not None:
                stop_payload = {"reason": "error", "error": error}
            elif body is not None:
                stop_payload = {"reason": "plan_done" if source is None else "stopped"}
            elif summary is not None and (summary.reason == "link_down" or end == "link_down"):
                stop_payload = {"reason": "link_down"}
                code = 1
            elif end == "no_route":  # H157 (RDEST242-D1 = A): a trip found no route to the rune; it printed its line
                stop_payload = {"reason": "no_route"}
                code = 14  # no user-stop guard, as bad_minimap has none: the trigger's source goes into stop.json
            elif end == "bad_minimap":  # H150: 10 s of bad pictures in a trip (12 is H152's code)
                stop_payload = {"reason": "bad_minimap"}
                code = 12
            elif summary is not None and summary.reason == "off_map":  # QB213: stood more than 6 px from every platform
                stop_payload = {"reason": "off_map"}
                code = 10  # the walker's own log line is the console line (QB215); this adds none
            elif summary is not None and summary.reason == "bad_minimap":  # H152: 10 s of bad pictures in a row
                stop_payload = {"reason": "bad_minimap"}
                code = 12  # the walker's end line is the console line; this adds none
            elif (summary is not None and source == OTHER_PLAYER
                  and summary.reason in ("stopped", "unreached")):  # H164: the watcher's "joined" asked for this stop
                stop_payload = {"reason": OTHER_PLAYER}
                code = 15
            elif summary is not None and summary.reason == "unreached" and not _user_stopped(source):
                # H153: the third failed leg in a row (LEG237-D2 = A)
                stop_payload = {"reason": "unreached", **_failed_stop(sink.last_leg, len(rotation))}
                code = 13  # the walker's end line is the console line; this adds none
            elif summary is not None and source in _LOST_SOURCES:
                stop_payload = {"reason": source}
                code = 10
            elif end in _LOST_SOURCES or end == "off_map":  # a trip that ended lost (RUNE223-U04-D1, ruled A)
                stop_payload = {"reason": end}
                code = 10
            elif summary is not None:
                # a user's stop that landed after the walker's last stop-flag check on its third failed leg wins over
                # `unreached` (LEG238-L1R f-4): the run ends as stopped, exit 0
                stop_payload = {"reason": "stopped" if summary.reason == "unreached" else summary.reason}
                code = 0
            # A report's own words stay as they are; the two lines below are about the walker's `bad_minimap` end
            walker_bad = self._report is None and stop_payload is not None and stop_payload["reason"] == "bad_minimap"
            if walker_bad and self._capture[0] is not None:
                # H156, CAPRST241-D1 = A: the 10 s rule fired while the capture was down, as the walker's source last
                # saw it. Exit 12 stays; stop.json names the capture and its error.
                self._log(f"screen capture: it stopped working ({self._capture[0]}) and was still not working when "
                          f"the minimap picture had been bad for {BAD_PICTURE_STOP_S:g} s in a row, so the run stops "
                          "here; no key was sent while it was down. If the minimap does not come back, close Helix "
                          "and start it again.", True)
                stop_payload = {"reason": "capture_broken", "error": self._capture[0]}
            size_changed = getattr(positions, "size_changed", None)  # CAPRST241-D2: the source's, as its last read saw
            if walker_bad and self._capture[0] is None and size_changed is not None:
                (was_w, was_h), (now_w, now_h) = size_changed
                self._log(f"minimap problem: the minimap picture changed size during the run (it was {was_w}x{was_h} "
                          f"pixels, it is now {now_w}x{now_h}), and the map's positions are measured on the old size. "
                          "Check that the game window and its minimap are the size they were, then start again.", True)
                stop_payload = {"reason": "bad_minimap", "error": size_change_error((was_w, was_h), (now_w, now_h))}
        except BaseException as exc:
            raised = stop_started or not isinstance(exc, KeyboardInterrupt)
            if not raised:  # Ctrl+C before the stop control hears it: a person's stop, and no key was sent yet
                self._stopped = ("cancelled", "sigint")
            raise
        finally:
            steps: list[tuple[str, Callable[[], object]]] = []
            if timer is not None:
                def cancel_timer(t: threading.Timer = timer) -> None:
                    t.cancel()
                    t.join()
                steps.append(("timer", cancel_timer))
            if connected and layer is not None:
                steps.append(("release_all", layer.release_all))
                if link is not None:
                    steps.append(("link repair", functools.partial(self._lift_after_link_loss, link, layer)))
            steps += self._extras_steps("after_keys")  # C20a step 10; none without extras
            if rec_thread is not None and rec_stop is not None:
                def stop_recorder(th: threading.Thread = rec_thread, ev: threading.Event = rec_stop) -> None:
                    ev.set()
                    th.join(RECORD_JOIN_S)
                steps.append(("record", stop_recorder))
            if watcher is not None:  # also one whose start() raised; `close` is idempotent and never raises
                steps.append(("watch", watcher.close))
            if stop_payload is not None:
                def write_stop(payload: dict = stop_payload, sc: runtime.StopControl | None = stop) -> None:
                    trigger_ns, source = self._stop_stamp(sc)
                    self._stopped = (payload["reason"], source)  # first: `ended` keeps them if the write fails
                    out.mkdir(parents=True, exist_ok=True)  # a cancel can come before the leg log made the folder
                    extra = {} if self._extras is None else self._extras.stop_keys()  # C20a step 10
                    if (repair := self._repair) is not None:
                        extra = {**extra, "link_repair": {"tapped": [key_name(key) for key in repair.tapped],
                                                          "left": [key_name(key) for key in repair.left],
                                                          "why": repair.why}}
                    if left := self._keys_left():
                        payload = {**payload, "detail": _with(payload.get("detail", ""), left)}
                    _write_json(out / _STOP, {**payload, **extra, "trigger_ns": trigger_ns, "trigger_source": source})
                    self._log(f"stopped: {payload['reason']}" + (f" ({source})" if source is not None else ""), False)
                    if payload.get("detail"):
                        self._log(payload["detail"], True)
                steps.append(("stop.json", write_stop))
            if run_log is not None:  # on the walker's thread, after run() returned (RV-2: calls racing close are dropped)
                def end_step_log(sl: StepLog = run_log[0], clk: Clock = run_log[1], payload: dict | None = stop_payload,
                                 exit_code: int | None = None if raised else code) -> None:
                    sl.end(clk.now_ns(), payload["reason"] if payload is not None else None, exit_code)
                    closed = sl.close()
                    if not is_successful(closed):
                        self._log(f"step log: {closed.failure()}", True)
                steps.append(("step_log", end_step_log))
            if log is not None:
                steps.append(("leg_log", log.close))
            steps += self._extras_steps("after_logs")  # C20a step 10; none without extras
            if link is not None:
                steps.append(("link.close", link.close))
            if prepared and extras is not None:  # after link.close: no key can reach the game while it looks
                def end_farm(sc: runtime.StopControl | None = stop) -> None:
                    if raised:
                        farm.ended(7, None, self._stop_stamp(sc)[1])
                    elif self._stopped is not None:
                        farm.ended(code, *self._stopped)
                    else:  # an early return without a stop.json
                        farm.ended(refused, None, self._stop_stamp(sc)[1])
                steps.append(("extras.ended", end_farm))
            if stop_started and stop is not None:
                steps.append(("stop.close", stop.close))
            if read_hints is not None:  # last: it reads the whole leg log, after no key can be sent any more
                def say_hints(read: Callable[[], list[str]] = read_hints) -> None:
                    for line in read():
                        self._log(line, False)
                steps.append(("standing_hints", say_hints))
            try:  # run_cleanup re-raises a held KeyboardInterrupt after every step ran (plan B19 cleanup)
                runtime.run_cleanup(steps, log=self._error_line)
            finally:  # last, after link.close (its "disconnect failed" still gets a line), also when that re-raises
                if link_warnings is not None:
                    _LINK_LOG.removeHandler(link_warnings)
        return code
