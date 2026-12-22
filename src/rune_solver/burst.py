"""Burst crops per spinning arrow (contract R6, task C8). Pure geometry and PNG reads: no camera, no model.

Ports HX `pipeline.py` `_expandedSquareAround` (:101-117) as `arrow_square` and `_cropSpinningArrows` (:89-99) as
`crop_arrow_series`, in full-frame pixels. The one departure is padding: HX slices `frame[y1:y2, x1:x2]` with no bounds
check, so a square that crosses the frame edge comes back short or wrapped (a negative start index). Here the part of
the square outside the frame is filled with `cv2.BORDER_REPLICATE` and `padded` is set.

Coordinates: a burst's frames are the region's crops (what `burst_frame(region)` returns), so frame pixel (0, 0) is
full-frame pixel `(region_x1, region_y1)`. The staged HX burst is region-sized too: its PNGs are 395 x 80 px
(checked read-only 2026-10-27 on `debugging_scripts/burst_frames/2026-08-23_19-44-41-893/0000.png` and `0081.png`).

`load_burst_frames` reads only the staged HX layout. That folder holds 82 files named `0000.png` ... `0081.png`, with no
timestamp in the names (checked read-only 2026-10-27), so frame k of N gets stamp `k * 1e9 // N` ns (the burst's 1.0 s
split into N equal steps; HX's 1 s burst kept 82 grabs, 62 distinct, N1C66:35-38), then `dedupe_adjacent` drops the
repeats. A folder holding `stamps.csv` is a `saved_frames` folder (C17, which keeps real stamps there): the loader
refuses it with a `Failure` that points at `saved_frames.load_frames`, rather than make up stamps (C8-D1). That module
and function are C17's to create (plan C17: `saved_frames.py` with `save_frames` and `load_frames`): they do not exist
before it.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import ArrowBox

BURST_NS = 1_000_000_000  # HX's burst length: 1.0 s


def arrow_square(box_xyxy: tuple[float, float, float, float]) -> tuple[int, int, int, int]:
    """The square that holds the arrow at any rotation: centred on its box, side = ceil(diagonal) + 1.

    YOLO boxes are tight to one orientation, so rotation about the centre can't move a point further than half the
    diagonal (HX `_expandedSquareAround`). The +1 covers the up-to-half-pixel shift from rounding the corner onto the
    pixel grid.
    """
    x1, y1, x2, y2 = box_xyxy
    width, height = x2 - x1, y2 - y1
    diagonal = math.sqrt(width ** 2 + height ** 2)  # HX's formula, kept as written
    centre_x, centre_y = x1 + width / 2, y1 + height / 2
    side = math.ceil(diagonal) + 1
    left, top = round(centre_x - side / 2), round(centre_y - side / 2)
    return left, top, left + side, top + side


def to_frame_xyxy(panel_xyxy: tuple[int, int, int, int], box: ArrowBox) -> tuple[float, float, float, float]:
    """An arrow box from panel-crop pixels to full-frame pixels."""
    offset_x, offset_y = panel_xyxy[0], panel_xyxy[1]
    x1, y1, x2, y2 = box.xyxy
    return (x1 + offset_x, y1 + offset_y, x2 + offset_x, y2 + offset_y)


def burst_region(panel_xyxy: tuple[int, int, int, int], boxes_frame_xyxy: Sequence[tuple[float, ...]],
                 frame_wh: tuple[int, int]) -> tuple[int, int, int, int]:
    """The smallest rectangle holding the panel and every arrow's square, clamped to the frame (C16 bursts this)."""
    frame_w, frame_h = frame_wh
    squares = [arrow_square((box[0], box[1], box[2], box[3])) for box in boxes_frame_xyxy]
    rects = [panel_xyxy, *squares]
    x1 = max(0, min(rect[0] for rect in rects))
    y1 = max(0, min(rect[1] for rect in rects))
    x2 = min(frame_w, max(rect[2] for rect in rects))
    y2 = min(frame_h, max(rect[3] for rect in rects))
    return (x1, y1, x2, y2)


def dedupe_adjacent(frames: Sequence[tuple[np.ndarray, int]]) -> tuple[tuple[np.ndarray, int], ...]:
    """Keep a frame unless it equals the last kept one (HX's dedupe, `src/main.py` :42-47). Kept frames are copies."""
    kept: list[tuple[np.ndarray, int]] = []
    for frame, t_ns in frames:
        if frame is None:  # C7's keep rule: a frame is kept when not None
            continue
        if kept and np.array_equal(kept[-1][0], frame):
            continue
        kept.append((frame.copy(), t_ns))
    return tuple(kept)


def _read_png(path: Path) -> Result[np.ndarray, str]:
    # np.fromfile, not cv2.imread: cv2.imread can't open non-ASCII Windows paths. imdecode raises on an empty buffer.
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError as error:
        return Failure(f"cannot read {path}: {error}")
    if data.size == 0:
        return Failure(f"empty image file: {path}")
    try:
        frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except cv2.error as error:
        return Failure(f"unreadable image: {path}: {error}")
    if frame is None:
        return Failure(f"unreadable image: {path}")
    return Success(frame)


