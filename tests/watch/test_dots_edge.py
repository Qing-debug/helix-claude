"""How far another player's dot may be cut by the edge of the minimap and still be found (EDGE279): the limit as it is.

`_is_one_dot` wants MIN_SIDE (4) core pixels each way, and the core is 6 px wide, so a dot is found while its centre lies
inside the picture and missed once half of its 10 columns or rows are outside. The player's own dot is read further out
(`src/route/character.py`, up to a cut of 7), so another player exactly on the edge is the one the watch does not see.
"""

from pathlib import Path

import cv2
import numpy as np
import pytest

from src.watch.dots import counted, find_dots

REPO = Path(__file__).resolve().parent.parent.parent
SIZE = 10
FOUND_UP_TO = 4


def _rgb(path: Path) -> np.ndarray:
    bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert bgr is not None, path
    return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


ICON = _rgb(REPO / "assets" / "chr" / "chr.png")  # every marker of the game has this outline and ring
CORE = np.ptp(ICON.astype(int), axis=2) >= 100
SHOWN = np.hypot(*np.mgrid[-4.5:5, -4.5:5]) <= 5.1  # the round marker without the icon file's corners


@pytest.mark.parametrize("side", ["left", "right", "top", "bottom"])
@pytest.mark.parametrize("colour, cls", [((238, 17, 17), "stranger"), ((255, 153, 0), "party")])
def test_another_players_dot_is_found_until_half_of_it_is_outside(side, colour, cls):
    picture = _rgb(REPO / "tests" / "fixtures" / "character" / "own_dot_alone.png")
    height, width = picture.shape[:2]
    shade = ICON[:, :, :1] / 254  # the core's softer rim
    marker = np.where(CORE[:, :, None], np.array(colour) * shade, ICON).astype(np.uint8)
    for cut in range(SIZE):
        left, top = {"left": (-cut, 40), "right": (width - SIZE + cut, 20), "top": (30, -cut),
                     "bottom": (110, height - SIZE + cut)}[side]
        frame = picture.copy()
        x0, y0, x1, y1 = max(left, 0), max(top, 0), min(left + SIZE, width), min(top + SIZE, height)
        part = np.s_[y0 - top:y1 - top, x0 - left:x1 - left]
        frame[y0:y1, x0:x1][SHOWN[part]] = marker[part][SHOWN[part]]
        assert [dot.cls for dot in counted(find_dots(frame))] == ([cls] if cut <= FOUND_UP_TO else []), f"cut {cut}"
