"""Tests for src/input/actions.py (plan A, Task P3; contracts C1, C3, C4)."""
import hashlib
import itertools
import math
import random

import numpy as np
import pytest
from returns.pipeline import is_successful

from src.input.actions import Plan, cast, drop, jump, jump_off, sequence, switch_window, tap, teleport, walk
from src.input.harness import realism
from src.input.harness.analyze import load_run, match_delivery
from src.input.protocol import Key, Step, transitions, validate_schedule
from src.input.timing import TimingModel, TimingType

from input_fakes import write_run  # tests/input/input_fakes.py
from test_realism import events_for, plan_row  # one commands.jsonl row, and its key events delivered perfectly

ALL_KEYS = [Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN, Key.E, Key.ALT, Key.SPACE]
SEEDS = range(1000)


class StubModel:
    """Fixed values per method (scalar, or a list consumed in order); counts calls in `draws`."""

    def __init__(self, start_draws=0, **values):
        self.draws = start_draws
        self.walk_args = []
        self._src = {}
        for name in ("hold", "gap", "chord_offset", "release_lag", "reaction", "walk"):
            v = values.get(name, 100.0)
            self._src[name] = iter(v) if isinstance(v, list) else itertools.repeat(v)

    def _next(self, name):
        self.draws += 1
        return next(self._src[name])

    def hold(self):
        return self._next("hold")

    def gap(self):
        return self._next("gap")

    def chord_offset(self):
        return self._next("chord_offset")

    def release_lag(self):
        return self._next("release_lag")

    def reaction(self):
        return self._next("reaction")

    def walk(self, intended_ms):
        self.walk_args.append(intended_ms)
        return self._next("walk")


def wire(ms):
    return round(ms * 10)


def masks(plan):
    return [s.mask for s in plan.steps]


def deltas(plan):
    return [s.delta_100us for s in plan.steps]


def span_sum(plan, sample):
    return sum(s.delta_100us for s in plan.steps[sample.step_from + 1 : sample.step_to + 1])


def assert_plan_ok(plan):
    """Valid schedule, and every sample's span in `steps` matches its wire value (C4)."""
    assert is_successful(validate_schedule(plan.steps)), plan
    for s in plan.samples:
        assert s.wire_100us == round(s.ms * 10)
        assert 0 <= s.step_from <= s.step_to < len(plan.steps)
        if s.type is TimingType.HOLD_CLIPPED:
            assert span_sum(plan, s) <= s.wire_100us, (s, plan)
        else:
            assert span_sum(plan, s) == s.wire_100us, (s, plan)


# ---------------------------------------------------------------- single-key / chord actions


def test_tap_is_down_then_up_after_the_drawn_hold():
    m = StubModel(hold=116.04)
    p = tap(m, Key.E)
    assert isinstance(p, Plan)
    assert p.name == "tap"
    assert p.steps == (Step(0, Key.E), Step(1160, Key(0)))
    (s,) = p.samples
    assert s.type is TimingType.HOLD
    assert s.ms == 116.04  # the raw float, not rounded
    assert s.wire_100us == 1160
    assert (s.step_from, s.step_to) == (0, 1)
    assert m.draws == 1


def test_sample_index_is_the_draws_before_the_draw():
    m = StubModel(start_draws=7, hold=100.0)
    (s,) = tap(m, Key.E).samples
    assert s.index == 7
    assert m.draws == 8


def test_teleport_is_arrow_down_then_e_with_release_lag():
    m = StubModel(start_draws=3, chord_offset=25.0, hold=110.0, release_lag=12.5)
    p = teleport(m, Key.LEFT)
    assert p.name == "teleport"
    assert p.steps == (
        Step(0, Key.LEFT),
        Step(250, Key.LEFT | Key.E),
        Step(1100, Key.LEFT),
        Step(125, Key(0)),
    )
    assert [s.type for s in p.samples] == [
        TimingType.CHORD_OFFSET,
        TimingType.HOLD,
        TimingType.RELEASE_LAG,
    ]
    assert [s.ms for s in p.samples] == [25.0, 110.0, 12.5]
    assert [s.index for s in p.samples] == [3, 4, 5]
    assert [(s.step_from, s.step_to) for s in p.samples] == [(0, 1), (1, 2), (2, 3)]
    assert m.draws == 6
    assert_plan_ok(p)


