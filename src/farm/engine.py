"""The farming engine (DES-B2a 2.2, 2.6, 2.7): at each decision point one look at the game, the first row of the farm's
table that applies (`choose`), and that one action: one between two moves, at a stop one after the other until none is
left. Everything runs on route-run, without a lock; another thread only
sets `EngineParts.stop`.

What holds for every key the engine sends:
- none begins after `stop` is set, nor after the engine itself has asked for the end (`_ending`);
- it is decided on a picture taken after the question (`_look`), so never on one from before a window opened, another
  window came to the front or a potion worked. With no such picture in 2 s, `unsure` turns the question into a hold;
- the lock of a cast is waited out here, because the game loses a move key pressed during it, and the reaction to the
  next cast begins at its end (`_free_ns`).

A call that has nothing to do sends nothing, waits for nothing and writes nothing but the HUD line of each second: the
walker's rhythm stays as measured.
"""
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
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
from src.farm.records import (
    CastRecord,
    DrinkRecord,
    FarmRecord,
    HoldRecord,
    HudRecord,
    RuneSeenRecord,
    RuneVisitRecord,
)
from src.farm.safety import StopCause, unsure
from src.farm.status import FarmStatus, Mode
from src.input.link import InputError
from src.input.protocol import Key, key_name
from src.input.timing import TimingModel
from src.profile.active_kit import DEFAULT_LOCK_MS
from src.route.leg_log import LegOutcome
from src.route.planner import MoveKind
from src.route.walker import BetweenLegs, BetweenMoves, HookDid, LapStep
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.policy import FarmFacts, RuneStep, RuneView

