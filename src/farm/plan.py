"""The farm file of a map (DES-B8 §2.1): `<map stem>.<class_key>.farm.json` beside the map CSV, saying what is done at
each stop (the map's blue nodes, in the order of the CSV) for one class. Types, reader, writer, the default plan and the
map's hash.

Format, version 1: `{"format": "helix-farm", "version": 1, "map_csv", "map_sha256", "minimap_size", "class_key",
"stops": [{"index", "pos", "attacks", "face", "place", "spawn_points", "move_attack"}], "safe_spot", "portals",
"game_px_per_minimap_px"}`. `safe_spot`, `game_px_per_minimap_px` and `face` may be absent and then mean null; every
other key is required, and an unknown one or one written twice is refused, so that a typing error is not ignored.
Positions are minimap pixels. Stops are counted from 0 in the file and from 1 in every sentence for the user.

Every refusal is one message that names the file and says how to fix it. `load_farm_file` is for a run: it also checks
that the map CSV beside the file is the one the plan was made for and that the plan's stops are the map's blue nodes.
`read_farm_file` checks the file alone and is for `restamp`'s callers only.

A map without a farm file is run too (H260): `plan_of_map` makes the plan from the CSV alone, with `after_move_skill` set.
That flag is never in a file.

Before a run, `validate_farm` (DES-B8 §2.2) holds a loaded plan against the map's route graph, the rope zones and the
kit of the profile: every `Problem` blocks the start. `farm_notes` gives the lines that block nothing."""
import csv
import hashlib
import json
import os
import re
import sys
from collections.abc import Callable, Hashable, Mapping, Sequence
from dataclasses import asdict, dataclass, replace
from itertools import zip_longest
from pathlib import Path
from typing import Any, Literal, TypeGuard

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import SkillKind
from src.classes.table import CLASS_TABLE, ClassData
from src.controller.node import Node
from src.profile.active_kit import ActiveKit
from src.route.leg_check import check_legs
from src.route.ropes import RopeZones
from src.route.route_graph import EdgeKind, RouteGraph

FORMAT = "helix-farm"
VERSION = 1
FARM_SUFFIX = ".farm.json"
BLUE_NODE = "blue_node"   # map_format.BLUE_NODE: src/farm may import only src.controller.node (a test compares them)
MAX_LISTED_PROBLEMS = 20  # map_format.MAX_LISTED_PROBLEMS, for the same reason
MAX_SHOWN_VALUE = 60      # characters of a bad value in a message
MAX_ATTACKS = 20          # attacks at one stop [first value]
DEFAULT_ATTACKS = 2       # of a default plan [first value]
# no up move may start this near a portal: near_x_px 5 (how far from its node the move may start), arrive_px 2 (how far
# from that place she may stand when she makes it) and 3 for half a portal
PORTAL_KEEP_X_PX = 10     # [first value, O12]
RESTAMP_RISE_PX = 6       # restamp: a node this far above or below is the same place, its height was corrected (OUTLINE)
ROPE_FREE_DX = (-7, 5)    # rope_file.free_x of a rope at x 0: nearer to a rope the map editor lets no node be saved
MAX_LISTED_NODES = 20     # cut-off nodes named in one note
_SIZE_LINE = re.compile(r"#\s*minimap_size\s*=\s*([1-9]\d*)\s*,\s*([1-9]\d*)")  # as the map editor reads it
_FARM_FILE = "the farm points"  # the `where` of a problem that belongs to no one stop and not to the route
# the end of every repair in the map editor: `load_farm_file` refuses the changed map and gives the command
_FARM_FILE_TOO = " If the farm points have to change too, the next start says how."
_SAVE_MAP = f"in the map editor and save the map.{_FARM_FILE_TOO}"


@dataclass(frozen=True)
class StopPlan:
    index: int                              # place in the rotation, from 0, in the order of the map CSV
    pos: tuple[int, int]                    # equals the blue node there
    attacks: int                            # attacks at this stop, 0 = none
    face: Literal["left", "right"] | None   # turn there before the first attack; None = as she arrives
    place: tuple[str, ...]                  # skill ids that are cast only at this stop
    spawn_points: int                       # monsters' spawn points in reach
    move_attack: float                      # 0 to 1: chance of an attack before each move on the way TO this stop


