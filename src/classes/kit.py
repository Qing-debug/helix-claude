"""A class's kit as data (design 4.3 and 4.11, DES-B3 2.1): one skill, and the rules a kit keeps.

A leaf: pure, no clock, and no key (a profile binds the keys; this package may not import `src.input`). A new class adds
a data file with its skills, as `kanna_kit.py`, and gives the tuple to its entry in `table.py`; nothing else names a
class or one of its skills (H198). Times are seconds (`_s`) or milliseconds (`_ms`), `Reach` is game px.
"""

import itertools
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum, auto
from typing import Literal, get_args, get_type_hints

_ID = re.compile(r"[a-z][a-z0-9_]*")
_TOP_LEVEL = 300  # the highest character level
_MAX_HOLD_S = 10.0


class SkillKind(Enum):
    ATTACK = auto()    # press it when it is ready
    KEEP_UP = auto()   # press it again when it runs out
    HOLD = auto()      # like an attack, held for `hold_s`
    TOGGLE = auto()    # press it once, again only when it is off
    SEQUENCE = auto()  # the skills of `steps`, in order


class Role(Enum):
    FILLER = auto()  # one per kit and level: the attack for "nothing better is ready"
    AREA = auto()
    SETUP = auto()
    BUFF = auto()
    BURST = auto()


@dataclass(frozen=True)
class Reach:
    """How far a skill reaches from the character's point; "ahead" is the side she faces."""

    ahead_px: int
    behind_px: int
    up_px: int
    down_px: int


@dataclass(frozen=True)
class KitSkill:
    """One skill. It is due again after `cooldown_s` (ATTACK) or `max(cooldown_s, duration_s)` (KEEP_UP) from the cast;
    a `needs` target counts as active for its `duration_s`."""

    id: str  # snake_case, never changed later: profiles, farm files and logs use it
    name: str
    kind: SkillKind
    role: Role
    order: int  # who goes first, lowest first; a profile may change it
    from_level: int  # first character level that can have it
    until_level: int | None  # last level that uses it, when a later version replaces it
    cooldown_s: float
    duration_s: float | None  # None = it has none (an attack)
    lock_ms: int | None  # time the character cannot act after the key; None = not measured
    reach: Reach | None  # None = not measured
    source: str  # note and section, or measurement id
    # from here on the defaults describe an ordinary tap, so a row names only what is special
    needs: tuple[str, ...] = ()  # ids that must be active: a summon that is out, a toggle that is on
    arrow: Literal["none", "up", "down", "side"] = "none"
    arrow_timing: Literal["held", "after"] = "held"
    presses: int = 1
    second_press_s: tuple[float, float] | None = None  # at least and at most this long after the first
    lives: Literal["self", "follows", "placed"] = "self"  # KEEP_UP
    max_active: int = 1  # KEEP_UP
    gauge: bool = False  # the HUD shows its time left
    before_rune: bool = False  # cast just before a rune visit
    hold_s: float | None = None  # HOLD
    moves_while_held: bool = False  # HOLD
    steps: tuple[str, ...] = ()  # SEQUENCE: ids in order
    step_wait_ms: int = 0  # SEQUENCE
    charges: int = 1
    charge_refill_s: float | None = None
    cooldown_group: str | None = None
    ground: Literal["stand", "any", "air"] = "stand"
    moves_character: bool = False


# the fields that take one of a few words: the words are read off the annotations, so they are written once
_WORDS = {name: get_args(get_type_hints(KitSkill)[name]) for name in ("arrow", "arrow_timing", "lives", "ground")}


def rows_for(kit: Sequence[KitSkill], level: int) -> tuple[KitSkill, ...]:
    """The rows usable at `level`, in kit order."""
    return tuple(skill for skill in kit
                 if skill.from_level <= level and (skill.until_level is None or level <= skill.until_level))


