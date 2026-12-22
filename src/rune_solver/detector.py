"""Two-stage panel and arrow detector (plan task C5, contract R4).

Stage A finds the rune panel on a full BGR frame; Stage B reads the four arrows on the panel crop. Every error is a
`Failure` value (plan hard rule 3), never an exception: no panel, a wrong arrow count, a class that is not an arrow and
any exception from the model all come back as a `ReadFailure`. `ultralytics`, `torch` and `torchvision` are imported
inside functions only, so importing this module touches none of them, and `load` is the only place ultralytics is used:
a detector built with `PanelDetector(model)` / `ArrowDetector(model)` works with any object that has `predict`.

Ported from Helix (HX) `src/rune_solver/pipeline.py`: `StageA`/`StageB` (:147-181) and `Pipeline.execute` (:45-67). Kept:
the best Stage A box, the crop, Stage B, the sort by x1 and an explicit `torchvision.ops.nms` after `predict`. Changed:
`conf=CONF` goes to `predict` and NMS runs at `NMS_IOU` (the spec values, not HX's 0.25); no `print`, debug overlay,
sleep or burst; the weights are the tracked ones in `assets/models`, named by repo-relative `WEIGHTS_A` / `WEIGHTS_B`.
"""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import PANEL_ARROWS, Arrow, ArrowBox, PanelRead, order_left_to_right

CONF = 0.25  # specC:L43
NMS_IOU = 0.5  # specC:L43; yolo26 is NMS-free, so torchvision.ops.nms is applied after predict
_REPO_ROOT = Path(__file__).resolve().parents[2]  # src/rune_solver/detector.py -> repo root
WEIGHTS_A = Path("assets/models/stage_a_panel.pt")  # repo-relative (plan R4); `_load` resolves it from the package's
WEIGHTS_B = Path("assets/models/stage_b_arrows.pt")  # location, so `load()` works from any working directory
_DEVICE = "cpu"  # fixed, like HX: a different device= on a later call makes ultralytics rebuild the model
_ARROW_IDS = frozenset(int(a) for a in Arrow)


class ReadError(StrEnum):
    NO_PANEL = "no_panel"
    WRONG_COUNT = "wrong_count"
    MODEL = "model"


@dataclass(frozen=True)
class ReadFailure:
    error: ReadError
    detail: str
    panel_xyxy: tuple[int, int, int, int] | None
    boxes: tuple[ArrowBox, ...]


class _Model(Protocol):
    """What the detectors need from a loaded model: an ultralytics `YOLO`, or a fake in the tests."""

    def predict(self, source: np.ndarray, **kwargs: Any) -> Sequence[Any]: ...


# One detection: (x1, y1, x2, y2), confidence, class id. Ultralytics gives the class id as a float (4.0).
_Detection = tuple[tuple[float, float, float, float], float, float]


def _load(weights: Path) -> Result[_Model, str]:
    """Load the model at `weights`; a relative path is relative to the repo root, whatever the working directory."""
    path = _REPO_ROOT / weights  # an absolute `weights` wins over the root
    if not path.is_file():
        return Failure(f"weights not found: {path}")
    # On Windows the first `import ultralytics` replaces cv2.imread process-wide (ultralytics 8.4.90
    # utils/__init__.py:1506) with a version that gives a grayscale read a third axis (utils/patches.py:50), which breaks
    # every later 2-D read in the process. OpenCV's own is put back. The detectors pass arrays to `predict`, and
    # ultralytics' own file loaders import its `imread` by name (data/loaders.py:23), so neither uses cv2.imread.
    # The same import runs cv2.setNumThreads(0) (utils/__init__.py:144), which would leave OpenCV on one thread for the
    # whole process, so the thread count is put back too.
    imread = cv2.imread
    threads = cv2.getNumThreads()
    try:
        from ultralytics import YOLO

        return Success(YOLO(str(path)))
    except Exception as exc:  # a corrupt file or a missing library: whatever ultralytics raises, it is a Failure
        return Failure(f"cannot load {path}: {type(exc).__name__}: {exc}")
    finally:
        cv2.imread = imread
        cv2.setNumThreads(threads)


