"""Says of a simulated farm run whether the farm did what it must (DES-B2b 2.8, checks 0 and a to f). Pure: it looks at the
run's own files and at what the simulated game counted, never at the engine.

A check that finds nothing to count is a FAIL: an engine that casts nothing also has "0 casts too early".
"""

import json
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any, Literal

from src.classes.kit import Role, SkillKind
from src.farm.plan import FarmPlan
from src.farm.sim.world import REFILL_NS, SimCast
from src.input.protocol import key_name
from src.profile.active_kit import ActiveKit, ActiveSkill

PROOF_PX = 3  # a move by the movement skill that went this far asks for an attack (a map without a farm file)
MOST = 0.9  # of the planned attacks went out; of the attacks at stops met a spawn point
FIRST_KEEP_UP_S = 30.0  # after the first proved move
LONGEST_LEG_S = 60.0  # from one reached stop to the next [first value]; good runs need 13 s at most, two failed legs about 50
MISSED_WAVES = 0.01  # of the refills, and one in a short run: a turn that walks her past a spawn point costs a stop its attacks
KEPT_UP = 0.95  # of the time a skill can be out at best
_NS = 1_000_000_000


@dataclass(frozen=True)
class Verdict:
    check: str  # "0", "a" ... "f"
    result: Literal["PASS", "FAIL", "not asked"]
    text: str

    def line(self) -> str:
        return f"{self.result}  {self.check}: {self.text}"


@dataclass(frozen=True)
class Facts:
    """One run, after its end."""

    code: int
    stop: dict[str, Any]  # stop.json
    records: Sequence[dict[str, Any]]  # farm.jsonl without its head
    legs: Sequence[dict[str, Any]]
    laps: Sequence[dict[str, Any]]
    note: bool  # a needs-a-look note was left
    plan: FarmPlan
    kit: ActiveKit
    casts: Sequence[SimCast]
    lost: int  # schedules sent in a lock
    sent: Sequence[tuple[int, tuple[Any, ...]]]  # when each schedule left, and its keys
    first_move_ns: int | None
    trigger_ns: int | None  # None: nobody asked for a stop
    end_ns: int
    asked_ns: int | None  # when the ordinary run was to end

    def of(self, kind: str) -> list[dict[str, Any]]:
        return [record for record in self.records if record["kind"] == kind]


@dataclass(frozen=True)
class End:
    """How a scripted run has to end."""

    code: int
    reason: str
    source: str | None = None  # of the `release` line; None = the run ends without a stop, and there is no such line
    note: bool = True  # somebody has to look before the next unattended run
    between_s: tuple[float, float] | None = None  # when the stop has to come, in seconds of the run's clock
    or_no_line: bool = False  # the `release` line of `source` is there or not, by who found the cause first


def read_lines(path: Path) -> list[dict[str, Any]]:
    """The records of a .jsonl file of the run folder, without farm.jsonl's head; empty when there is none."""
    if not path.exists():
        return []
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    return [line for line in lines if line.get("kind") != "head"]


def judge_ordinary(facts: Facts) -> list[Verdict]:
    """Checks 0 and a to d, for a run without a script."""
    return [check(facts) for check in (_farmed, judge_landed, _kept_up, judge_waste, _waves)]


def _verdict(check: str, faults: Sequence[str], good: str) -> Verdict:
    return Verdict(check, "FAIL" if faults else "PASS", "; ".join(faults) if faults else good)


def _attacks(facts: Facts) -> list[ActiveSkill]:
    return [skill for skill in facts.kit.skills if skill.skill.kind is SkillKind.ATTACK and _can(facts, skill)]


def _keep_ups(facts: Facts) -> list[ActiveSkill]:
    """The ones the plan lets her cast."""
    placed = {skill_id for stop in facts.plan.stops for skill_id in stop.place}
    return [skill for skill in facts.kit.skills if skill.skill.kind is SkillKind.KEEP_UP and _can(facts, skill)
            and (skill.skill.lives != "placed" or skill.skill.id in placed)]