def kit_problems(kit: Sequence[KitSkill]) -> list[str]:
    """What is wrong with a kit, one line each; empty = sound. A test runs it over every class of the table."""
    return [*_id_problems(kit), *_filler_problems(kit), *_skill_problems(kit), *_order_problems(kit)]


def _id_problems(kit: Sequence[KitSkill]) -> list[str]:
    problems = [f"{skill.id}: an id has lower case letters, digits and _ only, and starts with a letter"
                for skill in kit if not _ID.fullmatch(skill.id)]
    counts = Counter(skill.id for skill in kit)
    return problems + [f"{id}: {count} rows have this id" for id, count in counts.items() if count > 1]


def _filler_problems(kit: Sequence[KitSkill]) -> list[str]:
    """From the first filler's level on there is one filler at every level, and it is always ready."""
    fillers = [skill for skill in kit if skill.role is Role.FILLER]
    problems = [f"{skill.id}: a FILLER is an ATTACK or a HOLD with no cooldown and no needs" for skill in fillers
                if skill.kind not in (SkillKind.ATTACK, SkillKind.HOLD) or skill.cooldown_s != 0 or skill.needs]
    if not fillers:
        return problems
    levels = range(min(skill.from_level for skill in fillers), _TOP_LEVEL + 1)
    for ids, run in itertools.groupby(levels, lambda level: tuple(skill.id for skill in rows_for(fillers, level))):
        if len(ids) != 1:
            run = list(run)
            what = f"more than one FILLER: {', '.join(ids)}" if ids else "no FILLER"
            problems.append(f"levels {run[0]} to {run[-1]}: {what}")
    return problems


def _skill_problems(kit: Sequence[KitSkill]) -> list[str]:
    by_id = {skill.id: skill for skill in kit}
    problems: list[str] = []
    for skill in kit:
        levels = range(skill.from_level, (_TOP_LEVEL if skill.until_level is None else skill.until_level) + 1)
        for other in (*skill.needs, *skill.steps):
            if other not in by_id:
                problems.append(f"{skill.id}: nothing in the kit is called {other}")
                continue
            gap = next((level for level in levels if all(row.id != other for row in rows_for(kit, level))), None)
            if gap is not None:
                problems.append(f"{skill.id}: {other} is not a row at level {gap}")
        for other in skill.needs:
            target = by_id.get(other)
            if target is not None and target.duration_s is None and target.kind is not SkillKind.TOGGLE:
                problems.append(f"{skill.id}: {other} is needed but has no duration_s and is not a TOGGLE")
        if skill.kind is SkillKind.KEEP_UP and skill.duration_s is None:
            problems.append(f"{skill.id}: a KEEP_UP needs a duration_s")
        if skill.kind is SkillKind.HOLD:
            if skill.hold_s is None or not 0 < skill.hold_s <= _MAX_HOLD_S:
                problems.append(f"{skill.id}: a HOLD needs a hold_s above 0 and at most {_MAX_HOLD_S:g}")
        elif skill.hold_s is not None:
            problems.append(f"{skill.id}: only a HOLD has a hold_s")
        if skill.kind is SkillKind.SEQUENCE:
            if not skill.steps:
                problems.append(f"{skill.id}: a SEQUENCE needs steps")
        elif skill.steps:
            problems.append(f"{skill.id}: only a SEQUENCE has steps")
        problems += [f"{skill.id}: {name} is one of {', '.join(words)}, not {getattr(skill, name)!r}"
                     for name, words in _WORDS.items() if getattr(skill, name) not in words]
        if not skill.source.strip():
            problems.append(f"{skill.id}: no source")
    return problems


def _order_problems(kit: Sequence[KitSkill]) -> list[str]:
    """Two rows that share a level differ in `order`, so the choice never depends on the place in the file."""
    problems: list[str] = []
    for one, two in itertools.combinations(kit, 2):
        level = max(one.from_level, two.from_level)  # the lowest level they can share
        if one.order == two.order and len(rows_for((one, two), level)) == 2:
            problems.append(f"{one.id} and {two.id}: both have order {one.order} at level {level}")
    return problems
