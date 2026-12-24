"""Values that the screen readers share. Imports nothing of ours, because src.vision imports this module."""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal

import numpy as np

Box = tuple[int, int, int, int]       # x1, y1, x2, y2; x2 and y2 exclusive

SCREEN_PERIOD_S: float | None = 0.2   # seconds between two whole-monitor pictures; None = off. On since M4 passed (keys no later, C4): run m4-d, 2026-12-24


@dataclass(frozen=True)
class ScreenFrame:
    bgr: np.ndarray                   # BGR, the whole captured monitor; nobody writes into it after it was published
    t_ns: int                         # the stamp Windows gave the picture
    minimap_box: Box | None           # where the minimap lies in bgr; None = the search did not find it


@dataclass(frozen=True)
class Overlay:
    box: Box                          # screen px
    first_seen_ns: int                # t_ns of the first picture that shows it; it is listed from the second one on, and a fade-in does not start it again
    kind: Literal["unknown", "death", "rune_panel", "known"]
    name: str                         # "known": the entry of the known-windows file; "unknown": "lie_detector" when its title was found, "whisper" for a whisper line (O20); else ""


@dataclass(frozen=True)
class ExpReading:
    """What `exp_gain` compares; made from a `HudState` or from a `HudRecord`."""

    level: int | None
    points: int | None
    fraction: float | None


@dataclass(frozen=True)
class HudState:
    """What one picture's HUD says. None = not known, never "fine"."""

    t_ns: int                         # t_ns of the ScreenFrame it was read from
    minimap_seen: bool                # the minimap was found in this picture
    hud_seen: bool                    # the bars are where the minimap (or its last known place) says they must be
    game_box: Box | None              # the game picture; the last known one while the minimap is covered; None = never found yet
    title_active: bool | None         # the title bar looks active (O4)
    hp: float | None                  # the bars: 0 to 1
    mp: float | None
    exp: float | None
    level: int | None
    exp_points: int | None            # only when number, percentage and bar agree
    dead: bool | None                 # HP 0 or the death window
    overlays: tuple[Overlay, ...]
    summons: Mapping[str, float | None]     # KitSkill.id of a kit row with gauge = True -> time left on it; empty in P1

    @property
    def anchor_ok(self) -> bool:
        """The game is visible and uncovered."""
        return self.minimap_seen and self.hud_seen

    @property
    def exp_reading(self) -> ExpReading:
        return ExpReading(self.level, self.exp_points, self.exp)
