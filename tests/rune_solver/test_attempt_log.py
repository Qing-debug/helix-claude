"""Tests for the rune attempt log (plan task C3, contract R3)."""

import dataclasses
import json
import os
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.rune_solver.attempt_log import (
    ATTEMPT_KEYS,
    AttemptOutcome,
    JsonlRuneLog,
    MemoryRuneSink,
    RuneAttempt,
    RuneSink,
    attempt_to_json,
)

R3_KEYS = ["type", "rune", "attempt", "start_ns", "end_ns", "rune_pos", "char_pos", "read", "pressed",
           "spinning_method", "accuracy_unverified", "outcome", "detail", "burst_dir"]


def _attempt(rune: int = 1, attempt: int = 1) -> RuneAttempt:
    return RuneAttempt(rune=rune, attempt=attempt, start_ns=1_000, end_ns=9_000_000_000, rune_pos=(120, 45),
                       char_pos=(100, 60), read=("UP", "SPINNING", "LEFT", "DOWN"),
                       pressed=("UP", "RIGHT", "LEFT", "DOWN"), spinning_method="classical",
                       accuracy_unverified=True, outcome=AttemptOutcome.SOLVED, detail="",
                       burst_dir="data/runes/bursts/20261027")


def _empty_attempt() -> RuneAttempt:
    return RuneAttempt(rune=2, attempt=1, start_ns=5, end_ns=6, rune_pos=(7, 8), char_pos=None, read=None,
                       pressed=None, spinning_method=None, accuracy_unverified=False,
                       outcome=AttemptOutcome.NO_PANEL, detail="no panel é中", burst_dir=None)


def _lines(path: Path) -> list[str]:
    return path.read_bytes().decode("utf-8").splitlines()


# 1. The JSON shape


def test_attempt_keys_are_exactly_the_14_r3_keys():
    assert len(R3_KEYS) == 14
    assert ATTEMPT_KEYS == frozenset(R3_KEYS)
    assert isinstance(ATTEMPT_KEYS, frozenset)


def test_attempt_to_json_has_exactly_the_r3_keys_and_converts_values():
    d = attempt_to_json(_attempt())
    assert list(d) == R3_KEYS
    assert set(d) == ATTEMPT_KEYS
    assert d["type"] == "rune_attempt"
    assert d["rune"] == 1 and d["attempt"] == 1
    assert d["start_ns"] == 1_000 and d["end_ns"] == 9_000_000_000
    assert type(d["rune_pos"]) is list and d["rune_pos"] == [120, 45]
    assert type(d["char_pos"]) is list and d["char_pos"] == [100, 60]
    assert type(d["read"]) is list and d["read"] == ["UP", "SPINNING", "LEFT", "DOWN"]
    assert type(d["pressed"]) is list and d["pressed"] == ["UP", "RIGHT", "LEFT", "DOWN"]
    assert d["spinning_method"] == "classical"
    assert type(d["outcome"]) is str and d["outcome"] == "solved"
    assert d["detail"] == "" and d["burst_dir"] == "data/runes/bursts/20261027"
    assert json.loads(json.dumps(d)) == d


# 2. None and bool fields


def test_none_fields_are_null_and_accuracy_unverified_is_a_json_bool():
    d = attempt_to_json(_empty_attempt())
    for key in ("char_pos", "read", "pressed", "spinning_method", "burst_dir"):
        assert d[key] is None
    assert d["accuracy_unverified"] is False
    assert d["outcome"] == "no_panel"
    text = json.dumps(d)
    assert '"char_pos": null' in text and '"accuracy_unverified": false' in text
    assert attempt_to_json(_attempt())["accuracy_unverified"] is True
    assert '"accuracy_unverified": true' in json.dumps(attempt_to_json(_attempt()))


# 3. Opening, writing, appending


def test_open_creates_the_file_and_two_writes_give_two_utf8_lines(tmp_path):
    result = JsonlRuneLog.open(tmp_path)
    assert is_successful(result), result
    log = result.unwrap()
    try:
        assert (tmp_path / "rune_attempts.jsonl").is_file()
        assert log.write_attempt(_attempt(attempt=1)) == Success(None)
        assert log.write_attempt(_empty_attempt()) == Success(None)
        # not closed yet: every record is already flushed
        raw = (tmp_path / "rune_attempts.jsonl").read_bytes()
    finally:
        log.close()
    assert raw.endswith(b"\n") and b"\r" not in raw and raw.count(b"\n") == 2
    first, second = (json.loads(s) for s in raw.decode("utf-8").splitlines())
    assert first == attempt_to_json(_attempt(attempt=1))
    assert second == attempt_to_json(_empty_attempt())
    assert second["detail"] == "no panel é中"


