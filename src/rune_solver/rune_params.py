"""The rune solver's tunable numbers (plan contract R7, `RuneParams`; plan task C15, build unit U15).

Every field that the plan calls a guess is marked "unverified" or "guess" here and is measured in the supervised
session (C22). C17 (build unit U19) added `outcome_poll_s` and `outcome_spot_px`, which `solve.read_outcome` reads.
"""

from dataclasses import dataclass

from src.route.bad_picture import BAD_PICTURE_STOP_S


@dataclass(frozen=True)
class RuneParams:  # N3PC67-D4 → A: no deadline logic; "unverified" fields are measured in C22
    retry_wait_s: float = 8.0  # specC:L15
    panel_wait_s: float = 2.0  # unverified: after Space, how long to look for the panel ([Hong] H-1)
    panel_poll_s: float = 0.05  # wait after a panel read that found no panel, a wrong count or no frame
    burst_s: float = 1.2  # H133: the slowest measured turn 0.89 s + one jerk 0.13 s + spare, so every spinning arrow shows a full turn and its jerk; unverified against the arrow time limit (unknown, QB91)
    outcome_window_s: float = 3.0  # unverified; C17/C22 measure
    gone_frames: int = 5
    reach_px: int = 3  # unverified guess: minimap px; Space works only while the dot overlaps the icon (QB99), so keep it inside that overlap
    same_platform_px: int = 3  # unverified: the y limit, inside the same overlap (QB99)
    rune_dy_px: int = 0  # unverified: the character dot's y minus the rune icon's y when the character
    #   stands at the rune (C22 measures; C12's panel frames give a first look;
    #   the dot overlaps the icon whenever Space works, QB99, so those frames are such positions)
    approach_walks: int = 5  # guess: final-approach walks per approach before UNREACHED
    approach_legs: int = 2  # guess: walk_leg calls to the target node per approach (a knock-off re-walks)
    bad_minimap_stop_s: float = BAD_PICTURE_STOP_S  # H150, H152 (Hong): how long in a row the minimap picture may
    #   be bad (not updating, or the character's dot not found) in the walk to a rune before the approach ends the
    #   run (BAD_MINIMAP); the walker's constant, so the 10 s lives in one place (BADPIC235 PLANR m5)
    outcome_poll_s: float = 0.02  # piece 3c: minimap poll period in C17's outcome window (repeats are dropped)
    outcome_spot_px: int = 4  # piece 3c: a match farther than this (either axis) from the rune is another
    #   icon in C17's outcome read (RuneWatch's moved_px default)

# The `RuneParams` fields `solve.read_outcome` reads (the outcome reader's settings), in the class's order. A saved
# outcome case records them (`saved_frames`, `case.json`'s `read_params`, M1254A) so a replay can use the ones its
# trip used.
OUTCOME_READ_FIELDS = ("outcome_window_s", "gone_frames", "outcome_poll_s", "outcome_spot_px")
