"""The minimap dot finder (src/watch/dots.py, Feature D plan Task 2).

Synthetic frames, plus small crops of real pictures in `tests/fixtures/watch/` (DOTS275; no player name or chat in any).
The synthetic ones: a dark background, dots drawn as a filled colour core, then a 1 px dark
outline, then a light grey ring, in the spec table's mean RGB values. This is the order the game draws them (PD196-ADJ), so
a dot drawn second covers the core of the one drawn first where they overlap.
"""

import dataclasses
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.watch import dots
from src.watch.dots import DOT_CLASSES, Dot, DotClass, counted, counted_classes, find_dots

BG = (20, 24, 30)
OUTLINE_RGB = (95, 95, 95)  # V about 95: below every class's V floor
RING_RGB = (190, 190, 190)  # light grey, S 0
OUTLINE_PX = 1
RING_PX = 2
# What a dot's own dark outline and grey ring put between its core and anything drawn outside the ring. This helper's ring
# is 2 px, so a thing outside the ring is OUTLINE_PX + RING_PX = 3 px from the core, beyond the own-marker rule's 2 px; a
# ring of 1 px would give 2 px, which is inside it (PD197-RR2 m5). Tests that rely on the distance use these constants.
CLEAR_OF_THE_RING = OUTLINE_PX + RING_PX

STRANGER_RGB = (219, 6, 6)
PARTY_RGB = (210, 146, 44)
OWN_RGB = (226, 206, 48)
DIAMOND_PART_RGB = (230, 172, 24)  # frame_000400.png: the part of the diamond the own dot leaves
GREEN_RGB = (10, 210, 10)

# The same classes with S >= 121 and V >= 141 (the loose threshold of the spec's measurement), built from the H ranges
# of DOT_CLASSES so that the starting ranges stay in one place.
LOOSE = tuple(
    DotClass(c.name, tuple(((lo[0], 121, 141), (hi[0], 255, 255)) for lo, hi in c.ranges)) for c in DOT_CLASSES)
BOTH_THRESHOLDS = pytest.mark.parametrize("classes", [DOT_CLASSES, LOOSE], ids=["start", "loose"])


def frame(w: int = 120, h: int = 90) -> np.ndarray:
    img = np.empty((h, w, 3), np.uint8)
    img[:] = BG
    return img


def box(img: np.ndarray, x0: int, y0: int, w: int, h: int, rgb) -> None:
    img[max(y0, 0):y0 + h, max(x0, 0):x0 + w] = rgb


def draw_dot(img: np.ndarray, cx: int, cy: int, w: int, h: int, rgb) -> tuple[int, int]:
    """A whole dot: the grey ring, the dark outline, then a w x h core centred on (cx, cy). Returns the core's top-left."""
    x0, y0 = cx - w // 2, cy - h // 2
    pad = OUTLINE_PX + RING_PX
    box(img, x0 - pad, y0 - pad, w + 2 * pad, h + 2 * pad, RING_RGB)
    box(img, x0 - OUTLINE_PX, y0 - OUTLINE_PX, w + 2 * OUTLINE_PX, h + 2 * OUTLINE_PX, OUTLINE_RGB)
    box(img, x0, y0, w, h, rgb)
    return x0, y0


def draw_diamond(img: np.ndarray, x: int, y: int) -> None:
    """The orange diamond icon as measured in frame_000180.png (plan Task 2, Own marker); (x, y) is its core's top-left.

    From outside in: a 1 px black outline; a 1 px rim (255, 238, 0), 20 px, a 10x10 box; the core in rows of 2, 4, 6, 8, 8,
    6, 4 and 2 px (40 px, an 8x8 box) whose outermost pixel on each side of every row is (204, 136, 0) and whose other
    pixels are (255, 204, 34)."""
    rim, edge, inside = (255, 238, 0), (204, 136, 0), (255, 204, 34)
    rows = [2, 4, 6, 8, 8, 6, 4, 2]
    rim_pixels = [(x + 3, y - 1), (x + 4, y - 1), (x + 3, y + 8), (x + 4, y + 8)]  # two above the top row, two below
    core_pixels = []
    for i, width in enumerate(rows):
        left = x + 4 - width // 2
        rim_pixels += [(left - 1, y + i), (left + width, y + i)]  # one outside each end of the row
        core_pixels += [(left + k, y + i, edge if k in (0, width - 1) else inside) for k in range(width)]
    for px, py in rim_pixels:  # the black outline: every pixel next to the rim (the rim and the core are painted over it)
        img[py - 1:py + 2, px - 1:px + 2] = (0, 0, 0)
    for px, py in rim_pixels:
        img[py, px] = rim
    for px, py, rgb in core_pixels:
        img[py, px] = rgb