def _can(facts: Facts, skill: ActiveSkill) -> bool:
    """What it needs is among the active skills."""
    return all(facts.kit.by_id(need) is not None for need in skill.skill.needs)


def _worked(facts: Facts, skill: ActiveSkill) -> list[int]:
    return [cast.t_ns for cast in facts.casts if cast.skill_id == skill.skill.id and cast.wasted is None]


def _reached(facts: Facts) -> list[tuple[int, int]]:
    return [(leg["lap"], leg["leg"]) for leg in facts.legs if leg["outcome"] == "reached"]


def _farmed(facts: Facts) -> Verdict:
    faults: list[str] = []
    end = (facts.code, facts.stop.get("reason"), facts.stop.get("trigger_source"))
    if end != (0, "stopped", "timer"):
        faults.append(f"the run ended with exit {end[0]}, {end[1]}, source {end[2]}, not by the timer")
    elif facts.asked_ns is None or facts.trigger_ns is None or facts.trigger_ns < facts.asked_ns:
        faults.append("the run did not last its full time")
    if facts.first_move_ns is None:
        return _verdict("0", [*faults, "she never moved"], "")
    farmed_s = (facts.end_ns - facts.first_move_ns) / _NS

    visited = {(record["lap"], record["leg"]) for record in facts.of("runevisit")}
    reached = [at for at in _reached(facts) if at not in visited]
    if not reached:
        faults.append("she reached no stop")
    came = [facts.first_move_ns, *(leg["end_ns"] for leg in facts.legs if leg["outcome"] == "reached"), facts.end_ns]
    if (longest_s := max(after - before for before, after in zip(came, came[1:], strict=False)) / _NS) > LONGEST_LEG_S:
        faults.append(f"she reached no stop for {longest_s:.0f} s")
    did = "no attack in this kit"
    if _attacks(facts):
        casts = [record for record in facts.of("cast")
                 if record["error"] is None and (record["lap"], record["leg"]) not in visited]
        if facts.plan.after_move_skill:
            fillers = {skill.skill.id for skill in _attacks(facts) if skill.skill.role is Role.FILLER}
            planned = sum(_skill_moves(leg) for leg in facts.legs if (leg["lap"], leg["leg"]) not in visited)
            went, where = sum(record["skill"] in fillers for record in casts), "after the moves"
        else:
            planned = sum(facts.plan.stop_for(*at).attacks for at in reached)
            went, where = sum(record["why"] == "attack" for record in casts), "at the stops"
        did = f"{went} of {planned} planned attacks"
        if planned == 0 or went < MOST * planned:
            faults.append(f"only {did} {where}")
        for skill in (skill for skill in _attacks(facts) if skill.cooldown_s > 0):
            least = int(farmed_s / (2 * skill.cooldown_s))
            if (count := len(_worked(facts, skill))) < max(1, least):
                faults.append(f"{skill.skill.name} was cast {count} times, at least {max(1, least)} are due")
        exp = [(record["level"], record["exp_points"]) for record in facts.of("hud") if record["exp_points"] is not None]
        if len(exp) < 2 or exp[-1] <= exp[0]:
            faults.append("EXP did not rise")
    for skill in _keep_ups(facts):
        casts = _worked(facts, skill)
        if not casts or casts[0] - facts.first_move_ns > FIRST_KEEP_UP_S * _NS:
            faults.append(f"{skill.skill.name} was not cast within {FIRST_KEEP_UP_S:g} s of the first move")
    return _verdict("0", faults, f"she farmed {farmed_s / 60:.1f} min: {len(reached)} stops, {did}")


def _skill_moves(leg: dict[str, Any]) -> int:
    """The uses of the movement skill in a leg that moved her their way, so that an attack follows. After the last
    one of a leg that did not reach its stop none does."""
    count = 0
    for move in leg["moves"]:
        if move["kind"] not in ("walk", "drop", "jump_off") and move["input"] == "ok" and move["settled"] is not None:
            right, down = (after - before for before, after in zip(move["pos"], move["settled"], strict=True))
            count += {"LEFT": -right, "RIGHT": right, "UP": -down, "DOWN": down}[move["dir"]] >= PROOF_PX
    return count if leg["outcome"] == "reached" else max(0, count - 1)


