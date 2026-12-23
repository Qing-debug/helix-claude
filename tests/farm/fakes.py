"""Factories for the farm engine's tests: the real `HudState`, `ActiveSkill`, `ActiveKit` and `StopPlan`, filled with
made-up values (no class of the game, DES-B2a 4). Imported flat: `from fakes import ...`."""
import dataclasses
from typing import Any

from src.classes.kit import KitSkill, Role, SkillKind
from src.farm.plan import StopPlan
from src.input.protocol import Key
from src.profile.active_kit import ActiveKit, ActiveSkill
from src.screen.types import HudState

S = 1_000_000_000
NOW = 100 * S

# A picture with nothing wrong, taken at NOW.
FINE = HudState(t_ns=NOW, minimap_seen=True, hud_seen=True, game_box=(0, 0, 1366, 768), title_active=True, hp=0.9,
                mp=0.9, exp=0.5, level=50, exp_points=1000, dead=False, overlays=(), summons={})
STOP = StopPlan(index=0, pos=(10, 20), attacks=1, face=None, place=(), spawn_points=3, move_attack=0.5)


def seen(**fields: Any) -> HudState:
    return dataclasses.replace(FINE, **fields)


def active(skill_id: str, kind: SkillKind = SkillKind.ATTACK, role: Role = Role.AREA, *, order: int = 10,
           cooldown_s: float = 0.0, duration_s: float | None = None, needs: tuple[str, ...] = ()) -> ActiveSkill:
    skill = KitSkill(id=skill_id, name=skill_id, kind=kind, role=role, order=order, from_level=1, until_level=None,
                     cooldown_s=cooldown_s, duration_s=duration_s, lock_ms=None, reach=None, source="test", needs=needs)
    return ActiveSkill(skill=skill, key=Key.A, lock_ms=900, order=order, cooldown_s=cooldown_s, duration_s=duration_s)


def kit(*skills: ActiveSkill) -> ActiveKit:
    return ActiveKit(level=50, skills=skills, left_out=())
