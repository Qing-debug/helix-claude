"""The profile file (`src/profile/profile.py`; DES-B3 2.4): what is read, what is refused and in which words, and what
is written. Every file is made in `tmp_path`."""
import dataclasses
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from made_up_kits import HERO
from returns.pipeline import is_successful

from src.classes.moves import NO_SIDE, NO_UP, MoveNumber, SideKind, UpKind, UpMove
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key, MoveKeys
from src.profile import KEY_NAMES, Profile, SkillSetting, load_profile, new_profile, save_profile
from src.rune_solver.policy import RunePolicy

REPO = Path(__file__).resolve().parents[2]

# The first profile, for the character logged in on 2026-12-22 (DES-B3 2.4). `hp_key`: Hong, 2026-12-22, "to heal,
# you click 1 on the keyboard".
FIRST = """{
  "version": 1,
  "class_key": "kanna",
  "level": 53,
  "keys": {"summon_oni": "W", "peacocks_plumage": "2", "order_spinning_strike": "D", "evils_end": "R", "soul_shatter_icon": "Q"},
  "move_keys": {"jump": "ALT", "teleport": "E"},
  "interact_key": "SPACE",
  "pickup_key": "Z",
  "skills": {},
  "move_numbers": {},
  "rune": {"after_rune_wait_s": 7.0},
  "hp_key": "1", "mp_key": null,
  "hp_low": 0.5, "mp_low": 0.2, "hp_before_rune": 0.8,
  "loot": "pet", "focus": "auto", "minutes": null, "solve_runes": true
}
"""

HERO_DOC = {
    "version": 1, "class_key": "hero", "level": 200, "move_keys": {"jump": "ALT"}, "interact_key": "SPACE",
    "keys": {"burning_soul_blade": "A", "spirit_blade": "S", "rising_rage": "D", "raging_blow": "F"},
}

KANNA_FIRST = Profile(
    name="kanna-main", class_key="kanna", level=53,
    keys={"summon_oni": Key.W, "peacocks_plumage": Key.N2, "order_spinning_strike": Key.D, "evils_end": Key.R,
          "soul_shatter_icon": Key.Q},
    move_keys=MoveKeys(jump=Key.ALT, teleport=Key.E, up=None), interact_key=Key.SPACE, pickup_key=Key.Z,
    skills={}, move_numbers={}, rune={"after_rune_wait_s": 7.0}, hp_key=Key.N1, mp_key=None,
    hp_low=0.5, mp_low=0.2, hp_before_rune=0.8, loot="pet", focus="auto", minutes=None, solve_runes=True)


@pytest.fixture(autouse=True)
def hero(monkeypatch):
    monkeypatch.setitem(CLASS_TABLE, "hero", HERO)


def _write(tmp_path: Path, content: str | bytes | dict, name: str = "kanna-main") -> Path:
    path = tmp_path / f"{name}.json"
    if isinstance(content, dict):
        content = json.dumps(content)
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return path


def _loaded(path: Path) -> Profile:
    result = load_profile(path)
    assert is_successful(result), result.failure()
    return result.unwrap()


def _refused(path: Path, *wanted: str) -> str:
    """The refusal's text behind the file's name. The name is checked first and then cut off, because the folder's name
    holds the words of the test."""
    result = load_profile(path)
    assert not is_successful(result), "the file was accepted"
    message = result.failure()
    assert message.startswith(f"{path}: "), message
    rest = message.removeprefix(f"{path}: ")
    for part in wanted:
        assert part in rest, rest
    return rest


def test_first_profile_loads(tmp_path):
    assert _loaded(_write(tmp_path, FIRST)) == KANNA_FIRST


def test_a_byte_order_mark_is_no_error(tmp_path):
    assert _loaded(_write(tmp_path, FIRST.encode("utf-8-sig"))) == KANNA_FIRST


def test_key_names_are_read_in_any_case(tmp_path):
    doc = json.loads(FIRST) | {"interact_key": " space ", "pickup_key": "z"}
    assert _loaded(_write(tmp_path, doc)) == KANNA_FIRST


