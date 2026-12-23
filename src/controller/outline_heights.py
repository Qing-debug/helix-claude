"""Heights of outlined platforms (unit O3; H213): are the points of a platform on the floor line, by the minimap picture
and by where the character stood? A platform is judged and corrected as a whole, by whole px. Pure: numpy only, no Tk, no
file; the caller (the map editor) passes everything in and acts on the answer. Nothing here is of one map or one class."""
import math
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from statistics import median
from typing import Literal

import numpy as np

from src.controller.rope_file import NODE_ABOVE_GROUND_PX, ON_ROPE_DX, RopeMark
from src.controller.rope_finder import _grey

AT_ONCE_PX = 4             # a change up to this is made at once, with a notice; 0 turns every correction into a question
MAX_CHANGE_PX = 6          # a larger one is neither made nor offered; also how far from a line her stay may read
UNCERTAIN_PX = 1           # the picture is this uncertain, and the walker allows 3: a change up to this is none
SAME_FLOOR_PX = 3          # a new line this close to another platform may be that platform's floor

# the picture
MIN_COLUMNS = 12           # columns a platform needs to be judged; under 12 px wide a platform is "narrow" for her dot too
FULL_RISE = 60.0           # a rise in grey of this much, or more, from one row to the next counts as 1
SEARCH_PX = 7              # how far above and below the line the floor is looked for
MIN_SCORE = 0.25           # mean rise along the line
FLOOR_RISE = 0.25          # a column shows floor from this rise on ...
MIN_SHARE = 0.6            # ... and this share of the columns must, over the whole line and in both end thirds
RIVAL_FACTOR = 1.4         # the score against every row 2 or more away

# her dot
STANDING_S = 0.5           # unmoved this long = standing (the walker's `standing_s`)
STAY_BESIDE_PX = 3         # a stay counts this far past the platform's ends
ROPE_COLUMN_PX = 2         # and not this close to the column she reads at on a rope
STAYS_AGREE_PX = 1
DOT_DIFFERS_PX = 2         # dot and picture this far apart contradict each other

# "is it this map" while a map is being drawn: from this many platforms wide enough for the picture on
MIN_PLATFORMS_DRAWN = 3

Pos = tuple[int, int]
Source = Literal["picture", "dot"]
_Line = tuple[list[int], list[int]]     # x's and y's


@dataclass(frozen=True)
class HeightPoint:
    x: int
    y: int              # where it stands now
    placed_y: int       # where the person last put it (a loaded point: the file's height): changes count from here


class Action(Enum):
    NOTHING = "nothing"
    MOVE = "move"        # put the points at `new_ys` at once, with a notice and Put back
    ASK = "ask"          # offer `new_ys`: Q2 (source "picture") or Q2-dot (source "dot")
    HINT = "hint"        # no height could be read: H-a, or H-s when `uneven`


@dataclass(frozen=True)
class PlatformHeights:
    row: int                    # the row of the spec's table H3 that decided (1 to 9)
    action: Action
    source: Source | None       # whose line `new_ys` is; None without MOVE or ASK
    new_ys: tuple[int, ...]     # one per point; where they stand now without MOVE or ASK
    change: int                 # the largest change of a point, + = lower; MOVE: from `placed_y`; ASK: from where it stands
                                # now, because the question says "than your points here"; 0 without MOVE or ASK
    narrow: bool                # under 12 px wide: one stay anywhere is enough, and only for a question
    uneven: bool                # she stood at both ends and at different heights; picks the text of a HINT: H-s, not H-a


@dataclass(frozen=True)
class HeightCheck:
    recognised: bool | None     # is it this map (False: hint H-m); None = not judged
    platforms: tuple[PlatformHeights, ...]     # as passed in


