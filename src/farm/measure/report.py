"""`python -m src.farm.measure.report <run folder> [--all]`: the judgement of a run from its files (DES-B9 2.5).

It reads `farm_summary.json`; a run that left none (a crash, a killed process) gets one built from its other files, with
no end report. It prints at most 60 lines unless `--all`. Exit 0 no bad check, 1 at least one, 2 the folder cannot be
read.
"""

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from src.farm.summary import SUMMARY, Line, summarize_run, write_summary

MAX_LINES = 60
_ORDER = {"bad": 0, "unknown": 1, "ok": 2}
_HUMAN = ("A device that is not the board was used. When it was Hong, this line is the check of his touch that the "
          "phase 1 gate asks for.")


def _shown(value: object, unit: str = "") -> str:
    return "not known" if value is None else f"{value}{unit}"


def report_lines(summary: Line, note: str, everything: bool) -> list[str]:
    checks = sorted(summary["checks"], key=lambda check: _ORDER[check["result"]])
    keys = next(check for check in checks if check["name"] == "keys_released")
    release = summary["release"] or {}
    total = sum(value or 0 for value in summary["seconds"].values())
    parts = ", ".join(f"{name} {value / total:.0%}" for name, value in summary["seconds"].items()
                      if value is not None and total) or summary["seconds_note"]
    lines = [note] if note else []
    lines += [f"end: {_shown(summary['reason'])} (code {_shown(summary['code'])}, "
              f"source {_shown(summary['trigger_source'])}) {summary['detail'] or ''}".rstrip(),
              f"keys: {keys['value']}" + (f" {_HUMAN}" if release.get("source") == "human_input" else ""),
              f"EXP: {_shown(summary['exp_gained'])} gained, {_shown(summary['exp_per_hour'])} an hour "
              f"({_shown(summary['exp_per_hour_plain'])} without runes) {summary['exp_note']}".rstrip(),
              f"time: {_shown(summary['minutes'], ' min')}: {parts}",
              f"laps {_shown(summary['laps'])}, legs {_shown(summary['legs'])} "
              f"({_shown(summary['legs_failed'])} not reached)"]
    lines += [f"{c['result'].upper():7} {c['name']}: {c['value']} [{c['limit']}]" for c in checks]
    timeline = summary["timeline"]
    room = MAX_LINES - len(lines)
    if not everything and len(timeline) > room:
        head = (room - 1) // 2
        left_out = len(timeline) - (room - 1)
        timeline = [*timeline[:head], f"({left_out} lines left out; --all shows them)",
                    *timeline[head + left_out:]]
    return [" ".join(line.split("\n")) for line in [*lines, *timeline]]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.report", description="Judge a farm run.")
    parser.add_argument("folder", type=Path, help="the run's folder")
    parser.add_argument("--all", action="store_true", help="the whole timeline")
    args = parser.parse_args(argv)
    path = args.folder / SUMMARY
    note = ""
    try:
        try:
            summary = json.loads(path.read_text(encoding="utf-8"))
            lines = report_lines(summary, note, args.all)
        except (FileNotFoundError, ValueError, KeyError, TypeError) as error:  # none, or one that a power cut spoiled
            summary = summarize_run(args.folder, None, None)
            note = (f"{'no' if isinstance(error, FileNotFoundError) else 'unreadable'} {SUMMARY}: "
                    "built from the run's files, without an end report")
            try:
                write_summary(args.folder, summary)
            except OSError as problem:  # a full disk must not hide the judgement
                note += f"; it could not be saved: {problem}"
            lines = report_lines(summary, note, args.all)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"cannot read {args.folder}: {error}", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # a console that cannot show a name
    print("\n".join(lines))
    return int(any(check["result"] == "bad" for check in summary["checks"]))


if __name__ == "__main__":
    sys.exit(main())
