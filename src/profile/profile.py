"""A character's profile: which key does what, and the limits of a run, in `profiles/<name>.json` (design 4.11,
DES-B3 2.4). The name is the file's stem and is not stored in the file.

A file is read, and a profile is written, through the same checks (`_read`), so whatever `save_profile` wrote also
loads. Every refusal is one message: the file, the entry, and what is wrong with it. What needs the skills of a level
(a key for a skill she cannot have, a kind the engine cannot do) is left to `kit_for` (`active_kit.py`), so that an
editor can load such a file and repair it. Reads and writes files; no thread, clock or key press.
"""
import json
import os
import re
import sys
from collections.abc import Iterable, Mapping
from contextlib import suppress
from dataclasses import MISSING, asdict, dataclass, fields
from pathlib import Path
from typing import Any, Literal

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import rows_for
from src.classes.moves import MoveNumber, MoveSet, SideKind, UpKind, moves_for
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key, MoveKeys, key_from_name, key_name

VERSION = 1
MAX_LEVEL = 300  # the highest character level
KEY_NAMES: tuple[str, ...] = tuple(key_name(key) for key in Key)  # every name a file may hold, the arrows included
_ARROWS = (Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN)  # refused everywhere: the walker moves her with them
_LONG_KEY_NAMES = ", ".join(key_name(key) for key in Key if key not in _ARROWS and len(key_name(key)) > 1)
_NAME = re.compile(r"[\w\- ]{1,60}")
_NOT_IN_A_FILE_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


@dataclass(frozen=True)
class SkillSetting:
    """What a profile says about one skill; None = the kit's value."""

    on: bool = True
    order: int | None = None  # lowest first; with one number for two skills, the longer cooldown first, then the kit's order
    cooldown_s: float | None = None
    duration_s: float | None = None


@dataclass(frozen=True)
class Profile:
    """The fields of design 4.11. The mappings are read, never changed: a change is `dataclasses.replace`."""

    name: str
    class_key: str  # a key of CLASS_TABLE
    level: int  # the level whose kit is used; it may be lower than hers, never higher
    keys: Mapping[str, Key]  # KitSkill.id -> key
    move_keys: MoveKeys
    interact_key: Key
    pickup_key: Key | None  # set when loot = "key"
    skills: Mapping[str, SkillSetting]  # by KitSkill.id; empty = the kit's values, all on
    move_numbers: Mapping[str, MoveNumber]  # measured for this character; empty = the class's values
    rune: Mapping[str, float]  # fields of RunePolicy that differ from its defaults; the names are checked by its reader
    hp_key: Key | None  # None = Helix does not drink, a pet does
    mp_key: Key | None
    hp_low: float = 0.50
    mp_low: float = 0.20
    hp_before_rune: float = 0.80
    loot: Literal["pet", "key"] = "pet"
    focus: Literal["auto", "manual"] = "auto"
    minutes: float | None = None  # time limit of a run
    solve_runes: bool = True


_ENTRIES = ("version", *(field.name for field in fields(Profile) if field.name != "name"))  # in the file's order
_REQUIRED = ("class_key", "level", "move_keys", "interact_key")  # `version` has its own check
# what an entry that is not in the file means
_DEFAULTS: dict[str, Any] = {field.name: field.default for field in fields(Profile) if field.default is not MISSING}
_DEFAULTS |= {"keys": {}, "pickup_key": None, "skills": {}, "move_numbers": {}, "rune": {}, "hp_key": None,
              "mp_key": None}
_MOVE_KEYS = tuple(field.name for field in fields(MoveKeys))
_SETTINGS = tuple(field.name for field in fields(SkillSetting))
_NUMBER_PARTS = tuple(field.name for field in fields(MoveNumber))