def test_open_creates_a_missing_directory(tmp_path):
    directory = tmp_path / "runs" / "rune-1"
    log = JsonlRuneLog.open(directory).unwrap()
    log.close()
    assert (directory / "rune_attempts.jsonl").is_file()


def test_opening_again_appends_and_never_truncates(tmp_path):
    first = JsonlRuneLog.open(tmp_path).unwrap()
    first.write_attempt(_attempt(attempt=1))
    first.write_attempt(_attempt(attempt=2))
    first.close()
    before = _lines(tmp_path / "rune_attempts.jsonl")
    assert len(before) == 2

    second = JsonlRuneLog.open(tmp_path).unwrap()
    assert is_successful(second.write_attempt(_attempt(rune=2, attempt=1)))
    second.close()
    after = _lines(tmp_path / "rune_attempts.jsonl")
    assert len(after) == 3 and after[:2] == before
    assert [json.loads(s)["attempt"] for s in after] == [1, 2, 1]
    assert json.loads(after[2])["rune"] == 2


# 4. fsync


def _count_fsync(monkeypatch) -> list[int]:
    calls: list[int] = []
    real = os.fsync

    def counting(fd: int) -> None:
        calls.append(fd)
        real(fd)

    monkeypatch.setattr(os, "fsync", counting)
    return calls


def test_fsync_true_syncs_once_per_record(tmp_path, monkeypatch):
    calls = _count_fsync(monkeypatch)
    log = JsonlRuneLog.open(tmp_path, fsync=True).unwrap()
    try:
        assert calls == []
        log.write_attempt(_attempt(attempt=1))
        assert len(calls) == 1
        log.write_attempt(_attempt(attempt=2))
        assert len(calls) == 2
    finally:
        log.close()
    assert len(calls) == 2  # closing does not sync again


def test_fsync_defaults_to_true(tmp_path, monkeypatch):
    calls = _count_fsync(monkeypatch)
    log = JsonlRuneLog.open(tmp_path).unwrap()
    try:
        log.write_attempt(_attempt())
    finally:
        log.close()
    assert len(calls) == 1


def test_fsync_false_never_syncs(tmp_path, monkeypatch):
    calls = _count_fsync(monkeypatch)
    log = JsonlRuneLog.open(tmp_path, fsync=False).unwrap()
    try:
        log.write_attempt(_attempt(attempt=1))
        log.write_attempt(_attempt(attempt=2))
    finally:
        log.close()
    assert calls == []
    assert len(_lines(tmp_path / "rune_attempts.jsonl")) == 2  # still flushed per record


# 5. Failures


def test_open_on_a_path_that_is_a_file_is_a_failure_naming_the_path(tmp_path):
    a_file = tmp_path / "not_a_directory"
    a_file.write_text("x")
    result = JsonlRuneLog.open(a_file)
    assert isinstance(result, Failure) and isinstance(result.failure(), str)
    assert str(a_file) in result.failure()
    assert a_file.read_text() == "x"


def test_a_write_after_close_is_a_failure_not_a_raise(tmp_path):
    log = JsonlRuneLog.open(tmp_path).unwrap()
    assert is_successful(log.write_attempt(_attempt()))
    log.close()
    result = log.write_attempt(_attempt(attempt=2))
    assert isinstance(result, Failure) and isinstance(result.failure(), str)
    log.close()  # closing twice is harmless
    assert len(_lines(tmp_path / "rune_attempts.jsonl")) == 1


def test_a_write_that_raises_oserror_is_a_failure_with_the_error_text(tmp_path, monkeypatch):
    log = JsonlRuneLog.open(tmp_path).unwrap()
    try:
        def broken(fd: int) -> None:
            raise OSError("disk gone")

        monkeypatch.setattr(os, "fsync", broken)
        result = log.write_attempt(_attempt())
        assert isinstance(result, Failure) and "disk gone" in result.failure()
        monkeypatch.undo()
    finally:
        log.close()


