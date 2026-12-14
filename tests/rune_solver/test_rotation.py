"""Tests for the rune rotation, the `between_legs` hook that runs rune trips (rune plan task C19, contract R10).

The plan's tests 8 to 11 and 13 (piece b). The rotation is driven by hand with `BetweenLegs` events: a `CappedWatch`
(`rune_fakes.FakeWatch` on a `FakeClock`, with a read cap) gives `latest()`, and a `FakeTrip` records each
`run(sighting, lap, leg)` and returns scripted `TripResult`s. Test 12 (a real `RouteWalker` and a real `RuneTrip` in
the simulator) is piece c's; the walker's side of the hook is `test_between_legs.py`'s (tests 1 to 7).

Caps, so no mutant can hang a test: `CappedWatch.latest` fails after `READ_CAP` reads, `SeqWatch.latest` when its
script is used up, `FakeTrip.run` on a trip past its script, and test 13's child process has a 120 s timeout.
"""

import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path

import pytest
from rune_fakes import S, FakeClock, FakeWatch

from src.route.leg_log import LegOutcome, LegRecord
from src.route.walker import BetweenLegs
from src.rune_solver.attempt_log import AttemptOutcome as O
from src.rune_solver.rotation import RuneRotation
from src.rune_solver.trip import TripResult
from src.rune_solver.watch import RuneSighting

REPO = Path(__file__).resolve().parents[2]
READ_CAP = 20
POS_1 = (90, 57)  # C15's floor icon
POS_2 = (120, 57)  # another place: a new rune number (R8)
STOPS = (O.STOPPED, O.LINK_DOWN, O.BAD_MINIMAP, O.NO_ROUTE)  # BAD_MINIMAP: H150; NO_ROUTE: H157


def sighting(rune: int = 1, last: int = S, *, present: bool = True, pos: tuple[int, int] = POS_1,
             first: int = S) -> RuneSighting:
    return RuneSighting(rune, pos, first, last, present, 0 if present else 1, None)


def event(lap: int = 1, leg: int = 2) -> BetweenLegs:
    record = LegRecord(lap, leg, (10, 60), (40, 60), 0, 0, LegOutcome.REACHED, (), 0, 0, 0)
    return BetweenLegs(lap, leg, record)


def result(outcome: O, rune: int = 1) -> TripResult:
    return TripResult(rune, 1, outcome, (90, 60))


class CappedWatch(FakeWatch):
    """`FakeWatch` whose `latest()` fails the test after `READ_CAP` reads."""

    def latest(self):
        if self.looks >= READ_CAP:
            raise AssertionError(f"latest() read more than {READ_CAP} times")
        return super().latest()


class SeqWatch:
    """`latest()` call k returns `script[k - 1]`; a call past the script fails the test."""

    def __init__(self, script: Sequence[RuneSighting | None]) -> None:
        self._script = list(script)
        self.looks = 0

    def latest(self):
        self.looks += 1
        if self.looks > len(self._script):
            raise AssertionError("latest() read past its script")
        return self._script[self.looks - 1]


class FakeTrip:
    """`run` call k appends `(sighting, lap, leg)` to `calls`, runs `during(k)` (e.g. to move the clock while the trip
    runs) and returns `results[k - 1]`; a call past the results fails the test."""

    def __init__(self, results: Sequence[TripResult], *, during: Callable[[int], None] | None = None) -> None:
        self._results = list(results)
        self._during = during
        self.calls: list[tuple[RuneSighting, int, int]] = []

    def run(self, sighting: RuneSighting, lap: int, leg: int) -> TripResult:
        self.calls.append((sighting, lap, leg))
        k = len(self.calls)
        if k > len(self._results):
            raise AssertionError(f"trip {k} run, only {len(self._results)} scripted")
        if self._during is not None:
            self._during(k)
        return self._results[k - 1]


