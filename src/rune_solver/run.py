"""The supervised rune run CLI (plan task C20, contract R11): walk the rotation in the game, take every rune that shows.

    python -m src.rune_solver.run --map maps/fossil_foundry_2.csv --supervised [--class kanna] [--laps N] [--minutes M]
                                  [--seed S] [--out data/runes/runs/<UTC stamp>] [--record] [--param NAME=VALUE ...]

Start it from an administrator terminal, with Hong present (it sends keys into the running game).

Exit codes (R11; walk.py's list with the rune run's additions): 0 done · 1 run ended link_down (also a trip's link loss)
· 2 usage (no --supervised, a --laps below 1, a bad --minutes or --seed, a bad --param), an --out that already holds a
run or an attempt log, a trips folder that already exists, or a leg log or attempt log that cannot be opened · 3 no first
frame or no character found · 4 connect failed · 5 map, route graph, character icon, rune icon or either model's
weights failed to load · 6 run() returned a Failure · 7 run() raised an exception · 9 the stop control failed to start ·
10 the character was lost: a leg timed out with no move, it stood more than 6 px from every platform, or a trip that ended
lost was the last thing a --laps run did · 11 Helix is not running as administrator, so F12 could not stop the walk with
MapleStory in front (H82; the CLI does not relaunch itself, RT-FIX-1b) · 12 the minimap picture was bad for 10 s in a row
(H152; on a rotation leg or in a trip) · 13 the character did not reach a stop in 3 tries in a row (H153; rotation legs
only) · 14 a trip ended with no route to the rune (H157; this CLI only). 8 is the live link check's own code, never
`main`'s.

`main` is `walk.main`'s shape (`src/route/walk.py`): it checks its arguments (exit 2 before anything starts), then that the
process is elevated (11, whatever `HELIX_NO_ELEVATE` says), then runs `session.RunSession` over the seams below, with a
`RuneRunExtras` as the session's `extras` (R11). The seams are module-level functions read when `main` runs, so a test's
`setattr(run, ...)` reaches the run.

State of the build (C20 piece c, RUNE250-U27): this file holds the parser, `--param`, the refusals and the load
failures (exit 5 for the rune icon and both models, through `RuneRunExtras.prepare`). `RuneRunExtras`'s other methods,
the seams for the camera, the capture, the frames and the watch, and the docstring's "what goes where" and console
paragraphs are pieces d and e's (RUNE250-U28, RUNE250-U29): each of those methods raises `NotImplementedError`, so a run
that gets past `prepare` stops at the capture, before any link or key.

Where the plan is silent:
- The wording of every refusal that the plan does not give word for word. The walk's four checks (`--supervised`,
  `--laps`, `--minutes`, `--seed`) say what `walk.py` says, with "the rune run" for "walk" in the first; the `--param`
  refusals each name the argument they refuse and say why (`_parse_params`); the trips folder refusal names the folder.
- The `--param` checks run after `--seed` and before the `--out` checks (they need no file); an item is checked in this
  order: the `NAME=VALUE` form, the name, `retry_wait_s`, a repeated name, the value, its range. The value is parsed as
  the type of the field's default (`int` or `float`), so `int("2.5")` fails and `float("nan")` and `float("inf")` are
  refused as not finite.
- The trips folder is `_TRIPS_ROOT / <the stamp>`, the stamp `_RUNS_ROOT`'s default `--out` uses, whatever `--out` is.
- `--record` is accepted and does nothing: every run records (H62).
"""

import argparse
import dataclasses
import math
import secrets
import sys
import threading
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.link import BleLink
from src.route import runtime, session
from src.route.walker import BetweenLegs, Clock, PositionSource, RealClock, RunSummary
from src.rune_solver import attempt_log
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.spawn import RUNE_ICON, RUNE_MASK, RuneLocator
from src.rune_solver.spinning import SpinSolver, shipped_solver

_REPO = Path(__file__).resolve().parent.parent.parent
_RUNS_ROOT = _REPO / "data" / "runes" / "runs"
_TRIPS_ROOT = _REPO / "data" / "runes" / "trips"
_countdown_s = 5.0

# --param: the fields that take 0 (reach_px, same_platform_px and outcome_spot_px are distances, 0 is "dead on"), the one
# that takes any value (a signed offset), and the one the spec fixes (specC:L15; N4 B14). Every other field is above 0.
_ZERO_OK = frozenset({"reach_px", "same_platform_px", "outcome_spot_px"})
_ANY_VALUE = frozenset({"rune_dy_px"})
_FIXED = "retry_wait_s"
_UNBUILT = "not built yet: C20 piece d or e (RUNE250-U28, RUNE250-U29)"


# ---- seams (tests monkeypatch these) ----------------------------------------------------------------------------------

