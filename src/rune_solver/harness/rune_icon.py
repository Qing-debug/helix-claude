"""Rune icon template tool (plan task C12): the rune's minimap icon cut from real frames, and draft spawn labels.

    python -m src.rune_solver.harness.rune_icon sheets --frames DIR [--frames DIR ...] --out data/runes/spawn/<set> [--scale 4]
    python -m src.rune_solver.harness.rune_icon cut    --set data/runes/spawn/<set> --out assets/rune [--replace]
    python -m src.rune_solver.harness.rune_icon draft  --set data/runes/spawn/<set> --icon assets/rune

Run from the repo root. Relative paths are taken from the repo root. None of the commands sends a key, and nothing is
written under `--frames`.

`sheets` crops the minimap out of every frame (`load_minimaps`) and writes the set: `minimaps/NNNNN.png` (BGR crops, ids
numbered from 00000 in reader order), `index.csv` (`id,source,map,frame_w,frame_h,crop_w,crop_h,native,char_x,char_y`;
`native` is `true`/`false`, the character position is blank when it was not found), `uncroppable.csv` (`source,reason`)
and `sheets/sheet_NN.png` for the by-eye step (native crops first, then the rest, each group by map). The by-eye step
writes `icon_boxes.json` (`{id: [x1, y1, x2, y2]}`, x2 and y2 exclusive) into the set. The first box in that file is the
reference the others are aligned to, so put a box without the character's dot over the icon first.

`cut` turns the boxes into `rune.png`, `rune_mask.png` and `SOURCE.json`; `draft` labels every crop of the set by the
icon's colour, independently of the matcher in `spawn.py` (it mirrors `src/route/harness/detection_check.py`'s draft and
does not import from it), writing `labels_draft.json` and `labels_draft_sheets/`. Hong's corrected file is `labels.json`;
nothing here writes it.

Exit codes: 0 done; 2 could not run (bad arguments, a path outside `data/`, unreadable input, a file that would be
overwritten, `cut`'s refusals). Errors are `Failure` values; the message goes to stderr.

Imports: `crop_minimap` imports `vision_helper_lib` inside the function (plan hard rule 5), so this module loads anywhere.
"""

import argparse
import csv
import io
import json
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Literal

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.route.character import CharacterLocator
from src.route.harness.detection_check import crop_minimap
from src.route.harness.record_minimap import INDEX_NAME

Label = tuple[int, int] | Literal["absent"] | None

_REPO = Path(__file__).resolve().parents[3]
_CHR = _REPO / "assets" / "chr"

IMAGE_SUFFIXES = (".png", ".jpg")
INDEX_COLUMNS = ("id", "source", "map", "frame_w", "frame_h", "crop_w", "crop_h", "native", "char_x", "char_y")
SET_NAMES = ("minimaps", "index.csv", "uncroppable.csv", "sheets")  # what `sheets` writes into a set
CUT_FILES = ("rune.png", "rune_mask.png", "SOURCE.json")
LABELS_DRAFT = "labels_draft.json"
DRAFT_SHEETS = "labels_draft_sheets"

SHEET_CELLS = 20       # crops per `sheets` sheet
SHEET_COLUMNS = 4
DEFAULT_SCALE = 4      # `sheets` zoom, nearest-neighbour
CAPTION_H = 24         # px above each cell for its caption
DRAFT_SHEET_CELLS = 50
DRAFT_COLUMNS = 5
DRAFT_SCALE = 8
CROSS_ARM = 12         # px of the draft cross on each side of the label
CROSS_BGR = (255, 255, 0)  # cyan

MIN_BOXES = 5          # boxes `cut` needs ...
MIN_MAPS = 2           # ... on at least this many maps (only two show the icon uncovered, DES-B5a 2.3)
MAX_SHIFT = 2          # px each box may be moved on each axis to line up with the first
SPREAD_MAX = 24        # a pixel is in the mask when max - min over the cuts is at most this on every channel
MIN_MASK_SHARE = 4     # the mask must keep at least 1 / MIN_MASK_SHARE of the box's pixels

