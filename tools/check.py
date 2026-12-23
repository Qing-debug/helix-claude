"""One command that runs every check: lint, types, import boundaries and the tests.

    python tools/check.py                 fast loop: ruff, basedpyright, lint-imports, pytest -m "not slow"
    python tools/check.py --full          the same with the whole suite, slow tests included (run it on the merged commit before a push)
    python tools/check.py --keep-going    do not stop pytest when ruff, basedpyright or lint-imports fails
    python tools/check.py --one-process   everything one after the other and all tests in one pytest process, in pytest's
                                          own order: for hunting a test that depends on another (it takes much longer)
    python tools/check.py --groups N      this number of test groups, whatever memory is free

Runs from any directory. Every tool runs from the repo root, because basedpyright finds the third-party packages
through `venvPath = "."` in pyproject.toml. The tools come from the environment of the running interpreter
(`Path(sys.executable).parent`), so the venv does not have to be activated:
`.venv\\Scripts\\python.exe tools/check.py` works as it is.

How the tests run. The test files are split into groups of about equal length, each its own pytest process with its own
`--basetemp` and cache folder; they run beside ruff, basedpyright and lint-imports. There are GROUPS groups, or as many
fewer as it takes to leave KEEP_FREE_GB of the PC's memory free, going by what is free at the start (at least one);
the first line says how many and why. A test file is put in a group by itself, so a new one needs no edit here
(SECONDS only balances the groups: a file missing there counts as DEFAULT_S). The tests that measure real time run
ALONE, one after the other, when everything else has ended: those named in ALONE, and every test with
`@pytest.mark.alone` (use the marker for a new one). One more pytest process only collects the whole suite; the check fails unless each test it lists ran exactly once in the groups and the alone part.
This file is also the pytest plugin (`-p tools.check`) that does the splitting and the counting in those processes.

Prints one PASS/FAIL line per check with its time, the output of any failing part, and the total wall time. Exits 0 if
every check passed, else 1. Needs `pip install -r requirements-dev.txt`.

lint-imports runs with `--no-cache`: its cache went stale once after a module was deleted, and `--no-cache` costs
about 0.3 s. After the basedpyright step it warns if `.basedpyright/baseline.json` changed: basedpyright rewrites the
baseline when a baselined error disappears, so commit the file with your change.
"""

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
TOOLS_DIR = Path(sys.executable).parent

