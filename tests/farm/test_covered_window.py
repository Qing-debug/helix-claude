"""The covered-window test (`src/farm/measure/covered_window.py`, DES-B6a 2.10) with a stand-in for the watch that sees only
bright windows; the pasting, the rules and the judging are the real ones."""

from pathlib import Path

import numpy as np
import pytest

import src.farm.measure.covered_window as covered_window
from src.farm.measure.covered_window import Case, Row, run_cases
from src.farm.measure.false_alarms import Entry
from src.screen.types import HudState, Overlay, ScreenFrame

S = 1_000_000_000
T0 = 500 * S
MIDDLE = (683, 415)  # of the game picture, which lies under 31 rows of title bar


class _Finder:
    def undecided(self, _box: object) -> bool:
        return False


class _Watch:
    def __init__(self) -> None:
        self.windows = _Finder()
        self.first_ns: int | None = None

    def step(self, frame: ScreenFrame) -> HudState:
        x, y = MIDDLE
        overlays: tuple[Overlay, ...] = ()
        if frame.bgr[y - 60, x, 0] > 100:
            if self.first_ns is not None:  # listed from its second picture on
                overlays = (Overlay((583, 340, 783, 490), self.first_ns, "unknown", ""),)
            self.first_ns = self.first_ns or frame.t_ns
        return HudState(t_ns=frame.t_ns, minimap_seen=True, hud_seen=True, game_box=(0, 31, 1366, 799), title_active=True,
                        hp=0.9, mp=0.8, exp=0.5, level=200, exp_points=1000, dead=False, overlays=overlays, summons={})


def played(look: str, monkeypatch: pytest.MonkeyPatch) -> tuple[bool, Row]:
    """One case at one start point of a black recording of 20 s."""
    picture = np.zeros((799, 1366, 3), np.uint8)
    frames = [ScreenFrame(picture, T0 + n * S // 5, (12, 64, 202, 184)) for n in range(101)]
    monkeypatch.setattr(covered_window, "make_watch", lambda _: _Watch())
    monkeypatch.setattr(covered_window, "load_pictures", lambda _: iter(frames))
    monkeypatch.setattr(covered_window, "screenshot", lambda _: picture)
    monkeypatch.setattr(covered_window, "all_cases", lambda _: [Case("middle", (200, 150), look, "at once")])
    entry = Entry(Path("a"), "recorder", "play", "kanna", True, None, None, True, (), False)
    passed, (row,) = run_cases([(entry, T0, (T0, T0 + 20 * S))], "kanna", points=1)
    assert not picture.any()  # drawn on copies
    return passed, row


def test_a_window_that_ends_the_run_in_time_is_counted_as_seen(monkeypatch: pytest.MonkeyPatch) -> None:
    passed, row = played("light", monkeypatch)
    assert passed and not row.missed and [one.after_s for one in row.seen] == [1.0]


def test_a_window_that_the_watch_does_not_list_is_counted_as_missed(monkeypatch: pytest.MonkeyPatch) -> None:
    passed, row = played("dark", monkeypatch)
    assert not passed and not row.seen and len(row.missed) == 1
    assert row.missed[0].after_s is None and row.missed[0].wrong[0].startswith("no cause")
