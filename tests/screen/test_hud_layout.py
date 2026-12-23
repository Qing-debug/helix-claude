"""`HudLayout`: the data file of the HUD, its checks, the landmark and `layout learn` (B1a spec 2.2, 2.4)."""
from __future__ import annotations

import json
import shutil

import cv2
import hud_pictures as hud
import numpy as np
import pytest
from returns.pipeline import is_successful

from src.screen import layout as layout_module
from src.screen.glyphs import lit, read_level
from src.screen.layout import DEFAULT_LAYOUT, load_layout

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()


def copy_of_the_layout(tmp_path):
    for name in (DEFAULT_LAYOUT.name, "landmark.png", "landmark_mask.png", "title_caption.png"):
        shutil.copy(DEFAULT_LAYOUT.with_name(name), tmp_path / name)
    return tmp_path / DEFAULT_LAYOUT.name


def changed(tmp_path, change):
    path = copy_of_the_layout(tmp_path)
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_the_default_layout_holds_the_places_of_the_hud():
    assert LAYOUT.size == (1366, 768)
    assert (LAYOUT.title_h, LAYOUT.minimap_dx, LAYOUT.minimap_dy) == (31, 12, (33, 73))
    assert LAYOUT.landmark_box == (325, 730, 579, 752)
    assert int(LAYOUT.landmark_mask.sum()) == 1393
    assert (LAYOUT.hp.number_box, LAYOUT.hp.bar_x, LAYOUT.hp.bar_rows, LAYOUT.hp.fill) == (
        (604, 717, 766, 725), (589, 786), (716, 727), 60)
    assert (LAYOUT.mp.number_box, LAYOUT.mp.bar_rows) == ((604, 738, 766, 746), (737, 747))
    assert (LAYOUT.exp.number_box, LAYOUT.exp.bar_x, LAYOUT.exp.scale) == ((600, 759, 766, 766), (8, 1358), (0, 1366))
    assert (LAYOUT.level_box, LAYOUT.white_min, LAYOUT.level_white_min) == ((28, 731, 60, 746), 245, 170)
    assert LAYOUT.exact_boxes == ((24, 729, 64, 748), (589, 709, 786, 756), (0, 757, 1366, 768), (325, 729, 579, 752))
    assert LAYOUT.gauges == {}
    assert {g.char for g in LAYOUT.fonts["hpmp"]} == set("0123456789/")
    assert {g.char for g in LAYOUT.fonts["exp"]} == set("0123456789,.[]%")
    assert {g.char for g in LAYOUT.fonts["level"]} == set("123456")


BROKEN = {
    "size": lambda d: d.update(size=[1366]),
    "title_h": lambda d: d.update(title_h=-1),
    "minimap_dy": lambda d: d.update(minimap_dy=[]),
    "landmark_box": lambda d: d.update(landmark_box=[325, 730, 1400, 752]),
    "landmark": lambda d: d.update(landmark="gone.png"),
    "landmark_mask": lambda d: d.update(landmark_mask="gone.png"),
    "landmark_min": lambda d: d.update(landmark_min=1.5),
    "hp.number_box": lambda d: d["hp"].update(number_box=[604, 717, 604, 725]),
    "mp.bar_x": lambda d: d["mp"].update(bar_x=[786, 589]),
    "exp.bar_rows": lambda d: d["exp"].update(bar_rows=[758, 768]),
    "hp.fill": lambda d: d["hp"].update(fill=300),
    "level_box": lambda d: d.update(level_box=[28, 731, 60, 800]),
    "white_min": lambda d: d.update(white_min="200"),
    "fonts.hpmp": lambda d: d["fonts"]["hpmp"].update({"1": [".#/##"]}),        # 2 rows in a box of 8
    "fonts.exp": lambda d: d["fonts"]["exp"].update({"1": [".#/##/.#/.#/.#/.#/.##"]}),   # rows of unequal length
    "fonts.level": lambda d: d["fonts"].update(level={}),
    "fonts.hpmp: no shape of '7'": lambda d: d["fonts"]["hpmp"].pop("7"),
    "fonts.exp: no shape of '%'": lambda d: d["fonts"]["exp"].pop("%"),
    "exact_boxes": lambda d: d.update(exact_boxes=[[0, 0, 10]]),
    "gauges.kanna.oni": lambda d: d.update(gauges={"kanna": {"oni": {"box": [63, 310, 208, 535], "axis": "z",
                                                                       "fill": 100}}}),
    "masks.all": lambda d: d["masks"].update(all=[[0, 632, 316, 800]]),
    "masks: not": lambda d: d.update(masks=[]),
    "masks.kanna: not": lambda d: d["masks"].update(kanna=5),
    "title_caption_box": lambda d: d.update(title_caption_box=[40, 1, 136, 32]),            # below the 31 title rows
    "title_caption: 'gone.png'": lambda d: d.update(title_caption="gone.png"),
    "title_caption: 'landmark.png'": lambda d: d.update(title_caption="landmark.png"),
    "title_flat_box": lambda d: d.update(title_flat_box=[140, 4, 1190, 27]),                # not whole blocks
    "title_states.caption": lambda d: d["title_states"][0].update(caption=[40, 0]),
    "title_states.bar": lambda d: d["title_states"][1].update(bar=[230, 256]),
    "title_states.active": lambda d: d["title_states"][1].update(active="no"),
    "title_states: not": lambda d: d.update(title_states=[]),
}