def test_a_file_write_that_raises_oserror_is_a_failure_with_the_error_text(tmp_path, monkeypatch):
    real_open = Path.open

    class FailingWrite:
        def __init__(self, inner):
            self._inner = inner

        def write(self, data):
            raise OSError(28, "simulated disk full")

        def __getattr__(self, name):
            return getattr(self._inner, name)

    def opener(self, mode="r", *args, **kwargs):
        handle = real_open(self, mode, *args, **kwargs)
        if self.name == "rune_attempts.jsonl" and mode == "ab":
            return FailingWrite(handle)
        return handle

    monkeypatch.setattr(Path, "open", opener)
    log = JsonlRuneLog.open(tmp_path).unwrap()
    monkeypatch.undo()
    try:
        result = log.write_attempt(_attempt())
        assert isinstance(result, Failure) and "simulated disk full" in result.failure()
    finally:
        log.close()


def test_a_wrong_typed_record_is_a_failure_and_writes_nothing(tmp_path):
    log = JsonlRuneLog.open(tmp_path).unwrap()
    try:
        bad = dataclasses.replace(_attempt(), outcome="solved")  # type: ignore[arg-type]
        result = log.write_attempt(bad)
        assert isinstance(result, Failure) and isinstance(result.failure(), str)
        assert (tmp_path / "rune_attempts.jsonl").read_bytes() == b""
        assert is_successful(log.write_attempt(_attempt()))  # the log still works afterwards
        assert len(_lines(tmp_path / "rune_attempts.jsonl")) == 1
    finally:
        log.close()


# 6. MemoryRuneSink


def test_memory_sink_keeps_records_in_order_and_never_fails():
    sink = MemoryRuneSink()
    assert sink.attempts == []
    recs = [_attempt(attempt=i) for i in range(1, 4)]
    for rec in recs:
        assert sink.write_attempt(rec) == Success(None)
    assert sink.attempts == recs
    assert MemoryRuneSink().attempts == []  # each sink has its own list


def test_both_sinks_satisfy_rune_sink(tmp_path):
    log = JsonlRuneLog.open(tmp_path).unwrap()
    try:
        for sink in (MemoryRuneSink(), log):
            typed: RuneSink = sink
            assert typed.write_attempt(_attempt()) == Success(None)
    finally:
        log.close()


# 7. Frozen record and outcome values


def test_rune_attempt_is_frozen():
    with pytest.raises(dataclasses.FrozenInstanceError):
        _attempt().attempt = 9  # type: ignore[misc]


def test_attempt_outcome_values_are_the_r3_strings():
    # The nine of R3, then H150's "bad_minimap" (the approach's rope hold on a bad minimap picture ends the run), then
    # H157's "no_route" (C18b: the map has no route to the rune; ends the run).
    # Then H154's "arrow_input_ignored" (the board refused the four arrow keys, so nothing was pressed), and "guarded"
    # (the farm's guard said no before a key, DES-B5a 1.3).
    assert [o.value for o in AttemptOutcome] == ["solved", "failed", "unknown", "no_panel", "bad_read", "rune_gone",
                                                 "unreached", "stopped", "link_down", "bad_minimap", "no_route",
                                                 "arrow_input_ignored", "guarded"]


def test_arrows_ignored_goes_through_the_file_with_nothing_pressed(tmp_path):
    rec = dataclasses.replace(_attempt(), outcome=AttemptOutcome.ARROWS_IGNORED, pressed=None,
                              detail="arrow keys: REJECTED; chose UP RIGHT LEFT DOWN")
    log = JsonlRuneLog.open(tmp_path).unwrap()
    try:
        assert log.write_attempt(rec) == Success(None)
    finally:
        log.close()
    [line] = _lines(tmp_path / "rune_attempts.jsonl")
    got = json.loads(line)
    assert got["outcome"] == "arrow_input_ignored" and got["pressed"] is None
    assert got["detail"] == "arrow keys: REJECTED; chose UP RIGHT LEFT DOWN"


# 8. A torn last line (same repair as the leg log)


def test_opening_a_file_with_a_torn_last_line_starts_a_new_line(tmp_path):
    first = JsonlRuneLog.open(tmp_path).unwrap()
    first.write_attempt(_attempt(attempt=1))
    first.close()
    with (tmp_path / "rune_attempts.jsonl").open("ab") as f:
        f.write(b'{"type": "rune_attempt", "ru')  # torn mid-record, no newline

    second = JsonlRuneLog.open(tmp_path).unwrap()
    assert is_successful(second.write_attempt(_attempt(attempt=2)))
    second.close()
    lines = _lines(tmp_path / "rune_attempts.jsonl")
    assert len(lines) == 3 and lines[1].startswith('{"type": "rune_attempt", "ru')
    assert [json.loads(lines[0])["attempt"], json.loads(lines[2])["attempt"]] == [1, 2]