@dataclass(frozen=True)
class FarmPlan:
    map_csv: str                            # the map's file name, beside the farm file
    map_sha256: str                         # csv_sha256 of that file
    minimap_size: tuple[int, int]
    class_key: str                          # the class it was made for
    stops: tuple[StopPlan, ...]             # one per blue node
    safe_spot: tuple[int, int] | None       # a node of the map
    portals: tuple[tuple[int, int], ...]
    game_px_per_minimap_px: float | None    # None = not measured
    after_move_skill: bool = False            # no farm file: one attack after every use of the movement skill (H260)

    def stop_for(self, lap: int, leg: int) -> StopPlan:
        """The stop a leg walks TO. Lap 0 is the walk to the first stop; leg i of a later lap ends at stop i + 1."""
        return self.stops[0 if lap == 0 else (leg + 1) % len(self.stops)]


@dataclass(frozen=True)
class Problem:
    """One reason why a plan may not be run: `where` names the place, `text` is a sentence for the user."""
    where: str
    text: str


def farm_path_for(map_csv: Path, class_key: str) -> Path:
    return map_csv.with_name(f"{map_csv.stem}.{class_key}{FARM_SUFFIX}")


def csv_sha256(path: Path) -> str:
    """SHA-256 of the file with CRLF read as LF, so that a changed line ending is no change of the map. Raises OSError."""
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def read_farm_file(path: Path, class_key: str) -> Result[FarmPlan, str]:
    """The file alone, without the map: it can be read and decoded, it is for this class and every entry is in range."""
    name = _name_parts(path.name)
    remake = _command("farm", path.parent / f"{name[0] if name else '<map>'}.csv", class_key)
    repair = f"correct it in a text editor, or move it away and make a new one with {remake}"
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return Failure(f"{path}: no farm points for this map and class.\nHow to fix it: make them with {remake}.")
    except OSError as error:
        return _refused(path, [f"it could not be read: {_reason(error)}"],
                        "make the file readable (permissions, or a program holding it open)")
    damaged = "the file is damaged or half written: its farm points cannot be read"
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_each_key_once)
    except json.JSONDecodeError as error:
        return _refused(path, [f"{damaged} (line {error.lineno}, column {error.colno}: {error.msg})"], repair)
    except _KeyTwice as error:
        return _refused(path, [f'the key "{error}" is written twice'], repair)
    except (ValueError, RecursionError):
        return _refused(path, [damaged], repair)
    if not isinstance(data, dict) or data.get("format") != FORMAT:
        return _refused(path, ["the file does not hold farm points"], repair)
    version = data.get("version")
    if not _is_whole(version) or version < 1:
        return _refused(path, [f'"version" must be the whole number {VERSION}'], repair)
    if version > VERSION:
        return _refused(path, [f"version {version} is newer than this Helix"],
                        f"update Helix, which reads version {VERSION}")

    made_for = data.get("class_key")
    other_class = f"use the farm points of this class, or make them with {remake}"
    if isinstance(made_for, str) and made_for and made_for != class_key:
        return _refused(path, [f"made for {made_for}, but the profile is a {class_key}"], other_class)
    if name is None:
        return _refused(path, [f"its name must be <map>.<class>{FARM_SUFFIX}"], other_class)
    stem, named_for = name
    if named_for != class_key:
        return _refused(path, [f"its name says it is for {named_for}, but the profile is a {class_key}"], other_class)

    problems: list[str] = []
    plan = _plan_of(data, problems)
    if plan is None:
        return _refused(path, problems, repair)
    # load_farm_file hashes the CSV the file names, so a farm file under another map's name would vouch for that one
    if os.path.normcase(Path(plan.map_csv).stem) != os.path.normcase(stem):
        return _refused(path, [f"it says it belongs to {plan.map_csv}, but its name says {stem}.csv"], repair)
    return Success(plan)


