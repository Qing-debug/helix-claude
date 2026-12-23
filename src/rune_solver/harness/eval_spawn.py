"""Spawn locator evaluation (plan task C13, "Sets", `tune` and `check`): how well `RuneLocator` finds the rune icon.

    python -m src.rune_solver.harness.eval_spawn tune  --set DIR [--set DIR ...]
    python -m src.rune_solver.harness.eval_spawn check --set DIR [--set DIR ...] [--out DIR]

Run from the repo root; a relative path is taken from it. Neither command sends a key. A `--set` is a spawn set in C12's
layout (`rune_icon sheets`): `index.csv`, `minimaps/NNNNN.png` (BGR crops) and `labels.json`, the file Hong checks
(`{id: [x, y] | "absent" | null}`; `[x, y]` is the rune's centre, the position `RuneLocator.locate` reports).

Sets. A crop counts only if its `native` column is true and its label is not `null`; `[x, y]` is rune-present and
`"absent"` is rune-free. Crops are taken in `--set` order, each set in id order. Crops with identical pixels (sha256 of
the shape and the bytes of the array) count once, rune-present and rune-free alike and across sets, so a recording of a
still map cannot inflate a count; the first one read is kept, and two that carry different labels are listed in the
report (`duplicates_conflicting`) and not refused. A *sighting* is one rune position on one map key: the rune-present
crops of a map key, in order, join the first group whose first label is within 3 px on both axes, else start a group.
*Map key* is the crop's `map` without a trailing ` x <n> - <language>` or `_YYYY-MM-DD`; a map key is on the `tuning`
side if the first byte of `sha1(map key)` is even, else `heldout`. Rune-free crops are never used to choose anything,
so `check` scores all of them.

`tune`: for each tuning rune-present crop, the score at the label: the best score among the matches whose centre is
within 2 px of the label on both axes, from a locator with the same icon and mask at a low threshold (`PROBE_MIN_SCORE`,
up to `PROBE_MATCHES` matches, so the scrubbing around a stronger match does not hide a weaker one far from it). A crop
with no such match counts as -1, which puts the value at the 0.5 floor and says so. `MIN_SCORE = floor((lowest - 0.05) *
100) / 100`, kept within [0.5, 0.99]. It prints the value, the number of crops, the five lowest scores with ids and
the crops with no match. It writes no file: put the value into `spawn.py` and the printed summary into the commit body.

`check`: runs the shipped locator (`RuneLocator.from_files()` with `spawn.RUNE_ICON`, `spawn.RUNE_MASK` and the shipped
`MIN_SCORE`) on the held-out rune-present crops and on every rune-free crop. Held-out rune-present: *found* is `locate`
within 2 px of the label on both axes; *wrong* is a position more than 3 px away in a straight line; *near* is one
that is neither (not found, not more than 3 px away); *none* is no position. All three kinds of miss are misses and are
listed. Rune-free: *false* is any position. The result is PASS when the held-out rune-present crops number at least
`GATE.min_present` from at least `min_sightings` sightings on at least `min_map_keys` map keys, found is at least
`found_percent`, rune-free crops number at least `min_free` on at least `min_free_map_keys` map keys (3: a floor added
in review, the plan's text has none) and false is at most `false_per_mille` per mille (the plan's 100 / 20 / 3 / 1,000,
99% and 0.1%, specC:L63); any count below its floor is INSUFFICIENT whatever the rates, with
what is missing; otherwise FAIL. The report also gives the overlap rate (found on the crops where the character's dot is
within the icon's longer side of the rune, an input to DC4; unmeasured below 20 such crops), the counts per set, per
map key and per sighting, the ten highest rune-free scores with ids (from the low-threshold locator, so the nearest
misses show), the mean `locate` time and how many looks at the held-out crops there have been.

Every `check` that scores the crops appends one line to `<repo>/data/runes/spawn/heldout_looks.jsonl`:
`{"stamp", "git_head", "min_score", "result", "counts"}` (`counts`: the held-out `present`, `sightings`, `map_keys`,
`found`, and the `free` and `false` counts). A change to the method or to `MIN_SCORE` after a look is a new look; the
report says how many looks there have been. Output goes to `<repo>/data/runes/spawn/eval/<UTC stamp>/` (or `--out`),
`report.json` and `summary.txt`; an existing `--out` is refused before anything is scored. `tune` appends nothing.

Exit codes: 0 PASS (`check`) or done (`tune`); 1 FAIL or INSUFFICIENT; 2 could not run (a missing set, no `labels.json`,
a label for an id that is not in `index.csv`, a native crop with no label, an unreadable or malformed file, a missing
icon, a crop the locator rejects, an existing `--out`, a command line argparse refuses). The message names the path and
goes to stderr; a traceback is a bug.
"""

