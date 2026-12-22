"""Tests for `harness/eval_spin` (plan task C11 steps 1-3, piece 1): scripted candidates and cases on tmp_path layouts.

No real data and no answers.csv of Hong's: `Answers` objects are built here, and `load_answers` is never called.
Decision H127: every spinning arrow of every clip is a trial, `solved` is information only, and a flagged clip is
still scored (the plan's "solved = y, non-quarantined" text in step 2 and test 1 is superseded).
"""

import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import replace
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success
from scipy import stats

from src.rune_solver import judging, spin_cases, spinning
from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries
from src.rune_solver.harness import eval_spin, spin_truth
from src.rune_solver.harness.eval_spin import (
    BoxReader,
    RuneResult,
    Tally,
    append_look,
    choose_by_answers,
    code_sha256,
    codec_of,
    describe_tally,
    judge,
    look_record,
    rank_by_tally,
    read_looks,
    run,
    score,
    stride,
    subsample,
)
from src.rune_solver.judging import Round, ShippedConstants, rank_candidates, shipped_constants
from src.rune_solver.spin_cases import Answers, SpinCase

UP, DOWN, LEFT, RIGHT = Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT


def _series(tag: int, frames: int = 6) -> ArrowSeries:
    """`frames` 4 x 4 crops; every pixel of crop k holds `tag + k`, so a solver can tell cases and frames apart."""
    crops = tuple(np.full((4, 4, 3), tag + k, dtype=np.uint8) for k in range(frames))
    return ArrowSeries(index=0, box_xyxy=(0.0, 0.0, 4.0, 4.0), crops=crops,
                       t_ns=tuple(k * 16_666_667 for k in range(frames)), padded=False)


def _case(clip: str, arrow: int, tag: int, *, frames: int = 6, fps: float = 60.0,
          solved: bool | None = True) -> SpinCase:
    return SpinCase(clip_id=clip, arrow_index=arrow, series=_series(tag, frames), fps=fps, map="Map", solved=solved,
                    batch="b1")


def _tag(series: ArrowSeries) -> int:
    return int(series.crops[0][0, 0, 0])


class Scripted:
    """A candidate that answers from the case tag; a tag with answer None is a Failure, as is `min_frames` not met."""

    def __init__(self, name: str, answers: Mapping[int, Arrow | None], min_frames: int = 0) -> None:
        self.name = name
        self.answers = answers
        self.min_frames = min_frames
        self.seen: list[int] = []  # the frame count of each solve call

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        self.seen.append(len(series.crops))
        answer = self.answers.get(_tag(series))
        if answer is None:
            return Failure(f"{self.name}: no answer for tag {_tag(series)}")
        if len(series.crops) < self.min_frames:
            return Failure(f"{self.name}: {len(series.crops)} frames, need {self.min_frames}")
        return Success(answer)


def _answers(by_arrow: Mapping[tuple[str, int], Arrow], flagged: Mapping[str, str] | None = None,
             unmatched: tuple[int, ...] = ()) -> Answers:
    return Answers(by_arrow=by_arrow, flagged=flagged or {}, unmatched_lines=unmatched)


# --- 1. counting -------------------------------------------------------------------------------------------------

def test_a_failure_is_wrong_each_arrow_is_a_trial_and_unanswered_arrows_are_counted_apart() -> None:
    cases = (_case("c1", 0, 10), _case("c1", 1, 20), _case("c2", 0, 30, solved=False), _case("c3", 0, 40, solved=None),
             _case("c4", 0, 50))
    answers = _answers({("c1", 0): UP, ("c1", 1): DOWN, ("c2", 0): LEFT, ("c3", 0): RIGHT},
                       flagged={"c1": "a static letter differs"})
    solver = Scripted("s", {10: UP, 20: UP, 30: None, 40: RIGHT, 50: UP})  # c1 arrow 1 wrong, c2 a Failure
    tally = score(solver, cases, answers, runtime_fps=60.0)
    # H127: solved = n (c2), solved = - (c3) and a flagged clip (c1) are all trials; c4 has no answer row
    assert (tally.total, tally.correct, tally.failures, tally.unanswered) == (4, 2, 1, 1)
    assert (tally.total_runtime, tally.correct_runtime, tally.failures_runtime) == (4, 2, 1)
    assert tally.unmatched_lines == ()
    # a rune is a clip with answered spinning arrows: c1 (one arrow wrong), c2 (a Failure) and c3 (right) are runes
    assert (tally.runes, tally.runes_right, tally.runes_runtime, tally.runes_right_runtime) == (3, 1, 3, 1)


def test_a_flagged_clip_is_scored_and_marked_in_its_rune_result_and_in_the_summary_line() -> None:
    cases = (_case("c1", 0, 10), _case("c2", 0, 20), _case("c3", 0, 30))
    answers = _answers({("c1", 0): UP, ("c2", 0): UP}, flagged={"c1": "answers.csv line 2: a static letter differs",
                                                              "c3": "never scored: no answer row"})
    tally = score(Scripted("s", {10: UP, 20: UP, 30: UP}), cases, answers)
    assert (tally.total, tally.correct, tally.runes, tally.runes_right) == (2, 2, 2, 2)  # H127: the flagged clip counts
    assert [(rune.clip_id, rune.flagged) for rune in tally.rune_results] == [
        ("c1", "answers.csv line 2: a static letter differs"), ("c2", None)]  # c3 has no trial, so no result to mark
    line = describe_tally(tally)
    assert "flagged" in line and "c1 (answers.csv line 2: a static letter differs)" in line and "still scored" in line
    assert "c2" not in line and "c3" not in line


def test_a_candidate_that_cannot_read_a_short_series_fails_the_arrow_and_it_stays_a_trial() -> None:
    cases = (_case("spinninng", 0, 10, frames=6), _case("spinninng", 1, 20, frames=6))
    answers = _answers({("spinninng", 0): UP, ("spinninng", 1): DOWN})
    solver = Scripted("needs8", {10: UP, 20: DOWN}, min_frames=8)
    tally = score(solver, cases, answers)
    assert (tally.total, tally.correct, tally.failures) == (2, 0, 2)  # counted wrong, not skipped


def test_a_rune_is_right_only_when_all_its_spinning_arrows_are_right_at_that_rate() -> None:
    cases = (_case("r1", 0, 10), _case("r1", 1, 20),  # both right: a rune right
             _case("r2", 0, 30), _case("r2", 1, 40),  # one wrong: not right
             _case("r3", 0, 50), _case("r3", 1, 60),  # one Failure: not right
             _case("r4", 0, 70), _case("r4", 1, 80),  # arrow 1 has no answer row: not a trial, the rune rests on arrow 0
             _case("r5", 0, 90),  # no answer row at all: not a rune
             _case("r6", 0, 100, frames=6, fps=120.0))  # right on 6 frames, a Failure on the runtime rate's 3
    answers = _answers({("r1", 0): UP, ("r1", 1): UP, ("r2", 0): UP, ("r2", 1): UP, ("r3", 0): UP, ("r3", 1): UP,
                        ("r4", 0): UP, ("r6", 0): UP})
    solver = Scripted("s", {10: UP, 20: UP, 30: UP, 40: DOWN, 50: UP, 60: None, 70: UP, 80: DOWN, 90: UP, 100: UP},
                      min_frames=4)
    tally = score(solver, cases, answers, runtime_fps=60.0)
    assert (tally.total, tally.correct, tally.unanswered) == (8, 6, 2)  # r1 2, r2 1 of 2, r3 1 of 2, r4 1, r6 1
    assert (tally.runes, tally.runes_right) == (5, 3)  # r1, r4, r6 at the video rate
    assert (tally.runes_runtime, tally.runes_right_runtime) == (5, 2)  # r6's Failure at the runtime rate
    assert [(rune.clip_id, rune.arrows, rune.correct, rune.correct_runtime) for rune in tally.rune_results] == [
        ("r1", 2, 2, 2), ("r2", 2, 1, 1), ("r3", 2, 1, 1), ("r4", 1, 1, 1), ("r6", 1, 1, 0)]  # first-seen order
    assert [(rune.right, rune.right_runtime) for rune in tally.rune_results] == [
        (True, True), (False, False), (False, False), (True, True), (True, False)]
    assert score(solver, (), answers).runes == 0 and score(solver, (), answers).rune_results == ()


