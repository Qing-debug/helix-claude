"""Tests for src.rune_solver.harness.eval_outcome (plan task C17 part c, build unit U21, tests 15-17): the replay of
saved outcome cases through the real `read_outcome`.

The collected examples are synthetic, as the plan says for now: `_collect` runs the real `read_outcome` live on a scripted
run (test_solve_outcome.py's rig: a real `RuneLocator` on a synthetic icon pasted on seeded-noise minimaps, a new minimap
every 30 ms), saves it with `save_outcome_case`, and `evaluate` then replays the saved case. A case read live and replayed
must agree, so each test compares the replay's read and detail with the live ones. The `test_u21_*` tests are unit U21's
own (the replay's three stand-ins, the report and its lines, the refusals and the repo-root paths). Everything is written
under `tmp_path`; the models are replaced by fakes (the real locator on the synthetic icon, a scripted panel detector).
"""

import json
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from rune_fakes import FakePanelDetector
from test_solve_outcome import LOCATOR, PANEL, PARAMS, RUNE_POS, SENT, T_KEYS, _maps, _Rig

from src.rune_solver.harness import eval_outcome
from src.rune_solver.harness.eval_outcome import (
    ReplayClock,
    ReplayFrames,
    ReplayShared,
    evaluate,
    main,
)
from src.rune_solver.rune_params import OUTCOME_READ_FIELDS
from src.rune_solver.saved_frames import load_outcome_cases, save_outcome_case

REPO = Path(__file__).resolve().parents[2]
# A 0.6 s window (20 frames) instead of the default 3 s (100 frames): a rune that stays costs one locator call per frame,
# live and again in the replay, so most tests here use it; the live read and the replay use the same params. The
# default params are used by `test_u21_the_report_is_written_as_json_...` (solved cases only), the plan's own window.
SHORT = replace(PARAMS, outcome_window_s=0.6)
DEFAULT_READ = {name: getattr(PARAMS, name) for name in OUTCOME_READ_FIELDS}  # the four settings a default case holds

# The six examples of test 15, in the layout C18 writes (a trip folder, one case per attempt) and flat: name ->
# (minimap script as in test_solve_outcome._maps: H the rune here, A absent; what the panel check sees; the label).
# SOLVED needs 5 absent looks in a row; a rune still shown at the window's end with the panel gone is FAILED.
SCRIPTS = {
    "t1/rune001_attempt001/outcome": ("HHA", "solved"),
    "t1/rune001_attempt002/outcome": ("HA", "solved"),
    "t2/rune002_attempt001/outcome": ("HHHAA", "solved"),
    "t2/rune002_attempt002/outcome": ("H", "failed"),
    "t3/rune003_attempt001/outcome": ("HAAAAH", "failed"),  # 4 absent looks, then the rune again: the run restarts
    "flat_case": ("HHHH", "failed"),
}


def _label(folder: Path, label: str | None) -> None:
    (folder / "expected.txt").unlink(missing_ok=True)
    if label is not None:
        (folder / "expected.txt").write_text(label + "\n", encoding="utf-8")


def _collect(root: Path, scripts=SCRIPTS, params=SHORT):
    """Run `read_outcome` live on each script and save the case under `root`; returns {name: the live OutcomeRead}."""
    live = {}
    for name, (kinds, label) in scripts.items():
        read = _Rig(_maps(kinds)).run(params=params)
        saved = save_outcome_case(root / name, RUNE_POS, PANEL, T_KEYS, SENT.t_space_ns, SENT.t_panel_ns, read, params)
        assert is_successful(saved), saved
        _label(root / name, label)
        live[name] = read
    return live


def _evaluate(root: Path, detector=None):
    loaded = load_outcome_cases(root)
    assert is_successful(loaded), loaded
    return evaluate(loaded.unwrap(), LOCATOR, detector or FakePanelDetector([None]))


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
    assert (wrong.expected, wrong.read, wrong.detail) == ("failed", "solved", "rune absent on 5 frames")

    _label(root / "t1/rune001_attempt001/outcome", "solved")
    _label(root / "flat_case", None)  # a case nobody labelled: not scored, not replayed
    report = _evaluate(root)
    assert (report.correct, report.wrong, report.unlabelled) == (5, 0, 1)
    unlabelled = next(row for row in report.rows if row.name == "flat_case")
    assert (unlabelled.expected, unlabelled.read, unlabelled.correct) == (None, None, None)
    assert unlabelled.read_as == "failed"  # what it read when it was saved is still shown


