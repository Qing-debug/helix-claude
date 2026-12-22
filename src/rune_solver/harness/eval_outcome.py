"""Replay saved outcome cases through the real `read_outcome` (plan task C17 part c, build unit U21; C22 step O runs it).

    python -m src.rune_solver.harness.eval_outcome --cases DIR [--report PATH]

An outcome case is a folder `save_outcome_case` wrote (`saved_frames.py`): what one `read_outcome` saw after the arrow
keys, plus an `expected.txt` (`solved` or `failed`) a person put there. This tool finds every case under `--cases` (at
any depth, as `load_outcome_cases` does), reads each labelled case again with the locator and the panel detector it
loads now, and says whether the read equals the label. A read is correct only when it equals the label exactly: `UNKNOWN`
is wrong for both labels, and so is any other value (the plan's bar, C22 step O). A case with no label is counted apart
and not scored (nor replayed). Relative paths are taken from the repo root. The tool sends no key and starts no capture.

Exit 0 when every labelled case is read correctly, 1 when any is wrong, 2 when the tool could not run: a missing or bad
`--cases` folder (a bad `case.json` or `expected.txt`, a `case.json` without `read_params`, which is a case saved before
cases recorded their settings, or a folder holding an `expected.txt` but no `case.json`; `load_outcome_cases` refuses
each), no labelled case at all, a model that does not load, or a `--report` that exists already or cannot be written.
The message goes to stderr and names the path; the tool never ends in a traceback. The totals and one line per case go
to stdout. `--report` writes the same as JSON (the `--report` path's parent folders are made).

The replay is `read_outcome` itself, over three stand-ins built from the saved case:
- `ReplayClock` starts at the case's `t_keys_done_ns`, and its `sleep` moves time on, so the window of the live read
  (`outcome_window_s` after the keys) is the window of the replay and the replay takes no real time.
- `ReplayShared.minimap_frame` is the saved minimap with the latest stamp at or before the clock (None before the
  first), and the same object while it stays the latest, so `read_outcome`'s frame-identity rule (C14) sees a new frame
  exactly when a new saved one is due. A look is stamped when the live read took it, and the replay polls at
  `outcome_poll_s` with no matching time, so it takes each look at the first poll at or after its stamp, up to one poll
  later than the live read did.
- `ReplayFrames.full_frame` is the saved panel frame, or a `Failure` "no panel frame saved" (the read then ends
  `UNKNOWN`, as it did live when the grab failed).
An `AttemptResult` with `outcome=None`, the case's `panel_xyxy`, `t_keys_done_ns` and times stands in for the attempt.
The panel check runs the panel detector again on the saved panel frame. The locator and the detector are the ones
`main` loads now (`RuneLocator.from_files()`, `PanelDetector.load()`).

Each case is replayed with the four outcome-reader settings its trip recorded in `case.json` as `read_params`
(`outcome_window_s`, `gone_frames`, `outcome_poll_s`, `outcome_spot_px`; no other `RuneParams` field is read by
`read_outcome`, so the others stay at their defaults). A case is read by the reader that made it, whatever `--param`
values its run had, and cases of runs with different values can sit in one `--cases` folder. A case with no `read_params`
is refused (exit 2): it was saved before cases recorded their settings. The report holds each case's settings in its row.
"""

import argparse
import io
import json
import sys
import threading
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.detector import PanelDetector
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.saved_frames import EXPECTED_FILE, EXPECTED_LABELS, OutcomeCase, load_outcome_cases
from src.rune_solver.solve import PANEL_SAME_IOU, AttemptResult, read_outcome
from src.rune_solver.spawn import RuneLocator

_NS_PER_S = 1_000_000_000
_REPO_ROOT = Path(__file__).resolve().parents[3]


class ReplayClock:
    """A `Clock` on replay time: `now_ns` is where the replay is, and `sleep` moves it on without waiting."""

    def __init__(self, start_ns: int) -> None:
        self.now = start_ns

    def now_ns(self) -> int:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += round(seconds * _NS_PER_S)


