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
from src.input.protocol import Key, MoveKeys, Step
from src.input.timing import Sample, TimingModel, TimingType

log = logging.getLogger("src.input.input_layer")

# Seams the tests monkeypatch (A-PF m6); _clock is the stimulus clock callers use (perf_counter_ns).
_clock = time.perf_counter_ns
_sleep = time.sleep

# play() failures after which the PC cannot know whether a key is down (PA-adj1b-D1). The others need no release:
# REJECTED / TOO_LONG pressed nothing, ABORTED means a release already ran, or nothing was sent because the run is
# stopping, LINK_LOST / NOT_CONNECTED have no link.
_UNCERTAIN = frozenset({InputError.NOTIFY_FAILED, InputError.ACK_TIMEOUT, InputError.WRITE_FAILED})


class Link(Protocol):
    """What InputLayer needs from a link. `BleLink` (src/input/link.py) and the route sim's `SimLink`
    (src/route/sim/link.py) both satisfy it; the shared test fake is tests/input/input_fakes.py `FakeLink`."""

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]: ...

    def release_all(self) -> Result[SendReport, InputError]: ...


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
    send, so whoever ends the run goes on repeating `release_all()` until the action's thread has returned."""

    def __init__(self, link: Link, model: TimingModel, keys: MoveKeys = MoveKeys(),
                 stopped: Callable[[], bool] | None = None) -> None:
        self._link = link
        self._model = model
        self._keys = keys
        self._stopped = stopped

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
        return self._link.release_all()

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
        played = self._link.play(plan.steps)
        if not is_successful(played):
            if played.failure() in _UNCERTAIN:
                # A key may be down: release once, discard that result, keep the play's error. A failed release is
                # never retried (PA-adj1b-D1, PA-rev I2(vii)).
                self._link.release_all()
            return played
        return Success(ActionRecord(plan, reaction, waited_ms, played.unwrap()))
