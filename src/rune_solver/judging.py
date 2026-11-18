"""The four-tries check (plan task C11 step J; Hong's bar, H126; the method is ours, PC201).

One rule, with no sealing and no held-back half: every arrow is used to choose and to check. `rounds` leaves one rune
(clip) out at a time and `ship_round` tunes on all of them; `pool` adds the out-of-fold tallies of the rounds. Everything
here is on scripted or scored `Tally`s: this module reads no file and no answers.csv.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from src.rune_solver.harness.eval_spin import Tally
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
