"""Tests for src.route.character at the edge of the minimap (EDGE279): the character's dot is read where the picture's
edge cuts part of it off, and where too little is left to be sure the locator says "miss", never a wrong position.

The game draws her dot over the edge as the same dot, cut: test 10 has real pictures of it (Wild Boar Land, a jump above
the top edge). The other pictures are real minimaps cropped so that the crop's edge runs through the dot, which leaves the
same pixels, and synthetic frames for the places a crop can't give. `cut` is the number of the icon's 10 columns or rows that lie
outside: at the left and top edge the reported coordinate is 5 - cut, at the right and bottom one size - 5 + cut.
"""

from itertools import product
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful

from src.route.character import CharacterLocator

REPO = Path(__file__).resolve().parent.parent.parent
ICON_PATH = REPO / "assets" / "chr" / "chr.png"
MASK_PATH = REPO / "assets" / "chr" / "chr_mask.png"
FIXTURES = REPO / "tests" / "fixtures" / "character"
SIZE = 10  # the icon is 10 x 10; its first and last column and row are the light ring, not under the mask

# file: the dot's centre in it
REAL = {
    "own_dot_alone.png": (50, 33),
    "own_dot_over_the_quest_mark.png": (33, 27),
}
SURE = range(1, 8)       # cuts of one edge that leave a column (row) of the dot's own yellow
NOT_SURE = range(8, 13)  # only the outline or the ring, which every marker of the game has, or nothing


def _rgb(path: Path) -> np.ndarray:
    bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert bgr is not None, path
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


ICON = _rgb(ICON_PATH)
_mask = cv2.imread(str(MASK_PATH), cv2.IMREAD_GRAYSCALE)
assert _mask is not None
MASK: np.ndarray = _mask
ON = MASK > 0
YELLOW = ON & (ICON[:, :, 0] > 100)


@pytest.fixture(scope="module")
def locator() -> CharacterLocator:
    return CharacterLocator.from_files(ICON_PATH, MASK_PATH).unwrap()


def _crop(rgb: np.ndarray, centre: tuple[int, int], cut_x: int | None, cut_y: int | None, right: bool, low: bool):
    """`rgb` cropped so that `cut_x` columns and `cut_y` rows of the dot at `centre` lie outside, at the right (else
    left) and the bottom (else top) edge; None leaves that axis whole. Returns the crop and the centre in it."""
    (x, y), (h, w) = centre, rgb.shape[:2]
    x0, x1, y0, y1 = 0, w, 0, h
    if cut_x is not None:
        x0, x1 = (0, x + 5 - cut_x) if right else (x - 5 + cut_x, w)
    if cut_y is not None:
        y0, y1 = (0, y + 5 - cut_y) if low else (y - 5 + cut_y, h)
    return rgb[y0:y1, x0:x1].copy(), (x - x0, y - y0)


@pytest.mark.parametrize("name", REAL)
@pytest.mark.parametrize("far", [False, True], ids=["left or top", "right or bottom"])
@pytest.mark.parametrize("across", [True, False], ids=["x", "y"])
def test_1_a_real_dot_cut_by_one_edge_is_read_at_its_place(locator, name, far, across):
    picture = _rgb(FIXTURES / name)
    assert locator.locate(picture).unwrap() == REAL[name]
    for cut in [0, *SURE, *NOT_SURE]:
        crop, centre = _crop(picture, REAL[name], cut if across else None, None if across else cut, far, far)
        found = locator.locate(crop)
        if cut in NOT_SURE:
            assert found.failure() == "miss", f"cut {cut}: {found}"
        else:
            assert found.unwrap() == centre, f"cut {cut}"


def _yellow_left(cut_x: int, cut_y: int, right: bool, low: bool) -> int:
    columns = slice(0, max(0, SIZE - cut_x)) if right else slice(cut_x, SIZE)
    rows = slice(0, max(0, SIZE - cut_y)) if low else slice(cut_y, SIZE)
    return int(YELLOW[rows, columns].sum())


@pytest.mark.parametrize("name", REAL)
@pytest.mark.parametrize("right", [False, True], ids=["left", "right"])
@pytest.mark.parametrize("low", [False, True], ids=["top", "bottom"])
def test_2_a_real_dot_cut_by_a_corner_is_read_when_four_yellow_pixels_are_left(locator, name, right, low):
    picture = _rgb(FIXTURES / name)
    for cut_x, cut_y in product(range(1, 10), repeat=2):
        crop, centre = _crop(picture, REAL[name], cut_x, cut_y, right, low)
        found = locator.locate(crop)
        if _yellow_left(cut_x, cut_y, right, low) >= 4:
            assert found.unwrap() == centre, f"cut {cut_x}, {cut_y}"
        else:
            assert found.failure() == "miss", f"cut {cut_x}, {cut_y}: {found}"


def _marker(core: tuple[int, int, int]) -> np.ndarray:
    """A marker with the icon's outline and ring and another core colour."""
    marker = ICON.copy()
    marker[YELLOW] = core
    return marker


def _background(seed: int, height: int = 62, width: int = 162) -> np.ndarray:
    noise = np.random.default_rng(seed).integers(-10, 11, size=(height, width, 1))
    frame = np.repeat(80 + noise, 3, axis=2).astype(np.uint8)
    frame[[20, 45], :, :] = (180, 130, 70)
    return frame