if TYPE_CHECKING:
    from src.farm.farm_log import FarmLog
    from src.farm.plan import FarmPlan, StopPlan
    from src.farm.safety import SafetyMonitor
    from src.input.input_layer import ActionRecord, InputLayer
    from src.profile.active_kit import ActiveKit, ActiveSkill
    from src.profile.profile import Profile
    from src.route.leg_log import MoveEntry
    from src.route.ports import Clock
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
STOP_MAX_S = 10.0        # casts and loot in one turn at a stop [first value]; the walker's leg has 20 s
EXP_LINE_S = 1.0         # the longest wait for a readable EXP at the border of a rune visit
SEND_S = 0.37            # reaction 0.23, hold 0.12, link 0.02: what an attack takes besides its lock, before one was timed
_NO_SKILL = frozenset({MoveKind.WALK, MoveKind.DROP, MoveKind.JUMP_OFF})  # every other kind is the movement skill
_KEYS = frozenset({ActionKind.DRINK, ActionKind.CAST, ActionKind.LOOT})
_NO_LINK = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})
ENDS_THE_RUN = frozenset({AttemptOutcome.NO_ROUTE, AttemptOutcome.LINK_DOWN, AttemptOutcome.BAD_MINIMAP,
                           AttemptOutcome.STOPPED})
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
    # a turn at a stop
    at_stop: bool = False
    extras: int = 0                # so many of `attacks_left` are extra ones, the last ones
    casts: bool = True
    loot: bool = False
    visits: bool = False           # a rune may be visited now
    before_rune: bool = False      # of the skills only those that go out just before a visit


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
        self._richest = max((s for s in parts.plan.stops if s.attacks > 0), key=lambda s: s.spawn_points, default=None)

        self._over = False                   # the engine has asked for the end of the run
        self._mode = Mode.FARM
        self._opened = parts.measuring       # a move of this run had its effect, so the keys reach the game
        self._facing: Key | None = None      # LEFT, RIGHT, None = unknown
        self._turned_ns = 0                  # when an arrow of the engine last turned her
        self._last: BetweenMoves | None = None  # the newest call of `between_moves` in this leg
        self._last_sent = False              # and it left the move to the walker
        self._attack_due = False             # the draw for the move of `_last`, until an attack went out; without a farm
                                             # file: the movement skill moved her, no attack has followed yet (H260)
        self._refused = 0                    # presses in a row
        self._leg_at = (0, 0)                # lap and leg of the newest `between_legs`
        self._free_ns = 0                    # when the last key was done, its lock too, or the last hold ended
        self._target: StopPlan | None = None  # stop 1, from a solved rune to the end of the wait there
        self._restart = False                # the lap begins again at stop 1
        self._rune_no: int | None = None     # the rune that `_slots_done` is about
        self._slots_done = 0                 # legs that reached their stop since the last visit of it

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
        may_attack = self._target is None if self._p.plan.after_move_skill else self._attack_due
        turns = direction in (Key.LEFT, Key.RIGHT) and not self._p.plan.after_move_skill
        at = _At(ev.lap, ev.leg, ev.pos, self._target or self._p.plan.stop_for(ev.lap, ev.leg), ev.settled, self._mode,
                 attacks_left=int(may_attack and self._mode is Mode.FARM), toward=direction if turns else None)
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
        """The turn at the end of a leg: takes in the leg, then acts until nothing is left to do here. A leg that did not
        reach its stop gets no attack, no loot and no skill that belongs to the stop."""
        after_move_skill = self._p.plan.after_move_skill
        # False: the newest call came after the leg's last move and kept the walker from the next, so `_attack_due` holds
        unasked = self._last is None or self._last_sent
        self._follow_leg(ev)
        if after_move_skill and unasked:
            self._attack_due = bool(ev.record.moves) and _by_move_skill(ev.record.moves[-1])
        reached = ev.record.outcome is LegOutcome.REACHED
        stop = self._p.plan.stop_for(ev.lap, ev.leg)
        extras = self._pace.extra() if reached and stop is self._richest else 0
        settled = [move.settled for move in ev.record.moves if move.settled is not None]
        attacks = 1 if after_move_skill else stop.attacks + extras
        at = _At(ev.lap, ev.leg, settled[-1] if settled else ev.record.dst, stop if reached else replace(stop, place=()),
                 True, self._mode, attacks_left=attacks if reached else 0,
                 toward=None if stop.face is None else Key[stop.face.upper()], at_stop=True, extras=extras,
                 loot=reached and self._p.profile.loot == "key", visits=True)
        spent_ns = 0
        while (seen := self._next(at)) is not None and seen.action is not None:
            action = seen.action
            if action.kind is ActionKind.RUNE:
                return self._visit(ev, at)
            if action.kind is ActionKind.END_RUNE:
                tries = f"{self._view.tries} {'try' if self._view.tries == 1 else 'tries'}"
                return self._end(StopCause.RUNE_UNSOLVED, "The rune on the map was not solved within"
                                 f" {self._p.policy.rune_end_min:g} minutes, after {tries}.")
            began_ns, casts = max(ev.record.end_ns, self._free_ns), self._casts
            error = self._act(at, seen, action, ev.record.end_ns)
            if action.kind is ActionKind.DRINK or error is not None:
                continue
            spent_ns += self._free_ns - began_ns
            if action.kind is ActionKind.LOOT:
                at = replace(at, loot=False)
            elif after_move_skill:
                pass  # no count: the attack is due once, every other one has its cooldown
            elif self._casts > casts and action.skill is not None and action.skill.skill.kind is SkillKind.ATTACK:
                at = replace(at, attacks_left=at.attacks_left - 1)
            if spent_ns >= STOP_MAX_S * 1e9:
                at = replace(at, attacks_left=0, loot=False, casts=False)

    def next_rotation(self, ev: BetweenLegs) -> LapStep:
        """After a solved rune and the wait at stop 1 the rotation begins again there."""
        if not self._restart:
            return LapStep.GO_ON
        self._restart = False
        self._pace.spoil()
        return LapStep.RESTART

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

    # --- a rune visit

    def _visit(self, ev: BetweenLegs, at: _At) -> None:
        """The skills for a visit, the visit and its line, and after a solve the way to stop 1 with the wait there."""
        rune, view = self._p.rune, self._view
        assert rune is not None and view.rune is not None and view.first_seen_ns is not None  # or `decide` gives no GO
        at = replace(at, attacks_left=0, casts=True, loot=False, visits=False)  # also when the stop's time is used up
        while (seen := self._next(replace(at, before_rune=True))) is not None and seen.action is not None:
            self._act(at, seen, seen.action, ev.record.end_ns)
        self._exp_line(at, self._clock.now_ns() - round(EXP_LINE_S * 1e9))
        if self._ending():
            return
        self._mode = Mode.RUNE
        self._pace.spoil()
        t0 = self._clock.now_ns()
        self._exp.tick(t0, None, False)
        result = rune.visit(ev, self._p.policy.limit())
        end_ns = self._clock.now_ns()
        self._mode = Mode.FARM
        self._over = self._over or result.outcome in ENDS_THE_RUN
        self._write(RuneVisitRecord(t0, ev.lap, ev.leg, at.pos, view.rune, view.first_seen_ns, end_ns, result.attempts,
                                    result.tries, result.outcome.value))
        self._last, self._facing, self._slots_done = None, None, 0
        self._exp.visit_ended()
        self._exp_line(at, end_ns)
        if result.outcome is AttemptOutcome.SOLVED:
            self._runes_solved += 1
            if self._p.policy.after_rune_wait_s > 0 and not self._ending():
                self._way_after_solve(ev, rune)

    def _way_after_solve(self, ev: BetweenLegs, rune: RuneSide) -> None:
        """To stop 1 and the wait there. No attack: only the hold, the potions and the skills that are kept up."""
        stop = self._target = self._p.plan.stops[0]
        got = rune.walk_to_stop(ev, stop.pos)
        self._last = self._facing = None  # its last move was in no call of `between_moves`
        self._over = self._over or got in ENDS_THE_RUN
        if got is None:
            at = _At(ev.lap, ev.leg, stop.pos, stop, True, Mode.FARM, at_stop=True)
            came_ns = self._clock.now_ns()
            until_ns = came_ns + round(self._p.policy.after_rune_wait_s * 1e9)
            while self._clock.now_ns() < until_ns and (seen := self._next(at)) is not None:
                if seen.action is not None:
                    self._act(at, seen, seen.action, came_ns)
                elif (left_ns := until_ns - self._clock.now_ns()) > 0:
                    self._clock.sleep(min(SLICE_S, left_ns / 1e9))
            self._restart = not self._ending()
        self._target = None

    def _exp_line(self, at: _At, after_ns: int) -> None:
        """One HUD line with EXP at a border of a visit, from a picture taken after `after_ns`: nobody looks during most
        of a visit, and `measure/compare.py` counts the EXP from one border on."""
        until_ns = self._clock.now_ns() + round(EXP_LINE_S * 1e9)
        while not self._ending() and self._clock.now_ns() < until_ns:
            state = self._wait_newer(after_ns)
            if state is None:
                continue
            if state.level is not None and state.exp_points is not None:
                self._hud_to_log(state, at, always=True)
                return
            after_ns = state.t_ns
            self._hold_and_drink(replace(at, mode=Mode.RUNE))  # nobody has looked at HP since the visit's last try

    def _rune_step(self, now: int) -> RuneStep:
        view = self._view
        if view.rune != self._rune_no:
            self._rune_no, self._slots_done = view.rune, 0
        return self._p.policy.decide(view, FarmFacts(now, self._slots_done // len(self._p.plan.stops),
                                                     self._exp.farmed_s, self._exp.came))

    def _waits_for_the_policy(self, now: int) -> bool:
        """A rune older than the policy's limit explains missing EXP; `decide` ends the run then, not `NO_EXP`."""
        view = self._view
        return (view.present and view.first_seen_ns is not None
                and now - view.first_seen_ns >= self._p.policy.rune_end_min * 60e9)

    # --- one look

    def _next(self, at: _At) -> _Seen | None:
        """The next look that is no hold; the holds before it are waited out. None = the run is ending."""
        asked_ns = None
        while (seen := self._look(at, asked_ns)) is not None and seen.action is not None \
                and seen.action.kind is ActionKind.HOLD:
            self._hold(at, seen)
            asked_ns = seen.asked_ns  # the picture that ended the hold is newer than the question
        return seen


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
        if self._waits_for_the_policy(now):
            self._exp.quiet_s = 0.0  # once the rune is gone she has the whole time again
        if self._attacks and not self._p.measuring and self._exp.quiet_s >= NO_EXP_S:
            self._end(StopCause.NO_EXP, f"Helix saw no EXP come in for {NO_EXP_S:g} s.")
            return None
        if self._status_ns is None or now - self._status_ns >= STATUS_EVERY_S * 1e9:
            self._status_ns = now
            self._p.on_status(self.status())
        drink_ok = (False, False) if state is None else (self._drinks["hp"].ready(now, state),
                                                         self._drinks["mp"].ready(now, state))
        where = Where(now, at.at_stop, at.stop, at.settled, self._opened, at.attacks_left, at.casts, at.loot, drink_ok,
                      at.before_interact)
        due = self._book.due(now)
        if self._p.plan.after_move_skill and not self._attack_due:
            due = tuple(s for s in due if not _once_a_move(s))
        if at.before_rune:
            due = tuple(s for s in due if s.skill.before_rune)
        rune = self._rune_step(now) if at.visits else RuneStep.FARM
        action = choose(state, due, rune, at.mode, where, self._rules)
        if action is not None and action.what is not None and self._drinks[action.what].spent:
            self._end(StopCause.SUPPLIES, _SPENT[action.what])
            return None
        return _Seen(now, state, action)

    def _take_in(self, state: "HudState | None", now: int, at: _At) -> None:
        """Feeds the counters and writes what is new."""
        self._lap = at.lap
        farming = (self._opened and self._attacks and not self._p.measuring and at.mode is Mode.FARM
                   and self._target is None)
        self._exp.tick(now, state, farming)
        if state is not None and (self._state is None or state.t_ns > self._state.t_ns):
            self._state = state
            self._drinks["hp"].see(state.hp, state.t_ns)
            self._drinks["mp"].see(state.mp, state.t_ns)
            self._hud_to_log(state, at)
            self._compare_level(state.level)
        if self._p.rune is not None and at.asks_rune:
            view = self._view = self._p.rune.view()
            if (view.present and view.rune is not None and view.first_seen_ns is not None
                    and view.rune not in self._runes_written):
                self._runes_written.add(view.rune)
                self._write(RuneSeenRecord(now, at.lap, at.leg, at.pos, view.rune, view.first_seen_ns))

    def _hud_to_log(self, state: "HudState", at: _At, always: bool = False) -> None:
        line = HudRecord(state.t_ns, at.lap, at.leg, at.pos, state.hp, state.mp, state.exp, state.level, state.exp_points)
        old = self._hud_line
        if old is None or (always and old.t_ns != line.t_ns) or _worth_a_line(old, line):
            self._hud_line = line
            self._write(line)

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
        if self._p.plan.after_move_skill:
            if last is None or gone != 0:
                self._attack_due = (gone == 1 and last is not None and self._last_sent
                                    and last.next_move.kind not in _NO_SKILL and last.next_move.direction is not None
                                    and _went_way(last.next_move.direction.name, last.pos, ev.pos))
        elif last is None or gone != 0:
            self._attack_due = (self._target is None
                                and bool(self._p.rng.random() < self._p.plan.stop_for(ev.lap, ev.leg).move_attack))
        self._last, self._last_sent = ev, False

    def _follow_leg(self, ev: BetweenLegs) -> None:
        """The proof of a move, which way she faces, the legs since a visit and the start of a lap."""
        again = self._leg_at == (ev.lap, ev.leg)  # a leg that was tried again
        self._last, self._leg_at = None, (ev.lap, ev.leg)
        self._opened = self._opened or any(_went(move) for move in ev.record.moves)
        for move in ev.record.moves:
            if move.input == "ok" and move.direction in ("LEFT", "RIGHT") and move.t_ns > self._turned_ns:
                self._facing = Key[move.direction]
        self._slots_done += ev.record.outcome is LegOutcome.REACHED
        if ev.lap > 0 and ev.leg == 0 and not again:
            self._pace.lap_starts(ev.record.start_ns)

    # --- acting

    def _act(self, at: _At, seen: _Seen, action: Action, stimulus_ns: int) -> InputError | None:
        """Sends one action, for a cast or the loot key as a reaction to `stimulus_ns` or to the end of the key before,
        whichever is later. None = it went out. An attack at a stop that holds its own up or down cannot hold the arrow
        that turns her too: then that arrow goes out alone, and the attack is asked for again."""
        if self._ending():
            return InputError.ABORTED
        assert seen.state is not None  # a key is never asked for without a picture
        if action.what is not None:
            return self._drink(at, seen, seen.state, action.what)
        stimulus_ns = max(stimulus_ns, self._free_ns)
        if action.kind is ActionKind.LOOT:
            key = self._p.profile.pickup_key
            assert key is not None  # the profile's reader asks for it with loot = "key"
            return self._sent(self._p.layer.tap(key, self._stimulus(stimulus_ns)))[1]
        skill = action.skill
        assert skill is not None
        if (at.at_stop and at.toward is not None and at.toward != self._facing
                and skill.skill.kind is SkillKind.ATTACK and skill.skill.arrow in ("up", "down")):
            done_ns, error = self._sent(self._p.layer.tap(at.toward, self._stimulus(stimulus_ns)))
            if done_ns is not None:
                self._facing, self._turned_ns = at.toward, done_ns
            return error
        return self._cast(at, seen.now_ns, skill, action.why, stimulus_ns)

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
        got = self._p.layer.cast(skill.key, hold_with=arrow, stimulus_ns=self._stimulus(stimulus_ns))
        done_ns, error = self._sent(got)
        facing = arrow if done_ns is not None and arrow in (Key.LEFT, Key.RIGHT) else self._facing
        self._write(CastRecord(now, at.lap, at.leg, at.pos, skill.skill.id, key_name(skill.key), why, done_ns,  # pyright: ignore[reportArgumentType]
                               None if error is None else error.name,
                               None if facing is None else "left" if facing is Key.LEFT else "right",
                               None if done_ns is None else _down_ns(got.unwrap(), skill.key)))
        if done_ns is None:
            return error
        self._book.cast(skill, done_ns)
        self._casts += 1
        if arrow in (Key.LEFT, Key.RIGHT):
            self._facing, self._turned_ns = arrow, done_ns
        free_ns = self._free_ns = done_ns + skill.lock_ms * 1_000_000
        if skill.skill.kind is SkillKind.ATTACK:
            if not self._p.plan.after_move_skill or _once_a_move(skill):
                self._attack_due = False
            self._pace.attack_took((free_ns - stimulus_ns) / 1e9, extra=at.attacks_left <= at.extras)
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
            self._free_ns = got.unwrap().report.done_ns
            return self._free_ns, None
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
        drinks = 0
        while (seen := self._next(at)) is not None:
            if drinks == MAX_IDLE_DRINKS:
                return
            if seen.action is not None:
                if self._act(at, seen, seen.action, seen.now_ns) is None:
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
        self._free_ns = self._clock.now_ns()  # nobody reacts to what was under the window before it closed
        self._write(HoldRecord(t0, at.lap, at.leg, at.pos, first, self._free_ns))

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


