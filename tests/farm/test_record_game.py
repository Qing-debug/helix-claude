"""`python -m src.farm.measure.record_game` (B1a spec 2.9) with a stand-in capture: no camera, no key, no window.

The stand-in publishes a game picture of `tests/screen/data` (black but for the numbers, bars and landmark) on a
1920x1080 monitor, so the real `HudWatch` and `PictureRecorder` read and save it."""
import inspect
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.farm import needs_look
from src.farm.measure import record_game
from src.screen.record import PictureWriter, load_pictures
from src.screen.types import ScreenFrame
from src.screen.watch import HudWatch

ROOT = Path(__file__).resolve().parents[2]
AT = (443, 228)                  # the game's top left on the stand-in monitor
SHORT = "0.02"                   # minutes: 1.2 s of recording


def monitor(game_visible: bool = True) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """The monitor's picture and the minimap's box in it."""
    screen = np.zeros((1080, 1920, 3), np.uint8)
    x, y = AT
    if game_visible:
        game = cv2.imread(str(ROOT / "tests" / "screen" / "data" / "wb-00000.png"), cv2.IMREAD_COLOR)
        assert game is not None
        screen[y:y + game.shape[0], x:x + game.shape[1]] = game
    return screen, (x + 12, y + 33, x + 202, y + 153)


class Capture:
    """Stands in for `runtime.start_capture`: a thread that publishes one picture again and again with new stamps.
    `pictures` None = for ever; 0 = no picture at all, not even the minimap's frame."""

    def __init__(self, *, game_visible: bool = True, pictures: int | None = None) -> None:
        self.game_visible, self.pictures = game_visible, pictures
        self.stop = threading.Event()
        self.periods: list[object] = []          # the holder's screen_period_s at each start

    def __call__(self, shared, camera=None) -> threading.Thread:
        self.periods.append(shared.screen_period_s)
        picture, box = monitor(self.game_visible)

        def publish() -> None:
            given = 0
            while not self.stop.wait(0.02):
                if self.pictures is not None and given >= self.pictures:
                    continue
                given += 1
                with shared.minimap_frame_lock:
                    shared.minimap_frame = np.zeros((120, 190, 3), np.uint8)
                    shared.minimap_frame_ns = time.perf_counter_ns()
                with shared.screen_new:
                    shared.screen = ScreenFrame(picture, time.perf_counter_ns(), box)
                    shared.screen_new.notify_all()

        thread = threading.Thread(target=publish, name="stand-in-capture", daemon=True)
        thread.start()
        return thread


@pytest.fixture
def capture(monkeypatch):
    made: list[Capture] = []

    def make(**kwargs) -> Capture:
        made.append(Capture(**kwargs))
        monkeypatch.setattr(record_game.runtime, "start_capture", made[-1])
        return made[-1]

    yield make
    for one in made:
        one.stop.set()


@pytest.fixture
def state_dir(tmp_path):
    return tmp_path / "main" / "data" / "farm"


def run(state_dir: Path, *args: str) -> int:
    return record_game.main(list(args), state_dir=state_dir)


def session(out: Path) -> dict:
    return json.loads((out / "pictures" / "session.json").read_text(encoding="utf-8"))


def no_capture(*args, **kwargs):
    raise AssertionError("the capture was started")


# --- refusals: exit 2, before the capture starts -----------------------------------------------------------------------

@pytest.mark.parametrize("args", [
    ["--minutes", "0", "--label", "a"], ["--minutes", "-1", "--label", "a"], ["--minutes", "240.5", "--label", "a"],
    ["--minutes", "nan", "--label", "a"], ["--minutes", "inf", "--label", "a"], ["--minutes", "soon", "--label", "a"],
    ["--minutes", "1", "--label", "a b"], ["--minutes", "1", "--label", "../a"], ["--minutes", "1", "--label", ""],
    ["--minutes", "1"], ["--label", "a"], ["--minutes", "1", "--label", "a", "--nonsense"], ["show"],
])
def test_a_wrong_number_or_label_is_refused(args, state_dir, monkeypatch):
    monkeypatch.setattr(record_game.runtime, "start_capture", no_capture)
    assert run(state_dir, *args) == 2
    assert not state_dir.parent.exists()