def test_the_runtime_rate_scores_the_subsampled_frames_and_the_video_rate_scores_all_of_them() -> None:
    cases = (_case("fast", 0, 10, frames=6, fps=120.0),)  # k = round(120 / 60) = 2: 3 of the 6 frames
    answers = _answers({("fast", 0): UP})
    solver = Scripted("needs4", {10: UP}, min_frames=4)
    tally = score(solver, cases, answers, runtime_fps=60.0)
    assert (tally.correct, tally.total, tally.failures) == (1, 1, 0)
    assert (tally.correct_runtime, tally.total_runtime, tally.failures_runtime) == (0, 1, 1)
    assert solver.seen == [6, 3]


def test_answer_rows_with_no_clip_are_reported_and_counted_not_dropped() -> None:
    answers = _answers({("c1", 0): UP}, unmatched=(3, 5))
    tally = score(Scripted("s", {10: UP}), (_case("c1", 0, 10),), answers)
    assert tally.unmatched_lines == (3, 5) and tally.correct == 1
    line = describe_tally(tally)
    assert "2 answers.csv line(s) with no clip (lines 3, 5)" in line and "against Hong" in line
    # with no arrow at all the rows are still in the tally
    assert score(Scripted("s", {}), (), answers).unmatched_lines == (3, 5)
    clean = score(Scripted("s", {10: UP}), (_case("c1", 0, 10),), _answers({("c1", 0): UP}))
    assert "no clip" not in describe_tally(clean) and "flagged" not in describe_tally(clean)


def test_tally_holds_what_the_run_log_line_needs() -> None:
    tally = Tally(correct=5, total=6, correct_runtime=4, total_runtime=6, failures=1, failures_runtime=2, unanswered=0,
                  unmatched_lines=(), rune_results=(RuneResult("c1", 6, 5, 4),))
    assert (tally.correct, tally.total, tally.correct_runtime, tally.total_runtime) == (5, 6, 4, 6)
    assert (tally.runes, tally.runes_right, tally.runes_runtime, tally.runes_right_runtime) == (1, 0, 1, 0)


# --- 2. choosing -------------------------------------------------------------------------------------------------

_TUNE = tuple(_case("t", i, 10 * (i + 1)) for i in range(4))
_TUNE_ANSWERS = _answers({("t", i): UP for i in range(4)})


def _by_answers(candidates: Sequence[Scripted]) -> str:
    chosen = choose_by_answers(candidates, _TUNE, _TUNE_ANSWERS)
    assert isinstance(chosen, Success)
    return chosen.unwrap().name


def _three_clips() -> tuple[tuple[SpinCase, ...], Answers]:
    """Clips A, B and C of 2 spinning arrows each (tags 10-60); Hong reads UP on all six."""
    cases = tuple(_case(clip, i, 10 + 20 * (2 * n + i)) for n, clip in enumerate("ABC") for i in range(2))
    return cases, _answers({(clip, i): UP for clip in "ABC" for i in range(2)})


def _pick(candidates: Sequence[Scripted], cases: Sequence[SpinCase], answers: Answers) -> str:
    chosen = choose_by_answers(candidates, cases, answers)
    assert isinstance(chosen, Success)
    return chosen.unwrap().name


def test_choose_by_answers_puts_no_wrong_direction_first_then_the_most_arrows_right() -> None:
    """Ruling C213-D1-BYSCORE: most right with 0 wrong (a Failure is no answer, not a wrong direction)."""
    cases, answers = _three_clips()
    five_right_one_wrong = Scripted("m", {10: UP, 30: UP, 50: UP, 70: UP, 90: UP, 110: DOWN})
    three_right_no_wrong = Scripted("f", {10: UP, 30: UP, 50: UP, 70: None, 90: None, 110: None})
    four_right_no_wrong = Scripted("g", {10: UP, 30: UP, 50: UP, 70: UP, 90: None, 110: None})
    assert _pick([five_right_one_wrong, three_right_no_wrong], cases, answers) == "f"
    assert _pick([three_right_no_wrong, five_right_one_wrong], cases, answers) == "f"
    assert _pick([three_right_no_wrong, four_right_no_wrong], cases, answers) == "g"
    assert _pick([four_right_no_wrong, three_right_no_wrong], cases, answers) == "g"
    # runes right no longer comes first: p is right on 3 of 5 arrows and 1 of 3 runes, q on 2 of 5 and 2 of 3 runes;
    # both answer some arrows wrong, so the most arrows right wins
    solo = (_case("A", 0, 10), _case("A", 1, 30), _case("A", 2, 50), _case("B", 0, 70), _case("C", 0, 90))
    solo_answers = _answers({("A", 0): UP, ("A", 1): UP, ("A", 2): UP, ("B", 0): UP, ("C", 0): UP})
    p = Scripted("p", {10: UP, 30: UP, 50: UP, 70: DOWN, 90: DOWN})
    q = Scripted("q", {10: DOWN, 30: DOWN, 50: DOWN, 70: UP, 90: UP})
    assert _pick([p, q], solo, solo_answers) == "p" and _pick([q, p], solo, solo_answers) == "p"


def test_a_tie_goes_to_the_combined_try_not_to_the_order_given() -> None:
    """Ruling C213-D1-BYSCORE: a tie in right and wrong goes to the combined try (`spinning.is_combined`)."""
    cases, answers = _three_clips()
    plain = Scripted("keypoints+reversal", {10: UP, 30: UP, 50: UP, 70: UP, 90: None, 110: None})
    combined = Scripted("keypoints+tell-then-reversal", {10: UP, 30: UP, 50: UP, 70: UP, 90: None, 110: None})
    assert _pick([plain, combined], cases, answers) == combined.name
    assert _pick([combined, plain], cases, answers) == combined.name
    better = Scripted("keypoints+tell:forward-back-forward", {10: UP, 30: UP, 50: UP, 70: UP, 90: UP, 110: None})
    assert _pick([combined, better], cases, answers) == better.name  # more right still beats the combined try
    tallies = [score(candidate, cases, answers) for candidate in (plain, combined)]
    assert rank_by_tally(tallies, [plain.name, combined.name]) == (1, 0)
    assert rank_by_tally(tallies) == (0, 1)  # without names nothing is known to be combined: the order given


def test_choose_by_answers_ranks_fewer_wrong_then_order_when_every_candidate_has_a_wrong_and_right_ties() -> None:
    """Ruling C214-SPINBUILD-R-D1 = B: the third key is fewer wrong directions, not fewer Failures (every candidate
    scores the same arrows, so fewer Failures there would mean more wrong)."""
    two_right_two_wrong = Scripted("a", {10: UP, 20: UP, 30: DOWN, 40: DOWN})  # 2/4, 2 wrong, no Failure
    two_right_one_wrong = Scripted("b", {10: UP, 20: UP, 30: DOWN, 40: None})  # 2/4, 1 wrong, one Failure
    same_as_b = Scripted("c", {10: UP, 20: UP, 30: None, 40: DOWN})
    three_right_one_wrong = Scripted("d", {10: UP, 20: UP, 30: UP, 40: DOWN})  # 3/4 beats fewer wrong
    assert _by_answers([two_right_two_wrong, two_right_one_wrong]) == "b"  # right ties: fewer wrong
    assert _by_answers([two_right_one_wrong, two_right_two_wrong]) == "b"
    assert _by_answers([same_as_b, two_right_one_wrong]) == "c"  # still tied: the order given
    assert _by_answers([two_right_one_wrong, same_as_b]) == "b"
    assert _by_answers([two_right_one_wrong, three_right_one_wrong]) == "d"


def test_a_candidate_with_no_arrow_right_never_ranks_above_one_with_any_right() -> None:
    """Ruling C214-SPINBUILD-R-D1 = B: a silent candidate (every arrow a Failure: no right, no wrong) ranks below one
    with an arrow right, even one with wrongs; among candidates with no arrow right, fewer wrong still goes first."""
    cases, answers = _three_clips()
    silent = Scripted("silent", {})
    one_right_five_wrong = Scripted("w", {10: UP, 30: DOWN, 50: DOWN, 70: DOWN, 90: DOWN, 110: DOWN})
    no_right_one_wrong = Scripted("n", {10: DOWN})
    assert _pick([silent, one_right_five_wrong], cases, answers) == "w"
    assert _pick([one_right_five_wrong, silent], cases, answers) == "w"
    order = [no_right_one_wrong, silent, one_right_five_wrong]
    tallies = [score(candidate, cases, answers) for candidate in order]
    assert [order[i].name for i in rank_by_tally(tallies)] == ["w", "silent", "n"]
    # with no wrong anywhere the order is as before: the most right, then the combined try, then the order given
    four = Scripted("keypoints+reversal", {10: UP, 30: UP, 50: UP, 70: UP})
    four_combined = Scripted("keypoints+tell-then-reversal", {10: UP, 30: UP, 50: UP, 70: UP})
    five = Scripted("keypoints+dwell", {10: UP, 30: UP, 50: UP, 70: UP, 90: UP})
    clean = [four, silent, four_combined, five]
    tallies = [score(candidate, cases, answers) for candidate in clean]
    assert [clean[i].name for i in rank_by_tally(tallies, [c.name for c in clean])] == [
        "keypoints+dwell", "keypoints+tell-then-reversal", "keypoints+reversal", "silent"]


