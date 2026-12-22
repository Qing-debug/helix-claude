"""The class table and the moves of a class (`src/classes/`; DES-B10 2.1). Pure data: no map, no clock."""
import dataclasses

import pytest
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass, Kanna
from src.classes.kanna_moves import KANNA_MOVES
from src.classes.moves import (
    NO_SIDE,
    NO_UP,
    NUMBER_NAMES,
    MoveNumber,
    MoveSet,
    SideKind,
    SideMove,
    UpKind,
    UpMove,
    moves_for,
    unsourced,
)
from src.classes.table import CLASS_TABLE, ClassData, class_data_of


class _Later(CharacterClass):
    movement_type = "teleport"
    max_horizontal_traversal_dist = 0
    max_vertical_traversal_dist = 0


def _n(value: float, source: str | None = "a test") -> MoveNumber:
    return MoveNumber(value, source)


AIR = SideMove(SideKind.AIR_JUMP, _n(26), _n(20), _n(30), _n(0.7), _n(3), rise_px=_n(6))
WALKING = MoveSet(1, NO_SIDE, NO_UP, _n(0), _n(8))
FROM_30 = dataclasses.replace(WALKING, from_level=30, up=UpMove(UpKind.TELEPORT, _n(14), _n(0.6)))
FROM_60 = dataclasses.replace(FROM_30, from_level=60, side=AIR)
LATER = ClassData("later", "Later", _Later, (WALKING, FROM_30, FROM_60), ())


@pytest.mark.parametrize("key", sorted(CLASS_TABLE))
def test_every_entry_matches_its_character(key):
    data = CLASS_TABLE[key]
    first = data.moves[0]
    side_px = 0 if first.side.kind == SideKind.NONE else first.side.usual_px.value
    assert data.key == key
    assert data.name
    assert data.character.max_horizontal_traversal_dist == side_px
    assert data.character.max_vertical_traversal_dist == max(first.up.reach_px.value, first.down_teleport_px.value)
    levels = [row.from_level for row in data.moves]
    assert levels == sorted(set(levels))


def test_kanna_is_found_by_her_exact_type():
    class Other(Kanna):
        pass

    assert class_data_of(Kanna()) is CLASS_TABLE["kanna"]
    assert CLASS_TABLE["kanna"].moves is KANNA_MOVES
    assert class_data_of(Other()) is None
    assert class_data_of(_Later()) is None


def test_moves_for_takes_the_row_of_the_level():
    def row(level: int | None) -> MoveSet:
        return moves_for(LATER, level, {}).unwrap()

    assert row(None) is WALKING
    assert row(1) is WALKING
    assert row(29) is WALKING
    assert row(30) is FROM_30
    assert row(59) is FROM_30
    assert row(200) is FROM_60


def test_a_level_below_the_first_row_is_refused():
    refused = moves_for(CLASS_TABLE["kanna"], 9, {})
    assert refused.failure() == "Kanna has no moves before level 10"


def test_a_measured_number_replaces_the_class_value():
    measured = {name: _n(100 + i, "M5") for i, name in enumerate(NUMBER_NAMES)}
    moves = moves_for(LATER, 60, measured).unwrap()
    side, up = moves.side, moves.up
    got = [side.usual_px, side.shortest_px, side.longest_px, side.time_s, side.land_dy_px, side.rise_px,
           up.reach_px, up.time_s, moves.down_teleport_px, moves.walk_px_per_s]
    assert got == [measured[name] for name in NUMBER_NAMES]
    assert (side.kind, up.kind, moves.from_level) == (SideKind.AIR_JUMP, UpKind.TELEPORT, 60)
    assert moves_for(LATER, 60, {}).unwrap() == FROM_60  # the class's own row is untouched


def test_a_number_of_a_kind_the_level_has_not_changes_no_kind():
    """A profile keeps its numbers when its level is set lower, the height of an arc the row has not among them."""
    moves = moves_for(LATER, 1, {"side.usual_px": _n(26, None), "side.rise_px": _n(6, None)}).unwrap()
    assert moves.side.kind == SideKind.NONE
    assert unsourced(moves) == ()


@pytest.mark.parametrize("name", ["side.reach_px", "side.kind", "usual_px", "from_level", "side.rise_px"])
def test_an_unknown_number_name_is_refused(name):
    """`side.rise_px` is a name, but a class whose side move has no arc has no such number."""
    refused = moves_for(CLASS_TABLE["kanna"], None, {name: _n(5)})
    assert not is_successful(refused)
    assert refused.failure().startswith(f"unknown move number '{name}'; known: side.usual_px, ")


def test_unsourced_lists_only_kinds_in_use():
    nobody = _n(5, None)
    side = SideMove(SideKind.NONE, *[nobody] * 5, rise_px=nobody)
    up = UpMove(UpKind.NONE, nobody, nobody)
    moves = MoveSet(1, side, up, nobody, nobody)
    assert unsourced(moves) == ("down_teleport_px", "walk_px_per_s")
    jumping = dataclasses.replace(moves, side=dataclasses.replace(side, kind=SideKind.AIR_JUMP),
                                  up=dataclasses.replace(up, kind=UpKind.UP_JUMP))
    assert unsourced(jumping) == NUMBER_NAMES
    flat = dataclasses.replace(jumping, side=dataclasses.replace(jumping.side, rise_px=None))
    assert "side.rise_px" not in unsourced(flat)
    assert unsourced(KANNA_MOVES[0]) == ()
