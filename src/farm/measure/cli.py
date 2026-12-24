"""The one command body of the measurements in the game (DES-B9 2.6). Each presses keys in the game:

    python -m src.farm.measure.<tool> --map maps/<map>.csv --profile <profile file> --looked-at <time.time()>
                                      [--farm-file FILE] [--minutes 3] [--out DIR] [the tool's own]

It is a farm run with nobody at the PC whose walk is replaced by the measurement: `make_farm_session` with
`unattended=True`, and no way around it. So every start check comes before the first key, in the order of
`src.farm.run`, every watch goes on until the end, and all keys are let go on every way out. It asks nobody anything.

Exit codes, those of `src.farm.run`: 2 wrong arguments, 11 not an administrator, 5 a file or a setting is wrong, 7 a crash,
else the run's (0 also when the time was over first). What was measured is in `measure_<id>.json` in the run's folder,
also after a run that was cut short; no tool changes a profile, a farm file or a source file.
"""

import argparse
import json
import os
import sys
import traceback
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from returns.pipeline import is_successful

from src.farm.measure.toolkit import MeasureEnd, Tool
from src.farm.needs_look import STATE_DIR
from src.farm.plan import farm_path_for, read_farm_file
from src.farm.run import _looked_at, _map, _minutes, _refused
from src.farm.session import FarmSettings, MeasureParts, make_farm_session
from src.profile.profile import load_profile
from src.route import runtime
from src.route.session import _print_line

RUNS = STATE_DIR / "measure"  # in the main checkout
MINUTES = 3.0


class Results:
    """`measure_<id>.json`, written anew after every change, so a run that is cut short keeps what it has. `lines` are
    texts that a person or an agent copies into a data file by hand. Raises OSError."""

    def __init__(self, path: Path, head: dict[str, Any]) -> None:
        self.path = path
        self._all: dict[str, Any] = {**head, "complete": False, "results": {}, "lines": []}
        self._save()

    def put(self, name: str, value: object, *lines: str) -> None:
        self._all["results"][name] = value
        self._all["lines"] += lines
        self._save()

    def finish(self) -> None:
        self._all["complete"] = True
        self._save()

    def _save(self) -> None:
        part = self.path.with_suffix(".tmp")
        part.write_text(json.dumps(self._all, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
        os.replace(part, self.path)  # never half a file


@dataclass(frozen=True)
class Measurement:
    """One tool. `run` measures; it lets `MeasureEnd` through. `arguments` adds the tool's own."""

    id: str      # "M6"
    module: str  # "locks"
    about: str
    run: Callable[[Tool, Results, argparse.Namespace], None]
    arguments: Callable[[argparse.ArgumentParser], None] = lambda parser: None


def _parser(what: Measurement) -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog=f"python -m src.farm.measure.{what.module}", description=f"{what.about} It presses "
                                     "keys in the game, with nobody at the PC; any touch of the mouse or the keyboard ends it.")
    parser.add_argument("--map", type=_map, required=True, help="the map's CSV; its farm file lies beside it")
    parser.add_argument("--profile", type=Path, required=True, help="the character's profile file")
    parser.add_argument("--farm-file", type=Path, help="default, and the only one a run takes: the one beside the CSV")
    parser.add_argument("--looked-at", type=_looked_at, required=True,
                        help="time.time() of your look at both monitors just now")
    parser.add_argument("--minutes", type=_minutes, default=MINUTES, help=f"stop after so many minutes (default: {MINUTES:g})")
    parser.add_argument("--out", type=Path, help=f"the run's folder (default: data/farm/measure/<UTC time>-{what.id})")
    what.arguments(parser)
    return parser


def main(what: Measurement, argv: list[str] | None = None) -> int:
    try:
        args = _parser(what).parse_args(argv)
    except SystemExit as exc:  # wrong arguments or --help: the code, not a raise
        return exc.code if isinstance(exc.code, int) else 2
    if not runtime.is_elevated():
        print(f"error: {runtime.NOT_ELEVATED_CLI_TEXT}", file=sys.stderr)
        return 11
    loaded = load_profile(args.profile)
    if not is_successful(loaded):
        return _refused(loaded.failure())
    class_key = loaded.unwrap().class_key
    farm_file = args.farm_file or farm_path_for(args.map, class_key)
    read = read_farm_file(farm_file, class_key)
    if not is_successful(read):
        return _refused(read.failure())
    out = args.out or RUNS / f"{datetime.now(UTC).strftime('%Y-%m-%dT%H%M%SZ')}-{what.id}"

    def plan(parts: MeasureParts) -> None:
        results = Results(out / f"measure_{what.id}.json", {
            "measurement": what.id, "class_key": class_key, "level": parts.kit.level, "map": args.map.name})
        parts.run.log(f"the results are in {results.path}", False)
        try:
            what.run(Tool(parts, what.id, read.unwrap()), results, args)
        except MeasureEnd:
            return
        results.finish()

    try:
        made = make_farm_session(
            FarmSettings(profile=args.profile, map_csv=args.map, farm_file=farm_file, out=out, laps=None,
                         minutes=args.minutes, countdown_s=0.0, seed=None, unattended=True, looked_at=args.looked_at),
            runtime.SharedFrame(), capture_running=False, on_event=lambda event: None, log=_print_line, plan=plan,
            measurement=what.id, sigint=True)
        if not is_successful(made):
            return _refused(made.failure())
        return made.unwrap().run()
    except Exception:  # Python's own code for it is 1, which means "the link is gone" here
        traceback.print_exc()
        return 7
