"""eval_static (plan task C6) against the merged detector module `src.rune_solver.detector` (plan task C5).

The tool runs on the real module: `read_panel`, `read_crop`, `_detect` with torchvision's NMS, `CONF` and `NMS_IOU`.
Only the two YOLO models are replaced, because a test that loads `assets/models/*.pt` is slow and the synthetic images
here are noise a real model would not read. `ScriptedModel` plays a loaded YOLO (the detectors take any object with
`predict`): it reads the case id and the kind of image (crop or frame) from pixel (0, 0), returns that case's scripted
boxes whose score is above the `conf` it was called with (as ultralytics does), and the real detector code does the
rest. `PanelDetector.load` / `ArrowDetector.load` are patched to hand out such models.

Where a stand-in is still used, and why:
- `test_missing_detector_module_exits_2_with_a_message` puts `None` under the module's name in `sys.modules`: the module
  is merged now, so the only way to see the tool's "cannot import" exit is to make the import fail.
- the weights-not-found tests patch `detector._REPO_ROOT` to an empty folder and use the real `load` code, which stops
  before ultralytics is imported.
- `test_the_real_weights_...` (slow) loads the real weights and goes through the real `load`.
"""

import ast
import csv
import inspect
import json
import shutil
import sys
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success

import src.rune_solver.detector as detector
import src.rune_solver.harness.eval_static as eval_static
from src.rune_solver.arrows import Arrow
from src.rune_solver.harness.eval_static import (
    CONFS,
    DETECTOR_MODULE,
    DETECTOR_NAMES,
    NMS_IOUS,
    SHIPPED,
    load_detector,
    module_thresholds,
    run,
    to_read,
)

REPO = Path(__file__).resolve().parents[2]
PANELS = REPO / "tests" / "fixtures" / "runes" / "panels"

STATIC = [0, 1, 2, 3]  # up down left right
SPINNING = [0, 4, 2, 3]
RIGHT = tuple(Arrow(i) for i in STATIC)
CROP_KIND, FRAME_KIND = 0, 1  # pixel (0, 0) of every synthetic image: (case id, kind, 0)
PANEL_BOX = (0.0, 0.0, 128.0, 72.0, 0.97, 0.0)  # Stage A: the whole 128 x 72 synthetic frame is the panel


def _rows(classes, conf: float = 0.9) -> list[tuple]:
    """One scripted Stage B box per class: 80 x 80, 100 px apart (the arrows never touch)."""
    return [(100.0 * i, 0.0, 100.0 * i + 80.0, 80.0, conf, float(c)) for i, c in enumerate(classes)]


RIGHT_ROWS = _rows(RIGHT)
# score 0.7 is above conf 0.25 and 0.5. Its overlap with arrow 0 is IoU 0.43: NMS at 0.5 keeps it, NMS at 0.25 drops it.
TWIN = (32.0, 0.0, 112.0, 80.0, 0.7, float(Arrow.UP))
# a lone extra box, score 0.4: conf 0.25 keeps it (5 arrows), conf 0.5 does not
WEAK = (500.0, 0.0, 580.0, 80.0, 0.4, float(Arrow.UP))


class ScriptedModel:
    """Stands in for a loaded YOLO. `rows_for(case_id, kind)` gives the case's boxes (x1, y1, x2, y2, score, class)."""

    def __init__(self, rows_for):
        self.rows_for = rows_for
        self.calls: list[dict] = []

    def predict(self, source, **kwargs):
        self.calls.append(kwargs)
        rows = [r for r in self.rows_for(int(source[0, 0, 0]), int(source[0, 0, 1])) if r[4] > kwargs["conf"]]
        a = np.array(rows, dtype=np.float32).reshape(-1, 6)
        return [SimpleNamespace(boxes=SimpleNamespace(xyxy=a[:, :4], conf=a[:, 4], cls=a[:, 5]))]


