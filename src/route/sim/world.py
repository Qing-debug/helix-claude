"""Simulated world for route walking (plan task B9, contract C11).

A terrain of platforms (polylines sorted by x), movement physics for teleport, walk and drop, and injected errors
(no-op, overshoot, landing offset) drawn from one seeded `numpy` `Generator`. Positions are minimap pixels with a
top-left origin (y grows downward). Each move updates `pos` at once and appends a `MoveEffect`; `position_at`
replays the last effect over time (start until the schedule ends, then a linear settle to the end).

Where the plan is silent: a move with no landing surface stays put (a teleport or a drop keeps its kind and its
settle time), and an invalid direction is `nothing` with no draw. A knockback (a mob shoves the character after a
move, OFFP141) replaces the move's settle curve: the character shows at the move's end at once and is shoved from
there, so one effect is live at a time and `position_at` (it reads only `effects[-1]`) and `SimWorld.pos` never
disagree. Its curve moves x as well as y over the whole settle, so a shove along level ground is airborne.

A sideways teleport from a platform lands by the planner's rule (`_side_target`, Hong QB282, walk-fluid Task 4): the end
of the platform stops it, or it carries onto a platform that starts within its length and within
`side_teleport_land_dy_px` of the end's height; the landing offset is clamped into the platform it lands on. From the air
or a rope it lands as before (the first surface at or below y minus the side teleport's rise).

Ropes (the rope fix, H88; the marks are the map's rope file, `src.controller.rope_file`). A character on a rope is at
x `mark.x + ON_ROPE_DX` (where it reads) and `on_rope` is the mark's index; off every rope it is None. A rope grab needs
the character on a platform whose surface at the rope's read x is within `rope_top_px` of the mark's `top_y`, launched
within `rope_grab_px` of that x. The draws keep their places: a move first makes today's `_no_op()` draw (a no-op
returns as today and never grabs), the grab test comes after it and before `_draw()`'s landing draws, so a grab
replaces the landing and `injected` never holds both `ROPE_GRAB` and `LANDING`. A grab is followed by `_shoved` as
every move is.
- A `drop` from such a platform grabs the rope: the character ends at (read x, `top_y` + depth), depth one
  `rng.integers` draw from `rope_grab_depth_px`, capped at `bottom_y - 1`; kind `"drop"`, `injected` empty (the live
  mechanic, not noise), settle `drop_settle_s`.
- A `teleport(DOWN)` from such a platform grabs it only with `rope_grab_p > 0`: one `rng.random()` (drawn only under
  the launch condition) and, on a hit, the same end, kind `"teleport"`, `injected == (ROPE_GRAB,)`, settle
  `teleport_settle_s`. With `rope_grab_p == 0` nothing is drawn, so a run without grabs is bit-identical.
- On a rope, `walk` is `none`; `drop` climbs `rope_climb_px` down with no landing draw (x never changes), and when that
  would reach `bottom_y`, or the first surface at or below its y (a floor a px above `bottom_y` counts), it lands on
  that surface instead and leaves the rope; `teleport` is today's code from the rope's point and leaves the rope when it
  lands; `jump_off` moves x by `jump_off_px` and lands on
  the first surface at or below y (from a platform: at or below y minus the side teleport's rise), with settle
  `jump_air_s` plus the fall, and leaves the rope; a `knockback` that lands leaves the rope. A move that finds no
  surface stays where it is, on the rope if it was.
"""

import bisect
import json
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import cast

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.rope_file import ON_ROPE_DX, RopeMark
from src.input.protocol import Key

_ON_SURFACE_PX = 0.5        # a position is on a platform when its surface is within this many px of y
_SIDE_TELEPORT_RISE_PX = 6  # a sideways teleport lands on the first surface at or below y minus this
_WALK_OFF_PX = 0.5          # walking off a platform end looks for the surface this far past the end


@dataclass(frozen=True)
class SimPlatform:
    name: str
    droppable: bool
    points: tuple[tuple[float, float], ...]

    def surface_y(self, x: float) -> float | None:
        """Linear interpolation of the polyline at x; None outside [x0, xn]."""
        xs = [p[0] for p in self.points]
        if x < xs[0] or x > xs[-1]:
            return None
        i = bisect.bisect_left(xs, x)
        if xs[i] == x:
            return self.points[i][1]
        (x0, y0), (x1, y1) = self.points[i - 1], self.points[i]
        return y0 + (y1 - y0) * (x - x0) / (x1 - x0)


