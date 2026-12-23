"""Tests for the simulated link, clock and position source (plan task B10; the decoding by presses is
docs/superpowers/specs/2026-12-22-full-bot-b4-board.md 2.9)."""

import re
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure

import src.route.sim.link as link_module
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Accepted, Done, Key, MoveKeys, Step
from src.input.timing import TimingModel, TimingType
from src.route.sim.link import SimClock, SimLink, SimPositionSource, UnknownMove
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain

FIXTURE = Path(__file__).resolve().parent.parent / "fixtures" / "ff2_terrain.json"
REACH_H = 19
REACH_V = 23
LATENCY_NS = 30_000_000
OTHER_KEYS = MoveKeys(jump=Key.C, teleport=Key.V, up=Key.X)  # a class none of whose keys is a default one
CLASS_KEYS = [pytest.param(MoveKeys(), id="default_keys"), pytest.param(OTHER_KEYS, id="other_keys")]


@pytest.fixture(scope="module")
def terrain() -> SimTerrain:
    result = load_terrain(FIXTURE)
    assert is_successful(result), result
    return result.unwrap()


def _setup(terrain, start, keys=MoveKeys(), on_other=None):
    params = SimParams()
    world = SimWorld(terrain, REACH_H, REACH_V, params, NoiseConfig.off(), np.random.default_rng(0), start)
    clock = SimClock()
    link = SimLink(world, clock, params, keys, on_other)
    layer = InputLayer(link, TimingModel(np.random.default_rng(3)), keys)
    return world, clock, link, layer


class _Others(list):
    """An `on_other` that records `(keys, t_end_ns)` of every call."""

    def __call__(self, keys, t_end_ns) -> None:
        self.append((keys, t_end_ns))


def _toggle(*keys: Key) -> list[Step]:
    """One step per key, 10 ms apart: the key goes down if it is up, and up if it is down."""
    mask = Key(0)
    steps = []
    for key in keys:
        mask ^= key
        steps.append(Step(100, mask))
    return steps


def _total_ns(steps) -> int:
    return sum(s.delta_100us for s in steps) * 100_000


# --- 1. decoding through a real InputLayer --------------------------------------------------------------


def test_teleport_down_through_input_layer(terrain):
    world, _, _, layer = _setup(terrain, (101, 24))
    result = layer.teleport(Key.DOWN)
    assert is_successful(result), result
    assert world.pos == pytest.approx((101, 42.5))
    assert world.effects[-1].kind == "teleport"


def test_drop_through_input_layer(terrain):
    world, _, _, layer = _setup(terrain, (49, 28))
    result = layer.drop()
    assert is_successful(result), result
    assert world.effects[-1].kind == "drop"
    assert world.pos[1] == pytest.approx(45.1)


def test_walk_through_input_layer_uses_quantised_schedule(terrain):
    world, _, _, layer = _setup(terrain, (82, 60))
    result = layer.walk(Key.RIGHT, 1000.0)
    assert is_successful(result), result
    walk_sample = next(s for s in result.unwrap().plan.samples if s.type == TimingType.WALK)
    expected_dx = walk_sample.wire_100us / 10 / 1000 * SimParams().walk_px_per_s
    assert world.effects[-1].kind == "walk"
    assert world.pos[0] - 82 == pytest.approx(expected_dx, abs=1e-6)


@pytest.mark.parametrize("action", ["tap_space", "jump"])
def test_tap_and_jump_move_nothing(terrain, action):
    world, _, _, layer = _setup(terrain, (82, 60))
    result = layer.tap(Key.SPACE) if action == "tap_space" else layer.jump()
    assert is_successful(result), result
    assert world.pos == (82.0, 60.0)
    assert world.effects[-1].kind == "none"
    assert world.effects[-1].injected == ()


def test_play_report_stamps_and_seq(terrain):
    _, _, link, layer = _setup(terrain, (82, 60))
    first = layer.tap(Key.SPACE).unwrap().report
    second = layer.jump().unwrap().report
    assert (first.seq, second.seq) == (1, 2)
    for report in (first, second):
        assert report.sent_ns <= report.written_ns <= report.accepted_ns <= report.done_ns
        assert report.accepted == Accepted(report.seq, 0)
        assert report.done == Done(report.seq, 0, None, 0, 0, ())
    assert link.plays == 2


