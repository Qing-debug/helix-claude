"""When the next potion may go out, and when the potions are used up (DES-B2a 2.7): one `DrinkWatch` for HP, one for
MP. route-run only.

A second drink waits for the first one's effect: a picture taken before it, or just after it, still shows the old value.
Three drinks after which the bar did not rise mean that nothing is being drunk: no key, the wrong key, or none left.
"""
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from src.screen.types import HudState

DRINK_EVERY_S = 1.0  # first value (M9)
EFFECT_S = 0.5       # a picture shows a potion's effect this long after it (first value, M9)
RISE = 0.02          # the bar rose by at least this part of itself (first value, M9)
SPENT_AFTER = 3      # drinks without a rise


class DrinkWatch:
    def __init__(self) -> None:
        self._done_ns: int | None = None  # end of the last drink
        self._before = 0.0                # the bar's value when it was decided
        self._without_rise = 0

    def ready(self, now_ns: int, state: "HudState") -> bool:
        if self._done_ns is None:
            return True
        return (now_ns - self._done_ns >= DRINK_EVERY_S * 1e9
                and state.t_ns - self._done_ns >= EFFECT_S * 1e9)

    def see(self, value: float | None, t_ns: int) -> None:
        """A new picture's HP or MP. One taken before the drink ended says nothing about it."""
        if value is not None and self._done_ns is not None and t_ns > self._done_ns and value >= self._before + RISE:
            self._without_rise = 0

    def drank(self, before: float, done_ns: int) -> None:
        """A potion key that went out; `before` is the bar's value at the decision."""
        self._before, self._done_ns = before, done_ns
        self._without_rise += 1

    @property
    def spent(self) -> bool:
        """No further drink: report `SUPPLIES`."""
        return self._without_rise >= SPENT_AFTER
