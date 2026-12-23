"""The farming time, the time without EXP and the EXP gained (`src/farm/exp_clock.py`, DES-B2a 2.7)."""
import pytest

from fakes import S, seen
from src.farm.exp_clock import ExpClock

UNREADABLE = seen(level=None, exp_points=None, exp=None)


def at(clock: ExpClock, second: float, farming: bool = True, **read) -> ExpClock:
    clock.tick(round(second * S), seen(**read), farming)
    return clock


def bar(clock: ExpClock, second: float, fraction: float) -> ExpClock:
    """A picture whose number cannot be read."""
    return at(clock, second, level=None, exp_points=None, exp=fraction)


def test_points_are_gains_also_over_a_level():
    clock = at(ExpClock(), 0, level=50, exp_points=1000, exp=0.5)
    assert (clock.gained, clock.came) == (0, False)
    at(clock, 10, level=50, exp_points=1000, exp=0.5)
    assert (clock.quiet_s, clock.came) == (10, False)
    at(clock, 11, level=50, exp_points=1800, exp=0.9)
    assert (clock.gained, clock.came, clock.quiet_s) == (800, True, 0)
    at(clock, 12, level=51, exp_points=100, exp=0.04)  # the level was 2,000: 200 were left of it
    assert (clock.gained, clock.quiet_s) == (1100, 0)


def test_what_cannot_be_read_is_no_gain():
    clock = ExpClock()
    for second in (0, 60, 121):
        clock.tick(second * S, UNREADABLE, True)
    assert (clock.quiet_s, clock.farmed_s, clock.came, clock.gained, clock.exp_per_hour) == (121, 121, False, None, None)


# the bar alone: what it showed one after the other, and whether the last picture brought EXP
@pytest.mark.parametrize("shown, came", [
    pytest.param((0.5, 0.5014), False, id="rose-too-little"),
    pytest.param((0.5, 0.5016), True, id="rose-2-px"),
    pytest.param((0.5, 0.5008, 0.5016), True, id="rose-2-px-in-two-steps"),
    pytest.param((0.9, 0.71), False, id="fell-too-little"),
    pytest.param((0.9, 0.69), True, id="level-up"),
])
def test_the_bar_alone(shown: tuple[float, ...], came: bool):
    clock = ExpClock()
    for second, fraction in enumerate(shown):
        bar(clock, second, fraction)
    assert (clock.came, clock.quiet_s == 0, clock.gained) == (came, came, None)


def test_a_bar_read_after_numbers_is_compared_with_the_newest():
    clock = at(ExpClock(), 0, level=50, exp_points=1000, exp=0.5)
    at(clock, 1, level=50, exp_points=1200, exp=0.6)
    bar(clock, 2, 0.6)
    assert clock.quiet_s == 1  # the number's gain at second 1; the bar has not moved since


def test_time_that_is_not_farming_is_left_out():
    clock = ExpClock()
    for second, farming in ((0, True), (10, True), (20, False), (80, True), (90, True)):
        at(clock, second, farming)
    assert (clock.farmed_s, clock.quiet_s) == (20, 20)


def test_a_run_that_never_farms_still_counts_the_time_without_exp():
    clock = at(ExpClock(), 0, False)
    at(clock, 121, False)
    assert (clock.quiet_s, clock.farmed_s) == (121, 0)
    at(clock, 122)  # it starts to farm: from here on, farming time only
    assert clock.quiet_s == 0


def test_a_visit_starts_farmed_and_came_again():
    clock = at(ExpClock(), 0, level=50, exp_points=1000, exp=0.5)
    at(clock, 10, level=50, exp_points=1100, exp=0.55)
    at(clock, 15, level=50, exp_points=1100, exp=0.55)
    clock.visit_ended()
    assert (clock.farmed_s, clock.came, clock.quiet_s, clock.gained) == (0, False, 5, 100)


def test_exp_per_hour_counts_all_the_time_since_the_first_farming():
    clock = at(ExpClock(), 30, level=50, exp_points=1000, exp=0.5)
    at(clock, 89.9, level=50, exp_points=2000, exp=0.6)
    assert clock.exp_per_hour is None  # nothing in the first 60 s
    at(clock, 90, level=50, exp_points=2000, exp=0.6)
    assert clock.exp_per_hour == 60_000
    at(clock, 3630, False, level=50, exp_points=2000, exp=0.6)  # an hour, pauses inside
    assert clock.exp_per_hour == 1000
