import math
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful

from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.burst import (
    ArrowSeries,
    arrow_square,
    burst_region,
    crop_arrow_series,
    dedupe_adjacent,
    load_burst_frames,
    series_for,
    to_frame_xyxy,
)

REPO = Path(__file__).resolve().parents[2]


def _box(x1: float, y1: float, x2: float, y2: float) -> ArrowBox:
    return ArrowBox(cls=Arrow.LEFT, conf=0.9, xyxy=(x1, y1, x2, y2))


def _write_png(path: Path, frame: np.ndarray) -> None:
    assert cv2.imwrite(str(path), frame)


@pytest.mark.parametrize("box", [
    (10.0, 20.0, 30.0, 25.0),    # 20 x 5, flat
    (3.5, 7.25, 12.75, 19.0),    # non-integer corners
    (0.0, 0.0, 1.0, 40.0),       # thin and tall
    (100.0, 50.0, 117.0, 72.0),  # 17 x 22
    (2.0, 2.0, 2.5, 9.0),        # half a pixel wide
])
def test_1_arrow_square_is_square_with_hx_side_and_centre(box):
    x1, y1, x2, y2 = box
    side = math.ceil(math.hypot(x2 - x1, y2 - y1)) + 1  # HX: math.ceil(diagonal) + 1
    left, top, right, bottom = arrow_square(box)
    assert all(isinstance(v, int) for v in (left, top, right, bottom))
    assert right - left == side
    assert bottom - top == side
    assert abs((left + right) / 2 - (x1 + x2) / 2) <= 0.5
    assert abs((top + bottom) / 2 - (y1 + y2) / 2) <= 0.5


def test_2_to_frame_xyxy_adds_the_panel_origin():
    box = _box(1.5, 2.0, 11.0, 12.0)
    assert to_frame_xyxy((100, 200, 300, 260), box) == (101.5, 202.0, 111.0, 212.0)


def test_3_burst_region_holds_panel_and_squares_clamped_to_frame():
    panel = (50, 40, 120, 100)
    boxes = [(2.0, 2.0, 12.0, 12.0), (190.0, 85.0, 205.0, 95.0)]
    region = burst_region(panel, boxes, (200, 110))
    assert region == (0, 0, 200, 100)  # the first square reaches past the top-left, the second past the right edge
    assert all(isinstance(v, int) for v in region)
    assert region[0] <= panel[0] and region[1] <= panel[1] and region[2] >= panel[2] and region[3] >= panel[3]
    for x1, y1, x2, y2 in (arrow_square(b) for b in boxes):
        assert region[0] <= max(x1, 0) and region[1] <= max(y1, 0)  # every square, clipped to the frame,
        assert region[2] >= min(x2, 200) and region[3] >= min(y2, 110)  # lies inside the region


def test_4_crops_are_square_centred_on_the_box_and_padded_at_the_region_edge():
    rng = np.random.default_rng(1)
    region = (10, 20, 110, 120)
    frames = [(rng.integers(0, 256, (100, 100, 3), dtype=np.uint8), t) for t in (5, 9, 12)]
    inside = crop_arrow_series(frames, region, 2, (40.0, 50.0, 50.0, 60.0))
    assert is_successful(inside)
    series = inside.unwrap()
    assert isinstance(series, ArrowSeries)
    assert series.index == 2 and series.t_ns == (5, 9, 12) and series.padded is False
    assert all(c.shape == (16, 16, 3) for c in series.crops)
    for crop, (frame, _) in zip(series.crops, frames):
        assert np.array_equal(crop[8, 8], frame[35, 35])  # box centre (45, 55) in full-frame px

    edge = crop_arrow_series(frames, region, 0, (10.0, 20.0, 20.0, 30.0))
    assert is_successful(edge)
    edge_series = edge.unwrap()
    assert edge_series.padded is True
    assert all(c.shape == (16, 16, 3) for c in edge_series.crops)
    for crop, (frame, _) in zip(edge_series.crops, frames):
        assert np.array_equal(crop[8, 8], frame[5, 5])  # box centre (15, 25) is local (5, 5)
        assert np.array_equal(crop[:3, :3], np.broadcast_to(frame[0, 0], (3, 3, 3)))  # BORDER_REPLICATE corner


