"""Kanna's moves. One row: her teleport is a 1st job skill (level 10), and Helix uses no later one of hers. Her up jump
(level 60) is not built: a row for it here would make `params_for` refuse her from level 60 on."""

from src.classes.moves import MoveNumber, MoveSet, SideKind, SideMove, UpKind, UpMove

_TELEPORT_S = MoveNumber(0.55, "params.py estimate")

KANNA_MOVES: tuple[MoveSet, ...] = (
    MoveSet(
        from_level=10,
        side=SideMove(
            SideKind.TELEPORT,
            usual_px=MoveNumber(19, "H3, H37"),
            shortest_px=MoveNumber(18, "H103"),
            longest_px=MoveNumber(19, "H103"),
            time_s=_TELEPORT_S,
            land_dy_px=MoveNumber(4, "H103"),  # QB282
        ),
        up=UpMove(UpKind.TELEPORT, reach_px=MoveNumber(23, "H3, H37"), time_s=_TELEPORT_S),
        down_teleport_px=MoveNumber(23, "H3, H37"),
        walk_px_per_s=MoveNumber(12.5, "H81"),
    ),
)