def _hand_built_link(terrain, start, keys=MoveKeys(), on_other=None):
    params = SimParams()
    world = SimWorld(terrain, REACH_H, REACH_V, params, NoiseConfig.off(), np.random.default_rng(0), start)
    return world, SimLink(world, SimClock(), params, keys, on_other)


def test_schedules_without_a_class_key_that_are_no_move_are_nothing(terrain):
    world, link = _hand_built_link(terrain, (82, 60))
    # Two arrows: not a walk.
    link.play([Step(0, Key.LEFT), Step(50, Key.LEFT | Key.RIGHT), Step(800, Key.RIGHT), Step(50, Key(0))])
    # An arrow with SPACE: not a walk.
    link.play([Step(0, Key.RIGHT), Step(50, Key.RIGHT | Key.SPACE), Step(800, Key.RIGHT), Step(50, Key(0))])
    # One arrow pressed twice: not one press, so not a walk.
    link.play(_toggle(Key.RIGHT, Key.RIGHT, Key.RIGHT, Key.RIGHT))
    assert [e.kind for e in world.effects] == ["none"] * 3
    assert world.pos == (82.0, 60.0)


def test_same_tick_chord_is_ordered_by_step_order(terrain):
    world, link = _hand_built_link(terrain, (101, 24))
    link.play([Step(0, Key.DOWN), Step(0, Key.DOWN | Key.E), Step(500, Key.DOWN), Step(0, Key(0))])
    assert world.effects[-1].kind == "teleport"
    world2, link2 = _hand_built_link(terrain, (101, 24))
    with pytest.raises(UnknownMove, match="keys E, DOWN$"):
        link2.play([Step(0, Key.E), Step(0, Key.DOWN | Key.E), Step(500, Key.DOWN), Step(0, Key(0))])
    assert world2.effects == []


def test_a_walk_is_as_long_as_its_arrow_is_held(terrain):
    world, link = _hand_built_link(terrain, (82, 60))
    link.play(_toggle(Key.RIGHT, Key.RIGHT))  # down at 10 ms, up at 20 ms
    assert world.pos[0] - 82 == pytest.approx(0.01 * SimParams().walk_px_per_s)


@pytest.mark.parametrize("steps, error", [
    ([], InputError.REJECTED),
    (_toggle(Key.DOWN, Key.E, Key.E), InputError.REJECTED),  # the arrow is never lifted
    ([Step(0, Key.DOWN | Key.E), Step(900, Key.DOWN), Step(100, Key(0))], InputError.REJECTED),  # two keys in one step
    # An air jump whose second press begins before the first ends: its presses would read as a `jump_off`.
    ([Step(0, Key.RIGHT), Step(250, Key.RIGHT | Key.ALT), Step(600, Key.RIGHT | Key.ALT), Step(500, Key.RIGHT),
      Step(400, Key.RIGHT), Step(100, Key(0))], InputError.REJECTED),
    ([Step(0, Key.RIGHT), Step(65_536, Key(0))], InputError.TOO_LONG),
    ([Step(40_000, Key.F1 if n % 2 == 0 else Key(0)) for n in range(4)], InputError.TOO_LONG),
    (_toggle(*[Key.F1] * 18), InputError.TOO_LONG),
], ids=["empty", "never_lifted", "two_keys_in_a_step", "overlapping_air_jump", "long_step", "long_total", "18_steps"])
def test_a_schedule_the_real_link_does_not_send_is_a_failure(terrain, steps, error):
    others = _Others()
    world, link = _hand_built_link(terrain, (101, 24), on_other=others)
    before = link.clock.now_ns()
    assert link.play(steps) == Failure(error)
    assert world.effects == [] and others == [] and link.clock.now_ns() == before


# --- 1b. the rows of the table, with the class's keys ------------------------------------------------------------


