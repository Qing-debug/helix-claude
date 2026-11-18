"""Tests for `harness/eval_spin` (plan task C11 steps 1-3, piece 1): scripted candidates and cases on tmp_path layouts.

No real data and no answers.csv of Hong's: `Answers` objects are built here, and `load_answers` is never called.
Decision H127: every spinning arrow of every clip is a trial, `solved` is information only, and a flagged clip is
still scored (the plan's "solved = y, non-quarantined" text in step 2 and test 1 is superseded).
"""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

import numpy as np
import pytest
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries
from src.rune_solver.harness.eval_spin import (
    Tally,
    append_look,
    choose_by_answers,
    choose_label_free,
    code_sha256,
    describe_tally,
    look_record,
    read_looks,
    score,
    stride,
    subsample,
)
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


def test_a_candidate_that_cannot_read_a_short_series_fails_the_arrow_and_it_stays_a_trial() -> None:
    cases = (_case("spinninng", 0, 10, frames=6), _case("spinninng", 1, 20, frames=6))
    answers = _answers({("spinninng", 0): UP, ("spinninng", 1): DOWN})
    solver = Scripted("needs8", {10: UP, 20: DOWN}, min_frames=8)
    tally = score(solver, cases, answers)
    assert (tally.total, tally.correct, tally.failures) == (2, 0, 2)  # counted wrong, not skipped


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
    assert "no clip" not in describe_tally(clean)


def test_tally_holds_what_the_run_log_line_needs() -> None:
    tally = Tally(correct=5, total=6, correct_runtime=4, total_runtime=6, failures=1, failures_runtime=2, unanswered=0,
                  unmatched_lines=())
    assert (tally.correct, tally.total, tally.correct_runtime, tally.total_runtime) == (5, 6, 4, 6)


# --- 2. choosing -------------------------------------------------------------------------------------------------

_TUNE = tuple(_case("t", i, 10 * (i + 1)) for i in range(4))
_TUNE_ANSWERS = _answers({("t", i): UP for i in range(4)})


def _by_answers(candidates: Sequence[Scripted]) -> str:
    chosen = choose_by_answers(candidates, _TUNE, _TUNE_ANSWERS)
    assert isinstance(chosen, Success)
    return chosen.unwrap().name


def test_choose_by_answers_ranks_runtime_accuracy_then_fewer_failures_then_order() -> None:
    two_right_clean = Scripted("a", {10: UP, 20: UP, 30: DOWN, 40: DOWN})  # 2/4, no Failure
    two_right_one_failure = Scripted("b", {10: UP, 20: UP, 30: DOWN, 40: None})  # 2/4, one Failure
    same_as_a = Scripted("c", {10: UP, 20: UP, 30: DOWN, 40: DOWN})
    three_right_one_failure = Scripted("d", {10: UP, 20: UP, 30: UP, 40: None})  # 3/4 beats fewer Failures
    assert _by_answers([two_right_one_failure, two_right_clean]) == "a"  # accuracy ties: fewer Failures
    assert _by_answers([same_as_a, two_right_clean]) == "c"  # still tied: the order given
    assert _by_answers([two_right_clean, same_as_a]) == "a"
    assert _by_answers([two_right_clean, three_right_one_failure]) == "d"


def test_choose_by_answers_ranks_on_the_runtime_rate_not_the_video_rate() -> None:
    cases = tuple(_case("t", i, 10 * (i + 1), fps=120.0) for i in range(2))
    answers = _answers({("t", 0): UP, ("t", 1): UP})
    video_only = Scripted("video_only", {10: UP, 20: UP}, min_frames=6)  # right on all 6 frames, Failure on 3
    runtime_ok = Scripted("runtime_ok", {10: UP, 20: DOWN}, min_frames=3)  # 1/2 at both rates
    chosen = choose_by_answers([video_only, runtime_ok], cases, answers, runtime_fps=60.0)
    assert isinstance(chosen, Success) and chosen.unwrap().name == "runtime_ok"


