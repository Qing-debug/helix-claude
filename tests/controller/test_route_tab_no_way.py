"""DES-B10 unit c1, DES-B7 A1: the end sentence for a map the class cannot walk (stop.json reason `no_way`)."""
import json

import pytest

from src.gui.run_texts import endedText, stopText


@pytest.mark.parametrize("source", ["", "button", "hotkey"])
def test_no_way_names_both_stops(tmp_path, source):
    error = "Kanna cannot get from stop 1 at (31, 40) to stop 2 at (90, 40) on this map"
    (tmp_path / "stop.json").write_text(json.dumps({"reason": "no_way", "error": error}), encoding="utf-8")
    assert endedText(5, f"no_way/{source}", tmp_path, f"error: {error}", looks=False, ran=False, auto=False) == (
        f"Could not start: {error}. Open the map in the map editor. It marks the place without a way, and every place "
        "where it needs an answer from you.")


def test_no_way_is_no_clean_end():
    """`stopText` is what the tab also writes to the console box, for a stop only."""
    assert stopText(5, "no_way/") is None
    assert stopText(5, "no_way/button") is None  # Stop pressed while the map loaded
