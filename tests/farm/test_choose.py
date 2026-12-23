"""What to do now (`src/farm/choose.py`, DES-B2a 2.3): the rows, which of two wins, and what switches each off. The
real `unsure` decides row 1."""
import dataclasses
from typing import Any

import pytest

from fakes import FINE, NOW, S, STOP, active, seen
from src.classes.kit import Role, SkillKind
from src.farm.choose import ActionKind, FarmRules, Where, choose
from src.farm.status import Mode
from src.rune_solver.policy import RuneStep

KEEP = active("keep", SkillKind.KEEP_UP, Role.BUFF)
PLACED = active("placed", SkillKind.KEEP_UP, Role.SETUP)
AREA = active("area", role=Role.AREA, order=50)
FILLER = active("filler", role=Role.FILLER, order=1)
RULES = FarmRules(hp_low=0.5, mp_low=0.2, hp_before_rune=0.8, hp_drink=True, mp_drink=True,
                  at_stop_only=frozenset({"placed"}))
# every row below row 1 could act here: at a stop with a rune to visit, skills due and loot to take
WHERE = Where(now_ns=NOW, at_stop=True, stop=STOP, settled=True, opened=True, attacks_left=1, casts=True, loot=True,
              drink_ok=(True, True))
HERE = dataclasses.replace(STOP, place=("placed",))


def ask(state: Any = FINE, due: Any = (KEEP, AREA), rune: RuneStep = RuneStep.FARM, mode: Mode = Mode.FARM,
        rules: FarmRules = RULES, **where: Any) -> tuple[ActionKind, str | None, str] | None:
    """(kind, the skill's id or the drink, why) of the choice, or None."""
    action = choose(state, due, rune, mode, dataclasses.replace(WHERE, **where), rules)
    if action is None:
        return None
    return action.kind, action.skill.skill.id if action.skill is not None else action.what, action.why


HP = (ActionKind.DRINK, "hp", "")
MP = (ActionKind.DRINK, "mp", "")
KEPT = (ActionKind.CAST, "keep", "keep_up")
ATTACKED = (ActionKind.CAST, "area", "attack")
LOOT = (ActionKind.LOOT, None, "")
LOW = seen(hp=0.4, mp=0.1)


@pytest.mark.parametrize("asked, choice", [
    # each row beats the one under it
    pytest.param(dict(state=seen(t_ns=NOW - 3 * S, hp=0.4)),
                 (ActionKind.HOLD, None, "the last picture of the game is too old"), id="hold-over-drink"),
    pytest.param(dict(state=None), (ActionKind.HOLD, None, "there is no picture of the game"), id="hold-no-picture"),
    pytest.param(dict(state=LOW, rune=RuneStep.GO), HP, id="hp-over-mp-over-rune"),
    pytest.param(dict(state=seen(mp=0.1), rune=RuneStep.GO), MP, id="mp-over-rune"),
    pytest.param(dict(rune=RuneStep.GO), (ActionKind.RUNE, None, ""), id="rune-over-keep-up"),
    pytest.param(dict(rune=RuneStep.END), (ActionKind.END_RUNE, None, ""), id="end-over-keep-up"),
    pytest.param(dict(), KEPT, id="keep-up-over-attack"),
    pytest.param(dict(due=(AREA,)), ATTACKED, id="attack-over-loot"),
    pytest.param(dict(due=()), LOOT, id="loot-over-walking"),
    pytest.param(dict(due=(), loot=False), None, id="walk"),
    # nothing but the hold before a move of this run had its effect
    pytest.param(dict(state=LOW, rune=RuneStep.GO, opened=False), None, id="not-opened"),
    pytest.param(dict(state=None, opened=False), (ActionKind.HOLD, None, "there is no picture of the game"),
                 id="not-opened-still-holds"),
    # potions: the limits, MP unreadable or none, no key, the last drink too young
    pytest.param(dict(state=seen(hp=0.5, mp=0.2), due=(), loot=False), None, id="at-the-limits"),
    pytest.param(dict(state=seen(hp=0.49, mp=0.19)), HP, id="hp-just-under"),
    pytest.param(dict(state=seen(mp=0.19)), MP, id="mp-just-under"),
    pytest.param(dict(state=seen(mp=None)), KEPT, id="no-mp"),
    pytest.param(dict(state=LOW, drink_ok=(False, True)), MP, id="hp-waits"),
    pytest.param(dict(state=LOW, drink_ok=(False, False)), KEPT, id="both-wait"),
    pytest.param(dict(state=LOW, rules=dataclasses.replace(RULES, hp_drink=False, mp_drink=False)), KEPT, id="no-keys"),
    pytest.param(dict(state=seen(hp=0.79), before_interact=True), HP, id="before-interact-79"),
    pytest.param(dict(state=seen(hp=0.8), before_interact=True), KEPT, id="before-interact-80"),
    # a rune visit: the hold and the potions only; a rune is visited from a stop only
    pytest.param(dict(mode=Mode.RUNE, rune=RuneStep.GO), None, id="rune-mode-no-cast-no-loot"),
    pytest.param(dict(mode=Mode.RUNE, state=LOW), HP, id="rune-mode-drinks"),
    pytest.param(dict(rune=RuneStep.GO, at_stop=False), KEPT, id="no-visit-between-moves"),
    pytest.param(dict(rune=RuneStep.END, at_stop=False), KEPT, id="no-end-between-moves"),
    # casts wait for a settled character and for the stop's time
    pytest.param(dict(settled=False, at_stop=False), None, id="not-settled"),
    pytest.param(dict(casts=False), ATTACKED, id="stop-time-used-up-keep-ups"),
    pytest.param(dict(due=(AREA,), attacks_left=0), LOOT, id="no-attack-left"),
    pytest.param(dict(due=(AREA,), at_stop=False), (ActionKind.CAST, "area", "move_attack"), id="move-attack"),
    pytest.param(dict(due=(), at_stop=False), None, id="no-loot-between-moves"),
    # a placed skill: at its own stop only
    pytest.param(dict(due=(PLACED,), stop=HERE), (ActionKind.CAST, "placed", "place"), id="at-its-stop"),
    pytest.param(dict(due=(PLACED,), stop=HERE, at_stop=False), None, id="on-the-way-to-its-stop"),
    pytest.param(dict(due=(PLACED,)), LOOT, id="at-another-stop"),
    # which of several
    pytest.param(dict(due=(FILLER, AREA)), ATTACKED, id="filler-last"),
    pytest.param(dict(due=(FILLER,)), (ActionKind.CAST, "filler", "attack"), id="filler-alone"),
    pytest.param(dict(due=(AREA, active("first", order=40))), (ActionKind.CAST, "first", "attack"), id="lowest-order"),
    pytest.param(dict(due=(AREA, active("long", order=50, cooldown_s=30.0))), (ActionKind.CAST, "long", "attack"),
                 id="same-order-longest-cooldown"),
])
def test_choose(asked: dict[str, Any], choice: tuple[ActionKind, str | None, str] | None):
    assert ask(**asked) == choice