def find_stays(reads: Iterable[tuple[float, Pos | None]], standing_s: float = STANDING_S) -> list[Pos]:
    """The places where the character stood: reads (seconds, place where a node would sit, None = not found) that stay
    the same for `standing_s`. One stay for each time she stands, however long; a read without her ends it."""
    stays: list[Pos] = []
    since, at, counted = 0.0, None, False
    for time_s, pos in reads:
        if pos is None or pos != at:
            since, at, counted = time_s, pos, False
        elif not counted and time_s - since >= standing_s:
            stays.append(pos)
            counted = True
    return stays


def check_heights(platforms: Sequence[Sequence[HeightPoint]], picture: np.ndarray, stays: Collection[Pos],
                  ropes: Sequence[RopeMark], kept: Collection[Pos] = (), loaded: bool = True) -> HeightCheck:
    """Judges every platform of the outline (each: its points from left to right; an open pair separates two). All of them
    go in even when only one is to be checked, because "is it this map" and the neighbours need them. `picture` is the
    RGB median of the live minimap, `stays` are `find_stays`' places, `kept` the places of points whose height he
    chose himself, `loaded` False = a map being drawn."""
    rises = _rises(picture)
    placed = [_line(p, placed=True) for p in platforms]
    now = [_line(p, placed=False) for p in platforms]
    columns = [_columns(line, ropes) for line in placed]
    pictures = [_from_picture(rises, line, xs) for line, xs in zip(placed, columns)]
    stood = [_stays_on(i, placed, now, stays, ropes) for i in range(len(platforms))]
    dots = [_from_dot(line, here) for line, here in zip(placed, stood)]
    uneven = [dot is None and bool(_offsets(line, here)) for line, here, dot in zip(placed, stood, dots)]
    recognised = _is_this_map(columns, pictures, loaded)
    # One line over two floors: a picture that shows a floor where she did not stand sees only one of them.
    pictures = [None if two and new is not None and max(map(abs, _offsets((line[0], new), here))) >= DOT_DIFFERS_PX else new
                for line, here, new, two in zip(placed, stood, pictures, uneven)]

    def judge(i: int, others: Sequence[_Line]) -> PlatformHeights:
        is_kept = any((point.x, point.y) in kept for point in platforms[i])
        return _judge(placed[i], now[i], pictures[i], dots[i], uneven[i], is_kept, recognised is not False, others)

    alone = [judge(i, _without(now, i)) for i in range(len(platforms))]
    # Where a neighbour is about to go, or is asked to go, counts like where it stands: no line moves at once onto a floor
    # that another one claims.
    going = [(now[i][0], list(r.new_ys)) if r.action in (Action.MOVE, Action.ASK) else None for i, r in enumerate(alone)]
    results = tuple(judge(i, _without(now, i) + [line for line in _without(going, i) if line is not None])
                    for i in range(len(platforms)))
    return HeightCheck(recognised, results)


def _is_this_map(columns: Sequence[np.ndarray], pictures: Sequence[list[int] | None], loaded: bool) -> bool | None:
    wide = sum(len(xs) >= MIN_COLUMNS for xs in columns)
    if wide < (1 if loaded else MIN_PLATFORMS_DRAWN):
        return None
    return 2 * sum(line is not None for line in pictures) > wide


