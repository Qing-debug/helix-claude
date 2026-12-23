"""Tests for how the rune trip judges an answer, `RuneTrip._judge` in src/rune_solver/trip.py (full-bot spec DES-B5a 2.5,
build unit U6b): the window after the arrow keys, the wait until the panel is closed, the step clear of the icon, the
look at its place. Standing on the rune she hides its icon, so from there every wrong answer looks like a solved rune.

The real `attempt` and the real judging run on `RuneWorld`, where what she sees follows from what she pressed; the rig is
test_trip.py's. The numbers are written out here on purpose. On Fossil Foundry 2 the floor line goes from x 37 to 129 at
y 60, mid-right from x 97 to 118 at y 43.
"""
from dataclasses import replace

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure
from rune_fakes import FakeFarm, RuneWorld
from test_trip import CSV, RUNE, S, O, Rig, _ff2, _icon, make, run

from src.classes.classes import CharacterClass
from src.controller.controller import MapleAgent
from src.input.link import InputError
from src.input.protocol import Key
from src.route.leg_log import LegOutcome
from src.route.params import MovementParams
from src.route.route_graph import RouteGraph
from src.route.walker import WalkerConfig
from src.rune_solver.harness.eval_outcome import evaluate
from src.rune_solver.policy import VisitLimit
from src.rune_solver.saved_frames import load_outcome_cases
from src.rune_solver.trip import _Trip
from src.rune_solver.trip_graph import TripMap

FLOOR = 60
POINT = {"rune_x": 90, "y": 34}  # a rune on ground the map lacks: its line on the trip graph is this one point
POINT_NODE = (101, 24)  # the cheapest node from there that is clear of it
WINDOW_NS = 3 * S


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def world_rig(rg, monkeypatch, *, rune_x: int = 90, at: int | None = None, y: int = FLOOR, once: bool = True, right=True,
              closes_s: float = 0.3, gain: float = 1.0, **kwargs) -> tuple[Rig, RuneWorld]:
    """She stands at `(at, y)`, the rune at `rune_x` on the same line. `once`: the trip is stopped after its first round."""
    icon = _icon((rune_x, y))
    if once:
        kwargs["on_write"] = lambda rec: rig.stop.set()
    rig = make(rg, monkeypatch, [(0, 0)], rune_pos=icon, parts=lambda clock: (None,) * 6, **kwargs)
    return rig, RuneWorld(rig.clock, icon, (rune_x if at is None else at, y), right=right, closes_s=closes_s,
                          gain=gain).enter(rig)


def round_1(rig: Rig, world: RuneWorld):
    _, records = run(rig, world.icon)
    assert world.typed == []  # no walk ever went into an open panel
    return records[0]


def keys(rig: Rig, name: str) -> list[tuple]:
    return [args for called, args, _ in rig.layer.calls if called == name]


def key_times(rig: Rig, name: str) -> list[int]:
    return [t for (called, _, _), t in zip(rig.layer.calls, rig.layer.times) if called == name]


# ---- The reason for the unit ----

def test_wrong_answer_at_the_icon_is_failed(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, right=False)
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (O.FAILED, "rune still shown")
    assert rec.pressed == ("UP", "LEFT", "DOWN", "RIGHT") and rec.char_pos == (90, 60)  # where she pressed
    assert keys(rig, "walk") == [(Key.RIGHT, 1120.0)]
    walked_ns, = key_times(rig, "walk")
    assert rec.end_ns < walked_ns + round(1.12 * S) + S // 2  # the first picture with the icon settles it


def test_right_answer_is_solved_from_beside_the_rune(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, once=False)
    result, (rec,) = run(rig, world.icon)
    assert (rec.outcome, result.outcome, result.tries) == (O.SOLVED, O.SOLVED, 1)
    assert rec.detail.startswith("rune absent on ") and rec.detail.endswith(" pictures in 1.5 s")
    walked_ns, = key_times(rig, "walk")
    assert 1.5 * S <= rec.end_ns - walked_ns - round(1.12 * S) < 2 * S
    assert result.end_pos == (104, 60) and rec.char_pos == (90, 60) and rig.walker.calls == []


