"""`RuneRunExtras` as a farm run uses it (full-bot spec DES-B5b 2.2 and 2.5, unit V4): what `view` shows, what `visit` and
`walk_to_stop` give back, and which end each of them leaves. The trip here is a script; whole farm runs over the real trip
are in tests/farm/test_farm_runes.py."""

from pathlib import Path
from types import SimpleNamespace

import pytest
from rune_fakes import FakeClock, FakeWatch

import src.rune_solver.run as run
from src.route.walker import RunSummary
from src.rune_solver.attempt_log import AttemptOutcome as O
from src.rune_solver.policy import RuneView, VisitLimit
from src.rune_solver.rune_book import RuneBook
from src.rune_solver.trip import TripResult
from src.rune_solver.watch import RuneSighting

S = 1_000_000_000
EV = SimpleNamespace(lap=2, leg=3)
LIMIT = VisitLimit(4, 120.0)
HERE, THERE = (60, 40), (20, 10)
NO_RUNE = RuneView(None, False, None, 0, 0, None, None)


def seen(rune: int, first_s: int, last_s: int, pos: tuple[int, int] = HERE, present: bool = True) -> RuneSighting:
    return RuneSighting(rune, pos, first_s * S, last_s * S, present, 0 if present else 3, None)


class Trip:
    """In place of `RuneTrip`: every visit takes a minute and ends as `ends`, every walk to stop 1 as `walk`."""

    def __init__(self, clock: FakeClock) -> None:
        self.clock, self.book, self.runs = clock, RuneBook(), []
        self.ends, self.walk, self.meanwhile = O.FAILED, None, lambda: None
        self.see = self.book.see

    def run(self, sighting, lap, leg, limit=None) -> TripResult:
        self.runs.append((sighting.rune, sighting.pos, lap, leg, limit))
        self.clock.sleep(60.0)
        self.meanwhile()
        return TripResult(sighting.rune, 3, self.ends, None, None, tries=2)

    def walk_to(self, pos, lap, leg):
        self.runs.append((pos, lap, leg))
        self.meanwhile()
        return self.walk


class Farm:
    """The extras after `attach`; `show` is the watch's next sighting."""

    def __init__(self) -> None:
        self.clock = FakeClock()
        self.clock.now = 0
        self.watch, self.trip, self.stops = FakeWatch(self.clock), Trip(self.clock), []
        self.extras = extras = run.farm_rune_extras(Path("unused"))
        extras._watch, extras._trip, extras._clock = self.watch, self.trip, self.clock  # pyright: ignore[reportAttributeAccessIssue]
        extras._trip_log = run.TripLog(self.trip, self.clock, lambda text, error: None)
        extras._stop_walker = lambda: self.stops.append(self.clock.now)

    def show(self, sighting: RuneSighting) -> RuneView:
        self.clock.now = max(self.clock.now, sighting.last_seen_ns)
        self.watch.add(self.clock.now, sighting)
        return self.extras.view()


def test_view_shows_a_rune_from_its_second_look_on_and_none_once_the_watch_has_failed():
    assert run.farm_rune_extras(Path("unused")).view() == NO_RUNE  # before `attach`
    farm = Farm()
    assert farm.extras.view() == NO_RUNE  # nothing seen yet
    assert farm.show(seen(1, 5, 5)) == RuneView(1, False, 5 * S, 0, 0, None, None)  # one look may be wrong
    assert farm.show(seen(1, 5, 6)).present
    assert not farm.show(seen(1, 5, 6, present=False)).present
    # hidden for a while, so the watch gave a new number: the rune keeps its first one and its age, and counts at once
    assert farm.show(seen(2, 12, 12)) == RuneView(1, True, 5 * S, 0, 0, None, None)
    farm.watch.broken = "every look failed: x"  # its last sighting stays `present` for ever
    assert farm.extras.view() == NO_RUNE and farm.extras.watch_fault() == "every look failed: x"
    assert farm.extras.stop_keys()["rune_watch_fault"] == "every look failed: x"


