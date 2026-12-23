"""What stands for `RuneRunExtras` in a simulated run (DES-B2b 2.8): a rune that a script shows, and visits that end as the
script says. It asks the farm's hooks in the order of the real part: `idle(False)` while it waits, `idle(True)` before the
interact key, `may_press`, then the key. She does not walk to the rune; only `walk_to_stop` moves her.
"""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

from returns.pipeline import is_successful
from returns.result import Result, Success

from src.farm.sim.world import FarmWorld
from src.route.session import RunParts
from src.route.sim.world import MoveEffect
from src.route.walker import BetweenLegs
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.hooks import RuneHooks
from src.rune_solver.policy import RuneView, VisitLimit
from src.rune_solver.trip import TripResult

WALK_S = 2.0  # to stop 1 after a solve
_GONE = (AttemptOutcome.SOLVED, AttemptOutcome.RUNE_GONE)
_ENDS = (AttemptOutcome.NO_ROUTE, AttemptOutcome.LINK_DOWN, AttemptOutcome.BAD_MINIMAP)


class SimRune:
    """The script calls `show`, and sets `outcomes` and `fault`."""

    def __init__(self, world: FarmWorld, trip_s: int = 8, tries: int = 1) -> None:
        self._world = world
        self._trip_s, self._tries = trip_s, tries  # seconds of each try, and how many a visit makes
        self.outcomes: list[AttemptOutcome] = []  # of the next visits; when none is left: solved
        self.fault: str | None = None  # why nobody looks for runes any more
        self.refused = 0  # the farm said no to the interact key
        self._view = RuneView(None, False, None, 0, 0, None, None)
        self._stopped = False
        self._end: AttemptOutcome | None = None
        self._parts: RunParts | None = None
        self._hooks: RuneHooks | None = None

    # --- for the script

    def show(self, now_ns: int) -> None:
        """A new rune on the map."""
        self._view = RuneView((self._view.rune or 0) + 1, True, now_ns, 0, 0, None, None)

    # --- what `make_farm_session` and `FarmExtras` ask

    def use_running_capture(self) -> None:
        pass

    def prepare(self) -> Result[None, str]:
        return Success(None)

    def open(self, out: Path) -> Result[None, str]:
        return Success(None)

    def attach(self, parts: RunParts) -> None:
        self._parts = parts

    def session_keys(self) -> dict[str, Any]:
        return {}

    def before_countdown(self) -> None:
        pass

    def farm_hooks(self, hooks: RuneHooks) -> None:
        self._hooks = hooks

    def on_stop(self) -> None:
        self._stopped = True

    def after_walk(self) -> None:
        pass

    def end_reason(self, summary: object) -> str | None:
        return None if self._end is None else self._end.value

    def stop_keys(self) -> dict[str, Any]:
        return {}

    def cleanup(self, phase: str) -> Sequence[tuple[str, Any]]:
        return []

    def watch_fault(self) -> str | None:
        return self.fault

    # --- what the engine asks

    def view(self) -> RuneView:
        return RuneView(None, False, None, 0, 0, None, None) if self.fault is not None else self._view

    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult:
        assert self._parts is not None and self._hooks is not None and self._view.rune is not None
        clock, tries, outcome = self._parts.clock, 0, AttemptOutcome.STOPPED
        until_ns = clock.now_ns() + round(limit.max_s * 1e9)
        scripted = self.outcomes.pop(0) if self.outcomes else AttemptOutcome.SOLVED
        while tries < min(self._tries, limit.max_tries) and clock.now_ns() < until_ns and not self._stopped:
            for _ in range(self._trip_s):
                self._hooks.idle(False)
                if self._stopped:
                    break
                clock.sleep(1.0)
            asked_ns = clock.now_ns()
            self._hooks.idle(True)
            if self._stopped:
                break
            if not self._hooks.may_press(asked_ns):
                self.refused += 1
                outcome = AttemptOutcome.UNREACHED
                continue
            if self._stopped or not is_successful(self._parts.layer.tap(self._hooks.interact_key)):
                break
            tries, outcome = tries + 1, scripted
        if self._stopped:
            outcome = AttemptOutcome.STOPPED
        end_ns = clock.now_ns()
        self._end = outcome if outcome in _ENDS else None
        old = self._view
        self._view = RuneView(old.rune, outcome not in _GONE, old.first_seen_ns, old.visits + 1, old.tries + tries, end_ns,
                              outcome)
        return TripResult(rune=self._view.rune or 0, attempts=tries, outcome=outcome, end_pos=None, tries=tries)

    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> AttemptOutcome | None:
        assert self._parts is not None
        self._parts.clock.sleep(WALK_S)
        if self._stopped:
            return AttemptOutcome.STOPPED
        under = self._world.sim.terrain.surface_below(pos[0], pos[1] - 3)
        sim = self._world.sim
        there = (float(pos[0]), float(pos[1]) if under is None else under[1])
        # `position_at` reads the newest effect, not `pos`: without this line she would stand at two places
        sim.effects.append(MoveEffect("walk", sim.pos, there, self._parts.clock.now_ns(), 0.0, ()))
        sim.pos = there
        return None
