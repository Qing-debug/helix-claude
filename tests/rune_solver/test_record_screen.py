"""Tests for src.rune_solver.harness.record_screen (rune plan task C21, tests 4-12): the passive full-screen capture.

`capture` runs on `FakeFrames` and `FakeClock` (`rune_fakes.py`) and writes through a real `FrameAppender` under
`tmp_path`. The command-line tests patch the two seams (`_make_frames`, `_make_clock`) and the repo root, so
`tmp_path/data/runes/capture` is the folder the tool accepts; no test makes a camera. Test 11 builds its full frames with
C12's own builder (`test_rune_icon._screen`: seeded noise, the four corner borders of `assets/brds/` pasted in, a 9x9
"rune" in the minimap region).
"""

import subprocess
import sys
import threading
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Success
from rune_fakes import S, FakeClock, FakeFrames
from test_rune_icon import _screen

from src.rune_solver.harness import record_screen
from src.rune_solver.harness.record_screen import CaptureCount, capture
from src.rune_solver.harness.rune_icon import load_minimaps
from src.rune_solver.saved_frames import FrameAppender, load_frames

REPO = Path(__file__).resolve().parents[2]
NO_FRAME = "no new screen frame within 0.5 s"  # CameraFrameSource's time-out text (R5)


def _bgr(seed: int) -> np.ndarray:
    return np.random.default_rng(seed).integers(0, 256, size=(6, 8, 3), dtype=np.uint8)


def _ms(times: list[int]) -> list[int]:
    """Fake-clock moments as whole milliseconds after the fake start `S` (each clock read adds 1 us)."""
    return [round((t - S) / 1e6) for t in times]


def _run(out: Path, frames: FakeFrames, clock: FakeClock, every_s: float = 5, seconds: float = 60,
         max_frames: int = 1000, stop: threading.Event | None = None, log=None):
    appender = FrameAppender.open(out, rgb=False).unwrap()
    try:
        return capture(frames, appender, every_s, seconds, max_frames, clock, stop=stop, log=log)
    finally:
        appender.close()


def _loaded(out: Path) -> tuple[tuple[np.ndarray, int], ...]:
    return load_frames(out, rgb=False).unwrap()


# ---- Test 4: the schedule ----


def test_4_polls_at_every_interval_and_saves_each_frame_with_the_stamp_full_frame_gave(tmp_path):
    clock = FakeClock()
    shots = [_bgr(k) for k in range(13)]
    frames = FakeFrames(shots, clock=clock)
    got = _run(tmp_path / "cap", frames, clock, every_s=5, seconds=60)
    assert got == Success(CaptureCount(13, 0))
    assert _ms(frames.times) == [5000 * k for k in range(13)]  # 0, 5, ..., 60 s
    loaded = _loaded(tmp_path / "cap")
    assert [t for _, t in loaded] == frames.stamps
    assert all(np.array_equal(frame, shot) for (frame, _), shot in zip(loaded, shots, strict=True))


# ---- Test 5: a late poll is not caught up ----


def test_5_after_a_slow_full_frame_one_poll_follows_and_the_next_is_one_interval_later(tmp_path):
    clock = FakeClock()

    def slow(k: int) -> None:
        if k == 2:
            clock.sleep(12)  # the poll due at 5 s takes 12 s: the polls due at 10 s and 15 s are missed

    frames = FakeFrames([_bgr(1)], clock=clock, on_call=slow)
    got = _run(tmp_path / "cap", frames, clock, every_s=5, seconds=30)
    assert got == Success(CaptureCount(6, 0))
    # record_minimap's rule (its test 9): the late poll runs at once, alone, and the schedule restarts from it.
    assert _ms(frames.times) == [0, 5000, 17000, 22000, 27000, 32000]


# ---- Test 6: misses ----


def test_6_a_failure_is_a_miss_counted_logged_once_per_text_and_never_saved(tmp_path):
    clock = FakeClock()
    lines: list[str] = []
    frames = FakeFrames([_bgr(1), NO_FRAME, NO_FRAME, "screen grab failed: lost", NO_FRAME, _bgr(2)], clock=clock)
    got = _run(tmp_path / "cap", frames, clock, max_frames=2, log=lines.append)
    assert got == Success(CaptureCount(2, 4))
    assert lines == [f"record_screen: {NO_FRAME}", "record_screen: screen grab failed: lost"]
    loaded = _loaded(tmp_path / "cap")
    assert [t for _, t in loaded] == frames.stamps
    assert np.array_equal(loaded[0][0], _bgr(1)) and np.array_equal(loaded[1][0], _bgr(2))


