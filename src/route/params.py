"""Movement parameters for route walking (plan contract C3): tunable numbers and their validation."""

import math
from collections.abc import Callable
from dataclasses import dataclass, fields
from typing import Any, TypeGuard

from returns.result import Failure, Result, Success

from src.classes.classes import CharacterClass
from src.classes.moves import MoveSet, SideKind, UpKind, numbers_of
from src.classes.table import class_data_of


@dataclass(frozen=True)
class MovementParams:
    arrive_px: int = 2             # leg target reached when |dx| <= 2 and |dy| <= 2 (MapleAgent visit radius, G22)
    slope_max_dy_px: int = 6       # DC2
    slope_max_grade: float = 0.5   # DC2: |dy| <= grade * |dx|
    near_x_px: int = 5             # DC3
    attach_y_px: int = 3           # DC5
    walk_px_per_s: float = 12.5    # measured 2026-11-03: 12.6 px/s, 0.2 px coast, 25 live walks (H81; was an 8.0 estimate)
    walk_under_px: int = 17        # QB266 (2026-11-13): a node closer than this is walked to, not teleported past
    side_teleport_land_dy_px: int = 4  # QB282 (2026-11-13): a sideways teleport carries onto a platform this close in height
    # Only `TeleportRule.launch` reads the next field (A2's margin and the gap cap, H112). It must be more than `arrive_px`
    # and at most the class's horizontal reach plus `arrive_px`. At or below `arrive_px` the cap is 0 px and no gap is
    # offered; above reach plus `arrive_px` the GAP edge disappears with no error. A second class needs its own measurement.
    shortest_side_teleport_px: int = 18  # H103: the shortest of 64 recorded flat sideways teleports; A2's gap margin
    teleport_s: float = 0.55       # ESTIMATE: keys + animation of one teleport
    drop_base_s: float = 0.35      # ESTIMATE: keys + start of a drop
    fall_px_per_s: float = 60.0    # ESTIMATE
    max_walk_ms: float = 4000.0    # one walk is at most this; longer distances are re-planned
    ability_mix_band: float = 0.3  # PB-D3; not read since H87 (kept: saved step-log headers carry it)
    progress_eps_s: float = 0.05   # a new best cost-to-go must beat the old by more than this
    stall_s: float = 10.0          # specB:L64
    poll_s: float = 0.05           # position poll interval while settling or waiting
    min_settle_s: float = 0.15     # wait at least this after a move before settling
    settle_timeout_s: float = 2.0
    standing_s: float = 0.5         # QB213: read still this long = standing
    standing_band_px: int = 6       # QB213: a standing character attaches to a platform line this close, above or below
    rope_still_s: float = 0.1       # C9 (H88): a read in a rope zone held this long is the character on the rope
    rope_zone_half_px: int = 2      # C1 (H88): a rope zone reaches this far either side of the rope's read column
    rope_blink_tries: int = 2       # C2 (H88): blinks toward the nearer platform before the one jump off
    # DES-B10: what the class can do and how far, in place of the two reach numbers of its `CharacterClass`. Each default
    # means "as before the split", so a step log from before it loads and gives the same graph. Compare the kinds with
    # `==` or by table, never `is`: read from a log they are plain strings.
    side_kind: SideKind = SideKind.TELEPORT
    side_usual_px: int | None = None     # length of one side move (`rg.reach_h`); None = the path graph's horizontal number
    side_s: float | None = None          # read through `side_time_s`; None = `teleport_s`
    up_kind: UpKind = UpKind.TELEPORT
    up_reach_px: int | None = None       # `rg.reach_v`; None = the path graph's vertical number
    up_s: float | None = None            # read through `up_time_s`; None = `teleport_s`
    down_teleport_px: int | None = None  # `rg.down_px`; None = the path graph's vertical number, 0 = drops only
    cross_gaps: bool = True              # False = a number that decides where a side move lands has no source: cross no gap

    @property
    def side_time_s(self) -> float:
        return self.teleport_s if self.side_s is None else self.side_s

    @property
    def up_time_s(self) -> float:
        return self.teleport_s if self.up_s is None else self.up_s


_MAX_WALK_MS_LIMIT = 5000.0  # a WALK draw at T = 5000 has SD ~210 ms, far below the 6553.5 ms per-step cap (G12/G14)


