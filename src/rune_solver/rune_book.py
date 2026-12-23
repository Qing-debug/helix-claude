"""Which sighting of the watch is the same rune (design DES-B5b 2.2, unit V1). Pure: no thread, capture or key.

`RuneWatch` gives a new number after a few looks without the icon, or for a new place. A rune that was wrongly judged
solved and comes back, or one that another player's dot hid for some seconds, is still the same rune: with a new number
its age, its visits and its failed answers would start again, and the policy's late rule would never be reached. So the
book takes a new number at a known place, soon enough after the last sight of it, for the rune it knows.

One `RuneBook` per run, on the `route-run` thread only (no lock). One entry per rune, about four an hour.
"""
from dataclasses import dataclass
from typing import TYPE_CHECKING

from src.rune_solver.attempt_log import AttemptOutcome

if TYPE_CHECKING:
    from src.rune_solver.watch import RuneSighting

SAME_RUNE_PX = 4  # on each axis; RuneWatch's moved_px and RuneParams.outcome_spot_px are the same
SAME_RUNE_S = 600.0  # below the 15 minutes the game needs for the next rune after a solve
_NS_PER_S = 1_000_000_000

_Answer = tuple[tuple[str, ...], tuple[str, ...]]  # (read, pressed), written out: trip.py imports this module


@dataclass
class RuneEntry:
    rune: int  # the first watch number of this rune
    pos: tuple[int, int]  # minimap px, at the newest sighting
    first_seen_ns: int
    last_seen_ns: int
    failed: frozenset[_Answer] = frozenset()
    solved: tuple[_Answer | None, int] | None = None  # answer and end_ns of the newest round judged SOLVED
    visits: int = 0
    tries: int = 0
    last_visit_end_ns: int | None = None
    last_outcome: AttemptOutcome | None = None


class RuneBook:
    def __init__(self) -> None:
        self._by_number: dict[int, RuneEntry] = {}  # watch number -> its rune
        self._entries: list[RuneEntry] = []  # oldest first

    def see(self, s: "RuneSighting") -> RuneEntry:
        """The entry of the rune `s` shows, with its place and last sight brought up to `s`."""
        entry = self._by_number.get(s.rune)
        if entry is None:
            # Every entry is looked at, so a false sighting elsewhere does not cut a rune in two.
            entry = next((e for e in reversed(self._entries) if self._same_rune(e, s)), None)
            if entry is None:
                entry = RuneEntry(s.rune, s.pos, s.first_seen_ns, s.last_seen_ns)
                self._entries.append(entry)
            self._by_number[s.rune] = entry
        entry.pos = s.pos
        entry.last_seen_ns = max(entry.last_seen_ns, s.last_seen_ns)
        if entry.solved is not None:
            answer, end_ns = entry.solved
            if s.last_seen_ns > end_ns:  # seen again after the round that said solved: the answer was wrong
                if answer is not None:  # None: the arrows were cut off, so no answer is known to be wrong
                    entry.failed |= {answer}
                entry.solved = None
        return entry

    @staticmethod
    def _same_rune(entry: RuneEntry, s: "RuneSighting") -> bool:
        return (abs(s.pos[0] - entry.pos[0]) <= SAME_RUNE_PX and abs(s.pos[1] - entry.pos[1]) <= SAME_RUNE_PX
                and s.first_seen_ns - entry.last_seen_ns < SAME_RUNE_S * _NS_PER_S)
