"""Tests for src.rune_solver.harness.eval_outcome (plan task C17 part c, build unit U21, tests 15-17; its new form is B5a
U7a's): saved outcome cases judged again.

The examples are synthetic: `_live` makes a judging's pictures from a script (test_solve_outcome.py's real `RuneLocator` on
a synthetic icon pasted on seeded-noise minimaps, one every 0.4 s) and judges them with `judge_look`, told by the script
where the icon is; `_collect` saves that with `save_outcome_case`, and `evaluate` then finds the icon by itself and must
come to the same outcome and words. A case of the trip's own judging is replayed in test_trip_judge.py. Everything is
written under `tmp_path`.
"""

import json
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from test_solve_outcome import LOCATOR, PARAMS, RUNE_POS, RUNE_TL, _minimap

from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.harness import eval_outcome
from src.rune_solver.harness.eval_outcome import evaluate, main
from src.rune_solver.rune_params import OUTCOME_READ_FIELDS
from src.rune_solver.saved_frames import load_outcome_cases, save_outcome_case
from src.rune_solver.solve import Judged, Look, judge_look

REPO = Path(__file__).resolve().parents[2]
DEFAULT_READ = {name: getattr(PARAMS, name) for name in OUTCOME_READ_FIELDS}  # the settings a default case holds
S = 1_000_000_000
T_KEYS = 10 * S
STEP_NS = 400_000_000  # between two pictures
PANEL = (400, 300, 600, 400)
DOTS = {"N": (RUNE_POS[0] + 3, RUNE_POS[1]), "0": None}  # her dot too near the rune, or not found; else clear of it
CLEAR = (RUNE_POS[0] - 14, RUNE_POS[1])
SOLVED_5 = "rune absent on 5 pictures in 1.6 s"
SHOWN = "rune still shown"
UNDECIDED = "no clear look at the rune"

# The six examples of test 15, in the layout C18 writes (a trip folder, one case per attempt) and flat: name -> (the look's
# pictures; the label). A letter is one picture: `H` the rune's icon on it, any other none; for `N` and `0` see `DOTS`.
SCRIPTS = {
    "t1/rune001_attempt001/outcome": ("AAAAA", "solved"),
    "t1/rune001_attempt002/outcome": ("NAAAAA", "solved"),
    "t2/rune002_attempt001/outcome": ("AA0AAAAA", "solved"),  # the time starts again after the picture with no dot
    "t2/rune002_attempt002/outcome": ("H", "failed"),
    "t3/rune003_attempt001/outcome": ("AAAAH", "failed"),
    "flat_case": ("N0H", "failed"),
}


def _live(kinds: str, params=PARAMS, shift: int = 0) -> Judged:
    """The judging of `kinds`: two pictures of the window with the icon, then one per letter. `shift` moves the icon."""
    at = (RUNE_TL[0] + shift, RUNE_TL[1])
    pictures = tuple((_minimap(k, at if kind == "H" else None), T_KEYS + k * STEP_NS) for k, kind in enumerate("HH" + kinds))
    dots = tuple(DOTS.get(kind, CLEAR) for kind in kinds)
    looks = [Look(t_ns, dot, kind == "H" and shift <= params.outcome_spot_px)
             for (_, t_ns), dot, kind in zip(pictures[2:], dots, kinds, strict=True)]
    outcome, detail = judge_look(looks, RUNE_POS, params)
    return Judged(outcome, detail, pictures, 2, dots, None)


def _save_one(root: Path, name: str, judged: Judged, label: str | None, params=PARAMS) -> Judged:
    saved = save_outcome_case(root / name, RUNE_POS, PANEL, T_KEYS, 8 * S, 9 * S, judged, params)
    assert is_successful(saved), saved
    _label(root / name, label)
    return judged


def _label(folder: Path, label: str | None) -> None:
    (folder / "expected.txt").unlink(missing_ok=True)
    if label is not None:
        (folder / "expected.txt").write_text(label + "\n", encoding="utf-8")


