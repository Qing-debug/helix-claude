"""Tests for `judging` (plan task C11 step J, the four-tries check): rounds, pooling, ranking and the check, on scripted
tallies. No real data and no answers.csv of Hong's. A Tally is built from `RuneResult`s by `tally_of`, so its arrow
totals are the sums of its runes' and the plan's "12/14" and "24/28" cases have the totals they name."""

from collections.abc import Mapping, Sequence

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success
from scipy import stats

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries
from src.rune_solver.harness.eval_spin import AGAINST_HONG, RuneResult, Tally, choose_by_answers, score
from src.rune_solver.judging import (
    WILSON_CONFIDENCE,
    Check,
    Round,
    check,
    pool,
    rank_candidates,
    rounds,
    ship_round,
    wilson_interval,
)
from src.rune_solver.spin_cases import Answers, SpinCase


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


# --- ranking: the order of choose_by_answers, ties included ---------------------------------------------------------

class Fixed:
    """A candidate that gives the same direction on every series, or a Failure when `answer` is None."""

    def __init__(self, name: str, answer: Arrow | None) -> None:
        self.name = name
        self.answer = answer

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        return Failure(f"{self.name}: no answer") if self.answer is None else Success(self.answer)


def test_the_ranking_follows_choose_by_answers_order_ties_included() -> None:
    cases = (_case("a", 0), _case("a", 1), _case("b", 0), _case("c", 0))
    answers = Answers(by_arrow={("a", 0): Arrow.UP, ("a", 1): Arrow.DOWN, ("b", 0): Arrow.UP, ("c", 0): Arrow.DOWN},
                      flagged={}, unmatched_lines=())
    up, up_twin, down = Fixed("up", Arrow.UP), Fixed("up_twin", Arrow.UP), Fixed("down", Arrow.DOWN)
    # up, up_twin and down each get 2 of 4 arrows right and 2 wrong: three ties; fails answers none, so it has no wrong
    # direction but no arrow right either, and comes last (ruling C214-SPINBUILD-R-D1 = B: a candidate with 0 right
    # never ranks above one with any right)
    fails = Fixed("fails", None)
    for order, expected in (([up, down, up_twin, fails], ("up", "down", "up_twin", "fails")),
                            ([fails, up_twin, down, up], ("up_twin", "down", "up", "fails"))):
        by_candidate = {c.name: score(c, cases, answers) for c in order}  # each candidate's pooled leave-one-rune-out tally
        assert rank_candidates(by_candidate) == expected
        chosen = choose_by_answers(order, cases, answers)
        assert isinstance(chosen, Success) and chosen.unwrap().name == expected[0]
    assert rank_candidates({}) == ()


def test_the_ranking_puts_no_wrong_first_then_most_right_then_fewer_wrong_then_the_combined_try() -> None:
    """Rulings C213-D1-BYSCORE and C214-SPINBUILD-R-D1 = B. In `tally_of`, wrong directions = arrows - right -
    Failures."""
    by_candidate = {"five_right_one_wrong": tally_of([rune("a", 4, 3), rune("b", 2, 2)]),
                    "three_right_no_wrong": tally_of([rune("a", 4, 1), rune("b", 2, 2)], failures_runtime=3),
                    "four_right_no_wrong": tally_of([rune("a", 4, 2), rune("b", 2, 2)], failures_runtime=2)}
    assert rank_candidates(by_candidate) == ("four_right_no_wrong", "three_right_no_wrong", "five_right_one_wrong")
    runes_first = {"many_arrows": tally_of([rune("a", 4, 3), rune("b", 2, 1), rune("c", 2, 1)]),  # 5/8, 0 runes
                   "many_runes": tally_of([rune("a", 4, 0), rune("b", 2, 2), rune("c", 2, 2)])}  # 4/8, 2 runes
    assert rank_candidates(runes_first) == ("many_arrows", "many_runes")  # runes right is no longer a key
    wrong_both = {"two_failures": tally_of([rune("a", 4, 1)], failures_runtime=2),  # 1 right, 1 wrong
                  "one_failure": tally_of([rune("a", 4, 1)], failures_runtime=1)}  # 1 right, 2 wrong
    assert rank_candidates(wrong_both) == ("two_failures", "one_failure")  # every one wrong, right ties: fewer wrong
    silent = {"one_right_three_wrong": tally_of([rune("a", 4, 1)]), "silent": tally_of([rune("a", 4, 0)],
                                                                                       failures_runtime=4)}
    assert rank_candidates(silent) == ("one_right_three_wrong", "silent")  # 0 right never above any right
    assert rank_candidates(dict(reversed(silent.items()))) == ("one_right_three_wrong", "silent")
    same = tally_of([rune("a", 4, 2), rune("b", 2, 2)], failures_runtime=2)  # 4/6, 0 wrong
    tied = {"keypoints+reversal": same, "keypoints+dwell": same, "keypoints+tell-then-reversal": same}
    assert rank_candidates(tied) == ("keypoints+tell-then-reversal", "keypoints+reversal", "keypoints+dwell")