def test_teleport_with_zero_release_lag_keeps_one_key_per_step():
    p = teleport(StubModel(chord_offset=25.0, hold=110.0, release_lag=0.0), Key.RIGHT)
    assert masks(p) == [Key.RIGHT, Key.RIGHT | Key.E, Key.RIGHT, Key(0)]
    assert deltas(p) == [0, 250, 1100, 0]
    assert_plan_ok(p)


def test_drop_is_down_then_alt():
    p = drop(StubModel(chord_offset=30.0, hold=100.0, release_lag=20.0))
    assert p.name == "drop"
    assert masks(p) == [Key.DOWN, Key.DOWN | Key.ALT, Key.DOWN, Key(0)]
    assert deltas(p) == [0, 300, 1000, 200]
    assert [s.type for s in p.samples] == [
        TimingType.CHORD_OFFSET,
        TimingType.HOLD,
        TimingType.RELEASE_LAG,
    ]
    assert_plan_ok(p)


@pytest.mark.parametrize("direction", [Key.LEFT, Key.RIGHT])
def test_jump_off_is_arrow_then_alt_with_release_lag(direction):
    m = StubModel(start_draws=3, chord_offset=25.0, hold=110.0, release_lag=12.5)
    p = jump_off(m, direction)
    assert p.name == "jump_off"
    assert p.steps == (
        Step(0, direction),
        Step(250, direction | Key.ALT),
        Step(1100, direction),
        Step(125, Key(0)),
    )
    assert [s.type for s in p.samples] == [
        TimingType.CHORD_OFFSET,
        TimingType.HOLD,
        TimingType.RELEASE_LAG,
    ]
    assert [s.ms for s in p.samples] == [25.0, 110.0, 12.5]
    assert [s.index for s in p.samples] == [3, 4, 5]
    assert [(s.step_from, s.step_to) for s in p.samples] == [(0, 1), (1, 2), (2, 3)]
    assert m.draws == 6
    assert_plan_ok(p)


def test_jump_is_a_tap_of_alt():
    p = jump(StubModel(hold=90.0))
    assert p.name == "jump"
    assert p.steps == (Step(0, Key.ALT), Step(900, Key(0)))
    assert [s.type for s in p.samples] == [TimingType.HOLD]
    assert_plan_ok(p)


# ---------------------------------------------------------------- walk


def test_walk_returns_success_with_one_walk_sample():
    m = StubModel(start_draws=2, walk=1034.56)
    r = walk(m, Key.RIGHT, 1000)
    assert is_successful(r)
    p = r.unwrap()
    assert m.walk_args == [1000]
    assert p.name == "walk"
    assert p.steps == (Step(0, Key.RIGHT), Step(10346, Key(0)))  # round(10345.6)
    (s,) = p.samples
    assert s.type is TimingType.WALK
    assert s.ms == 1034.56
    assert (s.index, s.wire_100us, s.step_from, s.step_to) == (2, 10346, 0, 1)
    assert_plan_ok(p)


def test_walk_at_the_per_step_cap_succeeds():
    r = walk(StubModel(walk=6553.5), Key.LEFT, 6500)
    assert is_successful(r)
    assert r.unwrap().steps[1].delta_100us == 65535


def test_walk_over_the_per_step_cap_is_a_failure_not_an_exception():
    r = walk(StubModel(walk=6553.6), Key.LEFT, 6500)
    assert not is_successful(r)
    assert "per-step delta" in r.failure()


@pytest.mark.parametrize("bad", [-1.0, float("nan"), float("inf"), -math.inf])
def test_walk_with_a_nonsense_intended_ms_is_a_failure_without_drawing(bad):
    m = StubModel(walk=500.0)
    r = walk(m, Key.LEFT, bad)  # the real model raises ValueError on these (A-P2)
    assert not is_successful(r)
    assert m.draws == 0
    assert m.walk_args == []


