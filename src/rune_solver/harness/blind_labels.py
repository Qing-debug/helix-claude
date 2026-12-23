"""Labels for saved rune rounds from somebody who does not know the solver's answer (H191), and the sign-off of the rune
solver (H128); DES-B5a 2.8. No key, no camera, no model; relative paths are taken from the repo root.

    python -m src.rune_solver.harness.blind_labels export --trips DIR --out DIR
    python -m src.rune_solver.harness.blind_labels score --labels FILE [--second FILE] --key FILE
    python -m src.rune_solver.harness.blind_labels signoff --runs DIR [DIR ...]

**export** gives every outcome case under `--trips` (`saved_frames.load_outcome_cases`) a random name `c<4 digits>` and
writes into `<out>/<name>/` only pictures: `panel.png`, `burst_00.png` on (an arrow that spins needs them),
`minimap_before.png` (the first picture after the last arrow key) and `look_00.png` on (the minimap once she stood clear of
the rune). Which case a name is stands in `<out>_key.json`, beside the folder and not in it. The labelling agent gets the
folder and nothing else. Its brief names no run folder and says neither how the solver judges nor that the number of
pictures means anything: the solver stops looking at the first sight of the icon, or after 1.5 s without one, so the
number would give its judgement away.

The agent writes one JSON file, `{"c0412": {"arrows": ["UP", "LEFT", "RIGHT", "DOWN"] or null, "solved": true, false or
null, "note": ""}, ...}`; null means that the pictures do not show it.

**score** compares the labels with the solver: the arrows with the keys it pressed (`pressed` in the round's
`panel.json`), `solved` with its judgement (`read_as` in `case.json`). It lists the cases where the two differ; those go
to a second agent under the same rules, whose file is `--second`. Then two against one decides, and with three different
answers the case stays without a label. Once no case waits for a second label, what is settled is written into the case,
as `expected.txt` (`solved` or `failed`) and `arrows.txt` (the four names); a file that says something else is never
overwritten. A judgement that is neither `solved` nor `failed` (`unknown`, a stop) is no judgement: it is not compared
and gets no `expected.txt`. Exit 0: no case waits for a second label; 1: some do.

**signoff** asks whether the solver is good enough, over whole run folders: one line per rune, then the verdict. Give it
every sign-off run and no other: a practice run and a supervised `rune_solver.run` never count (H158), and it cannot
tell them apart. Watch numbers of one run are put together to runes as `RuneBook` does. A rune is solved by its first
`solved` round that no label calls wrong and after which it had no further round (`rune_gone` aside) and was not seen
again. Each rune is one of:
- *timed*: from the last look without it (`prev_look_ns`) to the end of that round at most 120 s;
- *there at the start*: it was there at the watch's first look, so its age is unknown. It must be solved;
- *not counted*: first seen less than 120 s before the run's end (`trigger_ns`, or `run_end_ns` when that is null);
- *ruled out*: Hong said so, in `ruled_out.json` in the run folder: `[{"rune": 3, "words": "<his words>"}]`.
Exit 0 (passed): at least 10 timed runes, all of them in time, every one that was there at the start solved, at least
one labelled case, and every labelled case agrees with the solver's judgement. A run without a labelled case is left out
of the label check only. Printed beside it, without deciding: the median time, the tries per rune (H126 allows 4) and
how often the board refused the arrows, and each judged round without a label. Exit 1: not passed. It changes nothing:
`ACCURACY_UNVERIFIED` stays until Hong takes it off (H126).

Exit 2 for all three: a file is missing, not readable or in the way; stderr names it.
"""

import argparse
import io
import json
import random
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from statistics import median
from types import UnionType

from returns.pipeline import is_successful

from src.rune_solver.attempt_log import ATTEMPTS_FILE, AttemptOutcome
from src.rune_solver.rune_book import SAME_RUNE_PX, SAME_RUNE_S
from src.rune_solver.saved_frames import (
    EXPECTED_FILE,
    PANEL_INFO_FILE,
    PANEL_PICTURE_FILE,
    OutcomeCase,
    load_frames,
    load_outcome_cases,
    write_png,
)

