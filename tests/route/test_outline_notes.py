"""`outline_notes.fill_numbers`: the outline is filled with the run's own reach and level rule."""
import pytest

from src.classes.classes import Kanna
from src.controller.outline import Reach, RowRule
from src.route.outline_notes import fill_numbers
from src.route.params import MovementParams


@pytest.mark.parametrize("numbers,reach,rule", [
    ({}, Reach(23, 23), RowRule()),  # None: the class's vertical number both ways
    ({"up_reach_px": 30, "down_teleport_px": 12}, Reach(30, 12), RowRule()),
    ({"up_reach_px": 0, "down_teleport_px": 0}, Reach(0, 0), RowRule()),  # 0 is a number, not "the class's"
    ({"slope_max_dy_px": 4, "slope_max_grade": 0.25}, Reach(23, 23), RowRule(slope_px=4, slope_grade=0.25)),
])
def test_the_fill_gets_the_runs_numbers(numbers, reach, rule):
    assert fill_numbers(MovementParams(**numbers), Kanna()) == (reach, rule)
