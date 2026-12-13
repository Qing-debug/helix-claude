"""Boundary case for src.rune_solver.harness.eval_outcome (the reviewer's probe of RUNE233-U21R, added by RUNE234-U21M): the
window's last look decides the read, and the replay must agree with the live read. It reuses the rig and helpers of
`test_eval_outcome.py`; the replay's clock and sleep are otherwise pinned only by that file's clock unit test."""
from test_eval_outcome import _collect, _evaluate


def test_u21_the_5th_absent_look_is_the_last_look_of_the_window(tmp_path):
    root = tmp_path / "cases"
    live = _collect(root, {"edge": ("H" * 15 + "AAAAA" + "H", "solved")})  # frames 15-19 absent; frame 19 is the last look
    assert live["edge"].outcome.value == "solved", live["edge"]
    assert live["edge"].looks == 20
    row = _evaluate(root).rows[0]
    assert (row.read, row.detail) == ("solved", live["edge"].detail)