def test_walk_with_the_real_model_rejects_nonsense_without_raising():
    r = walk(TimingModel(np.random.default_rng(1)), Key.LEFT, float("nan"))
    assert not is_successful(r)


@pytest.mark.parametrize("huge", [13107.2, 1e9, 1e160, 1e300])
def test_walk_with_an_intended_ms_that_cannot_fit_a_step_is_a_failure_without_drawing(huge):
    # every WALK draw is >= intended_ms / 2 (C4), so above 2 x 6553.55 ms it exceeds the per-step cap anyway;
    # 1e160 and up would make TimingModel.walk raise OverflowError at intended_ms ** 2.
    m = StubModel(walk=500.0)
    r = walk(m, Key.LEFT, huge)
    assert not is_successful(r)
    assert m.draws == 0


@pytest.mark.parametrize("huge", [13107.2, 1e160, 1e300])
def test_walk_with_the_real_model_rejects_a_huge_intended_ms_without_raising(huge):
    r = walk(TimingModel(np.random.default_rng(1)), Key.LEFT, huge)
    assert not is_successful(r)


def test_walk_at_the_largest_intended_ms_is_still_drawn():
    m = StubModel(walk=6553.5)
    assert is_successful(walk(m, Key.LEFT, 13107.1))
    assert m.draws == 1


# ---------------------------------------------------------------- sequence


def test_sequence_of_8_keys_is_16_steps():
    keys = [ALL_KEYS[i % 7] for i in range(8)]
    r = sequence(StubModel(hold=100.0, gap=300.0), keys)
    assert is_successful(r)
    assert len(r.unwrap().steps) == 16
    assert_plan_ok(r.unwrap())


def test_sequence_of_9_keys_is_a_failure_before_any_draw():
    m = StubModel()
    r = sequence(m, [Key.LEFT] * 9)
    assert not is_successful(r)
    assert "more than 8 keys" in r.failure()
    assert m.draws == 0


def test_empty_sequence_is_a_failure_not_an_exception():
    assert not is_successful(sequence(StubModel(), []))


def test_sequence_spaces_key_downs_by_gap_and_logs_samples_in_draw_order():
    m = StubModel(hold=[100.0, 110.0, 120.0], gap=[300.0, 310.0])
    p = sequence(m, [Key.LEFT, Key.UP, Key.RIGHT]).unwrap()
    assert p.name == "sequence"
    # downs at 0, 3000, 6100; each key's up 1000/1100/1200 after its own down
    assert masks(p) == [
        Key.LEFT,
        Key(0),
        Key.UP,
        Key(0),
        Key.RIGHT,
        Key(0),
    ]
    assert deltas(p) == [0, 1000, 2000, 1100, 2000, 1200]
    assert [(s.type, s.index) for s in p.samples] == [
        (TimingType.HOLD, 0),
        (TimingType.GAP, 1),
        (TimingType.HOLD, 2),
        (TimingType.GAP, 3),
        (TimingType.HOLD, 4),
    ]
    assert m.draws == 5
    assert_plan_ok(p)


def test_sequence_with_overlapping_different_keys_keeps_one_key_per_step():
    # LEFT is held 200 ms while UP goes down at 100 ms.
    m = StubModel(hold=[200.0, 50.0], gap=[100.0])
    p = sequence(m, [Key.LEFT, Key.UP]).unwrap()
    assert masks(p) == [Key.LEFT, Key.LEFT | Key.UP, Key.LEFT, Key(0)]
    assert deltas(p) == [0, 1000, 500, 500]
    assert_plan_ok(p)


