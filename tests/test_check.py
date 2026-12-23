"""tools/check.py: the split into groups, the count, the exit codes, and one real run on a tiny suite."""
import sys
import textwrap

import pytest

from tools import check


# ---- the split -----------------------------------------------------------------------------------------------------

def test_every_file_lands_in_exactly_one_group_and_the_long_ones_apart():
    files = [f"tests/a/test_{i}.py" for i in range(20)]
    seconds = {files[3]: 30.0, files[7]: 30.0, files[11]: 30.0}
    groups = check.split(files, 3, seconds)
    assert len(groups) == 3
    assert sorted(f for g in groups for f in g) == sorted(files)
    assert [sum(f in seconds for f in g) for g in groups] == [1, 1, 1]
    assert all(g == sorted(g) for g in groups)


def test_the_split_is_the_same_for_the_same_files_in_any_order():
    files = [f"tests/test_{i}.py" for i in range(9)]
    assert check.split(files, 4, {}) == check.split(reversed(files), 4, {})


def test_more_groups_than_files_gives_no_empty_group():
    assert check.split(["tests/test_a.py"], 5, {}) == [["tests/test_a.py"]]


def test_a_new_test_file_is_found_and_grouped_without_a_list(tmp_path):
    (tmp_path / "tests" / "new").mkdir(parents=True)
    for name in ("test_new.py", "helper.py", "other_test.py"):
        (tmp_path / "tests" / "new" / name).write_text("")
    found = check.find_test_files(tmp_path)
    assert found == ["tests/new/other_test.py", "tests/new/test_new.py"]
    assert sorted(f for g in check.split(found, 2, check.SECONDS) for f in g) == found


# ---- how many groups the free memory allows ------------------------------------------------------------------------

@pytest.mark.parametrize("free_gb, groups", [(0.5, 1), (3.4, 1), (3.5, 2), (3.75, 4), (3.8, 5), (16.0, 5)])
def test_the_groups_leave_the_reserve_free_and_there_is_always_one(free_gb, groups):
    assert check.groups_for(free_gb) == groups


def test_the_free_memory_is_a_plausible_number_of_gb():
    assert 0 < check.free_memory_gb() < 4096


# ---- which tests run alone -----------------------------------------------------------------------------------------

@pytest.mark.parametrize("nodeid, alone", [
    ("tests/a/test_x.py::test_one", True),
    ("tests/a/test_x.py::test_one[3-b]", True),
    ("tests/a/test_x.py::test_one_more", False),
    ("tests/a/test_y.py::test_any", True),
    ("tests/a/test_y.py::TestC::test_any", True),
    ("tests/a/test_yy.py::test_any", False),
])
def test_an_alone_entry_is_a_file_or_a_test_with_its_parameters(nodeid, alone):
    assert check.is_alone(nodeid, ("tests/a/test_x.py::test_one", "tests/a/test_y.py")) is alone


# ---- the count -----------------------------------------------------------------------------------------------------

def test_the_count_accepts_each_test_once_in_any_order():
    assert check.count_problems(["a", "b", "c"], ["c", "a", "b"]) == []


@pytest.mark.parametrize("ran, says", [
    (["a", "b"], "1 tests did not run (3 collected, 2 ran):\n  c"),
    (["a", "b", "c", "c"], "1 tests ran more than once, or were not in the collected suite (3 collected, 4 ran):\n  c"),
    (["a", "b", "c", "d"], "1 tests ran more than once, or were not in the collected suite (3 collected, 4 ran):\n  d"),
])
def test_the_count_names_a_test_that_is_missing_doubled_or_unknown(ran, says):
    assert check.count_problems(["a", "b", "c"], ran) == [says]


def test_the_count_sees_a_swap_that_leaves_the_number_the_same():
    assert len(check.count_problems(["a", "b"], ["a", "a"])) == 2


