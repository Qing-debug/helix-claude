"""The bad-picture rule (Hong's H152): only bad minimap pictures that come for 10 s in a row stop the run.

A bad picture is a failed position read: no new picture since the last read (STALE, or no picture at all) or a picture
on which the character's dot could not be found (a miss, or two places that look like the dot). A bad stretch is the
time from the last good read, or from the start of the wait, to now, with only bad reads in it; the first good read
ends it. When a stretch reaches `BAD_PICTURE_STOP_S` the caller stops the run with one end line (`BadStretch.end_text`,
H151) and sends no key. Shorter stretches are not counted, noticed or acted on in any other way.

`BadStretch` is the counting only: the caller hands it the clock reading it already took for each read, so it never
reads a clock and never logs. The walker uses it (`WalkerConfig.bad_picture`), and the rune approach is to use the same
rule (plan BADPIC235, rows R1 and R2). Standard library only: the bottom layer of contract f.
"""

BAD_PICTURE_STOP_S = 10.0  # H152: the length of a bad stretch that stops the run
MINIMAP_PROBLEM_PREFIX = "minimap problem:"  # the start of every bad-picture line, so a reader can pick them out

_NS_PER_S = 1_000_000_000


class BadStretch:
    """The current stretch of bad reads, by kind. `restart(t_ns)` starts a new one at `t_ns` (a new wait); `good(t_ns)`
    ends it; `bad(t_ns, stale)` adds the time since the previous read (or restart) to the stretch, to the stale kind
    (no new picture) or to the missed kind (the dot not found), and returns True once the stretch has reached
    `stop_s`. A bad read with no earlier read or restart adds nothing: it starts the count."""

    def __init__(self, stop_s: float = BAD_PICTURE_STOP_S) -> None:
        self.stop_s = stop_s
        self._stop_ns = round(stop_s * _NS_PER_S)
        self._last_ns: int | None = None
        self.stale_ns = 0   # time in this stretch that the picture did not update
        self.missed_ns = 0  # time in this stretch that the dot could not be found on it

    def restart(self, t_ns: int) -> None:
        self._last_ns = t_ns
        self.stale_ns = self.missed_ns = 0

    def good(self, t_ns: int) -> None:
        self.restart(t_ns)

    def bad(self, t_ns: int, stale: bool) -> bool:
        since = 0 if self._last_ns is None else t_ns - self._last_ns
        self._last_ns = t_ns
        if stale:
            self.stale_ns += since
        else:
            self.missed_ns += since
        return self.stale_ns + self.missed_ns >= self._stop_ns

    def end_text(self, where: str) -> str:
        """The end line in plain words (H151): what was wrong, for how long, where, and that the run stops. `where` is
        the clause after "while the bot", for example "was walking to (58, 60) on the minimap"."""
        parts = []
        if self.stale_ns:
            parts.append(f"it stopped updating for {self.stale_ns / _NS_PER_S:.1f} s")
        if self.missed_ns:
            parts.append(f"the character's dot could not be found on it for {self.missed_ns / _NS_PER_S:.1f} s")
        return (f"{MINIMAP_PROBLEM_PREFIX} the minimap picture was bad for {self.stop_s:g} s in a row while the bot "
                f"{where} ({' and '.join(parts)}); the run stops here, and no key was sent while the picture was bad. "
                "Check that the game is shown on the captured monitor (the second monitor, not the main display) "
                "with its minimap open")
