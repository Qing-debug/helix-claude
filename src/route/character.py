"""Character locator for route walking (plan task B15).

Finds the character icon on the shared minimap frame and reports its centre in minimap pixels (top-left
origin), or a Failure saying why it will not: "miss" (no good match) or "ambiguous" (a second, separate
match scores almost as well). A wrong position is worse than none, so the walker treats a Failure as
"position unknown".

Method: masked `cv2.TM_CCOEFF_NORMED` on greyscale. The shared frame is RGB (vision.py converts BGR to RGB
for display), so the frame is greyed with `COLOR_RGB2GRAY` and the template with `COLOR_BGR2GRAY` on the
BGR image that `cv2.imread` returns; both give the same grey for the same colour. `getCharacterCoords`
(controller.py) uses `TM_CCORR_NORMED`, which does not subtract the mean: a flat background of any
brightness scores about 0.88 against this icon, so the background and a real match are only about 0.1 apart.
`TM_CCOEFF_NORMED` subtracts the masked mean from both sides, so background scores up to about 0.6 (0.44 to
0.62 on the synthetic frames) and a match scores 1.0. The measured scores of both methods on the synthetic
frames of tests/route/test_character.py are in the B15 commit body.

At the edge of the picture (EDGE279) the game draws the icon cut off, and the match above needs all of it. So when that
match is a miss, `_locate_cut` looks at the places where the edge cuts the icon and compares the masked pixels that are
inside the picture. Few of them can be left, too few for a correlation, so it compares colours: the game draws the dot's
core and outline opaque, at most 4 levels off the icon file on every recorded picture that was not fading. All markers
of the game share the outline and the ring; the core's yellow is what makes this one hers, so at least MIN_CUT_COLOURED
pixels of it must be left. That allows a cut of up to 7 of the icon's 10 columns or rows at one edge: the reported
centre is then up to 2 px outside the picture (-2, or the size + 2). With less left the answer is "miss".
"""

from pathlib import Path
from typing import NamedTuple

import cv2
import numpy as np
from returns.result import Failure, Result, Success

# Masked correlation divides by the energy of the image patch; on flat patches that gives nan, inf, or (for
# TM_CCORR_NORMED, vision.py) values above 1. Those are not scores, so they become _SCRUBBED. A perfect match
# can come out a rounding error above 1 (float32), so the ceiling has a little slack: scrubbing at exactly 1
# would turn the best possible match into a miss.
_SCRUBBED = -1.0
_SCORE_CEILING = 1.0 + 1e-3

# A cut icon (`_locate_cut`). MAX_CUT_OFF: how many levels (0-255) each channel of each visible masked pixel may be off
# the icon. MIN_CUT_COLOURED: how many pixels of the icon's own colour must be visible (COLOURED_SPREAD: their channels lie
# at least this far apart; the outline's at most 8).
MAX_CUT_OFF = 20
MIN_CUT_COLOURED = 4
COLOURED_SPREAD = 100


class Cuts(NamedTuple):
    """The n places where the edge of a picture cuts the icon and leaves enough of it; k is the icon's masked pixels."""
    size: tuple[int, int]   # (height, width) of the picture
    left: np.ndarray        # n: the icon's top-left corner
    top: np.ndarray
    at: np.ndarray          # n x k: where each masked pixel lies in the picture, counted row by row (0 when outside)
    inside: np.ndarray      # n x k: whether it lies inside
    first: np.ndarray       # n: the first of the k that is inside and of the icon's own colour


def cuts_for(height: int, width: int, colours: np.ndarray, rows: np.ndarray, columns: np.ndarray,
             icon_h: int, icon_w: int, coloured: int, seen: int = 0) -> Cuts:
    """`colours` (k x 3, signed), `rows` and `columns`: the icon's masked pixels. At least `seen` of them and `coloured`
    of the icon's own colour must be visible. `src/rune_solver/spawn.py` uses it for the rune too."""
    top, left = (places.ravel() for places in np.mgrid[1 - icon_h:height, 1 - icon_w:width])
    whole = (top >= 0) & (left >= 0) & (top <= height - icon_h) & (left <= width - icon_w)
    top, left = top[~whole], left[~whole]
    y, x = top[:, None] + rows, left[:, None] + columns
    inside = (y >= 0) & (y < height) & (x >= 0) & (x < width)
    own = inside & (np.ptp(colours, axis=1) >= COLOURED_SPREAD)
    sure = (own.sum(axis=1) >= coloured) & (inside.sum(axis=1) >= seen)
    return Cuts((height, width), left[sure], top[sure], np.where(inside, y * width + x, 0)[sure], inside[sure],
                own[sure].argmax(axis=1))


def cuts_that_fit(rgb: np.ndarray, cuts: Cuts, colours: np.ndarray, max_off: int, spare: float = 0.0) -> np.ndarray:
    """Which of the `cuts` (for this picture's size) show the icon: the visible masked pixels at most `max_off` off, all but the
    share `spare` of them."""
    pixels = rgb.reshape(-1, 3)
    # One pixel of the icon's own colour per place first: it rules out nearly every place at little cost.
    seen = pixels[cuts.at[np.arange(len(cuts.first)), cuts.first]]
    near = np.flatnonzero((np.abs(seen - colours[cuts.first]) <= max_off).all(axis=1))
    off = np.abs(pixels[cuts.at[near]] - colours).max(axis=2)
    inside = cuts.inside[near]
    return near[((off > max_off) & inside).sum(axis=1) <= spare * inside.sum(axis=1)]


