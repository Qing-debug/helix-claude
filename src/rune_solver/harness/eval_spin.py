"""Spinning-arrow evaluation (plan task C11): the scoring engine, steps 1-3, piece 1 of 2.

`score` runs one candidate on spinning cases against Hong's answers and gives a `Tally` at both rates (the video's own
frame rate, and the runtime rate, where every k-th frame is kept, `stride`); `choose_by_answers` and `choose_label_free`
are the two choice functions of step 2. Pure: no file is read here. Candidates are `SpinSolver`s (src/rune_solver/
spinning.py); a candidate that cannot read a series is a Failure and counts as wrong.
"""

import hashlib
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Final

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries
from src.rune_solver.spin_cases import Answers, SpinCase
from src.rune_solver.spinning import SpinSolver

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
class Tally:
    """A candidate's score at both rates. Each spinning arrow with an answer row is one trial; a Failure is wrong.

    `unanswered` arrows have no answer row and are not trials. `unmatched_lines` are the answers.csv lines that matched
    no clip (`Answers.unmatched_lines`): carried here so that no scored run can drop them (review C205-U4P1-R fyi)."""

    correct: int
    total: int
    correct_runtime: int
    total_runtime: int
    failures: int
    failures_runtime: int
    unanswered: int
    unmatched_lines: tuple[int, ...]


def score(solver: SpinSolver, cases: Sequence[SpinCase], answers: Answers,
          runtime_fps: float = DEFAULT_RUNTIME_FPS) -> Tally:
    """Score `solver` on `cases` against `answers`, at the video's frame rate and at `runtime_fps`.

    Decision H127: every spinning arrow with an answer row is a trial, whatever its clip's `solved` column says and
    whether or not the clip is flagged (`solved` is information only; a flagged clip is for Hong to recheck, not removed).
    """
    correct = correct_runtime = total = failures = failures_runtime = unanswered = 0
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
    return Tally(correct=correct, total=total, correct_runtime=correct_runtime, total_runtime=total,
                 failures=failures, failures_runtime=failures_runtime, unanswered=unanswered,
                 unmatched_lines=tuple(answers.unmatched_lines))


def describe_tally(tally: Tally) -> str:
    """One line for a summary: both rates, the Failures, the unanswered arrows and any answers.csv lines with no clip."""
    parts = [f"{tally.correct}/{tally.total} at the video rate, {tally.correct_runtime}/{tally.total_runtime} at the "
             f"runtime rate ({AGAINST_HONG})",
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
    """The candidate with the highest runtime-rate accuracy on `tune_cases`; ties by fewer runtime-rate Failures, then
    by the order of `candidates` (pass `all_candidates()`). Fixed here, before any scoring (plan C11 step 2)."""
    if not candidates:
        return Failure("no candidates to choose from")
    best: tuple[float, int, int] | None = None
    chosen = candidates[0]
    for order, candidate in enumerate(candidates):
        tally = score(candidate, tune_cases, answers, runtime_fps)
        accuracy = tally.correct_runtime / tally.total_runtime if tally.total_runtime else 0.0
        key = (-accuracy, tally.failures_runtime, order)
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
