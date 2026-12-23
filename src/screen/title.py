"""Does the title bar of the game window look active (B1b spec 2.9)? Windows draws the caption black while the window
has the keyboard and grey while another one has it. Read from the picture alone; Windows is asked nothing.

The bar's own colour does not decide: it takes the tint of the wallpaper behind it (another one at another place of the
window, and running from one tint to another along the bar), and at a change it follows up to a picture after the
caption."""
from __future__ import annotations

import cv2
import numpy as np

from src.screen.layout import TITLE_BLOCK_W, HudLayout

LETTER = 77              # a pixel of `title_caption` from here on belongs to a letter: 30 % ink
CORE = 230               # 90 % ink: the inside of the letters, whose level is the caption's
STANDS_OUT = 0.3         # a letter's pixel is darker than the bar by this part of the caption's difference to it
SHAPE_MIN = 0.9          # the part of the letters' pixels, and of the others, that has to look so
NEAR = 8                 # levels a pixel may be off the colour of its block: saved JPEG pictures need more than 2
FLAT_MIN = 0.95          # the part of the pixels that is; the mouse pointer covers about 1 %
STEP_MAX = 4             # levels from one block to the next: at most 2 in the tint, more at the edge of a window


def read_title(rows: np.ndarray, layout: HudLayout) -> bool | None:
    """`rows` = the `layout.title_h` rows right above the game picture, as wide as it, BGR. True: the title bar looks
    active, the keys go to the game. False: it looks inactive, they go to another window. None: it cannot be read (fewer
    rows, something lies over it, another program's title, colours nobody has seen yet), so nobody knows."""
    if rows.shape != (layout.title_h, layout.size[0], 3):
        return None
    x1, y1, x2, y2 = layout.title_caption_box
    caption = rows[y1:y2, x1:x2]
    ink = layout.title_caption
    empty = caption[ink == 0]
    levels = cv2.cvtColor(caption, cv2.COLOR_BGR2GRAY)
    bar, letters = float(np.median(levels[ink == 0])), float(np.median(levels[ink >= CORE]))
    state = next((state for state in layout.title_states if state.bar[0] <= bar <= state.bar[1]
                  and state.caption[0] <= letters <= state.caption[1]), None)
    if state is None:
        return None
    dark = levels <= bar - STANDS_OUT * (bar - letters)
    letter = ink >= LETTER
    if dark[letter].mean() < SHAPE_MIN or dark[~letter].mean() > 1 - SHAPE_MIN:
        return None
    return state.active if _is_free(rows, layout, np.median(empty, axis=0)) else None


def _is_free(rows: np.ndarray, layout: HudLayout, colour: np.ndarray) -> bool:
    """Nothing lies over the bar right of the caption: it goes on in the caption's own bar colour without an edge."""
    x1, y1, x2, y2 = layout.title_flat_box
    blocks = rows[y1:y2, x1:x2].reshape(y2 - y1, -1, TITLE_BLOCK_W, 3).astype(np.int16)
    colours = np.median(blocks, axis=(0, 2))
    if np.abs(np.diff(np.vstack([colour, colours]), axis=0)).max() > STEP_MAX:
        return False
    return bool((np.abs(blocks - colours[:, None]).max(axis=3) <= NEAR).mean() >= FLAT_MIN)
