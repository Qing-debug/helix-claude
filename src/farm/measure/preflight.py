"""The check before every run in the game (DES-B6b 2.8). The sheet around it: docs/superpowers/in-game-session.md.

    python -m src.farm.measure.preflight --minutes M --watched [--look FILE.png]             somebody watches the run
    python -m src.farm.measure.preflight --minutes M [--gate] [--look FILE.png] [--result FILE]   nobody is at the PC
    python -m src.farm.measure.preflight --forget FILE.png                                   deletes such a picture

One line per point: `ok`, or `NO` with what to do. It presses no key, opens no board and no window, and asks Windows for no
window and no program (H56). With `--watched` it then asks on its console what no program here can know. Only the person
who will watch the run answers that, never an agent, so it takes answers only from a real console.

`--look` saves a picture of both monitors, also when a point says NO, and prints the `looked_at=` that a start with nobody
at the PC wants. `--gate`: this run decides whether longer ones are allowed, so more tested hours are needed.

Exit 0 every point is ok, 1 not, 2 wrong use.
"""

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

from PIL import Image, ImageGrab
from PIL.PngImagePlugin import PngImageFile, PngInfo
from returns.pipeline import is_successful
from returns.result import Result

from src.farm import start
from src.farm.human_input import idle_seconds
from src.farm.measure.false_alarms import RESULT, ROOT, reader_sum
from src.farm.needs_look import STATE_DIR
from src.farm.start import IDLE_NEEDED_S, proofs_done, refuse_start
from src.route import runtime

BUDGET = STATE_DIR / "budget" / RESULT  # keep `set.json` of the false-alarm budget in the same folder
GB_PER_HOUR, GB_SPARE = 5.0, 5.0  # the pictures of a run (DES-B1a)
GATE_FACTOR, GATE_MOVING = 5.0, 2.0  # so many times a gate run's length without a false alarm; so many of them moving
FORGET_S = 24 * 3600.0

_MARK = ("Software", "helix preflight")
_POWER = (("the monitors never turn off", "SUB_VIDEO", "VIDEOIDLE", "Turn off my screen after"),
          ("the PC never sleeps", "SUB_SLEEP", "STANDBYIDLE", "Make my device sleep after"))
QUESTIONS = (
    ("Are you sitting at this PC, and will you watch the game until the run ends? Helix knows the game's bot test (Lie "
     "Detector) only from two pictures of other players. If yours looks different, Helix may not notice it and goes on "
     "pressing keys. Then press F12 at once.", "start only when you can watch the whole run"),
    ("Is the game on the monitor Helix looks at (the second one), with the minimap open and whole? And does nothing lie over "
     "the game: no other program, no inventory, no big map, no chat open for typing?",
     "make the game free, then start this again"),
    ("Does your character stand on the farm map, on a platform and not on a rope, with HP and MP full?",
     "put the character there, then start this again"),
    ("Is no other player on the map (no other player's dot on the minimap)?", "wait until you are alone, or change channel"),
    ("Is the pet out, and do you have enough potions on the keys your profile uses?", "do that, then start this again"),
)

Point = tuple[str, str | None]  # what is asked; None = ok, else what is wrong and what to do


class _WrongUse(Exception):
    """Exit 2."""


def _power(sub: str, setting: str) -> bytes:
    return subprocess.run(["powercfg", "/query", "SCHEME_CURRENT", sub, setting], capture_output=True, timeout=10,
                          creationflags=subprocess.CREATE_NO_WINDOW).stdout


def _ask(question: str) -> str | None:
    """None = there is no person at this console."""
    if not sys.stdin.isatty():
        return None
    try:
        return input(f"\n{question}\ny/n: ")
    except EOFError:
        return None


@dataclass(frozen=True)
class Parts:
    """What a test replaces."""

    elevated: Callable[[], bool] = runtime.is_elevated
    idle: Callable[[], float | None] = idle_seconds
    free: Callable[[Path], int] = lambda folder: shutil.disk_usage(folder).free
    power: Callable[[str, str], bytes] = _power
    grab: Callable[[], Image.Image] = lambda: ImageGrab.grab(all_screens=True)
    ask: Callable[[str], str | None] = _ask
    state_dir: Path = STATE_DIR