@dataclass(frozen=True)
class SimTerrain:
    minimap_size: tuple[int, int]
    platforms: tuple[SimPlatform, ...]

    def surface_below(self, x: float, y_from: float) -> tuple[int, float] | None:
        """The platform (index, y) with the smallest surface y >= y_from at x; None if none."""
        best: tuple[int, float] | None = None
        for i, platform in enumerate(self.platforms):
            y = platform.surface_y(x)
            if y is not None and y >= y_from and (best is None or y < best[1]):
                best = (i, y)
        return best


def _point_on(platform: SimPlatform, x: float) -> tuple[float, float]:
    """The point of `platform` at x, with x first clamped into its span (a landing never ends in the air)."""
    x = min(max(x, platform.points[0][0]), platform.points[-1][0])
    return x, cast(float, platform.surface_y(x))


def _is_number(v: object) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v)


def _parse_platform(i: int, raw: object) -> Result[SimPlatform, str]:
    if not isinstance(raw, dict):
        return Failure(f"platform {i} is not an object")
    for key in ("name", "droppable", "points"):
        if key not in raw:
            return Failure(f"platform {i} is missing key {key!r}")
    name, droppable, raw_points = raw["name"], raw["droppable"], raw["points"]
    if not isinstance(name, str):
        return Failure(f"platform {i}: name must be a string")
    if not isinstance(droppable, bool):
        return Failure(f"platform {name!r}: droppable must be a bool")
    if not isinstance(raw_points, list) or len(raw_points) < 2:
        return Failure(f"platform {name!r}: points must be a list of at least 2 [x, y] pairs")
    points: list[tuple[float, float]] = []
    for p in raw_points:
        if not isinstance(p, list) or len(p) != 2 or not all(_is_number(v) for v in p):
            return Failure(f"platform {name!r}: point {p!r} is not an [x, y] pair of numbers")
        if points and p[0] <= points[-1][0]:
            return Failure(f"platform {name!r}: points must be sorted by strictly increasing x")
        points.append((float(p[0]), float(p[1])))
    return Success(SimPlatform(name, droppable, tuple(points)))


