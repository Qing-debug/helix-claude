"""The rune trip's pure approach helpers (plan contract R9, approach part; plan task C15, build unit U15).

`ground_point` is the point the walker reads when the character stands at the rune; `target_node` is the map node the
approach walks to; `in_reach` says whether a read is close enough to press Space. The rune trip itself (`Approach`,
the retry loop) comes in the later units.
"""

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.node import Node
from src.route.locate import attach, attach_standing
from src.route.position import DOT_TO_FOOT_PX
from src.route.route_graph import RouteGraph
from src.rune_solver.rune_params import RuneParams


def ground_point(rune_pos: tuple[int, int], params: RuneParams) -> tuple[int, int]:
    """The foot point (H85) when the character stands at the rune with its dot `rune_dy_px` below the icon's centre.

    RUNE222-U03-D1 = B: `rune_dy_px` keeps R7's meaning (dot y minus icon y), so the foot point adds DOT_TO_FOOT_PX.
    """
    x, y = rune_pos
    return (x, y + params.rune_dy_px + DOT_TO_FOOT_PX)


def target_node(rg: RouteGraph, rune_pos: tuple[int, int], params: RuneParams) -> Result[tuple[Node, int], str]:
    """The node the approach walks to, and its platform index.

    `attach` of the ground point; if that fails, the loose attach (RUNE222-U03-D3 = C'): `attach_standing` snaps it to
    the nearest platform line within standing_band_px, and `attach` places the snapped point. Both failing returns
    the Failure of `attach` on the ground point. The node is the one on the anchor's platform nearest by x (ties go to
    platform order).
    """
    ground = ground_point(rune_pos, params)
    anchored = attach(rg, ground)
    if not is_successful(anchored):
        snapped = attach_standing(rg, ground)
        if not is_successful(snapped):
            return Failure(anchored.failure())
        anchored = attach(rg, snapped.unwrap())
        if not is_successful(anchored):
            return Failure(anchored.failure())
    anchor = anchored.unwrap()
    # A1-A3 always set the platform index (route/locate.py); the Optional is the type of Anchor.platform.
    assert anchor.platform is not None
    gx = ground[0]
    node = min(rg.terrain.platforms[anchor.platform], key=lambda n: abs(n.minimap_position[0] - gx))
    return Success((node, anchor.platform))


def in_reach(char_pos: tuple[int, int], rune_pos: tuple[int, int], params: RuneParams) -> bool:
    """Whether the raw read `char_pos` is within reach of the rune: `reach_px` on x and `same_platform_px` on y,
    measured from `ground_point`."""
    gx, gy = ground_point(rune_pos, params)
    return abs(char_pos[0] - gx) <= params.reach_px and abs(char_pos[1] - gy) <= params.same_platform_px