def new_profile(class_key: str, name: str, level: int) -> Result[Profile, str]:
    """A profile for the editor: every skill of the level and no keys yet, so it cannot farm before they are set."""
    data = CLASS_TABLE.get(class_key)
    if data is None:
        return Failure(_unknown_class(class_key))
    if not _NAME.fullmatch(name) or name != name.strip():
        return Failure(f"the name {name!r} cannot be a file name: use 1 to 60 letters, digits, '-', '_' or spaces, "
                       "with no space at the ends")
    if not _is_whole(level) or not 1 <= level <= MAX_LEVEL:
        return Failure(f"the level must be a whole number from 1 to {MAX_LEVEL}, not {level!r}")
    moves = moves_for(data, level, {})
    if not is_successful(moves):
        return Failure(moves.failure())
    teleport = Key.E if _move_keys_needed(moves.unwrap())["teleport"] else None
    return Success(Profile(
        name=name, class_key=class_key, level=level, keys={}, move_keys=MoveKeys(Key.ALT, teleport, None),
        interact_key=Key.SPACE, pickup_key=None,
        skills={skill.id: SkillSetting() for skill in rows_for(data.kit, level)}, move_numbers={},
        rune={"after_rune_wait_s": 7.0}, hp_key=None, mp_key=None))


def load_profile(path: Path) -> Result[Profile, str]:
    """The profile of `path`, or the first thing that is wrong with the file."""
    try:
        document = json.loads(path.read_bytes().decode("utf-8-sig"), object_pairs_hook=_each_once)
    except FileNotFoundError:
        return Failure(f"{path}: there is no such file; make the profile first, or give the right name")
    except OSError as error:
        return Failure(f"{path}: the file cannot be read ({error.strerror or error}); make it readable")
    except _Twice as error:
        return Failure(f"{path}: {error}: this entry stands twice in one object; keep one of the two")
    except (ValueError, RecursionError) as error:
        return Failure(f"{path}: this is not a UTF-8 JSON file ({error}); correct it in a text editor")
    read = _read(document, path.stem)
    if not is_successful(read):
        return Failure(f"{path}: {read.failure()}")
    return read


def save_profile(profile: Profile, path: Path) -> Result[None, str]:
    """Writes the profile to `<path>.tmp` and puts that in the place of `path`, so a failed write leaves the old file.
    A profile that `load_profile` would refuse is not written. The bytes are forced to the disk before the replace, else
    a power cut just after a save can leave the name with no bytes."""
    try:
        text = json.dumps(_document(profile), indent=2, ensure_ascii=False) + "\n"
        content = text.encode("utf-8")
        checked = _read(json.loads(text), profile.name)
    except (TypeError, ValueError) as error:
        return Failure(f"{path}: the profile cannot be written as JSON ({error}); nothing was written")
    if not is_successful(checked):
        return Failure(f"{path}: {checked.failure()}. Nothing was written.")
    if _NOT_IN_A_FILE_NAME.search(profile.name):
        return Failure(f"{path}: the name {profile.name!r} cannot be a file name; give the profile another name. "
                       "Nothing was written.")
    if path.stem != profile.name:
        return Failure(f"{path}: the profile is named '{profile.name}', so it is saved as {profile.name}.json; "
                       "nothing was written")
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    except OSError as error:
        with suppress(OSError):
            tmp.unlink(missing_ok=True)
        return Failure(f"{path}: it could not be written ({error.strerror or error}); the old file is unchanged. Check "
                       "that the disk has room and no program holds the file open, then save again")
    return Success(None)


def key_twice(profile: Profile) -> str | None:
    """The first key that is bound in two places, as a sentence that names both; a skill that is switched off counts,
    because the game has one thing on a key. `hp_key` and `mp_key` may be the same key: one potion fills both bars."""
    moves = profile.move_keys
    places: Iterable[tuple[str, Key | None]] = (
        *((f"keys.{id}", key) for id, key in profile.keys.items()),
        *((f"move_keys.{name}", getattr(moves, name)) for name in _MOVE_KEYS),
        *((name, getattr(profile, name)) for name in ("interact_key", "pickup_key", "hp_key", "mp_key")),
    )
    first: dict[Key, str] = {}
    for place, key in places:
        if key is None:
            continue
        if key in first:
            if (first[key], place) == ("hp_key", "mp_key"):
                continue
            return (f"{place}: the key {key_name(key)} is also bound at {first[key]}; "
                    "give one of the two another key")
        first[key] = place
    return None


# --- the file as the object json gives: the checks of DES-B3 2.4, in its order -------------------------------------


class _Twice(Exception):
    """An entry that stands twice in one object; `json` would keep the last one and say nothing."""