def _collect(root: Path, scripts=SCRIPTS):
    """Judge each script and save the case under `root`; returns {name: the live `Judged`}."""
    return {name: _save_one(root, name, _live(kinds), label) for name, (kinds, label) in scripts.items()}


def _evaluate(root: Path):
    loaded = load_outcome_cases(root)
    assert is_successful(loaded), loaded
    return evaluate(loaded.unwrap(), LOCATOR)


def test_15_collected_examples_replay_to_the_same_read_and_the_labels_match(tmp_path):
    live = _collect(tmp_path / "cases")
    assert {name: read.outcome.value for name, read in live.items()} == {name: label for name, (_, label) in SCRIPTS.items()}
    report = _evaluate(tmp_path / "cases")
    assert (report.correct, report.wrong, report.unlabelled) == (6, 0, 0)
    assert [row.name for row in report.rows] == sorted(SCRIPTS, key=lambda name: name.split("/"))
    for row in report.rows:  # the replay is the live read again: the same outcome and the same words
        assert (row.read, row.detail) == (live[row.name].outcome.value, live[row.name].detail)
        assert (row.read_as, row.saved_detail) == (live[row.name].outcome.value, live[row.name].detail)
        assert row.correct is True and row.expected == row.read


def test_15_one_mislabelled_case_is_wrong_and_named_one_unlabelled_is_counted_apart(tmp_path):
    root = tmp_path / "cases"
    _collect(root)
    _label(root / "t1/rune001_attempt001/outcome", "failed")  # it was solved
    report = _evaluate(root)
    assert (report.correct, report.wrong, report.unlabelled) == (5, 1, 0)
    assert [row.name for row in report.rows if row.correct is False] == ["t1/rune001_attempt001/outcome"]
    wrong = next(row for row in report.rows if row.correct is False)
    assert (wrong.expected, wrong.read, wrong.detail) == ("failed", "solved", SOLVED_5)

    _label(root / "t1/rune001_attempt001/outcome", "solved")
    _label(root / "flat_case", None)  # a case nobody labelled: not scored, not replayed
    report = _evaluate(root)
    assert (report.correct, report.wrong, report.unlabelled) == (5, 0, 1)
    unlabelled = next(row for row in report.rows if row.name == "flat_case")
    assert (unlabelled.expected, unlabelled.read, unlabelled.correct) == (None, None, None)
    assert unlabelled.read_as == "failed"  # what it read when it was saved is still shown


def test_u21_unknown_is_wrong_for_both_labels_with_a_look_or_without(tmp_path):
    root = tmp_path / "cases"
    window = _live("").minimaps
    stopped = Judged(AttemptOutcome.STOPPED, "stopped in the outcome window", window, len(window))
    for label in ("solved", "failed"):
        assert _save_one(root, f"undecided_{label}", _live("AANNA"), label).detail == UNDECIDED
        _save_one(root, f"no_look_{label}", stopped, label)
    report = _evaluate(root)
    assert (report.correct, report.wrong) == (0, 4)
    assert {(row.read, row.detail) for row in report.rows} == {("unknown", UNDECIDED)}
    assert {row.read_as for row in report.rows} == {"unknown", "stopped"}


class _Counting:
    """The locator, failing on the calls in `fail_on` (counting from 1)."""

    def __init__(self, fail_on=()) -> None:
        self.calls, self._fail_on = 0, fail_on

    def locate_all(self, minimap_rgb):
        self.calls += 1
        return Failure("bad frame: test") if self.calls in self._fail_on else LOCATOR.locate_all(minimap_rgb)


def test_u21_only_labelled_cases_are_replayed_and_only_their_looks(tmp_path):
    root = tmp_path / "cases"
    _collect(root)
    _label(root / "flat_case", None)
    counting = _Counting()
    evaluate(load_outcome_cases(root).unwrap(), counting)  # pyright: ignore[reportArgumentType]
    assert counting.calls == 5 + 6 + 8 + 1 + 5  # not "flat_case"'s three, and no picture of the window