def test_6b_misses_with_no_log_still_count(tmp_path):
    clock = FakeClock()
    got = _run(tmp_path / "cap", FakeFrames([NO_FRAME], clock=clock), clock, every_s=5, seconds=10)
    assert got == Success(CaptureCount(0, 3))
    assert _loaded(tmp_path / "cap") == ()


# ---- Test 7: the other two ends ----


def test_7_max_frames_ends_after_that_many_saves(tmp_path):
    clock = FakeClock()
    frames = FakeFrames([_bgr(1), NO_FRAME, _bgr(2)], clock=clock)
    got = _run(tmp_path / "cap", frames, clock, max_frames=3)
    assert got == Success(CaptureCount(3, 1))
    assert frames.calls == 4  # the miss is not a save
    assert len(_loaded(tmp_path / "cap")) == 3


def test_7_a_stop_already_set_makes_one_poll_then_ends(tmp_path):
    clock = FakeClock()
    stop = threading.Event()
    stop.set()
    frames = FakeFrames([_bgr(1)], clock=clock)
    assert _run(tmp_path / "cap", frames, clock, stop=stop) == Success(CaptureCount(1, 0))
    assert frames.calls == 1


def test_7_a_stop_set_during_a_poll_ends_after_that_poll(tmp_path):
    clock = FakeClock()
    stop = threading.Event()
    frames = FakeFrames([_bgr(1)], clock=clock, on_call=lambda k: stop.set() if k == 3 else None)
    assert _run(tmp_path / "cap", frames, clock, stop=stop) == Success(CaptureCount(3, 0))
    assert frames.calls == 3


@pytest.mark.parametrize(("every_s", "seconds", "max_frames"), [
    (0.4, 60, 10), (float("nan"), 60, 10), (5, 0, 10), (5, float("inf"), 10), (5, 60, 0), (5, 60, True)])
def test_7_bad_arguments_are_a_failure_before_any_poll(tmp_path, every_s, seconds, max_frames):
    clock = FakeClock()
    frames = FakeFrames([_bgr(1)], clock=clock)
    got = _run(tmp_path / "cap", frames, clock, every_s=every_s, seconds=seconds, max_frames=max_frames)
    assert not is_successful(got)
    assert frames.calls == 0


# ---- Test 8: a write that fails ----


def test_8_an_append_failure_ends_the_capture_with_it_and_the_frames_before_it_stay(tmp_path):
    out = tmp_path / "cap"
    clock = FakeClock()
    frames = FakeFrames([_bgr(1), _bgr(2), _bgr(3)], clock=clock)
    appender = FrameAppender.open(out, rgb=False).unwrap()
    (out / "00001.png.tmp").mkdir()  # the second PNG cannot be written: its temporary name is a folder
    try:
        got = capture(frames, appender, 5, 60, 1000, clock)
    finally:
        appender.close()
    assert not is_successful(got)
    assert got.failure().startswith(f"cannot write {out / '00001.png'}")
    assert frames.calls == 2  # it ended at once
    loaded = _loaded(out)
    assert len(loaded) == 1
    assert np.array_equal(loaded[0][0], _bgr(1)) and loaded[0][1] == frames.stamps[0]


# ---- the command line ----


class Rig:
    """The command line's seams over `tmp_path`: `root` is the capture folder, `made` counts `_make_frames` calls."""

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        self.tmp = tmp_path
        self.root = tmp_path / "data" / "runes" / "capture"
        self.root.mkdir(parents=True)
        self.clock = FakeClock()
        self.frames = FakeFrames([_bgr(1)], clock=self.clock)
        self.made = 0
        monkeypatch.setattr(record_screen, "_REPO", tmp_path)
        monkeypatch.setattr(record_screen, "_CAPTURE", self.root)
        monkeypatch.setattr(record_screen, "_make_frames", self._make_frames)
        monkeypatch.setattr(record_screen, "_make_clock", lambda: self.clock)

    def _make_frames(self):
        self.made += 1
        return self.frames

    def tree(self) -> list[tuple[str, bytes | None]]:
        return sorted((p.relative_to(self.tmp).as_posix(), p.read_bytes() if p.is_file() else None)
                      for p in self.tmp.rglob("*"))


