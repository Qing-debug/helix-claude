"""The readers over every picture of the two recordings (B1a U2, done-means). Local and slow: skipped where the
recordings are not on this PC. The pictures hold other windows of Hong's, so nothing of them is written anywhere."""
from __future__ import annotations

import cv2
import hud_pictures as hud
import pytest

from src.screen.bars import ReadMemory, read_hud
from src.screen.layout import DEFAULT_LAYOUT, find_game, load_layout

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
RECORDINGS = ("data/runes/capture/wild_boar_land_2026-12-14", "data/recordings/ff2_2026-10-21")

# Pictures in which a part is not readable, each looked at by hand.
UNREADABLE = {
    "hp": {
        "00255",                                          # a window over the numbers from x 660 on
        "00322",                                          # a window dims the HUD
        "00824", "00827", "00830", "00988", "00993",      # the bar flashes pale (low HP): the number reads, the bar
                                                          # reads 0, so neither is believed (spec F3)
        "00918",                                          # the fill's end through a digit, the bar pale: rule c
    },                                                    # needs a clean bar
    "mp": {"00255"},
    "exp": {"00255"},
}


def anchored_games(folder):
    """(name, game picture) of every picture of a recording whose HUD the landmark finds, in order."""
    origin = None
    for path in sorted(folder.glob("*.png")):
        screen = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if screen is None:
            continue
        if origin is not None:
            x, y = origin
            game = screen[y:y + 768, x:x + 1366]
            if game.shape[:2] == (768, 1366) and LAYOUT.landmark_score(game) >= LAYOUT.landmark_min:
                yield path.stem, game
                continue
        found = find_game(screen, LAYOUT)
        if found is None:
            continue
        origin = found
        x, y = origin
        yield path.stem, screen[y:y + 768, x:x + 1366]


@pytest.mark.slow
@pytest.mark.parametrize("recording", RECORDINGS)
def test_every_anchored_picture_of_a_recording_reads(recording):
    folder = hud.local(recording)
    if folder is None:
        pytest.skip(f"{recording} is not on this PC")
    memory = ReadMemory()
    missing = {"hp": [], "mp": [], "exp": []}
    pictures = 0
    for name, game in anchored_games(folder):
        pictures += 1
        readings, memory = read_hud(game, LAYOUT, memory)
        for field, names in missing.items():
            if getattr(readings, field) is None:
                names.append(name)
    assert pictures > 250
    unexpected = {field: sorted(set(names) - UNREADABLE[field]) for field, names in missing.items()}
    assert unexpected == {"hp": [], "mp": [], "exp": []}
