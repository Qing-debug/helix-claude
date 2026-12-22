from types import SimpleNamespace

import numpy as np

from src.vision.vision_helper_lib import findInGameMinimapBorder

CORNERS = ["left_top", "right_top", "right_bot", "left_bot"]


def test_find_in_game_minimap_border_returns_the_corner_centres_and_prints_nothing(capsys):
    matched = {corner: SimpleNamespace(x=10 * i, y=20 + i, conf_score=0.99) for i, corner in enumerate(CORNERS)}
    borders = {corner: np.zeros((4, 6), dtype=np.uint8) for corner in CORNERS}  # 4 px tall, 6 px wide

    centres = findInGameMinimapBorder(matched, borders, CORNERS)

    assert centres == {"left_top": (3, 22), "right_top": (13, 23), "right_bot": (23, 24), "left_bot": (33, 25)}
    assert capsys.readouterr().out == ""  # H137: the minimap-found printout is gone
