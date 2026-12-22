"""EXP: whether the printed points can be believed, and the gain between two readings (B1a spec 2.4, 2.5)."""
from __future__ import annotations

from dataclasses import dataclass

from src.screen.types import ExpReading

BAR_AGREES = 0.005          # percentage and bar at most this far apart
SIZE_AGREES = 0.02          # number / percentage at most this far from the last accepted one, as a part of it
SMALL_PERCENT = 0.01        # below 1 % the two decimals say too little about the size of the level


@dataclass(frozen=True)
class LevelSize:
    """The size of a level (points / fraction) as the last accepted reading gave it."""

    points: float
    level: int | None        # the level it was read on


def accept_points(points: int, percent: float, bar_low: float, bar_high: float, level: int | None,
                  last: LevelSize | None) -> tuple[bool, LevelSize | None]:
    """Whether the printed number is believed, and the size to compare the next one with. `percent` is the printed
    percentage as a fraction; the bar lies from `bar_low` to `bar_high` (a bar with nothing filled says only "at most").
    A size off by more than 2 % is a misread digit, unless the level changed: the next level needs more."""
    if percent >= 1 or points == 0 and percent >= SMALL_PERCENT:
        return False, last
    if not bar_low - BAR_AGREES <= percent <= bar_high + BAR_AGREES:
        return False, last
    if percent < SMALL_PERCENT:
        return True, last
    size = points / percent
    changed = last is not None and level is not None and last.level is not None and level != last.level
    if last is None or changed or abs(size - last.points) <= SIZE_AGREES * last.points:
        return True, LevelSize(size, level if level is not None or last is None else last.level)
    return False, last


def exp_gain(before: ExpReading, after: ExpReading) -> int | None:
    """Points gained. Same level: the difference, 0 when it is negative. One level up: the rest of the old level (its
    size is points / fraction) plus the points on the new one. None: any other change of level, or something not
    readable."""
    if before.level is None or after.level is None or before.points is None or after.points is None:
        return None
    if after.level == before.level:
        return max(0, after.points - before.points)
    if after.level == before.level + 1 and before.fraction:
        return round(before.points / before.fraction) - before.points + after.points
    return None
