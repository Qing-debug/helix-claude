"""Tests for the farm's wishes inside one rune round (full-bot spec DES-B5a 2.1 and 2.4, build unit U5): the guard
before the interact key and before the arrow keys, the interact key itself, telling where the panel is, and the farm's
pause at the rune. The farm is `rune_fakes.FakeFarm`, a recorder with a list of answers. The attempt's rig is
test_solve_attempt.py's, the trip's is test_trip.py's.
"""

import dataclasses
import subprocess
import sys

import pytest
from rune_fakes import S, FakeFarm, judged_as
from test_solve_attempt import ARRIVED, BURST_STAMPS, PANEL, REPO, SPIN_13, STATIC, STATIC_KEYS, _boxes, _rig
from test_trip import IN, OUT, TICK_NS, O, _ff2, make, real_parts, run, zones  # noqa: F401 (a fixture)
from test_trip_reach import ICON, NEAR, NO_PANEL, SOLVE, SPOT

from src.input.protocol import Key
from src.route.leg_log import LegOutcome
from src.route.route_graph import RouteGraph
from src.rune_solver import hooks, run as run_module
from src.rune_solver.arrows import Arrow
from src.rune_solver.solve import AttemptResult
from src.rune_solver.trip import RuneTrip

EXPECT_NS = 12 * S  # how long the panel counts as expected, from its picture on
THREE = _boxes(Arrow.UP, Arrow.LEFT, Arrow.DOWN)
SPIN = dict(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, Arrow.LEFT))


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def attempt_with(rig, farm: FakeFarm) -> AttemptResult:
    return rig.run(interact_key=farm.hooks.interact_key, may_press=farm.hooks.may_press,
                   panel_seen=farm.hooks.panel_seen)


def traced(rig, farm: FakeFarm) -> list:
    """The names of the calls the attempt makes, in order: the farm's, the keys, and the picture and model calls."""
    events: list[str] = []

    def spy(owner, method: str, name: str) -> None:
        real = getattr(owner, method)
        setattr(owner, method, lambda *args, **kwargs: (events.append(name), real(*args, **kwargs))[1])

    for owner, method, name in ((rig.frames, "full_frame", "picture"), (rig.frames, "burst", "burst"),
                                (rig.a, "find", "stage a"), (rig.b, "boxes", "stage b"), (rig.spin, "solve", "solve"),
                                (rig.clock, "sleep", "sleep")):
        spy(owner, method, name)
    rig.layer.on_call = lambda name, args: events.append(name)
    farm.on_call = lambda name, k: events.append(name)
    return events


# ---- RuneHooks ----

def test_the_hooks_are_the_designs_and_run_gives_the_same_class():
    assert [f.name for f in dataclasses.fields(hooks.RuneHooks)] == ["interact_key", "may_press", "panel_seen", "idle"]
    assert run_module.RuneHooks is hooks.RuneHooks


def test_importing_the_hooks_loads_only_the_key_names():
    code = ("import sys; sys.path.insert(0, '.'); import src.rune_solver.hooks; "
            "print(sorted(m for m in sys.modules if m.startswith('src.') and m.count('.') > 1))")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "['src.input.protocol', 'src.rune_solver.hooks']", done.stderr


# ---- The interact key and the guard, in one attempt ----

def test_interact_key_from_hooks():
    rig, farm = _rig(), FakeFarm(interact_key=Key.Y)
    res = attempt_with(rig, farm)
    assert res.outcome is None
    assert [call[:2] for call in rig.layer.calls] == [("tap", (Key.Y,)), ("sequence", (STATIC_KEYS,))]


def test_guard_no_before_interact_sends_nothing():
    rig, farm = _rig(), FakeFarm(answers=[False])
    res = attempt_with(rig, farm)
    assert (res.outcome, res.detail) == (O.GUARDED, "before the interact key")
    assert farm.calls == [("may_press", ARRIVED)]  # judged on pictures newer than the read that brought her here
    assert rig.layer.calls == [] and rig.frames.calls == 0
    assert (res.t_space_ns, res.pressed, res.space_failed) == (None, None, False)