import argparse
import csv
import hashlib
import io
import json
import math
import re
import subprocess
import sys
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal, Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver import spawn
from src.rune_solver.spawn import RuneLocator, RuneMatch

Label = tuple[int, int] | Literal["absent"] | None
Kind = Literal["found", "near", "wrong", "none"]

INDEX_NAME = "index.csv"            # C12's set layout (`rune_icon.INDEX_COLUMNS`); the columns used here
LABELS_NAME = "labels.json"
MINIMAPS_NAME = "minimaps"
LOOKS_NAME = "heldout_looks.jsonl"
INDEX_COLUMNS = ("id", "map", "native", "char_x", "char_y")

FOUND_PX = 2            # `locate` within this on both axes of the label is found
WRONG_PX = 3            # more than this in a straight line is wrong
SIGHTING_PX = 3         # a label within this on both axes of a group's first label joins the group
TUNE_MARGIN = 0.05
TUNE_LOW, TUNE_HIGH = 0.5, 0.99
UNMATCHED = -1.0        # a tuning crop with no match near its label
PROBE_MIN_SCORE = 0.1   # the low-threshold locator: every match above this, strongest first
PROBE_MATCHES = 64
OVERLAP_MIN = 20        # fewer overlap crops than this: the rate is reported as unmeasured
LOWEST_SHOWN = 5
TOP_FREE_SHOWN = 10

_DATED = re.compile(r"_\d{4}-\d{2}-\d{2}$")
_LANGUAGE = re.compile(r" x \d+ - [^/\\]+$")


@dataclass(frozen=True)
class Gate:
    min_present: int        # distinct held-out rune-present crops
    min_sightings: int      # held-out sightings
    min_map_keys: int       # map keys with a held-out rune-present crop
    min_free: int           # distinct rune-free crops
    found_percent: int      # found / present at least this, in percent
    false_per_mille: int    # false / free at most this, in per mille
    min_free_map_keys: int = 3  # distinct map keys with a rune-free crop (a floor added in review; the plan's text has none)


GATE = Gate(min_present=100, min_sightings=20, min_map_keys=3, min_free=1000, found_percent=99, false_per_mille=1)


class Locator(Protocol):
    def locate(self, minimap_rgb: np.ndarray) -> Result[tuple[int, int] | None, str]: ...
    def locate_all(self, minimap_rgb: np.ndarray) -> Result[tuple[RuneMatch, ...], str]: ...


@dataclass(frozen=True)
class Kit:
    locator: Locator        # the shipped one: decides found and false
    probe: Locator          # the same icon at a low threshold: the scores
    icon_side: int          # the icon's longer side, px
    min_score: float        # the shipped threshold, for the report


@dataclass(frozen=True)
class Crop:
    set_index: int
    ident: str
    map_key: str
    label: tuple[int, int] | None   # None: rune-free
    char: tuple[int, int] | None    # where the character's dot is, from index.csv
    path: Path

    @property
    def present(self) -> bool:
        return self.label is not None

    @property
    def split(self) -> str:
        return split_of(self.map_key)


@dataclass
class SetStats:
    name: str                       # the `--set` argument as given
    rows: int = 0
    not_native: int = 0
    null_label: int = 0
    duplicates: int = 0


@dataclass(frozen=True)
class Corpus:
    crops: tuple[Crop, ...]         # distinct, native, labelled; `--set` order, then id order
    sets: tuple[SetStats, ...]
    conflicts: tuple[str, ...]


@dataclass
class Sighting:
    map_key: str
    label: tuple[int, int]          # the first label of the group
    crops: list[Crop]


# ---- the split and the sightings -----------------------------------------------------------------------------------------

def map_key(name: str) -> str:
    """`name` without a trailing `_YYYY-MM-DD` and without a trailing ` x <n> - <language>`."""
    return _LANGUAGE.sub("", _DATED.sub("", name))


def split_of(key: str) -> str:
    return "tuning" if hashlib.sha1(key.encode("utf-8")).digest()[0] % 2 == 0 else "heldout"


