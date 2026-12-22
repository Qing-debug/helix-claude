"""The needs-a-look file: after a run that ended in a way somebody must see, it blocks the next start (H186, H189).

`data/farm/needs_look.json` is there from before the first key of a farm run until the end is known to be harmless, or
until somebody has looked at it. Whatever goes wrong here, the file stays and blocks: a wrong block costs a look, a lost
one can cost the character. `data/farm/stop_now` beside it is how an agent stops a run.

    python -m src.farm.needs_look show
    python -m src.farm.needs_look clear --cause "<what it saw>" [--second "<what the second agent saw>"]

Exit codes: 0 done, 1 refused (the reason is printed), 2 wrong use. The rules for an agent are in `RULES`, printed by
`clear`. This module imports nothing else of Helix, because the app imports it. Traps: src/farm/CLAUDE.md.
"""

import argparse
import io
import json
import msvcrt
import os
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success


def _main_checkout(root: Path) -> Path:
    """The main checkout that `root` belongs to: a git worktree has a file `.git` that names a folder in the main one's
    `.git`; anything else is its own main checkout."""
    git = root / ".git"
    if not git.is_file():
        return root
    text = git.read_text(encoding="utf-8")  # an error stops the import: a guess could name a folder without the block
    git_dir = Path(os.path.abspath(root / text.removeprefix("gitdir:").strip()))
    if text.startswith("gitdir:") and git_dir.parent.name == "worktrees" and git_dir.parents[1].name == ".git":
        return git_dir.parents[2]
    return root


STATE_DIR = _main_checkout(Path(__file__).resolve().parents[2]) / "data" / "farm"  # one per PC, for every worktree
OTHER_RUN = "the note belongs to another run"

_NOTE = "needs_look.json"
_CLEARED = "needs_look_cleared"
_STOP = "stop_now"
_LOCK = "needs_look.lock"
_TRIES, _PAUSE_S = 10, 0.05  # [first values]
_END_TRIES = 40  # 2 s: whoever has the lock may be removing this run's note, so an end must outlast it [first value]
RUNNING_S = 120.0  # a note "running" younger than this may be a run that is going on [first value]
QUIET_S = 30.0  # so may one whose run folder was written this recently (farm.jsonl: every 10 s) [first value]

RULES = """\
Before you clear, all of this must be true (H186); this command cannot check it:
 a. You have looked at the recorded pictures of the last 10 s before the end and at a live picture of both monitors,
    and the live one shows the game uncovered and the character alive on the farm map.
 b. You can name what ended the run, and it is one of: a rule that misread a free game picture, a game notice named
    from its text, another program's window, a fault of the bot or the board, a death.
 c. If anything lay over the game, a second agent that got only the pictures and this rule names the same thing.
 d. The cause is repaired or written down.
Only Hong clears it when the pictures show, or cannot rule out, a Lie Detector or any other test, task, countdown or
question; a message from a player or a GM; the login screen, a disconnect or the Truth Booth; when there is no picture
of the end; or when the two agents disagree."""


@dataclass(frozen=True)
class NeedsLook:
    state: Literal["running", "ended"]
    run_folder: str  # absolute; "" only when the file cannot be read
    written_at: str  # UTC, ISO 8601: when the run started
    code: int | None
    reason: str | None
    detail: str
    look: str
    picture: str | None


def _unreadable(error: object) -> NeedsLook:
    return NeedsLook("running", "", "", None, None, f"the file cannot be read: {error}", "", None)


