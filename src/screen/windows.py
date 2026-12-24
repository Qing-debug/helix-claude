"""Windows that lie over the game: the seam between HudWatch and the window finder.

    python -m src.screen.windows play <recording> [--class-key kanna]

lists every overlay that a run would have got from the pictures of a recording, with its life, and how often the title
bar was active. Run it from the repo root. It reads files only.

    python -m src.screen.windows learn <recording> --at 12.4 80.2 151 --box 336 144 1008 288 --name rune_curse

adds a notice of the game to assets/hud/windows.json, so that it ends no run. Only for a notice that is known by name:
first look at the pictures. `--at`: seconds as `play` prints them, at least three, with another world behind the window
each time. `--box`: game px, whole 16 px blocks. Then look at the two PNG files it writes."""
from __future__ import annotations

import argparse
import copy
import datetime
import sys
import threading
from collections import Counter, deque
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal, NamedTuple, Protocol

import cv2
import numpy as np
from returns.result import Failure

from src.screen.known_windows import DEFAULT_WINDOWS, KnownWindow, KnownWindows, add_window, learn, load_windows
from src.screen.layout import DEFAULT_LAYOUT, HudLayout, find_game, load_layout
from src.screen.title import read_title
from src.screen.types import Box, Overlay, ScreenFrame

# The words LIE DETECTOR in the title of that window, 86x16 px at the game's own size. Cut from a third-party screenshot
# (tests/fixtures/lie_detector_in_progress_screen.png of github.com/wanliAlex/easymaple, rows 130 to 146, columns 136 to
# 222). Nobody has seen the window on Hong's client: when it is recorded there, its title replaces this picture.
LIE_DETECTOR_TITLE = Path(__file__).resolve().parents[2] / "assets" / "hud" / "lie_detector_title.png"
# Two third-party screenshots of that window, gitignored: `learn` refuses what fits them, and without them.
LIE_DETECTOR_PICTURES = tuple(f"data/web_minimaps/2026-10-26/gh-easymaple-lie_detector_{name}_screen.png"
                              for name in ("in_progress", "prep"))
TITLE_FOUND = 0.7        # score of a title that is there (0.99); 3,376 saved pictures without it give at most 0.65
TITLE_FADING = 0.3       # score at the same place in an older picture that already shows the title while it fades in
RING = 13                # half-size pictures kept, 2.6 s at the normal pace

# The search by movement (2.2 to 2.5 of the spec B1b). It works on the half-size picture in blocks of 8 x 8 px, which are
# 16 x 16 px of the game. A share is a share of the blocks that no mask covers. The masks lie on parts of the HUD that
# come and go (chat, quickslots, buff icons, gauges); a block under one is weak, not blind (`OUTSIDE_MASKS`).
BLOCK, GRID_W, GRID_H = 8, 85, 48
GREY_STEP = 10           # px that differ by more are different; a block is the same when at most 15 % of its px are
_SAME_LIMIT = 38         # 9 of 64 px at 255 give a mean of 35.9, 10 of 64 give 39.8
STANDS = 0.75            # the camera stands when this share is the same as before
SHIFT_BLOCKS = 60        # a shift counts when it explains this many blocks
# All shifts are game px: the camera moves by odd px as often as by even ones, and a half-size picture moved by whole px
# of its own fits only the even ones. The camera sets off and stops as slowly as `_EASING`, and `_peaks` leaves these out
# because they lie beside the peak of what stands still.
_EASING = tuple((2 * dx, 2 * dy) for dx in range(-2, 3) for dy in range(-2, 3) if 0 < abs(dx) + abs(dy) <= 2)
_BESIDE = tuple((dx, dy) for dx in (-2, 0, 2) for dy in (-2, 0, 2))
_NEXT = tuple((dx, dy) for dx in (-1, 0, 1) for dy in (-1, 0, 1))
SHIFT_SHARE = 0.12       # the best one is the scroll when it explains this share
EXPLAINED = 0.80         # enough blocks explained: stop looking for shifts; below it a scroll is poor
JUMP_ALL, JUMP_PART = 0.45, 0.25            # a jump: new blocks in the whole picture, and in each of its six parts
JUMP_HOLE = 0.75         # instead of JUMP_ALL after a hole: another place mostly gives 0.90, a 767x597 window among clouds up to 0.61
SOLID = 8                # blocks: after a hole with much drift only squares this large are new; 200 x 150 px holds one, clouds had 7
_PARTS = tuple(np.s_[rows, columns] for rows in (slice(0, 24), slice(24, 43))
               for columns in (slice(0, 28), slice(28, 57), slice(57, GRID_W)))
BOX_FULL, BOX_OUTSIDE = 0.70, 0.15          # one big window is no jump: how full its box is, how much lies outside it
WAIT_NS = 1_000_000_000  # after a jump or a poor scroll a place gets no new memory for this long
SETTLED_NS = 3_000_000_000                  # a small new thing that stands this long belongs to the world
FIXED_PX = 16            # game px; a scroll this far tells a window from the world, twice this counts double
WAY_BLOCKS = 15          # fewer blocks that came together are no window: half of the smallest frame's 31, it may take two pictures
CORE_W, CORE_H, CORE_FULL = 11, 8, 0.80     # blocks; the smallest window, 200 x 150 px less one block
FRAME_W, FRAME_H, FRAME_FULL, FRAME_SIDE = 12, 9, 0.80, 0.60      # with 0.70 and 0.50 a notice that went was a frame
FADE_ALIKE = 0.90        # neighbouring differences to the memory point the same way,
FADE_RISES = 6           # and grow by this many grey levels over the three pictures
FADE_NS = 1_000_000_000  # the slowest fade; three pictures that lie further apart show no fade
FADE_RESTS = 2           # and then its look has held for so many pictures: a window stops, a drifting cloud goes on
SHOWS_SIZE, SHOWS_ALIKE = 0.15, 0.40        # an older picture that shows a window which is still fading in
CHAT_ALIKE = 0.85        # the same where most of it lies under a mask: the older lines of a chat are a little like the new ones
SAME_WINDOW = 0.3        # a region and an overlay are one window when they share this much of the smaller of the two
HOLDS_NS = 400_000_000   # under a mask a tracked overlay goes on only with blocks that hold their look since so near its age
WORLD_LEFT, WORLD_ALIKE = 0.35, 0.60        # a window has gone: what is left of its difference to the world, and how like it
WORLD_KEEPS = 0.6        # after a hole: behind a window that shows less of it than this the world does not count as seen
NO_PATTERN = 1.0         # grey levels squared: a place that varies by less has one colour, and no scene to compare
SAME_CLOUD = 0.5         # what may still be a cloud was the window, fading in, when they share this much of the box round both
MISSES = 3               # pictures in a row in which an overlay stays listed without a region
MEMORY_KNOWN = 0.80      # below it a place is undecided
OUTSIDE_MASKS = 20       # so many evidence blocks of a window lie outside all masks: a busy chat or gauge alone is none

# The rune panel (2.8). Its place is known from the box of the panel model, which is the arrow field alone: the text band
# stands above it, and the whole is wider.
PANEL_WIDE, PANEL_ABOVE, PANEL_BELOW, PANEL_EDGE = 0.95, 1.9, 0.25, 16     # parts of the box's width and height; game px
ARROWS_LARGEST = (480, 130)                   # game px; the real boxes are 394 to 411 x 80 to 96
PANEL_INSIDE = 0.9                            # so much of an overlay lies in the panel's area
CALL_LATE_NS = 300_000_000                    # first seen at most this long after the call: it is what the caller saw
HOLE_NS = 500_000_000                         # two neighbouring pictures further apart than this: a hole (rune burst)
HOLE_AFTER_CALL_NS = 600_000_000              # a hole that begins at most this long after the call belongs to it
CALL_SHOWS = 0.5                              # the picture of the call shows the overlay: size and likeness of the look
CLOSED_SHOWS = 0.5                            # the panel has closed: so many of its blocks show the world of then again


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