HUE_SLACK = 4          # draft colour range: as src/route/harness/detection_check.py, whose values these copy
SAT_SLACK = 30
VAL_SLACK = 90


@dataclass(frozen=True)
class MinimapCrop:
    source: str                      # repo-relative path of the frame (forward slashes); the path as given if outside the repo
    map: str                         # the source's parent folder relative to its root, or the root's own name
    frame_w: int
    frame_h: int
    crop_w: int
    crop_h: int
    native: bool                     # the character icon was found on the crop (so it is at runtime scale)
    char_xy: tuple[int, int] | None  # where; None when it was not found
    image: np.ndarray = field(compare=False, repr=False)  # the BGR crop


@dataclass(frozen=True)
class Minimaps:
    crops: tuple[MinimapCrop, ...]
    uncroppable: tuple[tuple[str, str], ...]  # (source, reason)


# ---- files -------------------------------------------------------------------------------------------------------------

def _read_image(path: Path, flags: int = cv2.IMREAD_COLOR) -> np.ndarray | None:
    """Through numpy, so a folder name that is not ASCII (maps in other languages) cannot defeat `cv2.imread`."""
    try:
        data = np.fromfile(str(path), dtype=np.uint8)
        return cv2.imdecode(data, flags) if data.size else None
    except (OSError, cv2.error):
        return None


def _write_png(path: Path, image: np.ndarray) -> bool:
    ok, encoded = cv2.imencode(".png", image)
    if not ok:
        return False
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(encoded.tobytes())
    except OSError:
        return False
    return True


def _write_text(path: Path, text: str) -> Result[None, str]:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="")
    except OSError as error:
        return Failure(f"cannot write {path}: {error}")
    return Success(None)


def _display(path: Path, repo_root: Path) -> str:
    """`path` relative to the repo (forward slashes), or as given when it lies outside it."""
    try:
        return path.resolve().relative_to(repo_root.resolve()).as_posix()
    except (ValueError, OSError):
        return path.as_posix()


def _failed(result: Result) -> bool:
    return not is_successful(result)


# ---- the reader --------------------------------------------------------------------------------------------------------

def _image_files(root: Path) -> Result[list[Path], str]:
    if not root.exists():
        return Failure(f"{root} does not exist")
    if not root.is_dir():
        return Failure(f"{root} is not a folder")
    try:
        files = [path for path in root.rglob("*") if path.is_file() and path.suffix.lower() in IMAGE_SUFFIXES]
    except OSError as error:
        return Failure(f"cannot list {root}: {error}")
    if not files:
        return Failure(f"no PNG or JPG image under {root}")
    files.sort(key=lambda path: path.relative_to(root).as_posix())
    return Success(files)


