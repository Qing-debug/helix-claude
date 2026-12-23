"""Boundary case for src.rune_solver.harness.eval_outcome (the reviewer's probe of RUNE233-U21R, added by RUNE234-U21M; since
B5a U7a on `judge_look`): the look's last picture, `look_limit_s` after its first, still decides, and the replay must agree
with the live judging. It reuses the rig and helpers of `test_eval_outcome.py`."""
from test_eval_outcome import SOLVED_5, UNDECIDED, _collect, _evaluate


def test_u21_the_5th_absent_look_is_the_last_look_within_the_limit(tmp_path):
    root = tmp_path / "cases"  # a picture every 0.4 s: the 5th without the icon comes 4.0 s after the first one, or 4.4 s
    live = _collect(root, {"at_4.0_s": ("N" * 6 + "AAAAA", "solved"), "at_4.4_s": ("N" * 7 + "AAAAA", "solved")})
    reads = [("solved", SOLVED_5), ("unknown", UNDECIDED)]
    assert [(judged.outcome.value, judged.detail) for judged in live.values()] == reads
    assert [(row.read, row.detail) for row in _evaluate(root).rows] == reads