class NoWindows:
    """The `WindowFinder` that looks for nothing. It cannot see the title bar either, so with it `unsure` always has a
    reason and no key goes out."""

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        return WindowLook((), None, False)

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        pass


def game_grey(game: np.ndarray, into: np.ndarray | None = None) -> np.ndarray:
    """The game picture grey, 1360 x 768 (its last 6 columns are left out); `into` is written over."""
    if game.shape != (768, 1366, 3):          # resize would stretch it, and the title would silently not be found
        raise ValueError(f"the game picture is {game.shape}, not (768, 1366, 3)")
    return cv2.cvtColor(game[:, :1360], cv2.COLOR_BGR2GRAY, dst=into)


def _half(grey: np.ndarray, into: np.ndarray | None = None) -> np.ndarray:
    return cv2.resize(grey, (680, 384), dst=into, interpolation=cv2.INTER_AREA)


def half_grey(game: np.ndarray, into: np.ndarray | None = None) -> np.ndarray:
    """The game picture grey and at half size, 680 x 384; `into` is written over."""
    return _half(game_grey(game), into)


@dataclass(frozen=True)
class TitleHit:
    """The best match of one picture, whatever its score."""

    score: float
    crop: int                         # which of the four crops
    x: int                            # half-size px
    y: int


class TitlePicture:
    """Looks for a title in a half-size picture. Halving mixes px in pairs, so a crop fits only where the window stands
    at the same odd or even place; four crops, cut 0 or 1 px further right and down, cover all places."""

    def __init__(self, path: Path) -> None:
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"the title picture {path} is missing or cannot be read")
        grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        self.size = (grey.shape[1], grey.shape[0])
        w, h = (self.size[0] - 1) // 2, (self.size[1] - 1) // 2
        self._cuts = [(dx, dy) for dy in (0, 1) for dx in (0, 1)]
        self._crops = [cv2.resize(grey[dy:dy + 2 * h, dx:dx + 2 * w], (w, h), interpolation=cv2.INTER_AREA)
                       for dx, dy in self._cuts]

    def best(self, half: np.ndarray) -> TitleHit:
        hits = []
        for number, crop in enumerate(self._crops):
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(half, crop, cv2.TM_CCOEFF_NORMED))
            hits.append(TitleHit(float(score), number, int(x), int(y)))
        return max(hits, key=lambda hit: hit.score)

    def score_at(self, half: np.ndarray, hit: TitleHit) -> float:
        """The score of the same crop at the same place in another picture."""
        crop = self._crops[hit.crop]
        h, w = crop.shape
        patch = half[hit.y:hit.y + h, hit.x:hit.x + w]
        return float(cv2.matchTemplate(patch, crop, cv2.TM_CCOEFF_NORMED)[0, 0])

    def place(self, hit: TitleHit) -> tuple[int, int]:
        """Top left of the whole title in game px."""
        dx, dy = self._cuts[hit.crop]
        return 2 * hit.x - dx, 2 * hit.y - dy


@dataclass(frozen=True)
class _TitleSeen:
    place: tuple[int, int]            # game px, where it was seen last
    first_seen_ns: int
    listed: bool                      # shown by two pictures
    missed: bool                      # not found in the last picture


class _Kept(NamedTuple):
    t_ns: int
    half: np.ndarray
    shift: tuple[int, int] | None     # how far the world moved since the picture before, game px; None = a jump


@dataclass
class _Call:
    """One `expect` call, from the first picture after it until `until_ns`."""

    area: Box                         # game px
    t_ns: int                         # the first picture after the call; never a clock, so that a replay answers the same
    until_ns: int
    half: np.ndarray                  # that picture,
    look: tuple[np.ndarray, np.ndarray] | None            # and how it differs from the memory (`_Search.look_of`);
    world: np.ndarray | None                              # that memory: what the panel covers,
    blocks: np.ndarray                                    # and the blocks of the area that differ from it
    closed: bool = False              # the world stood there again: what comes now is another window, however like the panel
    first_seen: set[int] = field(default_factory=set)     # of overlays that count as the panel: after a hole, or by look


class _Listed(NamedTuple):
    box: Box                          # in blocks
    first_seen_ns: int
    missed: int                       # pictures in a row without a region
    sure: bool                        # a window for the run too; False = it may still be a cloud (`FADE_RESTS`)
    behind: np.ndarray | None = None  # the picture before it, half size; None: the camera has moved since


def _same(a: np.ndarray, b: np.ndarray) -> np.ndarray:
    """Per block: two half-size pictures show the same there."""
    _, differs = cv2.threshold(cv2.absdiff(a, b), GREY_STEP, 255, cv2.THRESH_BINARY)
    return cv2.resize(differs, (GRID_W, GRID_H), interpolation=cv2.INTER_AREA) <= _SAME_LIMIT


def _unlike(a: np.ndarray, b: np.ndarray, keeps: float = 0.0) -> np.ndarray:
    """The blocks that lie in some square of 3 x 3 blocks where picture `a` does not show the scene of `b`. Brighter, darker
    or behind another cloud it is the same scene; `keeps` is the share of its contrast that `a` must still show. A place of
    one colour shows the same only when it still has one colour, as bright as before."""
    def mean(values: np.ndarray) -> np.ndarray:
        return cv2.blur(_mean(values), (3, 3))

    a, b = a.astype(np.float32), b.astype(np.float32)
    mean_a, mean_b = mean(a), mean(b)
    spread_a, spread_b = np.maximum(mean(a * a) - mean_a ** 2, 0), np.maximum(mean(b * b) - mean_b ** 2, 0)
    both = mean(a * b) - mean_a * mean_b
    alike = np.where(np.minimum(spread_a, spread_b) >= NO_PATTERN,
                     (both >= WORLD_ALIKE * np.sqrt(spread_a * spread_b)) & (both >= keeps * spread_b),
                     (np.maximum(spread_a, spread_b) < NO_PATTERN) & (np.abs(mean_a - mean_b) <= GREY_STEP))
    return cv2.dilate((~alike).astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)


def _mean(values: np.ndarray) -> np.ndarray:
    return cv2.resize(values, (GRID_W, GRID_H), interpolation=cv2.INTER_AREA)


def _moved(picture: np.ndarray, shift: tuple[int, int]) -> np.ndarray:
    """The picture moved by whole px; what comes in from outside is 0."""
    (h, w), (dx, dy), out = picture.shape, shift, np.zeros_like(picture)
    if abs(dx) < w and abs(dy) < h:
        out[max(0, dy):h + min(0, dy), max(0, dx):w + min(0, dx)] = (
            picture[max(0, -dy):h - max(0, dy), max(0, -dx):w - max(0, dx)])
    return out


def _px(blocks: np.ndarray, block: int = BLOCK) -> np.ndarray:
    """A block mask as a px mask, 0 and 255; `block` px a side."""
    return cv2.resize(blocks.astype(np.uint8) * 255, (GRID_W * block, GRID_H * block), interpolation=cv2.INTER_NEAREST)


def _moved_blocks(blocks: np.ndarray, shift: tuple[int, int]) -> np.ndarray:
    """Blocks that lie wholly on moved blocks of the mask; the shift in game px."""
    (right, x), (down, y) = divmod(shift[0], 2 * BLOCK), divmod(shift[1], 2 * BLOCK)
    out = _moved(blocks, (right, down))
    if x:                                     # each block lies on two of the moved ones
        out &= _moved(blocks, (right + 1, down))
    if y:
        out &= _moved(blocks, (right, down + 1))
        if x:
            out &= _moved(blocks, (right + 1, down + 1))
    return out