def _image(shape: tuple[int, int], seed: int, tag: int, kind: int) -> np.ndarray:
    img = np.random.default_rng(seed).integers(0, 256, size=(*shape, 3), dtype=np.uint8)
    img[0, 0] = (tag, kind, 0)  # the scripted models read the case id and the kind from this pixel
    return img


def _write_png(path: Path, img: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), img)


def _write_panels_csv(data: Path, rows: list[dict]) -> None:
    data.mkdir(parents=True, exist_ok=True)
    with (data / "panels.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["panel_id", "image_path", "x1", "y1", "x2", "y2"])
        writer.writeheader()
        writer.writerows(rows)


def _write_label(path: Path, classes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(f"{c} {0.1 + 0.2 * i} 0.5 0.1 0.5\n" for i, c in enumerate(classes)), encoding="utf-8")


def _build(data: Path, cases: dict[int, list[int]], no_frame: tuple[int, ...] = (), train: int = 3) -> None:
    """A staged-looking data/runes: case id N has crop, label, frame and a panels.csv row. Synthetic images only."""
    rows = []
    for n, classes in cases.items():
        pid = f"stage_a_{n:05d}"
        _write_png(data / "stage_b" / "images" / "test" / f"{pid}.png", _image((10, 20), n, n, CROP_KIND))
        _write_label(data / "stage_b" / "labels" / "test" / f"{pid}.txt", classes)
        if n not in no_frame:
            _write_png(data / "frames" / f"f{n}.png", _image((72, 128), 1000 + n, n, FRAME_KIND))
            rows.append({"panel_id": pid, "image_path": f"frames/f{n}.png", "x1": 1, "y1": 2, "x2": 3, "y2": 4})
    for k in range(train):
        _write_png(data / "stage_a" / "images" / "train" / f"t{k}.png", _image((72, 128), 5000 + k, 200 + k, FRAME_KIND))
    _write_panels_csv(data, rows)


def _loads(model) -> classmethod:
    return classmethod(lambda cls, weights=None: Success(cls(model)))


def _install(monkeypatch, crop=lambda n: RIGHT_ROWS, frame=lambda n: RIGHT_ROWS, panel=lambda n: [PANEL_BOX]):
    """Patch the real detector classes' `load` to hand out scripted models, so nothing loads a weights file.
    `crop(n)` and `frame(n)` are the Stage B boxes for case n's crop image and for its frame's panel; `panel(n)` is
    Stage A's boxes on case n's frame. Returns (Stage A model, Stage B model)."""
    stage_a = ScriptedModel(lambda n, kind: panel(n))
    stage_b = ScriptedModel(lambda n, kind: crop(n) if kind == CROP_KIND else frame(n))
    monkeypatch.setattr(detector.PanelDetector, "load", _loads(stage_a))
    monkeypatch.setattr(detector.ArrowDetector, "load", _loads(stage_b))
    return stage_a, stage_b


def _go(tmp_path: Path, *extra: str) -> tuple[int, dict | None]:
    code = run(["--data", "data/runes", "--out", "out", *extra], repo_root=tmp_path)
    report = tmp_path / "out" / "report.json"
    return code, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None


def _thirty() -> dict[int, list[int]]:
    return {n: STATIC for n in range(1, 31)}


def test_all_static_correct_passes_and_counts_both_reads(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch)
    code, report = _go(tmp_path)
    assert code == 0
    assert report["static"]["total"] == 30 and report["static"]["frame_correct"] == 30
    assert report["static"]["crop_correct"] == 30
    assert report["target"]["pass"] is True
    case = report["cases"][0]
    assert case["expected"] == ["UP", "DOWN", "LEFT", "RIGHT"]
    assert case["crop"] == {"read": ["UP", "DOWN", "LEFT", "RIGHT"], "correct": True, "failure": None}
    out = capsys.readouterr().out
    assert "30/30 correct" in out and "PASS" in out
    assert (tmp_path / "out" / "summary.txt").read_text(encoding="utf-8").startswith("Static end-to-end")


def test_one_wrong_frame_read_of_thirty_fails_with_exit_1(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    wrong = (Arrow.UP, Arrow.UP, Arrow.LEFT, Arrow.RIGHT)
    _install(monkeypatch, frame=lambda n: _rows(wrong) if n == 7 else RIGHT_ROWS)
    code, report = _go(tmp_path)
    assert code == 1
    assert report["static"]["frame_correct"] == 29 and report["target"]["pass"] is False
    bad = [c for c in report["cases"] if not c["frame"]["correct"]]
    assert [c["id"] for c in bad] == ["stage_a_00007"]
    assert bad[0]["frame"]["read"] == ["UP", "UP", "LEFT", "RIGHT"]
    out = capsys.readouterr().out
    assert "29/30 correct" in out and "FAIL" in out and "stage_a_00007" in out


def test_crop_and_frame_reads_are_scored_separately(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty())
    wrong = (Arrow.DOWN, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT)
    _install(monkeypatch, crop=lambda n: _rows(wrong) if n == 3 else RIGHT_ROWS)
    code, report = _go(tmp_path)
    assert code == 0  # the target is judged on the frame read
    assert report["static"]["crop_correct"] == 29 and report["static"]["frame_correct"] == 30


def test_read_failures_count_as_incorrect_with_their_error_in_the_report(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())

    def crop(n):
        if n == 5:
            raise RuntimeError("boom")  # inside predict: the real _detect turns it into a model failure
        return RIGHT_ROWS

    _install(
        monkeypatch,
        crop=crop,
        frame=lambda n: RIGHT_ROWS[:3] if n == 4 else RIGHT_ROWS,  # 3 arrows
        panel=lambda n: [] if n == 8 else [PANEL_BOX],  # no panel
    )
    code, report = _go(tmp_path)
    assert code == 1
    by_id = {c["id"]: c for c in report["cases"]}
    wrong_count = by_id["stage_a_00004"]["frame"]
    assert wrong_count["read"] is None and wrong_count["correct"] is False
    assert wrong_count["failure"].startswith("wrong_count:") and "3 arrows" in wrong_count["failure"]
    assert by_id["stage_a_00008"]["frame"]["failure"].startswith("no_panel:")
    model = by_id["stage_a_00005"]["crop"]
    assert model["read"] is None and model["failure"].startswith("model:") and "boom" in model["failure"]
    assert report["static"]["frame_correct"] == 28 and report["static"]["crop_correct"] == 29
    assert "wrong_count:" in capsys.readouterr().out


def test_to_read_reports_the_real_failure_and_tolerates_a_plain_string_failure():
    real = detector.ReadFailure(detector.ReadError.NO_PANEL, "nothing found", None, ())
    assert to_read(Failure(real)).failure == "no_panel: nothing found"
    assert to_read(Failure("model is down")).failure == "model is down"
    assert to_read(Failure("model is down")).classes is None


def test_spinning_cases_never_change_pass_or_fail(tmp_path, monkeypatch):
    cases = {**_thirty(), 31: SPINNING, 32: SPINNING}
    _build(tmp_path / "data" / "runes", cases)
    # the spinning panels read wrong (a missing SPINNING): reported, but the target stays PASS
    _install(monkeypatch)
    code, report = _go(tmp_path)
    assert code == 0 and report["target"]["pass"] is True
    assert report["spinning"] == {"total": 2, "crop_correct": 0, "frame_correct": 0}
    assert report["static"]["total"] == 30
    # and spinning panels read right do not rescue a failing static set
    shutil.rmtree(tmp_path / "out")
    spin_rows = _rows((Arrow.UP, Arrow.SPINNING, Arrow.LEFT, Arrow.RIGHT))
    _install(
        monkeypatch,
        crop=lambda n: spin_rows if n > 30 else RIGHT_ROWS,
        frame=lambda n: spin_rows if n > 30 or n == 2 else RIGHT_ROWS,
    )
    code, report = _go(tmp_path)
    assert code == 1
    assert report["spinning"]["frame_correct"] == 2 and report["static"]["frame_correct"] == 29


def test_a_case_without_a_joined_frame_is_incorrect_and_not_clean(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty(), no_frame=(9,))
    _install(monkeypatch)
    code, report = _go(tmp_path)
    assert code == 1
    case = next(c for c in report["cases"] if c["id"] == "stage_a_00009")
    assert case["frame"]["correct"] is False and case["frame"]["failure"].startswith("no_frame")
    assert case["leakage"] is None and report["static"]["no_frame"] == 1
    assert report["static"]["clean_total"] == 29


def test_leakage_flags_a_byte_copy_and_a_resized_copy_but_not_unrelated_frames(tmp_path, monkeypatch):
    data = tmp_path / "data" / "runes"
    _build(data, {1: STATIC, 2: STATIC, 3: STATIC})
    train = data / "stage_a" / "images" / "train"
    shutil.copyfile(data / "frames" / "f1.png", train / "copy_of_1.png")
    resized = cv2.resize(cv2.imread(str(data / "frames" / "f2.png")), (256, 144), interpolation=cv2.INTER_AREA)
    _write_png(train / "resized_2.png", resized)
    _install(monkeypatch)
    code, report = _go(tmp_path)
    leak = {c["id"]: c["leakage"] for c in report["cases"]}
    assert leak["stage_a_00001"]["byte_identical"] and leak["stage_a_00001"]["leaked"]
    assert leak["stage_a_00001"]["match"] == "copy_of_1.png"
    assert not leak["stage_a_00002"]["byte_identical"]
    assert leak["stage_a_00002"]["near_identical"] and leak["stage_a_00002"]["leaked"]
    assert leak["stage_a_00002"]["match"] == "resized_2.png"
    assert leak["stage_a_00003"]["leaked"] is False and leak["stage_a_00003"]["match"] is None
    assert report["static"]["leaked"] == 2
    assert report["static"]["clean_total"] == 1 and report["static"]["clean_frame_correct"] == 1
    assert code == 0  # the target is judged on all panels, leaked or not


def test_threshold_table_has_four_distinct_rows_reports_a_better_combination_and_restores_the_module(
    tmp_path, monkeypatch, capsys
):
    # The real detector reads CONF and NMS_IOU at call time, so each of the four settings gives a different table row:
    # case 6 has a weak extra box (right only at conf 0.5), case 8 an overlapping twin (right only at iou 0.25).
    _build(tmp_path / "data" / "runes", _thirty())
    before = (detector.CONF, detector.NMS_IOU)
    _install(monkeypatch, frame=lambda n: {6: [*RIGHT_ROWS, WEAK], 8: [*RIGHT_ROWS, TWIN]}.get(n, RIGHT_ROWS))
    code, report = _go(tmp_path)
    assert code == 1  # the shipped values (0.25, 0.5) miss cases 6 and 8
    rows = {(r["conf"], r["nms_iou"]): r["static_correct"] for r in report["thresholds"]}
    assert rows == {(0.25, 0.25): 29, (0.25, 0.5): 28, (0.5, 0.25): 30, (0.5, 0.5): 29}
    assert report["static"]["frame_correct"] == 28
    assert (detector.CONF, detector.NMS_IOU) == before
    out = capsys.readouterr().out
    assert "DECISION candidate: conf 0.50 / iou 0.25" in out


def test_module_thresholds_restores_the_values_when_a_read_raises(monkeypatch):
    monkeypatch.setattr(detector, "CONF", detector.CONF)  # teardown puts both back even if the restore under test fails
    monkeypatch.setattr(detector, "NMS_IOU", detector.NMS_IOU)
    before = (detector.CONF, detector.NMS_IOU)
    with pytest.raises(RuntimeError):
        with module_thresholds(detector, 0.5, 0.25):
            assert (detector.CONF, detector.NMS_IOU) == (0.5, 0.25)
            raise RuntimeError("read blew up")
    assert (detector.CONF, detector.NMS_IOU) == before


def test_out_that_already_exists_is_refused_and_left_alone(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch)
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep.txt").write_text("mine", encoding="utf-8")
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert "out" in capsys.readouterr().err
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["keep.txt"]


def test_default_out_is_a_new_stamped_folder_under_data(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch)
    assert run(["--data", "data/runes"], repo_root=tmp_path) == 0
    (stamp,) = (tmp_path / "data" / "runes" / "eval_static").iterdir()
    assert (stamp / "report.json").is_file() and (stamp / "summary.txt").is_file()


def test_missing_data_folder_exits_2_naming_the_path(tmp_path, monkeypatch, capsys):
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert str(tmp_path / "data" / "runes") in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_data_without_stage_b_test_labels_exits_2_naming_the_folder(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    shutil.rmtree(data / "stage_b" / "labels" / "test")
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert str(data / "stage_b" / "labels" / "test") in err and "Traceback" not in err


def test_missing_train_folder_exits_2_naming_the_folder(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    shutil.rmtree(data / "stage_a")
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert str(data / "stage_a" / "images" / "train") in capsys.readouterr().err


def test_a_corrupt_frame_exits_2_naming_the_file(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    (data / "frames" / "f5.png").write_bytes(b"not a png")
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert str(data / "frames" / "f5.png") in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


@pytest.mark.parametrize(
    ("kind", "relative"),
    [
        ("crop", Path("stage_b") / "images" / "test" / "stage_a_00005.png"),
        ("frame", Path("frames") / "f5.png"),
        ("train image", Path("stage_a") / "images" / "train" / "t1.png"),
    ],
)
def test_a_zero_byte_image_exits_2_naming_the_file(tmp_path, monkeypatch, capsys, kind, relative):
    # OpenCV 4.13.0 raises cv2.error on imdecode of empty bytes (it returns None for non-empty junk), so an empty file
    # needs its own check, whichever of the three image kinds it is
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    (data / relative).write_bytes(b"")
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert str(data / relative) in err and "empty" in err and "Traceback" not in err, kind
    assert not (tmp_path / "out").exists()


def test_a_frame_path_that_cannot_be_read_exits_2_naming_the_file(tmp_path, monkeypatch, capsys):
    # a folder where the frame file should be: read_bytes raises OSError (PermissionError on Windows)
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    (data / "frames" / "f5.png").unlink()
    (data / "frames" / "f5.png").mkdir()
    _install(monkeypatch)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert str(data / "frames" / "f5.png") in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_missing_detector_module_exits_2_with_a_message(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    # the stand-in kept on purpose: the module exists now, and only a None entry makes its import fail
    monkeypatch.setitem(sys.modules, DETECTOR_MODULE, None)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "src.rune_solver.detector" in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_missing_stage_a_weights_exit_2_through_the_real_load(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    monkeypatch.setattr(detector, "_REPO_ROOT", tmp_path / "no_repo_here")  # the real load() finds no weights file
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "Stage A" in err and "stage_a_panel.pt" in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_missing_stage_b_weights_exit_2_through_the_real_load(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    monkeypatch.setattr(detector.PanelDetector, "load", _loads(ScriptedModel(lambda n, kind: [PANEL_BOX])))
    monkeypatch.setattr(detector, "_REPO_ROOT", tmp_path / "no_repo_here")  # ArrowDetector.load() is the real one
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "Stage B" in err and "stage_b_arrows.pt" in err and "Traceback" not in err


# ---------------------------------------------------------------- the tool against R4's names (CF75 c)


@pytest.mark.parametrize("name", DETECTOR_NAMES)
def test_every_name_the_tool_uses_exists_on_the_merged_detector(name):
    assert hasattr(detector, name)


def test_the_tool_calls_the_detector_the_way_r4_declares_it():
    img = np.zeros((4, 4, 3), np.uint8)
    inspect.signature(detector.read_panel).bind(img, 0, "a", "b")  # read_panel(frame_bgr, t_ns, a, b)
    inspect.signature(detector.read_crop).bind(img, "b")  # read_crop(crop_bgr, b)
    inspect.signature(detector.PanelDetector.load).bind()  # load() with the default weights
    inspect.signature(detector.ArrowDetector.load).bind()


def test_the_sweep_grid_contains_the_detectors_shipped_values():
    # SHIPPED is the tool's copy of R4's (CONF, NMS_IOU), used to mark the shipped row; this fails if R4 moves them
    assert SHIPPED == (detector.CONF, detector.NMS_IOU)
    assert SHIPPED[0] in CONFS and SHIPPED[1] in NMS_IOUS


def test_the_tool_never_imports_the_detector_module_so_nothing_is_copied_at_import():
    tree = ast.parse(Path(eval_static.__file__).read_text(encoding="utf-8"))
    imported = [
        node
        for node in ast.walk(tree)
        if (isinstance(node, ast.ImportFrom) and (node.module or "").startswith(DETECTOR_MODULE))
        or (isinstance(node, ast.Import) and any(a.name.startswith(DETECTOR_MODULE) for a in node.names))
    ]
    assert imported == []  # it is looked up with importlib at run time, and CONF / NMS_IOU are set as attributes of it


def test_load_detector_returns_the_module_object_the_detector_tests_use(monkeypatch):
    _install(monkeypatch)
    loaded = load_detector()
    assert isinstance(loaded, Success)
    module, _, _ = loaded.unwrap()
    assert module is detector and module is sys.modules[DETECTOR_MODULE]


def test_thresholds_set_on_the_module_are_the_ones_the_real_reads_use(monkeypatch):
    _, stage_b = _install(monkeypatch, crop=lambda n: [*RIGHT_ROWS, TWIN])
    arrows = detector.ArrowDetector.load().unwrap()
    img = _image((10, 20), 1, 1, CROP_KIND)
    shipped = detector.read_crop(img, arrows)
    assert stage_b.calls[-1]["conf"] == detector.CONF
    assert isinstance(shipped, Failure) and shipped.failure().error is detector.ReadError.WRONG_COUNT  # twin kept
    with module_thresholds(detector, 0.5, 0.25):
        tightened = detector.read_crop(img, arrows)
        assert stage_b.calls[-1]["conf"] == 0.5  # conf reached predict from the module attribute
    assert isinstance(tightened, Success) and len(tightened.unwrap()) == 4  # NMS at 0.25 dropped the twin


@pytest.mark.slow
def test_the_real_weights_read_three_staged_fixture_panels_end_to_end(tmp_path, capsys):
    data = tmp_path / "data" / "runes"
    expected = json.loads((PANELS / "expected.json").read_text(encoding="utf-8"))
    rows = []
    for name in ("stage_a_00121.png", "stage_a_00277.png", "stage_a_01621.png"):  # 4 arrows, none spinning
        pid = Path(name).stem
        crop = cv2.imread(str(PANELS / name), cv2.IMREAD_COLOR)
        assert crop is not None
        _write_png(data / "stage_b" / "images" / "test" / name, crop)
        _write_label(data / "stage_b" / "labels" / "test" / f"{pid}.txt", expected[name])
        frame = np.full((768, 1366, 3), 20, np.uint8)  # as test_detector's _frame_with: the crop pasted on a dark frame
        h, w = crop.shape[:2]
        frame[200 : 200 + h, 480 : 480 + w] = crop
        _write_png(data / "frames" / name, frame)
        rows.append({"panel_id": pid, "image_path": f"frames/{name}", "x1": 480, "y1": 200, "x2": 480 + w, "y2": 200 + h})
    _write_png(data / "stage_a" / "images" / "train" / "unrelated.png", _image((72, 128), 7, 7, FRAME_KIND))
    _write_panels_csv(data, rows)
    before = (detector.CONF, detector.NMS_IOU)
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 0
    out = capsys.readouterr().out
    assert "Static panels, frame read: 3/3 correct" in out and "Static panels, crop read:  3/3 correct" in out
    assert (detector.CONF, detector.NMS_IOU) == before
