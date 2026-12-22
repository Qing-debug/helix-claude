"""The two-stage panel and arrow detector (plan task C5, contract R4).

Tests 1-4 load the real models (`slow`) and read the five panel crops in `tests/fixtures/runes/panels/`
(`expected.json` maps each file to its answer-key classes left to right). Test 5 injects a fake model, so it needs no
weights: `load` is the only place ultralytics is touched. Test 6 checks the old HX stubs are gone.

`cv2.imread` takes `str(path)` here: `import ultralytics` replaces it on Windows with a version that calls
`.endswith` on its argument (ultralytics/utils/patches.py), which a `Path` does not have. `load` puts OpenCV's back
(test 1_f), but the `str` keeps these reads safe whatever imported ultralytics first.
"""

import ast
import json
import subprocess
import sys
import types
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful

import src.rune_solver.detector as detector
from src.rune_solver.arrows import PANEL_ARROWS, Arrow
from src.rune_solver.detector import (
    CONF,
    NMS_IOU,
    WEIGHTS_A,
    WEIGHTS_B,
    ArrowDetector,
    PanelDetector,
    ReadError,
    ReadFailure,
    read_crop,
    read_panel,
)

REPO = Path(__file__).resolve().parents[2]
PANELS = REPO / "tests" / "fixtures" / "runes" / "panels"
EXPECTED = json.loads((PANELS / "expected.json").read_text(encoding="utf-8"))

STATIC = ("stage_a_00121.png", "stage_a_00277.png", "stage_a_01621.png")  # 4 boxes, no spinning arrow
SPINNING = "stage_a_00283.png"  # 4 boxes, two of them spinning
TWO_BOX = "stage_a_00371.png"  # the answer key has only 2 boxes
FRAME_W, FRAME_H = 1366, 768
FILL = 20  # the synthetic frame's dark grey
PASTE_AT = (480, 200)


def _crop(name: str) -> np.ndarray:
    image = cv2.imread(str(PANELS / name), cv2.IMREAD_COLOR)
    assert image is not None, f"cannot read {PANELS / name}"
    return image


def _frame_with(crop: np.ndarray | None) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """A dark 1366 x 768 BGR frame with `crop` pasted at PASTE_AT, and the pasted rectangle (x1, y1, x2, y2)."""
    frame = np.full((FRAME_H, FRAME_W, 3), FILL, np.uint8)
    x0, y0 = PASTE_AT
    if crop is None:
        return frame, (0, 0, 0, 0)
    h, w = crop.shape[:2]
    frame[y0:y0 + h, x0:x0 + w] = crop
    return frame, (x0, y0, x0 + w, y0 + h)


def _iou(p: tuple[int, int, int, int], q: tuple[int, int, int, int]) -> float:
    ix = max(0, min(p[2], q[2]) - max(p[0], q[0]))
    iy = max(0, min(p[3], q[3]) - max(p[1], q[1]))
    inter = ix * iy
    union = (p[2] - p[0]) * (p[3] - p[1]) + (q[2] - q[0]) * (q[3] - q[1]) - inter
    return inter / union


@pytest.fixture(scope="module")
def panel_detector() -> PanelDetector:
    loaded = PanelDetector.load()
    assert is_successful(loaded), loaded
    return loaded.unwrap()


@pytest.fixture(scope="module")
def arrow_detector() -> ArrowDetector:
    loaded = ArrowDetector.load()
    assert is_successful(loaded), loaded
    return loaded.unwrap()


# ---------------------------------------------------------------- 1. loading


@pytest.mark.slow
def test_1_both_detectors_load_from_the_repo_weights(panel_detector, arrow_detector):
    assert (REPO / WEIGHTS_A).is_file() and (REPO / WEIGHTS_B).is_file()
    assert isinstance(panel_detector, PanelDetector)
    assert isinstance(arrow_detector, ArrowDetector)


def test_1_a_missing_weights_path_is_a_failure_naming_the_path(tmp_path):
    missing = tmp_path / "no_such_model.pt"
    for loader in (PanelDetector.load, ArrowDetector.load):
        result = loader(missing)
        assert not is_successful(result)
        assert str(missing) in result.failure()