def test_choose_by_answers_ranks_on_the_runtime_rate_not_the_video_rate() -> None:
    cases = tuple(_case("t", i, 10 * (i + 1), fps=120.0) for i in range(2))
    answers = _answers({("t", 0): UP, ("t", 1): UP})
    video_only = Scripted("video_only", {10: UP, 20: UP}, min_frames=6)  # right on all 6 frames, Failure on 3
    runtime_ok = Scripted("runtime_ok", {10: UP, 20: None}, min_frames=3)  # 1/2 at both rates, no wrong direction
    chosen = choose_by_answers([video_only, runtime_ok], cases, answers, runtime_fps=60.0)
    assert isinstance(chosen, Success) and chosen.unwrap().name == "runtime_ok"


def test_rank_by_tally_gives_the_whole_order_ties_in_input_order_and_choose_takes_its_first() -> None:
    cases, answers = _three_clips()
    x = Scripted("x", {10: UP, 30: DOWN, 50: UP, 70: DOWN, 90: UP, 110: UP})  # 4/6 arrows, 1/3 runes, no Failure
    y = Scripted("y", {10: UP, 30: UP, 50: UP, 70: UP, 90: None, 110: DOWN})  # 4/6, 2/3, one Failure
    y_twin = Scripted("y_twin", {10: UP, 30: UP, 50: UP, 70: UP, 90: None, 110: DOWN})  # the same figures as y
    z = Scripted("z", {10: UP, 30: UP, 50: UP, 70: UP, 90: UP, 110: UP})  # 6/6, 3/3
    candidates = [x, y, y_twin, z]
    tallies = [score(candidate, cases, answers) for candidate in candidates]
    # z has no wrong direction; x, y and y_twin each have 4 right and some wrong: x 2 wrong, y and y_twin 1 wrong
    assert rank_by_tally(tallies) == (3, 1, 2, 0)  # z, y before its twin (input order), then x
    assert [candidates[i].name for i in rank_by_tally(tallies)] == ["z", "y", "y_twin", "x"]
    flipped = rank_by_tally(tallies[::-1])  # the same four in the other order: the twin now comes first
    assert [candidates[::-1][i].name for i in flipped] == ["z", "y_twin", "y", "x"]
    assert rank_by_tally([]) == ()
    for order in (candidates, candidates[::-1], [y_twin, x, z, y]):
        ranked = rank_by_tally([score(candidate, cases, answers) for candidate in order])
        assert _pick(order, cases, answers) == order[ranked[0]].name  # one order behind the ranking and the choice


def test_choosing_among_no_candidates_is_a_failure() -> None:
    assert isinstance(choose_by_answers([], _TUNE, _TUNE_ANSWERS), Failure)


def test_there_is_one_choice_function_and_no_rule_gates_the_run_log() -> None:
    """Plan C11 step 2: "one choice function, fixed here before any scoring"; step 3: nothing is gated on the log (H126)."""
    assert [name for name in dir(eval_spin) if name.startswith("choose_")] == ["choose_by_answers"]
    source = Path(eval_spin.__file__).read_text(encoding="utf-8")
    assert "may_score" not in source and "JudgingRule" not in source


# --- 5. subsampling ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fps, rate, k", [(60.0, 60.0, 1), (20.0, 60.0, 1), (60.0, 20.0, 3), (60.0, 25.0, 2),
                                          (59.94, 60.0, 1), (10.0, 1000.0, 1),
                                          (90.0, 60.0, 2)])  # 1.5 rounds to 2: `int(fps / rate)` would give 1
def test_k_is_round_fps_over_rate_and_never_below_one(fps: float, rate: float, k: int) -> None:
    assert stride(fps, rate) == k


def test_subsample_keeps_every_kth_frame_and_its_stamp_and_changes_nothing_else() -> None:
    series = _series(100, frames=8)
    thirds = subsample(series, 3)
    assert [int(c[0, 0, 0]) for c in thirds.crops] == [100, 103, 106]
    assert thirds.t_ns == (series.t_ns[0], series.t_ns[3], series.t_ns[6])
    assert (thirds.index, thirds.box_xyxy, thirds.padded) == (series.index, series.box_xyxy, series.padded)
    assert len(series.crops) == 8  # the input is not changed
    assert subsample(series, 1).crops == series.crops
    assert subsample(series, 0).crops == series.crops  # a k below 1 is never applied


# --- 3. the run log (looks.jsonl, written by judge in piece 2) -----------------------------------------------------

_TALLY = Tally(correct=5, total=6, correct_runtime=4, total_runtime=6, failures=1, failures_runtime=2, unanswered=0,
               unmatched_lines=(), rune_results=())


def _look(round_name: str = "r1") -> dict[str, object]:
    return look_record(round_name=round_name, method="keypoints+reversal", code_sha256="ab" * 32,
                       batches=["b2", "b1", "b1"], tune_clip_ids=["t"], score_clip_ids=["s2", "s1"], tally=_TALLY,
                       utc="2026-11-18T10:00:00Z")


def test_a_look_line_has_the_planned_fields_in_the_planned_order() -> None:
    record = _look()
    assert list(record) == ["utc", "round", "method", "code_sha256", "batches", "tune_clip_ids", "score_clip_ids",
                            "correct", "total", "correct_runtime", "total_runtime"]  # plan C11 step 3, no other field
    assert record["round"] == "r1" and record["utc"] == "2026-11-18T10:00:00Z"
    assert record["batches"] == ["b1", "b2"]  # each batch once, sorted
    assert (record["tune_clip_ids"], record["score_clip_ids"]) == (["t"], ["s2", "s1"])  # as given
    assert (record["correct"], record["total"], record["correct_runtime"], record["total_runtime"]) == (5, 6, 4, 6)


def test_a_look_line_without_a_stamp_gets_the_current_utc_time() -> None:
    record = look_record(round_name="r", method="m", code_sha256="x", batches=[], tune_clip_ids=[],
                         score_clip_ids=[], tally=_TALLY)
    utc = record["utc"]
    assert isinstance(utc, str) and len(utc) == 20 and utc.endswith("Z") and utc[10] == "T"


