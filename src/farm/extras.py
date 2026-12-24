"""What a farm run adds to a `RunSession` (DES-B2b 2.3): `FarmExtras` ties the walk, the engine, the runes, the watches
and the stop together, and `ReleaseGuard` lets go of the keys where no walker does it.

`FarmExtras` sends no key of its own. Its keys go out in `ready()` (the start checks bring the game to the front), in the
engine's hooks and in a measurement plan. The types of what `make_farm_session` hands in are here too, because
`session.py` imports this module; the app takes them from `src.farm.session`.
"""

import contextlib
import hashlib
import json
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.farm.engine import ENDS_THE_RUN, EngineParts, FarmEngine
from src.farm.focus import FocusKeeper
from src.farm.human_input import HumanInputWatch, idle_seconds
from src.farm.needs_look import STATE_DIR, mark_running
from src.farm.plan import farm_notes
from src.farm.records import FarmRecord, ReleaseRecord, RuneWatchRecord
from src.farm.safety import WatchRules, may_press
from src.farm.start import StartParts, close_run, refuse_start, run_start_checks
from src.farm.status import FarmStatus
from src.route.leg_log import LEGS_FILE
from src.route.runtime import run_cleanup
from src.route.session import RUN_ROOT, RunEvent, RunParts, StopReport
from src.route.walker import BetweenLegs, BetweenMoves, HookDid, LapStep, RunSummary
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.hooks import RuneHooks
from src.rune_solver.policy import RunePolicy, RuneView, VisitLimit
from src.screen.record import PictureRecorder
from src.screen.watch import HudWatch
from src.screen.windows import NoWindows
from src.watch.watcher import Watcher

if TYPE_CHECKING:
    from src.classes.moves import MoveSet
    from src.classes.table import ClassData
    from src.farm.farm_log import FarmLog
    from src.farm.safety import SafetyMonitor
    from src.input.protocol import MoveKeys
    from src.profile.active_kit import ActiveKit
    from src.profile.profile import Profile
    from src.rune_solver.run import RuneRunExtras  # loads the solver: never at run time here
    from src.rune_solver.trip import TripResult
    from src.screen.layout import HudLayout

_NO_FINDER = "the window finder is missing, so an unknown window or the game's bot test would not be seen"
_JOIN_S = 1.0  # a release waits up to 0.8 s for the board; the session's cleanup sends another one in any case


class ReleaseGuard:
    """After a stop, lets go of all keys again and again until the phase is over. A phase is `with guard:`, around
    `ready()` and around `body()`: there `run()`'s thread sends keys and no walker has been handed over. `stop()` belongs
    in `on_stop`. A stop stays: a phase that begins after it has its releases from the start.

    Once is not enough: a key that was past the gate of `InputLayer` when the stop came goes down after the first
    release. And every release runs on a thread of the guard's own, because `stop()` must return at once: the session
    calls `walker.stop_now` after it, maybe under its own lock. So the guard calls nothing of the session, and holds
    `_lock` neither while it releases nor while it logs."""

    def __init__(self, release: Callable[[], object], log: Callable[[str], None], period_s: float = 0.05) -> None:
        self._release = release
        self._log = log
        self._period_s = period_s
        self._lock = threading.Lock()
        self._stopped = False
        self._done: threading.Event | None = None     # there is one while a phase is open; set = that phase is over
        self._thread: threading.Thread | None = None  # this phase's, once it has one

    def __enter__(self) -> None:
        with self._lock:
            done = threading.Event()  # a new one: clearing the old one could keep the last phase's thread going
            if self._stopped:
                self._begin(done)
            self._done = done  # only once the phase is really open: a start that raised leaves none behind

    def stop(self) -> None:
        """From any thread, any number of times."""
        with self._lock:
            self._stopped = True
            if self._done is not None:
                self._begin(self._done)

    def __exit__(self, *exc: object) -> None:
        with self._lock:
            done, thread = self._done, self._thread
            self._done = self._thread = None
        if done is not None:
            done.set()
        if thread is not None:
            thread.join(_JOIN_S)

    def _begin(self, done: threading.Event) -> None:
        """Under the lock."""
        if self._thread is None:
            thread = threading.Thread(target=self._loop, args=(done,), name="farm-release", daemon=True)
            thread.start()
            self._thread = thread  # only a thread that runs: a start that raised is tried again at the next stop

    def _loop(self, done: threading.Event) -> None:
        said = ""
        while True:
            try:
                self._release()
            except Exception as exc:
                text = f"releasing the keys failed: {type(exc).__name__}: {exc}"
                if text != said:  # not 20 equal lines a second
                    said = text
                    with contextlib.suppress(Exception):  # a console that is gone must not end the releases
                        self._log(text)
            if done.wait(self._period_s):
                return