def load_farm_file(path: Path, node_map: Mapping[Hashable, Node], class_key: str) -> Result[FarmPlan, str]:
    """`read_farm_file`, then the two checks against the map: the CSV beside the farm file is the one the plan was made
    for, and the plan's stops are the blue nodes of `node_map` (the map as loaded), in its order."""
    read = read_farm_file(path, class_key)
    if not is_successful(read):
        return read
    plan = read.unwrap()
    map_csv = path.parent / plan.map_csv
    remake = _command("farm", map_csv, class_key)
    try:
        sha = csv_sha256(map_csv)
    except (OSError, ValueError) as error:
        return _refused(path, [f"its map file {plan.map_csv} could not be read: {_reason(error)}"],
                        f"put the map file into the folder of {path.name}, or make new farm points with {remake}")
    if sha != plan.map_sha256:
        return _refused(path, [f"the map file {plan.map_csv} has changed since these farm points were made"],
                        f"run {_command('restamp', map_csv, class_key)}; it keeps the farm points if no stop was added, "
                        f"removed, or moved sideways or more than {RESTAMP_RISE_PX} pixels up or down, else make the "
                        f"file again with {remake}")
    differences = _stop_differences(plan.stops, node_map)
    if differences:
        return _refused(path, differences, f"make the farm points again with {remake}")
    return Success(plan)


def save_farm_file(plan: FarmPlan, path: Path) -> Result[None, str]:
    """Writes the file to `path.with_suffix(".tmp")` and replaces `path` with it, so a failed write leaves the old file.
    A plan with a value the reader refuses is not written. The new bytes are forced to the disk before the replace, else
    a power cut just after a save can leave the new name with no bytes."""
    data = {"format": FORMAT, "version": VERSION, **asdict(plan)}
    del data["after_move_skill"]
    text = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    problems: list[str] = []
    if _plan_of(json.loads(text), problems) is None:
        return _refused(path, problems, "nothing was written; correct these values and save again")
    own_name = farm_path_for(path.with_name(plan.map_csv), plan.class_key).name
    if os.path.normcase(path.name) != os.path.normcase(own_name):
        return _refused(path, [f"the plan is for {own_name}"], "nothing was written; save it under that name")
    content = text.encode("utf-8")
    tmp = path.with_suffix(".tmp")
    try:
        with open(tmp, "wb") as file:
            file.write(content)
            file.flush()
            os.fsync(file.fileno())
        os.replace(tmp, path)
    except OSError as error:
        _remove_quietly(tmp)
        return Failure(f"{path} could not be written: {_reason(error)}. Nothing was changed.\nHow to fix it: check that "
                       "the folder exists, the disk has room and no program holds the file open, then save again.")
    return Success(None)


def restamp(plan: FarmPlan, node_map: Mapping[Hashable, Node], sha: str) -> Result[FarmPlan, str]:
    """The plan with the hash of the changed map, when each stop still has its blue node: the same x, and a y at most
    RESTAMP_RISE_PX away, which the stop takes. So a moved orange node or a corrected height does not cost the farm
    points, and a stop moved elsewhere does not silently keep them. The safe spot moves with the floor in the same way
    when one node of the map's file can be meant; else it stays and `validate_farm` names it."""
    differences = _stop_differences(plan.stops, node_map, RESTAMP_RISE_PX)
    if differences:
        remake = _command("farm", f"maps/{plan.map_csv}", plan.class_key)
        return _refused(f"The farm points of {plan.map_csv}", differences, f"make the farm points again with {remake}")
    stops = tuple(replace(stop, pos=pos) for stop, pos in zip(plan.stops, _blue_positions(node_map), strict=True))
    return Success(replace(plan, map_sha256=sha, stops=stops, safe_spot=_safe_spot_now(plan.safe_spot, node_map)))


def default_plan(map_csv: str, sha: str, size: tuple[int, int], class_key: str, stops: Sequence[tuple[int, int]],
                 spawn_points: Sequence[int] | None = None,
                 portals: Sequence[tuple[int, int]] = ()) -> FarmPlan:
    """A first plan for a map: two attacks at every stop, nothing placed and nothing measured. `spawn_points` has one
    number per stop (ValueError otherwise); None means 1 each."""
    counts = [1] * len(stops) if spawn_points is None else spawn_points
    return FarmPlan(
        map_csv=map_csv, map_sha256=sha, minimap_size=size, class_key=class_key,
        stops=tuple(StopPlan(index, (x, y), DEFAULT_ATTACKS, None, (), count, 0.0)
                    for index, ((x, y), count) in enumerate(zip(stops, counts, strict=True))),
        safe_spot=None, portals=tuple((x, y) for x, y in portals), game_px_per_minimap_px=None)