def _is_int(v: object) -> TypeGuard[int]:
    return isinstance(v, int) and not isinstance(v, bool)


def _is_real(v: object) -> TypeGuard[float]:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _none_or_px(v: object) -> bool:
    return v is None or (_is_int(v) and v >= 0)


def _none_or_seconds(v: object) -> bool:
    return v is None or (_is_real(v) and v > 0)


# Field -> (test, the words of its refusal)
_SPLIT_CHECKS: dict[str, tuple[Callable[[object], bool], str]] = {
    "side_kind": (lambda v: v in tuple(SideKind), f"one of {', '.join(SideKind)}"),
    "up_kind": (lambda v: v in tuple(UpKind), f"one of {', '.join(UpKind)}"),
    "side_usual_px": (_none_or_px, "None or an int >= 0"),
    "up_reach_px": (_none_or_px, "None or an int >= 0"),
    "down_teleport_px": (_none_or_px, "None or an int >= 0"),
    "side_s": (_none_or_seconds, "None or finite and > 0"),
    "up_s": (_none_or_seconds, "None or finite and > 0"),
    "cross_gaps": (lambda v: isinstance(v, bool), "True or False"),
}


def validate(p: MovementParams) -> Result[MovementParams, str]:
    for f in fields(p):
        v = getattr(p, f.name)
        if f.name in _SPLIT_CHECKS:
            fits, wanted = _SPLIT_CHECKS[f.name]
            if not fits(v):
                return Failure(f"{f.name} must be {wanted}, got {v!r}")
        elif f.name == "rope_blink_tries" and v == 0 and _is_int(v):
            if p.up_kind == UpKind.TELEPORT and p.down_teleport_px != 0:
                return Failure("rope_blink_tries may be 0 only for a class without a teleport up and down, got 0")
        elif f.type in (int, "int"):
            if not _is_int(v) or v < 1:
                return Failure(f"{f.name} must be an int >= 1, got {v!r}")
        elif f.name == "ability_mix_band":
            if not _is_real(v) or v < 0:
                return Failure(f"{f.name} must be finite and >= 0, got {v!r}")
        else:
            if not _is_real(v) or v <= 0:
                return Failure(f"{f.name} must be finite and > 0, got {v!r}")
    if p.slope_max_grade > 1:
        return Failure(f"slope_max_grade must be <= 1, got {p.slope_max_grade!r}")
    if p.max_walk_ms > _MAX_WALK_MS_LIMIT:
        return Failure(f"max_walk_ms must be <= {_MAX_WALK_MS_LIMIT}, got {p.max_walk_ms!r}")
    if p.min_settle_s >= p.settle_timeout_s:
        return Failure(
            f"min_settle_s ({p.min_settle_s!r}) must be < settle_timeout_s ({p.settle_timeout_s!r})"
        )
    return _validate_split(p)


def _validate_split(p: MovementParams) -> Result[MovementParams, str]:
    """The fields of DES-B10 against each other; `validate` has checked each alone."""
    if (p.up_reach_px is None) != (p.down_teleport_px is None):
        return Failure(f"up_reach_px ({p.up_reach_px!r}) and down_teleport_px ({p.down_teleport_px!r}) must both be given "
                       "or both be None")
    if p.side_kind == SideKind.TELEPORT and p.side_usual_px is not None:
        # outside these the graph has no gap link, with no error (`TeleportRule.launch`)
        if p.shortest_side_teleport_px <= p.arrive_px:
            return Failure(f"shortest_side_teleport_px ({p.shortest_side_teleport_px!r}) must be more than arrive_px "
                           f"({p.arrive_px!r})")
        if p.side_usual_px < p.shortest_side_teleport_px:
            return Failure(f"side_usual_px ({p.side_usual_px!r}) must be at least shortest_side_teleport_px "
                           f"({p.shortest_side_teleport_px!r})")
    if p.up_kind == UpKind.TELEPORT and p.up_reach_px == 0:
        return Failure("up_reach_px must be above 0 for a teleport up, got 0")
    if p.up_kind == UpKind.NONE and p.up_reach_px != 0:
        return Failure(f"up_reach_px must be 0 for a class with no way up, got {p.up_reach_px!r}")
    return Success(p)