def test_a_picture_the_locator_cannot_match_is_no_look(tmp_path):
    root = tmp_path / "cases"  # as in the trip's own look
    _save_one(root, "one", _live("AAAAAA"), "solved")
    row, = evaluate(load_outcome_cases(root).unwrap(), _Counting({3})).rows  # pyright: ignore[reportArgumentType]
    assert (row.read, row.detail) == ("solved", "rune absent on 5 pictures in 2.0 s")


# ---- test 16: main ------------------------------------------------------------------------------------------------------

@pytest.fixture
def models(monkeypatch):
    """The rune icon `main` loads, replaced by the synthetic one."""
    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(lambda cls: Success(LOCATOR)))


def _run(capsys, *argv):
    code = main([str(a) for a in argv])
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def test_16_every_labelled_case_correct_exits_0_and_a_wrong_one_exits_1(tmp_path, capsys, models):
    root = tmp_path / "cases"
    _collect(root)
    code, out, err = _run(capsys, "--cases", root)
    assert (code, err) == (0, "")
    lines = out.splitlines()
    assert len(lines) == 7 and all(line.startswith("ok ") for line in lines[:6])
    assert lines[-1] == "6 labelled: 6 correct, 0 wrong; 0 not labelled (not scored)"
    assert any(line.startswith("ok ") and line.endswith("t1/rune001_attempt001/outcome: expected solved, read solved "
                                                        f"({SOLVED_5})") for line in lines)
    assert [line.split()[1].rstrip(":") for line in lines[:6]] == sorted(SCRIPTS, key=lambda name: name.split("/"))

    _label(root / "t2/rune002_attempt002/outcome", "solved")  # it was failed
    code, out, err = _run(capsys, "--cases", root)
    assert (code, err) == (1, "")
    wrong = [line for line in out.splitlines() if line.startswith("WRONG")]
    assert len(wrong) == 1
    assert ("t2/rune002_attempt002/outcome: expected solved, read failed (rune still shown); "
            "saved as failed (rune still shown)") in wrong[0]
    assert out.splitlines()[-1] == "6 labelled: 5 correct, 1 wrong; 0 not labelled (not scored)"
    _label(root / "flat_case", None)
    _label(root / "t2/rune002_attempt002/outcome", "failed")
    code, out, _ = _run(capsys, "--cases", root)
    assert code == 0
    assert out.splitlines()[-1] == "5 labelled: 5 correct, 0 wrong; 1 not labelled (not scored)"
    assert next(line for line in out.splitlines() if "flat_case" in line).startswith("not labelled ")


@pytest.mark.parametrize("break_it, named", [
    ("missing_folder", "nowhere"),
    ("bad_case_json", "case.json"),
    ("no_labelled_case", "cases"),
    ("label_but_no_case_json", "label_only"),
    ("bad_expected", "expected.txt"),
])
def test_16_a_missing_folder_a_bad_case_or_no_labelled_case_exits_2_naming_the_path_with_no_traceback(
        tmp_path, capsys, models, break_it, named):
    root = tmp_path / "cases"
    _collect(root, {"one": ("AAAAA", "solved"), "two": ("H", "failed")})
    if break_it == "missing_folder":
        root = tmp_path / "nowhere"
    elif break_it == "bad_case_json":
        (root / "two" / "case.json").write_text("{}", encoding="utf-8")
    elif break_it == "no_labelled_case":
        _label(root / "one", None)
        _label(root / "two", None)
    elif break_it == "label_but_no_case_json":  # the D1 = B refusal: a label put in a folder that is not a case
        (root / "label_only").mkdir()
        (root / "label_only" / "expected.txt").write_text("failed\n", encoding="utf-8")
    else:
        (root / "two" / "expected.txt").write_text("maybe\n", encoding="utf-8")
    code, out, err = _run(capsys, "--cases", root)
    assert code == 2 and out == ""
    assert named in err and "Traceback" not in err
    if break_it == "no_labelled_case":
        assert str(root) in err and "2 outcome case(s) found" in err
    if break_it == "label_but_no_case_json":
        assert "labelled, but not a whole outcome case" in err and str(root / "label_only") in err