def test_answer_set_on_solved(rg, monkeypatch):
    """A rune that comes back after it was called solved makes its answer a failed one (B5b)."""
    rig, world = world_rig(rg, monkeypatch, once=False)
    done = rig.trip._round(_Trip(RUNE, world.icon, n=1), 1, 2)
    assert (done.outcome, done.answer, done.is_try) == (O.SOLVED, (("UP", "LEFT", "DOWN", "RIGHT"),) * 2, True)


# ---- Nothing walks while the panel is open ----

@pytest.mark.parametrize("closes_s, missed", [(5.0, ()), (5.0, (2,)), (5.0, (2, 4, 6)), (0.3, ())],
                         ids=["still_shown_when_the_window_ends", "hidden_in_one_picture", "in_every_other", "closed"])
def test_no_walk_while_the_panel_is_open(rg, monkeypatch, closes_s, missed):
    """Full frame 1 after the arrow keys is the window's, 2 the wait's first."""
    rig, world = world_rig(rg, monkeypatch, right=False, closes_s=closes_s)
    world.missed = frozenset(missed)
    rec = round_1(rig, world)
    typed_ns, = key_times(rig, "sequence")
    walked_ns, = key_times(rig, "walk")
    assert rec.outcome is O.FAILED
    assert walked_ns >= max(world.panel[1], typed_ns + WINDOW_NS)
    assert walked_ns < max(world.panel[1], typed_ns + WINDOW_NS) + S


def test_the_next_round_waits_for_no_panel(rg, monkeypatch):
    """The judging waited; a second wait would need two more pictures."""
    rig, world = world_rig(rg, monkeypatch, right=False, once=False)
    trip = _Trip(RUNE, world.icon, n=1)
    rig.trip._round(trip, 1, 2)
    assert trip.panel is None


# ---- The step ----

@pytest.mark.parametrize("rune_x, at, y, key, ms", [
    (90, 88, 60, Key.LEFT, 960.0),  # room on both sides: the side she is on already
    (90, 92, 60, Key.RIGHT, 960.0),
    (90, 90, 60, Key.RIGHT, 1120.0),  # on neither: right
    (45, 43, 60, Key.RIGHT, 1280.0),  # the line ends 8 px to the left
    (53, 52, 60, Key.LEFT, 1040.0),  # exactly 16 px to the left end
    (52, 51, 60, Key.RIGHT, 1200.0),  # 15 px: 2 px from the end is too near
    (107, 106, 43, Key.RIGHT, 800.0),  # 10 px left, 11 right: as far as the longer side goes, 2 px from its end
    (108, 109, 43, Key.LEFT, 800.0),
], ids=["left_of_it", "right_of_it", "on_it", "no_room_left", "just_room", "just_no_room", "longer_right", "longer_left"])
def test_side_with_room(rg, monkeypatch, rune_x, at, y, key, ms):
    rig, world = world_rig(rg, monkeypatch, rune_x=rune_x, at=at, y=y, right=False)
    assert round_1(rig, world).outcome is O.FAILED
    assert keys(rig, "walk") == [(key, ms)] and rig.walker.calls == []


def test_the_steps_stimulus_is_a_fresh_read(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, right=False)
    round_1(rig, world)
    (stimulus,), (walked_ns,) = ([s for name, _, s in rig.layer.calls if name == "walk"], key_times(rig, "walk"))
    assert stimulus is not None and 0 <= walked_ns - stimulus < S // 100


def test_a_short_step_gets_one_more_walk(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, right=False, gain=0.5)
    assert round_1(rig, world).outcome is O.FAILED
    assert keys(rig, "walk") == [(Key.RIGHT, 1120.0), (Key.RIGHT, 560.0)]  # 7 px, then the 7 that were left


@pytest.mark.parametrize("gain, second_ms", [(0.0, 1120.0), (0.3, 800.0), (-0.2, 1360.0)])
def test_not_clear_is_unknown(rg, monkeypatch, gain, second_ms):
    """She stays within 9 px after two walks: the other side is not tried, also when a monster has pushed her over to it
    (the third case), and nothing is said of the rune."""
    rig, world = world_rig(rg, monkeypatch, gain=gain)
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (O.UNKNOWN, "could not step clear of the rune")
    assert keys(rig, "walk") == [(Key.RIGHT, 1120.0), (Key.RIGHT, second_ms)]


