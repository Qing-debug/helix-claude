"""The farming engine between the walker's moves (`src/farm/engine.py`, DES-B2a unit E3).

The real `InputLayer`, `choose`, `unsure` and counters on a `SimClock`; the board, the pictures, the safety monitor and
the rune side are stand-ins. The pictures come every PERIOD_S and show a farm that gains EXP, except where a test says so.
"""
import dataclasses
import random
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import numpy as np
import pytest
from fakes import STOP, active, kit, seen
from returns.primitives.exceptions import UnwrapFailedError
from returns.result import Failure, Result, Success

from src.classes.classes import Kanna
from src.classes.kit import Role, SkillKind
from src.controller.controller import MapleAgent
from src.farm.engine import HOLD_BACKSTOP_S, SLICE_S, EngineParts, FarmEngine
from src.farm.plan import FarmPlan
from src.farm.records import CastRecord, DrinkRecord, FarmRecord, HoldRecord, HudRecord, RuneSeenRecord, RuneVisitRecord
from src.farm.safety import StopCause
from src.input import input_layer
from src.input.input_layer import InputLayer
from src.input.link import InputError, SendReport
from src.input.protocol import Done, Key, MoveKeys
from src.input.timing import TimingModel
from src.profile.profile import Profile
from src.route.leg_log import LegOutcome, LegRecord, MemorySink, MoveEntry
from src.route.params import MovementParams
from src.route.planner import Move, MoveKind
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import BetweenLegs, BetweenMoves, HookDid, LapStep, RouteWalker, WalkerConfig
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.policy import RunePolicy, RuneView
from src.rune_solver.trip import TripResult
from src.screen.types import HudState

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
S = 1_000_000_000
PERIOD_S = 0.2
PRESS_S = 0.1
ATTACK, BUFF = active("hit"), active("buff", SkillKind.KEEP_UP, duration_s=60.0)
PROFILE = Profile("test", "made_up", 50, {}, MoveKeys(), Key.SPACE, None, {}, {}, {}, hp_key=Key.PAGE_UP,
                  mp_key=Key.PAGE_DOWN)
ALWAYS, NEVER = dataclasses.replace(STOP, move_attack=1.0), dataclasses.replace(STOP, move_attack=0.0)
BAD = {"title_active": False}


class StopClock(SimClock):
    """Sets `stop` once the time reaches `stop_ns`, as another thread does."""

    def __init__(self) -> None:
        super().__init__(100 * S)
        self.stop, self.stop_ns = threading.Event(), 1 << 62

    def advance(self, ns: int) -> None:
        super().advance(ns)
        if self.now_ns() >= self.stop_ns:
            self.stop.set()


class Board:
    """Plays a schedule in PRESS_S. `refuse` = the errors of the next presses."""

    def __init__(self, clock: SimClock) -> None:
        self.clock, self.refuse = clock, list[InputError]()
        self.played: list[tuple[int, Key]] = []  # when, and every key of the schedule
        self.asked = 0
        self.steps: list[Any] = []  # of the last schedule played

    def play(self, steps: Any) -> Result[SendReport, InputError]:
        self.asked += 1
        if self.refuse:
            return Failure(self.refuse.pop(0))
        keys = Key(0)
        for step in steps:
            keys |= step.mask
        self.played.append((self.clock.now_ns(), keys))
        self.steps = list(steps)
        self.clock.sleep(PRESS_S)
        return Success(SendReport(1, 1, 2, 3, self.clock.now_ns(), None, Done(1, 0, None, 0, 0, ())))

    def release_all(self) -> Result[SendReport, InputError]:
        return Failure(InputError.NOT_CONNECTED)


