"""Pictures for the tests of the HUD readers (B1a U2).

`tests/screen/data/` holds 1366x768 game pictures cut from Hong's recordings that are black except the layout's
`exact_boxes` (the numbers, the bars, the level and the landmark), so they show no window of his and no player's name,
with `truth.json`: what each shows, read by eye. (`.gitignore` ignores every `data/` folder: a new file there needs
`git add -f`.)
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

DATA = Path(__file__).resolve().parent / "data"
TRUTH: list[dict] = json.loads((DATA / "truth.json").read_text(encoding="utf-8"))["pictures"]
REPO = Path(__file__).resolve().parents[2]


def truth(name: str) -> dict:
    return next(entry for entry in TRUTH if entry["file"] == f"{name}.png")


def names(**want: object) -> list[str]:
    """The names of the pictures whose truth entry holds all of `want`."""
    return [entry["file"][:-len(".png")] for entry in TRUTH if all(entry.get(k) == v for k, v in want.items())]


@lru_cache(maxsize=None)
def _read(name: str) -> np.ndarray:
    picture = cv2.imread(str(DATA / f"{name}.png"), cv2.IMREAD_COLOR)
    assert picture is not None and picture.shape == (768, 1366, 3), name
    picture.setflags(write=False)
    return picture


def picture(name: str) -> np.ndarray:
    """A copy, so that a test may paint on it."""
    return _read(name).copy()


def share(printed: str) -> float:
    """'1501/2268' as a fraction."""
    current, maximum = printed.split("/")
    return int(current) / int(maximum)


def local(path: str) -> Path | None:
    """`path` in the checkout that has it: this one, or the main one when this is a worktree inside it."""
    return next((folder / path for folder in (REPO, *REPO.parents) if (folder / path).exists()), None)


def cover(game: np.ndarray, x0: int, x1: int, kind: str, rng: np.random.Generator,
          rows: tuple[int, int] = (714, 730)) -> np.ndarray:
    """A copy with the columns x0 to x1 of the rows covered by a window: 'light', 'dark', or 'copied' from elsewhere in
    the HUD (text and bars in the wrong place)."""
    covered = game.copy()
    top, bottom = rows
    width = x1 - x0
    if kind == "light":
        covered[top:bottom, x0:x1] = rng.integers(200, 256)
    elif kind == "dark":
        covered[top:bottom, x0:x1] = rng.integers(0, 80)
    else:
        source = int(rng.integers(0, game.shape[1] - width))
        covered[top:bottom, x0:x1] = game[top:bottom, source:source + width]
    return covered


def write_text(game: np.ndarray, box: tuple[int, int, int, int], text: str, font, *, x: int = 40, gap: int = 1) -> None:
    """Paints `text` in white into `box`, `x` columns from its left, with the font's glyphs."""
    glyphs = {g.char: g.rows for g in font}
    left, top = box[0] + x, box[1]
    for char in text:
        rows = glyphs[char]
        h, w = rows.shape
        game[top:top + h, left:left + w][rows] = 255
        left += w + gap


def blank_box(game: np.ndarray, box: tuple[int, int, int, int], colour_row: int) -> None:
    """Takes the text out of a number box: every row gets the colours of `colour_row`, a row of the bar beside it."""
    x1, y1, x2, y2 = box
    game[y1:y2, x1:x2] = game[colour_row, x1:x2]


def set_bar(game: np.ndarray, rows: tuple[int, int], x0: int, x1: int, filled: float) -> None:
    """Draws an HP, MP or EXP bar's rows: coloured up to `filled` of x0..x1, grey (empty) after it."""
    cut = x0 + round(filled * (x1 - x0))
    for row in rows:
        game[row, x0:cut] = (90, 60, 230)
        game[row, cut:x1] = (100, 100, 100)
