"""The dot scorer (Feature D plan Task 3): how well `find_dots` does on positive and negative minimap frames.

    python -m src.watch.harness.eval_dots --positives <folder> --negatives <list file>

`--positives` holds one subfolder per class, named like its `DOT_CLASSES` row (`stranger`, `party`); every PNG below a
class folder is one positive frame of that class (a hit is at least one dot of that class in it). `--negatives` is a text
file of folders, one absolute path per line; every `frame_*.png` directly in a listed folder is one negative frame. It
prints, per class, the positive frames hit and the 5 frames with the fewest dots; for the negatives the frames scanned,
the frames with a counted dot (`dots.counted`) and with a dot of any class, each with its 5 worst frames and their dots;
the HSV ranges and sizes of the dots found (for tuning the constants in `dots.py`); then one `PASS` or `FAIL` line per
class, `negatives` (no counted dot on any negative frame) and `negatives (all classes)` (no dot of any class: each
negative frame holds only the player's own marker, so a party or stranger dot there is the orange diamond or map art, the
own-marker check of the plan's Review Focus 8). Exit 0 when every line passes, 1 when one fails, 2 when the setup is
wrong (below): the message names the folder or file, and no verdict is printed.

The scorer sends no key, reads no screen and opens no OpenCV window (`tests/test_anti_cheat_names.py` bans the window
calls, comments included): it reads PNG files, one at a time (thousands of frames do not fit in memory at once). It
reads `dots.DOT_CLASSES` and `dots.COUNTED` when it runs, and passes the classes to `find_dots` explicitly: that
function's own default is bound when `dots.py` is loaded, so patching `DOT_CLASSES` does not reach a call that passes
no classes (PD198-R2 m1).

Where the plan is silent:
- A setup that would score nothing is exit 2, not a PASS over zero frames: a `--positives` folder with no class folder,
  a `DOT_CLASSES` row with no class folder (every row is scored, in `DOT_CLASSES` order, so exit 0 never passes a class
  that was not scored; PD198-R3-EXIT2), an empty list file, an empty or missing listed folder (a run folder instead of its
  `frames` folder finds no frame, since the glob does not recurse; PD197-T1), and a PNG that cannot be read (it is never
  scored as a clean negative). The folder and list checks run before the first frame is scored; an unreadable PNG is found
  only when it is loaded, after the frames before it were scored, but the report is printed at the end, so an exit-2 run
  prints no verdict (PD198-R3 m1).
- The list file is read as UTF-8 with or without a BOM, blank lines skipped.
- The HSV ranges of a dot are those of the pixels of the blob it was found as: the same class mask and 8-connected
  components as `find_dots`, matched by centroid. They are kept apart for the dots on positive and on negative frames.
"""

import argparse
import sys
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.watch import dots
from src.watch.dots import Dot, DotClass

WORST = 5  # frames listed per "fewest dots" and "worst" list


def load_frame(path: Path) -> np.ndarray | None:
    """One PNG as the RGB uint8 H x W x 3 frame `find_dots` takes (any alpha dropped), or None when it cannot be read."""
    bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
    return None if bgr is None else cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)


@dataclass(frozen=True)
class _Inputs:
    positives: list[tuple[str, list[Path]]]  # class name and its PNG files, in DOT_CLASSES order
    negative_folders: int
    negatives: list[Path]  # every frame of every listed folder


def _find_positives(root: Path, classes: Sequence[DotClass]) -> Result[list[tuple[str, list[Path]]], str]:
    if not root.is_dir():
        return Failure(f"--positives folder not found: {root}")
    folders = {p.name: p for p in root.iterdir() if p.is_dir()}
    if not folders:
        return Failure(f"{root} has no class folder (one subfolder per class, named like its DOT_CLASSES row)")
    known = [c.name for c in classes]
    for name, folder in sorted(folders.items()):
        if name not in known:
            return Failure(f"{folder}: no DOT_CLASSES row is named {name!r} (rows: {', '.join(known)}); a colour measured "
                           "for a class with no row stays under data/watch/measure/, not --positives")
    found: list[tuple[str, list[Path]]] = []
    for name in known:
        if name not in folders:
            return Failure(f"{root / name}: not found; DOT_CLASSES row {name!r} has no class folder under --positives "
                           "(every row is scored)")
        files = sorted(p for p in folders[name].rglob("*") if p.is_file() and p.suffix.lower() == ".png")
        if not files:
            return Failure(f"{folders[name]}: no PNG frame for class {name!r}")
        found.append((name, files))
    return Success(found)


