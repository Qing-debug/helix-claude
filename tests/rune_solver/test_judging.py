"""Tests for `judging` (plan task C11 step J, the four-tries check): rounds, pooling, ranking and the check, on scripted
tallies. No real data and no answers.csv of Hong's. A Tally is built from `RuneResult`s by `tally_of`, so its arrow
totals are the sums of its runes' and the plan's "12/14" and "24/28" cases have the totals they name."""

from collections.abc import Sequence

import numpy as np

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries
from src.rune_solver.harness.eval_spin import RuneResult, Tally
from src.rune_solver.judging import Round, pool, rounds, ship_round
from src.rune_solver.spin_cases import SpinCase


def _case(clip: str, arrow: int) -> SpinCase:
    series = ArrowSeries(index=arrow, box_xyxy=(0.0, 0.0, 4.0, 4.0), crops=(np.zeros((4, 4, 3), dtype=np.uint8),) * 2,
                         t_ns=(0, 16_666_667), padded=False)
    return SpinCase(clip_id=clip, arrow_index=arrow, series=series, fps=60.0, map="Map", solved=True, batch="b1")


def rune(clip: str, arrows: int, right: int, right_runtime: int | None = None, flagged: str | None = None) -> RuneResult:
    """A rune with `right` of its `arrows` right at the video rate and `right_runtime` (default: the same) at the runtime rate."""
    return RuneResult(clip, arrows, right, right if right_runtime is None else right_runtime, flagged=flagged)


def tally_of(runes: Sequence[RuneResult], *, failures: int = 0, failures_runtime: int = 0, unanswered: int = 0,
             unmatched: tuple[int, ...] = ()) -> Tally:
    """A Tally whose arrow counts are the sums over `runes` (total = sum of arrows), as `score` makes them."""
    arrows = sum(r.arrows for r in runes)
    return Tally(correct=sum(r.correct for r in runes), total=arrows,
                 correct_runtime=sum(r.correct_runtime for r in runes), total_runtime=arrows, failures=failures,
                 failures_runtime=failures_runtime, unanswered=unanswered, unmatched_lines=unmatched,
                 rune_results=tuple(runes))


# --- rounds and the ship round -----------------------------------------------------------------------------------

_CASES = (_case("a", 0), _case("a", 1), _case("b", 0), _case("b", 1), _case("b", 2), _case("b", 3), _case("c", 0),
          _case("c", 1))


def test_rounds_give_one_round_per_clip_with_the_other_clips_as_tune() -> None:
    assert rounds(_CASES) == (
        Round("leave-out a", tune_clip_ids=("b", "c"), score_clip_ids=("a",)),
        Round("leave-out b", tune_clip_ids=("a", "c"), score_clip_ids=("b",)),
        Round("leave-out c", tune_clip_ids=("a", "b"), score_clip_ids=("c",)))  # clips in first-seen order, each once
    assert rounds(()) == ()
    assert rounds((_case("only", 0),)) == (Round("leave-out only", tune_clip_ids=(), score_clip_ids=("only",)),)


def test_the_ship_round_tunes_on_every_clip_and_scores_none() -> None:
    assert ship_round(_CASES) == Round("ship", tune_clip_ids=("a", "b", "c"), score_clip_ids=())
    assert ship_round(()) == Round("ship", tune_clip_ids=(), score_clip_ids=())


# --- pooling -----------------------------------------------------------------------------------------------------

def test_pool_sums_the_counts_joins_the_rune_results_and_keeps_unmatched_lines_once() -> None:
    first = tally_of([rune("a", 2, 1, 2, flagged="a static letter differs")], failures=1, failures_runtime=0,
                     unanswered=1, unmatched=(3, 5))
    second = tally_of([rune("b", 4, 4, 3)], failures=0, failures_runtime=1, unanswered=0, unmatched=(3, 5))
    third = tally_of([rune("c", 2, 0, 0)], failures=2, failures_runtime=2, unanswered=2, unmatched=(3, 5, 9))
    pooled = pool([first, second, third])
    assert (pooled.correct, pooled.total, pooled.correct_runtime, pooled.total_runtime) == (5, 8, 5, 8)
    assert (pooled.failures, pooled.failures_runtime, pooled.unanswered) == (3, 3, 3)
    assert pooled.unmatched_lines == (3, 5, 9)  # each line once, in the order first seen
    assert [r.clip_id for r in pooled.rune_results] == ["a", "b", "c"]
    assert pooled.rune_results[0].flagged == "a static letter differs"
    assert (pooled.runes, pooled.runes_right, pooled.runes_right_runtime) == (3, 1, 1)  # video: only b right; runtime: only a right
    assert pool([first]) == first
    empty = pool([])
    assert (empty.total, empty.runes, empty.unmatched_lines, empty.rune_results) == (0, 0, (), ())