def judge_landed(facts: Facts) -> Verdict:
    if not _attacks(facts):
        return Verdict("a", "not asked", "no attack in this kit")
    faults = [f"{facts.lost} schedules were sent before a lock had ended"] if facts.lost else []
    if all(stop.face is None for stop in facts.plan.stops) and not faults:
        return Verdict("a", "not asked", "no stop of the farm file says which way to face")
    logged = [record for record in facts.of("cast") if record["error"] is None]
    if [record["skill"] for record in logged] != [cast.skill_id for cast in facts.casts]:
        return _verdict("a", [*faults, f"the log has {len(logged)} casts, the game saw {len(facts.casts)}"], "")
    # a stop without `face` has its monsters on the right and nothing turns her there: that is the plan, not the engine
    met = [cast.met > 0 for record, cast in zip(logged, facts.casts, strict=True)
           if record["why"] == "attack" and facts.plan.stop_for(record["lap"], record["leg"]).face is not None]
    text = f"{sum(met)} of {len(met)} attacks at stops met a spawn point"
    if not met or sum(met) < MOST * len(met):
        faults.append(f"only {text}")
    return _verdict("a", faults, f"0 lost in a lock, {text}")


def _kept_up(facts: Facts) -> Verdict:
    faults: list[str] = []
    good: list[str] = []
    skills = [skill for skill in _keep_ups(facts) if skill.duration_s]
    if not skills:
        return Verdict("b", "not asked", "no skill with a duration to keep up in this kit")
    for skill in skills:
        casts, duration_s = _worked(facts, skill), skill.duration_s or 0.0
        if not casts or facts.end_ns <= casts[0]:
            faults.append(f"{skill.skill.name} was never cast")
            continue
        out_ns = sum(min(duration_s * _NS, after - cast)
                     for cast, after in zip(casts, [*casts[1:], facts.end_ns], strict=True))
        share, bar = out_ns / (facts.end_ns - casts[0]), KEPT_UP * duration_s / max(skill.cooldown_s, duration_s)
        (good if share >= bar else faults).append(f"{skill.skill.name} was out {share:.0%} of the time, bar {bar:.0%}")
    return _verdict("b", faults, "; ".join(good))


def judge_waste(facts: Facts) -> Verdict:
    if not facts.kit.skills:
        return Verdict("c", "not asked", "no skill in this kit")
    wasted = [f"{cast.skill_id} ({cast.wasted})" for cast in facts.casts if cast.wasted is not None]
    faults = [f"{len(wasted)} casts did nothing: {', '.join(sorted(set(wasted)))}"] if wasted else []
    if not facts.casts:
        faults.append("there was no cast at all")
    return _verdict("c", faults, f"0 of {len(facts.casts)} casts wasted")


