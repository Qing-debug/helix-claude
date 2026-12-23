"""What ends a farm run, when a key may go out, and whether the next run may start by itself (DES-B6a 2.1 to 2.4, 2.6).

`SafetyMonitor` gets every cause that must end the run, from any thread, and calls `stop` for the first one only. It also
notices when one of the three watches falls silent, and obeys the agent's stop file. `WatchRules` makes causes out of what
the watches saw. `unsure`, `blind`, `can_start` and `may_press` answer about one moment and end nothing. `restart_rule`
says after the run whether somebody has to look at the game first.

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
from src.farm.run_end import HOLD_AFTER_S, FinalLook
from src.route.session import StopReport
from src.screen.types import HudState
from src.screen.watch import HudWatch
from src.watch.presence import PresenceEvent

WatchName = Literal["hud-watch", "watch", "human-input"]

WATCH_SILENT_S = 3.0  # three missed beats: a watch beats at least once a second
STOP_LOOK_S = 0.2  # how often the stop file is looked for
LOG_AGAIN_S = 1.0  # one line per cause in this time [first value]: a moving mouse reports about 1000 times a second

# First values, but for UNREADABLE_S; the false-alarm budget (DES-B6a 2.9) checks them on recordings. `HOLD_AFTER_S` = 0.4
# belongs to them: no key goes out from there on, well before the run ends.
STATE_MAX_AGE_S = 2.0  # an older picture says nothing about now
GUARD_WAIT_S = 1.0  # the longest wait for the two pictures of `may_press`
UNKNOWN_WINDOW_S = 1.0  # an unknown window, or the minimap or the bars covered
FOCUS_LOST_S = 0.6  # the title bar inactive
UNREADABLE_S = 10.0  # nothing readable, or no picture: as long as the walk waits for a minimap picture (H152)
DEATHS_IN_A_ROW = 2  # one picture can be misread

_WATCHES: tuple[WatchName, ...] = get_args(WatchName)
_WATCHES_FOR: dict[str, str] = {"hud-watch": "windows and HP", "watch": "other players",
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

    def now_ns(self) -> int:
        """The time on the run's clock, for `WatchRules`."""
        return self._now_ns()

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


# The causes that a picture can show, in the order they are handed over when several hold at once.
_FROM_PICTURES = (StopCause.DIED, StopCause.UNKNOWN_WINDOW, StopCause.FOCUS_LOST, StopCause.HUD_UNREADABLE)
_RESTING = (StopCause.UNKNOWN_WINDOW, StopCause.FOCUS_LOST, StopCause.HUD_UNREADABLE)  # while Alt+Tab is tried