def test_looks_are_appended_one_json_line_each_and_read_back_in_order(tmp_path: Path) -> None:
    assert read_looks(tmp_path).unwrap() == ()  # no log yet: no looks
    first, second = _look("r1"), _look("r2")
    assert append_look(tmp_path, first).unwrap() is None and append_look(tmp_path, second).unwrap() is None
    lines = (tmp_path / "looks.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [first, second]
    assert read_looks(tmp_path).unwrap() == (first, second)


LOOKS_FIX = "fix or delete that line; it only counts runs, nothing is gated on it"  # C208-C11P2B-D1 = A2


def test_a_bad_looks_log_is_a_failure_naming_the_file_and_line_and_how_to_fix_it(tmp_path: Path) -> None:
    (tmp_path / "looks.jsonl").write_text(json.dumps(_look()) + "\nnot json\n", encoding="utf-8")
    failure = read_looks(tmp_path).failure()
    assert str(tmp_path / "looks.jsonl") in failure and "line 2" in failure and LOOKS_FIX in failure
    (tmp_path / "looks.jsonl").write_text("[1, 2]\n", encoding="utf-8")
    failure = read_looks(tmp_path).failure()  # a line that is not a JSON object
    assert "line 1" in failure and LOOKS_FIX in failure
    (tmp_path / "looks.jsonl").write_bytes("{}\n".encode("utf-16"))  # Notepad's "Unicode": no line to fix, the file is the problem
    failure = read_looks(tmp_path).failure()
    assert "cannot read" in failure and "fix or delete the file; it only counts runs, nothing is gated on it" in failure


def test_appending_a_look_to_a_missing_truth_folder_is_a_failure_naming_it_and_creates_nothing(tmp_path: Path) -> None:
    missing = tmp_path / "spin_truth"
    assert str(missing) in append_look(missing, _look()).failure()
    assert not missing.exists()


def test_the_code_hash_follows_every_code_file_and_marks_an_absent_one(tmp_path: Path) -> None:
    spinning = tmp_path / "src" / "rune_solver" / "spinning.py"
    spinning.parent.mkdir(parents=True)
    spinning.write_text("a = 1\n", encoding="utf-8")
    base = code_sha256(tmp_path).unwrap()
    assert len(base) == 64 and code_sha256(tmp_path).unwrap() == base
    spinning.write_text("a = 2\n", encoding="utf-8")
    changed = code_sha256(tmp_path).unwrap()
    assert changed != base
    (spinning.parent / "spin_pose.py").write_text("b = 1\n", encoding="utf-8")  # C10b adds a file: a new hash
    with_pose = code_sha256(tmp_path).unwrap()
    assert with_pose not in (base, changed)
    (tmp_path / "assets" / "models").mkdir(parents=True)
    (tmp_path / "assets" / "models" / "spin_pose.pt").write_bytes(b"weights")
    assert code_sha256(tmp_path).unwrap() != with_pose


def test_the_code_hash_needs_spinning_py(tmp_path: Path) -> None:
    assert "spinning.py" in code_sha256(tmp_path).failure()


# --- 1. consistency (the CLI), 6, 7 and 8 -------------------------------------------------------------------------

SPIN = Arrow.SPINNING


def _write_clip(data: Path, clip_id: str, clip_no: int, *, fps: float, stage_b: Sequence[Arrow], window_cut: bool,
                window: Sequence[int] = (1, 2, 3, 4), frames: int = 6, batch: str = "20261118T120000Z") -> None:
    """One clip under data/spin_truth/clips; crop k of arrow i holds the value 100 * clip_no + 20 * i + k."""
    spinning = [i for i, cls in enumerate(stage_b) if cls is SPIN]
    boxes = [[100.0 + 40 * i, 20.0, 130.0 + 40 * i, 50.5] for i in range(len(stage_b))]
    clip = {"video": f"{clip_id}.mp4", "video_sha256": "0" * 64, "time_s": 0, "fps": fps, "frame_wh": [1366, 768],
            "panel_xyxy": [90, 10, 260, 60], "boxes": boxes, "stage_b": [int(cls) for cls in stage_b],
            "spinning": spinning, "window_ms": [300, 1300], "span_ms": [0, 2000], "window_cut": window_cut,
            "solved": None, "map": "Map A", "batch": batch}
    folder = data / "spin_truth" / "clips" / clip_id
    folder.mkdir(parents=True)
    (folder / "clip.json").write_text(json.dumps(clip), encoding="utf-8")
    for i in spinning:
        arrow = folder / f"arrow{i}"
        arrow.mkdir()
        entries = [{"t_ns": 1_000_000_000 + k * 16_666_667, "window": k in window} for k in range(frames)]
        (arrow / "frames.json").write_text(json.dumps({"padded": False, "frames": entries}), encoding="utf-8")
        for k in range(frames):
            assert cv2.imwrite(str(arrow / f"{k:04d}.png"), np.full((9, 9, 3), 100 * clip_no + 20 * i + k, np.uint8))


def _layout(tmp_path: Path, batches: tuple[str, str] = ("20261118T120000Z", "20261118T120000Z")) -> Path:
    """data/runes with clip a_1 (60 fps, arrows 1 and 3, full window) and b_1 (120 fps, 4 arrows, window cut short);
    `batches` are the batch of a_1 and of b_1 (one batch for both unless a test says otherwise)."""
    data = tmp_path / "data" / "runes"
    _write_clip(data, "a_1", 0, fps=60.0, stage_b=(UP, SPIN, LEFT, SPIN), window_cut=False, batch=batches[0])
    _write_clip(data, "b_1", 1, fps=120.0, stage_b=(SPIN, SPIN, SPIN, SPIN), window_cut=True, batch=batches[1])
    return data


class ByArrow:
    """Answers from 5 * clip number + arrow index, read off the first crop; a None answer is a Failure."""

    def __init__(self, name: str, answers: Mapping[int, Arrow | None]) -> None:
        self.name = name
        self.answers = answers

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        answer = self.answers.get(_tag(series) // 20)
        return Success(answer) if answer is not None else Failure(f"{self.name}: no answer")


_A = ByArrow("a", {1: UP, 3: UP, 5: UP, 6: UP, 7: UP, 8: None})  # fails on clip b arrow 3
_B = ByArrow("b", {1: DOWN, 3: UP, 5: UP, 6: UP, 7: UP, 8: UP})  # differs from a on clip a arrow 1


def _consistency(tmp_path: Path, data: Path, *extra: str, box_reader: BoxReader | None = None) -> tuple[int, Path]:
    out = tmp_path / "out"
    code = run(["consistency", "--data", str(data), "--out", str(out), *extra], repo_root=tmp_path, candidates=[_A, _B],
               box_reader=box_reader)
    return code, out


def _sets(out: Path) -> dict[str, dict[str, Any]]:
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    return {entry["key"]: entry for entry in report["sets"]}


def test_consistency_scores_every_clips_arrows_on_their_span_and_the_full_window_clips_beside_them(
        tmp_path: Path) -> None:
    code, out = _consistency(tmp_path, _layout(tmp_path), "--runtime-fps", "60")
    assert code == 0
    sets = _sets(out)
    assert list(sets) == ["span", "window", "burst"]
    span, window = sets["span"], sets["window"]
    assert (span["arrows"], [clip["clip"] for clip in span["clips"]]) == (6, ["a_1", "b_1"])  # the window-cut clip too
    assert (window["arrows"], [clip["clip"] for clip in window["clips"]]) == (2, ["a_1"])  # window only: a_1
    assert "window only" in window["label"].lower() and "whole span" in span["label"].lower()
    assert span["failures"]["video"] == {"a": 1, "b": 0} and window["failures"]["video"] == {"a": 0, "b": 0}
    assert span["agreement"]["video"] == [{"a": "a", "b": "b", "same": 4, "of": 6}]
    assert window["agreement"]["video"] == [{"a": "a", "b": "b", "same": 1, "of": 2}]
    # b_1 is 120 fps: at 60 fps it keeps every 2nd frame (3 of 6); a_1 keeps all of its window frames (4)
    clips = {clip["clip"]: clip for clip in span["clips"]}
    assert (clips["b_1"]["k"], clips["b_1"]["frames"]) == (2, {"video": [6, 6], "runtime": [3, 3]})
    assert (clips["a_1"]["k"], clips["a_1"]["frames"]["runtime"]) == (1, [6, 6])
    assert clips["a_1"]["failures"]["video"] == {"a": 0, "b": 0}
    assert clips["b_1"]["failures"]["video"] == {"a": 1, "b": 0}
    # scale and codec beside each clip: the size is clip.json's frame_wh; no video file exists in this layout
    assert clips["a_1"]["size"] == "1366x768" and clips["a_1"]["codec"].startswith("unknown")
    cases = {(case["clip"], case["arrow"]): case for case in span["cases"]}
    assert cases[("b_1", 3)]["reads"]["video"]["a"] == {"answer": None, "failure": "a: no answer", "frames": 6}
    assert cases[("a_1", 1)]["reads"]["runtime"]["b"] == {"answer": "DOWN", "failure": None, "frames": 6}
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    assert "Window only" in summary and "1366x768" in summary and "k = 2" in summary


def test_consistency_never_calls_load_answers_takes_no_answers_argument_and_prints_no_accuracy(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    def boom(*args: object, **kwargs: object) -> None:
        raise AssertionError("consistency called load_answers")

    monkeypatch.setattr(spin_cases, "load_answers", boom)
    monkeypatch.setattr(eval_spin, "load_answers", boom, raising=False)
    data = _layout(tmp_path)
    code, out = _consistency(tmp_path, data)
    assert code == 0
    printed = capsys.readouterr().out
    for text in (printed, (out / "summary.txt").read_text(encoding="utf-8"), (out / "report.json").read_text("utf-8")):
        assert "accuracy" not in text.lower() and "correct" not in text.lower() and "Hong" not in text
    assert str(out / "report.json") in printed
    with pytest.raises(SystemExit) as exit_info:  # no --answers argument at all
        run(["consistency", "--data", str(data), "--answers", str(tmp_path / "answers.csv")], repo_root=tmp_path)
    assert exit_info.value.code == 2
    assert not (tmp_path / "answers.csv").exists()


def test_the_runtime_rate_is_the_default_or_the_given_one_and_the_summary_says_which(tmp_path: Path) -> None:
    data = _layout(tmp_path)
    code, out = _consistency(tmp_path, data)
    assert code == 0 and "60 fps (the default" in (out / "summary.txt").read_text(encoding="utf-8")
    assert json.loads((out / "report.json").read_text(encoding="utf-8"))["runtime_fps_given"] is False
    other = tmp_path / "again"
    other.mkdir()
    code, out = _consistency(other, data, "--runtime-fps", "30")
    assert code == 0 and "30 fps (--runtime-fps)" in (out / "summary.txt").read_text(encoding="utf-8")
    assert _sets(out)["span"]["clips"][1]["k"] == 4  # b_1: round(120 / 30)


@pytest.mark.parametrize("value", ["0", "-5", "nan", "fast"])
def test_a_runtime_rate_that_is_not_a_positive_number_is_refused(tmp_path: Path, value: str) -> None:
    with pytest.raises(SystemExit) as exit_info:
        run(["consistency", "--data", str(_layout(tmp_path)), "--runtime-fps", value], repo_root=tmp_path)
    assert exit_info.value.code == 2


def test_the_staged_burst_is_read_with_the_box_reader_and_its_boxes_become_arrows(tmp_path: Path) -> None:
    data = _layout(tmp_path)
    burst = data / "bursts" / "b1"
    burst.mkdir(parents=True)
    for k in range(8):  # every frame differs, so none is dropped as a repeat: 8 frames at 0 .. 875 ms
        assert cv2.imwrite(str(burst / f"{k:04d}.png"), np.full((20, 40, 3), 10 * k, np.uint8))
    boxes = ((2.0, 2.0, 8.0, 8.0), (10.0, 2.0, 16.0, 8.0), (18.0, 2.0, 24.0, 8.0), (26.0, 2.0, 32.0, 8.0))
    code, out = _consistency(tmp_path, data, box_reader=lambda frame: Success(boxes))
    assert code == 0
    staged = _sets(out)["burst"]
    assert (staged["arrows"], [clip["clip"] for clip in staged["clips"]]) == (4, ["burst/b1"])
    assert (staged["clips"][0]["fps"], staged["clips"][0]["size"]) == (8.0, "40x20")
    assert staged["clips"][0]["frames"]["video"] == [8, 8]


def test_no_burst_folder_gives_an_empty_burst_set_that_says_so(tmp_path: Path) -> None:
    code, out = _consistency(tmp_path, _layout(tmp_path))
    staged = _sets(out)["burst"]
    assert code == 0 and staged["arrows"] == 0 and "no staged burst folder" in staged["note"]


def test_a_burst_whose_boxes_cannot_be_read_stops_the_tool_naming_the_burst(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _layout(tmp_path)
    burst = data / "bursts" / "b1"
    burst.mkdir(parents=True)
    for k in range(3):
        assert cv2.imwrite(str(burst / f"{k:04d}.png"), np.full((20, 40, 3), 10 * k, np.uint8))
    code, out = _consistency(tmp_path, data, box_reader=lambda frame: Failure("no arrows found"))
    err = capsys.readouterr().err
    assert code == 2 and "b1" in err and "no arrows found" in err and "Traceback" not in err
    assert not out.exists()


def test_codec_is_read_from_the_video_file_and_unknown_when_there_is_none(tmp_path: Path) -> None:
    video = tmp_path / "v.avi"
    writer = cv2.VideoWriter(str(video), cv2.VideoWriter.fourcc(*"MJPG"), 20.0, (16, 16))
    for _ in range(3):
        writer.write(np.zeros((16, 16, 3), np.uint8))
    writer.release()
    assert codec_of(video) == "MJPG"
    assert codec_of(tmp_path / "missing.mp4").startswith("unknown")


# --- 7. missing data and an existing --out are refused -------------------------------------------------------------

def test_missing_data_or_spin_truth_exits_2_naming_the_path_and_an_existing_out_is_refused(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    missing = tmp_path / "nowhere"
    assert run(["consistency", "--data", str(missing)], repo_root=tmp_path, candidates=[_A]) == 2
    err = capsys.readouterr().err
    assert str(missing) in err and "Traceback" not in err

    no_truth = tmp_path / "no_truth"
    no_truth.mkdir()
    assert run(["consistency", "--data", str(no_truth)], repo_root=tmp_path, candidates=[_A]) == 2
    err = capsys.readouterr().err
    assert str(no_truth / "spin_truth") in err and "Traceback" not in err

    data = _layout(tmp_path)
    taken = tmp_path / "taken"
    taken.mkdir()
    (taken / "keep.txt").write_text("mine", encoding="utf-8")
    code = run(["consistency", "--data", str(data), "--out", str(taken)], repo_root=tmp_path, candidates=[_A])
    err = capsys.readouterr().err
    assert code == 2 and str(taken) in err and "already exists" in err and "Traceback" not in err
    assert [p.name for p in taken.iterdir()] == ["keep.txt"]  # nothing written there


def test_the_default_out_is_a_new_utc_stamped_folder_under_the_data_folder(tmp_path: Path) -> None:
    data = _layout(tmp_path)
    assert run(["consistency", "--data", str(data)], repo_root=tmp_path, candidates=[_A, _B]) == 0
    made = list((data / "eval_spin").iterdir())
    assert len(made) == 1 and len(made[0].name) == 16 and made[0].name.endswith("Z")
    assert (made[0] / "summary.txt").is_file() and (made[0] / "report.json").is_file()


# --- 8. pin: load_answers is named in three files only --------------------------------------------------------------

def test_load_answers_is_named_only_in_spin_cases_eval_spin_and_spin_truth() -> None:
    root = Path(__file__).resolve().parents[2] / "src" / "rune_solver"
    named = {path.relative_to(root).as_posix() for path in root.rglob("*.py")
             if "load_answers" in path.read_text(encoding="utf-8")}
    assert named <= {"spin_cases.py", "harness/eval_spin.py", "harness/spin_truth.py"}
    assert {"spin_cases.py", "harness/spin_truth.py"} <= named  # the pin reads real files


# --- J. judge (piece B of C11 piece 2): the rounds, the ship round, test 3 ------------------------------------------

class SpyArrows(Mapping[tuple[str, int], Arrow]):
    """A by_arrow map that records every key read (`Mapping.get` reads through `__getitem__`)."""

    def __init__(self, data: Mapping[tuple[str, int], Arrow]) -> None:
        self._data = dict(data)
        self.read: list[tuple[str, int]] = []

    def __getitem__(self, key: tuple[str, int]) -> Arrow:
        self.read.append(key)
        return self._data[key]

    def __iter__(self) -> Iterator[tuple[str, int]]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)


_TAGS = {("a", 0): 10, ("a", 1): 20, ("b", 0): 30, ("b", 1): 40, ("c", 0): 50, ("c", 1): 60}
_JUDGED_CASES = tuple(_case(clip, arrow, tag) for (clip, arrow), tag in _TAGS.items())
_S1_ANSWERS: Mapping[int, Arrow | None] = {10: UP, 20: UP, 30: UP, 40: UP, 50: DOWN, 60: DOWN}  # right on a and b, wrong on c
_S2_ANSWERS: Mapping[int, Arrow | None] = {10: DOWN, 20: DOWN, 30: DOWN, 40: DOWN, 50: UP, 60: UP}  # right on c only


def _spy_answers() -> tuple[SpyArrows, Answers]:
    spy = SpyArrows({key: UP for key in _TAGS})  # Hong reads UP on every spinning arrow
    return spy, _answers(spy)


@pytest.mark.parametrize("order", [("s1", "s2"), ("s2", "s1"), ("s1_twin", "s1", "s2"), ("s2", "s1", "s1_twin")])
def test_each_rounds_choice_reads_only_its_tune_clips_answers_and_the_ship_choice_tops_the_ranking(
        order: tuple[str, ...], monkeypatch: pytest.MonkeyPatch) -> None:
    named = {c.name: c for c in (Scripted("s1", _S1_ANSWERS), Scripted("s2", _S2_ANSWERS),
                                 Scripted("s1_twin", _S1_ANSWERS))}
    candidates = [named[name] for name in order]
    spy, answers = _spy_answers()
    real = eval_spin.choose_by_answers
    choices: list[tuple[set[str], set[tuple[str, int]]]] = []  # (the tune clips given, the answer keys the choice read)

    def spying(cands: Sequence[Scripted], tune_cases: Sequence[SpinCase], answered: Answers,
               runtime_fps: float = eval_spin.DEFAULT_RUNTIME_FPS) -> Result[Scripted, str]:
        spy.read.clear()
        result = real(cands, tune_cases, answered, runtime_fps)
        choices.append(({case.clip_id for case in tune_cases}, set(spy.read)))
        return result

    monkeypatch.setattr(eval_spin, "choose_by_answers", spying)
    judged = judge(candidates, _JUDGED_CASES, answers)
    assert is_successful(judged)
    found = judged.unwrap()
    # three leave-one-rune-out rounds, then the ship round: each choice read only the answers of its tune clips
    assert [tune for tune, _ in choices] == [{"b", "c"}, {"a", "c"}, {"a", "b"}, {"a", "b", "c"}]
    for tune, read in choices:
        assert read == {key for key in _TAGS if key[0] in tune}
    assert [round_.name for round_, _ in found.rounds] == ["leave-out a", "leave-out b", "leave-out c"]
    assert found.ship == Round("ship", ("a", "b", "c"), ()) and found.choices.keys() == {r.name for r, _ in found.rounds} | {"ship"}
    # the shipped method is the ship round's choice, and it is the first name of the ranking (plan C11 step J, pinned)
    assert found.shipped == found.choices["ship"] == found.ranking[0] == rank_candidates(found.by_candidate)[0]
    chosen_on_all = real(candidates, _JUDGED_CASES, answers)
    assert is_successful(chosen_on_all) and chosen_on_all.unwrap().name == found.shipped
    assert found.retry_order == (found.shipped, *(name for name in found.ranking if name != found.shipped))
    assert sorted(found.ranking) == sorted(order) == sorted(found.by_candidate)


def test_judge_chooses_without_the_runes_answers_so_a_rune_is_not_scored_by_a_choice_that_saw_them() -> None:
    s1, s2 = Scripted("s1", _S1_ANSWERS), Scripted("s2", _S2_ANSWERS)
    _, answers = _spy_answers()
    judged = judge([s1, s2], _JUDGED_CASES, answers)
    assert is_successful(judged)
    found = judged.unwrap()
    assert [found.choices[name] for name in ("leave-out a", "leave-out b", "leave-out c", "ship")] == ["s1"] * 4
    folds = {round_.name: (tally.correct_runtime, tally.total_runtime) for round_, tally in found.rounds}
    assert folds == {"leave-out a": (2, 2), "leave-out b": (2, 2), "leave-out c": (0, 2)}  # s2 gets c right, but a choice that saw c is not allowed
    assert (found.check.correct, found.check.total, found.check.warn) == (4, 6, True)
    assert (found.by_candidate["s1"].correct_runtime, found.by_candidate["s2"].correct_runtime) == (4, 2)
    assert found.ranking == ("s1", "s2") and found.shipped == "s1" and found.retry_order == ("s1", "s2")
    assert found.check.method == "s1" and found.check.ranking == found.retry_order


def test_judge_with_no_candidates_or_no_cases_is_a_failure() -> None:
    _, answers = _spy_answers()
    assert isinstance(judge([], _JUDGED_CASES, answers), Failure)
    assert isinstance(judge([Scripted("s1", _S1_ANSWERS)], (), answers), Failure)


# --- F. step F's code path (piece C of C11 piece 2): test 4 ---------------------------------------------------------

def _spinning_constants() -> tuple[str, bool, str]:
    return spinning.METHOD_NAME, spinning.ACCURACY_UNVERIFIED, spinning.ACCURACY_EVIDENCE


@pytest.mark.parametrize("order", [("s1", "s2"), ("s2", "s1"), ("s1_twin", "s1", "s2"), ("s2", "s1", "s1_twin")])
def test_4_step_f_the_shipped_constants_follow_step_j_and_nothing_is_set_and_the_flag_stays_up(
        order: tuple[str, ...]) -> None:
    """Plan C11 test 4: METHOD_NAME = the ship round's choice, RETRY_ORDER = step J's ranking with it first; `judge` and
    `shipped_constants` set neither, and no score clears ACCURACY_UNVERIFIED (H126). The orders put the winner first
    ("s1", "s1_twin": a tie, which keeps the first), second ("s2", "s1") and last."""
    named = {c.name: c for c in (Scripted("s1", _S1_ANSWERS), Scripted("s2", _S2_ANSWERS),
                                 Scripted("s1_twin", _S1_ANSWERS))}
    _, answers = _spy_answers()
    before = _spinning_constants()
    assert before[1] is True and before[2] == ""  # the state before: unverified, no evidence
    judged = judge([named[name] for name in order], _JUDGED_CASES, answers)
    assert is_successful(judged)
    found = judged.unwrap()
    constants = shipped_constants(found)
    assert isinstance(constants, ShippedConstants)
    assert constants.method_name == found.choices["ship"] == found.ranking[0]
    assert constants.retry_order == (constants.method_name, *found.ranking[1:])
    assert sorted(constants.retry_order) == sorted(order)  # every candidate once: a retry never meets an unknown name
    assert _spinning_constants() == before  # nothing was set, by `judge` or by `shipped_constants`
    assert spinning.ACCURACY_UNVERIFIED is True and spinning.ACCURACY_EVIDENCE == ""
    assert spinning.ACCURACY_UNVERIFIED == (spinning.ACCURACY_EVIDENCE == "")  # C10 test 5's pin, test_spinning.py:317
    assert found.check.warn is True  # a warning is only a warning: the flag is the same (scripted: 4 of 6 arrows right)


def test_step_f_picks_the_ship_choice_not_the_first_candidate_and_the_ranking_is_a_tuple_of_names() -> None:
    _, answers = _spy_answers()
    found = judge([Scripted("s2", _S2_ANSWERS), Scripted("s1", _S1_ANSWERS)], _JUDGED_CASES, answers).unwrap()
    constants = shipped_constants(found)
    assert constants.method_name == "s1" and constants.retry_order == ("s1", "s2")  # s2 is the first candidate
    assert isinstance(constants.retry_order, tuple) and all(isinstance(name, str) for name in constants.retry_order)


# The judge run step F set the shipped constants from: 2026-11-20 on Hong's answers.csv, run log (looks.jsonl) utc
# 2026-11-20T20:51:47Z, ingest batch 20261120T204401.367958Z (step F's commit 2dee5cf has the run's summary). One row
# per spinning arrow, copied from that run's report.json at the runtime rate (the same as at the video rate on every
# arrow): clip, arrow index, Hong's reading, then each candidate's answer in the run's all_candidates() order; "-" is a
# Failure.
_RUN_2026_11_20_CANDIDATES = ("keypoints+reversal", "keypoints+dwell", "keypoints+tell:forward-back-forward",
                              "keypoints+tell-then-reversal")
_RUN_2026_11_20 = (
    ("Untitled - October 27, 2026 at 11.36.55 (1)_1", 2, "D", "D R D D"),
    ("Untitled - October 27, 2026 at 11.36.55 (1)_1", 3, "D", "D L D D"),
    ("Untitled - October 27, 2026 at 11.36.55_0", 1, "L", "L D L L"),
    ("Untitled - October 27, 2026 at 11.36.55_0", 2, "U", "U R U U"),
    ("Untitled - October 27, 2026 at 11.40.39_0", 0, "U", "U U U U"),
    ("Untitled - October 27, 2026 at 11.40.39_0", 1, "R", "R U R R"),
    ("Untitled - October 27, 2026 at 11.40.39_0", 2, "L", "L - L L"),
    ("Untitled - October 27, 2026 at 11.40.39_0", 3, "R", "R D R R"),
    ("Untitled - October 27, 2026 at 11.41.41_0", 0, "D", "D L D D"),
    ("Untitled - October 27, 2026 at 11.41.41_0", 2, "R", "R L R R"),
    ("spinninng_0", 0, "L", "L - L L"),
    ("spinninng_0", 1, "D", "D R - D"),
    ("spinninng_0", 2, "L", "L - - L"),
    ("spinninng_0", 3, "U", "U - - U"),
)


def test_4_step_f_the_shipped_constants_are_shipped_constants_of_the_judge_run_of_2026_11_20() -> None:
    """Plan C11 step F and test 4 on the real run: replaying its per-arrow answers through `judge` gives back that run's
    figures (summary.txt), and `spinning.METHOD_NAME` / `RETRY_ORDER` are exactly what `shipped_constants` returns for
    it. The combined try ties the turn-back reading (14 right, 0 wrong each) and takes the tie (C214-SPINBUILD-R-D1 =
    B). The flag stays up whatever the score (H126). A new judge run (C10b's pose candidates) means a new step F."""
    letters: dict[str, Arrow | None] = {"U": UP, "D": DOWN, "L": LEFT, "R": RIGHT, "-": None}
    cases: list[SpinCase] = []
    hong: dict[tuple[str, int], Arrow] = {}
    by_name: dict[str, dict[int, Arrow | None]] = {name: {} for name in _RUN_2026_11_20_CANDIDATES}
    for row, (clip, arrow, reading, answers) in enumerate(_RUN_2026_11_20, start=1):
        cases.append(_case(clip, arrow, 10 * row))
        expected = letters[reading]
        assert expected is not None
        hong[(clip, arrow)] = expected
        for name, letter in zip(_RUN_2026_11_20_CANDIDATES, answers.split(), strict=True):
            by_name[name][10 * row] = letters[letter]
    judged = judge([Scripted(name, by_name[name]) for name in _RUN_2026_11_20_CANDIDATES], cases, _answers(hong))
    assert is_successful(judged)
    found = judged.unwrap()
    # the run's own figures: right and Failures per candidate, the check, the choice of every round
    assert {name: (t.correct_runtime, t.total_runtime, t.failures_runtime) for name, t in found.by_candidate.items()} \
        == {"keypoints+reversal": (14, 14, 0), "keypoints+dwell": (1, 14, 4),
            "keypoints+tell:forward-back-forward": (11, 14, 3), "keypoints+tell-then-reversal": (14, 14, 0)}
    assert (found.check.correct, found.check.total, found.check.runes_right, found.check.runes) == (14, 14, 5, 5)
    assert found.check.warn is False
    assert set(found.choices.values()) == {"keypoints+tell-then-reversal"} and len(found.choices) == 6
    constants = shipped_constants(found)
    assert spinning.METHOD_NAME == constants.method_name == "keypoints+tell-then-reversal"
    assert spinning.RETRY_ORDER == constants.retry_order == (
        "keypoints+tell-then-reversal", "keypoints+reversal", "keypoints+tell:forward-back-forward", "keypoints+dwell")
    assert spinning.shipped_solver().name == spinning.METHOD_NAME
    assert spinning.ACCURACY_UNVERIFIED is True and spinning.ACCURACY_EVIDENCE == ""  # no score clears the flag


# --- J. the `judge` command: refusals, outputs, the run log ------------------------------------------------------------

_GOOD_ROWS = ("a_1.mp4,0:00,U U L U", "b_1.mp4,0:00,U U U U")  # a_1's static letters 1 and 3 match Stage B (UP, LEFT)


def _answers_csv(tmp_path: Path, *rows: str) -> Path:
    path = tmp_path / "answers.csv"
    path.write_text(chr(10).join(("video,time,directions", *rows)) + chr(10), encoding="utf-8")
    return path


class _Counting(ByArrow):
    """Candidate `a` that counts its solve calls: any scoring or choosing runs every candidate, so 0 calls = none ran."""

    def __init__(self) -> None:
        super().__init__("a", _A.answers)
        self.calls = 0

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        self.calls += 1
        return super().solve(series)


def _judge(tmp_path: Path, data: Path, answers: Path, *extra: str, out_name: str = "out",
           candidates: Sequence[ByArrow] = (_A, _B)) -> tuple[int, Path]:
    out = tmp_path / out_name
    code = run(["judge", "--data", str(data), "--answers", str(answers), "--out", str(out), *extra], repo_root=tmp_path,
               candidates=list(candidates))
    return code, out


def _looks(data: Path) -> list[dict[str, Any]]:
    text = (data / "spin_truth" / "looks.jsonl").read_text(encoding="utf-8")
    return [json.loads(line) for line in text.splitlines()]


def test_judge_scores_every_clip_on_its_span_writes_report_and_summary_and_one_log_line_per_round(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _layout(tmp_path)
    code, out = _judge(tmp_path, data, _answers_csv(tmp_path, *_GOOD_ROWS))
    assert code == 0
    report = json.loads((out / "report.json").read_text(encoding="utf-8"))
    assert report["tool"] == "eval_spin judge" and report["label"] == eval_spin.AGAINST_HONG
    # on all 6 arrows a and b are each right on 5; a gives no answer on the 6th, b a wrong one: a ships (C213-D1-BYSCORE)
    assert [(r["round"], r["method"]) for r in report["rounds"]] == [("leave-out a_1", "b"), ("leave-out b_1", "a"), ("ship", "a")]
    assert (report["shipped"], report["ranking"], report["retry_order"]) == ("a", ["a", "b"], ["a", "b"])
    cases = {(c["clip"], c["arrow"]): c for c in report["cases"]}
    # the window-cut clip b_1 is judged too: its 4 arrows are in a round (H127), so 6 arrows and not 2
    assert sorted(cases) == [("a_1", 1), ("a_1", 3), ("b_1", 0), ("b_1", 1), ("b_1", 2), ("b_1", 3)]
    assert cases[("b_1", 3)]["round"] == "leave-out b_1" and cases[("b_1", 3)]["expected"] == "UP"
    assert cases[("b_1", 3)]["reads"]["runtime"]["a"] == {"answer": None, "failure": "a: no answer", "frames": 3}
    assert cases[("a_1", 1)]["reads"]["video"]["b"]["answer"] == "DOWN" and cases[("a_1", 1)]["round"] == "leave-out a_1"
    assert (report["check"]["correct"], report["check"]["total"], report["check"]["warn"]) == (4, 6, True)
    looks = _looks(data)
    assert [(look["round"], look["method"], look["tune_clip_ids"], look["score_clip_ids"]) for look in looks] == [
        ("leave-out a_1", "b", ["b_1"], ["a_1"]), ("leave-out b_1", "a", ["a_1"], ["b_1"]), ("ship", "a", ["a_1", "b_1"], [])]
    assert [(look["correct_runtime"], look["total_runtime"]) for look in looks] == [(1, 2), (3, 4), (0, 0)]
    assert len({look["utc"] for look in looks}) == 1 and looks[0]["batches"] == ["20261118T120000Z"]
    assert all(len(look["code_sha256"]) == 64 for look in looks)
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    p = 4 / 6
    for text in ("WARNING", "2 of 6", eval_spin.AGAINST_HONG, "optimistic", "H126", "judge runs logged: 1", "a, b",
                 "leave-out a_1: chose b", "6 spinning arrow(s) on 2 rune(s)", "p = 4/6",
                 "fresh panel", "each rests on the 6 out-of-fold arrows",
                 f"2 spinning arrows: first try p^2 = {p ** 2:.1%}, within 4 tries {1 - (1 - p ** 2) ** 4:.1%}",
                 f"4 spinning arrows: first try p^4 = {p ** 4:.1%}, within 4 tries {1 - (1 - p ** 4) ** 4:.1%}"):
        assert text in summary, text
    assert "report: " + str(out / "report.json") in capsys.readouterr().out


def test_a_judge_run_sets_no_constant_and_the_summary_prints_step_fs_two_values_from_shipped_constants(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Plan C11 test 4 through the command: the constants of spinning.py are the same after `judge`, and summary.txt's
    method and retry order come from the one step F path (`judging.shipped_constants`), not from a second copy."""
    before = _spinning_constants()
    data = _layout(tmp_path)
    code, out = _judge(tmp_path, data, _answers_csv(tmp_path, *_GOOD_ROWS))
    assert code == 0 and _spinning_constants() == before == (spinning.METHOD_NAME, True, "")
    monkeypatch.setattr(judging, "shipped_constants",
                        lambda found: ShippedConstants(method_name="zz_method", retry_order=("zz_method", "yy_method")))
    code, out = _judge(tmp_path, data, _answers_csv(tmp_path, *_GOOD_ROWS), out_name="out2")
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    assert code == 0 and _spinning_constants() == before
    assert "METHOD_NAME; this run sets no constant): zz_method" in summary
    assert "RETRY_ORDER): zz_method, yy_method" in summary


def test_the_summary_prints_the_95_percent_wilson_interval_with_its_count_for_information_only(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """Plan C11 step F: "Print the Wilson interval with the count for information" (Ruling [local]: 95%). The scripted
    run has 4 of 6 out-of-fold arrows right; the figures are scipy's (`binomtest(4, 6).proportion_ci(method="wilson")`)."""
    before = _spinning_constants()
    data = _layout(tmp_path)
    code, out = _judge(tmp_path, data, _answers_csv(tmp_path, *_GOOD_ROWS))
    summary = (out / "summary.txt").read_text(encoding="utf-8")
    interval = stats.binomtest(4, 6).proportion_ci(confidence_level=0.95, method="wilson")
    line = (f"95% Wilson interval for p: {interval.low:.1%} to {interval.high:.1%} (4 of 6 out-of-fold arrows), for "
            f"information; it does not clear ACCURACY_UNVERIFIED")
    assert code == 0 and line in summary and "30.0% to 90.3%" in line  # the literal pins the oracle's own digits
    assert line in capsys.readouterr().out  # printed as well as written
    assert _spinning_constants() == before  # an interval is only a figure: the flag is not touched


def test_the_summary_says_no_interval_is_available_when_no_out_of_fold_arrow_was_scored(tmp_path: Path) -> None:
    _, answers = _spy_answers()
    candidates = [Scripted("s1", _S1_ANSWERS), Scripted("s2", _S2_ANSWERS)]
    found = judge(candidates, _JUDGED_CASES, answers).unwrap()
    empty = replace(found, check=replace(found.check, correct=0, total=0, runes_right=0, runes=0))
    summary = eval_spin.summarise_judge(empty, answers, tmp_path, tmp_path / "answers.csv", candidates, 60.0, True, 1)
    assert "95% Wilson interval for p: not available: no out-of-fold arrow was scored" in summary
    assert "for information; it does not clear ACCURACY_UNVERIFIED" in summary


def test_every_log_line_records_the_batches_of_the_clips_in_its_round_the_ship_line_too(tmp_path: Path) -> None:
    """Piece B review, m2: a_1 is in one batch and b_1 in another; every round holds both clips (one tunes, one is
    scored; the ship round tunes on both), so each line lists both batches, sorted, each once."""
    first, second = "20261117T090000Z", "20261118T120000Z"
    data = _layout(tmp_path, batches=(second, first))  # not in sorted order: the line must sort them
    assert _judge(tmp_path, data, _answers_csv(tmp_path, *_GOOD_ROWS))[0] == 0
    looks = _looks(data)
    assert [look["round"] for look in looks] == ["leave-out a_1", "leave-out b_1", "ship"]
    assert [look["batches"] for look in looks] == [[first, second]] * 3


def test_every_round_line_of_one_run_shares_one_time_stamp_and_the_summary_counts_the_runs(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    ticks = [0]

    class Clock(datetime):  # every call to now() is a different second
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> "Clock":
            ticks[0] += 1
            return cls(2026, 11, 18, 12, 0, ticks[0], tzinfo=tz)

    monkeypatch.setattr(eval_spin, "datetime", Clock)
    data = _layout(tmp_path)
    answers = _answers_csv(tmp_path, *_GOOD_ROWS)
    assert _judge(tmp_path, data, answers)[0] == 0
    first = _looks(data)
    assert len(first) == 3 and len({look["utc"] for look in first}) == 1
    code, out = _judge(tmp_path, data, answers, out_name="out2")
    assert code == 0 and len({look["utc"] for look in _looks(data)}) == 2  # two runs, two stamps, six lines
    assert "judge runs logged: 2" in (out / "summary.txt").read_text(encoding="utf-8")


def test_the_run_count_is_the_earlier_runs_in_the_log_plus_this_one_and_a_broken_log_is_refused(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    data = _layout(tmp_path)
    truth = data / "spin_truth"
    for stamp in ("2026-11-17T09:00:00Z", "2026-11-17T09:00:00Z", "2026-11-17T10:00:00Z"):  # two earlier runs
        assert is_successful(append_look(truth, look_record(
            round_name="r", method="a", code_sha256="0" * 64, batches=[], tune_clip_ids=[], score_clip_ids=[],
            tally=_TALLY, utc=stamp)))
    answers = _answers_csv(tmp_path, *_GOOD_ROWS)
    code, out = _judge(tmp_path, data, answers)
    assert code == 0 and "judge runs logged: 3" in (out / "summary.txt").read_text(encoding="utf-8")
    assert len(_looks(data)) == 6
    (truth / "looks.jsonl").write_text("not json" + chr(10), encoding="utf-8")
    capsys.readouterr()
    code, again = _judge(tmp_path, data, answers, out_name="out3")
    err = capsys.readouterr().err
    assert code == 2 and "looks.jsonl" in err and "Traceback" not in err and not again.exists()
    assert LOOKS_FIX in err  # C208-C11P2B-D1 = A2: the message says how to fix it
    assert (truth / "looks.jsonl").read_text(encoding="utf-8") == "not json" + chr(10)  # nothing appended


def test_judge_refuses_an_answers_row_with_no_clip_before_scoring_or_writing_and_says_what_check_answers_says(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """C208-JUDGE-UNM-D1 = C: exit 2, check-answers' message (both fixes in it), nothing scored or written."""
    data = _layout(tmp_path)
    answers = _answers_csv(tmp_path, *_GOOD_ROWS, "c_1.mp4,0:00,U U U U")  # line 4: a rune that was never ingested
    scorer = _Counting()
    code, out = _judge(tmp_path, data, answers, candidates=(scorer, _B))
    err = capsys.readouterr().err
    assert scorer.calls == 0  # refused before scoring: no candidate read a single series (piece B review, m1)
    assert code == 2 and "line 4," in err and "Traceback" not in err
    assert "if this rune is new, run spin_truth ingest --add first" in err
    assert "to leave this row out, start it with #" in err
    assert not out.exists() and not (data / "spin_truth" / "looks.jsonl").exists() and not (data / "eval_spin").exists()
    assert spin_truth.run(["check-answers", "--answers", str(answers), "--truth", str(data / "spin_truth")],
                          repo_root=tmp_path) == 2
    assert capsys.readouterr().err == err  # the same text, word for word


@pytest.mark.parametrize("rows", [(), ("# a_1.mp4,0:00,U U L U", "# b_1.mp4,0:00,U U U U")],
                         ids=["header only", "every row starts with #"])
def test_judge_refuses_an_answers_file_where_no_spinning_arrow_has_an_answer_row(
        rows: tuple[str, ...], tmp_path: Path, capsys: pytest.CaptureFixture[str],
        monkeypatch: pytest.MonkeyPatch) -> None:
    """C208-C11P2B-D1 = B2: exit 2 before scoring or writing, naming answers.csv and how to fill it."""
    def judge_must_not_run(*args: object, **kwargs: object) -> None:
        # `score` skips an arrow with no answer before it calls any candidate, so a candidate's call count cannot see
        # whether the refusal came before `judge`; the call to `judge` itself can (C209-C11P2C-R m1)
        pytest.fail("judge ran: the refusal must come before it")

    monkeypatch.setattr(eval_spin, "judge", judge_must_not_run)
    data = _layout(tmp_path)
    answers = _answers_csv(tmp_path, *rows)
    code, out = _judge(tmp_path, data, answers)
    captured = capsys.readouterr()
    err = captured.err
    assert code == 2 and "Traceback" not in err and captured.out == ""
    assert str(answers) in err and "no spinning arrow has an answer row" in err
    assert "6 spinning arrow(s) on 2 clip(s)" in err  # what judge would have scored
    for how_to_fill in ("video,time,directions", "one row for each rune", "starts with # is ignored", "check-answers"):
        assert how_to_fill in err, how_to_fill
    assert "C10" not in err  # not the no-arrow warning's remedy line, which sends the reader to C10 and C10b
    assert not out.exists() and not (data / "spin_truth" / "looks.jsonl").exists() and not (data / "eval_spin").exists()


def test_judge_still_runs_when_only_some_runes_have_an_answer_row(tmp_path: Path) -> None:
    """The refusal is for a file with no usable row at all; plan C11 says unanswered runes are not an error."""
    data = _layout(tmp_path)
    code, out = _judge(tmp_path, data, _answers_csv(tmp_path, "a_1.mp4,0:00,U U L U"))  # b_1 unanswered
    assert code == 0 and (out / "summary.txt").is_file()


def test_judge_refuses_missing_data_spin_truth_answers_and_an_existing_out_naming_the_path(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    answers = _answers_csv(tmp_path, *_GOOD_ROWS)
    missing = tmp_path / "nowhere"
    assert _judge(tmp_path, missing, answers)[0] == 2
    assert str(missing) in capsys.readouterr().err
    no_truth = tmp_path / "no_truth"
    no_truth.mkdir()
    assert _judge(tmp_path, no_truth, answers)[0] == 2
    assert str(no_truth / "spin_truth") in capsys.readouterr().err
    data = _layout(tmp_path)
    taken = tmp_path / "taken"
    taken.mkdir()
    assert _judge(tmp_path, data, answers, out_name="taken")[0] == 2
    err = capsys.readouterr().err
    assert str(taken) in err and "already exists" in err and list(taken.iterdir()) == []
    gone = tmp_path / "no_such_answers.csv"
    code, out = _judge(tmp_path, data, gone)
    err = capsys.readouterr().err
    assert code == 2 and str(gone) in err and "Traceback" not in err and not out.exists()
    assert not (data / "spin_truth" / "looks.jsonl").exists()
    with pytest.raises(SystemExit) as exit_info:  # --answers is required
        run(["judge", "--data", str(data)], repo_root=tmp_path, candidates=[_A])
    assert exit_info.value.code == 2