def _each_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    entries: dict[str, Any] = {}
    for name, value in pairs:
        if name in entries:
            raise _Twice(name)
        entries[name] = value
    return entries


def _read(document: Any, name: str) -> Result[Profile, str]:
    if not isinstance(document, dict):
        return Failure("the file does not hold an object of entries, as {...}; correct it in a text editor")
    version = document.get("version")
    if not _is_whole(version) or version != VERSION:
        return Failure(f"version: it must be {VERSION}, not {_shown(version)}")
    problem = _shape_problem(document)
    if problem is None:
        document = {**_DEFAULTS, **document}
        problem = (_type_problem(document) or _range_problem(document) or _key_name_problem(document)
                   or _class_problem(document) or _move_problem(document) or _skill_problem(document)
                   or _pickup_problem(document))
    if problem is not None:
        return Failure(problem)
    profile = _profile_of(document, name)
    twice = key_twice(profile)
    return Success(profile) if twice is None else Failure(twice)


def _shape_problem(document: dict[str, Any]) -> str | None:
    """Unknown and missing entries, at the top and inside `move_keys`, the skill settings and the move numbers."""
    # per object: what stands before its entries' names, the object, the entries it may have, those it must have
    objects: list[tuple[str, dict[str, Any], tuple[str, ...], tuple[str, ...]]] = [("", document, _ENTRIES, _REQUIRED)]
    move_keys = document.get("move_keys")
    if isinstance(move_keys, dict):
        objects.append(("move_keys.", move_keys, _MOVE_KEYS, ("jump",)))
    for entry, known, required in (("skills", _SETTINGS, ()), ("move_numbers", _NUMBER_PARTS, _NUMBER_PARTS)):
        inner = document.get(entry)
        if isinstance(inner, dict):
            objects += [(f"{entry}.{key}.", value, known, required)
                        for key, value in inner.items() if isinstance(value, dict)]
    for prefix, entries, known, required in objects:
        unknown = next((key for key in entries if key not in known), None)
        if unknown is not None:
            return f"{prefix}{unknown}: unknown entry; known here: {', '.join(known)}"
        missing = next((key for key in required if key not in entries), None)
        if missing is not None:
            return f"{prefix}{missing}: this entry is missing"
    return None


def _is_whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: Any) -> bool:
    """A finite number; `json` also reads NaN, Infinity and whole numbers that no float holds."""
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and abs(value) <= sys.float_info.max)


_KINDS = {
    "text": lambda value: isinstance(value, str),
    "whole number": _is_whole,
    "number": _is_number,
    "true or false": lambda value: isinstance(value, bool),
    "object": lambda value: isinstance(value, dict),
}


def _type_problem(document: dict[str, Any]) -> str | None:
    wanted: list[tuple[str, Any, str]] = [
        ("class_key", document["class_key"], "text"), ("level", document["level"], "whole number"),
        ("interact_key", document["interact_key"], "text"), ("solve_runes", document["solve_runes"], "true or false"),
        *((name, document[name], "text") for name in ("loot", "focus")),
        *((name, document[name], "number") for name in ("hp_low", "mp_low", "hp_before_rune")),
        *((name, document[name], "object") for name in ("keys", "move_keys", "skills", "move_numbers", "rune")),
    ]
    # these may be null
    wanted += [(name, document[name], "text") for name in ("pickup_key", "hp_key", "mp_key")
               if document[name] is not None]
    if document["minutes"] is not None:
        wanted.append(("minutes", document["minutes"], "number"))
    problem = _first_of_wrong_type(wanted)
    if problem is not None:
        return problem

    wanted = [(f"keys.{id}", value, "text") for id, value in document["keys"].items()]
    wanted += [(f"move_keys.{name}", value, "text") for name, value in document["move_keys"].items()
               if value is not None or name == "jump"]
    wanted += [(f"skills.{id}", value, "object") for id, value in document["skills"].items()]
    wanted += [(f"move_numbers.{key}", value, "object") for key, value in document["move_numbers"].items()]
    wanted += [(f"rune.{key}", value, "number") for key, value in document["rune"].items()]
    problem = _first_of_wrong_type(wanted)
    if problem is not None:
        return problem

    wanted = []
    kinds = {"on": "true or false", "order": "whole number", "cooldown_s": "number", "duration_s": "number"}
    for id, setting in document["skills"].items():
        wanted += [(f"skills.{id}.{name}", value, kinds[name]) for name, value in setting.items()
                   if value is not None or name == "on"]
    for key, number in document["move_numbers"].items():
        wanted += [(f"move_numbers.{key}.value", number["value"], "number"),
                   (f"move_numbers.{key}.source", number["source"], "text")]
    return _first_of_wrong_type(wanted)


