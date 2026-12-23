"""Where the HUD lies and what its text looks like (B1a spec 2.2). Places are game px: (0, 0) is the top left of the
1366x768 game picture. All of it is data, `assets/hud/gms_hud.json` with PNG files beside it: a patch or another layout
is a change of that file, and nothing here names a class.

`python -m src.screen.layout learn <picture or folder>... --level N` adds the shape of a level digit that the data file
does not have yet. It writes the level box, enlarged, for an agent to look at; only with `--write` does it change the
file."""
from __future__ import annotations

import argparse
import json
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Literal

import cv2
import numpy as np
from returns.result import Failure, Result, Success

from src.screen.glyphs import LEVEL_MAX_DIFF, Font, Glyph, glyph, lit, picture_of, runs
from src.screen.types import Box

DEFAULT_LAYOUT = Path(__file__).resolve().parents[2] / "assets" / "hud" / "gms_hud.json"
TITLE_BLOCK_W = 20      # read_title looks at title_flat_box in blocks this wide
MASKED_MAX = 0.15       # the masks of one class may hide at most this part of the game picture
NEEDED = {"hpmp": "0123456789/", "exp": "0123456789,.[]%", "level": ""}     # the level's digits are learnt as seen


@dataclass(frozen=True)
class BarSpec:
    """HP, MP or EXP: the number printed on the bar and the bar itself."""

    number_box: Box
    bar_x: tuple[int, int]         # the columns looked at, the second exclusive
    scale: tuple[int, int]         # the columns of an empty and of a full bar
    bar_rows: tuple[int, int]      # one row above and one below the number
    fill: int                      # a column is filled when max - min of its channels is at least this


@dataclass(frozen=True)
class GaugeSpec:
    """The gauge of a skill (empty in P1: its look is not known yet)."""

    box: Box
    axis: Literal["x", "y"]
    fill: int


@dataclass(frozen=True)
class TitleState:
    """One look of the game window's title bar: the grey levels of the bar and of its caption, each from, to."""

    bar: tuple[int, int]
    caption: tuple[int, int]
    active: bool


@dataclass(frozen=True, eq=False)
class HudLayout:
    size: tuple[int, int]
    title_h: int                   # the title bar is this many rows above the game picture
    minimap_dx: int                # game left = minimap left - this
    minimap_dy: tuple[int, ...]    # game top = minimap top - one of these; the landmark decides which
    landmark_box: Box
    landmark: np.ndarray           # BGR, the size of landmark_box
    landmark_mask: np.ndarray      # bool: the pixels that are the same in every picture
    landmark_tol: int
    landmark_min: float
    hp: BarSpec
    mp: BarSpec
    exp: BarSpec
    level_box: Box
    white_min: int                 # every channel at least this: the white of the HP, MP and EXP numbers
    level_white_min: int           # the level's edges are smooth
    fonts: Mapping[str, Font]      # "hpmp", "exp", "level"
    exact_boxes: tuple[Box, ...]   # what the recorder keeps without loss
    gauges: Mapping[str, Mapping[str, GaugeSpec]]     # class key -> KitSkill.id -> gauge
    masks: Mapping[str, tuple[Box, ...]]     # "all" or a class key -> places that change by themselves (B1b spec 2.6)
    # The title bar (B1b spec 2.9). These two boxes are px of the title_h rows above the game picture, not game px.
    title_caption_box: Box
    title_caption: np.ndarray      # the ink of the caption's pixels, 0 to 255, the size of title_caption_box
    title_flat_box: Box            # the empty bar right of the caption
    title_states: tuple[TitleState, ...]

    def for_class(self, class_key: str) -> HudLayout:
        """The layout with that class's gauges only, and the masks of all classes and its own; an unknown key has none
        of its own."""
        return replace(self, gauges={class_key: self.gauges[class_key]} if class_key in self.gauges else {},
                       masks={key: self.masks[key] for key in ("all", class_key) if key in self.masks})

    def landmark_score(self, game: np.ndarray) -> float:
        """The part of the landmark's pixels that look as they should, on a game picture."""
        x1, y1, x2, y2 = self.landmark_box
        off = cv2.absdiff(game[y1:y2, x1:x2], self.landmark).max(axis=2)
        return float((off[self.landmark_mask] <= self.landmark_tol).mean())


class _Wrong(Exception):
    """An entry of the data file is missing or wrong."""


def _entry(data: object, key: str, name: str) -> object:
    if not isinstance(data, dict) or key not in data:
        raise _Wrong(f"{name}: missing")
    return data[key]


def _integer(value: object, name: str, low: int = 0, high: int | None = None) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < low or high is not None and value > high:
        raise _Wrong(f"{name}: {value!r} is not a whole number from {low}" + ("" if high is None else f" to {high}"))
    return value