@dataclass(frozen=True)
class FarmSettings:
    """What the user or the command line asks for."""

    profile: Path
    map_csv: Path
    farm_file: Path
    out: Path
    laps: int | None
    minutes: float | None
    countdown_s: float
    seed: int | None
    unattended: bool             # nobody is at the PC (design 4.6, point 2)
    looked_at: float | None      # `time.time()` of the starting agent's look at both monitors; needed when unattended
    count_party: bool = True     # a party member on the map counts as another player (H124)
    focus: Literal["auto", "manual"] | None = None  # None = the profile's


@dataclass(frozen=True)
class MeasureParts:
    """What a measurement plan gets in place of the rotation."""

    run: RunParts
    kit: "ActiveKit"
    hud: HudWatch
    log: "FarmLog"
    before_key: Callable[[], bool]        # before every key: waits and drinks; False = the run is ending, return at once
    link_failed: Callable[[str], None]    # the board refused three keys in a row or is gone; then return at once


@dataclass(frozen=True)
class FarmParts:
    """Stand-ins for the simulator and the tests, None = the real one. Each is called with the arguments of the class it
    stands for."""

    hud: Callable[..., Any] | None = None
    players: Callable[..., Any] | None = None
    human: Callable[..., Any] | None = None
    focus: Callable[..., Any] | None = None
    rune: Callable[..., Any] | None = None
    idle_seconds: Callable[[], float | None] | None = None
    end_sound: Callable[[], None] | None = None  # called with nothing, after a run that ends with a needs-a-look note
    state_dir: Path | None = None  # set it: a made-up run that ends well would take away the real needs-a-look note


@dataclass(frozen=True)
class FarmConfig:
    """What `make_farm_session` has read and built for one run."""

    settings: FarmSettings
    profile: "Profile"
    kit: "ActiveKit"
    data: "ClassData"
    moves: "MoveSet"                              # the one the route graph is built with
    shared: object
    layout: "HudLayout"                           # for this class
    rune: "RuneRunExtras | None"                  # None = no rune is looked for; always so with a plan
    safety: "SafetyMonitor"
    log: "FarmLog"
    plan: Callable[[MeasureParts], None] | None   # a measurement in place of the walk
    measurement: str | None                       # its name, "M6"
    parts: FarmParts
    on_event: Callable[[RunEvent], None]
    say: Callable[[str, bool], None]              # (text, error), the session's log
    seed: int                                     # the run's; the engine draws from a stream of its own


class _Runes:
    """The run's rune object as the engine sees it. An outcome that ends the run comes without any stop from outside:
    the flag then tells everybody who asks that the run is ending, and the walker is stopped. Once its watch has failed
    there is no rune to go to."""

    def __init__(self, rune: "RuneRunExtras", stop: threading.Event, watching: Callable[[], bool],
                 end_walk: Callable[[], None]) -> None:
        self._rune, self._stop, self._watching, self._end_walk = rune, stop, watching, end_walk

    def view(self) -> RuneView:
        return self._rune.view() if self._watching() else RuneView(None, False, None, 0, 0, None, None)

    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> "TripResult":
        result = self._rune.visit(ev, limit)
        if result.outcome in ENDS_THE_RUN:
            self._ended()
        return result

    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> AttemptOutcome | None:
        outcome = self._rune.walk_to_stop(ev, pos)
        if outcome in ENDS_THE_RUN:
            self._ended()
        return outcome

    def _ended(self) -> None:
        """The walk ends here too. The engine answers `HELD` from now on, and held time is outside a leg's limit: a
        walker left going would ask for ever and send no key, no potion either. The rune part stops it as well (twice is
        fine); this does not rest on it."""
        self._stop.set()
        self._end_walk()