@pytest.mark.parametrize("entry", BROKEN)
def test_load_layout_names_file_and_entry(tmp_path, entry):
    path = changed(tmp_path, BROKEN[entry])
    result = load_layout(path)
    assert not is_successful(result)
    message = result.failure()
    assert str(path) in message and entry in message, message


def test_landmark_min_may_be_written_as_a_whole_1(tmp_path):
    path = changed(tmp_path, lambda d: d.update(landmark_min=1))
    assert load_layout(path).unwrap().landmark_min == 1


def test_load_layout_names_a_missing_entry_and_an_unreadable_file(tmp_path):
    path = changed(tmp_path, lambda d: d.pop("mp"))
    assert "mp" in load_layout(path).failure()
    assert str(tmp_path / "none.json") in load_layout(tmp_path / "none.json").failure()
    (tmp_path / "bad.json").write_text("{", encoding="utf-8")
    assert str(tmp_path / "bad.json") in load_layout(tmp_path / "bad.json").failure()


def test_unknown_class_has_no_gauges(tmp_path):
    gauge = {"box": [63, 310, 208, 535], "axis": "y", "fill": 100}
    path = changed(tmp_path, lambda d: d.update(gauges={"kanna": {"oni": gauge}, "other": {"x": gauge}}))
    loaded = load_layout(path).unwrap()
    kanna = loaded.for_class("kanna")
    assert list(kanna.gauges) == ["kanna"] and kanna.gauges["kanna"]["oni"].box == (63, 310, 208, 535)
    assert loaded.for_class("night_lord").gauges == {}
    assert LAYOUT.for_class("kanna").gauges == {}
    assert list(loaded.gauges) == ["kanna", "other"]                      # the layout itself is unchanged


@pytest.mark.parametrize("ink", [0, 200, 255])
def test_title_caption_without_empty_or_full_ink_refused(tmp_path, ink):
    path = copy_of_the_layout(tmp_path)
    cv2.imwrite(str(tmp_path / "title_caption.png"), np.full((17, 96, 3), ink, np.uint8))
    message = load_layout(path).failure()
    assert "title_caption: it needs" in message


def test_masks_over_15_percent_refused(tmp_path):
    fits = [0, 100, 1366, 215]                                             # 15.0 % (14.97) of the 768 rows
    assert is_successful(load_layout(changed(tmp_path, lambda d: d.update(masks={"all": [fits, fits]}))))
    message = load_layout(changed(tmp_path, lambda d: d.update(masks={"all": [[0, 100, 1366, 216]]}))).failure()
    assert "masks.all" in message and "15%" in message
    # a class's own masks count together with those of all classes, and not with another class's
    half, more = [0, 100, 1366, 160], [0, 300, 1366, 360]
    message = load_layout(changed(tmp_path, lambda d: d.update(masks={"all": [half], "kanna": [more]}))).failure()
    assert "masks.kanna" in message
    assert is_successful(load_layout(changed(tmp_path, lambda d: d.update(masks={"other": [half], "kanna": [more]}))))


def test_for_class_adds_only_its_masks(tmp_path):
    everyone = LAYOUT.masks["all"]
    assert everyone == ((0, 632, 316, 724), (806, 688, 1366, 756), (1240, 0, 1366, 40))
    assert LAYOUT.for_class("kanna").masks == {"all": everyone, "kanna": ((63, 310, 208, 535),)}
    assert LAYOUT.for_class("night_lord").masks == {"all": everyone}
    loaded = load_layout(changed(tmp_path, lambda d: d["masks"].update(other=[[0, 0, 10, 10]]))).unwrap()
    assert loaded.for_class("other").masks == {"all": everyone, "other": ((0, 0, 10, 10),)}
    assert list(loaded.masks) == ["all", "kanna", "other"]                 # the layout itself is unchanged


