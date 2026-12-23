"""Tests for `solve.rune_here`: which icon on a minimap picture is the rune, with a real `RuneLocator` on test_spawn.py's
synthetic icon, pasted on its seeded-noise minimaps (ruling RUNE221-PLAN-D3 = A, as C14 test 12). The icon is made up, so
nothing here says anything about the real one. `RuneParams()` defaults: `outcome_spot_px=4`.

The rest of the judging is tested in test_solve_look.py (its two parts that walk nowhere) and test_trip_judge.py; the old
outcome reader's other tests went with it (B5a U7a). test_eval_outcome.py builds its pictures with these helpers.
"""
import functools
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.rune_solver.rune_params import RuneParams
from src.rune_solver.solve import rune_here
from src.rune_solver.spawn import RuneLocator

PARAMS = RuneParams()
ICON_W, ICON_H = 13, 11
RUNE_TL = (97, 31)  # the rune icon's top-left on the minimap
RUNE_POS = (RUNE_TL[0] + ICON_W // 2, RUNE_TL[1] + ICON_H // 2)  # (103, 36): its centre, as the watch reports it


def _icon() -> tuple[np.ndarray, np.ndarray]:
    """test_spawn.py's synthetic rune icon (13 x 11 RGB) and its boolean mask."""
    cx, cy = ICON_W // 2, ICON_H // 2
    yy, xx = np.mgrid[0:ICON_H, 0:ICON_W]
    on = ((xx - cx) / 6.3) ** 2 + ((yy - cy) / 5.3) ** 2 <= 1.0
    grey = (40 + 9 * xx + 6 * yy).astype(np.int32)
    distance = np.hypot(xx - cx, yy - cy)
    grey[(distance > 2.5) & (distance < 3.6)] = 245
    grey[cy, cx] = 10
    grey[8:10, 2:5] = 15
    rgb = np.stack([grey, grey // 2 + 20, 255 - grey // 2], axis=2).clip(0, 255).astype(np.uint8)
    return rgb, on


ICON_RGB, ICON_ON = _icon()
ICON_GRAY = cv2.cvtColor(ICON_RGB, cv2.COLOR_RGB2GRAY)
ICON_MASK = ICON_ON.astype(np.uint8) * 255
LOCATOR = RuneLocator(ICON_GRAY, ICON_MASK)


def _load_chr() -> tuple[np.ndarray, np.ndarray]:
    chr_dir = Path(__file__).resolve().parents[2] / "assets" / "chr"
    icon_bgr = cv2.imread(str(chr_dir / "chr.png"), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(chr_dir / "chr_mask.png"), cv2.IMREAD_GRAYSCALE)
    assert icon_bgr is not None and mask is not None
    return cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2RGB), mask > 0


CHR_RGB, CHR_ON = _load_chr()


def _paste(frame: np.ndarray, tl: tuple[int, int], icon: np.ndarray, on: np.ndarray) -> None:
    x, y = tl
    h, w = on.shape
    frame[y:y + h, x:x + w][on] = icon[on]


@functools.cache
def _background(seed: int) -> np.ndarray:
    """C14 test 12's 162 x 82 seeded-noise minimap with three platform lines (read-only: `_minimap` copies it)."""
    noise = np.random.default_rng(seed).integers(-10, 11, size=(82, 162, 1))
    frame = np.repeat(30 + noise, 3, axis=2).astype(np.uint8)
    frame[[28, 45, 60], :, :] = 120
    frame.flags.writeable = False
    return frame


def _minimap(k: int, rune_at: tuple[int, int] | None = RUNE_TL, others=(), chr_at=None) -> np.ndarray:
    """A new minimap object on the background of seed k % 10: the rune icon with its top-left at `rune_at` (None: no
    rune), the same icon at each of `others`, then the chr icon at `chr_at` (over the rune)."""
    frame = _background(k % 10).copy()
    for tl in ((rune_at,) if rune_at is not None else ()) + tuple(others):
        _paste(frame, tl, ICON_RGB, ICON_ON)
    if chr_at is not None:
        _paste(frame, chr_at, CHR_RGB, CHR_ON)
    return frame


def _here(frame: np.ndarray, locator: RuneLocator = LOCATOR) -> bool:
    return rune_here(locator.locate_all(frame).unwrap(), RUNE_POS, PARAMS.outcome_spot_px)


def test_4_another_icon_is_not_the_rune():
    other = (RUNE_TL[0] + 30, RUNE_TL[1])  # 30 px away
    both, alone = _minimap(0, others=(other,)), _minimap(0, None, others=(other,))
    assert {m.pos for m in LOCATOR.locate_all(both).unwrap()} == {RUNE_POS, (RUNE_POS[0] + 30, RUNE_POS[1])}
    assert [m.pos for m in LOCATOR.locate_all(alone).unwrap()] == [(RUNE_POS[0] + 30, RUNE_POS[1])]
    assert (_here(both), _here(alone), _here(_minimap(0, None))) == (True, False, False)


# The rune moved by (dx, dy): up to outcome_spot_px (4) on each axis it is still here, from 5 on either axis it is
# another icon.
@pytest.mark.parametrize("dx, dy, here", [
    (3, 0, True), (4, 0, True), (-4, 0, True), (0, 4, True), (0, -4, True), (4, -4, True),
    (5, 0, False), (-5, 0, False), (0, 5, False), (0, -5, False)])
def test_4_a_rune_moved_up_to_outcome_spot_px_is_still_here(dx, dy, here):
    frame = _minimap(0, (RUNE_TL[0] + dx, RUNE_TL[1] + dy))
    assert LOCATOR.locate(frame).unwrap() == (RUNE_POS[0] + dx, RUNE_POS[1] + dy)
    assert _here(frame) is here


def _chr_cover(chr_tl: tuple[int, int]) -> float:
    """The part of the rune's mask pixels the chr icon with its top-left at `chr_tl` covers."""
    rune = np.zeros((82, 162), bool)
    _paste(rune, RUNE_TL, np.ones_like(ICON_ON), ICON_ON)
    covered = np.zeros_like(rune)
    _paste(covered, chr_tl, np.ones_like(CHR_ON), CHR_ON)
    return float((rune & covered).sum() / ICON_ON.sum())


def test_4b_the_character_icon_beside_the_rune_does_not_hide_it():
    # The chr icon's centre at the in-reach offset (reach_px on x, rune_dy_px on y) from the rune's centre covers more
    # than 10% of the rune's mask pixels, so it moves out along x until it covers at most 10% (as C13 test 4).
    ch, cw = CHR_ON.shape
    dx, dy = int(PARAMS.reach_px), PARAMS.rune_dy_px
    assert (dx, dy) == (7, 1)

    def chr_tl(dx: int) -> tuple[int, int]:
        return RUNE_POS[0] + dx - cw // 2, RUNE_POS[1] + dy - ch // 2

    assert _chr_cover(chr_tl(dx)) > 0.10
    while _chr_cover(chr_tl(dx)) > 0.10:
        dx += 1
    cover = _chr_cover(chr_tl(dx))
    assert (dx, round(cover, 3)) == (9, 0.063)  # the cover used: 7 of the rune's 111 mask pixels
    loose = RuneLocator(ICON_GRAY, ICON_MASK, min_score=0.8)
    assert all(_here(_minimap(k, chr_at=chr_tl(dx)), loose) for k in range(10))