class _Before:
    """The picture before, moved by any game px and then halved. Halving mixes px in pairs, so there are four half-size
    pictures of it, made when they are first asked for."""

    def __init__(self, grey: np.ndarray, half: np.ndarray) -> None:
        self._grey, self._halves = grey, {(0, 0): half}

    def moved(self, shift: tuple[int, int]) -> np.ndarray:
        odd = (shift[0] % 2, shift[1] % 2)
        if odd not in self._halves:
            self._halves[odd] = _half(_moved(self._grey, odd))
        return _moved(self._halves[odd], (shift[0] // 2, shift[1] // 2))


_WINDOW = cv2.createHanningWindow((GRID_W * 4, GRID_H * 4), cv2.CV_32F)


def _spectrum(half: np.ndarray) -> np.ndarray:
    small = cv2.resize(half, (GRID_W * 4, GRID_H * 4), interpolation=cv2.INTER_AREA).astype(np.float32)
    return np.fft.rfft2((small - cv2.blur(small, (15, 15))) * _WINDOW)


def _peaks(before: np.ndarray, now: np.ndarray) -> list[tuple[int, int]]:
    """The 4 likeliest shifts between two spectra, in game px."""
    h, w = GRID_H * 4, GRID_W * 4
    cross = now * np.conj(before)
    found = np.fft.irfft2(cross / (np.abs(cross) + 1e3), (h, w))
    found[[0, 0, 1, 0, -1], [0, 1, 0, -1, 0]] = -1                    # standing still
    out = []
    for _ in range(4):
        y, x = divmod(int(found.argmax()), w)
        found[max(0, y - 1):y + 2, max(0, x - 1):x + 2] = -1      # no wider: a far layer peaks 2 px beside a slow near one
        out.append((4 * (x if x < w // 2 else x - w), 4 * (y if y < h // 2 else y - h)))
    return out


def _cores(blocks: np.ndarray) -> np.ndarray:
    """The union of all boxes of the smallest window's size that are full enough."""
    counts = cv2.boxFilter(blocks.astype(np.float32), -1, (CORE_W, CORE_H), anchor=(0, 0), normalize=False,
                           borderType=cv2.BORDER_CONSTANT)
    full = (counts >= CORE_FULL * CORE_W * CORE_H - 1e-3).astype(np.uint8)
    full[GRID_H - CORE_H + 1:] = 0
    full[:, GRID_W - CORE_W + 1:] = 0
    return cv2.dilate(full, np.ones((CORE_H, CORE_W), np.uint8), anchor=(CORE_W - 1, CORE_H - 1)).astype(bool)


def _parts(union: np.ndarray) -> list[tuple[np.ndarray, Box]]:
    """(blocks, box) of each connected part."""
    count, labels, stats, _ = cv2.connectedComponentsWithStats(union.astype(np.uint8), connectivity=4)
    return [(labels == n, (int(x), int(y), int(x + w), int(y + h)))
            for n, (x, y, w, h, _) in enumerate(stats[1:count], start=1)]


def _frame(blocks: np.ndarray) -> Box | None:
    """The largest box whose outermost ring of blocks is a frame: a window whose inside moves."""
    rows = np.flatnonzero(blocks.sum(1) >= FRAME_SIDE * FRAME_W)
    columns = np.flatnonzero(blocks.sum(0) >= FRAME_SIDE * FRAME_H)
    if len(rows) < 2 or len(columns) < 2:
        return None
    # along[y, x] = blocks of row y left of x, down[y, x] = blocks of column x above y
    along = np.pad(np.cumsum(blocks, 1, dtype=np.int32), ((0, 0), (1, 0)))
    down = np.pad(np.cumsum(blocks, 0, dtype=np.int32), ((1, 0), (0, 0)))
    best, box = 0, None
    for y1 in rows:
        lower = rows[rows >= y1 + FRAME_H - 1]
        # Only columns that are full enough between the two rows can be a side: a few of up to 85, and the pairs of columns
        # are the cost of a look while the camera moves.
        side = down[np.ix_(lower + 1, columns)] - down[y1, columns] >= (FRAME_SIDE * (lower - y1 + 1))[:, None]
        for y2, full in zip(lower, side):
            sides, high = columns[full], y2 - y1 + 1
            if len(sides) < 2 or sides[-1] - sides[0] + 1 < FRAME_W or (sides[-1] - sides[0] + 1) * high <= best:
                continue
            x1, x2 = np.meshgrid(sides, sides, indexing="ij")         # both in the box, like y1 and y2
            wide = x2 - x1 + 1
            top, bottom = along[y1, x2 + 1] - along[y1, x1], along[y2, x2 + 1] - along[y2, x1]
            left, right = down[y2 + 1, x1] - down[y1, x1], down[y2 + 1, x2] - down[y1, x2]
            corners = (blocks[y1, x1] * 1 + blocks[y1, x2] + blocks[y2, x1] + blocks[y2, x2])
            good = ((wide >= FRAME_W) & (np.minimum(top, bottom) >= FRAME_SIDE * wide)
                    & (top + bottom + left + right - corners >= FRAME_FULL * (2 * (wide + high) - 4)))
            area = np.where(good, wide * high, 0)
            at = int(area.argmax())
            if area.flat[at] > best:
                best = int(area.flat[at])
                box = (int(x1.flat[at]), int(y1), int(x2.flat[at]) + 1, int(y2) + 1)
    return box


def _shows(now: np.ndarray, then: np.ndarray, size: float, alike: float) -> bool:
    """Two differences to the memory: the older one is at least `size` of the present one, and like it."""
    both, size_now, size_then = float(now @ then), float(now @ now) + 1, float(then @ then) + 1
    return both >= size * size_now and both >= alike * (size_now * size_then) ** 0.5


def _panel_area(box: Box) -> Box:
    """Where the whole rune panel lies, from the box of its arrow field."""
    y1, y2, w, h, middle = box[1], box[3], box[2] - box[0], box[3] - box[1], (box[0] + box[2]) / 2
    return (round(middle - PANEL_WIDE * w) - PANEL_EDGE, round(y1 - PANEL_ABOVE * h) - PANEL_EDGE,
            round(middle + PANEL_WIDE * w) + PANEL_EDGE, round(y2 + PANEL_BELOW * h) + PANEL_EDGE)


def _in(box: Box) -> tuple[slice, slice]:
    return np.s_[box[1]:box[3], box[0]:box[2]]


def _overlap(a: Box, b: Box) -> float:
    """How much of the smaller box the other one covers."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    smaller = min((a[2] - a[0]) * (a[3] - a[1]), (b[2] - b[0]) * (b[3] - b[1]))
    return w * h / smaller if w > 0 and h > 0 else 0.0


def _shared(a: Box, b: Box) -> float:
    """How much of the box round both of them the two boxes share."""
    w, h = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    both = (max(a[2], b[2]) - min(a[0], b[0])) * (max(a[3], b[3]) - min(a[1], b[1]))
    return w * h / both if w > 0 and h > 0 else 0.0


def _blocks_of(box: Box) -> tuple[slice, slice]:
    """The blocks that a box in game px touches."""
    x1, y1, x2, y2 = box
    return np.s_[max(0, y1 // 16):max(0, -(-y2 // 16)), max(0, x1 // 16):max(0, -(-x2 // 16))]


class _Search:
    """Windows of any look: something else was calmly visible there before, what is there now came without the world
    bringing it, and it stands still. One value per block; px are kept for the memory and the anchor look only.

    Under a mask (`~free`) lies a part of the HUD: it does not move with the world, so its memory is neither moved nor
    lost, rule 2 has nothing to add there, and it counts in no share of the camera. Else it is evidence like any other."""

    def __init__(self, masks: Sequence[Box]) -> None:
        self.free = np.ones((GRID_H, GRID_W), bool)
        for mask in masks:
            self.free[_blocks_of(mask)] = False
        self.free_count = max(1, int(self.free.sum()))
        self._masked_px = _px(~self.free, 2 * BLOCK).astype(bool)     # full size
        self._started = False
        self._tracked: list[_Listed] = []
        self.shift: tuple[int, int] | None = (0, 0)
        self.unclear = True                   # the last pair was a jump or a poor scroll, or there was no picture yet

    @property
    def listed(self) -> list[_Listed]:
        return [overlay for overlay in self._tracked if overlay.sure]

    def _start(self, grey: np.ndarray, half: np.ndarray, t_ns: int) -> None:
        shape = (GRID_H, GRID_W)
        self._memory_grey, self._memory = grey.copy(), half.copy()    # full size, because it moves by odd px too; and half
        self._anchor, self._first = half.copy(), half.copy()
        self._grey = grey.copy()                                      # the picture before, full size
        self.known = np.ones(shape, bool)                             # the memory is valid here
        self._since = np.full(shape, t_ns, np.int64)                  # when the block took its present look (the anchor)
        self._since_picture = np.zeros(shape, np.int32)               # the same as a picture number
        self._came_new = np.zeros(shape, bool)
        self._in_scroll = np.zeros(shape, bool)                       # it came while the world scrolled
        self._faded = np.zeros(shape, bool)                           # rule 5 has seen it fade in
        self._fixed = np.zeros(shape, np.int32)                       # rule 2: scrolls through which it stood
        self._way = np.zeros((*shape, 2), np.int32)                   # how far the world has gone since then, game px
        self._hud = np.zeros(shape, bool)                             # its first look has stood while the world moved
        self._waiting = np.zeros(shape, bool)                         # lost its memory in a jump or a poor scroll,
        self._lost_ns = np.zeros(shape, np.int64)                     # then,
        self._calm = np.zeros(shape, np.int32)                        # and has been still in so many pictures since
        self._shifts: list[tuple[int, int]] = []                      # of the pair before
        self._spectrum: np.ndarray | None = None
        self._picture = 0
        self._started, self.unclear = True, False

    def step(self, grey: np.ndarray, half: np.ndarray, t_ns: int, ring: Sequence[_Kept]) -> None:
        """One picture, full size and halved; `ring` holds the ones before it, the newest last."""
        if not self._started:
            self._start(grey, half, t_ns)
            return
        self._picture += 1
        before, free = _Before(self._grey, ring[-1].half), self.free
        still = _same(half, ring[-1].half)
        shift, moved, out = self._scroll(half, before, still)
        changed = ~still & ~moved & ~out
        hole = t_ns - ring[-1].t_ns > HOLE_NS
        if hole:
            # Meanwhile clouds drift on everywhere: a place that shows the same scene has nothing new. Asked before the
            # jump: counted as new they make a jump of a big window, and it would be learned as the world.
            drifted = int((changed & free).sum()) > JUMP_ALL * self.free_count
            changed &= _unlike(half, before.moved(shift), WORLD_KEEPS)
            if drifted:       # behind heavy clouds the scene itself is not seen again in some places: tatters, no window
                changed = cv2.morphologyEx(changed.astype(np.uint8), cv2.MORPH_OPEN, np.ones((SOLID, SOLID), np.uint8)).astype(bool)
        new = changed & free
        # The last step of a fade changes only a part of the window's blocks; the others came just before.
        came = still & self._came_new & free & (t_ns - self._since <= WAIT_NS)
        boxes = self._window_boxes(new, new | came)
        jump = (int(new.sum()) > (JUMP_HOLE if hole else JUMP_ALL) * self.free_count and boxes is None
                and all(new[part].sum() > JUMP_PART * free[part].sum() for part in _PARTS))
        if jump:
            shift, moved, out = (0, 0), np.zeros_like(still), np.zeros_like(still)
        scroll = shift != (0, 0)
        unexplained = new if boxes is None else new & ~boxes
        poor = scroll and int(unexplained.sum()) > (1 - EXPLAINED) * self.free_count
        self.shift, self.unclear = None if jump else shift, jump or poor

        self._count_fixed(before, still, shift)
        if scroll:
            self._memory_grey, self.known = self._memory_moved(shift)
            self._memory = _half(self._memory_grey)
        self._note_changes(half, t_ns, still, changed, scroll)
        self._note_closed(half, ring, scroll)
        # What may still be a cloud keeps its memory in a jump, but does not freeze it.
        covered, kept = self._covered(self.listed), self._covered(self._tracked)
        if jump:
            self._forget(~still & ~kept, t_ns)
        elif poor:
            self._forget(unexplained & ~kept, t_ns)
        differs = self.known & ~_same(half, self._memory)
        if poor:
            old = still & self._came_new & differs & ~kept & (t_ns - self._since > WAIT_NS)
            self._forget(old, t_ns)
            differs &= self.known
        fades = np.zeros_like(still) if jump else self._note_fades(half, t_ns, ring, shift, differs)
        # A listed window's blocks stay evidence when a jump or a scroll takes the memory under them.
        shows = differs | (covered & ~self.known)
        # A scroll carries the world's memory under the HUD, so the HUD that an effect gives free again differs from it.
        as_first, stood = _same(half, self._first), still & (self._fixed >= 2)
        self._hud |= stood & as_first
        evidence = ((still & self._came_new & shows) | fades) & ~(self._hud & as_first)
        # A chat goes on changing under an overlay, a window keeps its look.
        alive = np.zeros_like(still)
        for overlay in self._tracked:
            alive[_in(overlay.box)] |= np.abs(self._since[_in(overlay.box)] - overlay.first_seen_ns) > HOLDS_NS
        alive &= evidence & ~free & ~self._faded
        evidence &= ~alive
        fixed = stood & free & ~as_first
        regions = self._regions(evidence, fixed, covered)
        gone = (self.known & ~differs) | moved | out
        rests = ~self._faded | (self._picture - self._since_picture >= FADE_RESTS)
        sure = regions if rests[evidence].all() else self._regions(evidence & rests, fixed, covered)
        self._tracked = self._list(regions, sure, evidence, fixed, gone, alive, half, t_ns, ring)

        if not jump:
            wait_over = ~self._waiting | ((t_ns - self._lost_ns >= WAIT_NS) & (self._calm >= 2))
            settled = still & (t_ns - self._since >= SETTLED_NS)
            for blocks, _ in sure:
                settled &= ~blocks
            enters = (~self.known & still & wait_over) | moved | out | settled
            enters &= ~covered & ~self._covered(self.listed)
            np.copyto(self._memory, half, where=_px(enters).astype(bool))
            np.copyto(self._memory_grey, grey, where=_px(enters, 2 * BLOCK).astype(bool))
            self.known |= enters
            self._waiting &= ~enters
        np.copyto(self._grey, grey)

    def _memory_moved(self, shift: tuple[int, int]) -> tuple[np.ndarray, np.ndarray]:
        """(memory at full size, where it is valid) after the world has moved by `shift`; the HUD under a mask stays."""
        grey, masked = _moved(self._memory_grey, shift), ~self.free
        np.copyto(grey, self._memory_grey, where=self._masked_px)
        return grey, (_moved_blocks(self.known & self.free, shift) & self.free) | (self.known & masked)

    def look_of(self, half: np.ndarray) -> tuple[np.ndarray, np.ndarray] | None:
        """(how the picture differs from the memory, where that is valid); None before the first picture."""
        return (cv2.subtract(half, self._memory, dtype=cv2.CV_32F), self.known.copy()) if self._started else None

    def same_look(self, box: Box, half: np.ndarray, older: tuple[np.ndarray, np.ndarray]) -> bool:
        """What stands in `box` (blocks) differs from the memory as it did in an older picture."""
        blocks = np.zeros_like(self.known)
        blocks[_in(box)] = True
        px = _px(blocks & self.known & older[1]).astype(bool)
        return bool(px.any()) and _shows(half[px].astype(np.float32) - self._memory[px], older[0][px], CALL_SHOWS, CALL_SHOWS)

    # --- did the world move? ------------------------------------------------------------------------------------------

    def _scroll(self, half: np.ndarray, before: _Before,
                still: np.ndarray) -> tuple[tuple[int, int], np.ndarray, np.ndarray]:
        """(shift of the world, blocks a shift explains, blocks that came in from outside the picture)."""
        none = np.zeros_like(still)
        last, self._shifts = self._shifts, []
        spectrum, self._spectrum = self._spectrum, None
        stands = int((still & self.free).sum()) / self.free_count
        # After a scroll the last step may be so small that the picture seems to stand.
        if stands >= STANDS and (not last or 1 - stands < SHIFT_SHARE):
            return (0, 0), none, none
        layers: list[tuple[int, tuple[int, int], np.ndarray]] = []
        explained = still & self.free
        looked: set[tuple[int, int]] = {(0, 0)}

        def explains_enough(candidate: tuple[int, int], beside: Sequence[tuple[int, int]] = _BESIDE) -> bool:
            nonlocal explained
            tried: dict[tuple[int, int], np.ndarray] = {}

            def look(around: tuple[int, int], steps: Sequence[tuple[int, int]]) -> None:
                for dx, dy in steps:
                    shift = (around[0] + dx, around[1] + dy)
                    if shift not in looked:
                        looked.add(shift)
                        tried[shift] = _same(half, before.moved(shift)) & ~still & self.free

            look(candidate, beside)
            near = max(tried, key=lambda one: int((tried[one] & ~explained).sum()), default=None)
            if near is not None and (tried[near] & ~explained).sum() >= SHIFT_BLOCKS // 2:
                look(near, _NEXT)             # beside an odd shift the even ones fit about a third of the blocks
            while tried:                      # more than one can count: a near layer moves by 2 px while a far one moves by 1
                shift = max(tried, key=lambda one: int((tried[one] & ~explained).sum()))
                alike = tried.pop(shift)
                if (alike & ~explained).sum() < SHIFT_BLOCKS:
                    break
                layers.append((int(alike.sum()), shift, alike))
                explained = explained | alike
            return int(explained.sum()) >= EXPLAINED * self.free_count

        if not (any(explains_enough(shift) for shift in last) or explains_enough((0, 0), _EASING)):
            self._spectrum = _spectrum(half)
            for shift in _peaks(_spectrum(before.moved((0, 0))) if spectrum is None else spectrum, self._spectrum):
                if explains_enough(shift):
                    break
        if not layers:
            return (0, 0), none, none
        layers.sort(key=lambda layer: -layer[0])
        if layers[0][0] < SHIFT_SHARE * self.free_count:
            return (0, 0), none, none
        self._shifts = [shift for _, shift, _ in layers]
        moved = explained & ~still
        furthest = max(self._shifts, key=lambda shift: abs(shift[0]) + abs(shift[1]))
        inside = _moved_blocks(np.ones_like(still), furthest)
        return layers[0][1], moved, ~inside & ~still & ~moved & self.free

    def _window_boxes(self, new: np.ndarray, window: np.ndarray) -> np.ndarray | None:
        """The blocks of one or two big windows, when they alone explain what is new; else None."""
        boxes = np.zeros_like(new)
        for _, box in _parts(_cores(new)):
            if window[_in(box)].sum() < BOX_FULL * (box[2] - box[0]) * (box[3] - box[1]):
                return None
            boxes[_in(box)] = True
        if not boxes.any():
            return None
        outside = self.free & ~cv2.dilate(boxes.astype(np.uint8), np.ones((3, 3), np.uint8)).astype(bool)
        count = int(outside.sum())
        if count < BOX_OUTSIDE * self.free_count or (new & outside).sum() > (1 - EXPLAINED) * count:
            return None
        return boxes

    # --- the values per block -----------------------------------------------------------------------------------------

    def _count_fixed(self, before: _Before, still: np.ndarray, shift: tuple[int, int]) -> None:
        """Rule 2: it stood while the world moved, and would have changed if it belonged to the world. On Hong's farming
        path the camera moves 10 to 25 px per picture, so the way since the block took its present look counts too. A
        jump adds nothing to it: nobody knows how far that was."""
        px = max(abs(shift[0]), abs(shift[1]))
        if px >= FIXED_PX:
            textured = ~_same(before.moved((0, 0)), before.moved(shift))
            self._fixed[still & textured] += 2 if px >= 2 * FIXED_PX else 1
        self._way += shift
        if not 0 < px < 2 * FIXED_PX:         # a longer step has just given its answer; asked twice, a pale sky is a window
            return
        far = still & self.free & (self._fixed < 2) & (np.abs(self._way).max(2) >= 2 * FIXED_PX)
        ways, counts = np.unique(self._way[far], axis=0, return_counts=True)
        for x, y in ways[counts >= WAY_BLOCKS]:
            would_change = ~_same(self._anchor, _moved(self._anchor, (int(x) // 2, int(y) // 2)))
            self._fixed[far & would_change & (self._way == (x, y)).all(2)] = 2

    def _note_changes(self, half: np.ndarray, t_ns: int, still: np.ndarray, new: np.ndarray,
                      scroll: bool) -> None:
        self._calm = np.where(still, self._calm + 1, 0)
        self._faded &= still
        changed = ~(still & _same(half, self._anchor))
        self._since[changed] = t_ns
        self._since_picture[changed] = self._picture
        self._came_new[changed] = (new | self._faded)[changed]
        self._in_scroll[changed] = scroll
        self._fixed[changed] = 0
        self._way[changed] = 0
        np.copyto(self._anchor, half, where=_px(changed).astype(bool))

    def _note_closed(self, half: np.ndarray, ring: Sequence[_Kept], scroll: bool) -> None:
        """What a window gives free changes at once, as a window does when it comes. Where clouds have drifted on behind it
        it is not what the memory holds either. But it did not come, it was there before: so when a tracked overlay has
        gone, its place is not new, and nothing that is listed there later has its age."""
        if scroll:
            self._tracked = [overlay._replace(behind=None) for overlay in self._tracked]
        left = []
        for overlay in self._tracked:
            free = self._given_free(overlay, half, ring)
            if free is None:
                left.append(overlay)
            else:
                self._came_new[free] = self._faded[free] = False
        self._tracked = left

    def _given_free(self, overlay: _Listed, half: np.ndarray, ring: Sequence[_Kept]) -> np.ndarray | None:
        """The blocks that show the world again when the overlay has gone, else None. It has gone when little is left of its
        difference to the world before it, and that world is seen again, as a whole or in half of the blocks. A window that
        only changes its look, or another one of its size in its place, shows no world. A smaller one may stand in a part
        of the place: its blocks are not given free."""
        x1, y1, x2, y2 = (BLOCK * v for v in overlay.box)
        place, behind = np.s_[y1:y2, x1:x2], self._memory if overlay.behind is None else overlay.behind
        world, now = behind[place].astype(np.float32), half[place].astype(np.float32)
        largest = max((float(np.square(kept.half[place] - world).mean()) for kept in ring
                       if kept.t_ns >= overlay.first_seen_ns), default=0.0)
        if np.square(now - world).mean() > WORLD_LEFT * largest:
            return None
        free = self._covered([overlay]) & ~_unlike(half, behind)
        now, world = now - now.mean(), world - world.mean()
        spread_now, spread_world = float((now * now).mean()), float((world * world).mean())
        whole = (min(spread_now, spread_world) >= NO_PATTERN
                 and float((now * world).mean()) >= WORLD_ALIKE * (spread_now * spread_world) ** 0.5)
        return free if whole or free[_in(overlay.box)].mean() >= 0.5 else None

    def _forget(self, blocks: np.ndarray, t_ns: int) -> None:
        blocks = blocks & self.free
        self.known &= ~blocks
        self._waiting |= blocks
        self._lost_ns[blocks] = t_ns
        self._calm[blocks] = 0

    def _note_fades(self, half: np.ndarray, t_ns: int, ring: Sequence[_Kept], shift: tuple[int, int],
                    differs: np.ndarray) -> np.ndarray:
        """Rule 5: picture = memory + a x (window - memory) with a rising share a, in three pictures in a row. It has to
        rise by `FADE_RISES`: a HUD whose memory a scroll carried away differs all the time, and slow fog rises by about
        1 level per picture. A cloud that drifts over a rock rises as fast as a window, but it never comes to rest: so an
        overlay is `sure` only by blocks that have held their look for `FADE_RESTS`. Until then it is tracked, so that a
        jump during the fade takes neither its memory nor its age."""
        if (len(ring) < 2 or t_ns - ring[-2].t_ns > FADE_NS or shift != (0, 0) or ring[-1].shift != (0, 0)
                or not differs.any()):
            return np.zeros_like(differs)
        steps = [cv2.subtract(picture, self._memory, dtype=cv2.CV_32F)
                 for picture in (ring[-2].half, ring[-1].half, half)]
        sizes = [_mean(step * step) for step in steps]
        rises = np.sqrt(sizes[2]) - np.sqrt(sizes[0]) >= FADE_RISES
        fades = differs & (sizes[2] >= sizes[1]) & (sizes[1] >= sizes[0]) & rises
        for n in (0, 1):
            fades &= _mean(steps[n] * steps[n + 1]) >= FADE_ALIKE * np.sqrt(sizes[n] * sizes[n + 1] + 1)
        self._came_new |= fades
        self._faded |= fades
        return fades

    # --- from blocks to overlays --------------------------------------------------------------------------------------

    def _covered(self, overlays: Sequence[_Listed]) -> np.ndarray:
        blocks = np.zeros((GRID_H, GRID_W), bool)
        for overlay in overlays:
            blocks[_in(overlay.box)] = True
        return blocks

    def _regions(self, evidence: np.ndarray, fixed: np.ndarray, covered: np.ndarray) -> list[tuple[np.ndarray, Box]]:
        """(blocks, box) of each region. A sky that never moves is given free by a scroll piece by piece, a window comes at
        once: so what rule 2 found, and what came while the world scrolled, counts together only when it came within one
        picture. Under an overlay everything counts. `OUTSIDE_MASKS` keeps a chat or a gauge from being a window."""
        loose = evidence & (covered | ~self._in_scroll)
        tied = (evidence | fixed) & ~loose
        groups = [loose] + [loose | (tied & ((self._since_picture == n) | (self._since_picture == n + 1)))
                            for n in np.unique(self._since_picture[tied])]
        union = np.zeros_like(evidence)
        for group in groups:
            union |= _cores(group)
            rest = group & ~union
            while (box := _frame(rest)) is not None:
                union[_in(box)] = True
                rest[_in(box)] = False
        shown = evidence | fixed
        regions = []
        for blocks, _ in _parts(union):
            if (shown & blocks & self.free).sum() < OUTSIDE_MASKS:
                continue
            rows, columns = np.flatnonzero((shown & blocks).any(1)), np.flatnonzero((shown & blocks).any(0))
            regions.append((blocks, (int(columns[0]), int(rows[0]), int(columns[-1]) + 1, int(rows[-1]) + 1)))
        return regions

    def _list(self, regions: list[tuple[np.ndarray, Box]], sure: list[tuple[np.ndarray, Box]], evidence: np.ndarray,
              fixed: np.ndarray, gone: np.ndarray, alive: np.ndarray, half: np.ndarray, t_ns: int,
              ring: Sequence[_Kept]) -> list[_Listed]:
        listed, found = [], []
        for region in regions:
            # What may still be a cloud beside a window makes the window neither larger nor older.
            windows = [one for one in sure if _overlap(one[1], region[1]) >= SAME_WINDOW]
            found += [(*one, True) for one in windows] or [(*region, False)]
        for blocks, box, is_sure in found:
            before = [o for o in self._tracked if _overlap(o.box, box) >= SAME_WINDOW]
            if is_sure:
                before = [o for o in before if o.sure or _shared(o.box, box) >= SAME_CLOUD]
            is_sure = is_sure or any(o.sure for o in before)
            by_look, by_scroll = blocks & evidence, blocks & fixed
            if before:
                first_ns = min(o.first_seen_ns for o in before)
            elif by_scroll.sum() > by_look.sum():
                first_ns = int(np.median(self._since[by_scroll]))
            else:
                # What makes a core without the masks is no chat.
                outside = int((by_look & self.free).sum())
                chat = outside < min(int(by_look.sum()) - outside, CORE_FULL * CORE_W * CORE_H)
                first_ns = (self._first_shown(by_look & ~self.free, half, t_ns, ring, CHAT_ALIKE) if chat else
                            self._first_shown(by_look, half, t_ns, ring, SHOWS_ALIKE))
            if first_ns < t_ns:               # one picture cannot tell a window from a skill effect
                behind = before[0].behind if before else next(
                    (kept.half.copy() for kept in reversed(ring) if kept.t_ns < first_ns), None)
                listed.append(_Listed(box, first_ns, 0, is_sure, behind))
        for old in self._tracked:
            place = _in(old.box)
            if (old.missed < MISSES and not any(_overlap(old.box, box) >= SAME_WINDOW for _, box in regions)
                    and gone[place].mean() < 0.5 and alive[place].sum() < OUTSIDE_MASKS):
                listed.append(old._replace(missed=old.missed + 1))
        return listed

    def _first_shown(self, blocks: np.ndarray, half: np.ndarray, t_ns: int, ring: Sequence[_Kept], alike: float) -> int:
        """The stamp of the oldest picture without a break that shows the window which now stands in `blocks`."""
        first_ns, back = t_ns, self.shift     # back: how far the world has moved since the older picture
        for older in reversed(ring):
            if _same(older.half, half)[blocks].mean() < 0.5 and not self._fading(blocks, half, older.half, back, alike):
                break
            first_ns = older.t_ns
            back = None if back is None or older.shift is None else (back[0] + older.shift[0], back[1] + older.shift[1])
        return first_ns

    def _fading(self, blocks: np.ndarray, half: np.ndarray, older: np.ndarray, back: tuple[int, int] | None,
                alike: float) -> bool:
        """The older picture already differs from what the memory was then, the way the present one does."""
        if back is None:
            return False
        memory, known = self._memory, blocks & self.known
        if back != (0, 0):
            grey, valid = self._memory_moved((-back[0], -back[1]))
            memory, known = _half(grey), known & valid
        if not known.any():
            return False
        px = _px(known).astype(bool)
        return _shows(half[px].astype(np.float32) - self._memory[px], older[px].astype(np.float32) - memory[px],
                      SHOWS_SIZE, alike)


class OverlayFinder:
    """The `WindowFinder` of a run: the Lie Detector's window by its title, and any window of at least 200 x 150 px that
    comes while the finder looks. The two know nothing of each other, so one window can be listed twice."""

    def __init__(self, masks: Sequence[Box] = (), layout: HudLayout | None = None,
                 known: KnownWindows = KnownWindows()) -> None:
        """`masks` in game px; `layout` for the title bar, which is not read without one. Raises ValueError when the
        title picture is missing: no run starts without it."""
        self._masks, self._layout = tuple(masks), layout
        self._windows = known
        self._known: dict[tuple[int, Box], KnownWindow] = {}      # the listed overlays that show one, by age and box
        self._title = TitlePicture(LIE_DETECTOR_TITLE)
        self._title_seen: _TitleSeen | None = None
        self._search = _Search(self._masks)
        self._minimap_seen = False                                # in this picture or an older one
        self._ring: deque[_Kept] = deque()                        # the newest last
        self._away: tuple[_Search, deque[_Kept]] | None = None    # what was known before something covered the game
        self._hidden = False                                      # a picture since then did not show the game as it stood
        self._in_front = False                                    # the title bar was active once
        self._grey: np.ndarray | None = None                      # full size, written over by every picture
        self._corner = (0, 0)                                     # screen px of the game picture's top left
        self._expect_lock = threading.Lock()                      # never held during look
        self._expected: tuple[Box, int] | None = None             # a call that no picture has taken up yet
        self._call: _Call | None = None                           # not in `_search` or `_ring`: these can go back
        self._last_ns: int | None = None                          # the picture before, whatever it showed

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        if cut is None:
            return WindowLook((), None, False)
        # The oldest picture's array takes the new one, so that a run does not allocate one per picture.
        spare = self._ring.popleft().half if len(self._ring) == RING else None
        self._grey = game_grey(cut.bgr[cut.game_y:], self._grey)
        half = _half(self._grey, spare)
        self._title_seen = self._look_for_title(half, cut.t_ns)
        title_active = None if self._layout is None else read_title(cut.bgr[:cut.game_y], self._layout)
        if title_active and not self._in_front:
            self._start_again()
        if self._minimap_seen:
            self._keep_or_go_back(anchored, half)
        # What the search saw first is the HUD to it, so it starts when no window covers the minimap: else the minimap
        # that such a window gives free would be a window for as long as it stands.
        self._minimap_seen |= anchored
        if self._minimap_seen:
            self._search.step(self._grey, half, cut.t_ns, self._ring)
        self._ring.append(_Kept(cut.t_ns, half, self._search.shift))
        self._corner = left, top = int(cut.origin[0]), int(cut.origin[1] + cut.game_y)
        self._follow_call(half, cut.t_ns)
        overlays, seen, known = [], self._title_seen, {}
        if seen is not None and seen.listed:
            (x, y), (w, h) = seen.place, self._title.size
            overlays.append(Overlay((left + x, top + y, left + x + w, top + y + h), int(seen.first_seen_ns), "unknown",
                                    "lie_detector"))
        for found in self._search.listed:
            x1, y1, x2, y2 = (2 * BLOCK * v for v in found.box)
            kind, name = "unknown", ""
            if self._is_panel(found, half):
                kind = "rune_panel"
            elif entry := self._known_window(found, cut.bgr[cut.game_y:], (x1, y1, x2, y2)):
                known[found.first_seen_ns, found.box] = entry
                kind, name = entry.kind, entry.name
            overlays.append(Overlay((left + x1, top + y1, left + x2, top + y2), int(found.first_seen_ns), kind, name))
        self._known = known
        return WindowLook(tuple(overlays), title_active, any(overlay.kind == "death" for overlay in overlays))

    def _known_window(self, found: _Listed, game: np.ndarray, box: Box) -> KnownWindow | None:
        """Asked again in every picture that shows a window there. In the others the overlay is only still listed, for at
        most `MISSES` pictures: a notice that fades out keeps its name then."""
        return self._known.get((found.first_seen_ns, found.box)) if found.missed else self._windows.at(game, box)

    def _start_again(self) -> None:
        """The game is in front for the first time. What lay over it before (a terminal, a browser) is gone, and the game
        that it gives free would be a window for as long as it stands: the start would be refused, or the run end. Also
        when the title bar could not be read until now: a program that lies over it gives None. Once only: later a listed
        window must not be forgotten because another program was in front for a moment."""
        self._in_front = True
        self._search, self._away, self._minimap_seen = _Search(self._masks), None, False
        self._ring.clear()

    def _keep_or_go_back(self, anchored: bool, half: np.ndarray) -> None:
        """What the search learns while something covers the game is the cover, and when the game comes back the search
        would know nothing of it for 1.2 s, while the keys go on. So it goes back to what it knew before the cover. Its
        list does not: a window that covered the minimap itself keeps its age. Nor the title: it needs no memory.

        A reading that fails for a moment covers nothing: the game still shows what it showed. Going back then would only
        drop pictures, and what moved in them (monsters, her own look) would come at once and be listed as a window."""
        if not anchored:
            if self._away is None:
                ring = deque(kept._replace(half=kept.half.copy()) for kept in self._ring)  # `look` writes over the old ones
                self._away, self._hidden = (copy.deepcopy(self._search), ring), False
            same = _same(half, self._ring[-1].half)[self._search.free]  # the picture before: clouds add up
            self._hidden |= float(same.mean()) < STANDS
        elif self._away is not None:
            away, self._away = self._away, None
            if self._hidden:                              # else nothing covered the game: it looks on with what it has
                tracked = self._search._tracked
                self._search, self._ring = away
                self._search._tracked = tracked

    def undecided(self, box: Box) -> bool:
        """A window that opens now at `box` (screen px) may be missed: the last pair was a jump or a badly explained
        scroll, or too little is known of the place. For tests, asked on a finder that does not see the window."""
        if self._search.unclear:
            return True
        x, y = self._corner
        place = _blocks_of((box[0] - x, box[1] - y, box[2] - x, box[3] - y))
        known = self._search.known[place]
        return known.size == 0 or float(known.mean()) < MEMORY_KNOWN

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        """A box larger than any arrow field is passed over: every window inside it would count as the panel."""
        if box[2] - box[0] > ARROWS_LARGEST[0] or box[3] - box[1] > ARROWS_LARGEST[1]:
            return
        with self._expect_lock:
            self._expected = (box, until_ns)

    def _follow_call(self, half: np.ndarray, t_ns: int) -> None:
        """After `_search` has seen the picture. A call begins with the first picture after it, and that picture is kept:
        a see-through panel falls off the list when something moves behind it and comes back with a younger age."""
        with self._expect_lock:
            asked, self._expected = self._expected, None
        last_ns, self._last_ns = self._last_ns, t_ns
        if asked is not None:
            (x1, y1, x2, y2), until_ns = asked
            x, y = self._corner
            area, look = _panel_area((x1 - x, y1 - y, x2 - x, y2 - y)), self._search.look_of(half)
            world, blocks = None, np.zeros((GRID_H, GRID_W), bool)
            if look is not None:
                world = cv2.subtract(half, look[0], dtype=cv2.CV_8U)
                blocks[_blocks_of(area)] = True
                blocks &= look[1] & ~_same(half, world)
            self._call = _Call(area, t_ns, until_ns, half.copy(), look, world, blocks)
        call = self._call
        if call is None:
            return
        if call.world is not None and call.blocks.sum() >= OUTSIDE_MASKS and not call.closed:
            call.closed = bool(_same(half, call.world)[call.blocks].mean() >= CLOSED_SHOWS)
        if t_ns > call.until_ns:
            self._call = None
        elif last_ns is not None and t_ns - last_ns > HOLE_NS and 0 <= last_ns - call.t_ns <= HOLE_AFTER_CALL_NS:
            call.first_seen.add(t_ns)         # a panel that no picture had listed before the burst is first seen after it

    def _is_panel(self, found: _Listed, half: np.ndarray) -> bool:
        """The rune panel that `expect` spoke of: it lies in the panel's area, and it stood there at the call. An
        overlay that has counted as the panel once stays it: its arrows turn, and its look goes on changing."""
        call = self._call
        if call is None:
            return False
        x1, y1, x2, y2 = (2 * BLOCK * v for v in found.box)
        w, h = min(x2, call.area[2]) - max(x1, call.area[0]), min(y2, call.area[3]) - max(y1, call.area[1])
        if w <= 0 or h <= 0 or w * h < PANEL_INSIDE * (x2 - x1) * (y2 - y1):
            return False
        if found.first_seen_ns <= call.t_ns + CALL_LATE_NS or found.first_seen_ns in call.first_seen:
            return True
        if call.closed:                       # any dark window looks like the dark panel
            return False
        if _same(call.half, half)[_in(found.box)].mean() < CALL_SHOWS and not (
                call.look is not None and self._search.same_look(found.box, half, call.look)):
            return False
        call.first_seen.add(found.first_seen_ns)
        return True

    def _look_for_title(self, half: np.ndarray, t_ns: int) -> _TitleSeen | None:
        """The title after this picture. Found anywhere it is the same window, so that one that slides in, or the test
        that follows the warning, keeps its age. One picture without it is passed over, the second in a row ends it."""
        hit, seen = self._title.best(half), self._title_seen
        if hit.score < TITLE_FOUND:
            if seen is None or seen.missed:
                return None
            return _TitleSeen(seen.place, seen.first_seen_ns, seen.listed, missed=True)
        place = self._title.place(hit)
        if seen is not None:
            return _TitleSeen(place, seen.first_seen_ns, listed=True, missed=False)
        first_ns = t_ns
        for older in reversed(self._ring):
            if self._title.score_at(older.half, hit) < TITLE_FADING:
                break
            first_ns = older.t_ns
        return _TitleSeen(place, first_ns, listed=first_ns != t_ns, missed=False)


# --- python -m src.screen.windows -------------------------------------------------------------------------------------

@dataclass
class _Life:
    """One overlay of a recording, from the first picture that lists it to the last."""

    kinds: list[str]                  # in the order they came
    box: Box                          # the largest, px of the saved cut
    listed_ns: int
    last_ns: int
    pictures: int = 1


def _play(folder: Path, class_key: str) -> int:
    from src.screen.record import load_expects, load_pictures     # they import this module
    from src.screen.watch import HudWatch
    layout = load_layout(DEFAULT_LAYOUT).unwrap().for_class(class_key)
    watch = HudWatch(None, layout, on_state=lambda _: None, beat=lambda: None, on_error=print)     # only stepped
    lives: dict[tuple[str, int], _Life] = {}
    titles: Counter[bool | None] = Counter()
    start_ns, title = 0, "no picture yet"
    try:
        calls, frames = deque(load_expects(folder)), load_pictures(folder)
        for n, frame in enumerate(frames):
            start_ns = start_ns if n else frame.t_ns
            while calls and calls[0].t_ns < frame.t_ns:
                call = calls.popleft()
                watch.expect(call.kind, call.box, call.until_ns)
            state = watch.step(frame)
            titles[state.title_active] += 1
            if state.title_active != title:
                title = state.title_active
                print(f"{(frame.t_ns - start_ns) / 1e9:8.1f} s  title bar active: {title}")
            for seen in state.overlays:
                life = lives.setdefault((seen.name, seen.first_seen_ns), _Life([], seen.box, frame.t_ns, frame.t_ns, 0))
                life.last_ns, life.pictures = frame.t_ns, life.pictures + 1
                if seen.kind not in life.kinds:
                    life.kinds.append(seen.kind)
                if (seen.box[2] - seen.box[0]) * (seen.box[3] - seen.box[1]) > (
                        (life.box[2] - life.box[0]) * (life.box[3] - life.box[1])):
                    life.box = seen.box
    except FileNotFoundError as exc:
        print(f"no pictures in {folder}: {exc}", file=sys.stderr)
        return 1
    pictures = titles.total()
    print(f"{pictures} pictures, title bar active: "
          + ", ".join(f"{answer} {titles[answer]}" for answer in (True, False, None)))
    print(f"{len(lives)} overlays; times in s from the first picture")
    for (name, first_ns), life in lives.items():
        first, listed, last = ((t - start_ns) / 1e9 for t in (first_ns, life.listed_ns, life.last_ns))
        print(f"  first seen {first:8.1f}  listed {listed:8.1f} to {last:8.1f}  oldest {last - first:5.1f} s  "
              f"pictures {life.pictures:4d}  {' then '.join(life.kinds)}{f' ({name})' if name else ''}  box {life.box}")
    return 0


def _learn(folder: Path, at_s: Sequence[float], box: Box, name: str, kind: Literal["known", "death"]) -> int:
    from src.screen.record import load_pictures
    roots = Path(__file__).resolve().parents                       # a worktree lies inside the checkout that has them
    files = [next((root / path for root in roots if (root / path).is_file()), None) for path in LIE_DETECTOR_PICTURES]
    known, layout = load_windows(DEFAULT_WINDOWS), load_layout(DEFAULT_LAYOUT).unwrap()
    never = [picture for file in files if file is not None and (picture := cv2.imread(str(file))) is not None]
    if len(never) < len(LIE_DETECTOR_PICTURES):
        return _refused(f"the Lie Detector's pictures are not on this PC: {', '.join(LIE_DETECTOR_PICTURES)}")
    if isinstance(known, Failure):
        return _refused(known.failure())
    nearest: dict[float, tuple[float, ScreenFrame]] = {}
    start_ns = None
    try:
        for frame in load_pictures(folder):
            start_ns = frame.t_ns if start_ns is None else start_ns
            for at in at_s:
                off = abs((frame.t_ns - start_ns) / 1e9 - at)
                if at not in nearest or off < nearest[at][0]:
                    nearest[at] = off, frame
    except FileNotFoundError as exc:
        return _refused(f"no pictures in {folder}: {exc}")
    games = []
    for t_ns, frame in {frame.t_ns: frame for _, frame in nearest.values()}.items():      # two times may mean one picture
        place = find_game(frame.bgr, layout)
        if place is None or start_ns is None:
            return _refused(f"the picture at {(t_ns - (start_ns or 0)) / 1e9:.1f} s does not show the game")
        games.append(frame.bgr[place[1]:place[1] + layout.size[1], place[0]:place[0] + layout.size[0]])
    entry = learn(games, box, name=name, kind=kind, recording=folder.name, added=datetime.date.today().isoformat(),
                  known=known.unwrap(), never=never)
    if isinstance(entry, Failure):
        return _refused(entry.failure())
    add_window(DEFAULT_WINDOWS, entry.unwrap())
    print(f"{name}: {int(entry.unwrap().mask.sum())} px from {len(games)} pictures, written to {DEFAULT_WINDOWS}")
    return 0


def _refused(why: str) -> int:
    print(f"not learned: {why}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.screen.windows", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    play = commands.add_parser("play", help="list the overlays of a recording")
    play.add_argument("folder", type=Path, help="a recording, or a run folder with pictures/ in it")
    play.add_argument("--class-key", default="", help="the class whose masks and gauges count, as in the layout file")
    new = commands.add_parser("learn", help="add a notice of the game to the known windows")
    new.add_argument("folder", type=Path, help="as for play")
    new.add_argument("--at", type=float, nargs="+", required=True, help="seconds from the first picture")
    new.add_argument("--box", type=int, nargs=4, required=True, metavar=("X1", "Y1", "X2", "Y2"))
    new.add_argument("--name", required=True)
    new.add_argument("--kind", choices=("known", "death"), default="known")
    args = parser.parse_args(argv)
    if args.command == "learn":
        return _learn(args.folder, args.at, tuple(args.box), args.name, args.kind)
    return _play(args.folder, args.class_key)


if __name__ == "__main__":
    raise SystemExit(main())
