"""Pictures for the window finder's tests (B1b): fixed cuts of the saved recordings, a made world that scrolls, and
windows to paste into them.

The saved recordings and the two Lie Detector screenshots are not in the repo (gitignored `data/` of the main checkout):
every function that needs them gives None or an empty list when they are missing, and the test skips. The screenshots are
third-party files of the project easymaple (`data/web_minimaps/2026-10-26/sources.jsonl`); nobody has seen this window
on Hong's client.
"""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

import cv2
import numpy as np

from src.screen.types import Box
from src.screen.windows import GameCut

REPO = Path(__file__).resolve().parents[2]
GAME_W, GAME_H = 1366, 768
PERIOD_NS = 200_000_000                       # the normal pace of the pictures
At = tuple[int, int]                          # x, y in game px

# 2.6 of the spec, in game px; `LAYOUT_MASKS` is what a Kanna's layout gives
CHAT: Box = (0, 632, 316, 724)
QUICKSLOTS: Box = (806, 688, 1366, 756)
BUFFS: Box = (1240, 0, 1366, 40)
GAUGES: Box = (63, 310, 208, 535)
LAYOUT_MASKS: tuple[Box, ...] = (CHAT, QUICKSLOTS, BUFFS, GAUGES)

# --- the saved recordings, cut to the game picture without its title rows ---------------------------------------------

RECORDINGS: dict[str, tuple[str, slice, slice]] = {
    "ff2": ("data/recordings/ff2_2026-10-21", slice(177, 945), slice(360, 1726)),
    "wild_boar_land": ("data/runes/capture/wild_boar_land_2026-12-14", slice(228, 996), slice(443, 1809)),
}


def _local(path: str) -> Path | None:
    """`path` in the checkout that has it: this one, or the main one when this is a worktree inside it."""
    return next((folder / path for folder in REPO.parents if (folder / path).exists()),
                REPO / path if (REPO / path).exists() else None)


def saved_files(recording: str) -> list[Path]:
    """All pictures of a recording in order; empty when it is not on this PC."""
    folder = _local(RECORDINGS[recording][0])
    return [] if folder is None else sorted(folder.glob("*.png"))


def saved_game(recording: str, file: Path) -> np.ndarray | None:
    """The game part of one saved picture; None for a file that is not a whole picture (one of `wild_boar_land`)."""
    _, rows, columns = RECORDINGS[recording]
    picture = cv2.imread(str(file))
    if picture is None or picture[rows, columns].shape != (GAME_H, GAME_W, 3):
        return None
    return picture[rows, columns]


# --- the made world ---------------------------------------------------------------------------------------------------

WORLD_W, WORLD_H = 2 * GAME_W, 1400
ELSEWHERE = 10_000                            # added to a camera's x: another part of the map, behind a portal
HUD_BOXES: tuple[Box, ...] = ((0, 0, 190, 150), (0, 632, 316, 768), (316, 700, 806, 768), (806, 680, 1366, 768), BUFFS)


