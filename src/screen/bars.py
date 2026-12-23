"""What the bottom of the screen says in one picture: HP, MP, EXP and the level (B1a spec 2.4). Pure: what a picture
needs from the ones before it goes in and comes out as `ReadMemory`."""
from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass, field

import numpy as np

from src.screen.exp import LevelSize, accept_points
from src.screen.glyphs import Font, lit, read_level, read_text, without_fill_ends
from src.screen.layout import BarSpec, HudLayout

NUMBER_AGREES = 0.03         # rule a: the number at most this far from the bar
NUMBER_LAGS = 0.15           # rule b: the bar runs after the number for a moment
MISFIT_MAX = 4               # columns that do not fit "filled, then empty" in a bar that may stand alone
BAR_ALONE_MIN = 0.05         # a window over a bar reads as 0, so a bar alone never says anything near 0
DEAD_BAR_MAX = 0.02          # the printed 0 counts as death only with an empty bar beside it
EXP_OFF_CENTRE = 2           # first plus last column of the EXP text against the middle of the bar (recorded: at most 1)
FILL_END_NEAR = 2            # rule c: columns around the bar's end that the fill's bright end may sit in

_PAIR = re.compile(r"(0|[1-9]\d*)/([1-9]\d*)")              # no leading zero: the game prints none
# The number as the game prints it (thousands set off by commas, no leading zero): with a digit hidden it seldom is one.
_EXP = re.compile(r"(0|[1-9]\d{0,2}(?:,\d{3})*)\[(\d+\.\d\d)%\]")


@dataclass(frozen=True)
class BarReading:
    fraction: float          # 0 to 1 of the whole bar
    filled: int              # columns filled, counted from bar_x
    misfit: int              # columns that do not fit that

    @property
    def low(self) -> float:
        """A bar with nothing filled in the columns looked at says only "at most `fraction`"."""
        return self.fraction if self.filled else 0.0


def read_bar(game: np.ndarray, spec: BarSpec) -> BarReading:
    """A column is filled when it is coloured in both rows; the fraction is the cut that needs the fewest changes for
    "filled, then empty"."""
    x0, x1 = spec.bar_x
    pixels = game[list(spec.bar_rows), x0:x1].astype(np.int16)
    coloured = (pixels.max(axis=2) - pixels.min(axis=2) >= spec.fill).all(axis=0)
    before = np.concatenate(([0], np.cumsum(coloured)))
    changes = (np.arange(before.size) - before) + (before[-1] - before)
    cut = int(changes.argmin())
    zero, full = spec.scale
    return BarReading((x0 + cut - zero) / (full - zero), cut, int(changes[cut]))


@dataclass(frozen=True)
class ReadMemory:
    """What `read_hud` needs of the pictures before; they must come in order of time."""

    hp_max: int | None = None             # of the last picture whose number agreed with its bar
    mp_max: int | None = None
    level_before: int | None = None       # what the picture before read: a level counts when two in a row agree
    exp_size: LevelSize | None = None     # of the last EXP number that was believed
    texts: Mapping[str, tuple[bytes, str | None]] = field(default_factory=dict)   # lit pixels and what they read

    @property
    def exp_quotient(self) -> float | None:
        return None if self.exp_size is None else self.exp_size.points

    @property
    def exp_level(self) -> int | None:
        return None if self.exp_size is None else self.exp_size.level


@dataclass(frozen=True)
class Readings:
    hp: float | None
    mp: float | None
    exp: float | None
    level: int | None
    exp_points: int | None
    dead: bool | None                     # from the HP number alone; the death window is the window finder's


def _exp_number(text: str | None) -> tuple[int, float] | None:
    """(points, percentage as a fraction) of '87,259[62.48%]'; a percentage above 100 is a misreading."""
    match = _EXP.fullmatch(text or "")
    if match is None or float(match[2]) > 100:
        return None
    return int(match[1].replace(",", "")), float(match[2]) / 100


def _centred(on: np.ndarray, spec: BarSpec) -> bool:
    """The game centres the EXP text on the bar. With its first digits hidden the rest is off centre; the bar does not
    show such a window where it is empty anyway."""
    columns = np.flatnonzero(on.any(axis=0))
    return abs(2 * spec.number_box[0] + int(columns[0]) + int(columns[-1]) - sum(spec.scale)) <= EXP_OFF_CENTRE


