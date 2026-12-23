"""The farming time, the time without EXP and the EXP gained (DES-B2a 2.7). route-run only.

Time counts as farming between two ticks that both say so; to leave a span out (a visit, a hold, the way after a solve),
tick with `farming` False at its start. EXP is gained by the printed number (`exp_gain`); where that cannot be told, the
bar alone says that EXP came, without points.
"""
from typing import TYPE_CHECKING

from src.screen.exp import exp_gain

if TYPE_CHECKING:
    from src.screen.types import ExpReading, HudState

NO_EXP_S = 120.0    # farming this long without EXP ends the run
BAR_ROSE = 0.0015   # 2 px of the bar
BAR_FELL = 0.2      # the bar starts again: a level-up
HOUR_FROM_S = 60.0  # no EXP per hour before this


class ExpClock:
    def __init__(self) -> None:
        self.quiet_s = 0.0               # farming time since EXP last came
        self.farmed_s = 0.0              # farming time since the last rune visit
        self.came = False                # EXP came since the last rune visit
        self.gained: int | None = None   # points; None = the number was never readable
        self._last_ns: int | None = None
        self._farming = False            # what the last tick said
        self._first_ns: int | None = None               # the first tick that was farming
        self._numbers: "ExpReading | None" = None       # the newest reading with level and points
        self._bar: float | None = None                  # the bar to compare with when the number says nothing

    def tick(self, now_ns: int, state: "HudState | None", farming: bool) -> None:
        if self._last_ns is not None:
            passed_s = (now_ns - self._last_ns) / 1e9
            if farming and self._farming:
                self.farmed_s += passed_s
                self.quiet_s += passed_s
            elif not farming and self._first_ns is None:
                self.quiet_s += passed_s  # no move was ever proved: a run that never farms ends too
        if farming and self._first_ns is None:
            self._first_ns, self.quiet_s = now_ns, 0.0
        self._last_ns, self._farming = now_ns, farming
        if state is not None and self._came_with(state.exp_reading):
            self.quiet_s, self.came = 0.0, True

    def visit_ended(self) -> None:
        self.farmed_s, self.came = 0.0, False

    @property
    def exp_per_hour(self) -> float | None:
        """`gained` per hour since the first farming tick, visits and pauses included."""
        if self.gained is None or self._first_ns is None or self._last_ns is None:
            return None
        since_s = (self._last_ns - self._first_ns) / 1e9
        return None if since_s < HOUR_FROM_S else self.gained * 3600 / since_s

    def _came_with(self, new: "ExpReading") -> bool:
        """Takes in a reading; True when it shows EXP that the ones before did not."""
        gain = None
        if new.level is not None and new.points is not None:
            if self._numbers is not None:
                gain = exp_gain(self._numbers, new)
            self._numbers = new
            self.gained = (self.gained or 0) + (gain or 0)
        if gain is not None:
            self._bar = new.fraction
            return gain > 0
        if new.fraction is None:
            return False
        if self._bar is None:
            self._bar = new.fraction
            return False
        if new.fraction - self._bar < BAR_ROSE and self._bar - new.fraction < BAR_FELL:
            return False
        self._bar = new.fraction
        return True