def _integers(value: object, name: str, count: int | None = None) -> tuple[int, ...]:
    if not isinstance(value, list) or not value or count is not None and len(value) != count:
        raise _Wrong(f"{name}: {value!r} is not a list of {'' if count is None else str(count) + ' '}whole numbers")
    return tuple(_integer(item, name) for item in value)


def _box(value: object, name: str, size: tuple[int, int]) -> Box:
    x1, y1, x2, y2 = _integers(value, name, 4)
    if not (x1 < x2 <= size[0] and y1 < y2 <= size[1]):
        raise _Wrong(f"{name}: {value!r} is not a box inside {size[0]}x{size[1]}")
    return x1, y1, x2, y2


def _picture(folder: Path, value: object, name: str, box: Box, box_name: str) -> np.ndarray:
    picture = cv2.imread(str(folder / str(value)), cv2.IMREAD_COLOR)
    if picture is None:
        raise _Wrong(f"{name}: {value!r} is missing or cannot be read")
    if picture.shape != (box[3] - box[1], box[2] - box[0], 3):
        raise _Wrong(f"{name}: {value!r} is {picture.shape[1]}x{picture.shape[0]}, not the size of {box_name}")
    return picture


def _bar(data: object, key: str, size: tuple[int, int]) -> BarSpec:
    entry = _entry(data, key, key)

    def value(part: str) -> object:
        return _entry(entry, part, f"{key}.{part}")

    box = _box(value("number_box"), f"{key}.number_box", size)
    x0, x1 = _integers(value("bar_x"), f"{key}.bar_x", 2)
    zero, full = _integers(value("scale"), f"{key}.scale", 2)
    if not zero <= x0 < x1 <= size[0]:
        raise _Wrong(f"{key}.bar_x: ({x0}, {x1}) does not lie between the scale's start and the picture's width")
    if not x1 <= full <= size[0]:
        raise _Wrong(f"{key}.scale: ({zero}, {full}) does not hold the columns of bar_x")
    rows = _integers(value("bar_rows"), f"{key}.bar_rows", 2)
    if max(rows) >= size[1]:
        raise _Wrong(f"{key}.bar_rows: {rows} is below the picture")
    return BarSpec(box, (x0, x1), (zero, full), (rows[0], rows[1]), _integer(value("fill"), f"{key}.fill", 1, 255))


def _font(data: object, name: str, height: int) -> Font:
    if not isinstance(data, dict) or not data:
        raise _Wrong(f"{name}: no glyphs")
    font: list[Glyph] = []
    for char, variants in data.items():
        if len(char) != 1 or not isinstance(variants, list) or not variants:
            raise _Wrong(f"{name}: {char!r} is not one character with a list of shapes")
        for shape in variants:
            try:
                made = glyph(char, shape)
            except (ValueError, AttributeError) as error:
                raise _Wrong(f"{name}: {char!r}: {error}") from error
            if made.rows.shape[0] != height:
                raise _Wrong(f"{name}: {char!r} has {made.rows.shape[0]} rows, its box {height}")
            font.append(made)
    return tuple(font)


def _gauges(data: object, size: tuple[int, int]) -> dict[str, dict[str, GaugeSpec]]:
    if not isinstance(data, dict):
        raise _Wrong("gauges: not a table of classes")
    gauges: dict[str, dict[str, GaugeSpec]] = {}
    for class_key, skills in data.items():
        if not isinstance(skills, dict):
            raise _Wrong(f"gauges.{class_key}: not a table of skills")
        gauges[class_key] = {}
        for skill, entry in skills.items():
            name = f"gauges.{class_key}.{skill}"
            axis = _entry(entry, "axis", f"{name}.axis")
            if axis not in ("x", "y"):
                raise _Wrong(f"{name}.axis: {axis!r} is not 'x' or 'y'")
            gauges[class_key][skill] = GaugeSpec(_box(_entry(entry, "box", f"{name}.box"), f"{name}.box", size), axis,
                                                 _integer(_entry(entry, "fill", f"{name}.fill"), f"{name}.fill", 1, 255))
    return gauges


def _masks(data: object, size: tuple[int, int]) -> dict[str, tuple[Box, ...]]:
    if not isinstance(data, dict):
        raise _Wrong("masks: not a table of classes")
    masks: dict[str, tuple[Box, ...]] = {}
    for key, boxes in data.items():
        if not isinstance(boxes, list):
            raise _Wrong(f"masks.{key}: not a list of boxes")
        masks[key] = tuple(_box(box, f"masks.{key}", size) for box in boxes)
    for key in masks:
        hidden = np.zeros((size[1], size[0]), bool)
        for x1, y1, x2, y2 in (*masks.get("all", ()), *masks[key]):
            hidden[y1:y2, x1:x2] = True
        if hidden.mean() > MASKED_MAX:
            raise _Wrong(f"masks.{key}: {hidden.mean():.1%} of the game picture is masked, more than {MASKED_MAX:.0%}")
    return masks