GROUPS = 5
KEEP_FREE_GB = 1.5  # a run may bring the PC's free memory down to this, not lower
# What one --full run took from the free memory on 2026-12-22, other programs running: 1.8 GB in one process, 2.0 GB
# with 2 groups, 2.0 with 3, 1.7 with 5. A run of n groups is taken to need OTHERS_GB + n * GROUP_GB, which covers each.
OTHERS_GB = 1.8
GROUP_GB = 0.1
DEFAULT_S = 1.0
# Seconds of the longer test files in one full run, without their ALONE tests. Only the balance hangs on it.
SECONDS: dict[str, float] = {
    "tests/controller/test_gui_character_buttons.py": 2,
    "tests/controller/test_map_editor_autofind.py": 9,
    "tests/controller/test_map_editor_nodemove.py": 13,
    "tests/controller/test_map_editor_ropes.py": 8,
    "tests/controller/test_map_editor_teleport_links.py": 3,
    "tests/controller/test_minimap_lost_gui.py": 4,
    "tests/controller/test_route_tab.py": 53,
    "tests/input/test_firmware_host.py": 2,
    "tests/input/test_key_timing_check.py": 2,
    "tests/input/test_probe.py": 7,
    "tests/input/test_soak.py": 4,
    "tests/input/test_vk_codes.py": 2,
    "tests/route/test_detection_check.py": 6,
    "tests/route/test_plan_pin.py": 24,
    "tests/route/test_route_preview.py": 2,
    "tests/route/test_route_tab_sim.py": 7,
    "tests/route/test_session.py": 11,
    "tests/route/test_session_watch.py": 5,
    "tests/route/test_walk_cli.py": 6,
    "tests/route_view/test_view_follow.py": 4,
    "tests/route_view/test_view_model.py": 2,
    "tests/route_view/test_view_window.py": 7,
    "tests/rune_solver/test_detector.py": 10,
    "tests/rune_solver/test_eval_outcome.py": 8,
    "tests/rune_solver/test_eval_spawn.py": 3,
    "tests/rune_solver/test_eval_spin.py": 2,
    "tests/rune_solver/test_eval_static.py": 13,
    "tests/rune_solver/test_rune_deps.py": 4,
    "tests/rune_solver/test_rune_icon.py": 2,
    "tests/rune_solver/test_rune_run.py": 7,
    "tests/rune_solver/test_saved_frames.py": 4,
    "tests/rune_solver/test_solve_outcome.py": 5,
    "tests/rune_solver/test_spawn.py": 2,
    "tests/rune_solver/test_spin_cases.py": 2,
    "tests/rune_solver/test_spin_truth.py": 9,
    "tests/rune_solver/test_trip.py": 2,
    "tests/test_check.py": 8,
    "tests/test_yolo_config_dir.py": 3,
    "tests/vision/test_minimap_follow.py": 6,
}
# The tests that assert how long something took or how often it happened in real time: a file, or a test with all its
# parameters. New ones get @pytest.mark.alone instead of a line here.
ALONE: tuple[str, ...] = (
    "tests/farm/test_needs_look.py::test_agent_clear_sees_a_log_that_is_kept_open",
    "tests/input/test_faults.py",
    "tests/input/test_input_layer.py::test_feedback_release_from_another_thread_aborts_the_walk_without_waiting",
    "tests/input/test_link.py",
    "tests/input/test_listener.py::test_start_does_not_start_the_hook_or_sink_before_the_writer_is_ready",
    "tests/route/test_frame_wait_walker.py",
    "tests/route/test_ropes.py::test_rope_lookup_is_cheap",
    "tests/route/test_route_frame_stamps.py::test_frame_and_stamp_never_mix",
    "tests/route/test_route_tab_sim.py::test_real_time_sim_clock",
    "tests/route/test_sim_steps.py::test_10_the_observer_costs_the_walker_thread_under_20_us_an_event",
    "tests/route/test_step_log.py::test_read_run_of_50000_events_is_fast",
    "tests/route/test_step_log_writer.py::test_14_close_gives_up_on_a_slow_writer_and_does_not_raise",
    "tests/route/test_walk_cli.py::test_ctrl_c_while_the_main_thread_holds_the_lock_does_not_deadlock",
    "tests/route/test_walk_cli.py::test_sigint_handler_triggers_on_stop_once",
    "tests/route/test_walk_cli.py::test_trigger_before_start_calls_on_stop_once_started",
    "tests/route/test_walk_cli.py::test_trigger_returns_at_once_while_on_stop_blocks",
    "tests/route/test_walk_cli.py::test_trigger_twice_calls_on_stop_once",
    "tests/route/test_walker_run.py::test_2_stop_from_another_thread_cuts_a_play_in_flight",
    "tests/route/test_walker_run.py::test_3_stop_during_the_reaction_wait",
    "tests/route/test_walker_run.py::test_8c_release_all_counts_when_stopped_and_stays_quiet_afterwards",
    "tests/route_view/test_view_follow.py::test_5_one_more_line_on_fifty_thousand_is_cheap",
    "tests/route_view/test_view_model.py::test_11_fifty_thousand_events_load_and_scrub_fast",
    "tests/rune_solver/test_frame_source.py::test_full_frame_asks_again_at_once_after_a_none_with_no_sleep_of_its_own",
    "tests/rune_solver/test_frame_source.py::test_full_frame_on_a_still_screen_fails_naming_the_time_out_within_0_6_s",
    "tests/rune_solver/test_watch.py::test_9_the_thread_latest_from_another_thread_and_the_start_stop_rules",
    "tests/screen/test_record.py::test_a_watch_that_has_ended_does_not_spin",
    "tests/vision/test_screen_publish.py::test_no_reader_sees_a_half_written_picture",
    "tests/vision/test_vision_camera.py",
)

