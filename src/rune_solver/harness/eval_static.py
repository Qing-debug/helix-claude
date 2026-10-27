"""Static end-to-end evaluation of the rune detectors on the Stage B test split (plan task C6).

    python -m src.rune_solver.harness.eval_static --data data/runes [--out DIR]

Exit 0 iff the static target is met (at least 99% of the static panels read fully right on the frame read), 1 if it
is not, 2 if the tool could not run (a message naming the path or the problem goes to stderr, never a traceback).

For every Stage B test case (`eval_sets.load_panel_cases`) two reads are reported: the crop read (`read_crop` on
the Stage B crop) and the frame read (`read_panel` on the joined full frame). A read is correct when its classes
equal the answer key exactly, left to right. Only static cases (no spinning arrow) decide the target; spinning cases
are reported. Each joined frame is also checked for leakage against `<data>/stage_a/images/train` (byte-identical,
or a mean absolute difference of at most 2 after resizing both to 320x180). The frame read is repeated at conf
{0.25, 0.5} x NMS IoU {0.25, 0.5}. The tool reads only the --data folder and writes only the new --out folder
(default `<data>/eval_static/<UTC stamp>`, which must not exist yet): `report.json` and `summary.txt`.

How the detectors are plugged in. The tool never imports the detector at import time. `run` looks the module
`src.rune_solver.detector` up at run time (`importlib.import_module`; a missing module is a clean exit 2) and uses
exactly contract R4's names, as merged in C5: `PanelDetector.load()`, `ArrowDetector.load()`,
`read_panel(frame_bgr, t_ns, a, b)`, `read_crop(crop_bgr, b)` (both return a `Result`; the failure value needs only
`.error` and `.detail`) and the module attributes `CONF` and `NMS_IOU`. The four conf/NMS combinations are run by
setting those two module attributes for the duration of each run and restoring them afterwards; the detector reads
them from its module globals at call time (`detector._detect`), not as default arguments. `SHIPPED` is this tool's copy
of R4's (CONF, NMS_IOU) for marking the shipped row; `tests/rune_solver/test_eval_static.py` fails if the two differ.
"""

import argparse
import contextlib
import hashlib
import importlib
import json
import sys
import time
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import Arrow
from src.rune_solver.eval_sets import IMAGE_SUFFIXES, PanelCase, load_panel_cases

DETECTOR_MODULE = "src.rune_solver.detector"
DETECTOR_NAMES = ("PanelDetector", "ArrowDetector", "read_panel", "read_crop", "CONF", "NMS_IOU")
TARGET = 0.99  # specC:L60
CONFS = (0.25, 0.5)
NMS_IOUS = (0.25, 0.5)
SHIPPED = (0.25, 0.5)  # (conf, nms_iou) the detector ships with (R4)
LEAK_SIZE = (320, 180)  # (width, height) both images are resized to before comparing
LEAK_MAD = 2.0

ReadFn = Callable[[np.ndarray], Any]  # an image in, a detector `Result` out


@dataclass(frozen=True)
class LoadedCase:
    case: PanelCase
    crop: np.ndarray
    frame: np.ndarray | None  # None when panels.csv does not join the case to a frame
    frame_sha: str | None


@dataclass(frozen=True)
class Read:
    classes: tuple[Arrow, ...] | None  # None when the read failed
    failure: str | None


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _decode(path: Path, raw: bytes) -> Result[np.ndarray, str]:
    if not raw:  # cv2.imdecode raises (OpenCV 4.13.0) on empty bytes instead of returning None
        return Failure(f"{path}: empty image file (0 bytes)")
    img = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        return Failure(f"{path}: not a readable image")
    return Success(img)


