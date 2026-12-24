"""What happens in a simulated farm run beside the farming, and how that run has to end (DES-B2b 2.8, checks e and f).

A script is started before the run and puts its events on the run's clock. An event changes the world (`FarmWorld`), the
rune part (`SimRune`), the board (`FarmLink`) or stops a watch; it never touches the farm's own objects, except that a
person's stop goes through `RunSession.stop`, as F12 and the timer do. Times count from the start of the run; the start
checks take some seconds of them.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

from src.farm.sim.judge import End, Facts, Verdict, judge_landed, judge_order, judge_waste
from src.input.link import InputError
from src.route.params import MovementParams
from src.rune_solver.attempt_log import AttemptOutcome
from src.screen.types import HudState, Overlay

if TYPE_CHECKING:
    from src.farm.sim.run import SimFarm

EVENT_S = 60.0  # when most scripts strike: she farms by then
_WINDOW = (500, 200, 860, 420)


@dataclass(frozen=True)
class Script:
    text: str
    start: Callable[["SimFarm"], None]
    end: End
    minutes: float = 3.0
    laps: int | None = None
    profile: Mapping[str, Any] = field(default_factory=dict)  # what it changes in the profile
    potions: bool = False  # it needs a profile with an HP key
    also: tuple[Callable[[Facts], Verdict], ...] = ()


def _nothing(farm: "SimFarm") -> None:
    pass


def _set(name: str, value: object) -> Callable[["SimFarm"], None]:
    return lambda farm: farm.at(EVENT_S, lambda: setattr(farm.world, name, value))


def _pictures(edit: Callable[[HudState], HudState | None]) -> Callable[["SimFarm"], None]:
    return _set("edit", edit)


def _unknown_window(state: HudState) -> HudState:
    return replace(state, overlays=(Overlay(_WINDOW, round(EVENT_S * 1e9), "unknown", ""),))


def _no_focus(farm: "SimFarm") -> None:
    farm.at(0, lambda: setattr(farm.world, "title_active", False))


def _no_exp(farm: "SimFarm") -> None:
    farm.at(EVENT_S, lambda: setattr(farm.world, "params", replace(farm.world.params, exp_per_kill=0.0)))


def _rune(farm: "SimFarm", at_s: float, *outcomes: AttemptOutcome) -> None:
    farm.rune.outcomes += outcomes
    farm.at(at_s, lambda: farm.rune.show(farm.clock.now_ns()))


def _rune_unsolved(farm: "SimFarm") -> None:
    _rune(farm, 10.0, *[AttemptOutcome.FAILED] * 99)
    _no_exp(farm)


def _rune_watch_dies(farm: "SimFarm") -> None:
    farm.at(EVENT_S, lambda: setattr(farm.rune, "fault", "the script ended it"))
    _rune(farm, EVENT_S + 10)


def _order(farm: "SimFarm") -> None:
    """Rune, low HP and attacks are all due at one stop: both come when she has just arrived there, too late for a potion
    on the way. Arrived is what the walker calls it: 3 px beside the stop she still has a step to go, and rightly drinks
    before it. The first two visits fail, so the rune is visited again a round later."""
    farm.rune.outcomes += [AttemptOutcome.FAILED] * 2
    shown: list[bool] = []

    def look() -> None:
        x, y = farm.world.sim.position_at(farm.clock.now_ns())
        stop = farm.plan.stops[2 % len(farm.plan.stops)].pos
        off_px = max(abs(round(x) - stop[0]), abs(round(y) - stop[1]))
        if not shown and farm.clock.now_ns() > EVENT_S * 1e9 and off_px <= MovementParams.arrive_px:
            shown.append(True)
            farm.world.hp = 0.3
            farm.huds[-1].show_now()  # or the HUD shows it up to 260 ms later, when the visit at her arrival has begun
            farm.rune.show(farm.clock.now_ns())
    farm.clock.every(20_000_000, look)


def _storm(farm: "SimFarm") -> None:
    """Every few seconds something that must NOT end the run: a picture that cannot be read, a window that closes again, the
    title bar for a moment, a player who passes by, monsters that hit, a rune."""
    rng, world = farm.rng, farm.world

    def blink(edit: Callable[[HudState], HudState | None], for_s: float) -> None:
        world.edit = edit
        farm.at(farm.clock.now_ns() / 1e9 + for_s, lambda: setattr(world, "edit", lambda state: state))

    def pass_by() -> None:
        now_ns = farm.clock.now_ns()
        if passed and now_ns - passed[-1] < 5_000_000_000:
            return  # two in a row would be one who stays, and that ends the run
        passed.append(now_ns)
        world.other_player = True
        farm.at(farm.clock.now_ns() / 1e9 + 1.2, lambda: setattr(world, "other_player", False))

    def window(state: HudState) -> HudState:
        return replace(state, overlays=(Overlay(_WINDOW, began[0], "unknown", ""),))

    def open_window() -> None:
        began[0] = farm.clock.now_ns()
        blink(window, 0.6)

    began = [0]
    passed: list[int] = []
    events: tuple[Callable[[], None], ...] = (
        lambda: blink(lambda state: None, float(rng.uniform(0.3, 4.0))),
        lambda: blink(lambda state: replace(state, hp=None), float(rng.uniform(0.2, 4.0))),
        lambda: blink(lambda state: replace(state, exp=None, exp_points=None, level=None), float(rng.uniform(1.0, 20.0))),
        lambda: blink(lambda state: replace(state, title_active=False), 0.3),
        open_window, pass_by, world.hit, world.hit, world.hit,
        lambda: setattr(world, "hp", max(0.1, world.hp - 0.35)),
    )
    t_s = 15.0
    while t_s < farm.minutes * 60:
        farm.at(t_s, events[int(rng.integers(len(events)))])
        t_s += float(rng.uniform(1.0, 9.0))
    kinds = (AttemptOutcome.SOLVED, AttemptOutcome.FAILED, AttemptOutcome.NO_PANEL, AttemptOutcome.UNREACHED)
    farm.rune.outcomes += [kinds[int(i)] for i in rng.integers(len(kinds), size=40)]
    for i in range(int(farm.minutes // 4) + 1):
        farm.at(45.0 + 240 * i, lambda: farm.rune.show(farm.clock.now_ns()) if not farm.rune.view().present else None)


def _judge_rune_watch(facts: Facts) -> Verdict:
    lines = facts.of("runewatch")
    after = [record for record in facts.of("cast") if lines and record["t_ns"] > lines[0]["t_ns"]]
    good = len(lines) == 1 and bool(after or not facts.kit.skills) and not facts.of("runevisit")
    return Verdict("rune watch", "PASS" if good else "FAIL",
                   f"{len(lines)} runewatch lines, {len(after)} casts after it, {len(facts.of('runevisit'))} visits")


_FAILING_RUNE = {"rune_end_min": 3.0, "quiet_s": 60.0}  # not 20 min and 120 s: the script need not take that long
_UNREAD = (EVENT_S + 9, EVENT_S + 11)  # the rule's 10 s; the engine's own limit of 12 s ends the run with the same code
_TIMER = End(0, "stopped", "timer", note=False)

SCRIPTS: dict[str, Script] = {
    "died": Script("her HP goes to 0", _set("hp", 0.0), End(20, "died", "died", between_s=(EVENT_S, EVENT_S + 1))),
    "unknown_window": Script("a window nobody knows lies over the game", _pictures(_unknown_window),
                             End(21, "unknown_window", "unknown_window", between_s=(EVENT_S, EVENT_S + 2))),
    "other_player": Script("another player comes and stays", _set("other_player", True),
                           End(15, "other_player", "other_player", note=False, between_s=(EVENT_S, EVENT_S + 3))),
    "human_input": Script("somebody uses the PC", _set("person_at_pc", True),
                          End(23, "human_input", "human_input", note=False, between_s=(EVENT_S, EVENT_S + 1))),
    "focus_lost": Script("another window comes to the front", _set("title_active", False),
                         End(24, "focus_lost", "focus_lost", between_s=(EVENT_S, EVENT_S + 1.5))),
    "no_focus": Script("nobody clicked the game in the countdown", _no_focus, End(24, "no_focus"),
                       profile={"focus": "manual"}),  # `SimLink` cannot play the Alt+Tab of "auto"
    "no_exp": Script("the monsters give no EXP any more", _no_exp, End(25, "no_exp", "no_exp", between_s=(EVENT_S + 100, EVENT_S + 125)),
                     minutes=6),
    "rune_unsolved": Script("a rune that no visit solves, and no EXP", _rune_unsolved,
                            End(26, "rune_unsolved", "rune_unsolved"), minutes=12, profile={"rune": _FAILING_RUNE}),
    "supplies": Script("potions do nothing", _pictures(lambda state: replace(state, hp=0.3)),
                       End(27, "supplies", "supplies", between_s=(EVENT_S, EVENT_S + 10)),
                       potions=True),
    "hud_unreadable": Script("the HP bar cannot be read", _pictures(lambda state: replace(state, hp=None)),
                             End(28, "hud_unreadable", "hud_unreadable", between_s=_UNREAD)),
    "no_picture": Script("no picture comes any more", _pictures(lambda state: None),
                         End(28, "hud_unreadable", "hud_unreadable", between_s=_UNREAD)),
    "watch_dead": Script("the watch over the game's picture ends", lambda farm: farm.at(EVENT_S, lambda: farm.huds[0].stop()),
                         End(29, "watch_dead", "watch_dead", between_s=(EVENT_S, EVENT_S + 4))),
    "link_down": Script("the board does not answer any more",
                        lambda farm: farm.at(EVENT_S, lambda: farm.link.fail_next.extend([InputError.LINK_LOST] * 9)),
                        # the engine or the walker finds the dead board first; only the engine's stop writes a release line (b2b 2.3)
                        End(1, "link_down", "link_down", or_no_line=True)),
    "no_route": Script("no way leads to the rune", lambda farm: _rune(farm, EVENT_S, AttemptOutcome.NO_ROUTE),
                       End(14, "no_route")),
    "hotkey": Script("a person presses F12", lambda farm: farm.at(EVENT_S, lambda: farm.stop("hotkey")),
                     End(0, "stopped", "hotkey", note=False)),
    "max_laps": Script("the run has all its laps", _nothing, End(0, "max_laps", note=False), laps=2),
    "rune_watch_dies": Script("nobody looks for runes any more", _rune_watch_dies, _TIMER, also=(_judge_rune_watch,)),
    "order": Script("a potion, a rune and an attack are due at one stop", _order, _TIMER, minutes=5, potions=True,
                    also=(judge_order,)),
    "storm": Script("many short troubles, none of which may end the run", _storm, _TIMER, minutes=20, potions=True,
                    also=(judge_landed, judge_waste)),
}