def test_an_empty_suite_is_a_problem():
    assert check.count_problems([], []) == ["no tests collected"]


def test_a_long_list_of_missing_tests_is_cut_short():
    [says] = check.count_problems([f"t{i:02}" for i in range(25)], [])
    assert says.count("\n") == 11 and says.endswith("... and 15 more")


def test_the_totals_are_added_up_in_pytests_words():
    assert check.totals_line([{"passed": 5, "skipped": 1}, {"passed": 2, "failed": 1, "error": 0}]) == \
        "1 failed, 7 passed, 1 skipped"
    assert check.totals_line([{}]) == "no tests ran"


# ---- real runs on a tiny suite: exit codes, what is printed ---------------------------------------------------------

OK = "def test_ok(): pass\n"
SLOW = "import pytest\n@pytest.mark.slow\ndef test_slow(): pass\n"


@pytest.fixture
def tiny(tmp_path, monkeypatch, capfd):
    """`run(files, *args)` writes a small repo, runs check.main on it with harmless stand-ins for the three other checks
    and returns (exit code, output)."""
    monkeypatch.setenv("PYTHONPATH", str(check.REPO))  # the tiny repo has no tools/check.py to load as a plugin
    monkeypatch.setattr(check, "REPO", tmp_path)
    monkeypatch.setattr(check, "_baseline_warning", lambda: None)
    static_codes = {"ruff check .": 0, "basedpyright": 0, "lint-imports --no-cache": 0}
    monkeypatch.setattr(check, "_static_steps", lambda: [
        (name, [sys.executable, "-c", f"print('{name} says'); raise SystemExit({code})"]) for name, code in static_codes.items()])
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\ntestpaths = tests\naddopts = --strict-markers\nmarkers =\n    slow: x\n    alone: x\n")
    (tmp_path / "tests").mkdir()

    def run(files, *args, codes=(0, 0, 0), groups=2):
        static_codes.update(zip(static_codes, codes))
        for name, text in files.items():
            (tmp_path / "tests" / name).write_text(textwrap.dedent(text))
        code = check.main([*(["--groups", str(groups)] if groups else []), *args])
        return code, capfd.readouterr().out

    return run


@pytest.mark.slow
def test_a_green_run_adds_up_the_groups_and_the_alone_part(tiny):  # the second group has nothing left to run
    code, out = tiny({
        "test_a.py": OK + "import pytest\n@pytest.mark.skip\ndef test_skipped(): pass\n" + SLOW,
        "test_b.py": "import pytest\n@pytest.mark.alone\n@pytest.mark.parametrize('n', [1, 2])\ndef test_timed(n): pass\n",
    })
    lines = out.splitlines()
    assert code == 0, out
    assert [line.split("  ")[:2] for line in lines[:4]] == [
        ["PASS", "ruff check ."], ["PASS", "basedpyright"], ["PASS", "lint-imports --no-cache"],
        ["PASS", 'pytest -m "not slow"']]
    assert "3 passed, 1 skipped (group1" in lines[3] and "alone" in lines[3]
    # none of the real suite's ALONE tests is in the tiny one: each is named, and that alone fails nothing
    assert sum(line.startswith("WARNING: ALONE ") for line in lines) == len(check.ALONE) == len(lines) - 6
    assert lines[4] == "SKIPPED  1  Skipped: unconditional skip"
    assert lines[-1].startswith("ALL PASS  (fast, total ")


@pytest.mark.slow
def test_too_little_free_memory_means_fewer_groups_and_says_so(tiny, monkeypatch):
    monkeypatch.setattr(check, "free_memory_gb", lambda: 0.5)
    files = {"test_a.py": OK, "test_b.py": OK}
    code, out = tiny(files, groups=None)
    assert code == 0, out
    assert f"NOTE  1 of {check.GROUPS} test groups: 0.5 GB of memory is free" in out
    assert "2 passed (group1" in out and "group2" not in out
    code, out = tiny(files)  # a number given by hand is taken as it is
    assert code == 0, out
    assert "NOTE" not in out and "group2" in out


