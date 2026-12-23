"""A class's differences are data (H198): the farm engine and its parts name no class, no skill and no kind of move."""
from pathlib import Path

import pytest

from src.classes.table import CLASS_TABLE

FARM = Path(__file__).resolve().parents[2] / "src" / "farm"
FILES = tuple(sorted(path.relative_to(FARM).with_suffix("").as_posix() for path in FARM.rglob("*.py")))


@pytest.mark.parametrize("name", FILES)
def test_no_class_or_skill_name_in_src_farm(name):
    words = {"teleport"}
    for data in CLASS_TABLE.values():
        words |= {data.key, data.name} | {word for skill in data.kit for word in (skill.id, skill.name)}
    assert len(words) > 10  # the kits were read
    text = (FARM / f"{name}.py").read_text(encoding="utf-8").lower()
    assert [word for word in sorted(words) if word.lower() in text] == []