# No test may relaunch Helix as administrator (a real Windows prompt on Hong's screen; H82)
# and no pytest option left in the shell (-k, --deselect) may shrink the suite: the collecting process would shrink with it
_ENV = {"HELIX_NO_ELEVATE": "1", "PYTEST_ADDOPTS": ""}
# The model tests otherwise start one thread per core in every group
_THREADS_ENV = {"OMP_NUM_THREADS": "2", "OPENBLAS_NUM_THREADS": "2", "OMP_WAIT_POLICY": "PASSIVE"}
_COUNTS = ("passed", "failed", "error", "skipped", "xfailed", "xpassed")
TEST_LIMIT_S = 300  # a test that takes longer has hung: its process prints where every thread stands and ends
_TK_SKIP = "Tk cannot open a display"  # the Tk helpers skip with this when Tk fails for a moment: that test did not run
_NO_TESTS = 5  # pytest's exit code when it had nothing to run: a group whose tests are all slow or all alone


# ---- the pytest plugin: which part of the suite this process runs, and what it ran ---------------------------------

def is_alone(nodeid: str, entries: Iterable[str]) -> bool:
    """Whether the test is one of `entries`: a file, a test function (with all its parameters), or one test id."""
    return any(nodeid == e or nodeid.startswith((e + "::", e + "[")) for e in entries)


def pytest_addoption(parser):
    group = parser.getgroup("tools/check.py")
    group.addoption("--check-part", choices=("collect", "group", "alone"), help="which part of the suite this process runs")
    group.addoption("--check-out", help="the JSON file for what this process collected, left for the alone part and ran")


class _Recorder:
    def __init__(self, part: str, out: Path) -> None:
        self.part, self.out = part, out
        self.data: dict = {"collected": [], "alone": [], "stale": [], "ran": [], "skips": [], "counts": {}}

    def _alone(self, item) -> bool:
        return item.get_closest_marker("alone") is not None or is_alone(item.nodeid, ALONE)

    def pytest_collection_modifyitems(self, items):
        if self.part == "collect":  # runs before `-m` takes the slow tests out, so an ALONE entry that is slow counts
            self.data["stale"] = [e for e in ALONE if not any(is_alone(item.nodeid, [e]) for item in items)]
        else:
            items[:] = [item for item in items if self._alone(item) == (self.part == "alone")]

    def pytest_collection_finish(self, session):
        self.data["collected"] = [item.nodeid for item in session.items]
        self.data["alone"] = [item.nodeid for item in session.items if self._alone(item)]

    def pytest_runtest_logreport(self, report):
        if report.when == "teardown":  # one per test that ran to its end, a skipped test included
            self.data["ran"].append(report.nodeid)
        if report.skipped and isinstance(report.longrepr, tuple):  # not an xfail
            self.data["skips"].append(report.longrepr[2])

    def pytest_sessionfinish(self, session):
        stats = session.config.pluginmanager.get_plugin("terminalreporter").stats
        self.data["counts"] = {name: len(stats.get(name, [])) for name in _COUNTS}
        self.out.write_text(json.dumps(self.data), encoding="utf-8")


def pytest_configure(config):
    part = config.getoption("--check-part")
    if part:
        config.pluginmanager.register(_Recorder(part, Path(config.getoption("--check-out"))), "helix-check-recorder")


# ---- splitting and counting ----------------------------------------------------------------------------------------

def find_test_files(root: Path) -> list[str]:
    """Every test file, as pytest finds them (its default `python_files`), by its path from the repo root."""
    found = {p for pattern in ("test_*.py", "*_test.py") for p in (root / "tests").rglob(pattern)}
    return sorted(p.relative_to(root).as_posix() for p in found)


def split(files: Iterable[str], groups: int, seconds: Mapping[str, float]) -> list[list[str]]:
    """The files in at most `groups` groups of about equal time: the longest file first, each into the group with the
    least so far. The same files always give the same groups. Inside a group the files keep pytest's order."""
    loads = [0.0] * groups
    out: list[list[str]] = [[] for _ in range(groups)]
    for file in sorted(files, key=lambda f: (-seconds.get(f, DEFAULT_S), f)):
        least = loads.index(min(loads))
        loads[least] += seconds.get(file, DEFAULT_S)
        out[least].append(file)
    return [sorted(group) for group in out if group]