def _first_of_wrong_type(wanted: list[tuple[str, Any, str]]) -> str | None:
    for entry, value, kind in wanted:
        if not _KINDS[kind](value):
            article = "" if kind.startswith("true") else "an " if kind == "object" else "a "
            return f"{entry}: it must be {article}{kind}, not {_shown(value)}"
    return None


def _shown(value: Any) -> str:
    """As it stands in the file: null and true, not None and True."""
    text = json.dumps(value, ensure_ascii=False)
    return text if len(text) <= 40 else f"{text[:40]}..."


def _range_problem(document: dict[str, Any]) -> str | None:
    if not 1 <= document["level"] <= MAX_LEVEL:
        return f"level: it must be from 1 to {MAX_LEVEL}, not {document['level']}"
    for name in ("hp_low", "mp_low", "hp_before_rune"):
        if not 0 <= document[name] <= 1:
            return f"{name}: it is a part of the full bar, from 0 to 1, not {document[name]}"
    if document["minutes"] is not None and document["minutes"] <= 0:
        return f"minutes: it must be above 0, or null for no limit, not {document['minutes']}"
    for id, setting in document["skills"].items():
        cooldown, duration = setting.get("cooldown_s"), setting.get("duration_s")
        if cooldown is not None and cooldown < 0:
            return f"skills.{id}.cooldown_s: it must be at least 0, not {cooldown}"
        if duration is not None and duration <= 0:
            return f"skills.{id}.duration_s: it must be above 0, not {duration}"
    for key, number in document["move_numbers"].items():
        if not number["source"].strip():
            return f"move_numbers.{key}.source: say how it was measured; an entry here means a measured number"
        walk = key == "walk_px_per_s"  # the one number that is divided by; elsewhere 0 can mean "she has none"
        if number["value"] < 0 or (walk and number["value"] == 0):
            return (f"move_numbers.{key}.value: it must be {'above' if walk else 'at least'} 0, not {number['value']}; "
                    f"correct it, or remove \"{key}\" from move_numbers to use the class's own number")
    for name, words in (("loot", ("pet", "key")), ("focus", ("auto", "manual"))):
        if document[name] not in words:
            return f"{name}: it must be {' or '.join(words)}, not {_shown(document[name])}"
    return None


def _key_name_problem(document: dict[str, Any]) -> str | None:
    names = [
        *((f"keys.{id}", value) for id, value in document["keys"].items()),
        *((f"move_keys.{name}", value) for name, value in document["move_keys"].items()),
        *((name, document[name]) for name in ("interact_key", "pickup_key", "hp_key", "mp_key")),
    ]
    for entry, name in names:
        if name is None:
            continue
        key = key_from_name(name)
        if not is_successful(key):
            return f"{entry}: {key.failure()}; write a letter, a digit or one of {_LONG_KEY_NAMES}"
        if key.unwrap() in _ARROWS:
            return f"{entry}: {_shown(name)} is an arrow key, and the walker moves her with the arrows; pick another key"
    return None


def _unknown_class(class_key: str) -> str:
    return f"unknown class {class_key!r}; known: {', '.join(CLASS_TABLE)}"


def _class_problem(document: dict[str, Any]) -> str | None:
    if document["class_key"] not in CLASS_TABLE:
        return f"class_key: {_unknown_class(document['class_key'])}"
    return None


def _move_keys_needed(moves: MoveSet) -> dict[str, bool]:
    """Which keys of `MoveKeys` a class with these moves has; `jump` every class has."""
    return {
        "jump": True,
        "teleport": (moves.side.kind == SideKind.TELEPORT or moves.up.kind == UpKind.TELEPORT
                     or moves.down_teleport_px.value > 0),
        "up": moves.up.kind == UpKind.UP_JUMP and moves.up.trigger in ("own_key", "jump_up_key"),
    }