def _parse(raw: bytes) -> NeedsLook:
    """The note in `raw`; a damaged one comes back as `_unreadable`, the only note without a run folder."""
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            return _unreadable("it is not a JSON object")
        state = data["state"]
        if state not in ("running", "ended"):
            return _unreadable(f"unknown state {state!r}")
        for name in ("run_folder", "written_at", "detail", "look"):
            if not isinstance(data[name], str):
                return _unreadable(f'"{name}" is not a text')
        for name in ("reason", "picture"):
            if not isinstance(data[name], str | None):
                return _unreadable(f'"{name}" is not a text')
        if type(data["code"]) not in (int, type(None)):
            return _unreadable('"code" is not a whole number')
        folder = data["run_folder"]
        if not folder.strip() or "\0" in folder:  # Path("") would mean the current folder
            return _unreadable('"run_folder" names no folder')
        return NeedsLook(state, folder, data["written_at"], data["code"], data["reason"], data["detail"], data["look"],
                         data["picture"])
    except KeyError as error:
        return _unreadable(f"{error} is missing")
    except (ValueError, RecursionError) as error:
        return _unreadable(error)


def _read(path: Path) -> bytes | None:
    """None = there is no such file. Raises the OSError of a file that is there and cannot be opened."""
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _write(path: Path, fields: dict[str, object], mode: Literal["wb", "xb"]) -> None:
    text = json.dumps(fields, indent=2, ensure_ascii=False) + "\n"
    with open(path, mode) as file:
        file.write(text.encode("utf-8", "surrogatepass"))  # a Windows path may hold a lone surrogate
        file.flush()
        os.fsync(file.fileno())


def _tries(count: int | None = None) -> Iterator[None]:
    """The turns of an action on the note: Windows refuses to replace or remove a file while anybody reads it. Every
    turn reads the note anew, because it may be another run's by then."""
    for attempt in range(count or _TRIES):
        if attempt:
            time.sleep(_PAUSE_S)
        yield


@contextmanager
def _locked(state_dir: Path) -> Iterator[None]:
    """One at a time, on this whole PC: nobody changes the note between another's look at it and what that one then does.
    Raises OSError when somebody else has the lock. The file stays, empty; the lock is Windows' own on its first byte,
    so it is gone when its holder dies. Reading the note needs no lock."""
    state_dir.mkdir(parents=True, exist_ok=True)
    with open(state_dir / _LOCK, "ab") as file:
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as error:
            raise OSError(f"somebody else has {_LOCK}") from error
        try:
            yield
        finally:
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


def _same_folder(one: str, other: Path) -> bool:
    return Path(one).resolve() == other.resolve()


# --- the run ----------------------------------------------------------------------------------------------------------

def mark_running(run_folder: str | Path, state_dir: Path = STATE_DIR) -> Result[None, str]:
    """Before the first key: from here on, whatever happens, a note is there. A Failure = no start."""
    path = state_dir / _NOTE
    earlier = Failure("an earlier run's end has not been looked at")
    fault: object = None
    for _ in _tries():
        try:
            with _locked(state_dir):
                if os.path.lexists(path):  # before the stop file is touched: it may be meant for a run that is going on
                    return earlier
                stop_gone = remove_stop_file(state_dir)
                if not is_successful(stop_gone):  # the run would end at its first beat
                    return stop_gone
                note = NeedsLook("running", str(Path(run_folder).resolve()), _now(), None, None, "", "", None)
                try:
                    _write(path, asdict(note), "xb")  # never overwrites; cut off in the middle it is damaged and blocks
                except FileExistsError:
                    return earlier
                except OSError as error:  # no second try: half a note may lie there now
                    return Failure(f"{path} could not be written: {error}")
                return Success(None)
        except OSError as error:
            fault = error
    return Failure(f"{path} could not be written: {fault}")


def read_needs_look(state_dir: Path = STATE_DIR) -> NeedsLook | None:
    """None = there is no file. One that cannot be opened or understood comes back as "running", with the error in
    `detail` and no run folder. Never raises."""
    try:
        raw = _read(state_dir / _NOTE)
    except OSError as error:
        return _unreadable(error)
    return None if raw is None else _parse(raw)


