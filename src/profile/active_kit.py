"""The skills of a profile that the engine will use (design 4.11, DES-B3 2.5): each with its key, and with the profile's
settings put over the kit's values. What the engine cannot do yet is refused and never guessed: the user can switch that
skill off and start. Pure: no file, thread or clock.
"""
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from returns.result import Failure, Result, Success

from src.classes.kit import KitSkill, SkillKind, rows_for
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key, key_name
from src.profile.profile import Profile, SkillSetting, key_twice

DEFAULT_LOCK_MS = 900  # [first value] no source has a lock time; too long costs the difference, too short loses a cast
# what the engine cannot do yet: the words for the user, and the test of a row. An entry goes when the engine can do it
NOT_BUILT: tuple[tuple[str, Callable[[KitSkill], bool]], ...] = (
    ("held attacks", lambda skill: skill.kind is SkillKind.HOLD),
    ("skills that are switched on and off", lambda skill: skill.kind is SkillKind.TOGGLE),
    ("skill sequences", lambda skill: skill.kind is SkillKind.SEQUENCE),
    ("skills pressed more than once", lambda skill: skill.presses > 1),
    ("a second press", lambda skill: skill.second_press_s is not None),
    ("an arrow pressed after the skill", lambda skill: skill.arrow_timing == "after"),
    ("more than one placed at once", lambda skill: skill.max_active > 1),
    ("skills with charges", lambda skill: skill.charges > 1),
    ("a cooldown shared with other skills", lambda skill: skill.cooldown_group is not None),
    ("skills used in the air", lambda skill: skill.ground == "air"),
    ("skills that move the character", lambda skill: skill.moves_character),
)


@dataclass(frozen=True)
class ActiveSkill:
    skill: KitSkill
    key: Key
    lock_ms: int  # the measured value, else DEFAULT_LOCK_MS
    order: int  # these three with the profile's settings applied: read them here, not in `skill`
    cooldown_s: float
    duration_s: float | None


@dataclass(frozen=True)
class ActiveKit:
    level: int
    skills: tuple[ActiveSkill, ...]  # kit order; only skills with a key that are switched on
    left_out: tuple[str, ...]  # one line per other skill of the level

    def by_id(self, skill_id: str) -> ActiveSkill | None:
        return next((active for active in self.skills if active.skill.id == skill_id), None)


def kit_for(kit: Sequence[KitSkill], profile: Profile) -> Result[ActiveKit, str]:
    """The active kit of `profile`, whose class has the skills of `kit`."""
    data = CLASS_TABLE.get(profile.class_key)  # a class that is not in the table is a made-up one of a test
    if data is not None and data.hp_is_cost:
        return Failure(f"Helix cannot play a {data.name} yet: her attacks cost HP")
    by_id = {skill.id: skill for skill in kit}
    problem = _key_problem(by_id, profile) or key_twice(profile)
    if problem is not None:
        return Failure(problem)

    wanted: dict[str, KitSkill] = {}
    left_out: list[str] = []
    for skill in rows_for(kit, profile.level):
        if skill.id not in profile.keys:
            left_out.append(f"{skill.name}: no key")
        elif not profile.skills.get(skill.id, SkillSetting()).on:
            left_out.append(f"{skill.name}: switched off")
        else:
            wanted[skill.id] = skill
    for skill in wanted.values():
        for text, test in NOT_BUILT:
            if test(skill):
                return Failure(f"Helix cannot use {skill.name} yet ({text}): switch it off in the profile")
    _leave_out_unmet_needs(wanted, left_out, by_id)
    return Success(ActiveKit(profile.level, tuple(_active(skill, profile) for skill in wanted.values()),
                             tuple(left_out)))


def _key_problem(by_id: dict[str, KitSkill], profile: Profile) -> str | None:
    """An id that the kit does not have, or a key for a skill that is not a skill of the profile's level. This is the one
    place where the levels of keys are checked: `load_profile` leaves it, so that an editor can repair such a file."""
    for entry, ids in (("keys", profile.keys), ("skills", profile.skills)):
        unknown = next((id for id in ids if id not in by_id), None)
        if unknown is not None:
            return f"{entry}.{unknown}: the kit has no skill with this id"
    for id, key in profile.keys.items():
        skill = by_id[id]
        if profile.level < skill.from_level:
            return (f"{skill.name} has the key {key_name(key)}, but it starts at level {skill.from_level} and the "
                    f"profile is for level {profile.level}")
        if skill.until_level is not None and profile.level > skill.until_level:
            return (f"{skill.name} has the key {key_name(key)}, but it is not used after level {skill.until_level}: give "
                    f"the key to the skill that replaced it, or set the profile's level to {skill.until_level}")
    return None


def _leave_out_unmet_needs(wanted: dict[str, KitSkill], left_out: list[str], by_id: dict[str, KitSkill]) -> None:
    """Takes out of `wanted`, until nothing changes, every skill that needs one which is not in it."""
    changed = True
    while changed:
        changed = False
        for skill in list(wanted.values()):
            need = next((need for need in skill.needs if need not in wanted), None)
            if need is not None:
                left_out.append(f"{skill.name}: needs {by_id[need].name if need in by_id else need}")
                del wanted[skill.id]
                changed = True


def _active(skill: KitSkill, profile: Profile) -> ActiveSkill:
    setting = profile.skills.get(skill.id, SkillSetting())
    return ActiveSkill(
        skill=skill, key=profile.keys[skill.id],
        lock_ms=DEFAULT_LOCK_MS if skill.lock_ms is None else skill.lock_ms,
        order=skill.order if setting.order is None else setting.order,
        cooldown_s=skill.cooldown_s if setting.cooldown_s is None else setting.cooldown_s,
        duration_s=skill.duration_s if setting.duration_s is None else setting.duration_s)