def test_16_a_cases_folder_with_no_case_at_all_exits_2(tmp_path, capsys, models):
    (tmp_path / "empty").mkdir()
    code, out, err = _run(capsys, "--cases", tmp_path / "empty")
    assert (code, out) == (2, "")
    assert str(tmp_path / "empty") in err and "0 outcome case(s) found" in err


def test_u21_an_icon_that_does_not_load_exits_2_and_is_not_loaded_when_no_case_is_labelled(tmp_path, capsys, monkeypatch):
    root = tmp_path / "cases"
    _collect(root, {"one": ("AAAAA", "solved")})
    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(lambda cls: Failure("no icon: test")))
    assert _run(capsys, "--cases", root) == (2, "", "cannot load the rune icon locator: no icon: test\n")

    def boom(cls):  # no labelled case: exit 2 before the icon is touched
        raise AssertionError("the icon was loaded")

    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(boom))
    _label(root / "one", None)
    assert _run(capsys, "--cases", root)[0] == 2


def test_u21_the_report_is_written_as_json_with_parent_folders_made(tmp_path, capsys, models):
    root = tmp_path / "cases"
    names = ["a_solved", "b_solved", "c_solved", "d_unlabelled"]
    _collect(root, {"a_solved": ("AAAAA", "solved"), "b_solved": ("NAAAAA", "failed"), "c_solved": ("AA0AAAAA", "solved"),
                    "d_unlabelled": ("NAAAAA", None)})  # b is wrong: it was solved
    report = tmp_path / "signoff" / "deeper" / "eval_outcome_test.json"
    code, out, err = _run(capsys, "--cases", root, "--report", report)
    assert (code, err) == (1, "")
    assert out.splitlines()[-1] == f"report: {report}"
    data = json.loads(report.read_text(encoding="utf-8"))
    assert (data["cases"], data["labelled"], data["correct"], data["wrong"], data["unlabelled"], data["pass"]) == (
        str(root), 3, 2, 1, 1, False)
    assert "params" not in data  # no one set for the whole report: each result holds its own case's settings
    assert [row["read_params"] for row in data["results"]] == [DEFAULT_READ] * 4  # these four were saved on the defaults
    results = {row["name"]: row for row in data["results"]}
    assert list(results) == [row["name"] for row in data["results"]] == names
    assert results["b_solved"] == {
        "name": "b_solved", "expected": "failed", "read": "solved", "detail": SOLVED_5,
        "correct": False, "read_as": "solved", "saved_detail": SOLVED_5, "read_params": DEFAULT_READ}
    assert results["a_solved"]["correct"] is True and results["a_solved"]["expected"] == "solved"
    assert results["d_unlabelled"]["expected"] is None and results["d_unlabelled"]["read"] is None
    assert results["d_unlabelled"]["correct"] is None and results["d_unlabelled"]["read_as"] == "solved"

    _label(root / "b_solved", "solved")
    passing = tmp_path / "passing.json"
    assert _run(capsys, "--cases", root, "--report", passing)[0] == 0
    passed = json.loads(passing.read_text(encoding="utf-8"))
    assert passed["pass"] is True and (passed["labelled"], passed["correct"], passed["wrong"]) == (3, 3, 0)


def test_u21_a_report_that_exists_or_cannot_be_written_exits_2_and_no_report_means_no_file(tmp_path, capsys, models):
    root = tmp_path / "cases"
    _collect(root, {"one": ("AAAAA", "solved")})
    existing = tmp_path / "report.json"
    existing.write_text("keep me", encoding="utf-8")
    code, out, err = _run(capsys, "--cases", root, "--report", existing)
    assert (code, out) == (2, "")
    assert str(existing) in err and "already exists" in err
    assert existing.read_text(encoding="utf-8") == "keep me"

    a_file = tmp_path / "plain.txt"
    a_file.write_text("x", encoding="utf-8")
    code, out, err = _run(capsys, "--cases", root, "--report", a_file / "report.json")  # its parent is a file
    assert code == 2
    assert out.splitlines()[-1].startswith("1 labelled: 1 correct")  # the lines were printed before the write failed
    assert str(a_file / "report.json") in err and "Traceback" not in err

    before = sorted(p.name for p in tmp_path.iterdir())
    assert _run(capsys, "--cases", root)[0] == 0
    assert sorted(p.name for p in tmp_path.iterdir()) == before  # nothing written without --report


