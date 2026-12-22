import shutil
from pathlib import Path

import cv2
import numpy as np
from returns.pipeline import is_successful

from src.rune_solver.eval_sets import (
    YoloBox,
    expected_sequence,
    load_panel_cases,
    read_yolo_labels,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "runes"
LABELS = FIXTURES / "labels"


def _failure(result) -> str:
    assert not is_successful(result)
    return result.failure()


def test_reads_static_label_file_in_file_order():
    result = read_yolo_labels(LABELS / "p_static.txt", 5)
    assert is_successful(result)
    assert result.unwrap() == (
        YoloBox(cls=3, cx=0.80, cy=0.5, w=0.1, h=0.5),
        YoloBox(cls=0, cx=0.20, cy=0.5, w=0.1, h=0.5),
        YoloBox(cls=2, cx=0.55, cy=0.5, w=0.1, h=0.5),
        YoloBox(cls=1, cx=0.35, cy=0.5, w=0.1, h=0.5),
    )


def test_empty_label_file_is_a_negative():
    result = read_yolo_labels(LABELS / "p_empty.txt", 5)
    assert is_successful(result)
    assert result.unwrap() == ()


def test_bad_labels_and_missing_file_are_failures_naming_the_file():
    bad_class = _failure(read_yolo_labels(LABELS / "p_badclass.txt", 5))
    assert "p_badclass.txt" in bad_class
    assert "line 2" in bad_class
    assert "class 7" in bad_class

    bad_cols = _failure(read_yolo_labels(LABELS / "p_badcols.txt", 5))
    assert "p_badcols.txt" in bad_cols
    assert "line 2" in bad_cols
    assert "5 columns" in bad_cols

    missing = LABELS / "p_missing.txt"
    assert str(missing) in _failure(read_yolo_labels(missing, 5))


def test_expected_sequence_orders_by_left_edge_not_centre():
    # The wide box (left edge 0.42) has its centre right of the narrow box's centre (0.50),
    # but its left edge is left of the narrow box's left edge (0.475), so it comes first.
    narrow = YoloBox(cls=3, cx=0.50, cy=0.5, w=0.05, h=0.5)
    wide = YoloBox(cls=0, cx=0.52, cy=0.5, w=0.20, h=0.5)
    assert expected_sequence([narrow, wide]) == (0, 3)


def test_load_panel_cases_joins_labels_images_and_panels_csv(tmp_path):
    root = tmp_path / "runes"
    images = root / "stage_b" / "images" / "test"
    labels = root / "stage_b" / "labels" / "test"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    for panel_id in ("p_static", "p_spin", "p_two", "p_empty"):
        assert cv2.imwrite(str(images / f"{panel_id}.png"), np.zeros((1, 1, 3), np.uint8))
        shutil.copy(LABELS / f"{panel_id}.txt", labels / f"{panel_id}.txt")
    shutil.copy(FIXTURES / "panels.csv", root / "panels.csv")

    result = load_panel_cases(root)
    assert is_successful(result)
    cases = {case.panel_id: case for case in result.unwrap()}
    assert set(cases) == {"p_static", "p_spin", "p_two", "p_empty"}

    static = cases["p_static"]
    assert static.expected == (0, 1, 2, 3)
    assert static.has_spinning is False
    assert static.crop_path == images / "p_static.png"
    assert static.frame_path == root / "frames/p_static.png"
    assert static.frame_panel_xyxy == (120, 40, 260, 90)

    assert cases["p_spin"].has_spinning is True
    assert cases["p_two"].frame_path is None
    assert cases["p_two"].frame_panel_xyxy is None
    assert cases["p_empty"].expected == ()


def test_image_without_label_is_negative_and_label_without_image_fails(tmp_path):
    root = tmp_path / "runes"
    images = root / "stage_b" / "images" / "test"
    labels = root / "stage_b" / "labels" / "test"
    images.mkdir(parents=True)
    labels.mkdir(parents=True)
    shutil.copy(FIXTURES / "panels.csv", root / "panels.csv")
    assert cv2.imwrite(str(images / "p_noLabel.png"), np.zeros((1, 1, 3), np.uint8))

    result = load_panel_cases(root)
    assert is_successful(result)
    cases = {case.panel_id: case for case in result.unwrap()}
    assert cases["p_noLabel"].expected == ()

    shutil.copy(LABELS / "p_two.txt", labels / "p_orphan.txt")
    message = _failure(load_panel_cases(root))
    assert "p_orphan" in message
