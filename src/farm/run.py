"""One farm run from the command line (DES-B2b 2.7):

    python -m src.farm.run --map maps/<map>.csv --profile <profile file> (--looked-at <time.time()> | --watched)
                           [--laps N] [--minutes M] [--seed S] [--out DIR]

It presses keys in the game. `--looked-at` is the start with nobody at the PC: it needs a fresh look at both monitors (the
`time.time()` of that look), the proofs of `src.farm.start`, a PC nobody has touched for 10 minutes, measured movement
numbers and a map on which the camera stands still. For now it is always refused (H261, `BOT_TEST_SEEN` in `start.py`).

`--watched` is the start for a run that a person sits in front of and watches until it ends: none of these five is asked,
nor a limit from a profile without an attack. It never sends Alt+Tab, whatever focus the profile has: the person clicks the
game during the countdown. Every other check and every watch is as always. An agent that looks at
pictures is not such a person. An agent gives `--watched` only when Hong said in the same session that he is watching.

The farm file is the one beside the map's CSV. It must run as administrator, or F12 cannot stop it with the game in front.

Exit codes: 2 wrong arguments, 11 not an administrator, 5 a file or a setting is wrong (one `error:` line), 7 a
crash, else the run's.
"""

import argparse
import math
import sys
import traceback
from datetime import UTC, datetime
from pathlib import Path

from returns.pipeline import is_successful

from src.farm.needs_look import STATE_DIR
from src.farm.plan import farm_path_for
from src.farm.session import MOST_MINUTES, FarmSettings, make_farm_session
from src.profile.profile import load_profile
from src.route import runtime
from src.route.session import _print_line

RUNS = STATE_DIR / "runs"  # in the main checkout, beside the needs-a-look note, which names the run's folder
_COUNTDOWN_S = 5.0  # only with focus "manual": the profile's, or a watched run
_WATCHED = ("A watched run: Helix does not bring the game to the front. When it says \"Focus the game window\", click the "
            "title bar of the game, then take your hands off the mouse and the keyboard: any touch ends the run.")


def _map(text: str) -> Path:
    path = Path(text)
    if not path.name:  # "." or a drive: the farm file beside it would have no name
        raise argparse.ArgumentTypeError(f"must be the map's CSV file, not {text}")
    return path


def _laps(text: str) -> int:
    laps = int(text)
    if laps < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, not {laps}")
    return laps


def _minutes(text: str) -> float:
    minutes = float(text)
    if not 0 < minutes <= MOST_MINUTES:  # false for nan too
        raise argparse.ArgumentTypeError(f"must be above 0 and at most {MOST_MINUTES:g}, not {text}")
    return minutes


def _seed(text: str) -> int:
    seed = int(text)
    if seed < 0:
        raise argparse.ArgumentTypeError(f"must not be negative, not {seed}")
    return seed


def _looked_at(text: str) -> float:
    looked_at = float(text)
    if not math.isfinite(looked_at):
        raise argparse.ArgumentTypeError(f"must be a time.time() value, not {text}")
    return looked_at


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.farm.run", description="Farm on a map. It presses keys in the game; "
                                     "F12 stops it, and so does any touch of the mouse or the keyboard.")
    parser.add_argument("--map", type=_map, required=True, help="the map's CSV; its farm points lie beside it. "
                        "Without them she attacks once after every use of her "
                        "movement skill")
    parser.add_argument("--profile", type=Path, required=True, help="the character's profile file")
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--looked-at", type=_looked_at,
                     help="nobody is at the PC: time.time() of your look at both monitors just now")
    who.add_argument("--watched", action="store_true",
                     help="a person sits at the PC and watches this run until it ends (an agent that looks at pictures does "
                          "not count): the checks for a PC with nobody at it are left out, all others stay. Click the title "
                          "bar of the game during the countdown, then hands off: any touch ends the run. You watch this run "
                          "from the PC. Helix knows the game's bot test (Lie Detector) only from two pictures of other players. If "
                          "yours looks different, Helix may not notice it and goes on pressing keys. If you see such a "
                          "window, press F12.")
    parser.add_argument("--laps", type=_laps, help="stop after so many laps")
    parser.add_argument("--minutes", type=_minutes, help="stop after so many minutes (default: the profile's)")
    parser.add_argument("--seed", type=_seed, help="for the random timing (default: drawn; in session.json)")
    parser.add_argument("--out", type=Path, help="the run's folder (default: data/farm/runs/<UTC time>)")
    return parser


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # wrong arguments or --help: the code, not a raise
        return exc.code if isinstance(exc.code, int) else 2
    if not runtime.is_elevated():
        print(f"error: {runtime.NOT_ELEVATED_CLI_TEXT}", file=sys.stderr)
        return 11
    profile = load_profile(args.profile)  # for the class, which names the farm file
    if not is_successful(profile):
        return _refused(profile.failure())
    if args.watched:
        print(_WATCHED)
    try:
        made = make_farm_session(
            FarmSettings(profile=args.profile, map_csv=args.map, farm_file=farm_path_for(args.map, profile.unwrap().class_key),
                         out=args.out or RUNS / datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ"), laps=args.laps,
                         minutes=args.minutes, countdown_s=_COUNTDOWN_S, seed=args.seed, unattended=not args.watched,
                         looked_at=args.looked_at, focus="manual" if args.watched else None),
            runtime.SharedFrame(), capture_running=False, on_event=lambda event: None, log=_print_line, sigint=True)
        if not is_successful(made):
            return _refused(made.failure())
        return made.unwrap().run()
    except Exception:  # Python's own code for it is 1, which means "the link is gone" here
        traceback.print_exc()
        return 7


def _refused(why: str) -> int:
    print(f"error: {why}", file=sys.stderr)
    return 5


if __name__ == "__main__":
    sys.exit(main())
