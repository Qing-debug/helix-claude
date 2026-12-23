"""Which skill lies on which key, read from the quickslot bar of a game picture (DES-B3 2.7). The publisher's own icons
are the templates, so one picture with the bar visible is enough: no key press, no mouse, no person.

Needs OpenCV, so the package does not re-export it: `from src.profile.quickslots import ...`. Pure except
`load_icons`, which reads `assets/skill_icons/<class_key>/`. No thread, clock or key press.
"""
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import rows_for
from src.classes.table import CLASS_TABLE
from src.input.protocol import Key
from src.profile.profile import Profile, new_profile

ICON_ROOT = Path(__file__).resolve().parents[2] / "assets" / "skill_icons"
# the icons that are moves and not skills, and the field of `MoveKeys` each one fills
MOVE_ICONS = {"move.teleport": "teleport", "move.up": "up"}

# The standard bar, read from one screen (R1g): two rows of 16 slots. The names hold only for this layout of the bar;
# the game lets the user change it, and no check here can notice that he did.
SLOT_KEYS: tuple[tuple[Key, ...], ...] = (
    (Key.Q, Key.W, Key.E, Key.R, Key.N1, Key.N2, Key.N3, Key.N4, Key.N5, Key.N6, Key.N7, Key.N8, Key.N9, Key.N0,
     Key.O, Key.P),
    (Key.A, Key.S, Key.D, Key.F, Key.CTRL, Key.ALT, Key.Z, Key.X, Key.C, Key.U, Key.I, Key.J, Key.K, Key.L, Key.N,
     Key.M),
)
BAR_SIZE = (560, 80)  # the bar hangs this far left of and above the bottom right corner of the game picture

_PITCH = 35             # px from one slot's corner to the next, both ways
_SLOT = 32              # the side an icon is drawn at; the file's is _ICON_SIDE
_ICON_SIDE = 48
_SEARCH = 4             # px around the slot in which the icon is looked for
_EDGE = 2               # px at the icon's edge that are not compared: the slot's frame lies there
_LETTER = 10            # side of the top left corner that is not compared: the key's letter is drawn over it
_OPAQUE = 200           # a pixel of the icon is part of the drawing when its alpha is above this
_MIN_SCORE = 0.80       # below this the slot is empty or holds nothing that is known
_MIN_MARGIN = 0.10      # and the best must be this far ahead of the second best, or two icons look alike


@dataclass(frozen=True)
class SlotRead:
    key: Key
    icon: str | None  # a KitSkill.id or a name of MOVE_ICONS; None = empty or not known
    score: float      # of the best icon, at most 1
    margin: float     # the best score less the second best


def load_icons(class_key: str) -> Result[dict[str, np.ndarray], str]:
    """The class's icons by name (the file's stem): 48 x 48 BGRA, as published."""
    folder = ICON_ROOT / class_key
    files = sorted(folder.glob("*.png"))
    if not files:
        return Failure(f"{folder}: there are no skill icons for the class '{class_key}', so its keys cannot be read "
                       "from a picture; type them into the profile")
    icons: dict[str, np.ndarray] = {}
    for file in files:
        picture = cv2.imread(str(file), cv2.IMREAD_UNCHANGED)
        if picture is None or picture.shape != (_ICON_SIDE, _ICON_SIDE, 4) or picture.dtype != np.uint8:
            return Failure(f"{file}: it must be a {_ICON_SIDE} x {_ICON_SIDE} PNG with transparency; put the "
                           "publisher's own icon back")
        icons[file.stem] = picture
    return Success(icons)


def _template(icon: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The icon as the bar draws it, and which of its pixels are compared."""
    colour = cv2.resize(icon[:, :, :3], (_SLOT, _SLOT), interpolation=cv2.INTER_AREA)
    drawn = (icon[:, :, 3] > _OPAQUE).astype(np.uint8)
    mask = cv2.resize(drawn, (_SLOT, _SLOT), interpolation=cv2.INTER_NEAREST).astype(np.float32)
    mask[:_LETTER, :_LETTER] = 0
    mask[:_EDGE] = mask[-_EDGE:] = 0
    mask[:, :_EDGE] = mask[:, -_EDGE:] = 0
    return colour, mask


def _score(area: np.ndarray, colour: np.ndarray, mask: np.ndarray) -> float:
    """How well the icon matches at the best place in `area`, at most 1; -1 where nothing can be told."""
    if area.shape[0] < _SLOT or area.shape[1] < _SLOT:
        return -1.0
    scores = cv2.matchTemplate(area, colour, cv2.TM_CCOEFF_NORMED, mask=mask)
    # A patch of one colour divides by zero: nan or inf, or by rounding a number far outside what a match can be.
    scores[~(np.isfinite(scores) & (scores <= 1.001))] = -1
    return min(float(scores.max()), 1.0)


def read_quickslots(game_bgr: np.ndarray, icons: Mapping[str, np.ndarray],
                    slot_keys: Sequence[Sequence[Key | None]] = SLOT_KEYS) -> tuple[SlotRead, ...]:
    """What each slot of the bar shows, row by row; () when the picture is smaller than the bar.

    `game_bgr` is the game picture or a cut of it that keeps its bottom right corner: the bar is found from that
    corner. `icons` is what `load_icons` gives. A None in `slot_keys` is a slot that is not read."""
    height, width = game_bgr.shape[:2]
    left, top = width - BAR_SIZE[0], height - BAR_SIZE[1]
    if left < 0 or top < 0:
        return ()
    templates = {name: _template(icon) for name, icon in icons.items()}
    reads: list[SlotRead] = []
    for row, keys in enumerate(slot_keys):
        for column, key in enumerate(keys):
            if key is None:
                continue
            x, y = left + column * _PITCH, top + row * _PITCH
            area = game_bgr[max(0, y - _SEARCH):y + _SLOT + _SEARCH, max(0, x - _SEARCH):x + _SLOT + _SEARCH]
            ranked = sorted(((_score(area, *template), name) for name, template in templates.items()), reverse=True)
            score, name = ranked[0] if ranked else (-1.0, None)
            margin = score - (ranked[1][0] if len(ranked) > 1 else -1.0)
            found = score >= _MIN_SCORE and margin >= _MIN_MARGIN
            reads.append(SlotRead(key, name if found else None, score, margin))
    return tuple(reads)


def slots_by_icon(slots: Sequence[SlotRead]) -> dict[str, list[SlotRead]]:
    """The slots that show each icon, the one with the higher score first: that one is used."""
    shown: dict[str, list[SlotRead]] = {}
    for read in sorted(slots, key=lambda slot: slot.score, reverse=True):
        if read.icon is not None:
            shown.setdefault(read.icon, []).append(read)
    return shown


def draft_profile(class_key: str, name: str, level: int, slots: Sequence[SlotRead]) -> Result[Profile, str]:
    """`new_profile` with what the picture shows: a key for each skill of the level that was found, and the keys of the
    moves that were found in place of `new_profile`'s. An icon of a skill of another level is left out. Whether the
    keys can be used together is `save_profile`'s to say."""
    made = new_profile(class_key, name, level)
    if not is_successful(made):
        return made
    profile = made.unwrap()
    shown = slots_by_icon(slots)
    keys = {skill.id: shown[skill.id][0].key
            for skill in rows_for(CLASS_TABLE[class_key].kit, level) if skill.id in shown}
    moves = replace(profile.move_keys,
                    **{field: shown[icon][0].key for icon, field in MOVE_ICONS.items() if icon in shown})
    return Success(replace(profile, keys=keys, move_keys=moves))