def vertical_reach_px(p: MovementParams) -> int | None:
    """How far up and down the path graph of a run with `p` must look (`MapleAgent(vertical_reach_px=...)`): the larger
    of its two vertical numbers, None when `p` leaves them to the class. Whoever builds a graph for a run passes it, so
    a replay gets the run's graph from the header alone."""
    if p.up_reach_px is None or p.down_teleport_px is None:
        return None
    return max(p.up_reach_px, p.down_teleport_px)


_BUILT_SIDE = frozenset({SideKind.NONE, SideKind.TELEPORT})
_BUILT_UP = frozenset({UpKind.NONE, UpKind.TELEPORT})
_KIND_WORDS = {
    SideKind.AIR_JUMP: "an air jump",
    UpKind.UP_JUMP: "an up jump",
}


def _whole(value: float) -> int:
    """Rounded down; the little that is added keeps e.g. 0.29 * 100 px at 29."""
    return math.floor(value + 1e-9)


def params_for(moves: MoveSet) -> Result[MovementParams, str]:
    """The walker's numbers for a class with `moves`. `Failure` for a kind that is not built, or for numbers that do not
    fit together (`validate`); the caller that knows the class puts its name in front."""
    side, up = moves.side, moves.up
    for kind, built in ((side.kind, _BUILT_SIDE), (up.kind, _BUILT_UP)):
        if kind not in built:
            return Failure(f"Helix cannot do {_KIND_WORDS[kind]} yet")
    for name, number in numbers_of(moves).items():
        if not _is_real(number.value) or number.value < 0:
            return Failure(f"{name} must be finite and >= 0, got {number.value!r}")

    # Whole px are ints: the planned moves and their digests tell 4 from 4.0
    numbers: dict[str, Any] = {
        "side_kind": side.kind,
        "up_kind": up.kind,
        "up_reach_px": 0 if up.kind == UpKind.NONE else _whole(up.reach_px.value),
        "down_teleport_px": _whole(moves.down_teleport_px.value),
        "walk_px_per_s": moves.walk_px_per_s.value,
    }
    if side.kind == SideKind.NONE:
        numbers["side_usual_px"] = 0
    else:
        if side.longest_px.value < side.usual_px.value:
            return Failure(f"side.longest_px ({side.longest_px.value!r}) must be at least side.usual_px "
                           f"({side.usual_px.value!r})")
        usual = _whole(side.usual_px.value + 0.5)
        # `validate` would name the fields these fill, which are not the names a profile has
        if usual <= MovementParams.arrive_px:
            return Failure(f"side.usual_px must be more than {MovementParams.arrive_px}, got {side.usual_px.value!r}")
        if _whole(side.land_dy_px.value) < 1:
            return Failure(f"side.land_dy_px must be at least 1, got {side.land_dy_px.value!r}")
        lands = (side.usual_px, side.shortest_px, side.longest_px, side.land_dy_px, side.rise_px)
        numbers |= {
            "side_usual_px": usual,
            "shortest_side_teleport_px": _whole(side.shortest_px.value),
            "side_teleport_land_dy_px": _whole(side.land_dy_px.value),
            "walk_under_px": usual - MovementParams.arrive_px,  # QB266: a hop that ends within arrive_px of the goal is fine
            "cross_gaps": all(number.source is not None for number in lands if number is not None),
        }
    if side.kind == SideKind.TELEPORT:
        numbers["teleport_s"] = side.time_s.value
    elif up.kind == UpKind.TELEPORT:
        numbers["teleport_s"] = up.time_s.value
    if up.kind != UpKind.NONE and up.time_s.value != numbers.get("teleport_s", MovementParams.teleport_s):
        numbers["up_s"] = up.time_s.value
    if up.kind != UpKind.TELEPORT or numbers["down_teleport_px"] == 0:
        numbers["rope_blink_tries"] = 0  # with no teleport down, a drop over a marked rope would be blinked back from
    return validate(MovementParams(**numbers))


def params_of(character: CharacterClass) -> Result[MovementParams, str]:
    """`params_for` the first row of the character's class; the defaults for a class that is not in the table."""
    data = class_data_of(character)
    return Success(MovementParams()) if data is None else params_for(data.moves[0])