def sightings(crops: Iterable[Crop]) -> list[Sighting]:
    """The rune-present crops grouped by map key and position, in the order the groups started."""
    groups: list[Sighting] = []
    by_key: dict[str, list[Sighting]] = {}
    for crop in crops:
        if crop.label is None:
            continue
        for group in by_key.setdefault(crop.map_key, []):
            if abs(crop.label[0] - group.label[0]) <= SIGHTING_PX and abs(crop.label[1] - group.label[1]) <= SIGHTING_PX:
                group.crops.append(crop)
                break
        else:
            group = Sighting(crop.map_key, crop.label, [crop])
            groups.append(group)
            by_key[crop.map_key].append(group)
    return groups


# ---- reading the sets ----------------------------------------------------------------------------------------------------

def _read_bgr(path: Path) -> Result[np.ndarray, str]:
    """Through numpy, so a folder name in another script cannot defeat `cv2.imread`."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except (OSError, cv2.error):
        image = None
    if image is None:
        return Failure(f"cannot read the minimap {path}")
    return Success(image)


def _read_labels(path: Path) -> Result[dict[str, Label], str]:
    if not path.is_file():
        return Failure(f"{path} not found; a set needs the labels.json Hong checked")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # UnicodeDecodeError is a ValueError
        return Failure(f"cannot read {path}: {error}")
    if not isinstance(data, dict):
        return Failure(f"{path}: expected an object of id: label")
    labels: dict[str, Label] = {}
    for ident, value in data.items():
        if value is None or value == "absent":
            labels[ident] = value
        elif (isinstance(value, list) and len(value) == 2
              and all(isinstance(v, int) and not isinstance(v, bool) for v in value)):
            labels[ident] = (value[0], value[1])
        else:
            return Failure(f'{path}: the label of {ident} must be [x, y], "absent" or null, got {json.dumps(value)}')
    return Success(labels)


@dataclass(frozen=True)
class _Row:
    ident: str
    map: str
    native: bool
    char: tuple[int, int] | None


def _read_index(path: Path) -> Result[list[_Row], str]:
    if not path.is_file():
        return Failure(f"{path} not found; a set is written by `rune_icon sheets`")
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            missing = [column for column in INDEX_COLUMNS if column not in (reader.fieldnames or ())]
            if missing:
                return Failure(f"{path}: missing columns {missing}")
            rows = []
            for row in reader:
                if None in row.values():    # DictReader fills the columns a short line lacks with None
                    return Failure(f"{path}: line {reader.line_num} has fewer fields than the header")
                native = row["native"].strip().lower()
                if native not in ("true", "false"):
                    return Failure(f"{path}: native of {row['id']} must be true or false, got {row['native']!r}")
                try:
                    char = (int(row["char_x"]), int(row["char_y"])) if row["char_x"].strip() and row["char_y"].strip() else None
                except ValueError:
                    return Failure(f"{path}: the character position of {row['id']} is not a pair of integers")
                rows.append(_Row(row["id"], row["map"], native == "true", char))
            return Success(rows)
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        return Failure(f"cannot read {path}: {error}")


def _pixel_hash(image: np.ndarray) -> str:
    digest = hashlib.sha256()
    digest.update(repr(image.shape).encode("ascii"))
    digest.update(image.tobytes())
    return digest.hexdigest()


def _label_text(label: Label) -> str:
    return json.dumps(list(label) if isinstance(label, tuple) else label)


def load_corpus(set_dirs: Sequence[Path], repo_root: Path) -> Result[Corpus, str]:
    """The distinct, native, labelled crops of the sets, or a Failure naming what cannot be used."""
    seen: dict[str, tuple[int, str, Label]] = {}
    crops: list[Crop] = []
    stats: list[SetStats] = []
    conflicts: list[str] = []
    for index, given in enumerate(set_dirs):
        set_dir = given if given.is_absolute() else repo_root / given
        if not set_dir.is_dir():
            return Failure(f"set folder not found: {set_dir}")
        rows = _read_index(set_dir / INDEX_NAME)
        if not is_successful(rows):
            return Failure(rows.failure())
        labels = _read_labels(set_dir / LABELS_NAME)
        if not is_successful(labels):
            return Failure(labels.failure())
        known = {row.ident for row in rows.unwrap()}
        for ident in sorted(labels.unwrap()):
            if ident not in known:
                return Failure(f"{set_dir / LABELS_NAME}: the label id {ident} is not in {set_dir / INDEX_NAME}")
        stat = SetStats(str(given))
        stats.append(stat)
        for row in sorted(rows.unwrap(), key=lambda row: row.ident):
            stat.rows += 1
            if not row.native:
                stat.not_native += 1
                continue
            if row.ident not in labels.unwrap():
                return Failure(f"{set_dir / LABELS_NAME}: no label for the native crop {row.ident} "
                               f"(a row of {set_dir / INDEX_NAME})")
            label = labels.unwrap()[row.ident]
            if label is None:
                stat.null_label += 1
                continue
            path = set_dir / MINIMAPS_NAME / f"{row.ident}.png"
            image = _read_bgr(path)
            if not is_successful(image):
                return Failure(image.failure())
            digest = _pixel_hash(image.unwrap())
            if digest in seen:
                stat.duplicates += 1
                first_index, first_ident, first_label = seen[digest]
                if first_label != label:
                    conflicts.append(f"{given} {row.ident} has the same pixels as {set_dirs[first_index]} {first_ident} "
                                     f"but a different label ({_label_text(label)} and {_label_text(first_label)})")
                continue
            seen[digest] = (index, row.ident, label)
            crops.append(Crop(index, row.ident, map_key(row.map), None if label == "absent" else label, row.char, path))
    return Success(Corpus(tuple(crops), tuple(stats), tuple(conflicts)))


# ---- the locators --------------------------------------------------------------------------------------------------------

def load_kit() -> Result[Kit, str]:
    """The shipped locator from `spawn.RUNE_ICON` and `RUNE_MASK`, and the low-threshold one on the same icon."""
    shipped = RuneLocator.from_files(spawn.RUNE_ICON, spawn.RUNE_MASK, colour=spawn.ICON_RGB)
    if not is_successful(shipped):
        return Failure(shipped.failure())
    icon_bgr = cv2.imread(str(spawn.RUNE_ICON), cv2.IMREAD_COLOR)   # the arrays `from_files` just used, for the probe
    mask = cv2.imread(str(spawn.RUNE_MASK), cv2.IMREAD_GRAYSCALE)
    if icon_bgr is None or mask is None:
        return Failure(f"cannot read the icon {spawn.RUNE_ICON} or the mask {spawn.RUNE_MASK}")
    icon = cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2GRAY)
    try:
        probe = RuneLocator(icon, mask, min_score=PROBE_MIN_SCORE, max_matches=PROBE_MATCHES)  # shape only: the scores
    except ValueError as error:
        return Failure(str(error))
    return Success(Kit(shipped.unwrap(), probe, int(max(icon.shape)), spawn.MIN_SCORE))


def _frame(crop: Crop) -> Result[np.ndarray, str]:
    """The crop as the locator's input: the sets hold BGR, the shared minimap frame is RGB."""
    image = _read_bgr(crop.path)
    if not is_successful(image):
        return Failure(image.failure())
    return Success(cv2.cvtColor(image.unwrap(), cv2.COLOR_BGR2RGB))