def load_burst_frames(burst_dir: Path) -> Result[tuple[tuple[np.ndarray, int], ...], str]:
    """A staged burst folder as `(frame, t_ns)` pairs, in file-name order, adjacent repeats dropped (see the docstring)."""
    burst_dir = Path(burst_dir)  # a str is accepted too (the annotation stays Path, R6)
    if not burst_dir.is_dir():
        return Failure(f"burst folder not found: {burst_dir}")
    if (burst_dir / "stamps.csv").exists():
        return Failure(f"{burst_dir} holds stamps.csv: it is a saved_frames folder (C17); "
                       "read it with saved_frames.load_frames")  # C17 creates saved_frames.py (plan C17)
    paths = sorted(burst_dir.glob("*.png"), key=lambda p: p.name)
    if not paths:
        return Failure(f"no PNG frames in {burst_dir}")
    count = len(paths)
    frames: list[tuple[np.ndarray, int]] = []
    for k, path in enumerate(paths):
        frame = _read_png(path)
        if not is_successful(frame):
            return Failure(frame.failure())
        frames.append((frame.unwrap(), k * BURST_NS // count))
    return Success(dedupe_adjacent(frames))


@dataclass(frozen=True)
class ArrowSeries:
    index: int  # position in the panel, 0-3 left to right
    box_xyxy: tuple[float, float, float, float]  # frame px
    crops: tuple[np.ndarray, ...]  # one side x side BGR square per frame, capture order
    t_ns: tuple[int, ...]  # one stamp per crop
    padded: bool  # part of a square lay outside the frames (BORDER_REPLICATE)


def _inside_on_axis(box_low: float, box_high: float, region_low: int, region_high: int) -> bool:
    """A box overlaps the region on one axis; a zero-size box (a point) counts when it lies in [low, high).

    An inverted box (high < low) is never inside; YOLO boxes are not inverted, so it is a caller bug."""
    if box_high < box_low:
        return False
    if box_high > box_low:
        return box_low < region_high and box_high > region_low
    return region_low <= box_low < region_high


def crop_arrow_series(frames: Sequence[tuple[np.ndarray, int]], region_xyxy: tuple[int, int, int, int], index: int,
                      box_frame_xyxy: tuple[float, float, float, float]) -> Result[ArrowSeries, str]:
    """Cut one arrow's square out of every burst frame. Frames cover `region_xyxy`; the box is in full-frame pixels."""
    if not frames:
        return Failure("no frames to crop")
    for i, (frame, _) in enumerate(frames):
        if not isinstance(frame, np.ndarray) or frame.ndim not in (2, 3):
            return Failure(f"burst frame {i} is not an image")
    shape = frames[0][0].shape
    if any(frame.shape != shape for frame, _ in frames):
        return Failure("frames have different shapes")
    region_x1, region_y1, region_x2, region_y2 = region_xyxy
    if region_x2 <= region_x1 or region_y2 <= region_y1:
        return Failure(f"empty burst region {region_xyxy}")
    if shape[1] != region_x2 - region_x1 or shape[0] != region_y2 - region_y1:
        return Failure(f"frames are {shape[1]} x {shape[0]} px, not the region {region_xyxy}")
    box_x1, box_y1, box_x2, box_y2 = box_frame_xyxy
    if not all(math.isfinite(value) for value in box_frame_xyxy):
        return Failure(f"arrow box {box_frame_xyxy} has a coordinate that is not finite")
    if not (_inside_on_axis(box_x1, box_x2, region_x1, region_x2)
            and _inside_on_axis(box_y1, box_y2, region_y1, region_y2)):
        return Failure(f"arrow box {box_frame_xyxy} lies outside the burst region {region_xyxy}")

    # the square contains its box and the box overlaps the region, so the square overlaps the frame, except for a
    # zero-size box: its 1 x 1 square is round()ed to the pixel left of / above an odd-integer edge (round half to even)
    left, top, right, bottom = arrow_square(box_frame_xyxy)
    left, top, right, bottom = left - region_x1, top - region_y1, right - region_x1, bottom - region_y1
    frame_h, frame_w = shape[0], shape[1]
    if right <= 0 or bottom <= 0 or left >= frame_w or top >= frame_h:
        return Failure(f"the square {(left + region_x1, top + region_y1, right + region_x1, bottom + region_y1)} of "
                       f"arrow box {box_frame_xyxy} lies outside the frame (burst region {region_xyxy})")
    pad_left, pad_top = max(0, -left), max(0, -top)
    pad_right, pad_bottom = max(0, right - frame_w), max(0, bottom - frame_h)
    padded = pad_left + pad_top + pad_right + pad_bottom > 0

    crops: list[np.ndarray] = []
    stamps: list[int] = []
    for frame, t_ns in frames:
        visible = frame[max(0, top):min(frame_h, bottom), max(0, left):min(frame_w, right)].copy()
        if padded:
            visible = cv2.copyMakeBorder(visible, pad_top, pad_bottom, pad_left, pad_right, cv2.BORDER_REPLICATE)
        crops.append(visible)
        stamps.append(t_ns)
    return Success(ArrowSeries(index=index, box_xyxy=box_frame_xyxy, crops=tuple(crops), t_ns=tuple(stamps),
                               padded=padded))


def series_for(frames: Sequence[tuple[np.ndarray, int]], region_xyxy: tuple[int, int, int, int],
               boxes_frame_xyxy: Sequence[tuple[float, float, float, float]], indices: Sequence[int]
               ) -> Result[tuple[ArrowSeries, ...], str]:
    """One series per panel index, in index order. `boxes_frame_xyxy` is the panel's boxes, left to right (C5)."""
    series: list[ArrowSeries] = []
    for index in sorted(indices):
        if not 0 <= index < len(boxes_frame_xyxy):
            return Failure(f"index {index} is not one of the {len(boxes_frame_xyxy)} boxes")
        crop = crop_arrow_series(frames, region_xyxy, index, boxes_frame_xyxy[index])
        if not is_successful(crop):
            return Failure(crop.failure())
        series.append(crop.unwrap())
    return Success(tuple(series))
