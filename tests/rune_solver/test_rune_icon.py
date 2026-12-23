"""Tests for src.rune_solver.harness.rune_icon (plan task C12): the rune icon template tool.

Everything is synthetic, and every file is written under `tmp_path`; `repo_root=tmp_path` makes `tmp_path/data` the folder
the tool accepts and `tmp_path/assets/rune` the one `cut` writes. Full frames are built as in
`tests/route/test_detection_check.py` (the four corner borders of `assets/brds/` pasted into a frame); the "rune" is a
9x9 icon (a disc of two tones, off-centre in its box) and `assets/chr/chr.png` is pasted beside it where a character is wanted.

Tests 1-6 are the plan's six. The rest pin what the plan leaves open: the reader's other cases, the sheets' cell
geometry, `draft` on a set that needs two sheets, the command line's refusals, and the whole chain on full frames.
"""

import csv
import io
import json
import subprocess
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure

from src.rune_solver.harness import rune_icon
from src.rune_solver.harness.rune_icon import CAPTION_H, SPREAD_MAX, load_minimaps, run

REPO = Path(__file__).resolve().parents[2]
ASSETS = REPO / "assets"
INDEX_HEADER = ["id", "source", "map", "frame_w", "frame_h", "crop_w", "crop_h", "native", "char_x", "char_y"]

CHR_BGR = cv2.imread(str(ASSETS / "chr" / "chr.png"), cv2.IMREAD_COLOR)
CHR_ON = cv2.imread(str(ASSETS / "chr" / "chr_mask.png"), cv2.IMREAD_GRAYSCALE) > 0
CHR_W = CHR_ON.shape[1]

_YY, _XX = np.mgrid[0:9, 0:9]
_R2 = (_XX - 3) ** 2 + (_YY - 4) ** 2           # the disc is centred at (3, 4) of its 9x9 box, not at (4, 4)
RUNE_SHAPE = _R2 <= 8                            # 25 px
RUNE_BGR = np.zeros((9, 9, 3), dtype=np.uint8)
RUNE_BGR[RUNE_SHAPE] = (180, 40, 200)            # magenta rim (hue 154)
RUNE_BGR[_R2 <= 2] = (240, 200, 40)              # light-blue core (hue 96): the 3x3 block the draft takes its colour from
CENTRE = (4, 4)                                  # top-left to the position a locator reports for a 9x9 icon (w // 2, h // 2)


# ---- synthetic frames --------------------------------------------------------------------------------------------------

CORNER_TOP_LEFTS = {"left_top": (50, 40), "right_top": (220, 40), "right_bot": (220, 130), "left_bot": (50, 130)}


def _full_screen(seed: int = 0, fill: int | None = None) -> tuple[np.ndarray, tuple[int, int, int, int]]:
    """A 400 x 300 BGR frame with the four minimap corner borders pasted in, and the region crop_minimap should return."""
    rng = np.random.default_rng(seed)
    if fill is None:
        frame = rng.integers(0, 256, size=(300, 400, 3), dtype=np.uint8)
    else:
        frame = np.full((300, 400, 3), fill, dtype=np.uint8)
    sizes = {}
    for corner, (x, y) in CORNER_TOP_LEFTS.items():
        border = cv2.imread(str(ASSETS / "brds" / f"{corner}_grayscale.png"), cv2.IMREAD_GRAYSCALE)
        mask = cv2.imread(str(ASSETS / "brds" / f"{corner}_mask.png"), cv2.IMREAD_GRAYSCALE)
        assert border is not None and mask is not None
        height, width = border.shape
        value = np.clip(border.astype(int) + rng.integers(-2, 3, size=border.shape), 0, 255).astype(np.uint8)
        on = mask > 0
        frame[y:y + height, x:x + width][on] = value[on][:, None]
        sizes[corner] = (width, height)
    (x1, y1), (x2, y2) = CORNER_TOP_LEFTS["left_top"], CORNER_TOP_LEFTS["right_bot"]
    region = (x1 + sizes["left_top"][0] // 2, y1 + sizes["left_top"][1] // 2,
              x2 + sizes["right_bot"][0] // 2, y2 + sizes["right_bot"][1] // 2)
    return frame, region


_REGION = _full_screen()[1]
CROP_W, CROP_H = _REGION[2] - _REGION[0], _REGION[3] - _REGION[1]  # the minimap crop's size in every synthetic frame


def _paste(image: np.ndarray, icon: np.ndarray, on: np.ndarray, x: int, y: int) -> None:
    height, width = on.shape
    image[y:y + height, x:x + width][on] = icon[on]


def _screen(seed: int, rune: tuple[int, int] | None = None, character: tuple[int, int] | None = None,
            fill: int | None = None) -> tuple[np.ndarray, np.ndarray]:
    """(the full BGR frame, its minimap crop) with the rune and the character icon pasted at minimap positions (top-left)."""
    frame, (x1, y1, x2, y2) = _full_screen(seed, fill)
    if rune is not None:
        _paste(frame, RUNE_BGR, RUNE_SHAPE, x1 + rune[0], y1 + rune[1])
    if character is not None:
        _paste(frame, CHR_BGR, CHR_ON, x1 + character[0], y1 + character[1])
    return frame, frame[y1:y2, x1:x2].copy()


def _write(path: Path, image: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), image)