# --- the check ---------------------------------------------------------------------------------------------------

def _out_of_fold(runes: Sequence[RuneResult]) -> list[tuple[Round, Tally]]:
    """One round per rune, each holding that rune's tally, as `judge` pools them."""
    return [(Round(f"leave-out {r.clip_id}", (), (r.clip_id,)), tally_of([r])) for r in runes]


def _with_a_perfect_rival(runes: Sequence[RuneResult]) -> dict[str, Tally]:
    """by_candidate for the chosen candidate plus one that gets every rune right, so no rune is wrong on every candidate."""
    return {"chosen": tally_of(runes), "rival": tally_of([rune(r.clip_id, r.arrows, r.arrows) for r in runes])}


def _check(runes: Sequence[RuneResult], by_candidate: Mapping[str, Tally] | None = None) -> Check:
    return check(_out_of_fold(runes), ("chosen", "rival"), _with_a_perfect_rival(runes) if by_candidate is None
                 else by_candidate)


def test_12_of_14_passes_and_11_of_14_warns() -> None:
    twelve = _check([rune("r1", 4, 4), rune("r2", 4, 3), rune("r3", 2, 1), rune("r4", 2, 2), rune("r5", 2, 2)])
    assert (twelve.correct, twelve.total, twelve.runes_right, twelve.runes) == (12, 14, 3, 5)
    assert not twelve.warn and "2 of 14" in twelve.reason  # 7 * 2 > 14 is false
    eleven = _check([rune("r1", 4, 4), rune("r2", 4, 3), rune("r3", 2, 0), rune("r4", 2, 2), rune("r5", 2, 2)])
    assert (eleven.correct, eleven.total, eleven.runes_right) == (11, 14, 3)
    assert eleven.warn and "3 of 14" in eleven.reason  # 7 * 3 > 14


def test_24_of_28_passes_and_23_of_28_warns_because_the_limit_is_a_share_not_a_count() -> None:
    passes = _check([rune("r1", 8, 8), rune("r2", 8, 6), rune("r3", 4, 4), rune("r4", 4, 3), rune("r5", 4, 3)])
    assert (passes.correct, passes.total) == (24, 28) and not passes.warn  # 4 wrong: 7 * 4 > 28 is false
    warns = _check([rune("r1", 8, 8), rune("r2", 8, 6), rune("r3", 4, 4), rune("r4", 4, 3), rune("r5", 4, 2)])
    assert (warns.correct, warns.total) == (23, 28) and warns.warn  # 5 wrong: 7 * 5 > 28


