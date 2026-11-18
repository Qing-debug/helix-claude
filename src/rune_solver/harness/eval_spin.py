"""Spinning-arrow evaluation (plan task C11): consistency, the scoring engine and the run log (piece 1 of 2).

    python -m src.rune_solver.harness.eval_spin consistency --data data/runes [--runtime-fps N] [--out DIR]

`consistency` (step 1) reads no answers and has no `--answers` argument; it never calls `load_answers` and prints no
accuracy. It runs every candidate of `all_candidates()` on three sets of spinning arrows (every clip's arrows on their
whole span, as plan C11 says every clip's spinning arrows are trials; the same for the clips whose window was not cut
short, labelled "window only"; the staged HX burst under `<data>/bursts`) and reports, at the video's own frame rate and
at the runtime rate (every k-th frame, `stride`): the Failures per clip and in all, and how often two candidates give
the same direction. The clip's frame size and codec are reported beside each result, never corrected for. The runtime
rate is `--runtime-fps` (C7's T6 figure) or `DEFAULT_RUNTIME_FPS`, and the report says which. A candidate that cannot
read a short series is a Failure, never a skip.

Output: `<data>/eval_spin/<UTC stamp>/{report.json, summary.txt}` (an existing `--out` is refused). Exit 0, or 2 when the
tool could not run (a message naming the path or the problem goes to stderr, never a traceback).

`score` (step 2) runs one candidate on cases against Hong's answers and gives a `Tally` at both rates; `choose_by_answers`
and `choose_label_free` are the two choice functions. Decision H127: every spinning arrow with an answer row is a trial
(`solved` is information only; a flagged clip is still scored), and each result is labelled `AGAINST_HONG`. `Tally`
carries `Answers.unmatched_lines`, so a scored run cannot drop answers.csv lines that matched no clip. The run log
(step 3) is `looks.jsonl` under the truth folder: `look_record`, `append_look`, `read_looks`, `code_sha256`; `judge`
(piece 2) writes it, and a judging rule reads it before `load_answers` is called.
"""

import argparse
import hashlib
import json
import math
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries, load_burst_frames, series_for
from src.rune_solver.detector import ArrowDetector, read_crop
from src.rune_solver.spin_cases import Answers, SpinCase, load_spin_cases
from src.rune_solver.spinning import SpinSolver, all_candidates

DEFAULT_RUNTIME_FPS: Final = 60.0  # C7's T6 figure is not recorded yet; the report says when this default is used
LOOKS_FILE: Final = "looks.jsonl"  # data/runes/spin_truth/looks.jsonl: one JSON line per judge round
# the files whose change starts a new look pool; the last two are C10b's and may not exist yet
CODE_FILES: Final = ("src/rune_solver/spinning.py", "src/rune_solver/spin_pose.py", "assets/models/spin_pose.pt")
AGAINST_HONG: Final = "against Hong's reading, not game-confirmed"  # H127: the label every scored result carries


def stride(fps: float, rate_fps: float) -> int:
    """The runtime-rate subsampling step, `k = max(1, round(fps / rate))`: a clip slower than the rate keeps every frame."""
    return max(1, round(fps / rate_fps))


def subsample(series: ArrowSeries, k: int) -> ArrowSeries:
    """Every k-th frame (the first, then k later, ...) with its stamp; a `k` below 1 is read as 1."""
    k = max(1, k)
    return replace(series, crops=series.crops[::k], t_ns=series.t_ns[::k])


@dataclass(frozen=True)
class Reading:
    """One candidate on one case at one rate: an answer, or the Failure text; `frames` is how many it was given."""

    answer: Arrow | None
    failure: str | None
    frames: int


def read_case(solver: SpinSolver, case: SpinCase, runtime_fps: float | None) -> Reading:
    """Run `solver` on the case at the video's own frame rate (`runtime_fps=None`), or subsampled to the runtime rate.

    A series too short for the candidate comes back as the candidate's own Failure: it counts as wrong, never as a skip."""
    series = case.series if runtime_fps is None else subsample(case.series, stride(case.fps, runtime_fps))
    result = solver.solve(series)
    if is_successful(result):
        return Reading(result.unwrap(), None, len(series.crops))
    return Reading(None, result.failure(), len(series.crops))


