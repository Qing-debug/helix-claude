import csv
import json
import shutil
import sys
import types
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success

from src.rune_solver.arrows import Arrow, ArrowBox, PanelRead
from src.rune_solver.harness.eval_static import module_thresholds, run

STATIC = [0, 1, 2, 3]  # up down left right
SPINNING = [0, 4, 2, 3]
RIGHT = tuple(Arrow(i) for i in STATIC)


@dataclass(frozen=True)
class FakeFailure:
    """The R4 `ReadFailure` fields the tool relies on."""

    error: str
    detail: str


def _image(shape: tuple[int, int], seed: int, tag: int) -> np.ndarray:
    img = np.random.default_rng(seed).integers(0, 256, size=(*shape, 3), dtype=np.uint8)
    img[0, 0] = (tag, 0, 0)  # the fake detector reads the case id from this pixel
    return img


def _write_png(path: Path, img: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), img)


def _build(data: Path, cases: dict[int, list[int]], no_frame: tuple[int, ...] = (), train: int = 3) -> None:
    """A staged-looking data/runes: case id N has crop, label, frame and a panels.csv row. Synthetic images only."""
    rows = []
    for n, classes in cases.items():
        pid = f"stage_a_{n:05d}"
        _write_png(data / "stage_b" / "images" / "test" / f"{pid}.png", _image((10, 20), n, n))
        label = data / "stage_b" / "labels" / "test" / f"{pid}.txt"
        label.parent.mkdir(parents=True, exist_ok=True)
        label.write_text("".join(f"{c} {0.1 + 0.2 * i} 0.5 0.1 0.5\n" for i, c in enumerate(classes)), encoding="utf-8")
        if n not in no_frame:
            _write_png(data / "frames" / f"f{n}.png", _image((72, 128), 1000 + n, n))
            rows.append({"panel_id": pid, "image_path": f"frames/f{n}.png", "x1": 1, "y1": 2, "x2": 3, "y2": 4})
    for k in range(train):
        _write_png(data / "stage_a" / "images" / "train" / f"t{k}.png", _image((72, 128), 5000 + k, 200 + k))
    data.mkdir(parents=True, exist_ok=True)
    with (data / "panels.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["panel_id", "image_path", "x1", "y1", "x2", "y2"])
        writer.writeheader()
        writer.writerows(rows)


def _boxes(classes: tuple[Arrow, ...]) -> tuple[ArrowBox, ...]:
    return tuple(ArrowBox(c, 0.9, (10.0 * i, 0.0, 10.0 * i + 5, 5.0)) for i, c in enumerate(classes))


def _ok_crop(classes: tuple[Arrow, ...] = RIGHT):
    return Success(_boxes(classes))


def _ok_frame(classes: tuple[Arrow, ...] = RIGHT):
    return Success(PanelRead((0, 0, 1, 1), _boxes(classes), 1))


def _install(monkeypatch, crop, frame) -> types.ModuleType:
    """A stand-in for src.rune_solver.detector. `crop(n)` and `frame(n, conf, nms_iou)` return the Result for case n."""
    mod = types.ModuleType("src.rune_solver.detector")
    mod.CONF, mod.NMS_IOU = 0.25, 0.5

    class _Det:
        @classmethod
        def load(cls):
            return Success(cls())

    mod.PanelDetector = mod.ArrowDetector = _Det
    mod.read_crop = lambda img, b: crop(int(img[0, 0, 0]))
    mod.read_panel = lambda img, t_ns, a, b: frame(int(img[0, 0, 0]), mod.CONF, mod.NMS_IOU)
    monkeypatch.setitem(sys.modules, "src.rune_solver.detector", mod)
    return mod


def _go(tmp_path: Path, *extra: str) -> tuple[int, dict | None]:
    code = run(["--data", "data/runes", "--out", "out", *extra], repo_root=tmp_path)
    report = tmp_path / "out" / "report.json"
    return code, json.loads(report.read_text(encoding="utf-8")) if report.exists() else None


def _thirty() -> dict[int, list[int]]:
    return {n: STATIC for n in range(1, 31)}


def test_all_static_correct_passes_and_counts_both_reads(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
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
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame(wrong if n == 7 else RIGHT))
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
    _install(monkeypatch, lambda n: _ok_crop(wrong if n == 3 else RIGHT), lambda n, c, i: _ok_frame())
    code, report = _go(tmp_path)
    assert code == 0  # the target is judged on the frame read
    assert report["static"]["crop_correct"] == 29 and report["static"]["frame_correct"] == 30


def test_read_failure_counts_as_incorrect_with_its_error_in_the_report(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())

    def frame(n, conf, iou):
        return Failure(FakeFailure("wrong_count", "3 arrows")) if n == 4 else _ok_frame()

    _install(monkeypatch, lambda n: Failure(FakeFailure("no_panel", "nothing found")) if n == 5 else _ok_crop(), frame)
    code, report = _go(tmp_path)
    assert code == 1
    by_id = {c["id"]: c for c in report["cases"]}
    assert by_id["stage_a_00004"]["frame"] == {"read": None, "correct": False, "failure": "wrong_count: 3 arrows"}
    assert by_id["stage_a_00005"]["crop"]["failure"] == "no_panel: nothing found"
    assert report["static"]["frame_correct"] == 29 and report["static"]["crop_correct"] == 29
    assert "wrong_count: 3 arrows" in capsys.readouterr().out


def test_a_failure_value_that_is_a_plain_string_still_reports(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: Failure("model is down") if n == 1 else _ok_frame())
    _, report = _go(tmp_path)
    assert report["cases"][0]["frame"]["failure"] == "model is down"


def test_spinning_cases_never_change_pass_or_fail(tmp_path, monkeypatch):
    cases = {**_thirty(), 31: SPINNING, 32: SPINNING}
    _build(tmp_path / "data" / "runes", cases)
    # the spinning panels read wrong (a missing SPINNING): reported, but the target stays PASS
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    code, report = _go(tmp_path)
    assert code == 0 and report["target"]["pass"] is True
    assert report["spinning"] == {"total": 2, "crop_correct": 0, "frame_correct": 0}
    assert report["static"]["total"] == 30
    # and spinning panels read right do not rescue a failing static set
    shutil.rmtree(tmp_path / "out")
    spin = (Arrow.UP, Arrow.SPINNING, Arrow.LEFT, Arrow.RIGHT)
    _install(
        monkeypatch,
        lambda n: _ok_crop(spin if n > 30 else RIGHT),
        lambda n, c, i: _ok_frame(spin if n > 30 else (RIGHT if n != 2 else spin)),
    )
    code, report = _go(tmp_path)
    assert code == 1
    assert report["spinning"]["frame_correct"] == 2 and report["static"]["frame_correct"] == 29


def test_a_case_without_a_joined_frame_is_incorrect_and_not_clean(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty(), no_frame=(9,))
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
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
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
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


def test_threshold_table_has_four_rows_reports_a_better_combination_and_restores_the_module(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    seen: list[tuple[float, float]] = []

    def frame(n, conf, iou):
        seen.append((conf, iou))
        # case 6 is only right at conf 0.5 / iou 0.25
        return _ok_frame() if n != 6 or (conf, iou) == (0.5, 0.25) else _ok_frame((Arrow.UP,) * 4)

    mod = _install(monkeypatch, lambda n: _ok_crop(), frame)
    code, report = _go(tmp_path)
    assert code == 1  # the shipped values miss case 6
    rows = {(r["conf"], r["nms_iou"]): r for r in report["thresholds"]}
    assert set(rows) == {(0.25, 0.25), (0.25, 0.5), (0.5, 0.25), (0.5, 0.5)}
    assert rows[(0.25, 0.5)]["static_correct"] == 29 and rows[(0.5, 0.25)]["static_correct"] == 30
    assert {(0.25, 0.25), (0.25, 0.5), (0.5, 0.25), (0.5, 0.5)} <= set(seen)
    assert (mod.CONF, mod.NMS_IOU) == (0.25, 0.5)
    out = capsys.readouterr().out
    assert "DECISION candidate: conf 0.50 / iou 0.25" in out


def test_module_thresholds_restores_the_values_when_a_read_raises():
    mod = types.SimpleNamespace(CONF=0.25, NMS_IOU=0.5)
    with pytest.raises(RuntimeError):
        with module_thresholds(mod, 0.5, 0.25):
            assert (mod.CONF, mod.NMS_IOU) == (0.5, 0.25)
            raise RuntimeError("read blew up")
    assert (mod.CONF, mod.NMS_IOU) == (0.25, 0.5)


def test_out_that_already_exists_is_refused_and_left_alone(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    (tmp_path / "out").mkdir()
    (tmp_path / "out" / "keep.txt").write_text("mine", encoding="utf-8")
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert "out" in capsys.readouterr().err
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["keep.txt"]


def test_default_out_is_a_new_stamped_folder_under_data(tmp_path, monkeypatch):
    _build(tmp_path / "data" / "runes", _thirty())
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    assert run(["--data", "data/runes"], repo_root=tmp_path) == 0
    (stamp,) = (tmp_path / "data" / "runes" / "eval_static").iterdir()
    assert (stamp / "report.json").is_file() and (stamp / "summary.txt").is_file()


def test_missing_data_folder_exits_2_naming_the_path(tmp_path, monkeypatch, capsys):
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert str(tmp_path / "data" / "runes") in capsys.readouterr().err
    assert not (tmp_path / "out").exists()


def test_data_without_stage_b_test_labels_exits_2_naming_the_folder(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    shutil.rmtree(data / "stage_b" / "labels" / "test")
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert str(data / "stage_b" / "labels" / "test") in err and "Traceback" not in err


def test_missing_train_folder_exits_2_naming_the_folder(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    shutil.rmtree(data / "stage_a")
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert str(data / "stage_a" / "images" / "train") in capsys.readouterr().err


def test_a_corrupt_frame_exits_2_naming_the_file(tmp_path, monkeypatch, capsys):
    data = tmp_path / "data" / "runes"
    _build(data, _thirty())
    (data / "frames" / "f5.png").write_bytes(b"not a png")
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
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
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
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
    _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert str(data / "frames" / "f5.png") in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_missing_detector_module_exits_2_with_a_message(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    monkeypatch.setitem(sys.modules, "src.rune_solver.detector", None)  # makes the import fail, merged or not
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "src.rune_solver.detector" in err and "Traceback" not in err
    assert not (tmp_path / "out").exists()


def test_a_detector_that_fails_to_load_exits_2(tmp_path, monkeypatch, capsys):
    _build(tmp_path / "data" / "runes", _thirty())
    mod = _install(monkeypatch, lambda n: _ok_crop(), lambda n, c, i: _ok_frame())
    mod.ArrowDetector = types.SimpleNamespace(load=lambda: Failure("weights not found: stage_b_arrows.pt"))
    assert run(["--data", "data/runes", "--out", "out"], repo_root=tmp_path) == 2
    assert "weights not found" in capsys.readouterr().err