def _write_set(set_dir: Path, crops: list[tuple[np.ndarray, str]]) -> None:
    """A set as `sheets` writes it: minimaps/NNNNN.png and index.csv (nothing else is read by `cut` and `draft`)."""
    rows = []
    for i, (crop, map_name) in enumerate(crops):
        ident = f"{i:05d}"
        _write(set_dir / "minimaps" / f"{ident}.png", crop)
        rows.append([ident, f"src/{ident}.png", map_name, crop.shape[1], crop.shape[0], crop.shape[1], crop.shape[0],
                     "false", "", ""])
    with (set_dir / "index.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(INDEX_HEADER)
        writer.writerows(rows)


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as fh:
        return list(csv.DictReader(fh))


def _tree(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()}


def _recording(folder: Path, crops: list[np.ndarray]) -> Path:
    """A B17 recording folder in the shape the reader needs: frame_NNNNNN.png crops and an index.jsonl."""
    for i, crop in enumerate(crops):
        _write(folder / f"frame_{i:06d}.png", crop)
    (folder / "index.jsonl").write_text("".join(json.dumps({"i": i}) + "\n" for i in range(len(crops))), encoding="utf-8")
    return folder


# ---- 1-2: the reader ---------------------------------------------------------------------------------------------------

def test_1_load_minimaps_crops_full_frames_in_relative_path_order_and_flags_the_native_ones(tmp_path):
    root = tmp_path / "frames"
    frame_a, crop_a = _screen(1, rune=(30, 20), character=(44, 20))
    frame_b, crop_b = _screen(2, rune=(30, 20))                      # no character: not native
    frame_c, crop_c = _screen(3, rune=(10, 50), character=(24, 50))
    _write(root / "a.png", frame_a)
    assert cv2.imwrite(str(root / "b.jpg"), frame_b, [cv2.IMWRITE_JPEG_QUALITY, 100])
    _write(root / "sub" / "c.png", frame_c)
    _write(root / "nomap.png", np.random.default_rng(9).integers(0, 256, size=(300, 400, 3), dtype=np.uint8))

    result = load_minimaps([root], repo_root=tmp_path)

    assert is_successful(result)
    found = result.unwrap()
    assert [c.source for c in found.crops] == ["frames/a.png", "frames/b.jpg", "frames/sub/c.png"]
    assert [c.map for c in found.crops] == ["frames", "frames", "sub"]
    assert [c.native for c in found.crops] == [True, False, True]
    assert [c.char_xy for c in found.crops] == [(44 + CHR_W // 2, 20 + CHR_W // 2), None, (24 + CHR_W // 2, 50 + CHR_W // 2)]
    for crop in found.crops:
        assert (crop.frame_w, crop.frame_h) == (400, 300)
        assert (crop.crop_w, crop.crop_h) == (crop.image.shape[1], crop.image.shape[0]) == (CROP_W, CROP_H)
    assert np.array_equal(found.crops[0].image, crop_a) and np.array_equal(found.crops[2].image, crop_c)  # BGR, as cropped
    assert len(found.uncroppable) == 1
    source, reason = found.uncroppable[0]
    assert source == "frames/nomap.png" and "minimap" in reason
    assert crop_b.shape == found.crops[1].image.shape  # the jpg was cropped too

    elsewhere = load_minimaps([root], repo_root=tmp_path / "elsewhere")  # outside the repo: the path as given
    assert elsewhere.unwrap().crops[0].source == (root / "a.png").as_posix()


def test_2_a_folder_with_an_index_is_read_as_crops_and_bad_roots_fail_naming_the_path(tmp_path, monkeypatch):
    def refuse(_frame):
        pytest.fail("a recording's crops must not be cropped again")

    monkeypatch.setattr(rune_icon, "crop_minimap", refuse)
    crops = []
    for seed, character in ((1, (10, 8)), (2, None)):
        crop = np.random.default_rng(seed).integers(0, 256, size=(40, 60, 3), dtype=np.uint8)
        if character is not None:
            _paste(crop, CHR_BGR, CHR_ON, *character)
        crops.append(crop)
    recording = _recording(tmp_path / "rec", crops)

    found = load_minimaps([recording], repo_root=tmp_path).unwrap()

    assert [c.source for c in found.crops] == ["rec/frame_000000.png", "rec/frame_000001.png"]
    assert [c.map for c in found.crops] == ["rec", "rec"] and found.uncroppable == ()
    assert [c.native for c in found.crops] == [True, False]
    assert found.crops[0].char_xy == (10 + CHR_W // 2, 8 + CHR_W // 2)
    assert all(np.array_equal(c.image, original) and (c.frame_w, c.frame_h) == (60, 40)
               for c, original in zip(found.crops, crops))

    bad = tmp_path / "bad"
    _recording(bad, crops)
    (bad / "frame_000009.png").write_bytes(b"this is not a png")
    missing, empty, unreadable_full = tmp_path / "nowhere", tmp_path / "empty", tmp_path / "bad_full"
    empty.mkdir()
    unreadable_full.mkdir()
    (unreadable_full / "x.png").write_bytes(b"this is not a png")
    for root, name in ((bad, "frame_000009.png"), (missing, "nowhere"), (empty, "empty"), (unreadable_full, "x.png")):
        result = load_minimaps([root], repo_root=tmp_path)
        assert isinstance(result, Failure) and name in result.failure(), root
    assert isinstance(load_minimaps([recording, missing], repo_root=tmp_path), Failure)  # one bad root fails them all


def test_2b_a_folder_name_that_is_not_ascii_is_read(tmp_path):
    folder = tmp_path / "frames" / "ＭＡＰ 지도 x 2 - ko"
    _, crop = _screen(4, character=(20, 30))
    _recording(tmp_path / "plain", [crop])
    ok, encoded = cv2.imencode(".png", crop)
    assert ok
    folder.mkdir(parents=True)
    (folder / "frame.png").write_bytes(encoded.tobytes())

    found = load_minimaps([tmp_path / "frames"], repo_root=tmp_path)

    assert is_successful(found) and found.unwrap().uncroppable[0][0] == "frames/ＭＡＰ 지도 x 2 - ko/frame.png"  # read; not a screen


# ---- 3: sheets ---------------------------------------------------------------------------------------------------------

def _sheets_frames(root: Path) -> list[np.ndarray]:
    """5 croppable frames in 3 map folders (a, c, e have the character; b, d do not) and one without a minimap."""
    spec = {"m1/a.png": 1, "m1/b.png": 2, "m2/c.png": 3, "m2/d.png": 4, "m3/e.png": 5}
    crops = []
    for name, seed in spec.items():
        frame, crop = _screen(seed, rune=(30, 20), character=(44, 20) if name[-5] in "ace" else None)
        _write(root / name, frame)
        crops.append(crop)
    _write(root / "z.png", np.random.default_rng(99).integers(0, 256, size=(300, 400, 3), dtype=np.uint8))
    return crops


def test_3_sheets_writes_the_set_native_crops_first_and_refuses_an_existing_set_or_an_out_outside_data(tmp_path, capsys):
    crops = _sheets_frames(tmp_path / "frames")
    out = tmp_path / "data" / "spawn" / "base"

    assert run(["sheets", "--frames", "frames", "--out", "data/spawn/base"], repo_root=tmp_path) == 0

    assert "frames 6, croppable 5, native 3, maps with a native crop 3" in capsys.readouterr().out
    for i, crop in enumerate(crops):  # numbered in reader order: m1/a, m1/b, m2/c, m2/d, m3/e
        assert np.array_equal(cv2.imread(str(out / "minimaps" / f"{i:05d}.png"), cv2.IMREAD_COLOR), crop)
    with (out / "index.csv").open(encoding="utf-8", newline="") as fh:
        assert next(csv.reader(fh)) == INDEX_HEADER
    rows = _read_csv(out / "index.csv")
    assert [r["id"] for r in rows] == ["00000", "00001", "00002", "00003", "00004"]
    assert [r["source"] for r in rows] == ["frames/m1/a.png", "frames/m1/b.png", "frames/m2/c.png", "frames/m2/d.png",
                                           "frames/m3/e.png"]
    assert [r["map"] for r in rows] == ["m1", "m1", "m2", "m2", "m3"]
    assert [r["native"] for r in rows] == ["true", "false", "true", "false", "true"]
    assert [(r["char_x"], r["char_y"]) for r in rows] == [("49", "25"), ("", ""), ("49", "25"), ("", ""), ("49", "25")]
    assert {(r["frame_w"], r["frame_h"], r["crop_w"], r["crop_h"]) for r in rows} == {("400", "300", str(CROP_W), str(CROP_H))}
    unc = _read_csv(out / "uncroppable.csv")
    assert [r["source"] for r in unc] == ["frames/z.png"] and "minimap" in unc[0]["reason"]

    sheet = cv2.imread(str(out / "sheets" / "sheet_00.png"), cv2.IMREAD_COLOR)  # native first (a, c, e), then the rest (b, d)
    assert sorted(p.name for p in (out / "sheets").iterdir()) == ["sheet_00.png"]
    cell_w, cell_h = CROP_W * 4, CROP_H * 4 + CAPTION_H
    assert sheet.shape == (2 * cell_h, 4 * cell_w, 3)  # 4 columns, 5 cells in 2 rows
    for k, i in enumerate([0, 2, 4, 1, 3]):
        x0, y0 = (k % 4) * cell_w, (k // 4) * cell_h + CAPTION_H
        expected = cv2.resize(crops[i], (CROP_W * 4, CROP_H * 4), interpolation=cv2.INTER_NEAREST)
        assert np.array_equal(sheet[y0:y0 + CROP_H * 4, x0:x0 + cell_w], expected), k
        assert sheet[y0 - CAPTION_H:y0, x0:x0 + cell_w].any()  # the caption

    before = _tree(tmp_path)
    for argv in (["--frames", "frames", "--out", "data/spawn/base"],      # an existing set
                 ["--frames", "frames", "--out", "elsewhere"],            # outside data/
                 ["--frames", "frames", "--out", "data"],                 # data/ itself
                 ["--frames", "data/spawn/base/minimaps", "--out", "data/spawn/base/minimaps/x"],  # under the frames
                 ["--frames", "frames", "--out", "data/spawn/two", "--scale", "0"]):
        assert run(["sheets", *argv], repo_root=tmp_path) == 2, argv
        assert capsys.readouterr().err.strip(), argv
    assert _tree(tmp_path) == before and not (tmp_path / "elsewhere").exists()


def test_3b_sheets_holds_at_most_20_cells_each_and_scales_by_scale(tmp_path):
    crops = [np.random.default_rng(i).integers(0, 256, size=(12, 20, 3), dtype=np.uint8) for i in range(25)]
    _recording(tmp_path / "rec", crops)

    assert run(["sheets", "--frames", "rec", "--out", "data/s", "--scale", "2"], repo_root=tmp_path) == 0

    sheets = sorted(p.name for p in (tmp_path / "data" / "s" / "sheets").iterdir())
    assert sheets == ["sheet_00.png", "sheet_01.png"]
    cell_w, cell_h = 20 * 2, 12 * 2 + CAPTION_H
    first = cv2.imread(str(tmp_path / "data" / "s" / "sheets" / "sheet_00.png"))
    second = cv2.imread(str(tmp_path / "data" / "s" / "sheets" / "sheet_01.png"))
    assert first.shape == (5 * cell_h, 4 * cell_w, 3) and second.shape == (2 * cell_h, 4 * cell_w, 3)  # 20 cells, then 5
    expected = cv2.resize(crops[20], (40, 24), interpolation=cv2.INTER_NEAREST)  # no native crop: reader order; #20 starts sheet 2
    assert np.array_equal(second[CAPTION_H:CAPTION_H + 24, :cell_w], expected)


# ---- 4-5: cut ----------------------------------------------------------------------------------------------------------

BACKGROUNDS = [(25, 25, 25), (225, 30, 30), (30, 225, 30), (30, 30, 225), (120, 120, 120)]  # flat BGR, far apart
POSITIONS = [(20, 10), (30, 15), (25, 20), (35, 12), (15, 18)]   # where the 9x9 box really is, top-left, in a 60x40 crop
DOT = [(1, 3), (2, 3), (1, 4), (2, 4)]                           # box (x, y) of the character's dot over the rune in crop 2
MAPS = ["A", "A", "B", "B", "C"]
SPECK = (77, 77, 77)                                             # box (7, 7): the same pixel in every crop, apart from the icon


def _icon_crop(i: int, dot: bool = False) -> np.ndarray:
    rng = np.random.default_rng(100 + i)
    crop = np.clip(np.array(BACKGROUNDS[i]) + rng.integers(-4, 5, size=(40, 60, 3)), 0, 255).astype(np.uint8)
    x, y = POSITIONS[i]
    noisy = np.clip(RUNE_BGR.astype(int) + rng.integers(-1, 2, size=(9, 9, 3)), 0, 255).astype(np.uint8)
    if i in (0, 3):
        noisy[4, 3, 1:] += 20                                                 # an outlier on the core, within SPREAD_MAX: the median drops it
    _paste(crop, noisy, RUNE_SHAPE, x, y)
    crop[y + 7, x + 7] = SPECK                                                # agrees in every crop, but is not part of the icon
    if dot:
        for dx, dy in DOT:
            crop[y + dy, x + dx] = (0, 255, 255)  # the character's yellow
    return crop


def _boxes(sizes: dict[int, tuple[int, int]] | None = None, offsets: dict[int, tuple[int, int]] | None = None,
           only: list[int] | None = None) -> dict[str, list[int]]:
    boxes = {}
    for i in only if only is not None else range(5):
        (x, y), (dx, dy), (w, h) = POSITIONS[i], (offsets or {}).get(i, (0, 0)), (sizes or {}).get(i, (9, 9))
        boxes[f"{i:05d}"] = [x + dx, y + dy, x + dx + w, y + dy + h]
    return boxes


def _icon_set(root: Path, maps: list[str] = MAPS, boxes: dict[str, list[int]] | None = None) -> Path:
    set_dir = root / "data" / "spawn" / "base"
    _write_set(set_dir, [(_icon_crop(i, dot=i == 2), maps[i]) for i in range(5)])
    (set_dir / "icon_boxes.json").write_text(json.dumps(_boxes() if boxes is None else boxes), encoding="utf-8")
    return set_dir


CUT = ["cut", "--set", "data/spawn/base", "--out", "assets/rune"]


def test_4_cut_aligns_the_boxes_and_keeps_the_icon_without_the_background_or_the_dot(tmp_path):
    boxes = _boxes(offsets={1: (1, 0), 3: (0, -1)})                            # two boxes drawn 1 px off
    _icon_set(tmp_path, boxes=boxes)

    assert run(CUT, repo_root=tmp_path) == 0

    out = tmp_path / "assets" / "rune"
    icon = cv2.imread(str(out / "rune.png"), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(out / "rune_mask.png"), cv2.IMREAD_GRAYSCALE)
    assert icon.shape == (9, 9, 3) and mask.shape == (9, 9)
    assert set(np.unique(mask)) == {0, 255}
    kept = mask > 0
    expected = RUNE_SHAPE.copy()
    for dx, dy in DOT:
        expected[dy, dx] = False                                              # the dot over the rune is not in the mask
    assert np.array_equal(kept, expected)                                      # the drawn shape, none of the background or the speck
    assert not kept[~RUNE_SHAPE].any()
    assert np.abs(icon.astype(int) - RUNE_BGR.astype(int))[kept].max() <= 2    # the drawn icon, every masked pixel
    source = json.loads((out / "SOURCE.json").read_text(encoding="utf-8"))
    assert source == {"set": "data/spawn/base", "boxes": _boxes(), "sources": {f"{i:05d}": f"src/{i:05d}.png" for i in range(5)},
                      "spread_max": SPREAD_MAX, "mask_px": int(expected.sum()), "box_px": 81}  # the shifted boxes are the true ones


def test_4b_cut_replaces_only_with_replace_and_writes_nothing_otherwise(tmp_path, capsys):
    _icon_set(tmp_path)
    assert run(CUT, repo_root=tmp_path) == 0
    out = tmp_path / "assets" / "rune"
    before = _tree(out)
    assert set(before) == {"rune.png", "rune_mask.png", "SOURCE.json"}

    assert run(CUT, repo_root=tmp_path) == 2 and _tree(out) == before
    assert "--replace" in capsys.readouterr().err
    (out / "SOURCE.json").write_text("{}", encoding="utf-8")
    assert run([*CUT, "--replace"], repo_root=tmp_path) == 0 and _tree(out) == before


def test_5a_cut_takes_boxes_on_two_maps(tmp_path):
    """Only two maps show the rune's icon uncovered (DES-B5a 2.3), so two are enough."""
    _icon_set(tmp_path, maps=["A", "A", "A", "B", "B"])
    assert run(CUT, repo_root=tmp_path) == 0


def test_5_cut_refuses_each_bad_set_and_writes_nothing(tmp_path, capsys):
    cases = {
        "4 boxes": (dict(boxes=_boxes(only=[0, 1, 2, 3])), "at least 5 boxes"),
        "5 boxes on 1 map": (dict(maps=["A", "A", "A", "A", "A"]), "2 maps"),
        "two box sizes": (dict(boxes=_boxes(sizes={3: (9, 10)})), "one size"),
        "a box outside its crop": (dict(boxes=_boxes(offsets={1: (40, 0)})), "outside"),
        "cuts that do not agree": (dict(boxes={f"{i:05d}": [2, 2, 11, 11] for i in range(5)}), "do not agree"),
        "an unknown id": (dict(boxes={**_boxes(), "00009": [0, 0, 9, 9]}), "00009"),
        "a box that is not four whole numbers": (dict(boxes={**_boxes(), "00001": [1, 2, 3]}), "00001"),
    }
    for name, (options, reason) in cases.items():
        root = tmp_path / name.replace(" ", "_")
        _icon_set(root, **options)
        assert run(CUT, repo_root=root) == 2, name
        err = capsys.readouterr().err
        assert reason in err, (name, err)
        assert not (root / "assets").exists(), name


def test_5b_cut_and_draft_refuse_a_set_outside_data_or_an_out_other_than_assets_rune(tmp_path, capsys):
    _icon_set(tmp_path)
    loose_set = tmp_path / "loose"
    _write_set(loose_set, [(_icon_crop(i), MAPS[i]) for i in range(5)])
    for argv in (["cut", "--set", "loose", "--out", "assets/rune"],
                 ["cut", "--set", "data/spawn/base", "--out", "data/spawn/icon"],
                 ["cut", "--set", "data/spawn/base", "--out", "assets"],
                 ["cut", "--set", "data/nowhere", "--out", "assets/rune"],
                 ["draft", "--set", "loose", "--icon", "assets/rune"]):
        assert run(argv, repo_root=tmp_path) == 2, argv
        assert capsys.readouterr().err.strip(), argv
    assert not (tmp_path / "assets").exists() and not (tmp_path / "data" / "spawn" / "icon").exists()


# ---- 6: draft ----------------------------------------------------------------------------------------------------------

def _draft_crop(seed: int, runes: list[tuple[int, int]]) -> np.ndarray:
    grey = np.random.default_rng(seed).integers(20, 41, size=(40, 60, 1))
    crop = np.repeat(grey, 3, axis=2).astype(np.uint8)
    for x, y in runes:
        _paste(crop, RUNE_BGR, RUNE_SHAPE, x, y)
    return crop


def _draft_setup(root: Path, crops: list[np.ndarray]) -> Path:
    icon = root / "assets" / "rune"
    _write(icon / "rune.png", RUNE_BGR)
    _write(icon / "rune_mask.png", RUNE_SHAPE.astype(np.uint8) * 255)
    set_dir = root / "data" / "spawn" / "base"
    _write_set(set_dir, [(crop, "m") for crop in crops])
    return set_dir


DRAFT = ["draft", "--set", "data/spawn/base", "--icon", "assets/rune"]


def test_6_draft_labels_one_icon_none_and_two_and_writes_the_labels_file_last(tmp_path, monkeypatch, capsys):
    crops = [_draft_crop(1, [(30, 12)]), _draft_crop(2, []), _draft_crop(3, [(5, 4), (40, 25)]), _draft_crop(4, [(0, 31)])]
    set_dir = _draft_setup(tmp_path, crops)

    assert run(DRAFT, repo_root=tmp_path) == 0

    assert "4 draft labels" in capsys.readouterr().out
    text = (set_dir / "labels_draft.json").read_text(encoding="utf-8")
    assert json.loads(text) == {"00000": [30 + CENTRE[0], 12 + CENTRE[1]], "00001": "absent", "00002": None,
                                "00003": [0 + CENTRE[0], 31 + CENTRE[1]]}       # the icon's centre, as a locator reports it
    assert len(text.strip().splitlines()) == 6                                   # one line per crop
    assert not (set_dir / "labels.json").exists()
    sheet = cv2.imread(str(set_dir / "labels_draft_sheets" / "sheet_00.png"), cv2.IMREAD_COLOR)
    assert sheet is not None and (sheet == (255, 255, 0)).all(axis=2).any()      # the cyan cross on a label

    before = text
    assert run(DRAFT, repo_root=tmp_path) == 2                                   # an existing draft is never overwritten
    assert (set_dir / "labels_draft.json").read_text(encoding="utf-8") == before
    assert "already exists" in capsys.readouterr().err

    (set_dir / "labels_draft.json").unlink()
    monkeypatch.setattr(rune_icon, "_write_png", lambda path, image: False)      # a failing sheet write ...
    assert run(DRAFT, repo_root=tmp_path) == 2
    assert not (set_dir / "labels_draft.json").exists()                          # ... leaves no labels file


def test_6b_draft_needs_two_sheets_for_51_crops_and_refuses_an_unreadable_icon(tmp_path, capsys):
    set_dir = _draft_setup(tmp_path, [_draft_crop(i, [(30, 12)] if i % 2 else []) for i in range(51)])

    assert run(DRAFT, repo_root=tmp_path) == 0

    assert sorted(p.name for p in (set_dir / "labels_draft_sheets").iterdir()) == ["sheet_00.png", "sheet_01.png"]
    labels = json.loads((set_dir / "labels_draft.json").read_text(encoding="utf-8"))
    assert list(labels) == [f"{i:05d}" for i in range(51)]
    assert [labels[f"{i:05d}"] for i in (0, 1, 50)] == ["absent", [34, 16], "absent"]
    out = capsys.readouterr().out
    assert "51 draft labels" in out and "25 [x, y], 26 absent, 0 null" in out and "sheets for Hong to check: 2" in out

    (set_dir / "labels_draft.json").unlink()
    (tmp_path / "assets" / "rune" / "rune_mask.png").unlink()
    assert run(DRAFT, repo_root=tmp_path) == 2 and "rune_mask.png" in capsys.readouterr().err


# ---- the command line, and the whole chain -----------------------------------------------------------------------------

def test_7_a_bad_command_line_exits_2_without_a_traceback(tmp_path, capsys):
    for argv in ([], ["sheets"], ["cut", "--set", "data/x"], ["nonsense"], ["sheets", "--frames", "f", "--out", "data/x", "--scale", "x"]):
        assert run(argv, repo_root=tmp_path) == 2, argv
    assert run(["draft", "--set", "data/nowhere", "--icon", "assets/rune"], repo_root=tmp_path) == 2
    assert "index.csv" in capsys.readouterr().err
    assert run(["sheets", "--frames", "nowhere", "--out", "data/x"], repo_root=tmp_path) == 2
    assert "nowhere" in capsys.readouterr().err and not (tmp_path / "data").exists()


def test_8_the_whole_chain_on_full_frames_sheets_then_cut_then_draft(tmp_path, capsys):
    """Five frames with a rune beside the character on 3 maps (flat grey fills, far apart), and one with no rune."""
    root = tmp_path / "frames"
    spec = [("m1", 40, (20, 10)), ("m1", 80, (30, 15)), ("m2", 120, (25, 20)), ("m2", 160, (35, 12)), ("m3", 200, (15, 18)),
            ("m3", 100, None)]
    for i, (map_name, fill, rune) in enumerate(spec):
        frame, _ = _screen(50 + i, rune=rune, character=(60, 40), fill=fill)
        _write(root / map_name / f"f{i}.png", frame)
    assert run(["sheets", "--frames", "frames", "--out", "data/spawn/base"], repo_root=tmp_path) == 0
    assert "frames 6, croppable 6, native 6, maps with a native crop 3" in capsys.readouterr().out
    set_dir = tmp_path / "data" / "spawn" / "base"
    (set_dir / "icon_boxes.json").write_text(
        json.dumps({f"{i:05d}": [x, y, x + 9, y + 9] for i, (_, _, rune) in enumerate(spec) if rune for x, y in [rune]}),
        encoding="utf-8")

    assert run(CUT, repo_root=tmp_path) == 0
    assert run(DRAFT, repo_root=tmp_path) == 0

    icon = cv2.imread(str(tmp_path / "assets" / "rune" / "rune.png"), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(tmp_path / "assets" / "rune" / "rune_mask.png"), cv2.IMREAD_GRAYSCALE)
    assert np.array_equal(mask > 0, RUNE_SHAPE) and np.abs(icon.astype(int) - RUNE_BGR)[RUNE_SHAPE].max() == 0
    labels = json.loads((set_dir / "labels_draft.json").read_text(encoding="utf-8"))
    expected = {f"{i:05d}": [rune[0] + CENTRE[0], rune[1] + CENTRE[1]] if rune else "absent" for i, (_, _, rune) in enumerate(spec)}
    assert labels == expected


def test_main_reconfigures_a_text_stdout_and_leaves_other_streams_alone(monkeypatch):
    monkeypatch.setattr(rune_icon, "run", lambda argv: 0)
    text = io.TextIOWrapper(io.BytesIO(), encoding="ascii", errors="strict")
    monkeypatch.setattr(sys, "stdout", text)
    monkeypatch.setattr(sys, "stderr", io.StringIO())            # a StringIO has no reconfigure: skipped, no error
    assert rune_icon.main() == 0
    assert text.errors == "backslashreplace"


@pytest.mark.slow
def test_9_the_module_imports_without_src_vision_or_bettercam():
    code = ("import sys; sys.path.insert(0, '.'); import src.rune_solver.harness.rune_icon; "
            "bad = sorted(m for m in sys.modules if m.split('.')[0] in ('bettercam', 'torch', 'ultralytics') "
            "or m.startswith('src.vision')); print(bad)")
    proc = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, check=False)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]"
