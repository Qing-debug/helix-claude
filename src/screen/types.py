"""Values that the screen readers share. Imports nothing of ours, because src.vision imports this module."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

import numpy as np

Box = tuple[int, int, int, int]       # x1, y1, x2, y2; x2 and y2 exclusive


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
