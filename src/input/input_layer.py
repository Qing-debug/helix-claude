"""InputLayer: the facade Features B-D call (plan A task P5; contract C3).

Each action method builds its Plan with `src.input.actions`, optionally waits out a human reaction time measured
from the caller's stimulus, and plays the Plan on the link. `release_all()` goes straight to the link: no timing,
no draw, no wait, and there is no lock here, so a `release_all()` from another thread never waits for an action in
flight (PA-adj2-D1). One thread draws from the model at a time (C3 `TimingModel.draws`).
"""
import logging
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Protocol

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input import actions
from src.input.actions import Plan
from src.input.link import InputError, SendReport
from src.input.protocol import Key, MoveKeys, Step, key_name
from src.input.timing import Sample, TimingModel, TimingType

log = logging.getLogger("src.input.input_layer")

# Seams the tests monkeypatch (A-PF m6); _clock is the stimulus clock callers use (perf_counter_ns).
_clock = time.perf_counter_ns
_sleep = time.sleep

# play() failures after which the PC cannot know whether a key is down (PA-adj1b-D1). The others need no release:
# REJECTED / TOO_LONG pressed nothing, ABORTED means a release already ran, or nothing was sent because the run is
# stopping, LINK_LOST / NOT_CONNECTED have no link.
_UNCERTAIN = frozenset({InputError.NOTIFY_FAILED, InputError.ACK_TIMEOUT, InputError.WRITE_FAILED})
_NOTHING_PRESSED = frozenset({InputError.REJECTED, InputError.TOO_LONG, InputError.NOT_CONNECTED})
_LINK_GONE = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})

# `lift_after_link_loss`
LIFT_LIMIT_S = 30.0  # from its start; after that no key is sent
LIFT_PAUSE_S = 1.0  # between the reconnect and the first tap, as measured on 2026-12-23; also between two tries to connect


class Link(Protocol):
    """What InputLayer needs from a link. `BleLink` (src/input/link.py) and the route sim's `SimLink`
    (src/route/sim/link.py) both satisfy it; the shared test fake is tests/input/input_fakes.py `FakeLink`."""

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]: ...

    def release_all(self) -> Result[SendReport, InputError]: ...


class ReconnectLink(Link, Protocol):
    """A link that can be connected again after it was lost."""

    def connect(self, timeout_s: float = 30.0) -> Result[object, str]: ...


@dataclass(frozen=True)
class LinkRepair:
    """What `lift_after_link_loss` did."""

    tapped: tuple[Key, ...]  # one tap each, confirmed by the board: these are up
    left: tuple[Key, ...]  # may still be down for Windows: a person has to press and release each of them once
    why: str | None  # why there are keys in `left`; None without any
    report: SendReport | None  # of the last tap in `tapped`: with `left` empty, all keys are up since its `done_ns`


@dataclass(frozen=True)
class ActionRecord:
    plan: Plan
    reaction: Sample | None  # REACTION draw; None without a stimulus
    waited_ms: float  # max(0, R - elapsed since the stimulus); 0.0 without a stimulus
    report: SendReport