def test_missing_entries_take_their_defaults(tmp_path):
    doc = {"version": 1, "class_key": "kanna", "level": 53, "move_keys": {"jump": "ALT", "teleport": "E"},
           "interact_key": "SPACE"}
    assert _loaded(_write(tmp_path, doc, "bare")) == Profile(
        name="bare", class_key="kanna", level=53, keys={}, move_keys=MoveKeys(Key.ALT, Key.E, None),
        interact_key=Key.SPACE, pickup_key=None, skills={}, move_numbers={}, rune={}, hp_key=None, mp_key=None)


def test_missing_teleport_is_none_not_e(tmp_path):
    profile = _loaded(_write(tmp_path, HERO_DOC, "hero"))
    assert profile.move_keys == MoveKeys(jump=Key.ALT, teleport=None, up=None)


def test_own_values_and_measured_numbers_are_read(tmp_path):
    doc = json.loads(FIRST) | {
        "skills": {"peacocks_plumage": {"duration_s": 40}, "evils_end": {"on": False, "order": 5, "cooldown_s": 0}},
        "move_numbers": {"walk_px_per_s": {"value": 13.5, "source": "M9"}},
        "rune": {"max_tries": 2}, "minutes": 30, "loot": "key", "focus": "manual", "solve_runes": False,
        "hp_low": 0, "mp_low": 1}
    profile = _loaded(_write(tmp_path, doc))
    assert profile.skills == {"peacocks_plumage": SkillSetting(duration_s=40),
                              "evils_end": SkillSetting(on=False, order=5, cooldown_s=0)}
    assert profile.move_numbers == {"walk_px_per_s": MoveNumber(13.5, "M9")}
    assert (profile.minutes, profile.loot, profile.focus, profile.solve_runes) == (30, "key", "manual", False)
    assert (profile.hp_low, profile.mp_low) == (0, 1)
    # a whole number stays one: `RunePolicy` refuses 2.0 for `max_tries`
    assert RunePolicy(**profile.rune).max_tries == 2


def _set(path: str, value):
    """A change of the first profile: `path` is an entry, or entry.inner."""
    def change(doc):
        *outer, last = path.split(".")
        for part in outer:
            doc = doc.setdefault(part, {})
        doc[last] = value
    return change


def _drop(path: str):
    def change(doc):
        *outer, last = path.split(".")
        for part in outer:
            doc = doc[part]
        del doc[last]
    return change


def _many(*changes):
    def change(doc):
        for one in changes:
            one(doc)
    return change


