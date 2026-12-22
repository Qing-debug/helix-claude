"""The minimap dot finder (Feature D plan Task 2): where other players' dots are in one minimap frame.

A pure function over the shared frame (an RGB uint8 H x W x 3 array, `SharedInfo.minimap_frame`): no thread, no clock, no
key. `find_dots` turns the frame to HSV, takes each colour class's pixels, groups them into 8-connected blobs and keeps
the blobs that have the shape of one dot and the frame the game draws round its markers (`_is_framed`), which map art of
the same colour and size does not have. `counted` then keeps the classes that count as another player.

Colour classes (spec "Dot colours measured"; Task 1 found no Helix capture of another player yet, so these are the
screenshots' values, which Task 3 Step 6 may re-tune): a stranger's dot is red, a party member's is orange. The player's
own dot is yellow and is not a class: it never counts. Both counted by default (H124); the user can leave party
members out.

Where the plan is silent:
- The own-marker rule drops party blobs only. A red dot beside the player is a real stranger, so it is never dropped
  for standing near the own dot (`OWN_MARKER_CLASSES`).
- "Within 2 px" is the gap between two bounding boxes, in empty pixel columns or rows, the larger of the two axes
  (0 = touching or overlapping); the measurements of the plan's Own marker paragraph used the same gap.
- A frame with no blob of a class is not an error: the result is an empty list.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import NamedTuple

import cv2
import numpy as np

HsvRange = tuple[tuple[int, int, int], tuple[int, int, int]]


@dataclass(frozen=True)
class DotClass:
    """A colour class of dot. `ranges` are OpenCV HSV (H 0-179, S and V 0-255) lower and upper bounds, inclusive; a pixel
    is in the class when it is inside any range (two ranges for red, which wraps round H = 0)."""
    name: str
    ranges: tuple[HsvRange, ...]


DOT_CLASSES: tuple[DotClass, ...] = (
    DotClass("stranger", (((0, 150, 180), (6, 255, 255)), ((174, 150, 180), (179, 255, 255)))),
    DotClass("party", (((13, 150, 180), (23, 255, 255)),)),
)

# The bounds of one dot, in pixels of the blob's bounding box (PD195-PF-D1 = B; all starting values, Task 3 Step 6 may
# change them). A blob over MAX_SIDE is dropped, not split: there is no merged-blob rule.
MIN_SIDE = 4
MAX_SIDE = 12
MAX_ASPECT = 2.0
MIN_AREA = 12

# The own marker (plan Task 2, "Own marker and the orange diamond"): the player's own dot and the orange diamond icon
# that moves near it, whose core is in the party range. A party blob that touches or lies within OWN_NEAR_PX of an
# own-dot-sized blob of OWN_RANGE (the own dot's yellow, which the diamond's 1 px rim also has) is dropped. The yellow
# blob's minimums have a ceiling: OWN_MIN_AREA at most 20 (the rim's area) and OWN_MIN_SIDE at most 6 (the own dot's
# short side in Helix's frames), or the diamond's core comes back on the negatives. They are their own constants so that
# tuning the one-dot minimums above does not move them.
OWN_RANGE: HsvRange = ((24, 120, 140), (31, 255, 255))
OWN_MIN_SIDE = 4
OWN_MIN_AREA = 12
OWN_NEAR_PX = 2
OWN_MARKER_CLASSES: frozenset[str] = frozenset({"party"})

# The marker frame (DOTS275): the game draws every marker over the map as a colour core, a dark outline, then a light grey
# ring. Map art in a dot's colour has no such frame: lit orange rock breaks up into dot-sized party blobs with more rock
# round them. `_is_framed` looks outward from the blob's centre in FRAME_RAYS directions, up to FRAME_REACH px past the
# blob's last pixel. A direction is framed when it meets ring grey before a bright saturated pixel (more map art, or the
# orange diamond's yellow rim). Where another marker covers part of the dot, that marker's own ring is met. A direction
# that leaves the picture first is no evidence either way.
# The share of framed directions: at least 0.69 on the real dots measured (covered ones included), at most 0.44 on map art
# and pieces of the diamond. The share that also crosses the dark outline: at least 0.22 on those dots; it is what tells a
# dot from orange or red art on pale ground.
FRAME_RAYS = 32
FRAME_REACH = 5
MIN_FRAMED = 0.56
MIN_OUTLINED = 0.12
RING_MAX_S = 90
RING_MIN_V = 125  # at or above it a pixel of low saturation is ring grey, below it any pixel is outline
ART_MIN_S = 150
ART_MIN_V = 180

# Which classes count as another player (PD194-D1, Hong's decision H124): the default avoids anyone, so both the red
# "stranger" dots and the orange "party" dots count. A stranger always counts; the party class is the one the user can
# turn off (the Route tab's "Also count party members as other players"), through `counted_classes(count_party)`.
PARTY = "party"
COUNTED: frozenset[str] = frozenset({"stranger", PARTY})


@dataclass(frozen=True)
class Dot:
    """One dot found: its class name, its centre (the blob's centroid, minimap pixels), its bounding box size and its area."""
    cls: str
    x: float
    y: float
    w: int
    h: int
    area: int


_STEP = 0.5  # px between two looks along a direction
_REACH_STEPS = round(FRAME_REACH / _STEP)
# From the centre of the largest blob to its corner and the reach beyond it.
_OUT = np.arange(math.ceil(MAX_SIDE * math.sqrt(2) / _STEP) + _REACH_STEPS + 1) * _STEP
_ANGLES = 2 * np.pi * np.arange(FRAME_RAYS) / FRAME_RAYS
_RAY_X = np.outer(np.cos(_ANGLES), _OUT)
_RAY_Y = np.outer(np.sin(_ANGLES), _OUT)


class _Blob(NamedTuple):
    x: int
    y: int
    w: int
    h: int
    area: int
    cx: float
    cy: float
    label: int


def _blobs(hsv: np.ndarray, ranges: Sequence[HsvRange]) -> tuple[list[_Blob], np.ndarray]:
    """The 8-connected blobs of the pixels that are inside any of `ranges`, and the picture of their labels."""
    mask = None
    for lo, hi in ranges:
        part = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        mask = part if mask is None else cv2.bitwise_or(mask, part)
    if mask is None:
        return [], np.zeros(hsv.shape[:2], np.int32)
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
    blobs = []
    for i in range(1, count):  # label 0 is the background
        x, y, w, h, area = (int(v) for v in stats[i])  # columns: left, top, width, height, area
        blobs.append(_Blob(x, y, w, h, area, float(centroids[i][0]), float(centroids[i][1]), i))
    return blobs, labels


def _is_one_dot(blob: _Blob) -> bool:
    short, long = min(blob.w, blob.h), max(blob.w, blob.h)
    return short >= MIN_SIDE and long <= MAX_SIDE and long / short <= MAX_ASPECT and blob.area >= MIN_AREA


def _is_framed(hsv: np.ndarray, labels: np.ndarray, blob: _Blob) -> bool:
    """Whether the blob has the outline and ring of a game marker round it (the constants above say how)."""
    height, width = labels.shape
    x = np.floor(blob.cx + _RAY_X + 0.5).astype(np.intp)
    y = np.floor(blob.cy + _RAY_Y + 0.5).astype(np.intp)
    inside = (x >= 0) & (x < width) & (y >= 0) & (y < height)
    x, y = np.clip(x, 0, width - 1), np.clip(y, 0, height - 1)
    of_blob = inside & (labels[y, x] == blob.label)
    steps = np.arange(len(_OUT))
    last = np.where(of_blob, steps, 0).max(axis=1, keepdims=True)
    looked_at = (steps > last) & (steps <= last + _REACH_STEPS)
    s, v = hsv[y, x, 1], hsv[y, x, 2]
    ring = looked_at & inside & (s <= RING_MAX_S) & (v >= RING_MIN_V)
    art = looked_at & inside & (s >= ART_MIN_S) & (v >= ART_MIN_V)
    left = looked_at & ~inside
    stop = ring | art | left
    first = np.where(stop.any(axis=1), stop.argmax(axis=1), len(_OUT))  # the step each direction ends at
    ends_at = steps == first[:, None]
    framed = (ring & ends_at).any(axis=1)
    outlined = framed & (looked_at & (steps < first[:, None]) & (v < RING_MIN_V)).any(axis=1)
    seen = FRAME_RAYS - int((left & ends_at).any(axis=1).sum())
    return seen > 0 and framed.sum() >= MIN_FRAMED * seen and outlined.sum() >= MIN_OUTLINED * seen


def _gap(a: _Blob, b: _Blob) -> int:
    """Empty pixels between two bounding boxes along the axis where they are farther apart (0 when they touch or overlap)."""
    gap_x = max(0, max(a.x, b.x) - min(a.x + a.w, b.x + b.w))
    gap_y = max(0, max(a.y, b.y) - min(a.y + a.h, b.y + b.h))
    return max(gap_x, gap_y)


def _own_blobs(hsv: np.ndarray) -> list[_Blob]:
    """The own dot's yellow, own-dot-sized blobs only (a smaller yellow blob, such as the shaded rim of a party dot or a
    speck of title text, is not the own dot)."""
    return [b for b in _blobs(hsv, (OWN_RANGE,))[0] if min(b.w, b.h) >= OWN_MIN_SIDE and b.area >= OWN_MIN_AREA]


def find_dots(rgb: np.ndarray, classes: Sequence[DotClass] = DOT_CLASSES) -> list[Dot]:
    """Every dot of the given colour classes in `rgb` (the shared RGB uint8 H x W x 3 frame, any size), sorted by
    (class, x, y). Overlapping dots: the game draws the top dot whole over the lower one, so the top one is found and the
    lower one may drop; a count is a lower bound.

    `classes` defaults to the `DOT_CLASSES` this module had when it was loaded (the default is bound at definition, unlike
    `counted`'s `COUNTED`, read at call time): code that tunes or scores passes `classes=` explicitly and never relies on
    patching `DOT_CLASSES`."""
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    found: list[Dot] = []
    own: list[_Blob] | None = None
    for cls in classes:
        blobs, labels = _blobs(hsv, cls.ranges)
        blobs = [b for b in blobs if _is_one_dot(b) and _is_framed(hsv, labels, b)]
        if blobs and cls.name in OWN_MARKER_CLASSES:
            if own is None:
                own = _own_blobs(hsv)
            blobs = [b for b in blobs if all(_gap(b, o) > OWN_NEAR_PX for o in own)]
        found += [Dot(cls.name, b.cx, b.cy, b.w, b.h, b.area) for b in blobs]
    found.sort(key=lambda d: (d.cls, d.x, d.y))
    return found


def counted_classes(count_party: bool) -> frozenset[str]:
    """The classes that count as another player: `COUNTED`, read now, and without `PARTY` when `count_party` is False
    (H124: strangers always count, party members unless the user turns that off)."""
    return COUNTED if count_party else COUNTED - {PARTY}


def counted(found: Sequence[Dot], only: frozenset[str] | None = None) -> list[Dot]:
    """The dots whose class counts as another player: `only` if given, else the module's `COUNTED`, read now (not bound
    when the function was defined), so a patched `COUNTED` reaches every caller that passes no set."""
    wanted = COUNTED if only is None else only
    return [d for d in found if d.cls in wanted]
