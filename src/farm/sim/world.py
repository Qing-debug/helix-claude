"""The simulated game around `SimWorld`: monsters, casts, HP, MP, EXP and what the screen shows (DES-B2b 2.8).

It proves the farm's logic, not how fast she farms: the numbers here are made up unless a source stands beside them.
All spawn points of a stop lie ahead of the way she must face there, so an attack the wrong way kills nothing.

The script of a run changes this object from events of the clock, and the watches of `watches.py` read it: HP, MP, `hit`,
and the fields under "for the script".
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from src.classes.kit import Reach, Role, SkillKind
from src.farm.plan import FarmPlan
from src.farm.sim.clock import FarmClock
from src.input.protocol import Key
from src.profile.active_kit import ActiveKit, ActiveSkill
from src.route.sim.world import SimWorld
from src.screen.types import HudState

REFILL_NS = 7_560_000_000  # all monsters are back at every multiple of it (community figure, R1b 1b)
GAME_PX_PER_MINIMAP_PX = 16.0  # [first value] for a plan without a measured one
UNKNOWN_REACH = Reach(ahead_px=100, behind_px=0, up_px=100, down_px=100)  # of a skill without a measured one
POTION, POTION_AFTER_NS = 0.4, 500_000_000  # what a potion gives, and how long after its key
MOVED_PX = 3  # a move of this length shows that the keys reach the game

_ARROWS = (Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN)
_NS = 1_000_000_000


@dataclass(frozen=True)
class FarmParams:
    """Shares are parts of a full bar (HP, MP) or of a level (EXP)."""

    hits_per_s: float = 0.0  # evenly spread
    hp_per_hit: float = 0.02
    mp_per_cast: float = 0.0
    exp_per_kill: float = 0.0001


@dataclass(frozen=True)
class SimCast:
    """One press of a skill's key that reached the game."""

    t_ns: int  # the end of its schedule
    skill_id: str
    refill: int  # it came after refill number t_ns // REFILL_NS and before the next one
    met: int  # spawn points in its box, with a monster or without; 0 for a skill that is no attack
    kills: int
    wasted: Literal["cooldown", "needs", "mp"] | None  # why the game did nothing