def test_sequence_puts_an_up_before_a_down_on_the_same_tick():
    # LEFT's up (0.1 s hold) lands exactly on UP's down (0.1 s gap).
    p = sequence(StubModel(hold=[100.0, 60.0], gap=[100.0]), [Key.LEFT, Key.UP]).unwrap()
    assert masks(p) == [Key.LEFT, Key(0), Key.UP, Key(0)]
    assert deltas(p) == [0, 1000, 0, 600]
    gap_sample = p.samples[1]
    assert gap_sample.type is TimingType.GAP
    assert (gap_sample.step_from, gap_sample.step_to) == (0, 2)
    assert span_sum(p, gap_sample) == gap_sample.wire_100us
    assert_plan_ok(p)


def test_teleport_puts_ups_in_creation_order_on_the_same_tick():
    # Both releases fall on one tick: E first (key 2), then the arrow.
    p = teleport(StubModel(chord_offset=10.0, hold=100.0, release_lag=0.0), Key.UP)
    assert masks(p)[2:] == [Key.UP, Key(0)]
    assert_plan_ok(p)


def test_sequence_clips_a_repeated_key_and_logs_hold_clipped():
    # RIGHT, RIGHT: first RIGHT's 200 ms hold reaches past (gap 170 ms - 15 ms).
    m = StubModel(hold=[100.0, 110.0, 200.0, 90.0], gap=[150.0, 160.0, 170.0])
    p = sequence(m, [Key.LEFT, Key.UP, Key.RIGHT, Key.RIGHT]).unwrap()
    types = [s.type for s in p.samples]
    assert types == [
        TimingType.HOLD,
        TimingType.GAP,
        TimingType.HOLD,
        TimingType.GAP,
        TimingType.HOLD_CLIPPED,
        TimingType.GAP,
        TimingType.HOLD,
    ]
    clipped = p.samples[4]
    assert clipped.ms == 200.0  # the drawn float, unclipped
    assert clipped.wire_100us == 2000
    assert span_sum(p, clipped) == 1550  # 170 ms - 15 ms
    assert span_sum(p, clipped) < clipped.wire_100us
    assert_plan_ok(p)
    # the second RIGHT's down follows the clipped up by exactly 15 ms
    i = clipped.step_to
    assert masks(p)[i] & Key.RIGHT == 0
    assert p.steps[i + 1].delta_100us == 150
    assert masks(p)[i + 1] & Key.RIGHT


def test_sequence_does_not_clip_a_repeated_key_whose_hold_ends_early_enough():
    m = StubModel(hold=[100.0, 90.0], gap=[200.0])
    p = sequence(m, [Key.RIGHT, Key.RIGHT]).unwrap()
    assert [s.type for s in p.samples] == [TimingType.HOLD, TimingType.GAP, TimingType.HOLD]
    # exactly on the 15 ms boundary is not "past" it
    m = StubModel(hold=[185.0, 90.0], gap=[200.0])
    p = sequence(m, [Key.RIGHT, Key.RIGHT]).unwrap()
    assert p.samples[0].type is TimingType.HOLD
    assert_plan_ok(p)


def test_sequence_clips_a_non_adjacent_repeat_too():
    # [RIGHT, LEFT, RIGHT]: RIGHT's 500 ms hold would still be down at the second RIGHT (200 ms).
    m = StubModel(hold=[500.0, 100.0, 100.0], gap=[100.0, 100.0])
    p = sequence(m, [Key.RIGHT, Key.LEFT, Key.RIGHT]).unwrap()
    assert p.samples[0].type is TimingType.HOLD_CLIPPED
    assert span_sum(p, p.samples[0]) == 1850
    assert_plan_ok(p)


@pytest.mark.slow
def test_sequences_over_three_keys_validate_with_every_hold_and_gap_at_its_extreme():
    # Longest hold (250 ms) and shortest gap (60 ms) maximise overlap. Every key list of length 1-8 over three keys
    # (9 840 lists) must still be valid: the clip must cover non-adjacent repeats (A-P3-D1), not only adjacent ones.
    clipped = 0
    for n in range(1, 9):
        for keys in itertools.product([Key.LEFT, Key.RIGHT, Key.UP], repeat=n):
            r = sequence(StubModel(hold=250.0, gap=60.0), list(keys))
            assert is_successful(r), (keys, r)
            plan = r.unwrap()
            assert_plan_ok(plan)
            clipped += sum(s.type is TimingType.HOLD_CLIPPED for s in plan.samples)
    assert clipped > 0