class ReplayShared:
    """What `read_outcome` takes of `SharedInfo` (`minimap_frame_lock`, `minimap_frame`), replayed from a case's
    saved minimaps: the one with the latest stamp at or before the clock, the same object while it stays the latest,
    None before the first is due."""

    def __init__(self, minimaps: Sequence[tuple[np.ndarray, int]], clock: ReplayClock) -> None:
        self.minimap_frame_lock = threading.Lock()
        self._minimaps = tuple(minimaps)
        self._clock = clock

    @property
    def minimap_frame(self) -> np.ndarray | None:
        due = [(t_ns, index) for index, (_, t_ns) in enumerate(self._minimaps) if t_ns <= self._clock.now]
        return self._minimaps[max(due)[1]][0] if due else None


class ReplayFrames:
    """A `FrameSource` (R5) for the panel check: `full_frame` gives the case's saved panel frame."""

    def __init__(self, panel_frame: tuple[np.ndarray, int] | None) -> None:
        self._panel_frame = panel_frame

    def full_frame(self) -> Result[tuple[np.ndarray, int], str]:
        if self._panel_frame is None:
            return Failure("no panel frame saved")
        return Success(self._panel_frame)

    def burst(self, region: tuple[int, int, int, int], duration_s: float) -> Result[tuple[tuple[np.ndarray, int], ...], str]:
        return Failure("a replay has no burst frames")  # read_outcome never asks for one


@dataclass(frozen=True)
class CaseRow:
    name: str  # the case folder's path relative to `--cases` (`OutcomeCase.name`)
    expected: str | None  # the label, `solved` or `failed`; None: not labelled
    read: str | None  # what the replay read (an `AttemptOutcome` value); None: not replayed (not labelled)
    detail: str  # the replay's detail ("" when not replayed)
    read_as: str  # what the read gave when the case was saved
    saved_detail: str  # the detail it gave then
    read_params: dict[str, int | float]  # the four outcome-reader settings the case recorded; the replay used these

    @property
    def correct(self) -> bool | None:
        """None for a case with no label; else True only when the replay's read equals the label exactly."""
        return None if self.expected is None else self.read == self.expected


@dataclass(frozen=True)
class OutcomeReport:
    rows: tuple[CaseRow, ...]  # in the order of the cases given (`load_outcome_cases` sorts them)

    @property
    def correct(self) -> int:
        return sum(1 for row in self.rows if row.correct is True)

    @property
    def wrong(self) -> int:
        return sum(1 for row in self.rows if row.correct is False)

    @property
    def unlabelled(self) -> int:
        return sum(1 for row in self.rows if row.correct is None)


def _replay(case: OutcomeCase, locator: RuneLocator, a: PanelDetector) -> CaseRow:
    if case.expected is None:
        return CaseRow(case.name, None, None, "", case.read_as, case.detail, case.read_params)
    params = replace(RuneParams(), **case.read_params)  # the settings its trip's live read used
    clock = ReplayClock(case.t_keys_done_ns)
    result = AttemptResult(
        outcome=None, read=None, pressed=None, detail="", spinning_method=None, accuracy_unverified=False,
        panel_xyxy=case.panel_xyxy, burst=(), burst_region=None, t_space_ns=case.t_space_ns, t_panel_ns=case.t_panel_ns,
        t_read_ns=None, t_keys_done_ns=case.t_keys_done_ns)
    read = read_outcome(ReplayShared(case.minimaps, clock), locator, ReplayFrames(case.panel_frame), a, result,
                        case.rune_pos, clock, threading.Event(), params)
    return CaseRow(case.name, case.expected, read.outcome.value, read.detail, case.read_as, case.detail, case.read_params)


def evaluate(cases: Sequence[OutcomeCase], locator: RuneLocator, a: PanelDetector) -> OutcomeReport:
    """Replay each labelled case through `read_outcome` with the settings the case recorded (`case.read_params`); a case
    with no label is counted apart. Never raises for a case (`read_outcome` raises only for a caller bug, and a loaded
    case always has what it needs). To ask what other settings would have read, give `dataclasses.replace(case,
    read_params=...)` cases."""
    return OutcomeReport(tuple(_replay(case, locator, a) for case in cases))