# --- the points --------------------------------------------------------------------------------------------------------

def _points(args: argparse.Namespace, parts: Parts) -> Iterator[Point]:
    yield "this terminal runs as administrator", None if parts.elevated() else (
        "open PowerShell with \"Run as administrator\": without it F12 cannot stop the run")
    yield "the last run's end has been looked at", _why(refuse_start(
        unattended=False, looked_at=None, state_dir=parts.state_dir))
    needed = GB_SPARE + GB_PER_HOUR * args.minutes / 60
    free = parts.free(Path(parts.state_dir.anchor)) / 1e9
    yield f"{needed:.1f} GB free for the pictures", None if free >= needed else f"only {free:.1f} GB are free: make room"
    for what, sub, setting, where in _POWER:
        yield what, _never(parts.power, sub, setting, where)
    if args.watched:
        return
    yield "the five proofs", _why(proofs_done(parts.state_dir))
    yield "nobody has used the PC for 10 minutes", _in_use(parts.idle())
    yield "the false-alarm budget", _budget(args.result, args.minutes, gate=args.gate)
    yield "the bot test (Lie Detector) is known from Hong's own game", None if start.BOT_TEST_SEEN else (
        "Helix knows it only from pictures of other players, so no run without a person who watches (H261)")


def _why(answer: Result[None, str]) -> str | None:
    return None if is_successful(answer) else answer.failure()


def _in_use(idle_s: float | None) -> str | None:
    if idle_s is None:
        return "Windows does not say when it was last used; try again in a minute"
    left = IDLE_NEEDED_S - idle_s
    return None if left <= 0 else f"wait {math.ceil(left / 60)} more minutes, without mouse and keyboard"


def _never(power: Callable[[str, str], bytes], sub: str, setting: str, where: str) -> str | None:
    """The last two hex numbers are the seconds on mains and on battery; the words before them change with the language."""
    try:
        found = re.findall(rb"0x([0-9a-fA-F]{8})\b", power(sub, setting))
    except (OSError, subprocess.SubprocessError):
        found = []
    if len(found) < 2:
        return f"powercfg gave no answer: look in Windows' power settings that \"{where}\" says Never"
    seconds = int(found[-2], 16)
    return None if seconds == 0 else f"it happens after {seconds / 60:g} minutes: set \"{where}\" to Never when plugged in"


def _budget(file: Path, minutes: float, *, gate: bool) -> str | None:
    """It reads the numbers, not the verdict: that belongs to the hours somebody asked for on the command line."""
    how = (f"python -m src.farm.measure.false_alarms --set {file.with_name('set.json')} --class-key <class> --hours <h> "
           "--moving-hours <m>")
    try:
        result = json.loads(file.read_bytes())
        wrong = [] if result["sha256"] == reader_sum(ROOT) else ["it was made with other readers or rules"]
        if result["alarms"]:
            wrong.append(f"{len(result['alarms'])} false alarms")
        if result["covered_passed"] is not True:
            wrong.append("the covered-window test has not passed")
        for name, words, needed in (("hours", "hours", max(1.0, GATE_FACTOR * minutes / 60) if gate else 1.0),
                                    ("moving_hours", "moving hours", GATE_MOVING * minutes / 60 if gate else 0.0)):
            if not result[name] >= needed:
                wrong.append(f"{result[name]:.2f} of {needed:.2f} {words}")
    except FileNotFoundError:
        return f"{file} is not there: {how}"
    except (OSError, ValueError, KeyError, TypeError) as error:
        return f"{file} cannot be read ({type(error).__name__}): {how}"
    return f"{'; '.join(wrong)}: {how}" if wrong else None


# --- the picture of both monitors --------------------------------------------------------------------------------------

