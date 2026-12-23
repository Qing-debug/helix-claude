"""The kit types, the rules a kit keeps, and Kanna's kit (`src/classes/kit.py`, `kanna_kit.py`; DES-B3 2.1, 2.2)."""
import dataclasses

import pytest

from src.classes.kanna_kit import KANNA_KIT
from src.classes.kit import KitSkill, Role, SkillKind, kit_problems, rows_for
from src.classes.table import CLASS_TABLE


def _skill(id: str, order: int, kind: SkillKind = SkillKind.ATTACK, role: Role = Role.AREA, from_level: int = 10,
           until_level: int | None = None, cooldown_s: float = 0.0, duration_s: float | None = None,
           source: str = "made up", **special) -> KitSkill:
    return KitSkill(id=id, name=id.title(), kind=kind, role=role, order=order, from_level=from_level,
                    until_level=until_level, cooldown_s=cooldown_s, duration_s=duration_s, lock_ms=None,
                    reach=None, source=source, **special)


STRIKE = _skill("strike", 100, role=Role.FILLER)
SUMMON = _skill("summon", 10, SkillKind.KEEP_UP, Role.SETUP, cooldown_s=40.0, duration_s=30.0)
ORDER_HIT = _skill("order_hit", 30, from_level=30, cooldown_s=8.0, needs=("summon",))
SOUND = (STRIKE, SUMMON, ORDER_HIT)


def test_kit_skill_defaults_are_an_ordinary_tap():
    skill = KitSkill("tap", "Tap", SkillKind.ATTACK, Role.AREA, 1, 10, None, 0.0, None, None, None, "made up")
    assert (skill.needs, skill.arrow, skill.arrow_timing) == ((), "none", "held")
    assert (skill.presses, skill.second_press_s) == (1, None)
    assert (skill.lives, skill.max_active, skill.gauge, skill.before_rune) == ("self", 1, False, False)
    assert (skill.hold_s, skill.moves_while_held) == (None, False)
    assert (skill.steps, skill.step_wait_ms) == ((), 0)
    assert (skill.charges, skill.charge_refill_s, skill.cooldown_group) == (1, None, None)
    assert (skill.ground, skill.moves_character) == ("stand", False)
    with pytest.raises(dataclasses.FrozenInstanceError):
        skill.order = 2  # type: ignore[misc]


def test_rows_for_takes_both_ends_of_the_level_range_and_keeps_the_kit_order():
    early = _skill("early", 1, from_level=10, until_level=29)
    late = _skill("late", 2, from_level=30)
    kit = (late, early)
    assert rows_for(kit, 9) == ()
    assert rows_for(kit, 10) == (early,)
    assert rows_for(kit, 29) == (early,)
    assert rows_for(kit, 30) == (late,)
    assert rows_for((late, late), 300) == (late, late)


# --- kit_problems -----------------------------------------------------------------------------------------------


def test_a_sound_kit_has_no_problem():
    assert kit_problems(SOUND) == []


def test_an_empty_kit_has_no_problem():
    assert kit_problems(()) == []


def test_what_the_rules_allow():
    """The edges of each rule that are not problems."""
    allowed = (
        _skill("beam", 100, SkillKind.HOLD, Role.FILLER, hold_s=10.0),        # a held filler, 10 s is the most
        _skill("aura", 11, SkillKind.TOGGLE, Role.BUFF),                      # a toggle needs no duration
        _skill("uses_aura", 31, needs=("aura",)),
        _skill("combo", 32, SkillKind.SEQUENCE, steps=("beam", "uses_aura")),
        _skill("low", 33, until_level=29),                                    # equal orders that share no level
        _skill("high", 33, from_level=30),
        _skill("old_summon", 12, SkillKind.KEEP_UP, until_level=99, duration_s=9.0),
        _skill("old_order", 34, until_level=99, needs=("old_summon",)),        # the need ends with the skill
    )
    assert kit_problems(allowed) == []


def test_two_rows_of_one_id_cover_the_levels_together():
    """`needs` asks for a row of that id at each level, whichever row it is (the id is reported as used twice)."""
    kit = (STRIKE, dataclasses.replace(SUMMON, until_level=99), dataclasses.replace(SUMMON, order=11, from_level=100),
           ORDER_HIT)
    assert kit_problems(kit) == ["summon: 2 rows have this id"]


