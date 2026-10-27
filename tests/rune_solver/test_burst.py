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
    out = dedupe_adjacent([(a, 1), (a.copy(), 2), (b, 3), (b.copy(), 4), (a.copy(), 5), (c, 6)])
    assert [t for _, t in out] == [1, 3, 5, 6]
    assert [int(f[0, 0, 0]) for f, _ in out] == [1, 2, 1, 3]
    a[:] = 99  # the kept frames must not change when the input buffer does
    assert [int(f[0, 0, 0]) for f, _ in out] == [1, 2, 1, 3]
    assert dedupe_adjacent([]) == ()


def test_6_failures_are_values_never_raises():
    region = (10, 20, 110, 120)
    box = (40.0, 50.0, 50.0, 60.0)
    assert "no frames" in crop_arrow_series([], region, 0, box).failure()
    mixed = [(np.zeros((100, 100, 3), np.uint8), 1), (np.zeros((99, 100, 3), np.uint8), 2)]
    assert "different shapes" in crop_arrow_series(mixed, region, 0, box).failure()
    wrong_size = [(np.zeros((50, 50, 3), np.uint8), 1)]
    assert "not the region" in crop_arrow_series(wrong_size, region, 0, box).failure()
    frames = [(np.zeros((100, 100, 3), np.uint8), 1)]
    assert "outside" in crop_arrow_series(frames, region, 0, (200.0, 200.0, 210.0, 210.0)).failure()
    assert "index 1" in series_for(frames, region, [box], [1]).failure()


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


def test_9_a_none_frame_is_a_failure_not_a_raise():
    f0 = np.zeros((10, 10, 3), np.uint8)
    result = crop_arrow_series([(f0, 1), (None, 2), (f0, 3)], (0, 0, 10, 10), 0, (3.0, 3.0, 5.0, 5.0))  # pyright: ignore
    assert not is_successful(result)
    assert "frame 1" in result.failure()


def test_10_a_str_path_loads_like_a_path(tmp_path):
    burst = tmp_path / "burst"
    burst.mkdir()
    for k in range(3):
        _write_png(burst / f"{k:04d}.png", np.full((4, 4, 3), k * 10, dtype=np.uint8))
    from_path = load_burst_frames(burst)
    from_str = load_burst_frames(str(burst))  # pyright: ignore[reportArgumentType]
    assert is_successful(from_path) and is_successful(from_str)
    assert [t for _, t in from_str.unwrap()] == [t for _, t in from_path.unwrap()]
    assert all(np.array_equal(a, b) for (a, _), (b, _) in zip(from_str.unwrap(), from_path.unwrap()))


def test_11_a_zero_size_box_inside_the_region_is_a_1x1_crop_and_outside_is_a_failure():
    region = (50, 40, 130, 100)
    frames = [(np.full((60, 80, 3), 7, np.uint8), 1), (np.full((60, 80, 3), 9, np.uint8), 2)]
    inside = crop_arrow_series(frames, region, 0, (85.5, 65.5, 85.5, 65.5))
    assert is_successful(inside)
    series = inside.unwrap()
    assert all(c.shape == (1, 1, 3) for c in series.crops) and series.padded is False
    on_edge = crop_arrow_series(frames, region, 0, (130.0, 65.5, 130.0, 65.5))  # x == region_x2 is outside
    assert not is_successful(on_edge)
    assert "outside" in on_edge.failure()
    on_edge_y = crop_arrow_series(frames, region, 0, (85.5, 100.0, 85.5, 100.0))
    assert not is_successful(on_edge_y)
    assert "outside" in on_edge_y.failure()
    assert is_successful(crop_arrow_series(frames, region, 0, (50.0, 40.0, 50.0, 40.0)))  # region_x1 is inside


def test_12_dedupe_skips_none_frames():
    a = np.full((2, 2, 3), 1, dtype=np.uint8)
    b = np.full((2, 2, 3), 2, dtype=np.uint8)
    pairs = [(None, 1), (a, 2), (None, 3), (a.copy(), 4), (b, 5), (None, 6)]
    out = dedupe_adjacent(pairs)  # pyright: ignore[reportArgumentType]
    assert [t for _, t in out] == [2, 5]


def test_13_a_cv2_error_while_decoding_is_a_failure_naming_the_file(tmp_path, monkeypatch):
    burst = tmp_path / "burst"
    burst.mkdir()
    _write_png(burst / "0000.png", np.zeros((4, 4, 3), np.uint8))

    def raising(*_args, **_kwargs):
        raise cv2.error("decoder blew up")

    monkeypatch.setattr(cv2, "imdecode", raising)
    failed = load_burst_frames(burst)
    assert not is_successful(failed)
    assert "0000.png" in failed.failure() and "decoder blew up" in failed.failure()


def test_14_odd_region_origin_crops_the_same_pixels_as_the_full_frame():
    # Pins the bug class where an odd region origin shifts the rounding of the square (C10 builds on this geometry).
    full = np.zeros((60, 100, 3), np.uint8)
    full[:, :, 0] = np.arange(100, dtype=np.uint8)[None, :]  # channel 0 = column index
    full[:, :, 1] = np.arange(60, dtype=np.uint8)[:, None]  # channel 1 = row index
    box = (11.0, 10.0, 22.0, 20.0)
    region = burst_region((1, 0, 20, 30), [box], (100, 60))
    assert region == (1, 0, 24, 30)
    assert arrow_square(box) == (8, 7, 24, 23)
    frames = [(full[0:30, 1:24].copy(), 1), (full[0:30, 1:24].copy(), 2)]
    result = crop_arrow_series(frames, region, 0, box)
    assert is_successful(result)
    series = result.unwrap()
    assert series.padded is False
    assert all(np.array_equal(crop, full[7:23, 8:24]) for crop in series.crops)


def test_15_an_inverted_box_is_a_failure():
    frames = [(np.zeros((50, 50, 3), np.uint8), 1)]
    for box in [(30.0, 10.0, 20.0, 20.0), (10.0, 30.0, 20.0, 20.0)]:  # x2 < x1, then y2 < y1
        result = crop_arrow_series(frames, (0, 0, 50, 50), 0, box)
        assert not is_successful(result)
        assert "outside" in result.failure()


def test_16_a_zero_size_box_whose_square_misses_the_frame_is_a_failure():
    # Region origin (51, 41) is odd: round(50.5) = 50 puts the 1 x 1 square one pixel left of / above the frame.
    region = (51, 41, 131, 101)
    frames = [(np.full((60, 80, 3), 7, np.uint8), 1)]
    for box in [(51.0, 66.0, 51.0, 66.0), (80.0, 41.0, 80.0, 41.0)]:
        result = crop_arrow_series(frames, region, 0, box)
        assert not is_successful(result)
        assert "frame" in result.failure()
    assert is_successful(crop_arrow_series(frames, region, 0, (52.0, 66.0, 52.0, 66.0)))


@pytest.mark.parametrize("box", [
    (10.0, 10.0, math.inf, 20.0),
    (-math.inf, 10.0, 20.0, 20.0),
    (10.0, 10.0, 20.0, math.inf),
    (math.nan, 10.0, 20.0, 20.0),
])
def test_17_a_non_finite_box_coordinate_is_a_failure_not_a_raise(box):
    result = crop_arrow_series([(np.zeros((50, 50, 3), np.uint8), 1)], (0, 0, 50, 50), 0, box)
    assert not is_successful(result)
    assert "finite" in result.failure()
