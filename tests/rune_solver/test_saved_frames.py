"""Saved frames (plan task C17's `save_frames` / `load_frames`, tests 12-13, and task C21's `FrameAppender`, tests 1-3).

The `test_u08_*` tests are this unit's own: the write path's crash rule ("a crash leaves at most one PNG without a
stamp", plan C21), the write failures, the frame checks, an empty folder and a folder name that is not ASCII.
"""

import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful

from src.rune_solver.saved_frames import FrameAppender, load_frames, save_frames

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
