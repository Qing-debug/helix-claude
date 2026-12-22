"""The HUD's texts. The game draws each digit pixel for pixel the same every time, so a text is read by laying the
stored shapes on the lit pixels from the left: no OCR and no score to tune (B1a spec 2.4)."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

MAX_COST = 1                 # pixels that may differ from a stored glyph ...
MAX_COST_PART = 0.2          # ... and never more than this part of the glyph's own
LEVEL_MAX_DIFF = 3           # the level's edges are smooth: variants of one digit differ by 1 to 3 px, two digits by 36


@dataclass(frozen=True, eq=False)
class Glyph:
    char: str
    rows: np.ndarray         # bool, height x width


Font = tuple[Glyph, ...]


def glyph(char: str, picture: str) -> Glyph:
    """From the stored form, rows of '#' and '.' joined by '/'. Raises ValueError for anything else."""
    rows = picture.split("/")
    if not all(rows) or len({len(row) for row in rows}) != 1 or set(picture) - set("#./"):
        raise ValueError(f"not equal rows of '#' and '.' joined by '/': {picture!r}")
    return Glyph(char, np.array([[c == "#" for c in row] for row in rows]))


def picture_of(rows: np.ndarray) -> str:
    """The stored form of a shape."""
    return "/".join("".join("#" if lit_ else "." for lit_ in row) for row in rows)


def lit(bgr: np.ndarray, white_min: int) -> np.ndarray:
    """True where every channel is at least `white_min`: the white of the numbers."""
    return bgr.min(axis=2) >= white_min


def without_fill_ends(on: np.ndarray) -> np.ndarray:
    """A copy without the columns lit in every row whose two neighbours are empty: the bright end of a bar's fill. The
    digit 1 stays, because its serif touches its stem."""
    full, used = on.all(axis=0), on.any(axis=0)
    left = np.concatenate(([False], used[:-1]))
    right = np.concatenate((used[1:], [False]))
    cleaned = on.copy()
    cleaned[:, full & ~left & ~right] = False
    return cleaned


def read_text(on: np.ndarray, font: Font, forgiven: int | None = None) -> str | None:
    """The characters from left to right; None when a lit pixel belongs to no glyph: no character is ever skipped.

    At the leftmost column still lit every glyph is tried. Its cost is the glyph's pixels that are off plus the lit
    pixels it does not have; its last two columns do not count for the second part, because neighbours overlap them.
    The lowest cost wins, then the glyph with more pixels; two characters at the same cost above 0 are unreadable (one
    changed pixel makes a 9 fit an 8 as well as itself).
    `forgiven` is one column whose extra lit pixels cost nothing: a fill's end that runs through a digit adds pixels and
    never takes one away (rule c of the bars). The font's glyphs must be as high as `on`."""
    left = on.copy()
    width = left.shape[1]
    chars: list[str] = []
    while (used := left.any(axis=0)).any():
        x0 = int(used.argmax())
        best: tuple[tuple[int, int], Glyph] | None = None
        fitting: list[tuple[int, str]] = []
        for candidate in font:
            w = candidate.rows.shape[1]
            if x0 + w > width:
                continue
            counted = w - 2 if w > 2 else w
            part = left[:, x0:x0 + w]
            extra = part[:, :counted] & ~candidate.rows[:, :counted]
            if forgiven is not None and x0 <= forgiven < x0 + counted:
                extra[:, forgiven - x0] = False
            cost = int((candidate.rows & ~part).sum()) + int(extra.sum())
            pixels = int(candidate.rows.sum())
            if cost <= MAX_COST and cost <= MAX_COST_PART * pixels:
                fitting.append((cost, candidate.char))
                if best is None or (cost, -pixels) < best[0]:
                    best = (cost, -pixels), candidate
        if best is not None and best[0][0] > 0 and any(c == best[0][0] and char != best[1].char for c, char in fitting):
            return None                      # a changed pixel that two characters would explain: which is not known
        if best is None:
            if x0 != forgiven:
                return None
            left[:, x0] = False              # what is left of the forgiven column
            continue
        rows = best[1].rows
        w = rows.shape[1]
        left[:, x0:x0 + w] &= ~rows
        chars.append(best[1].char)
        behind = left[:, x0:x0 + (w - 2 if w > 2 else w)]
        if behind.sum() <= MAX_COST:
            behind[:] = False
    return "".join(chars)


def runs(on: np.ndarray) -> list[np.ndarray]:
    """The parts between the empty columns, left to right, each at the full height."""
    columns = np.flatnonzero(on.any(axis=0))
    if not columns.size:
        return []
    groups = np.split(columns, np.flatnonzero(np.diff(columns) > 1) + 1)
    return [on[:, group[0]:group[-1] + 1] for group in groups]


def read_level(on: np.ndarray, font: Font, max_diff: int = LEVEL_MAX_DIFF) -> int | None:
    """The level: each part between empty columns is one digit and counts only when it is within `max_diff` pixels of a
    stored variant of exactly one digit. None for a shape never seen; a wider tolerance would read an 8 as a 6."""
    digits = []
    for shape in runs(on):
        near = {g.char for g in font if g.rows.shape == shape.shape and np.count_nonzero(g.rows != shape) <= max_diff}
        if len(near) != 1:
            return None
        digits.append(near.pop())
    if not digits or digits[0] == "0":
        return None
    return int("".join(digits))