def test_the_check_reads_the_runtime_rate_not_the_video_rate() -> None:
    runes = [rune("r1", 4, 4, 4), rune("r2", 4, 4, 1), rune("r3", 2, 2, 1), rune("r4", 2, 2, 2), rune("r5", 2, 2, 2)]
    result = _check(runes)  # right on 14/14 at the video rate, 10/14 at the runtime rate
    assert (result.correct, result.total, result.runes_right, result.runes) == (10, 14, 3, 5) and result.warn
    assert abs(result.first_try[2] - (10 / 14) ** 2) < 1e-12  # p is the runtime-rate accuracy too


def test_the_limit_is_one_seventh_not_one_sixth() -> None:
    # 11 of 13 right: 2 wrong, 7 * 2 = 14 > 13 warns (6 * 2 = 12 would not); 17 of 20: 7 * 3 = 21 > 20 warns (6 * 3 = 18 would not)
    eleven = _check([rune("r1", 4, 4), rune("r2", 4, 3), rune("r3", 3, 2), rune("r4", 2, 2)])
    assert (eleven.correct, eleven.total) == (11, 13) and eleven.warn and "2 of 13" in eleven.reason
    seventeen = _check([rune("r1", 8, 7), rune("r2", 6, 5), rune("r3", 6, 5)])
    assert (seventeen.correct, seventeen.total) == (17, 20) and seventeen.warn
    assert not _check([rune("r1", 4, 4), rune("r2", 4, 3), rune("r3", 3, 3), rune("r4", 2, 2)]).warn  # 12 of 13: 7 * 1 > 13 is false


def test_a_rune_wrong_on_every_candidate_warns_even_when_the_arrow_share_is_fine() -> None:
    runes = [rune("r1", 4, 4), rune("r2", 4, 4), rune("r3", 2, 1), rune("r4", 2, 2), rune("r5", 2, 2)]  # 13/14
    both_wrong = {"chosen": tally_of(runes),
                  "rival": tally_of([rune("r1", 4, 4), rune("r2", 4, 4), rune("r3", 2, 0), rune("r4", 2, 2),
                                     rune("r5", 2, 2)])}
    result = _check(runes, both_wrong)
    assert result.warn and "r3" in result.reason and "every candidate" in result.reason
    assert (result.correct, result.total) == (13, 14)  # 7 * 1 > 14 is false: only the rune rule warns
    assert not _check(runes).warn  # the perfect rival gets r3 right: not wrong on every candidate
    video_only = {"chosen": tally_of(runes),
                  "rival": tally_of([rune("r1", 4, 4), rune("r2", 4, 4), rune("r3", 2, 2, 0), rune("r4", 2, 2),
                                     rune("r5", 2, 2)])}  # right at the video rate, wrong at the runtime rate
    assert _check(runes, video_only).warn
    same_runes = [rune("r1", 4, 4), rune("r2", 4, 4), rune("r3", 2, 2, 0), rune("r4", 2, 2), rune("r5", 2, 2)]
    assert _check(same_runes, {"chosen": tally_of(same_runes), "rival": tally_of(same_runes)}).warn  # r3 at runtime
    three = {"chosen": tally_of(runes), "rival": both_wrong["rival"],
             "third": tally_of([rune(r.clip_id, r.arrows, r.arrows) for r in runes])}  # only the third gets r3 right
    assert not _check(runes, three).warn  # wrong on two of three candidates is not wrong on every candidate


def test_the_check_states_the_first_try_and_within_4_chances_for_2_and_4_spinning_arrows() -> None:
    result = _check([rune("r1", 10, 9)])  # p = 9/10
    assert set(result.first_try) == set(result.within4) == {2, 4}
    assert round(result.first_try[2], 3) == 0.81 and round(result.first_try[4], 3) == 0.656
    assert round(result.within4[2], 3) == 0.999 and round(result.within4[4], 3) == 0.986


def test_the_check_names_the_method_the_ranking_and_the_label() -> None:
    runes = [rune("r1", 2, 2)]
    result = check(_out_of_fold(runes), ["shipped", "second", "third"], {"shipped": tally_of(runes)})
    assert (result.method, result.ranking) == ("shipped", ("shipped", "second", "third"))
    assert not result.warn and AGAINST_HONG in result.reason and "runtime rate" in result.reason


