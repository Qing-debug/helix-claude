"""The four-tries check (plan task C11 step J; Hong's bar, H126; the method is ours, PC201).

One rule, with no sealing and no held-back half: every arrow is used to choose and to check. `rounds` leaves one rune
(clip) out at a time and `ship_round` tunes on all of them; `pool` adds the out-of-fold tallies of the rounds,
`rank_candidates` orders the candidates as `choose_by_answers` does, and `check` is the four-tries check. Everything here
is on scripted or scored `Tally`s: this module reads no file and no answers.csv.
"""

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from statistics import NormalDist
from typing import Final

from returns.result import Failure, Result, Success

from src.rune_solver.harness.eval_spin import AGAINST_HONG, Tally, rank_by_tally
from src.rune_solver.spin_cases import SpinCase


@dataclass(frozen=True)
class Round:
    """One tuning-and-scoring round: choose the method on `tune_clip_ids`' answers, score the choice on `score_clip_ids`."""

    name: str
    tune_clip_ids: tuple[str, ...]
    score_clip_ids: tuple[str, ...]


def _clip_ids(cases: Sequence[SpinCase]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(case.clip_id for case in cases))  # each clip once, in the order first seen


def rounds(cases: Sequence[SpinCase]) -> tuple[Round, ...]:
    """One round per rune (clip): tune on the other clips, score it. The name is what a looks.jsonl line carries."""
    clips = _clip_ids(cases)
    return tuple(Round(f"leave-out {clip}", tuple(other for other in clips if other != clip), (clip,)) for clip in clips)


def ship_round(cases: Sequence[SpinCase]) -> Round:
    """Tune on every clip and score none: this round's choice is the shipped method."""
    return Round("ship", _clip_ids(cases), ())


def pool(tallies: Sequence[Tally]) -> Tally:
    """The sum of `tallies`: counts added, `rune_results` joined in order, each unmatched answers.csv line once (every
    `score` copies the same `Answers.unmatched_lines`, so a plain sum would repeat them once per round)."""
    return Tally(
        correct=sum(t.correct for t in tallies), total=sum(t.total for t in tallies),
        correct_runtime=sum(t.correct_runtime for t in tallies), total_runtime=sum(t.total_runtime for t in tallies),
        failures=sum(t.failures for t in tallies), failures_runtime=sum(t.failures_runtime for t in tallies),
        unanswered=sum(t.unanswered for t in tallies),
        unmatched_lines=tuple(dict.fromkeys(line for t in tallies for line in t.unmatched_lines)),
        rune_results=tuple(rune for t in tallies for rune in t.rune_results))


@dataclass(frozen=True)
class Check:
    """What the four-tries check found, on the pooled out-of-fold tally at the runtime rate (the rate `choose_by_answers`
    ranks on). `correct`, `total`, `runes_right` and `runes` are the counts every figure rests on; `first_try[k]` is p**k
    and `within4[k]` is 1 - (1 - p**k)**4 for k spinning arrows (DC9: it assumes fresh panels, Not verified 18)."""

    method: str
    ranking: tuple[str, ...]
    correct: int
    total: int
    runes_right: int
    runes: int
    first_try: Mapping[int, float]
    within4: Mapping[int, float]
    warn: bool
    reason: str


@dataclass(frozen=True)
class JudgeRun:
    """What one `judge` run found, for step F and for the report. `rounds` are the leave-one-rune-out rounds, each with the
    tally of its choice on its own rune (the out-of-fold pairs `check` pools); `ship` is the round that tunes on every
    clip. `choices` maps each round's name (the ship round's too) to the candidate it chose. `by_candidate` holds every
    candidate's `score(candidate, all span cases, answers)`; `ranking` is `rank_candidates(by_candidate)`; `shipped` is
    the ship round's choice (step F's METHOD_NAME) and `retry_order` is `ranking` with it first (RETRY_ORDER)."""

    rounds: tuple[tuple[Round, Tally], ...]
    ship: Round
    choices: Mapping[str, str]
    by_candidate: Mapping[str, Tally]
    ranking: tuple[str, ...]
    shipped: str
    retry_order: tuple[str, ...]
    check: Check


@dataclass(frozen=True)
class ShippedConstants:
    """The two values plan C11 step F sets in `spinning.py`: `method_name` is `METHOD_NAME` (the ship round's choice) and
    `retry_order` is `RETRY_ORDER` (step J's ranking, `method_name` first). Both come from `rank_by_tally`'s pick rule
    (rulings C213-D1-BYSCORE and C214-SPINBUILD-R-D1 = B): most right with 0 wrong, and none with no arrow right
    above one with any; a tie goes to fewer wrong, then to the combined try, and only then to list order."""

    method_name: str
    retry_order: tuple[str, ...]


def shipped_constants(found: JudgeRun) -> ShippedConstants:
    """Step F's code path: what `METHOD_NAME` and `RETRY_ORDER` are to become after `found`. It returns the two values
    and sets nothing (no module constant, no file, and `spinning` is not imported here): step F copies them into
    `spinning.py` by hand from a judge run on Hong's answers.csv (the run is named there, and a test replays it).
    `ACCURACY_UNVERIFIED` and `ACCURACY_EVIDENCE` are not here at all: no score clears the label, only Hong does
    (H126), by a separate one-line change."""
    return ShippedConstants(method_name=found.shipped, retry_order=found.retry_order)