@pytest.fixture
def no_frame_rule(monkeypatch):
    """Turn the marker frame rule off, for the tests that pin the own-marker rule: the two overlap (the diamond's yellow rim
    is no marker frame), so without this they would pass whatever the own-marker rule did."""
    monkeypatch.setattr(dots, "MIN_FRAMED", 0.0)
    monkeypatch.setattr(dots, "MIN_OUTLINED", 0.0)


def of(found: list[Dot], name: str) -> list[Dot]:
    return [d for d in found if d.cls == name]


def near(d: Dot, cx: float, cy: float, within: float = 1.0) -> bool:
    return abs(d.x - cx) <= within and abs(d.y - cy) <= within


def test_a_red_dot_is_a_stranger():
    img = frame()
    draw_dot(img, 40, 30, 7, 8, STRANGER_RGB)
    found = find_dots(img)
    assert len(found) == 1
    assert found[0].cls == "stranger"
    assert near(found[0], 40, 30)
    assert (found[0].w, found[0].h, found[0].area) == (7, 8, 56)


def test_an_orange_dot_is_party():
    img = frame()
    draw_dot(img, 40, 30, 9, 9, PARTY_RGB)
    found = find_dots(img)
    assert [d.cls for d in found] == ["party"]
    assert near(found[0], 40, 30)


@pytest.mark.parametrize("core", [(6, 6), (8, 9), (12, 12)])
def test_the_own_yellow_dot_is_not_found(core):
    img = frame()
    draw_dot(img, 40, 30, *core, OWN_RGB)
    assert find_dots(img) == []


def test_npc_green_and_portal_teal_are_not_found():
    img = frame()
    draw_dot(img, 30, 30, 6, 10, GREEN_RGB)  # a capsule
    box(img, 60, 20, 11, 11, (55, 147, 180))  # a portal's ring
    box(img, 62, 22, 7, 7, BG)
    assert find_dots(img) == []