def plan_of_map(path: Path, class_key: str) -> Result[FarmPlan, str]:
    """The plan of a map that has no farm file (H260); `path` is where the file would lie. The stops are the CSV's blue
    nodes, none has attacks of its own, and `after_move_skill` says when she attacks. The map's loader checks the rows."""
    name = _name_parts(path.name)
    if name is None:
        return _refused(path, [f"its name must be <map>.<class>{FARM_SUFFIX}"], "choose the map's CSV file again")
    map_csv = path.with_name(f"{name[0]}.csv")
    try:
        sha = csv_sha256(map_csv)
        lines = map_csv.read_text(encoding="utf-8-sig").splitlines()
        size = next((found for line in lines if (found := _SIZE_LINE.fullmatch(line.strip()))), None)
        rows = list(csv.reader(line for line in lines if line.strip() and not line.startswith("#")))
        stops = [_point(json.loads(f"[{row[1].strip().strip('()')}]")) for row in rows if row[0] == BLUE_NODE]
    except (OSError, ValueError, IndexError, csv.Error) as error:
        why = _reason(error) if isinstance(error, OSError) else "a row of it is damaged"
        return _refused(map_csv, [f"it could not be read: {why}"], "open the map in the map editor and save it")
    if size is None:
        return _refused(map_csv, ["it does not say how big its minimap is (no '# minimap_size=' line)"],
                        "open the map once in the map editor, with its minimap open in the game, and save it")
    plan = default_plan(map_csv.name, sha, (int(size[1]), int(size[2])), class_key, stops)
    return Success(replace(plan, stops=tuple(replace(stop, attacks=0) for stop in plan.stops), after_move_skill=True))


# --- the checks of single values: each answers the value as the plan holds it, or raises ValueError ------------------
# (with no message the caller says "<key> must be <rule>, not <value>")

def _is_whole(value: object) -> TypeGuard[int]:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> TypeGuard[float]:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _file_name(value: object) -> str:
    if (not isinstance(value, str) or value in ("", ".", "..") or "/" in value or "\\" in value
            or Path(value).name != value):
        raise ValueError
    return value