# ---------------------------------------------------------------- property tests, real model


@pytest.mark.parametrize("name", ["tap", "teleport", "drop", "jump", "jump_off"])
def test_fixed_actions_validate_for_1000_seeds(name):
    for seed in SEEDS:
        m = TimingModel(np.random.default_rng(seed))
        p = {
            "tap": lambda: tap(m, ALL_KEYS[seed % 7]),
            "teleport": lambda: teleport(m, ALL_KEYS[seed % 4]),
            "drop": lambda: drop(m),
            "jump": lambda: jump(m),
            "jump_off": lambda: jump_off(m, ALL_KEYS[seed % 2]),
        }[name]()
        assert_plan_ok(p)
        assert m.draws == len(p.samples)
        assert [s.index for s in p.samples] == list(range(len(p.samples)))


def test_walks_validate_for_1000_seeds():
    for seed in SEEDS:
        rnd = random.Random(seed)
        m = TimingModel(np.random.default_rng(seed))
        r = walk(m, ALL_KEYS[seed % 4], rnd.uniform(300, 3000))
        assert is_successful(r), (seed, r)
        assert_plan_ok(r.unwrap())
        assert m.draws == 1


def test_sequences_validate_for_1000_seeds():
    for seed in SEEDS:
        rnd = random.Random(seed)
        keys = [rnd.choice(ALL_KEYS) for _ in range(rnd.randint(1, 8))]
        m = TimingModel(np.random.default_rng(seed))
        r = sequence(m, keys)
        assert is_successful(r), (seed, keys, r)
        p = r.unwrap()
        assert_plan_ok(p)
        assert len(p.steps) == 2 * len(keys)
        assert m.draws == len(p.samples)
        assert [s.index for s in p.samples] == list(range(len(p.samples)))


def test_sequences_of_two_keys_exercise_the_clip_rule_and_still_validate():
    clipped = 0
    for seed in SEEDS:
        rnd = random.Random(seed)
        keys = [rnd.choice([Key.LEFT, Key.RIGHT]) for _ in range(8)]
        m = TimingModel(np.random.default_rng(seed))
        p = sequence(m, keys).unwrap()
        assert_plan_ok(p)
        clipped += sum(s.type is TimingType.HOLD_CLIPPED for s in p.samples)
    assert clipped > 0


def test_plans_are_deterministic_for_a_seed():
    def make():
        return sequence(TimingModel(np.random.default_rng(5)), ALL_KEYS[:5]).unwrap()

    assert make() == make()


def test_transitions_of_a_plan_match_its_key_events():
    p = tap(StubModel(hold=100.0), Key.E)
    assert transitions(p.steps) == [(0, Key.E, True), (1000, Key.E, False)]


# ---------------------------------------------------------------- the old actions keep their plans

# name -> (the builder with its default keys, SHA-256 of its 200 seeded plans). Recorded at eae7f0c, before the keys
# became arguments and `cast` and `switch_window` shared their code (B4-U4). A changed digest means that a draw, its
# order, a step or a sample of an old action moved: the soak's seeded runs and the simulator's figures move with it.
RECORDED = {
    "tap": (lambda m: tap(m, Key.SPACE), "fd6ec4d29e012399"),
    "jump": (lambda m: jump(m), "90f3b4c2a985dab3"),
    "teleport": (lambda m: teleport(m, Key.LEFT), "9f98e51c819c839f"),
    "drop": (lambda m: drop(m), "60212f4d048c8d24"),
    "jump_off": (lambda m: jump_off(m, Key.RIGHT), "2ca157d33d0e08a7"),
    "walk": (lambda m: walk(m, Key.LEFT, 900.0).unwrap(), "3068b24280e6bd74"),
    "sequence": (lambda m: sequence(m, [Key.LEFT, Key.UP, Key.UP, Key.RIGHT, Key.UP, Key.DOWN, Key.DOWN,
                                        Key.LEFT]).unwrap(), "c97b2bd100e38892"),  # 46 of the 200 have a clipped hold
}


