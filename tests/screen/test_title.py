"""`read_title`: does the game window's title bar look active (B1b spec 2.9).

`tests/screen/data/title-*.png` are the 31 rows above the game picture, cut from saved pictures: nothing in them but the
game's own title bar. The two `night-jpeg` ones are from the watch of the night of 22 December 2026, 5 s apart, when the
game lost the keyboard and nobody noticed."""
from __future__ import annotations

from collections import Counter

import cv2
import hud_pictures as hud
import numpy as np
import pytest

from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.title import read_title

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
ACTIVE = ("active-blue", "active-warm", "active-night-jpeg")
INACTIVE = ("inactive", "inactive-night-jpeg")


def rows(name):
    picture = cv2.imread(str(hud.DATA / f"title-{name}.png"), cv2.IMREAD_COLOR)
    assert picture is not None and picture.shape == (31, 1366, 3), name
    return picture


def with_pointer(picture, x, y):
    """The arrow of the mouse with its tip at (x, y): white with a black edge."""
    painted = picture.copy()
    arrow = np.array([(0, 0), (0, 16), (4, 13), (7, 19), (9, 18), (7, 12), (11, 12)]) + (x, y)
    cv2.fillPoly(painted, [arrow], (255, 255, 255))
    cv2.polylines(painted, [arrow], True, (0, 0, 0))
    return painted


def test_active_and_inactive_caption():
    assert {name: read_title(rows(name), LAYOUT) for name in (*ACTIVE, *INACTIVE)} == (
        dict.fromkeys(ACTIVE, True) | dict.fromkeys(INACTIVE, False))


def test_change_picture_with_tint_but_grey_caption_is_inactive():
    picture = rows("grey-caption-on-tint")
    assert picture[20, 700].tolist() != [243, 243, 243]              # the bar still has the active colour
    assert read_title(picture, LAYOUT) is False


@pytest.mark.parametrize("name", [*ACTIVE, *INACTIVE])
@pytest.mark.parametrize("colour", [(30, 30, 30), (255, 255, 255), (235, 235, 235), (200, 220, 240)])
@pytest.mark.parametrize("place", [(0, 1366), (30, 140), (400, 1100), (300, 420), (900, 1366)])
def test_covered_title_is_none(name, colour, place):
    picture = rows(name)
    picture[:, place[0]:place[1]] = colour
    assert read_title(picture, LAYOUT) is None


@pytest.mark.parametrize("name", [*ACTIVE, *INACTIVE])
def test_title_covered_by_a_window_that_shows_the_world_is_none(name):
    game = hud.picture("wb-00000")
    picture = rows(name)
    picture[:, 500:900] = game[720:751, 500:900]
    assert read_title(picture, LAYOUT) is None
    picture = rows(name)
    picture[12:, :] = 60                                             # from below, over the lower half
    assert read_title(picture, LAYOUT) is None


@pytest.mark.parametrize("name", [*ACTIVE, *INACTIVE])
def test_part_of_the_caption_or_more_ink_is_none(name):
    bar = rows(name)[25, 200]
    picture = rows(name)
    picture[:, 108:140] = bar                                        # "MapleSt": the rest lies under a bar of its colour
    assert read_title(picture, LAYOUT) is None
    picture = rows(name)
    picture[1:5, 40:136] = picture[1:18, 40:136].min()               # all the letters, and a line over them
    assert read_title(picture, LAYOUT) is None


@pytest.mark.parametrize("name", [*ACTIVE, *INACTIVE])
def test_window_of_nearly_the_bars_colour_is_none(name):
    off = np.zeros((31, 1366, 1), int)
    for place in ((slice(None), slice(400, 1100)),                   # over the middle of the bar
                  (slice(None), slice(138, None)),                   # over all of it but the caption
                  (slice(18, None), slice(300, 1100))):              # over its lower rows, less than half of them
        off[:] = 0
        off[place] = 12 if place[0].start else 6
        assert read_title((rows(name) - off).astype(np.uint8), LAYOUT) is None, place