def test_visits_are_counted_for_the_rune_whatever_number_the_watch_gives_it():
    farm = Farm()
    farm.show(seen(1, 5, 6))
    first = farm.extras.visit(EV, LIMIT)
    farm.show(seen(4, 70, 70))  # the same place under another number
    second = farm.extras.visit(EV, LIMIT)
    assert (first.rune, second.rune, second.tries) == (1, 1, 2)
    assert farm.trip.runs == [(1, HERE, 2, 3, LIMIT), (4, HERE, 2, 3, LIMIT)]  # the newest sighting, always with the limit
    assert farm.extras.view() == RuneView(1, True, 5 * S, 2, 4, farm.clock.now, O.FAILED)
    assert farm.stops == []  # farming goes on
    assert [e["rune"] for e in farm.extras.stop_keys()["rune_trips"]] == [1, 4]


def test_one_look_at_another_place_during_the_skills_starts_no_visit():
    """Without a route to that place the trip would end the run with 14, over a sight that may be wrong."""
    farm = Farm()
    assert farm.show(seen(1, 5, 6)).present
    farm.show(seen(2, 8, 8, THERE))
    got = farm.extras.visit(EV, LIMIT)
    assert (got.outcome, got.attempts, farm.trip.runs) == (O.RUNE_GONE, 0, [])
    assert farm.show(seen(2, 8, 9, THERE)) == RuneView(2, True, 8 * S, 0, 0, None, None)  # its first visit is still to come


@pytest.mark.parametrize("ends, stop, gives, reason", [
    (O.NO_ROUTE, False, O.NO_ROUTE, "no_route"),
    (O.BAD_MINIMAP, False, O.BAD_MINIMAP, "bad_minimap"),
    (O.LINK_DOWN, False, O.LINK_DOWN, "link_down"),
    (O.LINK_DOWN, True, O.LINK_DOWN, "link_down"),  # its own cause; the stop stands beside it as the trigger
    (O.STOPPED, True, O.STOPPED, None),  # the stop's trigger names the end
    (O.BAD_READ, True, O.STOPPED, None),  # the trip gave its last round's outcome although a stop had come
    (O.UNREACHED, True, O.STOPPED, None),
    (O.UNREACHED, False, O.UNREACHED, None)])
@pytest.mark.parametrize("walk", [False, True])
def test_what_ends_the_run_stops_the_walker_and_is_named(ends, stop, gives, reason, walk):
    farm = Farm()
    farm.show(seen(1, 5, 6))
    if walk:
        farm.trip.ends, farm.trip.walk = O.SOLVED, ends
        assert farm.extras.visit(EV, LIMIT).outcome is O.SOLVED and farm.stops == []
    else:
        farm.trip.ends = ends
    if stop:
        farm.trip.meanwhile = farm.extras.on_stop
    got = farm.extras.walk_to_stop(EV, (13, 60)) if walk else farm.extras.visit(EV, LIMIT).outcome
    assert got is gives and len(farm.stops) == (gives is not O.UNREACHED)
    assert farm.extras.end_reason(RunSummary(1, 5, "stopped")) == reason
    assert farm.extras.stop_keys()["rune_ended_by"] == (None if gives is O.UNREACHED else gives.value)


def test_a_solve_stays_one_when_a_stop_comes_with_it_but_an_arrival_does_not():
    farm = Farm()
    farm.show(seen(1, 5, 6))
    farm.trip.ends, farm.trip.meanwhile = O.SOLVED, farm.extras.on_stop
    assert farm.extras.visit(EV, LIMIT).outcome is O.SOLVED
    assert farm.extras.walk_to_stop(EV, (13, 60)) is O.STOPPED  # else the farm would wait there and go on


def test_no_walk_to_stop_1_unless_the_last_visit_solved_the_rune():
    """Only that visit is known to leave no rune panel open, and nothing in this walk looks for one."""
    farm = Farm()
    farm.show(seen(1, 5, 6))
    farm.trip.ends = O.SOLVED
    farm.extras.visit(EV, LIMIT)
    farm.trip.ends = O.NO_PANEL
    farm.extras.visit(EV, LIMIT)
    with pytest.raises(RuntimeError, match="without a solved rune"):
        farm.extras.walk_to_stop(EV, (13, 60))
    assert len(farm.trip.runs) == 2
