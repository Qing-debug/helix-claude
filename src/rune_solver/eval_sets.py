"""Answer-key sets for the rune solver's evaluations (plan contract R2).

Reads the staged `data/runes/` layout written by `harness/stage.py` (Stage B test split with YOLO labels, panels.csv
joining panels to full frames). Labels stay class ids: this module does not import `arrows.py`.
"""

import csv
import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

STAGE_B_CLASSES = 5  # up 0, down 1, left 2, right 3, spinning 4 (Stage B data.yaml)
SPINNING_CLASS = 4
IMAGE_SUFFIXES = frozenset({".png", ".jpg", ".jpeg"})
PANEL_COLUMNS: tuple[str, ...] = ("panel_id", "image_path", "x1", "y1", "x2", "y2")


@dataclass(frozen=True)
class YoloBox:
    cls: int
    cx: float
    cy: float
    w: float
    h: float  # normalised, YOLO txt order


@dataclass(frozen=True)
class PanelCase:
    panel_id: str  # Stage B file stem, e.g. "stage_a_00042"
    crop_path: Path  # panel crop image
    frame_path: Path | None  # full frame it came from (panels.csv image_path), None if not joined
    frame_panel_xyxy: tuple[int, int, int, int] | None
    expected: tuple[int, ...]  # label class ids left to right (by cx - w/2); C6 maps them with Arrow(i)
    has_spinning: bool


def read_yolo_labels(path: Path, n_classes: int) -> Result[tuple[YoloBox, ...], str]:
    """Parses one YOLO label file in file order. A missing file, a non-integer or out-of-range class, a line
    that is not five columns or a non-finite number is a Failure naming the file and line."""
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return Failure(f"{path}: cannot read label file: {exc}")
    boxes: list[YoloBox] = []
    for lineno, raw in enumerate(text.splitlines(), start=1):
        cols = raw.split()
        if not cols:
            continue
        if len(cols) != 5:
            return Failure(f"{path}: line {lineno} has {len(cols)} columns; a YOLO label line has 5 columns")
        try:
            cls = int(cols[0])
        except ValueError:
            return Failure(f"{path}: line {lineno}: class {cols[0]!r} is not an integer")
        if not 0 <= cls < n_classes:
            return Failure(f"{path}: line {lineno}: class {cls} is outside 0..{n_classes - 1}")
        try:
            cx, cy, w, h = (float(c) for c in cols[1:])
        except ValueError:
            return Failure(f"{path}: line {lineno}: coordinates are not numbers: {raw.strip()!r}")
        if not all(math.isfinite(v) for v in (cx, cy, w, h)):
            return Failure(f"{path}: line {lineno}: coordinates must be finite: {raw.strip()!r}")
        boxes.append(YoloBox(cls=cls, cx=cx, cy=cy, w=w, h=h))
    return Success(tuple(boxes))


def expected_sequence(boxes: Sequence[YoloBox]) -> tuple[int, ...]:
    """Class ids ordered left to right by each box's left edge (cx - w/2), not by its centre."""
    return tuple(box.cls for box in sorted(boxes, key=lambda b: b.cx - b.w / 2))


def _read_panels(path: Path) -> Result[dict[str, tuple[str, tuple[int, int, int, int]]], str]:
    """panel_id -> (image_path, (x1, y1, x2, y2)) from a panels.csv written by `stage`."""
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in PANEL_COLUMNS if c not in (reader.fieldnames or ())]
            if missing:
                return Failure(f"{path}: missing columns {missing}")
            panels: dict[str, tuple[str, tuple[int, int, int, int]]] = {}
            for row in reader:
                try:
                    xyxy = (int(row["x1"]), int(row["y1"]), int(row["x2"]), int(row["y2"]))
                except (TypeError, ValueError):
                    return Failure(f"{path}: panel {row['panel_id']!r} has a box that is not four integers")
                panels[row["panel_id"]] = (row["image_path"], xyxy)
            return Success(panels)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return Failure(f"{path}: cannot read panels.csv: {exc}")


def load_panel_cases(root: Path, split: str = "test") -> Result[tuple[PanelCase, ...], str]:
    """One case per Stage B image in `root/stage_b/images/<split>`. An image with no label file is a negative
    (`expected ()`); a label with no image is a Failure. `frame_path` is joined from `root/panels.csv`."""
    images_dir = root / "stage_b" / "images" / split
    labels_dir = root / "stage_b" / "labels" / split
    for folder in (images_dir, labels_dir):
        if not folder.is_dir():
            return Failure(f"missing staged folder: {folder}")
    panels_result = _read_panels(root / "panels.csv")
    if not is_successful(panels_result):
        return Failure(panels_result.failure())
    panels = panels_result.unwrap()

    images = {p.stem: p for p in sorted(images_dir.iterdir()) if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES}
    labels = {p.stem: p for p in sorted(labels_dir.iterdir()) if p.is_file() and p.suffix == ".txt"}
    orphans = sorted(set(labels) - set(images))
    if orphans:
        return Failure(f"label without an image: {labels[orphans[0]]}")

    cases: list[PanelCase] = []
    for panel_id, crop_path in sorted(images.items()):
        label_path = labels.get(panel_id)
        boxes: tuple[YoloBox, ...] = ()
        if label_path is not None:
            label_result = read_yolo_labels(label_path, STAGE_B_CLASSES)
            if not is_successful(label_result):
                return Failure(label_result.failure())
            boxes = label_result.unwrap()
        frame_path: Path | None = None
        frame_xyxy: tuple[int, int, int, int] | None = None
        if panel_id in panels:
            image_path, frame_xyxy = panels[panel_id]
            frame_path = root / image_path
        cases.append(
            PanelCase(
                panel_id=panel_id,
                crop_path=crop_path,
                frame_path=frame_path,
                frame_panel_xyxy=frame_xyxy,
                expected=expected_sequence(boxes),
                has_spinning=any(box.cls == SPINNING_CLASS for box in boxes),
            )
        )
    return Success(tuple(cases))