class FarmWorld:
    def __init__(self, sim: SimWorld, clock: FarmClock, plan: FarmPlan, kit: ActiveKit, *, hp_key: Key | None = None,
                 mp_key: Key | None = None, params: FarmParams = FarmParams()) -> None:
        self.sim = sim  # where she is; `SimPositionSource` reads it
        self.params = params
        self.hp = self.mp = 1.0
        self.exp = 0.0
        self.level = kit.level
        self.facing: Key = Key.RIGHT
        self._at = sim.pos  # where the newest schedule found her, in the air too
        self.lock_until_ns = 0  # a schedule sent before it is lost (`FarmLink`)
        self.casts: list[SimCast] = []

        # for the script
        self.title_active = True
        self.other_player = False
        self.person_at_pc = False
        self.edit: Callable[[HudState], HudState | None] = lambda state: state  # what a picture shows; None: none came

        self._clock = clock
        self._kit = kit
        self._by_key = {skill.key: skill for skill in kit.skills}
        self._hp_key, self._mp_key = hp_key, mp_key
        self._scale = plan.game_px_per_minimap_px or GAME_PX_PER_MINIMAP_PX
        self._spawns = self._spawn_points(plan)
        self._dead: set[int] = set()  # places in `_spawns`, since refill number `_refill`
        self._refill = -1
        self._cast_ns: dict[str, int] = {}  # the last cast of each skill that worked
        if params.hits_per_s > 0:
            clock.every(round(_NS / params.hits_per_s), self.hit)

    @property
    def first_move_ns(self) -> int | None:
        """When she had moved `MOVED_PX` or more by a key for the first time."""
        return next((move.t_end_ns for move in self.sim.effects if move.kind not in ("none", "knockback")
                     and max(abs(move.end[0] - move.start[0]), abs(move.end[1] - move.start[1])) >= MOVED_PX), None)

    def hit(self) -> None:
        self.hp = max(0.0, self.hp - self.params.hp_per_hit)

    # --- what the keys do, called by `FarmLink`

    def before(self, keys: tuple[Key, ...], t_end_ns: int) -> None:
        """Every schedule that the game gets, before it moves her. She faces the way of its last Left or Right."""
        self._at = self.sim.position_at(t_end_ns)
        for key in keys:
            if key in (Key.LEFT, Key.RIGHT):
                self.facing = key

    def on_keys(self, keys: tuple[Key, ...], t_end_ns: int) -> None:
        """A schedule that is no move: a potion or a skill, else (the loot key, a rune's arrows) nothing."""
        key = next((key for key in keys if key not in _ARROWS), None)
        if key is None:
            return
        if key == self._hp_key:
            self._clock.at(t_end_ns + POTION_AFTER_NS, self._hp_potion)
        elif key == self._mp_key:
            self._clock.at(t_end_ns + POTION_AFTER_NS, self._mp_potion)
        elif key in self._by_key:
            self._cast(self._by_key[key], t_end_ns)

    def _hp_potion(self) -> None:
        if self.hp > 0:  # it wakes nobody from the dead
            self.hp = min(1.0, self.hp + POTION)

    def _mp_potion(self) -> None:
        self.mp = min(1.0, self.mp + POTION)

    def _cast(self, skill: ActiveSkill, t_ns: int) -> None:
        refill = t_ns // REFILL_NS
        if refill != self._refill:
            self._refill, self._dead = refill, set()
        wasted = self._why_wasted(skill, t_ns)
        met: set[int] = set()
        if wasted is None:
            self._cast_ns[skill.skill.id] = t_ns
            self.lock_until_ns = t_ns + skill.lock_ms * 1_000_000
            self.mp -= self.params.mp_per_cast
            if skill.skill.kind is not SkillKind.KEEP_UP:
                met = self._in_box(skill.skill.reach or UNKNOWN_REACH)
        killed = met - self._dead
        self._dead |= killed
        self.exp += len(killed) * self.params.exp_per_kill
        while self.exp >= 1:
            self.exp -= 1
            self.level += 1
        self.casts.append(SimCast(t_ns, skill.skill.id, refill, len(met), len(killed), wasted))

    def _why_wasted(self, skill: ActiveSkill, t_ns: int) -> Literal["cooldown", "needs", "mp"] | None:
        if self._since(skill.skill.id, t_ns) < skill.cooldown_s:
            return "cooldown"
        for need in skill.skill.needs:
            needed = self._kit.by_id(need)
            if needed is None or self._since(need, t_ns) >= (needed.duration_s or 0):
                return "needs"
        return "mp" if self.mp < self.params.mp_per_cast else None

    def _since(self, skill_id: str, t_ns: int) -> float:
        """Seconds since its last cast."""
        cast_ns = self._cast_ns.get(skill_id)
        return float("inf") if cast_ns is None else (t_ns - cast_ns) / _NS

    # --- the monsters

    def _spawn_points(self, plan: FarmPlan) -> list[tuple[float, float]]:
        """Minimap px. The points of a stop are spread evenly over what the everyday attack reaches ahead of her there."""
        filler = next((active.skill for active in self._kit.skills if active.skill.role is Role.FILLER), None)
        ahead = ((filler and filler.reach) or UNKNOWN_REACH).ahead_px / self._scale
        return [(stop.pos[0] + (-1 if stop.face == "left" else 1) * ahead * (i + 0.5) / stop.spawn_points, stop.pos[1])
                for stop in plan.stops for i in range(stop.spawn_points)]

    def _in_box(self, reach: Reach) -> set[int]:
        """The places in `_spawns` that a skill reaches from where she is, the way she faces."""
        x, y = self._at
        way = 1 if self.facing == Key.RIGHT else -1
        return {i for i, (spawn_x, spawn_y) in enumerate(self._spawns)
                if -reach.behind_px <= (spawn_x - x) * way * self._scale <= reach.ahead_px
                and -reach.up_px <= (spawn_y - y) * self._scale <= reach.down_px}
