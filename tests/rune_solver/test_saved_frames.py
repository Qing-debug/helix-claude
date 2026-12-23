"""Saved frames (plan task C17's `save_frames` / `load_frames`, tests 12-13, and task C21's `FrameAppender`, tests 1-3)
and outcome cases (C17's `save_outcome_case` / `load_outcome_cases`, test 14).

The `test_u08_*` tests are unit U08's own: the write path's crash rule ("a crash leaves at most one PNG without a
stamp", plan C21), the write failures, the frame checks, an empty folder and a folder name that is not ASCII. The
`test_u20_*` tests are unit U20's own (see the outcome-case section).
"""

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Success

from src.rune_solver import saved_frames
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import OUTCOME_READ_FIELDS, RuneParams
from src.rune_solver.saved_frames import (
    CASE_KEYS,
    FrameAppender,
    cut_to_panel,
    load_frames,
    load_outcome_cases,
    save_frames,
    save_outcome_case,
)
from src.rune_solver.solve import Judged

REPO = Path(__file__).resolve().parents[2]


def _frames(count: int, shape: tuple[int, int, int], seed: int) -> list[tuple[np.ndarray, int]]:
    rng = np.random.default_rng(seed)
    return [(rng.integers(0, 256, size=shape, dtype=np.uint8), 1_000_000 + 37 * k) for k in range(count)]


def _same(loaded, expected: list[tuple[np.ndarray, int]]) -> None:
    assert is_successful(loaded), loaded
    got = loaded.unwrap()
    assert len(got) == len(expected)
    for (frame, t_ns), (want, want_ns) in zip(got, expected):
        assert np.array_equal(frame, want)
        assert t_ns == want_ns
        assert frame.dtype == np.uint8


def _to_bgr(frames: list[tuple[np.ndarray, int]]) -> list[tuple[np.ndarray, int]]:
    return [(frame[:, :, ::-1], t_ns) for frame, t_ns in frames]


def _folder_bytes(directory: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(directory.iterdir())}


def _saved(tmp_path: Path, count: int = 3) -> Path:
    directory = tmp_path / "frames"
    assert is_successful(save_frames(directory, _frames(count, (20, 30, 3), seed=3), rgb=False))
    return directory


# ---- C17 tests 12 and 13 ------------------------------------------------------------------------------------------

def test_c17_12_round_trip_of_rgb_minimaps_and_bgr_full_frames_and_no_overwrite(tmp_path):
    minimaps = _frames(4, (30, 50, 3), seed=1)  # RGB, as the minimap thread keeps them
    full = _frames(3, (72, 128, 3), seed=2)  # BGR, as the camera gives them
    minimap_dir = tmp_path / "does" / "not" / "exist" / "yet" / "minimap"  # no parent exists
    saved = save_frames(minimap_dir, minimaps, rgb=True)
    assert is_successful(saved)
    assert saved.unwrap() == minimap_dir
    _same(load_frames(minimap_dir, rgb=True), minimaps)
    assert sorted(_folder_bytes(minimap_dir)) == ["00000.png", "00001.png", "00002.png", "00003.png", "stamps.csv"]
    # on disk the files are BGR whatever `rgb` was: read without the conversion, they are the frames flipped
    _same(load_frames(minimap_dir, rgb=False), _to_bgr(minimaps))

    full_dir = tmp_path / "full"
    assert is_successful(save_frames(full_dir, full, rgb=False))
    _same(load_frames(full_dir, rgb=False), full)

    before = _folder_bytes(minimap_dir)
    again = save_frames(minimap_dir, full, rgb=False)  # an existing non-empty folder: refused, nothing overwritten
    assert not is_successful(again)
    assert str(minimap_dir) in again.failure()
    assert _folder_bytes(minimap_dir) == before

    foreign = tmp_path / "foreign"
    foreign.mkdir()
    (foreign / "notes.txt").write_text("keep me")
    refused = save_frames(foreign, full, rgb=False)
    assert not is_successful(refused)
    assert str(foreign) in refused.failure()
    assert _folder_bytes(foreign) == {"notes.txt": b"keep me"}

    empty = tmp_path / "empty"  # an existing empty folder is fine
    empty.mkdir()
    assert is_successful(save_frames(empty, full, rgb=False))
    _same(load_frames(empty, rgb=False), full)


def _missing_stamps(d: Path) -> Path:
    (d / "stamps.csv").unlink()
    return d / "stamps.csv"


def _missing_png(d: Path) -> Path:
    (d / "00001.png").unlink()
    return d / "00001.png"


def _corrupt_png(d: Path) -> Path:
    (d / "00001.png").write_bytes(b"this is not a PNG file")
    return d / "00001.png"


def _empty_png(d: Path) -> Path:
    (d / "00001.png").write_bytes(b"")
    return d / "00001.png"


def _rewrite_row(d: Path, row: int, text: str) -> Path:
    lines = (d / "stamps.csv").read_text().splitlines()
    lines[row] = text
    (d / "stamps.csv").write_text("\n".join(lines) + "\n")
    return d / "stamps.csv"


def _non_integer_stamp(d: Path) -> Path:
    return _rewrite_row(d, 2, "1,12x")


def _float_stamp(d: Path) -> Path:
    return _rewrite_row(d, 2, "1,1.5")


def _torn_row(d: Path) -> Path:
    return _rewrite_row(d, 3, "2,")


def _non_integer_index(d: Path) -> Path:
    return _rewrite_row(d, 2, "one,5")


def _three_fields(d: Path) -> Path:
    return _rewrite_row(d, 2, "1,5,6")


def _wrong_header(d: Path) -> Path:
    return _rewrite_row(d, 0, "i,t")


@pytest.mark.parametrize("break_it", [
    _missing_stamps, _missing_png, _corrupt_png, _empty_png, _non_integer_stamp, _float_stamp, _torn_row,
    _non_integer_index, _three_fields, _wrong_header,
], ids=lambda f: f.__name__.strip("_"))
def test_c17_13_bad_files_are_failures_naming_the_path(tmp_path, break_it):
    directory = _saved(tmp_path)
    named = break_it(directory)
    loaded = load_frames(directory, rgb=False)
    assert not is_successful(loaded)
    assert str(named) in loaded.failure()


def test_c17_13_a_folder_that_is_missing_or_a_file_is_a_failure_naming_it(tmp_path):
    missing = tmp_path / "nowhere"
    assert str(missing) in load_frames(missing, rgb=False).failure()
    a_file = tmp_path / "plain.txt"
    a_file.write_text("x")
    assert str(a_file) in load_frames(a_file, rgb=False).failure()


# ---- C21 tests 1-3 ------------------------------------------------------------------------------------------------