def test_1_c_the_default_weights_are_repo_relative_paths():
    # Plan R4 (spec text): relative to the repo root, not absolute and not tied to where this checkout lives.
    assert WEIGHTS_A == Path("assets/models/stage_a_panel.pt")
    assert WEIGHTS_B == Path("assets/models/stage_b_arrows.pt")


def test_1_d_a_relative_weights_path_is_resolved_from_the_repo_root_not_the_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    relative = Path("assets") / "models" / "no_such_model.pt"
    for loader in (PanelDetector.load, ArrowDetector.load):
        result = loader(relative)
        assert not is_successful(result)
        assert str(REPO / relative) in result.failure()


@pytest.mark.slow
def test_1_e_the_default_load_works_from_any_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert is_successful(PanelDetector.load())
    assert is_successful(ArrowDetector.load())


@pytest.mark.slow
def test_1_b_a_file_that_is_not_a_model_is_a_failure_not_an_exception(tmp_path):
    bad = tmp_path / "not_a_model.pt"
    bad.write_text("this is not a torch checkpoint", encoding="utf-8")
    for loader in (PanelDetector.load, ArrowDetector.load):
        result = loader(bad)
        assert not is_successful(result)
        assert str(bad) in result.failure()


@pytest.mark.slow
def test_1_f_loading_a_detector_leaves_cv2_imread_as_opencv_has_it(panel_detector, arrow_detector):
    # `import ultralytics` swaps cv2.imread for its own on Windows (ultralytics/utils/__init__.py:1506), which gives a
    # grayscale read a third axis (utils/patches.py:50). `load` puts OpenCV's back, so a later 2-D read stays 2-D.
    gray = REPO / "assets" / "brds" / "left_bot_grayscale.png"
    image = cv2.imread(str(gray), cv2.IMREAD_GRAYSCALE)
    assert image is not None
    assert image.shape == (15, 15)


def test_1_g_loading_a_detector_leaves_the_opencv_thread_count_as_it_was(tmp_path):
    # `import ultralytics` runs cv2.setNumThreads(0) (utils/__init__.py:144), which drops OpenCV to one thread for the
    # whole process. A stand-in module does that when `YOLO` is fetched, so the check needs no weights and holds
    # whether or not ultralytics was imported earlier in the run.
    class _FakeUltralytics(types.ModuleType):
        def __getattr__(self, name: str) -> Any:
            if name != "YOLO":
                raise AttributeError(name)
            cv2.setNumThreads(0)
            return lambda path: SimpleNamespace(predict=lambda source, **kwargs: [])

    weights = tmp_path / "model.pt"
    weights.write_bytes(b"")
    before = cv2.getNumThreads()
    cv2.setNumThreads(2)
    expected = cv2.getNumThreads()
    saved = sys.modules.get("ultralytics")
    sys.modules["ultralytics"] = _FakeUltralytics("ultralytics")
    try:
        result = PanelDetector.load(weights)
        after = cv2.getNumThreads()
    finally:
        if saved is None:
            del sys.modules["ultralytics"]
        else:
            sys.modules["ultralytics"] = saved
        cv2.setNumThreads(before)
    assert is_successful(result), result
    assert after == expected


# ---------------------------------------------------------------- 2. static panels


@pytest.mark.slow
@pytest.mark.parametrize("name", STATIC)
def test_2_read_crop_gives_the_four_expected_classes_in_order(arrow_detector, name):
    assert Arrow.SPINNING not in EXPECTED[name] and len(EXPECTED[name]) == PANEL_ARROWS
    result = read_crop(_crop(name), arrow_detector)
    assert is_successful(result), result
    boxes = result.unwrap()
    assert [int(b.cls) for b in boxes] == EXPECTED[name]
    assert all(isinstance(b.cls, Arrow) for b in boxes)
    assert all(b.conf >= CONF for b in boxes)
    xs = [b.xyxy[0] for b in boxes]
    assert xs == sorted(xs)


# ---------------------------------------------------------------- 3. spinning panel and the wrong count


