"""What ends a farm run, and whether the next one may start by itself (DES-B6a 2.1, 2.2, 2.6).

`SafetyMonitor` gets every cause that must end the run, from any thread, and calls `stop` for the first one only. It also
notices when one of the three watches falls silent, and obeys the agent's stop file. `restart_rule` says after the run
whether somebody has to look at the game first.

The rules of the monitor:
1. `stop`, `FarmLog.write` and the ticks are never called while `_lock` is held. `stop` takes the session's own lock, and
   the session asks `first()` while it holds that lock: with ours held around `stop`, the two would wait for each other
   for ever and no key would be let go.
2. Stop first, log second: the keys must not wait for a disk.
3. Who sets `_first` under the lock is the one who calls `stop`; everybody else only logs.
"""

import contextlib
import threading
import time
from collections.abc import Callable
from enum import Enum
from pathlib import Path
from typing import Literal, get_args

from src.farm.farm_log import FarmLog
from src.farm.needs_look import STATE_DIR, stop_asked
from src.farm.records import SafetyRecord
from src.farm.run_end import FinalLook
from src.route.session import StopReport

WatchName = Literal["hud-watch", "watch", "human-input"]

WATCH_SILENT_S = 3.0  # three missed beats: a watch beats at least once a second
STOP_LOOK_S = 0.2  # how often the stop file is looked for
LOG_AGAIN_S = 1.0  # one line per cause in this time [first value]: a moving mouse reports about 1000 times a second

_WATCHES: tuple[WatchName, ...] = get_args(WatchName)
_WATCHES_FOR: dict[WatchName, str] = {"hud-watch": "windows and HP", "watch": "other players",
                                      "human-input": "a person at the PC"}
_AGENT_STOP = "An agent asked for the stop."


class StopCause(Enum):
    """Why a farm run ends. The value holds the reason too, because two members with equal values would be one member,
    and `FOCUS_LOST` and `NO_FOCUS` share the code 24."""

    DIED = (20, "died")
    UNKNOWN_WINDOW = (21, "unknown_window")
    OTHER_PLAYER = (15, "other_player")
    HUMAN_INPUT = (23, "human_input")
    FOCUS_LOST = (24, "focus_lost")
    NO_FOCUS = (24, "no_focus")
    NO_EXP = (25, "no_exp")
    RUNE_UNSOLVED = (26, "rune_unsolved")
    SUPPLIES = (27, "supplies")
    HUD_UNREADABLE = (28, "hud_unreadable")
    WATCH_DEAD = (29, "watch_dead")

    @property
    def code(self) -> int:
        """The exit code."""
        return self.value[0]

    @property
    def reason(self) -> str:
        """The word for `stop.json`; also the source the stop control is triggered with."""
        return self.value[1]

    def report(self, detail: str) -> StopReport:
        """The end by this cause; `detail` is the sentence for the user."""
        return StopReport(self.code, self.reason, detail)


# Which one `arm()` names when several hold: these first, then the others as listed above.
_ARM_FIRST = (StopCause.DIED, StopCause.UNKNOWN_WINDOW, StopCause.OTHER_PLAYER, StopCause.HUD_UNREADABLE,
              StopCause.WATCH_DEAD)
_ARM_ORDER = (*_ARM_FIRST, *(cause for cause in StopCause if cause not in _ARM_FIRST))


def _seconds(ns: int) -> float:
    return ns / 1e9


