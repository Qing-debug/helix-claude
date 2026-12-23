"""The mode of a farm run and the snapshot for its status line (design 4.11, DES-B2a 2.10).

Made on route-run. `extras.py` and `session.py` re-export both names, so that the engine does not import them back.
"""
from dataclasses import dataclass
from enum import Enum

from src.rune_solver.policy import RuneView


class Mode(Enum):
    FARM = "farm"
    RUNE = "rune"   # a rune visit, and `idle` and `before_key`: only the hold and the potions act


@dataclass(frozen=True)
class FarmStatus:
    """What the status line shows. None = not known, never "fine"."""

    t_ns: int
    mode: Mode
    lap: int
    hp: float | None
    mp: float | None
    level: int | None
    exp_gained: int | None
    exp_per_hour: float | None  # `exp_gained` per hour since the first farm action; None in the first 60 s
    casts: int                  # keep-up skills and attacks
    drinks: int
    runes_solved: int
    rune: RuneView              # without a rune object: RuneView(None, False, None, 0, 0, None, None)
