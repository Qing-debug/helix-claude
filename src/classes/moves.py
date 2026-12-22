"""What a character class can do to move, as data (design 4.11 and 4.12, DES-B10): kinds of movement and their numbers.

A leaf: pure, no clock. Lengths are minimap px, times are seconds. `src/route/params.py` (`params_for`) turns a
`MoveSet` into what the walker uses, and refuses a kind that is not built. A new class adds a file with its moves and an
entry in `table.py`; nothing else names a class (H198).
"""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from enum import StrEnum
from typing import TYPE_CHECKING, Literal

from returns.result import Failure, Result, Success

if TYPE_CHECKING:
    from src.classes.table import ClassData


class SideKind(StrEnum):
    NONE = "none"
    TELEPORT = "teleport"
    AIR_JUMP = "air_jump"


class UpKind(StrEnum):
    NONE = "none"
    TELEPORT = "teleport"
    UP_JUMP = "up_jump"


UpTrigger = Literal["jump_up_jump", "jump_up_up", "own_key", "jump_up_key", "up_jump_ground"]


@dataclass(frozen=True)
class MoveNumber:
    value: float
    source: str | None  # a decision or measurement id; None = a safe start value that nobody has measured or ruled


@dataclass(frozen=True)
class SideMove:
    kind: SideKind
    usual_px: MoveNumber     # length of one move on level ground
    shortest_px: MoveNumber
    longest_px: MoveNumber
    time_s: MoveNumber
    land_dy_px: MoveNumber   # largest height difference at which it still lands on the next platform
    rise_px: MoveNumber | None = None  # AIR_JUMP: height of the arc, which must be free above the character
    presses: Literal[1, 2] = 1         # AIR_JUMP: presses in the air
    second_press: Literal["jump", "arrow"] = "jump"


@dataclass(frozen=True)
class UpMove:
    kind: UpKind
    reach_px: MoveNumber
    time_s: MoveNumber
    trigger: UpTrigger | None = None  # only for UP_JUMP


@dataclass(frozen=True)
class MoveSet:
    """What a class can do from one level on."""

    from_level: int
    side: SideMove
    up: UpMove
    down_teleport_px: MoveNumber  # 0 = it goes down only by a drop
    walk_px_per_s: MoveNumber
    game_settings: tuple[str, ...] = ()  # sentences for the user: skill commands to lock once in the game


_NOT_THERE = MoveNumber(0, "none")
NO_SIDE = SideMove(SideKind.NONE, _NOT_THERE, _NOT_THERE, _NOT_THERE, _NOT_THERE, _NOT_THERE)
NO_UP = UpMove(UpKind.NONE, _NOT_THERE, _NOT_THERE)

_SIDE, _UP = "side.", "up."
# The names a profile and a measuring run use for the numbers of a `MoveSet`
NUMBER_NAMES: tuple[str, ...] = (
    "side.usual_px", "side.shortest_px", "side.longest_px", "side.time_s", "side.land_dy_px", "side.rise_px",
    "up.reach_px", "up.time_s", "down_teleport_px", "walk_px_per_s",
)


def numbers_of(moves: MoveSet) -> dict[str, MoveNumber]:
    """Name -> number, in the order of `NUMBER_NAMES`; without `side.rise_px` when the side move has no arc."""
    side, up = moves.side, moves.up
    numbers = (side.usual_px, side.shortest_px, side.longest_px, side.time_s, side.land_dy_px, side.rise_px,
               up.reach_px, up.time_s, moves.down_teleport_px, moves.walk_px_per_s)
    return {name: number for name, number in zip(NUMBER_NAMES, numbers, strict=True) if number is not None}


def unsourced(moves: MoveSet) -> tuple[str, ...]:
    """The names of the numbers nobody has measured or ruled, only of the kinds the class has."""
    absent = ((_SIDE,) if moves.side.kind == SideKind.NONE else ()) + ((_UP,) if moves.up.kind == UpKind.NONE else ())
    return tuple(name for name, number in numbers_of(moves).items()
                 if number.source is None and not name.startswith(absent))


def moves_for(data: "ClassData", level: int | None, measured: Mapping[str, MoveNumber]) -> Result[MoveSet, str]:
    """The row of `data` for `level` (None = the first), with this character's `measured` numbers in place of the
    class's; its keys are `NUMBER_NAMES`. A number of a kind the row has not is taken and changes nothing, so a profile
    keeps its numbers when its level is set lower."""
    rows = data.moves if level is None else [row for row in data.moves if row.from_level <= level]
    if not rows:
        return Failure(f"{data.name} has no moves before level {data.moves[0].from_level}")
    moves = rows[0] if level is None else rows[-1]
    named = {name for row in data.moves for name in numbers_of(row)}  # of the class: a lower level may lack the arc
    known = [name for name in NUMBER_NAMES if name in named]
    for name, number in measured.items():
        if name not in known:
            return Failure(f"unknown move number '{name}'; known: {', '.join(known)}")
        if name.startswith(_SIDE):
            moves = replace(moves, side=replace(moves.side, **{name.removeprefix(_SIDE): number}))
        elif name.startswith(_UP):
            moves = replace(moves, up=replace(moves.up, **{name.removeprefix(_UP): number}))
        else:
            moves = replace(moves, **{name: number})
    return Success(moves)
