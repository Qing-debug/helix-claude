"""Tests for a rune visit with a limit: `RuneTrip.run` with a `VisitLimit`, and `_finish` (full-bot spec DES-B5b 2.3,
unit V2). After a visit the farm walks on, also when the rune is not solved, so a visit that ends in any way that lets
the run go on leaves no rune panel open and stands on ground the map knows. The rig is test_trip.py's. Limits, times and
lines are written out here on purpose. The panel cases of the visit's end are in test_trip_panel.py, the failed answers
a rune keeps from trip to trip in test_trip.py.
"""

import random
from dataclasses import replace

import numpy as np
import pytest
from returns.result import Success
from rune_fakes import FakeFarm, FakeFrames, FakePanelDetector, attempt_result
from test_trip import IN, OUT, POLL_NS, READ_1, RUNE, O, Rig, S, _ff2, _icon, _ledge, make, run, sighting, trip_map

import src.rune_solver.trip as trip_module
from src.route.leg_log import LegOutcome
from src.route.route_graph import RouteGraph
from src.rune_solver.policy import VisitLimit
from src.rune_solver.trip import RoundResult, TripResult
from src.rune_solver.trip_graph import back_node

LIMIT = VisitLimit(4, 120.0)
BOX = (100, 100, 300, 140)

# how a scripted round ends: outcome, is_try, interact_sent, panel_opened
End = tuple[O, bool, bool, bool]
TRY: End = (O.FAILED, True, True, True)
SOLVED: End = (O.SOLVED, True, True, True)
BAD_READ: End = (O.BAD_READ, False, True, True)
NO_PANEL: End = (O.NO_PANEL, False, True, False)
UNREACHED: End = (O.UNREACHED, False, False, False)
GONE: End = (O.RUNE_GONE, False, False, False)
HELD: End = (O.GUARDED, False, False, False)  # the guard's no before the interact key


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def scripted(rig: Rig, monkeypatch, *script: tuple[float, End]) -> None:
    """Round k takes `script[k][0]` seconds and ends as `script[k][1]` (the last entry again), with no record."""
    rounds: list[int] = []

    def one_round(trip, lap, leg) -> RoundResult:
        rounds.append(trip.n)
        took_s, (outcome, is_try, sent, opened) = script[min(len(rounds), len(script)) - 1]
        rig.clock.sleep(took_s)
        return RoundResult(outcome, is_try, sent, opened, None, rig.clock.now_ns(), None, "")

    monkeypatch.setattr(rig.trip, "_round", one_round)


def no_panel_shows(rig: Rig) -> None:
    """The pictures after a round that saw no panel: a visit looks once more before the farm walks."""
    rig.trip._frames = FakeFrames([np.zeros((4, 4, 3), np.uint8)], clock=rig.clock)
    rig.trip._a = FakePanelDetector([None])  # pyright: ignore[reportAttributeAccessIssue]


def seconds(rig: Rig) -> float:
    """The fake time that has passed since the visit began."""
    return (rig.clock.now - S) / S


# ---- The limits ----

@pytest.mark.parametrize("script, rounds, took_s", [
    ([(5.0, TRY)], 4, 26.0),  # 4 rounds and 3 waits of 2 s: no wait after the last
    ([(5.0, NO_PANEL), (5.0, BAD_READ), (5.0, TRY)], 6, 40.0),
], ids=["four_tries", "rounds_that_are_no_tries"])
def test_four_tries_end_the_visit(rg, monkeypatch, script, rounds, took_s):
    rig = make(rg, monkeypatch, [IN])
    scripted(rig, monkeypatch, *script)
    result = rig.trip.run(sighting(), 1, 2, LIMIT)
    assert (result.outcome, result.attempts, result.tries) == (O.FAILED, rounds, 4)
    assert seconds(rig) == pytest.approx(took_s, abs=0.01)


@pytest.mark.parametrize("kind, first_s, rounds, took_s", [
    (TRY, 117.9, 2, 129.9), (TRY, 118.1, 1, 118.1), (UNREACHED, 119.4, 2, 129.9), (UNREACHED, 119.6, 1, 119.6)])
def test_no_round_begins_after_120_s_and_a_begun_one_is_finished(rg, monkeypatch, kind, first_s, rounds, took_s):
    """The next round would begin 2 s after a round that pressed the interact key, 0.5 s after one that did not. When
    that is too late, the visit ends at once, without the wait."""
    rig = make(rg, monkeypatch, [IN])
    scripted(rig, monkeypatch, (first_s, kind), (10.0, kind))
    result = rig.trip.run(sighting(), 1, 2, LIMIT)
    assert (result.outcome, result.attempts) == (kind[0], rounds)
    assert seconds(rig) == pytest.approx(took_s, abs=0.01)