def _recorded_line(plan, draws):
    steps = [(s.delta_100us, int(s.mask)) for s in plan.steps]
    samples = [(s.type.value, round(s.ms, 6), s.index, s.wire_100us, s.step_from, s.step_to) for s in plan.samples]
    return f"{plan.name} {steps} {samples} {draws}"


@pytest.mark.parametrize("name", RECORDED)
def test_default_keys_give_todays_plans(name):
    build, recorded = RECORDED[name]
    lines = []
    for seed in range(200):
        m = TimingModel(np.random.default_rng(seed))
        lines.append(_recorded_line(build(m), m.draws))
    assert hashlib.sha256("\n".join(lines).encode()).hexdigest()[:16] == recorded, lines[0]


# ---------------------------------------------------------------- the class's own keys


def test_a_move_is_pressed_with_the_key_it_is_given():
    def chord(arrow, key):
        return [arrow, arrow | key, arrow, Key(0)]

    assert masks(teleport(StubModel(), Key.LEFT, key=Key.V)) == chord(Key.LEFT, Key.V)
    assert masks(drop(StubModel(), jump=Key.C)) == chord(Key.DOWN, Key.C)
    assert masks(jump_off(StubModel(), Key.RIGHT, jump=Key.C)) == chord(Key.RIGHT, Key.C)
    assert masks(jump(StubModel(), key=Key.C)) == [Key.C, Key(0)]


# ---------------------------------------------------------------- cast


def test_cast_is_one_press_with_a_drawn_hold():
    m = StubModel(start_draws=4, hold=116.04)
    p = cast(m, Key.Q).unwrap()
    assert p.name == "cast"
    assert p.steps == (Step(0, Key.Q), Step(1160, Key(0)))
    assert [(s.type, s.ms, s.index, s.step_from, s.step_to) for s in p.samples] == [(TimingType.HOLD, 116.04, 4, 0, 1)]
    assert m.draws == 5
    assert_plan_ok(p)


def test_cast_with_an_arrow_holds_the_arrow_around_the_key():
    m = StubModel(start_draws=3, chord_offset=25.0, hold=110.0, release_lag=12.5)
    p = cast(m, Key.Q, hold_with=Key.LEFT).unwrap()
    assert p.name == "cast"
    assert p.steps == (
        Step(0, Key.LEFT),
        Step(250, Key.LEFT | Key.Q),
        Step(1100, Key.LEFT),
        Step(125, Key(0)),
    )
    assert [(s.type, s.index) for s in p.samples] == [
        (TimingType.CHORD_OFFSET, 3),
        (TimingType.HOLD, 4),
        (TimingType.RELEASE_LAG, 5),
    ]
    assert m.draws == 6
    assert_plan_ok(p)


def test_cast_keeps_a_given_hold_exactly_and_logs_no_sample_for_it():
    m = StubModel()
    p = cast(m, Key.Q, hold_ms=432.1).unwrap()
    assert p.steps == (Step(0, Key.Q), Step(4321, Key(0)))
    assert p.samples == ()
    assert m.draws == 0

    m = StubModel(chord_offset=25.0, release_lag=12.5)
    p = cast(m, Key.Q, hold_with=Key.RIGHT, hold_ms=432.1).unwrap()
    assert deltas(p) == [0, 250, 4321, 125]
    assert [(s.type, s.index, s.step_from, s.step_to) for s in p.samples] == [
        (TimingType.CHORD_OFFSET, 0, 0, 1),
        (TimingType.RELEASE_LAG, 1, 2, 3),
    ]
    assert m.draws == 2
    assert_plan_ok(p)


@pytest.mark.parametrize("hold_ms, wire_100us", [(0.1, 1), (6553.5, 65_535)])
def test_cast_takes_the_shortest_and_the_longest_hold_a_step_can_carry(hold_ms, wire_100us):
    for hold_with in (None, Key.UP):
        p = cast(StubModel(), Key.Q, hold_with=hold_with, hold_ms=hold_ms).unwrap()
        assert wire_100us in deltas(p)
        assert_plan_ok(p)