@dataclass(frozen=True)
class RuneResult:
    """One rune (one clip): its spinning arrows that have an answer row, and how many were right at each rate.

    A rune is right when all of its trials are right, so a Failure makes it wrong; a first-try solve needs every
    spinning arrow right (plan C11 step 2, DC9). An arrow with no answer row is not a trial and is not in `arrows`."""

    clip_id: str
    arrows: int
    correct: int
    correct_runtime: int

    @property
    def right(self) -> bool:
        return self.correct == self.arrows

    @property
    def right_runtime(self) -> bool:
        return self.correct_runtime == self.arrows


@dataclass(frozen=True)
class Tally:
    """A candidate's score at both rates. Each spinning arrow with an answer row is one trial; a Failure is wrong.

    `rune_results` has one entry per clip with at least one trial, in the order the clips first appear in the cases;
    `runes` and `runes_right` count them (a rune is right when all its trials are, `RuneResult`). `unanswered` arrows
    have no answer row and are not trials. `unmatched_lines` are the answers.csv lines that matched no clip
    (`Answers.unmatched_lines`): carried here so that no scored run can drop them (review C205-U4P1-R fyi)."""

    correct: int
    total: int
    correct_runtime: int
    total_runtime: int
    failures: int
    failures_runtime: int
    unanswered: int
    unmatched_lines: tuple[int, ...]
    rune_results: tuple[RuneResult, ...]

    @property
    def runes(self) -> int:
        return len(self.rune_results)

    @property
    def runes_runtime(self) -> int:
        return len(self.rune_results)

    @property
    def runes_right(self) -> int:
        return sum(rune.right for rune in self.rune_results)

    @property
    def runes_right_runtime(self) -> int:
        return sum(rune.right_runtime for rune in self.rune_results)


def score(solver: SpinSolver, cases: Sequence[SpinCase], answers: Answers,
          runtime_fps: float = DEFAULT_RUNTIME_FPS) -> Tally:
    """Score `solver` on `cases` against `answers`, at the video's frame rate and at `runtime_fps`.

    Decision H127: every spinning arrow with an answer row is a trial, whatever its clip's `solved` column says and
    whether or not the clip is flagged (`solved` is information only; a flagged clip is for Hong to recheck, not removed).
    """
    correct = correct_runtime = total = failures = failures_runtime = unanswered = 0
    runes: dict[str, tuple[int, int, int]] = {}  # clip -> (trials, correct, correct at the runtime rate)
    for case in cases:
        expected = answers.by_arrow.get((case.clip_id, case.arrow_index))
        if expected is None:
            unanswered += 1
            continue
        total += 1
        video = read_case(solver, case, None)
        runtime = read_case(solver, case, runtime_fps)
        correct += video.answer == expected
        correct_runtime += runtime.answer == expected
        failures += video.failure is not None
        failures_runtime += runtime.failure is not None
        trials, right, right_runtime = runes.get(case.clip_id, (0, 0, 0))
        runes[case.clip_id] = (trials + 1, right + (video.answer == expected),
                               right_runtime + (runtime.answer == expected))
    return Tally(correct=correct, total=total, correct_runtime=correct_runtime, total_runtime=total,
                 failures=failures, failures_runtime=failures_runtime, unanswered=unanswered,
                 unmatched_lines=tuple(answers.unmatched_lines),
                 rune_results=tuple(RuneResult(clip, *counts) for clip, counts in runes.items()))