@pytest.mark.parametrize("kwargs, chose", [({}, "UP LEFT DOWN RIGHT"), (SPIN, "UP DOWN LEFT RIGHT")],
                         ids=["static", "spinning"])
def test_guard_no_before_arrows_sends_no_arrow(kwargs, chose):
    rig, farm = _rig(**kwargs), FakeFarm(answers=[True, False])
    res = attempt_with(rig, farm)
    assert (res.outcome, res.detail) == (O.GUARDED, f"before the arrow keys; chose {chose}")
    assert [call[0] for call in rig.layer.calls] == ["tap"]
    assert res.pressed is None and res.t_keys_done_ns is None
    assert res.t_space_ns is not None and res.panel_xyxy == PANEL and res.read is not None


def test_guard_gets_the_last_burst_stamp():
    rig, farm = _rig(**SPIN), FakeFarm()
    res = attempt_with(rig, farm)
    assert farm.asked() == [ARRIVED, BURST_STAMPS[-1]]
    assert rig.layer.calls[-1][2] == BURST_STAMPS[-1] == res.t_read_ns  # the keys' stimulus stays the read


def test_guard_gets_the_panel_stamp_without_a_burst():
    rig, farm = _rig(panels=(None, PANEL)), FakeFarm()
    res = attempt_with(rig, farm)
    assert farm.asked() == [ARRIVED, rig.frames.stamps[1]]
    assert rig.layer.calls[-1][2] == rig.frames.stamps[1] == res.t_read_ns


@pytest.mark.parametrize("answer", [True, False])
@pytest.mark.parametrize("which, keys, detail", [(1, [], "stopped before the interact key"),
                                                 (2, ["tap"], "stopped before the arrow keys")])
def test_stop_during_the_guard_sends_nothing(answer, which, keys, detail):
    rig, farm = _rig(), FakeFarm(answers=[True] * (which - 1) + [answer])
    farm.on_call = lambda name, k: rig.stop.set() if name == "may_press" and k == which else None
    res = attempt_with(rig, farm)
    assert (res.outcome, res.detail) == (O.STOPPED, detail)
    assert [call[0] for call in rig.layer.calls] == keys and res.pressed is None


def test_a_stop_that_came_earlier_is_not_answered_with_a_question():
    rig, farm = _rig(), FakeFarm()
    rig.stop.set()
    assert attempt_with(rig, farm).outcome is O.STOPPED and farm.calls == []
    rig, farm = _rig(**SPIN), FakeFarm()
    rig.spin.on_solve = lambda k: rig.stop.set()
    assert attempt_with(rig, farm).outcome is O.STOPPED and farm.asked() == [ARRIVED]


# ---- Where the panel is ----

def test_panel_seen_on_wrong_count():
    rig, farm = _rig(boxes=(THREE,)), FakeFarm()
    res = attempt_with(rig, farm)
    assert res.outcome is O.BAD_READ and rig.frames.calls > 2
    assert farm.seen() == [(PANEL, rig.frames.stamps[0] + EXPECT_NS)]  # once: the box stayed where it was


def test_panel_seen_before_stage_b():
    rig, farm = _rig(panels=(None, PANEL)), FakeFarm()
    events = traced(rig, farm)
    attempt_with(rig, farm)
    assert events == ["may_press", "tap", "picture", "stage a", "sleep", "picture", "stage a", "panel_seen", "stage b",
                      "may_press", "sequence"]


def test_panel_seen_when_stage_b_fails():
    rig, farm = _rig(boxes=("out of memory",)), FakeFarm()
    assert attempt_with(rig, farm).outcome is O.BAD_READ
    assert [box for box, _ in farm.seen()] == [PANEL]