def _down_ns(action: "ActionRecord", key: Key) -> int:
    """When `key` went down, on the PC's clock: the report's end less what the board still had to play after that step."""
    steps = action.plan.steps
    first = next(i for i, step in enumerate(steps) if step.mask & key)
    return action.report.done_ns - sum(step.delta_100us for step in steps[first + 1:]) * 100_000


def _once_a_move(skill: "ActiveSkill") -> bool:
    """With `after_move_skill`: this attack waits for the movement skill. One with a cooldown goes whenever it is ready."""
    return skill.skill.kind is SkillKind.ATTACK and (skill.skill.role is Role.FILLER or not skill.cooldown_s)


def _went(move: "MoveEntry") -> bool:
    """The move went the way it was sent."""
    if move.input != "ok" or move.settled is None:
        return False
    return _went_way(Key.DOWN.name if move.kind == MoveKind.DROP else move.direction, move.pos, move.settled)


def _by_move_skill(move: "MoveEntry") -> bool:
    return move.kind not in _NO_SKILL and _went(move)


def _went_way(way: str | None, start: tuple[int, int], end: tuple[int, int]) -> bool:
    right, down = end[0] - start[0], end[1] - start[1]
    return {"LEFT": -right, "RIGHT": right, "UP": -down, "DOWN": down}.get(way or "", 0) >= PROOF_PX


def _worth_a_line(old: HudRecord, new: HudRecord) -> bool:
    def changed(a: float | None, b: float | None, step: float) -> bool:
        return a is not b if a is None or b is None else abs(b - a) >= step

    return (new.t_ns - old.t_ns >= HUD_EVERY_S * 1e9 or changed(old.hp, new.hp, HUD_STEP)
            or changed(old.mp, new.mp, HUD_STEP) or changed(old.exp, new.exp, HUD_STEP)
            or changed(old.level, new.level, 1) or (old.exp_points is None) != (new.exp_points is None))