@pytest.mark.parametrize("foot, walks", [((99, 60), 0), ((81, 60), 0), ((90, 68), 0), ((90, 50), 0),
                                         ((98, 60), 1), ((82, 60), 1), ((90, 55), 1)])
def test_already_clear_makes_no_step(rg, monkeypatch, foot, walks):
    """Knocked back while the window ran: 9 px on x, or on y (her dot, not the walker's point 3 px below it), is clear. The last one is 5 px above the floor line, which
    still counts as standing on it."""
    rig, world = world_rig(rg, monkeypatch, right=False)

    def pushed(name, args):
        world.key(name, args)
        if name == "sequence":
            world.foot = foot

    rig.layer.on_call = pushed
    assert round_1(rig, world).outcome is O.FAILED
    assert len(keys(rig, "walk")) == walks and rig.walker.calls == []


# ---- No room for the step ----

def test_short_platform_walks_to_a_node(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, right=False, **POINT)
    assert round_1(rig, world).outcome is O.FAILED
    (call,) = rig.walker.calls
    assert (call[:3], call[3].minimap_position) == ((1, 2, None), POINT_NODE) and keys(rig, "walk") == []


@pytest.mark.parametrize("left", [LegOutcome.TIMED_OUT, LegOutcome.OFF_MAP, LegOutcome.REACHED])
def test_a_leg_that_did_not_get_her_clear_is_unknown(rg, monkeypatch, left):
    rig, world = world_rig(rg, monkeypatch, legs=[left], **POINT)
    rig.walker.on_call = None
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (O.UNKNOWN, "could not step clear of the rune")
    assert len(rig.walker.calls) == 1 and keys(rig, "walk") == []


@pytest.mark.parametrize("left, outcome, detail", [
    (LegOutcome.STOPPED, O.STOPPED, "stopped"), (LegOutcome.LINK_DOWN, O.LINK_DOWN, "link down"),
    (LegOutcome.BAD_MINIMAP, O.BAD_MINIMAP, "the minimap picture was bad for 10 s in a row")])
def test_a_leg_that_ends_the_trip_does(rg, monkeypatch, left, outcome, detail):
    rig, world = world_rig(rg, monkeypatch, legs=[left], once=False, **POINT)
    result, (rec,) = run(rig, world.icon)
    assert result.outcome is outcome and rec.detail.endswith(detail) and rec.pressed is not None


def step_node(rig: Rig, back: tuple = ()):
    """Where the long way goes from a rune at (107, 43), when only the nodes `back` have a way back (none given: all)."""
    walker, _ = rig.trip._build((107, 43))  # pyright: ignore[reportGeneralTypeIssues]
    rig.walker.no_route = lambda pos: "no path" if back and pos not in back else None
    node = rig.trip._clear_node(walker, _icon((107, 43)))
    return node and node.minimap_position


def test_the_node_is_clear_wherever_the_leg_ends(rg, monkeypatch):
    """A leg ends within 2 px of its node, so a node 10 px away may leave her 8 px from the icon."""
    rig, _ = world_rig(rg, monkeypatch, rune_x=107, y=43)
    assert step_node(rig) == (105, 60)  # straight down is the cheapest way, but not the node (105, 42) beside the rune
    assert step_node(rig, ((105, 42), (97, 43), (118, 43))) == (118, 43)  # 2, 10 and 11 px away


def test_no_step_to_a_node_without_a_way_back(rg, monkeypatch):
    rig, _ = world_rig(rg, monkeypatch, rune_x=107, y=43)
    assert step_node(rig, ((37, 60),)) == (37, 60)  # however far
    assert step_node(rig, ((0, 0),)) is None


def test_no_way_back_from_anywhere_is_not_clear(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, no_route=["no path"], **POINT)
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (O.UNKNOWN, "could not step clear of the rune")
    assert rig.walker.calls == [] and keys(rig, "walk") == []


