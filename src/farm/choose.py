"""What to do now (DES-B2a 2.3): the first row of the farm's table that applies, as one pure function.

No clock, no random draw, no name of a class or skill: the time and the drink timers come in `Where`, what is due in
`due`. The rows: 1 hold while `unsure` gives a reason, 2 potion (HP before MP), 3 the rune, 4 keep-up skills,
5 attacks, 6 loot; 7 is None, the walker moves. Until a move of the run had its effect only row 1 acts, and in
`Mode.RUNE` only rows 1 and 2.
"""
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from src.classes.kit import Role, SkillKind
from src.farm.safety import unsure
from src.farm.status import Mode
from src.rune_solver.policy import RuneStep

if TYPE_CHECKING:
    from src.farm.plan import StopPlan
    from src.profile.active_kit import ActiveSkill
    from src.screen.types import HudState


class ActionKind(Enum):
    HOLD = "hold"
    DRINK = "drink"
    RUNE = "rune"
    END_RUNE = "end_rune"
    CAST = "cast"
    LOOT = "loot"


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    skill: "ActiveSkill | None" = None  # CAST
    what: str | None = None             # DRINK: "hp" or "mp"
    why: str = ""                       # CAST: CastRecord.why; HOLD: the text of `unsure`


@dataclass(frozen=True)
class Where:
    now_ns: int
    at_stop: bool              # a turn between two legs; False = between two moves, idle or before a key
    stop: "StopPlan"           # the stop she stands at, or the one she walks to
    settled: bool              # BetweenMoves.settled; True at a stop
    opened: bool               # a move of this run had its expected effect
    attacks_left: int          # 0 = no attack now, whatever the reason
    casts: bool                # row 4 allowed: the stop's time is not used up
    loot: bool                 # row 6 still to do at this stop
    drink_ok: tuple[bool, bool]  # HP, MP: DrinkWatch.ready
    before_interact: bool = False  # the HP limit is `hp_before_rune`


@dataclass(frozen=True)
class FarmRules:
    hp_low: float
    mp_low: float
    hp_before_rune: float
    hp_drink: bool                # the profile has the key
    mp_drink: bool                # the same, and the class has MP
    at_stop_only: frozenset[str]  # ids in any StopPlan.place, and every skill with lives == "placed"


def choose(state: "HudState | None", due: Sequence["ActiveSkill"], rune: RuneStep, mode: Mode, where: Where,
           rules: FarmRules) -> Action | None:
    reason = unsure(state, where.now_ns)  # row 1
    if reason is not None:
        return Action(ActionKind.HOLD, why=reason)
    assert state is not None and state.hp is not None  # a state that `unsure` passes has both
    if not where.opened:
        return None
    hp_limit = rules.hp_before_rune if where.before_interact else rules.hp_low  # row 2
    if rules.hp_drink and where.drink_ok[0] and state.hp < hp_limit:
        return Action(ActionKind.DRINK, what="hp")
    if rules.mp_drink and where.drink_ok[1] and state.mp is not None and state.mp < rules.mp_low:
        return Action(ActionKind.DRINK, what="mp")
    if mode is Mode.RUNE:
        return None
    if where.at_stop and rune is RuneStep.GO:  # row 3
        return Action(ActionKind.RUNE)
    if where.at_stop and rune is RuneStep.END:
        return Action(ActionKind.END_RUNE)
    if where.settled and where.casts:  # row 4
        kept = _first(s for s in due if s.skill.kind is SkillKind.KEEP_UP
                      and (s.skill.id not in rules.at_stop_only
                           or (where.at_stop and s.skill.id in where.stop.place)))
        if kept is not None:
            return Action(ActionKind.CAST, kept, why="place" if kept.skill.id in rules.at_stop_only else "keep_up")
    if where.settled and where.attacks_left > 0:  # row 5
        ready = [s for s in due if s.skill.kind is SkillKind.ATTACK]
        attack = _first(s for s in ready if s.skill.role is not Role.FILLER) or _first(ready)
        if attack is not None:
            return Action(ActionKind.CAST, attack, why="attack" if where.at_stop else "move_attack")
    if where.at_stop and where.loot:  # row 6
        return Action(ActionKind.LOOT)
    return None


def _first(skills: Iterable["ActiveSkill"]) -> "ActiveSkill | None":
    """The lowest `order`, then the longest cooldown, then the kit's order."""
    return min(skills, key=lambda s: (s.order, -s.cooldown_s), default=None)