class WatchRules:
    """Between the watches and the monitor: turns what they saw into causes (DES-B6a 2.3). The watches name no cause.

    Every time is a picture's stamp, so recorded pictures give the same answers as live ones; only the age of the newest
    picture goes by the run's clock (`_tick`). A gap between two pictures starts and ends nothing: what was there before
    and after it was there all the time. Any thread; `hold` and `clear` are called without `_lock`, because `hold` may
    stop the run."""

    def __init__(self, safety: SafetyMonitor) -> None:
        self._safety = safety
        self._lock = threading.Lock()  # guards everything below
        self._phase: Literal["before", "passing", "on"] = "before"  # of bringing the game to the front
        self._from_ns: int | None = None  # the last call of `focus_pass`: nothing counts from before it
        self._newest: HudState | None = None
        self._deaths = 0  # pictures in a row that show her dead
        self._covered_ns: int | None = None  # since when the minimap or the bars are covered
        self._inactive_ns: int | None = None  # since when the title bar is inactive
        self._read_ns: int | None = None  # the last picture with everything readable, or the start of the looking
        self._lacked: set[str] = set()  # what the pictures since then could not show
        safety.add_tick(self._tick)

    def on_state(self, state: HudState) -> None:
        """On hud-watch, with every picture."""
        with self._lock:
            if self._newest is not None and state.t_ns <= self._newest.t_ns:
                return
            self._newest = state
            found = self._judge(state)
        for cause in _FROM_PICTURES:
            if cause in found:
                self._safety.hold(cause, found[cause])
            else:
                self._safety.clear(cause)

    def on_presence(self, event: PresenceEvent) -> None:
        """On the watch for other players."""
        if event.kind == "joined":
            self._safety.hold(StopCause.OTHER_PLAYER, "Another player is on the map.")
        else:
            self._safety.clear(StopCause.OTHER_PLAYER)

    def on_watch_error(self, watch: str, text: str) -> None:
        """`watch` has ended (not for an error after which it goes on). Never cleared: it does not come back."""
        self._safety.hold(StopCause.WATCH_DEAD, f"The watch for {_WATCHES_FOR.get(watch, watch)} stopped working: {text}.")

    def focus_pass(self, active: bool) -> None:
        """True just before the first Alt+Tab: the rules that Alt+Tab itself would break rest. False once the game is in
        front, also when no Alt+Tab was needed: all rules are on and count from now. Without a call with False,
        `FOCUS_LOST` stays off for the whole run, because the title bar is inactive until then."""
        now = self._safety.now_ns()
        with self._lock:
            self._phase = "passing" if active else "on"
            self._from_ns = self._read_ns = now
            self._covered_ns = self._inactive_ns = None
            self._lacked.clear()
        for cause in _RESTING:
            self._safety.clear(cause)

    # --- inside, all but `_tick` under `_lock`

    def _tick(self, now: int) -> None:
        with self._lock:
            if self._read_ns is None:
                self._read_ns = now
            unread = None if self._phase == "passing" else self._unread(now)
        if unread is not None:  # only a picture can clear it
            self._safety.hold(StopCause.HUD_UNREADABLE, unread)

    def _judge(self, state: HudState) -> dict[StopCause, str]:
        """What holds with this picture, and the sentence for the user."""
        t = state.t_ns
        found: dict[StopCause, str] = {}
        if state.dead is not None:
            self._deaths = self._deaths + 1 if state.dead else 0
        if self._deaths >= DEATHS_IN_A_ROW:
            found[StopCause.DIED] = "The character died."
        lacks = _not_read(state)
        if lacks:
            self._lacked.update(lacks)
        else:
            self._lacked.clear()
        if self._read_ns is None:
            self._read_ns = t
        elif not lacks:
            self._read_ns = max(self._read_ns, t)  # a picture from before the end of the pass may come after it
        if self._phase == "passing":
            return found

        if state.anchor_ok:
            self._covered_ns = None
        elif self._covered_ns is None:
            self._covered_ns = self._not_before(t)
        window = self._unknown_window(state)
        if window is not None:
            found[StopCause.UNKNOWN_WINDOW] = window

        if self._phase == "before" or not state.anchor_ok or state.title_active is True:
            self._inactive_ns = None
        elif state.title_active is False:
            if self._inactive_ns is None:
                self._inactive_ns = self._not_before(t)
            if _seconds(t - self._inactive_ns) >= FOCUS_LOST_S:
                found[StopCause.FOCUS_LOST] = "The game is no longer the window that gets the keys."

        unread = self._unread(t)
        if unread is not None:
            found[StopCause.HUD_UNREADABLE] = unread
        return found

    def _not_before(self, t_ns: int) -> int:
        return t_ns if self._from_ns is None else max(t_ns, self._from_ns)

    def _unknown_window(self, state: HudState) -> str | None:
        """One clock per overlay: a fight shows another monster or skill in every picture, and a clock for "some overlay"
        would add them up."""
        for overlay in state.overlays:
            age_s = _seconds(state.t_ns - self._not_before(overlay.first_seen_ns))
            if overlay.kind == "unknown" and age_s >= UNKNOWN_WINDOW_S:
                x1, y1, x2, y2 = overlay.box
                return (f"Something Helix does not know lay over the game for {age_s:.1f} s, {x2 - x1}x{y2 - y1} pixels at "
                        f"({x1}, {y1}). It may be the game's bot test.")
        if self._covered_ns is None or _seconds(state.t_ns - self._covered_ns) < UNKNOWN_WINDOW_S:
            return None
        if not state.minimap_seen and not state.hud_seen:
            return "The game's display is gone: a disconnect, a notice, the login screen or a window over everything."
        what = "HP and MP bars were" if state.minimap_seen else "minimap was"
        return f"The {what} covered or gone for {_seconds(state.t_ns - self._covered_ns):.1f} s."

    def _unread(self, now: int) -> str | None:
        """One clock for all that must be readable and for the coming of pictures. MP is not asked for: a class may have
        none."""
        if self._read_ns is None or _seconds(now - self._read_ns) < UNREADABLE_S:
            return None
        for_s = f"for {_seconds(now - self._read_ns):.0f} s."
        if self._newest is None or self._newest.t_ns <= self._read_ns:
            return f"No new picture of the game came {for_s}"
        return f"Helix could not read {' and '.join(name for name in _MUST_READ if name in self._lacked)} {for_s}"