class _MemoryStatus(ctypes.Structure):  # Windows' MEMORYSTATUSEX
    _fields_ = [("dwLength", ctypes.c_uint32), ("dwMemoryLoad", ctypes.c_uint32),
                *((name, ctypes.c_uint64) for name in ("ullTotalPhys", "ullAvailPhys", "ullTotalPageFile", "ullAvailPageFile",
                                                       "ullTotalVirtual", "ullAvailVirtual", "ullAvailExtendedVirtual"))]


def free_memory_gb() -> float:
    """The PC's free memory as one number from Windows (it looks at no program)."""
    status = _MemoryStatus(dwLength=ctypes.sizeof(_MemoryStatus))
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise ctypes.WinError()
    return status.ullAvailPhys / 2**30


def groups_for(free_gb: float) -> int:
    """How many test groups leave KEEP_FREE_GB free: GROUPS at most, and one however little is free."""
    # + 1e-9: (3.8 - 1.5 - 1.8) / 0.1 comes out as 4.999...
    return max(1, min(GROUPS, int((free_gb - KEEP_FREE_GB - OTHERS_GB) / GROUP_GB + 1e-9)))


def count_problems(collected: Sequence[str], ran: Sequence[str]) -> list[str]:
    """Why the parts together are not the suite: tests that never ran, ran twice, or were never collected."""
    want, got = Counter(collected), Counter(ran)
    problems = []
    if not want:
        problems.append("no tests collected")
    for what, ids in (("did not run", want - got), ("ran more than once, or were not in the collected suite", got - want)):
        if ids:
            names = sorted(ids.elements())
            more = f"\n  ... and {len(names) - 10} more" if len(names) > 10 else ""
            problems.append(f"{len(names)} tests {what} ({len(collected)} collected, {len(ran)} ran):\n  "
                            + "\n  ".join(names[:10]) + more)
    return problems


def totals_line(parts: Iterable[Mapping[str, int]]) -> str:
    """pytest's own wording for the added-up counts: "5178 passed, 10 skipped"."""
    total: Counter[str] = Counter()
    for counts in parts:
        total.update(counts)
    order = ("failed", "error", "passed", "skipped", "xfailed", "xpassed")
    return ", ".join(f"{total[name]} {name}" for name in order if total[name]) or "no tests ran"


# ---- running -------------------------------------------------------------------------------------------------------

def _tool(name: str) -> str:
    """The tool's executable in the interpreter's environment (`.exe` suffix handled), or its bare name."""
    return shutil.which(name, path=str(TOOLS_DIR)) or name


def _static_steps() -> list[tuple[str, list[str]]]:
    return [
        ("ruff check .", [_tool("ruff"), "check", "."]),
        ("basedpyright", [_tool("basedpyright")]),
        ("lint-imports --no-cache", [_tool("lint-imports"), "--no-cache"]),
    ]


def _pytest_label(full: bool) -> str:
    return "pytest" + ("" if full else ' -m "not slow"')


def _pytest_cmd(full: bool) -> list[str]:
    return [sys.executable, "-m", "pytest", *([] if full else ["-m", "not slow"]), "-q",
            "-o", f"faulthandler_timeout={TEST_LIMIT_S}", "-o", "faulthandler_exit_on_timeout=true"]


@dataclass(eq=False)
class Job:
    """One started command; its output goes to a file, so nothing has to read a pipe while it runs."""

    label: str
    cmd: list[str]
    out: Path
    proc: subprocess.Popen | None = None
    started: float = field(default_factory=time.perf_counter)
    seconds: float = 0.0
    code: int | None = None

    def start(self) -> "Job":
        with open(self.out, "wb") as stream:
            try:
                self.proc = subprocess.Popen(self.cmd, cwd=REPO, stdout=stream, stderr=subprocess.STDOUT,
                                             env={**_THREADS_ENV, **os.environ, **_ENV})
            except OSError as error:
                stream.write(f"could not start {self.cmd[0]}: {error}\n"
                             "Run `pip install -r requirements-dev.txt`.".encode())
                self.code = 1
        return self

    def running(self) -> bool:
        if self.code is None and self.proc is not None:
            self.code = self.proc.poll()
            self.seconds = time.perf_counter() - self.started
        return self.code is None

    def stop(self) -> None:
        if self.proc is not None and self.running():
            self.proc.kill()
            self.code = self.proc.wait()

    def output(self) -> str:
        return self.out.read_text(encoding="utf-8", errors="replace")