def _read_image(path: Path) -> Result[tuple[np.ndarray, str], str]:
    """The decoded BGR image and the sha256 of the file's bytes."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return Failure(f"{path}: cannot read image: {exc}")
    decoded = _decode(path, raw)
    if not is_successful(decoded):
        return Failure(decoded.failure())
    return Success((decoded.unwrap(), hashlib.sha256(raw).hexdigest()))


def load_images(cases: Sequence[PanelCase]) -> Result[tuple[LoadedCase, ...], str]:
    """Decodes every crop and joined frame before anything is read, so a corrupt image stops the run up front."""
    loaded: list[LoadedCase] = []
    for case in cases:
        crop = _read_image(case.crop_path)
        if not is_successful(crop):
            return Failure(crop.failure())
        frame_img: np.ndarray | None = None
        frame_sha: str | None = None
        if case.frame_path is not None:
            frame = _read_image(case.frame_path)
            if not is_successful(frame):
                return Failure(frame.failure())
            frame_img, frame_sha = frame.unwrap()
        loaded.append(LoadedCase(case, crop.unwrap()[0], frame_img, frame_sha))
    return Success(tuple(loaded))


def _thumb(img: np.ndarray) -> np.ndarray:
    return cv2.resize(img, LEAK_SIZE, interpolation=cv2.INTER_AREA).astype(np.int16)


def find_leakage(loaded: Sequence[LoadedCase], train_dir: Path) -> Result[dict[str, dict[str, Any]], str]:
    """Per case with a frame: is the frame byte-identical or near-identical to any Stage A train image?

    Streams over the train images once, so memory holds only the case thumbnails."""
    if not train_dir.is_dir():
        return Failure(f"missing staged folder: {train_dir}")
    train = sorted(p for p in train_dir.iterdir() if p.is_file() and p.suffix.lower() in IMAGE_SUFFIXES)
    if not train:
        return Failure(f"no images in {train_dir}")
    thumbs = {lc.case.panel_id: _thumb(lc.frame) for lc in loaded if lc.frame is not None}
    shas = {lc.case.panel_id: lc.frame_sha for lc in loaded if lc.frame is not None}
    byte_match: dict[str, str] = {}
    best: dict[str, tuple[float, str]] = {}
    for path in train:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            return Failure(f"{path}: cannot read image: {exc}")
        decoded = _decode(path, raw)
        if not is_successful(decoded):
            return Failure(decoded.failure())
        sha = hashlib.sha256(raw).hexdigest()
        train_thumb = _thumb(decoded.unwrap())
        for panel_id, thumb in thumbs.items():
            if sha == shas[panel_id]:
                byte_match.setdefault(panel_id, path.name)
            mad = float(np.mean(np.abs(thumb - train_thumb)))
            if panel_id not in best or mad < best[panel_id][0]:
                best[panel_id] = (mad, path.name)
    leakage: dict[str, dict[str, Any]] = {}
    for panel_id in thumbs:
        mad, name = best[panel_id]
        byte_identical = panel_id in byte_match
        near = mad <= LEAK_MAD
        leakage[panel_id] = {
            "byte_identical": byte_identical,
            "near_identical": near or byte_identical,
            "leaked": byte_identical or near,
            "match": byte_match.get(panel_id, name if near else None),
            "min_mad": round(mad, 4),
        }
    return Success(leakage)


def _failure_text(err: Any) -> str:
    """Anything with `.error` and `.detail` (R4's `ReadFailure`) reads as 'error: detail'; anything else as str()."""
    if hasattr(err, "error") and hasattr(err, "detail"):
        error = getattr(err.error, "value", err.error)
        return f"{error}: {err.detail}"
    return str(err)


def to_read(result: Any) -> Read:
    """A detector `Result` as classes (left to right) or failure text. A `PanelRead` has `.arrows`, a crop read is the
    tuple of boxes itself."""
    if not is_successful(result):
        return Read(None, _failure_text(result.failure()))
    value = result.unwrap()
    boxes = getattr(value, "arrows", value)
    return Read(tuple(Arrow(int(b.cls)) for b in boxes), None)


def _no_frame() -> Read:
    return Read(None, "no_frame: panels.csv does not join this case to a full frame")


def _read_json(read: Read, expected: tuple[Arrow, ...]) -> dict[str, Any]:
    return {
        "read": None if read.classes is None else [a.name for a in read.classes],
        "correct": read.classes == expected,
        "failure": read.failure,
    }


def frame_read(lc: LoadedCase, frame_fn: ReadFn) -> Read:
    return _no_frame() if lc.frame is None else to_read(frame_fn(lc.frame))


def evaluate_cases(
    loaded: Sequence[LoadedCase],
    crop_fn: ReadFn,
    frame_fn: ReadFn,
    leakage: dict[str, dict[str, Any]],
) -> list[dict[str, Any]]:
    """One record per case: the answer key, both reads with their correct flag and failure text, the leakage."""
    records: list[dict[str, Any]] = []
    for lc in loaded:
        case = lc.case
        expected = tuple(Arrow(i) for i in case.expected)
        records.append(
            {
                "id": case.panel_id,
                "expected": [a.name for a in expected],
                "has_spinning": case.has_spinning,
                "crop": _read_json(to_read(crop_fn(lc.crop)), expected),
                "frame": _read_json(frame_read(lc, frame_fn), expected),
                "leakage": leakage.get(case.panel_id),
            }
        )
    return records


def _counts(records: Sequence[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(records),
        "crop_correct": sum(r["crop"]["correct"] for r in records),
        "frame_correct": sum(r["frame"]["correct"] for r in records),
    }


def _is_clean(record: dict[str, Any]) -> bool:
    return record["leakage"] is not None and not record["leakage"]["leaked"]


@contextlib.contextmanager
def module_thresholds(module: Any, conf: float, nms_iou: float) -> Iterator[None]:
    """Sets the detector module's CONF and NMS_IOU, and restores the old values on exit even if a read raises."""
    old = (module.CONF, module.NMS_IOU)
    module.CONF, module.NMS_IOU = conf, nms_iou
    try:
        yield
    finally:
        module.CONF, module.NMS_IOU = old


def sweep_thresholds(
    loaded: Sequence[LoadedCase],
    frame_fn: ReadFn,
    leakage: dict[str, dict[str, Any]],
    scope: Callable[[float, float], contextlib.AbstractContextManager[None]],
) -> list[dict[str, Any]]:
    """The frame read at every conf x NMS IoU combination, counted on the static, spinning and clean subsets."""
    rows: list[dict[str, Any]] = []
    for conf in CONFS:
        for nms_iou in NMS_IOUS:
            with scope(conf, nms_iou):
                correct = []
                for lc in loaded:
                    expected = tuple(Arrow(i) for i in lc.case.expected)
                    correct.append(frame_read(lc, frame_fn).classes == expected)
            static = [c for c, lc in zip(correct, loaded) if not lc.case.has_spinning]
            spinning = [c for c, lc in zip(correct, loaded) if lc.case.has_spinning]
            clean = [
                c
                for c, lc in zip(correct, loaded)
                if not lc.case.has_spinning and not _leaked(leakage, lc.case.panel_id)
            ]
            rows.append(
                {
                    "conf": conf,
                    "nms_iou": nms_iou,
                    "static_correct": sum(static),
                    "static_total": len(static),
                    "spinning_correct": sum(spinning),
                    "spinning_total": len(spinning),
                    "static_clean_correct": sum(clean),
                }
            )
    return rows


def _leaked(leakage: dict[str, dict[str, Any]], panel_id: str) -> bool:
    info = leakage.get(panel_id)
    return info is None or info["leaked"]  # a case with no frame is not in the clean subset


def better_combinations(rows: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combinations strictly better than the shipped one on the static set and equal on the spinning set."""
    base = next((r for r in rows if (r["conf"], r["nms_iou"]) == SHIPPED), None)
    if base is None:
        return []
    return [
        r
        for r in rows
        if r["static_correct"] > base["static_correct"] and r["spinning_correct"] == base["spinning_correct"]
    ]


def build_report(
    data: Path, records: list[dict[str, Any]], rows: list[dict[str, Any]]
) -> dict[str, Any]:
    static = [r for r in records if not r["has_spinning"]]
    spinning = [r for r in records if r["has_spinning"]]
    static_counts = _counts(static)
    clean = [r for r in static if _is_clean(r)]
    passed = static_counts["total"] > 0 and static_counts["frame_correct"] >= TARGET * static_counts["total"]
    return {
        "data": str(data),
        "target": {"min_fraction": TARGET, "pass": passed},
        "static": {
            **static_counts,
            "clean_total": len(clean),
            "clean_frame_correct": sum(r["frame"]["correct"] for r in clean),
            "leaked": sum(1 for r in static if r["leakage"] is not None and r["leakage"]["leaked"]),
            "no_frame": sum(1 for r in static if r["leakage"] is None),
        },
        "spinning": _counts(spinning),
        "thresholds": rows,
        "cases": records,
    }


def summarise(report: dict[str, Any]) -> str:
    st, sp = report["static"], report["spinning"]
    verdict = "PASS" if report["target"]["pass"] else "FAIL"
    lines = [
        f"Static end-to-end evaluation on {report['data']}",
        f"Static panels, frame read: {st['frame_correct']}/{st['total']} correct (target >= {TARGET:.0%}) -> {verdict}",
        f"Static panels, crop read:  {st['crop_correct']}/{st['total']} correct",
        f"Clean subset (frame not in the Stage A train images): {st['clean_frame_correct']}/{st['clean_total']} correct;"
        f" {st['leaked']} leaked, {st['no_frame']} without a frame",
        f"Spinning panels (reported, not gating): frame {sp['frame_correct']}/{sp['total']}, crop {sp['crop_correct']}/{sp['total']}",
        "",
        "Frame read by threshold (conf, NMS IoU): static / clean static / spinning",
    ]
    for r in report["thresholds"]:
        shipped = " (shipped)" if (r["conf"], r["nms_iou"]) == SHIPPED else ""
        lines.append(
            f"  conf {r['conf']:.2f}  iou {r['nms_iou']:.2f}: {r['static_correct']}/{r['static_total']}"
            f"  {r['static_clean_correct']} clean  {r['spinning_correct']}/{r['spinning_total']}{shipped}"
        )
    for r in better_combinations(report["thresholds"]):
        lines.append(
            f"DECISION candidate: conf {r['conf']:.2f} / iou {r['nms_iou']:.2f} reads {r['static_correct']}"
            f" static panels right against {_shipped_count(report['thresholds'])} at the shipped values, spinning equal"
        )
    wrong = [c for c in report["cases"] if not c["has_spinning"] and not c["frame"]["correct"]]
    if wrong:
        lines += ["", "Static panels the frame read got wrong:"]
        for c in wrong:
            f = c["frame"]
            what = f["failure"] if f["failure"] else f"read {f['read']}"
            lines.append(f"  {c['id']}: expected {c['expected']}, {what}")
    return "\n".join(lines) + "\n"


def _shipped_count(rows: Sequence[dict[str, Any]]) -> int:
    return next(r["static_correct"] for r in rows if (r["conf"], r["nms_iou"]) == SHIPPED)


def load_detector() -> Result[tuple[Any, ReadFn, ReadFn], str]:
    """The detector module (looked up now, not at import) with both detectors loaded: (module, crop_fn, frame_fn)."""
    try:
        module = importlib.import_module(DETECTOR_MODULE)
    except Exception as exc:  # a missing module, or any import error raised by its own imports
        return Failure(f"cannot import {DETECTOR_MODULE}: {type(exc).__name__}: {exc}")
    missing = [n for n in DETECTOR_NAMES if not hasattr(module, n)]
    if missing:
        return Failure(f"{DETECTOR_MODULE} lacks {missing}")
    panel = module.PanelDetector.load()
    if not is_successful(panel):
        return Failure(f"cannot load the Stage A panel detector: {panel.failure()}")
    arrows = module.ArrowDetector.load()
    if not is_successful(arrows):
        return Failure(f"cannot load the Stage B arrow detector: {arrows.failure()}")
    a, b = panel.unwrap(), arrows.unwrap()
    return Success(
        (
            module,
            lambda crop: module.read_crop(crop, b),
            lambda frame: module.read_panel(frame, time.perf_counter_ns(), a, b),
        )
    )


def _write_outputs(out: Path, report: dict[str, Any], summary: str) -> Result[None, str]:
    try:
        out.mkdir(parents=True, exist_ok=False)
        (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        (out / "summary.txt").write_text(summary, encoding="utf-8")
    except OSError as exc:
        return Failure(f"cannot write the report to {out}: {exc}")
    return Success(None)


def evaluate(data: Path, out: Path) -> Result[tuple[dict[str, Any], str], str]:
    """The whole evaluation: report and summary text, or a Failure naming what stopped it. Writes nothing."""
    if not data.is_dir():
        return Failure(f"--data folder not found: {data}")
    if out.exists():
        return Failure(f"--out {out} already exists; choose a new folder")
    cases = load_panel_cases(data, "test")
    if not is_successful(cases):
        return Failure(cases.failure())
    loaded = load_images(cases.unwrap())
    if not is_successful(loaded):
        return Failure(loaded.failure())
    leakage = find_leakage(loaded.unwrap(), data / "stage_a" / "images" / "train")
    if not is_successful(leakage):
        return Failure(leakage.failure())
    detector = load_detector()
    if not is_successful(detector):
        return Failure(detector.failure())
    module, crop_fn, frame_fn = detector.unwrap()
    cases_loaded = loaded.unwrap()
    records = evaluate_cases(cases_loaded, crop_fn, frame_fn, leakage.unwrap())
    rows = sweep_thresholds(cases_loaded, frame_fn, leakage.unwrap(), lambda c, i: module_thresholds(module, c, i))
    report = build_report(data, records, rows)
    return Success((report, summarise(report)))


def run(argv: Sequence[str], repo_root: Path | None = None) -> int:
    """CLI entry. Exit 0 target met, 1 target missed, 2 the tool could not run (message on stderr)."""
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.eval_static",
        description="Static end-to-end evaluation on the Stage B test split.",
    )
    parser.add_argument("--data", required=True, type=Path, help="the staged data/runes folder; only read")
    parser.add_argument("--out", type=Path, help="new report folder (default: <data>/eval_static/<UTC stamp>)")
    args = parser.parse_args(list(argv))
    root = _repo_root() if repo_root is None else repo_root
    data = root / args.data
    out = root / args.out if args.out is not None else data / "eval_static" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    result = evaluate(data, out)
    if not is_successful(result):
        print(result.failure(), file=sys.stderr)
        return 2
    report, summary = result.unwrap()
    written = _write_outputs(out, report, summary)
    if not is_successful(written):
        print(written.failure(), file=sys.stderr)
        return 2
    print(summary, end="")
    print(f"report: {out / 'report.json'}")
    return 0 if report["target"]["pass"] else 1


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