def _find_negatives(list_file: Path) -> Result[tuple[int, list[Path]], str]:
    if not list_file.is_file():
        return Failure(f"--negatives list file not found: {list_file}")
    try:
        lines = list_file.read_text(encoding="utf-8-sig").splitlines()
    except (OSError, UnicodeDecodeError) as e:
        return Failure(f"cannot read {list_file}: {e}")
    folders = [Path(text) for line in lines if (text := line.strip())]
    if not folders:
        return Failure(f"{list_file} lists no folder")
    frames: list[Path] = []
    for folder in folders:
        if not folder.is_dir():
            return Failure(f"listed negatives folder not found: {folder}")
        files = sorted(folder.glob("frame_*.png"))
        if not files:
            return Failure(f"listed negatives folder holds no frame_*.png: {folder} (list a run's frames folder, not the run "
                           "folder)")
        frames += files
    return Success((len(folders), frames))


def _inputs(positives: Path, list_file: Path, classes: Sequence[DotClass]) -> Result[_Inputs, str]:
    found_positives = _find_positives(positives, classes)
    if not is_successful(found_positives):
        return Failure(found_positives.failure())
    found_negatives = _find_negatives(list_file)
    if not is_successful(found_negatives):
        return Failure(found_negatives.failure())
    folder_count, frames = found_negatives.unwrap()
    return Success(_Inputs(found_positives.unwrap(), folder_count, frames))


def _dot_pixels(hsv: np.ndarray, cls: DotClass, dot: Dot) -> np.ndarray:
    """The HSV pixels of the blob that `dot` was found as: `find_dots`' class mask and 8-connected components, matched by
    centroid (the same computation, so the floats are equal)."""
    mask = None
    for lo, hi in cls.ranges:
        part = cv2.inRange(hsv, np.array(lo, np.uint8), np.array(hi, np.uint8))
        mask = part if mask is None else cv2.bitwise_or(mask, part)
    if mask is not None:
        count, labels, _, centroids = cv2.connectedComponentsWithStats(mask, connectivity=8)
        for i in range(1, count):
            if centroids[i][0] == dot.x and centroids[i][1] == dot.y:
                return hsv[labels == i]
    return np.empty((0, 3), np.uint8)


@dataclass
class _Ranges:
    """Running H, S, V (of the dots' pixels) and width, height, area ranges of the dots of one class."""
    n: int = 0
    lo: list[int] = field(default_factory=lambda: [10**6] * 6)
    hi: list[int] = field(default_factory=lambda: [-1] * 6)

    def add(self, pixels: np.ndarray, dot: Dot) -> None:
        values = [dot.w, dot.h, dot.area]
        lo = [int(c) for c in pixels.min(axis=0)] if len(pixels) else [10**6] * 3
        hi = [int(c) for c in pixels.max(axis=0)] if len(pixels) else [-1] * 3
        self.lo = [min(a, b) for a, b in zip(self.lo, lo + values)]
        self.hi = [max(a, b) for a, b in zip(self.hi, hi + values)]
        self.n += 1

    def text(self) -> str:
        names = ("H", "S", "V", "w", "h", "area")
        return f"n={self.n}, " + ", ".join(f"{name} {lo}-{hi}" for name, lo, hi in zip(names, self.lo, self.hi))


def _note(ranges: dict[str, _Ranges], rgb: np.ndarray, found: Sequence[Dot], rows: dict[str, DotClass]) -> None:
    if not found:
        return
    hsv = cv2.cvtColor(rgb, cv2.COLOR_RGB2HSV)
    for dot in found:
        ranges.setdefault(dot.cls, _Ranges()).add(_dot_pixels(hsv, rows[dot.cls], dot), dot)


def _describe(found: Sequence[Dot]) -> str:
    return "; ".join(f"{d.cls} ({d.x:.1f}, {d.y:.1f}) {d.w}x{d.h} area {d.area}" for d in found)