def test_the_walk_to_the_rune_is_inside_the_120_s(rg, monkeypatch):
    rig = make(rg, monkeypatch, [OUT, IN], [O.FAILED])
    rig.walker.on_call = lambda k: rig.clock.sleep(119.0)
    result, _ = run(rig, limit=LIMIT)
    assert len(rig.walker.calls) == 1 and result == TripResult(RUNE, 1, O.FAILED, IN)


def test_time_used_up_in_the_wait_ends_the_visit_without_a_record(rg, monkeypatch):
    """A drink or a hold in the wait between two rounds can take the rest of the time."""
    rig = make(rg, monkeypatch, [IN], [O.FAILED])
    latest = rig.watch.latest

    def slow():
        if len(rig.sink.attempts) == 1 and seconds(rig) < 100.0:
            rig.clock.sleep(125.0)
        return latest()

    monkeypatch.setattr(rig.watch, "latest", slow)
    result, records = run(rig, limit=LIMIT)
    assert seconds(rig) > 120.0 and len(rig.attempts.attempts) == len(records) == 1
    assert (result.outcome, result.attempts, result.tries) == (O.FAILED, 1, 1)


def test_no_limit_as_before(rg, monkeypatch):
    """The supervised run goes on until the rune is solved, and says nothing about a visit."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [IN], [O.FAILED] * 6 + [O.SOLVED], log=logged.append)
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.FAILED] * 6 + [O.SOLVED]
    assert result == TripResult(RUNE, 7, O.SOLVED, IN) and result.tries == 7 and logged == []


# ---- How a visit ends ----

@pytest.mark.parametrize("outcome", [O.FAILED, O.NO_PANEL, O.BAD_READ])
def test_a_failed_visit_on_ground_the_map_lacks_walks_back(rg, monkeypatch, outcome):
    """The rotation's walker cannot place her there and would end the run off the map, after a plain failed visit."""
    (lx, ly), _ = _ledge()
    rig = make(rg, monkeypatch, [(lx - 7, ly)], [outcome], rune_pos=_icon((lx, ly)))
    no_panel_shows(rig)
    result, _ = run(rig, _icon((lx, ly)), limit=VisitLimit(1, 1.0))
    assert result == TripResult(RUNE, 1, outcome, (lx - 7, ly))
    assert rig.walker.tg is not None
    assert [call[3] for call in rig.walker.calls] == [back_node(rig.walker.tg, trip_map(rg))]


@pytest.mark.parametrize("outcome, lost", [(O.STOPPED, None), (O.LINK_DOWN, None), (O.BAD_MINIMAP, None),
                                           (O.NO_ROUTE, None), (O.UNREACHED, "off_map")])
def test_ends_of_the_run_send_nothing_more(rg, monkeypatch, outcome, lost):
    """Off the map and with the panel open, where any other end waits for the panel, walks back and says a line."""
    (lx, ly), _ = _ledge()
    logged: list[str] = []
    rig = make(rg, monkeypatch, [(lx - 7, ly)], [O.FAILED], rune_pos=_icon((lx, ly)), log=logged.append)
    real = rig.trip._round

    def ends(trip, lap, leg) -> RoundResult:
        done = real(trip, lap, leg)
        trip.panel = rig.clock.now
        return replace(done, outcome=outcome, lost=lost)

    monkeypatch.setattr(rig.trip, "_round", ends)
    result = rig.trip.run(sighting(pos=_icon((lx, ly))), 1, 2, LIMIT)
    assert result == TripResult(RUNE, 1, outcome, (lx - 7, ly), lost)
    assert rig.walker.calls == [] and logged == [] and seconds(rig) < 0.01


@pytest.mark.parametrize("script, lines", [
    ([(9.0, NO_PANEL), (12.0, TRY)],
     ["rune 3: not solved in this visit (4 tries in 5 rounds, 65 s)"]),
    ([(118.4, TRY)], ["rune 3: not solved in this visit (1 try in 1 round, 118 s)"]),
    ([(27.8, NO_PANEL)], ["rune 3: no rune window was seen in this visit (5 rounds, 147 s): wrong place, wrong interact "
                          "key, or no usable picture of the game; the reader was never asked"]),
    ([(40.0, UNREACHED)], ["rune 3: not reached in this visit (3 rounds, 121 s)"]),
    ([(1.0, UNREACHED), (39.0, HELD)], [
        "rune 3: the character stood at the rune, but the interact key was not pressed in this visit (4 rounds, 120 s): the "
        "safety check before the key said no, or the board refused the key; the attempt lines of this rune say which"]),
    ([(5.0, TRY), (0.0, GONE)], ["rune 3 is gone"]),
    ([(5.0, SOLVED)], []),
], ids=["panels", "one_try", "no_panel", "not_reached", "key_not_pressed", "gone", "solved"])
def test_the_line_after_a_visit(rg, monkeypatch, script, lines):
    logged: list[str] = []
    rig = make(rg, monkeypatch, [IN], log=logged.append)
    scripted(rig, monkeypatch, *script)
    no_panel_shows(rig)
    rig.trip.run(sighting(), 1, 2, LIMIT)
    assert logged == lines