@pytest.mark.slow
def test_a_failing_test_prints_its_part_and_exits_1(tiny):
    code, out = tiny({"test_a.py": OK + SLOW, "test_b.py": "def test_bad(): assert 1 == 2, 'the reason'\n"}, "--full")
    assert code == 1, out
    assert "FAIL  pytest  (" in out and "1 failed, 2 passed" in out
    assert out.count("the reason") >= 1 and "tests/test_b.py" in out and "did not run" not in out
    assert out.splitlines()[-1].startswith("FAILED: pytest  (total ")


@pytest.mark.slow
def test_a_group_that_dies_fails_the_check_and_names_the_tests_that_did_not_run(tiny):
    code, out = tiny({"test_a.py": OK, "test_b.py": "import os\ndef test_dies(): os._exit(0)\n"})
    assert code == 1, out
    assert "---- group2: exit 0: " in out
    assert "1 tests did not run (2 collected, 1 ran):\n  tests/test_b.py::test_dies" in out


@pytest.mark.slow
@pytest.mark.parametrize("bad, says", [
    ("import pytest\ndef test_x(): pytest.exit('bye', returncode=0)\n", "1 tests did not run"),
    ("import atexit, os\ndef test_x():\n    atexit.register(os._exit, 0)\n    assert 0\n", "---- group2: exit 0: "),
    ("import pytest\ndef test_x(): pytest.skip('Tk cannot open a display here: init.tcl')\n", "could not open a Tk window"),
    ("import time\ndef test_x(): time.sleep(20)\n", "Timeout (0:00:03)!"),
    ("def test_x(): assert 0\n", "1 failed, 1 passed"),  # with a -k in the shell that leaves test_x out
])
def test_no_green_run_when_a_test_did_not_finish_or_its_failure_is_hidden(tiny, monkeypatch, bad, says):
    monkeypatch.setattr(check, "TEST_LIMIT_S", 3)
    monkeypatch.setenv("PYTEST_ADDOPTS", "-k test_ok")
    code, out = tiny({"test_a.py": OK, "test_b.py": bad})
    assert code == 1 and says in out, out


@pytest.mark.slow
def test_a_file_that_no_group_got_fails_the_check(tiny, monkeypatch):
    monkeypatch.setattr(check, "find_test_files", lambda root: ["tests/test_a.py"])
    code, out = tiny({"test_a.py": OK, "test_b.py": OK})
    assert code == 1, out
    assert "FAIL  pytest" in out and "---- " not in out
    assert "1 tests did not run (2 collected, 1 ran):\n  tests/test_b.py::test_ok" in out


@pytest.mark.slow
def test_a_failing_other_check_stops_the_tests_unless_told_to_keep_going(tiny):
    files = {"test_a.py": "import time\ndef test_long(): time.sleep(1.5)\n"}
    code, out = tiny(files, codes=(0, 3, 0))
    assert code == 1, out
    assert "FAIL  basedpyright" in out and "PASS  lint-imports" in out and "STOPPED  pytest" in out
    assert out.splitlines()[-1].startswith("FAILED: basedpyright  (total ")
    code, out = tiny(files, "--keep-going", codes=(0, 3, 0))
    assert code == 1, out
    assert 'PASS  pytest -m "not slow"' in out and out.splitlines()[-1].startswith("FAILED: basedpyright  (total ")


@pytest.mark.slow
def test_one_process_runs_the_tests_in_pytests_order_in_one_process(tiny):
    code, out = tiny({"test_a.py": "import sys\ndef test_first(): sys.modules['left_behind'] = sys\n",
                      "test_b.py": "import sys\ndef test_second(): assert 'left_behind' in sys.modules\n"}, "--one-process")
    assert code == 0, out
    assert "2 passed in" in out and "group" not in out