@pytest.mark.parametrize("keys", CLASS_KEYS)
@pytest.mark.parametrize("act, start, kind", [
    (lambda layer: layer.walk(Key.RIGHT, 500.0), (82, 60), "walk"),
    (lambda layer: layer.teleport(Key.DOWN), (101, 24), "teleport"),
    (lambda layer: layer.drop(), (49, 28), "drop"),
    (lambda layer: layer.jump_off(Key.RIGHT), (82, 60), "jump_off"),
    (lambda layer: layer.jump_off(Key.LEFT), (82, 60), "jump_off"),
    (lambda layer: layer.jump(), (82, 60), "none"),
], ids=["walk", "teleport", "drop", "jump_off_right", "jump_off_left", "jump"])
def test_each_move_is_read_with_the_class_keys(terrain, keys, act, start, kind):
    others = _Others()
    world, _, _, layer = _setup(terrain, start, keys, others)
    result = act(layer)
    assert is_successful(result), result
    assert [e.kind for e in world.effects] == [kind]
    assert others == []


@pytest.mark.parametrize("keys", CLASS_KEYS)
def test_an_arrow_lifted_before_the_teleport_key_is_still_a_teleport(terrain, keys):
    world, link = _hand_built_link(terrain, (101, 24), keys)
    link.play(_toggle(Key.DOWN, keys.teleport, Key.DOWN, keys.teleport))
    assert [e.kind for e in world.effects] == ["teleport"]


REFUSED = {  # name: the keys of `_toggle`, from the class's jump and teleport keys
    "teleport_alone": lambda j, t: (t, t),
    "teleport_before_the_arrow": lambda j, t: (t, Key.RIGHT, Key.RIGHT, t),
    "teleport_after_the_arrow_was_lifted": lambda j, t: (Key.RIGHT, Key.RIGHT, t, t),
    "teleport_twice": lambda j, t: (Key.RIGHT, t, t, t, t, Key.RIGHT),
    "teleport_and_another_key": lambda j, t: (Key.RIGHT, t, Key.SPACE, Key.SPACE, t, Key.RIGHT),
    "jump_before_down": lambda j, t: (j, Key.DOWN, Key.DOWN, j),
    "jump_before_right": lambda j, t: (j, Key.RIGHT, Key.RIGHT, j),
    "jump_after_down_was_lifted": lambda j, t: (Key.DOWN, Key.DOWN, j, j),
    "jump_after_left_was_lifted": lambda j, t: (Key.LEFT, Key.LEFT, j, j),
    "up_arrow_and_jump": lambda j, t: (Key.UP, j, j, Key.UP),
    "two_arrows_and_jump": lambda j, t: (Key.LEFT, Key.RIGHT, j, j, Key.RIGHT, Key.LEFT),
    "jump_and_teleport": lambda j, t: (j, t, t, j),
    "jump_twice": lambda j, t: (j, j, j, j),
    "jump_and_a_skill": lambda j, t: (j, Key.CTRL, Key.CTRL, j),
}


@pytest.mark.parametrize("keys", CLASS_KEYS)
@pytest.mark.parametrize("shape", REFUSED)
def test_a_class_key_in_any_other_shape_is_refused(terrain, keys, shape):
    others = _Others()
    world, link = _hand_built_link(terrain, (82, 60), keys, others)
    with pytest.raises(UnknownMove, match="^no simulated move for the keys "):
        link.play(_toggle(*REFUSED[shape](keys.jump, keys.teleport)))
    assert world.effects == [] and world.pos == (82.0, 60.0) and others == []


@pytest.mark.parametrize("pressed", [(Key.X, Key.X), (Key.RIGHT, Key.X, Key.X, Key.RIGHT)], ids=["alone", "in_an_arrow"])
def test_the_up_jump_key_has_no_move_yet(terrain, pressed):
    world, link = _hand_built_link(terrain, (82, 60), OTHER_KEYS)
    with pytest.raises(UnknownMove):
        link.play(_toggle(*pressed))
    assert world.effects == []