def _title_states(data: object) -> tuple[TitleState, ...]:
    if not isinstance(data, list) or not data:
        raise _Wrong("title_states: not a list of states")
    states = []
    for entry in data:
        levels = []
        for part in ("bar", "caption"):
            name = f"title_states.{part}"
            low, high = _integers(_entry(entry, part, name), name, 2)
            if not low <= high <= 255:
                raise _Wrong(f"{name}: ({low}, {high}) is not a range of levels from 0 to 255")
            levels.append((low, high))
        active = _entry(entry, "active", "title_states.active")
        if not isinstance(active, bool):
            raise _Wrong(f"title_states.active: {active!r} is not true or false")
        states.append(TitleState(levels[0], levels[1], active))
    return tuple(states)


def _layout(data: object, folder: Path) -> HudLayout:
    def value(key: str) -> object:
        return _entry(data, key, key)

    size = _integers(value("size"), "size", 2)
    size = size[0], size[1]
    landmark_box = _box(value("landmark_box"), "landmark_box", size)
    landmark = _picture(folder, value("landmark"), "landmark", landmark_box, "landmark_box")
    mask = _picture(folder, value("landmark_mask"), "landmark_mask", landmark_box, "landmark_box")[:, :, 0] > 127
    if not mask.any():
        raise _Wrong("landmark_mask: no pixel is set")
    share = value("landmark_min")
    if not isinstance(share, (int, float)) or isinstance(share, bool) or not 0 < share <= 1:
        raise _Wrong(f"landmark_min: {share!r} is not a part from 0 to 1")
    hp, mp, exp = (_bar(data, key, size) for key in ("hp", "mp", "exp"))
    level_box = _box(value("level_box"), "level_box", size)
    fonts = value("fonts")
    heights = {"hpmp": hp.number_box[3] - hp.number_box[1], "exp": exp.number_box[3] - exp.number_box[1],
               "level": level_box[3] - level_box[1]}
    loaded = {name: _font(_entry(fonts, name, f"fonts.{name}"), f"fonts.{name}", height)
              for name, height in heights.items()}
    for name, chars in NEEDED.items():
        missing = set(chars) - {g.char for g in loaded[name]}
        if missing:
            raise _Wrong(f"fonts.{name}: no shape of {', '.join(map(repr, sorted(missing)))}")
    if mp.number_box[3] - mp.number_box[1] != heights["hpmp"]:
        raise _Wrong("mp.number_box: not as high as the hp one, which shares its font")
    exact = value("exact_boxes")
    if not isinstance(exact, list) or not exact:
        raise _Wrong("exact_boxes: not a list of boxes")
    minimap_dy = _integers(value("minimap_dy"), "minimap_dy")
    title_h = _integer(value("title_h"), "title_h", 1)
    caption_box = _box(value("title_caption_box"), "title_caption_box", (size[0], title_h))
    caption = _picture(folder, value("title_caption"), "title_caption", caption_box, "title_caption_box")[:, :, 0]
    if caption.min() > 0 or caption.max() < 255:
        raise _Wrong("title_caption: it needs pixels without ink (0) and full ones (255)")
    flat_box = _box(value("title_flat_box"), "title_flat_box", (size[0], title_h))
    if (flat_box[2] - flat_box[0]) % TITLE_BLOCK_W:
        raise _Wrong(f"title_flat_box: its width is not a multiple of {TITLE_BLOCK_W}")
    return HudLayout(
        size=size, title_h=title_h, minimap_dx=_integer(value("minimap_dx"), "minimap_dx"),
        minimap_dy=minimap_dy, landmark_box=landmark_box, landmark=landmark, landmark_mask=mask,
        landmark_tol=_integer(value("landmark_tol"), "landmark_tol", 0, 255), landmark_min=share, hp=hp, mp=mp, exp=exp,
        level_box=level_box, white_min=_integer(value("white_min"), "white_min", 1, 255),
        level_white_min=_integer(value("level_white_min"), "level_white_min", 1, 255), fonts=loaded,
        exact_boxes=tuple(_box(box, "exact_boxes", size) for box in exact), gauges=_gauges(value("gauges"), size),
        masks=_masks(value("masks"), size), title_caption_box=caption_box, title_caption=caption,
        title_flat_box=flat_box, title_states=_title_states(value("title_states")))


