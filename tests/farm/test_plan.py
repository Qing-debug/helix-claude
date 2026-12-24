"""The farm file (DES-B8 §2.1, unit U1): its types, reader, writer, default plan and map hash.

Every map here is made up and written to tmp_path; the map's node_map comes from the runtime's own CSVParser."""
import dataclasses
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from returns.pipeline import is_successful
from returns.result import Result

from src.controller import map_format
from src.controller.csv_parser import CSVParser
from src.controller.node import Node
from src.farm import plan as plan_module
from src.farm.plan import (
    FarmPlan,
    StopPlan,
    csv_sha256,
    default_plan,
    farm_path_for,
    load_farm_file,
    plan_of_map,
    read_farm_file,
    restamp,
    save_farm_file,
)

CSV_TEXT = """# minimap_size=100,60
nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,is_right_platform_edge
blue_node,"(10, 5)",TRUE,FALSE,FALSE,FALSE
orange_node,"(20, 5)",TRUE,FALSE,FALSE,FALSE
blue_node,"(30, 5)",TRUE,FALSE,FALSE,FALSE
blue_node,"(50, 20)",TRUE,FALSE,FALSE,FALSE
"""


def make_map(folder: Path, name: str = "test_map.csv", text: str = CSV_TEXT) -> Path:
    path = folder / name
    path.write_bytes(text.encode("utf-8"))
    return path


def node_map_of(csv_path: Path) -> dict:
    rotation: list = []
    node_map: dict = {}
    assert is_successful(CSVParser(str(csv_path)).parseCSV(rotation, node_map))
    return node_map


def plan_for(csv_path: Path, class_key: str = "kanna") -> FarmPlan:
    return FarmPlan(
        map_csv=csv_path.name, map_sha256=csv_sha256(csv_path), minimap_size=(100, 60), class_key=class_key,
        stops=(StopPlan(0, (10, 5), 2, "right", (), 3, 0.0),
               StopPlan(1, (30, 5), 0, None, ("oni",), 1, 0.5),
               StopPlan(2, (50, 20), 1, "left", ("a_skill", "b_skill"), 0, 1.0)),
        safe_spot=(20, 5), portals=((5, 19), (90, 46)), game_px_per_minimap_px=16.0)


def saved(folder: Path, class_key: str = "kanna") -> tuple[Path, Path, FarmPlan]:
    csv_path = make_map(folder)
    plan = plan_for(csv_path, class_key)
    farm = farm_path_for(csv_path, class_key)
    assert is_successful(save_farm_file(plan, farm))
    return csv_path, farm, plan


def load(farm: Path, csv_path: Path, class_key: str = "kanna") -> Result[FarmPlan, str]:
    return load_farm_file(farm, node_map_of(csv_path), class_key)


def edit(farm: Path, change: Callable[[dict], Any]) -> None:
    data = json.loads(farm.read_text(encoding="utf-8"))
    change(data)
    farm.write_text(json.dumps(data), encoding="utf-8")


def refused(result: Result[Any, str]) -> str:
    assert not is_successful(result), result
    return result.failure()


# --- a map without a farm file (H260)

def test_a_map_without_a_farm_file_has_a_plan(tmp_path: Path):
    csv_path = make_map(tmp_path)
    farm = farm_path_for(csv_path, "kanna")
    plan = plan_of_map(farm, "kanna").unwrap()
    assert (plan.minimap_size, plan.after_move_skill) == ((100, 60), True)
    assert [(stop.pos, stop.attacks) for stop in plan.stops] == [((10, 5), 0), ((30, 5), 0), ((50, 20), 0)]
    assert is_successful(save_farm_file(plan, farm))
    assert load(farm, csv_path).unwrap() == dataclasses.replace(plan, after_move_skill=False)
    make_map(tmp_path, text=CSV_TEXT.replace("# minimap_size=100,60\n", ""))
    assert "map editor" in refused(plan_of_map(farm, "kanna"))


# --- names, hash, round trip -----------------------------------------------------------------------------------------

def test_farm_path_for():
    assert farm_path_for(Path("maps/some_map.csv"), "kanna") == Path("maps/some_map.kanna.farm.json")
    assert farm_path_for(Path("maps/v1.2 map.csv"), "hero") == Path("maps/v1.2 map.hero.farm.json")