def test_c21_1_appender_round_trip_bgr_and_rgb(tmp_path):
    bgr = _frames(3, (24, 40, 3), seed=4)
    opened = FrameAppender.open(tmp_path / "a" / "bgr", rgb=False)
    assert is_successful(opened)
    appender = opened.unwrap()
    assert appender.count == 0
    for k, (frame, t_ns) in enumerate(bgr):
        written = appender.append(frame, t_ns)
        assert written.unwrap() == tmp_path / "a" / "bgr" / f"{k:05d}.png"
        assert appender.count == k + 1
    appender.close()
    assert appender.count == 3
    _same(load_frames(tmp_path / "a" / "bgr", rgb=False), bgr)

    rgb = _frames(3, (24, 40, 3), seed=5)
    appender = FrameAppender.open(tmp_path / "a" / "rgb", rgb=True).unwrap()
    for frame, t_ns in rgb:
        assert is_successful(appender.append(frame, t_ns))
    appender.close()
    assert appender.count == 3
    _same(load_frames(tmp_path / "a" / "rgb", rgb=True), rgb)
    _same(load_frames(tmp_path / "a" / "rgb", rgb=False), _to_bgr(rgb))  # stored converted to BGR


def test_c21_2_save_frames_and_the_appender_write_the_same_folder(tmp_path):
    frames = _frames(5, (24, 40, 3), seed=6)
    assert is_successful(save_frames(tmp_path / "saved", frames, rgb=True))
    appender = FrameAppender.open(tmp_path / "appended", rgb=True).unwrap()
    for frame, t_ns in frames:
        assert is_successful(appender.append(frame, t_ns))
    appender.close()
    saved, appended = _folder_bytes(tmp_path / "saved"), _folder_bytes(tmp_path / "appended")
    assert list(saved) == list(appended) == ["00000.png", "00001.png", "00002.png", "00003.png", "00004.png",
                                             "stamps.csv"]
    assert saved["stamps.csv"] == appended["stamps.csv"]
    assert saved == appended  # the PNG bytes too: the encoder is deterministic
    # the layout itself, byte for byte (C18, C22 and the capture tool all rely on it)
    stamps = ["index,t_ns"] + [f"{k},{t_ns}" for k, (_, t_ns) in enumerate(frames)]
    assert appended["stamps.csv"] == ("\n".join(stamps) + "\n").encode("ascii")


def test_c21_3_open_refuses_a_non_empty_folder_or_a_file_and_close_is_safe(tmp_path):
    busy = tmp_path / "busy"
    busy.mkdir()
    (busy / "other.txt").write_text("x")
    refused = FrameAppender.open(busy, rgb=False)
    assert not is_successful(refused)
    assert str(busy) in refused.failure()
    assert _folder_bytes(busy) == {"other.txt": b"x"}  # nothing added (no stamps.csv)

    a_file = tmp_path / "file.txt"
    a_file.write_text("x")
    refused = FrameAppender.open(a_file, rgb=False)
    assert not is_successful(refused)
    assert str(a_file) in refused.failure()
    assert a_file.read_text() == "x"

    appender = FrameAppender.open(tmp_path / "ok", rgb=False).unwrap()
    frame = np.zeros((8, 8, 3), np.uint8)
    assert is_successful(appender.append(frame, 1))
    appender.close()
    appender.close()  # twice: no error
    late = appender.append(frame, 2)
    assert not is_successful(late)
    assert str(tmp_path / "ok") in late.failure()
    assert appender.count == 1
    assert sorted(_folder_bytes(tmp_path / "ok")) == ["00000.png", "stamps.csv"]  # nothing written after close


# ---- this unit's own tests ----------------------------------------------------------------------------------------

class _FailsOnWrite:
    """A stand-in for the stamps file that fails at its n-th write."""

    def __init__(self, inner, fail_at: int) -> None:
        self.inner, self.fail_at, self.writes = inner, fail_at, 0

    def write(self, data: bytes) -> int:
        self.writes += 1
        if self.writes == self.fail_at:
            raise OSError("disk full")
        return self.inner.write(data)

    def flush(self) -> None:
        self.inner.flush()

    def close(self) -> None:
        self.inner.close()


def test_u08_a_failed_stamp_write_leaves_one_png_without_a_stamp_and_closes_the_appender(tmp_path):
    frames = _frames(4, (16, 24, 3), seed=7)
    directory = tmp_path / "crash"
    appender = FrameAppender.open(directory, rgb=False).unwrap()
    appender._stamps = _FailsOnWrite(appender._stamps, fail_at=3)
    assert is_successful(appender.append(*frames[0]))
    assert is_successful(appender.append(*frames[1]))
    failed = appender.append(*frames[2])
    assert not is_successful(failed)
    assert str(directory / "stamps.csv") in failed.failure()
    assert appender.count == 2
    assert is_successful(appender.append(*frames[3])) is False  # the stamp file may hold half a line: closed
    pngs = sorted(path.name for path in directory.glob("*.png"))
    stamp_rows = (directory / "stamps.csv").read_text().splitlines()[1:]
    assert pngs == ["00000.png", "00001.png", "00002.png"]  # one PNG more than the stamps, never two
    assert len(stamp_rows) == 2
    _same(load_frames(directory, rgb=False), frames[:2])  # the PNG without a stamp is not read


CRASH_CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import numpy as np
from src.rune_solver.saved_frames import FrameAppender


class DiesOnThirdStamp:
    def __init__(self, inner):
        self.inner = inner
        self.writes = 0

    def write(self, data):
        self.writes += 1
        if self.writes == 3:
            os._exit(3)  # frame 2's PNG is on disk, its stamp line is not; no close, no Python buffer is flushed
        return self.inner.write(data)

    def flush(self):
        self.inner.flush()

    def close(self):
        self.inner.close()


appender = FrameAppender.open(Path(sys.argv[2]), rgb=False).unwrap()
appender._stamps = DiesOnThirdStamp(appender._stamps)
frame = np.zeros((8, 8, 3), np.uint8)
for k in range(5):
    appender.append(frame, 100 + k)
sys.exit(0)
"""


@pytest.mark.slow
def test_u08_a_process_that_dies_between_a_png_and_its_stamp_leaves_at_most_one_png_without_one(tmp_path):
    directory = tmp_path / "died"
    done = subprocess.run([sys.executable, "-I", "-c", CRASH_CHILD, str(REPO), str(directory)], cwd=REPO,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 3, done.stderr  # the child reached its hook and died there, not at the end
    assert sorted(path.name for path in directory.glob("*.png")) == ["00000.png", "00001.png", "00002.png"]
    assert (directory / "stamps.csv").read_text().splitlines() == ["index,t_ns", "0,100", "1,101"]  # flushed per line
    loaded = load_frames(directory, rgb=False)
    assert is_successful(loaded)
    assert [t_ns for _, t_ns in loaded.unwrap()] == [100, 101]


CRASH_IN_PNG_CHILD = """
import os, sys
sys.path.insert(0, sys.argv[1])
from pathlib import Path
import numpy as np
from src.rune_solver.saved_frames import FrameAppender