@pytest.mark.parametrize(("change", "wanted"), [
    pytest.param(_set("version", 2), ["version"], id="version 2"),
    pytest.param(_set("version", True), ["version"], id="version true"),
    pytest.param(_set("version", 1.0), ["version"], id="version 1.0"),
    pytest.param(_drop("version"), ["version"], id="no version"),
    pytest.param(_set("hp_lo", 0.3), ["hp_lo", "unknown"], id="unknown entry"),
    pytest.param(_set("name", "kanna-main"), ["name", "unknown"], id="the name is the file's"),
    pytest.param(_set("move_keys.teleprt", "E"), ["move_keys.teleprt", "unknown"], id="unknown move key"),
    pytest.param(_set("skills.evils_end", {"of": False}), ["skills.evils_end.of", "unknown"], id="unknown setting"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": 12, "source": "M9", "unit": "px"}),
                 ["move_numbers.walk_px_per_s.unit", "unknown"], id="unknown part of a number"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": 12}), ["move_numbers.walk_px_per_s.source", "missing"],
                 id="number without source"),
    pytest.param(_drop("level"), ["level", "missing"], id="no level"),
    pytest.param(_drop("class_key"), ["class_key", "missing"], id="no class"),
    pytest.param(_drop("interact_key"), ["interact_key", "missing"], id="no interact key"),
    pytest.param(_drop("move_keys"), ["move_keys", "missing"], id="no move keys"),
    pytest.param(_drop("move_keys.jump"), ["move_keys.jump", "missing"], id="no jump"),
    pytest.param(_set("level", 53.0), ["level", "whole number"], id="level with a point"),
    pytest.param(_set("keys", ["W"]), ["keys", "object"], id="keys as a list"),
    pytest.param(_set("keys.summon_oni", 4), ["keys.summon_oni", "text"], id="key as a number"),
    pytest.param(_set("move_keys.teleport", 4), ["move_keys.teleport", "text"], id="move key as a number"),
    pytest.param(_set("skills.evils_end", False), ["skills.evils_end", "object"], id="setting as a flag"),
    pytest.param(_set("skills.evils_end", {"on": 0}), ["skills.evils_end.on", "true or false"], id="on as a number"),
    pytest.param(_set("skills.evils_end", {"order": 1.5}), ["skills.evils_end.order", "whole number"], id="half order"),
    pytest.param(_set("rune.max_tries", "4"), ["rune.max_tries", "number"], id="rune value as text"),
    pytest.param(_set("solve_runes", 1), ["solve_runes", "true or false"], id="flag as a number"),
    pytest.param(_set("hp_low", float("nan")), ["hp_low", "number"], id="NaN"),
    pytest.param(_set("minutes", float("inf")), ["minutes", "number"], id="Infinity"),
    pytest.param(_set("hp_before_rune", 10**400), ["hp_before_rune", "number"], id="a number no float holds"),
    pytest.param(_set("mp_low", True), ["mp_low", "number"], id="true as a number"),
    pytest.param(_set("level", 0), ["level", "1 to 300"], id="level 0"),
    pytest.param(_set("level", 301), ["level", "1 to 300"], id="level 301"),
    pytest.param(_set("hp_low", 1.5), ["hp_low", "0 to 1"], id="hp_low 1.5"),
    pytest.param(_set("mp_low", -0.1), ["mp_low", "0 to 1"], id="mp_low below 0"),
    pytest.param(_set("hp_before_rune", 1.01), ["hp_before_rune", "0 to 1"], id="hp_before_rune above 1"),
    pytest.param(_set("minutes", 0), ["minutes", "above 0"], id="minutes 0"),
    pytest.param(_set("skills.evils_end", {"cooldown_s": -1}), ["skills.evils_end.cooldown_s", "at least 0"],
                 id="cooldown below 0"),
    pytest.param(_set("skills.peacocks_plumage", {"duration_s": 0}), ["skills.peacocks_plumage.duration_s", "above 0"],
                 id="duration 0"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": 12, "source": " "}),
                 ["move_numbers.walk_px_per_s.source", "measured"], id="empty source"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": 0, "source": "M9"}),
                 ["move_numbers.walk_px_per_s.value", "above 0", "remove"], id="walk speed 0"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": -12.5, "source": "M9"}),
                 ["move_numbers.walk_px_per_s.value", "above 0", "remove"], id="walk speed below 0"),
    pytest.param(_set("move_numbers", {"up.reach_px": {"value": -1, "source": "M9"}}),
                 ["move_numbers.up.reach_px.value", "at least 0", "remove"], id="another number below 0"),
    pytest.param(_set("loot", "drone"), ["loot", "pet"], id="wrong word for loot"),
    pytest.param(_set("focus", "never"), ["focus", "manual"], id="wrong word for focus"),
    pytest.param(_set("keys.summon_oni", "QQ"), ["keys.summon_oni", "unknown key 'QQ'"], id="unknown key name"),
    pytest.param(_set("keys.summon_oni", "["), ["keys.summon_oni", "unknown key '['", "a digit", "LEFT_BRACKET"],
                 id="a sign for a key"),
    pytest.param(_set("level", None), ["level", "not null"], id="null in the file's own word"),
    pytest.param(_set("hp_key", "F12"), ["hp_key", "F12"], id="F12"),
    pytest.param(_set("keys.summon_oni", "UP"), ["keys.summon_oni", "arrow"], id="arrow as a skill key"),
    pytest.param(_set("move_keys.jump", "LEFT"), ["move_keys.jump", "arrow"], id="arrow as the jump key"),
    pytest.param(_set("class_key", "bowman"), ["class_key", "bowman", "kanna"], id="unknown class"),
    pytest.param(_set("level", 9), ["level", "no moves before level 10"], id="level below her moves"),
    pytest.param(_set("move_numbers", {"side.fly": {"value": 1, "source": "M9"}}), ["move_numbers", "side.fly"],
                 id="unknown number name"),
    pytest.param(_drop("move_keys.teleport"), ["move_keys.teleport", "Kanna"], id="no teleport key for Kanna"),
    pytest.param(_set("move_keys.teleport", None), ["move_keys.teleport", "Kanna"], id="teleport key null for Kanna"),
    pytest.param(_set("move_keys.up", "C"), ["move_keys.up", "Kanna"], id="up key for Kanna"),
    pytest.param(_set("keys.summon_dragon", "T"), ["keys.summon_dragon", "no skill"], id="unknown skill id"),
    pytest.param(_set("skills.summon_dragon", {"on": False}), ["skills.summon_dragon", "no skill"],
                 id="unknown skill id in the settings"),
    pytest.param(_set("skills.evils_end", {"duration_s": 5}), ["skills.evils_end.duration_s", "Evil's End Talisman"],
                 id="own duration for an attack"),
    pytest.param(_many(_set("loot", "key"), _set("pickup_key", None)), ["pickup_key"], id="loot key without a key"),
    pytest.param(_set("hp_key", "W"), ["hp_key", "keys.summon_oni", "W"], id="one key twice"),
    pytest.param(_set("pickup_key", "e"), ["pickup_key", "move_keys.teleport", "E"], id="twice in other letters"),
    pytest.param(_many(_set("skills.evils_end", {"on": False}), _set("mp_key", "R")), ["mp_key", "keys.evils_end"],
                 id="a switched off skill holds its key"),
    pytest.param(_set("interact_key", "ALT"), ["interact_key", "move_keys.jump"], id="interact on jump"),
    pytest.param(_set("class_key", 4), ["class_key", "a text"], id="class_key as a number"),
    pytest.param(_set("interact_key", 4), ["interact_key", "a text"], id="interact_key as a number"),
    pytest.param(_set("pickup_key", 4), ["pickup_key", "a text"], id="pickup_key as a number"),
    pytest.param(_set("hp_key", 4), ["hp_key", "a text"], id="hp_key as a number"),
    pytest.param(_set("mp_key", 4), ["mp_key", "a text"], id="mp_key as a number"),
    pytest.param(_set("loot", 4), ["loot", "a text"], id="loot as a number"),
    pytest.param(_set("focus", 4), ["focus", "a text"], id="focus as a number"),
    pytest.param(_set("move_keys", []), ["move_keys", "an object"], id="move_keys as a list"),
    pytest.param(_set("skills", []), ["skills", "an object"], id="skills as a list"),
    pytest.param(_set("move_numbers", []), ["move_numbers", "an object"], id="move_numbers as a list"),
    pytest.param(_set("rune", []), ["rune", "an object"], id="rune as a list"),
    pytest.param(_set("move_keys.jump", None), ["move_keys.jump", "a text"], id="jump null"),
    pytest.param(_set("skills.evils_end", {"on": None}), ["skills.evils_end.on", "true or false"], id="on null"),
    pytest.param(_set("move_numbers.walk_px_per_s", 12), ["move_numbers.walk_px_per_s", "an object"],
                 id="a bare number"),
    pytest.param(_set("move_numbers.walk_px_per_s", {"value": "12", "source": "M9"}), ["move_numbers.walk_px_per_s.value", "a number"],
                 id="a number as text"),
    pytest.param(_set("pickup_key", "QQ"), ["pickup_key", "unknown key 'QQ'"], id="unknown name for pickup_key"),
    pytest.param(_set("mp_key", "QQ"), ["mp_key", "unknown key 'QQ'"], id="unknown name for mp_key"),
])
def test_refuses(tmp_path, change, wanted):
    """`wanted`: the entry the message starts with, then words of the reason."""
    doc = json.loads(FIRST)
    change(doc)
    entry, *words = wanted
    rest = _refused(_write(tmp_path, doc), *words)
    assert rest.startswith(f"{entry}: "), rest