def complete_needs_look(run_folder: Path, code: int, reason: str | None, detail: str, look: str, picture: Path | None,
                        state_dir: Path = STATE_DIR) -> Result[None, str]:
    """The run's end needs a look: its note gets the state "ended". A damaged or missing note is written anew. A Failure
    leaves the old content, which blocks as well. After one caused by a reader `needs_look.json.tmp` holds the end; when
    the lock was busy or the note could not be opened nothing is written, and the end is only in the log and `stop.json`."""
    path, tmp = state_dir / _NOTE, state_dir / f"{_NOTE}.tmp"
    fault: object = None
    for _ in _tries(max(_TRIES, _END_TRIES)):
        try:
            with _locked(state_dir):
                raw = _read(path)
                old = None if raw is None else _parse(raw)
                written_at = _now()
                if old is not None and old.run_folder:  # a damaged one names no folder and counts as this run's
                    if not _same_folder(old.run_folder, run_folder):
                        return Failure(OTHER_RUN)
                    written_at = old.written_at
                note = NeedsLook("ended", str(run_folder.resolve()), written_at, code, reason, detail, look,
                                 None if picture is None else str(picture.resolve()))
                _write(tmp, asdict(note), "wb")
                os.replace(tmp, path)
                return Success(None)
        except OSError as error:
            fault = error
    return Failure(f"{path} could not be completed: {fault}")


def remove_needs_look(run_folder: Path, state_dir: Path = STATE_DIR) -> Result[None, str]:
    """The run ended in a way that needs no look. Only after the answer "may_restart"."""
    path = state_dir / _NOTE
    fault: object = None
    for _ in _tries():
        try:
            with _locked(state_dir):
                raw = _read(path)
                if raw is None:
                    return Success(None)
                note = _parse(raw)
                if not note.run_folder:
                    return Failure(f"{path} stays: {note.detail}")
                if not _same_folder(note.run_folder, run_folder):
                    return Failure(OTHER_RUN)
                path.unlink()
                return Success(None)
        except OSError as error:
            fault = error
    return Failure(f"{path} could not be removed: {fault}")


# --- an agent's stop --------------------------------------------------------------------------------------------------

def stop_asked(state_dir: Path = STATE_DIR) -> bool:
    """Whether an agent has made the file `stop_now`; its content does not matter."""
    return os.path.lexists(state_dir / _STOP)


def remove_stop_file(state_dir: Path = STATE_DIR) -> Result[None, str]:
    path = state_dir / _STOP
    fault: object = None
    for _ in _tries():
        try:
            path.unlink(missing_ok=True)
            return Success(None)
        except OSError as error:
            fault = error
    return Failure(f"{path} could not be removed: {fault}")


# --- after the look ---------------------------------------------------------------------------------------------------

def clear_after_person_looked(state_dir: Path = STATE_DIR) -> Result[None, str]:
    """Only a person's click calls this. It asks nothing and clears also when no copy can be written; a Failure = Windows
    did not let the file go."""
    return _clear(state_dir, {"cleared_by": "person"}, None)


def clear_after_agent_look(cause: str, second: str | None, state_dir: Path = STATE_DIR) -> Result[None, str]:
    """Clears, or says why not and changes nothing. What it cannot check itself is in `RULES`."""
    cause, second = cause.strip(), (second or "").strip() or None
    if not cause:
        return Failure("the cause is empty: say what ended the run")

    def refuse(note: NeedsLook) -> str | None:
        if note.state == "running" and _seems_live(note, state_dir / _NOTE):
            return ("the run seems to be going on: its note is less than "
                    f"{RUNNING_S:.0f} s old, or its folder was written in the last {QUIET_S:.0f} s")
        if second is None and _something_lay_over_the_game(note):
            return "something lay over the game: a second agent has to name it too (--second)"
        return None

    return _clear(state_dir, {"cleared_by": "agent", "cause": cause, "second": second}, refuse)


def _something_lay_over_the_game(note: NeedsLook) -> bool:
    return (note.reason == "unknown_window" or note.look.startswith(("not clear: window", "not clear: covered"))
            or "something lay over the game" in note.look)


