"""Replay saved outcome cases through the trip's own judging, `solve.judge_look` (DES-B5a 2.5, 2.8; C22 step O runs it).

    python -m src.rune_solver.harness.eval_outcome --cases DIR [--report PATH]

An outcome case is a folder `save_outcome_case` wrote (`saved_frames.py`): the minimap pictures one judging of an answer
went by, plus an `expected.txt` (`solved` or `failed`) a person put there. This tool finds every case under `--cases` (at
any depth, as `load_outcome_cases` does), judges each labelled case again, and says whether the answer equals the label. A
read is correct only when it equals the label exactly: `UNKNOWN` is wrong for both labels, and so is any other value (the
plan's bar, C22 step O). A case with no label is counted apart and not scored (nor replayed). Relative paths are taken
from the repo root. The tool sends no key, starts no capture and loads no model.

Exit 0 when every labelled case is read correctly, 1 when any is wrong, 2 when the tool could not run: a missing or bad
`--cases` folder (a bad `case.json` or `expected.txt`, a `case.json` in an older form, which lacks a key, or a folder
holding an `expected.txt` but no `case.json`; `load_outcome_cases` refuses each), no labelled case at all, a rune icon
that does not load, or a `--report` that exists already or cannot be written. The message goes to stderr and names the
path; the tool never ends in a traceback. The totals and one line per case go to stdout. `--report` writes the same as
JSON (the `--report` path's parent folders are made).

The replay is `judge_look` over the pictures from the case's `first_clear` on, each with its stamp and the dot of her that
the trip found on it (`dots`); the icon is looked for again, with the locator `main` loads now (`RuneLocator.from_files()`)
and `solve.rune_here`, as the trip did, so a changed icon or match bar shows here. The window's pictures before
`first_clear` judge nothing. A case whose judging ended before the look (a stop, a step that did not get her clear) has no
such picture and is `UNKNOWN`.

Each case is replayed with the settings its trip recorded in `case.json` as `read_params` (`OUTCOME_READ_FIELDS`; the
replay needs no other `RuneParams` field, so the others stay at their defaults). So a case is judged with the numbers that
made it, whatever `--param` values its run had, and cases of runs with different values can sit in one `--cases` folder.
The report holds each case's settings in its row.
"""

import argparse
import io
import json
import sys
from collections.abc import Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.rune_params import RuneParams
from src.rune_solver.saved_frames import EXPECTED_FILE, EXPECTED_LABELS, OutcomeCase, load_outcome_cases
from src.rune_solver.solve import Look, judge_look, rune_here
from src.rune_solver.spawn import RuneLocator

_REPO_ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class CaseRow:
    name: str  # the case folder's path relative to `--cases` (`OutcomeCase.name`)
    expected: str | None  # the label, `solved` or `failed`; None: not labelled
    read: str | None  # what the replay read (an `AttemptOutcome` value); None: not replayed (not labelled)
    detail: str  # the replay's detail ("" when not replayed)
    read_as: str  # what the trip's judging gave when the case was saved
    saved_detail: str  # the detail it gave then
    read_params: dict[str, int | float]  # the settings the case recorded; the replay used these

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


def _looks(case: OutcomeCase, locator: RuneLocator, spot_px: int) -> list[Look]:
    """The live judging's looks, the icon looked for again. A picture that cannot be matched is no look, as live."""
    looks: list[Look] = []
    for (minimap, t_ns), dot in zip(case.minimaps[case.first_clear:], case.dots, strict=True):
        found = locator.locate_all(minimap)
        if is_successful(found):
            looks.append(Look(t_ns, dot, rune_here(found.unwrap(), case.rune_pos, spot_px)))
    return looks


def _replay(case: OutcomeCase, locator: RuneLocator) -> CaseRow:
    if case.expected is None:
        return CaseRow(case.name, None, None, "", case.read_as, case.detail, case.read_params)
    params = replace(RuneParams(), **case.read_params)  # the settings its trip judged with
    outcome, detail = judge_look(_looks(case, locator, params.outcome_spot_px), case.rune_pos, params)
    return CaseRow(case.name, case.expected, outcome.value, detail, case.read_as, case.detail, case.read_params)


def evaluate(cases: Sequence[OutcomeCase], locator: RuneLocator) -> OutcomeReport:
    """Judge each labelled case again with the settings it recorded (`case.read_params`); a case with no label is counted
    apart. Never raises for a loaded case. To ask what other settings would have read, give `dataclasses.replace(case,
    read_params=...)` cases."""
    return OutcomeReport(tuple(_replay(case, locator) for case in cases))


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
        description="Judge saved rune outcome cases again and compare each read with its "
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
    report = evaluate(cases, locator.unwrap())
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