def refused(state_dir: Path, out: Path) -> int:
    return run(state_dir, "--minutes", "1", "--label", "a", "--out", str(out))


def test_out_in_a_worktrees_data_is_refused(tmp_path, state_dir, monkeypatch, capsys):
    monkeypatch.setattr(record_game.runtime, "start_capture", no_capture)
    out = tmp_path / "main" / ".worktrees" / "w1" / "data" / "pictures" / "x"
    assert refused(state_dir, out) == 2
    assert not out.exists() and str(state_dir.parent) in capsys.readouterr().out


def test_out_outside_data_or_holding_something_is_refused(tmp_path, state_dir, monkeypatch):
    monkeypatch.setattr(record_game.runtime, "start_capture", no_capture)
    data = state_dir.parent
    (data / "full").mkdir(parents=True)
    (data / "full" / "kept.txt").write_text("x", encoding="utf-8")
    (data / "a_file").write_text("x", encoding="utf-8")
    for out in (tmp_path / "elsewhere", data, data / ".." / "escaped", tmp_path / "main" / "database" / "x",
                data / "full", data / "a_file"):
        assert refused(state_dir, out) == 2, out
    assert sorted(p.name for p in (data / "full").iterdir()) == ["kept.txt"]


@pytest.mark.slow
def test_an_empty_folder_in_data_is_taken(state_dir, capture):
    capture()
    out = state_dir.parent / "empty"
    out.mkdir(parents=True)
    assert run(state_dir, "--minutes", SHORT, "--label", "a", "--out", str(out)) == 0
    assert session(out)["pictures"] > 0


@pytest.mark.slow
def test_out_from_a_worktree_lands_in_the_main_checkout(tmp_path, capture):
    main = tmp_path / "main"
    worktree = main / ".worktrees" / "w1"
    (main / ".git" / "worktrees" / "w1").mkdir(parents=True)
    worktree.mkdir(parents=True)
    (worktree / ".git").write_text(f"gitdir: {main / '.git' / 'worktrees' / 'w1'}\n", encoding="utf-8")
    capture()
    state = needs_look._main_checkout(worktree) / "data" / "farm"

    assert run(state, "--minutes", SHORT, "--label", "wb-1") == 0

    [out] = (main / "data" / "farm" / "pictures").iterdir()
    assert re.fullmatch(r"\d{8}-\d{6}-wb-1", out.name) and session(out)["pictures"] > 0
    assert not (worktree / "data").exists()
    # without a state_dir the tool takes B6a's, which is the main checkout's whatever checkout runs it
    assert inspect.signature(record_game.main).parameters["state_dir"].default == needs_look.STATE_DIR
    assert needs_look.STATE_DIR == needs_look._main_checkout(ROOT) / "data" / "farm"
    if (ROOT / ".git").is_file():
        assert not needs_look.STATE_DIR.is_relative_to(ROOT)


# --- a recording -------------------------------------------------------------------------------------------------------

@pytest.mark.slow
def test_a_recording_saves_pictures_and_prints_what_was_read(state_dir, capture, capsys):
    stand_in = capture()
    out = state_dir.parent / "rec"
    assert run(state_dir, "--minutes", SHORT, "--label", "a", "--out", str(out)) == 0
    assert stand_in.periods == [0.2]             # switched on before the capture starts
    saved = session(out)["pictures"]
    assert saved == len(list(load_pictures(out))) > 0
    said = capsys.readouterr().out
    assert f"pictures saved: {saved}" in said
    assert "anchor_ok 100.0 %, HP 100.0 %, MP 100.0 %, EXP 100.0 %, level " in said
    read = int(re.search(r"of the (\d+) pictures read", said)[1])
    assert f"level {100 * (read - 1) / read:.1f} %" in said      # a level counts from the second picture on
    assert "anchor_ok with HP, MP and EXP: 100.0 %" in said
    assert "full-pace hours: 0.000" in said and " GB written" in said
    assert not any(t.name in ("hud-watch", "game-recorder") and t.is_alive() for t in threading.enumerate())