def _line(row: CaseRow) -> str:
    if row.expected is None:
        return f"not labelled  {row.name}: saved as {row.read_as} ({row.saved_detail})"
    if row.correct:
        return f"ok             {row.name}: expected {row.expected}, read {row.read} ({row.detail})"
    return (f"WRONG          {row.name}: expected {row.expected}, read {row.read} ({row.detail}); "
            f"saved as {row.read_as} ({row.saved_detail})")


def _totals(report: OutcomeReport) -> str:
    return (f"{report.correct + report.wrong} labelled: {report.correct} correct, {report.wrong} wrong; "
            f"{report.unlabelled} not labelled (not scored)")


def _report_json(report: OutcomeReport, cases: Path) -> dict:
    return {
        "cases": str(cases), "labelled": report.correct + report.wrong, "correct": report.correct,
        "wrong": report.wrong, "unlabelled": report.unlabelled, "pass": report.wrong == 0,
        "panel_same_iou": PANEL_SAME_IOU,
        "results": [{"name": row.name, "expected": row.expected, "read": row.read, "detail": row.detail,
                     "correct": row.correct, "read_as": row.read_as, "saved_detail": row.saved_detail,
                     "read_params": row.read_params}
                    for row in report.rows],
    }


def _write_report(path: Path, report: dict) -> Result[None, str]:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as stream:  # "x": a file that appeared since the check is never overwritten
            stream.write(json.dumps(report, indent=1) + "\n")
    except OSError as error:  # FileExistsError is one
        return Failure(f"cannot write the report {path}: {error}")
    return Success(None)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.eval_outcome",
        description="Replay saved rune outcome cases through the outcome reader and compare each read with its "
                    "expected.txt (solved or failed). Sends no keys. Relative paths are taken from the repo root. "
                    "Exit 0: every labelled case read correctly; 1: a labelled case read wrongly; 2: could not run.")
    parser.add_argument("--cases", required=True, type=Path,
                        help="the folder holding the outcome cases (any depth; a case is a folder with a case.json)")
    parser.add_argument("--report", type=Path,
                        help="write the result as JSON to this new file (an existing file is refused)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry (`argv` None: the command line). Exit codes in the module docstring."""
    if argv is None:
        for stream in (sys.stdout, sys.stderr):  # a case folder in another script must not turn a line into a traceback
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(errors="backslashreplace")
        argv = sys.argv[1:]
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as stop:  # argparse exits on a bad command line (code 2) and on --help (0)
        return stop.code if isinstance(stop.code, int) else 2
    cases_dir = _REPO_ROOT / args.cases
    report_path = _REPO_ROOT / args.report if args.report is not None else None
    if report_path is not None and report_path.exists():
        print(f"--report {report_path} already exists; choose a new file", file=sys.stderr)
        return 2
    loaded = load_outcome_cases(cases_dir)
    if not is_successful(loaded):
        print(loaded.failure(), file=sys.stderr)
        return 2
    cases = loaded.unwrap()
    if not any(case.expected is not None for case in cases):
        print(f"no labelled case under {cases_dir}: {len(cases)} outcome case(s) found; a case is labelled by an "
              f"{EXPECTED_FILE} holding {' or '.join(repr(label) for label in EXPECTED_LABELS)}", file=sys.stderr)
        return 2
    locator = RuneLocator.from_files()
    if not is_successful(locator):
        print(f"cannot load the rune icon locator: {locator.failure()}", file=sys.stderr)
        return 2
    panel = PanelDetector.load()
    if not is_successful(panel):
        print(f"cannot load the Stage A panel detector: {panel.failure()}", file=sys.stderr)
        return 2
    report = evaluate(cases, locator.unwrap(), panel.unwrap())
    for row in report.rows:
        print(_line(row))
    print(_totals(report))
    if report_path is not None:
        written = _write_report(report_path, _report_json(report, cases_dir))
        if not is_successful(written):
            print(written.failure(), file=sys.stderr)
            return 2
        print(f"report: {report_path}")
    return 0 if report.wrong == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
