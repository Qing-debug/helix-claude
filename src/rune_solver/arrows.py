"""Arrow ids, the key map and left-to-right order for the rune panel (contract R1). Pure: no I/O.

Stage B class ids come from HX modeltraining/stage_b/dataset/data.yaml. They are not the `Key` values, so `to_key`
maps them. Imports stay standard library, returns and src.input.protocol only.
"""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.protocol import Key


class Arrow(IntEnum):
    UP = 0
    DOWN = 1
    LEFT = 2
    RIGHT = 3
    SPINNING = 4


DIRECTIONS: tuple[Arrow, ...] = (Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT)
PANEL_ARROWS = 4

_KEY_FOR: dict[Arrow, Key] = {
    Arrow.UP: Key.UP,
    Arrow.DOWN: Key.DOWN,
    Arrow.LEFT: Key.LEFT,
    Arrow.RIGHT: Key.RIGHT,
}


@dataclass(frozen=True)
class ArrowBox:
    cls: Arrow
    conf: float
    xyxy: tuple[float, float, float, float]  # in panel-crop pixels


@dataclass(frozen=True)
class PanelRead:
    panel_xyxy: tuple[int, int, int, int]  # in full-frame pixels
    arrows: tuple[ArrowBox, ...]  # left to right, exactly PANEL_ARROWS
    t_ns: int  # perf_counter_ns of the frame read


def order_left_to_right(boxes: Iterable[ArrowBox]) -> tuple[ArrowBox, ...]:
    """Sort by x1, then x2, then cls. Returns a new tuple; the input is not changed."""
    return tuple(sorted(boxes, key=lambda b: (b.xyxy[0], b.xyxy[2], b.cls)))


def to_key(a: Arrow) -> Result[Key, str]:
    """Callers pass `Arrow(i)`, not a bare int: a raw int, even a valid class id, is a Failure."""
    if not isinstance(a, Arrow):
        return Failure(f"not an Arrow: {a!r}")
    if a is Arrow.SPINNING:
        return Failure("spinning arrow has no key; read its direction first")
    return Success(_KEY_FOR[a])


def keys_for(directions: Sequence[Arrow]) -> Result[tuple[Key, ...], str]:
    """Callers pass `Arrow(i)` items, not bare ints: a raw int, even a valid class id, is a Failure."""
    try:
        items = tuple(directions)
    except TypeError:
        return Failure(f"expected a sequence of {PANEL_ARROWS} arrows, got {directions!r}")
    if len(items) != PANEL_ARROWS:
        return Failure(f"expected {PANEL_ARROWS} arrows, got {len(items)}")
    keys: list[Key] = []
    for i, a in enumerate(items):
        key = to_key(a)
        if not is_successful(key):
            return Failure(f"arrow {i}: {key.failure()}")
        keys.append(key.unwrap())
    return Success(tuple(keys))
