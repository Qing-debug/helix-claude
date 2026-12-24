"""Windows of the game that are known by their look, so that they do not end a run (B1b spec 2.7): `assets/hud/windows.json`
with PNG files beside it. A window that no entry fits stays unknown."""
from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path
from typing import Any, Literal, cast

import cv2
import numpy as np
from returns.result import Failure, Result, Success

from src.screen.types import Box

DEFAULT_WINDOWS = Path(__file__).resolve().parents[2] / "assets" / "hud" / "windows.json"
TOL = 24                 # levels in every channel that a pixel of the look may be off
SHARE_MIN = 0.9          # the part of the mask's pixels that must look so
OUTSIDE_MAX = 0.1        # the part of an overlay that may lie outside the found place: else there is something beside it
GROW = 24                # px round the overlay in which the look is searched
PICTURES_MIN, PIXELS_MIN, TEXTURE_MIN = 3, 1500, 10.0      # what `learn` needs
SMALLEST = 200, 150      # px; the smallest window that a run must notice


@dataclass(frozen=True, eq=False)
class KnownWindow:
    name: str
    kind: Literal["known", "death"]
    look: np.ndarray                  # BGR
    mask: np.ndarray                  # bool: the pixels that were the same in every picture it was learned from
    seen_at: Box                      # game px; for the reader only
    recording: str
    added: str

    @cached_property
    def _half(self) -> tuple[np.ndarray, np.ndarray]:
        """The grey look at half size and the weight of each of its px."""
        return _halved(cv2.cvtColor(self.look, cv2.COLOR_BGR2GRAY)), _halved(self.mask.astype(np.float32))

    def place_in(self, picture: np.ndarray) -> tuple[int, int] | None:
        """Top left of the look in the picture; None when it is not there. The half-size picture says where to look, the
        full-size one whether it is there."""
        h, w = self.mask.shape
        if picture.shape[0] < h or picture.shape[1] < w:
            return None
        look, weights = self._half
        grey = _halved(cv2.cvtColor(picture, cv2.COLOR_BGR2GRAY))
        x, y = cv2.minMaxLoc(cv2.matchTemplate(grey, look, cv2.TM_SQDIFF, mask=weights))[2]
        share, place = max((self._share_at(picture, at), at) for dx in (-1, 0, 1) for dy in (-1, 0, 1)
                           if min(at := (2 * x + dx, 2 * y + dy)) >= 0)
        return place if share >= SHARE_MIN else None

    def _share_at(self, picture: np.ndarray, at: tuple[int, int]) -> float:
        """The part of the mask's px that look like the look with its top left at `at`."""
        (x, y), (h, w) = at, self.mask.shape
        cut = picture[y:y + h, x:x + w]
        if cut.shape != self.look.shape:
            return 0.0
        alike = cv2.inRange(cv2.absdiff(cut, self.look), np.zeros(3), np.full(3, float(TOL)))
        return cv2.countNonZero(cv2.bitwise_and(alike, alike, mask=self.mask.astype(np.uint8))) / int(self.mask.sum())


