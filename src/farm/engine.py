"""The farming engine (DES-B2a 2.2, 2.6, 2.7): at each decision point one look at the game, the first row of the farm's
table that applies (`choose`), and that one action. Everything runs on route-run, without a lock; another thread only
sets `EngineParts.stop`.

What holds for every key the engine sends:
- none begins after `stop` is set, nor after the engine itself has asked for the end (`_ending`);
- it is decided on a picture taken after the question (`_look`), so never on one from before a window opened, another
  window came to the front or a potion worked. With no such picture in 2 s, `unsure` turns the question into a hold;
- the lock of a cast is waited out here, because the game loses a move key pressed during it.

A call that has nothing to do sends nothing, waits for nothing and writes nothing but the HUD line of each second: the
walker's rhythm stays as measured.
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import Role, SkillKind
from src.farm.choose import Action, ActionKind, FarmRules, Where, choose
from src.farm.cooldowns import CooldownBook
from src.farm.drinks import SPENT_AFTER, DrinkWatch
from src.farm.exp_clock import NO_EXP_S, ExpClock
from src.farm.pace import Pace
from src.farm.records import CastRecord, DrinkRecord, FarmRecord, HoldRecord, HudRecord, RuneSeenRecord
from src.farm.safety import StopCause, unsure
from src.farm.status import FarmStatus, Mode
from src.input.link import InputError
from src.input.protocol import Key, key_name
from src.input.timing import TimingModel
from src.profile.active_kit import DEFAULT_LOCK_MS
from src.route.planner import MoveKind
from src.route.walker import BetweenLegs, BetweenMoves, HookDid
from src.rune_solver.policy import RuneStep, RuneView

if TYPE_CHECKING:
    from src.farm.farm_log import FarmLog
    from src.farm.plan import FarmPlan, StopPlan
    from src.farm.safety import SafetyMonitor
    from src.input.input_layer import ActionRecord, InputLayer
    from src.profile.active_kit import ActiveKit, ActiveSkill
    from src.profile.profile import Profile
    from src.route.leg_log import MoveEntry
    from src.route.ports import Clock
    from src.rune_solver.attempt_log import AttemptOutcome
    from src.rune_solver.policy import RunePolicy, VisitLimit
    from src.rune_solver.trip import TripResult
    from src.screen.types import HudState
    from src.screen.watch import HudWatch

SLICE_S = 0.05           # the longest wait without a look at the stop flag
STATUS_EVERY_S = 0.5     # [first value]
HOLD_BACKSTOP_S = 12.0   # `WatchRules` ends the run after 10 s; if it does not, the engine does
PROOF_PX = 3             # a move that went this far shows that the keys reach the game [first value]; a read jitters by 1
HUD_EVERY_S = 1.0        # one HUD line in this time, and one at each change of HUD_STEP
HUD_STEP = 0.05
MAX_IDLE_DRINKS = 5      # in one call of `idle`
REFUSED_IN_A_ROW = 3     # key presses the board refused: the run ends
SEND_S = 0.37            # reaction 0.23, hold 0.12, link 0.02: what an attack takes besides its lock, before one was timed
_KEYS = frozenset({ActionKind.DRINK, ActionKind.CAST, ActionKind.LOOT})
_NO_LINK = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})
_NO_RUNE = RuneView(None, False, None, 0, 0, None, None)
_SPENT = {
    "hp": f"HP did not rise after {SPENT_AFTER} potions: none left, the wrong key, or the monsters hit harder than a"
          " potion heals",
    "mp": f"MP did not rise after {SPENT_AFTER} potions: none left, the wrong key, or the attacks use more than a"
          " potion gives",
}


class RuneSide(Protocol):
    """What the engine asks of the run's rune part (`RuneRunExtras`). Its module loads the solver, so nothing here may
    import it."""

    def view(self) -> RuneView: ...

    def visit(self, ev: BetweenLegs, limit: "VisitLimit") -> "TripResult": ...

    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> "AttemptOutcome | None": ...


@dataclass(frozen=True)
class EngineParts:
    layer: "InputLayer"  # built with the run's stop flag (`stopped`): the engine cannot stop its reaction wait
    clock: "Clock"
    hud: "HudWatch"
    safety: "SafetyMonitor"
    plan: "FarmPlan"
    kit: "ActiveKit"
    profile: "Profile"
    has_mp: bool
    policy: "RunePolicy"
    rune: RuneSide | None               # None = no rune is looked for
    log: "FarmLog"
    say: Callable[[str], None]          # one line for the user
    on_status: Callable[[FarmStatus], None]  # on route-run, at most every STATUS_EVERY_S
    link_failed: Callable[[str], None]  # ends the run as a lost link does
    stop: threading.Event               # set before the run's `release_all`
    use_stimulus: bool
    rng: np.random.Generator            # the engine's own: the draws of the walker and the input layer are pinned
    measuring: bool = False             # a measurement plan: acts from the start, and no EXP does not end it


@dataclass(frozen=True)
class _At:
    """Where a look is taken."""

    lap: int
    leg: int
    pos: tuple[int, int] | None
    stop: "StopPlan"
    settled: bool
    mode: Mode
    attacks_left: int = 0
    toward: Key | None = None      # LEFT or RIGHT: where the monsters are that an attack is for
    before_interact: bool = False
    asks_rune: bool = True


@dataclass(frozen=True)
class _Seen:
    """One look. `state` is None only with a HOLD."""

    now_ns: int
    state: "HudState | None"
    action: Action | None
    waited: bool = False  # for a picture newer than the question
    asked_ns: int = 0     # when the question was asked
    showed_ns: int = 0    # the picture a potion answers: the first of this look that asked for it


class FarmEngine:
    """`make` builds one per run. Every method is for route-run only."""

    def __init__(self, parts: EngineParts, rules: FarmRules) -> None:
        self._p, self._rules = parts, rules
        self._clock, self._hud, self._stop = parts.clock, parts.hud, parts.stop
        attacks = [s for s in parts.kit.skills if s.skill.kind is SkillKind.ATTACK]
        self._attacks = bool(attacks)
        lock_ms = next((s.lock_ms for s in attacks if s.skill.role is Role.FILLER), DEFAULT_LOCK_MS)
        self._book = CooldownBook(parts.kit, TimingModel(parts.rng))
        self._pace = Pace(SEND_S + lock_ms / 1000)
        self._drinks = {"hp": DrinkWatch(), "mp": DrinkWatch()}
        self._exp = ExpClock()

        self._over = False                   # the engine has asked for the end of the run
        self._mode = Mode.FARM
        self._opened = parts.measuring       # a move of this run had its effect, so the keys reach the game
        self._facing: Key | None = None      # LEFT, RIGHT, None = unknown
        self._turned_ns = 0                  # when an arrow of the engine last turned her
        self._last: BetweenMoves | None = None  # the newest call of `between_moves` in this leg
        self._last_sent = False              # and it left the move to the walker
        self._attack_due = False             # the draw for the move of `_last`, until an attack went out
        self._refused = 0                    # presses in a row
        self._leg_at = (0, 0)                # lap and leg of the newest `between_legs`

        self._state: HudState | None = None  # the newest one taken in
        self._hud_line: HudRecord | None = None
        self._view = _NO_RUNE
        self._runes_written: set[int] = set()
        self._level_said: set[bool] = set()  # True = above the profile's
        self._log_failed = False
        self._status_ns: int | None = None
        self._lap = 0
        self._casts = self._drunk = self._runes_solved = 0

    @staticmethod
    def make(p: EngineParts) -> Result["FarmEngine", str]:
        for s in p.kit.skills:
            if s.skill.kind is SkillKind.KEEP_UP and not s.cooldown_s and not s.duration_s:
                return Failure(f"{s.skill.name} has neither a cooldown nor a duration, so Helix would press it without"
                               " end")
        for s in p.kit.skills:
            if s.skill.lock_ms is None:
                p.say(f"lock time of {s.skill.name} not measured, using {s.lock_ms} ms")
            for need in s.skill.needs:
                if p.kit.by_id(need) is None:
                    p.say(f"{s.skill.name} is never used: it needs {need}, which is not among the active skills")
        placed = {skill_id for stop in p.plan.stops for skill_id in stop.place}
        placed |= {s.skill.id for s in p.kit.skills if s.skill.lives == "placed"}
        rules = FarmRules(p.profile.hp_low, p.profile.mp_low, p.profile.hp_before_rune, p.profile.hp_key is not None,
                          p.has_mp and p.profile.mp_key is not None, frozenset(placed))
        return Success(FarmEngine(p, rules))

    # --- the decision points

    def between_moves(self, ev: BetweenMoves) -> HookDid:
        """At most one action before the walker's next move."""
        self._follow(ev)
        direction = ev.next_move.direction
        at = _At(ev.lap, ev.leg, ev.pos, self._p.plan.stop_for(ev.lap, ev.leg), ev.settled, self._mode,
                 attacks_left=int(self._attack_due and self._mode is Mode.FARM),
                 toward=direction if direction in (Key.LEFT, Key.RIGHT) else None)
        seen = self._look(at)
        if seen is None:
            return HookDid.HELD
        if seen.action is None:
            self._last_sent = not seen.waited
            return HookDid.HELD if seen.waited else HookDid.NOTHING
        if seen.action.kind is ActionKind.HOLD:
            self._hold(at, seen)
            # A potion goes out on the picture that ended the hold: where every second picture cannot be read (a blinking
            # bar), two good ones in a row never come.
            seen = self._look(at, seen.asked_ns)
            if seen is not None and seen.action is not None and seen.action.kind is ActionKind.DRINK:
                self._act(at, seen, seen.action, seen.now_ns)
            return HookDid.HELD
        error = self._act(at, seen, seen.action, ev.read_ns)
        if error in _NO_LINK and not self._ending():
            return HookDid.NOTHING  # the walker's own send ends the run as a lost link
        return HookDid.ACTED

    def between_legs(self, ev: BetweenLegs) -> None:
        """Takes in the leg that was walked. The turn at the stop itself (attacks, runes, loot) is unit E4."""
        again = self._leg_at == (ev.lap, ev.leg)  # a leg that was tried again
        self._last, self._leg_at = None, (ev.lap, ev.leg)
        self._opened = self._opened or any(_went(move) for move in ev.record.moves)
        for move in ev.record.moves:
            if move.input == "ok" and move.direction in ("LEFT", "RIGHT") and move.t_ns > self._turned_ns:
                self._facing = Key[move.direction]
        if ev.lap > 0 and ev.leg == 0 and not again:
            self._pace.lap_starts(ev.record.start_ns)

    def idle(self, before_interact: bool) -> None:
        """While a rune visit waits: the hold and the potions, until neither applies. `before_interact`: drinks up to the
        limit for a rune try, for which HP cannot be looked at."""
        at = _At(*self._leg_at, None, self._p.plan.stops[0], True, Mode.RUNE, before_interact=before_interact,
                 asks_rune=False)
        self._hold_and_drink(at)

    def before_key(self) -> bool:
        """Before a key of a measurement plan: the hold and the potions. False = the run is ending, press nothing."""
        self._hold_and_drink(_At(0, 0, None, self._p.plan.stops[0], True, Mode.RUNE))
        return not self._ending()

    def status(self) -> FarmStatus:
        """What is known now; also after the run."""
        state, exp = self._state, self._exp
        return FarmStatus(self._clock.now_ns(), self._mode, self._lap, state and state.hp, state and state.mp,
                          state and state.level, exp.gained, exp.exp_per_hour, self._casts, self._drunk,
                          self._runes_solved, self._view)

    # --- one look

    def _look(self, at: _At, asked_ns: int | None = None) -> _Seen | None:
        """What to do now; None = the run is ending. A key is asked for only on a picture from after `asked_ns` (None =
        now): the newest one may be 2 s old. The wait costs little, as the reaction to what is done next runs meanwhile."""
        if asked_ns is None:
            asked_ns = self._clock.now_ns()
        first, waited = self._look_once(at), False
        seen = first
        while (seen is not None and seen.action is not None and seen.action.kind in _KEYS
               and seen.state is not None and seen.state.t_ns <= asked_ns):
            self._wait_newer(asked_ns)
            seen, waited = self._look_once(at), True
        if first is None or seen is None:
            return None
        same = first.action is not None and seen.action is not None and first.action.what == seen.action.what
        shows = first.state if same else seen.state
        return _Seen(seen.now_ns, seen.state, seen.action, waited, asked_ns, 0 if shows is None else shows.t_ns)

    def _look_once(self, at: _At) -> _Seen | None:
        if self._ending():
            return None
        self._p.safety.check()
        if self._ending():  # the check may have ended the run
            return None
        state, now = self._hud.latest(), self._clock.now_ns()
        self._take_in(state, now, at)
        if self._attacks and not self._p.measuring and self._exp.quiet_s >= NO_EXP_S:
            self._end(StopCause.NO_EXP, f"Helix saw no EXP come in for {NO_EXP_S:g} s.")
            return None
        if self._status_ns is None or now - self._status_ns >= STATUS_EVERY_S * 1e9:
            self._status_ns = now
            self._p.on_status(self.status())
        drink_ok = (False, False) if state is None else (self._drinks["hp"].ready(now, state),
                                                         self._drinks["mp"].ready(now, state))
        where = Where(now, False, at.stop, at.settled, self._opened, at.attacks_left, True, False, drink_ok,
                      at.before_interact)
        action = choose(state, self._book.due(now), RuneStep.FARM, at.mode, where, self._rules)
        if action is not None and action.what is not None and self._drinks[action.what].spent:
            self._end(StopCause.SUPPLIES, _SPENT[action.what])
            return None
        return _Seen(now, state, action)

    def _take_in(self, state: "HudState | None", now: int, at: _At) -> None:
        """Feeds the counters and writes what is new."""
        self._lap = at.lap
        farming = self._opened and self._attacks and not self._p.measuring and at.mode is Mode.FARM
        self._exp.tick(now, state, farming)
        if state is not None and (self._state is None or state.t_ns > self._state.t_ns):
            self._state = state
            self._drinks["hp"].see(state.hp, state.t_ns)
            self._drinks["mp"].see(state.mp, state.t_ns)
            line = HudRecord(state.t_ns, at.lap, at.leg, at.pos, state.hp, state.mp, state.exp, state.level,
                             state.exp_points)
            if self._hud_line is None or _worth_a_line(self._hud_line, line):
                self._hud_line = line
                self._write(line)
            self._compare_level(state.level)
        if self._p.rune is not None and at.asks_rune:
            view = self._view = self._p.rune.view()
            if (view.present and view.rune is not None and view.first_seen_ns is not None
                    and view.rune not in self._runes_written):
                self._runes_written.add(view.rune)
                self._write(RuneSeenRecord(now, at.lap, at.leg, at.pos, view.rune, view.first_seen_ns))

    def _compare_level(self, level: int | None) -> None:
        """One line for a level under the profile's and one for a level over it; the kit stays."""
        of_profile = self._p.profile.level
        if level is None or level == of_profile or (level > of_profile) in self._level_said:
            return
        self._level_said.add(level > of_profile)
        self._p.say(f"the character is level {level}, above the profile's {of_profile}: the run goes on with the skills for"
                    f" level {of_profile}" if level > of_profile else
                    f"the character is level {level}, below the profile's {of_profile}: some of its skills may not work yet")

    def _follow(self, ev: BetweenMoves) -> None:
        """Which way she faces, and one draw per planned move whether an attack goes before it: the hook is asked again
        after every action and hold, and a draw at each call would raise the chance."""
        last = self._last
        if last is not None and (last.lap, last.leg) != (ev.lap, ev.leg):
            last = None
        gone = ev.moves_sent - (0 if last is None else last.moves_sent)
        if gone == 1 and last is not None and self._last_sent:
            if last.next_move.direction in (Key.LEFT, Key.RIGHT):
                self._facing = last.next_move.direction
        elif gone != 0:
            self._facing = None  # a move on a rope went out, which the walker does not ask about
        if last is None or gone != 0:
            self._attack_due = bool(self._p.rng.random() < self._p.plan.stop_for(ev.lap, ev.leg).move_attack)
        self._last, self._last_sent = ev, False

    # --- acting

    def _act(self, at: _At, seen: _Seen, action: Action, stimulus_ns: int) -> InputError | None:
        """Sends one action. None = it went out."""
        if self._ending():
            return InputError.ABORTED
        assert seen.state is not None  # a key is never asked for without a picture
        if action.what is not None:
            return self._drink(at, seen, seen.state, action.what)
        assert action.skill is not None
        return self._cast(at, seen.now_ns, action.skill, action.why, stimulus_ns)

    def _drink(self, at: _At, seen: _Seen, state: "HudState", what: str) -> InputError | None:
        hp = what == "hp"
        key, before = (self._p.profile.hp_key, state.hp) if hp else (self._p.profile.mp_key, state.mp)
        assert key is not None and before is not None  # `choose` asks for no other
        done_ns, error = self._sent(self._p.layer.tap(key, self._stimulus(seen.showed_ns)))
        self._write(DrinkRecord(seen.now_ns, at.lap, at.leg, at.pos, "hp" if hp else "mp", before, done_ns,
                                None if error is None else error.name))
        if done_ns is not None:
            self._drinks[what].drank(before, done_ns)
            self._drunk += 1
        return error

    def _cast(self, at: _At, now: int, skill: "ActiveSkill", why: str, stimulus_ns: int) -> InputError | None:
        arrow = self._arrow(at, skill)
        done_ns, error = self._sent(self._p.layer.cast(skill.key, hold_with=arrow, stimulus_ns=self._stimulus(stimulus_ns)))
        self._write(CastRecord(now, at.lap, at.leg, at.pos, skill.skill.id, key_name(skill.key), why, done_ns,  # pyright: ignore[reportArgumentType]
                               None if error is None else error.name))
        if done_ns is None:
            return error
        self._book.cast(skill, done_ns)
        self._casts += 1
        if arrow in (Key.LEFT, Key.RIGHT):
            self._facing, self._turned_ns = arrow, done_ns
        free_ns = done_ns + skill.lock_ms * 1_000_000
        if skill.skill.kind is SkillKind.ATTACK:
            self._attack_due = False
            self._pace.attack_took((free_ns - stimulus_ns) / 1e9, extra=False)
        while not self._ending() and (left_ns := free_ns - self._clock.now_ns()) > 0:
            self._clock.sleep(min(SLICE_S, left_ns / 1e9))
        return None

    def _arrow(self, at: _At, skill: "ActiveSkill") -> Key | None:
        """The arrow held around the skill's key: the skill's own, or the one that turns her to the monsters."""
        if skill.skill.arrow == "up":
            return Key.UP
        if skill.skill.arrow == "down":
            return Key.DOWN
        if skill.skill.arrow == "side":
            return Key[at.stop.face.upper()] if at.stop.face is not None else self._facing or Key.RIGHT
        turns = skill.skill.kind is SkillKind.ATTACK and at.toward != self._facing
        return at.toward if turns else None

    def _stimulus(self, ns: int) -> int | None:
        return ns if self._p.use_stimulus else None

    def _sent(self, got: Result["ActionRecord", InputError]) -> tuple[int | None, InputError | None]:
        """When the keys were up again, or why nothing went out. The third refusal in a row ends the run."""
        if is_successful(got):
            self._refused = 0
            return got.unwrap().report.done_ns, None
        error = got.failure()
        if not self._ending():
            self._refused += 1
            if self._refused == REFUSED_IN_A_ROW:
                self._over = True
                self._p.link_failed(f"the board refused three key presses in a row ({error.name})")
        return None, error

    # --- waiting

    def _hold_and_drink(self, at: _At) -> None:
        """Rows 1 and 2 until neither applies."""
        drinks, asked_ns = 0, None
        while (seen := self._look(at, asked_ns)) is not None:
            action, asked_ns = seen.action, None
            if action is not None and action.kind is ActionKind.HOLD:
                self._hold(at, seen)
                asked_ns = seen.asked_ns  # the picture that ended the hold is newer than the question
            elif drinks == MAX_IDLE_DRINKS:
                return
            elif action is not None:
                if self._act(at, seen, action, seen.now_ns) is None:
                    drinks += 1
            elif at.before_interact and self._next_drink_waits(seen):
                self._clock.sleep(SLICE_S)
            else:
                return

    def _next_drink_waits(self, seen: _Seen) -> bool:
        """HP is still under the limit for a rune, and only the potion before is not yet over."""
        state = seen.state
        return (state is not None and state.hp is not None and self._opened and self._rules.hp_drink
                and state.hp < self._rules.hp_before_rune and not self._drinks["hp"].ready(seen.now_ns, state))

    def _hold(self, at: _At, seen: _Seen) -> None:
        """Row 1: no key until a picture shows that one may go out. One line in the log, however it ends."""
        assert seen.action is not None
        t0, first = self._clock.now_ns(), seen.action.why
        self._exp.tick(t0, None, False)
        self._pace.spoil()
        last_ns = 0 if seen.state is None else seen.state.t_ns
        while not self._ending():
            newer = self._wait_newer(last_ns)
            last_ns = last_ns if newer is None else newer.t_ns
            if self._ending():
                break
            self._p.safety.check()
            if self._ending():
                break
            now = self._clock.now_ns()
            reason = unsure(self._hud.latest(), now)
            if reason is None:
                break
            if now - t0 >= HOLD_BACKSTOP_S * 1e9:
                self._end(StopCause.HUD_UNREADABLE,
                          f"Helix waited {HOLD_BACKSTOP_S:g} s and could not go on, because {reason}.")
        self._write(HoldRecord(t0, at.lap, at.leg, at.pos, first, self._clock.now_ns()))

    def _wait_newer(self, after_ns: int) -> "HudState | None":
        """Waits up to one slice for a picture taken after `after_ns`."""
        began_ns = self._clock.now_ns()
        state = self._hud.wait_newer(after_ns, SLICE_S)
        if state is None and self._clock.now_ns() - began_ns < SLICE_S * 1e9 / 2:
            self._clock.sleep(SLICE_S)  # a watch that has ended answers at once
        return state

    # --- the end

    def _ending(self) -> bool:
        return self._over or self._stop.is_set()

    def _end(self, cause: StopCause, text: str) -> None:
        self._over = True
        self._p.safety.report(cause, text)

    def _write(self, record: FarmRecord) -> None:
        if not is_successful(self._p.log.write(record)) and not self._log_failed:
            self._log_failed = True
            self._p.say("a line of farm.jsonl could not be written; the run goes on, its log is not complete")


def _went(move: "MoveEntry") -> bool:
    """The move went the way it was sent."""
    if move.input != "ok" or move.settled is None:
        return False
    right, down = move.settled[0] - move.pos[0], move.settled[1] - move.pos[1]
    way = Key.DOWN.name if move.kind == MoveKind.DROP else move.direction
    return {"LEFT": -right, "RIGHT": right, "UP": -down, "DOWN": down}.get(way or "", 0) >= PROOF_PX


def _worth_a_line(old: HudRecord, new: HudRecord) -> bool:
    def changed(a: float | None, b: float | None, step: float) -> bool:
        return a is not b if a is None or b is None else abs(b - a) >= step

    return (new.t_ns - old.t_ns >= HUD_EVERY_S * 1e9 or changed(old.hp, new.hp, HUD_STEP)
            or changed(old.mp, new.mp, HUD_STEP) or changed(old.exp, new.exp, HUD_STEP)
            or changed(old.level, new.level, 1) or (old.exp_points is None) != (new.exp_points is None))