def _detect(model: _Model, image_bgr: np.ndarray) -> Result[list[_Detection], str]:
    """`model.predict` on a BGR image, then class-agnostic NMS at NMS_IOU, strongest detection first.

    This is the one place an exception from the model or torch is caught (plan hard rule 3); nothing after it is.

    Library behaviour this relies on, read in the installed ultralytics 8.4.90 / torchvision 0.27.1 under
    `.venv/Lib/site-packages/` and checked by a throwaway run on `stage_a_00368.png` (plan hard rule 11):
    (a) Channel order. A numpy array goes in as BGR, with no conversion by the caller. loaders.py:529 says "NumPy color
        inputs are returned as-is (no channel-order conversion is applied)", then engine/predictor.py:167-168 does
        `if im.shape[-1] == 3: im = im[..., ::-1]  # BGR to RGB` on every non-tensor input. bettercam frames are BGR
        (src/vision/camera.py:122, output_color="BGR"), so they are passed as they are. Run: the BGR array scored the
        same as reading the file (0.9429 0.9344 0.9196 0.6023 0.3745); the RGB-swapped array gave 4 boxes, 0.9477 ...
    (b) What comes back. `results[0].boxes.xyxy`, `.conf` and `.cls` are the slices [:, :4], [:, -2] and [:, -1] of
        `Boxes.data` (engine/results.py:953, :969, :985), built from `pred[:, :6]` (models/yolo/detect/predict.py:121-122):
        torch.Tensor, float32, on the CPU, shapes (n, 4), (n,) and (n,). The class id is a float (4.0), so it is
        converted with int(). xyxy is in the pixels of the image passed in (scale_boxes, predict.py:121). Run:
        (5, 4), (5,), (5,), all torch.float32 on cpu.
    (c) `iou=` does nothing for yolo26. DetectionPredictor.postprocess passes `end2end=getattr(self.model, "end2end",
        False)` (predict.py:62) to non_max_suppression, which for an end2end model keeps `pred[:, 4] > conf_thres` and
        `[:max_det]` and returns (utils/nms.py:66-67): `iou_thres` and `agnostic` are never read, with no warning.
        Run: `model.end2end` is True and iou=0.01, 0.5 and 0.99 all return the same 5 boxes. So NMS is applied here, with
        torchvision.ops.nms (torchvision/ops/boxes.py:20-44: drops a box whose IoU with a higher-scoring kept box is
        greater than the threshold; returns the kept indices, highest score first). It is `nms`, not `batched_nms`,
        because the two duplicate boxes on one arrow can disagree on class (HX docs/reference/grounding/ultralytics.md
        N3a); real arrows never overlap, so a cross-class suppression cannot remove a real one (N4).
    `conf=CONF` goes to `predict`; the box is kept when its score is strictly above it (utils/nms.py:67).
    """
    try:
        import torch
        from torchvision.ops import nms

        found = model.predict(image_bgr, conf=CONF, device=_DEVICE, verbose=False)[0].boxes
        xyxy, conf, cls = (torch.as_tensor(t) for t in (found.xyxy, found.conf, found.cls))
        keep = nms(xyxy, conf, NMS_IOU)
        rows = list(zip(xyxy[keep].tolist(), conf[keep].tolist(), cls[keep].tolist()))
    except Exception as exc:
        return Failure(f"{type(exc).__name__}: {exc}")
    return Success([((x1, y1, x2, y2), c, k) for (x1, y1, x2, y2), c, k in rows])


def _arrow_for(class_id: float) -> Arrow | None:
    """The Arrow for a model class id, or None when it is not one of the five Stage B classes."""
    i = int(class_id)
    return Arrow(i) if i == class_id and i in _ARROW_IDS else None