def test_no_panel_is_not_told():
    rig, farm = _rig(panels=(None,)), FakeFarm()
    assert attempt_with(rig, farm).outcome is O.NO_PANEL and farm.seen() == []


def test_panel_seen_again_when_the_box_grew():
    """Boxes of one height: each is wider than the one before, and only the overlap with the last box that was told
    decides (120 px: 100 is 0.83 of it, 110 is 0.92)."""
    boxes = [(40, 20, 90, 60), (40, 20, 140, 60), (40, 20, 150, 60), (40, 20, 160, 60)]  # 50, 100, 110, 120 px wide
    rig, farm = _rig(panels=boxes, boxes=(THREE, THREE, THREE, _boxes(*STATIC))), FakeFarm()
    attempt_with(rig, farm)
    stamps = rig.frames.stamps
    assert farm.seen() == [(boxes[k], stamps[k] + EXPECT_NS) for k in (0, 1, 3)]  # 110 of 100 px: the same panel still


def test_a_box_nine_tenths_the_same_is_the_same():
    boxes = [(0, 0, 100, 40), (0, 0, 90, 40), (0, 0, 89, 40)]
    rig, farm = _rig(panels=boxes, boxes=(THREE, THREE, _boxes(*STATIC))), FakeFarm()
    attempt_with(rig, farm)
    assert [box for box, _ in farm.seen()] == [boxes[0], boxes[2]]


def test_panel_seen_comes_before_the_burst():
    """The burst holds the camera for 1.2 s, so the farm must know of the panel before it, with nothing in between."""
    rig, farm = _rig(**SPIN), FakeFarm()
    events = traced(rig, farm)
    attempt_with(rig, farm)
    assert events == ["may_press", "tap", "picture", "stage a", "panel_seen", "stage b", "burst", "solve", "solve",
                      "may_press", "sequence"]


# ---- The round: the farm's pause, then a fresh read, then the guard ----

def trip_rig(rg, monkeypatch, farm: FakeFarm, *args, **kwargs):
    """The trip with the farm's hooks, but the farm hears only the pause before the interact key, `idle(True)`: those of
    the trip's waits, `idle(False)`, are in test_trip_idle.py."""
    rig = make(rg, monkeypatch, *args, **kwargs)
    idle = farm.hooks.idle
    rig.trip.set_hooks(dataclasses.replace(farm.hooks, idle=lambda before: idle(before) if before else None))
    return rig


def judged(monkeypatch, outcome: O = O.SOLVED) -> None:
    """The real attempt runs; what its answer did is given, because the judging has keys of its own (test_trip_judge.py)."""
    def judge(_, trip, *rest):
        trip.panel = None  # as after the real one
        return judged_as(outcome)
    monkeypatch.setattr(RuneTrip, "_judge", judge)


def test_idle_then_fresh_read_then_guard(rg, monkeypatch):
    farm = FakeFarm(interact_key=Key.Y)
    moved = (91, 60)  # a push of 1 px during the pause: still in reach
    judged(monkeypatch)
    rig = trip_rig(rg, monkeypatch, farm, [IN, moved], parts=real_parts)
    farm.clock = rig.clock
    result, (rec,) = run(rig)
    frames = rig.parts[0]
    read_ns = rig.positions.times[1] + TICK_NS  # the read after the pause
    assert farm.calls == [("idle", True), ("may_press", read_ns), ("panel_seen", ((40, 20, 160, 60),
                          frames.stamps[1] + EXPECT_NS)), ("may_press", frames.stamps[1])]
    assert rig.positions.times[0] < farm.times[0] <= rig.positions.times[1] < farm.times[1] <= rig.layer.times[0]
    assert rig.layer.calls[0] == ("tap", (Key.Y,), read_ns)
    assert (rec.outcome, rec.char_pos, result.end_pos, result.tries) == (O.SOLVED, moved, moved, 1)


