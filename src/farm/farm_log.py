"""`farm.jsonl`, the log of a farm run (design 4.11, DES-B9 2.1).

One JSON object per line: `kind` (the record's class without "Record", lower case) and the record's fields in their
order; the first line is `{"kind": "head", "version": 1}`. A reader skips kinds and fields it does not know; a changed
meaning raises `VERSION`. Lines of two threads may be out of order in time: readers sort by `t_ns`. No `fsync` per line
(it would cost milliseconds between two moves; Windows keeps what a killed process has written), one in `close`.
"""

import json
import os
import threading
from collections.abc import Mapping
from dataclasses import fields
from io import RawIOBase
from pathlib import Path

from returns.result import Failure, Result, Success

from src.farm.records import FarmRecord
from src.farm.summary import summarize_run, write_summary
from src.route.session import StopReport

FARM_LOG = "farm.jsonl"
VERSION = 1
_NOT_OPEN = "the farm log is not open"


def _plain(value: object) -> dict:
    if isinstance(value, Mapping):  # `MeasureRecord.data` may be any mapping
        return dict(value)
    raise TypeError(f"{type(value).__name__} cannot go into a log line")


def _encode(line: Mapping[str, object]) -> bytes:
    return (json.dumps(line, allow_nan=False, ensure_ascii=False, default=_plain) + "\n").encode("utf-8")


class FarmLog:
    """One line per record; `write` may be called from any thread. A `Failure` never ends the run."""

    def __init__(self) -> None:
        self.lost_lines = 0  # records given to an open log that are not in the file
        self._lock = threading.Lock()
        self._file: RawIOBase | None = None
        self._out: Path | None = None  # the folder of the log this object opened
        self._closed = False
        self._torn = False  # the last write failed and may have left half a line

    def open(self, out: Path) -> Result[None, str]:
        """Before the run: starts `<out>/farm.jsonl`. A folder that has one already is refused."""
        path = Path(out) / FARM_LOG
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            file = open(path, "xb", buffering=0)  # "x": two runs never share a file
        except OSError as error:
            return Failure(f"cannot start the farm log {path}: {error}")
        with self._lock:
            self._file, self._out = file, Path(out)
            head = self._put(_encode({"kind": "head", "version": VERSION}))
        if isinstance(head, Failure):
            with self._lock:
                self._file = self._out = None
            file.close()
        return head

    def write(self, record: FarmRecord) -> Result[None, str]:
        """Adds one line. Never raises."""
        try:
            kind = type(record).__name__.removesuffix("Record").lower()
            line = _encode({"kind": kind, **{f.name: getattr(record, f.name) for f in fields(record)}})
        except (TypeError, ValueError) as error:  # a NaN, or a value JSON has no form for
            with self._lock:
                if self._file is not None:
                    self.lost_lines += 1
            return Failure(f"cannot write a farm log line: {error}")
        with self._lock:
            return self._put(line)

    def _put(self, line: bytes) -> Result[None, str]:
        """Under `_lock`: one `write` call for one line."""
        if self._file is None:
            return Failure(_NOT_OPEN)
        if self._torn:
            line = b"\n" + line  # so that half a line does not spoil this one
        try:
            written = self._file.write(line)
            problem = None if written == len(line) else f"only {written} of {len(line)} bytes written"
        except OSError as error:
            problem = str(error)
        self._torn = problem is not None
        if problem is None:
            return Success(None)
        self.lost_lines += 1
        return Failure(f"cannot write the farm log: {problem}")

    def close(self, end: StopReport | None) -> Result[None, str]:
        """After the run: writes `farm_summary.json` too. A second call does nothing; a log that was never opened
        writes nothing. Never raises."""
        with self._lock:
            if self._closed:
                return Success(None)
            file, self._file = self._file, None
            if file is None:
                return Failure(_NOT_OPEN)
            self._closed = True
            try:
                os.fsync(file.fileno())
                file.close()
            except OSError as error:
                problem = f"cannot close the farm log: {error}"
            else:
                problem = None
        assert self._out is not None
        try:  # anything at all: the end of the run must go on to the needs-a-look file
            write_summary(self._out, summarize_run(self._out, end, self.lost_lines))
        except Exception as error:
            problem = f"cannot write the farm summary: {type(error).__name__}: {error}"
        return Success(None) if problem is None else Failure(problem)
