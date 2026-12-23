"""Factories for the farm engine's tests: the real `HudState`, `ActiveSkill`, `ActiveKit` and `StopPlan`, filled with
made-up values (no class of the game, DES-B2a 4), and `FakeRune`, the rune part of a farm run. Imported flat:
`from fakes import ...`."""
import dataclasses
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from returns.result import Result, Success

from src.classes.kit import KitSkill, Role, SkillKind
from src.farm.plan import StopPlan
from src.input.protocol import Key
from src.profile.active_kit import ActiveKit, ActiveSkill
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.policy import RuneView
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


class FakeRune:
    """What `FarmExtras` and the engine ask of `RuneRunExtras`, scripted: `raises` maps a method's name to the text it
    raises with. `calls` holds the names in order."""

    def __init__(self) -> None:
        self.calls: list[str] = []
        self.raises: dict[str, str] = {}
        self.fault: str | None = None
        self.seen = RuneView(None, False, None, 0, 0, None, None)
        self.outcome = AttemptOutcome.SOLVED  # of every visit
        self.end: str | None = None
        self.hooks: Any = None

    def _call(self, name: str) -> None:
        self.calls.append(name)
        if name in self.raises:
            raise RuntimeError(self.raises[name])

    def prepare(self) -> Result[None, str]:
        self._call("prepare")
        return Success(None)

    def open(self, out: Path) -> Result[None, str]:
        self._call("open")
        return Success(None)

    def attach(self, parts: object) -> None:
        self._call("attach")

    def session_keys(self) -> dict:
        self._call("session_keys")
        return {"rune_part": 1}

    def before_countdown(self) -> None:
        self._call("before_countdown")

    def farm_hooks(self, hooks: object) -> None:
        self._call("farm_hooks")
        self.hooks = hooks

    def on_stop(self) -> None:
        self._call("on_stop")

    def after_walk(self) -> None:
        self._call("after_walk")

    def end_reason(self, summary: object) -> str | None:
        self._call("end_reason")
        return self.end

    def stop_keys(self) -> dict:
        self._call("stop_keys")
        return {}

    def cleanup(self, phase: str) -> list:
        self._call(f"cleanup {phase}")
        return [(f"rune {phase}", lambda: self._call(f"rune {phase}"))]

    def watch_fault(self) -> str | None:
        return self.fault

    def view(self) -> RuneView:
        return self.seen

    def visit(self, ev: object, limit: object) -> Any:
        self._call("visit")
        return SimpleNamespace(outcome=self.outcome, attempts=1, tries=1)

    def walk_to_stop(self, ev: object, pos: object) -> AttemptOutcome | None:
        self._call("walk_to_stop")
        return None