class PanelDetector:
    """Stage A: finds the rune panel on a full frame."""

    def __init__(self, model: _Model) -> None:
        self._model = model

    @classmethod
    def load(cls, weights: Path = WEIGHTS_A) -> Result["PanelDetector", str]:
        return _load(weights).map(cls)

    def find(self, frame_bgr: np.ndarray) -> Result[tuple[int, int, int, int] | None, str]:
        """The strongest panel box as integer pixels (x1, y1, x2, y2) clamped to the frame, or None when Stage A
        sees no panel or the clamped box has no width or height."""
        detected = _detect(self._model, frame_bgr)
        if not is_successful(detected):
            return Failure(detected.failure())
        detections = detected.unwrap()
        if not detections:
            return Success(None)
        (x1, y1, x2, y2), _, _ = max(detections, key=lambda d: d[1])
        height, width = frame_bgr.shape[:2]
        left, right = (min(max(int(v), 0), width) for v in (x1, x2))
        top, bottom = (min(max(int(v), 0), height) for v in (y1, y2))
        if right <= left or bottom <= top:
            return Success(None)
        return Success((left, top, right, bottom))


class ArrowDetector:
    """Stage B: finds the arrows on a panel crop."""

    def __init__(self, model: _Model) -> None:
        self._model = model

    @classmethod
    def load(cls, weights: Path = WEIGHTS_B) -> Result["ArrowDetector", str]:
        return _load(weights).map(cls)

    def boxes(self, crop_bgr: np.ndarray) -> Result[tuple[ArrowBox, ...], str]:
        """Every arrow box left to right, in crop pixels. A class that is not 0-4 is a Failure. The count is not
        checked here: see `read_crop`."""
        detected = _detect(self._model, crop_bgr)
        if not is_successful(detected):
            return Failure(detected.failure())
        found: list[ArrowBox] = []
        for xyxy, conf, class_id in detected.unwrap():
            arrow = _arrow_for(class_id)
            if arrow is None:
                return Failure(f"Stage B returned class {class_id:g}, which is not an arrow class (0-{max(_ARROW_IDS)})")
            found.append(ArrowBox(cls=arrow, conf=conf, xyxy=xyxy))
        return Success(order_left_to_right(found))


def read_crop(crop_bgr: np.ndarray, b: ArrowDetector) -> Result[tuple[ArrowBox, ...], ReadFailure]:
    """The four arrows of a Stage B panel crop, left to right. Used on the answer-key crops, where there is no Stage A."""
    detected = b.boxes(crop_bgr)
    if not is_successful(detected):
        return Failure(ReadFailure(ReadError.MODEL, f"Stage B: {detected.failure()}", None, ()))
    boxes = detected.unwrap()
    if len(boxes) != PANEL_ARROWS:
        detail = f"Stage B found {len(boxes)} arrows, expected {PANEL_ARROWS}"
        return Failure(ReadFailure(ReadError.WRONG_COUNT, detail, None, boxes))
    return Success(boxes)


def read_panel(frame_bgr: np.ndarray, t_ns: int, a: PanelDetector, b: ArrowDetector,
               on_panel: Callable[[tuple[int, int, int, int]], None] | None = None) -> Result[PanelRead, ReadFailure]:
    """Stage A on the frame, then Stage B on the panel it found. `t_ns` is stored in the read as given. A failure
    after the panel was found carries its box in `panel_xyxy`. `on_panel` gets that box between the two stages, so
    before Stage B's time has passed and whatever Stage B then says (DES-B5a 2.4)."""
    found = a.find(frame_bgr)
    if not is_successful(found):
        return Failure(ReadFailure(ReadError.MODEL, f"Stage A: {found.failure()}", None, ()))
    panel = found.unwrap()
    if panel is None:
        detail = f"Stage A found no panel above confidence {CONF} that has an area inside the frame"
        return Failure(ReadFailure(ReadError.NO_PANEL, detail, None, ()))
    if on_panel is not None:
        on_panel(panel)
    x1, y1, x2, y2 = panel
    arrows = read_crop(frame_bgr[y1:y2, x1:x2], b)
    if not is_successful(arrows):
        return Failure(replace(arrows.failure(), panel_xyxy=panel))
    return Success(PanelRead(panel_xyxy=panel, arrows=arrows.unwrap(), t_ns=t_ns))
