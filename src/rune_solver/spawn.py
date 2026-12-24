"""Rune locator on the minimap (contract R8, task C13 matcher part): is a rune showing, and where.

`RuneLocator` finds the rune icon on the shared minimap frame and reports its centre in minimap pixels (top-left
origin), the way `src/route/character.py`'s `CharacterLocator` finds the character. The technique is the same and is
copied for the whole icon: greyscale, masked `cv2.TM_CCOEFF_NORMED`, non-finite scores and scores above `1 + 1e-3`
scrubbed to -1. The shared frame is RGB, so the frame is greyed with `COLOR_RGB2GRAY` and the template with `COLOR_BGR2GRAY` on the BGR image `cv2.imread` returns.

Differences from the character locator:
  * No rune is the normal case, so it is `Success(None)` from `locate` and `Success(())` from `locate_all`; a
    `Failure` means only a bad frame (`_frame_problem`, the checks and texts of `character.py:102-110`) or, from
    `from_files`, an icon that cannot be read or used.
  * More than one rune can show, so `locate_all` returns up to `max_matches` matches, strongest first: take the best
    score at or above `min_score`, record it, scrub the square of side `2 * max(icon_w, icon_h) + 1` around it (in
    top-left score coordinates), repeat. There is no ambiguity check: the watch (C14) decides what two matches mean.
  * The score is made on grey pictures, so it judges the shape only. With a `colour`, a match also needs
    `MIN_COLOUR_PX` pixels within `COLOUR_TOL` levels per channel of it in the icon-sized window at the match; a place
    that fails is scrubbed like a match, is not returned and does not count.

An icon that the picture's edge cuts (RUNE-EDGE; a rune on a platform at the top of the map) can't pass that match. So
when it finds nothing, `_find_cut` compares colours at the places where an edge cuts the icon, with `character.py`'s
`cuts_for` and `cuts_that_fit`: the game draws the icon opaque but for its light ring, so every visible masked pixel must
be within `CUT_TOL` of the icon (but one, `CUT_SPARE`), and at least `MIN_CUT_PX` of them, a purple one too, must be
visible. (A purple dot with the outline that all markers share fits in a corner with 5 visible pixels, never with 6.) That
allows a cut of up to 8 of the 11 rows at the top: the centre is then up to 3 px above the picture. A cut icon with more
than that one pixel covered is not found.

The locator keeps no mutable state: `__init__` stores read-only arrays and every call works on locals, so the watch
thread and the trip thread can call one locator at the same time (R8).

`MIN_SCORE` is 0.75 (DES-B5a 2.3): between the best wrong match measured (0.67, with no purple pixel) and the real
icon with the character's dot 7.5 px beside it (0.90). `ICON_RGB` is the purple of the real icon's fill: the real icon
showed at least 18 of its 25 purple pixels wherever it scored `MIN_SCORE`, the best wrong matches none. `RUNE_ICON`
and `RUNE_MASK` are the real icon C12's `cut` wrote (`assets/rune/`), resolved from this file's location so they work
from any working directory.
"""

from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from returns.result import Failure, Result, Success

from src.route.character import cuts_for, cuts_that_fit

_REPO = Path(__file__).resolve().parent.parent.parent
RUNE_ICON = _REPO / "assets" / "rune" / "rune.png"
RUNE_MASK = _REPO / "assets" / "rune" / "rune_mask.png"
MIN_SCORE: float = 0.75
ICON_RGB: tuple[int, int, int] = (221, 102, 255)
COLOUR_TOL = 40      # levels per channel
MIN_COLOUR_PX = 12   # of the icon's 25 purple pixels
CUT_TOL = 50         # as COLOUR_TOL, for a cut icon: its light ring lets the map through, over white 48 levels off the file
MIN_CUT_PX = 8       # of the icon's 55 masked pixels, one of them purple, when the picture's edge cuts it
CUT_SPARE = 1 / 32   # of the visible pixels of a cut icon: one of 32 or more may be covered (her dot 9 px to the right does it)