def _pair(text: str | None) -> tuple[int, int] | None:
    match = _PAIR.fullmatch(text or "")
    if match is None:
        return None
    current, maximum = int(match[1]), int(match[2])
    return (current, maximum) if current <= maximum else None


def _number_past_fill_end(on: np.ndarray, bar: BarReading, spec: BarSpec, font: Font, maximum: int) -> bool:
    """Rule c: the number does not read, and the only known cause is the bright end of the fill running into a digit.
    It reads when that column's extra pixels are forgiven, with the maximum of before and next to the bar."""
    end = spec.bar_x[0] + bar.filled - spec.number_box[0]
    for column in range(max(0, end - FILL_END_NEAR), min(on.shape[1], end + FILL_END_NEAR + 1)):
        number = _pair(read_text(on, font, forgiven=column))
        if number is not None and number[1] == maximum and abs(number[0] / maximum - bar.fraction) <= NUMBER_AGREES:
            return True
    return False


def _hp_or_mp(text: str | None, on: np.ndarray, bar: BarReading, spec: BarSpec, font: Font,
              last_max: int | None) -> tuple[float | None, int | None]:
    """(the fraction or None, the maximum to remember or None), by the rules of the table in 2.4."""
    number = _pair(text)
    if number is not None:
        share = number[0] / number[1]
        if abs(share - bar.fraction) <= NUMBER_AGREES:                                      # a
            return share, number[1]
        if abs(share - bar.fraction) <= NUMBER_LAGS and number[1] == last_max:              # b
            return share, None
        return None, None
    if (last_max is not None and bar.misfit <= MISFIT_MAX and BAR_ALONE_MIN <= bar.fraction <= 1
            and _number_past_fill_end(on, bar, spec, font, last_max)):                      # c
        return bar.fraction, None
    return None, None


def read_hud(game: np.ndarray, layout: HudLayout, memory: ReadMemory) -> tuple[Readings, ReadMemory]:
    """One game picture (1366x768, BGR). None means not known, never "fine". Raises ValueError for another size."""
    width, height = layout.size
    if game.shape != (height, width, 3):
        raise ValueError(f"the game picture is {game.shape}, not ({height}, {width}, 3)")
    texts: dict[str, tuple[bytes, str | None]] = {}

    def text_of(name: str, spec: BarSpec, font: Font) -> tuple[np.ndarray, str | None]:
        x1, y1, x2, y2 = spec.number_box
        on = without_fill_ends(lit(game[y1:y2, x1:x2], layout.white_min))
        key = on.tobytes()
        seen = memory.texts.get(name)
        text = seen[1] if seen is not None and seen[0] == key else read_text(on, font)
        texts[name] = key, text
        return on, text

    hpmp = layout.fonts["hpmp"]
    hp_on, hp_text = text_of("hp", layout.hp, hpmp)
    hp_bar = read_bar(game, layout.hp)
    hp, hp_max = _hp_or_mp(hp_text, hp_on, hp_bar, layout.hp, hpmp, memory.hp_max)
    mp_on, mp_text = text_of("mp", layout.mp, hpmp)
    mp, mp_max = _hp_or_mp(mp_text, mp_on, read_bar(game, layout.mp), layout.mp, hpmp, memory.mp_max)

    number = _pair(hp_text)
    if number is not None and number[0] == 0 and hp_bar.fraction < DEAD_BAR_MAX and hp_bar.misfit <= MISFIT_MAX:
        dead: bool | None = True
    else:
        dead = False if hp else None

    x1, y1, x2, y2 = layout.level_box
    level_now = read_level(lit(game[y1:y2, x1:x2], layout.level_white_min), layout.fonts["level"])
    level = level_now if level_now == memory.level_before else None

    exp_on, exp_text = text_of("exp", layout.exp, layout.fonts["exp"])
    bar = read_bar(game, layout.exp)
    printed = _exp_number(exp_text)
    exp_points, exp_size = None, memory.exp_size
    exp = None                             # the bar alone is not told: a dark window over it only makes it shorter
    if printed is not None:
        points, exp = printed
        if bar.misfit <= MISFIT_MAX and _centred(exp_on, layout.exp):       # no window over the bar or a digit
            believed, exp_size = accept_points(points, exp, bar.low, bar.fraction, level, exp_size)
            if believed:
                exp_points = points

    remembered = ReadMemory(memory.hp_max if hp_max is None else hp_max, memory.mp_max if mp_max is None else mp_max,
                            level_now, exp_size, texts)
    return Readings(hp, mp, exp, level, exp_points, dead), remembered