def test_no_step_to_a_node_the_graph_does_not_reach(rg, monkeypatch):
    rig, _ = world_rig(rg, monkeypatch, rune_x=107, y=43)
    monkeypatch.setattr(RouteGraph, "cost_to", lambda self, src, dst: Failure("no path"))
    assert step_node(rig) is None


# ---- Stops, link, pictures ----

@pytest.mark.parametrize("error, outcome", [(InputError.ABORTED, O.STOPPED), (InputError.LINK_LOST, O.LINK_DOWN),
                                            (InputError.NOT_CONNECTED, O.LINK_DOWN), (InputError.REJECTED, O.UNKNOWN),
                                            (InputError.ACK_TIMEOUT, O.UNKNOWN)])
def test_stop_and_link_down_in_the_step(rg, monkeypatch, error, outcome):
    rig, world = world_rig(rg, monkeypatch, once=outcome is O.UNKNOWN)
    rig.layer.fail_next["walk"] = [error]
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (outcome, f"step away from the rune: {error.name}")
    assert len(keys(rig, "walk")) == 1 and rec.pressed is not None


@pytest.mark.parametrize("after, seconds, closes_s, detail", [
    ("sequence", 1.0, 0.3, "stopped in the outcome window"),
    ("sequence", 4.0, 9.0, "stopped while the rune panel was open"),
    ("walk", 0.05, 0.3, "stopped while stepping away from the rune"),
    ("walk", 1.0, 0.3, "stopped while looking at the rune"),
], ids=["window", "panel", "settle", "look"])
def test_a_stop_ends_the_judging_at_once(rg, monkeypatch, after, seconds, closes_s, detail):
    rig, world = world_rig(rg, monkeypatch, closes_s=closes_s, once=False)

    def key(name, args):
        world.key(name, args)
        if name == after:
            rig.clock.alarm_ns = rig.clock.now + round(seconds * S)

    rig.layer.on_call = key
    result, (rec,) = run(rig, world.icon)
    assert (result.outcome, rec.detail, len(keys(rig, "walk"))) == (O.STOPPED, detail, after == "walk")
    assert rig.clock.alarm_ns is not None and rec.end_ns < rig.clock.alarm_ns + S // 4


