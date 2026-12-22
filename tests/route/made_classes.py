"""Made-up classes for the tests of DES-B10: what a class other than Kanna needs is data alone. They are in no table of
the app; a test that needs one there uses `monkeypatch.setitem(CLASS_TABLE, data.key, data)`."""
from src.classes.classes import CharacterClass
from src.classes.moves import NO_SIDE, NO_UP, MoveNumber, MoveSet, SideKind, SideMove, UpKind, UpMove
from src.classes.table import ClassData


def number(value: float, source: str | None = "made up") -> MoveNumber:
    return MoveNumber(value, source)


class Walker(CharacterClass):
    """Before its first movement skill: it walks and drops."""

    movement_type = "none"
    max_horizontal_traversal_dist = 0
    max_vertical_traversal_dist = 0


class Teleport15(CharacterClass):
    """A teleporter with a shorter reach than Kanna's in every direction."""

    movement_type = "teleport"
    max_horizontal_traversal_dist = 15
    max_vertical_traversal_dist = 20


WALKER_MOVES = MoveSet(1, NO_SIDE, NO_UP, number(0), number(12.5))
TELEPORT15_MOVES = MoveSet(
    from_level=10,
    side=SideMove(SideKind.TELEPORT, usual_px=number(15), shortest_px=number(14), longest_px=number(15),
                  time_s=number(0.55), land_dy_px=number(4)),
    up=UpMove(UpKind.TELEPORT, reach_px=number(20), time_s=number(0.55)),
    down_teleport_px=number(20),
    walk_px_per_s=number(12.5),
)
WALKER = ClassData("walker", "Walker", Walker, (WALKER_MOVES,), ())
TELEPORT15 = ClassData("teleport15", "Teleport15", Teleport15, (TELEPORT15_MOVES,), ())
