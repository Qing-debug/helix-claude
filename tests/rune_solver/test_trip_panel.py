"""Tests for the wait until a rune panel is closed, in src/rune_solver/trip.py (full-bot spec DES-B5a 2.5 point 2, build
unit U6a). Left and Right are walking keys and panel answers, and the interact key may do anything while a panel is
open, so after a round that left its panel open nothing is pressed before the panel is known to be closed: two pictures
in a row without a box, or 10.5 s after its first picture, when the game itself has closed it. The numbers are written
out here on purpose. The rig is test_trip.py's; `watched` gives it scripted pictures and panel boxes to poll.
"""

from collections.abc import Sequence

import numpy as np
import pytest
from rune_fakes import FakeArrowDetector, FakeFrames, RecordingPanelDetector, attempt_result, judged_as
from test_trip import (E2E_ARROWS, IN, KEYS_1, OUT, POLL_NS, READ_1, RUNE, S, O, Rig, _ff2, _icon, _ledge,
                       make, real_parts, run, sighting)

from src.input.protocol import Key
from src.route.route_graph import RouteGraph
from src.rune_solver.arrows import ArrowBox
from src.rune_solver.policy import VisitLimit
from src.rune_solver.trip import TripResult, _Trip

BOX = (100, 100, 300, 140)
ELSEWHERE = (900, 700, 950, 720)  # a box that has nothing in common with it
FIRST = S  # the panel's first picture in the scripted rounds: the time the trips here start at
WAIT_NS = 2 * S  # H193, after a round whose interact key went out
LIFE_NS = 10 * S + S // 2
SHOT = np.zeros((4, 4, 3), np.uint8)

SEEN = dict(t_space_ns=0, panel_xyxy=BOX, t_panel_first_ns=FIRST)
BAD_READ = attempt_result(O.BAD_READ, read=READ_1[:3], **SEEN)
GUARDED = attempt_result(O.GUARDED, detail="before the arrow keys; chose UP", read=READ_1, **SEEN)
IGNORED = attempt_result(O.ARROWS_IGNORED, detail="arrow keys: rejected", read=READ_1, **SEEN)


def tried(outcome: O) -> tuple:
    """A round that typed its answer, whose panel was first seen at `FIRST`."""
    return attempt_result(read=READ_1, pressed=KEYS_1, t_panel_first_ns=FIRST), judged_as(outcome)


SOLVE = attempt_result(read=READ_1, pressed=KEYS_1), judged_as(O.SOLVED)  # its panel closed long ago


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def watched(rig: Rig, boxes: Sequence, shots: Sequence = (SHOT,)) -> tuple[FakeFrames, RecordingPanelDetector]:
    """Poll k of the wait gets picture `shots[k]` and finds `boxes[k]` on it (each list's last entry again)."""
    frames = FakeFrames(shots, clock=rig.clock)
    panel = RecordingPanelDetector(boxes, clock=rig.clock)
    rig.trip._frames, rig.trip._a = frames, panel  # pyright: ignore[reportAttributeAccessIssue]
    return frames, panel


# ---- Nothing is pressed while the panel is open ----

@pytest.mark.parametrize("left_open", [BAD_READ, GUARDED, IGNORED], ids=["bad_read", "guarded", "arrows_ignored"])
def test_next_round_does_not_walk_or_press_while_the_panel_is_open(rg, monkeypatch, left_open):
    """She was pushed out of reach meanwhile, so round 2 walks first: the walk, its reads and the interact key all come
    after the second picture without a panel."""
    rig = make(rg, monkeypatch, [IN, OUT, IN], [left_open, SOLVE])
    frames, panel = watched(rig, [BOX, BOX, BOX, None, None])
    result, records = run(rig)
    assert [rec.outcome for rec in records] == [left_open.outcome, O.SOLVED]
    assert (panel.calls, frames.calls) == (5, 5)
    assert records[0].end_ns + WAIT_NS <= panel.times[0]  # the wait between rounds comes first, as always
    assert panel.times[-1] < rig.positions.times[1] < rig.walker.times[0] < rig.attempts.attempt_times[1]
    assert records[1].start_ns < panel.times[0]  # the round was running already
    assert result == TripResult(RUNE, 2, O.SOLVED, IN)


