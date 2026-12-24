"""`kit_for` (`src/profile/active_kit.py`; DES-B3 2.5): the skills of a profile that the engine will use, and why each
other skill of the level is left out or the profile refused."""
import dataclasses
import json

import pytest
from made_up_kits import EVERYTHING, FILLER, HERO, HERO_KIT
from returns.pipeline import is_successful

from src.classes.kanna_kit import KANNA_KIT
from src.classes.kit import KitSkill, Role, SkillKind, kit_problems
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key, MoveKeys
from src.profile import ActiveKit, Profile, SkillSetting, kit_for, load_profile, new_profile
from src.profile.active_kit import DEFAULT_LOCK_MS, NOT_BUILT

KEYS_53 = {"summon_oni": Key.W, "peacocks_plumage": Key.N2, "order_spinning_strike": Key.D, "evils_end": Key.R,
           "soul_shatter_icon": Key.Q}
IDS_53 = ["summon_oni", "peacocks_plumage", "order_spinning_strike", "evils_end", "soul_shatter_icon"]  # kit order


def _profile(level: int = 53, keys: dict[str, Key] | None = None, **changes) -> Profile:
    profile = new_profile("kanna", "kanna-main", level).unwrap()
    return dataclasses.replace(profile, keys=dict(KEYS_53) if keys is None else keys, **changes)


def _keys(*without: str, **more: Key) -> dict[str, Key]:
    return {id: key for id, key in KEYS_53.items() if id not in without} | more


def _active(profile: Profile, kit=KANNA_KIT) -> ActiveKit:
    made = kit_for(kit, profile)
    assert is_successful(made), made.failure()
    return made.unwrap()


def _refused(profile: Profile, *wanted: str, kit=KANNA_KIT) -> None:
    made = kit_for(kit, profile)
    assert not is_successful(made), "the profile was accepted"
    for part in wanted:
        assert part in made.failure(), made.failure()


def test_kit_53():
    active = _active(_profile())
    assert active.level == 53
    assert [one.skill.id for one in active.skills] == IDS_53
    assert active.left_out == ()
    for one in active.skills:
        assert one.key == KEYS_53[one.skill.id]
        assert one.lock_ms == DEFAULT_LOCK_MS == 900
        assert (one.order, one.cooldown_s, one.duration_s) == (
            one.skill.order, one.skill.cooldown_s, one.skill.duration_s)


def test_by_id():
    active = _active(_profile())
    assert active.by_id("evils_end").key == Key.R
    assert active.by_id("summon_tengu") is None


def test_no_key_is_left_out():
    active = _active(_profile(keys=_keys("evils_end")))
    assert [one.skill.id for one in active.skills] == [id for id in IDS_53 if id != "evils_end"]
    assert active.left_out == ("Evil's End Talisman: no key",)


def test_switched_off_is_left_out():
    active = _active(_profile(skills={"evils_end": SkillSetting(on=False)}))
    assert "evils_end" not in [one.skill.id for one in active.skills]
    assert active.left_out == ("Evil's End Talisman: switched off",)


@pytest.mark.parametrize(("keys", "skills", "lines"), [
    pytest.param(_keys("summon_oni"), {}, ("Summon Oni: no key", "[Order] Spinning Strike: needs Summon Oni"),
                 id="no key"),
    pytest.param(_keys(), {"summon_oni": SkillSetting(on=False)},
                 ("Summon Oni: switched off", "[Order] Spinning Strike: needs Summon Oni"), id="switched off"),
])
def test_needs_without_key_leaves_the_order_out(keys, skills, lines):
    active = _active(_profile(keys=keys, skills=skills))
    assert [one.skill.id for one in active.skills] == ["peacocks_plumage", "evils_end", "soul_shatter_icon"]
    assert active.left_out == lines


def _chain_row(id: str, order: int, needs: tuple[str, ...]) -> KitSkill:
    return KitSkill(id, id.upper(), SkillKind.KEEP_UP, Role.BUFF, order, 1, None, 10.0, 30.0, None, None, "made up",
                    needs=needs)


def test_a_chain_of_needs_is_left_out_as_a_whole():
    kit = (_chain_row("a", 1, ("b",)), _chain_row("b", 2, ("c",)), _chain_row("c", 3, ()), FILLER)
    assert kit_problems(kit) == []
    profile = dataclasses.replace(_profile(keys={"a": Key.A, "b": Key.B, "filler": Key.F}), skills={})
    active = _active(profile, kit)
    assert [one.skill.id for one in active.skills] == ["filler"]
    assert active.left_out == ("C: no key", "B: needs C", "A: needs B")


def test_profile_values_win():
    active = _active(_profile(skills={"summon_oni": SkillSetting(order=1, cooldown_s=58.0, duration_s=50.0),
                                      "evils_end": SkillSetting(order=0, cooldown_s=0)}))
    oni, end = active.by_id("summon_oni"), active.by_id("evils_end")
    assert (oni.order, oni.cooldown_s, oni.duration_s) == (1, 58.0, 50.0)
    assert (oni.skill.order, oni.skill.cooldown_s, oni.skill.duration_s) == (10, 60.0, 55.0)  # the kit is unchanged
    assert (end.order, end.cooldown_s, end.duration_s) == (0, 0, None)  # 0 is a value, not "the kit's"


