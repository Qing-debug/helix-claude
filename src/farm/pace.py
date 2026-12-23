"""Extra attacks at the richest stop when a lap is shorter than one refill of the map (DES-B2a 2.5).

A lap is measured from the start of one to the start of the next, so the casts at every stop are in it, and the time of
the extra attacks is taken out again: with it a lap that had extras would get none next, and the number would swing.
"""

WAVE_S = 7.56  # one refill of the map (a community figure)


class Pace:
    def __init__(self, first_attack_s: float) -> None:
        self._attack_s = first_attack_s      # running mean of what one attack takes, from its stimulus to the end of its lock
        self._start_ns: int | None = None    # start of this lap's first leg; None = this lap is not counted
        self._extra_s = 0.0                  # time this lap has spent in extra attacks
        self._base_s: float | None = None    # length of the last counted lap without its extra attacks

    def lap_starts(self, start_ns: int) -> None:
        """At the first record of leg 0 of each lap from 1 on, with its `start_ns`: that also ends the lap before."""
        if self._start_ns is not None:
            self._base_s = (start_ns - self._start_ns) / 1e9 - self._extra_s
        self._start_ns, self._extra_s = start_ns, 0.0

    def spoil(self) -> None:
        """A rune visit, a hold or a lap cut short: this lap says nothing; the last counted one stays."""
        self._start_ns = None

    def attack_took(self, seconds: float, extra: bool) -> None:
        self._attack_s += (seconds - self._attack_s) / 8
        if extra:
            self._extra_s += seconds

    def extra(self) -> int:
        """How many attacks to add at the richest stop now. 0 before the first counted lap."""
        if self._base_s is None or self._base_s >= WAVE_S:
            return 0
        return int((WAVE_S - self._base_s) / self._attack_s)