def test_the_polls_come_every_fifth_of_a_second(rg, monkeypatch):
    """Counted from poll to poll: a picture and a model run that take 0.15 s leave 0.05 s to sleep, and ones that take
    longer leave nothing."""
    rig = make(rg, monkeypatch, [IN], [BAD_READ, SOLVE])
    frames, _ = watched(rig, [BOX, BOX, BOX, None])
    frames.on_call = lambda k: rig.clock.sleep(0.15 if k < 3 else 0.35)
    run(rig)
    gaps = [after - before for before, after in zip(frames.times, frames.times[1:])]
    assert len(gaps) == 4
    assert all(S // 5 <= gap < S // 5 + S // 100 for gap in gaps[:2])
    assert all(S * 35 // 100 <= gap < S * 36 // 100 for gap in gaps[2:])


def test_a_closed_panel_is_not_waited_for_again(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [BAD_READ, O.NO_PANEL, SOLVE])
    _, panel = watched(rig, [None])
    _, records = run(rig)
    assert len(records) == 3 and panel.calls == 2


def test_no_panel_no_poll(rg, monkeypatch):
    """A round that opened no panel, and a typed answer, whose judging waited until the panel was closed."""
    rig = make(rg, monkeypatch, [IN], [O.NO_PANEL, tried(O.FAILED), SOLVE])
    frames, _ = watched(rig, [BOX])
    _, records = run(rig)
    assert len(records) == 3 and frames.calls == 0


def test_a_rune_that_goes_during_the_wait_is_not_walked_to(rg, monkeypatch):
    """The gone check comes after the wait. She was pushed away, so the watch saw the rune go (somebody else solved it).
    Walked to, she would stand on its place and hide it from the watch, and press there until a stop (B5a-U3-D1)."""
    rig = make(rg, monkeypatch, [IN, OUT], [BAD_READ])
    frames, _ = watched(rig, [BOX, BOX, BOX, None])
    frames.on_call = lambda k: (rig.watch.add(rig.clock.now, sighting(present=False, looks_absent=3)) if k == 2 else None)
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.RUNE_GONE, IN) and frames.calls == 5
    assert records[1].detail == "rune gone before the attempt" and records[1].end_ns > frames.times[-1]
    assert rig.walker.calls == [] and len(rig.attempts.attempts) == 1


# ---- When it counts as closed ----

@pytest.mark.parametrize("boxes, polls", [([BOX, None, BOX, None, None], 5), ([None, None], 2),
                                          ([None, ELSEWHERE, None, None], 4)],
                         ids=["hidden_once", "closed", "a_box_elsewhere"])
def test_one_missed_picture_is_not_closed(rg, monkeypatch, boxes, polls):
    """An effect can hide the panel for a moment. Any box counts, wherever it lies: a panel first seen while it was
    still opening has another box."""
    rig = make(rg, monkeypatch, [IN], [BAD_READ, SOLVE])
    _, panel = watched(rig, boxes)
    run(rig)
    assert panel.calls == polls


@pytest.mark.parametrize("shots, boxes, polls", [
    ([SHOT, "no new screen frame within 0.5 s", SHOT], [None], 4),  # the failed grab is poll 2
    ([SHOT], [None, "Stage A: out of memory", None], 4),
], ids=["grab", "find"])
def test_failed_grab_is_still_open(rg, monkeypatch, shots, boxes, polls):
    rig = make(rg, monkeypatch, [IN], [BAD_READ, SOLVE])
    frames, _ = watched(rig, boxes, shots)
    run(rig)
    assert frames.calls == polls


@pytest.mark.parametrize("shots, boxes", [([SHOT], [BOX]), (["screen grab failed"], [None])], ids=["shown", "no_grab"])
def test_wait_ends_10_5_s_after_the_first_picture(rg, monkeypatch, shots, boxes):
    """Then the game has closed it, whatever the pictures say."""
    rig = make(rg, monkeypatch, [IN], [BAD_READ, SOLVE])
    watched(rig, boxes, shots)
    _, records = run(rig)
    assert FIRST + LIFE_NS <= rig.attempts.attempt_times[1] < FIRST + LIFE_NS + S // 100
    assert len(records) == 2


def test_a_panel_older_than_that_is_not_polled(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [BAD_READ, SOLVE])
    rig.attempts.on_attempt = lambda k: rig.clock.sleep(9.0) if k == 1 else None
    frames, _ = watched(rig, [BOX])
    _, records = run(rig)
    assert len(records) == 2 and frames.calls == 0


# ---- A stop ----

def test_stop_in_the_wait(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN, OUT], [BAD_READ, SOLVE])
    frames, _ = watched(rig, [BOX])
    frames.on_call = lambda k: rig.stop.set() if k == 3 else None
    result, records = run(rig)
    assert result == TripResult(RUNE, 2, O.STOPPED, IN)
    assert (records[1].outcome, records[1].detail) == (O.STOPPED, "stopped while the rune panel was open")
    assert frames.calls == 3 and rig.walker.calls == [] and len(rig.attempts.attempts) == 1
    assert rig.positions.reads == 1