@pytest.mark.parametrize("jump, names", [(Key.ALT, "RIGHT, ALT, ALT"), (Key.C, "RIGHT, C, C"), (Key.N1, "RIGHT, 1, 1")])
def test_an_air_jump_is_refused_by_name(terrain, jump, names):
    """The arrow, then the jump key twice inside it: no move yet, and never a `jump_off`."""
    world, link = _hand_built_link(terrain, (82, 60), MoveKeys(jump=jump))
    with pytest.raises(UnknownMove) as raised:
        link.play(_toggle(Key.RIGHT, jump, jump, jump, jump, Key.RIGHT))
    assert str(raised.value) == f"no simulated move for the keys {names}"
    assert world.effects == [] and world.pos == (82.0, 60.0)


# --- 1c. keys that move nothing ---------------------------------------------------------------------------------


@pytest.mark.parametrize("hold_with", [None, Key.LEFT], ids=["plain", "with_left"])
def test_a_cast_reaches_on_other_with_its_keys_and_end(terrain, hold_with):
    others = _Others()
    world, clock, _, layer = _setup(terrain, (82, 60), on_other=others)
    before = clock.now_ns()
    record = layer.cast(Key.CTRL, hold_with=hold_with).unwrap()
    assert clock.now_ns() - before == LATENCY_NS + _total_ns(record.plan.steps)
    assert others == [((Key.CTRL,) if hold_with is None else (Key.LEFT, Key.CTRL), clock.now_ns())]
    assert [e.kind for e in world.effects] == ["none"] and world.pos == (82.0, 60.0)


@pytest.mark.parametrize("arrows", [(Key.UP, Key.DOWN, Key.LEFT, Key.LEFT), (Key.RIGHT,) * 4],
                         ids=["mixed", "one_arrow_four_times"])
def test_a_runes_arrows_reach_on_other_and_move_nothing(terrain, arrows):
    others = _Others()
    world, clock, _, layer = _setup(terrain, (82, 60), on_other=others)
    assert is_successful(layer.sequence(arrows))
    assert others == [(arrows, clock.now_ns())]
    assert [e.kind for e in world.effects] == ["none"] and world.pos == (82.0, 60.0)


@pytest.mark.parametrize("pressed", [(Key.RIGHT, Key.E), (Key.DOWN, Key.ALT), (Key.LEFT, Key.ALT), (Key.ALT,),
                                     (Key.E,)], ids=["right_e", "down_alt", "left_alt", "alt", "e"])
def test_the_default_keys_move_nothing_for_a_class_with_other_keys(terrain, pressed):
    others = _Others()
    world, link = _hand_built_link(terrain, (101, 24), OTHER_KEYS, others)
    report = link.play(_toggle(*pressed, *reversed(pressed))).unwrap()
    assert others == [(pressed, report.done_ns)]
    assert [e.kind for e in world.effects] == ["none"]


def test_teleport_key_none_matches_nothing(terrain):
    others = _Others()
    world, link = _hand_built_link(terrain, (82, 60), MoveKeys(teleport=None), others)
    first = link.play(_toggle(Key.RIGHT, Key.E, Key.E, Key.RIGHT)).unwrap()
    second = link.play(_toggle(Key.E, Key.E)).unwrap()
    assert others == [((Key.RIGHT, Key.E), first.done_ns), ((Key.E,), second.done_ns)]
    assert [e.kind for e in world.effects] == ["none", "none"] and world.pos == (82.0, 60.0)


def test_on_other_is_called_after_the_world_has_its_effect(terrain):
    seen = []
    world, _, _, layer = _setup(terrain, (82, 60), on_other=lambda keys, t: seen.append(world.effects[-1].t_end_ns == t))
    assert is_successful(layer.cast(Key.CTRL))
    assert seen == [True]


def test_a_window_switch_is_refused_when_alt_is_the_jump_key(terrain):
    world, _, _, layer = _setup(terrain, (82, 60))
    with pytest.raises(UnknownMove, match="keys ALT, TAB, TAB$"):
        layer.switch_window(2)
    assert world.effects == []


