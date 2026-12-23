"""Simulated link, clock and position source (plan task B10, contract C11).

`SimLink` duck-types `BleLink` for a real `InputLayer` (DC7): it decodes each key schedule into one `SimWorld` move
(or none) and advances a virtual `SimClock` by the link latency plus the schedule's total. `SimPositionSource` reads
the world's position at the clock's time, rounded to minimap pixels, and misses with a set probability. It draws the
dot's centre, `SimParams.dot_above_foot_px` above the foot the world tracks, and reports it through
`position.foot_from_dot`, as the live source does (OFFP141): with the default offset of `position.DOT_TO_FOOT_PX` the
read is the rounded foot.

The decoding is by presses, the keys in the order they go down (B4 spec 2.9). J, T and U are `keys.jump`,
`keys.teleport` and `keys.up` of the class; an entry that is None matches nothing. `SimLink` must get the same
`MoveKeys` as the `InputLayer` in front of it.
- one arrow: `walk`;
- one arrow, T while the arrow is down: `teleport`;
- Down, J while Down is down: `drop`;
- Left or Right, J while it is down: `jump_off` (the way off a rope, H88);
- J alone: nothing, a jump on the spot lands where it started;
- anything else with J, T or U in it: `UnknownMove`, so that a new move (the air jump) is never read as an old one;
- anything else without them (a cast, a potion, a rune's arrows): nothing, then `on_other(keys, t_end_ns)` if given.

Where the plan is silent: a play that fails from `fail_next` advances no time and uses no seq; `play` and
`release_all` share one seq counter (as `BleLink` does); a read draws one `rng.random()` every call, even with
`miss_p = 0`; a read rounds with Python's `round()`, so a half goes to the even integer (42.5 reads as 42), and
subtracts the dot offset after rounding, so that adding it back gives exactly the plain rounded y; two keys
that go down at the same tick are ordered by their step order, as the board applies them; a schedule `BleLink` does not
send (`validate_schedule`) gets the same `Failure` here, and no time passes.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.link import InputError, SendReport
from src.input.protocol import (
    MAX_STEP_DELTA, MAX_STEPS, MAX_TOTAL_DELTA, Accepted, Done, DoneStatus, Key, MoveKeys, Step, key_name, transitions,
    validate_schedule,
)
from src.route.position import foot_from_dot
from src.route.sim.world import SimParams, SimWorld

_ARROWS = frozenset({Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN})
_NS_PER_100US = 100_000


class UnknownMove(Exception):
    """A schedule with a move key of the class in a shape the simulator has no move for. It is raised, not returned: a
    `Failure` would look like a link fault and the walker would try again."""


class SimClock:
    """Virtual time in ns; `sleep` advances it and never blocks."""

    def __init__(self, start_ns: int = 1_000_000_000) -> None:
        self._now_ns = int(start_ns)

    def now_ns(self) -> int:
        return self._now_ns

    def sleep(self, seconds: float) -> None:
        self.advance(round(seconds * 1e9))

    def advance(self, ns: int) -> None:
        if ns < 0:
            raise ValueError(f"virtual time cannot go backwards, got {ns} ns")
        self._now_ns += int(ns)


@dataclass(frozen=True)
class _Press:
    """One press of one key. `down_at` and `up_at` number the schedule's key changes (one per step), so that they order
    two changes at one tick."""
    key: Key
    down_100us: int
    down_at: int
    up_100us: int
    up_at: int


def _presses(steps: Sequence[Step]) -> list[_Press]:
    """The presses of a valid schedule, in the order their keys go down."""
    presses: list[_Press] = []
    held: dict[Key, int] = {}  # key -> index of its press that is not lifted yet
    for at, (t, key, is_down) in enumerate(transitions(steps)):
        if is_down:
            held[key] = len(presses)
            presses.append(_Press(key, t, at, t, at))  # its up is filled in below
        else:
            index = held.pop(key)
            presses[index] = replace(presses[index], up_100us=t, up_at=at)
    return presses


class SimLink:
    """Satisfies the `Link` protocol in `src/input/input_layer.py` (`play` / `release_all`) for `InputLayer` (G16)."""

    def __init__(self, world: SimWorld, clock: SimClock, params: SimParams, keys: MoveKeys = MoveKeys(),
                 on_other: Callable[[tuple[Key, ...], int], None] | None = None) -> None:
        self.world = world
        self.clock = clock
        self.params = params
        self.keys = keys
        self.on_other = on_other  # keys in press order, the schedule's end on the simulator's clock
        self.fail_next: list[InputError] = []  # tests push errors; play pops one and fails without moving
        self.plays = 0                          # every play call, failed ones included
        self._seq = 0

    def _next_seq(self) -> int:
        self._seq += 1
        return self._seq

    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
        self.plays += 1
        if self.fail_next:
            return Failure(self.fail_next.pop(0))
        deltas = [step.delta_100us for step in steps]  # `BleLink._play`'s two checks, in its order
        if len(steps) > MAX_STEPS or sum(deltas) > MAX_TOTAL_DELTA or any(d > MAX_STEP_DELTA for d in deltas):
            return Failure(InputError.TOO_LONG)
        if not is_successful(validate_schedule(steps)):
            return Failure(InputError.REJECTED)
        seq = self._next_seq()
        sent_ns = self.clock.now_ns()
        self.clock.advance(round(self.params.link_latency_s * 1e9))
        written_ns = self.clock.now_ns()
        self.clock.advance(sum(deltas) * _NS_PER_100US)
        t_end = self.clock.now_ns()
        self._apply(_presses(steps), t_end)
        return Success(SendReport(seq, sent_ns, written_ns, written_ns, t_end, Accepted(seq, 0),
                                  Done(seq, DoneStatus.OK, None, 0, 0, ())))

    def _apply(self, presses: list[_Press], t_end: int) -> None:
        """Decode the presses into one world move; the rows of the module's docstring, in its order."""
        pressed = tuple(press.key for press in presses)
        jump, teleport = self.keys.jump, self.keys.teleport
        if len(presses) == 1 and pressed[0] in _ARROWS:
            (only,) = presses
            self.world.walk(only.key, (only.up_100us - only.down_100us) / 10, t_end)
            return
        if len(presses) == 2 and pressed[0] in _ARROWS and presses[1].down_at < presses[0].up_at:
            arrow, second = pressed  # the second key went down inside the arrow's press
            if second == teleport:
                self.world.teleport(arrow, t_end)
                return
            if second == jump and arrow == Key.DOWN:
                self.world.drop(t_end)
                return
            if second == jump and arrow in (Key.LEFT, Key.RIGHT):
                self.world.jump_off(arrow, t_end)
                return
        if pressed == (jump,):
            self.world.nothing(t_end)
            return
        if {jump, teleport, self.keys.up} & set(pressed):
            raise UnknownMove("no simulated move for the keys " + ", ".join(map(key_name, pressed)))
        self.world.nothing(t_end)
        if self.on_other is not None:
            self.on_other(pressed, t_end)

    def release_all(self) -> Result[SendReport, InputError]:
        seq = self._next_seq()
        now = self.clock.now_ns()
        return Success(SendReport(seq, now, now, None, now, None, Done(seq, DoneStatus.OK, None, 0, 0, ())))


def read_of(pos: tuple[float, float], params: SimParams) -> tuple[int, int]:
    """What the walker reads for a character at world position `pos`: rounded to ints, the dot drawn
    `dot_above_foot_px` above the foot, then moved down by `foot_from_dot` (the default reads the rounded foot)."""
    x, y = pos
    return foot_from_dot((round(x), round(y) - params.dot_above_foot_px))


class SimPositionSource:
    """The world's position at the clock's time as the walker reads it (`read_of`); `Failure("miss")` with `miss_p`."""

    def __init__(self, world: SimWorld, clock: SimClock, miss_p: float, rng: np.random.Generator) -> None:
        self.world = world
        self.clock = clock
        self.miss_p = miss_p
        self.rng = rng

    def read(self) -> Result[tuple[int, int], str]:
        if self.rng.random() < self.miss_p:
            return Failure("miss")
        return Success(read_of(self.world.position_at(self.clock.now_ns()), self.world.params))