def _close(a: tuple[int, int], b: tuple[int, int]) -> bool:
    return abs(a[0] - b[0]) <= FOUND_PX and abs(a[1] - b[1]) <= FOUND_PX


def _kind(label: tuple[int, int], reported: tuple[int, int] | None) -> Kind:
    if reported is None:
        return "none"
    if _close(label, reported):
        return "found"
    dx, dy = reported[0] - label[0], reported[1] - label[1]
    return "wrong" if dx * dx + dy * dy > WRONG_PX * WRONG_PX else "near"


# ---- tune ----------------------------------------------------------------------------------------------------------------

def tuned_min_score(scores: Sequence[float]) -> float:
    """`floor((lowest - 0.05) * 100) / 100` within [0.5, 0.99]. The product is rounded to 3 places before the floor: a
    float32 score such as 0.93 comes back from OpenCV as 0.92999999 or 0.93000001, and that must not move the value."""
    raw = math.floor(round((min(scores) - TUNE_MARGIN) * 100, 3)) / 100
    return min(TUNE_HIGH, max(TUNE_LOW, raw))


def _tune(corpus: Corpus, kit: Kit) -> Result[str, str]:
    tuning = [crop for crop in corpus.crops if crop.present and crop.split == "tuning"]
    if not tuning:
        held = sum(1 for crop in corpus.crops if crop.present)
        return Failure(f"no tuning rune-present crop in the sets ({held} rune-present crops, all on the held-out side "
                       "of the split): tune has nothing to choose a value from")
    scored: list[tuple[float, Crop]] = []
    for crop in tuning:
        frame = _frame(crop)
        if not is_successful(frame):
            return Failure(frame.failure())
        matches = kit.probe.locate_all(frame.unwrap())
        if not is_successful(matches):
            return Failure(f"{crop.path}: {matches.failure()}")
        assert crop.label is not None
        near = [match.score for match in matches.unwrap() if _close(match.pos, crop.label)]
        scored.append((max(near) if near else UNMATCHED, crop))
    scored.sort(key=lambda item: (item[0], item[1].set_index, item[1].ident))
    lowest = scored[0][0]
    value = tuned_min_score([score for score, _ in scored])
    names = [stat.name for stat in corpus.sets]
    rule = (f"a crop with no match counts as {UNMATCHED}, so the value is the floor" if lowest == UNMATCHED
            else f"floor(({lowest:.4f} - {TUNE_MARGIN}) * 100) / 100")
    lines = [f"MIN_SCORE {value} (from {len(scored)} tuning rune-present crops)",
             f"= {rule}, kept within [{TUNE_LOW}, {TUNE_HIGH}]",
             "the five lowest scores (id, set, score):"]
    lines += [f"  {crop.ident} {names[crop.set_index]} {'no match' if score == UNMATCHED else f'{score:.4f}'}"
              for score, crop in scored[:LOWEST_SHOWN]]
    unmatched = [crop for score, crop in scored if score == UNMATCHED]
    if unmatched:
        lines.append(f"no match within {FOUND_PX} px of the label, at any score ({len(unmatched)}; counted as {UNMATCHED}, "
                     "so the value is the floor): " + ", ".join(f"{names[crop.set_index]} {crop.ident}" for crop in unmatched))
    lines.append("tune writes no file: set MIN_SCORE in src/rune_solver/spawn.py by hand and put this summary in the commit body")
    return Success("\n".join(lines) + "\n")