def _halved(picture: np.ndarray) -> np.ndarray:
    h, w = picture.shape[:2]
    return cv2.resize(picture[:h // 2 * 2, :w // 2 * 2], (w // 2, h // 2), interpolation=cv2.INTER_AREA)


@dataclass(frozen=True)
class KnownWindows:
    entries: tuple[KnownWindow, ...] = ()

    def at(self, game: np.ndarray, box: Box) -> KnownWindow | None:
        """The entry that the overlay at `box` (game px) shows, when hardly anything of the overlay lies outside of it."""
        x1, y1, x2, y2 = box
        area = (x2 - x1) * (y2 - y1)
        for entry in self.entries:
            h, w = entry.mask.shape
            if w * h < (1 - OUTSIDE_MAX) * area:
                continue
            # An overlay may be smaller than its window (the finder leaves out what looks like the world behind it).
            left, top = max(0, min(x1, x2 - w) - GROW), max(0, min(y1, y2 - h) - GROW)
            place = entry.place_in(game[top:max(y2, y1 + h) + GROW, left:max(x2, x1 + w) + GROW])
            if place is None:
                continue
            x, y = left + place[0], top + place[1]
            inside = max(0, min(x2, x + w) - max(x1, x)) * max(0, min(y2, y + h) - max(y1, y))
            if area - inside <= OUTSIDE_MAX * area:
                return entry
        return None


def load_windows(path: Path) -> Result[KnownWindows, str]:
    """`Failure` names the file and the entry."""
    where = "windows"
    try:
        entries = []
        for number, item in enumerate(json.loads(path.read_text(encoding="utf-8"))["windows"]):
            where = f"entry {number + 1}"
            where = f"entry {item['name']}"
            entries.append(_entry(item, path.parent))
        return Success(KnownWindows(tuple(entries)))
    except (OSError, ValueError, KeyError, TypeError) as error:
        return Failure(f"{path}: {where}: {type(error).__name__}: {error}")


def _entry(item: dict[str, Any], folder: Path) -> KnownWindow:
    look, mask = cv2.imread(str(folder / item["look"])), cv2.imread(str(folder / item["mask"]), cv2.IMREAD_GRAYSCALE)
    if look is None or mask is None:
        raise ValueError(f"{item['look']} or {item['mask']} is missing or cannot be read")
    if item["kind"] not in ("known", "death"):
        raise ValueError(f"kind {item['kind']!r} is neither known nor death")
    if look.shape[:2] != mask.shape or list(mask.shape[::-1]) != item["size"]:
        raise ValueError(f"the pictures are not {item['size']} px")
    if (mask > 127).sum() < PIXELS_MIN:
        raise ValueError(f"fewer than {PIXELS_MIN} px in the mask")
    return KnownWindow(item["name"], item["kind"], look, mask > 127, cast(Box, tuple(item["seen_at"])), item["recording"],
                       item["added"])


def learn(games: Sequence[np.ndarray], box: Box, *, name: str, kind: Literal["known", "death"], recording: str, added: str,
          known: KnownWindows, never: Sequence[np.ndarray]) -> Result[KnownWindow, str]:
    """An entry from game pictures that show the window at `box`, best at several times with another world behind it: what
    the pictures have in common is the mask. `never`: the Lie Detector's pictures, which no entry may fit."""
    if len(games) < PICTURES_MIN:
        return Failure(f"{len(games)} pictures, at least {PICTURES_MIN} are needed")
    x1, y1, x2, y2 = box
    cuts = np.stack([game[y1:y2, x1:x2] for game in games])
    mask = (cuts.max(axis=0).astype(np.int16) - cuts.min(axis=0)).max(axis=2) <= TOL
    look = np.median(cuts, axis=0).astype(np.uint8)
    if mask.sum() < PIXELS_MIN:
        return Failure(f"only {int(mask.sum())} px are the same in all pictures, at least {PIXELS_MIN} are needed")
    if cv2.cvtColor(look, cv2.COLOR_BGR2GRAY)[mask].std() < TEXTURE_MIN:
        return Failure("the look has one colour: it would fit too much")
    (h, w), sums = mask.shape, cv2.integral(mask.astype(np.uint8))
    w, h = min(w, SMALLEST[0]), min(h, SMALLEST[1])
    if (sums[h:, w:] - sums[:-h, w:] - sums[h:, :-w] + sums[:-h, :-w]).min() <= (1 - SHARE_MIN) * mask.sum():
        return Failure(f"a window of {SMALLEST[0]}x{SMALLEST[1]} px could lie over it and take its name: too few px are the "
                       "same in all pictures in some part of it, or it is too large")
    entry = KnownWindow(name, kind, look, mask, box, recording, added)
    if any(entry.place_in(picture) is not None for picture in never):
        return Failure("it fits a picture of the Lie Detector")
    for other in known.entries:
        if other.name == name or entry.place_in(_wide(other.look)) or other.place_in(_wide(look)):
            return Failure(f"it is the entry {other.name}")
    return Success(entry)


def _wide(look: np.ndarray) -> np.ndarray:
    """The look with a black border of its own size, so that a larger one can be searched in it."""
    h, w = look.shape[:2]
    return cv2.copyMakeBorder(look, h, h, w, w, cv2.BORDER_CONSTANT)


def add_window(path: Path, entry: KnownWindow) -> None:
    """Writes the entry's two pictures beside the file and the entry into it."""
    data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"windows": []}
    look, mask = f"window_{entry.name}.png", f"window_{entry.name}_mask.png"
    for file, picture in ((look, entry.look), (mask, entry.mask.astype(np.uint8) * 255)):
        (path.parent / file).write_bytes(cv2.imencode(".png", picture)[1].tobytes())
    data["windows"].append({"name": entry.name, "kind": entry.kind, "size": list(entry.mask.shape[::-1]), "look": look,
                            "mask": mask, "seen_at": list(entry.seen_at), "recording": entry.recording,
                            "added": entry.added})
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8")