@pytest.mark.parametrize("name", [*ACTIVE, *INACTIVE])
def test_small_thing_on_the_bar_does_not_matter(name):
    picture = rows(name)
    picture[6:26, 652:668] = 0                                       # 1.3 % of the bar, as a large mouse pointer
    assert read_title(picture, LAYOUT) is (name in ACTIVE)


def test_other_programs_title_is_none():
    for ink in (0, 145):
        for text in ("Obsidian", "MapleStorm", "Mail - Inbox", "||||||||||||"):
            picture = rows("inactive")
            picture[:, 36:140] = 243
            cv2.putText(picture, text, (43, 14), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (ink, ink, ink), 1, cv2.LINE_AA)
            assert read_title(picture, LAYOUT) is None, (ink, text)


def test_bar_without_a_caption_is_none():
    picture = rows("active-blue")
    picture[:, 36:140] = picture[25, 200]
    assert read_title(picture, LAYOUT) is None


def test_dimmed_screen_is_none():
    assert read_title(rows("dimmed"), LAYOUT) is None                # a screenshot tool lies over the whole monitor


def test_dark_window_colours_are_none():
    for name in (*ACTIVE, *INACTIVE):
        assert read_title(255 - rows(name), LAYOUT) is None


def test_caption_between_the_two_states_is_none():
    black, grey = rows("active-blue").astype(int), rows("grey-caption-on-tint").astype(int)
    assert read_title(((black + grey) // 2).astype(np.uint8), LAYOUT) is None


@pytest.mark.parametrize("shift", [(0, 2), (0, -2), (2, 0), (-1, 0)])
def test_caption_at_another_place_is_none(shift):
    assert read_title(np.roll(rows("active-blue"), shift, axis=(0, 1)), LAYOUT) is None


def test_mouse_pointer_never_turns_the_state_round():
    """Its edge is black, as the active caption is. Over the letters `None` is fine, the other state is not."""
    for name, state in (("active-warm", True), ("inactive", False), ("inactive-night-jpeg", False)):
        answers = Counter(read_title(with_pointer(rows(name), x, y), LAYOUT)
                          for x in range(20, 150, 3) for y in (-6, 0, 4, 10))
        assert not answers[not state], (name, answers)
        for x in (160, 640, 1150, 1300):
            assert read_title(with_pointer(rows(name), x, 4), LAYOUT) is state


def test_fewer_rows_is_none():
    picture = rows("active-blue")
    assert read_title(picture[1:], LAYOUT) is None                   # the window touches the monitor's top
    assert read_title(picture[:0], LAYOUT) is None
    assert read_title(picture[:, :1000], LAYOUT) is None


def test_the_picture_is_not_written_into():
    picture = rows("active-warm")
    picture.setflags(write=False)
    assert read_title(picture, LAYOUT) is True


# --- every saved picture (B1b spec 2.9, done-means) --------------------------------------------------------------------

RECORDINGS = {
    # None: 00325 to 00327 the screen is dimmed, 01000, 01024, 01025 and 01178 to 01199 other windows (looked at by hand)
    "data/runes/capture/wild_boar_land_2026-12-14": ((443, 228), {True: 411, False: 761, None: 28}),
    "data/recordings/ff2_2026-10-21": ((360, 177), {True: 52, False: 252, None: 3}),
}


@pytest.mark.slow
@pytest.mark.parametrize("recording", RECORDINGS)
def test_every_picture_of_a_recording(recording):
    folder = hud.local(recording)
    if folder is None:
        pytest.skip(f"{recording} is not on this PC")
    (x, y), want = RECORDINGS[recording]
    counts = Counter()
    for path in sorted(folder.glob("[0-9]*.png")):
        screen = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if screen is not None:
            counts[read_title(screen[y - 31:y, x:x + 1366], LAYOUT)] += 1
    assert counts == want