def load_minimaps(roots: Sequence[Path], repo_root: Path | None = None) -> Result[Minimaps, str]:
    """The minimap crop of every `*.png` / `*.jpg` under each root (recursively, sorted by relative path), as BGR.

    A root that holds an `index.jsonl` is a B17 recording (`record_minimap`): its images are minimap crops already and
    are never cropped. Any other image is a full frame, cropped by `crop_minimap`; a frame it refuses is listed in
    `uncroppable` with its reason. A missing root, a root with no image and an image `cv2` cannot read are a `Failure`
    naming the path. The character is looked up by `CharacterLocator` with `assets/chr` and B15's defaults;
    `native` is "it was found" (the chr template is the game's icon at native size, so a crop that matches at 0.95
    or better is at runtime scale). `source` is relative to `repo_root` (default: the repo), the path as given if it
    lies outside it.
    """
    base = _REPO if repo_root is None else repo_root
    locator = CharacterLocator.from_files(_CHR / "chr.png", _CHR / "chr_mask.png")
    if _failed(locator):
        return Failure(locator.failure())
    crops: list[MinimapCrop] = []
    uncroppable: list[tuple[str, str]] = []
    for root in roots:
        files = _image_files(root)
        if _failed(files):
            return Failure(files.failure())
        recording = (root / INDEX_NAME).is_file()
        label = PurePosixPath(_display(root, base))
        for path in files.unwrap():
            rel = path.relative_to(root)
            source = (label / rel.as_posix()).as_posix()
            frame = _read_image(path)
            if frame is None:
                return Failure(f"cannot read the image {path}")
            frame_h, frame_w = frame.shape[:2]
            if recording:
                image = frame
            else:
                cropped = crop_minimap(frame)
                if _failed(cropped):
                    uncroppable.append((source, cropped.failure()))
                    continue
                image = cropped.unwrap()
            found = locator.unwrap().locate(cv2.cvtColor(image, cv2.COLOR_BGR2RGB))
            char_xy = found.unwrap() if is_successful(found) else None
            folder = rel.parent.as_posix()
            crops.append(MinimapCrop(
                source=source, map=(root.name or root.resolve().name) if folder == "." else folder,
                frame_w=frame_w, frame_h=frame_h, crop_w=image.shape[1], crop_h=image.shape[0],
                native=char_xy is not None, char_xy=char_xy, image=image))
    return Success(Minimaps(tuple(crops), tuple(uncroppable)))


# ---- contact sheets ----------------------------------------------------------------------------------------------------