NOT_A_CAST = {
    "no key": (Key(0), {}, "one key"),
    "two keys": (Key.Q | Key.W, {}, "one key"),
    "a key that does not exist": (Key(1 << 80), {}, "one key"),
    "Alt + F4 closes the game": (Key.F4, {"hold_with": Key.ALT}, "arrow"),
    "Ctrl + Esc opens the Start menu": (Key.ESC, {"hold_with": Key.CTRL}, "arrow"),
    "a letter held": (Key.Q, {"hold_with": Key.W}, "arrow"),
    "two arrows held": (Key.Q, {"hold_with": Key.LEFT | Key.UP}, "arrow"),
    "nothing held": (Key.Q, {"hold_with": Key(0)}, "arrow"),
    "the held arrow itself": (Key.LEFT, {"hold_with": Key.LEFT}, "LEFT"),
    "hold nan": (Key.Q, {"hold_ms": math.nan}, "hold_ms"),
    "hold inf": (Key.Q, {"hold_ms": math.inf}, "hold_ms"),
    "hold 0": (Key.Q, {"hold_ms": 0.0}, "hold_ms"),
    "hold below 0": (Key.Q, {"hold_ms": -100.0}, "hold_ms"),
    "hold that is 0 on the wire": (Key.Q, {"hold_ms": 0.04}, "hold_ms"),
    "hold over the per-step limit": (Key.Q, {"hold_ms": 6553.6}, "hold_ms"),
    "hold whose wire value overflows": (Key.Q, {"hold_ms": 1e308}, "hold_ms"),
    "hold over the limit with an arrow": (Key.Q, {"hold_with": Key.LEFT, "hold_ms": 6553.6}, "hold_ms"),
}


@pytest.mark.parametrize("case", NOT_A_CAST)
def test_cast_refuses_without_drawing(case):
    key, kwargs, words = NOT_A_CAST[case]
    m = StubModel()
    r = cast(m, key, **kwargs)
    assert not is_successful(r)
    assert r.failure().startswith("cast: ") and words in r.failure()
    assert m.draws == 0


def test_casts_validate_for_1000_seeds():
    for seed in SEEDS:
        m = TimingModel(np.random.default_rng(seed))
        p = cast(m, Key.Q, hold_with=[None, *ALL_KEYS[:4]][seed % 5]).unwrap()
        assert_plan_ok(p)
        assert m.draws == len(p.samples)
        assert [s.index for s in p.samples] == list(range(len(p.samples)))


# ---------------------------------------------------------------- switch_window


@pytest.mark.parametrize("n", [1, 3, 7])
def test_switch_window_holds_alt_around_n_tabs(n):
    p = switch_window(StubModel(chord_offset=25.0, hold=100.0, gap=300.0, release_lag=12.5), n).unwrap()
    assert p.name == "switch_window"
    assert masks(p) == [Key.ALT, *[Key.ALT | Key.TAB, Key.ALT] * n, Key(0)]
    assert deltas(p) == [0, 250, 1000, *[2000, 1000] * (n - 1), 125]
    assert_plan_ok(p)


def test_switch_window_logs_its_samples_in_draw_order():
    m = StubModel(start_draws=5, chord_offset=25.0, hold=[100.0, 110.0, 120.0], gap=[300.0, 310.0], release_lag=12.5)
    p = switch_window(m, 3).unwrap()
    assert [(s.type, s.ms, s.index, s.step_from, s.step_to) for s in p.samples] == [
        (TimingType.CHORD_OFFSET, 25.0, 5, 0, 1),
        (TimingType.HOLD, 100.0, 6, 1, 2),
        (TimingType.GAP, 300.0, 7, 1, 3),
        (TimingType.HOLD, 110.0, 8, 3, 4),
        (TimingType.GAP, 310.0, 9, 3, 5),
        (TimingType.HOLD, 120.0, 10, 5, 6),
        (TimingType.RELEASE_LAG, 12.5, 11, 6, 7),
    ]
    assert m.draws == 12
    assert_plan_ok(p)