@pytest.mark.slow
def test_3_a_spinning_panel_reads_four_boxes_with_a_spinning_one(arrow_detector):
    result = read_crop(_crop(SPINNING), arrow_detector)
    assert is_successful(result), result
    boxes = result.unwrap()
    assert len(boxes) == PANEL_ARROWS
    assert any(b.cls is Arrow.SPINNING for b in boxes)
    assert [int(b.cls) for b in boxes] == EXPECTED[SPINNING]


@pytest.mark.slow
def test_3_b_a_two_box_panel_is_wrong_count_and_carries_the_two_boxes(arrow_detector):
    assert len(EXPECTED[TWO_BOX]) == 2
    result = read_crop(_crop(TWO_BOX), arrow_detector)
    assert not is_successful(result)
    failure = result.failure()
    assert isinstance(failure, ReadFailure)
    assert failure.error is ReadError.WRONG_COUNT
    assert failure.panel_xyxy is None
    assert [int(b.cls) for b in failure.boxes] == EXPECTED[TWO_BOX]
    assert "2" in failure.detail


# ---------------------------------------------------------------- 4. read_panel on a synthetic frame


@pytest.mark.slow
def test_4_a_dark_frame_with_no_panel_is_no_panel(panel_detector, arrow_detector):
    frame, _ = _frame_with(None)
    result = read_panel(frame, 123, panel_detector, arrow_detector)
    assert not is_successful(result)
    failure = result.failure()
    assert failure.error is ReadError.NO_PANEL
    assert failure.panel_xyxy is None and failure.boxes == ()


@pytest.mark.slow
@pytest.mark.parametrize("name", STATIC + (SPINNING,))
def test_4_b_a_crop_pasted_on_a_dark_frame_is_found_and_read(panel_detector, arrow_detector, name):
    frame, pasted = _frame_with(_crop(name))
    result = read_panel(frame, 987654321, panel_detector, arrow_detector)
    assert is_successful(result), result
    read = result.unwrap()
    assert _iou(read.panel_xyxy, pasted) >= 0.5
    assert [int(b.cls) for b in read.arrows] == EXPECTED[name]
    assert read.t_ns == 987654321


@pytest.mark.slow
def test_4_c_a_two_box_panel_on_a_frame_is_wrong_count_with_the_panel_box(panel_detector, arrow_detector):
    frame, pasted = _frame_with(_crop(TWO_BOX))
    result = read_panel(frame, 1, panel_detector, arrow_detector)
    assert not is_successful(result)
    failure = result.failure()
    assert failure.error is ReadError.WRONG_COUNT
    assert failure.panel_xyxy is not None and _iou(failure.panel_xyxy, pasted) >= 0.5
    assert len(failure.boxes) == 2


# ---------------------------------------------------------------- 5. fake model, no weights


class FakeModel:
    """Stands in for a loaded YOLO: records every predict call and returns canned (x1, y1, x2, y2, conf, cls) rows."""

    def __init__(self, rows=(), error: Exception | None = None):
        self.rows = [tuple(r) for r in rows]
        self.error = error
        self.calls: list[tuple[np.ndarray, dict]] = []

    def predict(self, source, **kwargs):
        self.calls.append((source, kwargs))
        if self.error is not None:
            raise self.error
        a = np.array(self.rows, dtype=np.float32).reshape(-1, 6)
        boxes = SimpleNamespace(xyxy=a[:, :4], conf=a[:, 4], cls=a[:, 5])
        return [SimpleNamespace(boxes=boxes)]


def _arrow_row(i: int, cls: Arrow, conf: float = 0.9) -> tuple:
    """Arrow `i` of a panel: 80 x 80 boxes 100 px apart, so no two arrows touch."""
    return (100.0 * i, 0.0, 100.0 * i + 80.0, 80.0, conf, float(cls))


FOUR = (Arrow.LEFT, Arrow.UP, Arrow.RIGHT, Arrow.DOWN)
CROP = np.zeros((90, 400, 3), np.uint8)


def _four_rows() -> list[tuple]:
    return [_arrow_row(i, cls) for i, cls in enumerate(FOUR)]