def test_two_skills_may_share_an_order():
    active = _active(_profile(skills={"peacocks_plumage": SkillSetting(order=10),
                                      "evils_end": SkillSetting(order=34)}))
    orders = {one.skill.id: one.order for one in active.skills}
    assert [orders[id] for id in ("summon_oni", "peacocks_plumage")] == [10, 10]
    assert [orders[id] for id in ("order_spinning_strike", "evils_end")] == [34, 34]


@pytest.mark.parametrize("lock_ms", [600, 0])
def test_measured_lock_wins(lock_ms):
    kit = tuple(dataclasses.replace(skill, lock_ms=lock_ms) if skill.id == "evils_end" else skill for skill in KANNA_KIT)
    active = _active(_profile(), kit)
    assert active.by_id("evils_end").lock_ms == lock_ms
    assert active.by_id("summon_oni").lock_ms == 900


@pytest.mark.parametrize(("profile", "wanted"), [
    pytest.param(_profile(keys=_keys(summon_tengu=Key.T)),
                 ["Summon Tengu has the key T, but it starts at level 60 and the profile is for level 53"],
                 id="key above the level"),
    pytest.param(_profile(level=60),
                 ["Soul-Shatter Talisman: Icon has the key Q, but it is not used after level 59: give the key to the "
                  "skill that replaced it, or set the profile's level to 59"], id="key below the level"),
    pytest.param(_profile(keys=_keys(summon_dragon=Key.T)), ["keys.summon_dragon"], id="unknown id in the keys"),
    pytest.param(_profile(skills={"summon_dragon": SkillSetting()}), ["skills.summon_dragon"],
                 id="unknown id in the settings"),
    pytest.param(_profile(hp_key=Key.W), ["hp_key", "keys.summon_oni", "W"], id="one key twice"),
    pytest.param(_profile(hp_key=Key.W, mp_key=Key.W), ["hp_key", "keys.summon_oni", "W"], id="both potions on a skill"),
])
def test_refuses(profile, wanted):
    _refused(profile, *wanted)


def test_a_skill_she_cannot_have_is_named_before_a_key_given_twice():
    made = kit_for(KANNA_KIT, _profile(keys=_keys(summon_tengu=Key.W)))
    assert made.failure().startswith("Summon Tengu has the key W, but it starts at level 60"), made.failure()


@pytest.mark.parametrize("level", [30, 59])
def test_a_key_is_taken_at_the_first_and_the_last_level_of_its_skill(level):
    keys = {"soul_shatter_icon": Key.Q}  # a row from level 30 to 59
    assert [one.skill.id for one in _active(_profile(level=level, keys=keys)).skills] == ["soul_shatter_icon"]


def test_a_class_that_pays_attacks_with_hp_is_refused(monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, "kanna", dataclasses.replace(CLASS_TABLE["kanna"], hp_is_cost=True))
    _refused(_profile(), "Helix cannot play a Kanna yet: her attacks cost HP")


def _made_up(skill: KitSkill, **changes) -> Profile:
    """A profile of a class that is not in the table, with a key for `skill` and for the filler."""
    return Profile(name="made-up", class_key="made_up", level=1, keys={"filler": Key.F, skill.id: Key.A},
                   move_keys=MoveKeys(Key.ALT, None, None), interact_key=Key.SPACE, pickup_key=None, skills={},
                   move_numbers={}, rune={}, hp_key=None, mp_key=None, **changes)


def test_there_is_one_made_up_skill_per_entry_of_not_built():
    assert [text for text, _ in EVERYTHING] == [text for text, _ in NOT_BUILT]
    for text, skill in EVERYTHING:
        assert [found for found, test in NOT_BUILT if test(skill)] == [text]
    assert not any(test(FILLER) for _, test in NOT_BUILT)
    assert not any(test(skill) for skill in KANNA_KIT for _, test in NOT_BUILT)
    assert kit_problems((FILLER, *(skill for _, skill in EVERYTHING))) == []


@pytest.mark.parametrize(("text", "skill"), EVERYTHING, ids=[skill.id for _, skill in EVERYTHING])
def test_not_built(text, skill):
    kit = (skill, FILLER)
    profile = _made_up(skill)
    _refused(profile, f"Helix cannot use {skill.name} yet ({text}): switch it off in the profile", kit=kit)
    off = dataclasses.replace(profile, skills={skill.id: SkillSetting(on=False)})
    assert [one.skill.id for one in _active(off, kit).skills] == ["filler"]
    no_key = dataclasses.replace(profile, keys={"filler": Key.F})
    assert _active(no_key, kit).left_out == (f"{skill.name}: no key",)


def test_hero_needs_no_engine_word(monkeypatch, tmp_path):
    monkeypatch.setitem(CLASS_TABLE, "hero", HERO)
    path = tmp_path / "hero.json"
    path.write_text(json.dumps({
        "version": 1, "class_key": "hero", "level": 200, "move_keys": {"jump": "ALT"}, "interact_key": "SPACE",
        "keys": {"raging_blow": "F", "rising_rage": "D", "spirit_blade": "S", "burning_soul_blade": "A"}}),
        encoding="utf-8")
    assert kit_problems(HERO_KIT) == []
    active = _active(load_profile(path).unwrap(), HERO_KIT)
    assert [one.skill.id for one in active.skills] == ["burning_soul_blade", "spirit_blade", "rising_rage",
                                                       "raging_blow"]
    assert active.left_out == ()