ARROWS_FILE = "arrows.txt"
RULED_OUT_FILE = "ruled_out.json"
TIMED_RUNES = 10  # H128: so many runes, each solved within this time of appearing
SOLVE_WITHIN_S = 120.0
LAST_S = 120.0  # a rune first seen later than this before the run's end is not counted
_DIRECTIONS = frozenset({"UP", "DOWN", "LEFT", "RIGHT"})  # the Arrow names, and the names of the keys that answer them
_JUDGED = {"solved": True, "failed": False}  # `read_as`; every other value is no judgement
_ROUND = re.compile(r"(?:.*/)?rune(\d+)_trip\d+_attempt\d+/outcome")  # an outcome case's path under the trips folder
_NS_PER_S = 1_000_000_000
_REPO_ROOT = Path(__file__).resolve().parents[3]


class _CannotRun(Exception):
    """A file that is missing, not readable or in the way: exit 2, with this text on stderr."""


def _json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError) as error:
        raise _CannotRun(f"cannot read {path}: {error}") from None


def _object(where: str, value: object, **kinds: type | UnionType) -> dict:
    """`value` when it is a JSON object with a value of the right kind under each of the names."""
    if not isinstance(value, dict):
        raise _CannotRun(f"{where}: expected a JSON object")
    for name, kind in kinds.items():
        if name not in value or not isinstance(value[name], kind):
            raise _CannotRun(f"{where}: the key {name!r} is missing or holds a wrong value")
    return value


def _load_cases(trips: Path) -> tuple[OutcomeCase, ...]:
    loaded = load_outcome_cases(trips)
    if not is_successful(loaded):
        raise _CannotRun(loaded.failure())
    return loaded.unwrap()


def _rune_of(trips: Path, case: OutcomeCase) -> int:
    """The watch number of a case's rune, which only the name of its round's folder has."""
    match = _ROUND.fullmatch(case.name)
    if match is None:
        raise _CannotRun(f"{trips / case.name}: not a round's outcome case (rune<n>_trip<n>_attempt<n>/outcome)")
    return int(match[1])


# ---- export ----

def _export(trips: Path, out: Path) -> int:
    key_path = out.parent / f"{out.name}_key.json"
    for path in (out, key_path):
        if path.exists():
            raise _CannotRun(f"{path} already exists; choose a new --out")
    cases = _load_cases(trips)
    if not cases:
        raise _CannotRun(f"no outcome case under {trips}")
    names = [f"c{number:04d}" for number in random.SystemRandom().sample(range(10_000), len(cases))]
    named = sorted(zip(names, cases, strict=True), key=lambda pair: pair[0])  # written in the random order, so the files'
    #   times say nothing either
    without_panel = []
    for name, case in named:
        _rune_of(trips, case)
        if not _export_case(out / name, (trips / case.name).parent, case):
            without_panel.append(case.name)
    key_path.write_text(json.dumps({"trips": str(trips), "cases": {name: case.name for name, case in named}}, indent=1)
                        + "\n", encoding="utf-8")  # last, so an export cut part way has none
    print(f"{len(cases)} cases in {out}; the key is {key_path} (not for the labelling agent)")
    for name in without_panel:
        print(f"no {PANEL_PICTURE_FILE} for {name}: its arrows can only be read from a burst")
    return 0


def _export_case(folder: Path, round_folder: Path, case: OutcomeCase) -> bool:
    """The case's pictures into `folder`; whether the round had a picture of the panel."""
    folder.mkdir(parents=True)
    minimaps = [picture for picture, _ in case.minimaps]
    pictures = {"minimap_before.png": (minimaps[0], True)} if case.first_clear > 0 else {}
    pictures |= _numbered("look", minimaps[case.first_clear:], rgb=True)
    burst = round_folder / "burst"
    if burst.is_dir():
        frames = load_frames(burst, rgb=False)
        if not is_successful(frames):
            raise _CannotRun(frames.failure())
        pictures |= _numbered("burst", [picture for picture, _ in frames.unwrap()], rgb=False)
    for name, (picture, rgb) in pictures.items():
        written = write_png(folder / name, picture, rgb)
        if not is_successful(written):
            raise _CannotRun(written.failure())
    panel = round_folder / PANEL_PICTURE_FILE
    if not panel.is_file():
        return False
    (folder / PANEL_PICTURE_FILE).write_bytes(panel.read_bytes())
    return True


