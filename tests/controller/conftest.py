"""The window of these tests never sees this PC's own needs-a-look note: the app takes a click for a person (H186), so a
test could free a start that waits for Hong, and a real block would turn the tests red."""
from pathlib import Path

import pytest

from src.gui import route_tab


@pytest.fixture(autouse=True)
def note_dir(monkeypatch, tmp_path) -> Path:
    """Where a `RouteTab` built without `state_dir` looks for the note."""
    folder = tmp_path / "farm_state"
    monkeypatch.setattr(route_tab, "STATE_DIR", folder)
    return folder
