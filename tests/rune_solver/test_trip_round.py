"""Tests for one round of the rune trip, `RuneTrip._round` and its `RoundResult`, and for `TripResult.tries` in
src/rune_solver/trip.py (full-bot spec DES-B5a 1.3, build unit U4a). The trip's own behaviour is test_trip.py's, whose
rig these tests use: `make` puts scripted attempts in place of `solve.attempt` and `RuneTrip._judge`, or runs the
real two on `parts`. A `RoundResult` is what the loop around `_round` goes by, so each test also holds it against the
round's record.
"""

import pytest
from rune_fakes import RuneWorld, attempt_result, outcome_read
from test_trip import (FLOOR_RUNE, HANGING, IN, KEYS_1, OUT, POLL_NS, READ_1, ROPE_RUNE, ROPES, RUNE, RUNE_POS, UP_THERE,
                       WAIT_NS, O, Rig, _ff2, make, real_parts, run, sighting, tried)

from src.controller.rope_file import read_ropes
from src.input.link import InputError
from src.route.leg_log import LegOutcome
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.rune_solver.trip import Answer, RoundResult, TripResult, _Trip

ANSWER: Answer = (READ_1, KEYS_1)
BOX = (100, 100, 300, 140)
S = 1_000_000_000


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def one_round(rig: Rig, failed: frozenset[Answer] = frozenset()) -> tuple[RoundResult, _Trip]:
    """Round 1 of a trip whose failed answers so far are `failed`; checks what every round keeps: exactly one record,
    which says the same as the result, `is_try` as the record's `pressed`, and `failed` as it was."""
    trip = _Trip(RUNE, RUNE_POS, n=1, failed=failed)
    got = rig.trip._round(trip, 1, 2)
    (rec,) = rig.sink.attempts
    assert (rec.rune, rec.attempt) == (RUNE, 1)
    assert (got.outcome, got.detail, got.end_ns) == (rec.outcome, rec.detail, rec.end_ns)
    assert got.is_try is (rec.pressed is not None)
    assert got.end_pos == trip.end_pos
    assert trip.failed == failed  # only the caller adds an answer, or it is counted twice
    return got, trip


# ---- RoundResult ----

SOLVE = tried(READ_1, KEYS_1, O.SOLVED)
FAIL = tried(READ_1, KEYS_1, O.FAILED)
NO_PANEL = attempt_result(O.NO_PANEL, t_space_ns=0)
WRONG_COUNT = attempt_result(O.BAD_READ, t_space_ns=0, read=READ_1[:3], panel_xyxy=BOX)
IGNORED = attempt_result(O.ARROWS_IGNORED, detail="arrow keys: rejected", t_space_ns=0, read=READ_1, panel_xyxy=BOX)
CUT = (attempt_result(read=READ_1, pressed=KEYS_1, arrows_cut=True), outcome_read(O.FAILED))


@pytest.mark.parametrize("entry, outcome, is_try, interact_sent, panel_opened, answer", [
    pytest.param(SOLVE, O.SOLVED, True, True, True, ANSWER, id="solved"),
    pytest.param(FAIL, O.FAILED, True, True, True, ANSWER, id="failed_try"),
    pytest.param(NO_PANEL, O.NO_PANEL, False, True, False, None, id="no_panel"),
    pytest.param(WRONG_COUNT, O.BAD_READ, False, True, True, None, id="wrong_count"),
    pytest.param(IGNORED, O.ARROWS_IGNORED, False, True, True, None, id="arrows_ignored"),
    pytest.param(CUT, O.FAILED, True, True, True, None, id="arrows_cut"),
])
def test_round_result_fields(rg, monkeypatch, entry, outcome, is_try, interact_sent, panel_opened, answer):
    rig = make(rg, monkeypatch, [IN], [entry])
    before = frozenset({(READ_1, ("UP",) * 4)})
    got, _ = one_round(rig, before)
    assert (got.outcome, got.is_try, got.interact_sent, got.panel_opened, got.answer) == (
        outcome, is_try, interact_sent, panel_opened, answer)
    assert (got.end_pos, got.lost) == (IN, None)
    assert rig.attempts.attempts[0]["avoid"] == before


@pytest.mark.parametrize("legs, lost", [((LegOutcome.OFF_MAP,), "off_map"), ((LegOutcome.TIMED_OUT,), None)])
def test_round_result_fields_unreached(rg, monkeypatch, legs, lost):
    """No attempt, so nothing was sent; `lost` as `TripResult.lost`: the walk that made moves and timed out is not."""
    rig = make(rg, monkeypatch, [OUT], legs=legs, leg_moves=3)
    got, _ = one_round(rig)
    assert got == RoundResult(O.UNREACHED, False, False, False, None, got.end_ns, OUT, got.detail, lost)
    assert got.detail and rig.attempts.attempts == []