@pytest.mark.parametrize("closed", [False, True])
def test_only_a_closed_panel_is_forgotten(rg, monkeypatch, closed):
    """The loop around `_round` may be another one (B5b's): what is known of the panel is in `_Trip.panel`."""
    rig = make(rg, monkeypatch, [IN], [BAD_READ])
    trip = _Trip(RUNE, (90, 59), n=1)
    rig.trip._round(trip, 1, 2)
    assert trip.panel == FIRST
    watched(rig, [None])
    if not closed:
        rig.stop.set()
    assert rig.trip._wait_panel_closed(trip) is (None if closed else O.STOPPED)
    assert trip.panel == (None if closed else FIRST)


# ---- The trip's end ----

def ledge_trip(rg, monkeypatch, attempts, **kwargs) -> tuple[Rig, tuple[int, int]]:
    """A trip that ends RUNE_GONE here walks back onto the map (`test_walk_back_onto_the_map`'s first case)."""
    (lx, ly), _ = _ledge()
    rune = _icon((lx, ly))
    return make(rg, monkeypatch, [(lx - 7, ly)], attempts, rune_pos=rune, **kwargs), rune


@pytest.mark.parametrize("when", ["in_the_retry_wait", "before_the_attempt"])
def test_rune_gone_with_the_panel_open_waits_before_the_walk_back(rg, monkeypatch, when):
    """That walk, and the rotation's next leg, press Left and Right."""
    def on_write(rec):
        if rec.attempt == 1:
            gone = sighting(pos=rune, present=False, looks_absent=rig.watch.absent_looks)
            rig.watch.add(rec.end_ns + (S if when == "in_the_retry_wait" else WAIT_NS), gone)

    rig, rune = ledge_trip(rg, monkeypatch, [BAD_READ], on_write=on_write)
    if when == "before_the_attempt":  # the retry wait's own last look comes first, so take it out
        monkeypatch.setattr(rig.trip, "_retry_wait", lambda trip, prev, wait_s: rig.clock.sleep(wait_s + 0.01))
    _, panel = watched(rig, [BOX, BOX, None])
    result, records = run(rig, rune)
    assert (result.outcome, len(records), records[1].char_pos) == (O.RUNE_GONE, 2, None)
    assert panel.calls == 4 and records[0].end_ns < panel.times[0]
    assert len(rig.walker.calls) == 1 and rig.walker.times[0] > panel.times[-1]


ONE_ROUND = VisitLimit(1, 1.0)  # no second round: it would begin 2 s after the first


@pytest.mark.parametrize("left_open", [
    BAD_READ, GUARDED, IGNORED,
    attempt_result(O.NO_PANEL, t_space_ns=0),  # it opened late, or the camera gave no picture
    attempt_result(O.BAD_READ, t_space_ns=0),  # the panel model failed
], ids=["bad_read", "guarded", "arrows_ignored", "not_seen", "model_failed"])
def test_visit_waits_for_an_open_panel_before_it_returns(rg, monkeypatch, left_open):
    """The next thing after a visit is farming, whose arrow keys would be typed into the panel (DES-B5b 2.3), also into
    one the attempt did not see."""
    rig, rune = ledge_trip(rg, monkeypatch, [left_open])
    _, panel = watched(rig, [BOX, BOX, BOX, None])
    result, _ = run(rig, rune, limit=ONE_ROUND)
    assert (result.outcome, result.attempts) == (left_open.outcome, 1)
    assert panel.calls == 5 and len(rig.walker.calls) == 1 and rig.walker.times[0] > panel.times[-1]