def _ranges_lines(title: str, ranges: dict[str, _Ranges], order: Sequence[str]) -> list[str]:
    lines = [title]
    lines += [f"  {name}: {ranges[name].text()}" for name in order if name in ranges] or ["  none"]
    return lines


def _unreadable(path: Path) -> Failure[str]:
    return Failure(f"cannot read frame {path}")


def _score(inputs: _Inputs, classes: tuple[DotClass, ...]) -> Result[tuple[list[str], bool], str]:
    """Score every frame, one at a time, and return the report lines and whether every line passed."""
    rows = {c.name: c for c in classes}
    order = [c.name for c in classes]
    lines: list[str] = []
    verdicts: list[tuple[str, bool]] = []
    positive_ranges: dict[str, _Ranges] = {}
    negative_ranges: dict[str, _Ranges] = {}

    lines.append("positives")
    for name, files in inputs.positives:
        per_frame: list[tuple[int, Path]] = []  # this class's dots in each frame
        for path in files:
            rgb = load_frame(path)
            if rgb is None:
                return _unreadable(path)
            found = dots.find_dots(rgb, classes=classes)
            per_frame.append((sum(1 for d in found if d.cls == name), path))
            _note(positive_ranges, rgb, found, rows)
        hit = sum(1 for n, _ in per_frame if n > 0)
        lines.append(f"{name}: {hit}/{len(per_frame)} frames hit")
        fewest = sorted(per_frame, key=lambda t: (t[0], str(t[1])))[:WORST]
        lines += [f"  fewest {name} dots: {path}: {n} {name} dots" for n, path in fewest]
        verdicts.append((name, hit == len(per_frame)))

    counted_dots: list[tuple[Path, list[Dot]]] = []  # negative frames with a counted dot
    any_dots: list[tuple[Path, list[Dot]]] = []  # negative frames with a dot of any class
    for path in inputs.negatives:
        rgb = load_frame(path)
        if rgb is None:
            return _unreadable(path)
        found = dots.find_dots(rgb, classes=classes)
        if found:
            any_dots.append((path, found))
            if dots.counted(found):
                counted_dots.append((path, dots.counted(found)))
        _note(negative_ranges, rgb, found, rows)
    lines.append(f"negatives: {len(inputs.negatives)} frames scanned from {inputs.negative_folders} listed folder(s); "
                 f"counted classes: {', '.join(sorted(dots.COUNTED))}")
    lines.append(f"  frames with a counted dot: {len(counted_dots)}")
    lines.append(f"  frames with a dot of any class: {len(any_dots)}")
    for title, bad in (("worst counted", counted_dots), ("worst, all classes", any_dots)):
        lines += [f"  {title}: {path}: {_describe(found)}"
                  for path, found in sorted(bad, key=lambda t: (-len(t[1]), str(t[0])))[:WORST]]
    verdicts.append(("negatives", not counted_dots))
    verdicts.append(("negatives (all classes)", not any_dots))

    lines += _ranges_lines("dots found in positive frames (HSV of their pixels, bounding-box size, area)",
                           positive_ranges, order)
    lines += _ranges_lines("dots found in negative frames", negative_ranges, order)
    lines += [f"{name} {'PASS' if ok else 'FAIL'}" for name, ok in verdicts]
    return Success((lines, all(ok for _, ok in verdicts)))


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.watch.harness.eval_dots",
        description="Score the dot finder on positive and negative minimap frames. Sends no key, reads no screen.")
    parser.add_argument("--positives", type=Path, required=True,
                        help="folder with one subfolder per class (stranger, party), each holding PNG frames")
    parser.add_argument("--negatives", type=Path, required=True,
                        help="text file listing folders, one absolute path per line, each holding frame_*.png")
    args = parser.parse_args(argv)

    classes = dots.DOT_CLASSES  # read now, and passed to find_dots below
    scored = _inputs(args.positives, args.negatives, classes).bind(lambda inputs: _score(inputs, classes))
    if not is_successful(scored):
        print(f"error: {scored.failure()}", file=sys.stderr)
        return 2
    lines, passed = scored.unwrap()
    print("\n".join(lines))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