def test_switch_window_lifts_a_tab_15_ms_before_the_next_one():
    p = switch_window(StubModel(hold=[200.0, 90.0], gap=170.0, chord_offset=25.0, release_lag=0.0), 2).unwrap()
    assert deltas(p) == [0, 250, 1550, 150, 900, 0]
    assert masks(p) == [Key.ALT, Key.ALT | Key.TAB, Key.ALT, Key.ALT | Key.TAB, Key.ALT, Key(0)]
    assert [s.type for s in p.samples] == [TimingType.CHORD_OFFSET, TimingType.HOLD_CLIPPED, TimingType.GAP,
                                           TimingType.HOLD, TimingType.RELEASE_LAG]
    assert_plan_ok(p)


@pytest.mark.parametrize("n", [-1, 0, 8])
def test_switch_window_refuses_a_count_outside_1_to_7_without_drawing(n):
    m = StubModel()
    r = switch_window(m, n)
    assert not is_successful(r)
    assert "1 to 7" in r.failure() and str(n) in r.failure()
    assert m.draws == 0


@pytest.mark.parametrize("model", [
    dict(chord_offset=8.0, hold=250.0, gap=60.0, release_lag=0.0),  # most overlap
    dict(chord_offset=100.0, hold=250.0, gap=1000.0, release_lag=60.0),  # longest: 6.41 s
], ids=["most_overlap", "longest"])
def test_seven_tabs_at_the_ends_of_every_draw_are_a_valid_schedule(model):
    p = switch_window(StubModel(**model), 7).unwrap()
    assert len(p.steps) == 16
    assert_plan_ok(p)


def test_switch_windows_validate_for_2000_seeds():
    clipped = 0
    for seed in range(2000):
        n = seed % 7 + 1
        m = TimingModel(np.random.default_rng(seed))
        p = switch_window(m, n).unwrap()
        assert_plan_ok(p)  # with the 10 s limit
        moves = [(key, down) for _, key, down in transitions(p.steps)]
        assert moves == [(Key.ALT, True), *[(Key.TAB, True), (Key.TAB, False)] * n, (Key.ALT, False)]
        assert m.draws == len(p.samples)
        assert [s.index for s in p.samples] == list(range(len(p.samples)))
        clipped += sum(s.type is TimingType.HOLD_CLIPPED for s in p.samples)
    assert clipped > 0


def test_realism_reads_a_cast_and_a_window_switch(tmp_path):
    # As for the older actions (test_realism.py): key events delivered exactly as the schedule asks must match every
    # interval the timing layer chose, so a soak or a probe with these actions can be judged.
    m = TimingModel(np.random.default_rng(3))
    plans = []
    for i in range(70):
        plans += [cast(m, Key.Q).unwrap(), cast(m, Key.N1, hold_with=ALL_KEYS[i % 4]).unwrap(),
                  cast(m, Key.F1, hold_with=Key.LEFT, hold_ms=300.0).unwrap(), switch_window(m, i % 7 + 1).unwrap()]
    rows = [plan_row(i + 1, p) for i, p in enumerate(plans)]
    delivered = match_delivery(load_run(write_run(tmp_path, rows, [e for r in rows for e in events_for(r)])))

    pairs = realism.pair_samples(delivered)
    assert len(pairs) == sum(s.type is not TimingType.RELEASE_LAG for p in plans for s in p.samples)
    assert {p.type for p in pairs} == {TimingType.HOLD, TimingType.HOLD_CLIPPED, TimingType.CHORD_OFFSET, TimingType.GAP}
    assert all(p.measured_ms == pytest.approx(p.reference_ms, abs=0.051) for p in pairs)  # 0.05: the wire's rounding
    chords = realism.chord_orders(delivered)
    assert len(chords) == 210 and not any(c.violation for c in chords)
