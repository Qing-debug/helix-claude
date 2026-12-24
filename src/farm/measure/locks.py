"""M6: how long she can't act after each skill, `lock_ms` of its row in the class's kit (DES-B9 2.9). **It presses keys in
the game**, with every start check and watch of a farm run with nobody at the PC (`cli.py`):

    python -m src.farm.measure.locks --map maps/<map>.csv --profile <profile file> --looked-at <time.time()>
                                     [--skills ID,ID] [--trials N] [--minutes 3] [--out DIR]

One trial: she stands still, casts, and some time after the cast she gets the key of a small step to the side. When she
steps, the lock was over. That time runs from the end of the cast (`done_ns`) to the moment the step is given to the board.
This is just what the engine waits, so what Bluetooth takes counts for neither.

For each skill: one trial at the longest delay (no step there twice: `over_1500`), five to narrow the lock down by halves,
then five in a row that must all step at the delay that comes out, or 100 ms more, until five do. The last trial comes
50 ms before the longest delay at which she did not step in the search, so she must not step there. When she does, the
casts had stopped working (the lock time is too short) or the game had missed a step (it is too long).

With `--trials N` there is no search: N - 1 trials at the lock time the engine uses now, and the last one with no delay.
That is for a skill that can be cast only every few minutes.

`why` in a skill's result says why there is no lock time, or why the one there is in doubt. A trial counts for nothing and
is done again when a hold or a potion came in between, when she did not come to rest, or when something else moved her.
"""

import argparse
import math
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from src.farm.measure.cli import Measurement, Results, main
from src.farm.measure.toolkit import Tool
from src.farm.plan import PORTAL_KEEP_X_PX, Node
from src.input.input_layer import ActionRecord
from src.input.protocol import Key
from src.profile.active_kit import ActiveSkill
from src.route.moves import execute
from src.route.planner import Move

LONGEST_MS = 1500.0  # [first value] no longer lock is looked for
SEARCH = 5           # halvings: 47 ms are left of 1500
PROOF = 5            # five of five: she steps at least 55 % of the time, by the strict bound (0.05 ** (1 / 5))
MARGIN_MS = 50.0
MORE_MS = 100.0
AGAIN = 5            # trials done again, in the search and in the proof each
ASK_S = 0.01         # the question before the step's key comes so long before its moment
APART_S = 2.5        # between two casts: a cast in the lock of the one before would do nothing, and then every step works
LATE_S = 1.0         # a skill is cast so long after it is due, for the same reason
OUT_S = 6.0          # a summon that the skill needs is out so long still: standing still may take 5 s
STILL_PX = 2         # moved no more than this: she did not step

_NS = 1_000_000_000


class _Skip(Exception):
    """This skill can't be measured. The text says why."""


@dataclass(frozen=True)
class _Trial:
    delay_ms: int  # what it was, not what was asked for
    way_px: int    # toward the step
    moved: bool