@pytest.mark.parametrize("limit, records", [(None, 2), (ONE_ROUND, 1)], ids=["rune_gone", "visit_over"])
def test_a_stop_in_the_wait_at_the_end_is_the_result(rg, monkeypatch, limit, records):
    """`STOPPED`, whatever the last record says: nothing walks after it, and no line is said (DES-B5b 2.3)."""
    def on_write(rec):
        rig.watch.add(rec.end_ns + S, sighting(pos=rune, present=False, looks_absent=rig.watch.absent_looks))

    logged: list[str] = []
    rig, rune = ledge_trip(rg, monkeypatch, [BAD_READ], on_write=on_write, log=logged.append)
    frames, _ = watched(rig, [BOX])
    frames.on_call = lambda k: rig.stop.set() if k == 2 else None
    result = rig.trip.run(sighting(pos=rune), 1, 2, limit)
    assert (result.outcome, result.attempts, len(rig.sink.attempts)) == (O.STOPPED, records, records)
    assert (frames.calls, rig.walker.calls, logged) == (2, [], [])


def test_a_trip_that_ends_the_run_waits_for_nothing(rg, monkeypatch):
    rig = make(rg, monkeypatch, [IN], [attempt_result(O.LINK_DOWN, read=READ_1, **SEEN)])
    frames, _ = watched(rig, [BOX])
    result, _ = run(rig)
    assert result.outcome is O.LINK_DOWN and frames.calls == 0


# ---- With the real attempt ----

def unread_parts(arrows):
    """`real_parts` with a panel that never goes and what the arrow model says of it."""
    def parts(clock):
        frames, shared, locator, a, _, spin = real_parts(clock)
        return frames, shared, locator, a, FakeArrowDetector([arrows]), spin
    return parts


THREE = tuple(ArrowBox(cls=c, conf=0.9, xyxy=(10.0 + 25 * i, 10.0, 30.0 + 25 * i, 30.0))
              for i, c in enumerate(E2E_ARROWS[:3]))


@pytest.mark.parametrize("arrows, detail", [(THREE, "wrong count: 3 arrows"), ("out of memory", "Stage B: out of memory")],
                         ids=["wrong_count", "stage_b_fails"])
def test_wrong_count_panel_is_waited_for(rg, monkeypatch, arrows, detail):
    """The panel is open from the moment the panel model finds it, whatever the arrow model then says. Its first picture
    counts, not the last one with it."""
    rig = make(rg, monkeypatch, [IN], parts=unread_parts(arrows),
               on_write=lambda rec: rig.stop.set() if rec.attempt == 2 else None)
    _, records = run(rig)
    assert [(rec.outcome, rec.detail) for rec in records[:2]] == [(O.BAD_READ, detail)] * 2
    assert [args for name, args, _ in rig.layer.calls] == [(Key.SPACE,)] * 2
    opened_ns = rig.parts[0].stamps[1]  # the first picture has no panel
    assert opened_ns + LIFE_NS <= rig.layer.times[1] < opened_ns + LIFE_NS + POLL_NS


@pytest.mark.parametrize("arrows", [THREE, "out of memory"], ids=["wrong_count", "stage_b_fails"])
def test_a_panel_that_could_not_be_read_is_an_opened_panel(rg, monkeypatch, arrows):
    """So the next round need not walk to the rune's exact spot: the key works from here."""
    rig = make(rg, monkeypatch, [IN], parts=unread_parts(arrows))
    trip = _Trip(RUNE, (90, 59), n=1, exact=True)
    got = rig.trip._round(trip, 1, 2)
    assert got.outcome is O.BAD_READ and got.panel_opened and not trip.exact
    assert trip.panel == rig.parts[0].stamps[1]