def test_u21_unknown_is_wrong_for_both_labels_and_so_is_a_panel_still_shown_or_no_panel_frame(tmp_path):
    root = tmp_path / "cases"
    frozen = _Rig(_maps("H", n=1)).run(params=SHORT)  # one minimap frame all window: no new frame
    assert frozen.outcome.value == "unknown"
    for name, label in (("frozen_solved", "solved"), ("frozen_failed", "failed")):
        assert is_successful(save_outcome_case(root / name, RUNE_POS, PANEL, T_KEYS, 1, 2, frozen, SHORT))
        _label(root / name, label)
    report = _evaluate(root)
    assert (report.correct, report.wrong) == (0, 2)
    assert {(row.read, row.detail) for row in report.rows} == {("unknown", "no new minimap frame in 0.6 s")}

    shown = tmp_path / "shown"  # the rune stays and the panel detector still finds the panel: UNKNOWN again
    _collect(shown, {"c": ("H", "failed")})
    report = _evaluate(shown, FakePanelDetector([PANEL]))
    assert (report.correct, report.wrong) == (0, 1)
    assert (report.rows[0].read, report.rows[0].detail) == ("unknown", "panel still shown")
    moved = _evaluate(shown, FakePanelDetector([(0, 0, 50, 50)]))  # a box far from the saved panel box: gone
    assert (moved.correct, moved.wrong) == (1, 0)

    shutil.rmtree(shown / "c" / "panel")  # a case saved with no panel frame cannot be checked again
    report = _evaluate(shown)
    assert (report.correct, report.wrong) == (0, 1)
    assert (report.rows[0].read, report.rows[0].detail) == ("unknown", "panel check: no panel frame saved")


def test_u21_only_labelled_cases_are_replayed(tmp_path):
    root = tmp_path / "cases"
    _collect(root)
    _label(root / "flat_case", None)
    detector = FakePanelDetector([None])
    loaded = load_outcome_cases(root).unwrap()
    evaluate(loaded, LOCATOR, detector)
    assert detector.calls == 2  # the two labelled FAILED cases with the rune still shown; "flat_case" was not replayed


def test_u21_replay_clock_starts_at_the_keys_and_sleep_moves_it_on_without_waiting():
    clock = ReplayClock(10 * 1_000_000_000)
    assert clock.now_ns() == clock.now_ns() == 10_000_000_000  # reading does not move it
    clock.sleep(0.02)
    clock.sleep(0.02)
    assert clock.now_ns() == 10_040_000_000


def test_u21_replay_shared_gives_the_latest_saved_minimap_due_the_same_object_while_it_stays_latest():
    a, b, c = (np.full((3, 4, 3), v, np.uint8) for v in (1, 2, 3))
    clock = ReplayClock(1_000)
    shared = ReplayShared([(a, 1_100), (b, 1_200), (c, 1_400)], clock)
    assert shared.minimap_frame is None  # nothing due yet
    clock.now = 1_099
    assert shared.minimap_frame is None
    clock.now = 1_100  # a stamp equal to the clock is due
    assert shared.minimap_frame is a and shared.minimap_frame is a
    clock.now = 1_399  # b is the latest due; c is not yet
    assert shared.minimap_frame is b
    clock.now = 5_000  # a later poll skipping nothing saved: the latest only
    assert shared.minimap_frame is c
    assert shared.minimap_frame_lock.acquire(blocking=False)  # the lock `read_outcome` takes is a free, real lock
    shared.minimap_frame_lock.release()
    assert ReplayShared([], clock).minimap_frame is None


def test_u21_replay_frames_give_the_saved_panel_frame_or_a_failure_and_never_a_burst():
    panel = (np.zeros((6, 8, 3), np.uint8), 77)
    assert ReplayFrames(panel).full_frame() == Success(panel)
    assert ReplayFrames(None).full_frame() == Failure("no panel frame saved")
    assert not is_successful(ReplayFrames(panel).burst((0, 0, 4, 4), 1.0))


# ---- test 16: main ------------------------------------------------------------------------------------------------------

@pytest.fixture
def models(monkeypatch):
    """The two models `main` loads, replaced: the locator on the synthetic icon, a panel detector that finds no panel."""
    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(lambda cls: Success(LOCATOR)))
    monkeypatch.setattr(eval_outcome.PanelDetector, "load", classmethod(lambda cls: Success(FakePanelDetector([None]))))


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
                                                        "(rune absent on 5 frames)") for line in lines)
    assert [line.split()[1].rstrip(":") for line in lines[:6]] == sorted(SCRIPTS, key=lambda name: name.split("/"))

    _label(root / "t2/rune002_attempt002/outcome", "solved")  # it was failed
    code, out, err = _run(capsys, "--cases", root)
    assert (code, err) == (1, "")
    wrong = [line for line in out.splitlines() if line.startswith("WRONG")]
    assert len(wrong) == 1
    assert ("t2/rune002_attempt002/outcome: expected solved, read failed (rune still shown, panel gone); "
            "saved as failed (rune still shown, panel gone)") in wrong[0]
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
    _collect(root, {"one": ("HHA", "solved"), "two": ("H", "failed")})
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


