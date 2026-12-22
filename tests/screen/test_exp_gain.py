"""`exp_gain` (B1a spec 2.5)."""
from __future__ import annotations

import pytest

from src.screen.exp import exp_gain
from src.screen.types import ExpReading


def reading(level, points, fraction=0.5):
    return ExpReading(level, points, fraction)


def test_exp_gain_on_the_same_level():
    assert exp_gain(reading(53, 87_259), reading(53, 87_900)) == 641
    assert exp_gain(reading(53, 87_259), reading(53, 87_259)) == 0


def test_exp_gain_of_a_fall_is_nothing():
    """A death takes EXP away: the difference is 0, not negative."""
    assert exp_gain(reading(53, 87_259), reading(53, 80_000)) == 0


def test_exp_gain_over_a_level_up():
    """The rest of the old level (its size is points / fraction) and the points on the new one."""
    before = reading(51, 98_602, 0.8235)
    assert exp_gain(before, reading(52, 726, 0.0056)) == round(98_602 / 0.8235) - 98_602 + 726 == 21_859


@pytest.mark.parametrize("after", [reading(53, 1), reading(49, 98_700), reading(50, 1)])
def test_exp_gain_of_two_levels_or_a_fallen_level_is_unknown(after):
    assert exp_gain(reading(51, 98_602, 0.8235), after) is None


@pytest.mark.parametrize("before, after", [
    (reading(None, 100), reading(53, 200)),
    (reading(53, 100), reading(None, 200)),
    (reading(53, None), reading(53, 200)),
    (reading(53, 100), reading(53, None)),
    (reading(53, 100, None), reading(54, 200)),       # the size of the old level cannot be told
    (reading(53, 100, 0.0), reading(54, 200)),
])
def test_exp_gain_with_something_unknown_is_unknown(before, after):
    assert exp_gain(before, after) is None


def test_exp_gain_on_the_same_level_needs_no_fraction():
    assert exp_gain(reading(53, 100, None), reading(53, 200, None)) == 100