def test_5_five_overlapping_boxes_reduce_to_four_after_nms_at_half():
    assert NMS_IOU == 0.5
    twin = (101.0, 1.0, 181.0, 81.0, 0.4, float(Arrow.UP))  # IoU 0.95 with arrow 1, weaker
    model = FakeModel([twin, *_four_rows()])
    result = ArrowDetector(model).boxes(CROP)
    assert is_successful(result), result
    boxes = result.unwrap()
    assert len(boxes) == 4
    assert [b.cls for b in boxes] == list(FOUR)
    assert boxes[1].conf == pytest.approx(0.9) and boxes[1].xyxy[0] == 100.0  # the stronger twin survived


def test_5_a_nms_ignores_class_so_a_twin_that_disagrees_is_removed():
    twin = (101.0, 1.0, 181.0, 81.0, 0.46, float(Arrow.SPINNING))
    rows = [_arrow_row(i, cls, conf=0.62 if i == 1 else 0.9) for i, cls in enumerate(FOUR)]
    result = ArrowDetector(FakeModel([*rows, twin])).boxes(CROP)
    assert is_successful(result), result
    assert [b.cls for b in result.unwrap()] == list(FOUR)


def test_5_b_the_nms_threshold_is_half_not_a_quarter():
    # Two boxes 100 wide and 10 tall: 57 px of overlap is IoU 0.40 (kept), 75 px is IoU 0.60 (the weaker one goes).
    def pair(overlap_px: float):
        return [(0.0, 0.0, 100.0, 10.0, 0.9, float(Arrow.UP)),
                (100.0 - overlap_px, 0.0, 200.0 - overlap_px, 10.0, 0.8, float(Arrow.DOWN))]

    kept = ArrowDetector(FakeModel(pair(57.0))).boxes(CROP).unwrap()
    dropped = ArrowDetector(FakeModel(pair(75.0))).boxes(CROP).unwrap()
    assert [b.cls for b in kept] == [Arrow.UP, Arrow.DOWN]
    assert [b.cls for b in dropped] == [Arrow.UP]


def test_5_c_boxes_come_back_left_to_right_whatever_order_the_model_gives():
    rows = _four_rows()
    shuffled = [rows[2], rows[0], rows[3], rows[1]]
    result = ArrowDetector(FakeModel(shuffled)).boxes(CROP)
    assert [b.cls for b in result.unwrap()] == list(FOUR)
    assert [b.xyxy[0] for b in result.unwrap()] == [0.0, 100.0, 200.0, 300.0]


def test_5_d_predict_gets_the_bgr_array_as_is_with_conf_and_cpu_and_no_iou():
    model = FakeModel(_four_rows())
    ArrowDetector(model).boxes(CROP)
    source, kwargs = model.calls[0]
    assert source is CROP  # no colour conversion: ultralytics reads a numpy array as BGR
    assert kwargs["conf"] == CONF and kwargs["device"] == "cpu"
    assert "iou" not in kwargs  # ignored by yolo26, so passing it would only look as if it did something


def test_5_e_a_predict_that_raises_is_a_model_failure():
    model = FakeModel(error=RuntimeError("boom"))
    assert "boom" in ArrowDetector(model).boxes(CROP).failure()
    assert "boom" in PanelDetector(model).find(np.zeros((90, 400, 3), np.uint8)).failure()
    result = read_crop(CROP, ArrowDetector(model))
    assert not is_successful(result)
    failure = result.failure()
    assert failure.error is ReadError.MODEL and "boom" in failure.detail
    assert failure.boxes == () and failure.panel_xyxy is None


def test_5_f_a_class_outside_the_five_is_a_model_failure():
    for bad in (5.0, -1.0, 2.5):
        rows = [*_four_rows()[:3], (300.0, 0.0, 380.0, 80.0, 0.9, bad)]
        result = read_crop(CROP, ArrowDetector(FakeModel(rows)))
        assert not is_successful(result)
        failure = result.failure()
        assert failure.error is ReadError.MODEL and "class" in failure.detail


@pytest.mark.parametrize("count", [0, 1, 3, 5])
def test_5_g_read_crop_with_other_than_four_boxes_is_wrong_count(count):
    rows = [_arrow_row(i, Arrow.UP) for i in range(count)]
    result = read_crop(CROP, ArrowDetector(FakeModel(rows)))
    assert not is_successful(result)
    failure = result.failure()
    assert failure.error is ReadError.WRONG_COUNT
    assert str(count) in failure.detail
    assert len(failure.boxes) == count


