"""When each skill may be pressed again (DES-B2a 2.4). route-run only.

An attack is due again its cooldown after the end of its cast, a keep-up skill after the longer of cooldown and
duration, each plus a drawn reaction time, so never early. The timer is trusted: nothing here reads the screen. A cast
whose send failed is not told to the book, so the skill stays due.
"""
from typing import TYPE_CHECKING

from src.classes.kit import SkillKind

if TYPE_CHECKING:
    from src.input.timing import TimingModel
    from src.profile.active_kit import ActiveKit, ActiveSkill

NEEDS_MARGIN_S = 1.0  # a needed summon must last this long still: the longest reaction draw


class CooldownBook:
    def __init__(self, kit: "ActiveKit", model: "TimingModel") -> None:
        """`model` is the engine's own, so that no draw of the input layer moves."""
        self._kit, self._model = kit, model
        self._ready_ns: dict[str, int] = {}   # id -> not before; no entry = never cast = ready
        self._active_ns: dict[str, int] = {}  # id -> its effect lasts until

    def due(self, now_ns: int) -> tuple["ActiveSkill", ...]:
        """Every skill whose wait is over and whose `needs` are out, longest cooldown first."""
        found = [s for s in self._kit.skills
                 if now_ns >= self._ready_ns.get(s.skill.id, now_ns)
                 and all(self.active(need, now_ns + round(NEEDS_MARGIN_S * 1e9)) for need in s.skill.needs)]
        return tuple(sorted(found, key=lambda s: -s.cooldown_s))

    def active(self, skill_id: str, at_ns: int) -> bool:
        return at_ns < self._active_ns.get(skill_id, 0)

    def cast(self, skill: "ActiveSkill", done_ns: int) -> None:
        lasts_s = skill.duration_s or 0.0
        wait_s = skill.cooldown_s if skill.skill.kind is SkillKind.ATTACK else max(skill.cooldown_s, lasts_s)
        late_ms = self._model.reaction() if wait_s > 0 else 0.0  # a skill without a wait has its reaction in the send
        self._ready_ns[skill.skill.id] = done_ns + round(wait_s * 1e9 + late_ms * 1e6)
        if lasts_s:
            self._active_ns[skill.skill.id] = done_ns + round(lasts_s * 1e9)