def test_u21_a_model_that_does_not_load_exits_2_naming_it_and_loads_nothing_when_no_case_is_labelled(
        tmp_path, capsys, monkeypatch):
    root = tmp_path / "cases"
    _collect(root, {"one": ("HHA", "solved")})
    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(lambda cls: Failure("no icon: test")))
    monkeypatch.setattr(eval_outcome.PanelDetector, "load", classmethod(lambda cls: Success(FakePanelDetector([None]))))
    code, out, err = _run(capsys, "--cases", root)
    assert (code, out) == (2, "")
    assert err == "cannot load the rune icon locator: no icon: test\n"

    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(lambda cls: Success(LOCATOR)))
    monkeypatch.setattr(eval_outcome.PanelDetector, "load", classmethod(lambda cls: Failure("no weights: test")))
    code, out, err = _run(capsys, "--cases", root)
    assert (code, out) == (2, "")
    assert err == "cannot load the Stage A panel detector: no weights: test\n"

    def boom(cls):  # no labelled case: exit 2 before a model is touched
        raise AssertionError("a model was loaded")

    monkeypatch.setattr(eval_outcome.RuneLocator, "from_files", classmethod(boom))
    monkeypatch.setattr(eval_outcome.PanelDetector, "load", classmethod(boom))
    _label(root / "one", None)
    assert _run(capsys, "--cases", root)[0] == 2


def test_u21_the_report_is_written_as_json_with_parent_folders_made(tmp_path, capsys, models):
    root = tmp_path / "cases"
    names = ["a_solved", "b_solved", "c_solved", "d_unlabelled"]  # solved reads only, on the default params and window
    _collect(root, {"a_solved": ("HHA", "solved"), "b_solved": ("HA", "failed"), "c_solved": ("HHHAA", "solved"),
                    "d_unlabelled": ("HA", None)}, params=PARAMS)  # b is wrong: it was solved
    report = tmp_path / "signoff" / "deeper" / "eval_outcome_test.json"
    code, out, err = _run(capsys, "--cases", root, "--report", report)
    assert (code, err) == (1, "")
    assert out.splitlines()[-1] == f"report: {report}"
    data = json.loads(report.read_text(encoding="utf-8"))
    assert (data["cases"], data["labelled"], data["correct"], data["wrong"], data["unlabelled"], data["pass"]) == (
        str(root), 3, 2, 1, 1, False)
    assert data["panel_same_iou"] == 0.5
    assert "params" not in data  # no one set for the whole report: each result holds its own case's settings
    assert [row["read_params"] for row in data["results"]] == [DEFAULT_READ] * 4  # these four were saved on the defaults
    results = {row["name"]: row for row in data["results"]}
    assert list(results) == [row["name"] for row in data["results"]] == names
    assert results["b_solved"] == {
        "name": "b_solved", "expected": "failed", "read": "solved", "detail": "rune absent on 5 frames",
        "correct": False, "read_as": "solved", "saved_detail": "rune absent on 5 frames", "read_params": DEFAULT_READ}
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
    _collect(root, {"one": ("HHA", "solved")})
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
    _collect(root, {"one": ("HHA", "solved")})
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
    _collect(tmp_path / "data" / "cases", {"one": ("HHA", "solved")})
    monkeypatch.setattr(eval_outcome, "_REPO_ROOT", tmp_path)
    monkeypatch.chdir(REPO)  # not the repo root of the tool: the cwd must not matter
    code, out, _ = _run(capsys, "--cases", "data/cases", "--report", "out/r.json")
    assert code == 0 and out.splitlines()[-1] == f"report: {tmp_path / 'out' / 'r.json'}"
    assert (tmp_path / "out" / "r.json").is_file()

    assert main([]) == 2  # argparse's own usage error, as the other harness tools
    assert "--cases" in capsys.readouterr().err
    assert main(["--help"]) == 0


# ---- M1254B: each case is replayed with the settings its trip recorded (ADJ254-M1-D1 = A1) -----------------------------

def _save_one(root: Path, name: str, kinds: str, label: str, params, n: int | None = None):
    """Run `read_outcome` live on `kinds` (`n` minimaps, the last one repeated: the `_maps` rule) with `params`, save the
    case with them, and label it; returns the live OutcomeRead."""
    read = _Rig(_maps(kinds) if n is None else _maps(kinds, n=n)).run(params=params)
    saved = save_outcome_case(root / name, RUNE_POS, PANEL, T_KEYS, SENT.t_space_ns, SENT.t_panel_ns, read, params)
    assert is_successful(saved), saved
    _label(root / name, label)
    return read