class _Locks:
    def __init__(self, tool: Tool, spot: Node) -> None:
        self._tool, self._spot = tool, spot
        self._run = tool.parts.run
        self._cast_ns: dict[str, int] = {}  # the end of each skill's last cast
        self._trials: list[_Trial] = []     # of this skill
        self._spoiled = 0                   # in this part of it

    def measure(self, skill: ActiveSkill, trials: int | None) -> dict[str, Any]:
        """The skill's result."""
        self._trials, lock_ms, why = [], None, None
        try:
            if not self._tool.go_to(self._spot):
                raise _Skip("she did not get to the place where it is measured")
            lock_ms = self._lock(skill, trials)
        except _Skip as skip:
            why = str(skip)
        over = lock_ms is None and why is None
        if over:
            why = f"she did not step every time {LONGEST_MS:g} ms after it"
        elif lock_ms is not None and self._trials[-1].moved:
            why = (f"she also stepped only {self._trials[-1].delay_ms} ms after it: it has no lock, or its key did nothing, or "
                   "the game missed a step before. Look at the pictures and measure again")
        return {"lock_ms": lock_ms, "over_1500": over, "why": why, "trials": [vars(trial) for trial in self._trials]}

    def _lock(self, skill: ActiveSkill, trials: int | None) -> int | None:
        """None: longer than the longest delay. Else the last trial is the one that must not step."""
        self._spoiled = 0
        low, high = 0.0, LONGEST_MS
        if trials is None:
            if not any(self._trial(skill, LONGEST_MS).moved for _ in range(2)):
                return None
            for _ in range(SEARCH):
                trial = self._trial(skill, (low + high) / 2)
                if trial.moved:
                    high = min(high, trial.delay_ms)
                else:
                    low = max(low, trial.delay_ms)
            at_ms, times = high + MARGIN_MS, PROOF
        else:
            at_ms, times = float(skill.lock_ms), trials - 1
        while True:
            at_ms = min(at_ms, LONGEST_MS)
            self._spoiled = 0
            if all(self._trial(skill, at_ms).moved for _ in range(times)):
                self._spoiled = 0
                self._trial(skill, max(0.0, low - MARGIN_MS))
                return math.ceil(at_ms)
            if at_ms == LONGEST_MS:
                return None
            at_ms += MORE_MS

    def _trial(self, skill: ActiveSkill, at_ms: float) -> _Trial:
        """One that counts."""
        while isinstance(trial := self._try(skill, at_ms), str):
            self._spoiled += 1
            if self._spoiled > AGAIN:
                raise _Skip(f"too many trials had to be done again, the last one because {trial}")
        self._trials.append(trial)
        return trial

    def _try(self, skill: ActiveSkill, at_ms: float) -> _Trial | str:
        """One trial, or why it does not count."""
        tool, clock = self._tool, self._run.clock
        step = self._stand(skill)
        if step is None:
            if not tool.go_to(self._spot):
                raise _Skip("she did not get back to the place where it is measured")
            step = self._stand(skill)
        if step is None or tool.pos is None:
            return "she did not come to rest where there is room for the step"
        (move, (to_x, _)), (x, y) = step, tool.pos
        cast = self._cast(skill, move.direction, at_ms)
        done_ns = clock.now_ns() if cast is None else cast.report.done_ns
        self._cast_ns[skill.skill.id] = done_ns  # a refused key may have gone down all the same
        if cast is None:
            return "the board refused the cast"
        if tool.held_s:
            return "a hold or a potion came before the cast"  # she may stand somewhere else by now

        due_ns = done_ns + round(at_ms * 1e6)

        def send() -> Any:
            self._sleep_to(due_ns)
            return execute(self._run.layer, move, None)
        self._sleep_to(due_ns - round(ASK_S * _NS))
        stepped = tool.key("step", send, skill=skill.skill.id, delay_ms=round(at_ms))
        if stepped is None:
            return "the board refused the step"
        if tool.held_s:
            return "a hold or a potion came between the cast and the step"
        after = tool.still()
        if not after.settled or after.pos is None:
            return "she did not come to rest after the step"
        way = (after.pos[0] - x) * (1 if move.direction is Key.RIGHT else -1)
        moved = way * 2 > abs(to_x - x)
        if not moved and max(abs(way), abs(after.pos[1] - y)) > STILL_PX:
            return "something else moved her"
        return _Trial(round((stepped.report.sent_ns - done_ns) / 1e6), way, moved)

    # ---

    def _stand(self, skill: ActiveSkill) -> tuple[Move, tuple[int, int]] | None:
        """She stands still and `skill` can be cast: the step from here, or None when there is none."""
        needs = skill.skill.needs
        self._wait_for(skill)
        while (need := next((need for need in needs if not self._out(need)), None)) is not None:
            needed = self._tool.parts.kit.by_id(need)
            if needed is None or (needed.duration_s or 0.0) <= OUT_S + APART_S:
                raise _Skip(f"it needs {need}, which is not among the active skills or does not last long enough")
            self._wait_for(needed)
            self._tool.still()
            cast = self._cast(needed, Key.RIGHT, 0.0)
            if cast is not None:
                self._cast_ns[need] = cast.report.done_ns
            self._tool.wait(APART_S)
        self._tool.still()
        return self._tool.side_step()

    def _wait_for(self, skill: ActiveSkill) -> None:
        ends = [cast_ns + round(APART_S * _NS) for cast_ns in self._cast_ns.values()]
        if skill.skill.id in self._cast_ns:
            ends.append(self._cast_ns[skill.skill.id] + round((_every_s(skill) + LATE_S) * _NS))
        left_s = (max(ends, default=0) - self._run.clock.now_ns()) / _NS
        if left_s > 0:
            self._tool.wait(left_s)

    def _out(self, skill_id: str) -> bool:
        needed = self._tool.parts.kit.by_id(skill_id)
        lasts_s = 0.0 if needed is None else needed.duration_s or 0.0
        return (skill_id in self._cast_ns
                and self._run.clock.now_ns() + OUT_S * _NS < self._cast_ns[skill_id] + lasts_s * _NS)

    def _cast(self, skill: ActiveSkill, side: Key | None, at_ms: float) -> ActionRecord | None:
        arrow = {"up": Key.UP, "down": Key.DOWN, "side": side}.get(skill.skill.arrow)
        if arrow is Key.UP and self._at_portal():
            raise _Skip("it holds Up, and she may stand beside a portal")

        def send() -> Any:  # with a reaction, as the engine's casts: else they come in even steps of `APART_S` and `still`
            seen_ns = self._run.clock.now_ns() if self._run.config.use_stimulus else None
            return self._run.layer.cast(skill.key, hold_with=arrow, stimulus_ns=seen_ns)
        return self._tool.key("cast", send, skill=skill.skill.id, delay_ms=round(at_ms))

    def _at_portal(self) -> bool:
        """The rule of `plan.py` for a way up. An unknown place counts as one."""
        pos, band_px = self._tool.pos, self._run.rg.params.standing_band_px
        return pos is None or any(abs(pos[0] - x) <= PORTAL_KEEP_X_PX and abs(pos[1] - y) <= band_px
                                  for x, y in self._tool.farm.portals)

    def _sleep_to(self, at_ns: int) -> None:
        left_s = (at_ns - self._run.clock.now_ns()) / _NS
        if left_s > 0:
            self._run.clock.sleep(left_s)


