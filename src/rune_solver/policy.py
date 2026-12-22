"""When a rune is visited in a farm run (design DES-B5b 2.1, unit V1). Pure: no thread, capture or key, and it
imports only `attempt_log` and the standard library, so the engine and the GUI can use these types.

The engine asks `RunePolicy.decide(view, farm)` at every turn between two legs. A visit is one stay at the rune with a
limit (`VisitLimit`). Until `rune_end_min` minutes after the first sighting, one visit follows the other with
`laps_between` laps of farming between them. After that the engine first farms `quiet_s` seconds without a visit: if no
EXP came in them the run ends (`END`), else the sighting is doubtful (a real rune leaves no EXP by then) and the rune
is visited every `late_every_s` seconds. A rune with no visit yet is always visited first, however old it is.

The field names of `RunePolicy` are the names a profile may use under `rune`.
"""
import math
from dataclasses import dataclass, fields
from enum import Enum

from src.rune_solver.attempt_log import AttemptOutcome

_NS_PER_S = 1_000_000_000
_LEAST = {"max_tries": 1, "visit_s": 1.0, "laps_between": 0, "rune_end_min": 1.0, "quiet_s": 1.0,
          "late_every_s": 0.0, "after_rune_wait_s": 0.0}


@dataclass(frozen=True)
class VisitLimit:
    max_tries: int = 4
    max_s: float = 120.0


@dataclass(frozen=True)
class RuneView:
    """The newest rune seen in this run, as `RuneRunExtras.view` gives it."""

    rune: int | None  # RuneEntry.rune; None = no rune seen in this run
    present: bool  # seen now, and at least twice at this place
    first_seen_ns: int | None
    visits: int
    tries: int
    last_visit_end_ns: int | None
    last_outcome: AttemptOutcome | None


@dataclass(frozen=True)
class FarmFacts:
    """What the engine knows of the farming, filled for each question."""

    now_ns: int
    laps_since_visit: int  # laps finished since the last visit ended; without a visit: since the rune was seen
    farmed_s: float  # seconds of farming since the last visit ended
    exp_came: bool  # EXP was gained in those seconds; unreadable EXP counts as none


class RuneStep(Enum):
    FARM = "farm"
    GO = "go"
    END = "end"  # the engine ends the run: the rune was not solved


@dataclass(frozen=True)
class RunePolicy:
    """Raises TypeError for a wrong field name and ValueError, naming the field, for a wrong value."""

    max_tries: int = 4
    visit_s: float = 120.0
    laps_between: int = 1
    rune_end_min: float = 20.0
    quiet_s: float = 120.0
    late_every_s: float = 300.0
    after_rune_wait_s: float = 7.0  # the wait at stop 1 after a solve; 0 = carry on at once, without the walk

    def __post_init__(self) -> None:
        for f in fields(self):
            v = getattr(self, f.name)
            whole = isinstance(f.default, int)
            # A float field also takes an int: a profile is JSON, which has `7`.
            if (isinstance(v, bool) or not isinstance(v, int if whole else (int, float)) or not math.isfinite(v)
                    or v < _LEAST[f.name]):
                kind = "a whole number" if whole else "a number"
                raise ValueError(f"rune.{f.name} must be {kind} of at least {_LEAST[f.name]:g}, got {v!r}")

    def decide(self, view: RuneView, farm: FarmFacts) -> RuneStep:
        if view.rune is None or view.first_seen_ns is None or not view.present:
            return RuneStep.FARM
        if view.visits == 0 or view.last_visit_end_ns is None:
            return RuneStep.GO
        if farm.now_ns - view.first_seen_ns < self.rune_end_min * 60 * _NS_PER_S:
            return RuneStep.GO if farm.laps_since_visit >= self.laps_between else RuneStep.FARM
        if farm.farmed_s < self.quiet_s:
            return RuneStep.FARM
        if not farm.exp_came:
            return RuneStep.END
        due = farm.now_ns - view.last_visit_end_ns >= self.late_every_s * _NS_PER_S
        return RuneStep.GO if due else RuneStep.FARM

    def limit(self) -> VisitLimit:
        return VisitLimit(self.max_tries, self.visit_s)