# ---- check ---------------------------------------------------------------------------------------------------------------

def verdict(present: int, sightings_: int, map_keys: int, found: int, free: int, free_map_keys: int, false: int,
            gate: Gate) -> tuple[str, list[str]]:
    """PASS, FAIL or INSUFFICIENT, and what is missing for INSUFFICIENT. Integer arithmetic: the rates sit on boundaries."""
    missing = [f"{what}: {have} of {need}" for what, have, need in (
        ("rune-present crops", present, gate.min_present), ("sightings", sightings_, gate.min_sightings),
        ("map keys", map_keys, gate.min_map_keys), ("rune-free crops", free, gate.min_free),
        ("rune-free map keys", free_map_keys, gate.min_free_map_keys)) if have < need]
    if missing:
        return "INSUFFICIENT", missing
    if found * 100 >= gate.found_percent * present and false * 1000 <= gate.false_per_mille * free:
        return "PASS", []
    return "FAIL", []


@dataclass
class _Scored:
    kinds: dict[tuple[int, str], Kind]
    reported: dict[tuple[int, str], tuple[int, int] | None]
    top_free: list[tuple[float, Crop]]
    locate_seconds: float
    locate_calls: int


def _score(held: Sequence[Crop], free: Sequence[Crop], kit: Kit) -> Result[_Scored, str]:
    scored = _Scored({}, {}, [], 0.0, 0)
    for crop in [*held, *free]:
        frame = _frame(crop)
        if not is_successful(frame):
            return Failure(frame.failure())
        started = time.perf_counter()
        located = kit.locator.locate(frame.unwrap())
        scored.locate_seconds += time.perf_counter() - started
        scored.locate_calls += 1
        if not is_successful(located):
            return Failure(f"{crop.path}: {located.failure()}")
        key = (crop.set_index, crop.ident)
        scored.reported[key] = located.unwrap()
        if crop.label is not None:
            scored.kinds[key] = _kind(crop.label, located.unwrap())
        else:
            top = kit.probe.locate_all(frame.unwrap())
            if not is_successful(top):
                return Failure(f"{crop.path}: {top.failure()}")
            if top.unwrap():
                scored.top_free.append((top.unwrap()[0].score, crop))
    return Success(scored)


def _rate(part: int, whole: int) -> float | None:
    return None if whole == 0 else part / whole


def _pair(position: tuple[int, int] | None) -> list[int] | None:
    return None if position is None else [position[0], position[1]]