def test_what_cannot_be_read_counts_as_not_read():
    recording = record_game.HudRecording(record_game.runtime.SharedFrame(), Path("never-made"))
    from src.screen.types import HudState
    nothing = dict(game_box=None, title_active=None, hp=None, mp=None, exp=None, level=None, exp_points=None, dead=None,
                   overlays=(), summons={})
    recording._count(HudState(t_ns=1, minimap_seen=True, hud_seen=False, **nothing))
    recording._count(HudState(t_ns=2, minimap_seen=True, hud_seen=True, **{**nothing, "hp": 0.0, "mp": 0.5}))
    recording._count(HudState(t_ns=3, minimap_seen=True, hud_seen=True, **{**nothing, "hp": 1.0, "mp": 0.5,
                                                                           "exp": 0.0}))
    assert (recording.states, recording.anchor_ok, recording.hp, recording.mp, recording.exp, recording.level,
            recording.complete) == (3, 2, 2, 2, 1, 0, 1)


def test_no_minimap_is_exit_3(state_dir, capture, monkeypatch, capsys):
    capture(pictures=0)
    monkeypatch.setattr(record_game, "FIRST_FRAME_S", 0.2)
    assert run(state_dir, "--minutes", SHORT, "--label", "a") == 3
    assert "no minimap frame" in capsys.readouterr().out
    assert not state_dir.parent.exists()


@pytest.mark.slow
def test_nothing_saved_is_exit_1(state_dir, capture, capsys):
    capture(game_visible=False)                  # the game is never found, so there is nothing to save
    assert run(state_dir, "--minutes", SHORT, "--label", "a", "--out", str(state_dir.parent / "rec")) == 1
    said = capsys.readouterr().out
    assert "pictures saved: 0" in said and "no picture was saved" in said


@pytest.mark.slow
def test_no_new_picture_ends_the_recording_with_exit_1(state_dir, capture, monkeypatch, capsys):
    capture(pictures=5)
    monkeypatch.setattr(record_game, "NO_PICTURE_S", 0.5)
    began = time.monotonic()
    assert run(state_dir, "--minutes", "1", "--label", "a", "--out", str(state_dir.parent / "rec")) == 1
    assert time.monotonic() - began < 30
    said = capsys.readouterr().out
    assert "no new picture for 0.5 s" in said and session(state_dir.parent / "rec")["pictures"] > 0


def test_a_failing_watch_is_exit_1(state_dir, capture, monkeypatch, capsys):
    capture()
    step, calls = HudWatch.step, []

    def failing(self, frame):
        calls.append(1)
        if len(calls) > 3:
            raise ValueError("boom")
        return step(self, frame)

    monkeypatch.setattr(HudWatch, "step", failing)
    assert run(state_dir, "--minutes", "1", "--label", "a", "--out", str(state_dir.parent / "rec")) == 1
    assert "the HUD watch failed: ValueError: boom" in capsys.readouterr().out


def test_a_failing_write_is_exit_1(state_dir, capture, monkeypatch, capsys):
    """Through the real recorder, so that its line on an error stays the one `HudRecording` knows it by."""
    capture()
    add, calls = PictureWriter.add, []

    def failing(self, cut):
        calls.append(1)
        if len(calls) > 2:
            raise OSError("disk gone")
        add(self, cut)

    monkeypatch.setattr(PictureWriter, "add", failing)
    assert run(state_dir, "--minutes", "1", "--label", "a", "--out", str(state_dir.parent / "rec")) == 1
    said = capsys.readouterr().out
    assert "pictures: the recording ended: OSError: disk gone" in said
    assert session(state_dir.parent / "rec")["pictures"] == 2