def test_without_hooks_same_calls_as_before(rg, monkeypatch):
    judged(monkeypatch)
    lists = []
    for unset in (False, True):
        rig = make(rg, monkeypatch, [IN], parts=real_parts)
        if unset:
            rig.trip.set_hooks(None)
        run(rig)
        lists.append((rig.layer.calls, rig.positions.times, rig.parts[0].times))
        assert rig.layer.calls == [("tap", (Key.SPACE,), rig.positions.times[0] + TICK_NS),
                                   ("sequence", ((Key.UP, Key.LEFT, Key.DOWN, Key.RIGHT),), rig.parts[0].stamps[1])]
        assert len(rig.positions.times) == 1  # one read, no pause, no second read
    assert lists[0] == lists[1]
    rig = make(rg, monkeypatch, [IN], [O.SOLVED])
    run(rig)
    (call,) = rig.attempts.attempts
    assert (call["interact_key"], call["may_press"], call["panel_seen"]) == (Key.SPACE, None, None)


def test_a_guards_no_is_no_try_and_the_trip_goes_on(rg, monkeypatch):
    """Before the interact key: nothing went out, so half a second. Before the arrow keys: the key went out and the
    panel is open, so 2 s. Neither rules out an answer."""
    judged(monkeypatch, O.UNKNOWN)
    farm = FakeFarm(answers=[False, True, False])
    rig = trip_rig(rg, monkeypatch, farm, [IN], parts=real_parts,
                   on_write=lambda rec: rig.stop.set() if rec.attempt == 3 else None)
    result, records = run(rig)
    assert [(rec.outcome, rec.pressed) for rec in records] == [
        (O.GUARDED, None), (O.GUARDED, None), (O.UNKNOWN, ("UP", "LEFT", "DOWN", "RIGHT")), (O.STOPPED, None)]
    assert [rec.detail for rec in records[:2]] == ["before the interact key",
                                                   "before the arrow keys; chose UP LEFT DOWN RIGHT"]
    waits = [after.start_ns - before.end_ns for before, after in zip(records, records[1:])]
    assert S // 2 <= waits[0] < S and 2 * S <= waits[1] < 3 * S
    assert result.tries == 1
    assert [name for name, *_ in rig.layer.calls] == ["tap", "tap", "sequence"]


def test_moved_while_idle_goes_back_once(rg, monkeypatch):
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [IN], [O.SOLVED])
    farm.on_call = lambda name, k: rig.positions.set([OUT]) if k == 1 else None
    rig.walker.on_call = lambda k: rig.positions.set([IN])
    result, (rec,) = run(rig)
    assert farm.calls == [("idle", True), ("idle", True)] and len(rig.walker.calls) == 1
    assert (rec.outcome, rec.char_pos) == (O.SOLVED, IN)
    (call,) = rig.attempts.attempts
    assert call["t_arrived_ns"] == rig.positions.times[-1] + TICK_NS  # the read after the second pause


def test_moved_while_idle_twice_ends_the_round_unreached(rg, monkeypatch):
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [IN], [O.SOLVED], legs=[LegOutcome.REACHED])
    farm.on_call = lambda name, k: rig.positions.set([OUT]) if k <= 2 else None
    rig.walker.on_call = lambda k: rig.positions.set([IN])
    _, records = run(rig)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.UNREACHED, OUT), (O.SOLVED, IN)]
    assert records[0].detail == "moved while idle"
    assert S // 2 <= records[1].start_ns - records[0].end_ns < S
    assert len(rig.attempts.attempts) == 1 and len(farm.calls) == 3


def test_a_walk_back_that_ends_the_round_ends_it(rg, monkeypatch):
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [IN], [O.SOLVED], legs=[LegOutcome.LINK_DOWN])
    farm.on_call = lambda name, k: rig.positions.set([OUT])
    _, (rec,) = run(rig)
    assert rec.outcome is O.LINK_DOWN and rig.attempts.attempts == [] and len(farm.calls) == 1