def _numbered(stem: str, pictures: list, rgb: bool) -> dict:
    digits = max(2, len(str(len(pictures) - 1)))
    return {f"{stem}_{i:0{digits}d}.png": (picture, rgb) for i, picture in enumerate(pictures)}


# ---- score ----

_Answer = tuple[str, ...] | bool | None  # to "arrows": the four names; to "solved": yes or no; None: not to be seen


def _arrows(where: str, value: list | None) -> tuple[str, ...] | None:
    if value is None:
        return None
    if len(value) != 4 or not all(isinstance(name, str) and name in _DIRECTIONS for name in value):
        raise _CannotRun(f"{where}: arrows must be null or four of {', '.join(sorted(_DIRECTIONS))}, got {value}")
    return tuple(value)


def _read_labels(path: Path, names: Mapping[str, str]) -> dict[str, dict[str, _Answer]]:
    labels: dict[str, dict[str, _Answer]] = {}
    for name, value in _object(str(path), _json(path)).items():
        where = f"{path}, {name}"
        if name not in names:
            raise _CannotRun(f"{where}: no case of the key has this name")
        entry = _object(where, value, arrows=list | None, solved=bool | None, note=str)
        labels[name] = {"arrows": _arrows(where, entry["arrows"]), "solved": entry["solved"]}
    return labels


def _settle(solver: _Answer, first: _Answer, second: Sequence[_Answer]) -> tuple[_Answer, bool]:
    """The answer that counts (None: no label), and whether a second label is still needed. `second` is empty until the
    second agent has labelled the case. A solver without an answer (None) is not compared."""
    if solver is None or first == solver:
        return solver, False
    if not second:
        return None, True
    return (second[0] if second[0] in (solver, first) else None), False


def _said(answer: _Answer) -> str:
    if answer is None:
        return "not to be seen"
    return " ".join(answer) if isinstance(answer, tuple) else "solved" if answer else "failed"


def _score(labels_path: Path, second_path: Path | None, key_path: Path) -> int:
    key = _object(str(key_path), _json(key_path), trips=str, cases=dict)
    trips, names = Path(key["trips"]), key["cases"]
    first = _read_labels(labels_path, names)
    missing = sorted(set(names) - set(first))
    if missing:
        raise _CannotRun(f"{labels_path}: no label for {', '.join(missing)}")
    second = {} if second_path is None else _read_labels(second_path, names)
    cases = {case.name: case for case in _load_cases(trips)}
    texts: dict[Path, str] = {}  # what is written, only once nothing is in the way
    still_open: list[str] = []
    arrows_right = arrows_all = solves_right = solves_all = 0
    for name, case_name in names.items():
        case = cases.get(case_name)
        if case is None:
            raise _CannotRun(f"{key_path}: {name} is {case_name}, which is not a case under {trips}")
        info = (trips / case_name).parent / PANEL_INFO_FILE
        pressed = _object(str(info), _json(info), pressed=list | None)["pressed"] if info.exists() else None
        solver: dict[str, _Answer] = {"arrows": _arrows(str(info), pressed), "solved": _JUDGED.get(case.read_as)}
        settled: dict[str, _Answer] = {}
        for what, mine in solver.items():
            theirs, seconds = first[name][what], [second[name][what]] if name in second else []
            settled[what], is_open = _settle(mine, theirs, seconds)
            if is_open and name not in still_open:
                still_open.append(name)
            if mine is not None and mine != theirs:
                end = "a second label is needed" if is_open else (
                    f"the second label says {_said(seconds[0])}, "
                    + ("so it gets no label" if settled[what] is None else f"so {_said(settled[what])} counts"))
                print(f"{name} ({case_name}), {what}: the label says {_said(theirs)}, the solver {_said(mine)}; {end}")
        arrows, solved = settled["arrows"], settled["solved"]
        if isinstance(arrows, tuple):
            texts[trips / case_name / ARROWS_FILE] = _said(arrows) + "\n"
            arrows_all += len(arrows)
            arrows_right += sum(a == b for a, b in zip(arrows, pressed or (), strict=True))
        if solved is not None:
            texts[trips / case_name / EXPECTED_FILE] = _said(solved) + "\n"
            solves_all += 1
            solves_right += solved == solver["solved"]
    for path, text in texts.items():
        if path.exists() and path.read_text(encoding="utf-8") != text:
            raise _CannotRun(f"{path} says {path.read_text(encoding='utf-8').strip()!r}, the labels {text.strip()!r}: "
                             "nothing was written; settle by hand which one is right")
    for path, text in ({} if still_open else texts).items():  # with a case open nothing is written, else `signoff` would pass
        #   on the cases that agree
        path.write_text(text, encoding="utf-8", newline="\n")
    print(f"arrows: {arrows_right} of {arrows_all} read right; solves: {solves_right} of {solves_all} judged right; "
          f"{len(names)} cases")
    if still_open:
        print(f"nothing was written; a second agent has to label: {', '.join(still_open)}")
    return 1 if still_open else 0