@pytest.mark.parametrize(("content", "wanted"), [
    pytest.param("{", ["JSON"], id="broken JSON"),
    pytest.param("[]", ["object"], id="a list on top"),
    pytest.param(b'{"version": 1, "class_key": "\xff"}', ["UTF-8"], id="not UTF-8"),
    pytest.param("[" * 100_000, ["JSON"], id="nested too deep"),
    pytest.param(FIRST.replace('"level": 53,', '"level": 53, "level": 54,'), ["level", "twice"], id="an entry twice"),
    pytest.param(FIRST.replace('"summon_oni": "W",', '"summon_oni": "T", "summon_oni": "W",'),
                 ["summon_oni", "twice"], id="a skill twice"),
])
def test_refuses_the_file_itself(tmp_path, content, wanted):
    _refused(_write(tmp_path, content), *wanted)


def test_refuses_a_missing_file(tmp_path):
    _refused(tmp_path / "nobody.json", "no such file")


def test_refuses_a_file_it_cannot_read(tmp_path):
    (tmp_path / "folder.json").mkdir()
    _refused(tmp_path / "folder.json", "read")


def test_refuses_a_teleport_key_for_the_hero(tmp_path):
    doc = HERO_DOC | {"move_keys": {"jump": "ALT", "teleport": "E"}}
    assert _refused(_write(tmp_path, doc, "hero"), "Hero").startswith("move_keys.teleport: ")