def load_terrain(path: Path) -> Result[SimTerrain, str]:
    """Read a terrain fixture: {"minimap_size": [W, H], "platforms": [{"name", "droppable", "points"}, ...]}."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        return Failure(f"cannot read terrain {path}: {e}")
    if not isinstance(data, dict):
        return Failure("terrain must be a JSON object")
    for key in ("minimap_size", "platforms"):
        if key not in data:
            return Failure(f"terrain is missing key {key!r}")
    size = data["minimap_size"]
    if not (isinstance(size, list) and len(size) == 2
            and all(isinstance(v, int) and not isinstance(v, bool) and v > 0 for v in size)):
        return Failure(f"minimap_size must be [W, H] with positive ints, got {size!r}")
    if not isinstance(data["platforms"], list):
        return Failure("platforms must be a list")
    platforms: list[SimPlatform] = []
    for i, raw in enumerate(data["platforms"]):
        result = _parse_platform(i, raw)
        if not is_successful(result):
            return result
        platforms.append(result.unwrap())
    return Success(SimTerrain((size[0], size[1]), tuple(platforms)))


@dataclass(frozen=True)
class SimParams:
    walk_px_per_s: float = 12.5    # copy of MovementParams.walk_px_per_s (H81)
    teleport_settle_s: float = 0.35
    drop_settle_s: float = 0.25
    fall_px_per_s: float = 60.0
    link_latency_s: float = 0.03
    dot_above_foot_px: int = 3           # the dot's centre sits this many px above the foot (= position.DOT_TO_FOOT_PX)
    side_teleport_extra_px: float = 0.0  # a sideways teleport goes this much farther than the character's reach
    side_teleport_land_dy_px: float = 4.0  # copy of MovementParams.side_teleport_land_dy_px (QB282, 2026-11-13)
    knockback_air_s: float = 0.3         # how long a mob's shove keeps the character in the air
    rope_grab_px: float = 2.0            # a drop launched within this of a rope's read x grabs it
    rope_climb_px: float = 2.0           # a drop on a rope climbs down this far (live: 44, 46, 48, 49)
    rope_top_px: float = 1.5             # the launch surface at the rope's read x must be this near the mark's top_y
    jump_off_px: float = 4.0             # Alt + Left/Right moves the character this far sideways
    jump_air_s: float = 0.3              # and keeps it in the air this long


@dataclass(frozen=True)
class NoiseConfig:
    no_op_p: float = 0.06
    overshoot_p: float = 0.05
    overshoot_px: tuple[int, int] = (2, 4)
    landing_p: float = 0.10
    landing_px: tuple[int, int] = (1, 2)
    miss_p: float = 0.01
    node_offset_px: int = 0      # B14 shifts each map node's y by U{-k..k} before planning; the terrain stays
    knockback_p: float = 0.0     # a mob shoves the character after a move; 0 draws nothing
    knockback_px: tuple[int, int] = (3, 8)
    rope_grab_p: float = 0.0     # a teleport down over a rope grabs it; 0 draws nothing (a drop over one always does)
    rope_grab_depth_px: tuple[int, int] = (3, 9)  # a grab ends this far below the mark's top_y

    @staticmethod
    def off() -> "NoiseConfig":
        """Every probability 0."""
        return NoiseConfig(no_op_p=0.0, overshoot_p=0.0, landing_p=0.0, miss_p=0.0)


class InjectedError(StrEnum):
    NO_OP = "no_op"
    OVERSHOOT = "overshoot"
    LANDING = "landing"
    KNOCKBACK = "knockback"
    ROPE_GRAB = "rope_grab"


@dataclass(frozen=True)
class MoveEffect:
    kind: str                                  # "teleport" | "walk" | "drop" | "jump_off" | "knockback" | "none"
    start: tuple[float, float]
    end: tuple[float, float]
    t_end_ns: int
    settle_s: float
    injected: tuple[InjectedError, ...]


@dataclass
class _Draw:
    """The injected errors drawn for one move and the px they add."""
    injected: list[InjectedError] = field(default_factory=list)
    overshoot_px: int = 0
    landing_px: int = 0      # signed


class SimWorld:
    def __init__(self, terrain: SimTerrain, reach_h: int, reach_v: int, params: SimParams, noise: NoiseConfig,
                 rng: np.random.Generator, start: tuple[float, float], ropes: Sequence[RopeMark] = (),
                 reach_down: int | None = None) -> None:
        self.terrain = terrain
        self.reach_h = reach_h
        self.reach_v = reach_v
        self.reach_down = reach_v if reach_down is None else reach_down   # a teleport down falls the rest
        self.params = params
        self.noise = noise
        self.rng = rng
        if self._platform_at(start) is None:
            raise ValueError(f"start {start!r} is not within {_ON_SURFACE_PX} px of any platform surface")
        self.pos: tuple[float, float] = (float(start[0]), float(start[1]))
        self.effects: list[MoveEffect] = []
        self.ropes: tuple[RopeMark, ...] = tuple(ropes)
        self.on_rope: int | None = None   # the index of the rope the character hangs on
        self.rope_grabs = 0

    # --- helpers --------------------------------------------------------------------------------------------

    def _platform_at(self, pos: tuple[float, float]) -> int | None:
        """The platform whose surface at pos x is within 0.5 px of pos y (the closest one); None if none."""
        best: tuple[int, float] | None = None
        for i, platform in enumerate(self.terrain.platforms):
            y = platform.surface_y(pos[0])
            if y is not None and abs(y - pos[1]) <= _ON_SURFACE_PX and (best is None or abs(y - pos[1]) < best[1]):
                best = (i, abs(y - pos[1]))
        return None if best is None else best[0]

    def _no_op(self) -> bool:
        return bool(self.rng.random() < self.noise.no_op_p)

    def _draw(self, overshoot: bool, landing: bool) -> _Draw:
        """One rng.random() per applicable probability (overshoot, then landing), then the px of each hit."""
        hit_overshoot = overshoot and bool(self.rng.random() < self.noise.overshoot_p)
        hit_landing = landing and bool(self.rng.random() < self.noise.landing_p)
        draw = _Draw()
        if hit_overshoot:
            lo, hi = self.noise.overshoot_px
            draw.overshoot_px = int(self.rng.integers(lo, hi + 1))
            draw.injected.append(InjectedError.OVERSHOOT)
        if hit_landing:
            lo, hi = self.noise.landing_px
            sign = 1 if self.rng.random() < 0.5 else -1
            draw.landing_px = sign * int(self.rng.integers(lo, hi + 1))
            draw.injected.append(InjectedError.LANDING)
        return draw

    def _record(self, kind: str, end: tuple[float, float], now_ns: int, settle_s: float,
                injected: tuple[InjectedError, ...]) -> MoveEffect:
        effect = MoveEffect(kind, self.pos, (float(end[0]), float(end[1])), now_ns, settle_s, injected)
        self.pos = effect.end
        self.effects.append(effect)
        return effect

    def _no_op_effect(self, now_ns: int) -> MoveEffect:
        return self._record("none", self.pos, now_ns, 0.0, (InjectedError.NO_OP,))

    def _shoved(self, move: MoveEffect) -> MoveEffect:
        """`move`, after a mob's shove if one is drawn: no draw at all with `knockback_p == 0`, else one
        `rng.random()` for the hit and, on a hit only, one for the sign and one `rng.integers` for the size."""
        if self.noise.knockback_p > 0 and self.rng.random() < self.noise.knockback_p:
            lo, hi = self.noise.knockback_px
            sign = 1 if self.rng.random() < 0.5 else -1
            self.knockback(sign * int(self.rng.integers(lo, hi + 1)), move.t_end_ns)
        return move

    def _rope_under(self, platform: int) -> int | None:
        """The rope a drop or a teleport down from `platform` at `pos` grabs: launched within `rope_grab_px` of the
        rope's read x, from a surface within `rope_top_px` of the mark's `top_y` at that x."""
        for i, mark in enumerate(self.ropes):
            read_x = mark.x + ON_ROPE_DX
            surface = self.terrain.platforms[platform].surface_y(read_x)
            if (surface is not None and abs(self.pos[0] - read_x) <= self.params.rope_grab_px
                    and abs(surface - mark.top_y) <= self.params.rope_top_px):
                return i
        return None

    def _grab(self, rope: int, kind: str, settle_s: float, injected: tuple[InjectedError, ...],
              now_ns: int) -> MoveEffect:
        """The character ends on `rope`, one `rng.integers` draw (the depth) below its top, then `_shoved`."""
        mark = self.ropes[rope]
        lo, hi = self.noise.rope_grab_depth_px
        depth = int(self.rng.integers(lo, hi + 1))
        end = (float(mark.x + ON_ROPE_DX), float(min(mark.top_y + depth, mark.bottom_y - 1)))
        effect = self._record(kind, end, now_ns, settle_s, injected)
        self.on_rope = rope
        self.rope_grabs += 1
        return self._shoved(effect)

    def _climb(self, rope: int, now_ns: int) -> MoveEffect:
        """A drop on a rope: down `rope_climb_px`; at the mark's `bottom_y`, or when the climb reaches the first surface at
        or below its y (a terrain whose floor sits above `bottom_y`), it stands on that surface and leaves the rope."""
        x, y = self.pos
        y_new = y + self.params.rope_climb_px
        landing = self.terrain.surface_below(x, y)
        if y_new < self.ropes[rope].bottom_y and (landing is None or y_new < landing[1]):
            return self._shoved(self._record("drop", (x, y_new), now_ns, self.params.drop_settle_s, ()))
        if landing is None:  # no surface under the rope (cannot happen on FF2): stay on it, like a drop with no landing
            return self._shoved(self._record("drop", self.pos, now_ns, self.params.drop_settle_s, ()))
        self.on_rope = None
        settle_s = self.params.drop_settle_s + (landing[1] - y) / self.params.fall_px_per_s
        return self._shoved(self._record("drop", (x, landing[1]), now_ns, settle_s, ()))

    def _side_target(self, x: float, y: float, sign: int, length: float) -> tuple[float, float] | None:
        """Where a sideways teleport of `length` px toward `sign` (+1 right, -1 left) from (x, y) lands, before any
        landing offset: the world's copy of the planner's `RouteGraph.side_landing` (Hong, QB282). From a platform it goes
        the full length, unless that passes the platform's end: then it stops at the end, or, when another platform starts
        within `length` of x in that direction and within `side_teleport_land_dy_px` of the end's height, it lands on that
        platform (clamped into its span); with several the nearest wins, a tie goes to the first. The world has no marks, so
        every platform end stops it. Off every platform (in the air, on a rope) it is today's landing: the first surface
        at or below y minus the side teleport's rise at x + length, None with no surface."""
        current = None if self.on_rope is not None else self._platform_at((x, y))   # a rope is not a platform
        x_new = x + sign * length
        if current is None:
            landing = self.terrain.surface_below(x_new, y - _SIDE_TELEPORT_RISE_PX)
            return None if landing is None else (x_new, landing[1])
        platforms = self.terrain.platforms
        points = platforms[current].points
        end_x, end_y = points[-1] if sign > 0 else points[0]
        if sign * (x_new - end_x) <= 0:
            return _point_on(platforms[current], x_new)
        best: tuple[float, int] | None = None   # (distance from x, platform index)
        for index, other in enumerate(platforms):
            if index == current:
                continue
            near_x, near_y = other.points[0] if sign > 0 else other.points[-1]
            distance = sign * (near_x - x)
            if (sign * (near_x - end_x) > 0 and 0 < distance <= length
                    and abs(near_y - end_y) <= self.params.side_teleport_land_dy_px
                    and (best is None or distance < best[0])):
                best = (distance, index)
        return (end_x, end_y) if best is None else _point_on(platforms[best[1]], x_new)

    # --- moves ----------------------------------------------------------------------------------------------

    def knockback(self, dx_px: float, now_ns: int) -> MoveEffect:
        """A mob shoves the character `dx_px` sideways from where it stands, starting at `now_ns`: it lands on the
        first surface at or below its y minus the side teleport's rise, or stays put with none there."""
        x, y = self.pos
        settle_s = self.params.knockback_air_s
        landing = self.terrain.surface_below(x + dx_px, y - _SIDE_TELEPORT_RISE_PX)
        if landing is None:
            return self._record("knockback", self.pos, now_ns, settle_s, (InjectedError.KNOCKBACK,))
        self.on_rope = None
        settle_s += max(0.0, landing[1] - y) / self.params.fall_px_per_s
        return self._record("knockback", (x + dx_px, landing[1]), now_ns, settle_s, (InjectedError.KNOCKBACK,))

    def teleport(self, direction: Key, now_ns: int) -> MoveEffect:
        if direction not in (Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN):
            return self.nothing(now_ns)
        if self._no_op():
            return self._no_op_effect(now_ns)
        if direction == Key.DOWN and self.noise.rope_grab_p > 0 and self.on_rope is None:
            current = self._platform_at(self.pos)
            rope = None if current is None else self._rope_under(current)
            if rope is not None and bool(self.rng.random() < self.noise.rope_grab_p):
                return self._grab(rope, "teleport", self.params.teleport_settle_s, (InjectedError.ROPE_GRAB,), now_ns)
        x, y = self.pos
        sideways = direction in (Key.LEFT, Key.RIGHT)
        draw = self._draw(overshoot=sideways, landing=True)
        injected = tuple(draw.injected)
        fall_px = self.params.fall_px_per_s
        if sideways:
            sign = 1 if direction == Key.RIGHT else -1
            length = self.reach_h + self.params.side_teleport_extra_px + draw.overshoot_px
            if self.on_rope is not None or self._platform_at(self.pos) is None:
                # In the air or on a rope: no platform end stops it. Today's landing, the offset moves it first.
                end = self._side_target(x, y, sign, length + sign * draw.landing_px)
            else:
                end = self._side_target(x, y, sign, length)
                landed = None if end is None else self._platform_at(end)
                if end is not None and landed is not None:   # the offset stays on the platform it lands on
                    end = _point_on(self.terrain.platforms[landed], end[0] + draw.landing_px)
        else:
            x_new = x + draw.landing_px
            landing = self.terrain.surface_below(x_new, y - self.reach_v if direction == Key.UP else y + 1)
            end = None if landing is None else (x_new, landing[1])
        if end is None:
            return self._shoved(self._record("teleport", self.pos, now_ns, self.params.teleport_settle_s, injected))
        self.on_rope = None
        x_new, y_land = end
        if direction == Key.DOWN:
            fall = max(0.0, (y_land - y) - self.reach_down)
        else:
            fall = max(0.0, y_land - y)
        return self._shoved(self._record("teleport", (x_new, y_land), now_ns,
                                         self.params.teleport_settle_s + fall / fall_px, injected))

    def walk(self, direction: Key, held_ms: float, now_ns: int) -> MoveEffect:
        if direction not in (Key.LEFT, Key.RIGHT):
            return self.nothing(now_ns)
        if self._no_op():
            return self._no_op_effect(now_ns)
        current = self._platform_at(self.pos)
        if current is None or self.on_rope is not None:  # off every surface, or on a rope: same as drop's "none"
            return self._record("none", self.pos, now_ns, 0.0, ())
        x, y = self.pos
        draw = self._draw(overshoot=True, landing=False)
        injected = tuple(draw.injected)
        platform = self.terrain.platforms[current]
        sign = 1 if direction == Key.RIGHT else -1
        x_new = x + sign * (held_ms / 1000 * self.params.walk_px_per_s + draw.overshoot_px)
        x_first, x_last = platform.points[0][0], platform.points[-1][0]
        x_end = x_last if sign > 0 else x_first
        if (x_new - x_end) * sign > 0:
            below = self.terrain.surface_below(x_end + sign * _WALK_OFF_PX, y + 1)
            # No surface past the end (the map's edge): stop at the end of the current platform.
            end = (x_end, platform.surface_y(x_end)) if below is None else (x_end, below[1])
        else:
            end = (x_new, platform.surface_y(x_new))
        settle_s = max(0.0, end[1] - y) / self.params.fall_px_per_s
        return self._shoved(self._record("walk", end, now_ns, settle_s, injected))

    def drop(self, now_ns: int) -> MoveEffect:
        if self._no_op():
            return self._no_op_effect(now_ns)
        if self.on_rope is not None:
            return self._climb(self.on_rope, now_ns)
        current = self._platform_at(self.pos)
        if current is None or not self.terrain.platforms[current].droppable:
            return self._record("none", self.pos, now_ns, 0.0, ())
        rope = self._rope_under(current)
        if rope is not None:
            return self._grab(rope, "drop", self.params.drop_settle_s, (), now_ns)
        x, y = self.pos
        draw = self._draw(overshoot=False, landing=True)
        injected = tuple(draw.injected)
        x_new = x + draw.landing_px
        landing = self.terrain.surface_below(x_new, y + 1)
        if landing is None:  # no surface below (cannot happen on FF2): stay, like a teleport with no landing
            return self._shoved(self._record("drop", self.pos, now_ns, self.params.drop_settle_s, injected))
        y_land = landing[1]
        settle_s = self.params.drop_settle_s + (y_land - y) / self.params.fall_px_per_s
        return self._shoved(self._record("drop", (x_new, y_land), now_ns, settle_s, injected))

    def jump_off(self, direction: Key, now_ns: int) -> MoveEffect:
        """Alt + Left/Right: `jump_off_px` sideways, landing from a rope on the first surface at or below its y, from a
        platform on the first at or below y minus the side teleport's rise; no surface: stays. Leaves the rope."""
        if direction not in (Key.LEFT, Key.RIGHT):
            return self.nothing(now_ns)
        if self._no_op():
            return self._no_op_effect(now_ns)
        x, y = self.pos
        x_new = x + (self.params.jump_off_px if direction == Key.RIGHT else -self.params.jump_off_px)
        landing = self.terrain.surface_below(x_new, y if self.on_rope is not None else y - _SIDE_TELEPORT_RISE_PX)
        if landing is None:
            return self._shoved(self._record("jump_off", self.pos, now_ns, self.params.jump_air_s, ()))
        self.on_rope = None
        settle_s = self.params.jump_air_s + max(0.0, landing[1] - y) / self.params.fall_px_per_s
        return self._shoved(self._record("jump_off", (x_new, landing[1]), now_ns, settle_s, ()))

    def nothing(self, now_ns: int) -> MoveEffect:
        """A schedule that moves nothing: no draw, no move."""
        return self._record("none", self.pos, now_ns, 0.0, ())

    def position_at(self, t_ns: int) -> tuple[float, float]:
        if not self.effects:
            return self.pos
        last = self.effects[-1]
        if t_ns < last.t_end_ns:
            return last.start
        settle_ns = last.settle_s * 1e9
        elapsed = t_ns - last.t_end_ns
        if elapsed >= settle_ns:
            return last.end
        frac = elapsed / settle_ns
        y = last.start[1] + (last.end[1] - last.start[1]) * frac
        if last.kind == "knockback":  # a shove is in the air the whole settle: x moves too
            return (last.start[0] + (last.end[0] - last.start[0]) * frac, y)
        return (last.end[0], y)
