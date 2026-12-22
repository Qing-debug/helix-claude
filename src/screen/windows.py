"""Windows that lie over the game: the seam between HudWatch and the window finder."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np

from src.screen.types import Box, Overlay


@dataclass(frozen=True)
class WindowLook:
    overlays: tuple[Overlay, ...]     # boxes in screen px, as HudState wants them
    title_active: bool | None
    death_window: bool                # True makes HudState.dead True


class WindowFinder(Protocol):
    """One per HudWatch; called on hud-watch only, except expect."""

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        """Once per picture, in order of t_ns; anchored = HudState.anchor_ok of this picture."""
        ...

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        """Any thread; box in screen px."""
        ...


@dataclass(frozen=True)
class GameCut:
    """The game picture with its title bar; nobody writes into bgr."""

    bgr: np.ndarray                   # a copy, at most 1366 x 799 (768 + title_h; fewer title rows when the window touches the top of the monitor)
    t_ns: int
    origin: tuple[int, int]           # screen px of bgr's top left; screen = origin + cut px
    game_y: int                       # row of bgr where the game picture begins (31, or fewer)
    minimap_box: Box | None           # in cut px
    anchored: bool