def test_5_h_read_crop_with_four_boxes_is_the_four_arrow_boxes():
    result = read_crop(CROP, ArrowDetector(FakeModel(_four_rows())))
    assert is_successful(result)
    assert [b.cls for b in result.unwrap()] == list(FOUR)


def test_5_o_conf_and_nms_iou_are_read_from_the_module_at_call_time(monkeypatch):
    # C6 sweeps threshold combinations by setting these two names on the module, so nothing may copy them at import.
    model = FakeModel(_four_rows())
    monkeypatch.setattr(detector, "CONF", 0.4)
    ArrowDetector(model).boxes(CROP)
    assert model.calls[0][1]["conf"] == 0.4

    overlapping = [(0.0, 0.0, 100.0, 10.0, 0.9, float(Arrow.UP)), (25.0, 0.0, 125.0, 10.0, 0.8, float(Arrow.DOWN))]  # IoU 0.6
    assert len(ArrowDetector(FakeModel(overlapping)).boxes(CROP).unwrap()) == 1
    monkeypatch.setattr(detector, "NMS_IOU", 0.7)
    assert len(ArrowDetector(FakeModel(overlapping)).boxes(CROP).unwrap()) == 2


def _frame() -> np.ndarray:
    return np.random.default_rng(0).integers(0, 256, (FRAME_H, FRAME_W, 3), dtype=np.uint8)


def _panel_row(x1: float, y1: float, x2: float, y2: float, conf: float = 0.97) -> tuple:
    return (x1, y1, x2, y2, conf, 0.0)


def test_read_panel_tells_the_box_between_the_two_stages():
    """`on_panel` gets Stage A's box before Stage B runs, whatever Stage B then says; with no panel it isn't called."""
    events: list = []

    class Loud(FakeModel):
        def predict(self, source, **kwargs):
            events.append("model")
            return super().predict(source, **kwargs)

    found = PanelDetector(Loud([_panel_row(100.7, 50.2, 500.9, 150.8)]))
    for rows in (_four_rows(), _four_rows()[:3]):  # a good read, and a wrong count
        events.clear()
        read_panel(_frame(), 7, found, ArrowDetector(Loud(rows)), events.append)
        assert events == ["model", (100, 50, 500, 150), "model"]
        assert all(type(v) is int for v in events[1])
    events.clear()
    read_panel(_frame(), 7, PanelDetector(Loud([])), ArrowDetector(Loud([])), events.append)
    assert events == ["model"]


def test_5_i_read_panel_crops_the_stage_a_box_and_returns_the_panel_read():
    frame = _frame()
    stage_b = FakeModel(_four_rows())
    result = read_panel(frame, 42, PanelDetector(FakeModel([_panel_row(100.7, 50.2, 500.9, 150.8)])),
                        ArrowDetector(stage_b))
    assert is_successful(result), result
    read = result.unwrap()
    assert read.panel_xyxy == (100, 50, 500, 150)
    assert read.t_ns == 42
    assert [b.cls for b in read.arrows] == list(FOUR)
    assert np.array_equal(stage_b.calls[0][0], frame[50:150, 100:500])


def test_5_j_the_best_stage_a_box_wins():
    rows = [_panel_row(10, 10, 110, 110, conf=0.4), _panel_row(600, 300, 900, 400, conf=0.9),
            _panel_row(11, 11, 111, 111, conf=0.3)]
    found = PanelDetector(FakeModel(rows)).find(_frame())
    assert is_successful(found) and found.unwrap() == (600, 300, 900, 400)


def test_5_j_a_the_best_stage_a_box_is_picked_by_confidence_not_by_class_id_or_position():
    # NMS hands the boxes back strongest first, and the shipped Stage A has one class, so a pick keyed on anything else
    # (class id, x1) or taking the last box would still look right if the ids and positions agreed with the scores.
    # Here the strongest box has the lowest class id and the smallest x1, and it is neither first nor last in the input.
    best = (100.0, 100.0, 300.0, 200.0, 0.9, 0.0)
    middle = (600.0, 300.0, 900.0, 400.0, 0.5, 1.0)
    weakest = (950.0, 500.0, 1100.0, 600.0, 0.3, 2.0)
    found = PanelDetector(FakeModel([middle, best, weakest])).find(_frame())
    assert is_successful(found) and found.unwrap() == (100, 100, 300, 200)