def describe_tally(tally: Tally) -> str:
    """One line for a summary: both rates, the Failures, the unanswered arrows and any answers.csv lines with no clip."""
    parts = [f"{tally.correct}/{tally.total} at the video rate, {tally.correct_runtime}/{tally.total_runtime} at the "
             f"runtime rate ({AGAINST_HONG})",
             f"runes right (all their spinning arrows right) {tally.runes_right}/{tally.runes} at the video rate, "
             f"{tally.runes_right_runtime}/{tally.runes_runtime} at the runtime rate",
             f"Failures {tally.failures} and {tally.failures_runtime}, each counted wrong",
             f"{tally.unanswered} arrow(s) with no answer row, not trials"]
    if tally.unmatched_lines:
        lines = ", ".join(str(line) for line in tally.unmatched_lines)
        parts.append(f"{len(tally.unmatched_lines)} answers.csv line(s) with no clip (lines {lines}), not scored")
    return "; ".join(parts)


def _reads(candidates: Sequence[SpinSolver], cases: Sequence[SpinCase], runtime_fps: float) -> list[list[Reading]]:
    return [[read_case(candidate, case, runtime_fps) for case in cases] for candidate in candidates]


def agreement(first: Sequence[Reading], second: Sequence[Reading]) -> tuple[int, int]:
    """(cases where both gave the same direction, cases): a Failure never agrees with anything."""
    same = sum(1 for a, b in zip(first, second) if a.answer is not None and a.answer == b.answer)
    return same, len(first)


def choose_by_answers(candidates: Sequence[SpinSolver], tune_cases: Sequence[SpinCase], answers: Answers,
                      runtime_fps: float = DEFAULT_RUNTIME_FPS) -> Result[SpinSolver, str]:
    """The candidate with the most runes right at the runtime rate on `tune_cases`; ties by the highest runtime-rate
    arrow accuracy, then fewer runtime-rate Failures, then the order of `candidates` (pass `all_candidates()`). Fixed
    here, before any scoring (plan C11 step 2)."""
    if not candidates:
        return Failure("no candidates to choose from")
    best: tuple[int, float, int, int] | None = None
    chosen = candidates[0]
    for order, candidate in enumerate(candidates):
        tally = score(candidate, tune_cases, answers, runtime_fps)
        accuracy = tally.correct_runtime / tally.total_runtime if tally.total_runtime else 0.0
        key = (-tally.runes_right_runtime, -accuracy, tally.failures_runtime, order)
        if best is None or key < best:
            best, chosen = key, candidate
    return Success(chosen)


def choose_label_free(candidates: Sequence[SpinSolver], cases: Sequence[SpinCase],
                      runtime_fps: float = DEFAULT_RUNTIME_FPS) -> Result[SpinSolver, str]:
    """The candidate with the fewest runtime-rate Failures over `cases` (no answers); ties by the highest mean
    agreement with the other candidates, then by the order of `candidates` (plan C11 step 2)."""
    if not candidates:
        return Failure("no candidates to choose from")
    reads = _reads(candidates, cases, runtime_fps)
    best: tuple[int, float, int] | None = None
    chosen = candidates[0]
    for order, own in enumerate(reads):
        failures = sum(reading.failure is not None for reading in own)
        shares = [agreement(own, other)[0] / len(own) for i, other in enumerate(reads) if i != order and own]
        mean = math.fsum(shares) / len(shares) if shares else 0.0
        key = (failures, -mean, order)
        if best is None or key < best:
            best, chosen = key, candidates[order]
    return Success(chosen)


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


# --- step 3: the run log -------------------------------------------------------------------------------------------

def code_sha256(repo_root: Path | None = None) -> Result[str, str]:
    """One hash of the code a look scored: the sha256 of each of `CODE_FILES` under the repo root, with the file name
    mixed in and a fixed mark for a file that is absent (C10b adds two), so adding or changing any of them gives a new
    value. `spinning.py` must exist."""
    root = _repo_root() if repo_root is None else Path(repo_root)
    digest = hashlib.sha256()
    for relative in CODE_FILES:
        path = root / relative
        digest.update(f"{relative}\0".encode())
        if path.is_file():
            try:
                digest.update(hashlib.sha256(path.read_bytes()).digest())
            except OSError as error:
                return Failure(f"cannot read {path}: {error}")
        elif relative == CODE_FILES[0]:
            return Failure(f"code file not found: {path}")
        else:
            digest.update(b"absent")
        digest.update(b"\n")
    return Success(digest.hexdigest())