def _compose(cells: Sequence[tuple[np.ndarray, str, tuple[int, int] | None]], columns: int, scale: int) -> np.ndarray:
    """A sheet of `cells` (BGR image, caption, label position to cross or None) in `columns` columns.

    Each image is zoomed by `scale` (nearest-neighbour) under its caption. The caption is drawn in a strip of its own, so
    a long one is cut at the cell's edge instead of running into the next cell.
    """
    cell_w = max(image.shape[1] for image, _, _ in cells) * scale
    cell_h = max(image.shape[0] for image, _, _ in cells) * scale + CAPTION_H
    used = min(columns, len(cells))
    rows = -(-len(cells) // columns)
    sheet = np.zeros((rows * cell_h, used * cell_w, 3), dtype=np.uint8)
    for k, (image, caption, cross) in enumerate(cells):
        big = cv2.resize(image, (image.shape[1] * scale, image.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
        if cross is not None:  # centred on the label's pixel
            cx, cy = cross[0] * scale + scale // 2, cross[1] * scale + scale // 2
            cv2.line(big, (cx - CROSS_ARM, cy), (cx + CROSS_ARM, cy), CROSS_BGR, 1)
            cv2.line(big, (cx, cy - CROSS_ARM), (cx, cy + CROSS_ARM), CROSS_BGR, 1)
        strip = np.zeros((CAPTION_H, cell_w, 3), dtype=np.uint8)
        cv2.putText(strip, caption, (4, CAPTION_H - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        x0, y0 = (k % columns) * cell_w, (k // columns) * cell_h
        sheet[y0:y0 + CAPTION_H, x0:x0 + cell_w] = strip
        sheet[y0 + CAPTION_H:y0 + CAPTION_H + big.shape[0], x0:x0 + big.shape[1]] = big
    return sheet


# ---- sheets ------------------------------------------------------------------------------------------------------------

def _csv_text(header: Sequence[str], rows: Sequence[Sequence[object]]) -> str:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(rows)
    return buffer.getvalue()


def _write_set(found: Minimaps, out: Path, scale: int) -> Result[int, str]:
    """Writes the set into `out`; returns the number of sheets. `index.csv` goes last: it is what marks a finished set."""
    crops = found.crops
    ids = [f"{i:05d}" for i in range(len(crops))]
    for ident, crop in zip(ids, crops):
        path = out / "minimaps" / f"{ident}.png"
        if not _write_png(path, crop.image):
            return Failure(f"cannot write {path}")
    order = sorted(range(len(crops)), key=lambda i: (not crops[i].native, crops[i].map, i))
    sheets = 0
    for sheets, start in enumerate(range(0, len(order), SHEET_CELLS), start=1):
        cells = [(crops[i].image, f"{ids[i]} {crops[i].map}", None) for i in order[start:start + SHEET_CELLS]]
        path = out / "sheets" / f"sheet_{sheets - 1:02d}.png"
        if not _write_png(path, _compose(cells, SHEET_COLUMNS, scale)):
            return Failure(f"cannot write {path}")
    written = _write_text(out / "uncroppable.csv", _csv_text(("source", "reason"), found.uncroppable))
    if _failed(written):
        return Failure(written.failure())
    rows = [(ident, crop.source, crop.map, crop.frame_w, crop.frame_h, crop.crop_w, crop.crop_h,
             "true" if crop.native else "false",
             "" if crop.char_xy is None else crop.char_xy[0], "" if crop.char_xy is None else crop.char_xy[1])
            for ident, crop in zip(ids, crops)]
    written = _write_text(out / "index.csv", _csv_text(INDEX_COLUMNS, rows))
    if _failed(written):
        return Failure(written.failure())
    return Success(sheets)


def _cmd_sheets(args: argparse.Namespace, root: Path) -> Result[str, str]:
    out = _inside_data(_abs(args.out, root), root, "--out")
    if _failed(out):
        return Failure(out.failure())
    if args.scale < 1:
        return Failure(f"--scale must be at least 1, got {args.scale}")
    frames = [_abs(path, root) for path in args.frames]
    for folder in frames:
        resolved = folder.resolve()
        if out.unwrap() == resolved or out.unwrap().is_relative_to(resolved):
            return Failure(f"--out {args.out} lies inside --frames {folder}; nothing is written under the frames")
    taken = [name for name in SET_NAMES if (out.unwrap() / name).exists()]
    if taken:
        return Failure(f"{out.unwrap() / taken[0]} already exists, so {args.out} holds a set; delete it to redo")
    found = load_minimaps(frames, root)
    if _failed(found):
        return Failure(found.failure())
    written = _write_set(found.unwrap(), out.unwrap(), args.scale)
    if _failed(written):
        return Failure(written.failure())
    crops = found.unwrap().crops
    native = [crop for crop in crops if crop.native]
    return Success(f"frames {len(crops) + len(found.unwrap().uncroppable)}, croppable {len(crops)}, native {len(native)}, "
                   f"maps with a native crop {len({crop.map for crop in native})}\n"
                   f"set written to {out.unwrap()} (sheets: {written.unwrap()}, uncroppable: {len(found.unwrap().uncroppable)})")


# ---- reading a set -----------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Entry:
    ident: str
    source: str
    map: str


def _read_index(set_dir: Path) -> Result[tuple[_Entry, ...], str]:
    path = set_dir / "index.csv"
    if not path.is_file():
        return Failure(f"{path} not found; run `sheets` first")
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            missing = [column for column in INDEX_COLUMNS if column not in (reader.fieldnames or ())]
            if missing:
                return Failure(f"{path}: missing columns {missing}")
            return Success(tuple(_Entry(row["id"], row["source"], row["map"]) for row in reader))
    except (OSError, UnicodeDecodeError, csv.Error) as error:
        return Failure(f"cannot read {path}: {error}")


def _minimap_path(set_dir: Path, ident: str) -> Path:
    return set_dir / "minimaps" / f"{ident}.png"


# ---- cut ---------------------------------------------------------------------------------------------------------------

Box = tuple[int, int, int, int]


def _read_boxes(path: Path) -> Result[dict[str, Box], str]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:  # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
        return Failure(f"cannot read the boxes {path}: {error}")
    if not isinstance(raw, dict) or not raw:
        return Failure(f"{path}: expected an object {{id: [x1, y1, x2, y2]}} with at least one box")
    bad = [ident for ident, box in raw.items()
           if not (isinstance(box, list) and len(box) == 4 and all(type(c) is int for c in box)
                   and box[0] < box[2] and box[1] < box[3])]
    if bad:
        return Failure(f"{path}: not [x1, y1, x2, y2] (whole numbers, x1 < x2, y1 < y2): {', '.join(bad)}")
    return Success({ident: (box[0], box[1], box[2], box[3]) for ident, box in raw.items()})


def _cut_of(image: np.ndarray, box: Box) -> np.ndarray:
    x1, y1, x2, y2 = box
    return image[y1:y2, x1:x2]


def _fits(image: np.ndarray, box: Box) -> bool:
    return box[0] >= 0 and box[1] >= 0 and box[2] <= image.shape[1] and box[3] <= image.shape[0]


def _aligned(image: np.ndarray, box: Box, reference: np.ndarray) -> Box:
    """`box` moved by up to MAX_SHIFT px on each axis to the shift whose cut is nearest the reference cut.

    "Nearest" is the least `cv2.TM_SQDIFF` (the sum of squared differences), taken exactly in integers; a tie goes to
    the smaller move. A shift that would leave the crop is not tried.
    """
    best: tuple[int, int, int, int, Box] | None = None
    for dy in range(-MAX_SHIFT, MAX_SHIFT + 1):
        for dx in range(-MAX_SHIFT, MAX_SHIFT + 1):
            moved = (box[0] + dx, box[1] + dy, box[2] + dx, box[3] + dy)
            if not _fits(image, moved):
                continue
            diff = _cut_of(image, moved).astype(np.int64) - reference.astype(np.int64)
            key = (int((diff * diff).sum()), abs(dx) + abs(dy), dy, dx, moved)
            if best is None or key[:4] < best[:4]:
                best = key
    assert best is not None  # the unmoved box fits: the caller checked
    return best[4]


def _boxes_json(set_label: str, boxes: dict[str, Box], sources: dict[str, str], mask_px: int, box_px: int) -> str:
    def block(items: dict[str, object]) -> str:
        return ",\n".join(f"  {json.dumps(key)}: {json.dumps(list(value) if isinstance(value, tuple) else value)}"
                          for key, value in items.items())

    return ("{\n" + f' "set": {json.dumps(set_label)},\n "boxes": {{\n{block(dict(boxes))}\n }},\n'
            f' "sources": {{\n{block(dict(sources))}\n }},\n'
            f' "spread_max": {SPREAD_MAX},\n "mask_px": {mask_px},\n "box_px": {box_px}\n' + "}\n")


def cut_icon(set_dir: Path, out: Path, replace: bool, repo_root: Path | None = None) -> Result[str, str]:
    """Cuts the rune icon out of the boxes in `set_dir/icon_boxes.json`; writes `rune.png`, `rune_mask.png`, `SOURCE.json`.

    Everything is checked before the first write. The icon is the per-pixel median (BGR) of the aligned cuts; the mask
    is 255 where every channel's max - min over the cuts is at most SPREAD_MAX, reduced to its largest 8-connected
    component, and it must keep at least a quarter of the box.
    """
    base = _REPO if repo_root is None else repo_root
    existing = [name for name in CUT_FILES if (out / name).exists()]
    if existing and not replace:
        return Failure(f"{out} already holds {', '.join(existing)}; pass --replace to overwrite")
    index = _read_index(set_dir)
    if _failed(index):
        return Failure(index.failure())
    boxes = _read_boxes(set_dir / "icon_boxes.json")
    if _failed(boxes):
        return Failure(boxes.failure())
    entries = {entry.ident: entry for entry in index.unwrap()}
    todo = boxes.unwrap()
    unknown = [ident for ident in todo if ident not in entries]
    if unknown:
        return Failure(f"icon_boxes.json names ids that index.csv does not have: {', '.join(unknown)}")
    maps = {entries[ident].map for ident in todo}
    if len(todo) < MIN_BOXES or len(maps) < MIN_MAPS:
        return Failure(f"need at least {MIN_BOXES} boxes on at least {MIN_MAPS} maps, got {len(todo)} boxes on {len(maps)} maps")
    first_id = next(iter(todo))
    size = (todo[first_id][2] - todo[first_id][0], todo[first_id][3] - todo[first_id][1])
    odd = [f"{ident} is {box[2] - box[0]} x {box[3] - box[1]}" for ident, box in todo.items()
           if (box[2] - box[0], box[3] - box[1]) != size]
    if odd:
        return Failure(f"the boxes must all have one size, the first ({first_id}) is {size[0]} x {size[1]}: {'; '.join(odd)}")
    images: dict[str, np.ndarray] = {}
    for ident in todo:
        path = _minimap_path(set_dir, ident)
        image = _read_image(path)
        if image is None:
            return Failure(f"cannot read the minimap {path}")
        images[ident] = image
    outside = [f"{ident} {list(box)} in a {images[ident].shape[1]} x {images[ident].shape[0]} crop"
               for ident, box in todo.items() if not _fits(images[ident], box)]
    if outside:
        return Failure(f"boxes outside their crop: {'; '.join(outside)}")

    reference = _cut_of(images[first_id], todo[first_id])
    shifted = {first_id: todo[first_id]}
    for ident, box in list(todo.items())[1:]:
        shifted[ident] = _aligned(images[ident], box, reference)
    stack = np.stack([_cut_of(images[ident], box) for ident, box in shifted.items()]).astype(np.int16)
    icon = np.floor(np.median(stack, axis=0) + 0.5).astype(np.uint8)
    agree = ((stack.max(axis=0) - stack.min(axis=0)) <= SPREAD_MAX).all(axis=2)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(agree.astype(np.uint8), connectivity=8)
    mask = np.zeros(agree.shape, dtype=np.uint8)
    if count > 1:
        mask[labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))] = 255
    mask_px, box_px = int(np.count_nonzero(mask)), size[0] * size[1]
    if mask_px * MIN_MASK_SHARE < box_px:
        return Failure(f"the cuts do not agree: check the boxes (the mask keeps {mask_px} of {box_px} px, "
                       f"under 1/{MIN_MASK_SHARE})")

    for name, picture in (("rune.png", icon), ("rune_mask.png", mask)):
        if not _write_png(out / name, picture):
            return Failure(f"cannot write {out / name}")
    sources = {ident: entries[ident].source for ident in shifted}
    written = _write_text(out / "SOURCE.json", _boxes_json(_display(set_dir, base), shifted, sources, mask_px, box_px))
    if _failed(written):
        return Failure(written.failure())
    return Success(f"cut {len(shifted)} boxes on {len(maps)} maps: icon {size[0]} x {size[1]}, mask {mask_px} of {box_px} px; "
                   f"wrote {', '.join(CUT_FILES)} to {out}")


def _cmd_cut(args: argparse.Namespace, root: Path) -> Result[str, str]:
    set_dir = _inside_data(_abs(args.set, root), root, "--set")
    if _failed(set_dir):
        return Failure(set_dir.failure())
    allowed = root / "assets" / "rune"
    out = _abs(args.out, root)
    if out.resolve() != allowed.resolve():
        return Failure(f"--out {args.out} is not {allowed}; the icon goes to assets/rune/ (rune.png, rune_mask.png)")
    return cut_icon(set_dir.unwrap(), out.resolve(), args.replace, root)


# ---- draft -------------------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class _Icon:
    low: np.ndarray        # HSV (OpenCV hue 0-179), per channel
    high: np.ndarray
    min_area: int          # px of a blob worth a candidate: half the icon's own in-range area
    offset: tuple[float, float]  # (w // 2, h // 2) minus the centroid of the icon's own in-range pixels


def _read_icon(icon_dir: Path) -> Result[_Icon, str]:
    icon = _read_image(icon_dir / "rune.png")
    mask = _read_image(icon_dir / "rune_mask.png", cv2.IMREAD_GRAYSCALE)
    if icon is None or mask is None:
        return Failure(f"cannot read rune.png and rune_mask.png in {icon_dir}")
    if mask.shape != icon.shape[:2]:
        return Failure(f"{icon_dir}: rune.png is {icon.shape[1]} x {icon.shape[0]} but rune_mask.png is "
                       f"{mask.shape[1]} x {mask.shape[0]}")
    kept = mask > 0
    inside = cv2.erode(kept.astype(np.uint8), np.ones((3, 3), np.uint8)) > 0  # without the 1-px edge ring
    if not inside.any():
        return Failure(f"the mask in {icon_dir} has no inside to take a colour from")
    hsv = cv2.cvtColor(icon, cv2.COLOR_BGR2HSV)
    hue, sat, val = (hsv[inside][:, channel].astype(int) for channel in range(3))
    low = np.array([max(0, hue.min() - HUE_SLACK), max(0, sat.min() - SAT_SLACK), max(0, val.min() - VAL_SLACK)], dtype=np.uint8)
    high = np.array([min(179, hue.max() + HUE_SLACK), 255, 255], dtype=np.uint8)
    ys, xs = np.nonzero((cv2.inRange(hsv, low, high) > 0) & kept)
    height, width = kept.shape
    return Success(_Icon(low, high, max(1, len(xs) // 2), (width // 2 - float(xs.mean()), height // 2 - float(ys.mean()))))


def _draft_label(image_bgr: np.ndarray, icon: _Icon) -> Label:
    """One blob of the icon's colour: its position; none: "absent"; two or more: None (Hong decides)."""
    in_range = cv2.inRange(cv2.cvtColor(image_bgr, cv2.COLOR_BGR2HSV), icon.low, icon.high)
    count, _, stats, centroids = cv2.connectedComponentsWithStats(in_range, connectivity=8)
    blobs = [i for i in range(1, count) if stats[i, cv2.CC_STAT_AREA] >= icon.min_area]  # component 0 is the background
    if not blobs:
        return "absent"
    if len(blobs) > 1:
        return None
    cx, cy = centroids[blobs[0]]
    return math.floor(cx + icon.offset[0] + 0.5), math.floor(cy + icon.offset[1] + 0.5)  # half up, as the locator's w // 2


def _label_json(label: Label) -> str:
    return json.dumps(list(label) if isinstance(label, tuple) else label)


def draft_set(set_dir: Path, icon_dir: Path) -> Result[str, str]:
    """Labels every crop of the set by the icon's colour; writes the sheets first and `labels_draft.json` last."""
    out = set_dir / LABELS_DRAFT
    if out.exists():
        return Failure(f"{out} already exists; refusing to overwrite it")
    index = _read_index(set_dir)
    if _failed(index):
        return Failure(index.failure())
    icon = _read_icon(icon_dir)
    if _failed(icon):
        return Failure(icon.failure())
    entries = index.unwrap()
    labels: dict[str, Label] = {}
    sheets = 0
    for sheets, start in enumerate(range(0, len(entries), DRAFT_SHEET_CELLS), start=1):  # a chunk at a time: bounded memory
        cells = []
        for entry in entries[start:start + DRAFT_SHEET_CELLS]:
            image = _read_image(_minimap_path(set_dir, entry.ident))
            if image is None:
                return Failure(f"cannot read the minimap {_minimap_path(set_dir, entry.ident)}")
            label = labels[entry.ident] = _draft_label(image, icon.unwrap())
            cells.append((image, f"{entry.ident} {entry.map} {_label_json(label)}", label if isinstance(label, tuple) else None))
        path = set_dir / DRAFT_SHEETS / f"sheet_{sheets - 1:02d}.png"
        if not _write_png(path, _compose(cells, DRAFT_COLUMNS, DRAFT_SCALE)):
            return Failure(f"cannot write {path}")
    text = "{\n" + ",\n".join(f"{json.dumps(ident)}: {_label_json(label)}" for ident, label in labels.items()) + "\n}\n"
    written = _write_text(out, text)
    if _failed(written):
        return Failure(written.failure())
    points = sum(isinstance(label, tuple) for label in labels.values())
    absent = sum(label == "absent" for label in labels.values())
    return Success(f"{len(labels)} draft labels in {out}: {points} [x, y], {absent} absent, {len(labels) - points - absent} null\n"
                   f"contact sheets for Hong to check: {sheets}, in {set_dir / DRAFT_SHEETS}\n"
                   "Next: check the sheets, correct the labels, save the result as labels.json beside the draft.")


def _cmd_draft(args: argparse.Namespace, root: Path) -> Result[str, str]:
    set_dir = _inside_data(_abs(args.set, root), root, "--set")
    if _failed(set_dir):
        return Failure(set_dir.failure())
    return draft_set(set_dir.unwrap(), _abs(args.icon, root))


# ---- the command line --------------------------------------------------------------------------------------------------

def _abs(path: Path, root: Path) -> Path:
    return path if path.is_absolute() else root / path


def _inside_data(path: Path, root: Path, name: str) -> Result[Path, str]:
    """`path` resolved, if it lies inside `root/data` (not `data` itself)."""
    data = (root / "data").resolve()
    resolved = path.resolve()
    if resolved == data or not resolved.is_relative_to(data):
        return Failure(f"{name} {path} is not inside {root / 'data'}; sets and drafts go under the repo's data/ folder")
    return Success(resolved)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.rune_icon",
        description="Rune icon template from real minimaps, and draft spawn labels. Sends no keys. Relative paths are "
                    "taken from the repo root.")
    commands = parser.add_subparsers(dest="command", required=True)
    sheets = commands.add_parser("sheets", help="crop the minimap out of every frame and write a set with contact sheets")
    sheets.add_argument("--frames", type=Path, action="append", required=True,
                        help="a folder of full frames or of a B17 recording; repeat for more; only read")
    sheets.add_argument("--out", type=Path, required=True, help="the set to write, inside the repo's data/ (not overwritten)")
    sheets.add_argument("--scale", type=int, default=DEFAULT_SCALE, help=f"sheet zoom (default {DEFAULT_SCALE})")
    cut = commands.add_parser("cut", help="cut rune.png and rune_mask.png out of the boxes in the set's icon_boxes.json")
    cut.add_argument("--set", type=Path, required=True, help="a set under data/")
    cut.add_argument("--out", type=Path, required=True, help="assets/rune")
    cut.add_argument("--replace", action="store_true", help="overwrite existing rune.png, rune_mask.png and SOURCE.json")
    draft = commands.add_parser("draft", help="write labels_draft.json and sheets for Hong to check")
    draft.add_argument("--set", type=Path, required=True, help="a set under data/")
    draft.add_argument("--icon", type=Path, required=True, help="the folder with rune.png and rune_mask.png (assets/rune)")
    return parser


def run(argv: Sequence[str], repo_root: Path | None = None) -> int:
    """CLI entry. Returns the exit code: 0 done, 2 could not run (the message goes to stderr)."""
    try:
        args = _parser().parse_args(list(argv))
    except SystemExit as stop:  # argparse exits on a bad command line (code 2) and on --help (0)
        return stop.code if isinstance(stop.code, int) else 2
    root = _REPO if repo_root is None else repo_root
    command = {"sheets": _cmd_sheets, "cut": _cmd_cut, "draft": _cmd_draft}[args.command]
    result = command(args, root)
    if _failed(result):
        print(result.failure(), file=sys.stderr)
        return 2
    print(result.unwrap())
    return 0


def main() -> int:
    for stream in (sys.stdout, sys.stderr):  # a map folder in another script must not turn a message into a traceback
        if isinstance(stream, io.TextIOWrapper):  # a swapped-in stream (pytest, a pipe wrapper) may lack reconfigure
            stream.reconfigure(errors="backslashreplace")
    return run(sys.argv[1:])


if __name__ == "__main__":
    raise SystemExit(main())
