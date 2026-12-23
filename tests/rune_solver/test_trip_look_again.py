"""Tests for the look again after an answer nobody could judge, `RuneTrip._look_again` in src/rune_solver/trip.py
(full-bot spec DES-B5a 2.5, point 6; notes ADJ277, point 1). Such an answer may have solved the rune. Then the interact
key opens no panel, she stands on the rune's place, where her own dot keeps the watch from seeing that the rune is gone,
and without this look the trip would press the key until a stop.

The world is test_trip_judge.py's, with the real `RuneWatch` looking at it once a second, because the watch alone may say
that the rune is gone: `RuneRotation` starts no second trip for a rune number that ended `RUNE_GONE`.
"""
import pytest
from returns.result import Success
from rune_fakes import S, RuneWorld, attempt_result, outcome_read
from test_trip import IN, RUNE, WAIT_NS, O, Rig, _ff2, make, run, sighting
from test_trip_judge import key_times, keys, world_rig

import src.rune_solver.trip as trip_module
from src.input.protocol import Key
from src.route.route_graph import RouteGraph
from src.rune_solver.trip import RopeExit, _Trip
from src.rune_solver.watch import RuneWatch

GONE = "an answer before was not judged, and the rune is gone"
SHOWN = "looked again: rune still shown"
UNDECIDED = "looked again: no clear look at the rune"
NOT_CLEAR = "could not step clear of the rune"
NO_PANEL = "no panel within 2 s; "  # the attempt's own text, first in the record


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def watched(rg, monkeypatch, *, still_s=(4.5,), minutes: float = 2, **kwargs) -> tuple[Rig, RuneWorld, RuneWatch]:
    """`world_rig` with the real watch, which has seen the rune (its number 1) before she got there. After the k-th step
    away from the rune the minimap stands still for `still_s[k]` seconds: 4 s of that make an answer unjudged. The trip
    is stopped after `minutes`."""
    rig, world = world_rig(rg, monkeypatch, once=False, **kwargs)
    clock = rig.clock
    watch = RuneWatch(world, world, clock, dot=world.dot)
    sleep = clock.sleep
    due = [clock.now + S // 10]

    def sleep_with_the_watch(seconds: float) -> None:
        end = clock.now + round(seconds * S)
        while due[0] <= end:
            sleep(max(0, due[0] - clock.now) / S)
            watch.look()
            due[0] += S
        sleep(max(0, end - clock.now) / S)

    monkeypatch.setattr(clock, "sleep", sleep_with_the_watch)
    there = world.foot
    world.foot = (there[0] + 20, there[1])
    clock.sleep(0.2)
    seen = watch.latest()
    assert seen is not None and (seen.rune, seen.pos) == (1, world.icon)
    world.foot = there
    rig.trip._watch = watch
    after_step(rig, monkeypatch, lambda k, now: setattr(world, "frozen", (now, now + round(still_s[k] * S)))
               if k < len(still_s) else None)
    clock.alarm_ns = clock.now + round(minutes * 60 * S)
    return rig, world, watch


def after_step(rig: Rig, monkeypatch, do) -> None:
    """`do(k, now)` runs when the k-th step away from the rune (from 0) is over."""
    real = rig.trip._step_clear
    steps: list[int] = []

    def step(*args):
        ended = real(*args)
        do(len(steps), rig.clock.now)
        steps.append(rig.clock.now)
        return ended

    monkeypatch.setattr(rig.trip, "_step_clear", step)


def play(rig: Rig, world: RuneWorld):
    result = rig.trip.run(sighting(1, world.icon), 1, 2)
    assert world.typed == []  # no walk ever went into an open panel
    return result, rig.sink.attempts


def from_round_2(rig: Rig, do) -> None:
    """`do()` runs when the first round's record is written."""
    rig.sink.on_write = lambda rec: do() if rec.attempt == 1 else None  # pyright: ignore[reportAttributeAccessIssue]


def no_panel(world: RuneWorld) -> None:
    world.opens = False


# ---- The reason for it ----

@pytest.mark.parametrize("still_s", [4.5, 5.0, 5.9])
def test_solved_but_unjudged_rune_ends_gone(rg, monkeypatch, still_s):
    rig, world, _ = watched(rg, monkeypatch, still_s=(still_s,))
    result, records = play(rig, world)
    assert [(rec.outcome, rec.detail.split("; ")[-1]) for rec in records] == [
        (O.UNKNOWN, "no clear look at the rune"), (O.RUNE_GONE, GONE)]
    assert (result.outcome, result.tries, result.end_pos) == (O.RUNE_GONE, 1, (104, 60))
    assert records[1].pressed is None and len(keys(rig, "tap")) == 2
    assert records[1].end_ns - records[0].end_ns < 12 * S


def test_a_rune_solved_on_a_spot_she_could_not_leave_ends_gone(rg, monkeypatch):
    """"Could not step clear" is an unjudged answer too."""
    rig, world, _ = watched(rg, monkeypatch, still_s=(), gain=0.0)
    from_round_2(rig, lambda: setattr(world, "gain", 1.0))
    result, records = play(rig, world)
    assert [rec.outcome for rec in records] == [O.UNKNOWN, O.RUNE_GONE] and records[0].detail == NOT_CLEAR
    assert result.outcome is O.RUNE_GONE


# ---- The rune is still there ----

def test_unjudged_and_still_there_goes_on(rg, monkeypatch):
    """One look per unjudged answer: the icon she saw settles it, and the rounds go on as without one."""
    rig, world, _ = watched(rg, monkeypatch, right=False, minutes=0.5)
    from_round_2(rig, lambda: no_panel(world))
    result, records = play(rig, world)
    assert result.outcome is O.STOPPED and len(records) >= 5
    assert [rec.outcome for rec in records[:4]] == [O.UNKNOWN, O.NO_PANEL, O.NO_PANEL, O.NO_PANEL]
    assert records[1].detail.endswith(SHOWN) and not any("looked again" in rec.detail for rec in records[2:])
    step, = [t for t in key_times(rig, "walk") if records[1].start_ns + 3 * S // 2 < t < records[1].end_ns]
    assert step + round(1.12 * S) < records[1].end_ns < step + 3 * S  # the wait before the next round starts after it
    assert records[2].start_ns - records[1].end_ns >= WAIT_NS


def test_pet_on_the_icon_for_2_s_does_not_end_the_trip(rg, monkeypatch):
    """`judge_look` would call the rune gone after 1.5 s, while the watch keeps its number: nobody would try it again."""
    rig, world, watch = watched(rg, monkeypatch, right=False, minutes=0.5)
    from_round_2(rig, lambda: no_panel(world))
    after_step(rig, monkeypatch, lambda k, now: setattr(world, "pet", (now, now + 2 * S)) if k == 1 else None)
    result, records = play(rig, world)
    assert result.outcome is O.STOPPED and records[1].outcome is O.NO_PANEL and records[1].detail.endswith(SHOWN)
    assert [seen.rune for seen in watch.sightings()] == [1]


def test_a_real_panel_she_could_not_read_costs_one_look(rg, monkeypatch):
    """The box was real and led to no answer, so the mark stays; the icon she then sees ends it, once."""
    rig, world, _ = watched(rg, monkeypatch, right=False, minutes=1)
    real_boxes = rig.trip._b.boxes
    monkeypatch.setattr(rig.trip._b, "boxes",
                        lambda crop: real_boxes(crop) if len(keys(rig, "tap")) == 1 else Success(()))
    rig.sink.on_write = lambda rec: no_panel(world) if rec.attempt == 2 else None  # pyright: ignore[reportAttributeAccessIssue]
    _, records = play(rig, world)
    assert [rec.outcome for rec in records[:5]] == [O.UNKNOWN, O.BAD_READ, O.NO_PANEL, O.NO_PANEL, O.NO_PANEL]
    assert [rec.attempt for rec in records if "looked again" in rec.detail] == [3]


def test_a_rune_wrongly_called_gone_comes_back_under_a_new_number(rg, monkeypatch):
    """The pet stays for more than three looks: wrong, but the new number gets a new trip."""
    rig, world, watch = watched(rg, monkeypatch, right=False)
    from_round_2(rig, lambda: no_panel(world))
    after_step(rig, monkeypatch, lambda k, now: setattr(world, "pet", (now, now + 4 * S)) if k == 1 else None)
    result, _ = play(rig, world)
    assert result.outcome is O.RUNE_GONE
    rig.clock.sleep(3.0)
    assert [seen.rune for seen in watch.sightings()] == [1, 2]


# ---- No answer again ----

def test_a_look_without_an_answer_is_made_again(rg, monkeypatch):
    rig, world, _ = watched(rg, monkeypatch, still_s=(5.9, 5.9))
    _, records = play(rig, world)
    assert [(rec.outcome, rec.detail.split("; ")[-1]) for rec in records[1:]] == [
        (O.NO_PANEL, UNDECIDED), (O.RUNE_GONE, GONE)]
    walked = [t for t in key_times(rig, "walk") if t < records[1].end_ns][-1]
    assert 4 * S <= records[1].end_ns - walked - round(1.12 * S) < 4 * S + S // 2


def test_not_clear_is_looked_at_again(rg, monkeypatch):
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    trip = _Trip(1, world.icon, n=1, unjudged=True)
    no_panel(world)
    world.gain = 0.0
    first = rig.trip._round(trip, 1, 2)
    assert (first.outcome, first.detail) == (O.NO_PANEL, NO_PANEL + NOT_CLEAR) and trip.unjudged
    assert trip.exact  # the next round presses at the exact spot, as after every key that opened nothing
    world.gain = 1.0
    second = rig.trip._round(trip, 1, 2)
    assert (second.outcome, second.detail) == (O.NO_PANEL, NO_PANEL + SHOWN) and not trip.unjudged


def test_one_false_panel_box_does_not_end_the_looks(rg, monkeypatch):
    """The answer solved the rune and could not be judged; then the model sees a panel in one picture that has none."""
    rig, world, _ = watched(rg, monkeypatch)
    real_find, real_boxes, false_box = world.find, rig.trip._b.boxes, []

    def find(frame):
        if len(keys(rig, "tap")) == 2 and not false_box:
            false_box.append(True)
            return Success(world.BOX)
        return real_find(frame)

    monkeypatch.setattr(world, "find", find)
    monkeypatch.setattr(rig.trip._b, "boxes", lambda crop: Success(()) if false_box else real_boxes(crop))
    result, records = play(rig, world)
    assert [rec.outcome for rec in records] == [O.UNKNOWN, O.BAD_READ, O.RUNE_GONE]
    assert result.outcome is O.RUNE_GONE and len(keys(rig, "tap")) == 3


# ---- What comes before the step ----

def test_late_panel_is_waited_for_before_the_second_step(rg, monkeypatch):
    """It opens 0.1 s after the attempt stopped waiting for one: the step would be an answer."""
    rig, world, _ = watched(rg, monkeypatch, right=False)

    def tap(name, args):
        world.key(name, args)
        if name == "tap" and len(keys(rig, "tap")) == 2:
            world.panel = (rig.clock.now + 21 * S // 10, rig.clock.now + 8 * S)

    rig.layer.on_call = tap
    rig.sink.on_write = lambda rec: rig.stop.set() if rec.attempt == 2 else None  # pyright: ignore[reportAttributeAccessIssue]
    _, records = play(rig, world)
    assert records[1].outcome is O.NO_PANEL and records[1].detail.endswith(SHOWN)
    assert key_times(rig, "walk")[-1] >= world.panel[1]


def rope_exit(rig: Rig, world: RuneWorld, monkeypatch, to: tuple[int, int] | None, outcome=None) -> None:
    def leave(approach, sent_from, target):
        world.foot = to or world.foot
        return RopeExit(outcome, ("teleport DOWN",))
    monkeypatch.setattr(trip_module.Approach, "leave_rope", leave)


@pytest.mark.parametrize("to, walks", [((99, 60), 0), ((81, 60), 0), ((90, 69), 0), ((98, 60), 1), (None, 1)])
def test_already_clear_makes_no_step(rg, monkeypatch, to, walks):
    """The rope exit comes first, and may have put her 9 px away."""
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    no_panel(world)
    rope_exit(rig, world, monkeypatch, to)
    done = rig.trip._round(_Trip(1, world.icon, n=1, unjudged=True), 1, 2)
    assert (done.outcome, done.detail) == (O.NO_PANEL, f"{NO_PANEL}off the rope: teleport DOWN; {SHOWN}")
    assert len(keys(rig, "walk")) == walks


def test_no_look_after_a_rope_exit_that_ended_the_trip(rg, monkeypatch):
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    no_panel(world)
    rope_exit(rig, world, monkeypatch, None, O.STOPPED)
    done = rig.trip._round(_Trip(1, world.icon, n=1, unjudged=True), 1, 2)
    assert (done.outcome, done.detail) == (O.STOPPED, NO_PANEL + "off the rope: teleport DOWN; stopped")
    assert keys(rig, "walk") == []


# ---- When there is a look ----

BOX_UNREAD = attempt_result(O.BAD_READ, t_space_ns=0, panel_xyxy=(100, 100, 300, 140))
NO_BOX = attempt_result(O.BAD_READ, t_space_ns=0)
REFUSED = attempt_result(O.NO_PANEL, space_failed=True)
UNCERTAIN = attempt_result(O.NO_PANEL, space_failed=True, t_space_ns=0)
CUT = (attempt_result(arrows_cut=True), outcome_read(O.UNKNOWN))


@pytest.mark.parametrize("script, looks", [
    ([O.NO_PANEL], []), ([O.FAILED, O.NO_PANEL], []), ([O.GUARDED, O.NO_PANEL], []), ([BOX_UNREAD, O.NO_PANEL], []),
    ([O.ARROWS_IGNORED, O.NO_PANEL], []),
    ([O.UNKNOWN, O.NO_PANEL], [2]), ([CUT, O.NO_PANEL], [2]), ([O.UNKNOWN, O.NO_PANEL, O.NO_PANEL], [2, 3]),
    ([O.UNKNOWN, UNCERTAIN], [2]),
    ([O.UNKNOWN, REFUSED, O.NO_PANEL], [3]), ([O.UNKNOWN, O.GUARDED, O.NO_PANEL], [3]),
    ([O.UNKNOWN, NO_BOX, O.NO_PANEL], [3]),
    ([O.UNKNOWN, O.FAILED, O.NO_PANEL], []), ([O.UNKNOWN, BOX_UNREAD, O.NO_PANEL], [3]),
    ([O.UNKNOWN, O.FAILED, O.UNKNOWN, O.NO_PANEL], [4]),
])
def test_no_look_again_without_an_unjudged_answer(rg, monkeypatch, script, looks):
    """Only after a key that may have reached the game and opened nothing, and only while no later answer was judged. A
    panel box that was not answered settles nothing: the model can see one that is not there."""
    rig = make(rg, monkeypatch, [IN], [*script, O.SOLVED])
    made: list[int] = []
    monkeypatch.setattr(rig.trip, "_look_again",
                        lambda *args: made.append(len(rig.sink.attempts) + 1) or (O.NO_PANEL, ""))
    result, _ = run(rig)
    assert result.outcome is O.SOLVED and made == looks


def test_a_new_trip_starts_without_an_unjudged_answer():
    assert _Trip(RUNE, (90, 59)).unjudged is False


# ---- Stops, link, pictures ----

@pytest.mark.parametrize("ended, outcome", [
    ((O.STOPPED, "a stop"), O.STOPPED), ((O.LINK_DOWN, "a link"), O.LINK_DOWN), ((O.BAD_MINIMAP, "a picture"),
                                                                                  O.BAD_MINIMAP),
    ((O.UNKNOWN, "not clear"), O.NO_PANEL)])
def test_how_the_step_ended(rg, monkeypatch, ended, outcome):
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    no_panel(world)
    monkeypatch.setattr(rig.trip, "_step_clear", lambda *args: ended)
    done = rig.trip._round(_Trip(1, world.icon, n=1, unjudged=True), 1, 2)
    assert (done.outcome, done.detail) == (outcome, NO_PANEL + ended[1])


@pytest.mark.parametrize("after, seconds, detail, walks", [
    ("tap", 2.15, "stopped before the second look", 0),
    ("walk", 0.05, "stopped while stepping away from the rune", 1),
    ("walk", 0.6, "stopped while looking at the rune", 1),
], ids=["panel", "settle", "look"])
def test_a_stop_ends_it_at_once(rg, monkeypatch, after, seconds, detail, walks):
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    no_panel(world)
    world.gone_ns = 0

    def key(name, args):
        world.key(name, args)
        if name == after:
            rig.clock.alarm_ns = rig.clock.now + round(seconds * S)

    rig.layer.on_call = key
    done = rig.trip._round(_Trip(1, world.icon, n=1, unjudged=True), 1, 2)
    assert (done.outcome, done.detail, len(keys(rig, "walk"))) == (O.STOPPED, NO_PANEL + detail, walks)
    assert rig.clock.alarm_ns is not None and done.end_ns < rig.clock.alarm_ns + S // 4


def test_it_walks_as_the_judging_does(rg, monkeypatch):
    rig, world, _ = watched(rg, monkeypatch, still_s=())
    no_panel(world)
    rig.trip._round(_Trip(1, world.icon, n=1, unjudged=True), 1, 2)
    assert keys(rig, "walk") == [(Key.RIGHT, 1120.0)]