def _check_report(corpus: Corpus, kit: Kit, gate: Gate, scored: _Scored, held: Sequence[Crop], free: Sequence[Crop],
                  stamp: str, head: str | None) -> dict:
    names = [stat.name for stat in corpus.sets]
    keyed = {crop: (crop.set_index, crop.ident) for crop in corpus.crops}
    kinds = [scored.kinds[keyed[crop]] for crop in held]
    found_count = kinds.count("found")
    found_sightings = sightings(held)
    false_crops = [crop for crop in free if scored.reported[keyed[crop]] is not None]
    free_keys = len({crop.map_key for crop in free})
    outcome, missing = verdict(len(held), len(found_sightings), len({crop.map_key for crop in held}), found_count,
                               len(free), free_keys, len(false_crops), gate)
    overlap = [crop for crop in held if crop.char is not None and crop.label is not None
               and max(abs(crop.char[0] - crop.label[0]), abs(crop.char[1] - crop.label[1])) <= kit.icon_side]
    overlap_found = sum(scored.kinds[keyed[crop]] == "found" for crop in overlap)
    top_free = sorted(scored.top_free, key=lambda item: (-item[0], item[1].set_index, item[1].ident))[:TOP_FREE_SHOWN]
    keys = sorted({crop.map_key for crop in corpus.crops})
    return {
        "tool": "eval_spawn check", "stamp": stamp, "git_head": head, "min_score": kit.min_score, "result": outcome,
        "missing": missing, "gate": asdict(gate),
        "counts": {"present": len(held), "sightings": len(found_sightings), "map_keys": len({crop.map_key for crop in held}),
                   "found": found_count, "wrong": kinds.count("wrong"), "near": kinds.count("near"),
                   "none": kinds.count("none"), "free": len(free), "free_map_keys": free_keys, "false": len(false_crops)},
        "rates": {"found": _rate(found_count, len(held)), "false": _rate(len(false_crops), len(free))},
        "overlap": {"count": len(overlap), "found": overlap_found, "rate": _rate(overlap_found, len(overlap)),
                    "measured": len(overlap) >= OVERLAP_MIN},
        "sets": [{"set": names[i], "rows": stat.rows, "not_native": stat.not_native, "null_label": stat.null_label,
                  "duplicates": stat.duplicates,
                  "present_heldout": sum(c.set_index == i and c.present and c.split == "heldout" for c in corpus.crops),
                  "present_tuning": sum(c.set_index == i and c.present and c.split == "tuning" for c in corpus.crops),
                  "free": sum(c.set_index == i and not c.present for c in corpus.crops)}
                 for i, stat in enumerate(corpus.sets)],
        "maps": {key: {"present_heldout": sum(c.map_key == key and c.present and c.split == "heldout" for c in corpus.crops),
                       "present_tuning": sum(c.map_key == key and c.present and c.split == "tuning" for c in corpus.crops),
                       "free": sum(c.map_key == key and not c.present for c in corpus.crops)} for key in keys},
        "sightings": [{"map_key": group.map_key, "label": _pair(group.label), "crops": len(group.crops),
                       "found": sum(scored.kinds[keyed[crop]] == "found" for crop in group.crops)}
                      for group in found_sightings],
        "misses": [{"set": names[crop.set_index], "id": crop.ident, "map_key": crop.map_key, "label": _pair(crop.label),
                    "reported": _pair(scored.reported[keyed[crop]]), "kind": scored.kinds[keyed[crop]]}
                   for crop in held if scored.kinds[keyed[crop]] != "found"],
        "false_crops": [{"set": names[crop.set_index], "id": crop.ident, "map_key": crop.map_key,
                         "reported": _pair(scored.reported[keyed[crop]])} for crop in false_crops],
        "top_free_scores": [{"set": names[crop.set_index], "id": crop.ident, "score": round(score, 4)}
                            for score, crop in top_free],
        "locate_calls": scored.locate_calls,
        "locate_ms_mean": round(1000 * scored.locate_seconds / scored.locate_calls, 3) if scored.locate_calls else None,
        "duplicates_conflicting": list(corpus.conflicts),
        "looks": 0,
    }


def _percent(rate: float | None) -> str:
    return "n/a" if rate is None else f"{100 * rate:.2f}%"