class FakeHud:
    """A picture every PERIOD_S until `stalls_ns`, with the fields of `shows(seconds since the start)`."""

    def __init__(self, clock: SimClock) -> None:
        self.clock, self.t0 = clock, clock.now_ns()
        self.shows: Callable[[float], dict[str, Any]] = lambda t: {}
        self.stalls_ns, self.ended, self.calls = 1 << 62, False, 0
        self.given: HudState | None = None

    def _newest(self) -> int:
        """The number of the newest picture."""
        return (min(self.clock.now_ns(), self.stalls_ns) - self.t0) // round(PERIOD_S * S)

    def latest(self) -> HudState:
        t_s = self._newest() * PERIOD_S
        self.given = seen(t_ns=self.t0 + round(t_s * S), **{"exp_points": 1000 + int(t_s), **self.shows(t_s)})
        return self.given

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        self.calls += 1
        assert self.calls < 100_000, "the engine spins"
        if self.ended:
            return None
        until = self.clock.now_ns() + round(timeout_s * S)
        next_ns = self.t0 + round(((after_ns - self.t0) // round(PERIOD_S * S) + 1) * PERIOD_S * S)
        comes = next_ns <= min(until, self.stalls_ns)
        self.clock.advance(max(0, (next_ns if comes else until) - self.clock.now_ns()))
        return self.latest() if comes else None


class Rig:
    def __init__(self, *skills: Any, stop: Any = NEVER, opened: bool = True, rune: Any = None, stimulus: bool = False,
                 measuring: bool = False, stops: Any = None, board: Any = None, policy: RunePolicy | None = None,
                 profile: Profile = PROFILE, after_move_skill: bool = False) -> None:
        self.clock = StopClock()
        self.stop = self.clock.stop
        self.board = Board(self.clock) if board is None else board(self.clock)
        self.hud = FakeHud(self.clock)
        self.lines: list[FarmRecord] = []
        self.said: list[str] = []
        self.lost: list[str] = []
        self.ends: list[tuple[StopCause, str]] = []
        self.check: Callable[[], None] = lambda: None
        safety = SimpleNamespace(check=lambda: self.check(), report=self._report)
        log = SimpleNamespace(write=lambda record: Success(self.lines.append(record)))
        plan = FarmPlan("m.csv", "", (200, 100), "made_up", stops or (stop, stop), None, (), None,
                        after_move_skill)
        self.layer = InputLayer(self.board, TimingModel(np.random.default_rng(1)), stopped=self.stop.is_set)
        parts = EngineParts(self.layer, self.clock, cast(Any, self.hud), cast(Any, safety), plan, kit(*skills), profile, True,
                            policy or RunePolicy(), rune, cast(Any, log), self.said.append, lambda status: None, self.lost.append,
                            self.stop, stimulus, np.random.default_rng(2), measuring)
        self.engine = FarmEngine.make(parts).unwrap()
        if opened:
            self.leg(MoveEntry(1, (50, 50), "teleport", "UP", None, 1.0, "ok", (50, 40)))

    def _report(self, cause: StopCause, text: str) -> None:
        self.ends.append((cause, text))
        self.stop.set()

    def leg(self, *moves: MoveEntry) -> None:
        """Takes in a leg without the turn at its stop, which casts."""
        self.engine._follow_leg(self._leg(0, 0, LegOutcome.REACHED, moves))  # pyright: ignore[reportPrivateUsage]

    def turn(self, lap: int = 1, leg: int = 0, outcome: LegOutcome = LegOutcome.REACHED, *moves: MoveEntry,
             walk_s: float = 1.0) -> LapStep:
        """A leg of `walk_s` and what the walker asks at its end."""
        self.clock.sleep(walk_s)
        ev = self._leg(lap, leg, outcome, moves, round(walk_s * S))
        self.engine.between_legs(ev)
        return self.engine.next_rotation(ev)

    def _leg(self, lap: int, leg: int, outcome: LegOutcome, moves: tuple[MoveEntry, ...], took_ns: int = 1) -> BetweenLegs:
        now = self.clock.now_ns()
        return BetweenLegs(lap, leg, LegRecord(lap, leg, None, (50, 40), now - took_ns, now, outcome, moves, 0, 0, 0))

    def ask(self, sent: int = 0, direction: Key | None = Key.LEFT, *, settled: bool = True) -> HookDid:
        return self.engine.between_moves(BetweenMoves(1, 0, sent, (50, 40), self.clock.now_ns(),
                                                      Move(MoveKind.TELEPORT, direction, None), settled))

    def at(self, sent: int, pos: tuple[int, int], move: Move) -> HookDid:
        """A call of `between_moves` where she stands at `pos` and `move` comes next."""
        self.clock.sleep(PERIOD_S)
        return self.engine.between_moves(BetweenMoves(1, 0, sent, pos, self.clock.now_ns(), move, True))

    def of(self, kind: type) -> list[Any]:
        return [line for line in self.lines if type(line) is kind]

    @property
    def keys(self) -> list[Key]:
        return [keys for _, keys in self.board.played]


# --- potions and casts

def test_potion_goes_out_at_the_next_call_when_hp_is_low():
    rig = Rig()
    assert rig.ask() is HookDid.NOTHING
    rig.hud.shows = lambda t: {"hp": 0.4}
    rig.clock.sleep(PERIOD_S)
    assert rig.ask() is HookDid.ACTED
    assert rig.keys == [Key.PAGE_UP]
    drink, = rig.of(DrinkRecord)
    assert (drink.what, drink.before, drink.error, drink.done_ns) == ("hp", 0.4, None, rig.clock.now_ns())


@pytest.mark.parametrize("move, casts", [
    (MoveEntry(1, (50, 40), "teleport", "LEFT", None, 1.0, "ok", (47, 40)), True),
    (MoveEntry(1, (50, 40), "teleport", "LEFT", None, 1.0, "ok", (48, 40)), False),
    (MoveEntry(1, (50, 40), "teleport", "RIGHT", None, 1.0, "ok", (47, 40)), False),
    (MoveEntry(1, (50, 40), "teleport", "LEFT", None, 1.0, "LINK_LOST", (47, 40)), False),
    (MoveEntry(1, (50, 40), "teleport", "UP", None, 1.0, "ok", (50, 37)), True),
    (MoveEntry(1, (50, 40), "drop", None, None, 1.0, "ok", (50, 43)), True),
], ids=["3-px", "2-px", "the-other-way", "refused", "up", "drop"])
def test_no_cast_before_a_proved_move(move, casts):
    rig = Rig(BUFF, opened=False)
    rig.hud.shows = lambda t: {"hp": 0.4}
    assert rig.ask() is HookDid.NOTHING
    rig.leg(move)
    assert rig.ask() is (HookDid.ACTED if casts else HookDid.NOTHING)
    assert bool(rig.board.played) is casts


def test_one_attack_per_planned_move_and_one_draw():
    rig, moves = Rig(ATTACK, stop=STOP), 2000  # move_attack = 0.5
    bad_until = 0.0
    rig.hud.shows = lambda t: BAD if t < bad_until else {}
    for sent in range(moves):
        bad_until = (rig.clock.now_ns() - rig.hud.t0) / S + 0.3
        rig.clock.sleep(PERIOD_S)
        assert rig.ask(sent) is HookDid.HELD
        while rig.ask(sent) is not HookDid.NOTHING:
            pass
    assert len(rig.of(HoldRecord)) == moves
    assert {cast.why for cast in rig.of(CastRecord)} == {"move_attack"}
    assert 0.47 * moves <= len(rig.keys) <= 0.53 * moves


# --- no farm file: one attack after every teleport (H260)

FILLER = active("q", role=Role.FILLER)
LEFT, WALK = Move(MoveKind.TELEPORT, Key.LEFT, None), Move(MoveKind.WALK, Key.LEFT, 300.0)


@pytest.mark.parametrize("move, end, attacks", [
    (LEFT, (37, 40), 1), (Move(MoveKind.TELEPORT, Key.UP, None), (50, 28), 1),
    (Move(MoveKind.TELEPORT, Key.DOWN, None), (50, 52), 1), (LEFT, (48, 40), 0), (WALK, (37, 40), 0),
    (Move(MoveKind.DROP, None, None), (50, 52), 0),
], ids=["left", "up", "down", "did-nothing", "walk", "drop"])
def test_one_attack_after_a_teleport_that_moved_her(move, end, attacks):
    rig = Rig(FILLER, stop=ALWAYS, after_move_skill=True)
    assert rig.at(0, (50, 40), move) is HookDid.NOTHING  # she has not teleported yet
    assert [rig.at(1, end, LEFT) for _ in range(3)].count(HookDid.ACTED) == attacks
    assert rig.keys == [Key.A] * attacks  # no arrow turns her


def test_the_last_teleport_of_a_leg_gets_its_attack_at_the_stop():
    rig = Rig(FILLER, after_move_skill=True)
    for lap, end, attacks in ((1, 37, 1), (2, 49, 1), (3, 37, 2)):
        rig.engine.between_moves(BetweenMoves(lap, 0, 0, (50, 40), rig.clock.now_ns(), LEFT, True))
        rig.turn(lap, 0, LegOutcome.REACHED, MoveEntry(1, (50, 40), "teleport", "LEFT", None, 1.0, "ok", (end, 40)))
        assert len(rig.keys) == attacks
    rig.turn(4, 0, LegOutcome.REACHED)  # she stood there already
    assert len(rig.keys) == 2


def test_a_skill_with_a_cooldown_does_not_take_the_place_of_the_attack():
    rig = Rig(FILLER, active("d", cooldown_s=12.0), after_move_skill=True)
    assert rig.at(0, (50, 40), LEFT) is HookDid.ACTED  # no teleport yet
    assert rig.at(0, (50, 40), LEFT) is HookDid.NOTHING
    rig.clock.sleep(13)
    while rig.at(1, (37, 40), LEFT) is HookDid.ACTED:
        pass
    assert [line.skill for line in rig.of(CastRecord)] == ["d", "d", "q"]


def test_no_cast_while_she_still_moves():
    assert Rig(BUFF).ask(settled=False) is HookDid.NOTHING


def test_lock_is_waited_before_acted_returns():
    rig = Rig(BUFF)
    assert rig.ask() is HookDid.ACTED
    cast_line, = rig.of(CastRecord)
    assert (cast_line.skill, cast_line.key, cast_line.why, cast_line.error) == ("buff", "A", "keep_up", None)
    assert rig.clock.now_ns() == cast_line.done_ns + 900_000_000
    assert rig.ask() is HookDid.NOTHING  # it lasts 60 s


def test_t_ns_of_a_cast_and_a_drink_is_the_decision(monkeypatch):
    rig = Rig(BUFF, stimulus=True)
    monkeypatch.setattr(input_layer, "_clock", rig.clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", rig.clock.sleep)
    monkeypatch.setattr(TimingModel, "reaction", lambda self: 300.0)
    rig.clock.sleep(0.05)
    rig.hud.shows = lambda t: {"hp": 0.4}
    read_ns = rig.clock.now_ns()
    assert rig.ask() is HookDid.ACTED
    drink, = rig.of(DrinkRecord)
    picture_ns = rig.hud.t0 + round(PERIOD_S * S)  # the first one after the question
    assert picture_ns <= drink.t_ns < picture_ns + 10_000_000
    # a potion answers the first picture that showed the low HP, and still waits for one from after the question
    assert rig.board.played[0][0] == rig.hud.t0 + 300_000_000 > picture_ns
    rig.hud.shows = lambda t: {}
    rig.clock.sleep(PERIOD_S)
    read_ns = rig.clock.now_ns()
    assert rig.ask() is HookDid.ACTED
    cast_line, = rig.of(CastRecord)
    assert read_ns < cast_line.t_ns <= read_ns + round(PERIOD_S * S)
    assert rig.board.played[1][0] == read_ns + 300_000_000  # a cast answers the read


def test_no_key_on_a_picture_from_before_the_question():
    rig = Rig(BUFF)
    rig.hud.shows = lambda t: {} if t < PERIOD_S else BAD  # another window came to the front since the newest picture
    rig.clock.sleep(PERIOD_S - 0.02)
    assert rig.ask() is HookDid.HELD
    assert rig.board.asked == 0
    stalled = Rig(BUFF)  # no newer picture comes
    stalled.hud.stalls_ns = stalled.clock.now_ns()
    stalled.clock.stop_ns = stalled.clock.now_ns() + 5 * S
    assert stalled.ask() is HookDid.HELD
    assert (stalled.board.asked, len(stalled.of(HoldRecord))) == (0, 1)


def test_a_question_that_waited_and_has_no_action_left_lets_the_walker_read_again():
    rig = Rig()
    rig.hud.shows = lambda t: {"hp": 0.49} if t < PERIOD_S else {}
    assert rig.ask() is HookDid.HELD
    assert rig.ask() is HookDid.NOTHING
    assert rig.board.asked == 0


def test_supplies_end_the_run_instead_of_a_fourth_potion():
    rig = Rig()
    rig.hud.shows = lambda t: {"hp": 0.4}
    for _ in range(60):
        rig.ask()
        rig.clock.sleep(PERIOD_S)
    assert len(rig.keys) == 3
    assert rig.ends == [(StopCause.SUPPLIES, "HP did not rise after 3 potions: none left, the wrong key, or the monsters"
                                             " hit harder than a potion heals")]


# --- turning

@pytest.mark.parametrize("facing, planned, held", [
    ("LEFT", Key.LEFT, None), ("LEFT", Key.RIGHT, Key.RIGHT), (None, Key.LEFT, Key.LEFT), ("RIGHT", Key.UP, None),
])
def test_turns_toward_the_planned_move(facing, planned, held):
    rig = Rig(ATTACK, stop=ALWAYS)
    if facing is not None:
        x = 40 if facing == "LEFT" else 60
        rig.leg(MoveEntry(1, (50, 40), "teleport", facing, None, 1.0, "ok", (x, 40)))
    assert rig.ask(direction=planned) is HookDid.ACTED
    assert rig.keys == [Key.A if held is None else Key.A | held]
    assert rig.ask(direction=planned) is HookDid.NOTHING
    assert rig.ask(1, planned) is HookDid.ACTED  # she faces that way now
    assert rig.keys[1] == Key.A


def test_an_arrow_held_around_an_attack_turns_her_after_the_last_move_of_the_leg():
    rig = Rig(ATTACK, stop=ALWAYS)
    move = MoveEntry(rig.clock.now_ns(), (50, 40), "teleport", "RIGHT", None, 1.0, "ok", (63, 40))
    rig.clock.sleep(1)
    rig.ask(0, Key.LEFT)  # 3 px back to the stop: the arrow of the attack brings her there, no move follows
    rig.leg(move)
    rig.ask(0, Key.RIGHT)
    assert rig.keys == [Key.A | Key.LEFT, Key.A | Key.RIGHT]


def test_facing_is_unknown_after_a_rope_move():
    rig = Rig(ATTACK, stop=ALWAYS)
    for sent, keys in ((0, Key.A | Key.LEFT), (1, Key.A), (3, Key.A | Key.LEFT), (4, Key.A)):
        assert rig.ask(sent) is HookDid.ACTED
        assert rig.keys[-1] == keys
        assert rig.ask(sent) is HookDid.NOTHING


def test_a_skill_with_its_own_arrow_holds_that_one():
    up = dataclasses.replace(ATTACK, skill=dataclasses.replace(ATTACK.skill, arrow="up"))
    side = dataclasses.replace(ATTACK, skill=dataclasses.replace(ATTACK.skill, arrow="side"))
    for skill, stop, held in ((up, ALWAYS, Key.UP), (side, ALWAYS, Key.RIGHT),
                              (side, dataclasses.replace(ALWAYS, face="left"), Key.LEFT)):
        rig = Rig(skill, stop=stop)
        rig.ask(direction=Key.UP)
        assert rig.keys == [Key.A | held]


# --- the stop

@pytest.mark.parametrize("case", ["lock", "hold", "newer-picture", "before-key"])
def test_stop_ends_every_wait_within_one_slice(case):
    rig = Rig(BUFF)
    if case in ("hold", "before-key"):
        rig.hud.shows = lambda t: BAD
    if case == "newer-picture":
        rig.hud.stalls_ns = rig.clock.now_ns()
    rig.clock.stop_ns = rig.clock.now_ns() + 777_000_000
    if case == "before-key":
        assert rig.engine.before_key() is False
    else:
        rig.ask()
    assert rig.stop.is_set()
    assert rig.clock.now_ns() <= rig.clock.stop_ns + SLICE_S * S
    assert len(rig.keys) == (case == "lock")


@pytest.mark.parametrize("case", ["before", "in-the-check", "in-the-reaction"])
def test_no_send_after_stop(monkeypatch, case):
    rig = Rig(BUFF, stimulus=True)
    monkeypatch.setattr(input_layer, "_clock", rig.clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", rig.clock.sleep)
    monkeypatch.setattr(TimingModel, "reaction", lambda self: 1000.0)
    if case == "before":
        rig.stop.set()
    elif case == "in-the-check":
        rig.check = rig.stop.set
    else:
        rig.clock.stop_ns = rig.clock.now_ns() + 600_000_000
    rig.ask()
    assert rig.stop.is_set()
    assert rig.board.asked == 0
    assert rig.lost == []


def test_made_up_runs_press_nothing_after_the_stop_nor_on_an_old_picture():
    rng = random.Random(286)
    pressed = 0
    for _ in range(300):
        rig = Rig(ATTACK, BUFF, stop=STOP)
        low, bad = rng.uniform(0, 4), rng.uniform(0, 8)
        rig.hud.shows = lambda t, low=low, bad=bad: (BAD if bad < t < bad + 0.7 else {"hp": 0.4 if low < t else 0.9})
        if rng.random() < 0.2:
            rig.hud.stalls_ns = rig.clock.now_ns() + rng.randrange(6 * S)
        rig.clock.stop_ns = rig.clock.now_ns() + rng.randrange(10 * S)
        play, asked_ns, sent = rig.board.play, 0, 0

        def checked(steps, rig=rig, play=play):
            assert not rig.stop.is_set()
            assert rig.hud.given is not None and rig.hud.given.t_ns > asked_ns  # noqa: B023
            if rng.random() < 0.2:
                rig.board.refuse.append(InputError.REJECTED)
            return play(steps)

        rig.board.play = checked
        while not rig.stop.is_set() and not rig.lost:
            asked_ns = rig.clock.now_ns()
            choice = rng.random()
            if choice < 0.1:
                rig.engine.idle(rng.random() < 0.5)
            elif rig.ask(sent) is HookDid.NOTHING:
                sent += 1
                rig.clock.sleep(rng.uniform(0.2, 0.8))
        if rig.stop.is_set():
            assert rig.clock.now_ns() <= rig.clock.stop_ns + 0.85 * S  # a walk, a press, or a slice
        pressed += len(rig.keys)
    assert pressed > 500


# --- the hold

def test_hold_answers_held_and_ends_with_the_first_good_state():
    rig = Rig(BUFF)
    began = rig.clock.now_ns()
    rig.hud.shows = lambda t: BAD if t < 0.99 else {}
    assert rig.ask() is HookDid.HELD
    good_ns = rig.hud.t0 + S
    assert good_ns <= rig.clock.now_ns() <= good_ns + SLICE_S * S
    assert rig.of(HoldRecord) == [HoldRecord(began, 1, 0, (50, 40), rig.of(HoldRecord)[0].reason, rig.clock.now_ns())]
    assert rig.board.asked == 0


@pytest.mark.parametrize("ask", [lambda rig: rig.ask(), lambda rig: rig.engine.idle(False)], ids=["moves", "idle"])
def test_a_potion_goes_out_on_the_picture_that_ends_a_hold(ask):
    """Every second picture cannot be read (a blinking HP bar): two good ones in a row never come."""
    rig = Rig()
    rig.hud.shows = lambda t: {"hp": 0.3 if round(t / PERIOD_S) % 2 else None}
    ask(rig)
    assert rig.keys == [Key.PAGE_UP]
    assert rig.board.played[0][0] <= rig.hud.t0 + (PERIOD_S + SLICE_S) * S


def test_hold_backstop_reports_after_12_s():
    rig = Rig()
    rig.hud.shows = lambda t: BAD if t < 5 else {"dead": None}
    began = rig.clock.now_ns()
    assert rig.ask() is HookDid.HELD
    assert 0 <= rig.clock.now_ns() - began - HOLD_BACKSTOP_S * S <= SLICE_S * S
    (cause, text), = rig.ends
    assert cause is StopCause.HUD_UNREADABLE
    assert text.startswith("Helix waited 12 s and could not go on, because ") and "alive" in text
    hold, = rig.of(HoldRecord)
    assert "alive" not in hold.reason


def test_hold_does_not_spin_when_the_watch_is_stopped():
    rig = Rig()
    rig.hud.ended, rig.hud.stalls_ns = True, rig.clock.now_ns()
    rig.clock.sleep(3)
    assert rig.ask() is HookDid.HELD  # by the backstop
    assert rig.hud.calls <= HOLD_BACKSTOP_S / SLICE_S + 1


# --- the records

def test_hud_record_each_second_and_when_a_field_goes_or_comes_back():
    rig = Rig()
    rig.hud.shows = lambda t: {"exp_points": 1000, "mp": None if 4.4 < t < 4.7 else 0.9,
                               "hp": 0.9 if t < 7.3 else 0.84 if t < 7.5 else 0.8}
    while rig.clock.now_ns() < rig.hud.t0 + 10 * S:
        assert rig.ask() is HookDid.NOTHING
        rig.clock.sleep(0.05)
    at_s = [round((line.t_ns - rig.hud.t0) / S, 1) for line in rig.of(HudRecord)]
    assert at_s == [0, 1, 2, 3, 4, 4.6, 4.8, 5.8, 6.8, 7.4, 8.4, 9.4]


class Rune:
    def __init__(self, *views: RuneView) -> None:
        self.views, self.asked = list(views), 0

    def view(self) -> RuneView:
        self.asked += 1
        return self.views[min(self.asked - 1, len(self.views) - 1)]

    def visit(self, ev: Any, limit: Any) -> Any:
        raise AssertionError("no visit between two moves")

    def walk_to_stop(self, ev: Any, pos: Any) -> Any:
        raise AssertionError("no walk between two moves")


def _view(rune: int | None, present: bool = True) -> RuneView:
    return RuneView(rune, present, 7 if rune else None, 0, 0, None, None)


def test_a_rune_is_written_once_when_first_seen():
    rune = Rune(_view(None, False), _view(1, False), *[_view(1)] * 50, _view(2))
    rig = Rig(rune=rune)
    for _ in range(60):
        rig.ask()
    assert [(line.rune, line.first_seen_ns) for line in rig.of(RuneSeenRecord)] == [(1, 7), (2, 7)]
    asked = rune.asked
    rig.engine.idle(False)
    assert rune.asked == asked  # a visit is running
    assert rig.engine.status().rune == _view(2)


# --- no EXP

@pytest.mark.parametrize("skills, measuring, ends", [((ATTACK,), False, True), ((ATTACK,), True, False),
                                                     ((BUFF,), False, False)],
                         ids=["with-an-attack", "measuring", "no-attack-in-the-kit"])
def test_only_a_farm_run_ends_as_no_exp(skills, measuring, ends):
    rig = Rig(*skills, measuring=measuring, opened=False)
    rig.hud.shows = lambda t: {"exp_points": 1000}
    began = rig.clock.now_ns()
    while rig.clock.now_ns() < began + 600 * S and rig.engine.before_key():
        rig.clock.sleep(0.5)
    if ends:
        assert rig.ends == [(StopCause.NO_EXP, "Helix saw no EXP come in for 120 s.")]
        assert 120 * S <= rig.clock.now_ns() - began <= 121 * S
    else:
        assert rig.ends == []


def test_held_time_is_no_farming_time():
    rig = Rig(ATTACK)
    rig.hud.shows = lambda t: {"exp_points": 1000, **(BAD if t % 10 > 1 else {})}  # nine of ten seconds held
    while rig.clock.now_ns() < rig.hud.t0 + 300 * S:
        rig.ask()
        rig.clock.sleep(0.05)
    assert rig.ends == []


# --- idle and before a key

@pytest.mark.parametrize("start, potion, drinks", [(0.55, 0.10, 3), (0.55, 0.04, 5), (0.85, 0.10, 0)])
def test_idle_before_interact_drinks_until_80_percent(start, potion, drinks):
    rig = Rig()

    def shows(t):
        worked = [at for at, _ in rig.board.played if at + 0.4 * S <= rig.hud.t0 + t * S]
        return {"hp": start + potion * len(worked)}

    rig.hud.shows = shows
    rig.engine.idle(True)
    assert len(rig.keys) == drinks
    assert rig.clock.now_ns() - rig.hud.t0 <= 11.8 * S
    assert rig.ends == []


def test_idle_without_a_rune_try_drinks_one_potion_and_does_not_wait():
    rig = Rig(BUFF)
    rig.hud.shows = lambda t: {"hp": 0.45}
    rig.engine.idle(False)
    assert rig.keys == [Key.PAGE_UP]  # and no skill
    assert rig.clock.now_ns() - rig.hud.t0 <= (PERIOD_S + PRESS_S + SLICE_S) * S


# --- the kit and the board

def test_place_of_a_skill_that_is_switched_off_is_ignored():
    rig = Rig(BUFF, stop=dataclasses.replace(NEVER, place=("gone", "buff")))
    assert rig.ask() is HookDid.NOTHING  # `buff` belongs to the stop
    assert rig.board.asked == 0


def test_a_keep_up_skill_without_an_end_is_refused():
    with pytest.raises(UnwrapFailedError) as refused:
        Rig(active("buff", SkillKind.KEEP_UP))
    assert "neither a cooldown nor a duration" in refused.value.halted_container.failure()


def test_three_refused_sends_call_link_failed_once():
    rig = Rig(ATTACK, stop=ALWAYS)
    rig.board.refuse = [InputError.REJECTED, InputError.REJECTED]
    assert [rig.ask() for _ in range(3)] == [HookDid.ACTED] * 3  # the third goes out: the count starts again
    rig.board.refuse = [InputError.REJECTED, InputError.REJECTED]
    assert [rig.ask(1) for _ in range(3)] == [HookDid.ACTED] * 3
    assert (rig.lost, len(rig.keys)) == ([], 2)
    rig = Rig(BUFF)
    rig.board.refuse = [InputError.ACK_TIMEOUT] * 9
    for _ in range(5):
        rig.ask()
    assert rig.board.asked == 3
    assert rig.lost == ["the board refused three key presses in a row (ACK_TIMEOUT)"]
    assert [line.error for line in rig.of(CastRecord)] == ["ACK_TIMEOUT"] * 3


@pytest.mark.parametrize("error", [InputError.LINK_LOST, InputError.NOT_CONNECTED])
def test_lost_link_answers_nothing(error):
    rig = Rig(BUFF)
    rig.board.refuse = [error]
    assert rig.ask() is HookDid.NOTHING


@pytest.mark.alone
def test_nothing_call_is_cheap():
    rig = Rig(ATTACK, BUFF)
    rig.ask()
    before = rig.clock.now_ns()
    began = time.perf_counter()
    for _ in range(1000):
        assert rig.ask() is HookDid.NOTHING
    assert time.perf_counter() - began < 1.0
    assert rig.clock.now_ns() == before


# --- with the walker

def _simulated(laps: int, *skills: Any, solved_rune_after_s: float | None = None
               ) -> tuple[Rig, MemorySink, list[tuple[Key, ...]]]:
    """The engine with the real walker over the route simulator: the rig, the legs and laps, and every other key press."""
    agent = MapleAgent(characterClass=Kanna())
    agent.loadMap(FIXTURES / "fossil_foundry_2.csv").unwrap()
    assert agent.pathGraph is not None
    rg = RouteGraph.build(agent.pathGraph, MovementParams()).unwrap()
    rotation = list(agent.map_rotation_order)
    world = SimWorld(load_terrain(FIXTURES / "ff2_terrain.json").unwrap(), rg.reach_h, rg.reach_v, SimParams(),
                     NoiseConfig(), np.random.default_rng(1), rotation[-1].minimap_position)
    pressed: list[tuple[Key, ...]] = []
    stops = tuple(dataclasses.replace(STOP, index=i, pos=node.minimap_position) for i, node in enumerate(rotation))
    rig = Rig(*skills, stops=stops, opened=False,
              board=lambda clock: SimLink(world, clock, SimParams(), on_other=lambda keys, end_ns: pressed.append(keys)))
    if solved_rune_after_s is not None:
        rune = _give_rune(rig, SOLVED)
        rune.now = dataclasses.replace(rune.now, first_seen_ns=rig.clock.now_ns() + round(solved_rune_after_s * S))
    rig.hud.shows = lambda t: BAD if t % 30 > 29 else {"hp": 0.4} if t % 20 < 1 else {}
    sink = MemorySink()
    walker = RouteWalker(rg, rotation, rig.layer, SimPositionSource(world, rig.clock, 0.0, np.random.default_rng(2)),
                         rig.clock, sink, np.random.default_rng(3),
                         WalkerConfig(use_stimulus=False, max_laps=laps, between_moves=rig.engine.between_moves,
                                      between_legs=rig.engine.between_legs, next_rotation=rig.engine.next_rotation))
    walker.run().unwrap()
    return rig, sink, pressed


def _no_move_inside_a_lock(rig: Rig, sink: MemorySink) -> bool:
    sent = [move.t_ns for leg in sink.legs for move in leg.moves]
    return not [line for line in rig.of(CastRecord) if any(line.t_ns < at < line.done_ns + 900_000_000 for at in sent)]


def test_five_simulated_laps_reach_every_stop_and_no_move_key_falls_into_a_lock():
    rig, sink, pressed = _simulated(5, ATTACK, BUFF)
    assert {leg.outcome for leg in sink.legs} == {LegOutcome.REACHED}
    casts = rig.of(CastRecord)
    assert {line.why for line in casts} == {"keep_up", "move_attack", "attack"}
    assert len(pressed) == len(casts) + len(rig.of(DrinkRecord)) and rig.of(DrinkRecord) and rig.of(HoldRecord)
    assert _no_move_inside_a_lock(rig, sink)


# --- the turn at a stop

THREE = tuple(dataclasses.replace(NEVER, index=i, attacks=i, pos=(10 * i, 20), spawn_points=n)
              for i, n in enumerate((9, 5, 5)))  # the first stop has the most spawn points and no attack


def _whys(rig: Rig) -> list[str]:
    return [line.why for line in rig.of(CastRecord)]


def test_attacks_of_the_stop_a_leg_leads_to():
    rig = Rig(ATTACK, stops=THREE)
    counts = list[int]()
    for lap, leg in [(0, 0), (1, 0), (1, 1), (1, 2)]:
        before = len(rig.keys)
        rig.turn(lap, leg)
        counts.append(len(rig.keys) - before)
    assert counts == [0, 1, 2, 0]
    assert _whys(rig) == ["attack"] * 3


def test_every_attack_waits_for_the_lock_before_it_and_a_reaction_to_its_end(monkeypatch):
    rig = Rig(ATTACK, stop=dataclasses.replace(NEVER, attacks=3), stimulus=True)
    monkeypatch.setattr(input_layer, "_clock", rig.clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", rig.clock.sleep)
    monkeypatch.setattr(TimingModel, "reaction", lambda self: 300.0)
    rig.turn()
    lines = rig.of(CastRecord)
    ends = [line.done_ns + 900_000_000 for line in lines]
    assert [pressed - end for (pressed, _), end in zip(rig.board.played[1:], ends)] == [300_000_000] * 2


@pytest.mark.parametrize("retried", [False, True], ids=["short-laps", "leg-0-walked-twice"])
def test_extra_attacks_only_at_the_richest_stop_and_not_after_a_slow_lap(retried):
    """Laps of 2.1 s of walking and three attacks of 1.2 s leave time for one more; with `retried` leg 0 of lap 2 is walked for 21 s first, so lap 2 leaves no time."""
    rig = Rig(ATTACK, stops=THREE)
    counts = dict[tuple[int, int], int]()
    for lap in (1, 2, 3):
        for leg in (0, 1, 2):
            if retried and (lap, leg) == (2, 0):
                rig.turn(lap, leg, LegOutcome.TIMED_OUT, walk_s=21.0)
            before = len(rig.keys)
            rig.turn(lap, leg, walk_s=0.7)
            counts[lap, leg] = len(rig.keys) - before
    assert [counts[1, leg] for leg in (0, 1, 2)] == [1, 2, 0]
    assert [counts[3, leg] for leg in (0, 1, 2)] == ([1, 2, 0] if retried else [2, 2, 0])


def test_stop_max_s_ends_the_loop_but_not_a_potion():
    rig = Rig(ATTACK, stop=dataclasses.replace(NEVER, attacks=50))
    rig.hud.shows = lambda t: {"hp": 0.4} if len(rig.keys) >= 9 else {}
    rig.turn()
    assert _whys(rig) == ["attack"] * 9  # 1.2 s each: the press, the lock and the wait for a picture
    assert rig.keys[-1] == Key.PAGE_UP


@pytest.mark.parametrize("outcome, keys", [(LegOutcome.REACHED, [Key.A, Key.A, Key.Z]), (LegOutcome.TIMED_OUT, [])])
def test_failed_leg_no_attack_no_loot_no_placed_skill(outcome, keys):
    placed = active("tower", SkillKind.KEEP_UP, duration_s=60.0)
    rig = Rig(ATTACK, placed, stop=dataclasses.replace(NEVER, place=("tower",)),
              profile=dataclasses.replace(PROFILE, loot="key", pickup_key=Key.Z))
    rig.turn(1, 0, outcome)
    assert rig.keys == keys
    assert _whys(rig) == (["place", "attack"] if keys else [])


@pytest.mark.parametrize("arrow, keys", [
    ("none", [Key.LEFT | Key.A, Key.A]), ("down", [Key.LEFT, Key.DOWN | Key.A, Key.DOWN | Key.A]),
])
def test_she_turns_to_the_face_of_the_stop_once(arrow, keys):
    skill = dataclasses.replace(ATTACK, skill=dataclasses.replace(ATTACK.skill, arrow=arrow))
    rig = Rig(skill, stop=dataclasses.replace(NEVER, attacks=2, face="left"))
    rig.turn(1, 0, LegOutcome.REACHED, MoveEntry(rig.clock.now_ns(), (40, 40), "teleport", "RIGHT", None, 1.0, "ok", (50, 40)))
    assert rig.keys == keys


def test_a_cast_line_says_which_way_she_faced_and_when_the_key_went_down():
    rig = Rig(ATTACK, stop=dataclasses.replace(NEVER, attacks=2, face="left"))
    rig.turn(1, 0, LegOutcome.REACHED, MoveEntry(rig.clock.now_ns(), (40, 40), "teleport", "RIGHT", None, 1.0, "ok", (50, 40)))
    turning, plain = rig.of(CastRecord)  # the second is a press of the skill's key alone: down, then up at the end
    assert (turning.facing, plain.facing) == ("left", "left")
    assert plain.done_ns - plain.down_ns == rig.board.steps[-1].delta_100us * 100_000 > 0


# --- runes

SOLVED = AttemptOutcome.SOLVED


class Visits(Rune):
    """A rune that is present until a visit solves it. `outcomes` = how the visits end, `way` = the walk to stop 1."""

    def __init__(self, clock: StopClock, *outcomes: AttemptOutcome, way: AttemptOutcome | None = None) -> None:
        super().__init__()
        self.clock, self.outcomes, self.way = clock, list(outcomes), way
        self.now = RuneView(1, True, clock.now_ns(), 0, 0, None, None)
        self.log = list[tuple[str, int, int]]()  # what, from, to
        self.on_way: Callable[[], None] = lambda: None

    def view(self) -> RuneView:
        """Nothing before `now.first_seen_ns`, for a rune that comes up during the run."""
        assert self.now.first_seen_ns is not None
        return self.now if self.clock.now_ns() >= self.now.first_seen_ns else RuneView(None, False, None, 0, 0, None, None)

    def visit(self, ev: Any, limit: Any) -> Any:
        t0, outcome = self.clock.now_ns(), self.outcomes.pop(0)
        self.clock.sleep(9.0)
        self.now = RuneView(1, outcome not in (SOLVED, AttemptOutcome.RUNE_GONE), self.now.first_seen_ns, self.now.visits + 1, self.now.tries + 2,
                            self.clock.now_ns(), outcome)
        self.log.append(("visit", t0, self.clock.now_ns()))
        return TripResult(1, 3, outcome, None, tries=2)

    def walk_to_stop(self, ev: Any, pos: Any) -> Any:
        t0 = self.clock.now_ns()
        self.on_way()
        self.clock.sleep(2.0)
        self.log.append((f"walk {pos}", t0, self.clock.now_ns()))
        return self.way


def _give_rune(rig: Rig, *outcomes: AttemptOutcome, way: AttemptOutcome | None = None) -> Visits:
    rune = Visits(rig.clock, *outcomes, way=way)
    object.__setattr__(rig.engine._p, "rune", rune)  # pyright: ignore[reportPrivateUsage]  # it needs the rig's clock
    return rune


def _rune_rig(*skills: Any, outcomes: tuple[AttemptOutcome, ...] = (SOLVED,), way: AttemptOutcome | None = None,
              policy: RunePolicy | None = None, stops: Any = THREE) -> tuple[Rig, Visits]:
    rig = Rig(*skills, stops=stops, policy=policy)
    return rig, _give_rune(rig, *outcomes, way=way)


def test_before_rune_skills_then_visit_then_loop_ends():
    before = dataclasses.replace(BUFF, skill=dataclasses.replace(BUFF.skill, id="oni", before_rune=True))
    rig, rune = _rune_rig(ATTACK, BUFF, before, outcomes=(AttemptOutcome.FAILED,))
    assert rig.turn(1, 1) is LapStep.GO_ON
    line, = rig.of(CastRecord)  # not the other skill, and no attack after the visit
    (_, t0, end), = rune.log
    assert line.skill == "oni" and line.done_ns + 900_000_000 <= t0
    visit, = rig.of(RuneVisitRecord)
    assert (visit.t_ns, visit.end_ns, visit.rune, visit.rounds, visit.tries, visit.outcome) == (t0, end, 1, 3, 2, "failed")
    assert visit.first_seen_ns == rune.now.first_seen_ns


def test_exp_is_in_the_log_right_before_and_right_after_a_visit():
    """`measure/compare.py` leaves a rune out without them. The picture after it cannot be read at first."""
    rig, rune = _rune_rig()
    rig.hud.shows = lambda t: {"exp_points": None} if 10.0 <= t < 10.6 else {}
    rig.turn(1, 1)
    (_, t0, end), *_ = rune.log
    stamps = [line.t_ns for line in rig.of(HudRecord) if line.exp_points is not None]
    assert [at for at in stamps if t0 - PERIOD_S * S <= at <= t0]
    assert [at for at in stamps if end < at <= end + S]


@pytest.mark.parametrize("outcome", [AttemptOutcome.FAILED, SOLVED])
def test_a_potion_after_a_visit_does_not_wait_for_a_readable_exp(outcome):
    rig, rune = _rune_rig(outcomes=(outcome,))
    rig.hud.shows = lambda t: {"exp_points": None, "hp": 0.3 if rune.log and not rig.keys else 0.9}
    rig.turn(1, 1)
    drink, = rig.of(DrinkRecord)
    assert rune.log[0][2] < drink.t_ns <= rune.log[0][2] + 2 * PERIOD_S * S


def test_a_whole_round_between_two_visits():
    rig, rune = _rune_rig(outcomes=(AttemptOutcome.FAILED,) * 3)
    visited = list[tuple[int, int]]()
    for lap in (1, 2, 3):
        for leg in (0, 1, 2):
            if (lap, leg) == (1, 0):
                continue
            before = len(rune.log)
            rig.turn(lap, leg)
            if len(rune.log) > before:
                visited.append((lap, leg))
    assert visited == [(1, 1), (2, 1), (3, 1)]


@pytest.mark.parametrize("outcome", [AttemptOutcome.NO_ROUTE, AttemptOutcome.LINK_DOWN, AttemptOutcome.BAD_MINIMAP,
                                     AttemptOutcome.STOPPED])
@pytest.mark.parametrize("on", ["visit", "way"])
def test_no_key_after_a_visit_or_a_way_that_ends_the_run(on, outcome):
    rig, _ = _rune_rig(BUFF, ATTACK, outcomes=(outcome if on == "visit" else SOLVED,), way=outcome)
    assert rig.turn(1, 1) is LapStep.GO_ON
    assert rig.ask(direction=Key.LEFT) is HookDid.HELD
    assert rig.keys == [] and len(rig.of(RuneVisitRecord)) == 1


def test_solved_walks_waits_restarts_once_with_keep_ups_and_no_attack():
    stops = tuple(dataclasses.replace(stop, move_attack=1.0) for stop in THREE)
    rig, rune = _rune_rig(BUFF, ATTACK, stops=stops)
    answers = list[HookDid]()
    rune.on_way = lambda: answers.extend((rig.ask(0), rig.ask(0)))
    began = rig.clock.now_ns() + S
    assert rig.turn(1, 1) is LapStep.RESTART
    assert [what for what, _, _ in rune.log] == ["visit", "walk (0, 20)"]
    assert answers == [HookDid.ACTED, HookDid.NOTHING] and _whys(rig) == ["keep_up"]
    arrived = rune.log[1][2]
    assert 7.0 <= (rig.clock.now_ns() - arrived) / S < 7.0 + SLICE_S and arrived > began
    assert rig.engine.status().runes_solved == 1
    assert rig.turn(2, 0) is LapStep.GO_ON
    assert _whys(rig) == ["keep_up", "attack"]


@pytest.mark.parametrize("way, wait_s, walks", [(AttemptOutcome.UNREACHED, 7.0, 1), (None, 0.0, 0)],
                         ids=["stop-1-not-reached", "wait-0"])
def test_goes_on_at_once_without_a_restart(way, wait_s, walks):
    rig, rune = _rune_rig(way=way, policy=RunePolicy(after_rune_wait_s=wait_s))
    assert rig.turn(1, 1) is LapStep.GO_ON
    assert len(rune.log) == 1 + walks and rig.clock.now_ns() - rune.log[-1][2] < S
    assert rig.turn(1, 2) is LapStep.GO_ON


def test_first_attack_after_a_visit_holds_an_arrow():
    rig, _ = _rune_rig(ATTACK, stops=(ALWAYS, ALWAYS), outcomes=(AttemptOutcome.FAILED,))
    rig.leg(MoveEntry(rig.clock.now_ns(), (50, 50), "teleport", "LEFT", None, 1.0, "ok", (40, 50)))
    rig.turn(1, 0)
    assert rig.ask(direction=Key.LEFT) is HookDid.ACTED  # she stood to the left before the visit
    assert rig.keys == [Key.LEFT | Key.A]


@pytest.mark.parametrize("case", ["before-skill", "border", "wait"])
def test_a_stop_in_a_visit_leaves_no_key_and_no_restart(case):
    before = dataclasses.replace(BUFF, skill=dataclasses.replace(BUFF.skill, before_rune=True))
    rig, rune = _rune_rig(*([before] if case == "before-skill" else []))
    t0 = rig.clock.now_ns() + S
    if case == "border":
        rig.hud.shows = lambda t: {"exp_points": None}
    rig.clock.stop_ns = t0 + {"before-skill": 500_000_000, "border": 500_000_000, "wait": 13 * S}[case]
    assert rig.turn(1, 1) is LapStep.GO_ON
    assert rig.clock.now_ns() <= rig.clock.stop_ns + SLICE_S * S
    assert len(rune.log) == (2 if case == "wait" else 0) and len(rig.keys) == (case == "before-skill")


@pytest.mark.parametrize("tries, words", [(1, "1 try"), (4, "4 tries")])
def test_rune_end_reports_rune_unsolved(tries, words):
    rig, rune = _rune_rig(ATTACK)
    rig.hud.shows = lambda t: {"exp_points": 1000}
    now = rig.clock.now_ns()
    rune.now = RuneView(1, True, now - 20 * 60 * S, 2, tries, now, AttemptOutcome.FAILED)
    leg = 0
    while not rig.ends:
        rig.turn(1 + leg // 3, leg % 3)
        leg += 1
    assert rig.ends == [(StopCause.RUNE_UNSOLVED, f"The rune on the map was not solved within 20 minutes, after {words}.")]
    assert 120.0 <= (rig.clock.now_ns() - now) / S < 130.0 and rune.log == []


QUIET = dataclasses.replace(NEVER, attacks=0)


@pytest.mark.parametrize("outcome, trips", [(SOLVED, 2), (AttemptOutcome.RUNE_GONE, 1)])
def test_no_exp_after_120_s_of_farming_only(outcome, trips):
    """The visit, the way to stop 1 and the wait there do not count."""
    rig, rune = _rune_rig(ATTACK, stops=(QUIET, QUIET), outcomes=(outcome,))
    rig.hud.shows = lambda t: {"exp_points": 1000}
    rune.now = dataclasses.replace(rune.now, present=False)
    farmed = 0.0
    for leg in range(200):
        if leg == 50:  # a rune comes up, is visited at the end of this leg: 9 or 18 s without farming
            rune.now = dataclasses.replace(rune.now, present=True, first_seen_ns=rig.clock.now_ns())
        before, visits = rig.clock.now_ns(), len(rune.log)
        rig.turn(1 + leg // 2, leg % 2)
        farmed += (rig.clock.now_ns() - before) / S if len(rune.log) == visits else 1.0
        if rig.ends:
            break
    assert [cause for cause, _ in rig.ends] == [StopCause.NO_EXP] and len(rune.log) == trips
    assert 118.0 <= farmed <= 123.0


def test_a_rune_past_its_time_that_goes_away_leaves_the_whole_120_s_again():
    rig, rune = _rune_rig(ATTACK, stops=(QUIET, QUIET))
    rig.hud.shows = lambda t: {"exp_points": 1000}
    now = rig.clock.now_ns()
    rune.now = RuneView(1, True, now - 20 * 60 * S, 1, 4, now, AttemptOutcome.FAILED)
    for leg in range(220):
        if leg == 110:
            rune.now = dataclasses.replace(rune.now, present=False)
        rig.turn(1 + leg // 2, leg % 2)
    assert rig.ends == []


# --- another class, with the walker

def test_another_class_farms_simulated_laps_and_starts_the_rotation_anew_after_a_solved_rune():
    """The rune comes up in the middle of lap 1. The stand-in's way to stop 1 leaves her where she is, so leg 0 of the
    next lap has to find stop 2 from there."""
    blade = active("blade", SkillKind.KEEP_UP, Role.SETUP, order=10, cooldown_s=120.0, duration_s=120.0)
    blade = dataclasses.replace(blade, skill=dataclasses.replace(blade.skill, arrow="down"))
    rage = active("rage", order=30, cooldown_s=10.0)
    blow = active("blow", role=Role.FILLER, order=100)
    rig, sink, _ = _simulated(4, blade, rage, blow, solved_rune_after_s=15.0)
    assert {leg.outcome for leg in sink.legs} == {LegOutcome.REACHED}
    assert [(lap.lap, lap.cut) for lap in sink.laps] == [(1, True), (2, False), (3, False), (4, False), (5, False)]
    visit, = rig.of(RuneVisitRecord)
    last = [leg for leg in sink.legs if leg.lap == 1][-1]
    after, second = sink.legs[sink.legs.index(last) + 1:][:2]
    assert (visit.lap, visit.leg) == (1, last.leg) and 0 < last.leg < 6
    assert [(leg.lap, leg.leg, leg.dst) for leg in (after, second)] == [(2, 0, (82, 60)), (2, 1, (48, 61))]  # stops 2, 3
    assert visit.end_ns < after.start_ns
    casts = {name: [line for line in rig.of(CastRecord) if line.skill == name] for name in ("blade", "rage", "blow")}
    for name, cooldown_s in (("blade", 120.0), ("rage", 10.0)):
        assert len(casts[name]) > 1
        assert all(b.t_ns - a.done_ns >= cooldown_s * S for a, b in zip(casts[name], casts[name][1:]))
    assert len(casts["blow"]) > len(casts["rage"])
    assert _no_move_inside_a_lock(rig, sink)
    status = rig.engine.status()
    assert (status.casts, status.drinks, status.runes_solved) == (len(rig.of(CastRecord)), len(rig.of(DrinkRecord)), 1)
