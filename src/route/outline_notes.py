"""What a run tells the outline fill (`controller/outline.py`), which may not import `src.route` (OUTLINE spec 1)."""

from src.classes.classes import CharacterClass
from src.controller.outline import Reach, RowRule
from src.route.params import MovementParams


def fill_numbers(params: MovementParams, character: CharacterClass) -> tuple[Reach, RowRule]:
    """The reach and the level rule of a run with `params`, for `MapleAgent(reach=..., row_rule=...)`. A vertical
    number that `params` leaves to the class is the class's. `RowRule.level_px` is the agent's own."""
    own = character.max_vertical_traversal_dist
    up = own if params.up_reach_px is None else params.up_reach_px
    down = own if params.down_teleport_px is None else params.down_teleport_px
    return Reach(up, down), RowRule(slope_px=params.slope_max_dy_px, slope_grade=params.slope_max_grade)
