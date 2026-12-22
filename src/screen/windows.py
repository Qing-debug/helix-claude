"""Windows that lie over the game: the seam between HudWatch and the window finder."""
from __future__ import annotations

import threading
from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, Protocol

import cv2
import numpy as np

from src.screen.types import Box, Overlay

# The words LIE DETECTOR in the title of that window, 86x16 px at the game's own size. Cut from a third-party screenshot
# (tests/fixtures/lie_detector_in_progress_screen.png of github.com/wanliAlex/easymaple, rows 130 to 146, columns 136 to
# 222). Nobody has seen the window on Hong's client: when it is recorded there, its title replaces this picture.
LIE_DETECTOR_TITLE = Path(__file__).resolve().parents[2] / "assets" / "hud" / "lie_detector_title.png"
TITLE_FOUND = 0.7        # score of a title that is there (0.99); 3,376 saved pictures without it give at most 0.65
TITLE_FADING = 0.3       # score at the same place in an older picture that already shows the title while it fades in
RING = 13                # half-size pictures kept, 2.6 s at the normal pace


@dataclass(frozen=True)
class WindowLook:
    overlays: tuple[Overlay, ...]     # boxes in screen px, as HudState wants them
    title_active: bool | None
    death_window: bool                # True makes HudState.dead True


class WindowFinder(Protocol):
    """One per HudWatch; called on hud-watch only, except expect."""

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        """Once per picture, in order of t_ns; anchored = HudState.anchor_ok of this picture."""
        ...

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        """Any thread; box in screen px."""
        ...


@dataclass(frozen=True)
class GameCut:
    """The game picture with its title bar; nobody writes into bgr."""

    bgr: np.ndarray                   # a copy, at most 1366 x 799 (768 + title_h; fewer title rows when the window touches the top of the monitor)
    t_ns: int
    origin: tuple[int, int]           # screen px of bgr's top left; screen = origin + cut px
    game_y: int                       # row of bgr where the game picture begins (31, or fewer)
    minimap_box: Box | None           # in cut px
    anchored: bool


class NoWindows:
    """The `WindowFinder` that looks for nothing. It cannot see the title bar either, so with it `unsure` always has a
    reason and no key goes out."""

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        return WindowLook((), None, False)

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        pass


def half_grey(game: np.ndarray, into: np.ndarray | None = None) -> np.ndarray:
    """The game picture grey and at half size, 680 x 384 (its last 6 columns are left out); `into` is written over."""
    if game.shape != (768, 1366, 3):          # resize would stretch it, and the title would silently not be found
        raise ValueError(f"the game picture is {game.shape}, not (768, 1366, 3)")
    grey = cv2.cvtColor(game[:, :1360], cv2.COLOR_BGR2GRAY)
    return cv2.resize(grey, (680, 384), dst=into, interpolation=cv2.INTER_AREA)


@dataclass(frozen=True)
class TitleHit:
    """The best match of one picture, whatever its score."""

    score: float
    crop: int                         # which of the four crops
    x: int                            # half-size px
    y: int


class TitlePicture:
    """Looks for a title in a half-size picture. Halving mixes px in pairs, so a crop fits only where the window stands
    at the same odd or even place; four crops, cut 0 or 1 px further right and down, cover all places."""

    def __init__(self, path: Path) -> None:
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR)
        if bgr is None:
            raise ValueError(f"the title picture {path} is missing or cannot be read")
        grey = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
        self.size = (grey.shape[1], grey.shape[0])
        w, h = (self.size[0] - 1) // 2, (self.size[1] - 1) // 2
        self._cuts = [(dx, dy) for dy in (0, 1) for dx in (0, 1)]
        self._crops = [cv2.resize(grey[dy:dy + 2 * h, dx:dx + 2 * w], (w, h), interpolation=cv2.INTER_AREA)
                       for dx, dy in self._cuts]

    def best(self, half: np.ndarray) -> TitleHit:
        hits = []
        for number, crop in enumerate(self._crops):
            _, score, _, (x, y) = cv2.minMaxLoc(cv2.matchTemplate(half, crop, cv2.TM_CCOEFF_NORMED))
            hits.append(TitleHit(float(score), number, int(x), int(y)))
        return max(hits, key=lambda hit: hit.score)

    def score_at(self, half: np.ndarray, hit: TitleHit) -> float:
        """The score of the same crop at the same place in another picture."""
        crop = self._crops[hit.crop]
        h, w = crop.shape
        patch = half[hit.y:hit.y + h, hit.x:hit.x + w]
        return float(cv2.matchTemplate(patch, crop, cv2.TM_CCOEFF_NORMED)[0, 0])

    def place(self, hit: TitleHit) -> tuple[int, int]:
        """Top left of the whole title in game px."""
        dx, dy = self._cuts[hit.crop]
        return 2 * hit.x - dx, 2 * hit.y - dy


@dataclass(frozen=True)
class _TitleSeen:
    place: tuple[int, int]            # game px, where it was seen last
    first_seen_ns: int
    listed: bool                      # shown by two pictures
    missed: bool                      # not found in the last picture


class OverlayFinder:
    """The `WindowFinder` of a run. So far it lists one thing, the Lie Detector's window by its title."""

    def __init__(self, masks: Sequence[Box] = ()) -> None:
        """`masks` in game px. Raises ValueError when the title picture is missing: no run starts without it."""
        self._masks = tuple(masks)
        self._title = TitlePicture(LIE_DETECTOR_TITLE)
        self._title_seen: _TitleSeen | None = None
        self._ring: deque[tuple[int, np.ndarray]] = deque()       # (t_ns, half-size picture), the newest last
        self._expect_lock = threading.Lock()                      # never held during look
        self._expected: tuple[Literal["rune_panel"], Box, int] | None = None

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        if cut is None:
            return WindowLook((), None, False)
        # The oldest picture's array takes the new one, so that a run does not allocate one per picture.
        spare = self._ring.popleft()[1] if len(self._ring) == RING else None
        half = half_grey(cut.bgr[cut.game_y:], spare)
        self._title_seen = self._look_for_title(half, cut.t_ns)
        self._ring.append((cut.t_ns, half))
        seen = self._title_seen
        if seen is None or not seen.listed:
            return WindowLook((), None, False)
        x, y = cut.origin[0] + seen.place[0], cut.origin[1] + cut.game_y + seen.place[1]
        w, h = self._title.size
        title = Overlay((int(x), int(y), int(x + w), int(y + h)), int(seen.first_seen_ns), "unknown", "lie_detector")
        return WindowLook((title,), None, False)

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        with self._expect_lock:
            self._expected = (kind, box, until_ns)

    def _look_for_title(self, half: np.ndarray, t_ns: int) -> _TitleSeen | None:
        """The title after this picture. Found anywhere it is the same window, so that one that slides in, or the test
        that follows the warning, keeps its age. One picture without it is passed over, the second in a row ends it."""
        hit, seen = self._title.best(half), self._title_seen
        if hit.score < TITLE_FOUND:
            if seen is None or seen.missed:
                return None
            return _TitleSeen(seen.place, seen.first_seen_ns, seen.listed, missed=True)
        place = self._title.place(hit)
        if seen is not None:
            return _TitleSeen(place, seen.first_seen_ns, listed=True, missed=False)
        first_ns = t_ns
        for older_ns, older in reversed(self._ring):
            if self._title.score_at(older, hit) < TITLE_FADING:
                break
            first_ns = older_ns
        return _TitleSeen(place, first_ns, listed=first_ns != t_ns, missed=False)