@pytest.fixture
def rig(tmp_path, monkeypatch) -> Rig:
    return Rig(tmp_path, monkeypatch)


# ---- Test 9: refusals ----


def _refusal_cases(rig: Rig) -> dict[str, list[str]]:
    full = rig.root / "full"
    full.mkdir()
    (full / "keep.txt").write_text("someone's file", encoding="utf-8")
    (rig.root / "a_file").write_text("not a folder", encoding="utf-8")
    new = str(rig.root / "new")
    return {
        "outside": ["--out", str(rig.tmp / "data" / "elsewhere"), "--minutes", "1"],
        "the capture folder itself": ["--out", str(rig.root), "--minutes", "1"],
        "a non-empty folder": ["--out", str(full), "--minutes", "1"],
        "a file": ["--out", str(rig.root / "a_file"), "--minutes", "1"],
        "minutes 0": ["--out", new, "--minutes", "0"],
        "minutes nan": ["--out", new, "--minutes", "nan"],
        "minutes inf": ["--out", new, "--minutes", "inf"],
        "minutes 1e300": ["--out", new, "--minutes", "1e300"],  # finite, but its nanoseconds are inf (RUNE231-U13R m1)
        "every-s 0.1": ["--out", new, "--minutes", "1", "--every-s", "0.1"],
        "every-s 1e300": ["--out", new, "--minutes", "1", "--every-s", "1e300"],  # the same for the interval
        "max-frames 0": ["--out", new, "--minutes", "1", "--max-frames", "0"],
    }


@pytest.mark.parametrize("case", ["outside", "the capture folder itself", "a non-empty folder", "a file", "minutes 0",
                                  "minutes nan", "minutes inf", "minutes 1e300", "every-s 0.1", "every-s 1e300",
                                  "max-frames 0"])
def test_9_a_refusal_exits_2_before_the_camera_is_made_and_writes_nothing(rig, capsys, case):
    argv = _refusal_cases(rig)[case]
    before = rig.tree()
    assert record_screen.main(argv) == 2
    assert rig.made == 0
    assert rig.tree() == before
    assert capsys.readouterr().err.startswith("error: ")


def test_9b_the_capture_folder_itself_is_refused_even_when_it_is_empty(rig, capsys):
    before = rig.tree()
    assert record_screen.main(["--out", str(rig.root), "--minutes", "1"]) == 2
    assert rig.made == 0
    assert rig.tree() == before
    assert capsys.readouterr().err.startswith("error: --out must be a folder inside ")


# ---- Test 10: runs ----


def test_10_frames_saved_exit_0_and_print_the_counts_and_the_sheets_command(rig, capsys):
    shots = [_bgr(k) for k in range(13)]
    rig.frames = FakeFrames(shots, clock=rig.clock)
    out = rig.root / "Arcana - X_2026-11-27"
    assert record_screen.main(["--out", str(out), "--minutes", "1", "--every-s", "5"]) == 0
    printed = capsys.readouterr().out
    assert f"13 frames, 0 misses in {out}" in printed
    assert "mean PNG size " in printed
    assert ('python -m src.rune_solver.harness.rune_icon sheets --frames "data/runes/capture/Arcana - X_2026-11-27" '
            '--out "data/runes/spawn/Arcana - X_2026-11-27"') in printed
    assert 'rune_icon draft --set "data/runes/spawn/Arcana - X_2026-11-27" --icon assets/rune' in printed
    assert rig.made == 1
    loaded = _loaded(out)
    assert [t for _, t in loaded] == rig.frames.stamps
    # saved as the camera gave them (BGR, `rgb=False`): no channel swap on the way to disk
    assert all(np.array_equal(frame, shot) for (frame, _), shot in zip(loaded, shots, strict=True))
    assert sorted(p.name for p in out.iterdir()) == [f"{k:05d}.png" for k in range(13)] + ["stamps.csv"]


def test_10_only_misses_exit_1(rig, capsys):
    rig.frames = FakeFrames([NO_FRAME], clock=rig.clock)
    out = rig.root / "static"
    assert record_screen.main(["--out", str(out), "--minutes", "1"]) == 1
    printed = capsys.readouterr()
    assert f"0 frames, 13 misses in {out}" in printed.out
    assert printed.out.count(f"record_screen: {NO_FRAME}") == 1
    assert "error: no frame was saved" in printed.err
    assert "rune_icon sheets" not in printed.out