def test_a_key_the_board_refused_is_not_called_not_reached(rg, monkeypatch):
    """She stood at the rune: "not reached" would send Hong to the map for a fault it does not have."""
    logged: list[str] = []
    refused = attempt_result(O.NO_PANEL, detail="interact key refused: REJECTED", space_failed=True)
    rig = make(rg, monkeypatch, [IN], [refused] * 60, log=logged.append)
    rig.trip.run(sighting(), 1, 2, VisitLimit(4, 3.0))
    assert len(logged) == 1 and "stood at the rune, but the interact key was not pressed" in logged[0]


# ---- Whatever happens ----

def test_no_key_goes_into_an_open_panel_in_any_visit(rg, monkeypatch):
    """150 made-up visits: rounds that leave the panel open, she is pushed away, the rune goes, a stop comes. No walk
    and no pause of the farm, which presses potion keys, begins while the panel is open, and none is open when the farm
    goes on. No round begins after the time limit."""
    rng = random.Random(5)
    (lx, ly), _ = _ledge()
    rune, near, away = _icon((lx, ly)), (lx - 7, ly), (lx - 25, ly + 10)
    leaves_open = [attempt_result(outcome, read=READ_1, t_space_ns=0, panel_xyxy=BOX)
                   for outcome in (O.BAD_READ, O.GUARDED, O.ARROWS_IGNORED)]
    entries = [*leaves_open * 2, O.FAILED, O.FAILED, O.UNKNOWN, O.NO_PANEL, O.SOLVED, O.LINK_DOWN]
    seen: dict[O, int] = {}
    waited = 0
    for _ in range(150):
        rig = make(rg, monkeypatch, [rng.choice([near, near, away, "no dot"]) for _ in range(8)] + [near],
                   [rng.choice(entries) for _ in range(6)], rune_pos=rune, legs=(LegOutcome.TIMED_OUT,), leg_moves=1,
                   log=lambda line: None)
        clock, closes = rig.clock, [0]

        class Panel:
            def find(self, frame):
                return Success(BOX if clock.now < closes[0] else None)

        def attempt(*args, **kwargs):
            res = rig.attempts.attempt(*args, **kwargs)
            if res.outcome not in (O.BAD_READ, O.GUARDED, O.ARROWS_IGNORED):
                return res
            closes[0] = clock.now + round(rng.uniform(0.0, 10.4) * S)
            return replace(res, t_panel_first_ns=clock.now)

        def closed(*_) -> None:
            assert clock.now >= closes[0]

        monkeypatch.setattr(trip_module, "attempt", attempt)
        monkeypatch.setattr(rig.trip, "_frames", FakeFrames([np.zeros((4, 4, 3), np.uint8)], clock=clock))
        monkeypatch.setattr(rig.trip, "_a", Panel())
        rig.walker.on_call = rig.layer.on_call = closed

        def pause(name: str, k: int) -> None:
            if name == "idle":
                closed()
                clock.sleep(rng.choice([0.0, 0.0, 0.0, 0.3]))

        rig.trip.set_hooks(FakeFarm(on_call=pause).hooks)
        if rng.random() < 0.4:
            clock.alarm_ns = S + round(rng.uniform(0.0, 30.0) * S)
        if rng.random() < 0.4:
            rig.watch.add(S + round(rng.uniform(0.0, 30.0) * S), sighting(pos=rune, present=False, looks_absent=3))
        limit = VisitLimit(rng.randint(1, 4), rng.uniform(1.0, 40.0))
        result = rig.trip.run(sighting(pos=rune), 1, 2, limit)
        records = rig.sink.attempts
        assert result.attempts == len(records) and result.tries <= limit.max_tries
        assert all(rec.start_ns <= S + limit.max_s * S + POLL_NS for rec in records)
        if result.outcome not in trip_module.ENDS_THE_RUN:
            closed()
            waited += clock.now > records[-1].end_ns + S // 10
        seen[result.outcome] = seen.get(result.outcome, 0) + 1
    assert waited > 20 and {O.BAD_READ, O.GUARDED, O.ARROWS_IGNORED, O.FAILED, O.RUNE_GONE, O.SOLVED, O.STOPPED,
                            O.LINK_DOWN} <= set(seen)