def test_a_stop_in_the_steps_settle_keeps_her_last_read(rg, monkeypatch):
    """The stop comes after the settle's first read, 0.15 s after the walk: `TripResult.end_pos` is that read."""
    rig, world = world_rig(rg, monkeypatch, once=False)
    at_the_step(rig, world, lambda now: setattr(rig.clock, "alarm_ns", now + 17 * S // 100))
    result, (rec,) = run(rig, world.icon)
    assert (result.outcome, rec.detail) == (O.STOPPED, "stopped while stepping away from the rune")
    assert result.end_pos == (104, 60)


def test_a_bad_minimap_before_the_step_ends_the_run(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, once=False, log=lambda text: None)

    def key(name, args):
        world.key(name, args)
        if name == "sequence":
            world.frozen = (rig.clock.now, rig.clock.now + 60 * S)

    rig.layer.on_call = key
    result, (rec,) = run(rig, world.icon)
    assert result.outcome is O.BAD_MINIMAP and keys(rig, "walk") == []
    assert "while the bot was stepping away from the rune at (90, 56) on the minimap" in rec.detail


def test_a_short_bad_minimap_after_a_long_panel_ends_nothing(rg, monkeypatch):
    """No position was read for more than 10 s while the panel was open: that is not a minimap that was bad for so long."""
    farm = FakeFarm()
    rig, world = world_rig(rg, monkeypatch, right=False, closes_s=11)
    rig.trip.set_hooks(farm.hooks)

    def key(name, args):
        world.key(name, args)
        if name == "sequence":
            world.frozen = (rig.clock.now, rig.clock.now + 12 * S)

    rig.layer.on_call = key
    assert round_1(rig, world).outcome is O.FAILED
    assert key_times(rig, "walk")[0] >= world.frozen[1]
    assert [call for call in farm.calls if call[0] == "idle"] == [("idle", True)]  # no pause until she has looked


def test_a_short_bad_minimap_after_a_long_leg_ends_nothing(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch, right=False, **POINT)

    def leg(k):
        world.leg(POINT_NODE)
        rig.clock.sleep(12)
        world.frozen = (rig.clock.now, rig.clock.now + S)

    rig.walker.on_call = leg
    assert round_1(rig, world).outcome is O.FAILED


# ---- The look ----

def at_the_step(rig: Rig, world: RuneWorld, do) -> None:
    """`do(now)` runs when the step's walk is over."""
    def key(name, args):
        world.key(name, args)
        if name == "walk":
            do(rig.clock.now)
    rig.layer.on_call = key


def test_look_uses_the_dot_not_the_foot(rg, monkeypatch):
    """The dot's centre on the picture that is judged, which is 3 px above the point the walker reads."""
    rig, world = world_rig(rg, monkeypatch)
    seen: list = []
    real = world.dot
    rig.trip._dot = lambda frame: seen.append(real(frame)) or seen[-1]
    assert round_1(rig, world).outcome is O.SOLVED
    assert set(seen) == {(104, 57)}


def test_without_her_dot_nothing_is_solved(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch)
    world.no_dot = True
    assert round_1(rig, world).outcome is O.UNKNOWN
    rig, world = world_rig(rg, monkeypatch)
    rig.trip._dot = None
    assert round_1(rig, world).outcome is O.UNKNOWN


def test_picture_from_before_she_was_clear_is_no_look(rg, monkeypatch):
    """The picture that is current when she stands clear shows the rune, and it is gone on the next one."""
    rig, world = world_rig(rg, monkeypatch)
    old = np.array([[[104, 57, 1]]])
    looked: list = []
    real_look, real_locate = rig.trip._look, world.locate_all

    def look(trip):
        world._frame, world._picture = old, rig.clock.now // 40_000_000
        return real_look(trip)

    monkeypatch.setattr(rig.trip, "_look", look)
    monkeypatch.setattr(world, "locate_all", lambda frame: looked.append(frame) or real_locate(frame))
    assert round_1(rig, world).outcome is O.SOLVED
    assert looked and not any(frame[0, 0, 2] for frame in looked)


def test_look_ends_after_4_s_with_a_minimap_that_stands_still(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch)
    started: list[int] = []
    real = rig.trip._look

    def look(trip):
        started.append(rig.clock.now)
        world.frozen = (rig.clock.now, rig.clock.now + 5 * S)
        return real(trip)

    monkeypatch.setattr(rig.trip, "_look", look)
    rec = round_1(rig, world)
    assert (rec.outcome, rec.detail) == (O.UNKNOWN, "no clear look at the rune")
    assert 4 * S <= rec.end_ns - started[0] < 4 * S + S // 10


@pytest.mark.parametrize("pet_s, outcome", [(0.95, O.FAILED), (1.4, O.FAILED), (1.8, O.SOLVED)])
def test_the_pet_on_the_icon(rg, monkeypatch, pet_s, outcome):
    """0.95 s was the longest it covered the icon in the recording. Longer than 1.5 s it makes a wrong answer look right:
    the watch then finds the same rune again (DES-B5a 2.5)."""
    rig, world = world_rig(rg, monkeypatch, right=False)
    at_the_step(rig, world, lambda now: setattr(world, "pet", (now, now + round((pet_s + 0.2) * S))))
    assert round_1(rig, world).outcome is outcome


def test_a_picture_that_cannot_be_matched_is_no_look(rg, monkeypatch):
    rig, world = world_rig(rg, monkeypatch)
    monkeypatch.setattr(world, "locate_all", lambda frame: Failure("the picture is too small"))
    assert round_1(rig, world).outcome is O.UNKNOWN


# ---- Every class ----

class Walker(CharacterClass):
    """A class before its first movement skill."""

    movement_type = "none"
    max_horizontal_traversal_dist = 0
    max_vertical_traversal_dist = 0


@pytest.mark.parametrize("limit, outcomes", [(None, [O.FAILED, O.SOLVED]), (VisitLimit(1, 120.0), [O.FAILED])],
                         ids=["trip", "visit"])
def test_class_without_teleport(rg, monkeypatch, limit, outcomes):
    """A wrong answer, then a right one unless the visit is over, with the trip's real walker and another interact key:
    she only ever walks."""
    agent = MapleAgent(characterClass=Walker())
    assert is_successful(agent.loadMap(CSV)) and agent.pathGraph is not None
    walker_rg = RouteGraph.build(agent.pathGraph, MovementParams()).unwrap()
    rig, world = world_rig(rg, monkeypatch, right=False, once=False)
    monkeypatch.undo()  # the real `TripWalker` again
    rig.trip._trip_map = TripMap(walker_rg, agent.node_map, agent.buildPathGraphFor, np.random.default_rng(1),
                                 WalkerConfig(use_stimulus=False), None)
    rig.trip.set_hooks(FakeFarm(interact_key=Key.Y).hooks)
    rig.sink.on_write = lambda rec: setattr(world, "right", True)  # pyright: ignore[reportAttributeAccessIssue]
    result, records = run(rig, world.icon, limit=limit)
    assert [rec.outcome for rec in records] == outcomes and result.outcome is outcomes[-1]
    assert world.typed == [] and {name for name, _, _ in rig.layer.calls} == {"tap", "sequence", "walk"}
    assert keys(rig, "tap") == [(Key.Y,)] * len(outcomes)


# ---- The outcome case (DES-B5a 2.8, U7a) ----

@pytest.mark.parametrize("right, no_dot, outcome", [
    (True, False, O.SOLVED), (False, False, O.FAILED), (True, True, O.UNKNOWN)])
def test_case_replays_to_the_same_outcome(rg, monkeypatch, tmp_path, right, no_dot, outcome):
    """The real judging is saved, loaded and judged again (`eval_outcome`): the same outcome and the same words."""
    rig, world = world_rig(rg, monkeypatch, right=right)
    world.no_dot = no_dot
    rig.trip._save_dir = tmp_path
    rec = round_1(rig, world)
    case, = load_outcome_cases(tmp_path).unwrap()
    assert (case.read_as, rec.outcome) == (outcome.value, outcome) and rec.detail.endswith(case.detail)
    row, = evaluate((replace(case, expected="solved"),), world).rows  # pyright: ignore[reportArgumentType]
    assert (row.read, row.detail) == (case.read_as, case.detail)
    assert 1 < case.first_clear < len(case.minimaps)
    stamps = [t_ns for _, t_ns in case.minimaps]
    assert stamps == sorted(stamps) and stamps[case.first_clear] - stamps[case.first_clear - 1] > S  # her step
    assert [frame[0, 0, 0] for frame, _ in case.minimaps[case.first_clear - 1:case.first_clear + 1]] == [90, 104]
    assert set(case.dots) == {None if no_dot else (104, 57)}


def test_a_judging_without_a_look_is_saved_too(rg, monkeypatch, tmp_path):
    """She could not step clear: the window's pictures are there, no look is, and judged again it is UNKNOWN."""
    rig, world = world_rig(rg, monkeypatch, gain=0.0)
    rig.trip._save_dir = tmp_path
    assert round_1(rig, world).outcome is O.UNKNOWN
    case, = load_outcome_cases(tmp_path).unwrap()
    assert case.first_clear == len(case.minimaps) > 1 and case.dots == ()
    row, = evaluate((replace(case, expected="failed"),), world).rows  # pyright: ignore[reportArgumentType]
    assert (row.read, row.correct) == ("unknown", False)


def test_no_saved_picture_is_larger_than_the_panel_cut(rg, monkeypatch, tmp_path):
    """Privacy (design 2.4): of the whole monitor only the panel's box and 40 px around it reach the disk."""
    rig, world = world_rig(rg, monkeypatch)
    rig.trip._save_dir = tmp_path
    round_1(rig, world)
    assert world.full_frame().unwrap()[0].shape == (300, 400, 3)
    shapes = {path.name: cv2.imread(str(path)).shape for path in tmp_path.rglob("*.png")}
    assert shapes.pop("panel_frame.png") == (100, 200, 3)  # BOX (40, 20, 160, 60) and 40 px, cut off at the screen's edge
    assert len(shapes) > 50 and all(height <= 100 and width <= 200 for height, width, _ in shapes.values())