def _texture(seed: int, w: int, h: int, base: tuple[int, int, int]) -> np.ndarray:
    """Coloured patches of 4, 14 and 60 px on one another, so that the picture has edges at every size a game has."""
    rng = np.random.default_rng(seed)
    out = np.full((h, w, 3), base, np.float32)
    for cell, strength in ((60, 45), (14, 28), (4, 14)):
        noise = rng.uniform(-strength, strength, (h // cell + 1, w // cell + 1, 3)).astype(np.float32)
        out += cv2.resize(noise, None, fx=cell, fy=cell, interpolation=cv2.INTER_NEAREST)[:h, :w]
    return np.clip(out, 0, 255).astype(np.uint8)


@lru_cache(maxsize=1)
def _world() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """(far layer, near layer, where the near one is solid, the HUD on an empty picture)."""
    # Wide patches: where the two layers meet, no shift explains the picture, and a scroll must stay a good one.
    blobs = np.random.default_rng(3).random((WORLD_H // 20, WORLD_W // 20)).astype(np.float32)
    blobs = cv2.resize(cv2.GaussianBlur(blobs, (0, 0), 6), (WORLD_W, WORLD_H), interpolation=cv2.INTER_LINEAR)
    hud = _texture(4, GAME_W, GAME_H, (70, 66, 60))
    return (_texture(1, WORLD_W, WORLD_H, (170, 130, 95)), _texture(2, WORLD_W, WORLD_H, (60, 105, 85)),
            blobs > np.quantile(blobs, 0.4), hud)


def made_game(camera: At, cliff: int | None = None) -> np.ndarray:
    """The made game picture with the camera's top left at `camera`: near layer in whole px, far layer at half its
    speed, the HUD at its fixed place. x goes to WORLD_W - GAME_W, y to WORLD_H - GAME_H. With `cliff` the ground fills
    the world up to that x and right of it is a sky that never moves. `ELSEWHERE` is the same world upside down, so that
    no shift explains a jump there."""
    far, near, solid, hud = _world()
    x, y = camera[0] % ELSEWHERE, camera[1]
    view = np.s_[y:y + GAME_H, x:x + GAME_W]
    if cliff is None:
        picture = far[y // 2:y // 2 + GAME_H, x // 2:x // 2 + GAME_W].copy()
        picture[solid[view]] = near[view][solid[view]]
    else:
        picture = far[:GAME_H, :GAME_W].copy()
        ground = min(GAME_W, max(0, cliff - x))
        picture[:, :ground] = near[view][:, :ground]
    if camera[0] >= ELSEWHERE:
        picture = picture[::-1, ::-1].copy()
    for x1, y1, x2, y2 in HUD_BOXES:
        picture[y1:y2, x1:x2] = hud[y1:y2, x1:x2]
    return picture


Camera = Literal["standing", "walking", "jumping"]


def camera_path(kind: Camera, pictures: int) -> list[At]:
    """One camera place per picture. Walking: 32 px per picture, back and forth. Jumping: like walking, and every
    third picture the camera leaps so far that nothing of the picture before is left at a place 2.3 could find."""
    right, down = WORLD_W - GAME_W, WORLD_H - GAME_H
    if kind == "standing":
        return [(400, 200)] * pictures
    path = []
    for n in range(pictures):
        way = (400 + 32 * n) % (2 * right)
        x, y = (way if way <= right else 2 * right - way), 200
        if kind == "jumping" and (n // 3) % 2:
            x, y = (x + right // 2) % right, down - 40
        path.append((x, y))
    return path


def route(*parts: tuple[Literal["stand", "right", "left", "jump"], int], start: At = (400, 200)) -> list[At]:
    """One camera place per picture, part after part: `("right", 4)` = 4 pictures, each 32 px further right. A jump goes
    `ELSEWHERE`, and the next one back again."""
    x, y = start
    path = []
    for kind, pictures in parts:
        for _ in range(pictures):
            if kind == "jump":
                x += ELSEWHERE if x < ELSEWHERE else -ELSEWHERE
            else:
                x += {"stand": 0, "right": 32, "left": -32}[kind]
            path.append((x, y))
    return path


def scattered(game: np.ndarray, seed: int, columns: tuple[int, int] = (0, GAME_W)) -> np.ndarray:
    """The picture with patches of 64 px strewn over it, 44 % of the area between `columns`: too much to explain a
    scroll, too thin for a window."""
    out, noise = game.copy(), _texture(seed, GAME_W, GAME_H, (130, 130, 130))
    for y in range(0, GAME_H - 64, 96):
        for x in range(columns[0], columns[1] - 64, 96):
            out[y:y + 64, x:x + 64] = noise[y:y + 64, x:x + 64]
    return out


def noise(w: int, h: int, seed: int) -> np.ndarray:
    """A skill effect, or the inside of a window that moves: another look for every seed."""
    return _texture(100 + seed, w, h, (150, 120, 190))


def fog(game: np.ndarray, picture: int, px_per_picture: int = 4, share: float = 0.35) -> np.ndarray:
    """The picture under soft clouds up to 35 % strong that drift slowly to the right."""
    clouds = np.random.default_rng(9).random((8, 24)).astype(np.float32)
    clouds = cv2.resize(clouds, (2 * GAME_W, GAME_H), interpolation=cv2.INTER_CUBIC)
    left = GAME_W - px_per_picture * picture
    strength = share * np.clip(clouds[:, left:left + GAME_W, None], 0, 1)
    return (game * (1 - strength) + 235 * strength).astype(np.uint8)


# --- windows ----------------------------------------------------------------------------------------------------------

def solid_window(w: int, h: int, look: Literal["light", "dark"]) -> np.ndarray:
    """A plain window with a frame and lines of text."""
    ground, text = ((240, 238, 235), (40, 40, 40)) if look == "light" else ((45, 42, 40), (225, 225, 225))
    window = np.full((h, w, 3), ground, np.uint8)
    cv2.rectangle(window, (0, 0), (w - 1, h - 1), (120, 110, 100), 3)
    for line in range(3 if h < 500 else 12):
        cv2.putText(window, "Please answer the question", (12, 40 + line * 34), cv2.FONT_HERSHEY_SIMPLEX, 0.45, text, 1)
    return window


def copied_window(game: np.ndarray, box: Box) -> np.ndarray:
    """A window that looks like another part of the same picture."""
    x1, y1, x2, y2 = box
    return game[y1:y2, x1:x2].copy()


def fade(since_opening_s: float, fade_s: float) -> float:
    """How strong a window is that takes `fade_s` to come in; 0 = at once."""
    return 1.0 if fade_s == 0 else min(1.0, since_opening_s / fade_s)


def paste(game: np.ndarray, window: np.ndarray, at: At, strength: float = 1.0) -> np.ndarray:
    """A new picture with the window at `at`, blended when `strength` is below 1; what lies outside is cut off."""
    out = game.copy()
    x, y = at
    under = out[y:y + window.shape[0], x:x + window.shape[1]]
    part = window[:under.shape[0], :under.shape[1]]
    under[:] = part if strength >= 1 else (part * strength + under * (1 - strength)).astype(np.uint8)
    return out


def jpeg70(picture: np.ndarray) -> np.ndarray:
    """The picture as a recording keeps it (B1a 2.8)."""
    done, data = cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 70])
    assert done
    out = cv2.imdecode(data, cv2.IMREAD_COLOR)
    assert out is not None
    return out


# --- the Lie Detector's two windows -----------------------------------------------------------------------------------

LieDetector = Literal["test", "warning"]
LIE_DETECTOR_AT: dict[LieDetector, At] = {"test": (300, 84), "warning": (896, 351)}
LIE_DETECTOR_SIZE: dict[LieDetector, tuple[int, int]] = {"test": (767, 597), "warning": (448, 395)}
TITLE_SIZE = (86, 16)
MADE_TITLE_IN_WINDOW: At = (10, 8)
REAL_TITLE_IN_WINDOW: dict[LieDetector, At] = {"test": (10, 8), "warning": (11, 8)}
FIELD: Box = (11, 31, 755, 526)               # the part of the test that may move, in px of the window
FIELD_PX_PER_PICTURE = 3
_SCREENSHOTS: dict[LieDetector, tuple[str, slice, slice]] = {
    "test": ("gh-easymaple-lie_detector_in_progress_screen.png", slice(122, 719), slice(126, 893)),
    "warning": ("gh-easymaple-lie_detector_prep_screen.png", slice(389, 784), slice(553, 1001)),
}


def _with_moved_field(window: np.ndarray, kind: LieDetector, picture: int) -> np.ndarray:
    if kind == "test":
        x1, y1, x2, y2 = FIELD
        window[y1:y2, x1:x2] = np.roll(window[y1:y2, x1:x2], FIELD_PX_PER_PICTURE * picture, axis=1)
    return window


@lru_cache(maxsize=2)
def _screenshot(kind: LieDetector) -> np.ndarray | None:
    name, rows, columns = _SCREENSHOTS[kind]
    path = _local(f"data/web_minimaps/2026-10-26/{name}")
    picture = None if path is None else cv2.imread(str(path))
    return None if picture is None else picture[rows, columns]


def real_lie_detector(kind: LieDetector, picture: int = 0) -> np.ndarray | None:
    """The window of the third-party screenshot, the test's field moved to its `picture`-th place; None = not here."""
    window = _screenshot(kind)
    return None if window is None else _with_moved_field(window.copy(), kind, picture)


def made_lie_detector(kind: LieDetector, picture: int = 0) -> np.ndarray:
    """A window of the same size that carries the committed title at (10, 8)."""
    w, h = LIE_DETECTOR_SIZE[kind]
    window = np.full((h, w, 3), (58, 47, 40), np.uint8)
    window[31:h - 71, 11:w - 12] = _texture(5, w - 23, h - 102, (100, 160, 190))
    cv2.putText(window, "Use the mouse", (w // 2 - 60, h - 32), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (220, 220, 220), 1)
    title = cv2.imread(str(REPO / "assets" / "hud" / "lie_detector_title.png"))
    assert title is not None
    (x, y), (title_w, title_h) = MADE_TITLE_IN_WINDOW, TITLE_SIZE
    window[y:y + title_h, x:x + title_w] = title
    return _with_moved_field(window, kind, picture)


# --- cuts -------------------------------------------------------------------------------------------------------------

def game_cut(game: np.ndarray, t_ns: int, *, origin: At = (0, 0), title_rows: int = 0, anchored: bool = True) -> GameCut:
    """`game` as HudWatch would hand it over; `title_rows` grey rows stand for the title bar."""
    bar = np.full((title_rows, game.shape[1], 3), 200, np.uint8)
    return GameCut(bgr=np.vstack([bar, game]) if title_rows else game, t_ns=t_ns, origin=origin, game_y=title_rows,
                   minimap_box=None, anchored=anchored)