def _new_picture(text: str) -> Path:
    path = Path(text).resolve()
    if path.suffix.lower() != ".png" or path.exists() or not path.parent.is_dir():
        raise argparse.ArgumentTypeError(f"must be a new .png file in a folder that is there, not {text}")
    if any(path.is_relative_to(data.resolve()) for data in (STATE_DIR.parent, ROOT / "data")):
        raise argparse.ArgumentTypeError("the picture may show private things: never into data/")
    return path


def _look(file: Path, grab: Callable[[], Image.Image]) -> Point:
    what = f"the picture of both monitors, {file}"
    looked_at = time.time()
    mark = PngInfo()
    mark.add_text(*_MARK)
    try:
        grab().save(file, pnginfo=mark)
    except OSError as error:
        return what, f"it could not be taken or saved: {error}"
    print(f"looked_at={looked_at:.0f}")
    return what, None


def _forget(file: Path) -> None:
    """Deletes only what `--look` made, not long ago."""
    try:
        with Image.open(file) as picture:
            ours = isinstance(picture, PngImageFile) and picture.text.get(_MARK[0]) == _MARK[1]
        if not ours or file.suffix.lower() != ".png" or time.time() - file.stat().st_mtime > FORGET_S:
            raise _WrongUse(f"{file} was not made by --look in the last day; it stays")
        file.unlink()
    except OSError as error:
        raise _WrongUse(f"{file} cannot be deleted: {error}") from error
    print(f"deleted {file}")


# --- the command -------------------------------------------------------------------------------------------------------

def _minutes(text: str) -> float:
    minutes = float(text)
    if not 0 < minutes < math.inf:  # false for nan too
        raise argparse.ArgumentTypeError(f"must be above 0, not {text}")
    return minutes


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.preflight", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--minutes", type=_minutes, help="how long the run will be")
    parser.add_argument("--watched", action="store_true", help="a person sits at the PC and watches the run until it ends")
    parser.add_argument("--gate", action="store_true", help="this run decides whether longer ones are allowed")
    parser.add_argument("--look", type=_new_picture, metavar="FILE.png", help="save a picture of both monitors here")
    parser.add_argument("--result", type=Path, default=BUDGET, help=f"of the false-alarm budget (default: {BUDGET})")
    parser.add_argument("--forget", type=Path, metavar="FILE.png", help="only delete a picture that --look made")
    return parser


def _say(point: Point) -> bool:
    what, wrong = point
    print(f"ok  {what}" if wrong is None else f"NO  {what}: {wrong}", flush=True)
    return wrong is None


def _asked(ask: Callable[[str], str | None]) -> bool:
    print("\nFive questions for the person who will watch the run.")
    for question, remedy in QUESTIONS:
        answer = ask(question)
        if answer is None:
            return _say(("the questions", "nobody can answer here: start this in the PowerShell window of the person who watches"))
        if answer.strip().lower() not in ("y", "yes"):
            return _say(("your answer", remedy))
    return True


def main(argv: list[str] | None = None, parts: Parts | None = None) -> int:
    parts = parts or Parts()
    parser = _parser()
    try:
        args = parser.parse_args(argv)
        if args.forget is None and args.minutes is None:
            parser.error("--minutes is missing")
        if args.watched and args.gate:
            parser.error("--gate is for a run with nobody at the PC")
    except SystemExit as done:  # wrong arguments or --help: the code, not a raise
        return done.code if isinstance(done.code, int) else 2
    if args.forget is not None:
        try:
            _forget(args.forget)
        except _WrongUse as wrong:
            print(wrong, file=sys.stderr)
            return 2
        return 0
    good = all([_say(point) for point in _points(args, parts)])  # a list: every point is said, also after a NO
    if args.watched and good:
        good = _asked(parts.ask)
    if args.look is not None:
        good = _say(_look(args.look, parts.grab)) and good
    done = "All ok: the run may start." if args.watched else (
        "All ok here. Now go on with step 6 of part 3 of the sheet: look at the picture.")
    print(f"\n{done}" if good else "\nNot yet: do what the lines with NO say, then start this again.")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
