"""When the next potion may go out, and when the potions are used up (`src/farm/drinks.py`, DES-B2a 2.7)."""
import pytest

from fakes import NOW, S, seen
from src.farm.drinks import DrinkWatch


def at(seconds: float) -> int:
    return NOW + round(seconds * S)


def test_ready_before_the_first_drink():
    assert DrinkWatch().ready(NOW, seen())


# seconds after the drink's end: the clock and the picture
@pytest.mark.parametrize("now_s, picture_s, ready", [
    pytest.param(1.0, 0.5, True, id="both-limits"),
    pytest.param(0.999, 0.6, False, id="second-not-over"),
    pytest.param(5.0, 0.499, False, id="picture-too-soon"),
    pytest.param(1.2, 0.1, False, id="picture-with-the-old-value"),
    pytest.param(5.0, -2.0, False, id="picture-from-before-the-drink"),
])
def test_ready_after_a_drink(now_s: float, picture_s: float, ready: bool):
    watch = DrinkWatch()
    watch.drank(0.5, NOW)
    assert watch.ready(at(now_s), seen(t_ns=at(picture_s))) is ready


def drink(watch: DrinkWatch, second: float) -> None:
    watch.drank(0.5, at(second))


def test_three_drinks_without_a_rise_use_the_potions_up():
    watch = DrinkWatch()
    for second in (0, 2):
        drink(watch, second)
    assert not watch.spent
    drink(watch, 4)
    assert watch.spent


# what a picture shows after two drinks at 50 %: only a rise by 2 % in a picture taken after the drink starts the count again
@pytest.mark.parametrize("value, picture_s, starts_again", [
    pytest.param(0.52, 2.5, True, id="rise"),
    pytest.param(0.519, 2.5, False, id="too-small"),
    pytest.param(None, 2.5, False, id="unreadable"),
    pytest.param(0.9, 1.9, False, id="picture-from-before-the-drink-ended"),
])
def test_a_rise_starts_the_count_again(value: float | None, picture_s: float, starts_again: bool):
    watch = DrinkWatch()
    for second in (0, 2):
        drink(watch, second)
    watch.see(value, at(picture_s))
    drink(watch, 4)
    assert watch.spent is not starts_again