def _move_problem(document: dict[str, Any]) -> str | None:
    """The class has moves at this level, takes these measured numbers, and has a key for each move that needs one."""
    data = CLASS_TABLE[document["class_key"]]
    level = document["level"]
    unmeasured = moves_for(data, level, {})
    if not is_successful(unmeasured):
        return f"level: {unmeasured.failure()}"
    measured = {key: MoveNumber(**number) for key, number in document["move_numbers"].items()}
    moves = moves_for(data, level, measured)
    if not is_successful(moves):
        return f"move_numbers: {moves.failure()}"
    for name, needed in _move_keys_needed(moves.unwrap()).items():
        given = document["move_keys"].get(name) is not None
        what = "a teleport key" if name == "teleport" else "an up jump key of its own"
        if needed and not given:
            return f"move_keys.{name}: at level {level} {data.name} needs {what}; give it"
        if given and not needed:
            return f"move_keys.{name}: at level {level} {data.name} has no use for {what}; remove it"
    return None


def _skill_problem(document: dict[str, Any]) -> str | None:
    data = CLASS_TABLE[document["class_key"]]
    kit = {skill.id: skill for skill in data.kit}
    for entry in ("keys", "skills"):
        unknown = next((id for id in document[entry] if id not in kit), None)
        if unknown is not None:
            return f"{entry}.{unknown}: {data.name} has no skill with this id; known: {', '.join(kit)}"
    for id, setting in document["skills"].items():
        if setting.get("duration_s") is not None and kit[id].duration_s is None:
            return f"skills.{id}.duration_s: {kit[id].name} has no duration to change; remove this entry"
    return None


def _pickup_problem(document: dict[str, Any]) -> str | None:
    if document["loot"] == "key" and document["pickup_key"] is None:
        return "pickup_key: loot is \"key\", so give the pick-up key, or set loot to \"pet\""
    return None


def _key(name: str) -> Key:
    return key_from_name(name).unwrap()


def _key_or_none(name: str | None) -> Key | None:
    return None if name is None else _key(name)


def _profile_of(document: dict[str, Any], name: str) -> Profile:
    """Only for a document that passed every check."""
    moves = document["move_keys"]  # a missing teleport or up is None, never MoveKeys' own default, which is E
    values = {entry: document[entry] for entry in _ENTRIES if entry != "version"}
    values |= {
        "keys": {id: _key(value) for id, value in document["keys"].items()},
        "move_keys": MoveKeys(_key(moves["jump"]), _key_or_none(moves.get("teleport")), _key_or_none(moves.get("up"))),
        "interact_key": _key(document["interact_key"]),
        "skills": {id: SkillSetting(**setting) for id, setting in document["skills"].items()},
        "move_numbers": {part: MoveNumber(**number) for part, number in document["move_numbers"].items()},
        "rune": dict(document["rune"]),
        **{entry: _key_or_none(document[entry]) for entry in ("pickup_key", "hp_key", "mp_key")},
    }
    return Profile(name=name, **values)


def _document(profile: Profile) -> dict[str, Any]:
    """The profile as the object that `json` writes, keys as names. What is wrong in it is left for `_read` to name."""
    def shown(value: Key | None) -> str | None:
        if value is None:
            return None
        try:
            return key_name(value)
        except ValueError:
            return repr(value)  # not one key: no key has this name, so the checks name the entry

    document = {entry: getattr(profile, entry) for entry in _ENTRIES if entry != "version"}
    document |= {
        "keys": {id: shown(value) for id, value in profile.keys.items()},
        "move_keys": {part: shown(getattr(profile.move_keys, part)) for part in _MOVE_KEYS},
        "skills": {id: asdict(setting) for id, setting in profile.skills.items()},
        "move_numbers": {part: asdict(number) for part, number in profile.move_numbers.items()},
        "rune": dict(profile.rune),
        **{entry: shown(getattr(profile, entry)) for entry in ("interact_key", "pickup_key", "hp_key", "mp_key")},
    }
    return {"version": VERSION, **document}