def _waves(facts: Facts) -> Verdict:
    if not _attacks(facts):
        return Verdict("d", "not asked", "no attack in this kit")
    laps = [(lap["end_ns"] - lap["start_ns"]) / _NS for lap in facts.laps if lap["lap"] > 0]
    if not laps:
        return Verdict("d", "FAIL", "no lap was finished")
    if (lap_s := median(laps)) * _NS >= REFILL_NS:
        return Verdict("d", "not asked", f"laps of {lap_s:.1f} s")
    attacks = {skill.skill.id for skill in _attacks(facts)}
    met = {cast.refill for cast in facts.casts if cast.skill_id in attacks and cast.met > 0}
    if not met:
        return Verdict("d", "FAIL", "no attack met a spawn point")
    asked = range(min(met) + 1, facts.end_ns // REFILL_NS)  # not the ones the run began and ended in
    missed = [refill for refill in asked if refill not in met]
    text = f"{len(missed)} of {len(asked)} refills were met by no attack, laps of {lap_s:.1f} s"
    return Verdict("d", "FAIL" if not asked or len(missed) > max(1, MISSED_WAVES * len(asked)) else "PASS", text)


def judge_end(facts: Facts, end: End) -> Verdict:
    """Check e: how the run ended, what it left behind, and that no key began after the stop."""
    faults: list[str] = []
    if (got := (facts.code, facts.stop.get("reason"))) != (end.code, end.reason):
        faults.append(f"exit {got[0]}, {got[1]}, expected {end.code}, {end.reason}")
    if facts.note != end.note:
        faults.append("a needs-a-look note was left" if facts.note else "no needs-a-look note was left")
    # `>=`: simulated time stands still between the stop and a key that the engine sends right after it
    # where the walker found the cause itself (`or_no_line`) there was no stop: then no key after its last leg
    stop_ns = facts.legs[-1]["end_ns"] if facts.trigger_ns is None and end.or_no_line and facts.legs else facts.trigger_ns
    late = [] if stop_ns is None else [[key_name(key) for key in keys] for t_ns, keys in facts.sent if t_ns >= stop_ns]
    # the one exception, by name (B4 2.7a): after a lost link one tap of each key that stop.json says was tapped, no more
    repair = [[name] for name in facts.stop.get("link_repair", {}).get("tapped", ())]
    if late != repair:
        faults.append(f"{len(late)} schedules began after the stop" + (f", expected the taps {repair}" if repair else ""))
    if end.between_s is not None:
        at_s = None if facts.trigger_ns is None else facts.trigger_ns / _NS
        if at_s is None or not end.between_s[0] <= at_s <= end.between_s[1]:
            faults.append(f"the stop came at {at_s} s, not between {end.between_s[0]:g} and {end.between_s[1]:g} s")
    releases = [(record["source"], record["after_ms"] >= 0) for record in facts.of("release")]
    if releases != ([] if end.source is None else [(end.source, True)]) and not (end.or_no_line and not releases):
        faults.append(f"release lines {releases}, expected {'none' if end.source is None else 'one of ' + end.source}")
    return _verdict("e", faults, f"exit {end.code}, {end.reason}, "
                    + ("ended without a stop" if stop_ns is None else
                       "after the stop only the taps that lift keys after a lost link" if repair else "no key after the stop"))


def judge_order(facts: Facts) -> Verdict:
    """Check f: at the end of a leg a potion goes before a rune and the rune before an attack, and a rune gets its next
    visit one whole round later or more."""
    visits = facts.of("runevisit")
    faults: list[str] = []
    all_three = 0
    for visit in visits:
        at = (visit["lap"], visit["leg"])
        came_ns = max(leg["end_ns"] for leg in facts.legs if (leg["lap"], leg["leg"]) == at)
        here = [record for record in facts.records if (record["lap"], record["leg"]) == at
                and came_ns <= record["t_ns"] < visit["t_ns"]]
        if any(record["kind"] == "cast" and record["why"] == "attack" for record in here):
            faults.append(f"an attack before the rune at lap {at[0]}, leg {at[1]}")
        all_three += any(record["kind"] == "drink" for record in here)
    if not all_three:
        faults.append("no rune visit came at a stop where a potion was due too")
    if visits and not any(record["why"] == "attack" and record["t_ns"] > visits[0]["end_ns"] for record in facts.of("cast")):
        faults.append("no attack after the first visit")
    again = 0
    for before, after in zip(visits, visits[1:], strict=False):
        if before["rune"] != after["rune"]:
            continue
        again += 1
        # the last of these legs is the one whose end the second visit followed
        legs = sum(leg["outcome"] == "reached" and before["end_ns"] <= leg["start_ns"] and leg["end_ns"] <= after["t_ns"]
                   for leg in facts.legs)
        if legs < len(facts.plan.stops):
            faults.append(f"rune {after['rune']} was visited again after {legs} legs, a round has {len(facts.plan.stops)}")
    if not again:
        faults.append("no rune was visited twice")
    return _verdict("f", faults, f"{len(visits)} visits, {all_three} with a potion first, {again} second ones after a whole round")
