"""DES-B1a unit U1: the values the screen readers share (`src/screen/types.py`)."""
import dataclasses

import pytest

from src.screen.types import ExpReading, HudState

STATE = HudState(t_ns=5, minimap_seen=True, hud_seen=True, game_box=(0, 31, 1366, 799), title_active=None, hp=1.0, mp=0.5,
                 exp=0.6248, level=53, exp_points=87259, dead=False, overlays=(), summons={})


@pytest.mark.parametrize("minimap, hud", [(True, True), (True, False), (False, True), (False, False)])
def test_anchor_ok_needs_the_minimap_and_the_hud(minimap, hud):
    state = dataclasses.replace(STATE, minimap_seen=minimap, hud_seen=hud)
    assert state.anchor_ok is (minimap and hud)


def test_exp_reading_is_the_states_level_points_and_fraction():
    assert STATE.exp_reading == ExpReading(level=53, points=87259, fraction=0.6248)
    unread = dataclasses.replace(STATE, level=None, exp_points=None, exp=None)
    assert unread.exp_reading == ExpReading(None, None, None)
