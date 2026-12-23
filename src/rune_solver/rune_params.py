"""The rune solver's tunable numbers (plan contract R7, `RuneParams`; plan task C15, build unit U15).

Every field that the plan calls a guess is marked "unverified" or "guess" here and is measured in the supervised
session (C22). `OUTCOME_READ_FIELDS` names the ones an answer is judged with.
"""

from dataclasses import dataclass

from src.route.bad_picture import BAD_PICTURE_STOP_S


@dataclass(frozen=True)
class RuneParams:  # N3PC67-D4 → A: no deadline logic; "unverified" fields are measured in C22
    retry_wait_s: float = 2.0  # H193 (Hong): from the end of a round that sent the interact key to the next round. With
    #   the 3 s of the outcome window it is longer than the 3 to 4 s the game makes her wait after a failed answer (H167)
    unreached_wait_s: float = 0.5  # H193: the same after a round that sent no interact key (not reached, key refused)
    panel_wait_s: float = 2.0  # unverified: after Space, how long to look for the panel ([Hong] H-1)
    panel_poll_s: float = 0.05  # wait after a panel read that found no panel, a wrong count or no frame
    burst_s: float = 1.2  # H133: the slowest measured turn 0.89 s + one jerk 0.13 s + spare, so every spinning arrow shows a full turn and its jerk; unverified against the arrow time limit (unknown, QB91)
    outcome_window_s: float = 3.0  # unverified; C17/C22 measure
    gone_frames: int = 5
    reach_px: float = 7.5  # H165 (Hong): minimap px sideways. In the recording of 2026-12-14 Space worked from 5.5 px
    #   left to 7.5 px right, the farthest tried; reads are whole px, so it acts as 7. The dot does not have to cover
    #   the icon (H165 corrects QB99)
    same_platform_px: int = 3  # the y limit (H165 keeps it): a platform's own step of 1 px is inside
    exact_px: int = 2  # how far from the rune's own x counts as its exact spot, where she walks after an interact key
    #   that opened no panel; a walk ends within 2 px of its target 64 % of the time, and five are allowed
    rune_dy_px: int = 1  # H166: the character dot's y minus the rune icon's y when she stands at the rune: +0.5 to +1.5
    #   at every place where the key worked in the recording of 2026-12-14
    approach_walks: int = 5  # guess: final-approach walks per approach before UNREACHED
    approach_legs: int = 2  # guess: walk_leg calls to the target node per approach (a knock-off re-walks)
    bad_minimap_stop_s: float = BAD_PICTURE_STOP_S  # H150, H152 (Hong): how long in a row the minimap picture may
    #   be bad (not updating, or the character's dot not found) in the walk to a rune before the approach ends the
    #   run (BAD_MINIMAP); the walker's constant, so the 10 s lives in one place (BADPIC235 PLANR m5)
    outcome_poll_s: float = 0.02  # piece 3c: minimap poll period in the outcome window and in the look (repeats are dropped)
    outcome_spot_px: int = 4  # piece 3c: a match farther than this (either axis) from the rune is another
    #   icon when an answer is judged (RuneWatch's moved_px default)
    clear_px: int = 9  # DES-B5a 2.5: how far her dot must be from the rune icon's centre, on x or on y, before a picture
    #   without the icon says that the rune is gone: nearer, the dot hides the icon. The watch has the same 9 of its own
    step_px: int = 14  # how far from the icon she steps to look at it: `clear_px` and 1.5 times the 3 px by which short
    #   walks miss (FLUID164)
    clear_look_s: float = 1.5  # how long the icon must stay away in such pictures. Her pet hid it for up to 0.95 s in the
    #   recording of 2026-12-14
    look_limit_s: float = 4.0  # with no answer this long after she stood clear, the look ends UNKNOWN
    panel_life_s: float = 10.5  # after its first picture a panel counts as closed: the game closes it after 10 s, and
    #   half a second to spare. Below 10 s she could walk into a panel that is still open

# The `RuneParams` fields an answer is judged with (`solve.wait_outcome`, `RuneTrip._look`, `solve.judge_look`), in the
# class's order. A saved outcome case records them (`saved_frames`, `case.json`'s `read_params`, M1254A), so a replay
# judges with the numbers its trip had. A new name here changes the case's format.
OUTCOME_READ_FIELDS = ("outcome_window_s", "gone_frames", "outcome_poll_s", "outcome_spot_px", "clear_px", "clear_look_s",
                       "look_limit_s")