def load_layout(path: Path) -> Result[HudLayout, str]:
    """The layout of a data file, checked: the files, the sizes, the glyph tables, every box inside the game picture.
    `Failure` names the file and the entry."""
    path = Path(path)
    try:
        return Success(_layout(json.loads(path.read_text(encoding="utf-8")), path.parent))
    except (OSError, ValueError, _Wrong) as error:
        return Failure(f"{path}: {error}")


def find_game(picture: np.ndarray, layout: HudLayout) -> tuple[int, int] | None:
    """The top left of the game picture inside a saved picture (the whole monitor, or a cut with its title bar), found
    by the landmark; None when it is not there."""
    left, top, right, bottom = layout.landmark_box
    if picture.shape[0] < bottom - top or picture.shape[1] < right - left:
        return None
    mask = cv2.merge([layout.landmark_mask.astype(np.uint8) * 255] * 3)
    difference = cv2.matchTemplate(picture, layout.landmark, cv2.TM_SQDIFF, mask=mask)
    difference[~np.isfinite(difference)] = np.inf
    best = cv2.minMaxLoc(difference)[2]
    x, y = best[0] - left, best[1] - top
    width, height = layout.size
    game = picture[y:y + height, x:x + width]
    if x < 0 or y < 0 or game.shape[:2] != (height, width) or layout.landmark_score(game) < layout.landmark_min:
        return None
    return x, y


def _pictures(paths: Sequence[str]) -> list[Path]:
    return [file for path in map(Path, paths) for file in (sorted(path.glob("*.png")) if path.is_dir() else [path])]


def _new_variants(on: np.ndarray, level: str, font: Font) -> tuple[list[Glyph], str | None]:
    """The shapes of this level box that the font does not have yet; or why nothing can be learnt from it."""
    shapes = runs(on)
    if len(shapes) != len(level):
        return [], f"{len(shapes)} shapes in the level box, the level {level} has {len(level)} digits"
    new = []
    for shape, digit in zip(shapes, level):
        near = {g.char for g in font if g.rows.shape == shape.shape and np.count_nonzero(g.rows != shape)
                <= LEVEL_MAX_DIFF}
        if near - {digit}:
            return [], f"the shape given as {digit} reads as {', '.join(sorted(near - {digit}))}"
        if not near:
            new.append(Glyph(digit, shape.copy()))
    return new, None


def _dumps(data: object) -> str:
    text = json.dumps(data, indent=1)
    return re.sub(r"\[[\s\d,]+\]", lambda m: "[" + " ".join(m[0][1:-1].split()) + "]", text) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.screen.layout", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    learn = commands.add_parser("learn", help="add a shape of a level digit")
    learn.add_argument("pictures", nargs="+", help="PNG files or folders of them, each showing the game")
    learn.add_argument("--level", type=int, required=True, help="the level the pictures show")
    learn.add_argument("--layout", type=Path, default=DEFAULT_LAYOUT)
    learn.add_argument("--crop-dir", type=Path, default=Path("."), help="where the level box is written to look at")
    learn.add_argument("--write", action="store_true", help="write the new shapes into the layout file")
    args = parser.parse_args(argv)

    loaded = load_layout(args.layout)
    if isinstance(loaded, Failure):
        print(loaded.failure())
        return 1
    layout = loaded.unwrap()
    font = layout.fonts["level"]
    failed = False
    added: list[Glyph] = []
    for path in _pictures(args.pictures):
        picture = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if picture is None:
            print(f"{path}: cannot be read")
            failed = True
            continue
        origin = find_game(picture, layout)
        if origin is None:
            print(f"{path}: the game's HUD was not found")
            failed = True
            continue
        x1, y1, x2, y2 = layout.level_box
        box = picture[origin[1] + y1:origin[1] + y2, origin[0] + x1:origin[0] + x2]
        args.crop_dir.mkdir(parents=True, exist_ok=True)
        crop = args.crop_dir / f"{path.stem}-level.png"
        cv2.imwrite(str(crop), cv2.resize(box, None, fx=8, fy=8, interpolation=cv2.INTER_NEAREST))
        new, why = _new_variants(lit(box, layout.level_white_min), str(args.level), (*font, *added))
        if why is not None:
            print(f"{path}: {why} ({crop})")
            failed = True
            continue
        for made in new:
            print(f"{path}: a new variant of {made.char} ({crop}): {picture_of(made.rows)}")
            added.append(made)
    if added and args.write:
        data = json.loads(args.layout.read_text(encoding="utf-8"))
        for made in added:
            data["fonts"]["level"].setdefault(made.char, []).append(picture_of(made.rows))
        args.layout.write_text(_dumps(data), encoding="utf-8", newline="\n")
        print(f"wrote {len(added)} shapes to {args.layout}")
    elif added:
        print("nothing written: look at the crops, then run again with --write")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