def look_record(*, rule: str, round_name: str, method: str, code_sha256: str, batches: Sequence[str],
                tune_clip_ids: Sequence[str], score_clip_ids: Sequence[str], tally: Tally,
                utc: str | None = None) -> dict[str, object]:
    """One looks.jsonl line (plan C11 step 3): `{utc, rule, round, method, code_sha256, batches, tune_clip_ids,
    score_clip_ids, correct, total, correct_runtime, total_runtime}`. `batches` is each batch once, sorted."""
    return {
        "utc": utc if utc is not None else datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "rule": rule, "round": round_name, "method": method, "code_sha256": code_sha256,
        "batches": sorted(set(batches)), "tune_clip_ids": list(tune_clip_ids), "score_clip_ids": list(score_clip_ids),
        "correct": tally.correct, "total": tally.total,
        "correct_runtime": tally.correct_runtime, "total_runtime": tally.total_runtime}


def append_look(truth_root: Path, record: Mapping[str, object]) -> Result[None, str]:
    """Append `record` as one line to `<truth_root>/looks.jsonl`. The folder must exist; it is not created."""
    folder = Path(truth_root)
    if not folder.is_dir():
        return Failure(f"spin_truth folder not found: {folder}")
    path = folder / LOOKS_FILE
    try:
        with path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(record) + "\n")
    except OSError as error:
        return Failure(f"cannot append to {path}: {error}")
    return Success(None)


def read_looks(truth_root: Path) -> Result[tuple[dict[str, object], ...], str]:
    """Every look in `<truth_root>/looks.jsonl`, oldest first; no file means no looks yet. A rule reads this before
    `load_answers` is called (`may_score`). A line that is not a JSON object is a Failure naming the file and line."""
    path = Path(truth_root) / LOOKS_FILE
    if not path.is_file():
        return Success(())
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return Failure(f"cannot read {path}: {error}")
    looks: list[dict[str, object]] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except ValueError:
            return Failure(f"{path}: line {number} is not JSON")
        if not isinstance(record, dict):
            return Failure(f"{path}: line {number} is not a JSON object")
        looks.append({str(key): value for key, value in record.items()})
    return Success(tuple(looks))


# --- step 1: consistency -------------------------------------------------------------------------------------------

TRUTH_DIR: Final = "spin_truth"
VIDEOS_DIR: Final = "spin_videos"
BURSTS_DIR: Final = "bursts"
RATES: Final = ("video", "runtime")
UNKNOWN_CODEC: Final = "unknown (no video file)"

Box = tuple[float, float, float, float]
BoxReader = Callable[[np.ndarray], Result[tuple[Box, ...], str]]  # the arrow boxes of a burst's first frame


@dataclass(frozen=True)
class CaseSet:
    key: str
    label: str
    cases: tuple[SpinCase, ...]
    note: str = ""


@dataclass(frozen=True)
class ClipInfo:
    fps: float
    size: str  # the video's frame size as clip.json holds it, "WxH", or "?"
    codec: str  # the video file's four-character codec, or why it is not known


def codec_of(video: Path) -> str:
    """The four-character codec code of a video file (OpenCV's CAP_PROP_FOURCC), or `UNKNOWN_CODEC` and why."""
    if not video.is_file():
        return UNKNOWN_CODEC
    capture = cv2.VideoCapture(str(video))
    try:
        code = int(capture.get(cv2.CAP_PROP_FOURCC)) & 0xFFFFFFFF
    finally:
        capture.release()
    text = code.to_bytes(4, "little").decode("latin-1").strip("\0 ") if code else ""
    return text if text.isprintable() and text else "unknown (the file gives none)"