def test_u21_a_report_file_that_appears_during_the_replay_is_kept_and_the_run_exits_2(
        tmp_path, capsys, models, monkeypatch):
    root = tmp_path / "cases"
    _collect(root, {"one": ("AAAAA", "solved")})
    report = tmp_path / "report.json"
    replay = eval_outcome.evaluate

    def replay_then_a_file_appears(*args):  # after the up-front check, before the write: two runs given the same name
        result = replay(*args)
        report.write_text("keep me", encoding="utf-8")
        return result

    monkeypatch.setattr(eval_outcome, "evaluate", replay_then_a_file_appears)
    code, out, err = _run(capsys, "--cases", root, "--report", report)
    assert code == 2
    assert out.splitlines()[-1].startswith("1 labelled: 1 correct")  # the lines were printed before the write failed
    assert str(report) in err and "cannot write the report" in err and "Traceback" not in err
    assert report.read_text(encoding="utf-8") == "keep me"


def test_u21_relative_paths_are_taken_from_the_repo_root_and_a_missing_cases_argument_exits_2(
        tmp_path, capsys, models, monkeypatch):
    _collect(tmp_path / "data" / "cases", {"one": ("AAAAA", "solved")})
    monkeypatch.setattr(eval_outcome, "_REPO_ROOT", tmp_path)
    monkeypatch.chdir(REPO)  # not the repo root of the tool: the cwd must not matter
    code, out, _ = _run(capsys, "--cases", "data/cases", "--report", "out/r.json")
    assert code == 0 and out.splitlines()[-1] == f"report: {tmp_path / 'out' / 'r.json'}"
    assert (tmp_path / "out" / "r.json").is_file()

    assert main([]) == 2  # argparse's own usage error, as the other harness tools
    assert "--cases" in capsys.readouterr().err
    assert main(["--help"]) == 0


# ---- M1254B: each case is replayed with the settings its trip recorded (ADJ254-M1-D1 = A1) -----------------------------

def _with_defaults(root: Path):
    """What the cases read with the default settings in place of their own."""
    return evaluate([replace(case, read_params=dict(DEFAULT_READ)) for case in load_outcome_cases(root).unwrap()], LOCATOR)


OWN = [  # (the settings that differ from the defaults, the look, the icon's shift, the outcome with them, and with the defaults)
    pytest.param({"gone_frames": 3, "clear_look_s": 0.7}, "AAA", 0, ("solved", "rune absent on 3 pictures in 0.8 s"),
                 ("unknown", UNDECIDED), id="fewer_and_shorter"),
    pytest.param({"gone_frames": 8}, "AAAAAA", 0, ("unknown", UNDECIDED), ("solved", SOLVED_5), id="more_pictures"),
    pytest.param({"clear_look_s": 2.5}, "AAAAAA", 0, ("unknown", UNDECIDED), ("solved", SOLVED_5), id="longer"),
    pytest.param({"clear_px": 15}, "AAAAA", 0, ("unknown", UNDECIDED), ("solved", SOLVED_5), id="clear_farther_away"),
    pytest.param({"look_limit_s": 1.0}, "AAAAA", 0, ("unknown", UNDECIDED), ("solved", SOLVED_5), id="shorter_limit"),
    pytest.param({"outcome_spot_px": 5}, "AAAAH", 5, ("failed", SHOWN), ("solved", SOLVED_5), id="a_wider_spot"),
]


