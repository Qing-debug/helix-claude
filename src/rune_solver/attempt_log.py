"""Rune attempt log (plan task C3, contract R3): the records the rune trip writes and the JSONL file Feature D reads.

`JsonlRuneLog` appends one JSON object per line to `rune_attempts.jsonl` in one directory. Each record is written with
one `write` call, then `flush()`, then `os.fsync()` when `fsync` is true, so a crash loses at most the record being
written. A write that cannot happen (the log is closed, the disk fails, a field is not JSON-serialisable, a float is
NaN or infinite, a field has the wrong type) returns `Failure(str)` and never raises; a record that cannot be
converted or serialised writes nothing.

Where the plan is silent (the same choices as `src/route/leg_log.py`, which this module deliberately does not import so
Feature D can change either log): the directory (and its parents) is created if missing, the file is opened for append
in binary mode so `\\n` is never turned into `\\r\\n` on Windows, `JsonlRuneLog(...)` itself raises `OSError` when it
cannot open (use `open` for a `Result`), `close` is idempotent, the JSON is strict (`allow_nan=False`), and when an
existing file's last byte is not a newline (a line torn by a crash) a newline is written first so the next record
starts its own line.
"""

import contextlib
import json
import os
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import BinaryIO, Protocol

from returns.result import Failure, Result, Success

ATTEMPTS_FILE = "rune_attempts.jsonl"


class AttemptOutcome(StrEnum):
    SOLVED = "solved"
    FAILED = "failed"
    UNKNOWN = "unknown"
    NO_PANEL = "no_panel"
    BAD_READ = "bad_read"
    RUNE_GONE = "rune_gone"
    UNREACHED = "unreached"
    STOPPED = "stopped"
    LINK_DOWN = "link_down"
    # H150, H152: the minimap picture stayed bad for 10 s in a row, at any read of the walk to the rune (the rope
    # hold included) or in the walker's leg; ends the run
    BAD_MINIMAP = "bad_minimap"
    # H157 (C18b rule 4): the trip graph has no route from a read it places to the rune's node, or could not be built;
    # ends the run (exit 14)
    NO_ROUTE = "no_route"
    # H154: the board refused the four arrow keys, so nothing was pressed: no try, no answer ruled out; the trip goes on
    ARROWS_IGNORED = "arrow_input_ignored"
    # H154, C6: the farm's guard (`RuneHooks.may_press`) said no before the interact key or before the arrow keys, and
    # that key was not sent (`detail` says which): no try, no answer ruled out; the trip goes on
    GUARDED = "guarded"


@dataclass(frozen=True)
class RuneAttempt:
    rune: int                      # 1, 2, ... per run: a new number each time the watch reports a new rune
    attempt: int                   # 1, 2, ... within that rune
    start_ns: int
    end_ns: int
    rune_pos: tuple[int, int]      # minimap px
    char_pos: tuple[int, int] | None
    read: tuple[str, ...] | None          # Arrow names as Stage B read them, e.g. ("UP", "SPINNING", ...)
    pressed: tuple[str, ...] | None       # Key names sent, None if nothing was sent
    spinning_method: str | None           # spinning.METHOD_NAME when any arrow was SPINNING
    accuracy_unverified: bool             # spinning.ACCURACY_UNVERIFIED when any arrow was SPINNING, else False
    outcome: AttemptOutcome
    detail: str                           # "" or the Failure text
    burst_dir: str | None                 # where the burst frames were saved, if any (C18)


class RuneSink(Protocol):
    def write_attempt(self, rec: RuneAttempt) -> Result[None, str]: ...


class MemoryRuneSink:
    """Keeps the records in `.attempts`, in write order; never fails."""

    def __init__(self) -> None:
        self.attempts: list[RuneAttempt] = []

    def write_attempt(self, rec: RuneAttempt) -> Result[None, str]:
        self.attempts.append(rec)
        return Success(None)


ATTEMPT_KEYS: frozenset[str] = frozenset({
    "type", "rune", "attempt", "start_ns", "end_ns", "rune_pos", "char_pos", "read", "pressed", "spinning_method",
    "accuracy_unverified", "outcome", "detail", "burst_dir",
})


def attempt_to_json(rec: RuneAttempt) -> dict:
    return {
        "type": "rune_attempt",
        "rune": rec.rune,
        "attempt": rec.attempt,
        "start_ns": rec.start_ns,
        "end_ns": rec.end_ns,
        "rune_pos": list(rec.rune_pos),
        "char_pos": None if rec.char_pos is None else list(rec.char_pos),
        "read": None if rec.read is None else list(rec.read),
        "pressed": None if rec.pressed is None else list(rec.pressed),
        "spinning_method": rec.spinning_method,
        "accuracy_unverified": rec.accuracy_unverified,
        "outcome": rec.outcome.value,
        "detail": rec.detail,
        "burst_dir": rec.burst_dir,
    }


def _open_for_append(path: Path) -> BinaryIO:
    """Open `path` for append (binary). If the file ends in a torn line, end that line first."""
    handle = path.open("ab")
    try:
        if handle.tell() > 0:  # append mode: tell() is the file size
            with path.open("rb") as reader:
                reader.seek(-1, os.SEEK_END)
                if reader.read(1) != b"\n":
                    handle.write(b"\n")
                    handle.flush()
    except OSError:
        handle.close()
        raise
    return handle


class JsonlRuneLog:
    """Appends rune attempt records to `rune_attempts.jsonl` in `directory` (see the module docstring)."""

    def __init__(self, directory: Path, fsync: bool = True) -> None:
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        self._fsync = fsync
        self._closed = False
        self._file: BinaryIO = _open_for_append(directory / ATTEMPTS_FILE)

    @classmethod
    def open(cls, directory: Path, fsync: bool = True) -> Result["JsonlRuneLog", str]:
        try:
            return Success(cls(directory, fsync))
        except OSError as e:
            return Failure(f"cannot open the rune attempt log in {directory}: {e}")

    def write_attempt(self, rec: RuneAttempt) -> Result[None, str]:
        if self._closed:
            return Failure("the rune attempt log is closed")
        try:
            # convert and serialise first: a bad record writes nothing
            line = (json.dumps(attempt_to_json(rec), allow_nan=False) + "\n").encode("utf-8")
            self._file.write(line)
            self._file.flush()
            if self._fsync:
                os.fsync(self._file.fileno())
        except (OSError, TypeError, ValueError, AttributeError) as e:
            return Failure(f"cannot write the rune attempt record: {e}")
        return Success(None)

    def close(self) -> None:
        """Close the file. Every record was flushed when written, so a failing close loses nothing."""
        self._closed = True
        with contextlib.suppress(OSError):
            self._file.close()