@pytest.mark.parametrize("kit, problems", [
    pytest.param(SOUND + (_skill("slash", 101, role=Role.FILLER),),
                 ["levels 10 to 300: more than one FILLER: strike, slash"], id="two fillers"),
    pytest.param((dataclasses.replace(STRIKE, until_level=29), _skill("slash", 101, role=Role.FILLER, from_level=40)),
                 ["levels 30 to 39: no FILLER"], id="no filler at a level"),
    pytest.param((dataclasses.replace(STRIKE, until_level=299),), ["levels 300 to 300: no FILLER"],
                 id="no filler at the top level"),
    pytest.param((dataclasses.replace(STRIKE, cooldown_s=1.0),),
                 ["strike: a FILLER is an ATTACK or a HOLD with no cooldown and no needs"], id="filler with cooldown"),
    pytest.param((dataclasses.replace(STRIKE, needs=("summon",)), SUMMON),
                 ["strike: a FILLER is an ATTACK or a HOLD with no cooldown and no needs"], id="filler with needs"),
    pytest.param((dataclasses.replace(STRIKE, kind=SkillKind.TOGGLE),),
                 ["strike: a FILLER is an ATTACK or a HOLD with no cooldown and no needs"], id="filler of another kind"),
    pytest.param(SOUND + (_skill("other", 31, needs=("ghost",)),), ["other: nothing in the kit is called ghost"],
                 id="needs unknown"),
    pytest.param((STRIKE, dataclasses.replace(SUMMON, until_level=199), ORDER_HIT),
                 ["order_hit: summon is not a row at level 200"], id="needs that ends earlier"),
    pytest.param((STRIKE, dataclasses.replace(SUMMON, from_level=40), ORDER_HIT),
                 ["order_hit: summon is not a row at level 30"], id="needs that starts later"),
    pytest.param((STRIKE, dataclasses.replace(SUMMON, until_level=98), dataclasses.replace(ORDER_HIT, until_level=99)),
                 ["order_hit: summon is not a row at level 99"], id="needs that ends one level earlier"),
    pytest.param(SOUND + (_skill("combo", 32, SkillKind.SEQUENCE, steps=("strike", "ghost")),),
                 ["combo: nothing in the kit is called ghost"], id="steps unknown"),
    pytest.param(SOUND + (_skill("late", 50, from_level=60),
                          _skill("combo", 32, SkillKind.SEQUENCE, steps=("late",))),
                 ["combo: late is not a row at level 10"], id="step that starts later"),
    pytest.param((STRIKE, dataclasses.replace(SUMMON, kind=SkillKind.ATTACK, duration_s=None), ORDER_HIT),
                 ["order_hit: summon is needed but has no duration_s and is not a TOGGLE"],
                 id="needs a skill without duration"),
    pytest.param(SOUND + (_skill("buff", 11, SkillKind.KEEP_UP, Role.BUFF),), ["buff: a KEEP_UP needs a duration_s"],
                 id="keep-up without duration"),
    pytest.param(SOUND + (_skill("beam", 31, SkillKind.HOLD, hold_s=10.5),),
                 ["beam: a HOLD needs a hold_s above 0 and at most 10"], id="hold over 10 s"),
    pytest.param(SOUND + (_skill("beam", 31, SkillKind.HOLD, hold_s=0.0),),
                 ["beam: a HOLD needs a hold_s above 0 and at most 10"], id="hold of 0 s"),
    pytest.param(SOUND + (_skill("beam", 31, SkillKind.HOLD),),
                 ["beam: a HOLD needs a hold_s above 0 and at most 10"], id="hold without a length"),
    pytest.param(SOUND + (_skill("other", 31, hold_s=2.0),), ["other: only a HOLD has a hold_s"],
                 id="hold_s on an attack"),
    pytest.param(SOUND + (_skill("combo", 32, SkillKind.SEQUENCE),), ["combo: a SEQUENCE needs steps"],
                 id="sequence without steps"),
    pytest.param(SOUND + (_skill("other", 31, steps=("strike",)),), ["other: only a SEQUENCE has steps"],
                 id="steps on an attack"),
    pytest.param(SOUND + (_skill("other", 30, from_level=60),), ["order_hit and other: both have order 30 at level 60"],
                 id="equal order"),
    pytest.param(SOUND + (_skill("other", 30, until_level=30),), ["order_hit and other: both have order 30 at level 30"],
                 id="equal order on one level"),
    pytest.param(SOUND + (dataclasses.replace(SUMMON, order=12),), ["summon: 2 rows have this id"], id="id twice"),
    pytest.param(SOUND + (_skill("Slash", 31),),
                 ["Slash: an id has lower case letters, digits and _ only, and starts with a letter"],
                 id="id with a capital"),
    pytest.param(SOUND + (_skill("2nd", 31),),
                 ["2nd: an id has lower case letters, digits and _ only, and starts with a letter"],
                 id="id that starts with a digit"),
    pytest.param(SOUND + (_skill("a-b", 31),),
                 ["a-b: an id has lower case letters, digits and _ only, and starts with a letter"],
                 id="id with a hyphen"),
    pytest.param((STRIKE, _skill("first", 40), SUMMON, _skill("last", 40)),
                 ["first and last: both have order 40 at level 10"], id="equal order, rows apart"),
    pytest.param(SOUND + (_skill("other", 31, arrow="Down"),),
                 ["other: arrow is one of none, up, down, side, not 'Down'"], id="unknown word"),
    pytest.param(SOUND + (_skill("other", 31, source=""),), ["other: no source"], id="no source"),
    pytest.param(SOUND + (_skill("other", 31, source="  "),), ["other: no source"], id="blank source"),
])
def test_kit_problems_finds(kit, problems):
    assert kit_problems(kit) == problems