class Rig:
    def __init__(self, script: Sequence, results: Sequence[TripResult], *, trip_ends_at: int | None = None,
                 watch=None) -> None:
        self.clock = FakeClock()
        self.watch = CappedWatch(self.clock, script) if watch is None else watch
        during = None if trip_ends_at is None else self._end_trip_at(trip_ends_at)
        self.trip = FakeTrip(results, during=during)
        self.stops = 0
        self.rotation = RuneRotation(self.watch, self.trip, self._stop_walker)

    def _end_trip_at(self, t_ns: int) -> Callable[[int], None]:
        def during(k: int) -> None:  # the trip runs until t_ns; the watch's looks meanwhile are due as it returns
            self.clock.now = max(self.clock.now, t_ns)
        return during

    def _stop_walker(self) -> None:
        self.stops += 1

    def call_at(self, t_ns: int, lap: int = 1, leg: int = 2) -> None:
        self.clock.now = t_ns
        self.rotation(event(lap, leg))


# ---- test 8 ----

@pytest.mark.parametrize("script", [[], [(S, sighting(present=False))]], ids=["no_sighting", "present_false"])
def test_8_no_sighting_or_an_absent_rune_runs_no_trip(script):
    rig = Rig(script, [])
    rig.call_at(2 * S)
    assert rig.trip.calls == []
    assert rig.rotation.trips == ()
    assert rig.rotation.ended_by is None
    assert rig.stops == 0


# ---- test 9 ----

def test_9a_a_present_rune_runs_one_trip_with_the_events_lap_and_leg():
    seen = sighting()
    rig = Rig([(S, seen)], [result(O.UNREACHED)])
    rig.call_at(S, lap=1, leg=2)
    assert len(rig.trip.calls) == 1
    got, lap, leg = rig.trip.calls[0]
    assert got is seen
    assert (lap, leg) == (1, 2)


def test_9b_after_solved_a_larger_last_seen_ns_runs_a_second_trip():
    """N4 B2: the icon is still there after a SOLVED, so the read was wrong."""
    rig = Rig([(S, sighting(last=S)), (2 * S, sighting(last=2 * S)), (3 * S, sighting(last=3 * S))],
              [result(O.SOLVED), result(O.SOLVED)], trip_ends_at=2 * S)
    rig.call_at(S, lap=1, leg=2)
    rig.call_at(3 * S, lap=1, leg=3)
    assert [(s.rune, s.last_seen_ns, lap, leg) for s, lap, leg in rig.trip.calls] == [(1, S, 1, 2), (1, 3 * S, 1, 3)]


def test_9c_after_solved_the_kept_last_seen_ns_or_an_absent_look_runs_no_trip():
    """The kept value is `latest().last_seen_ns` as the trip returns (2 s), not the sighting's own (1 s)."""
    rig = Rig([(S, sighting(last=S)), (2 * S, sighting(last=2 * S)), (4 * S, sighting(last=3 * S, present=False))],
              [result(O.SOLVED)], trip_ends_at=2 * S)
    rig.call_at(S)
    rig.call_at(3 * S, leg=3)  # present, last_seen_ns 2 s: the value kept at the trip's end
    rig.call_at(4 * S, leg=4)  # present=False, though its last_seen_ns (3 s) is larger
    assert len(rig.trip.calls) == 1


def test_9d_after_solved_with_latest_none_as_the_trip_returns_the_sightings_own_last_seen_ns_is_kept():
    watch = SeqWatch([sighting(last=S), None, sighting(last=S), sighting(last=2 * S), None])
    rig = Rig([], [result(O.SOLVED), result(O.UNREACHED)], watch=watch)
    rig.call_at(S)  # reads 1 and 2: the trip, then None as it returns, so S is kept
    rig.call_at(2 * S, leg=3)  # read 3: last_seen_ns S, the kept value: no trip
    rig.call_at(3 * S, leg=4)  # read 4: 2 s > S: the second trip (UNREACHED, so no read as it returns)
    assert [s.last_seen_ns for s, _, _ in rig.trip.calls] == [S, 2 * S]
    assert watch.looks == 4