def test_round_trip(tmp_path):
    csv_path, farm, plan = saved(tmp_path)

    assert load(farm, csv_path).unwrap() == plan
    assert read_farm_file(farm, "kanna").unwrap() == plan
    data = json.loads(farm.read_text(encoding="utf-8"))
    assert (data["format"], data["version"]) == ("helix-farm", 1)
    assert data["stops"][1] == {"index": 1, "pos": [30, 5], "attacks": 0, "face": None, "place": ["oni"],
                                "spawn_points": 1, "move_attack": 0.5}
    assert sorted(p.name for p in tmp_path.iterdir()) == ["test_map.csv", "test_map.kanna.farm.json"]


def test_a_name_with_a_dot_or_a_space_round_trips(tmp_path):
    csv_path = make_map(tmp_path, "v1.2 map.csv")
    plan = plan_for(csv_path)
    farm = farm_path_for(csv_path, "kanna")
    assert is_successful(save_farm_file(plan, farm))

    assert load(farm, csv_path).unwrap() == plan


def test_optional_keys_may_be_absent(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def drop(data: dict) -> None:
        del data["safe_spot"], data["game_px_per_minimap_px"], data["stops"][0]["face"]

    edit(farm, drop)
    plan = load(farm, csv_path).unwrap()

    assert (plan.safe_spot, plan.game_px_per_minimap_px, plan.stops[0].face) == (None, None, None)


def test_a_byte_order_mark_is_no_damage(tmp_path):
    csv_path, farm, plan = saved(tmp_path)
    farm.write_bytes(b"\xef\xbb\xbf" + farm.read_bytes())

    assert load(farm, csv_path).unwrap() == plan


def test_hash_ignores_line_endings(tmp_path):
    lf = make_map(tmp_path, "lf.csv")
    crlf = make_map(tmp_path, "crlf.csv", CSV_TEXT.replace("\n", "\r\n"))
    other_size = make_map(tmp_path, "size.csv", CSV_TEXT.replace("100,60", "100,61"))

    assert csv_sha256(lf) == csv_sha256(crlf)
    assert csv_sha256(lf) != csv_sha256(other_size)   # a comment counts
    assert len(csv_sha256(lf)) == 64
    lone_cr = make_map(tmp_path, "cr.csv", CSV_TEXT.replace("100,60", "100\r,60"))
    assert csv_sha256(lf) != csv_sha256(lone_cr)      # only a CR before an LF is a line ending

    csv_path, farm, plan = saved(tmp_path)
    csv_path.write_bytes(CSV_TEXT.replace("\n", "\r\n").encode("utf-8"))
    assert load(farm, csv_path).unwrap() == plan


# --- what is refused -------------------------------------------------------------------------------------------------

def test_changed_map_is_refused(tmp_path):
    csv_path, farm, _ = saved(tmp_path)
    make_map(tmp_path, text=CSV_TEXT.replace("(20, 5)", "(21, 5)"))

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm))
    assert "  - the map file test_map.csv has changed since these farm points were made" in message.splitlines()
    assert f"python tools/map_setup.py restamp --map {csv_path} --class kanna" in message
    assert "python tools/map_setup.py farm" in message   # for a stop that moved


def test_a_missing_map_csv_is_refused(tmp_path):
    csv_path, farm, _ = saved(tmp_path)
    node_map = node_map_of(csv_path)
    csv_path.unlink()

    message = refused(load_farm_file(farm, node_map, "kanna"))

    assert message.startswith(str(farm)) and str(csv_path) in message and "How to fix it" in message
    assert message.splitlines()[1].startswith("  - its map file test_map.csv could not be read: ")


def test_other_class_is_refused(tmp_path):
    csv_path, farm, _ = saved(tmp_path, class_key="hero")

    message = refused(load(farm, csv_path, "kanna"))

    assert message.startswith(str(farm))
    assert "made for hero, but the profile is a kanna" in message
    assert "python tools/map_setup.py farm" in message


def test_a_file_name_of_another_class_is_refused(tmp_path):
    csv_path, farm, _ = saved(tmp_path, class_key="kanna")
    renamed = farm.rename(farm_path_for(csv_path, "hero"))

    message = refused(load(renamed, csv_path, "kanna"))

    assert message.startswith(str(renamed)) and "hero" in message and "kanna" in message


def test_a_file_name_of_another_map_is_refused(tmp_path):
    """The hash is checked against the CSV the file names, so a farm file under another map's name would vouch for the
    wrong map."""
    _, farm, _ = saved(tmp_path)
    other = make_map(tmp_path, "other_map.csv", CSV_TEXT.replace("(20, 5)", "(22, 5)"))
    copy = farm_path_for(other, "kanna")
    copy.write_bytes(farm.read_bytes())

    message = refused(load(copy, other))

    assert message.startswith(str(copy)) and "test_map.csv" in message and "other_map" in message