def test_round_result_fields_with_nothing_read(rg, monkeypatch):
    """A round that ends at its first check: a stop, or a rune that is gone."""
    rig = make(rg, monkeypatch, [IN], [O.SOLVED])
    rig.stop.set()
    got, _ = one_round(rig)
    assert got == RoundResult(O.STOPPED, False, False, False, None, got.end_ns, None, "stopped before the attempt")
    rig = make(rg, monkeypatch, [IN], [O.SOLVED], watch_script=[(0, None)])
    got, _ = one_round(rig)
    assert got == RoundResult(O.RUNE_GONE, False, False, False, None, got.end_ns, None, "rune gone before the attempt")


@pytest.mark.parametrize("call, error, outcome, is_try, interact_sent, panel_opened", [
    ("tap", InputError.REJECTED, O.NO_PANEL, False, False, False),  # surely not sent
    ("tap", InputError.NOTIFY_FAILED, O.SOLVED, True, True, True),  # it may have gone out, and here the panel came
    ("sequence", InputError.REJECTED, O.ARROWS_IGNORED, False, True, True),
    ("sequence", InputError.ABORTED, O.STOPPED, True, True, True),  # cut by a stop: `pressed` stays, so it is a try
])
def test_round_result_of_the_real_attempt(rg, monkeypatch, call, error, outcome, is_try, interact_sent, panel_opened):
    """The fields come from what the real `attempt` leaves in its `AttemptResult`, not only from scripted ones."""
    rig = make(rg, monkeypatch, [IN], rune_pos=FLOOR_RUNE, parts=real_parts)
    RuneWorld(rig.clock, FLOOR_RUNE, IN).enter(rig)
    rig.layer.fail_next[call] = [error]
    got, _ = one_round(rig)
    assert (got.outcome, got.is_try, got.interact_sent, got.panel_opened) == (outcome, is_try, interact_sent,
                                                                              panel_opened)
    names = ("UP", "LEFT", "DOWN", "RIGHT")
    assert got.answer == ((names, names) if is_try else None)


def test_round_result_end_pos_is_the_last_read_after_a_rope_key(rg, monkeypatch):
    """`end_pos` is where the rope key left her, not `char_pos`, the read Space was sent from."""
    zones = RopeZones.build(read_ropes(ROPES).unwrap().ropes, rg.params)
    rig = make(rg, monkeypatch, [HANGING], [NO_PANEL], rune_pos=ROPE_RUNE, ropes=zones)
    rig.layer.on_call = lambda name, args: rig.positions.set([UP_THERE]) if name == "teleport" else None
    got, _ = one_round(rig)
    assert (got.outcome, got.end_pos, rig.sink.attempts[0].char_pos) == (O.NO_PANEL, UP_THERE, HANGING)


# ---- The loop ----

def test_the_retry_wait_counts_from_the_rounds_end_not_from_after_its_record(rg, monkeypatch):
    """`RoundResult.end_ns` is the record's: 1 s spent on writing it is part of the wait, not on top of it."""
    rig = make(rg, monkeypatch, [IN], [FAIL, SOLVE],
               on_write=lambda rec: rig.clock.sleep(1.0) if rec.attempt == 1 else None)
    _, records = run(rig)
    assert WAIT_NS <= records[1].start_ns - records[0].end_ns < WAIT_NS + POLL_NS


# ---- TripResult.tries ----

def test_tries_counts_only_accepted_arrows(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [IGNORED, NO_PANEL, FAIL, WRONG_COUNT, CUT, SOLVE])
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [O.ARROWS_IGNORED, O.NO_PANEL, O.FAILED, O.BAD_READ, O.FAILED, O.SOLVED]
    assert (result.attempts, result.tries) == (6, 3)
    assert result.tries == sum(rec.pressed is not None for rec in records)


@pytest.mark.parametrize("then", ["gone", "stop"])
def test_a_trip_that_ends_in_the_retry_wait_keeps_its_tries(rg, monkeypatch, then):
    def on_write(rec):
        if rec.attempt != 1:
            return
        if then == "gone":
            rig.watch.add(rec.end_ns + S, sighting(present=False, looks_absent=rig.watch.absent_looks))
        else:
            rig.clock.alarm_ns = rec.end_ns + S

    rig = make(rg, monkeypatch, [IN], [FAIL], on_write=on_write)
    result, _ = run(rig)
    assert result.outcome is (O.RUNE_GONE if then == "gone" else O.STOPPED)
    assert (result.attempts, result.tries) == (2, 1)


def test_tries_is_the_last_field_and_left_out_of_equality():
    """So every older `TripResult(...)` in code and tests still builds the same value (B2a's P5)."""
    old = TripResult(RUNE, 2, O.UNREACHED, OUT, "off_map")
    assert old.tries == 0
    assert TripResult(RUNE, 2, O.UNREACHED, OUT, "off_map", 2) == old