# Masked correlation divides by the energy of the image patch; on flat patches that gives nan or inf. Those are not
# scores, so they become _SCRUBBED. A perfect match can come out a rounding error above 1 (float32), so the ceiling
# has a little slack: scrubbing at exactly 1 would turn the best possible match into a miss.
_SCRUBBED = -1.0
_SCORE_CEILING = 1.0 + 1e-3


@dataclass(frozen=True)
class RuneMatch:
    pos: tuple[int, int]  # the icon's centre (left + w // 2, top + h // 2), minimap pixels
    score: float  # 1.0 for an icon that the picture's edge cuts


def _coloured_px(rgb: np.ndarray, colour: np.ndarray) -> int:
    """How many pixels of `rgb` show `colour` (int16)."""
    return int((np.abs(rgb.astype(np.int16) - colour) <= COLOUR_TOL).all(axis=2).sum())


class RuneLocator:
    def __init__(
        self,
        icon_gray: np.ndarray,
        mask: np.ndarray,
        min_score: float = MIN_SCORE,
        max_matches: int = 3,
        colour: tuple[int, int, int] | None = None,
        icon_rgb: np.ndarray | None = None,
    ) -> None:
        """`icon_gray` and `mask` are 2-D uint8 arrays of one shape; the match uses the pixels where mask > 0.

        `min_score`: a match must reach it. `max_matches`: `locate_all` returns at most that many. `colour` (RGB): a
        match must also show it (`MIN_COLOUR_PX`); None: the shape alone decides. `icon_rgb`: the same icon in colour
        (uint8, RGB); without it an icon that the edge cuts is not looked for.
        Raises ValueError for arguments that cannot work (programmer error).
        """
        if not (isinstance(icon_gray, np.ndarray) and icon_gray.dtype == np.uint8
                and icon_gray.ndim == 2 and icon_gray.size > 0):
            raise ValueError("icon_gray must be a non-empty 2-D uint8 array")
        if not (isinstance(mask, np.ndarray) and mask.dtype == np.uint8 and mask.shape == icon_gray.shape):
            raise ValueError("mask must be a uint8 array of the same shape as icon_gray")
        if not mask.any():
            raise ValueError("mask selects no pixels")
        if not 0.0 < min_score <= 1.0:
            raise ValueError("min_score must be in (0, 1]")
        if not (isinstance(max_matches, (int, np.integer)) and not isinstance(max_matches, bool)
                and max_matches >= 1):
            raise ValueError("max_matches must be an int >= 1")
        if icon_rgb is not None and not (isinstance(icon_rgb, np.ndarray) and icon_rgb.dtype == np.uint8
                                         and icon_rgb.shape == (*icon_gray.shape, 3) and colour is not None):
            raise ValueError("icon_rgb must be a uint8 H x W x 3 array of icon_gray's height and width, with a colour")
        self._icon = np.ascontiguousarray(icon_gray).copy()
        self._mask = np.ascontiguousarray(mask).copy()
        self._min_score = float(min_score)
        self._max_matches = int(max_matches)
        self._colour = None if colour is None else np.array(colour, dtype=np.int16)
        self._rows, self._columns = np.nonzero(self._mask)
        # The masked pixels' colours, signed so that differences from them can be taken; None: cut icons are not looked for.
        self._cut_colours = None if icon_rgb is None else icon_rgb[self._rows, self._columns].astype(np.int16)

    @classmethod
    def from_files(cls, icon: Path = RUNE_ICON, mask: Path = RUNE_MASK,
                   colour: tuple[int, int, int] | None = ICON_RGB) -> Result["RuneLocator", str]:
        icon_bgr = cv2.imread(str(icon), cv2.IMREAD_COLOR)
        if icon_bgr is None:
            return Failure(f"cannot read the icon image {icon}")
        mask_gray = cv2.imread(str(mask), cv2.IMREAD_GRAYSCALE)
        if mask_gray is None:
            return Failure(f"cannot read the mask image {mask}")
        # Not IMREAD_GRAYSCALE: the PNG decoder's own colour-to-grey differs from cvtColor, and the frame is greyed
        # with cvtColor (`character.py:75-77`).
        icon_gray = cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2GRAY)
        try:
            return Success(cls(icon_gray, mask_gray, colour=colour,
                               icon_rgb=None if colour is None else cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2RGB)))
        except ValueError as error:
            return Failure(str(error))

    def locate(self, minimap_rgb: np.ndarray) -> Result[tuple[int, int] | None, str]:
        """The centre of the strongest rune icon on `minimap_rgb` (uint8, H x W x 3, RGB) as (x, y), or None."""
        found = self._find(minimap_rgb, 1)
        if not isinstance(found, Success):
            return Failure(found.failure())
        matches = found.unwrap()
        return Success(matches[0].pos if matches else None)

    def locate_all(self, minimap_rgb: np.ndarray) -> Result[tuple[RuneMatch, ...], str]:
        """Every rune icon on `minimap_rgb` scoring at least `min_score` (and showing the locator's colour), strongest
        first, at most `max_matches`."""
        return self._find(minimap_rgb, self._max_matches)

    def _find(self, minimap_rgb: np.ndarray, limit: int) -> Result[tuple[RuneMatch, ...], str]:
        problem = self._frame_problem(minimap_rgb)
        if problem is not None:
            return Failure(problem)
        icon_h, icon_w = self._icon.shape
        gray = cv2.cvtColor(minimap_rgb, cv2.COLOR_RGB2GRAY)
        scores = cv2.matchTemplate(gray, self._icon, cv2.TM_CCOEFF_NORMED, mask=self._mask)
        scores[~np.isfinite(scores) | (scores > _SCORE_CEILING)] = _SCRUBBED
        reach = max(icon_w, icon_h)  # the scrubbed square has side 2 * reach + 1
        matches: list[RuneMatch] = []
        while len(matches) < limit:
            _, best, _, (left, top) = cv2.minMaxLoc(scores)  # the best match's top-left corner
            if best < self._min_score:
                break
            if self._shows_colour(minimap_rgb[top:top + icon_h, left:left + icon_w]):
                matches.append(RuneMatch((left + icon_w // 2, top + icon_h // 2), float(best)))
            scores[max(0, top - reach):top + reach + 1, max(0, left - reach):left + reach + 1] = _SCRUBBED
        return Success(tuple(matches or self._find_cut(minimap_rgb)[:limit]))

    def _find_cut(self, rgb: np.ndarray) -> list[RuneMatch]:
        """The icon that the picture's edge cuts, at most one (the module docstring)."""
        if self._cut_colours is None or self._colour is None or not _coloured_px(rgb, self._colour):
            return []  # nearly every picture without a rune: the places below cost far more than this count
        (height, width), (icon_h, icon_w) = rgb.shape[:2], self._icon.shape
        cuts = cuts_for(height, width, self._cut_colours, self._rows, self._columns, icon_h, icon_w,
                        coloured=1, seen=MIN_CUT_PX)
        fits = cuts_that_fit(rgb, cuts, self._cut_colours, CUT_TOL, CUT_SPARE)
        # Cut by 5 to 7 on both sides of a corner, it fits at two or three places in a row: the middle one is at most 1 px off.
        return [RuneMatch((int(cuts.left[i]) + icon_w // 2, int(cuts.top[i]) + icon_h // 2), 1.0)
                for i in fits[len(fits) // 2:][:1]]

    def _shows_colour(self, window_rgb: np.ndarray) -> bool:
        return self._colour is None or _coloured_px(window_rgb, self._colour) >= MIN_COLOUR_PX

    def _frame_problem(self, frame: object) -> str | None:
        if not (isinstance(frame, np.ndarray) and frame.dtype == np.uint8 and frame.ndim == 3
                and frame.shape[2] == 3):
            described = (f"{frame.dtype} {frame.shape}" if isinstance(frame, np.ndarray) else type(frame).__name__)
            return f"bad frame: need a uint8 H x W x 3 array, got {described}"
        icon_h, icon_w = self._icon.shape
        if frame.shape[0] < icon_h or frame.shape[1] < icon_w:
            return f"bad frame: {frame.shape[1]} x {frame.shape[0]} is smaller than the {icon_w} x {icon_h} icon"
        return None
