"""B4-U8 (B4 spec 2.7a): which keys the InputLayer takes for possibly down after a lost link, and the one repair that
lifts them. Windows here behaves as measured on 2026-12-23: what is down when the board vanishes stays down, a release
after the reconnect does not lift it, a tap does."""
import random

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.input import input_layer, link_repair
from src.input.actions import cast, keys_of
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.link_repair import LIFT_LIMIT_S, lift_after_link_loss
from src.input.protocol import Key, key_name
from src.input.timing import TimingModel

from input_fakes import FakeClock, patch_clock, report

import numpy as np

E = InputError


@pytest.fixture
def clock(monkeypatch):
    fc = FakeClock()
    patch_clock(monkeypatch, fc, input_layer, link_repair)
    return fc


class Board:
    """A link, the board and Windows. `next_plays` / `next_releases`: errors to give; without one a call succeeds. A
    failed play that may have pressed something leaves `stuck` of its keys down for Windows (default: all)."""

    def __init__(self) -> None:
        self.alive, self.reconnected = True, False
        self.next_plays: list[InputError] = []
        self.next_releases: list[InputError] = []
        self.connect_answers: list = []
        self.stuck = lambda keys: keys
        self.down: set[Key] = set()
        self.held_over: set[Key] = set()  # down since before the reconnect
        self.events: list[str] = []

    def connect(self, timeout_s=30.0):
        self.events.append("connect")
        if self.connect_answers and not is_successful(answer := self.connect_answers.pop(0)):
            return answer
        self.alive, self.held_over = True, set(self.down)
        return Success(None)

    def play(self, steps):
        if not self.alive:
            return Failure(E.NOT_CONNECTED)
        keys = {key for key in Key if key & keys_of(steps)}
        self.events.append("play " + "+".join(key_name(key) for key in sorted(keys)))
        error = self.next_plays.pop(0) if self.next_plays else None
        if error in (E.REJECTED, E.TOO_LONG):
            return Failure(error)
        if error is not None:
            self.down |= set(self.stuck(keys))
            self.alive = error != E.LINK_LOST
            return Failure(error)
        self.held_over -= keys
        self.down = set(self.held_over)
        return Success(report())

    def release_all(self):
        self.events.append("release_all")
        if not self.alive:
            return Failure(E.NOT_CONNECTED)
        if self.next_releases:
            error = self.next_releases.pop(0)
            self.alive = error != E.LINK_LOST
            return Failure(error)
        self.down = set(self.held_over)
        return Success(report())


def _layer(board: Board) -> InputLayer:
    return InputLayer(board, TimingModel(np.random.default_rng(1)))


@pytest.mark.parametrize("plays, releases, after", [
    ([E.LINK_LOST], [], (Key.E, Key.RIGHT)),
    ([E.REJECTED, E.LINK_LOST], [], (Key.E, Key.RIGHT)),
    ([E.ACK_TIMEOUT], [E.LINK_LOST], (Key.E, Key.RIGHT)),  # the layer's own release finds the lost link
    ([E.ACK_TIMEOUT], [E.ACK_TIMEOUT], ()),  # nobody knows about E and Right, but the link lives: no reconnect
    ([E.REJECTED], [], ()),
])
def test_the_keys_that_may_be_down_are_known_only_after_a_lost_link(plays, releases, after):
    board = Board()
    board.next_plays, board.next_releases = list(plays), list(releases)
    layer = _layer(board)
    for _ in plays:
        layer.teleport(Key.RIGHT)
    assert set(layer.left_down()) == set(after)


def test_a_link_lost_between_two_schedules_leaves_no_key(clock):
    board = Board()
    layer = _layer(board)
    layer.tap(Key.E)
    board.alive = False
    assert layer.tap(Key.A) == Failure(E.NOT_CONNECTED) and layer.release_all() == Failure(E.NOT_CONNECTED)
    assert layer.left_down() == () and lift_after_link_loss(board, layer) is None
    assert "connect" not in board.events


def test_a_release_on_the_way_when_a_schedule_starts_says_nothing_about_that_schedule():
    """The stop's thread asks for a release, and before the board has answered the run's thread sends a key."""
    board = Board()
    layer = _layer(board)
    real = board.release_all

    def slow():
        answer = real()
        board.release_all = real  # type: ignore[method-assign]
        board.next_plays, board.next_releases = [E.ACK_TIMEOUT], [E.ACK_TIMEOUT]
        layer.tap(Key.E)
        return answer
    board.release_all = slow  # type: ignore[method-assign]
    assert is_successful(layer.release_all())
    board.next_plays = [E.LINK_LOST]
    layer.tap(Key.A)
    assert set(layer.left_down()) == {Key.E, Key.A}


def test_a_release_that_reaches_the_board_before_the_schedule_on_its_way_says_nothing_about_that_schedule():
    """The stop's release overtakes a PLAY that has its number already; then the board vanishes with the key down."""
    board = Board()
    layer = _layer(board)
    real = board.play

    def overtaken(steps):
        assert is_successful(layer.release_all())
        return real(steps)
    board.play = overtaken  # type: ignore[method-assign]
    board.next_plays = [E.LINK_LOST]
    layer.tap(Key.RIGHT)
    assert layer.left_down() == (Key.RIGHT,)