def test_the_first_thing_wrong_is_the_one_named(tmp_path):
    """The order of DES-B3 2.4: version, unknown entry, types, ranges, key names, class, moves, skills, pick-up, twice."""
    steps = [("version", 2), ("hp_lo", 1), ("level", "x"), ("hp_low", 7), ("interact_key", "QQ"),
             ("class_key", "bowman"), ("move_keys.up", "C"), ("keys.summon_dragon", "T")]
    doc = json.loads(FIRST) | {"loot": "key", "pickup_key": None, "mp_key": "W"}
    for path, value in steps:
        _set(path, value)(doc)
    for path, _ in steps:
        rest = _refused(_write(tmp_path, doc))
        assert rest.startswith(f"{path}: "), rest
        first, _, inner = path.partition(".")
        if path == "hp_lo":
            del doc["hp_lo"]
        elif inner:
            del doc[first][inner]
        else:
            doc[path] = json.loads(FIRST)[path]
    assert _refused(_write(tmp_path, doc), "loot").startswith("pickup_key: ")
    doc["pickup_key"] = "Z"
    assert _refused(_write(tmp_path, doc), "keys.summon_oni").startswith("mp_key: ")


@pytest.mark.parametrize(("profile", "name"), [
    (KANNA_FIRST, "kanna-main"), (None, "hero"), (dataclasses.replace(KANNA_FIRST, mp_key=Key.N1), "kanna-main"),
], ids=["kanna", "hero", "one potion fills both bars"])
def test_round_trip(tmp_path, profile, name):
    if profile is None:
        profile = _loaded(_write(tmp_path, HERO_DOC, "source"))
        profile = dataclasses.replace(
            profile, name=name, skills={"rising_rage": SkillSetting(on=False, order=3, cooldown_s=8.5)},
            move_numbers={"walk_px_per_s": MoveNumber(11, "M9")}, minutes=2.5, rune={"max_tries": 3})
    path = tmp_path / "profiles" / f"{name}.json"  # the folder is made
    saved = save_profile(profile, path)
    assert is_successful(saved), saved.failure()
    assert _loaded(path) == profile
    assert [entry.name for entry in path.parent.iterdir()] == [path.name]


def test_the_file_is_written_in_the_order_of_the_profile(tmp_path):
    path = tmp_path / "kanna-main.json"
    assert is_successful(save_profile(KANNA_FIRST, path))
    doc = json.loads(path.read_text(encoding="utf-8"))
    assert list(doc) == ["version", "class_key", "level", "keys", "move_keys", "interact_key", "pickup_key", "skills",
                         "move_numbers", "rune", "hp_key", "mp_key", "hp_low", "mp_low", "hp_before_rune", "loot",
                         "focus", "minutes", "solve_runes"]
    assert doc["hp_key"] == "1" and doc["keys"]["peacocks_plumage"] == "2"  # a digit is written as the digit
    assert doc == json.loads(FIRST) | {"move_keys": {"jump": "ALT", "teleport": "E", "up": None}}


def test_save_keeps_the_old_file_when_writing_fails(tmp_path, monkeypatch):
    path = tmp_path / "kanna-main.json"
    assert is_successful(save_profile(KANNA_FIRST, path))
    before = path.read_bytes()

    def fail(src, dst):
        raise PermissionError(13, "Access is denied", str(dst))

    monkeypatch.setattr(os, "replace", fail)
    saved = save_profile(dataclasses.replace(KANNA_FIRST, level=54), path)
    assert not is_successful(saved)
    assert "kanna-main.json" in saved.failure() and "denied" in saved.failure()
    assert path.read_bytes() == before
    assert [entry.name for entry in tmp_path.iterdir()] == ["kanna-main.json"]


