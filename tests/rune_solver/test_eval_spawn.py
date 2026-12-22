"""Tests for src.rune_solver.harness.eval_spawn (plan task C13, "Sets", `tune` and `check`).

Every set is built in `tmp_path` (`repo_root=tmp_path` makes `tmp_path/data/runes/spawn` the folder the tool writes to).
A crop is a tiny image whose green channel at (0, 0) and (0, 1) holds a serial number, and a scripted locator answers by
that number (green is the same in BGR and RGB, so the tool's colour conversion cannot hide it). The plan's tests 1-5 are
here; test 1 has two halves: the gate at the plan's own numbers (100 / 20 / 3 / 1,000, 99% and 0.1%) as a pure function,
and the whole run with a gate scaled down to a few dozen crops, because the first read of about 1,100 fresh PNGs took
6.5 s on the dev PC (measured while building this) and a test that slow is not worth the same boundary. Test 6 runs the
real `RuneLocator` on a synthetic icon, for the colour order and the file reading. 7 onwards pin what the plan leaves open.
"""

import hashlib
import json
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success

from src.rune_solver import spawn
from src.rune_solver.harness import eval_spawn
from src.rune_solver.harness.eval_spawn import GATE, Gate, Kit, load_corpus, map_key, run, sightings, split_of, tuned_min_score, verdict
from src.rune_solver.spawn import RuneMatch

INDEX_HEADER = ["id", "source", "map", "frame_w", "frame_h", "crop_w", "crop_h", "native", "char_x", "char_y"]
NOW = datetime(2026, 11, 22, 10, 15, 0, tzinfo=UTC)
STAMP = "20261122T101500Z"
SMALL = Gate(min_present=10, min_sightings=4, min_map_keys=2, min_free=20, found_percent=90, false_per_mille=50)
ICON_SIDE = 9
_SAME = object()


def _maps(split: str, n: int) -> list[str]:
    return [name for name in (f"Map {i}" for i in range(300)) if split_of(map_key(name)) == split][:n]


HELD = _maps("heldout", 4)
TUNE = _maps("tuning", 4)


@dataclass
class C:
    """One crop of a set: its map folder, label, what the scripted locator reports and its scripted scores."""
    map: str
    label: object = None                    # (x, y) | "absent" | None (a null label)
    reported: object = _SAME                # what `locate` says: a position or None; default the label (present) / None
    top: float | None = None                # the probe's strongest score: at the label (present) or anywhere (free)
    native: bool = True
    serial: int | None = None               # reuse a serial to make a crop with identical pixels
    char: tuple[int, int] | None = (0, 0)
    labelled: bool = True                   # False: left out of labels.json


_serials = iter(range(1, 10**6))