def _every_s(skill: ActiveSkill) -> float:
    """From one cast to the next that does something."""
    return max(skill.cooldown_s, skill.duration_s or 0.0)


def _run(tool: Tool, results: Results, args: argparse.Namespace) -> None:
    kit, log = tool.parts.kit, tool.parts.run.log
    for skill_id in args.skills or ():
        if kit.by_id(skill_id) is None:
            results.put(skill_id, {"lock_ms": None, "why": "it is not among the active skills: no key, or switched off"})
            log(f"{skill_id}: not among the active skills", True)
    skills = sorted((s for s in kit.skills if not args.skills or s.skill.id in args.skills), key=_every_s)
    spot = tool.side_spot()
    locks = None if spot is None else _Locks(tool, spot)
    for skill in skills:
        if locks is None:
            results.put(skill.skill.id, {"lock_ms": None, "why": "no node of this map has room for a step to the side"})
            continue
        found = locks.measure(skill, args.trials)
        lock_ms, why = found["lock_ms"], found["why"]
        line = f"{skill.skill.id}: lock_ms={lock_ms}  # M6 {datetime.now(UTC):%Y-%m-%d}"
        results.put(skill.skill.id, found, *([] if why else [line]))
        log(f"{skill.skill.name}: " + (f"locked for {lock_ms} ms" if lock_ms is not None else "no lock time")
            + (f" ({why})" if why else ""), lock_ms is None)


def _skills(text: str) -> list[str]:
    ids = [part.strip() for part in text.split(",")]
    if not all(ids):
        raise argparse.ArgumentTypeError("give the skills' ids with a comma between them")
    return ids


def _trials(text: str) -> int:
    if not text.isdecimal() or int(text) < 2:
        raise argparse.ArgumentTypeError("give a whole number, at least 2")
    return int(text)


def _arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--skills", type=_skills, help="ids with a comma between them (default: every active skill, the one "
                        "that can be cast again soonest first)")
    parser.add_argument("--trials", type=_trials, help="no search, only a check of the lock time in use: the last trial right "
                        "after the cast, the others at that lock time")


WHAT = Measurement("M6", "locks", "Measures how long she can't act after each skill (M6).", _run, _arguments)

if __name__ == "__main__":
    sys.exit(main(WHAT))