def clip_info(data: Path, clip_id: str, fps: float) -> ClipInfo:
    """A clip's frame size (clip.json `frame_wh`) and its video's codec, for the report; never read for scoring."""
    try:
        clip: Any = json.loads((data / TRUTH_DIR / "clips" / clip_id / "clip.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return ClipInfo(fps, "?", "unknown")
    frame_wh: Any = clip.get("frame_wh") if isinstance(clip, dict) else None
    size = f"{frame_wh[0]}x{frame_wh[1]}" if isinstance(frame_wh, list) and len(frame_wh) == 2 else "?"
    video: Any = clip.get("video") if isinstance(clip, dict) else None
    return ClipInfo(fps, size, codec_of(data / VIDEOS_DIR / video) if isinstance(video, str) else "unknown")


def _detector_boxes() -> Result[BoxReader, str]:
    """The real box reader: Stage B on the burst's first frame (a burst frame is the region's crop, so box pixels are
    region pixels). Loading the weights is the one slow step, so only a run that has a burst folder does it."""
    loaded = ArrowDetector.load()
    if not is_successful(loaded):
        return Failure(f"cannot load the Stage B arrow detector: {loaded.failure()}")
    detector = loaded.unwrap()

    def read(frame: np.ndarray) -> Result[tuple[Box, ...], str]:
        found = read_crop(frame, detector)
        if not is_successful(found):
            return Failure(found.failure().detail)
        return Success(tuple(box.xyxy for box in found.unwrap()))

    return Success(read)


def _burst_set(data: Path, box_reader: BoxReader | None) -> Result[tuple[CaseSet, dict[str, ClipInfo]], str]:
    """Every staged burst folder under `<data>/bursts` as cases: one per Stage B box of the burst's first frame."""
    label = f"Staged HX burst ({BURSTS_DIR}/*), one arrow per Stage B box of the first frame"
    folder = data / BURSTS_DIR
    bursts = sorted(p for p in folder.iterdir() if p.is_dir()) if folder.is_dir() else []
    if not bursts:
        return Success((CaseSet("burst", label, (), f"no staged burst folder with bursts in it: {folder}"), {}))
    reader = box_reader
    if reader is None:
        built = _detector_boxes()
        if not is_successful(built):
            return Failure(built.failure())
        reader = built.unwrap()
    cases: list[SpinCase] = []
    infos: dict[str, ClipInfo] = {}
    for burst in bursts:
        frames = load_burst_frames(burst)
        if not is_successful(frames):
            return Failure(frames.failure())
        kept = frames.unwrap()
        if len(kept) < 2 or kept[-1][1] <= kept[0][1]:
            return Failure(f"{burst}: fewer than 2 distinct frames, so no frame rate")
        boxes = reader(kept[0][0])
        if not is_successful(boxes):
            return Failure(f"{burst}: no arrow boxes on the first frame: {boxes.failure()}")
        height, width = kept[0][0].shape[:2]
        series = series_for(kept, (0, 0, width, height), boxes.unwrap(), range(len(boxes.unwrap())))
        if not is_successful(series):
            return Failure(f"{burst}: {series.failure()}")
        fps = (len(kept) - 1) * 1e9 / (kept[-1][1] - kept[0][1])
        clip_id = f"burst/{burst.name}"
        infos[clip_id] = ClipInfo(fps, f"{width}x{height}", "png files")
        cases.extend(SpinCase(clip_id=clip_id, arrow_index=s.index, series=s, fps=fps, map="HX burst", solved=None,
                              batch="") for s in series.unwrap())
    return Success((CaseSet("burst", label, tuple(cases)), infos))


def _answer_name(reading: Reading) -> str | None:
    return None if reading.answer is None else reading.answer.name


def _frames_range(counts: Sequence[int]) -> list[int]:
    return [min(counts), max(counts)]


def _set_report(candidates: Sequence[SpinSolver], case_set: CaseSet, infos: Mapping[str, ClipInfo],
                runtime_fps: float) -> dict[str, Any]:
    names = [candidate.name for candidate in candidates]
    cases = case_set.cases
    reads = {rate: [[read_case(candidate, case, None if rate == "video" else runtime_fps) for case in cases]
                    for candidate in candidates] for rate in RATES}
    clips: list[dict[str, Any]] = []
    for clip_id in dict.fromkeys(case.clip_id for case in cases):
        info = infos[clip_id]
        rows = [i for i, case in enumerate(cases) if case.clip_id == clip_id]
        clips.append({
            "clip": clip_id, "fps": info.fps, "size": info.size, "codec": info.codec, "k": stride(info.fps, runtime_fps),
            "arrows": len(rows),
            "frames": {rate: _frames_range([reads[rate][0][i].frames for i in rows]) for rate in RATES},
            "failures": {rate: {name: sum(reads[rate][c][i].failure is not None for i in rows)
                                for c, name in enumerate(names)} for rate in RATES}})
    return {
        "key": case_set.key, "label": case_set.label, "note": case_set.note, "arrows": len(cases), "clips": clips,
        "cases": [{"clip": case.clip_id, "arrow": case.arrow_index, "reads": {
            rate: {name: {"answer": _answer_name(reads[rate][c][i]),
                          "failure": reads[rate][c][i].failure, "frames": reads[rate][c][i].frames}
                   for c, name in enumerate(names)} for rate in RATES}} for i, case in enumerate(cases)],
        "failures": {rate: {name: sum(r.failure is not None for r in reads[rate][c]) for c, name in enumerate(names)}
                     for rate in RATES},
        "agreement": {rate: [{"a": names[x], "b": names[y], "same": agreement(reads[rate][x], reads[rate][y])[0],
                              "of": len(cases)}
                             for x in range(len(names)) for y in range(x + 1, len(names))] for rate in RATES}}


def consistency_report(candidates: Sequence[SpinSolver], sets: Sequence[CaseSet], infos: Mapping[str, ClipInfo],
                       runtime_fps: float, runtime_fps_given: bool) -> dict[str, Any]:
    return {"tool": "eval_spin consistency", "reads_answers": False, "runtime_fps": runtime_fps,
            "runtime_fps_given": runtime_fps_given, "candidates": [candidate.name for candidate in candidates],
            "sets": [_set_report(candidates, case_set, infos, runtime_fps) for case_set in sets]}


def _span(counts: Sequence[int]) -> str:
    return str(counts[0]) if counts[0] == counts[1] else f"{counts[0]}-{counts[1]}"


def summarise(report: Mapping[str, Any], data: Path) -> str:
    """The text of summary.txt: Failures and agreement only, with each clip's scale and codec beside its results."""
    rate = report["runtime_fps"]
    where = "--runtime-fps" if report["runtime_fps_given"] else \
        "the default; C7's T6 figure was not passed with --runtime-fps"
    lines = [
        "Spinning-arrow consistency (plan C11 step 1). No answers are read: this reports how often the candidates fail "
        "and how often they agree with each other, not whether they are right.",
        f"data: {data}",
        f"candidates: {', '.join(report['candidates'])}",
        f"runtime rate: {rate:g} fps ({where})",
        "At the runtime rate each clip keeps every k-th frame, k = max(1, round(clip fps / runtime rate)); a clip slower "
        "than the runtime rate keeps every frame (k = 1). Frame size and codec are reported beside each clip and are "
        "not adjusted for."]
    for entry in report["sets"]:
        lines += ["", f"== {entry['label']}: {entry['arrows']} arrow(s) in {len(entry['clips'])} clip(s) =="]
        if entry["note"]:
            lines.append(entry["note"])
            continue
        for key, heading in (("video", "At the video's frame rate:"), ("runtime", f"At the runtime rate ({rate:g} fps):")):
            lines.append(heading)
            for clip in entry["clips"]:
                fails = ", ".join(f"{name} {count}/{clip['arrows']}" for name, count in clip["failures"][key].items())
                step = f"k = {clip['k']}, " if key == "runtime" else ""
                lines.append(f"  {clip['clip']}: {clip['fps']:g} fps, {clip['size']}, codec {clip['codec']}, {step}"
                             f"{clip['arrows']} arrow(s) of {_span(clip['frames'][key])} frames; Failures: {fails}")
            fails = ", ".join(f"{name} {count}/{entry['arrows']}" for name, count in entry["failures"][key].items())
            lines.append(f"  Failures in all: {fails}")
            for pair in entry["agreement"][key]:
                lines.append(f"  Same direction: {pair['a']} and {pair['b']} on {pair['same']} of {pair['of']} arrows "
                             f"(a Failure agrees with nothing)")
    return "\n".join(lines) + "\n"


def _write_outputs(out: Path, report: Mapping[str, Any], summary: str) -> Result[None, str]:
    try:
        out.mkdir(parents=True, exist_ok=False)
        (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        (out / "summary.txt").write_text(summary, encoding="utf-8")
    except OSError as error:
        return Failure(f"cannot write the report to {out}: {error}")
    return Success(None)


def _positive_rate(text: str) -> float:
    try:
        value = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from None
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{text!r} is not a rate above 0")
    return value


def run(argv: Sequence[str], repo_root: Path | None = None, candidates: Sequence[SpinSolver] | None = None,
        box_reader: BoxReader | None = None) -> int:
    """CLI entry. Exit 0, or 2 when the tool could not run (a message on stderr, never a traceback). `candidates` and
    `box_reader` are test seams: the real run uses `all_candidates()` and Stage B."""
    parser = argparse.ArgumentParser(prog="python -m src.rune_solver.harness.eval_spin",
                                     description="Spinning-arrow evaluation (plan C11).")
    commands = parser.add_subparsers(dest="command", required=True)
    consistency = commands.add_parser("consistency", help="Failures and agreement of every candidate; reads no answers")
    consistency.add_argument("--data", required=True, type=Path, help="the staged data/runes folder; only read")
    consistency.add_argument("--runtime-fps", type=_positive_rate, default=None,
                             help=f"the distinct-frame rate C7's T6 measured (default {DEFAULT_RUNTIME_FPS:g})")
    consistency.add_argument("--out", type=Path, help="new report folder (default: <data>/eval_spin/<UTC stamp>)")
    args = parser.parse_args(list(argv))
    root = _repo_root() if repo_root is None else Path(repo_root)
    data = root / args.data
    out = root / args.out if args.out is not None else data / "eval_spin" / datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    chosen = tuple(all_candidates() if candidates is None else candidates)

    def stop(message: str) -> int:
        print(message, file=sys.stderr)
        return 2

    if not data.is_dir():
        return stop(f"--data folder not found: {data}")
    truth = data / TRUTH_DIR
    if not truth.is_dir():
        return stop(f"no {TRUTH_DIR} folder in {data}: {truth}")
    if out.exists():
        return stop(f"--out {out} already exists; choose a new folder")
    if not chosen:
        return stop("no candidates to run")
    span = load_spin_cases(truth, span=True)
    window = load_spin_cases(truth, span=False)
    for loaded in (span, window):
        if not is_successful(loaded):
            return stop(loaded.failure())
    if not span.unwrap():
        return stop(f"no spinning arrows in {truth}")
    burst = _burst_set(data, box_reader)
    if not is_successful(burst):
        return stop(burst.failure())
    burst_set, infos = burst.unwrap()
    sets = (
        CaseSet("span", "Every clip's spinning arrows, whole span (each arrow is a trial)", span.unwrap()),
        CaseSet("window", "Window only: the clips whose window was not cut short, for comparison", window.unwrap()),
        burst_set)
    for case_set in sets[:2]:
        for case in case_set.cases:
            infos.setdefault(case.clip_id, clip_info(data, case.clip_id, case.fps))
    runtime_fps = DEFAULT_RUNTIME_FPS if args.runtime_fps is None else args.runtime_fps
    report = consistency_report(chosen, sets, infos, runtime_fps, args.runtime_fps is not None)
    summary = summarise(report, data)
    written = _write_outputs(out, report, summary)
    if not is_successful(written):
        return stop(written.failure())
    print(summary, end="")
    print(f"report: {out / 'report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