@pytest.mark.parametrize("name", ["farm.json", "test_map.farm.json", "test_map.kanna.json"])
def test_a_name_that_is_no_farm_file_name_is_refused(tmp_path, name):
    _, farm, _ = saved(tmp_path)
    renamed = farm.rename(tmp_path / name)

    message = refused(read_farm_file(renamed, "kanna"))

    assert message.startswith(str(renamed)) and "<map>.<class>.farm.json" in message


def test_a_missing_file_says_how_to_make_one(tmp_path):
    csv_path = make_map(tmp_path)
    farm = farm_path_for(csv_path, "kanna")

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm))
    assert "no farm points for this map and class" in message
    assert f"python tools/map_setup.py farm --map {csv_path} --class kanna" in message


def test_the_command_quotes_a_path_with_a_space(tmp_path):
    csv_path = make_map(tmp_path, "my map.csv")

    message = refused(load(farm_path_for(csv_path, "kanna"), csv_path))

    assert f'--map "{csv_path}" --class kanna' in message


@pytest.mark.parametrize("name", ["map(2).csv", "a&b.csv", "a;b.csv", "it's.csv"])
def test_the_command_quotes_a_path_powershell_would_split(tmp_path, name):
    farm = farm_path_for(tmp_path / name, "kanna")

    message = refused(read_farm_file(farm, "kanna"))

    assert f'--map "{tmp_path / name}" --class kanna' in message


def test_the_command_leaves_a_plain_path_unquoted():
    farm = farm_path_for(Path("maps/plain_map-1.v2~Karte.csv"), "kanna")

    message = refused(read_farm_file(farm, "kanna"))

    assert f"--map {Path('maps/plain_map-1.v2~Karte.csv')} --class kanna" in message


def test_a_file_that_cannot_be_read_is_refused(tmp_path):
    csv_path = make_map(tmp_path)
    farm = farm_path_for(csv_path, "kanna")
    farm.mkdir()

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm)) and "could not be read" in message and "How to fix it" in message


DAMAGED = "the file is damaged or half written: its farm points cannot be read"
NOT_A_FARM_FILE = "the file does not hold farm points"


@pytest.mark.parametrize("content, expected", [
    (b"", DAMAGED + " (line 1, column 1: "),
    (b'{"format": "helix-farm", "version": 1, "stops": [{"ind', DAMAGED + " (line 1, column "),   # a half-written file
    (b"\xff\xfe\x00", DAMAGED),
    (b"[" * 100_000, DAMAGED),
    (b"[1, 2]", NOT_A_FARM_FILE),
    (b'{"version": 1}', NOT_A_FARM_FILE),
    (b'{"format": "helix-ropes", "version": 1}', NOT_A_FARM_FILE),
    (b'{"format": "helix-farm"}', '"version" must be the whole number 1'),
    (b'{"format": "helix-farm", "version": true}', '"version" must be the whole number 1'),
    (b'{"format": "helix-farm", "version": 0}', '"version" must be the whole number 1'),
    (b'{"format": "helix-farm", "version": 2, "something_new": 1}', "version 2 is newer than this Helix"),
], ids=["empty", "half written", "not utf-8", "nested too deep", "a list", "no format", "another format", "no version",
        "version true", "version 0", "newer version"])
def test_a_damaged_file_names_itself_and_the_repair(tmp_path, content, expected):
    csv_path, farm, _ = saved(tmp_path)
    farm.write_bytes(content)

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm))
    assert expected in message
    assert "How to fix it" in message
    if "newer" in expected:
        assert "update Helix" in message
    else:
        assert "python tools/map_setup.py farm" in message


def test_unknown_key_names_it(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def typos(data: dict) -> None:
        data["safespot"] = None
        data["stops"][1]["atacks"] = data["stops"][1].pop("attacks")

    edit(farm, typos)
    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm))
    assert 'unknown key "safespot"' in message
    assert 'stop 2 at (30, 5): unknown key "atacks"' in message
    assert 'stop 2 at (30, 5): "attacks" is missing' in message