@dataclass(eq=False)
class PytestPart(Job):
    """A pytest process with this file as its plugin; `data` is what the plugin wrote (nothing if the process died)."""

    data: dict = field(default_factory=dict)

    def running(self) -> bool:
        was_running = self.code is None
        now = super().running()
        if was_running and not now:
            try:
                self.data = json.loads(self.out.with_suffix(".json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.data = {}
        return now

    def ok(self) -> bool:
        if not self.data or self.code not in (0, _NO_TESTS):
            return False
        return not (self.data["counts"]["failed"] or self.data["counts"]["error"])  # whatever the exit code says


def _wait(until: Sequence[Job], jobs: Sequence[Job] = ()) -> None:
    """Until every job of `until` has ended. `jobs` are looked at too, so that each gets its own end time."""
    while [job for job in {*until, *jobs} if job.running() and job in until]:
        time.sleep(0.05)


def _pytest_part(name: str, part: str, full: bool, files: Sequence[str], folder: Path) -> PytestPart:
    cmd = [*_pytest_cmd(full), "-p", "tools.check", f"--check-part={part}", f"--check-out={folder / name}.json",
           f"--basetemp={folder / name}", "-o", f"cache_dir={folder / name}-cache",
           *(["--collect-only"] if part == "collect" else []), *files]
    return PytestPart(name, cmd, folder / f"{name}.txt")


def _say(ok: bool, label: str, seconds: float, line: str) -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {label}  ({seconds:.1f} s)  {line}", flush=True)


def _report_static(job: Job) -> bool:
    ok = job.code == 0
    output = job.output()
    _say(ok, job.label, job.seconds, _last_line(output))
    if not ok:
        print(output.rstrip(), flush=True)
    if job.label == "basedpyright":
        warning = _baseline_warning()
        if warning:
            print(warning, flush=True)
    return ok


def _report_pytest(label: str, seconds: float, collector: PytestPart, parts: Sequence[PytestPart]) -> bool:
    """`parts` are the groups, then the alone part when it ran."""
    problems = []
    if collector.ok():
        problems = count_problems(collector.data["collected"], [i for p in parts for i in p.data.get("ran", [])])
    skips = Counter(reason for p in parts for reason in p.data.get("skips", []))
    if any(_TK_SKIP in reason for reason in skips):
        problems.append("tests that could not open a Tk window did not run (SKIPPED lines below); run the check again")
    bad = [p for p in (collector, *parts) if not p.ok()]
    ok = not problems and not bad
    times = ", ".join(f"{p.label} {p.seconds:.0f} s" for p in parts)
    _say(ok, label, seconds, f"{totals_line(p.data.get('counts', {}) for p in parts)} ({times})")
    for part in bad:
        print(f"---- {part.label}: exit {part.code}: {subprocess.list2cmdline(part.cmd)}\n{part.output().rstrip()}",
              flush=True)
    for problem in problems:
        print(problem, flush=True)
    for reason, number in skips.items():
        print(f"SKIPPED  {number}  {reason}", flush=True)
    for entry in collector.data.get("stale", []):
        print(f"WARNING: ALONE in tools/check.py names {entry}, which is no test any more; mark the test that replaced "
              "it with @pytest.mark.alone.", flush=True)
    return ok


def _run_side_by_side(full: bool, keep_going: bool, groups: int, folder: Path) -> list[str]:
    """Starts everything at once, then the alone part; returns the labels of the checks that failed."""
    label, failed = _pytest_label(full), []
    statics = [Job(name, cmd, folder / f"static{i}.txt") for i, (name, cmd) in enumerate(_static_steps())]
    collector = _pytest_part("collect", "collect", full, [], folder)
    parts = [_pytest_part(f"group{i}", "group", full, files, folder)
             for i, files in enumerate(split(find_test_files(REPO), groups, SECONDS), start=1)]
    jobs: list[Job] = [*statics, collector, *parts]
    started = time.perf_counter()
    try:
        for job in jobs:
            job.start()
        for job in statics:
            _wait([job], jobs)
            if not _report_static(job):
                failed.append(job.label)
        if failed and not keep_going:
            print(f"STOPPED  {label}  (--keep-going runs it all the same)", flush=True)
            return failed
        _wait(jobs)
        alone = sorted({nodeid.split("::")[0] for nodeid in collector.data.get("alone", [])})
        if alone:
            parts.append(_pytest_part("alone", "alone", full, alone, folder))
            jobs.append(parts[-1].start())
            _wait(jobs)
        if not _report_pytest(label, time.perf_counter() - started, collector, parts):
            failed.append(label)
        return failed
    finally:
        for job in jobs:
            job.stop()


def _run_one_process(full: bool, keep_going: bool, folder: Path) -> list[str]:
    """The checks one after the other, the tests in one plain pytest process."""
    failed = []
    for i, (label, cmd) in enumerate([*_static_steps(), (_pytest_label(full), _pytest_cmd(full))]):
        job = Job(label, cmd, folder / f"step{i}.txt").start()
        try:
            _wait([job])
        finally:
            job.stop()
        if label.startswith("pytest"):
            ok, output = job.code == 0, job.output()
            _say(ok, label, job.seconds, _summary_line(output))
            if not ok:
                print(output.rstrip(), flush=True)
        else:
            ok = _report_static(job)
        if not ok:
            failed.append(label)
            if not keep_going:
                break
    return failed


def _baseline_warning() -> str | None:
    try:
        done = subprocess.run(["git", "status", "--porcelain", ".basedpyright"], cwd=REPO, capture_output=True,
                              text=True, timeout=30)
    except (OSError, subprocess.SubprocessError):
        return None
    if done.returncode == 0 and done.stdout.strip():
        return ("WARNING: .basedpyright/ differs from git; commit baseline.json with your change "
                "(an error that was baselined disappeared, or the file was rewritten). `git status` shows it.")
    return None


def _last_line(output: str) -> str:
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return lines[-1] if lines else ""


# pytest's closing line, like "797 passed, 10 skipped in 66.05s (0:01:06)" or "no tests ran in 0.01s"
_PYTEST_SUMMARY = re.compile(r"\b(\d+ (passed|failed|errors?|skipped|deselected|xfailed|xpassed)|no tests ran)\b.* in [\d.]+s")


def _summary_line(output: str) -> str:
    """pytest's own summary line (a warning on stderr can come after it, the OpenCV one does), else the last line."""
    for line in reversed(output.splitlines()):
        if _PYTEST_SUMMARY.search(line):
            return line.strip("= ").strip()
    return _last_line(output)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run ruff, basedpyright, lint-imports and pytest; exit 1 on any failure.")
    parser.add_argument("--full", action="store_true", help="run the slow tests too (the whole suite)")
    parser.add_argument("--keep-going", action="store_true", help="run the tests even after another check fails")
    parser.add_argument("--one-process", action="store_true", help="no groups: one check after the other, all tests in "
                        "one pytest process in its own order (to hunt a test that depends on another)")
    parser.add_argument("--groups", type=int, metavar="N", help=f"test groups at a time (default: {GROUPS}, or as many "
                        f"fewer as leave {KEEP_FREE_GB:g} GB of memory free)")
    args = parser.parse_args(argv)
    if args.groups is not None and args.groups < 1:
        parser.error("--groups must be at least 1")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")

    started = time.perf_counter()
    folder = Path(tempfile.mkdtemp(prefix="helix-check-"))
    try:
        if args.one_process:
            failed = _run_one_process(args.full, args.keep_going, folder)
        else:
            groups = args.groups
            if groups is None:
                free_gb = free_memory_gb()
                groups = groups_for(free_gb)
                print(f"NOTE  {groups} of {GROUPS} test groups: {free_gb:.1f} GB of memory is free, the run needs about "
                      f"{OTHERS_GB + groups * GROUP_GB:.1f} GB and {KEEP_FREE_GB:g} GB are to stay free", flush=True)
            failed = _run_side_by_side(args.full, args.keep_going, groups, folder)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    total = time.perf_counter() - started
    if failed:
        print(f"FAILED: {', '.join(failed)}  (total {total:.1f} s)")
        return 1
    print(f"ALL PASS  ({'full' if args.full else 'fast'}, total {total:.1f} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
