"""Virtual time with events, for the farm simulator (DES-B2b 2.8).

Everything of a simulated run happens on route-run. What another thread does in a real run (the pictures, the beats, a
line of the script) is an event of this clock: `advance` calls it at its time and on the caller's thread, so one seed gives
the same run every time.
"""

import heapq
import itertools
from collections.abc import Callable

from src.route.sim.link import SimClock

Event = Callable[[], None]


class FarmClock(SimClock):
    """`SimClock` that calls the events that fall due while it is moved on, in order of their time; two at one time in
    the order in which they were set. An event may set and cancel events, but not move the clock."""

    def __init__(self, start_ns: int = 1_000_000_000) -> None:
        super().__init__(start_ns)
        self._due: list[tuple[int, int, int | None, Event]] = []  # a heap: time, number, period, function
        self._numbers = itertools.count()
        self._in_event = False

    def at(self, t_ns: int, fn: Event) -> None:
        """Once, at `t_ns`; a time that is over means the next time the clock is moved."""
        self._set(t_ns, None, fn)

    def every(self, period_ns: int, fn: Event) -> None:
        """Again and again, the first time one period from now."""
        if period_ns <= 0:
            raise ValueError(f"a period must be above 0, got {period_ns} ns")  # time would stand still
        self._set(self.now_ns() + period_ns, period_ns, fn)

    def cancel(self, fn: Event) -> None:
        """`fn` is not called again; nothing happens when it was not going to be."""
        self._due = [event for event in self._due if event[3] != fn]
        heapq.heapify(self._due)

    def next_ns(self) -> int | None:
        """The time of the next event."""
        return self._due[0][0] if self._due else None

    def advance(self, ns: int) -> None:
        if self._in_event:
            raise RuntimeError("an event may not move the clock")  # its time would run inside the time that is running
        target = self.now_ns() + int(ns)
        while self._due and self._due[0][0] <= target:
            t_ns, _, period, fn = heapq.heappop(self._due)
            if period is not None:  # before the call, so that `fn` can cancel itself
                self._set(t_ns + period, period, fn)
            super().advance(max(0, t_ns - self.now_ns()))
            self._in_event = True
            try:
                fn()
            finally:
                self._in_event = False
        super().advance(target - self.now_ns())

    def _set(self, t_ns: int, period: int | None, fn: Event) -> None:
        heapq.heappush(self._due, (t_ns, next(self._numbers), period, fn))