def test_every_problem_is_listed_not_only_the_first():
    kit = (dataclasses.replace(STRIKE, until_level=29),
           _skill("slash", 101, role=Role.FILLER, from_level=40, until_level=99),
           _skill("other", 31, needs=("ghost", "spook")))
    assert kit_problems(kit) == ["levels 30 to 39: no FILLER", "levels 100 to 300: no FILLER",
                                 "other: nothing in the kit is called ghost", "other: nothing in the kit is called spook"]


# --- the classes of the table and Kanna's rows ------------------------------------------------------------------


@pytest.mark.parametrize("key", sorted(CLASS_TABLE))
def test_every_class_in_the_table_has_a_sound_kit(key):
    assert kit_problems(CLASS_TABLE[key].kit) == []


def test_kanna_kit_is_in_the_class_table():
    assert CLASS_TABLE["kanna"].kit is KANNA_KIT


# The table of DES-B3 2.2, typed here by hand so that a slip in the data file shows.
A, K = SkillKind.ATTACK, SkillKind.KEEP_UP
FILL, AREA, SETUP, BUFF, BURST = Role.FILLER, Role.AREA, Role.SETUP, Role.BUFF, Role.BURST
TABLE = {
    # id: (name, from, to, kind, role, order, cooldown s, duration s, needs, arrow, lives, gauge, before_rune)
    "soul_shatter_scores": ("Soul-Shatter Talisman: Scores", 10, 29, A, FILL, 100, 0, None, (), "none", "self", False, False),
    "soul_shatter_icon": ("Soul-Shatter Talisman: Icon", 30, 59, A, FILL, 101, 0, None, (), "none", "self", False, False),
    "soul_shatter_spirit": ("Soul-Shatter Talisman: Spirit", 60, 99, A, FILL, 102, 0, None, (), "none", "self", False, False),
    "soul_shatter_dance": ("Soul-Shatter Talisman: Dance", 100, None, A, FILL, 103, 0, None, (), "none", "self", False, False),
    "summon_oni": ("Summon Oni", 10, None, K, SETUP, 10, 60, 55, (), "none", "follows", True, True),
    "summon_tengu": ("Summon Tengu", 60, None, K, SETUP, 11, 60, 25, (), "none", "follows", True, False),
    "summon_orochi": ("Summon Orochi", 100, None, K, SETUP, 12, 120, 25, (), "none", "follows", True, False),
    "true_name_revelation": ("True Name Revelation", 140, None, K, BURST, 13, 120, 30,
                             ("summon_oni", "summon_tengu", "summon_orochi"), "none", "self", False, False),
    "call_of_unity": ("Call of Unity", 100, None, K, BURST, 14, 60, 20, ("summon_oni", "summon_tengu"), "none", "self",
                      False, False),
    "akatsuki_blessing": ("Akatsuki Blessing", 190, None, K, BUFF, 15, 120, 60, (), "none", "self", False, False),
    "peacocks_plumage": ("Peacock's Plumage", 30, None, K, BUFF, 19, 0, 200, (), "none", "self", False, False),
    "order_pulverizing_strike": ("[Order] Pulverizing Strike", 160, None, A, AREA, 30, 30, None, ("summon_oni",), "down",
                                 "self", False, False),
    "heart_wreck": ("Heart-Wreck Talisman", 100, None, A, AREA, 31, 30, None, (), "none", "self", False, False),
    "order_shade_arrow": ("[Order] Shade-Fletched Arrow", 100, None, A, AREA, 32, 35, None, ("summon_tengu",), "down",
                          "self", False, False),
    "order_execute": ("[Order] Execute", 100, None, A, AREA, 33, 30, None, ("summon_orochi",), "down", "self", False,
                      False),
    "order_spinning_strike": ("[Order] Spinning Strike", 30, None, A, AREA, 34, 12, None, ("summon_oni",), "down",
                              "self", False, False),
    "evils_end": ("Evil's End Talisman", 30, None, A, AREA, 35, 8, None, (), "none", "self", False, False),
}