def _sha256(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch("[0-9a-fA-F]{64}", value):
        raise ValueError
    return value.lower()


def _class_name(value: object) -> str:
    if not isinstance(value, str) or not value:
        raise ValueError
    return value


def _list(value: object) -> list[object]:
    if not isinstance(value, list):
        raise ValueError
    return value


def _point(value: object) -> tuple[int, int]:
    if not isinstance(value, list) or len(value) != 2 or not _is_whole(value[0]) or not _is_whole(value[1]):
        raise ValueError
    return (value[0], value[1])


def _optional_point(value: object) -> tuple[int, int] | None:
    return None if value is None else _point(value)


def _points(value: object) -> tuple[tuple[int, int], ...]:
    return tuple(_point(item) for item in _list(value))


def _size(value: object) -> tuple[int, int]:
    width, height = _point(value)
    if width <= 0 or height <= 0:
        raise ValueError
    return (width, height)


def _scale(value: object) -> float | None:
    if value is None:
        return None
    if not _is_number(value) or not 0 < value <= sys.float_info.max:   # no NaN, infinity or number past a float
        raise ValueError
    return float(value)


def _whole_from_0(value: object) -> int:
    if not _is_whole(value) or value < 0:
        raise ValueError
    return value


def _attacks(value: object) -> int:
    if not _is_whole(value) or not 0 <= value <= MAX_ATTACKS:
        raise ValueError
    return value


def _chance(value: object) -> float:
    if not _is_number(value) or not 0 <= value <= 1:
        raise ValueError
    return float(value)


def _face(value: object) -> str | None:
    if value not in (None, "left", "right"):
        raise ValueError
    return value


def _skill_ids(value: object) -> tuple[str, ...]:
    ids: list[str] = []
    for item in _list(value):
        if not isinstance(item, str) or not item:
            raise ValueError
        if item in ids:
            raise ValueError(f'place names "{item}" twice')
        ids.append(item)
    return tuple(ids)


class _KeyTwice(ValueError):
    """An object of the file has one key twice; json.loads alone keeps the last one and says nothing."""


def _each_key_once(pairs: list[tuple[str, object]]) -> dict[str, object]:
    data: dict[str, object] = {}
    for key, value in pairs:
        if key in data:
            raise _KeyTwice(key)
        data[key] = value
    return data


def _shown(value: object) -> str:
    """A bad value as the file writes it, cut so that it does not fill the message."""
    try:
        text = json.dumps(value)
    except RecursionError:   # a value nested some 10,000 deep
        return "a value nested too deep"
    return text if len(text) <= MAX_SHOWN_VALUE else text[:MAX_SHOWN_VALUE] + "..."


# key: its check and the rule in words. The keys are the field names of FarmPlan and StopPlan.
_Fields = Mapping[str, tuple[Callable[[object], object], str]]
_FILE_FIELDS: _Fields = {
    "map_csv": (_file_name, "a file name without a folder"),
    "map_sha256": (_sha256, "the 64 letters and digits Helix wrote there"),
    "minimap_size": (_size, "two whole numbers above 0, like [162, 82]"),
    "class_key": (_class_name, "the name of a class"),
    "stops": (_list, "a list of stops"),
    "safe_spot": (_optional_point, "two whole numbers like [81, 40], or null"),
    "portals": (_points, "a list of positions, like [[5, 19], [157, 46]]"),
    "game_px_per_minimap_px": (_scale, "a number above 0, or null"),
}
_STOP_FIELDS: _Fields = {
    "index": (_whole_from_0, "a whole number of 0 or more"),
    "pos": (_point, "two whole numbers, like [81, 40]"),
    "attacks": (_attacks, f"a whole number from 0 to {MAX_ATTACKS}"),
    "face": (_face, '"left", "right" or null'),
    "place": (_skill_ids, "a list of skill ids"),
    "spawn_points": (_whole_from_0, "a whole number of 0 or more"),
    "move_attack": (_chance, "a number from 0 to 1"),
}


def _read_fields(data: Mapping[str, object], fields: _Fields, optional: tuple[str, ...], where: str,
                 problems: list[str], already_read: tuple[str, ...] = ()) -> dict[str, Any]:
    """The checked values of one object of the file; an absent optional key reads as None. Every unknown, missing or
    bad key is appended to `problems` (and left out of the answer), with `where` in front."""
    problems.extend(f'{where}unknown key "{key}"' for key in data if key not in fields and key not in already_read)
    values: dict[str, Any] = {}
    for key, (check, rule) in fields.items():
        if key not in data:
            if key in optional:
                values[key] = None
            else:
                problems.append(f'{where}"{key}" is missing')
            continue
        try:
            values[key] = check(data[key])
        except ValueError as error:
            problems.append(f"{where}{error}" if error.args
                            else f"{where}{key} must be {rule}, not {_shown(data[key])}")
    return values


def _plan_of(data: Mapping[str, object], problems: list[str]) -> FarmPlan | None:
    """The plan of a decoded file whose format and version are checked; None, with every reason in `problems`, when a key
    or a value is not as the format says. For the reader and, before it writes, the writer."""
    values = _read_fields(data, _FILE_FIELDS, ("safe_spot", "game_px_per_minimap_px"), "", problems,
                          already_read=("format", "version"))
    stops = [_read_stop(number, entry, problems) for number, entry in enumerate(values.get("stops", []), start=1)]
    return None if problems else FarmPlan(**{**values, "stops": tuple(stops)})


def _read_stop(number: int, entry: object, problems: list[str]) -> StopPlan | None:
    if not isinstance(entry, dict):
        problems.append(f"stop {number}: this entry of stops is not an object")
        return None
    try:
        where = f"stop {number} at {_point(entry.get('pos'))}: "
    except ValueError:
        where = f"stop {number}: "
    before = len(problems)
    values = _read_fields(entry, _STOP_FIELDS, ("face",), where, problems)
    return StopPlan(**values) if len(problems) == before else None


# --- the stops against the map, and the messages --------------------------------------------------------------------

def _blue_positions(node_map: Mapping[Hashable, Node]) -> list[tuple[int, int]]:
    """The rotation: the blue nodes in the order of `node_map`, which is the order of the CSV."""
    return [node.minimap_position for node in node_map.values() if node.nodetype == BLUE_NODE]


def _safe_spot_now(spot: tuple[int, int] | None, node_map: Mapping[Hashable, Node]) -> tuple[int, int] | None:
    """`spot` on the changed map. When no node of the map's file stands there any more and exactly one stands at the
    same x at most RESTAMP_RISE_PX above or below, that one; else `spot`. A node Helix added does not count."""
    if spot is None:
        return None
    outlined = {node.minimap_position for node in node_map.values() if not node.added}
    near = [(x, y) for x, y in outlined if x == spot[0] and abs(y - spot[1]) <= RESTAMP_RISE_PX]
    return near[0] if spot not in outlined and len(near) == 1 else spot


def _stop_differences(stops: Sequence[StopPlan], node_map: Mapping[Hashable, Node], rise_px: int = 0) -> list[str]:
    """What differs between the plan's stops and the map's blue nodes. A blue node at a stop's x and at most `rise_px`
    above or below it is no difference."""
    blue = _blue_positions(node_map)
    differences: list[str] = []
    if len(stops) != len(blue):
        differences.append(f"the farm points have {len(stops)} stops, the map has {len(blue)}")
    for index, (stop, pos) in enumerate(zip_longest(stops, blue)):
        if stop is None:
            differences.append(f"stop {index + 1} at {pos} is only in the map")
        elif pos is None:
            differences.append(f"stop {index + 1} at {stop.pos} is only in the farm points")
        else:
            if stop.index != index:
                differences.append(f"stop {index + 1} has index {stop.index}; in the file it must be {index}")
            if stop.pos[0] != pos[0] or abs(stop.pos[1] - pos[1]) > rise_px:
                differences.append(f"stop {index + 1} is {stop.pos} here and {pos} in the map")
    return differences


def _name_parts(file_name: str) -> tuple[str, str] | None:
    """`<map stem>.<class_key>.farm.json` as (map stem, class_key); None for any other name."""
    if not file_name.endswith(FARM_SUFFIX):
        return None
    stem, _, class_key = file_name.removesuffix(FARM_SUFFIX).rpartition(".")
    return (stem, class_key) if stem and class_key else None


def _command(action: str, map_csv: Path | str, class_key: str) -> str:
    """The `tools/map_setup.py` command of a repair, ready to paste."""
    path = str(map_csv)
    if not re.fullmatch(r"[\w.:\\/~-]+", path):   # a space, (, &, ; and others split or end the command in PowerShell
        path = f'"{path}"'
    return f"python tools/map_setup.py {action} --map {path} --class {class_key}"


def _refused(subject: object, problems: list[str], fix: str) -> Failure[str]:
    shown = problems[:MAX_LISTED_PROBLEMS]
    if len(problems) > len(shown):
        shown = shown + [f"... and {len(problems) - len(shown)} more"]
    lines = [f"{subject} cannot be used:"] + [f"  - {problem}" for problem in shown]
    lines.append(f"How to fix it: {fix}.")
    return Failure("\n".join(lines))


def _reason(error: OSError | ValueError) -> str:
    return getattr(error, "strerror", None) or str(error)


def _remove_quietly(path: Path) -> None:
    try:
        path.unlink()
    except OSError:
        pass


def validate_farm(plan: FarmPlan, rg: RouteGraph, ropes: RopeZones, kit: ActiveKit) -> list[Problem]:
    """Every reason not to start a run with this plan on this map (DES-B8 §2.2); empty = it may start. `rg` and `ropes`
    are the map's, built for the plan's class; `kit` is what the profile can use."""
    remake = _command("farm", f"maps/{plan.map_csv}", plan.class_key)
    if len(plan.stops) < 2:
        again = "" if plan.after_move_skill else f" Then make the farm points again with {remake}."
        return [Problem("the route", (
            f"The map has only {len(plan.stops)} stop(s). Helix needs at least two, because it casts nothing until a "
            "move has shown that its keys reach the game, and with one stop she never moves. Add a second stop (a blue "
            f"node) in the map editor and save the map.{again}"))]
    blue = [node for node in rg.graph if node.nodetype == BLUE_NODE]
    data = CLASS_TABLE[plan.class_key]
    problems = _other_stops(plan.stops, [node.minimap_position for node in blue],
                            None if plan.after_move_skill else remake)
    problems += [Problem("the route", f"{leg.text}. Move one of the two stops, or add a node on the way, {_SAVE_MAP}")
                 for leg in check_legs(rg, blue, data.name)]
    problems += _stops_on_ropes(plan.stops, ropes)
    problems += _up_moves_at_portals(plan.portals, rg)
    file = farm_path_for(Path(plan.map_csv), plan.class_key).name  # named where he has to mend something in it
    problems += _points_off_the_map(plan, rg, file)
    if kit.skills:   # with no skills nothing is cast, so what the plan says of them does not matter
        problems += _places_that_cannot_be(plan.stops, data, file)
        problems += _attacks_without_one(plan.stops, kit, file)
    if plan.after_move_skill:  # there is no farm file, so no text speaks of one
        problems = [replace(problem, text=problem.text.replace(_FARM_FILE_TOO, "")) for problem in problems]
    return problems


def farm_notes(plan: FarmPlan, rg: RouteGraph, kit: ActiveKit, measuring: bool = False) -> list[str]:
    """What a run with a plan that `validate_farm` accepts leaves out or cannot check, one log line each. The engine
    adds none of its own (DES-B2a §2.9)."""
    data = CLASS_TABLE[plan.class_key]
    notes: list[str] = []
    if plan.after_move_skill:
        if not measuring:  # a measurement attacks only in its trials
            notes.append(f"No farm points for this map: the bot attacks once after every {data.movement_skill}.")
        notes.append("Helix does not know where this map's portals are. If she presses Up beside one, she leaves the map: "
                     f"keep every node from which she goes up more than {PORTAL_KEEP_X_PX} minimap pixels to the side of "
                     "a portal.")
    cut_off = _cut_off(rg, data.name)
    if cut_off:
        named = ", ".join(str(node.minimap_position) for node in cut_off[:MAX_LISTED_NODES])
        more = f" and {len(cut_off) - MAX_LISTED_NODES} more" if len(cut_off) > MAX_LISTED_NODES else ""
        notes.append("A rune there cannot be solved, because she cannot get from stop 1 to these nodes and back: "
                     f"{named}{more}.")
    if not kit.skills and not plan.after_move_skill:
        notes.append("The profile has no skills: the attacks and casts of the farm points are left out.")
    for skill in data.kit:
        if skill.lives != "placed":
            continue
        stops = [number for number, stop in enumerate(plan.stops, 1) if skill.id in stop.place]
        active = kit.by_id(skill.id) is not None
        if active and not stops:
            notes.append(f"{skill.name} stays where it is cast and no stop places it: it is never cast.")
        elif stops and not active:
            notes.append(f"{skill.name} is placed at stop {_joined(stops)} but is not active (level, switched off or "
                         "no key): it is left out.")
    reach_unknown = any(a.skill.kind is SkillKind.ATTACK and a.skill.reach is None for a in kit.skills)
    if plan.game_px_per_minimap_px is None or reach_unknown:
        notes.append("reach not measured, spawn points not checked")
    return notes


def _stop_place(index: int, pos: tuple[int, int]) -> str:
    return f"stop {index + 1} at {pos}"


def _other_stops(stops: Sequence[StopPlan], blue: Sequence[tuple[int, int]], remake: str | None) -> list[Problem]:
    """One problem for each stop that is not the map's blue node of the same place in the rotation. `remake` None: the
    plan was made from the map file itself just now."""
    text = ("The map file was saved while this run started. Start the run again." if remake is None else
            f"This stop is not the same as in the map file. Make the farm points again with {remake}.")
    return [Problem(_stop_place(index, pos if stop is None else stop.pos), text)
            for index, (stop, pos) in enumerate(zip_longest(stops, blue))
            if stop is None or (stop.index, stop.pos) != (index, pos)]


def _stops_on_ropes(stops: Sequence[StopPlan], ropes: RopeZones) -> list[Problem]:
    """The walker's rope zone, not the editor's larger keep-out: in the zone its rope rule would start at every arrival.
    The repair names the places outside the keep-out, because inside it the editor refuses to save the map."""
    problems: list[Problem] = []
    for index, stop in enumerate(stops):
        rope = ropes.at(stop.pos)
        if rope is not None:
            x = ropes.mark(rope).x
            problems.append(Problem(_stop_place(index, stop.pos), (
                f"This stop lies on the rope at x {x}, so she would hang on the rope there. Move the stop to x "
                f"{x + ROPE_FREE_DX[0]} or less, or to x {x + ROPE_FREE_DX[1]} or more, {_SAVE_MAP}")))
    return problems


def _up_moves_at_portals(portals: Sequence[tuple[int, int]], rg: RouteGraph) -> list[Problem]:
    """One problem per node from which some link goes up with a portal beside it. All links count, not only those of the
    rotation, because a rune visit or a knock-back may use any."""
    sources = dict.fromkeys(u for u, _v, kind in rg.graph.edges(data="kind") if kind == EdgeKind.UP)
    problems: list[Problem] = []
    for node in sources:
        x, y = node.minimap_position
        portal = next((p for p in portals
                       if abs(x - p[0]) <= PORTAL_KEEP_X_PX and abs(y - p[1]) <= rg.params.standing_band_px), None)
        if portal is not None:
            problems.append(Problem(_FARM_FILE, (
                f"She would press Up at the node {node.minimap_position}, right next to the portal at {portal}, and "
                f"could leave the map. Move this node more than {PORTAL_KEEP_X_PX} minimap pixels away from the portal, or "
                f"delete it, {_SAVE_MAP}")))
    return problems


def _points_off_the_map(plan: FarmPlan, rg: RouteGraph, file: str) -> list[Problem]:
    """The portals must be on the minimap and the safe spot, where there is one, on a node of the map's file: a node
    Helix added can be gone with another class or version."""
    width, height = plan.minimap_size
    problems = [Problem(_FARM_FILE, f"The portal at {(x, y)} is outside the minimap ({width} x {height}). Correct it "
                                    f"in {file}.")
                for x, y in plan.portals if not (0 <= x < width and 0 <= y < height)]
    if plan.safe_spot is not None and all(node.added or node.minimap_position != plan.safe_spot for node in rg.graph):
        problems.append(Problem(_FARM_FILE, f"The safe spot {plan.safe_spot} is not a point of the map file. Use the "
                                            "position of a point that is in the file, or leave it out."))
    return problems


def _places_that_cannot_be(stops: Sequence[StopPlan], data: ClassData, file: str) -> list[Problem]:
    """A `place` of a stop takes skills of the class that stay where they are cast. One that the profile cannot use is
    no problem, so that one farm file serves a range of levels."""
    by_id = {skill.id: skill for skill in data.kit}
    problems: list[Problem] = []
    for index, stop in enumerate(stops):
        for skill_id in stop.place:
            skill = by_id.get(skill_id)
            if skill is None:
                text = (f"The skill '{skill_id}' is not a skill of {data.name}. Correct the name in {file}, or "
                        "remove it.")
            elif skill.lives != "placed":
                text = (f"{skill.name} does not stay where it is cast, so it cannot belong to one stop. Remove it from "
                        "this stop; Helix casts it by itself when it is due.")
            else:
                continue
            problems.append(Problem(_stop_place(index, stop.pos), text))
    return problems


def _attacks_without_one(stops: Sequence[StopPlan], kit: ActiveKit, file: str) -> list[Problem]:
    asked = any(stop.attacks > 0 or stop.move_attack > 0 for stop in stops)
    if not asked or any(active.skill.kind is SkillKind.ATTACK for active in kit.skills):
        return []
    return [Problem(_FARM_FILE, "The farm points ask for attacks, but the profile has no attack with a key. Give an "
                                f"attack a key in the profile, or set attacks and move_attack of every stop to 0 in {file}.")]


def _cut_off(rg: RouteGraph, class_name: str) -> list[Node]:
    """The nodes she cannot get to from stop 1, or not back from, by the planner's answer: `rg.path` also counts links
    that the planner never takes."""
    first = next(node for node in rg.graph if node.nodetype == BLUE_NODE)
    return [node for node in rg.graph if check_legs(rg, (first, node), class_name)]


def _joined(numbers: Sequence[int]) -> str:
    """"2", "2 and 6", "2, 4 and 6"."""
    words = [str(number) for number in numbers]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"