def _paste(frame: np.ndarray, marker: np.ndarray, left: int, top: int, on: np.ndarray = ON) -> np.ndarray:
    h, w = frame.shape[:2]
    x0, y0, x1, y1 = max(left, 0), max(top, 0), min(left + SIZE, w), min(top + SIZE, h)
    if x0 < x1 and y0 < y1:
        shown = on[y0 - top:y1 - top, x0 - left:x1 - left]
        frame[y0:y1, x0:x1][shown] = marker[y0 - top:y1 - top, x0 - left:x1 - left][shown]
    return frame


def _border_places(width: int = 162, height: int = 62):
    """Top-lefts at which an edge cuts a 10 x 10 marker that still shows something: every seventh along the edges, every
    third at the corners (both run through every cut)."""
    for left, top in product(range(-9, width), range(-9, height)):
        cut = left < 0 or top < 0 or left > width - SIZE or top > height - SIZE
        corner = (left < 0 or left > width - SIZE) and (top < 0 or top > height - SIZE)
        if cut and (left + 2 * top) % (3 if corner else 7) == 0:
            yield left, top


@pytest.mark.parametrize("core", [(255, 40, 40), (255, 150, 0), (255, 190, 0), (60, 200, 0), (30, 190, 255),
                                  (255, 255, 120)])
def test_3_another_marker_at_an_edge_is_never_her(locator, core):
    background = _background(3)
    marker = _marker(core)
    for left, top in _border_places():
        found = locator.locate(_paste(background.copy(), marker, left, top, np.ones((SIZE, SIZE), bool)))
        assert not is_successful(found), f"{core} at {(left, top)}: {found}"


def test_4_real_marks_cut_by_an_edge_are_never_her(locator):
    """The quest mark (its rim is yellow too), the portals and the other marks of the real pictures, without her dot."""
    for name, (x, y) in REAL.items():
        picture = _rgb(FIXTURES / name)
        h, w = picture.shape[:2]
        crops = [picture[:, left:] for left in range(x + 4, w - SIZE)] + [picture[:, :right] for right in range(SIZE, x - 3)]
        crops += [picture[top:] for top in range(y + 4, h - SIZE)] + [picture[:low] for low in range(SIZE, y - 3)]
        for crop in crops:
            found = locator.locate(crop.copy())
            assert not is_successful(found), f"{name} {crop.shape}: {found}"


def test_5_two_cut_dots_are_ambiguous_and_a_whole_one_is_read_as_before(locator):
    background = _background(5)
    one = _paste(background.copy(), ICON, -4, 30)
    assert locator.locate(one).unwrap() == (1, 35)
    assert locator.locate(_paste(one.copy(), ICON, 156, 10)).failure() == "ambiguous"
    assert locator.locate(_paste(one.copy(), ICON, 60, 10)).unwrap() == (65, 15)


def test_6_a_cut_dot_that_is_dimmed_of_another_yellow_or_half_covered_is_a_miss(locator):
    background = _background(6)
    whole = _paste(background.copy(), ICON, -5, 30)
    assert locator.locate(whole).unwrap() == (0, 35)
    assert locator.locate((whole * 0.6).astype(np.uint8)).failure() == "miss"
    other = ICON.copy()
    other[:, :, 1][YELLOW] -= 30
    assert locator.locate(_paste(background.copy(), other, -5, 30)).failure() == "miss"
    covered = whole.copy()
    covered[34:40, 0:5] = (30, 190, 255)
    assert locator.locate(covered).failure() == "miss"


def test_7_an_icon_without_its_colours_is_only_read_whole():
    """The colours are what tells a cut dot from another marker, so a locator built from the grey icon alone never
    reads a cut one."""
    grey_only = CharacterLocator(cv2.cvtColor(ICON, cv2.COLOR_RGB2GRAY), MASK)
    assert grey_only.locate(_paste(_background(7), ICON, 0, 30)).unwrap() == (5, 35)
    assert grey_only.locate(_paste(_background(7), ICON, -3, 30)).failure() == "miss"


@pytest.mark.parametrize("icon_rgb", [np.zeros((10, 10), np.uint8), np.zeros((9, 10, 3), np.uint8),
                                      np.zeros((10, 10, 3), np.float32)])
def test_8_constructor_rejects_a_colour_icon_that_does_not_fit(icon_rgb):
    with pytest.raises(ValueError):
        CharacterLocator(cv2.cvtColor(ICON, cv2.COLOR_RGB2GRAY), MASK, icon_rgb=icon_rgb)


def test_9_the_smallest_picture_and_changing_sizes(locator):
    """A picture as small as the icon has no room for a whole match beside a cut one, and the locator keeps what it worked
    out for one picture size: another size in between must not change an answer."""
    small = _paste(np.full((10, 10, 3), 80, np.uint8), ICON, -3, 2)
    big = _paste(_background(9), ICON, 155, 57)
    for _ in range(2):
        assert locator.locate(small).unwrap() == (2, 7)
        assert locator.locate(big).unwrap() == (160, 62)


@pytest.mark.parametrize("name, centre", [
    ("cut_by_the_top_edge", (24, 1)),
    ("cut_by_the_top_edge_less", (20, 2)),
    ("cut_over_the_quest_mark", (24, 0)),
    ("gone_over_the_top_edge", None),  # only the quest mark behind her still shows
])
def test_10_a_dot_the_game_itself_cut_is_read(locator, name, centre):
    assert locator.locate(_rgb(FIXTURES / f"{name}.png")).value_or(None) == centre