def test_ids_are_frozen():
    """Profiles, farm files and logs on disk hold these ids: none may ever be renamed or used for another skill."""
    assert sorted(skill.id for skill in KANNA_KIT) == sorted([
        "akatsuki_blessing", "call_of_unity", "evils_end", "heart_wreck", "order_execute", "order_pulverizing_strike",
        "order_shade_arrow", "order_spinning_strike", "peacocks_plumage", "soul_shatter_dance", "soul_shatter_icon",
        "soul_shatter_scores", "soul_shatter_spirit", "summon_oni", "summon_orochi", "summon_tengu",
        "true_name_revelation",
    ])


def test_kanna_numbers():
    rows = {skill.id: (skill.name, skill.from_level, skill.until_level, skill.kind, skill.role, skill.order,
                       skill.cooldown_s, skill.duration_s, skill.needs, skill.arrow, skill.lives, skill.gauge,
                       skill.before_rune)
            for skill in KANNA_KIT}
    assert len(KANNA_KIT) == len(TABLE) == 17
    assert rows == TABLE


def test_nothing_of_kanna_is_measured_and_every_row_is_an_ordinary_tap():
    """Lock and reach wait for M6 and M7; the other fields keep their defaults (DES-B3 2.2)."""
    for skill in KANNA_KIT:
        plain = KitSkill(skill.id, skill.name, skill.kind, skill.role, skill.order, skill.from_level,
                         skill.until_level, skill.cooldown_s, skill.duration_s, None, None, skill.source,
                         needs=skill.needs, arrow=skill.arrow, lives=skill.lives, gauge=skill.gauge,
                         before_rune=skill.before_rune)
        assert skill == plain, skill.id


_AT_10 = ["summon_oni", "soul_shatter_scores"]
_AT_30 = ["summon_oni", "peacocks_plumage", "order_spinning_strike", "evils_end", "soul_shatter_icon"]
_AT_60 = ["summon_oni", "summon_tengu", "peacocks_plumage", "order_spinning_strike", "evils_end",
          "soul_shatter_spirit"]
_AT_100 = ["summon_oni", "summon_tengu", "summon_orochi", "call_of_unity", "peacocks_plumage", "heart_wreck",
           "order_shade_arrow", "order_execute", "order_spinning_strike", "evils_end", "soul_shatter_dance"]
_AT_140 = _AT_100[:3] + ["true_name_revelation"] + _AT_100[3:]
_AT_160 = _AT_140[:6] + ["order_pulverizing_strike"] + _AT_140[6:]
_AT_190 = _AT_160[:5] + ["akatsuki_blessing"] + _AT_160[5:]


@pytest.mark.parametrize("level, ids", [
    (9, []), (29, _AT_10), (30, _AT_30), (53, _AT_30), (59, _AT_30), (60, _AT_60), (99, _AT_60), (100, _AT_100),
    (140, _AT_140), (160, _AT_160), (190, _AT_190), (300, _AT_190),
])
def test_rows_for_level(level, ids):
    assert [skill.id for skill in rows_for(KANNA_KIT, level)] == ids
