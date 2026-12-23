"""What a farm wants from the rune solver (full-bot system design §4.11, DES-B5a S1).

A module of its own because `solve.py` and `trip.py` need the type and `run.py`, which gives it to the farm, imports
them. The solver imports nothing of the farm: without hooks it behaves as before.
"""

from collections.abc import Callable
from dataclasses import dataclass

from src.input.protocol import Key


@dataclass(frozen=True)
class RuneHooks:
    """The farm's wishes, filled by the farm's session extras. Every call comes from the walk's thread (`route-run`). A
    hook that raises ends the run (DES-B5a 2.4)."""

    interact_key: Key  # opens the rune's panel
    may_press: Callable[[int], bool]  # after_ns: True = the key may go out now, judged on pictures newer than after_ns;
    #   it may take 1 s
    panel_seen: Callable[[tuple[int, int, int, int], int], None]  # box, until_ns: the panel model's box in screen px,
    #   on the first box and again when it changes, and how long the window there counts as the rune panel. Must return
    #   at once: the time to the burst counts
    idle: Callable[[bool], None]  # before_interact: the farm may drink or wait, never cast, attack or move
    #   her; back early when the run ends