real_write_bytes = Path.write_bytes
writes = 0


def dying_write_bytes(self, data):
    global writes
    writes += 1
    if writes == 3:  # frame 2's PNG: half of it reaches the disk, then the process dies
        with open(self, "wb") as handle:
            handle.write(data[: len(data) // 2])
            handle.flush()
        os._exit(4)
    return real_write_bytes(self, data)


Path.write_bytes = dying_write_bytes
appender = FrameAppender.open(Path(sys.argv[2]), rgb=False).unwrap()
frame = np.zeros((8, 8, 3), np.uint8)
for k in range(5):
    appender.append(frame, 100 + k)
sys.exit(0)
"""


@pytest.mark.slow
def test_u08_a_process_that_dies_inside_the_png_write_leaves_no_png_that_cannot_be_read(tmp_path):
    directory = tmp_path / "died_in_png"
    done = subprocess.run([sys.executable, "-I", "-c", CRASH_IN_PNG_CHILD, str(REPO), str(directory)], cwd=REPO,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 4, done.stderr  # the child died inside frame 2's PNG write
    pngs = sorted(path.name for path in directory.glob("*.png"))
    assert pngs == ["00000.png", "00001.png"]  # the half-written file is still `.png.tmp`
    for name in pngs:  # what `rune_icon` does with every *.png: each decodes
        assert cv2.imdecode(np.fromfile(directory / name, dtype=np.uint8), cv2.IMREAD_COLOR) is not None, name
    assert [path.name for path in directory.glob("*.tmp")] == ["00002.png.tmp"]  # allowed; load_frames ignores it
    assert (directory / "stamps.csv").read_text().splitlines() == ["index,t_ns", "0,100", "1,101"]
    loaded = load_frames(directory, rgb=False)
    assert is_successful(loaded)
    assert [t_ns for _, t_ns in loaded.unwrap()] == [100, 101]


def test_u08_a_png_write_that_fails_part_way_leaves_no_png_and_no_tmp(tmp_path, monkeypatch):
    directory = tmp_path / "partway"
    appender = FrameAppender.open(directory, rgb=False).unwrap()
    real_write_bytes = Path.write_bytes

    def half_then_fail(self, data):
        real_write_bytes(self, data[: len(data) // 2])
        raise OSError("disk full")

    with monkeypatch.context() as patched:
        patched.setattr(Path, "write_bytes", half_then_fail)
        failed = appender.append(np.zeros((8, 8, 3), np.uint8), 1)
    assert not is_successful(failed)
    assert str(directory / "00000.png") in failed.failure() and "disk full" in failed.failure()
    assert sorted(path.name for path in directory.iterdir()) == ["stamps.csv"]
    assert appender.count == 0
    assert is_successful(appender.append(np.zeros((8, 8, 3), np.uint8), 2))  # the appender stays usable
    appender.close()


def test_u08_a_png_that_cannot_be_written_is_a_failure_and_the_index_is_not_used(tmp_path, monkeypatch):
    frames = _frames(3, (16, 24, 3), seed=8)
    directory = tmp_path / "png"
    appender = FrameAppender.open(directory, rgb=False).unwrap()
    assert is_successful(appender.append(*frames[0]))

    with monkeypatch.context() as patched:
        patched.setattr(cv2, "imencode", lambda *args, **kwargs: (False, None))
        encode_failed = appender.append(*frames[1])
    assert not is_successful(encode_failed)
    assert str(directory / "00001.png") in encode_failed.failure()

    (directory / "00001.png").mkdir()  # a folder in the way: the file cannot be written
    blocked = appender.append(*frames[1])
    assert not is_successful(blocked)
    assert str(directory / "00001.png") in blocked.failure()
    (directory / "00001.png").rmdir()

    assert appender.count == 1  # neither failure used the index or stamped anything
    assert is_successful(appender.append(*frames[1]))  # a PNG failure leaves the appender usable
    assert is_successful(appender.append(*frames[2]))
    appender.close()
    _same(load_frames(directory, rgb=False), frames)


@pytest.mark.parametrize("frame", [
    np.zeros((8, 8), np.uint8),  # no colour axis
    np.zeros((8, 8, 4), np.uint8),  # four channels
    np.zeros((8, 8, 3), np.float32),  # not 8-bit
], ids=["grey", "four_channels", "float"])
def test_u08_a_frame_that_would_not_round_trip_is_refused_before_anything_is_written(tmp_path, frame):
    directory = tmp_path / "bad"
    appender = FrameAppender.open(directory, rgb=False).unwrap()
    refused = appender.append(frame, 1)
    assert not is_successful(refused)
    assert str(directory / "00000.png") in refused.failure()
    assert appender.count == 0
    assert not (directory / "00000.png").exists()
    assert (directory / "stamps.csv").read_text() == "index,t_ns\n"
    appender.close()


def test_u08_a_stamp_that_is_not_an_integer_is_refused(tmp_path):
    directory = tmp_path / "stamp"
    appender = FrameAppender.open(directory, rgb=False).unwrap()
    refused = appender.append(np.zeros((8, 8, 3), np.uint8), 1.5)
    assert not is_successful(refused)
    assert str(directory / "00000.png") in refused.failure()
    assert not (directory / "00000.png").exists()
    bool_refused = appender.append(np.zeros((8, 8, 3), np.uint8), True)  # a bool is an Integral, but not a stamp
    assert not is_successful(bool_refused)
    assert str(directory / "00000.png") in bool_refused.failure()
    assert not (directory / "00000.png").exists() and not (directory / "00000.png.tmp").exists()
    assert is_successful(appender.append(np.zeros((8, 8, 3), np.uint8), np.int64(7)))  # a numpy integer is one
    appender.close()
    assert [t_ns for _, t_ns in load_frames(directory, rgb=False).unwrap()] == [7]


def test_u08_no_frames_makes_a_folder_that_loads_as_no_frames(tmp_path):
    directory = tmp_path / "none"
    assert is_successful(save_frames(directory, [], rgb=False))
    assert _folder_bytes(directory) == {"stamps.csv": b"index,t_ns\n"}
    assert load_frames(directory, rgb=False).unwrap() == ()


def test_u08_a_folder_name_that_is_not_ascii_round_trips(tmp_path):
    frames = _frames(2, (12, 20, 3), seed=9)
    directory = tmp_path / "아르카나 - X_2026-11-21"  # a map name in Korean: cv2.imread / imwrite cannot use it
    assert is_successful(save_frames(directory, frames, rgb=True))
    _same(load_frames(directory, rgb=True), frames)


# ---- C17 test 14: outcome cases ------------------------------------------------------------------------------------
# The `test_u20_*` tests are unit U20's own: the save's refusals (a used folder, a value `case.json` could not hold), a
# save that stops part way leaving no case, and every bad `case.json` / `expected.txt` / frames folder on load.

PANEL_FULL = _frames(1, (72, 128, 3), seed=20)[0]  # BGR, as the camera gives it


def _judged(outcome: AttemptOutcome, detail: str, minimaps, panel_frame=None, dots=()) -> Judged:
    """The last `len(dots)` of the minimaps are the look's."""
    return Judged(outcome, detail, tuple(minimaps), len(minimaps) - len(dots), tuple(dots), panel_frame)


def _all_bytes(directory: Path) -> dict[str, bytes]:
    return {p.relative_to(directory).as_posix(): p.read_bytes() for p in sorted(directory.rglob("*")) if p.is_file()}


def _save(directory: Path, judged: Judged, rune_pos=(41, 17), panel_xyxy=(50, 45, 80, 60),
          t_keys_done_ns=5_000_000_000, t_space_ns=4_000_000_000, t_panel_ns=4_200_000_000,
          params: RuneParams = RuneParams()):
    return save_outcome_case(directory, rune_pos, panel_xyxy, t_keys_done_ns, t_space_ns, t_panel_ns, judged, params)


def _one_case(tmp_path: Path) -> Path:
    directory = tmp_path / "cases" / "one"
    assert is_successful(_save(directory, _judged(AttemptOutcome.FAILED, "rune still shown, panel gone",
                                                _frames(2, (30, 50, 3), seed=21), PANEL_FULL)))
    return directory


def test_c17_14_outcome_cases_round_trip_sorted_by_relative_path_one_nested_as_c18_writes_it(tmp_path):
    root = tmp_path / "trips"
    minimaps_b = _frames(3, (30, 50, 3), seed=11)  # RGB, as the judging keeps them
    minimaps_c = _frames(4, (30, 50, 3), seed=12)
    minimaps_e = _frames(1, (30, 50, 3), seed=13)
    nested = root / "20261127" / "rune001_attempt001" / "outcome"  # C18's layout, beside the attempt's burst/
    plan = [  # (folder, read, rune_pos, panel_xyxy, t_keys_done_ns, t_space_ns, t_panel_ns), saved out of order
        (root / "b_case", _judged(AttemptOutcome.SOLVED, "rune absent on 5 frames", minimaps_b),
         (41, 17), (50, 45, 80, 60), 5_000_000_000, 4_000_000_000, 4_200_000_000),
        (nested, _judged(AttemptOutcome.FAILED, "rune still shown, panel gone", minimaps_c, PANEL_FULL, ((1, 2), None)),
         (12, 30), (60, 50, 70, 60), 7_000_000_123, None, None),
        (root / "20261127-x" / "outcome", _judged(AttemptOutcome.STOPPED, "stopped in the outcome window", minimaps_e),
         (0, 0), (0, 0, 1, 1), 1, 0, None),
        (root / "a_case", _judged(AttemptOutcome.UNKNOWN, "no new minimap frame in 3 s", [], PANEL_FULL),
         (99, 5), (10, 20, 30, 40), 8_000_000_000, None, 8_100_000_000),
        (root / "20261127" / "rune001_attempt002" / "outcome",
         _judged(AttemptOutcome.UNKNOWN, "panel still shown, détail ünïcode", minimaps_b, PANEL_FULL),
         (41, 18), (51, 45, 80, 61), 9_000_000_000, 8_900_000_000, 8_950_000_000),
    ]
    for folder, read, rune_pos, panel_xyxy, t_keys, t_space, t_panel in plan:
        saved = save_outcome_case(folder, rune_pos, panel_xyxy, t_keys, t_space, t_panel, read, RuneParams())
        assert is_successful(saved), saved
        assert saved.unwrap() == folder
        assert not (folder / "expected.txt").exists()  # never written by the save (a person does, C22)
    assert is_successful(save_frames(nested.parent / "burst", _frames(2, (72, 128, 3), seed=14), rgb=False))
    assert json.loads((nested / "case.json").read_text(encoding="utf-8")) == {
        "rune_pos": [12, 30], "panel_xyxy": [60, 50, 70, 60], "t_keys_done_ns": 7_000_000_123, "t_space_ns": None,
        "t_panel_ns": None, "first_clear": 2, "dots": [[1, 2], None], "read_as": "failed",
        "detail": "rune still shown, panel gone", "read_params": DEFAULTS}
    assert list(json.loads((nested / "case.json").read_text(encoding="utf-8"))) == list(CASE_KEYS)
    assert sorted(p.name for p in nested.iterdir()) == ["case.json", "minimap", "panel_frame.png"]
    assert sorted(p.name for p in (root / "b_case").iterdir()) == ["case.json", "minimap"]  # no full frame, no file

    no_labels = load_outcome_cases(root)
    assert is_successful(no_labels), no_labels
    assert [case.expected for case in no_labels.unwrap()] == [None] * 5
    (nested / "expected.txt").write_text("failed\n")  # as a person writes them
    (root / "b_case" / "expected.txt").write_bytes(b"solved")
    (root / "a_case" / "expected.txt").write_bytes(b"failed\r\n")

    loaded = load_outcome_cases(root)
    assert is_successful(loaded), loaded
    cases = {case.name: case for case in loaded.unwrap()}
    # sorted by the relative path folder by folder (a trip's cases together), not as one string ("-" < "/")
    assert [case.name for case in loaded.unwrap()] == [
        "20261127/rune001_attempt001/outcome", "20261127/rune001_attempt002/outcome", "20261127-x/outcome", "a_case",
        "b_case"]
    labels = {"20261127/rune001_attempt001/outcome": "failed", "b_case": "solved", "a_case": "failed"}
    for folder, read, rune_pos, panel_xyxy, t_keys, t_space, t_panel in plan:
        name = folder.relative_to(root).as_posix()
        case = cases[name]
        assert (case.rune_pos, case.panel_xyxy) == (rune_pos, panel_xyxy)
        assert type(case.rune_pos) is tuple and type(case.panel_xyxy) is tuple
        assert (case.t_keys_done_ns, case.t_space_ns, case.t_panel_ns) == (t_keys, t_space, t_panel)
        assert (case.read_as, case.detail) == (read.outcome.value, read.detail)
        assert case.expected == labels.get(name)
        _same(Success(case.minimaps), list(read.minimaps))
        if read.panel_frame is None:
            assert case.panel_frame is None
        else:
            assert np.array_equal(case.panel_frame, cut_to_panel(read.panel_frame[0], panel_xyxy))
        assert (case.first_clear, case.dots) == (read.first_clear, read.dots)
        assert all(dot is None or type(dot) is tuple for dot in case.dots)
    assert cases["a_case"].minimaps == ()  # a read with no look saves (and loads) no minimap


def test_c17_14_a_case_json_missing_panel_xyxy_is_a_failure_naming_the_file_and_the_key(tmp_path):
    directory = _one_case(tmp_path)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    del case["panel_xyxy"]
    (directory / "case.json").write_text(json.dumps(case), encoding="utf-8")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(directory / "case.json") in loaded.failure()
    assert "panel_xyxy" in loaded.failure()


def test_c17_14_expected_txt_holding_maybe_is_a_failure_naming_the_file(tmp_path):
    directory = _one_case(tmp_path)
    (directory / "expected.txt").write_text("maybe\n")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(directory / "expected.txt") in loaded.failure()


def test_u20_a_save_into_a_used_folder_or_a_file_is_refused_and_nothing_is_overwritten(tmp_path):
    directory = _one_case(tmp_path)
    (directory / "expected.txt").write_text("failed\n")
    before = _all_bytes(directory)
    again = _save(directory, _judged(AttemptOutcome.SOLVED, "rune absent on 5 frames", _frames(1, (30, 50, 3), seed=1)))
    assert not is_successful(again)
    assert str(directory) in again.failure()
    assert _all_bytes(directory) == before

    foreign = tmp_path / "foreign"
    (foreign / "minimap").mkdir(parents=True)  # not empty, though it holds no file
    refused = _save(foreign, _judged(AttemptOutcome.SOLVED, "x", []))
    assert not is_successful(refused)
    assert str(foreign) in refused.failure()
    assert [p.name for p in foreign.rglob("*")] == ["minimap"]

    a_file = tmp_path / "plain.txt"
    a_file.write_text("keep me")
    refused = _save(a_file, _judged(AttemptOutcome.SOLVED, "x", []))
    assert not is_successful(refused)
    assert str(a_file) in refused.failure()
    assert a_file.read_text() == "keep me"

    empty = tmp_path / "empty"  # an existing empty folder is fine
    empty.mkdir()
    assert is_successful(_save(empty, _judged(AttemptOutcome.SOLVED, "x", [])))
    assert [case.name for case in load_outcome_cases(empty).unwrap()] == ["."]  # the root itself can be a case


@pytest.mark.parametrize("change", [
    {"rune_pos": None}, {"rune_pos": (1,)}, {"rune_pos": (1, 2, 3)}, {"rune_pos": (1.5, 2)}, {"rune_pos": (True, 2)},
    {"rune_pos": "12"}, {"panel_xyxy": None}, {"panel_xyxy": (1, 2, 3)}, {"panel_xyxy": (1, 2, 3, 4.0)},
    {"t_keys_done_ns": None}, {"t_keys_done_ns": 1.0}, {"t_keys_done_ns": False}, {"t_space_ns": "1"},
    {"t_space_ns": 2.5}, {"t_panel_ns": True}, {"t_panel_ns": [1]},
], ids=lambda change: "-".join(f"{key}={value!r}" for key, value in change.items()))
def test_u20_a_value_case_json_could_not_hold_is_refused_before_anything_is_written(tmp_path, change):
    directory = tmp_path / "case"
    values = {"rune_pos": (41, 17), "panel_xyxy": (50, 45, 80, 60), "t_keys_done_ns": 5, "t_space_ns": 4,
              "t_panel_ns": None} | change
    saved = _save(directory, _judged(AttemptOutcome.SOLVED, "x", _frames(1, (30, 50, 3), seed=1)), **values)
    assert not is_successful(saved)
    assert str(directory / "case.json") in saved.failure()
    assert next(iter(change)) in saved.failure()
    assert not directory.exists()


@pytest.mark.parametrize("wrong, key", [
    ({"outcome": "maybe"}, "read_as"), ({"outcome": None}, "read_as"), ({"detail": None}, "detail"),
    ({"first_clear": 3}, "first_clear"), ({"first_clear": 1}, "first_clear"), ({"first_clear": -1}, "first_clear"),
    ({"first_clear": 2.0}, "first_clear"), ({"dots": ()}, "dots"), ({"dots": ((1, 2), (3, 4))}, "dots"),
    ({"dots": ((1.5, 2),)}, "dots"), ({"dots": (7,)}, "dots"),
])
def test_u20_a_judging_case_json_could_not_hold_is_refused_before_anything_is_written(tmp_path, wrong, key):
    directory = tmp_path / "case"
    good = _judged(AttemptOutcome.SOLVED, "x", _frames(3, (30, 50, 3), seed=1), PANEL_FULL, dots=((1, 2),))
    saved = _save(directory, replace(good, **wrong))
    assert not is_successful(saved)
    assert str(directory / "case.json") in saved.failure()
    assert key in saved.failure()
    assert not directory.exists()
    assert is_successful(_save(directory, good))


@pytest.mark.parametrize("detail", ["bad \ud800 text", "\udfff"], ids=["high-surrogate", "low-surrogate"])
def test_u20_a_detail_that_does_not_encode_as_utf8_is_refused_before_anything_is_written(tmp_path, detail):
    # A lone surrogate cannot be written as UTF-8: it used to raise UnicodeEncodeError out of the save after minimap/
    # and the panel's picture were written (C18 step 5 needs a Failure, so the trip goes on).
    directory = tmp_path / "case"
    read = _judged(AttemptOutcome.FAILED, detail, _frames(2, (30, 50, 3), seed=1), PANEL_FULL)
    saved = _save(directory, read)
    assert not is_successful(saved)
    assert str(directory / "case.json") in saved.failure()
    assert "detail" in saved.failure()
    assert not directory.exists()  # nothing written: no minimap/, no panel_frame.png, no case.json.tmp


def test_u20_numpy_integers_are_written_as_plain_integers_and_read_back(tmp_path):
    directory = tmp_path / "case"
    read = _judged(AttemptOutcome.SOLVED, "rune absent on 5 frames", _frames(1, (30, 50, 3), seed=1),
                   dots=((np.int64(3), np.int32(4)),))
    saved = _save(directory, read, rune_pos=(np.int64(41), np.int32(17)),
                  panel_xyxy=tuple(np.array([50, 45, 80, 60], dtype=np.int64)), t_keys_done_ns=np.int64(5),
                  t_space_ns=np.int64(4), t_panel_ns=None)
    assert is_successful(saved), saved
    case = load_outcome_cases(directory).unwrap()[0]
    assert (case.rune_pos, case.panel_xyxy, case.t_keys_done_ns, case.t_space_ns) == (
        (41, 17), (50, 45, 80, 60), 5, 4)
    assert (case.first_clear, case.dots) == (0, ((3, 4),))
    assert all(type(v) is int for v in (*case.rune_pos, *case.panel_xyxy, case.t_keys_done_ns, case.t_space_ns,
                                        case.first_clear, *case.dots[0]))  # pyright: ignore[reportGeneralTypeIssues]


def test_u20_a_save_that_stops_part_way_leaves_a_folder_that_is_not_a_case(tmp_path, monkeypatch):
    root = tmp_path / "cases"
    bad_panel = (np.zeros((72, 128, 3), dtype=np.float32), 7)  # a frame no PNG can hold, after minimap/ is written
    stopped = _save(root / "panel_failed", _judged(AttemptOutcome.FAILED, "x", _frames(2, (30, 50, 3), seed=1),
                                                  bad_panel))
    assert not is_successful(stopped)
    assert str(root / "panel_failed" / "panel_frame.png") in stopped.failure()
    assert not (root / "panel_failed" / "case.json").exists()

    real_replace = os.replace

    def no_case_json(src, dst):
        if Path(dst).name == "case.json":
            raise OSError("disk full")
        real_replace(src, dst)

    monkeypatch.setattr(saved_frames.os, "replace", no_case_json)
    stopped = _save(root / "json_failed", _judged(AttemptOutcome.SOLVED, "x", _frames(2, (30, 50, 3), seed=1),
                                                 PANEL_FULL))
    monkeypatch.undo()
    assert not is_successful(stopped)
    assert str(root / "json_failed" / "case.json") in stopped.failure()
    assert sorted(p.name for p in (root / "json_failed").iterdir()) == ["minimap", "panel_frame.png"]  # no case.json(.tmp)

    assert is_successful(_save(root / "whole", _judged(AttemptOutcome.SOLVED, "x", [])))
    loaded = load_outcome_cases(root)
    assert is_successful(loaded), loaded
    assert [case.name for case in loaded.unwrap()] == ["whole"]  # the two stopped saves are not cases


def test_u21_a_label_in_a_folder_that_is_not_a_whole_case_fails_the_load_naming_the_folder(tmp_path):
    # RUNE233-U20ADJ-D1 = B: a label a person gave never drops out of the check unseen.
    root = tmp_path / "trips"
    assert is_successful(_save(root / "rune001_attempt001" / "outcome", _judged(AttemptOutcome.SOLVED, "x", [])))
    cut = root / "rune002_attempt001" / "outcome"  # a save cut part way: minimap/ is there, case.json is not
    bad_panel = (np.zeros((72, 128, 3), dtype=np.float32), 7)
    assert not is_successful(_save(cut, _judged(AttemptOutcome.FAILED, "x", _frames(1, (30, 50, 3), seed=1), bad_panel)))
    assert not (cut / "case.json").exists()
    (root / "rune004_attempt001" / "expected.txt").mkdir(parents=True)  # a folder of that name is not a label

    skipped = load_outcome_cases(root)  # not labelled: left out, as before
    assert is_successful(skipped), skipped
    assert [case.name for case in skipped.unwrap()] == ["rune001_attempt001/outcome"]

    (cut / "expected.txt").write_text("failed\n")
    loaded = load_outcome_cases(root)
    assert not is_successful(loaded)
    assert str(cut) in loaded.failure()
    assert "labelled, but not a whole outcome case" in loaded.failure()
    (cut / "expected.txt").unlink()

    too_high = root / "rune003_attempt001"  # a whole case in outcome/, its label one folder too high
    assert is_successful(_save(too_high / "outcome", _judged(AttemptOutcome.SOLVED, "x", [])))
    (too_high / "expected.txt").write_text("solved\n")
    loaded = load_outcome_cases(root)
    assert not is_successful(loaded)
    assert str(too_high) in loaded.failure()
    assert "labelled, but not a whole outcome case" in loaded.failure()

    (too_high / "expected.txt").rename(too_high / "outcome" / "expected.txt")  # moved to the case: loads
    fixed = load_outcome_cases(root)
    assert is_successful(fixed), fixed
    assert {case.name: case.expected for case in fixed.unwrap()} == {
        "rune001_attempt001/outcome": None, "rune003_attempt001/outcome": "solved"}


def _set_key(key, value):
    def change(case: dict) -> None:
        case[key] = value
    change.__name__ = f"{key}={value!r}"
    return change


def _drop_key(key):
    def change(case: dict) -> None:
        del case[key]
    change.__name__ = f"no {key}"
    return change


@pytest.mark.parametrize("change, key", [
    *[(_drop_key(key), key) for key in CASE_KEYS],
    (_set_key("extra", 1), "extra"),
    (_set_key("rune_pos", [1, 2, 3]), "rune_pos"), (_set_key("rune_pos", "41,17"), "rune_pos"),
    (_set_key("rune_pos", [41, True]), "rune_pos"), (_set_key("panel_xyxy", [1, 2, 3, 4.5]), "panel_xyxy"),
    (_set_key("panel_xyxy", None), "panel_xyxy"), (_set_key("t_keys_done_ns", None), "t_keys_done_ns"),
    (_set_key("t_keys_done_ns", 5.0), "t_keys_done_ns"), (_set_key("t_keys_done_ns", "5"), "t_keys_done_ns"),
    (_set_key("t_space_ns", "4"), "t_space_ns"), (_set_key("t_panel_ns", False), "t_panel_ns"),
    (_set_key("first_clear", -1), "first_clear"), (_set_key("first_clear", True), "first_clear"),
    (_set_key("first_clear", 2.0), "first_clear"), (_set_key("first_clear", 1), "first_clear"),
    (_set_key("dots", None), "dots"), (_set_key("dots", [[1]]), "dots"), (_set_key("dots", [[1, 2.5]]), "dots"),
    (_set_key("dots", [[1, 2]]), "dots"),
    (_set_key("read_as", "maybe"), "read_as"), (_set_key("read_as", "SOLVED"), "read_as"),
    (_set_key("read_as", ["solved"]), "read_as"), (_set_key("read_as", None), "read_as"),
    (_set_key("detail", 5), "detail"), (_set_key("detail", None), "detail"),
], ids=lambda value: getattr(value, "__name__", str(value)))
def test_u20_a_bad_key_in_case_json_is_a_failure_naming_the_file_and_the_key(tmp_path, change, key):
    directory = _one_case(tmp_path)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    change(case)
    (directory / "case.json").write_text(json.dumps(case), encoding="utf-8")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(directory / "case.json") in loaded.failure()
    assert repr(key) in loaded.failure()


# ---- M1254A (ADJ254-M1-D1 = A1): a case records the settings its trip judged with ----------------------

AWKWARD_FLOAT = 0.1 + 0.2  # 0.30000000000000004: the JSON text must give back this very float
DEFAULTS = {"outcome_window_s": 3.0, "gone_frames": 5, "outcome_poll_s": 0.02, "outcome_spot_px": 4,
            "clear_px": 9, "clear_look_s": 1.5, "look_limit_s": 4.0}
CHANGED = replace(RuneParams(), outcome_window_s=4.5, gone_frames=3, outcome_poll_s=AWKWARD_FLOAT, outcome_spot_px=0,
                  clear_px=11, clear_look_s=2.5, look_limit_s=6.0, reach_px=9,
                  burst_s=2.5)  # an answer is not judged with reach_px and burst_s: not written


def test_m1254a_case_json_holds_the_settings_the_trip_judged_with(tmp_path):
    assert OUTCOME_READ_FIELDS == ("outcome_window_s", "gone_frames", "outcome_poll_s", "outcome_spot_px", "clear_px",
                                   "clear_look_s", "look_limit_s")
    assert CASE_KEYS[-1] == "read_params"
    read = _judged(AttemptOutcome.SOLVED, "rune absent on 5 frames", _frames(1, (30, 50, 3), seed=1))
    cases = (
        ("default", RuneParams(), DEFAULTS),
        ("changed", CHANGED, {"outcome_window_s": 4.5, "gone_frames": 3, "outcome_poll_s": AWKWARD_FLOAT,
                              "outcome_spot_px": 0, "clear_px": 11, "clear_look_s": 2.5, "look_limit_s": 6.0}),
        ("whole", replace(RuneParams(), outcome_window_s=4.0), DEFAULTS | {"outcome_window_s": 4.0}),
    )
    for name, params, want in cases:
        directory = tmp_path / name
        saved = _save(directory, read, params=params)
        assert is_successful(saved), saved
        text = (directory / "case.json").read_text(encoding="utf-8")
        written = json.loads(text)["read_params"]
        assert written == want
        assert list(written) == list(OUTCOME_READ_FIELDS)  # these, in this order, and no other setting
        if name == "whole":
            assert '"outcome_window_s": 4.0' in text  # a float that is a whole number is written as 4.0, not 4
        loaded = load_outcome_cases(directory)
        assert is_successful(loaded), loaded
        case = loaded.unwrap()[0]
        assert case.read_params == want and list(case.read_params) == list(OUTCOME_READ_FIELDS)
        assert [type(value) for value in case.read_params.values()] == [
            float, int, float, int, int, float, float]


def test_m1254a_a_case_saved_without_read_params_is_refused_naming_the_file_and_the_key(tmp_path):
    directory = _one_case(tmp_path)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    del case["read_params"]
    (directory / "case.json").write_text(json.dumps(case), encoding="utf-8")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert loaded.failure().startswith(f"{directory / 'case.json'}: missing key 'read_params': ")
    assert ", ".join(OUTCOME_READ_FIELDS) in loaded.failure()  # M1254B: what is missing
    assert "saved before cases recorded their settings" in loaded.failure()  # and why


def test_old_case_names_the_missing_key(tmp_path):
    """The form before B5a U7a: no `first_clear`, no `dots`, four settings. Only the new form is read."""
    directory = _one_case(tmp_path)
    path = directory / "case.json"
    case = json.loads(path.read_text(encoding="utf-8"))
    new = {key: case.pop(key) for key in ("first_clear", "dots")}
    for name in ("clear_px", "clear_look_s", "look_limit_s"):
        del case["read_params"][name]
    for added, missing in (({}, "missing key 'first_clear'"), ({"first_clear": new["first_clear"]}, "missing key 'dots'"),
                           (new, "key 'read_params' is missing the field 'clear_px'")):
        path.write_text(json.dumps(case | added), encoding="utf-8")
        assert load_outcome_cases(tmp_path / "cases").failure() == f"{path}: {missing}"


@pytest.mark.parametrize("box, kept", [
    ((100, 80, 160, 100), (slice(40, 140), slice(60, 200))), ((0, 0, 50, 30), (slice(0, 70), slice(0, 90))),
    ((270, 180, 300, 200), (slice(140, 200), slice(230, 300)))], ids=["middle", "top_left", "bottom_right"])
def test_only_the_panels_part_of_the_full_frame_is_written(tmp_path, box, kept):
    """DES-B5a 2.8, privacy: the box and 40 px on each side, as far as the screen goes; the picture itself is exact."""
    full = _frames(1, (200, 300, 3), seed=22)[0]
    assert is_successful(_save(tmp_path / "one", _judged(AttemptOutcome.FAILED, "x", [], full), panel_xyxy=box))
    case, = load_outcome_cases(tmp_path).unwrap()
    assert case.panel_frame is not None and np.array_equal(case.panel_frame, full[0][kept])
    assert sorted(_all_bytes(tmp_path / "one")) == ["case.json", "minimap/stamps.csv", "panel_frame.png"]


def test_a_panel_box_outside_the_full_frame_is_a_failure(tmp_path):
    saved = _save(tmp_path / "one", _judged(AttemptOutcome.FAILED, "x", [], PANEL_FULL), panel_xyxy=(400, 300, 600, 401))
    assert not is_successful(saved)
    assert str(tmp_path / "one" / "panel_frame.png") in saved.failure()


def test_m1254a_a_whole_number_in_a_float_setting_is_read_as_a_float(tmp_path):
    directory = _one_case(tmp_path)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    case["read_params"]["outcome_window_s"] = 4
    case["read_params"]["outcome_poll_s"] = 1
    (directory / "case.json").write_text(json.dumps(case), encoding="utf-8")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert is_successful(loaded), loaded
    read_params = loaded.unwrap()[0].read_params
    assert read_params == DEFAULTS | {"outcome_window_s": 4.0, "outcome_poll_s": 1.0}
    assert type(read_params["outcome_window_s"]) is float and type(read_params["outcome_poll_s"]) is float


@pytest.mark.parametrize("field, value", [
    ("outcome_window_s", float("nan")), ("outcome_window_s", float("inf")), ("outcome_window_s", 0.0),
    ("outcome_window_s", "3"), ("outcome_window_s", True), ("outcome_poll_s", -0.02), ("outcome_poll_s", None),
    ("gone_frames", 0), ("gone_frames", 5.0), ("gone_frames", True), ("outcome_spot_px", -1),
    ("outcome_spot_px", 4.5), ("clear_px", 0), ("clear_look_s", 0.0), ("look_limit_s", None),
], ids=lambda value: repr(value))
def test_m1254a_a_setting_case_json_could_not_hold_is_refused_before_anything_is_written(tmp_path, field, value):
    params = RuneParams()
    object.__setattr__(params, field, value)  # the dataclass is frozen and does not check its values
    directory = tmp_path / "case"
    saved = _save(directory, _judged(AttemptOutcome.SOLVED, "x", _frames(1, (30, 50, 3), seed=1)), params=params)
    assert not is_successful(saved)
    assert str(directory / "case.json") in saved.failure()
    assert "'read_params'" in saved.failure() and repr(field) in saved.failure()
    assert not directory.exists()


def _read_params_change(label: str, change: Callable[[dict[str, object]], object]):
    def mutate(case: dict) -> None:
        change(case["read_params"])
    mutate.__name__ = label
    return mutate


@pytest.mark.parametrize("change, field", [
    (_set_key("read_params", None), None), (_set_key("read_params", [3.0, 5, 0.02, 4]), None),
    (_read_params_change("no gone_frames", lambda p: p.pop("gone_frames")), "gone_frames"),
    (_read_params_change("extra reach_px", lambda p: p.update(reach_px=3)), "reach_px"),
    (_read_params_change("window is text", lambda p: p.update(outcome_window_s="3")), "outcome_window_s"),
    (_read_params_change("window is true", lambda p: p.update(outcome_window_s=True)), "outcome_window_s"),
    (_read_params_change("window is zero", lambda p: p.update(outcome_window_s=0)), "outcome_window_s"),
    (_read_params_change("window is nan", lambda p: p.update(outcome_window_s=float("nan"))), "outcome_window_s"),
    (_read_params_change("poll is negative", lambda p: p.update(outcome_poll_s=-0.02)), "outcome_poll_s"),
    (_read_params_change("poll is too big for a float", lambda p: p.update(outcome_poll_s=10**400)),
     "outcome_poll_s"),
    (_read_params_change("gone_frames is a float", lambda p: p.update(gone_frames=5.0)), "gone_frames"),
    (_read_params_change("gone_frames is zero", lambda p: p.update(gone_frames=0)), "gone_frames"),
    (_read_params_change("spot is negative", lambda p: p.update(outcome_spot_px=-1)), "outcome_spot_px"),
    (_read_params_change("spot is a float", lambda p: p.update(outcome_spot_px=4.5)), "outcome_spot_px"),
    (_read_params_change("clear_px is zero", lambda p: p.update(clear_px=0)), "clear_px"),
], ids=lambda value: getattr(value, "__name__", str(value)))
def test_m1254a_a_bad_read_params_is_a_failure_naming_the_file_the_key_and_the_field(tmp_path, change, field):
    directory = _one_case(tmp_path)
    case = json.loads((directory / "case.json").read_text(encoding="utf-8"))
    change(case)
    (directory / "case.json").write_text(json.dumps(case), encoding="utf-8")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(directory / "case.json") in loaded.failure()
    assert "'read_params'" in loaded.failure()
    if field is not None:
        assert repr(field) in loaded.failure()


@pytest.mark.parametrize("content, named", [
    (b'{"rune_pos": [1, 2],\n  "panel_xyxy": ', "line 2"), (b"[1, 2]", "JSON object"), (b"", "line 1"),
    (b"\xff\xfe{}", "case.json"), (b"\xef\xbb\xbf{}", "line 1"), (b'{"rune_pos": ' + b"9" * 5000 + b"}", "case.json"),
    (b"[" * 100_000 + b"]" * 100_000, "case.json"),
], ids=["truncated", "a list", "empty", "not utf-8", "utf-8 bom", "a 5000-digit integer", "nested too deep"])
def test_u20_a_case_json_that_is_not_a_json_object_is_a_failure_naming_the_file(tmp_path, content, named):
    directory = _one_case(tmp_path)
    (directory / "case.json").write_bytes(content)
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(directory / "case.json") in loaded.failure()
    assert named in loaded.failure()


@pytest.mark.parametrize("content, label", [
    (b"solved", "solved"), (b"solved\n", "solved"), (b"failed\r\n", "failed"),
    (b"maybe", None), (b"", None), (b"solved\n\n", None), (b" solved", None), (b"solved ", None), (b"Solved", None),
    (b"solved\r", None), (b"solved\nfailed\n", None), (b"\xef\xbb\xbfsolved", None), (b"\xff", None),
])
def test_u20_expected_txt_is_one_line_solved_or_failed(tmp_path, content, label):
    directory = _one_case(tmp_path)
    (directory / "expected.txt").write_bytes(content)
    loaded = load_outcome_cases(tmp_path / "cases")
    if label is None:
        assert not is_successful(loaded)
        assert str(directory / "expected.txt") in loaded.failure()
    else:
        assert loaded.unwrap()[0].expected == label


def _no_minimap(d: Path) -> Path:
    shutil.rmtree(d / "minimap")
    return d / "minimap"


def _bad_minimap_stamps(d: Path) -> Path:
    (d / "minimap" / "stamps.csv").write_text("index,t_ns\n0,x\n")
    return d / "minimap" / "stamps.csv"


def _corrupt_panel_png(d: Path) -> Path:
    (d / "panel_frame.png").write_bytes(b"not a PNG")
    return d / "panel_frame.png"


def _empty_panel_png(d: Path) -> Path:
    (d / "panel_frame.png").write_bytes(b"")
    return d / "panel_frame.png"


def _panel_a_folder(d: Path) -> Path:
    (d / "panel_frame.png").unlink()
    (d / "panel_frame.png").mkdir()
    return d / "panel_frame.png"


def _expected_a_folder(d: Path) -> Path:
    (d / "expected.txt").mkdir()
    return d / "expected.txt"


@pytest.mark.parametrize("break_it", [
    _no_minimap, _bad_minimap_stamps, _corrupt_panel_png, _empty_panel_png, _panel_a_folder, _expected_a_folder,
], ids=lambda f: f.__name__.strip("_"))
def test_u20_a_bad_frames_folder_or_label_is_a_failure_naming_the_path(tmp_path, break_it):
    directory = _one_case(tmp_path)
    named = break_it(directory)
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(named) in loaded.failure()


def test_u20_one_bad_case_fails_the_whole_load_and_a_root_that_is_missing_or_a_file_is_a_failure(tmp_path):
    _one_case(tmp_path)
    assert is_successful(_save(tmp_path / "cases" / "two", _judged(AttemptOutcome.SOLVED, "x", [])))
    (tmp_path / "cases" / "two" / "case.json").write_text("{}")
    loaded = load_outcome_cases(tmp_path / "cases")
    assert not is_successful(loaded)
    assert str(tmp_path / "cases" / "two" / "case.json") in loaded.failure()

    missing = tmp_path / "nowhere"
    assert str(missing) in load_outcome_cases(missing).failure()
    a_file = tmp_path / "plain.txt"
    a_file.write_text("x")
    assert str(a_file) in load_outcome_cases(a_file).failure()
    empty = tmp_path / "empty"
    empty.mkdir()
    assert load_outcome_cases(empty).unwrap() == ()
    (empty / "deep" / "er").mkdir(parents=True)
    (empty / "deep" / "er" / "CASE.JSON").write_text("{}")  # only `case.json` makes a case, on every platform
    (empty / "deep" / "case.json.tmp").write_text("{}")
    assert load_outcome_cases(empty).unwrap() == ()