def _judge(placed: _Line, now: _Line, picture: list[int] | None, dot: list[int] | None, uneven: bool, is_kept: bool,
           recognised: bool, others: Sequence[_Line]) -> PlatformHeights:
    """The table H3, first row that applies."""
    xs, ys = placed
    narrow = _is_narrow(xs)

    def change(new: list[int], old: list[int] = ys) -> int:
        return max((n - y for n, y in zip(new, old)), key=abs)

    def none(row: int, action: Action = Action.NOTHING) -> PlatformHeights:
        return PlatformHeights(row, action, None, tuple(now[1]), 0, narrow, uneven)

    def to(row: int, action: Action, source: Source, new: list[int]) -> PlatformHeights:
        counted_from = now[1] if action is Action.ASK else ys
        return PlatformHeights(row, action, source, tuple(new), change(new, counted_from), narrow, uneven)

    def is_none(new: list[int], source: Source) -> bool:
        # The points already stand there, or the picture alone says his own place was right. When her dot says that after
        # Helix has moved the points, with the picture or without, the correction was wrong: a question.
        return abs(change(new, now[1])) <= UNCERTAIN_PX or (
            source == "picture" and abs(change(new)) <= UNCERTAIN_PX
            and (dot is None or abs(change(dot, now[1])) <= UNCERTAIN_PX))

    if is_kept:
        return none(1)
    if not recognised:
        return none(2) if dot is None or is_none(dot, "dot") else to(2, Action.ASK, "dot", dot)
    if dot is not None and picture is not None and \
            abs(median(d - p for d, p in zip(dot, picture))) >= DOT_DIFFERS_PX:
        return none(3) if is_none(dot, "dot") else to(3, Action.ASK, "dot", dot)
    source, new = "picture", picture
    if dot is not None and (new is None or abs(change(new)) > MAX_CHANGE_PX):
        source, new = "dot", dot
    if new is None:
        return none(9, Action.HINT)
    size = abs(change(new))
    if is_none(new, source):       # before row 4: a question about 0 or 1 px would say nothing
        return none(6)
    if size > MAX_CHANGE_PX:       # before row 4: 7 px off beside another platform is that platform's floor
        return none(9, Action.HINT)
    if size <= UNCERTAIN_PX or any(_comes_near((xs, new), other) for other in others):
        return to(4 if size > UNCERTAIN_PX else 6, Action.ASK, source, new)
    if narrow:
        return to(5, Action.ASK, source, new)
    return to(7, Action.MOVE, source, new) if size <= AT_ONCE_PX else to(8, Action.ASK, source, new)


# ---- the picture (H2) ----

def _rises(picture: np.ndarray) -> np.ndarray:
    """0..1 for each pixel: how much brighter it is than the one above, over 3 columns. A floor's top row stands out."""
    grey = _grey(picture)
    rise = np.zeros_like(grey)
    rise[1:] = grey[1:] - grey[:-1]
    smooth = rise.copy()
    smooth[:, 1:-1] = (rise[:, :-2] + rise[:, 1:-1] + rise[:, 2:]) / 3
    return np.clip(smooth, 0, FULL_RISE) / FULL_RISE


def _columns(line: _Line, ropes: Sequence[RopeMark]) -> np.ndarray:
    """The columns from the first to the last point, without those of a rope and beside one."""
    xs = np.arange(line[0][0], line[0][-1] + 1)
    for rope in ropes:
        xs = xs[np.abs(xs - rope.x) > 1]
    return xs