def test_magenta_and_yellow_green_triangles_are_not_found():
    img = frame()
    for k in range(7):  # a triangle: rows of 1, 3, 5, 7, 9 px
        width = 2 * k + 1 if k < 5 else 9
        box(img, 30 - width // 2, 20 + k, width, 1, (211, 17, 211))
        box(img, 70 - width // 2, 20 + k, width, 1, (193, 223, 34))
    assert find_dots(img) == []


def test_red_brown_map_art_is_not_a_stranger():
    img = frame()
    box(img, 20, 20, 8, 8, (150, 62, 32))
    box(img, 50, 20, 8, 8, (161, 68, 97))
    assert find_dots(img) == []


def test_a_partly_hidden_red_dot_still_counts():
    img = frame()
    x0, y0 = draw_dot(img, 30, 30, 7, 7, (219, 40, 40))
    draw_dot(img, x0 + 10, y0 + 4, 6, 10, GREEN_RGB)  # an NPC capsule whose ring touches the 4 px left of the core
    found = find_dots(img)
    assert [d.cls for d in found] == ["stranger"]
    assert (found[0].w, found[0].h) == (4, 7)


@BOTH_THRESHOLDS
def test_shape_bounds_drop_title_text_and_icon_slivers(classes):
    img = frame(200, 60)
    x = 4
    # orange 14x5, 11x5, 17x6, 16x7 (the title text at the starting range and at S > 120, V > 140), 3x4 and 9x2
    for w, h in [(14, 5), (11, 5), (17, 6), (16, 7), (3, 4), (9, 2)]:
        box(img, x, 20, w, h, PARTY_RGB)
        x += w + 4
    assert find_dots(img, classes) == []


def test_two_dots_side_by_side_are_two_dots():
    img = frame()
    box(img, 20, 20, 40, 20, RING_RGB)  # the rings
    box(img, 29, 25, 18, 10, OUTLINE_RGB)  # the outlines, which meet between the cores
    box(img, 30, 26, 7, 8, STRANGER_RGB)
    box(img, 39, 26, 7, 8, STRANGER_RGB)  # 2 px from the first core
    found = find_dots(img)
    assert [d.cls for d in found] == ["stranger", "stranger"]
    assert near(found[0], 33, 29.5) and near(found[1], 42, 29.5)


@pytest.mark.parametrize("name, w, h, rgb", [("stranger", 7, 8, STRANGER_RGB), ("party", 9, 9, PARTY_RGB)])
@pytest.mark.parametrize("offset", [(4, 0), (6, 0), (0, 5), (4, 5), (3, 3)])
def test_a_dot_drawn_over_another_still_counts(name, w, h, rgb, offset):
    # The second dot is drawn whole (core, dark outline, grey ring) over the first, so it is a Dot of its own with its
    # own centre. (A check that every Dot is within one dot's bounds would always hold: the finder returns only
    # in-bounds blobs, PD196-RR RR2-m2.)
    img = frame()
    draw_dot(img, 40, 40, w, h, rgb)
    cx, cy = 40 + offset[0], 40 + offset[1]
    draw_dot(img, cx, cy, w, h, rgb)
    found = of(find_dots(img), name)
    assert any(near(d, cx, cy) for d in found), (found, (cx, cy))


def test_a_blob_wider_than_one_dot_is_dropped():
    img = frame()
    box(img, 20, 20, 14, 8, STRANGER_RGB)
    box(img, 60, 20, 20, 10, PARTY_RGB)
    assert find_dots(img) == []


@BOTH_THRESHOLDS
def test_one_dot_is_at_most_12_px_wide_and_a_13_px_blob_is_not_one(classes):
    # 000312's party dots are 12x10 at S > 120, V > 140: that is one dot. One more pixel is more than one dot.
    img = frame()
    draw_dot(img, 26, 25, 12, 10, PARTY_RGB)
    draw_dot(img, 66, 25, 13, 10, PARTY_RGB)
    found = find_dots(img, classes)
    assert [(d.cls, d.w, d.h) for d in found] == [("party", 12, 10)]


def test_a_thin_diagonal_stroke_is_dropped_by_its_area():
    # 6 px long: its bounding box is 6x6, inside every side bound, so only the area bound drops it (an icon sliver).
    img = frame()
    for i in range(6):
        img[20 + i, 20 + i] = PARTY_RGB
        img[20 + i, 60 + i] = STRANGER_RGB
    assert find_dots(img) == []


def test_a_huge_blob_is_still_dropped():
    img = frame(160, 80)
    box(img, 10, 20, 30, 30, STRANGER_RGB)
    box(img, 80, 20, 30, 30, PARTY_RGB)
    assert find_dots(img) == []


@pytest.mark.parametrize("core", [(6, 6), (8, 9), (12, 12)])
def test_the_diamond_part_beside_the_own_dot_is_not_a_party_dot(no_frame_rule, core):
    # frame_000400.png: the own dot covers the rest of the diamond and its rim, and the party-range part left is 4x8.
    # (6, 6) is Helix's own dot (a solid 6x6 core), the one 311 of the 1,822 real frames depend on: it pins the side
    # ceiling of 6 (PD197-RR2 m3); 8x9 is 000326's and 12x12 is 000312's.
    img = frame()
    box(img, 30, 30, *core, OWN_RGB)
    box(img, 30 + core[0], 30, 4, 8, DIAMOND_PART_RGB)  # against the own dot, no rim
    assert find_dots(img) == []


@BOTH_THRESHOLDS
def test_a_lone_orange_diamond_is_not_a_party_dot(no_frame_rule, classes):
    # PD197-RR RR2R-I1: no own dot anywhere. The core is dropped through the diamond's own rim (own-dot-sized, 10x10, 20
    # px): an implementation that needs a solid own-dot blob, or sets OWN_MIN_AREA above 20, keeps the core and fails here.
    img = frame()
    draw_diamond(img, 50, 40)
    assert find_dots(img, classes) == []


@pytest.mark.parametrize("minimum", ["OWN_MIN_SIDE", "OWN_MIN_AREA"])
def test_the_diamond_core_is_a_party_blob_without_the_own_marker_rule(monkeypatch, no_frame_rule, minimum):
    # Not vacuous: with the frame rule off, the finder drops the diamond only through the own-marker rule. With the rule's minimum raised past any
    # blob, the diamond's 8x8 core (40 px) is a party dot.
    monkeypatch.setattr(dots, minimum, 10_000)
    img = frame()
    draw_diamond(img, 50, 40)
    found = find_dots(img)
    assert [(d.cls, d.w, d.h, d.area) for d in found] == [("party", 8, 8, 40)]
    img = frame()
    box(img, 30, 30, 6, 6, OWN_RGB)
    box(img, 36, 30, 4, 8, DIAMOND_PART_RGB)
    assert [(d.cls, d.w, d.h, d.area) for d in find_dots(img)] == [("party", 4, 8, 32)]


def test_a_party_dot_away_from_the_own_dot_still_counts():
    img = frame()
    box(img, 30, 30, 8, 9, OWN_RGB)
    box(img, 38, 30, 4, 8, DIAMOND_PART_RGB)  # the diamond part against the own dot
    draw_dot(img, 56, 34, 9, 9, PARTY_RGB)  # its core starts 10 px from the part
    found = find_dots(img)
    assert [d.cls for d in found] == ["party"]
    assert near(found[0], 56, 34)


@BOTH_THRESHOLDS
def test_a_party_dots_shaded_rim_does_not_drop_it(classes):
    # PD196-RR RR2-I1: the dot at (53,240) in 000312 has two pixels at H 24-25 in the bottom row of its core, which are in
    # the own dot's yellow range and touch the core. Only an own-dot-sized yellow blob may drop a party blob.
    img = frame()
    x0, y0 = draw_dot(img, 40, 40, 9, 9, PARTY_RGB)
    img[y0 + 8, x0 + 3] = (152, 129, 39)  # HSV (24, 190, 152)
    img[y0 + 8, x0 + 4] = (141, 124, 41)  # HSV (25, 181, 141)
    found = find_dots(img, classes)
    assert [d.cls for d in found] == ["party"]
    assert near(found[0], 40, 40)


@BOTH_THRESHOLDS
def test_a_small_yellow_speck_beside_a_party_dot_does_not_drop_it(classes):
    # Specks of the own yellow within 1 px of the core's bounding box (drawn over the dot's outline and ring): title text
    # and map art give such specks. They are not own-dot-sized (short side 2), so the party dot stays.
    img = frame()
    x0, y0 = draw_dot(img, 40, 40, 9, 9, PARTY_RGB)
    box(img, x0 + 9 + 1, y0 + 3, 3, 2, OWN_RGB)  # 3x2, one empty column between it and the core
    box(img, x0 - 1 - 2, y0 + 1, 2, 7, OWN_RGB)  # 2x7
    found = find_dots(img, classes)
    assert [d.cls for d in found] == ["party"]
    assert near(found[0], 40, 40)
    # A speck of own-dot size (4x4) within 1 px is the own dot: no Dot. This holds OWN_MIN_SIDE at 4 or less and
    # OWN_MIN_AREA at 16 or less.
    img = frame()
    x0, y0 = draw_dot(img, 40, 40, 9, 9, PARTY_RGB)
    box(img, x0 + 9 + 1, y0 + 2, 4, 4, OWN_RGB)
    assert find_dots(img, classes) == []


@pytest.mark.parametrize("gap, dropped", [(0, True), (1, True), (2, True), (3, False)])
def test_the_own_dot_drops_a_party_blob_only_within_2_px(no_frame_rule, gap, dropped):
    # The real data never exercises the distance (every party blob on the negatives is at gap 0, PD197-RR2 fyi), so the
    # edge of "within 2 px" is pinned here: gap is the number of empty columns between the two bounding boxes.
    img = frame()
    box(img, 30, 30, 6, 6, OWN_RGB)
    box(img, 36 + gap, 30, 9, 9, PARTY_RGB)
    found = find_dots(img)
    assert [d.cls for d in found] == ([] if dropped else ["party"])


def test_a_big_yellow_blob_outside_the_ring_does_not_drop_a_party_dot():
    # With this helper's ring (OUTLINE_PX + RING_PX = 3 px), a speck outside the ring is beyond the rule's 2 px even at
    # own-dot size: it is the distance, not the size bound, that keeps the party dot (the m5 reading of PD197-RR2).
    assert CLEAR_OF_THE_RING > 2
    img = frame()
    x0, y0 = draw_dot(img, 40, 40, 9, 9, PARTY_RGB)
    box(img, x0 + 9 + CLEAR_OF_THE_RING, y0 + 2, 6, 6, OWN_RGB)
    found = find_dots(img)
    assert [d.cls for d in found] == ["party"]


def test_a_stranger_beside_the_own_dot_still_counts():
    # The own-marker rule drops party blobs only: a red dot standing next to the player is a real detection.
    # Two empty columns between the cores is the nearest the game draws two markers side by side (1 px outline each).
    img = frame()
    box(img, 28, 28, 19, 12, RING_RGB)
    box(img, 29, 29, 17, 10, OUTLINE_RGB)
    box(img, 30, 30, 6, 6, OWN_RGB)
    box(img, 38, 30, 7, 8, STRANGER_RGB)
    assert [d.cls for d in find_dots(img)] == ["stranger"]


def test_dots_are_sorted_and_frozen():
    img = frame(160, 100)
    draw_dot(img, 100, 60, 7, 8, STRANGER_RGB)
    draw_dot(img, 30, 70, 9, 9, PARTY_RGB)
    draw_dot(img, 60, 20, 7, 8, STRANGER_RGB)
    draw_dot(img, 20, 20, 7, 8, STRANGER_RGB)
    found = find_dots(img)
    assert len(found) == 4
    assert found == sorted(found, key=lambda d: (d.cls, d.x, d.y))
    assert [d.cls for d in found] == ["party", "stranger", "stranger", "stranger"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        found[0].x = 1.0


_STRANGER_DOT = Dot("stranger", 10.0, 10.0, 7, 8, 56)
_PARTY_DOT = Dot("party", 30.0, 10.0, 9, 9, 79)


@pytest.mark.parametrize("answer", [frozenset({"stranger"}), frozenset({"stranger", "party"})])
def test_counted_keeps_only_counted_classes(answer):
    found = [_STRANGER_DOT, _PARTY_DOT]
    assert counted(found, answer) == [d for d in found if d.cls in answer]
    assert counted(found, frozenset()) == []  # an explicit empty set is not "no answer"


def test_counted_reads_COUNTED_at_call_time(monkeypatch):
    found = [_STRANGER_DOT, _PARTY_DOT]
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger"}))
    assert counted(found) == [_STRANGER_DOT]
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger", "party"}))
    assert counted(found) == found  # fails if the set is bound at definition


def test_the_default_counts_strangers_and_party_members():
    # H124: Hong's default is to avoid anyone, so both colours count until the user turns the party one off.
    found = [_STRANGER_DOT, _PARTY_DOT]
    assert dots.COUNTED == frozenset({"stranger", "party"})
    assert counted(found) == found


def test_counted_classes_keeps_strangers_and_drops_party_only_when_asked(monkeypatch):
    found = [_STRANGER_DOT, _PARTY_DOT]
    assert counted_classes(True) == frozenset({"stranger", "party"})
    assert counted_classes(False) == frozenset({"stranger"})
    assert counted(found, counted_classes(True)) == found
    assert counted(found, counted_classes(False)) == [_STRANGER_DOT]
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger"}))  # read at call time, like `counted`
    assert counted_classes(True) == frozenset({"stranger"})
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger", "party", "friend"}))
    assert counted_classes(False) == frozenset({"stranger", "friend"})  # only the party class is the optional one


def test_a_new_class_row_is_found_without_code_changes():
    friend = DotClass("friend", (((110, 150, 180), (120, 255, 255)),))
    img = frame()
    draw_dot(img, 40, 30, 7, 8, (30, 60, 220))  # HSV H 115
    assert find_dots(img) == []
    found = find_dots(img, DOT_CLASSES + (friend,))
    assert [d.cls for d in found] == ["friend"]
    assert near(found[0], 40, 30)


def test_any_frame_size():
    def scene(w, h):
        img = frame(w, h)
        draw_dot(img, 40, 30, 7, 8, STRANGER_RGB)
        draw_dot(img, 80, 60, 9, 9, PARTY_RGB)
        return img

    small, large = find_dots(scene(210, 150)), find_dots(scene(800, 500))
    assert len(small) == 2
    assert small == large


# --- Real pictures (DOTS275) -------------------------------------------------------------------------------------------
# art_*: map drawing with no other player. icon_*: the orange diamond icon where the own-marker rule misses it. party_* and
# stranger_*: real dots (crops of Hong's two screenshots), whole, covered by other markers and at the picture's edge.
FIXTURES = Path(__file__).parents[1] / "fixtures" / "watch"


def real(name: str) -> np.ndarray:
    bgr = cv2.imread(str(FIXTURES / f"{name}.png"), cv2.IMREAD_COLOR)
    assert bgr is not None, name
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


def test_orange_rock_of_the_map_is_not_a_party_dot():
    # Lit rock at H 15-17 lies on both sides of the class's S 150 and V 180, so its shading breaks up into dot-sized blobs.
    assert find_dots(real("art_orange_rock")) == []


@pytest.mark.parametrize("name", ["icon_diamond_at_the_top_edge", "icon_diamond_under_the_rune_icon"])
def test_a_diamond_with_too_little_rim_for_the_own_marker_rule_is_not_a_party_dot(name):
    # The picture's edge or the rune icon leaves under OWN_MIN_AREA of its yellow rim.
    assert find_dots(real(name)) == []


@pytest.mark.parametrize("name, cls, centres", [
    ("stranger_alone", "stranger", [(15, 15)]),
    ("stranger_and_npc", "stranger", [(16, 16)]),
    ("stranger_two", "stranger", [(16, 14), (24, 14)]),  # the left one covered on both sides
    ("stranger_at_the_edge", "stranger", [(6, 15)]),  # covered by a portal, cut by the minimap's edge
    ("stranger_under_a_triangle", "stranger", [(16, 15)]),
    ("party_alone", "party", [(17, 18)]),
    ("party_two_overlapping", "party", [(17, 18), (22, 29)]),
])
def test_real_dots_are_found(name, cls, centres):
    found = find_dots(real(name))
    assert [d.cls for d in found] == [cls] * len(centres), found
    assert all(near(d, x, y, 1.5) for d, (x, y) in zip(found, centres)), found


@pytest.mark.parametrize("name", ["art_orange_rock"])
@pytest.mark.parametrize("rgb, cls", [(STRANGER_RGB, "stranger"), (PARTY_RGB, "party")])
def test_a_dot_standing_in_front_of_orange_rock_is_found(name, rgb, cls):
    img = real(name)
    draw_dot(img, 125, 30, 6, 6, rgb)  # over the big rock on the right
    found = find_dots(img)
    assert [d.cls for d in found] == [cls]
    assert near(found[0], 125, 30)


# --- The marker frame rule on drawn pictures ---------------------------------------------------------------------------

@pytest.mark.parametrize("bg", [(20, 24, 30), (238, 238, 242), (222, 170, 102), (200, 60, 60)],
                         ids=["dark", "snow", "orange", "red"])
@pytest.mark.parametrize("rgb, cls", [(STRANGER_RGB, "stranger"), (PARTY_RGB, "party")])
def test_a_dot_is_found_on_any_background_and_the_same_core_without_its_frame_is_not(bg, rgb, cls):
    img = frame()
    img[:] = bg
    box(img, 90, 60, 8, 8, rgb)  # map art of a dot's colour and size
    draw_dot(img, 40, 30, 7, 8, rgb)
    found = find_dots(img)
    assert [d.cls for d in found] == [cls]
    assert near(found[0], 40, 30)


@pytest.mark.parametrize("cx, cy", [(3, 40), (40, 2), (117, 40), (40, 87), (3, 3)])
def test_a_dot_cut_by_the_picture_edge_is_found(cx, cy):
    img = frame()
    draw_dot(img, cx, cy, 8, 8, STRANGER_RGB)
    assert [d.cls for d in find_dots(img)] == ["stranger"]


def test_map_art_filling_a_corner_is_not_a_dot():
    # Its outer sides lie outside the picture, which is no evidence for a frame.
    img = frame()
    box(img, 0, 0, 6, 6, STRANGER_RGB)
    assert find_dots(img) == []


def test_a_block_of_colour_that_fills_the_picture_is_not_a_dot():
    # Every direction leaves the picture before it meets anything, so no direction shows a frame.
    img = np.empty((9, 9, 3), np.uint8)
    img[:] = STRANGER_RGB
    assert find_dots(img) == []