# ---- signoff ----

@dataclass(frozen=True)
class _Number:
    """One entry of `rune_sightings` in `stop.json`."""

    rune: int
    pos: tuple[int, int]
    first_seen_ns: int
    last_seen_ns: int
    prev_look_ns: int | None


@dataclass
class _Round:
    """One record of `rune_attempts.jsonl`."""

    rune: int
    start_ns: int
    end_ns: int
    outcome: str
    is_try: bool  # four arrow keys were typed
    case: str | None = None  # the name of its outcome case
    label: str | None = None  # the `expected.txt` of that case


@dataclass
class _Rune:
    """The watch numbers of one rune, and all their rounds in time order."""

    numbers: list[_Number]
    rounds: list[_Round]

    def last_ns(self) -> int:
        """When it is last on record."""
        return max([n.last_seen_ns for n in self.numbers] + [r.end_ns for r in self.rounds])

    def solved(self) -> _Round | None:
        """The round that solved it. A number the watch gave it later was seen later too, so `last_seen_ns` tells both."""
        for i, done in enumerate(self.rounds):
            if (done.outcome == AttemptOutcome.SOLVED and done.label != "failed"
                    and all(later.outcome == AttemptOutcome.RUNE_GONE for later in self.rounds[i + 1:])
                    and all(number.last_seen_ns <= done.end_ns for number in self.numbers)):
                return done
        return None


@dataclass
class _Run:
    name: str
    end_ns: int | None
    runes: list[_Rune]
    ruled_out: set[int]
    ignored: int  # rounds whose arrow keys the board refused
    labelled: list[tuple[str, str, str]] = field(default_factory=list)  # case, label, judgement; only where both are
    unlabelled: list[str] = field(default_factory=list)  # each judged round without a label


def _group(numbers: Sequence[_Number], rounds: Sequence[_Round]) -> list[_Rune]:
    """The runes behind the watch's numbers, by `RuneBook`'s rule: the same place, and soon enough after the last sight."""
    runes: list[_Rune] = []
    for number in numbers:
        rune = next((rune for rune in reversed(runes)
                     if all(abs(a - b) <= SAME_RUNE_PX for a, b in zip(rune.numbers[-1].pos, number.pos, strict=True))
                     and number.first_seen_ns - rune.last_ns() < SAME_RUNE_S * _NS_PER_S), None)
        if rune is None:
            rune = _Rune([], [])
            runes.append(rune)
        rune.numbers.append(number)
        rune.rounds += [r for r in rounds if r.rune == number.rune]
    for rune in runes:
        rune.rounds.sort(key=lambda r: r.start_ns)
    return runes