def make_set(root: Path, name: str, crops: list[C]) -> Path:
    """Writes `data/runes/spawn/<name>` the way `rune_icon sheets` and Hong's check leave it; fills each crop's serial."""
    set_dir = root / "data" / "runes" / "spawn" / name
    (set_dir / "minimaps").mkdir(parents=True)
    rows, labels = [], {}
    for i, crop in enumerate(crops):
        if crop.serial is None:
            crop.serial = next(_serials)
        ident = f"{i:05d}"
        image = np.zeros((8, 8, 3), dtype=np.uint8)
        image[0, 0, 1], image[0, 1, 1] = crop.serial % 256, crop.serial // 256
        assert cv2.imwrite(str(set_dir / "minimaps" / f"{ident}.png"), image)
        char = ("", "") if crop.char is None else crop.char
        rows.append(",".join(map(str, [ident, f"src/{ident}.png", crop.map, 8, 8, 8, 8, "true" if crop.native else "false", *char])))
        if crop.labelled:
            labels[ident] = list(crop.label) if isinstance(crop.label, tuple) else crop.label
    (set_dir / "index.csv").write_text(",".join(INDEX_HEADER) + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    (set_dir / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    return set_dir


class Scripted:
    """Stands in for `RuneLocator`: reads the serial from the crop and answers from the crops' scripts."""

    def __init__(self, crops: list[C], probe: bool) -> None:
        self._by_serial = {crop.serial: crop for crop in crops}
        self._probe = probe

    def _crop(self, frame: np.ndarray) -> C:
        return self._by_serial[int(frame[0, 0, 1]) + 256 * int(frame[0, 1, 1])]

    def locate(self, minimap_rgb: np.ndarray):
        crop = self._crop(minimap_rgb)
        if crop.reported is _SAME:
            return Success(crop.label if isinstance(crop.label, tuple) else None)
        return Success(crop.reported)

    def locate_all(self, minimap_rgb: np.ndarray):
        crop = self._crop(minimap_rgb)
        if crop.top is None:
            return Success(())
        return Success((RuneMatch(crop.label if isinstance(crop.label, tuple) else (3, 3), crop.top),))


def kit_for(*sets: list[C], min_score: float = 0.9) -> Kit:
    crops = [crop for one in sets for crop in one]
    return Kit(Scripted(crops, probe=False), Scripted(crops, probe=True), ICON_SIDE, min_score)


def go(root: Path, argv: list[str], *sets: list[C], gate: Gate = SMALL, **extra) -> int:
    kit = extra.pop("kit", None) or kit_for(*sets)
    return run(argv, repo_root=root, kit=kit, gate=gate, now=lambda: NOW, git_head=lambda: "abc123", **extra)


def set_args(*dirs: Path) -> list[str]:
    return [arg for d in dirs for arg in ("--set", str(d))]


def looks(root: Path) -> list[dict]:
    path = root / "data" / "runes" / "spawn" / "heldout_looks.jsonl"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def report_of(root: Path, stamp: str = STAMP) -> dict:
    return json.loads((root / "data" / "runes" / "spawn" / "eval" / stamp / "report.json").read_text(encoding="utf-8"))


def passing_crops(found: int = 10, false: int = 0, present: int = 10, free: int = 20) -> list[C]:
    """10 held-out present crops on 2 map keys (5 positions, 10 px apart, on each: 10 sightings), then 20 rune-free crops,
    the last of them on a third map key (the rune-free floor is 3)."""
    crops = [C(HELD[i % 2], (10 * (i // 2 + 1) + 4, 20), reported=_SAME if i < found else None) for i in range(present)]
    crops += [C(HELD[3] if i == free - 1 else HELD[i % 2], "absent", reported=(5, 5) if i < false else None)
              for i in range(free)]
    return crops


# ---- test 1: the gate -------------------------------------------------------------------------------------------------

def test_1_the_gate_at_the_plans_numbers():
    assert GATE == Gate(min_present=100, min_sightings=20, min_map_keys=3, min_free=1000, found_percent=99, false_per_mille=1)

    def result(present=100, sightings_=20, keys=3, found=99, free=1000, free_keys=3, false=1):
        return verdict(present, sightings_, keys, found, free, free_keys, false, GATE)

    assert result() == ("PASS", [])
    assert result(found=98)[0] == "FAIL"
    assert result(false=2)[0] == "FAIL"
    assert result(found=100, false=0)[0] == "PASS"
    for broken, text in (
        (dict(present=99, found=99), "rune-present crops: 99 of 100"),
        (dict(free=999), "rune-free crops: 999 of 1000"),
        (dict(sightings_=19), "sightings: 19 of 20"),
        (dict(keys=2), "map keys: 2 of 3"),
    ):
        outcome, missing = result(**broken)
        assert outcome == "INSUFFICIENT" and any(text in line for line in missing), (broken, missing)
    assert result(present=99, found=10, free=999, false=500)[0] == "INSUFFICIENT"    # too few counts: the rates mean nothing
    assert verdict(0, 0, 0, 0, 0, 0, 0, GATE)[0] == "INSUFFICIENT"                  # no division by zero


def test_1d_rune_free_crops_on_fewer_than_3_map_keys_are_insufficient():
    assert GATE.min_free_map_keys == 3
    assert verdict(100, 20, 3, 99, 1000, 2, 1, GATE) == ("INSUFFICIENT", ["rune-free map keys: 2 of 3"])
    assert verdict(100, 20, 3, 99, 1000, 3, 1, GATE) == ("PASS", [])                    # 3 passes that check


def test_1e_end_to_end_rune_free_crops_on_2_map_keys_are_insufficient(tmp_path, capsys):
    crops = [C(HELD[i % 2], (10 * (i // 2 + 1) + 4, 20)) for i in range(10)]
    crops += [C(HELD[i % 2], "absent") for i in range(20)]
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops) == 1
    out = capsys.readouterr().out
    assert out.startswith("check: INSUFFICIENT") and "rune-free map keys: 2 of 3" in out


@pytest.mark.parametrize("found,false,expect_result,expect_exit", [
    (10, 0, "PASS", 0), (9, 1, "PASS", 0), (8, 0, "FAIL", 1), (10, 2, "FAIL", 1),
])
def test_1b_check_end_to_end_on_a_small_gate(tmp_path, capsys, found, false, expect_result, expect_exit):
    crops = passing_crops(found=found, false=false)
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops) == expect_exit
    report = report_of(tmp_path)
    assert report["result"] == expect_result
    expected = {"present": 10, "sightings": 10, "map_keys": 2, "found": found, "free": 20, "false": false}
    assert {key: report["counts"][key] for key in expected} == expected
    assert (tmp_path / "data/runes/spawn/eval" / STAMP / "summary.txt").read_text(encoding="utf-8").startswith(f"check: {expect_result}")
    assert f"check: {expect_result}" in capsys.readouterr().out
    assert [look["result"] for look in looks(tmp_path)] == [expect_result]


@pytest.mark.parametrize("gate,what", [
    (Gate(11, 4, 2, 20, 90, 50), "rune-present crops: 10 of 11"), (Gate(10, 11, 2, 20, 90, 50), "sightings: 10 of 11"),
    (Gate(10, 4, 3, 20, 90, 50), "map keys: 2 of 3"), (Gate(10, 4, 2, 21, 90, 50), "rune-free crops: 20 of 21"),
])
def test_1c_a_count_below_its_floor_is_insufficient_and_says_what_is_missing(tmp_path, capsys, gate, what):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops, gate=gate) == 1
    out = capsys.readouterr().out
    assert out.startswith("check: INSUFFICIENT") and what in out
    assert report_of(tmp_path)["result"] == "INSUFFICIENT" and looks(tmp_path)[0]["result"] == "INSUFFICIENT"


# ---- test 2: found, wrong, false ----------------------------------------------------------------------------------------

def test_2_two_px_off_is_found_four_px_is_wrong_and_a_position_on_a_free_crop_is_false(tmp_path):
    crops = [
        C(HELD[0], (50, 50), reported=(52, 48)),        # 2 px off on each axis: found
        C(HELD[0], (50, 80), reported=(54, 80)),        # 4 px off: wrong
        C(HELD[0], (50, 110), reported=(53, 110)),      # 3 px off on one axis: not found, not wrong either ("near")
        C(HELD[0], (50, 140), reported=None),           # nothing reported: a miss
        C(HELD[0], (50, 170), reported=(50, 171)),      # found
        C(HELD[1], "absent", reported=(7, 7)),          # false
        C(HELD[1], "absent"),
    ]
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops, gate=Gate(1, 1, 1, 1, 99, 1000)) == 1
    report = report_of(tmp_path)
    assert report["counts"]["found"] == 2 and report["counts"]["wrong"] == 1
    assert report["counts"]["near"] == 1 and report["counts"]["none"] == 1
    kinds = {miss["id"]: miss["kind"] for miss in report["misses"]}
    assert kinds == {"00001": "wrong", "00002": "near", "00003": "none"}
    assert report["misses"][0]["reported"] == [54, 80] and report["misses"][2]["reported"] is None
    assert [(f["id"], f["reported"]) for f in report["false_crops"]] == [("00005", [7, 7])]
    assert report["counts"]["false"] == 1 and report["counts"]["free"] == 2


# ---- test 3: the split ---------------------------------------------------------------------------------------------------

def test_3_the_map_key_drops_the_language_folder_and_the_capture_date():
    assert map_key("Arcana - X x 1 - English") == map_key("Arcana - X x 19 - Korean") == "Arcana - X"
    assert map_key("Region/Arcana - X x 3 - English") == "Region/Arcana - X"
    assert map_key("arcana_2026-11-02") == map_key("arcana_2026-11-05") == "arcana"
    assert map_key("Plain Map") == "Plain Map"
    assert map_key("Map x 2") == "Map x 2"                          # no language: not a language folder
    for name in ("Arcana - X", "arcana", "Plain Map", "Zeta"):
        even = hashlib.sha1(name.encode("utf-8")).digest()[0] % 2 == 0
        assert split_of(name) == ("tuning" if even else "heldout")
    assert split_of(map_key("Arcana - X x 1 - English")) == split_of(map_key("Arcana - X x 19 - Korean"))
    assert split_of(map_key("arcana_2026-11-02")) == split_of(map_key("arcana_2026-11-05"))


def _tune_value(out: str) -> str:
    return out.splitlines()[0].split()[1]


def test_3b_tune_uses_only_tuning_present_crops(tmp_path, capsys):
    def crops(tuning_tops, held_tops=(0.5,), free_tops=(0.99,)):
        return ([C(TUNE[i % 2], (10 * i + 4, 20), top=top) for i, top in enumerate(tuning_tops)]
                + [C(HELD[i % 2], (10 * i + 4, 20), top=top) for i, top in enumerate(held_tops)]
                + [C(HELD[0], "absent", top=top) for top in free_tops])

    def tune(name, spec):
        set_dir = make_set(tmp_path, name, spec)
        assert go(tmp_path, ["tune", *set_args(set_dir)], spec) == 0
        return _tune_value(capsys.readouterr().out)

    base = tune("a", crops((0.97, 0.93, 0.95)))
    assert base == "0.88"                                                                   # floor((0.93 - 0.05) * 100) / 100
    assert tune("b", crops((0.97, 0.93, 0.95), held_tops=(0.2, 0.3, 0.1), free_tops=(0.999, 0.98))) == base
    assert tune("c", crops((0.97, 0.80, 0.95))) == "0.75"                                   # a tuning crop's score dropped
    assert not (tmp_path / "data/runes/spawn/eval").exists() and looks(tmp_path) == []      # tune writes nothing


def test_3c_tune_prints_the_count_the_five_lowest_with_ids_and_the_crops_with_no_match(tmp_path, capsys):
    spec = [C(TUNE[0], (10 * i + 4, 20), top=0.90 + i / 100) for i in range(7)] + [C(TUNE[1], (4, 60), top=None)]
    set_dir = make_set(tmp_path, "base", spec)
    assert go(tmp_path, ["tune", *set_args(set_dir)], spec) == 0
    lines = capsys.readouterr().out.splitlines()
    assert lines[0] == "MIN_SCORE 0.5 (from 8 tuning rune-present crops)"                  # the crop with no match counts as -1: the floor
    text = "\n".join(lines)
    assert "five lowest" in text and "00007" in text and "no match" in text
    assert [line.split()[0] for line in lines if line.startswith("  00")][:5] == ["00007", "00000", "00001", "00002", "00003"]


@pytest.mark.parametrize("scores,expected", [
    ([0.93], 0.88), ([0.9299], 0.87), ([0.9301], 0.88), ([float(np.float32(0.93))], 0.88), ([0.97, 0.99], 0.92),
    ([0.4], 0.5), ([0.54], 0.5), ([-1.0, 0.95], 0.5), ([1.0], 0.95), ([0.99999994], 0.95),
    # scores where floor((m - 0.05) * 100) alone lands one hundredth low (0.95 - 0.05 is 0.8999999999999999)
    ([0.95], 0.90), ([0.82], 0.77), ([float(np.float32(0.95))], 0.90), ([float(np.float32(0.9))], 0.85),
])
def test_3d_min_score_is_the_lowest_score_less_0_05_floored_to_two_places_and_clamped(scores, expected):
    assert tuned_min_score(scores) == pytest.approx(expected, abs=1e-12)


# ---- test 4: dedup, sightings, overlap, skipped labels ---------------------------------------------------------------------

def test_4_identical_crops_count_once_whatever_their_label_and_across_sets(tmp_path):
    first = [C(HELD[0], (20, 20), serial=900), C(HELD[0], (20, 20), serial=900), C(HELD[0], "absent", serial=901),
             C(HELD[1], "absent", serial=901), C(HELD[0], (60, 60), serial=902)]
    second = [C(HELD[0], (20, 20), serial=900), C(HELD[2], "absent", serial=903), C(HELD[0], "absent", serial=902)]
    dirs = [make_set(tmp_path, "first", first), make_set(tmp_path, "second", second)]
    corpus = load_corpus(dirs, tmp_path).unwrap()
    assert [(crop.set_index, crop.ident) for crop in corpus.crops] == [(0, "00000"), (0, "00002"), (0, "00004"), (1, "00001")]
    assert [s.duplicates for s in corpus.sets] == [2, 2]
    assert len(corpus.conflicts) == 1 and "second" in corpus.conflicts[0] and "00002" in corpus.conflicts[0]   # (60, 60) vs absent


def test_4b_two_labels_3_px_apart_on_one_map_key_are_one_sighting_and_4_px_apart_two(tmp_path):
    spec = [C(HELD[0], (20, 20)), C(HELD[0], (23, 17)),                                          # 3 apart on both axes: one sighting
            C(HELD[0], (20, 24)), C(HELD[0], (24, 20)),                                          # 4 apart from it, and from each other: two
            C(HELD[1], (20, 20)),                                                                # the same place on another map key: its own
            C(HELD[0], (22, 22)), C(HELD[0], "absent")]                                          # joins the first group; a free crop
    corpus = load_corpus([make_set(tmp_path, "base", spec)], tmp_path).unwrap()
    found = sightings([crop for crop in corpus.crops if crop.label is not None])
    assert [(s.map_key, s.label, len(s.crops)) for s in found] == [
        (map_key(HELD[0]), (20, 20), 3), (map_key(HELD[0]), (20, 24), 1), (map_key(HELD[0]), (24, 20), 1),
        (map_key(HELD[1]), (20, 20), 1)]


def test_4c_the_overlap_rate_counts_only_crops_with_the_dot_within_one_icon_side(tmp_path):
    side = ICON_SIDE
    spec = [C(HELD[0], (30, 30), char=(30 + side, 30 - side), reported=(30, 30)),         # at the edge: counts, found
            C(HELD[0], (60, 30), char=(60 - side, 30), reported=None),                    # counts, missed
            C(HELD[0], (90, 30), char=(90 + side + 1, 30)),                               # one pixel too far: not counted
            C(HELD[0], (120, 30), char=None),                                             # no dot position: not counted
            C(HELD[1], (30, 70), char=(31, 70))]                                          # counts, found
    set_dir = make_set(tmp_path, "base", spec)
    assert go(tmp_path, ["check", *set_args(set_dir)], spec, gate=Gate(1, 1, 1, 0, 1, 1000, min_free_map_keys=0)) == 0
    overlap = report_of(tmp_path)["overlap"]
    assert (overlap["count"], overlap["found"], overlap["measured"]) == (3, 2, False)     # fewer than 20: unmeasured
    assert overlap["rate"] == pytest.approx(2 / 3)


def test_4d_non_native_crops_and_null_labels_are_skipped_and_counted_in_the_report(tmp_path):
    spec = [C(HELD[0], (20, 20)), C(HELD[0], (50, 20), native=False), C(HELD[0], "absent", native=False),
            C(HELD[0], None), C(HELD[1], "absent", labelled=False, native=False)]            # non-native needs no label
    set_dir = make_set(tmp_path, "base", spec)
    assert go(tmp_path, ["check", *set_args(set_dir)], spec, gate=Gate(1, 1, 1, 0, 1, 1000, min_free_map_keys=0)) == 0
    report = report_of(tmp_path)
    assert report["counts"]["present"] == 1 and report["counts"]["free"] == 0
    assert report["sets"][0] | {"set": ""} == {"set": "", "rows": 5, "not_native": 3, "null_label": 1, "duplicates": 0,
                                               "present_heldout": 1, "present_tuning": 0, "free": 0}


def test_4e_held_out_counts_use_the_split_and_every_free_crop_is_scored(tmp_path):
    spec = [C(HELD[0], (20, 20)), C(TUNE[0], (20, 20)), C(TUNE[0], "absent", reported=(1, 1)), C(HELD[0], "absent")]
    set_dir = make_set(tmp_path, "base", spec)
    assert go(tmp_path, ["check", *set_args(set_dir)], spec, gate=Gate(1, 1, 1, 1, 1, 1)) == 1
    report = report_of(tmp_path)
    assert report["counts"]["present"] == 1 and report["counts"]["free"] == 2 and report["counts"]["false"] == 1


# ---- test 5: refusals and the looks file ------------------------------------------------------------------------------

def _refusal(tmp_path, capsys, argv):
    assert go(tmp_path, argv, passing_crops()) == 2
    captured = capsys.readouterr()
    assert "Traceback" not in captured.err and captured.out == ""
    assert not (tmp_path / "data/runes/spawn/eval").exists() and looks(tmp_path) == []
    return captured.err


def test_5_each_refusal_exits_2_names_the_path_and_leaves_nothing_behind(tmp_path, capsys):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    missing = tmp_path / "data" / "runes" / "spawn" / "nowhere"
    assert str(missing) in _refusal(tmp_path, capsys, ["check", *set_args(missing)])
    assert str(missing) in _refusal(tmp_path, capsys, ["tune", *set_args(set_dir, missing)])

    (set_dir / "labels.json").rename(set_dir / "labels.moved")
    assert str(set_dir / "labels.json") in _refusal(tmp_path, capsys, ["check", *set_args(set_dir)])
    (set_dir / "labels.moved").rename(set_dir / "labels.json")

    labels = json.loads((set_dir / "labels.json").read_text(encoding="utf-8"))
    (set_dir / "labels.json").write_text(json.dumps({**labels, "99999": [1, 1]}), encoding="utf-8")
    err = _refusal(tmp_path, capsys, ["check", *set_args(set_dir)])
    assert str(set_dir / "labels.json") in err and "99999" in err
    labels.pop("00003")
    (set_dir / "labels.json").write_text(json.dumps(labels), encoding="utf-8")
    err = _refusal(tmp_path, capsys, ["tune", *set_args(set_dir)])
    assert str(set_dir / "labels.json") in err and "00003" in err
    (set_dir / "labels.json").write_text('{"00000": "present"}', encoding="utf-8")
    assert "00000" in _refusal(tmp_path, capsys, ["check", *set_args(set_dir)])
    (set_dir / "labels.json").write_text("{not json", encoding="utf-8")
    assert str(set_dir / "labels.json") in _refusal(tmp_path, capsys, ["check", *set_args(set_dir)])


def test_5b_an_existing_out_and_a_missing_icon_and_a_crop_that_cannot_be_read_exit_2(tmp_path, capsys, monkeypatch):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    out = tmp_path / "taken"
    out.mkdir()
    assert str(out) in _refusal(tmp_path, capsys, ["check", *set_args(set_dir), "--out", str(out)])
    assert list(out.iterdir()) == []

    monkeypatch.setattr(spawn, "RUNE_ICON", tmp_path / "assets" / "rune" / "rune.png")      # the icon is not committed yet
    monkeypatch.setattr(spawn, "RUNE_MASK", tmp_path / "assets" / "rune" / "rune_mask.png")
    for command in ("check", "tune"):
        assert run([command, *set_args(set_dir)], repo_root=tmp_path, now=lambda: NOW, git_head=lambda: None) == 2
        assert str(tmp_path / "assets" / "rune" / "rune.png") in capsys.readouterr().err
    assert looks(tmp_path) == []

    (set_dir / "minimaps" / "00002.png").unlink()
    assert str(set_dir / "minimaps" / "00002.png") in _refusal(tmp_path, capsys, ["check", *set_args(set_dir)])


def test_5b2_a_short_row_in_index_csv_exits_2_naming_the_file_and_the_line(tmp_path, capsys):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    index = set_dir / "index.csv"
    lines = index.read_text(encoding="utf-8").splitlines()
    lines[3] = "00002,src/2.png,Map 1,8"                     # line 4 of the file: the header is line 1
    index.write_text("\n".join(lines) + "\n", encoding="utf-8")
    for command in ("check", "tune"):
        err = _refusal(tmp_path, capsys, [command, *set_args(set_dir)])
        assert str(index) in err and "line 4" in err and "fewer fields" in err


def test_5c_a_locator_failure_on_a_crop_exits_2_naming_the_crop(tmp_path, capsys):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    kit = kit_for(crops)
    kit.locator.locate = lambda frame: Failure("bad frame: too small")                       # type: ignore[method-assign]
    assert go(tmp_path, ["check", *set_args(set_dir)], crops, kit=kit) == 2
    err = capsys.readouterr().err
    assert "bad frame: too small" in err and str(set_dir / "minimaps" / "00000.png") in err
    assert looks(tmp_path) == []                                                              # no result, so no look


def test_5d_check_appends_one_looks_line_per_run_and_the_report_counts_them(tmp_path):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    for i in range(3):
        assert go(tmp_path, ["check", *set_args(set_dir), "--out", str(tmp_path / f"out{i}")], crops) == 0
        assert json.loads((tmp_path / f"out{i}" / "report.json").read_text(encoding="utf-8"))["looks"] == i + 1
    found = looks(tmp_path)
    assert len(found) == 3
    assert found[0] == {"stamp": STAMP, "git_head": "abc123", "min_score": 0.9, "result": "PASS",
                        "counts": {"present": 10, "sightings": 10, "map_keys": 2, "found": 10, "free": 20, "false": 0}}
    assert "looks so far: 3" in (tmp_path / "out2" / "summary.txt").read_text(encoding="utf-8")


def test_5e_the_default_out_is_eval_stamp_and_a_second_run_in_the_same_second_refuses(tmp_path, capsys):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops) == 0
    assert sorted(p.name for p in (tmp_path / "data/runes/spawn/eval" / STAMP).iterdir()) == ["report.json", "summary.txt"]
    capsys.readouterr()
    assert go(tmp_path, ["check", *set_args(set_dir)], crops) == 2
    assert STAMP in capsys.readouterr().err
    assert len(looks(tmp_path)) == 1                                                          # the refusal came before the held-out look


# ---- the report's other parts ---------------------------------------------------------------------------------------------

def test_7_the_report_has_the_per_set_per_map_per_sighting_counts_top_free_scores_and_the_mean_locate_time(tmp_path):
    held = passing_crops()
    for i, crop in enumerate(held[10:]):
        crop.top = 0.30 + i / 100                                    # the probe's strongest rune-free score
    extra = [C(HELD[0], (200, 20), reported=(200, 20)), C(HELD[2], "absent", top=0.99)]
    dirs = [make_set(tmp_path, "base", held), make_set(tmp_path, "busy", extra)]
    assert go(tmp_path, ["check", *set_args(*dirs)], held, extra) == 0
    report = report_of(tmp_path)
    assert [(s["set"], s["present_heldout"], s["free"]) for s in report["sets"]] == [(str(dirs[0]), 10, 20), (str(dirs[1]), 1, 1)]
    assert report["maps"][map_key(HELD[0])] == {"present_heldout": 6, "present_tuning": 0, "free": 10}
    assert report["maps"][map_key(HELD[2])] == {"present_heldout": 0, "present_tuning": 0, "free": 1}
    assert [(s["map_key"], s["label"], s["crops"], s["found"]) for s in report["sightings"]][:2] == [
        (map_key(HELD[0]), [14, 20], 1, 1), (map_key(HELD[1]), [14, 20], 1, 1)]
    top = report["top_free_scores"]
    assert len(top) == 10 and [t["score"] for t in top] == sorted((t["score"] for t in top), reverse=True)
    assert (top[0]["set"], top[0]["id"], top[0]["score"]) == (str(dirs[1]), "00001", 0.99)
    assert report["locate_calls"] == 32 and report["locate_ms_mean"] >= 0
    summary = (tmp_path / "data/runes/spawn/eval" / STAMP / "summary.txt").read_text(encoding="utf-8")
    for needle in ("overlap", "per set", "per map key", "sightings", "ten highest rune-free scores", "mean locate time"):
        assert needle in summary, needle


def test_7b_gate_defaults_and_the_shipped_min_score_are_in_the_report(tmp_path):
    crops = passing_crops()
    set_dir = make_set(tmp_path, "base", crops)
    assert go(tmp_path, ["check", *set_args(set_dir)], crops, gate=GATE) == 1                 # far below the plan's counts
    report = report_of(tmp_path)
    assert report["result"] == "INSUFFICIENT" and report["min_score"] == 0.9 and report["gate"]["min_free"] == 1000
    assert len(report["missing"]) == 4


# ---- the real locator on a synthetic icon ----------------------------------------------------------------------------------

def _icon() -> tuple[np.ndarray, np.ndarray]:
    """13 x 11 BGR icon: red left half, blue right half, a green ramp, so swapping red and blue changes its grey picture."""
    icon = np.zeros((11, 13, 3), dtype=np.uint8)
    icon[:, :6] = (30, 30, 230)
    icon[:, 7:] = (230, 30, 30)
    icon[:, :, 1] = np.linspace(20, 220, 13, dtype=np.uint8)[None, :]
    icon[2:5, 4:9] = (200, 220, 20)
    mask = np.zeros((11, 13), dtype=np.uint8)
    cv2.ellipse(mask, (6, 5), (6, 5), 0, 0, 360, 255, -1)
    return icon, mask


def _minimap(seed: int, at: tuple[int, int] | None) -> np.ndarray:
    image = np.random.default_rng(seed).integers(0, 256, size=(60, 90, 3), dtype=np.uint8)
    if at is not None:
        icon, mask = _icon()
        region = image[at[1]:at[1] + 11, at[0]:at[0] + 13]
        region[mask > 0] = icon[mask > 0]
    return image


def test_6_the_real_locator_finds_the_icon_through_the_sets_and_the_colour_order_is_right(tmp_path, monkeypatch, capsys):
    icon, mask = _icon()
    assert cv2.imwrite(str(tmp_path / "rune.png"), icon) and cv2.imwrite(str(tmp_path / "rune_mask.png"), mask)
    monkeypatch.setattr(spawn, "RUNE_ICON", tmp_path / "rune.png")
    monkeypatch.setattr(spawn, "RUNE_MASK", tmp_path / "rune_mask.png")
    monkeypatch.setattr(spawn, "ICON_RGB", None, raising=False)  # a made-up icon: shape only
    set_dir = tmp_path / "data" / "runes" / "spawn" / "real"
    (set_dir / "minimaps").mkdir(parents=True)
    spots = [(5, 5), (40, 30), (70, 45), (20, 40), (60, 10), (30, 20)]
    names = HELD[:3] * 2
    rows, labels = [], {}
    for i in range(12):
        present = i < 6
        image = _minimap(i, spots[i] if present else None)                                  # BGR, as `sheets` writes it
        assert cv2.imwrite(str(set_dir / "minimaps" / f"{i:05d}.png"), image)
        rows.append(f"{i:05d},src/{i}.png,{names[i % 6]},90,60,90,60,true,1,1")
        labels[f"{i:05d}"] = [spots[i][0] + 6, spots[i][1] + 5] if present else "absent"   # the centre: (left + w // 2, top + h // 2)
    (set_dir / "index.csv").write_text(",".join(INDEX_HEADER) + "\n" + "\n".join(rows) + "\n", encoding="utf-8")
    (set_dir / "labels.json").write_text(json.dumps(labels), encoding="utf-8")

    gate = Gate(6, 2, 2, 6, 100, 1000)
    assert run(["check", *set_args(set_dir)], repo_root=tmp_path, gate=gate, now=lambda: NOW, git_head=lambda: None) == 0
    report = report_of(tmp_path)
    assert report["counts"]["found"] == 6 and report["counts"]["false"] == 0
    assert all(item["score"] < 0.9 for item in report["top_free_scores"]) and report["top_free_scores"]
    capsys.readouterr()

    tuning = tmp_path / "data" / "runes" / "spawn" / "tuning"
    (tuning / "minimaps").mkdir(parents=True)
    assert cv2.imwrite(str(tuning / "minimaps" / "00000.png"), _minimap(50, (33, 12)))
    (tuning / "index.csv").write_text(",".join(INDEX_HEADER) + f"\n00000,src/0.png,{TUNE[0]},90,60,90,60,true,1,1\n", encoding="utf-8")
    (tuning / "labels.json").write_text(json.dumps({"00000": [39, 17]}), encoding="utf-8")
    assert run(["tune", *set_args(tuning)], repo_root=tmp_path) == 0
    assert capsys.readouterr().out.startswith("MIN_SCORE 0.95 (from 1 tuning rune-present crops)")   # a perfect paste scores 1.0


# ---- the command line -----------------------------------------------------------------------------------------------------

def test_8_a_bad_command_line_exits_2_without_a_traceback(tmp_path, capsys):
    for argv in ([], ["check"], ["tune"], ["frobnicate", "--set", "x"], ["check", "--set"]):
        assert run(argv, repo_root=tmp_path) == 2
    assert "Traceback" not in capsys.readouterr().err


def test_8b_the_default_git_head_is_a_string_or_none(tmp_path):
    head = eval_spawn.repo_git_head(tmp_path)                                                       # not a repo: None, never a raise
    assert head is None or isinstance(head, str)