def test_5_dedupe_keeps_adjacent_runs_first_stamps_and_copies_frames():
    a = np.full((2, 2, 3), 1, dtype=np.uint8)
    b = np.full((2, 2, 3), 2, dtype=np.uint8)
    c = np.full((2, 2, 3), 3, dtype=np.uint8)
    out = dedupe_adjacent([(a, 1), (a, 2), (b, 3), (b, 4), (a, 5), (c, 6)])
    assert [t for _, t in out] == [1, 3, 5, 6]
    assert [int(f[0, 0, 0]) for f, _ in out] == [1, 2, 1, 3]
    a[:] = 99  # the kept frames must not change when the input buffer does
    assert [int(f[0, 0, 0]) for f, _ in out] == [1, 2, 1, 3]
    assert dedupe_adjacent([]) == ()


def test_6_failures_are_values_never_raises():
    region = (10, 20, 110, 120)
    box = (40.0, 50.0, 50.0, 60.0)
    assert not is_successful(crop_arrow_series([], region, 0, box))
    mixed = [(np.zeros((100, 100, 3), np.uint8), 1), (np.zeros((99, 100, 3), np.uint8), 2)]
    assert not is_successful(crop_arrow_series(mixed, region, 0, box))
    wrong_size = [(np.zeros((50, 50, 3), np.uint8), 1)]
    assert not is_successful(crop_arrow_series(wrong_size, region, 0, box))
    frames = [(np.zeros((100, 100, 3), np.uint8), 1)]
    assert not is_successful(crop_arrow_series(frames, region, 0, (200.0, 200.0, 210.0, 210.0)))
    assert not is_successful(series_for(frames, region, [box], [1]))


def test_7_importing_burst_imports_no_ultralytics_torch_or_src_vision():
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "import src.rune_solver.burst\n"
        "print(any(m in sys.modules for m in ('ultralytics', 'torch', 'src.vision')))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


def test_8_load_burst_frames_names_order_spacing_dedupe_and_failures(tmp_path):
    burst = tmp_path / "burst"
    burst.mkdir()
    count = 82
    labels = [k * 62 // count for k in range(count)]  # 62 runs of equal frames, in order
    for k in reversed(range(count)):  # written in reverse, so only the names give the order
        _write_png(burst / f"{k:04d}.png", np.full((4, 4, 3), labels[k] * 4, dtype=np.uint8))
    loaded = load_burst_frames(burst)
    assert is_successful(loaded)
    frames = loaded.unwrap()
    assert [int(f[0, 0, 0]) // 4 for f, _ in frames] == list(range(62))
    stamps = [t for _, t in frames]
    assert all(later > earlier for earlier, later in zip(stamps, stamps[1:]))
    assert stamps[-1] < 1_000_000_000
    first_of_run = [k for k in range(count) if k == 0 or labels[k] != labels[k - 1]]
    assert stamps == [k * 1_000_000_000 // count for k in first_of_run]

    missing = load_burst_frames(tmp_path / "no_such_burst")
    assert not is_successful(missing)
    assert "no_such_burst" in missing.failure()
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not is_successful(load_burst_frames(empty))
    bad = tmp_path / "bad"
    bad.mkdir()
    (bad / "0000.png").write_bytes(b"not a png")
    failed = load_burst_frames(bad)
    assert not is_successful(failed)
    assert "0000.png" in failed.failure()

    stamped = tmp_path / "stamped"  # a saved_frames folder (C17): its stamps live in stamps.csv, so the loader refuses it
    stamped.mkdir()
    for k in range(3):
        _write_png(stamped / f"{k:05d}.png", np.full((4, 4, 3), k, dtype=np.uint8))
    (stamped / "stamps.csv").write_text("index,t_ns\n0,10\n1,20\n2,30\n", encoding="utf-8")
    refused = load_burst_frames(stamped)
    assert not is_successful(refused)
    assert "stamps.csv" in refused.failure() and str(stamped) in refused.failure()
    assert "saved_frames.load_frames" in refused.failure()


def test_8b_series_for_gives_one_series_per_index_in_index_order():
    region = (0, 0, 20, 20)
    frames = [(np.full((20, 20, 3), k, np.uint8), 10 + k) for k in range(3)]
    boxes = [(2.0, 2.0, 6.0, 6.0), (8.0, 8.0, 12.0, 12.0), (14.0, 2.0, 18.0, 6.0), (2.0, 14.0, 6.0, 18.0)]
    result = series_for(frames, region, boxes, [3, 1])
    assert is_successful(result)
    series = result.unwrap()
    assert [s.index for s in series] == [1, 3]
    assert all(len(s.crops) == 3 for s in series)
    assert not is_successful(series_for(frames, region, boxes, [4]))
