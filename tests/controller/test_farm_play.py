"""A whole farm run in the main window, played by `tools/route_tab_sim.py farm` (DES-B7, A5): the real tab, the real
`make_farm_session`, the simulator's parts. The window stays hidden; no board, no key, no capture."""
import sys
from pathlib import Path

import pytest
from returns.pipeline import is_successful

from src.gui import route_tab
from src.route import runtime

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))  # the tool is a script, not a package

import route_tab_sim  # noqa: E402


@pytest.mark.slow
def test_a_farm_run_from_start_to_the_look_at_its_end(tmp_path, monkeypatch):
    """Hong presses Start for the farm: he must see it start, farm and end, and be able to start again. The app has the
    keyboard all the time, which would stop a real run."""
    monkeypatch.setattr("tkinter.Misc.focus_get", lambda widget: widget)
    holder = runtime.SharedFrame()
    pump = route_tab_sim.FramePump(holder, (61, 162, 3))
    pump.start()
    try:
        plays = {}
        for end in (None, "unknown_window"):
            played = route_tab_sim.play_farm(holder, tmp_path / str(end), end=end, minutes=2.0, speed=60.0, show=False)
            assert is_successful(played), played
            plays[end] = played.unwrap()
    finally:
        pump.stop()
    for play in plays.values():
        assert [verdict.line() for verdict in play.verdicts if verdict.result == "FAIL"] == []
        assert play.had_keyboard and "running" in {state for state, _ in play.texts}
        assert play.running_numbers.startswith("Farming") and "EXP +" in play.running_numbers
        assert play.numbers.startswith("Farmed for ")
    limit, window = plays[None], plays["unknown_window"]
    assert limit.texts[-1] == ("ended", "Ended: The time limit was reached.") and limit.panel == ""
    assert "Something Helix does not know lay over the game" in window.panel and window.start_with_panel == "disabled"
    assert window.after_look == "ready"
    assert not route_tab.STATE_DIR.exists()  # the PC's own note is never touched (here conftest's stand-in for it)