def _wait_first_frame(shared, timeout_s: float) -> Result[None, str]:
    return runtime.wait_first_frame(shared, timeout_s)


def _make_positions(shared) -> PositionSource | Failure[str]:
    return runtime.make_positions(shared)


def _make_link():
    return BleLink()


def _make_clock() -> Clock:
    return RealClock()


def _make_stop_control(on_stop: Callable[[], None], *, log: Callable[[str], None]):
    return runtime.StopControl(on_stop, log=log)


def _is_elevated() -> bool:
    return runtime.is_elevated()


def _load_locator() -> Result[RuneLocator, str]:
    return RuneLocator.from_files(RUNE_ICON, RUNE_MASK)


def _load_detectors() -> Result[tuple[PanelDetector, ArrowDetector], str]:
    """The panel detector, then the arrow detector; a `Failure` names the one that failed (`prepare` cannot know)."""
    panel = PanelDetector.load()
    if not is_successful(panel):
        return Failure(f"panel weights: {panel.failure()}")
    arrow = ArrowDetector.load()
    if not is_successful(arrow):
        return Failure(f"arrow weights: {arrow.failure()}")
    return Success((panel.unwrap(), arrow.unwrap()))


# ---- the run's extras (R11) -------------------------------------------------------------------------------------------

class RuneRunExtras:
    """`session.RunExtras` for this CLI (R11). Piece c builds the constructor, `prepare` and an empty `cleanup`; every
    other method is piece d's or e's and raises `NotImplementedError`, so a run cannot get past the capture before they
    exist (`start_capture` is the session's first step after `prepare`: no link, no key).

    `load_locator` and `load_detectors` are the module's seams, handed in when `main` runs. `params`, `overrides` and
    `trips` are kept for pieces d and e (`attach`'s trip, `session_keys`).
    """

    def __init__(self, params: RuneParams, overrides: Mapping[str, int | float], trips: Path, *,
                 load_locator: Callable[[], Result[RuneLocator, str]],
                 load_detectors: Callable[[], Result[tuple[PanelDetector, ArrowDetector], str]]) -> None:
        self._params = params
        self._overrides = dict(overrides)
        self._trips = trips
        self._load_locator = load_locator
        self._load_detectors = load_detectors
        self._locator: RuneLocator | None = None
        self._panel: PanelDetector | None = None
        self._arrow: ArrowDetector | None = None
        self._spin: SpinSolver | None = None

    def prepare(self) -> Result[None, str]:
        """The rune icon, then both models, then the shipped spinning solver; a `Failure` names what failed (exit 5)."""
        located = self._load_locator()
        if not is_successful(located):
            return Failure(f"rune icon: {located.failure()}")
        detectors = self._load_detectors()
        if not is_successful(detectors):
            return Failure(detectors.failure())  # the seam names the model (`panel weights:` or `arrow weights:`)
        self._locator = located.unwrap()
        self._panel, self._arrow = detectors.unwrap()
        self._spin = shipped_solver()  # R6: returns a SpinSolver and cannot fail
        return Success(None)

    def cleanup(self, phase: Literal["after_keys", "after_logs"]) -> list[tuple[str, Callable[[], object]]]:
        """Nothing has been started that needs closing yet: pieces d and e add the watch and the rune log (R11)."""
        return []

    def start_capture(self, shared) -> None:
        raise NotImplementedError(_UNBUILT)

    def open(self, out: Path) -> Result[None, str]:
        raise NotImplementedError(_UNBUILT)

    def between_legs(self, ev: BetweenLegs) -> None:
        raise NotImplementedError(_UNBUILT)

    def attach(self, parts: session.RunParts) -> None:
        raise NotImplementedError(_UNBUILT)

    def on_stop(self) -> None:
        raise NotImplementedError(_UNBUILT)

    def session_keys(self) -> dict:
        raise NotImplementedError(_UNBUILT)

    def before_countdown(self) -> None:
        raise NotImplementedError(_UNBUILT)

    def after_walk(self) -> None:
        raise NotImplementedError(_UNBUILT)

    def end_reason(self, summary: RunSummary) -> str | None:
        raise NotImplementedError(_UNBUILT)

    def stop_keys(self) -> dict:
        raise NotImplementedError(_UNBUILT)


# ---- main -------------------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.run",
        description="Walk the map's rotation in the game through the board and take every rune that shows. F12 stops.")
    parser.add_argument("--map", type=Path, required=True, help="map CSV (for example maps/fossil_foundry_2.csv)")
    parser.add_argument("--supervised", action="store_true", help="required: someone watches the run")
    parser.add_argument("--class", dest="character", choices=sorted(session.CLASSES), default="kanna")
    parser.add_argument("--laps", type=int, default=None, help="stop after N laps, at least 1 (default: until stopped)")
    parser.add_argument("--minutes", type=float, default=None, help="stop after M minutes of walking")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None, help="run folder (default data/runes/runs/<UTC stamp>)")
    parser.add_argument("--record", action="store_true", help="accepted for older commands; every run records")
    parser.add_argument("--param", action="append", default=[], metavar="NAME=VALUE",
                        help="set a RuneParams field for this run (repeatable; retry_wait_s cannot be set)")
    return parser