def test_a_check_with_no_out_of_fold_arrows_warns_instead_of_passing() -> None:
    result = check([], ["shipped"], {"shipped": tally_of([])})
    assert result.warn and (result.correct, result.total, result.runes) == (0, 0, 0)
    assert "no out-of-fold arrow" in result.reason


def test_an_empty_by_candidate_is_refused_as_a_programming_error_not_read_as_no_rune_wrong_everywhere() -> None:
    with pytest.raises(ValueError, match="by_candidate"):
        check(_out_of_fold([rune("r1", 2, 2)]), ["shipped"], {})


# --- the Wilson interval, printed for information (plan C11 step F; Ruling [local]: 95%) -------------------------------

def _scipy_wilson(correct: int, total: int, confidence: float) -> tuple[float, float]:
    """The oracle: `scipy.stats.binomtest(k, n).proportion_ci(confidence_level=..., method="wilson")` is "Wilson's method,
    without continuity correction" and returns a ConfidenceInterval with `low` and `high`
    (https://docs.scipy.org/doc/scipy/reference/generated/scipy.stats._result_classes.BinomTestResult.proportion_ci.html;
    run on scipy 1.18.0, the pin in requirements-dev.txt). scipy is a dev dependency, so only this test file imports it."""
    interval = stats.binomtest(correct, total).proportion_ci(confidence_level=confidence, method="wilson")
    return float(interval.low), float(interval.high)


def test_the_interval_level_is_95_percent() -> None:
    assert WILSON_CONFIDENCE == 0.95


@pytest.mark.parametrize(("correct", "total", "low", "high"), [
    (12, 14, 0.60059, 0.95991),  # the plan's 14-arrow case that passes
    (11, 14, 0.52411, 0.92429),  # the one that warns
    (4, 6, 0.29999, 0.90323),
    (0, 6, 0.0, 0.39033),  # c = 0: the lower end is 0, not a rounding error below it
    (6, 6, 0.60967, 1.0),  # c = t: the upper end is 1
])
def test_the_wilson_interval_has_the_numbers_scipy_gave(correct: int, total: int, low: float, high: float) -> None:
    result = wilson_interval(correct, total)
    assert is_successful(result)
    assert result.unwrap() == (pytest.approx(low, abs=1e-5), pytest.approx(high, abs=1e-5))


@pytest.mark.parametrize("confidence", [0.95, 0.99])
@pytest.mark.parametrize(("correct", "total"), [(12, 14), (11, 14), (24, 28), (4, 6), (7, 13), (0, 6), (6, 6), (0, 1),
                                                (1, 1), (0, 20), (20, 20)])
def test_the_wilson_interval_agrees_with_scipys_binomtest_proportion_ci(correct: int, total: int,
                                                                         confidence: float) -> None:
    result = wilson_interval(correct, total, confidence)
    assert is_successful(result)
    low, high = result.unwrap()
    expected_low, expected_high = _scipy_wilson(correct, total, confidence)
    assert low == pytest.approx(expected_low, abs=1e-12) and high == pytest.approx(expected_high, abs=1e-12)
    assert 0.0 <= low <= correct / total <= high <= 1.0  # inside [0, 1] and around the observed share
    assert wilson_interval(correct, total).unwrap() == wilson_interval(correct, total, WILSON_CONFIDENCE).unwrap()


def test_the_wilson_interval_narrows_as_the_count_grows_at_the_same_share() -> None:
    widths = []
    for correct, total in ((6, 7), (12, 14), (24, 28)):  # the same share, 6/7
        low, high = wilson_interval(correct, total).unwrap()
        widths.append(high - low)
    assert widths[0] > widths[1] > widths[2]


def test_the_wilson_interval_with_no_arrow_is_no_interval_not_a_division_by_zero() -> None:
    result = wilson_interval(0, 0)
    assert isinstance(result, Failure) and "no out-of-fold arrow" in result.failure()
