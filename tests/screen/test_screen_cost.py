"""`tools/screen_cost.py` (M4 part a, B1a spec 2.10) with stand-in captures and cameras: no screen, no key, no window."""
import re
import sys
import threading
import time
from pathlib import Path

import cv2
import pytest

from tools import screen_cost

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tests" / "farm"), str(ROOT / "tests" / "vision")]
from test_minimap_follow import build_screen  # noqa: E402
from test_record_game import Capture  # noqa: E402

ARMS = ["off", "0.2", "0.2 with HudWatch and recorder", "0.5"]
RUN = re.compile(r"run (\d)/\d, (.+?): ([\d.]+) minimap pictures/s, longest gap (\S+) ms, CPU [\d.]+ s \(\d+ % of one core\), "
                 r"(\d+) searches, longest (\S+) ms, longest screen gap while searching (\S+) ms")


@pytest.fixture
def quick(monkeypatch):
    monkeypatch.setattr(screen_cost, "SETTLE_S", 0.3)


@pytest.fixture
def capture(monkeypatch):
    made: list[Capture] = []

    def make(**kwargs) -> Capture:
        made.append(Capture(**kwargs))
        monkeypatch.setattr(screen_cost.runtime, "start_capture", made[-1])
        return made[-1]

    yield make
    for one in made:
        one.stop.set()


def only(monkeypatch, *arms: str) -> None:
    """Runs just these arms, in this order: a whole run is eight, and takes 6.5 s here."""
    named = {arm[0]: arm for arm in screen_cost.ARMS}
    monkeypatch.setattr(screen_cost, "ORDER", tuple(named[name] for name in arms))


def run(tmp_path: Path, seconds: str = "0.5") -> int:
    return screen_cost.main(["--seconds", seconds], state_dir=tmp_path / "data" / "farm")


@pytest.mark.parametrize("args", [["--seconds", "0"], ["--seconds", "-1"], ["--seconds", "nan"], ["--seconds", "inf"],
                                  ["--seconds", "x"], ["--nonsense"]])
def test_a_wrong_number_is_refused(args, tmp_path, monkeypatch):
    monkeypatch.setattr(screen_cost.runtime, "start_capture", lambda *a, **k: pytest.fail("the capture was started"))
    assert screen_cost.main(args, state_dir=tmp_path / "data" / "farm") == 2


def test_no_minimap_is_exit_3(tmp_path, capture, monkeypatch, capsys):
    capture(pictures=0)
    monkeypatch.setattr(screen_cost, "FIRST_FRAME_S", 0.2)
    assert run(tmp_path) == 3
    assert "no minimap frame" in capsys.readouterr().out
    assert not (tmp_path / "data").exists()


@pytest.mark.slow
def test_every_arm_in_order_and_then_reversed(tmp_path, capture, quick, monkeypatch, capsys):
    capture()
    holders, periods = [], []
    make = screen_cost.StampedFrame

    def holder():
        holders.append(make())
        return holders[-1]

    monkeypatch.setattr(screen_cost, "StampedFrame", holder)
    monkeypatch.setattr(screen_cost, "_pause", lambda s: (periods.append(holders[0].screen_period_s), time.sleep(s)))
    assert run(tmp_path) == 0
    assert periods[1::2] == [None, 0.2, 0.2, 0.5, 0.5, 0.2, 0.2, None]       # [settle, counted] per run
    said = capsys.readouterr().out
    runs = RUN.findall(said)
    assert [(int(r[0]), r[1]) for r in runs] == list(enumerate(ARMS + ARMS[::-1], start=1)), said
    assert all(float(r[2]) > 10 and float(r[3]) > 0 for r in runs), said      # the stand-in gives 50 a second
    assert said.count("HUD: ") == 2 and "anchor_ok 100.0 %" in said
    assert "every arm was measured" in said
    [out] = (tmp_path / "data" / "farm" / "screen_cost").iterdir()
    assert sorted(p.name for p in out.iterdir()) == ["run-3", "run-6"] and str(out) in said
    assert not any(t.name in ("hud-watch", "game-recorder") and t.is_alive() for t in threading.enumerate())