@pytest.mark.parametrize("own, kinds, shift, read, with_defaults", OWN)
def test_m1254b_a_case_is_judged_with_the_settings_its_trip_had(tmp_path, own, kinds, shift, read, with_defaults):
    params = replace(PARAMS, reach_px=9, **own)  # reach_px is not recorded: the replay does not need it
    live = _save_one(tmp_path, "one", _live(kinds, params, shift), "solved", params)
    assert (live.outcome.value, live.detail) == read
    row, = _evaluate(tmp_path).rows
    assert (row.read, row.detail) == read and row.read_params == DEFAULT_READ | own
    row, = _with_defaults(tmp_path).rows
    assert (row.read, row.detail) == with_defaults


def test_m1254b_the_cases_of_one_folder_are_each_replayed_with_their_own_settings_and_the_report_says_which(
        tmp_path, capsys, models):
    root = tmp_path / "cases"
    quick, slow = replace(PARAMS, gone_frames=3, clear_look_s=0.7), replace(PARAMS, gone_frames=8)
    _save_one(root, "quick", _live("AAA", quick), "solved", quick)
    _save_one(root, "usual", _live("AAAAA"), "solved")
    _save_one(root, "slow", _live("AAAAAA", slow), "solved", slow)
    report = tmp_path / "report.json"
    code, out, err = _run(capsys, "--cases", root, "--report", report)
    assert (code, err) == (1, "")
    lines = out.splitlines()  # the cases come sorted by name: quick, slow, usual
    assert lines[0].startswith("ok ") and "quick: expected solved, read solved (rune absent on 3 pictures in 0.8 s)" in lines[0]
    assert lines[1].startswith("WRONG") and f"slow: expected solved, read unknown ({UNDECIDED})" in lines[1]
    assert lines[2].startswith("ok ") and f"usual: expected solved, read solved ({SOLVED_5})" in lines[2]
    assert lines[3] == "3 labelled: 2 correct, 1 wrong; 0 not labelled (not scored)"
    rows = {row["name"]: row for row in json.loads(report.read_text(encoding="utf-8"))["results"]}
    assert rows["quick"]["read_params"] == {**DEFAULT_READ, "gone_frames": 3, "clear_look_s": 0.7}
    assert rows["usual"]["read_params"] == DEFAULT_READ
    assert rows["slow"]["read_params"] == {**DEFAULT_READ, "gone_frames": 8}


@pytest.mark.parametrize("break_it, named", [
    ("no_read_params", "missing key 'read_params'"),
    ("a_field_missing", "'gone_frames'"),
    ("a_field_of_the_wrong_type", "'gone_frames'"),
    ("a_field_not_above_zero", "'outcome_window_s'"),
])
def test_m1254b_a_case_without_its_settings_or_with_bad_ones_exits_2_naming_the_file(
        tmp_path, capsys, models, break_it, named):
    root = tmp_path / "cases"
    _collect(root, {"one": ("AAAAA", "solved"), "two": ("H", "failed")})
    path = root / "two" / "case.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if break_it == "no_read_params":  # a case saved before cases recorded their settings
        del data["read_params"]
    elif break_it == "a_field_missing":
        del data["read_params"]["gone_frames"]
    elif break_it == "a_field_of_the_wrong_type":
        data["read_params"]["gone_frames"] = 5.0
    else:
        data["read_params"]["outcome_window_s"] = 0
    path.write_text(json.dumps(data), encoding="utf-8")
    code, out, err = _run(capsys, "--cases", root)
    assert code == 2 and out == ""
    assert str(path) in err and named in err and "Traceback" not in err
    if break_it == "no_read_params":  # says plainly what is missing and why
        assert ", ".join(OUTCOME_READ_FIELDS) in err
        assert "saved before cases recorded their settings" in err


# ---- test 17: imports ---------------------------------------------------------------------------------------------------

@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_17_importing_solve_saved_frames_and_eval_outcome_imports_no_model_capture_or_vision_module():
    code = ("import sys; import src.rune_solver.solve, src.rune_solver.saved_frames, "
            "src.rune_solver.harness.eval_outcome; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"