class CharacterLocator:
    def __init__(
        self,
        icon_gray: np.ndarray,
        mask: np.ndarray,
        min_score: float = 0.95,
        min_margin: float = 0.02,
        exclusion_px: int = 5,
        icon_rgb: np.ndarray | None = None,
    ) -> None:
        """`icon_gray` and `mask` are 2-D uint8 arrays of one shape; the match uses the pixels where mask > 0.
        `icon_rgb` is the same icon in colour (uint8, RGB); without it an icon that the edge cuts is not looked for.

        `min_score`: the best match must reach it. `min_margin`, `exclusion_px`: no other match outside the
        (2 * exclusion_px + 1)-square around the best one may score within `min_margin` of it.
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
        if not min_margin >= 0.0:
            raise ValueError("min_margin must be >= 0")
        if not (isinstance(exclusion_px, (int, np.integer)) and not isinstance(exclusion_px, bool)
                and exclusion_px >= 0):
            raise ValueError("exclusion_px must be an int >= 0")
        if icon_rgb is not None and not (isinstance(icon_rgb, np.ndarray) and icon_rgb.dtype == np.uint8
                                         and icon_rgb.shape == (*icon_gray.shape, 3)):
            raise ValueError("icon_rgb must be a uint8 H x W x 3 array of icon_gray's height and width")
        self._icon = np.ascontiguousarray(icon_gray).copy()
        self._mask = np.ascontiguousarray(mask).copy()
        self._min_score = float(min_score)
        self._min_margin = float(min_margin)
        self._exclusion_px = int(exclusion_px)
        self._rows, self._columns = np.nonzero(self._mask)
        # The masked pixels' colours, signed so that differences from them can be taken; None: cut icons are not looked for.
        self._colours = None if icon_rgb is None else icon_rgb[self._rows, self._columns].astype(np.int16)
        self._cuts: Cuts | None = None  # for the size of the last picture `_locate_cut` saw

    @classmethod
    def from_files(cls, icon_path: Path, mask_path: Path) -> Result["CharacterLocator", str]:
        icon_bgr = cv2.imread(str(icon_path), cv2.IMREAD_COLOR)
        if icon_bgr is None:
            return Failure(f"cannot read the icon image {icon_path}")
        mask = cv2.imread(str(mask_path), cv2.IMREAD_GRAYSCALE)
        if mask is None:
            return Failure(f"cannot read the mask image {mask_path}")
        # Not IMREAD_GRAYSCALE: the PNG decoder's own colour-to-grey differs from cvtColor by up to 15 grey
        # levels on this icon, and locate() greys the frame with cvtColor.
        icon_gray = cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2GRAY)
        try:
            return Success(cls(icon_gray, mask, icon_rgb=cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2RGB)))
        except ValueError as error:
            return Failure(str(error))

    def locate(self, minimap_rgb: np.ndarray) -> Result[tuple[int, int], str]:
        """The centre of the icon on `minimap_rgb` (uint8, H x W x 3, RGB) as (x, y), or a Failure. The centre of an icon
        that the edge cuts can lie up to 2 px outside the picture."""
        problem = self._frame_problem(minimap_rgb)
        if problem is not None:
            return Failure(problem)
        icon_h, icon_w = self._icon.shape
        gray = cv2.cvtColor(minimap_rgb, cv2.COLOR_RGB2GRAY)
        scores = cv2.matchTemplate(gray, self._icon, cv2.TM_CCOEFF_NORMED, mask=self._mask)
        scores[~np.isfinite(scores) | (scores > _SCORE_CEILING)] = _SCRUBBED
        _, best, _, (left, top) = cv2.minMaxLoc(scores)  # the best match's top-left corner
        if best < self._min_score:
            return self._locate_cut(minimap_rgb)
        reach = self._exclusion_px
        scores[max(0, top - reach):top + reach + 1, max(0, left - reach):left + reach + 1] = _SCRUBBED
        if float(scores.max()) >= best - self._min_margin:
            return Failure("ambiguous")
        # the centre of the icon, as getCharacterCoords reports it
        return Success((left + icon_w // 2, top + icon_h // 2))

    def _locate_cut(self, rgb: np.ndarray) -> Result[tuple[int, int], str]:
        """`locate` for an icon that the picture's edge cuts: the one place where what is left of it fits, or a Failure."""
        if self._colours is None:
            return Failure("miss")
        icon_h, icon_w = self._icon.shape
        height, width = rgb.shape[:2]
        cuts = self._cuts
        if cuts is None or cuts.size != (height, width):
            cuts = self._cuts = cuts_for(height, width, self._colours, self._rows, self._columns, icon_h, icon_w,
                                         MIN_CUT_COLOURED)
        fits = cuts_that_fit(rgb, cuts, self._colours, MAX_CUT_OFF)
        if len(fits) != 1:
            return Failure("ambiguous" if len(fits) else "miss")
        return Success((int(cuts.left[fits[0]]) + icon_w // 2, int(cuts.top[fits[0]]) + icon_h // 2))

    def _frame_problem(self, frame: object) -> str | None:
        if not (isinstance(frame, np.ndarray) and frame.dtype == np.uint8 and frame.ndim == 3
                and frame.shape[2] == 3):
            described = (f"{frame.dtype} {frame.shape}" if isinstance(frame, np.ndarray) else type(frame).__name__)
            return f"bad frame: need a uint8 H x W x 3 array, got {described}"
        icon_h, icon_w = self._icon.shape
        if frame.shape[0] < icon_h or frame.shape[1] < icon_w:
            return f"bad frame: {frame.shape[1]} x {frame.shape[0]} is smaller than the {icon_w} x {icon_h} icon"
        return None
