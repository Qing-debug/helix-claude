"""When each skill may be pressed again (`src/farm/cooldowns.py`, DES-B2a 2.4)."""
import numpy as np
import pytest

from fakes import S, active, kit
from src.classes.kit import Role, SkillKind
from src.farm.cooldowns import CooldownBook
from src.input.timing import TimingModel

SUMMON = active("summon", SkillKind.KEEP_UP, Role.SETUP, cooldown_s=60.0, duration_s=55.0)
ORDER = active("order", needs=("summon",), cooldown_s=12.0)
FILLER = active("filler", role=Role.FILLER)
DONE = 1000 * S


def book(*skills) -> CooldownBook:
    return CooldownBook(kit(*skills), TimingModel(np.random.default_rng(1)))


def due(cooldowns: CooldownBook, now_ns: int) -> set[str]:
    return {skill.skill.id for skill in cooldowns.due(now_ns)}


def test_nothing_cast_all_is_due_but_what_needs_it():
    assert due(book(SUMMON, ORDER, FILLER), DONE) == {"summon", "filler"}


# the wait: the longer of cooldown and duration, for an attack as for a skill that is kept up
@pytest.mark.parametrize("skill, wait_s", [
    (active("area", cooldown_s=10.0, duration_s=30.0), 30),
    (active("long", SkillKind.KEEP_UP, cooldown_s=60.0, duration_s=90.0), 90),
    (SUMMON, 60),
    (active("buff", SkillKind.KEEP_UP, Role.BUFF, duration_s=200.0), 200),
])
def test_due_again_after_the_wait_and_never_before(skill, wait_s: int):
    cooldowns = book(skill)
    for n in range(1000):
        done_ns = DONE + n * 1000 * S
        cooldowns.cast(skill, done_ns)
        assert not due(cooldowns, done_ns + wait_s * S)  # a reaction late, never on the dot
        assert due(cooldowns, done_ns + (wait_s + 1) * S) == {skill.skill.id}  # and no later than 1 s


def test_a_skill_without_a_wait_is_due_at_once():
    cooldowns = book(FILLER)
    cooldowns.cast(FILLER, DONE)
    assert due(cooldowns, DONE) == {"filler"}


def test_a_needed_summon_counts_until_1_s_before_it_leaves():
    cooldowns = book(SUMMON, ORDER)
    cooldowns.cast(SUMMON, DONE)
    assert due(cooldowns, DONE + 54 * S - 1) == {"order"}
    assert due(cooldowns, DONE + 54 * S) == set()
