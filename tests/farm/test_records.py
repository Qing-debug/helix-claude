"""Tests for the lines of farm.jsonl, `src/farm/records.py` (full bot, DES-B2a 2.10, unit E1)."""

import subprocess
import sys
from dataclasses import FrozenInstanceError, fields, is_dataclass
from pathlib import Path
from typing import get_args

import pytest

from src.farm import records
from src.farm.records import FarmRecord

REPO = Path(__file__).resolve().parents[2]
COMMON = ["t_ns", "lap", "leg", "pos"]
OWN = {
    "CastRecord": ["skill", "key", "why", "done_ns", "error", "facing", "down_ns"],
    "DrinkRecord": ["what", "before", "done_ns", "error"],
    "RuneVisitRecord": ["rune", "first_seen_ns", "end_ns", "rounds", "tries", "outcome"],
    "HudRecord": ["hp", "mp", "exp", "level", "exp_points"],
    "SafetyRecord": ["cause", "detail", "first"],
    "MeasureRecord": ["measurement", "step", "action", "done_ns", "error", "data"],
    "RuneSeenRecord": ["rune", "first_seen_ns"],
    "HoldRecord": ["reason", "end_ns"],
    "ReleaseRecord": ["source", "trigger_ns", "done_ns", "after_ms"],
    "RuneWatchRecord": ["reason"],
}


@pytest.mark.parametrize("name", OWN)
def test_every_record_is_frozen_and_begins_with_the_common_fields(name):
    cls = getattr(records, name)
    assert is_dataclass(cls) and cls.__bases__ == (object,)
    names = [f.name for f in fields(cls)]
    # the order is part of the contract: the writers build some records by position
    assert names == COMMON + OWN[name]
    assert [f.type for f in fields(cls)][:4] == [int, int, int, tuple[int, int] | None]
    record = cls(*range(len(names)))
    with pytest.raises(FrozenInstanceError):
        record.t_ns = 5


def test_farm_record_names_all_ten():
    assert [cls.__name__ for cls in get_args(FarmRecord)] == list(OWN)
    in_file = [name for name, obj in vars(records).items() if is_dataclass(obj)]
    assert in_file == list(OWN)


def test_import_loads_nothing_of_ours():
    code = ("import sys; sys.path.insert(0, '.'); import src.farm.records; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] == 'src'))")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "['src', 'src.farm', 'src.farm.records']"