class SafetyMonitor:
    """One per run. Every method may be called on any thread, returns within a millisecond (plus one log line) and never
    raises; `stop` must not raise either (`RunSession.stop` does not).

    The phases: idle → `arm()` → armed → `disarm()` → over, with no way back. Only an armed monitor ends the run by a
    cause; the agent's stop file is obeyed before that too. Two ways to name a cause: `report` for a thing that happened
    (before `arm()` it is one log line and forgotten, so the click on Start ends nothing) and `hold` for a state that
    lasts until `clear` (what still holds at `arm()` keeps the run from starting)."""

    def __init__(self, log: FarmLog, state_dir: Path = STATE_DIR) -> None:
        self._log = log
        self._state_dir = state_dir
        self._now_ns: Callable[[], int] = time.perf_counter_ns
        self._stop: Callable[[str], None] | None = None
        self._ticks: list[Callable[[int], None]] = []
        self._lock = threading.Lock()  # guards everything below
        self._phase: Literal["idle", "armed", "over"] = "idle"
        self._first: StopReport | None = None
        self._holding: dict[StopCause, str] = {}
        self._last_beat: dict[WatchName, int] = {}
        self._first_beat: dict[WatchName, int] = {}
        self._last_logged: dict[StopCause, int] = {}
        self._agent_asked = False
        self._stop_looked_ns: int | None = None

    # --- set up, before the first watch starts

    def bind(self, stop: Callable[[str], None]) -> None:
        """`stop` ends the run (`RunSession.stop`); it gets the reason."""
        self._stop = stop

    def use_clock(self, now_ns: Callable[[], int]) -> None:
        """The run's clock."""
        self._now_ns = now_ns

    def add_tick(self, tick: Callable[[int], None]) -> None:
        """`tick(now)` runs at every beat, every `check()` and at `arm()`: for `WatchRules` alone, which must notice that
        no picture comes."""
        self._ticks.append(tick)

    # --- causes

    def report(self, cause: StopCause, detail: str) -> None:
        """`cause` happened just now. Armed and first: ends the run."""
        self._event(cause, detail)

    def hold(self, cause: StopCause, detail: str) -> None:
        """`cause` is true from now until `clear(cause)`. Armed: the same as `report`."""
        with self._lock:
            new = cause not in self._holding
            self._holding[cause] = detail
        if new:
            self._event(cause, detail)

    def clear(self, cause: StopCause) -> None:
        """`cause` no longer holds. Takes back nothing that has already ended the run."""
        with self._lock:
            self._holding.pop(cause, None)

    def first(self) -> StopReport | None:
        """The cause that ended the run, None when none did."""
        with self._lock:
            return self._first

    # --- the phases

    def arm(self) -> StopReport | None:
        """From here on a cause ends the run. A `StopReport` = not armed, and this is why the run must not start."""
        now = self._now_ns()
        self._run_ticks(now)
        with self._lock:
            if self._phase == "armed":
                return self._first
            refusal = self._why_not_armed(now)
            if refusal is None:
                self._phase = "armed"
                return None
        report = refusal[0].report(refusal[1])
        self._write(SafetyRecord(now, -1, -1, None, report.reason, report.detail, True))
        return report

    def disarm(self) -> None:
        """The run is over: from here on everything is only logged. May be called twice."""
        with self._lock:
            self._phase = "over"

    # --- the watches

    def beat(self, watch: WatchName) -> None:
        """`watch` is alive; each one says so at least once a second. Also looks after the other two."""
        now = self._now_ns()
        with self._lock:
            self._last_beat[watch] = now
            self._first_beat.setdefault(watch, now)
        self._look(now)

    def check(self) -> None:
        """The same look from the engine's side, for the case that all three watches are dead."""
        self._look(self._now_ns())

    def all_reported(self) -> bool:
        """Every watch has beaten at least once."""
        with self._lock:
            return all(watch in self._first_beat for watch in _WATCHES)

    def first_beat_ns(self, watch: WatchName) -> int | None:
        """When `watch` beat for the first time."""
        with self._lock:
            return self._first_beat.get(watch)

    # --- inside

    def _event(self, cause: StopCause, detail: str) -> None:
        t_ns = self._now_ns()  # before the lock and the stop: a later stamp would hide how long the stop took
        with self._lock:
            mine = self._phase == "armed" and self._first is None
            if mine:
                self._first = cause.report(detail)
            logged = self._last_logged.get(cause)
            write = mine or logged is None or _seconds(t_ns - logged) >= LOG_AGAIN_S
            if write:
                self._last_logged[cause] = t_ns
        if mine and self._stop is not None:  # armed means bound
            self._stop(cause.reason)
        if write:
            self._write(SafetyRecord(t_ns, -1, -1, None, cause.reason, detail, mine))

    def _why_not_armed(self, now: int) -> tuple[StopCause, str] | None:
        """Under `_lock`."""
        if self._stop is None or self._phase == "over":
            return StopCause.WATCH_DEAD, "The safety monitor cannot stop the run."
        dead = self._silent(now)
        if dead:  # a watch whose start failed is silent too, and its held text says what to do
            return StopCause.WATCH_DEAD, self._holding.get(StopCause.WATCH_DEAD, dead[0])
        for cause in _ARM_ORDER:
            if cause in self._holding:
                return cause, self._holding[cause]
        return None

    def _silent(self, now: int) -> list[str]:
        """Under `_lock`: one sentence for each watch that does not answer."""
        dead: list[str] = []
        for watch in _WATCHES:
            last = self._last_beat.get(watch)
            if last is None:
                dead.append(f"The watch for {_WATCHES_FOR[watch]} has not answered.")
            elif _seconds(now - last) > WATCH_SILENT_S:
                dead.append(f"The watch for {_WATCHES_FOR[watch]} has not answered for {_seconds(now - last):.0f} s.")
        return dead

    def _look(self, now: int) -> None:
        with self._lock:
            if self._phase == "over":
                return
        self._run_ticks(now)
        with self._lock:
            dead = self._silent(now) if self._phase == "armed" else []
        if dead:
            self.hold(StopCause.WATCH_DEAD, dead[0])
        self._look_for_stop_file(now)

    def _look_for_stop_file(self, now: int) -> None:
        stop = self._stop
        with self._lock:
            looked = self._stop_looked_ns
            if (stop is None or self._phase == "over" or self._agent_asked
                    or (looked is not None and _seconds(now - looked) < STOP_LOOK_S)):
                return
            self._stop_looked_ns = now
        if not stop_asked(self._state_dir):
            return
        with self._lock:
            if self._agent_asked or self._phase == "over":  # seen by another thread, or the run is over
                return
            self._agent_asked = True
            first = self._first is None
        stop("agent")  # no `StopCause`: `_first` stays as it is
        self._write(SafetyRecord(now, -1, -1, None, "agent_stop", _AGENT_STOP, first))

    def _run_ticks(self, now: int) -> None:
        for tick in self._ticks:
            try:
                tick(now)
            except Exception as error:  # in a beat it would kill the watch that called; and nobody checks the pictures now
                self.hold(StopCause.WATCH_DEAD, f"The watch for {_WATCHES_FOR['hud-watch']} stopped working: "
                                                f"{type(error).__name__}: {error}.")

    def _write(self, record: SafetyRecord) -> None:
        with contextlib.suppress(Exception):  # the log says itself, once, that it cannot write
            self._log.write(record)


# The ways a run is ended by a person or by the time limit, as the stop control names them.
_PERSON_OR_TIMER = frozenset({"timer", "hotkey", "sigint", "button", "window_close", "app_focus", "countdown_focus"})


def restart_rule(code: int, reason: str | None, trigger_source: str | None,
                 look: FinalLook | None) -> Literal["may_restart", "needs_look"]:
    """Whether the next run may start by itself after this end. A closed list: every end it does not name, also one that
    nobody has thought of, needs a look. `look` None: the run ended before its start checks, so the list decides alone.

    The source counts for `max_laps` and `plan_done` too: a cause or an agent's stop that came in the same moment as the
    last lap shows only there. An agent's stop that came second shows nowhere, so `close_run` asks for the stop file."""
    by_person_or_timer = trigger_source in _PERSON_OR_TIMER
    listed = (
        (code == 0 and reason in ("max_laps", "plan_done") and (trigger_source is None or by_person_or_timer))
        or (code == 0 and reason in ("stopped", "cancelled") and by_person_or_timer)
        or (code, reason) in ((23, "human_input"), (15, "other_player"))
        or code in (2, 4, 5, 9, 11)  # these ends write no reason
    )
    return "may_restart" if listed and (look is None or look.clear) else "needs_look"
