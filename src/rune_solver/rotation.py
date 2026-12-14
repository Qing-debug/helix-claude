"""Rune rotation (contract R10, task C19): the hook C20 passes as `WalkerConfig.between_legs`, which runs a rune's
trip between two rotation legs.

The walker calls it on its own thread after a leg that ended `REACHED` or `TIMED_OUT` is written, before the next
leg, and never after a stop (`src/route/walker.py`, `_between_legs`). Each call:
  1. Reads `watch.latest()`. None, `present=False`, or a rune number already handled returns at once, except a number
     whose last trip ended `SOLVED` and whose `last_seen_ns` is now larger than the one kept at that trip's end: the
     icon is still there, so the `SOLVED` read was wrong (e.g. the character's dot over the icon; N4 B1, B2).
  2. Else `trip.run(sighting, ev.lap, ev.leg)`. The number joins the handled set whatever the outcome (a rune seen at
     a new position is a new number, R8). After `SOLVED` it keeps `latest().last_seen_ns` read as the trip returns,
     or the sighting's own when `latest()` is None.
  3. The result is appended to `trips`. `STOPPED`, `LINK_DOWN`, `BAD_MINIMAP` (H150) and `NO_ROUTE` (H157) set
     `ended_by` and call `stop_walker()` (C20 passes `walker.stop_now`) once, so the rotation does not resume (Review
     Focus 5): the walker's next `walk_leg` returns `STOPPED` at its first check and `run` returns `"stopped"`, and
     C20 reads `ended_by` for the exit code.
After the hook returns otherwise, the walker's next leg starts from the measured position (DC3: B's planner re-plans).

Where the plan is silent:
- A later trip of a number replaces what the first kept: one that ends `SOLVED` again keeps the new `last_seen_ns`
  (a third trip follows only a still larger one); one that ends any other way leaves the number handled for good.
- `latest()` read as a `SOLVED` trip returns may already hold a newer number; its `last_seen_ns` is kept all the
  same, which changes nothing, because the watch never goes back to an older number (R8).
- `ended_by` is set before `stop_walker()` is called, so a `stop_walker` that reads it sees the outcome.
- No `try` around `trip.run`: `RuneTrip.run` never raises (R9), and an exception leaves the walker's `run` through its
  `finally` (R10), as any exception from the hook does.
- One thread only: the walker's calls the hook; `trips` and `ended_by` are read after `run` returns (C20).
"""

from collections.abc import Callable
from typing import Protocol

from src.route.walker import BetweenLegs
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.trip import TripResult
from src.rune_solver.watch import RuneSighting, RuneWatch

# the trip outcomes that end the run: the rotation stops the walker (R10; BAD_MINIMAP H150, NO_ROUTE H157)
_ENDS_THE_RUN = frozenset({AttemptOutcome.STOPPED, AttemptOutcome.LINK_DOWN, AttemptOutcome.BAD_MINIMAP,
                           AttemptOutcome.NO_ROUTE})


class TripRunner(Protocol):
    """What the rotation runs a trip with (piece 3d, typing only): `RuneTrip` satisfies it; C20 passes a `TripLog`
    wrapping one."""

    def run(self, sighting: RuneSighting, lap: int, leg: int) -> TripResult: ...


class RuneRotation:
    """The `between_legs` hook (R10): at most one rune trip per call, see the module docstring."""

    def __init__(self, watch: RuneWatch, trip: TripRunner, stop_walker: Callable[[], None]) -> None:
        self._watch = watch
        self._trip = trip
        self._stop_walker = stop_walker  # walker.stop_now (C20)
        self._handled: set[int] = set()  # the rune numbers a trip has run for
        self._solved_seen: dict[int, int] = {}  # number -> last_seen_ns kept at the end of its last trip, if SOLVED
        self._trips: list[TripResult] = []
        self._ended_by: AttemptOutcome | None = None

    @property
    def trips(self) -> tuple[TripResult, ...]:
        """Every trip's result, in order."""
        return tuple(self._trips)

    @property
    def ended_by(self) -> AttemptOutcome | None:
        """`STOPPED`, `LINK_DOWN`, `BAD_MINIMAP` or `NO_ROUTE` of the trip that stopped the walker, else None."""
        return self._ended_by

    def __call__(self, ev: BetweenLegs) -> None:
        sighting = self._watch.latest()
        if sighting is None or not sighting.present:
            return
        rune = sighting.rune
        if rune in self._handled:
            kept = self._solved_seen.get(rune)
            if kept is None or sighting.last_seen_ns <= kept:
                return
        result = self._trip.run(sighting, ev.lap, ev.leg)
        self._handled.add(rune)
        if result.outcome is AttemptOutcome.SOLVED:
            after = self._watch.latest()
            self._solved_seen[rune] = (sighting if after is None else after).last_seen_ns
        else:
            self._solved_seen.pop(rune, None)
        self._trips.append(result)
        if result.outcome in _ENDS_THE_RUN:
            self._ended_by = result.outcome
            self._stop_walker()