def _check_summary(report: dict) -> str:
    counts, overlap, gate = report["counts"], report["overlap"], report["gate"]
    head = f"check: {report['result']}"
    if report["missing"]:
        head += " (missing: " + "; ".join(report["missing"]) + ")"
    lines = [
        head,
        f"min_score {report['min_score']} (the shipped value); git {report['git_head']}; stamp {report['stamp']}",
        f"held-out looks so far: {report['looks']} (this one included); a change to the method or MIN_SCORE after a look "
        "is a new look",
        f"held-out rune-present: {counts['present']} distinct crops, {counts['sightings']} sightings, {counts['map_keys']} map "
        f"keys; found {counts['found']} ({_percent(report['rates']['found'])}), wrong {counts['wrong']}, near {counts['near']}, "
        f"none {counts['none']}",
        f"rune-free: {counts['free']} distinct crops on {counts['free_map_keys']} map keys; false {counts['false']} "
        f"({_percent(report['rates']['false'])})",
        f"gate: at least {gate['min_present']} present from {gate['min_sightings']} sightings on {gate['min_map_keys']} map "
        f"keys, found at least {gate['found_percent']}%; at least {gate['min_free']} rune-free on {gate['min_free_map_keys']} "
        f"map keys, false at most {gate['false_per_mille']} per mille",
        f"overlap (the character's dot within the icon's longer side of the rune; an input to DC4): found "
        f"{overlap['found']} of {overlap['count']} ({_percent(overlap['rate'])})"
        + ("" if overlap["measured"] else f"; unmeasured, fewer than {OVERLAP_MIN} crops"),
        "per set (rows, not native, null label, duplicates, held-out present, tuning present, rune-free):",
        *[f"  {s['set']}: {s['rows']}, {s['not_native']}, {s['null_label']}, {s['duplicates']}, {s['present_heldout']}, "
          f"{s['present_tuning']}, {s['free']}" for s in report["sets"]],
        "per map key (held-out present, tuning present, rune-free):",
        *[f"  {key}: {m['present_heldout']}, {m['present_tuning']}, {m['free']}" for key, m in report["maps"].items()],
        "per sighting (map key, label, crops, found):",
        *[f"  {s['map_key']} {tuple(s['label'])}: {s['crops']}, {s['found']}" for s in report["sightings"]],
        f"misses ({len(report['misses'])}):",
        *[f"  {m['set']} {m['id']} {m['kind']}: label {tuple(m['label'])}, reported "
          f"{'nothing' if m['reported'] is None else tuple(m['reported'])}" for m in report["misses"]],
        f"false crops ({len(report['false_crops'])}):",
        *[f"  {f['set']} {f['id']}: reported {tuple(f['reported'])}" for f in report["false_crops"]],
        f"the ten highest rune-free scores (set, id, score; the shipped threshold is {report['min_score']}):",
        *[f"  {t['set']} {t['id']} {t['score']}" for t in report["top_free_scores"]],
        f"mean locate time: {report['locate_ms_mean']} ms over {report['locate_calls']} crops",
    ]
    if report["duplicates_conflicting"]:
        lines += ["identical pixels with different labels (the first one read was kept):", *[f"  {c}" for c in report["duplicates_conflicting"]]]
    return "\n".join(lines) + "\n"


def _append_look(path: Path, report: dict) -> Result[int, str]:
    """Appends the look and returns how many looks the file now holds."""
    counts = report["counts"]
    line = {"stamp": report["stamp"], "git_head": report["git_head"], "min_score": report["min_score"],
            "result": report["result"],
            "counts": {key: counts[key] for key in ("present", "sightings", "map_keys", "found", "free", "false")}}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="") as fh:
            fh.write(json.dumps(line) + "\n")
        return Success(sum(1 for text in path.read_text(encoding="utf-8").splitlines() if text.strip()))
    except OSError as error:
        return Failure(f"cannot write {path}: {error}")