class FarmExtras:
    """The `RunExtras` of one farm run; `make_farm_session` builds it and binds it to `RunSession.stop`. The session calls
    everything on route-run but `on_stop`, which runs on any thread, under the session's lock too, before `attach` and
    after `ended`."""

    def __init__(self, cfg: FarmConfig) -> None:
        self._cfg = cfg
        self._state_dir = STATE_DIR if cfg.parts.state_dir is None else cfg.parts.state_dir
        self._stop = threading.Event()  # set before any release of a stop
        self._stop_run: Callable[[str], None] | None = None
        self._policy = RunePolicy()
        self._parts: RunParts | None = None  # with everything below it, from `attach` on
        self._hud: Any = None
        self._players: Any = None
        self._human: Any = None
        self._focus: Any = None
        self._rules: WatchRules | None = None
        self._recorder: PictureRecorder | None = None
        self._guard: ReleaseGuard | None = None
        self._engine: FarmEngine | None = None  # from the end of `ready` on
        self._reached_ready = False  # a key may have gone out, so the game must be looked at in the end
        self._detail = ""  # the sentence of the report that ends the run
        self._link_text: str | None = None
        self._rune_fault: str | None = None  # why the rune watch never started
        self._runes_lost = False
        self._rune_told: tuple[int | None, int] = (None, 0)  # the rune and its visits in the last `rune` event
        self._log_open = False  # a log that was never opened is not closed
        self._write_failed = self._post_failed = False

    def bind(self, stop: Callable[[str], None]) -> None:
        self._stop_run = stop

    # --- before the walk

    def prepare(self) -> Result[None, str]:
        cfg = self._cfg
        refused = refuse_start(unattended=cfg.settings.unattended, looked_at=cfg.settings.looked_at,
                               state_dir=self._state_dir, idle=self._idle)
        if not is_successful(refused):
            return refused
        numbers: dict[str, Any] = dict(cfg.profile.rune)
        try:
            self._policy = RunePolicy(**numbers)
        except (TypeError, ValueError) as exc:  # a wrong name, a wrong number
            return Failure(str(exc))
        if cfg.rune is not None:
            ready = cfg.rune.prepare()
            if not is_successful(ready):
                return ready
        return mark_running(str(cfg.settings.out.resolve()), self._state_dir)  # last: a refused start leaves no note

    def move_keys(self) -> "MoveKeys":
        return self._cfg.profile.move_keys

    def open(self, out: Path) -> Result[None, str]:
        opened = self._cfg.log.open(out)
        self._log_open = is_successful(opened)
        if self._log_open and self._cfg.rune is not None:
            return self._cfg.rune.open(out)
        return opened

    def attach(self, parts: RunParts) -> None:
        """Builds the watches and starts nothing. A raise here is a wiring fault: no key has gone out."""
        cfg, made = self._cfg, self._cfg.parts
        if self._stop_run is None:
            raise RuntimeError("FarmExtras.bind was not called")
        cfg.safety.use_clock(parts.clock.now_ns)  # before the rules, which count from it, and before any beat
        rules = WatchRules(cfg.safety)
        self._hud = (made.hud or HudWatch)(cfg.shared, cfg.layout, on_state=rules.on_state,
                                           beat=partial(cfg.safety.beat, "hud-watch"),
                                           on_error=partial(rules.on_watch_error, "hud-watch"))
        self._recorder = PictureRecorder(self._hud, cfg.settings.out / "pictures", self._say)
        self._human = (made.human or HumanInputWatch)(cfg.safety, log=parts.log)
        self._players = (made.players or Watcher)(cfg.shared, on_event=rules.on_presence, on_error=self._players_error,
                                                  count_party=cfg.settings.count_party,
                                                  beat=partial(cfg.safety.beat, "watch"))
        self._focus = (made.focus or FocusKeeper)(parts.layer, self._hud, rules, parts.positions, self._stop.is_set,
                                                  board_events=self._human.board_events, clock=parts.clock,
                                                  log=parts.log)
        # the layer's release, not the link's: only so the session sees when the keys were up
        self._guard = ReleaseGuard(parts.layer.release_all, lambda text: parts.log(text, True))
        self._rules = rules
        self._parts = parts
        if cfg.rune is not None:
            cfg.rune.attach(parts)

    def session_keys(self) -> dict:
        cfg, farm_file = self._cfg, self._cfg.settings.farm_file
        kit = {s.skill.id: {"kind": s.skill.kind.name, "key": s.key.name, "lock_ms": s.lock_ms,
                            "lock_measured": s.skill.lock_ms is not None, "cooldown_s": s.cooldown_s,
                            "duration_s": s.duration_s, "needs": list(s.skill.needs)} for s in cfg.kit.skills}
        farm = {
            "class_key": cfg.profile.class_key,
            "profile": self._or_none("the profile", lambda: json.loads(cfg.settings.profile.read_text(encoding="utf-8"))),
            "farm_file": str(farm_file),
            "farm_file_sha256": self._or_none("the farm points", lambda: hashlib.sha256(farm_file.read_bytes()).hexdigest())
            if farm_file.exists() else None,
            "after_move_skill": not farm_file.exists(),  # one attack after every use of the movement skill (H260)
            "solve_runes": cfg.rune is not None,
            "after_rune_wait_s": self._policy.after_rune_wait_s,
            "unattended": cfg.settings.unattended,
            "focus": cfg.profile.focus,  # as it counts in this run; "profile" above is the file as read
            "watched": not cfg.settings.unattended,  # somebody said that a person sits there and looks on
            "measurement": cfg.measurement,
            "kit": kit,
        }
        runes = {} if cfg.rune is None else self._or_none("the rune part's settings", cfg.rune.session_keys) or {}
        return {**runes, "farm": farm}

    def before_countdown(self) -> None:
        """Starts the watches. One that does not start is told to the monitor, which then refuses to arm (29, before any
        key); without the rune watch and without the recorder the run goes on."""
        if self._cfg.rune is not None:
            try:
                self._cfg.rune.before_countdown()
            except Exception as exc:
                self._rune_fault = _text_of(exc)
        assert self._rules is not None and self._recorder is not None
        if isinstance(getattr(self._hud, "windows", None), NoWindows):  # no title picture; `start` names the file
            self._rules.on_watch_error("hud-watch", _NO_FINDER)
        for watch, start in (("hud-watch", self._hud.start), ("human-input", self._human.start),
                             ("watch", self._players.start)):
            try:
                started = start()  # the player watch answers None
                fault = None if started is None or is_successful(started) else str(started.failure())
            except Exception as exc:
                fault = _text_of(exc)
            else:
                if watch == "human-input":
                    fault = None  # it has told the monitor itself, with the sentence for the user
            if fault is not None:
                self._rules.on_watch_error(watch, fault)
        try:
            recording = self._recorder.start()
            fault = None if is_successful(recording) else recording.failure()
        except Exception as exc:
            fault = _text_of(exc)
        if fault is not None:
            self._say(f"no pictures of this run are saved: {fault}", True)

    def ready(self) -> Result[None, StopReport]:
        """The start checks, which bring the game to the front, then the engine. After a stop the answer does not count:
        the session goes by the stop."""
        self._reached_ready = True
        cfg, parts, profile, guard = self._cfg, self._parts, self._cfg.profile, self._guard
        assert parts is not None and guard is not None
        front = " and brings the game to the front" if profile.focus == "auto" else ""
        self._post(RunEvent("status", f"Starting: Helix checks the game picture{front}. Leave the mouse and the keyboard"
                                      " alone."))
        for line in self._start_lines():
            self._say(line)
        farm_file = cfg.settings.farm_file
        run_roots = {cfg.settings.out.parent, RUN_ROOT, self._state_dir / "runs"}  # its own, the app's, the command's
        if cfg.plan is None and not farm_file.exists() and _had_farm_file(farm_file, run_roots):
            lost = ("The last run on this map had farm points, and now there are none. So this run attacks in another way: "
                    f"once after every {cfg.data.movement_skill}. If you do not want that, press F12 and put the file "
                    f"{farm_file.name} back beside the map.")
            self._say(lost, True)
            self._post(RunEvent("warning", lost))  # the app keeps it beside "Running"
        with guard:  # everything that may send a key; nothing may after it
            checked = run_start_checks(StartParts(
                run=parts, farm_file=cfg.settings.farm_file, kit=cfg.kit, hud=self._hud, safety=cfg.safety,
                focus=self._focus, focus_mode=profile.focus, class_key=profile.class_key, moves=cfg.moves,
                measuring=cfg.plan is not None, unattended=cfg.settings.unattended, stopped=self._stop.is_set,
                idle_seconds=self._idle, needs_mp=cfg.data.mp and profile.mp_key is not None))
            if not is_successful(checked):
                cfg.safety.disarm()  # the end is known: a cause during the cleanup is not this run's any more
                self._detail = checked.failure().detail
                return Failure(checked.failure())
            plan = checked.unwrap()
            for line in farm_notes(plan, parts.rg, cfg.kit, measuring=cfg.plan is not None):
                self._say(line)
            made = FarmEngine.make(EngineParts(
                layer=parts.layer, clock=parts.clock, hud=self._hud, safety=cfg.safety, plan=plan, kit=cfg.kit,
                profile=profile, has_mp=cfg.data.mp, policy=self._policy,
                rune=None if cfg.rune is None else _Runes(cfg.rune, self._stop, lambda: not self._runes_lost,
                                                          parts.walker.stop_now),
                log=cfg.log, say=self._say, on_status=self._on_status, link_failed=self.link_failed, stop=self._stop,
                use_stimulus=parts.config.use_stimulus, rng=np.random.default_rng([cfg.seed, 0xFA12]),
                measuring=cfg.plan is not None))
            if not is_successful(made):
                cfg.safety.disarm()
                self._detail = made.failure()
                return Failure(StopReport(5, "farm_file", made.failure()))
            engine = self._engine = made.unwrap()
            if cfg.rune is not None:
                hud, now_ns = self._hud, parts.clock.now_ns
                cfg.rune.farm_hooks(RuneHooks(
                    interact_key=profile.interact_key, may_press=lambda after_ns: may_press(hud, after_ns, now_ns=now_ns),
                    panel_seen=lambda box, until_ns: hud.expect("rune_panel", box, until_ns), idle=engine.idle))
            self._on_status(engine.status())
        return Success(None)

    # --- the walk

    @property
    def between_moves(self) -> Callable[[BetweenMoves], HookDid]:
        return self._between_moves

    @property
    def next_rotation(self) -> Callable[[BetweenLegs], LapStep]:
        return self._next_rotation

    def _between_moves(self, ev: BetweenMoves) -> HookDid:
        self._look_at_rune_watch()
        return HookDid.NOTHING if self._engine is None else self._engine.between_moves(ev)

    def between_legs(self, ev: BetweenLegs) -> None:
        self._look_at_rune_watch()
        if self._engine is not None:
            self._engine.between_legs(ev)

    def _next_rotation(self, ev: BetweenLegs) -> LapStep:
        return LapStep.GO_ON if self._engine is None else self._engine.next_rotation(ev)

    def body(self) -> Callable[[], None] | None:
        plan, parts, guard, engine = self._cfg.plan, self._parts, self._guard, self._engine
        if plan is None:
            return None
        assert parts is not None and guard is not None and engine is not None
        measure = MeasureParts(parts, self._cfg.kit, self._hud, self._cfg.log, engine.before_key, self.link_failed)

        def run() -> None:
            with guard:
                plan(measure)
        return run

    def link_failed(self, text: str) -> None:
        """The board takes no keys any more: ends the run with 1. For the engine and a measurement plan, on route-run."""
        assert self._stop_run is not None
        self._link_text = text
        self._stop_run("link_down")

    def on_stop(self) -> None:
        """Any thread, any number of times. It must not stop the watch for the game's picture: `ended` still looks."""
        self._stop.set()
        guard = self._guard
        if guard is not None:
            guard.stop()
        if self._cfg.rune is not None:  # last: when it raises, the keys are being let go already
            self._cfg.rune.on_stop()

    # --- the end

    def after_walk(self) -> None:
        self._cfg.safety.disarm()  # first: what the watches see from here on ends nothing any more
        rune = self._cfg.rune
        if rune is not None:
            self._or_none("the rune watch", lambda: self._look_at_rune_watch(warn=False))
            self._or_none("the rune part's end", rune.after_walk)

    def end_reason(self, summary: RunSummary) -> str | None:
        return None if self._cfg.rune is None else self._cfg.rune.end_reason(summary)

    def stop_report(self, trigger_source: str | None) -> StopReport | None:
        """Its detail is kept for `ended`; that of a start check which a stop overtook is dropped."""
        report = None
        first = self._cfg.safety.first()
        if trigger_source == "link_down" and self._link_text is not None:
            report = StopReport(1, "link_down", self._link_text)
        elif first is not None and first.reason == trigger_source:
            report = first
        self._detail = "" if report is None else report.detail
        return report

    def stop_keys(self) -> dict:
        return {} if self._cfg.rune is None else self._cfg.rune.stop_keys()

    def cleanup(self, phase: Literal["after_keys", "after_logs"]) -> list[tuple[str, Callable[[], object]]]:
        steps: list[tuple[str, Callable[[], object]]] = []
        if phase == "after_keys":
            steps.append(("release record", self._write_release))
        rune = self._cfg.rune
        if rune is not None:
            steps += self._or_none("the rune part's cleanup", lambda: rune.cleanup(phase)) or []
        return steps

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        """The last look at the game, then the note for the next start, the logs and the watches. The session gives no time
        limit, so every step has its own, but for the farm log's: that one takes as long as reading farm.jsonl."""
        cfg = self._cfg
        now_ns = time.perf_counter_ns if self._parts is None else self._parts.clock.now_ns
        left = "" if self._parts is None else self._parts.keys_left()
        if left:  # Hong reads it in the note, hours later
            self._detail = f"{self._detail} {left}" if self._detail else left
        steps: list[tuple[str, Callable[[], object]]] = [
            ("safety.disarm", cfg.safety.disarm),  # again: a run that ended in `ready` never reached `after_walk`
            ("the last look", lambda: close_run(code, reason, trigger_source, detail=self._detail,
                                                reached_ready=self._reached_ready, hud=self._hud,
                                                run_folder=cfg.settings.out, state_dir=self._state_dir, now_ns=now_ns,
                                                end_sound=cfg.parts.end_sound, keys_left=bool(left))),
        ]
        if self._recorder is not None:  # after the look, so that its pictures are saved too
            steps.append(("recorder.stop", self._recorder.stop))
        steps.append(("farm log", lambda: self._close_log(StopReport(code, reason or "", self._detail))))
        if self._parts is not None:
            steps += [("human.stop", self._human.stop), ("players.close", self._players.close),
                      ("hud.stop", self._hud.stop)]
        run_cleanup(steps, log=lambda text: self._say(text, True))

    # --- helpers, all on route-run

    def _idle(self) -> float | None:
        return (self._cfg.parts.idle_seconds or idle_seconds)()

    def _start_lines(self) -> list[str]:
        cfg, lines = self._cfg, list(self._cfg.kit.left_out)
        if cfg.profile.hp_key is None:
            lines.append("Helix does not drink HP potions: no key in the profile")
        if cfg.data.mp and cfg.profile.mp_key is None:
            lines.append("Helix does not drink MP potions: no key in the profile")
        return [*lines, *cfg.moves.game_settings]

    def _players_error(self, reason: str, stopped: bool) -> None:
        """On the player watch's thread."""
        if stopped and self._rules is not None:
            self._rules.on_watch_error("watch", reason)
        else:
            self._say(f"the watch for other players: {reason}", True)

    def _look_at_rune_watch(self, warn: bool = True) -> None:
        """Without it nobody looks for runes, and the log would call "no rune seen" good: so one line in farm.jsonl, one
        on the console, one warning. Farming goes on."""
        rune, parts = self._cfg.rune, self._parts
        if rune is None or parts is None or self._runes_lost:
            return
        fault = self._rune_fault or rune.watch_fault()
        if fault is None:
            return
        self._runes_lost = True
        self._write(RuneWatchRecord(parts.clock.now_ns(), -1, -1, None, fault))
        self._say(f"the rune watch stopped working: {fault}; farming goes on without runes", True)
        if warn:
            self._post(RunEvent("warning", "Helix cannot look for runes in this run, so it will not solve any."))

    def _write_release(self) -> None:
        """Right after the session's own release and repair, so when the keys are up. No line = the board never confirmed
        it."""
        if not self._reached_ready or self._parts is None:  # before `ready` no key can be down
            return
        (trigger_ns, source), report = self._parts.trigger(), self._parts.released()
        if trigger_ns is None or source is None or report is None:
            return
        self._write(ReleaseRecord(report.done_ns, -1, -1, None, source, trigger_ns, report.done_ns,
                                  (report.done_ns - trigger_ns) / 1e6))

    def _on_status(self, status: FarmStatus) -> None:
        self._post(RunEvent("farm", "", data=status))
        view, (told, visits) = status.rune, self._rune_told
        if view.rune is None:
            return
        texts = []
        if view.rune != told:
            visits = 0
            texts.append(f"Rune {view.rune} is on the map.")
        if view.visits > visits:
            tries = "1 try" if view.tries == 1 else f"{view.tries} tries"
            texts.append(f"Rune {view.rune} solved." if view.last_outcome is AttemptOutcome.SOLVED
                         else f"Rune {view.rune} not solved yet, {tries} so far.")
        self._rune_told = (view.rune, view.visits)
        for text in texts:
            self._post(RunEvent("rune", text, data=view))

    def _post(self, event: RunEvent) -> None:
        """A receiver that raises must not end the run."""
        try:
            self._cfg.on_event(event)
        except Exception as exc:
            if not self._post_failed:
                self._post_failed = True
                self._say(f"the app did not take the event {event.kind!r}: {_text_of(exc)}", True)

    def _write(self, record: FarmRecord) -> None:
        wrote = self._cfg.log.write(record)
        if not is_successful(wrote) and not self._write_failed:
            self._write_failed = True
            self._say(f"farm.jsonl: {wrote.failure()}", True)

    def _close_log(self, end: StopReport) -> None:
        if not self._log_open:
            return
        closed = self._cfg.log.close(end)
        if not is_successful(closed):
            self._say(f"farm_summary.json: {closed.failure()}", True)

    def _say(self, text: str, error: bool = False) -> None:
        """A console that is gone must end neither the run nor the last steps after it."""
        with contextlib.suppress(Exception):
            self._cfg.say(text, error)

    def _or_none[T](self, what: str, read: Callable[[], T]) -> T | None:
        """For the places where a raise would lose the run's own files; it is one line then."""
        try:
            return read()
        except Exception as exc:
            self._say(f"{what}: {_text_of(exc)}", True)
            return None


def _had_farm_file(farm_file: Path, run_roots: set[Path]) -> bool:
    """Whether the newest saved farm run on this map had a farm file, by the `session.json` of the runs: then the file
    was lost or renamed since. A run without one counts only once it made a leg, else a refused start would use the
    warning up."""
    newest, had = "", False
    for path in (path for root in run_roots for path in root.glob("*/session.json")):
        try:
            run = json.loads(path.read_text(encoding="utf-8"))
            farm = run["farm"]
            if (Path(farm["farm_file"]).name.lower() == farm_file.name.lower() and run["start_utc"] > newest
                    and (farm["farm_file_sha256"] is not None or path.with_name(LEGS_FILE).stat().st_size > 0)):
                newest, had = run["start_utc"], farm["farm_file_sha256"] is not None
        except (OSError, ValueError, KeyError, TypeError):  # a plain walk, or a file that cannot be read
            continue
    return had


def _text_of(exc: Exception) -> str:
    return f"{type(exc).__name__}: {exc}"