def test_choose_label_free_ranks_fewest_failures_then_mean_agreement_then_order() -> None:
    cases = tuple(_case("t", i, 10 * (i + 1)) for i in range(4))
    outlier = Scripted("x", {10: UP, 20: UP, 30: UP, 40: UP})
    pair_1 = Scripted("y", {10: UP, 20: UP, 30: UP, 40: DOWN})
    pair_2 = Scripted("z", {10: UP, 20: UP, 30: UP, 40: DOWN})
    fails = Scripted("v", {10: UP, 20: UP, 30: UP, 40: None})  # a Failure ranks before any agreement

    def pick(candidates: Sequence[Scripted]) -> str:
        chosen = choose_label_free(candidates, cases)
        assert isinstance(chosen, Success)
        return chosen.unwrap().name

    assert pick([outlier, pair_1, pair_2]) == "y"  # x agrees with y and z on 3 of 4, y with z on all 4
    assert pick([pair_2, pair_1, outlier]) == "z"  # y and z tie: the order given
    assert pick([fails, outlier, pair_1, pair_2]) == "y"  # v agrees with x on 3 of 4 but has one Failure


def test_choosing_among_no_candidates_is_a_failure() -> None:
    assert isinstance(choose_by_answers([], _TUNE, _TUNE_ANSWERS), Failure)
    assert isinstance(choose_label_free([], _TUNE), Failure)


# --- 5. subsampling ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("fps, rate, k", [(60.0, 60.0, 1), (20.0, 60.0, 1), (60.0, 20.0, 3), (60.0, 25.0, 2),
                                          (59.94, 60.0, 1), (10.0, 1000.0, 1)])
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
               unmatched_lines=())


def _look(round_name: str = "r1", rule: str = "A") -> dict[str, object]:
    return look_record(rule=rule, round_name=round_name, method="keypoints+reversal", code_sha256="ab" * 32,
                       batches=["b2", "b1", "b1"], tune_clip_ids=["t"], score_clip_ids=["s2", "s1"], tally=_TALLY,
                       utc="2026-11-18T10:00:00Z")


def test_a_look_line_has_the_planned_fields_in_the_planned_order() -> None:
    record = _look()
    assert list(record) == ["utc", "rule", "round", "method", "code_sha256", "batches", "tune_clip_ids",
                            "score_clip_ids", "correct", "total", "correct_runtime", "total_runtime"]
    assert record["round"] == "r1" and record["utc"] == "2026-11-18T10:00:00Z"
    assert record["batches"] == ["b1", "b2"]  # each batch once, sorted
    assert (record["tune_clip_ids"], record["score_clip_ids"]) == (["t"], ["s2", "s1"])  # as given
    assert (record["correct"], record["total"], record["correct_runtime"], record["total_runtime"]) == (5, 6, 4, 6)


def test_a_look_line_without_a_stamp_gets_the_current_utc_time() -> None:
    record = look_record(rule="A", round_name="r", method="m", code_sha256="x", batches=[], tune_clip_ids=[],
                         score_clip_ids=[], tally=_TALLY)
    utc = record["utc"]
    assert isinstance(utc, str) and len(utc) == 20 and utc.endswith("Z") and utc[10] == "T"


def test_looks_are_appended_one_json_line_each_and_read_back_in_order(tmp_path: Path) -> None:
    assert read_looks(tmp_path).unwrap() == ()  # no log yet: no looks
    first, second = _look("r1"), _look("r2", rule="B")
    assert append_look(tmp_path, first).unwrap() is None and append_look(tmp_path, second).unwrap() is None
    lines = (tmp_path / "looks.jsonl").read_text(encoding="utf-8").splitlines()
    assert [json.loads(line) for line in lines] == [first, second]
    assert read_looks(tmp_path).unwrap() == (first, second)


def test_a_bad_looks_log_is_a_failure_naming_the_file_and_line(tmp_path: Path) -> None:
    (tmp_path / "looks.jsonl").write_text(json.dumps(_look()) + "\nnot json\n", encoding="utf-8")
    failure = read_looks(tmp_path).failure()
    assert str(tmp_path / "looks.jsonl") in failure and "line 2" in failure
    (tmp_path / "looks.jsonl").write_text("[1, 2]\n", encoding="utf-8")
    assert "line 1" in read_looks(tmp_path).failure()  # a line that is not a JSON object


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