@pytest.mark.slow
@pytest.mark.parametrize("counted, code", [(4, 1), (5, 0)])             # half of the 10 that 2 s at 0.2 s give is 5
def test_a_hud_arm_needs_half_of_its_pictures(tmp_path, capture, quick, monkeypatch, capsys, counted, code):
    class Counted(screen_cost.HudRecording):
        def stop(self) -> None:
            super().stop()
            self.anchor_ok = counted

    capture()
    only(monkeypatch, "0.2 with HudWatch and recorder")
    monkeypatch.setattr(screen_cost, "HudRecording", Counted)
    monkeypatch.setattr(screen_cost, "saved_pictures", lambda out: counted)
    monkeypatch.setattr(screen_cost, "_pause", lambda s: time.sleep(0.1))
    assert run(tmp_path, "2") == code
    said = capsys.readouterr().out
    assert ("run 1 (the HUD was read in 4 pictures, under 5), run 1 (4 pictures were saved, under 5)" in said) == bool(code)


@pytest.mark.slow
def test_an_arm_without_a_minimap_picture_is_exit_1(tmp_path, capture, quick, monkeypatch, capsys):
    capture(pictures=5)
    only(monkeypatch, "off")
    assert run(tmp_path) == 1
    assert "run 1 (no minimap picture)" in capsys.readouterr().out


class Stopped:
    """The shared camera over a made monitor with a minimap. Once stopped, its next grab never returns: the capture
    loop has no end of its own, so its thread (a daemon) stays there."""

    def __init__(self, gray) -> None:
        self.picture, self.stop = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), threading.Event()

    def ensure(self) -> None:
        pass

    def renew(self) -> None:
        pass

    def grab_stamped(self, region=None):
        if self.stop.wait(0.005):
            threading.Event().wait()
        if region is None:
            return self.picture.copy(), time.perf_counter_ns()
        x1, y1, x2, y2 = region
        return self.picture[y1:y2, x1:x2].copy(), time.perf_counter_ns()


@pytest.mark.slow
def test_the_real_capture_loop_is_timed(tmp_path, quick, monkeypatch, capsys):
    """The real capture thread over a made monitor, searched every 0.3 s: its searches are found by the thread's name,
    and the screen pictures around them by their stamps."""
    import src.vision.vision as vision

    camera = Stopped(build_screen()[0])
    start = screen_cost.runtime.start_capture
    monkeypatch.setattr(screen_cost.runtime, "start_capture", lambda shared: start(shared, camera))
    monkeypatch.setattr(vision, "MINIMAP_POSITION_RECALC_S", 0.3)
    only(monkeypatch, "off", "0.2")
    match = cv2.matchTemplate
    try:
        assert run(tmp_path, "1") == 0
    finally:
        camera.stop.set()
    assert cv2.matchTemplate is match                        # the wrapper is taken off again
    runs = RUN.findall(capsys.readouterr().out)
    assert len(runs) == 2
    assert all(int(r[4]) >= 2 and r[5] != "-" for r in runs), runs
    assert [r[6] == "-" for r in runs] == [r[1] == "off" for r in runs]
    assert all(float(r[6]) >= 150 for r in runs if r[1] != "off"), runs      # about the period


@pytest.mark.slow
def test_a_capture_that_broke_marks_that_run_and_every_later_one(tmp_path, capture, quick, monkeypatch, capsys):
    """After a break the template matches may no longer come in fours, so the search times are not to be trusted."""
    capture()
    only(monkeypatch, "off", "off", "off")
    holders, pauses = [], []
    make = screen_cost.StampedFrame

    def holder():
        holders.append(make())
        return holders[-1]

    def pause(seconds):
        pauses.append(seconds)
        if len(pauses) == 4:                              # while run 2 is counted
            holders[0].capture_restarts = 1
        time.sleep(seconds)

    monkeypatch.setattr(screen_cost, "StampedFrame", holder)
    monkeypatch.setattr(screen_cost, "_pause", pause)
    assert run(tmp_path) == 1
    said = capsys.readouterr().out
    assert "run 1 (the capture broke)" not in said
    assert all(f"run {number} (the capture broke)" in said for number in (2, 3)), said