@pytest.mark.parametrize(("change", "wanted"), [
    pytest.param({"hp_low": 1.5}, "hp_low", id="out of range"),
    pytest.param({"level": 0}, "level", id="level 0"),
    pytest.param({"level": "53"}, "level", id="wrong type"),
    pytest.param({"hp_key": Key.W}, "hp_key", id="one key twice"),
    pytest.param({"hp_key": Key.UP}, "hp_key", id="arrow"),
    pytest.param({"hp_key": Key.A | Key.B}, "hp_key", id="two keys in one"),
    pytest.param({"hp_key": "1"}, "hp_key", id="a text for a key"),
    pytest.param({"move_keys": MoveKeys(Key.ALT, None, None)}, "move_keys.teleport", id="no teleport"),
    pytest.param({"skills": {"evils_end": SkillSetting(cooldown_s=float("nan"))}}, "skills.evils_end.cooldown_s",
                 id="NaN"),
    pytest.param({"move_numbers": {"walk_px_per_s": MoveNumber(12, None)}}, "move_numbers.walk_px_per_s.source",
                 id="a number nobody measured"),
    pytest.param({"move_numbers": {"walk_px_per_s": MoveNumber(0, "M9")}}, "move_numbers.walk_px_per_s.value",
                 id="walk speed 0"),
    pytest.param({"class_key": "bowman"}, "class_key", id="unknown class"),
    pytest.param({"rune": {"max_tries": object()}}, "JSON", id="not JSON"),
    pytest.param({"move_numbers": {"walk_px_per_s": MoveNumber(12, "\ud800")}}, "JSON", id="half a character"),
])
def test_save_refuses_what_load_would_refuse(tmp_path, change, wanted):
    path = tmp_path / "kanna-main.json"
    saved = save_profile(dataclasses.replace(KANNA_FIRST, **change), path)
    assert not is_successful(saved)
    assert saved.failure().startswith(f"{path}: "), saved.failure()
    assert wanted in saved.failure().removeprefix(f"{path}: "), saved.failure()
    assert list(tmp_path.iterdir()) == []


def test_save_refuses_a_file_of_another_name(tmp_path):
    saved = save_profile(KANNA_FIRST, tmp_path / "other.json")
    assert not is_successful(saved)
    assert "other.json" in saved.failure() and "kanna-main" in saved.failure()
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("name", ["kanna:2", "a/b", "a?"])
def test_save_refuses_a_name_that_no_file_can_have(tmp_path, name):
    """`kanna:2.json` would be a hidden stream of a new empty file `kanna`."""
    saved = save_profile(dataclasses.replace(KANNA_FIRST, name=name), tmp_path / f"{name}.json")
    assert not is_successful(saved) and "another name" in saved.failure()
    assert list(tmp_path.iterdir()) == []


def test_new_profile_has_the_rows_of_the_level_and_no_keys(tmp_path):
    profile = new_profile("kanna", "kanna-main", 53).unwrap()
    assert profile == Profile(
        name="kanna-main", class_key="kanna", level=53, keys={}, move_keys=MoveKeys(Key.ALT, Key.E, None),
        interact_key=Key.SPACE, pickup_key=None,
        skills={id: SkillSetting() for id in ("summon_oni", "peacocks_plumage", "order_spinning_strike", "evils_end",
                                              "soul_shatter_icon")},
        move_numbers={}, rune={"after_rune_wait_s": 7.0}, hp_key=None, mp_key=None)
    path = tmp_path / "kanna-main.json"
    assert is_successful(save_profile(profile, path))  # it saves and loads; it cannot run before keys are set
    assert _loaded(path) == profile


def test_new_profile_of_a_class_without_a_teleport():
    profile = new_profile("hero", "hero", 200).unwrap()
    assert profile.move_keys == MoveKeys(Key.ALT, None, None)
    assert list(profile.skills) == ["burning_soul_blade", "spirit_blade", "rising_rage", "raging_blow"]