class InterruptingClock(FakeClock):
    """A `FakeClock` whose second `sleep` raises `KeyboardInterrupt` (Ctrl+C while waiting for the third poll)."""

    def __init__(self) -> None:
        super().__init__()
        self.sleeps = 0

    def sleep(self, seconds: float) -> None:
        self.sleeps += 1
        if self.sleeps == 2:
            raise KeyboardInterrupt
        super().sleep(seconds)


def test_10_ctrl_c_after_two_frames_exits_0_with_both_frames_and_both_stamps_on_disk(rig, capsys):
    rig.clock = InterruptingClock()
    rig.frames = FakeFrames([_bgr(1), _bgr(2), _bgr(3)], clock=rig.clock)
    out = rig.root / "ctrl_c"
    assert record_screen.main(["--out", str(out), "--minutes", "1"]) == 0
    printed = capsys.readouterr().out
    assert "stopped (Ctrl+C)" in printed
    assert f"2 frames, 0 misses in {out}" in printed
    s0, s1 = rig.frames.stamps
    assert (out / "stamps.csv").read_bytes() == f"index,t_ns\n0,{s0}\n1,{s1}\n".encode("ascii")
    assert sorted(p.name for p in out.iterdir()) == ["00000.png", "00001.png", "stamps.csv"]
    assert len(_loaded(out)) == 2


def test_10b_ctrl_c_inside_capture_closes_the_appender_and_returns_the_counts_so_far(tmp_path):
    clock = InterruptingClock()
    lines: list[str] = []
    appender = FrameAppender.open(tmp_path / "cap", rgb=False).unwrap()
    got = capture(FakeFrames([_bgr(1)], clock=clock), appender, 5, 60, 1000, clock, log=lines.append)
    assert got == Success(CaptureCount(2, 0))
    assert lines == ["stopped (Ctrl+C)"]
    assert not is_successful(appender.append(_bgr(9), 1))  # closed by `capture`: an append after close is a Failure
    assert len(_loaded(tmp_path / "cap")) == 2


def test_10_a_write_failure_exits_1_and_keeps_the_frames_before_it(rig, capsys, monkeypatch):
    out = rig.root / "broken"
    real_open = FrameAppender.open

    def open_and_block(directory, rgb):
        opened = real_open(directory, rgb)
        (Path(directory) / "00001.png.tmp").mkdir()  # the second PNG cannot be written
        return opened

    monkeypatch.setattr(record_screen.FrameAppender, "open", open_and_block)
    rig.frames = FakeFrames([_bgr(1), _bgr(2)], clock=rig.clock)
    assert record_screen.main(["--out", str(out), "--minutes", "1"]) == 1
    assert f"cannot write {out / '00001.png'}" in capsys.readouterr().err
    assert len(_loaded(out)) == 1


# ---- Test 11: C12's reader takes the folder ----


def test_11_rune_icon_crops_every_captured_frame_and_takes_stamps_csv_for_no_image(tmp_path):
    shots = [_screen(seed, rune=(30 + 10 * seed, 40)) for seed in range(3)]
    name = "Arcana - X_2026-11-27"
    out = tmp_path / "data" / "runes" / "capture" / name
    clock = FakeClock()
    got = _run(out, FakeFrames([frame for frame, _ in shots], clock=clock), clock, max_frames=3)
    assert got == Success(CaptureCount(3, 0))
    assert not (out / "index.jsonl").exists()
    found = load_minimaps([out], repo_root=tmp_path)
    assert is_successful(found), found
    minimaps = found.unwrap()
    assert minimaps.uncroppable == ()
    assert [crop.source for crop in minimaps.crops] == [f"data/runes/capture/{name}/{k:05d}.png" for k in range(3)]
    assert {crop.map for crop in minimaps.crops} == {name}
    assert all(np.array_equal(crop.image, expected) for crop, (_, expected) in zip(minimaps.crops, shots, strict=True))


# ---- Test 12: no capture or input module on import ----


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_12_importing_record_screen_loads_no_bettercam_vision_or_input_module():
    code = ("import sys; sys.path.insert(0, '.')\n"
            "import src.rune_solver.harness.record_screen\n"
            "print(sorted(m for m in sys.modules if m.split('.')[0] == 'bettercam' or m in ('src.vision', 'src.input') "
            "or m.startswith(('src.vision.', 'src.input.'))))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