def test_a_recorder_that_cannot_start_is_exit_1_and_leaves_no_thread(state_dir, capture, monkeypatch, capsys):
    capture()

    def cannot(self):
        from returns.result import Failure
        return Failure("no pictures can be saved: full")

    monkeypatch.setattr(PictureWriter, "open", cannot)
    assert run(state_dir, "--minutes", SHORT, "--label", "a") == 1
    assert "no pictures can be saved: full" in capsys.readouterr().out
    assert not any(t.name == "hud-watch" and t.is_alive() for t in threading.enumerate())


def test_ctrl_c_ends_the_recording_and_keeps_it(state_dir, capture, monkeypatch, capsys):
    capture()
    out = state_dir.parent / "rec"

    def interrupted(seconds: float) -> None:
        deadline = time.monotonic() + 10
        while not list((out / "pictures").glob("*.hxp")) and time.monotonic() < deadline:
            time.sleep(0.01)
        raise KeyboardInterrupt

    monkeypatch.setattr(record_game, "_pause", interrupted)
    assert run(state_dir, "--minutes", "1", "--label", "a", "--out", str(out)) == 0
    assert "stopped by Ctrl+C" in capsys.readouterr().out and session(out)["pictures"] > 0


@pytest.mark.slow
def test_record_game_builds_no_link(tmp_path):
    """A whole run in a fresh interpreter: afterwards the module that talks to the board was never imported, and no key
    hook or stop control was made."""
    script = f"""
import sys
sys.path[:0] = [{str(ROOT)!r}, {str(Path(__file__).parent)!r}]
from pathlib import Path
import test_record_game as t
from src.farm.measure import record_game

def never(*args, **kwargs):
    raise AssertionError("a key hook or a stop control was made")

record_game.runtime.StopControl = record_game.runtime._install_keyboard_hook = never
record_game.runtime.start_capture = t.Capture()
code = record_game.main(["--minutes", "{SHORT}", "--label", "a"], state_dir=Path({str(tmp_path)!r}) / "data" / "farm")
assert code == 0, code
assert "src.input.link" not in sys.modules, sorted(m for m in sys.modules if m.startswith("src.input"))
"""
    done = subprocess.run([sys.executable, "-B", "-c", script], capture_output=True, text=True, timeout=60,
                          env={**os.environ, "HELIX_NO_ELEVATE": "1"})
    assert done.returncode == 0, done.stdout + done.stderr


# --- list --------------------------------------------------------------------------------------------------------------

@pytest.mark.slow
def test_list_prints_every_recording_with_hours_and_size(state_dir, capture, monkeypatch, capsys):
    monkeypatch.setattr(record_game.runtime, "start_capture", no_capture)
    assert run(state_dir, "list") == 0
    assert "no recordings" in capsys.readouterr().out
    capture()
    assert run(state_dir, "--minutes", SHORT, "--label", "one") == 0
    (state_dir / "pictures" / "empty").mkdir()
    (state_dir / "pictures" / "empty" / "note.txt").write_bytes(b"x" * 2**20)
    capsys.readouterr()

    assert run(state_dir, "list") == 0

    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 2 and re.fullmatch(r"empty: 0\.00 hours, 0\.001 GB", lines[1]), lines
    assert re.fullmatch(r"\d{8}-\d{6}-one: 0\.00 hours, \d+\.\d{3} GB", lines[0]), lines


def test_list_says_which_recording_cannot_be_read(state_dir, monkeypatch, capsys):
    (state_dir / "pictures" / "broken").mkdir(parents=True)

    def cannot(folder):
        raise OSError("locked")

    monkeypatch.setattr(record_game, "full_pace_hours", cannot)
    assert run(state_dir, "list") == 1
    assert "broken: cannot be read: locked" in capsys.readouterr().out