SPINNING_COUNTS: Final = (2, 4)  # the runes have 2 or 4 spinning arrows (DC9)
TRIES: Final = 4  # Hong's bar: solved within 4 tries (H126)
WARN_ONE_IN: Final = 7  # warn when more than 1/7 of the out-of-fold arrows are wrong: our threshold under his bar (DC9)
WILSON_CONFIDENCE: Final = 0.95  # the level of the interval printed for information (plan C11 step F; Ruling [local])


def rank_candidates(by_candidate: Mapping[str, Tally]) -> tuple[str, ...]:
    """Every candidate name, best first, by its own pooled leave-one-rune-out tally, in the order of
    `choose_by_answers` (`rank_by_tally`, given the names, so a tie goes to the combined try), ties included: a tie with
    no combined try keeps the mapping's order (build it in `all_candidates()` order). A fixed candidate's
    leave-one-rune-out tally is `score(candidate, all span cases, answers)`: scoring does not depend on the tune set, so
    one call per candidate gives it."""
    names = list(by_candidate)
    return tuple(names[position] for position in rank_by_tally(list(by_candidate.values()), names))


def wilson_interval(correct: int, total: int, confidence: float = WILSON_CONFIDENCE) -> Result[tuple[float, float], str]:
    """The Wilson score interval (Wilson 1927, without continuity correction) for the share `correct / total`, 0 <= correct
    <= total, at `confidence`; the ends are in [0, 1]. Plan C11 step F prints it with the count for information: it
    sets and clears nothing (H126). No arrow (`total == 0`) is a `Failure`: there is no share to put an interval on."""
    if total == 0:
        return Failure("no out-of-fold arrow was scored")
    z = NormalDist().inv_cdf(1 - (1 - confidence) / 2)
    share = correct / total
    scale = 1 + z * z / total
    centre = (share + z * z / (2 * total)) / scale
    half = z * math.sqrt(share * (1 - share) / total + z * z / (4 * total * total)) / scale
    # at correct == 0 the lower end is exactly 0 and at correct == total the upper end exactly 1; the float sum leaves
    # about 1e-17 on the wrong side of the observed share there (found by the 0 of 20 case against scipy)
    low = 0.0 if correct == 0 else max(0.0, centre - half)
    high = 1.0 if correct == total else min(1.0, centre + half)
    return Success((low, high))


def _wrong_on_every_candidate(by_candidate: Mapping[str, Tally]) -> tuple[str, ...]:
    """The clips whose rune is wrong at the runtime rate in every candidate's tally, in the first candidate's order."""
    tallies = list(by_candidate.values())
    wrong_elsewhere = [{r.clip_id for r in t.rune_results if not r.right_runtime} for t in tallies[1:]]
    return tuple(r.clip_id for r in tallies[0].rune_results
                 if not r.right_runtime and all(r.clip_id in wrong for wrong in wrong_elsewhere))


def check(tallies: Sequence[tuple[Round, Tally]], ranking: Sequence[str], by_candidate: Mapping[str, Tally]) -> Check:
    """The four-tries check. `tallies` are the rounds' out-of-fold (Round, Tally) pairs; `ranking` is the shipped method
    first (`Check.method` is its first name, so it must not be empty); `by_candidate` holds every candidate's
    `score(candidate, all span cases, answers)`. p is the pooled out-of-fold arrow accuracy at the runtime rate.
    Warn when more than 1/7 of those arrows are wrong (`7 * wrong > total`), or a rune is wrong on every candidate, or
    nothing was scored. It never sets or clears `ACCURACY_UNVERIFIED` (H126). An empty `by_candidate` is a programming
    error (ValueError): read as "no candidate", it would silently switch the wrong-on-every-candidate rule off."""
    if not by_candidate:
        raise ValueError("check needs every candidate's tally in by_candidate; an empty mapping would switch off the "
                         "rule that warns when a rune is wrong on every candidate")
    pooled = pool([tally for _, tally in tallies])
    total = pooled.total_runtime
    wrong = total - pooled.correct_runtime
    p = pooled.correct_runtime / total if total else 0.0
    everywhere = _wrong_on_every_candidate(by_candidate)
    reasons: list[str] = []
    if total == 0:
        reasons.append("no out-of-fold arrow was scored, so nothing can be checked")
    elif WARN_ONE_IN * wrong > total:
        reasons.append(f"{wrong} of {total} out-of-fold arrows are wrong, more than 1/{WARN_ONE_IN}")
    if everywhere:
        reasons.append(f"rune(s) {', '.join(everywhere)} wrong on every candidate")
    warn = bool(reasons)
    if not warn:
        reasons.append(f"{wrong} of {total} out-of-fold arrows are wrong, not more than 1/{WARN_ONE_IN}, and no rune is "
                       f"wrong on every candidate")
    return Check(method=ranking[0], ranking=tuple(ranking), correct=pooled.correct_runtime, total=total,
                 runes_right=pooled.runes_right_runtime, runes=pooled.runes_runtime,
                 first_try={k: p ** k for k in SPINNING_COUNTS},
                 within4={k: 1 - (1 - p ** k) ** TRIES for k in SPINNING_COUNTS},
                 warn=warn, reason=f"{'; '.join(reasons)} (at the runtime rate; {AGAINST_HONG})")