def test_5_k_a_stage_a_box_is_clamped_to_the_frame():
    result = read_panel(_frame(), 0, PanelDetector(FakeModel([_panel_row(-20.0, -5.0, 1400.0, 800.0)])),
                        ArrowDetector(FakeModel(_four_rows())))
    assert is_successful(result), result
    assert result.unwrap().panel_xyxy == (0, 0, FRAME_W, FRAME_H)


@pytest.mark.parametrize("box", [
    (1400.0, 100.0, 1500.0, 200.0),  # right of the frame
    (100.0, 900.0, 200.0, 950.0),  # below it
    (-50.0, 100.0, -1.0, 200.0),  # left of it
    (300.2, 100.0, 300.9, 200.0),  # under one pixel wide: zero width once truncated
])
def test_5_l_no_stage_a_box_or_one_with_no_area_after_clamping_is_no_panel(box):
    stage_b = FakeModel(_four_rows())
    for rows in ([_panel_row(*box)], []):
        result = read_panel(_frame(), 0, PanelDetector(FakeModel(rows)), ArrowDetector(stage_b))
        assert not is_successful(result)
        failure = result.failure()
        assert failure.error is ReadError.NO_PANEL
        assert failure.panel_xyxy is None and failure.boxes == ()
    assert stage_b.calls == []  # Stage B never runs without a panel


def test_5_m_read_panel_failures_after_a_panel_is_found_carry_its_box():
    stage_a = PanelDetector(FakeModel([_panel_row(100.0, 50.0, 500.0, 150.0)]))
    three = read_panel(_frame(), 0, stage_a, ArrowDetector(FakeModel(_four_rows()[:3])))
    assert not is_successful(three)
    failure = three.failure()
    assert failure.error is ReadError.WRONG_COUNT
    assert failure.panel_xyxy == (100, 50, 500, 150) and len(failure.boxes) == 3

    broken_b = read_panel(_frame(), 0, stage_a, ArrowDetector(FakeModel(error=RuntimeError("b is down"))))
    failure = broken_b.failure()
    assert failure.error is ReadError.MODEL and "b is down" in failure.detail
    assert failure.panel_xyxy == (100, 50, 500, 150)


def test_5_n_a_stage_a_model_error_is_a_model_failure_and_stage_b_does_not_run():
    stage_b = FakeModel(_four_rows())
    result = read_panel(_frame(), 0, PanelDetector(FakeModel(error=RuntimeError("a is down"))), ArrowDetector(stage_b))
    assert not is_successful(result)
    failure = result.failure()
    assert failure.error is ReadError.MODEL and "a is down" in failure.detail
    assert failure.panel_xyxy is None
    assert stage_b.calls == []


# ---------------------------------------------------------------- 6. the HX stubs are gone


def _imported_names(path: Path) -> Iterator[str]:
    """Every absolute dotted name `path` imports (relative imports resolved), `from m import n` giving m and m.n."""
    package = list(path.relative_to(REPO).with_suffix("").parts)[:-1]
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"), filename=str(path))):
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - (node.level - 1)] if node.level else []
            module = ".".join(base + ([node.module] if node.module else []))
            yield module
            for alias in node.names:
                yield f"{module}.{alias.name}"


def test_6_pipeline_and_models_no_longer_exist_and_nothing_in_src_imports_them():
    package = REPO / "src" / "rune_solver"
    assert not (package / "pipeline.py").exists()
    assert not (package / "models.py").exists()
    gone = {"src.rune_solver.pipeline", "src.rune_solver.models"}
    for path in sorted((REPO / "src").rglob("*.py")):
        offending = gone.intersection(_imported_names(path))
        assert not offending, f"{path.relative_to(REPO)} imports {sorted(offending)}"


@pytest.mark.slow
def test_7_importing_the_detector_never_imports_ultralytics_torch_or_src_vision():
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "import src.rune_solver.detector\n"
        "print([m for m in ('ultralytics', 'torch', 'torchvision', 'src.vision') if m in sys.modules])\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