def _from_picture(rises: np.ndarray, line: _Line, columns: np.ndarray) -> list[int] | None:
    """The height of each point by the picture, from his line or from a flat one, whichever shows better."""
    if len(columns) < MIN_COLUMNS:
        return None
    xs, ys = line
    shapes = [ys]
    if 1 <= max(ys) - min(ys) <= MAX_CHANGE_PX:
        shapes.append([sorted(ys)[len(ys) // 2]] * len(ys))
    best_score, best = 0.0, None
    for shape in shapes:
        fit = _fit(rises, (xs, shape), columns)
        if fit is not None and fit[0] > best_score:
            best_score, best = fit[0], [max(0, y + fit[1]) for y in shape]
    return best


def _fit(rises: np.ndarray, line: _Line, columns: np.ndarray) -> tuple[float, int] | None:
    """(score, px down) of the row along the line where the floor shows, None when it does not show clearly."""
    offsets = np.arange(-SEARCH_PX, SEARCH_PX + 1)
    ground = np.floor(np.interp(columns, *line) + 0.5).astype(int) + NODE_ABOVE_GROUND_PX
    rows = ground + offsets[:, None]
    height, width = rises.shape
    inside = (rows >= 0) & (rows < height) & (columns >= 0) & (columns < width)
    seen = np.where(inside, rises[rows.clip(0, height - 1), columns.clip(0, width - 1)], 0.0)   # [offset, column]
    scores = seen.mean(axis=1)
    best = max(range(len(offsets)), key=lambda i: (scores[i], -abs(offsets[i])))
    if scores[best] < MIN_SCORE or scores[best] < RIVAL_FACTOR * scores[np.abs(offsets - offsets[best]) >= 2].max():
        return None
    beside = slice(max(0, best - 1), best + 2)
    floor = np.asarray(seen >= FLOOR_RISE)
    if floor[beside].mean(axis=1).max() < MIN_SHARE:
        return None
    shows = np.asarray(floor[beside].any(axis=0))
    third = len(columns) // 3
    if min(shows[:third].mean(), shows[-third:].mean()) < MIN_SHARE:    # one line over two floors
        return None
    return float(scores[best]), int(offsets[best])


# ---- her dot (H1) ----

def _stays_on(i: int, placed: Sequence[_Line], now: Sequence[_Line], stays: Collection[Pos],
              ropes: Sequence[RopeMark]) -> list[Pos]:
    """The stays that count for platform `i`: not on a rope, not between two platforms."""
    return [(x, y) for x, y in stays
            if _is_on(placed[i], (x, y))
            and not any(abs(x - rope.x - ON_ROPE_DX) <= ROPE_COLUMN_PX for rope in ropes)
            and not any(_is_on(other, (x, y)) for other in _without(now, i))]


def _from_dot(line: _Line, here: Collection[Pos]) -> list[int] | None:
    """The height of each point by where she stood on the platform: its line, moved by the median of the stays."""
    if not here:
        return None
    if not _is_narrow(line[0]):
        thirds = _offsets(line, here)
        if not thirds or max(thirds) - min(thirds) > STAYS_AGREE_PX:
            return None
    offset = median(y - _at(line, x) for x, y in here)
    whole = int(math.copysign(math.ceil(abs(offset) - 0.5), offset))    # a half goes to the smaller change
    return [max(0, y + whole) for y in line[1]]


def _offsets(line: _Line, here: Collection[Pos]) -> list[float]:
    """How far below the line she stood in its first third, in the middle if she stood there, and in the last third.
    Empty when she did not stand in both end thirds. The middle counts too: she may have stood on a step or a ledge."""
    first, last = line[0][0], line[0][-1]
    third = (last - first) / 3
    offsets = [(x, y - _at(line, x)) for x, y in here]
    west = [offset for x, offset in offsets if x <= first + third]
    middle = [offset for x, offset in offsets if first + third < x < last - third]
    east = [offset for x, offset in offsets if x >= last - third]
    return [median(part) for part in (west, middle, east) if part] if west and east else []


def _is_on(line: _Line, stay: Pos) -> bool:
    return line[0][0] - STAY_BESIDE_PX <= stay[0] <= line[0][-1] + STAY_BESIDE_PX \
        and abs(stay[1] - _at(line, stay[0])) <= MAX_CHANGE_PX


# ---- lines ----

def _line(points: Sequence[HeightPoint], placed: bool) -> _Line:
    return [p.x for p in points], [p.placed_y if placed else p.y for p in points]


def _is_narrow(xs: list[int]) -> bool:
    return xs[-1] - xs[0] + 1 < MIN_COLUMNS


def _at(line: _Line, x: int) -> float:
    return float(np.interp(x, *line))


def _comes_near(a: _Line, b: _Line) -> bool:
    shared = np.arange(max(a[0][0], b[0][0]), min(a[0][-1], b[0][-1]) + 1)
    return bool((np.abs(np.interp(shared, *a) - np.interp(shared, *b)) <= SAME_FLOOR_PX).any())


def _without[T](items: Sequence[T], i: int) -> list[T]:
    return [item for j, item in enumerate(items) if j != i]