def _replay_with_defaults(root: Path):
    """The replay the tool made before M1254B: every case read again with the default settings."""
    cases = load_outcome_cases(root).unwrap()
    return evaluate([replace(case, read_params=dict(DEFAULT_READ)) for case in cases], LOCATOR, FakePanelDetector([None]))


def test_m1254b_a_case_whose_trip_read_gone_after_3_looks_replays_solved_where_the_defaults_give_a_false_fail(tmp_path):
    root = tmp_path / "cases"  # gone_frames 3: the live read ended SOLVED on the 3rd absent look and saved no look after it
    live = _save_one(root, "quick", "HAAA", "solved", replace(PARAMS, gone_frames=3), n=4)
    assert (live.outcome.value, live.detail, live.looks) == ("solved", "rune absent on 3 frames", 4)
    own = _evaluate(root)
    assert (own.correct, own.wrong) == (1, 0)
    assert (own.rows[0].read, own.rows[0].detail) == ("solved", "rune absent on 3 frames")
    assert own.rows[0].read_params == {**DEFAULT_READ, "gone_frames": 3}
    old = _replay_with_defaults(root)  # the default 5 wants two more absent looks than the case holds
    assert (old.correct, old.wrong) == (0, 1)
    assert (old.rows[0].read, old.rows[0].detail) == ("unknown", "rune absent on the last 3 frames only")


def test_m1254b_a_case_whose_trip_wanted_8_absent_looks_stays_wrong_where_the_defaults_give_a_false_pass(tmp_path):
    root = tmp_path / "cases"  # gone_frames 8, the rune absent on 6 looks: the live read ran out of window as UNKNOWN
    live = _save_one(root, "slow", "HAAAAAA", "solved", replace(PARAMS, gone_frames=8), n=7)
    assert (live.outcome.value, live.detail) == ("unknown", "rune absent on the last 6 frames only")
    own = _evaluate(root)  # a person labelled it solved (it was): the reader the trip used misread it, and the replay says so
    assert (own.correct, own.wrong) == (0, 1)
    assert (own.rows[0].read, own.rows[0].detail) == ("unknown", "rune absent on the last 6 frames only")
    old = _replay_with_defaults(root)  # the default 5 would read SOLVED on the 5th absent look: a pass of a reader nobody used
    assert (old.correct, old.wrong) == (1, 0)
    assert (old.rows[0].read, old.rows[0].detail) == ("solved", "rune absent on 5 frames")


def test_m1254b_read_outcome_gets_the_four_recorded_settings_and_the_default_for_every_other_field(tmp_path, monkeypatch):
    root = tmp_path / "cases"
    recorded = dict(outcome_window_s=0.6, gone_frames=4, outcome_poll_s=0.03, outcome_spot_px=6)
    _save_one(root, "one", "HHAAAA", "solved", replace(PARAMS, reach_px=9, burst_s=0.5, **recorded))
    seen = []
    real = eval_outcome.read_outcome

    def spy(*args):  # `params` is the last argument
        seen.append(args[-1])
        return real(*args)

    monkeypatch.setattr(eval_outcome, "read_outcome", spy)
    _evaluate(root)
    assert seen == [replace(PARAMS, **recorded)]  # reach_px and burst_s are not recorded in a case: the defaults


def test_m1254b_the_cases_of_one_folder_are_each_replayed_with_their_own_settings_and_the_report_says_which(
        tmp_path, capsys, models):
    root = tmp_path / "cases"
    _save_one(root, "quick", "HAAA", "solved", replace(PARAMS, gone_frames=3), n=4)
    _save_one(root, "usual", "HHA", "solved", PARAMS)
    _save_one(root, "slow", "HAAAAAA", "solved", replace(PARAMS, gone_frames=8), n=7)
    report = tmp_path / "report.json"
    code, out, err = _run(capsys, "--cases", root, "--report", report)
    assert (code, err) == (1, "")
    lines = out.splitlines()  # the cases come sorted by name: quick, slow, usual
    assert lines[0].startswith("ok ") and "quick: expected solved, read solved (rune absent on 3 frames)" in lines[0]
    assert lines[1].startswith("WRONG") and "slow: expected solved, read unknown (rune absent on the last 6 frames only)" in lines[1]
    assert lines[2].startswith("ok ") and "usual: expected solved, read solved (rune absent on 5 frames)" in lines[2]
    assert lines[3] == "3 labelled: 2 correct, 1 wrong; 0 not labelled (not scored)"
    rows = {row["name"]: row for row in json.loads(report.read_text(encoding="utf-8"))["results"]}
    assert rows["quick"]["read_params"] == {**DEFAULT_READ, "gone_frames": 3}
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
    _collect(root, {"one": ("HHA", "solved"), "two": ("H", "failed")})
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
        assert "outcome_window_s, gone_frames, outcome_poll_s, outcome_spot_px" in err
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
