"""DES-B10 unit c1: the Route tab's end sentence for a map the class cannot walk (stop.json reason `no_way`)."""
import pytest

from src.gui import route_tab

NO_WAY = "Could not start: this class cannot walk every leg of the map. The console box names the two stops."


@pytest.mark.parametrize("source", ["", "button", "hotkey"])
@pytest.mark.parametrize("with_folder", [False, True])
def test_no_way_reads_as_its_own_sentence(tmp_path, source, with_folder):
    """The reason is read before the exit code: 5 has a sentence of its own, for a map that did not load."""
    folder = tmp_path if with_folder else None
    assert route_tab.endedText(5, f"no_way/{source}", folder) == NO_WAY
    assert route_tab.endedText(5, "none/", folder) == "Could not start: the map, route or character icon did not load."


def test_no_way_is_no_clean_end():
    """`stopText` is what the tab also writes to the console box, for a stop only."""
    assert route_tab.stopText(5, "no_way/") is None
    assert route_tab.stopText(5, "no_way/button") is None  # Stop pressed while the map loaded