def _seems_live(note: NeedsLook, path: Path) -> bool:
    now = time.time()
    try:
        started = datetime.fromisoformat(note.written_at)
        written = (started if started.tzinfo else started.replace(tzinfo=UTC)).timestamp()
    except ValueError:
        written = path.stat().st_mtime
    if now - written < RUNNING_S:
        return True
    if not note.run_folder:
        return False
    for folder, _, files in os.walk(note.run_folder):
        for name in files:
            if name.startswith(_CLEARED):  # ours, from a try a moment ago
                continue
            try:
                # not DirEntry.stat(): Windows brings the folder's list up to date only when the file is closed
                if now - os.stat(os.path.join(folder, name)).st_mtime < QUIET_S:
                    return True
            except FileNotFoundError:
                continue
    return False


def _clear(state_dir: Path, words: dict[str, object], refuse: Callable[[NeedsLook], str | None] | None,
           ) -> Result[None, str]:
    """Copies the note with `words`, then removes it. `refuse` None = a person clears: nothing is asked, a copy that
    fails is let go, and no file is as good as a cleared one."""
    path = state_dir / _NOTE
    copied: bytes | None = None
    fault: object = None
    for _ in _tries():
        try:
            with _locked(state_dir):
                raw = _read(path)
                if raw is None:
                    return Success(None) if refuse is None else Failure(f"there is no {path}")
                note = _parse(raw)
                if refuse is not None and (why := refuse(note)):
                    return Failure(why)
                if raw != copied:  # the first turn, or the run has written its end since the last one
                    try:
                        _save_copy(state_dir, note, raw, words)
                    except OSError as error:
                        if refuse is not None:
                            return Failure(f"the copy could not be written, so nothing was cleared: {error}")
                    copied = raw
                path.unlink()
                return Success(None)
        except OSError as error:
            fault = error
    return Failure(f"{path} could not be removed: {fault}")


def _save_copy(state_dir: Path, note: NeedsLook, raw: bytes, words: dict[str, object]) -> None:
    """`needs_look_cleared.json` in the run folder; with a time stamp in its name when that one is there already, or when
    the note names no run folder and the copy goes into `state_dir`. Never overwrites a copy. Raises OSError."""
    fields: dict[str, object] = {**asdict(note), **words, "cleared_at": _now()}
    stamped = f"{_CLEARED}_{datetime.now(UTC):%Y%m%dT%H%M%S%f}Z.json"
    if not note.run_folder:
        _write(state_dir / stamped, {**fields, "content": raw.decode("utf-8", "replace")}, "xb")
        return
    folder = Path(note.run_folder)
    folder.mkdir(parents=True, exist_ok=True)
    try:
        _write(folder / f"{_CLEARED}.json", fields, "xb")
    except FileExistsError:
        _write(folder / stamped, fields, "xb")


# --- the command ------------------------------------------------------------------------------------------------------

def main(argv: list[str] | None = None, state_dir: Path = STATE_DIR) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.needs_look",
                                     description="Show or clear the note about the last farm run's end.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="print the note, or say that there is none")
    clear = commands.add_parser("clear", help="for an agent: remove the note after a look at the pictures")
    clear.add_argument("--cause", required=True, help="what ended the run")
    clear.add_argument("--second", help="what a second agent saw, needed when something lay over the game")
    args = parser.parse_args(argv)
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(errors="backslashreplace")  # an old console code page cannot print every path

    if args.command == "show":
        note = read_needs_look(state_dir)
        print(state_dir / _NOTE)
        if note is None:
            print("nothing to look at")
        else:
            for name, value in asdict(note).items():
                print(f"{name}: {value}")
        return 0
    print(RULES)
    answer = clear_after_agent_look(args.cause, args.second, state_dir)
    if not is_successful(answer):
        print(f"Refused: {answer.failure()}")
        return 1
    print(f"Cleared. A copy with your words is {_CLEARED}*.json in the run folder, or in {state_dir} when the note "
          "named no run folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