class InputLayer:
    """`keys` are the keys of the class's own moves; a simulated run gives its `SimLink` the same ones.

    `stopped` is asked right before every action is sent, on the thread that called the action: True sends nothing and
    returns `Failure(ABORTED)`. It must return at once and not raise (an `Event.is_set`). It is there because a
    `release_all()` during the reaction wait finds no key down and cuts nothing, so whoever ends a run sets the flag
    first and calls `release_all()` second. One gap stays: flag and release may both fall between the question and the
    send, so whoever ends the run goes on repeating `release_all()` until the action's thread has returned.

    It keeps count of the keys whose way up nobody has confirmed (`left_down`). A schedule's keys are noted before it is
    sent and struck off once the board has confirmed its end or a `release_all()` that was asked for after `play()` had
    returned. Once the link is lost nothing is struck off any more: Windows keeps a key down whose board has gone, and a
    release from the board that comes back does not lift it, only a tap does (measured 2026-12-23, 5 of 5; O-B4-1)."""

    def __init__(self, link: Link, model: TimingModel, keys: MoveKeys = MoveKeys(),
                 stopped: Callable[[], bool] | None = None) -> None:
        self._link = link
        self._model = model
        self._keys = keys
        self._stopped = stopped
        self._plays = 0  # schedules whose `play()` has returned
        self._unconfirmed: dict[int, Key] = {}  # number of the schedule -> its keys. Any thread; single dict calls only
        self._link_lost = False

    def tap(self, key: Key, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        return self._act(actions.tap(self._model, key), stimulus_ns)

    def walk(self, direction: Key, intended_ms: float, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        # Any builder Failure (per-step cap, unusable intended_ms, or a malformed direction) is TOO_LONG, before any
        # wait (C3).
        return self._act_checked(actions.walk(self._model, direction, intended_ms), stimulus_ns)

    def teleport(self, direction: Key, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        key = self._keys.teleport
        if key is None:
            return self._act_checked(Failure("this class has no teleport key"), stimulus_ns)
        return self._act(actions.teleport(self._model, direction, key), stimulus_ns)

    def drop(self, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        return self._act(actions.drop(self._model, self._keys.jump), stimulus_ns)

    def jump(self, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        return self._act(actions.jump(self._model, self._keys.jump), stimulus_ns)

    def jump_off(self, direction: Key, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        return self._act(actions.jump_off(self._model, direction, self._keys.jump), stimulus_ns)

    def sequence(self, keys: Sequence[Key], stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        # Any builder Failure (more than 8 keys, no key, or a malformed key) is TOO_LONG, before any wait
        # (C3, PA-rev m2).
        return self._act_checked(actions.sequence(self._model, keys), stimulus_ns)

    def cast(self, key: Key, *, hold_with: Key | None = None, hold_ms: float | None = None,
             stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]:
        """One press of `key`, inside a press of the arrow `hold_with` if given (a skill's own arrow, or one that turns
        her first). `hold_ms` None: drawn as every hold; a given one is kept exactly."""
        return self._act_checked(actions.cast(self._model, key, hold_with, hold_ms), stimulus_ns)

    def switch_window(self, n: int) -> Result[ActionRecord, InputError]:
        """Alt held, Tab pressed `n` times (1 to 7), Alt lifted: only then does Windows bring the marked window to the
        front. After ABORTED, LINK_LOST or an error in `_UNCERTAIN` nobody knows which window is in front."""
        return self._act_checked(actions.switch_window(self._model, n), None)

    def release_all(self) -> Result[SendReport, InputError]:
        # Read before the call: this release says nothing about a later schedule, nor about one that is on its way now,
        # because it may reach the board first. That one's own answer settles it
        upto = self._plays
        answer = self._link.release_all()
        if is_successful(answer):
            self._confirm(upto)
        elif answer.failure() in _LINK_GONE:
            self._link_lost = True
        return answer

    def left_down(self) -> tuple[Key, ...]:
        """The keys that may still be down for Windows because the link broke, in the order to tap them. Empty while the
        link lives, whatever is down, and after `lift_after_link_loss`. NOT_CONNECTED counts as a lost link: a layer
        with a schedule to its name had a session, and nobody closes the link of a run before its clean-up is over."""
        mask = Key(0)
        for keys in list(self._unconfirmed.values()):
            mask |= keys
        return actions.lift_order(mask) if self._link_lost else ()

    def _take_left_down(self) -> tuple[Key, ...]:
        """`left_down`, and forgets it: nobody can ask for the same keys twice."""
        keys = self.left_down()
        self._unconfirmed.clear()
        self._link_lost = False
        return keys

    def _confirm(self, upto: int) -> None:
        """All keys of the first `upto` schedules are up; nothing is known of them any more once the link was lost."""
        if not self._link_lost:
            for n in [n for n in list(self._unconfirmed) if n <= upto]:
                self._unconfirmed.pop(n, None)

    def _act_checked(self, built: Result[Plan, str], stimulus_ns: int | None) -> Result[ActionRecord, InputError]:
        if not is_successful(built):
            log.error("nothing sent: %s", built.failure())  # TOO_LONG alone tells nobody what was wrong (H151)
            return Failure(InputError.TOO_LONG)
        return self._act(built.unwrap(), stimulus_ns)

    def _act(self, plan: Plan, stimulus_ns: int | None) -> Result[ActionRecord, InputError]:
        reaction, waited_ms = None, 0.0
        if stimulus_ns is not None:
            # Reaction is PC-only: wait = max(0, R - elapsed) before sending; the Sample logs R (C4).
            r_ms = float(self._model.reaction())
            reaction = Sample(TimingType.REACTION, r_ms, self._model.draws - 1, None, None, None)
            waited_ms = max(0.0, r_ms - (_clock() - stimulus_ns) / 1e6)
            if waited_ms > 0:
                _sleep(waited_ms / 1000)
        return self._play(plan, reaction, waited_ms)

    def _play(self, plan: Plan, reaction: Sample | None, waited_ms: float) -> Result[ActionRecord, InputError]:
        """The one place `link.play()` is called."""
        if self._stopped is not None and self._stopped():
            return Failure(InputError.ABORTED)
        n = self._plays + 1
        self._unconfirmed[n] = actions.keys_of(plan.steps)  # before the send: a release on another thread may end it
        played = self._link.play(plan.steps)
        self._plays = n
        if not is_successful(played):
            error = played.failure()
            if error in _NOTHING_PRESSED or error is InputError.ABORTED:  # aborted: never written, or let go by a release
                self._unconfirmed.pop(n, None)
            if error in _LINK_GONE:
                self._link_lost = True
            if error in _UNCERTAIN:
                # A key may be down: release once, discard that result, keep the play's error. A failed release is
                # never retried (PA-adj1b-D1, PA-rev I2(vii)).
                self.release_all()
            return played
        self._unconfirmed.pop(n, None)  # also if the link was lost right after its end
        self._confirm(n)  # every schedule ends with all keys up, and the board's report names every key that is down
        return Success(ActionRecord(plan, reaction, waited_ms, played.unwrap()))


def lift_after_link_loss(link: ReconnectLink, layer: InputLayer, *, stopped: Callable[[], bool] = lambda: False,
                         may_tap: Callable[[], bool] = lambda: True,
                         sleep: Callable[[float], None] | None = None) -> LinkRepair | None:
    """The one time that keys are sent after a run has ended (B4 2.7a, O-B4-1): connect once more and tap each key of
    `layer.left_down()` once, because Windows keeps a key down whose board has gone, so she would walk on for hours.

    Its limits: it does nothing (None) unless the link was lost while keys may have been down, so never after a stop with
    the link alive. No key is tapped twice: the layer's list is emptied before anything else, so a second call does
    nothing, and the first tap that the board does not confirm is the last one. Nothing is sent when the board does not
    come back within `LIFT_LIMIT_S`, nor once `stopped()` (asked before each try to connect and before each tap; for a
    stop asked for since this began) or not `may_tap()`. What was not tapped is in `left`, for a person to press.

    `link` is the bare link, not the layer's: a run's `InputLayer` sends nothing once it has been stopped, and
    `_FirstRelease` must not take the release below for the moment at which the keys came up. Runs on the thread of the
    layer's actions, after the last of them."""
    keys = layer._take_left_down()
    if not keys:
        return None
    pause = _sleep if sleep is None else sleep
    deadline_ns = _clock() + int(LIFT_LIMIT_S * 1e9)
    tapped: list[Key] = []
    last: SendReport | None = None

    def end(why: str | None) -> LinkRepair:
        return LinkRepair(tuple(tapped), keys[len(tapped):], why, last)

    why = "the board did not come back"
    while True:
        left_s = (deadline_ns - _clock()) / 1e9
        if stopped():
            return end("a stop was asked for before the board was back")
        if left_s <= 0:
            return end(why)
        connected = link.connect(timeout_s=left_s)
        if is_successful(connected):
            break
        why = f"the board did not come back: {connected.failure()}"
        pause(min(LIFT_PAUSE_S, max(0.0, (deadline_ns - _clock()) / 1e9)))
    link.release_all()  # for a board that never lost its power and still holds the key; for Windows it lifts nothing
    pause(LIFT_PAUSE_S)
    for key in keys:
        if stopped():
            return end("a stop was asked for before the tap")
        if _clock() >= deadline_ns:
            return end(f"the board came back too late (limit {LIFT_LIMIT_S:g} s)")
        if not may_tap():
            return end("not tapped: the test window is not in front")
        played = link.play(actions.tap(layer._model, key).steps)
        if not is_successful(played):
            return end(f"the board did not confirm the tap of {key_name(key)}: {played.failure()}")
        tapped.append(key)
        last = played.unwrap()
    return end(None)