@pytest.mark.parametrize("trigger", ["own_key", "jump_up_key"])
def test_an_up_jump_with_a_key_of_its_own_needs_that_key(tmp_path, monkeypatch, trigger):
    moves = HERO.moves[0]
    moves = dataclasses.replace(moves, up=UpMove(UpKind.UP_JUMP, moves.up.reach_px, moves.up.time_s, trigger))
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(HERO, moves=(moves,)))
    profile = new_profile("hero", "hero", 200).unwrap()
    assert profile.move_keys.up is None
    path = tmp_path / "hero.json"
    saved = save_profile(profile, path)
    assert not is_successful(saved) and "move_keys.up" in saved.failure()
    with_key = dataclasses.replace(profile, move_keys=MoveKeys(Key.ALT, None, Key.C))
    assert is_successful(save_profile(with_key, path))
    assert _loaded(path) == with_key


def test_a_class_that_only_teleports_down_needs_the_teleport_key(tmp_path, monkeypatch):
    moves = dataclasses.replace(HERO.moves[0], side=NO_SIDE, up=NO_UP, down_teleport_px=MoveNumber(14, "made up"))
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(HERO, moves=(moves,)))
    assert new_profile("hero", "hero", 200).unwrap().move_keys.teleport == Key.E
    _refused(_write(tmp_path, HERO_DOC, "hero"), "move_keys.teleport")
    measured = HERO_DOC | {"move_numbers": {"down_teleport_px": {"value": 0, "source": "M9"}}}
    assert _loaded(_write(tmp_path, measured, "hero")).move_keys.teleport is None  # this character has none


@pytest.mark.parametrize("part", ["side", "up"])
def test_one_teleport_move_is_enough_to_need_the_key(monkeypatch, part):
    moves = dataclasses.replace(HERO.moves[0], side=NO_SIDE, up=NO_UP)
    kind = SideKind.TELEPORT if part == "side" else UpKind.TELEPORT
    moves = dataclasses.replace(moves, **{part: dataclasses.replace(getattr(moves, part), kind=kind)})
    monkeypatch.setitem(CLASS_TABLE, "hero", dataclasses.replace(HERO, moves=(moves,)))
    assert new_profile("hero", "hero", 200).unwrap().move_keys.teleport == Key.E


@pytest.mark.parametrize("name", ["", " kanna", "kanna ", "a/b", "a\\b", "a.b", "con:x", "x" * 61, "a\tb", "a\n"])
def test_new_profile_bad_name(name):
    made = new_profile("kanna", name, 53)
    assert not is_successful(made)
    assert "name" in made.failure()


@pytest.mark.parametrize("name", ["a", "x" * 60, "Kanna main_2-a"])
def test_new_profile_good_name(name):
    assert new_profile("kanna", name, 53).unwrap().name == name


@pytest.mark.parametrize(("class_key", "level", "wanted"),
                         [("bowman", 53, "kanna"), ("kanna", 0, "1 to 300"), ("kanna", 301, "1 to 300"),
                          ("kanna", True, "whole number"), ("kanna", 53.5, "whole number"), ("kanna", 9, "level 10")])
def test_new_profile_refuses(class_key, level, wanted):
    made = new_profile(class_key, "new", level)
    assert not is_successful(made)
    assert wanted in made.failure()


def test_new_profile_waits_after_a_rune_as_the_rune_policy_does():
    assert new_profile("kanna", "new", 53).unwrap().rune["after_rune_wait_s"] == RunePolicy().after_rune_wait_s


def test_key_names_are_every_key_of_the_board():
    assert len(KEY_NAMES) == len(set(KEY_NAMES)) == len(list(Key))
    assert {"Q", "1", "CTRL", "UP", "SPACE"} <= set(KEY_NAMES)
    assert "N1" not in KEY_NAMES and "F12" not in KEY_NAMES


def test_importing_the_profile_loads_no_opencv():
    code = ("import sys; sys.path.insert(0, sys.argv[1]);"
            "import src.profile;"
            "loaded = [name for name in ('cv2', 'numpy', 'src.profile.quickslots') if name in sys.modules];"
            "assert not loaded, loaded")
    done = subprocess.run([sys.executable, "-I", "-c", code, str(REPO)], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