def _read_run(folder: Path) -> _Run:
    stop_path, attempts_path = folder / "stop.json", folder / ATTEMPTS_FILE
    stop = _object(str(stop_path), _json(stop_path), rune_sightings=list, trigger_ns=int | None, run_end_ns=int | None)
    if stop.get("rune_watch_fault"):  # from then on nobody saw a wrongly solved rune come back
        raise _CannotRun(f"{stop_path}: the rune watch stopped working ({stop['rune_watch_fault']}), so this run can't be judged")
    numbers = []
    for entry in stop["rune_sightings"]:
        s = _object(f"{stop_path}, rune_sightings", entry, rune=int, pos=list, first_seen_ns=int, last_seen_ns=int,
                    prev_look_ns=int | None)
        numbers.append(_Number(s["rune"], tuple(s["pos"]), s["first_seen_ns"], s["last_seen_ns"], s["prev_look_ns"]))
    rounds = []
    try:
        lines = attempts_path.read_text(encoding="utf-8").splitlines()
        for number, line in enumerate(lines, start=1):
            r = _object(f"{attempts_path} line {number}", json.loads(line), rune=int, start_ns=int, end_ns=int, outcome=str,
                        pressed=list | None)
            rounds.append(_Round(r["rune"], r["start_ns"], r["end_ns"], r["outcome"], r["pressed"] is not None))
    except (OSError, ValueError) as error:
        raise _CannotRun(f"cannot read {attempts_path}: {error}") from None
    end_ns = stop["run_end_ns"] if stop["trigger_ns"] is None else stop["trigger_ns"]
    if numbers and end_ns is None:
        raise _CannotRun(f"{stop_path}: runes were seen, but trigger_ns and run_end_ns are both null, so the run has no end")
    run = _Run(folder.name, end_ns, [], _read_ruled_out(folder / RULED_OUT_FILE, {n.rune for n in numbers}),
               sum(r.outcome == AttemptOutcome.ARROWS_IGNORED for r in rounds))
    _add_labels(run, folder, rounds)
    run.runes = _group(numbers, rounds)
    return run


def _read_ruled_out(path: Path, known: set[int]) -> set[int]:
    if not path.exists():
        return set()
    entries = _json(path)
    if not isinstance(entries, list):
        raise _CannotRun(f"{path}: expected a list")
    runes = set()
    for value in entries:
        entry = _object(str(path), value, rune=int, words=str)
        if not entry["words"].strip():
            raise _CannotRun(f"{path}: rune {entry['rune']} is ruled out without Hong's words")
        if entry["rune"] not in known:
            raise _CannotRun(f"{path}: the run saw no rune {entry['rune']}")
        runes.add(entry["rune"])
    return runes


def _add_labels(run: _Run, folder: Path, rounds: Sequence[_Round]) -> None:
    """The labels of the run's cases, on their rounds and in `run.labelled`. Attempt numbers start again at 1 in every visit
    and a case has no rune number of its own, so its round is the one of its rune that holds its last key's time."""
    session_path = folder / "session.json"
    trips = _REPO_ROOT / _object(str(session_path), _json(session_path), trips_dir=str)["trips_dir"]
    if not trips.exists() and not any(r.outcome in _JUDGED for r in rounds):
        return  # no round of the run was judged, so nothing was saved
    for case in _load_cases(trips):
        rune = _rune_of(trips, case)
        done = next((r for r in rounds if r.rune == rune and r.start_ns <= case.t_keys_done_ns <= r.end_ns), None)
        if done is None:
            raise _CannotRun(f"{trips / case.name}: no record in {folder / ATTEMPTS_FILE} holds this case's time")
        done.case, done.label = case.name, case.expected
        if case.expected is not None and case.read_as in _JUDGED:
            run.labelled.append((case.name, case.expected, case.read_as))
    run.unlabelled = [f"{r.case or f'rune {r.rune}, a round whose pictures were not saved'} (the solver: {r.outcome})"
                      for r in rounds if r.outcome in _JUDGED and r.label is None]