def test_9e_after_solved_a_new_rune_number_runs_a_trip():
    rig = Rig([(S, sighting(1, last=S)), (3 * S, sighting(2, last=3 * S, pos=POS_2, first=3 * S))],
              [result(O.SOLVED), result(O.SOLVED, rune=2)])
    rig.call_at(S)
    rig.call_at(3 * S, leg=3)
    assert [(s.rune, s.pos) for s, _, _ in rig.trip.calls] == [(1, POS_1), (2, POS_2)]


# ---- test 10 ----

@pytest.mark.parametrize("outcome", [O.UNREACHED, O.RUNE_GONE])
def test_10_a_rune_not_solved_runs_no_trip_again_and_the_same_rune_at_a_new_place_does(outcome):
    """A handled number gets no second trip after anything but SOLVED, even with a larger last_seen_ns; the rune seen at
    a new position is a new number (R8) and gets its trip."""
    rig = Rig([(S, sighting(1, last=S)), (2 * S, sighting(1, last=2 * S)),
               (3 * S, sighting(2, last=3 * S, pos=POS_2, first=3 * S))],
              [result(outcome), result(O.UNREACHED, rune=2)])
    rig.call_at(S)
    rig.call_at(2 * S, leg=3)  # rune 1 still present, seen later: no trip
    assert len(rig.trip.calls) == 1
    rig.call_at(3 * S, leg=4)
    assert [s.rune for s, _, _ in rig.trip.calls] == [1, 2]


# ---- test 11 ----

@pytest.mark.parametrize("outcome", STOPS)
def test_11a_a_trip_that_ends_the_run_stops_the_walker_once(outcome):
    done = result(outcome)
    rig = Rig([(S, sighting())], [done])
    rig.call_at(S)
    assert rig.stops == 1
    assert rig.rotation.ended_by is outcome
    assert rig.rotation.trips == (done,)


@pytest.mark.parametrize("outcome", [O.SOLVED, O.RUNE_GONE, O.UNREACHED])
def test_11b_any_other_trip_end_leaves_the_walker_going(outcome):
    done = result(outcome)
    rig = Rig([(S, sighting())], [done])
    rig.call_at(S)
    assert rig.stops == 0
    assert rig.rotation.ended_by is None
    assert rig.rotation.trips == (done,)


def test_11c_trips_holds_the_results_in_order():
    first, second, third = result(O.UNREACHED, 1), result(O.SOLVED, 2), result(O.LINK_DOWN, 3)
    rig = Rig([(S, sighting(1)), (2 * S, sighting(2, last=2 * S, pos=POS_2, first=2 * S)),
               (3 * S, sighting(3, last=3 * S, pos=POS_1, first=3 * S))], [first, second, third])
    rig.call_at(S)
    assert rig.rotation.trips == (first,)
    rig.call_at(2 * S, leg=3)
    rig.call_at(3 * S, leg=4)
    assert rig.rotation.trips == (first, second, third)
    assert rig.rotation.ended_by is O.LINK_DOWN
    assert rig.stops == 1
    with pytest.raises(AttributeError):
        rig.rotation.trips = ()  # read-only


# ---- test 13 ----

@pytest.mark.slow
def test_13_importing_rotation_imports_no_model_capture_or_vision_module_and_the_walker_none_of_rune_solver():
    """The walker first: it must load no `src.rune_solver` module (contract g also checks it); then the rotation, which
    must load no `ultralytics`, `torch`, `bettercam` or `src.vision` module."""
    code = ("import sys; import src.route.walker; "
            "print(sorted(m for m in sys.modules if m.split('.')[:2] == ['src', 'rune_solver'])); "
            "import src.rune_solver.rotation; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    walker_line, rotation_line = done.stdout.strip().splitlines()
    assert walker_line == "[]"
    assert rotation_line == "[]"