def _write_report(out: Path, report: dict, summary: str) -> Result[None, str]:
    try:
        out.mkdir(parents=True, exist_ok=False)
        (out / "report.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
        (out / "summary.txt").write_text(summary, encoding="utf-8")
    except OSError as error:
        return Failure(f"cannot write the report to {out}: {error} (the look is already in the looks file)")
    return Success(None)


def repo_git_head(repo_root: Path) -> str | None:
    try:
        done = subprocess.run(["git", "rev-parse", "HEAD"], cwd=repo_root, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    head = done.stdout.strip()
    return head if done.returncode == 0 and head else None


# ---- the command line ----------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.eval_spawn",
        description="Spawn locator evaluation: pick MIN_SCORE (tune) and judge the gate on held-out crops (check). Sends "
                    "no keys. Relative paths are taken from the repo root.")
    commands = parser.add_subparsers(dest="command", required=True)
    tune = commands.add_parser("tune", help="the MIN_SCORE the tuning rune-present crops give; writes nothing")
    check = commands.add_parser("check", help="the gate on held-out rune-present crops and every rune-free crop")
    for sub in (tune, check):
        sub.add_argument("--set", type=Path, action="append", required=True, dest="sets",
                         help="a spawn set (index.csv, minimaps/, labels.json); repeat for more")
    check.add_argument("--out", type=Path, help="the new report folder (default: data/runes/spawn/eval/<UTC stamp>)")
    return parser


def _cmd_tune(args: argparse.Namespace, root: Path, kit: Kit | None) -> Result[str, str]:
    corpus = load_corpus(args.sets, root)
    if not is_successful(corpus):
        return Failure(corpus.failure())
    loaded = Success(kit) if kit is not None else load_kit()
    if not is_successful(loaded):
        return Failure(loaded.failure())
    return _tune(corpus.unwrap(), loaded.unwrap())


def _cmd_check(args: argparse.Namespace, root: Path, kit: Kit | None, gate: Gate, now: datetime,
               git_head: Callable[[], str | None]) -> Result[tuple[str, str], str]:
    """The summary and the exit result; the report folder and the looks file are written on the way."""
    stamp = now.strftime("%Y%m%dT%H%M%SZ")
    spawn_dir = root / "data" / "runes" / "spawn"
    out = (args.out if args.out.is_absolute() else root / args.out) if args.out is not None else spawn_dir / "eval" / stamp
    if out.exists():
        return Failure(f"--out {out} already exists; choose a new folder")
    corpus = load_corpus(args.sets, root)
    if not is_successful(corpus):
        return Failure(corpus.failure())
    loaded = Success(kit) if kit is not None else load_kit()
    if not is_successful(loaded):
        return Failure(loaded.failure())
    held = [crop for crop in corpus.unwrap().crops if crop.present and crop.split == "heldout"]
    free = [crop for crop in corpus.unwrap().crops if not crop.present]
    scored = _score(held, free, loaded.unwrap())
    if not is_successful(scored):
        return Failure(scored.failure())
    report = _check_report(corpus.unwrap(), loaded.unwrap(), gate, scored.unwrap(), held, free, stamp, git_head())
    looks = _append_look(spawn_dir / LOOKS_NAME, report)
    if not is_successful(looks):
        return Failure(looks.failure())
    report["looks"] = looks.unwrap()
    summary = _check_summary(report)
    written = _write_report(out, report, summary)
    if not is_successful(written):
        return Failure(written.failure())
    return Success((summary + f"report: {out / 'report.json'}\n", report["result"]))


def run(argv: Sequence[str], repo_root: Path | None = None, kit: Kit | None = None, gate: Gate = GATE,
        now: Callable[[], datetime] | None = None, git_head: Callable[[], str | None] | None = None) -> int:
    """CLI entry. Exit 0 PASS or tune done, 1 FAIL or INSUFFICIENT, 2 could not run (the message goes to stderr).

    `kit`, `gate`, `now` and `git_head` are for the tests; by default the kit is loaded from `spawn.RUNE_ICON` and
    `RUNE_MASK`, the gate is the plan's, the time is now (UTC) and the head is `git rev-parse HEAD` of the repo.
    """
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as stop:  # argparse exits on a bad command line (code 2) and on --help (0)
        return stop.code if isinstance(stop.code, int) else 2
    root = Path(__file__).resolve().parents[3] if repo_root is None else repo_root
    if args.command == "tune":
        tuned = _cmd_tune(args, root, kit)
        if not is_successful(tuned):
            print(tuned.failure(), file=sys.stderr)
            return 2
        print(tuned.unwrap(), end="")
        return 0
    checked = _cmd_check(args, root, kit, gate, now() if now is not None else datetime.now(UTC),
                         git_head if git_head is not None else lambda: repo_git_head(root))
    if not is_successful(checked):
        print(checked.failure(), file=sys.stderr)
        return 2
    text, result = checked.unwrap()
    print(text, end="")
    return 0 if result == "PASS" else 1


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # a map folder in another script must not turn a message into a traceback
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="backslashreplace")
    return run(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
