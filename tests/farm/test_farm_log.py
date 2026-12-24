"""`FarmLog` (DES-B9 2.1): one line per record, nothing lost without a `Failure`."""

import json
import math
import os
import threading
import time
from pathlib import Path
from types import MappingProxyType
from typing import Any

from returns.pipeline import is_successful

from src.farm import farm_log, records
from src.farm.farm_log import FarmLog

CAST = records.CastRecord(5, 1, 2, (3, 4), "a_skill", "A", "attack", 9, None)


def _lines(out: Path) -> list[dict]:
    return [json.loads(line) for line in (out / "farm.jsonl").read_text(encoding="utf-8").split("\n") if line]


def _opened(out: Path) -> FarmLog:
    log = FarmLog()
    assert is_successful(log.open(out))
    return log


def test_every_kind_of_record_is_one_line(tmp_path):
    head = (1, 0, 0, (2, 3))
    all_ten = [
        CAST,
        records.DrinkRecord(*head, "hp", 0.4, 8, None),
        records.RuneVisitRecord(*head, 1, 1, 9, 1, 1, "solved"),
        records.HudRecord(*head, 0.5, None, 0.25, 53, 100),
        records.SafetyRecord(1, -1, -1, None, "died", "She died.", True),
        records.MeasureRecord(*head, "M6", 1, "cast", 4, None, MappingProxyType({"lock_ms": 640.0})),
        records.RuneSeenRecord(*head, 1, 1),
        records.HoldRecord(*head, "why", 7),
        records.ReleaseRecord(3, -1, -1, None, "timer", 2, 3, 0.001),
        records.RuneWatchRecord(3, -1, -1, None, "broke"),
    ]
    log = _opened(tmp_path / "new")
    assert all(is_successful(log.write(record)) for record in all_ten)
    assert is_successful(log.close(None))
    head_line, *lines = _lines(tmp_path / "new")
    assert head_line == {"kind": "head", "version": 1}
    assert [line["kind"] for line in lines] == [
        "cast", "drink", "runevisit", "hud", "safety", "measure", "runeseen", "hold", "release", "runewatch"]
    assert lines[0] == {"kind": "cast", "t_ns": 5, "lap": 1, "leg": 2, "pos": [3, 4], "skill": "a_skill", "key": "A",
                        "why": "attack", "done_ns": 9, "error": None, "facing": None, "down_ns": None}
    assert lines[5]["data"] == {"lock_ms": 640.0}


def test_no_fsync_before_close(tmp_path, monkeypatch):
    synced = []
    monkeypatch.setattr(os, "fsync", synced.append)
    log = _opened(tmp_path)
    log.write(CAST)
    assert synced == []
    log.close(None)
    assert len(synced) == 1


def test_write_is_quick(tmp_path):
    log = _opened(tmp_path)
    took = []
    for _ in range(2000):
        start = time.perf_counter_ns()
        log.write(CAST)
        took.append(time.perf_counter_ns() - start)
    log.close(None)
    took.sort()
    assert took[1000] < 1_000_000 and took[1980] < 5_000_000


def test_two_threads_never_mix_lines(tmp_path):
    log = _opened(tmp_path)
    threads = [threading.Thread(target=lambda: [log.write(CAST) for _ in range(2000)]) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    log.close(None)
    assert len(_lines(tmp_path)) == 4001


def test_a_failed_or_half_write_is_a_failure_and_the_next_line_is_whole(tmp_path, monkeypatch):
    fail: list[str] = []
    real = open

    class Flaky:
        def __init__(self, file):
            self.file = file

        def write(self, data):
            how = fail.pop() if fail else ""
            if how == "raise":
                raise OSError("disk full")
            return self.file.write(data[:7] if how == "half" else data)

        def fileno(self):
            return self.file.fileno()

        def close(self):
            self.file.close()

    monkeypatch.setattr(farm_log, "open", lambda *a, **k: Flaky(real(*a, **k)), raising=False)
    log = _opened(tmp_path)
    for how in ("raise", "half"):
        fail.append(how)
        assert not is_successful(log.write(CAST))
        assert is_successful(log.write(CAST))
    log.close(None)
    assert log.lost_lines == 2
    text = (tmp_path / "farm.jsonl").read_text(encoding="utf-8").split("\n")
    assert sum(line.startswith('{"kind": "cast"') and line.endswith("}") for line in text) == 2


def test_a_value_json_cannot_say_is_a_failure(tmp_path):
    log = _opened(tmp_path)
    odd: Any = object()  # no JSON form
    for bad in (math.nan, odd):
        assert not is_successful(log.write(records.DrinkRecord(1, 0, 0, None, "hp", bad, 2, None)))
    log.close(None)
    assert log.lost_lines == 2 and len(_lines(tmp_path)) == 1


def test_open_refuses_an_existing_log_and_writes_nothing_into_it(tmp_path):
    (tmp_path / "farm.jsonl").write_bytes(b"another run\n")
    log = FarmLog()
    assert not is_successful(log.open(tmp_path))
    assert not is_successful(log.write(CAST))
    assert not is_successful(log.close(None))
    assert [p.name for p in tmp_path.iterdir()] == ["farm.jsonl"]
    assert (tmp_path / "farm.jsonl").read_bytes() == b"another run\n"


def test_write_needs_an_open_log_and_close_may_come_twice(tmp_path):
    log = FarmLog()
    assert not is_successful(log.write(CAST))
    log.open(tmp_path)
    assert is_successful(log.close(None)) and is_successful(log.close(None))
    assert not is_successful(log.write(CAST))
