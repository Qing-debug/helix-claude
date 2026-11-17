"""The presence tracker (Feature D plan Task 4): the 2-second rule.

Pure: no thread, no clock of its own, no key. The watcher feeds it the time of each new minimap frame (ns) and the dots on
it that count (`dots.counted`, already filtered: the tracker never looks at a dot's class, so a change to `dots.COUNTED`
needs no change here), and it answers with a "joined" or "left" event, or None.

The rules (spec "The 2-second rule (pd192-2) and Start (pd192-3)"):
- Presence starts at the first frame with a dot and lasts while frames with a dot are at most `gap_s` apart (a dot behind
  an NPC icon or under the own dot for a moment does not restart the count); "joined" fires once when it has lasted
  `join_s`. A player already there at the first frame fed counts the same as a new arrival (pd192-3).
- While present, "left" fires once when frames without a dot have spanned `leave_s` ("2.0 s of new frames have had no
  player": a frame with a dot restarts that span). After "left", the next presence is a new "joined".
- Only fed frames count. A gap of more than `gap_s` between two fed frames (no new frame: the minimap lost, a map change)
  counts as neither presence nor absence: it ends a presence stretch that has not fired "joined", or an absence stretch
  that has not fired "left", and the next stretch counts from its own first frame. It does not end a presence that has
  fired "joined".
- A feed whose time is earlier than the last one taken is ignored.

Where the plan is silent:
- A feed at the same time as the last one taken is not "backwards" and is taken.
- Times are compared in whole ns: `join_s`, `leave_s` and `gap_s` are turned into ns once, when the tracker is made.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from src.watch.dots import Dot

JOIN_S = 2.0  # Hong, pd192-2: a dot counts after "2 seconds"
LEAVE_S = 2.0  # agent's value, the same 2 s (spec "The 2-second rule")
GAP_S = 0.5  # agent's value (spec "The 2-second rule")

_NS_PER_S = 1_000_000_000


@dataclass(frozen=True)
class PresenceEvent:
    """What the tracker reports: "joined" with the counted dots of the frame that fired it, or "left" with none."""
    kind: Literal["joined", "left"]
    t_ns: int
    dots: tuple[Dot, ...]


class Presence:
    """The 2-second rule over the frames fed to it (module docstring)."""

    def __init__(self, join_s: float = JOIN_S, leave_s: float = LEAVE_S, gap_s: float = GAP_S) -> None:
        self._join_ns = round(join_s * _NS_PER_S)
        self._leave_ns = round(leave_s * _NS_PER_S)
        self._gap_ns = round(gap_s * _NS_PER_S)
        self._present = False
        self._last_ns: int | None = None  # the last feed taken
        self._dots_since_ns: int | None = None  # start of the presence stretch in progress, before "joined"
        self._last_dot_ns: int | None = None  # the last frame of that stretch with a dot
        self._none_since_ns: int | None = None  # start of the absence stretch in progress, while present

    @property
    def present(self) -> bool:
        """True from "joined" until "left"."""
        return self._present

    def feed(self, t_ns: int, dots: Sequence[Dot]) -> PresenceEvent | None:
        """One new frame at `t_ns` with its counted `dots`; the event it fires, if any."""
        if self._last_ns is not None and t_ns < self._last_ns:
            return None
        if self._last_ns is not None and t_ns - self._last_ns > self._gap_ns:
            # No new frame for longer than the gap: it ends the stretch in progress, whichever it is.
            self._dots_since_ns = None
            self._none_since_ns = None
        self._last_ns = t_ns
        if self._present:
            return self._feed_present(t_ns, dots)
        return self._feed_absent(t_ns, dots)

    def _feed_absent(self, t_ns: int, dots: Sequence[Dot]) -> PresenceEvent | None:
        if not dots:
            return None
        if self._dots_since_ns is None or self._last_dot_ns is None or t_ns - self._last_dot_ns > self._gap_ns:
            self._dots_since_ns = t_ns
        self._last_dot_ns = t_ns
        if t_ns - self._dots_since_ns < self._join_ns:
            return None
        self._present = True
        self._dots_since_ns = None
        self._last_dot_ns = None
        self._none_since_ns = None
        return PresenceEvent("joined", t_ns, tuple(dots))

    def _feed_present(self, t_ns: int, dots: Sequence[Dot]) -> PresenceEvent | None:
        if dots:
            self._none_since_ns = None
            return None
        if self._none_since_ns is None:
            self._none_since_ns = t_ns
        if t_ns - self._none_since_ns < self._leave_ns:
            return None
        self._present = False
        self._none_since_ns = None
        return PresenceEvent("left", t_ns, ())