def _signoff(folders: Sequence[Path]) -> int:
    if len({folder.resolve() for folder in folders}) < len(folders):
        raise _CannotRun("--runs names a run folder twice, so its runes would count twice")
    runs = [_read_run(folder) for folder in folders]
    failures: list[str] = []
    times: list[float] = []  # s from the first sight to the solve, of each timed rune that was solved
    tries: list[int] = []  # of each rune that counts
    timed = 0
    for run in runs:
        for rune in run.runes:
            number, solved = rune.numbers[0], rune.solved()
            assert run.end_ns is not None  # `_read_run`: a run with runes has an end
            must = in_time = False  # must it be solved, and within the time?
            if any(n.rune in run.ruled_out for n in rune.numbers):
                kind = "ruled out by Hong"
            elif run.end_ns - number.first_seen_ns < LAST_S * _NS_PER_S:
                kind = f"not counted: first seen {(run.end_ns - number.first_seen_ns) / _NS_PER_S:.0f} s before the end"
            elif number.prev_look_ns is None:
                kind, must = "there at the start", True
            else:
                kind, must, in_time = "timed", True, True
            text, late = "not solved" if solved is None else "solved", False
            if solved is not None and number.prev_look_ns is not None:
                took_s = (solved.end_ns - number.prev_look_ns) / _NS_PER_S
                late = in_time and took_s > SOLVE_WITHIN_S
                text += f" after {took_s:.1f} s" + (f", more than {SOLVE_WITHIN_S:.0f} s" if late else "")
            count = sum(r.is_try for r in rune.rounds)
            name = f"{run.name} rune {' = '.join(str(n.rune) for n in rune.numbers)}"
            print(f"{name} at {number.pos}: {kind}; {text}; {count} {'try' if count == 1 else 'tries'}")
            if must and (solved is None or late):
                failures.append(f"{name}: {text}")
            if must:
                tries.append(count)
            if in_time:
                timed += 1
                if solved is not None:
                    times.append((solved.end_ns - number.first_seen_ns) / _NS_PER_S)
        for case, label, judged in run.labelled:
            if label != judged:
                failures.append(f"{run.name} {case}: the label says {label}, the solver {judged}")
    if timed < TIMED_RUNES:
        failures.append(f"{timed} timed runes, {TIMED_RUNES} are needed")
    labelled = sum(len(run.labelled) for run in runs)
    if labelled == 0:
        failures.append("no labelled case in any of the runs")
    print(f"beside it: {timed} timed runes; "
          + (f"median {median(times):.1f} s from the first sight to the solve; " if times else "")
          + (f"tries per rune: median {median(tries):g}, most {max(tries)} (H126 allows 4); " if tries else "")
          + f"arrows refused by the board: {sum(run.ignored for run in runs)}; "
          f"cases with a label: {labelled}, without one: {sum(len(run.unlabelled) for run in runs)}")
    for run in runs:
        for text in run.unlabelled:
            print(f"no label: {run.name} {text}")
    for failure in failures:
        print(f"against it: {failure}")
    print("NOT PASSED" if failures else "PASSED")
    return 1 if failures else 0


# ---- the command line ----

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.blind_labels",
        description="Blind labels for saved rune rounds, and the rune solver's sign-off. Sends no keys. Relative paths are "
                    "taken from the repo root. Exit 2: a file is missing, not readable or in the way.")
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="copy the pictures of every case under a random name")
    export.add_argument("--trips", required=True, type=Path, help="the folder with the saved rounds (session.json: trips_dir)")
    export.add_argument("--out", required=True, type=Path, help="a new folder; the key is written beside it")
    score = commands.add_parser("score", help="compare the labels with the solver and write the settled ones into the cases; "
                                              "exit 1 while a case needs a second label")
    score.add_argument("--labels", required=True, type=Path, help="the labelling agent's file")
    score.add_argument("--second", type=Path, help="the second agent's file, for the cases score listed")
    score.add_argument("--key", required=True, type=Path, help="the key that export wrote")
    signoff = commands.add_parser("signoff", help="one line per rune and the verdict; exit 0 passed, 1 not passed")
    signoff.add_argument("--runs", required=True, type=Path, nargs="+", help="the run folders")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entry (`argv` None: the command line). Exit codes in the module docstring."""
    if argv is None:
        for stream in (sys.stdout, sys.stderr):  # a folder in another script must not turn a line into a traceback
            if isinstance(stream, io.TextIOWrapper):
                stream.reconfigure(errors="backslashreplace")
        argv = sys.argv[1:]
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as stop:  # argparse exits on a bad command line (code 2) and on --help (0)
        return stop.code if isinstance(stop.code, int) else 2
    try:
        if args.command == "export":
            return _export(_REPO_ROOT / args.trips, _REPO_ROOT / args.out)
        if args.command == "score":
            return _score(_REPO_ROOT / args.labels, None if args.second is None else _REPO_ROOT / args.second,
                          _REPO_ROOT / args.key)
        return _signoff([_REPO_ROOT / folder for folder in args.runs])
    except (_CannotRun, OSError) as error:  # OSError: a file that could not be written
        print(error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