@pytest.mark.parametrize("once, twice, key", [
    ('"attacks": 2,', '"attacks": 2, "attacks": 9,', "attacks"),                      # in a stop
    ('"class_key": "kanna",', '"class_key": "hero", "class_key": "kanna",', "class_key"),
], ids=["in a stop", "at the top"])
def test_a_key_written_twice_is_refused(tmp_path, once, twice, key):
    """json.loads keeps the last of the two without a word, so a typing error would be ignored."""
    csv_path, farm, _ = saved(tmp_path)
    text = json.dumps(json.loads(farm.read_text(encoding="utf-8")))
    assert text.count(once) == 1
    farm.write_text(text.replace(once, twice), encoding="utf-8")

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm)) and "How to fix it" in message
    assert f'  - the key "{key}" is written twice' in message.splitlines()


@pytest.mark.parametrize("key", ["map_csv", "map_sha256", "minimap_size", "class_key", "stops", "portals"])
def test_a_missing_key_is_named(tmp_path, key):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data.pop(key))

    message = refused(load(farm, csv_path))

    assert f'"{key}" is missing' in message and message.startswith(str(farm))


@pytest.mark.parametrize("key", ["index", "pos", "attacks", "place", "spawn_points", "move_attack"])
def test_a_missing_stop_key_is_named(tmp_path, key):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data["stops"][2].pop(key))

    message = refused(load(farm, csv_path))

    assert f'"{key}" is missing' in message and "stop 3" in message


def test_bad_entries_are_listed_together(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def damage(data: dict) -> None:
        data["stops"][0]["attacks"] = True            # a bool is not an int
        data["stops"][1]["attacks"] = -1
        data["stops"][1]["move_attack"] = 1.5
        data["stops"][2]["place"] = ["oni", "oni"]

    edit(farm, damage)
    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm))
    assert "stop 1 at (10, 5): attacks must be a whole number from 0 to 20, not true" in message
    assert "stop 2 at (30, 5): attacks must be a whole number from 0 to 20, not -1" in message
    assert "stop 2 at (30, 5): move_attack must be a number from 0 to 1, not 1.5" in message
    assert 'stop 3 at (50, 20): place names "oni" twice' in message
    assert "How to fix it" in message


@pytest.mark.parametrize("key, value", [
    ("index", -1), ("index", 1.0), ("index", True), ("pos", [1]), ("pos", "(1, 2)"), ("pos", [1.5, 2]),
    ("pos", [True, 2]), ("attacks", 21), ("attacks", 2.0), ("attacks", None), ("move_attack", -0.1),
    ("move_attack", float("nan")), ("move_attack", True), ("move_attack", "0"), ("spawn_points", -1),
    ("spawn_points", 1.5), ("face", "up"), ("face", 1), ("place", "oni"), ("place", [1]), ("place", [""]),
])
def test_a_bad_stop_value_is_refused(tmp_path, key, value):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data["stops"][1].update({key: value}))

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm)) and "stop 2" in message and key in message


@pytest.mark.parametrize("key, value", [
    ("map_csv", ""), ("map_csv", "maps/test_map.csv"), ("map_csv", "..\\test_map.csv"), ("map_csv", "C:test_map.csv"),
    ("map_csv", ".."), ("map_csv", 3), ("map_sha256", "abc"), ("map_sha256", "g" * 64), ("map_sha256", None),
    ("minimap_size", [0, 60]), ("minimap_size", [100, 0]), ("minimap_size", [100.0, 60]), ("minimap_size", [100]), ("minimap_size", "100,60"),
    ("class_key", 5), ("class_key", ""), ("stops", {}), ("stops", [1]), ("safe_spot", [1]), ("safe_spot", "a"),
    ("portals", None), ("portals", [[1]]), ("portals", [5, 19]), ("game_px_per_minimap_px", 0),
    ("game_px_per_minimap_px", -16.0), ("game_px_per_minimap_px", True), ("game_px_per_minimap_px", float("nan")),
    ("game_px_per_minimap_px", float("inf")), ("game_px_per_minimap_px", 10 ** 400),
    ("game_px_per_minimap_px", "16"),
])
def test_a_bad_file_value_is_refused(tmp_path, key, value):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data.update({key: value}))

    message = refused(load(farm, csv_path))

    assert message.startswith(str(farm)) and key in message and "How to fix it" in message


def test_a_bad_hash_is_explained_in_plain_words(tmp_path):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data.update(map_sha256="abc"))

    message = refused(load(farm, csv_path))

    assert 'map_sha256 must be the 64 letters and digits Helix wrote there, not "abc"' in message