def test_a_stop_while_idle_ends_the_trip_with_no_key(rg, monkeypatch):
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [IN], [O.SOLVED])
    farm.on_call = lambda name, k: rig.stop.set()
    _, (rec,) = run(rig)
    assert (rec.outcome, rec.char_pos) == (O.STOPPED, IN) and rig.attempts.attempts == [] and rig.layer.calls == []


def test_the_farms_pause_does_not_count_as_a_bad_picture(rg, monkeypatch):
    """A pause of 11 s, then one read that fails: the 10 s of a bad minimap start after the pause (BADPIC235)."""
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [IN, "no character dot", IN], [O.SOLVED])
    farm.on_call = lambda name, k: rig.clock.sleep(11)
    _, (rec,) = run(rig)
    assert rec.outcome is O.SOLVED


def test_idle_measures_her_by_the_reach_that_let_her_in(rg, monkeypatch):
    """After an interact key that opened no panel she belongs on the rune's exact spot. Where the map has no way there
    she presses from within reach, and after the pause that is still good enough: else no round would ever press."""
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [NEAR], [NO_PANEL, SOLVE], rune_pos=ICON, no_route=["no path"])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, NEAR), (O.SOLVED, NEAR)]
    assert farm.calls == [("idle", True)] * 2 and rig.walker.calls == []


def test_pushed_off_the_exact_spot_while_idle_walks_back_to_it(rg, monkeypatch):
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [SPOT], [NO_PANEL, SOLVE], rune_pos=ICON)
    farm.on_call = lambda name, k: rig.positions.set([NEAR]) if k == 2 else None  # 5 px: in reach, not the exact spot
    rig.walker.on_call = lambda k: rig.positions.set([SPOT])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, SPOT), (O.SOLVED, SPOT)]
    assert len(farm.calls) == 3 and len(rig.walker.calls) == 1


def test_pushed_off_the_exact_spot_twice_does_not_press_beside_it(rg, monkeypatch):
    """She got back to the exact spot, so that is what counts after the second pause too, not the wider reach."""
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [SPOT], [NO_PANEL, SOLVE], rune_pos=ICON)
    farm.on_call = lambda name, k: rig.positions.set([NEAR]) if k in (2, 3) else None
    rig.walker.on_call = lambda k: rig.positions.set([SPOT])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, SPOT), (O.UNREACHED, NEAR), (O.SOLVED, SPOT)]


def test_pushed_onto_a_rope_while_idle_gets_no_interact_key(rg, monkeypatch, zones):  # noqa: F811
    rune, spot, hanging = (108, 39), (108, 43), (106, 46)  # test_trip.py's fresh read on a rope: in reach, on the rope
    farm = FakeFarm()
    rig = trip_rig(rg, monkeypatch, farm, [spot], [O.SOLVED], rune_pos=rune, ropes=zones)
    farm.on_call = lambda name, k: rig.positions.set([hanging]) if k == 1 else None
    rig.walker.on_call = lambda k: rig.positions.set([spot])
    _, (rec,) = run(rig, rune)
    assert (rec.outcome, rec.char_pos) == (O.SOLVED, spot) and len(rig.walker.calls) == 1 and len(farm.calls) == 2


def test_a_hook_that_raises_is_let_through(rg, monkeypatch):
    """A bug in the farm: the session's error path ends the run and releases the keys (DES-B5a 2.4)."""
    farm = FakeFarm()

    def broken(name: str, k: int) -> None:
        raise ZeroDivisionError(name)

    farm.on_call = broken
    rig = trip_rig(rg, monkeypatch, farm, [IN], [O.SOLVED])
    with pytest.raises(ZeroDivisionError, match="idle"):
        run(rig)
    assert rig.layer.calls == [] and rig.attempts.attempts == []