def with_hud():
    return [e["file"][:-4] for e in hud.TRUTH if not e.get("no_hud")]


@pytest.mark.parametrize("name", with_hud())
def test_landmark_is_found_in_every_picture(name):
    assert LAYOUT.landmark_score(hud.picture(name)) >= LAYOUT.landmark_min


def test_landmark_is_not_found_when_moved_or_dimmed():
    game = hud.picture("wb-00000")
    assert LAYOUT.landmark_score(game) == 1.0
    for shift in ((0, 1), (1, 0), (0, -1), (-1, 0)):
        assert LAYOUT.landmark_score(np.roll(game, shift, axis=(0, 1))) < LAYOUT.landmark_min
    assert LAYOUT.landmark_score(hud.picture("wb-00327")) < LAYOUT.landmark_min      # the screen dimmed


def screen_with(game, at=(360, 177)):
    """A whole-monitor picture that holds `game`."""
    screen = np.full((1080, 1920, 3), 30, np.uint8)
    x, y = at
    screen[y:y + 768, x:x + 1366] = game
    return screen


def test_find_game_finds_the_game_picture():
    screen = screen_with(hud.picture("wb-00000"))
    assert layout_module.find_game(screen, LAYOUT) == (360, 177)
    assert layout_module.find_game(hud.picture("wb-00000"), LAYOUT) == (0, 0)
    assert layout_module.find_game(np.zeros((1080, 1920, 3), np.uint8), LAYOUT) is None
    assert layout_module.find_game(np.zeros((10, 10, 3), np.uint8), LAYOUT) is None


def new_variant(game):
    """The level picture with two pixels of the second digit lit that no stored shape of it has."""
    x1, y1, x2, y2 = LAYOUT.level_box
    on = lit(game[y1:y2, x1:x2], LAYOUT.level_white_min)
    columns = np.flatnonzero(on.any(axis=0))
    start = int(columns[np.flatnonzero(np.diff(columns) > 1)[0] + 1])      # the second digit's first column
    painted = game.copy()
    for y in (7, 8, 9, 10):
        painted[y1 + y, x1 + start + 3] = 255
    return painted


def test_learn_adds_a_variant_after_a_dry_run(tmp_path, capsys):
    path = copy_of_the_layout(tmp_path)
    game = new_variant(hud.picture("wb-00000"))
    picture = tmp_path / "shot.png"
    assert cv2.imwrite(str(picture), screen_with(game))
    x1, y1, x2, y2 = LAYOUT.level_box
    on = lit(game[y1:y2, x1:x2], LAYOUT.level_white_min)
    assert read_level(on, LAYOUT.fonts["level"]) is None                  # not known before

    args = ["learn", str(picture), "--level", "51", "--layout", str(path), "--crop-dir", str(tmp_path / "crops")]
    assert layout_module.main(args) == 0
    assert "new variant of 1" in capsys.readouterr().out
    assert (tmp_path / "crops" / "shot-level.png").is_file()
    assert load_layout(path).unwrap().fonts["level"][0].rows.shape == LAYOUT.fonts["level"][0].rows.shape
    assert len(load_layout(path).unwrap().fonts["level"]) == len(LAYOUT.fonts["level"])   # a dry run writes nothing

    assert layout_module.main([*args, "--write"]) == 0
    learnt = load_layout(path).unwrap()
    assert len(learnt.fonts["level"]) == len(LAYOUT.fonts["level"]) + 1
    assert read_level(on, learnt.fonts["level"]) == 51


def test_learn_refuses_a_shape_of_another_digit_and_a_wrong_count(tmp_path, capsys):
    path = copy_of_the_layout(tmp_path)
    before = path.read_bytes()
    picture = tmp_path / "shot.png"
    assert cv2.imwrite(str(picture), screen_with(hud.picture("wb-00000")))
    base = ["learn", str(picture), "--layout", str(path), "--crop-dir", str(tmp_path), "--write"]
    assert layout_module.main([*base, "--level", "52"]) == 1              # the second digit is a stored 1, not a 2
    assert "reads as 1" in capsys.readouterr().out
    assert layout_module.main([*base, "--level", "7"]) == 1               # two shapes, one digit
    assert layout_module.main([*base[:1], str(tmp_path / "none.png"), *base[2:], "--level", "51"]) == 1
    assert path.read_bytes() == before


def test_find_game_refuses_a_dimmed_hud():
    """The landmark still fits best at its own place, but the HUD is not readable there."""
    dimmed = (hud.picture("wb-00000") * 0.6).astype(np.uint8)
    assert layout_module.find_game(screen_with(dimmed), LAYOUT) is None