@pytest.mark.parametrize("length, cut", [(58, False), (59, True), (20_000, True)])
def test_a_long_bad_value_is_cut_at_60_characters(tmp_path, length, cut):
    csv_path, farm, _ = saved(tmp_path)
    edit(farm, lambda data: data.update(stops="x" * length))
    whole = json.dumps("x" * length)   # the two quotes count

    message = refused(load(farm, csv_path))

    shown = whole[:60] + "..." if cut else whole
    assert f"  - stops must be a list of stops, not {shown}" in message.splitlines()


def test_an_upper_case_hash_loads(tmp_path):
    csv_path, farm, plan = saved(tmp_path)
    edit(farm, lambda data: data.update(map_sha256=data["map_sha256"].upper()))

    assert load(farm, csv_path).unwrap() == plan


def test_the_edge_values_are_allowed(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def edges(data: dict) -> None:
        data["stops"][0].update(attacks=0, move_attack=0, spawn_points=0, place=[])
        data["stops"][1].update(attacks=20, move_attack=1)
        data["portals"] = []
        data["game_px_per_minimap_px"] = 16

    edit(farm, edges)
    plan = load(farm, csv_path).unwrap()

    assert (plan.stops[0].attacks, plan.stops[1].attacks, plan.stops[1].move_attack) == (0, 20, 1.0)
    assert (plan.portals, plan.game_px_per_minimap_px) == ((), 16.0)


def test_at_most_20_bad_entries_are_listed(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def many(data: dict) -> None:
        data.update({f"extra_{number}": 0 for number in range(25)})

    edit(farm, many)
    message = refused(load(farm, csv_path))

    assert message.count("\n  - ") == 21
    assert "... and 5 more" in message


# --- the stops against the map ---------------------------------------------------------------------------------------

def test_stops_must_match_index_and_pos(tmp_path):
    csv_path, farm, _ = saved(tmp_path)
    good = farm.read_bytes()

    def check(change: Callable[[dict], Any], *expected: str) -> None:
        farm.write_bytes(good)
        edit(farm, change)
        message = refused(load(farm, csv_path))
        assert message.startswith(str(farm))
        assert f"python tools/map_setup.py farm --map {csv_path} --class kanna" in message
        for part in expected:
            assert part in message
        assert is_successful(read_farm_file(farm, "kanna"))   # steps 1 to 3 only

    check(lambda data: data["stops"][2].update(pos=[51, 20]), "stop 3 is (51, 20) here and (50, 20) in the map")
    check(lambda data: data["stops"][1].update(index=2), "stop 2 has index 2", "must be 1")
    check(lambda data: data["stops"].pop(), "the farm points have 2 stops, the map has 3")
    check(lambda data: data["stops"].append(dict(data["stops"][2], index=3)), "the farm points have 4 stops, the map has 3")


def test_the_order_of_the_stops_is_the_order_of_the_blue_nodes(tmp_path):
    csv_path, farm, _ = saved(tmp_path)

    def swap(data: dict) -> None:
        first, second = data["stops"][0], data["stops"][1]
        first["pos"], second["pos"] = second["pos"], first["pos"]

    edit(farm, swap)

    assert "stop 1 is (30, 5) here and (10, 5) in the map" in refused(load(farm, csv_path))


BACK_AND_FORTH = """# minimap_size=100,60
nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,is_right_platform_edge
blue_node,"(30, 5)",TRUE,FALSE,FALSE,FALSE
blue_node,"(10, 5)",TRUE,FALSE,FALSE,FALSE
orange_node,"(20, 5)",TRUE,FALSE,FALSE,FALSE
blue_node,"(50, 20)",TRUE,FALSE,FALSE,FALSE
"""


def test_the_rotation_is_the_order_of_the_csv_not_left_to_right(tmp_path):
    csv_path = make_map(tmp_path, text=BACK_AND_FORTH)
    plan = default_plan(csv_path.name, csv_sha256(csv_path), (100, 60), "kanna", [(30, 5), (10, 5), (50, 20)])
    farm = farm_path_for(csv_path, "kanna")
    assert is_successful(save_farm_file(plan, farm))

    assert load(farm, csv_path).unwrap() == plan


# --- no class and no letter case is special --------------------------------------------------------------------------

def test_a_made_up_class_round_trips(tmp_path):
    csv_path, farm, plan = saved(tmp_path, class_key="made_up_class")

    assert load(farm, csv_path, "made_up_class").unwrap() == plan


@pytest.mark.skipif(os.name != "nt", reason="file names ignore the letter case on Windows only")
def test_the_map_name_in_another_letter_case_is_the_same_map(tmp_path):
    csv_path, _, plan = saved(tmp_path)

    assert load(farm_path_for(tmp_path / "TEST_MAP.csv", "kanna"), csv_path).unwrap() == plan


# --- restamp ---------------------------------------------------------------------------------------------------------

def test_restamp_keeps_or_refuses(tmp_path):
    csv_path, farm, plan = saved(tmp_path)
    moved_orange = make_map(tmp_path, text=CSV_TEXT.replace("(20, 5)", "(21, 5)"))

    restamped = restamp(plan, node_map_of(moved_orange), csv_sha256(moved_orange)).unwrap()

    assert restamped == dataclasses.replace(plan, map_sha256=csv_sha256(moved_orange))

    # stop 1 is 3 px lower, which fits; stop 2 is 1 px sideways and stop 3 is 7 px lower, which do not
    moved_blue = make_map(tmp_path, text=CSV_TEXT.replace("(10, 5)", "(10, 8)").replace("(30, 5)", "(31, 5)")
                          .replace("(50, 20)", "(50, 27)"))
    message = refused(restamp(plan, node_map_of(moved_blue), csv_sha256(moved_blue)))
    assert "stop 2 is (30, 5) here and (31, 5) in the map" in message
    assert "stop 3 is (50, 20) here and (50, 27) in the map" in message
    assert "stop 1 " not in message
    assert "python tools/map_setup.py farm" in message and "test_map.csv" in message

    one_more = make_map(tmp_path, text=CSV_TEXT + 'blue_node,"(60, 20)",TRUE,FALSE,FALSE,FALSE\n')
    message = refused(restamp(plan, node_map_of(one_more), csv_sha256(one_more)))
    assert "stop 4 at (60, 20) is only in the map" in message

    one_less = make_map(tmp_path, text=CSV_TEXT.replace('blue_node,"(50, 20)",TRUE,FALSE,FALSE,FALSE\n', ""))
    message = refused(restamp(plan, node_map_of(one_less), csv_sha256(one_less)))
    assert "stop 3 at (50, 20) is only in the farm points" in message


def test_restamp_takes_the_new_height_of_a_stop_up_to_6_px(tmp_path):
    csv_path, farm, plan = saved(tmp_path)
    moved = make_map(tmp_path, text=CSV_TEXT.replace("(30, 5)", "(30, 8)").replace("(50, 20)", "(50, 14)"))

    restamped = restamp(plan, node_map_of(moved), csv_sha256(moved)).unwrap()

    first, second, third = plan.stops
    assert restamped == dataclasses.replace(plan, map_sha256=csv_sha256(moved), stops=(
        first, dataclasses.replace(second, pos=(30, 8)), dataclasses.replace(third, pos=(50, 14))))


# the safe spot is the orange node (20, 5) of CSV_TEXT; `file` = where the changed map file has nodes at x 20,
# `added` = where Helix added some to the map as loaded
@pytest.mark.parametrize("file, added, now", [
    ((8,), (), (20, 8)),        # follows the floor
    ((11,), (), (20, 11)),      # 6 px: still the same place
    ((12,), (), (20, 5)),       # 7 px: stays, and validate_farm names it
    ((2, 8), (), (20, 5)),      # two nodes it could be: stays
    ((5, 8), (), (20, 5)),      # a node still stands there
    ((8,), (2,), (20, 8)),      # an added node is none it could go to
    ((8,), (5,), (20, 8)),      # an added node does not hold it in place
])
def test_restamp_moves_the_safe_spot_to_the_one_node_above_or_below(tmp_path, file, added, now):
    csv_path, farm, plan = saved(tmp_path)
    row = 'orange_node,"(20, {})",TRUE,FALSE,FALSE,FALSE\n'
    moved = make_map(tmp_path, text=CSV_TEXT.replace(row.format(5), "".join(row.format(y) for y in file)))
    node_map = node_map_of(moved)
    for y in added:
        node = Node("orange_node", (20, y), True, False, False, False, added=True)
        node_map[node.uuid] = node

    restamped = restamp(plan, node_map, csv_sha256(moved)).unwrap()

    assert restamped == dataclasses.replace(plan, map_sha256=csv_sha256(moved), safe_spot=now)


def test_a_file_with_an_old_hash_can_be_read_and_restamped(tmp_path):
    csv_path, farm, plan = saved(tmp_path)
    make_map(tmp_path, text=CSV_TEXT.replace("# minimap_size=100,60", "# minimap_size=100,60\n# a note"))

    refused(load(farm, csv_path))
    old = read_farm_file(farm, "kanna").unwrap()
    new = restamp(old, node_map_of(csv_path), csv_sha256(csv_path)).unwrap()
    assert is_successful(save_farm_file(new, farm))

    assert load(farm, csv_path).unwrap() == new
    assert new.stops == plan.stops


# --- writing ---------------------------------------------------------------------------------------------------------

def _no_replace(source: object, target: object) -> None:
    raise OSError(13, "Access is denied")


class _HalfWritingFile:
    """Stands in for `open` in plan.py: half of the bytes reach the file, then the disk is full."""

    def __init__(self, path: Path, mode: str) -> None:
        self.file = open(path, mode)

    def __enter__(self) -> "_HalfWritingFile":
        return self

    def __exit__(self, *exc: object) -> None:
        self.file.close()

    def write(self, data: bytes) -> int:
        self.file.write(data[: len(data) // 2])
        raise OSError(28, "No space left on device")


def _no_fsync(descriptor: int) -> None:
    raise OSError(28, "No space left on device")


@pytest.mark.parametrize("fault", ["replace", "half write", "fsync"])
def test_failed_write_keeps_the_old_file(tmp_path, monkeypatch, fault):
    csv_path, farm, plan = saved(tmp_path)
    before = farm.read_bytes()
    changed = dataclasses.replace(plan, safe_spot=None)
    if fault == "replace":
        monkeypatch.setattr(os, "replace", _no_replace)
    elif fault == "fsync":
        monkeypatch.setattr(os, "fsync", _no_fsync)
    else:
        monkeypatch.setattr(plan_module, "open", _HalfWritingFile, raising=False)

    message = refused(save_farm_file(changed, farm))

    monkeypatch.undo()
    assert message.startswith(str(farm)) and "could not be written" in message
    assert farm.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["test_map.csv", "test_map.kanna.farm.json"]


def test_the_new_bytes_are_on_the_disk_before_they_replace_the_old_file(tmp_path, monkeypatch):
    """Else a power cut just after a save can leave the new name with no bytes, and the old file is gone."""
    _, farm, plan = saved(tmp_path)
    steps: list[tuple[str, int]] = []
    real_fsync, real_replace = os.fsync, os.replace

    def fsync(descriptor: int) -> None:
        steps.append(("fsync", os.fstat(descriptor).st_size))   # the size the system has: all of it, so flushed
        real_fsync(descriptor)

    def replace(source: Path, target: Path) -> None:
        steps.append(("replace", Path(source).stat().st_size))
        real_replace(source, target)

    monkeypatch.setattr(os, "fsync", fsync)
    monkeypatch.setattr(os, "replace", replace)

    assert is_successful(save_farm_file(dataclasses.replace(plan, safe_spot=None), farm))

    size = farm.stat().st_size
    assert steps == [("fsync", size), ("replace", size)]


# R2 of the review: the writer refuses what the next read would refuse
def _bad_stop(plan: FarmPlan, **values: Any) -> FarmPlan:
    return dataclasses.replace(plan, stops=(dataclasses.replace(plan.stops[0], **values), *plan.stops[1:]))


@pytest.mark.parametrize("spoil, expected", [
    (lambda plan: _bad_stop(plan, attacks=50), "stop 1 at (10, 5): attacks must be a whole number from 0 to 20, not 50"),
    (lambda plan: _bad_stop(plan, move_attack=float("nan")), "move_attack must be a number from 0 to 1, not NaN"),
    (lambda plan: _bad_stop(plan, place=("oni", "oni")), 'place names "oni" twice'),
    (lambda plan: dataclasses.replace(plan, map_sha256="abc"), "map_sha256 must be"),
    (lambda plan: dataclasses.replace(plan, game_px_per_minimap_px=0.0), "game_px_per_minimap_px must be"),
], ids=["attacks", "move_attack", "place", "hash", "scale"])
def test_a_save_that_the_next_read_would_refuse_writes_nothing(tmp_path, spoil, expected):
    _, farm, plan = saved(tmp_path)
    before = farm.read_bytes()

    message = refused(save_farm_file(spoil(plan), farm))

    assert message.startswith(str(farm)) and expected in message
    assert "nothing was written; correct these values and save again" in message
    assert farm.read_bytes() == before
    assert sorted(p.name for p in tmp_path.iterdir()) == ["test_map.csv", "test_map.kanna.farm.json"]


@pytest.mark.parametrize("name, changes", [
    ("test_map.kanna.farm.json", {"class_key": "hero"}),
    ("test_map.kanna.farm.json", {"map_csv": "q.csv"}),
    ("z.json", {}),
], ids=["class", "map", "no_farm_name"])
def test_a_save_under_a_name_that_is_not_the_plans_writes_nothing(tmp_path, name, changes):
    """RECHECK1 m1: the next read refuses such a file, so a good one must not be replaced by it."""
    _, farm, plan = saved(tmp_path)
    target = tmp_path / name
    if target != farm:
        target.write_bytes(farm.read_bytes())
    before = target.read_bytes()
    plan = dataclasses.replace(plan, **changes)
    own = farm_path_for(tmp_path / plan.map_csv, plan.class_key).name

    message = refused(save_farm_file(plan, target))

    assert message.startswith(str(target)) and f"the plan is for {own}" in message
    assert "nothing was written; save it under that name" in message
    assert target.read_bytes() == before
    assert not list(tmp_path.glob("*.tmp"))


def test_a_value_nested_too_deep_to_show_is_refused_in_words(tmp_path):
    """RECHECK1 m2: `json.dumps` of the bad value raised RecursionError out of the reader."""
    csv_path, farm, _ = saved(tmp_path)
    deep = '{"a": ' * 11_000 + "1" + "}" * 11_000
    text = farm.read_text(encoding="utf-8").replace('"stops": [', '"stops": ' + deep + ', "unused": [', 1)
    farm.write_text(text, encoding="utf-8")

    message = refused(load(farm, csv_path))

    assert "a value nested too deep" in message


def test_a_first_save_that_fails_leaves_nothing(tmp_path, monkeypatch):
    csv_path = make_map(tmp_path)
    monkeypatch.setattr(os, "replace", _no_replace)

    refused(save_farm_file(plan_for(csv_path), farm_path_for(csv_path, "kanna")))

    assert [p.name for p in tmp_path.iterdir()] == ["test_map.csv"]


def test_a_save_into_a_missing_folder_is_a_failure(tmp_path):
    csv_path = make_map(tmp_path)

    message = refused(save_farm_file(plan_for(csv_path), tmp_path / "no_folder" / "test_map.kanna.farm.json"))

    assert "could not be written" in message


# --- stops of a lap, default plan, shared names ----------------------------------------------------------------------

def test_stop_for_lap_0_and_wrap(tmp_path):
    plan = plan_for(make_map(tmp_path))
    first, second, third = plan.stops

    assert plan.stop_for(0, 0) == first                                     # lap 0 is the walk to the first stop
    assert [plan.stop_for(1, leg) for leg in range(3)] == [second, third, first]
    assert [plan.stop_for(7, leg) for leg in range(3)] == [second, third, first]


def test_default_plan(tmp_path):
    csv_path = make_map(tmp_path)
    sha = csv_sha256(csv_path)

    plan = default_plan(csv_path.name, sha, (100, 60), "hero", [(10, 5), (30, 5), (50, 20)])

    assert plan == FarmPlan(
        map_csv="test_map.csv", map_sha256=sha, minimap_size=(100, 60), class_key="hero",
        stops=tuple(StopPlan(i, pos, 2, None, (), 1, 0.0) for i, pos in enumerate([(10, 5), (30, 5), (50, 20)])),
        safe_spot=None, portals=(), game_px_per_minimap_px=None)
    farm = farm_path_for(csv_path, "hero")
    assert is_successful(save_farm_file(plan, farm))
    assert load(farm, csv_path, "hero").unwrap() == plan


def test_default_plan_takes_spawn_points_and_portals():
    plan = default_plan("m.csv", "0" * 64, (100, 60), "hero", [(10, 5), (30, 5)], [4, 0], [(5, 19)])

    assert [stop.spawn_points for stop in plan.stops] == [4, 0]
    assert plan.portals == ((5, 19),)


def test_default_plan_wants_one_spawn_number_per_stop():
    with pytest.raises(ValueError):
        default_plan("m.csv", "0" * 64, (100, 60), "hero", [(10, 5), (30, 5)], [4])


def test_the_constants_copied_from_map_format_still_match():
    """plan.py may import only src.controller.node, so it keeps its own copies (DES-B8 §2.1)."""
    assert plan_module.BLUE_NODE == map_format.BLUE_NODE
    assert plan_module.MAX_LISTED_PROBLEMS == map_format.MAX_LISTED_PROBLEMS