def test_alt_is_lifted_before_a_key_that_would_be_a_shortcut_with_it(clock):
    board = Board()
    board.next_plays = [E.ACK_TIMEOUT, E.LINK_LOST]
    board.next_releases = [E.ACK_TIMEOUT]
    layer = _layer(board)
    layer.tap(Key.F4)
    layer.jump()
    done = lift_after_link_loss(board, layer)
    assert done is not None and done.tapped == (Key.ALT, Key.F4) and (done.left, done.why) == ((), None)
    assert board.events[-4:] == ["connect", "release_all", "play ALT", "play F4"] and board.down == set()


def test_a_board_that_comes_back_late_is_tried_again_but_never_after_30_s(clock):
    board = Board()
    board.next_plays = [E.LINK_LOST]
    board.connect_answers = [Failure("scan"), Failure("scan"), Success(None)]
    layer = _layer(board)
    layer.tap(Key.E)
    done = lift_after_link_loss(board, layer)
    assert done is not None and done.tapped == (Key.E,) and board.events.count("connect") == 3

    late = Board()
    late.next_plays = [E.LINK_LOST]
    layer = _layer(late)
    layer.tap(Key.E)
    real = late.connect
    late.connect = lambda timeout_s=30.0: (clock.sleep(LIFT_LIMIT_S), real())[1]  # type: ignore[method-assign]
    done = lift_after_link_loss(late, layer)
    assert done is not None and done.tapped == () and done.left == (Key.E,) and "too late" in str(done.why)
    assert late.events.count("play E") == 1


@pytest.mark.parametrize("error", [E.LINK_LOST, E.ACK_TIMEOUT, E.REJECTED])
def test_the_first_tap_that_is_not_confirmed_is_the_last_and_nothing_is_ever_tapped_twice(clock, error):
    board = Board()
    board.next_plays = [E.LINK_LOST, error]
    layer = _layer(board)
    layer.teleport(Key.RIGHT)
    before = len(board.events)
    done = lift_after_link_loss(board, layer)
    assert done is not None and done.tapped == () and len(done.left) == 2 and str(error) in str(done.why)
    assert sum(event.startswith("play") for event in board.events[before:]) == 1
    assert lift_after_link_loss(board, layer) is None and layer.left_down() == ()


@pytest.mark.parametrize("asked_after, tapped", [(1, ()), (2, ()), (3, (Key.RIGHT,))])
def test_a_stop_is_asked_before_the_connect_and_before_each_tap(clock, asked_after, tapped):
    board = Board()
    board.next_plays = [E.LINK_LOST]
    layer = _layer(board)
    layer.teleport(Key.RIGHT)
    asks = []
    done = lift_after_link_loss(board, layer, stopped=lambda: asks.append(1) or len(asks) >= asked_after)
    assert done is not None and done.tapped == tapped and len(done.tapped) + len(done.left) == 2
    assert ("connect" in board.events) is (asked_after > 1)


def test_over_made_up_runs_no_key_stays_down_and_none_that_was_surely_up_is_tapped(clock):
    rng = random.Random(8)
    errors = [None] * 8 + [E.REJECTED, E.ABORTED, E.ACK_TIMEOUT, E.WRITE_FAILED, E.NOTIFY_FAILED, E.LINK_LOST]
    lost = lifted = 0
    for _ in range(400):
        board = Board()
        board.stuck = lambda keys: rng.sample(sorted(keys), rng.randint(0, len(keys)))
        layer = _layer(board)
        may_be_down: set[Key] = set()
        for _ in range(rng.randint(1, 12)):
            keys = rng.sample([Key.E, Key.F4, Key.CTRL, Key.LEFT, Key.UP, Key.ALT], 2)
            error, release = rng.choice(errors), rng.choice([None, None, E.ACK_TIMEOUT, E.LINK_LOST])
            board.next_plays = [] if error is None else [error]
            board.next_releases = [] if release is None or error not in input_layer._UNCERTAIN else [release]
            arrow = rng.choice([Key.LEFT, Key.UP])
            layer._act_checked(cast(layer._model, keys[0], arrow) if keys[0] != arrow else cast(layer._model, arrow), None)
            if error is None:
                may_be_down = set()
            elif error != E.REJECTED:
                may_be_down |= {keys[0], arrow}
                if error in input_layer._UNCERTAIN and release is None:
                    may_be_down = set()
            if not board.alive:
                break
        assert board.down <= may_be_down
        if board.alive:
            assert layer.left_down() == () and lift_after_link_loss(board, layer) is None
            continue
        lost += 1
        before = len(board.events)
        done = lift_after_link_loss(board, layer)
        assert set(done.tapped if done else ()) == may_be_down
        taps = [event for event in board.events[before:] if event.startswith("play")]
        assert len(taps) == len(set(taps)) == len(may_be_down) and board.down == set()
        lifted += bool(done)
    assert lost > 100 and lifted > 100  # the runs did reach the repair