def test_a_window_switch_reaches_on_other_under_another_jump_key(terrain):
    others = _Others()
    world, clock, _, layer = _setup(terrain, (82, 60), OTHER_KEYS, others)
    assert is_successful(layer.switch_window(2))
    assert others == [((Key.ALT, Key.TAB, Key.TAB), clock.now_ns())]
    assert [e.kind for e in world.effects] == ["none"]


# --- 2. virtual time ------------------------------------------------------------------------------------


def test_clock_advances_by_latency_plus_schedule_total(terrain):
    world, clock, _, layer = _setup(terrain, (82, 60))
    for act in (lambda: layer.teleport(Key.RIGHT), lambda: layer.walk(Key.LEFT, 500.0), layer.drop):
        before = clock.now_ns()
        record = act().unwrap()
        assert clock.now_ns() - before == LATENCY_NS + _total_ns(record.plan.steps)
        assert world.effects[-1].t_end_ns == clock.now_ns()
        assert record.report.done_ns == clock.now_ns()


def test_clock_sleep_and_advance():
    clock = SimClock()
    assert clock.now_ns() == 1_000_000_000
    clock.sleep(0.25)
    assert clock.now_ns() == 1_250_000_000
    clock.advance(7)
    assert clock.now_ns() == 1_250_000_007
    assert SimClock(start_ns=5).now_ns() == 5


def test_release_all_advances_nothing(terrain):
    world, clock, link, _ = _setup(terrain, (82, 60))
    before = clock.now_ns()
    result = link.release_all()
    assert is_successful(result), result
    report = result.unwrap()
    assert clock.now_ns() == before
    assert report.accepted_ns is None and report.accepted is None
    assert world.effects == []


# --- 3. injected link failures --------------------------------------------------------------------------


def test_fail_next_fails_one_play_then_works(terrain):
    world, clock, link, layer = _setup(terrain, (101, 24))
    before = clock.now_ns()
    releases = []
    real_release_all = link.release_all

    def spy_release_all():
        result = real_release_all()
        releases.append(result)
        return result

    link.release_all = spy_release_all
    link.fail_next = [InputError.ACK_TIMEOUT]

    failed = layer.teleport(Key.DOWN)
    assert failed == Failure(InputError.ACK_TIMEOUT)
    assert clock.now_ns() == before
    assert world.pos == (101.0, 24.0)
    assert world.effects == []
    assert len(releases) == 1 and is_successful(releases[0])
    assert link.fail_next == []

    worked = layer.teleport(Key.DOWN)
    assert is_successful(worked), worked
    assert world.pos == pytest.approx((101, 42.5))
    assert len(releases) == 1
    assert link.plays == 2


# --- 4. position source ---------------------------------------------------------------------------------


def test_position_source_during_and_after_fall(terrain):
    world, clock, _, layer = _setup(terrain, (49, 28))
    source = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))
    assert layer.drop().unwrap()
    effect = world.effects[-1]
    assert effect.end == pytest.approx((49, 45.1))
    settle_ns = int(effect.settle_s * 1e9)
    for frac in (0.25, 0.5, 0.75):
        clock.advance(int(settle_ns * frac) - (clock.now_ns() - effect.t_end_ns))
        read = source.read()
        assert is_successful(read), read
        x, y = read.unwrap()
        assert x == 49
        assert 28 < y < 45
    clock.advance(settle_ns)
    assert source.read().unwrap() == (49, round(45.1))


def test_position_source_returns_ints(terrain):
    world, clock, _, _ = _setup(terrain, (82, 60))
    x, y = SimPositionSource(world, clock, 0.0, np.random.default_rng(1)).read().unwrap()
    assert (x, y) == (82, 60)
    assert type(x) is int and type(y) is int


def test_position_source_always_misses_with_miss_p_one(terrain):
    world, clock, _, _ = _setup(terrain, (82, 60))
    source = SimPositionSource(world, clock, 1.0, np.random.default_rng(1))
    assert all(source.read() == Failure("miss") for _ in range(50))


def test_link_source_has_no_teleport_reach_literals():
    """Hard rule 4: no 19 / 23 literal in the module."""
    source = Path(link_module.__file__).read_text(encoding="utf-8")
    assert re.search(r"(?<![\w.])(19|23)(?![\w.])", source) is None