_MUST_READ = ("the HP bar", "whether the character is alive", "the title bar")  # the order in the sentence


def _not_read(state: HudState) -> list[str]:
    values = (("the HP bar", state.hp), ("whether the character is alive", state.dead), ("the title bar", state.title_active))
    return [name for name, value in values if value is None]


def unsure(state: HudState | None, now_ns: int, *, overlay_age_s: float = HOLD_AFTER_S) -> str | None:
    """None = a key may go out. Else why not, in words that fit after "because"."""
    return _doubt(state, now_ns, overlay_age_s, title=True)


def blind(state: HudState | None, now_ns: int, *, overlay_age_s: float = HOLD_AFTER_S) -> str | None:
    """`unsure` without the question whether the game is the active window, for the time before it was brought to the
    front."""
    return _doubt(state, now_ns, overlay_age_s, title=False)


def can_start(state: HudState | None, now_ns: int, needs_mp: bool) -> str | None:
    """None = with this picture a run may start; else what is in the way. The false-alarm budget asks the same."""
    why = blind(state, now_ns, overlay_age_s=UNKNOWN_WINDOW_S)
    if why is not None or state is None:
        return why
    if state.exp is None:
        return "the EXP number"
    return "the MP bar" if needs_mp and state.mp is None else None


def may_press(hud: HudWatch, after_ns: int, timeout_s: float = GUARD_WAIT_S, *,
              now_ns: Callable[[], int] = time.perf_counter_ns) -> bool:
    """Whether a single key may go out, judged on two pictures taken after `after_ns`; False when they do not come in time.
    Two, because one alone cannot tell a window from a monster: what is new in the second one does not count. Not on
    hud-watch, which makes the pictures."""
    began = now_ns()
    first = hud.wait_newer(after_ns, timeout_s)
    if first is None:
        return False
    second = hud.wait_newer(first.t_ns, max(0.0, timeout_s - _seconds(now_ns() - began)))
    if second is None:
        return False
    # With pictures left out between the two, a window from one of them counts at the age at which she holds anyway.
    age_s = min(_seconds(second.t_ns - first.t_ns), HOLD_AFTER_S)
    return unsure(second, now_ns(), overlay_age_s=age_s) is None


def _doubt(state: HudState | None, now_ns: int, overlay_age_s: float, *, title: bool) -> str | None:
    if state is None:
        return "there is no picture of the game"
    if _seconds(now_ns - state.t_ns) > STATE_MAX_AGE_S:
        return "the last picture of the game is too old"
    if not state.anchor_ok:
        return "the minimap or the HP and MP bars are covered"
    if title and state.title_active is not True:
        return "the game is not the active window"
    if state.hp is None:
        return "the HP bar cannot be read"
    if state.dead is not False:
        return "Helix cannot see whether the character is alive"
    if any(over.kind == "unknown" and _seconds(state.t_ns - over.first_seen_ns) >= overlay_age_s for over in state.overlays):
        return "something Helix does not know lies over the game"
    return None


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