def _parse_params(items: Sequence[str]) -> tuple[dict[str, int | float], str | None]:
    """The `--param` overrides, or (`{}`, the text of the first refusal). Each value is parsed as the type of the field's
    default, and must be finite; `rune_dy_px` takes any value, `_ZERO_OK` fields at least 0, the others above 0."""
    defaults = RuneParams()
    names = [field.name for field in dataclasses.fields(RuneParams)]
    overrides: dict[str, int | float] = {}
    for item in items:
        name, equals, text = item.partition("=")
        if not equals:
            return {}, f"--param {item!r} must be NAME=VALUE"
        if name not in names:
            return {}, f"--param {name}: not a rune parameter (the names are {', '.join(names)})"
        if name == _FIXED:
            return {}, f"--param {name} cannot be changed: the rune design fixes the wait after a failed solve at {getattr(defaults, name):g} s"
        if name in overrides:
            return {}, f"--param {name} given more than once"
        kind = type(getattr(defaults, name))
        try:
            value = kind(text)
        except ValueError:
            return {}, f"--param {name}={text}: must be {'a whole number' if kind is int else 'a number'}"
        if isinstance(value, float) and not math.isfinite(value):  # an int is finite; math.isfinite would overflow on a huge one
            return {}, f"--param {name}={text}: must be finite"
        if name not in _ANY_VALUE:
            if name in _ZERO_OK and value < 0:
                return {}, f"--param {name}={text}: must be at least 0"
            if name not in _ZERO_OK and value <= 0:
                return {}, f"--param {name}={text}: must be above 0"
        overrides[name] = value
    return overrides, None


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse error or --help: return its code, do not raise
        return exc.code if isinstance(exc.code, int) else 2

    if not args.supervised:
        print("error: the rune run sends keys to the game; run it only while you watch, with --supervised",
              file=sys.stderr)
        return 2
    if args.laps is not None and args.laps < 1:  # B19-R M3: a typo used to walk one approach leg
        print(f"error: --laps must be at least 1, got {args.laps}", file=sys.stderr)
        return 2
    minutes = args.minutes
    if minutes is not None and not (math.isfinite(minutes) and 0 < minutes <= threading.TIMEOUT_MAX / 60):
        print(f"error: --minutes must be finite, above 0 and at most {threading.TIMEOUT_MAX / 60:g}, got {minutes!r}",
              file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else secrets.randbits(64)
    try:
        np.random.SeedSequence(seed)
    except (ValueError, TypeError) as exc:  # numpy rejects a negative seed
        print(f"error: --seed must be a non-negative integer, got {seed!r} ({exc})", file=sys.stderr)
        return 2
    overrides, refused = _parse_params(args.param)
    if refused is not None:
        print(f"error: {refused}", file=sys.stderr)
        return 2
    params = dataclasses.replace(RuneParams(), **overrides)

    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")  # one stamp: the default --out and the trips folder
    out: Path = args.out if args.out is not None else _RUNS_ROOT / stamp
    trips = _TRIPS_ROOT / stamp
    checked = runtime.check_out(out, session.OUT_FILES + (attempt_log.ATTEMPTS_FILE,))
    if not is_successful(checked):
        print(f"error: {checked.failure()}", file=sys.stderr)
        return 2
    if trips.exists():
        print(f"error: {trips} already exists; wait one second and start again (the folder is named after the second the run starts)", file=sys.stderr)
        return 2

    if not _is_elevated():  # no relaunch here (RT-FIX-1b): the operator starts this from an administrator terminal
        print(f"error: {runtime.NOT_ELEVATED_CLI_TEXT}", file=sys.stderr)
        return 11

    extras = RuneRunExtras(params, overrides, trips, load_locator=_load_locator, load_detectors=_load_detectors)
    settings = session.RunSettings(map_csv=args.map, character=args.character, laps=args.laps, minutes=minutes,
                                   countdown_s=_countdown_s, seed=seed, out=out)
    return session.RunSession(
        settings, runtime.SharedFrame(), on_event=lambda event: None, make_positions=_make_positions,
        wait_first_frame=_wait_first_frame, make_link=_make_link, make_clock=_make_clock,
        make_stop=_make_stop_control, start_capture=extras.start_capture, sigint=True, extras=extras).run()


if __name__ == "__main__":
    sys.exit(main())
