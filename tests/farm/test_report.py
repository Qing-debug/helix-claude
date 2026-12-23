"""`python -m src.farm.measure.report`: what an agent reads to judge a run."""

import subprocess
import sys
from pathlib import Path

from run_folder import END_S, at, good_run, release, write_run

from src.farm import records
from src.farm.measure import report
from src.farm.measure.report import main


def _report(folder: Path, capsys, *more: str) -> tuple[int, list[str]]:
    code = main([str(folder), *more])
    return code, capsys.readouterr().out.splitlines()


def test_a_crashed_run_is_rebuilt_and_bad(tmp_path, capsys):
    out = write_run(tmp_path, good_run())
    code, lines = _report(out, capsys)
    assert code == 1 and (out / "farm_summary.json").is_file()   # no end report: not ended as planned
    assert lines[0].startswith("no farm_summary.json") and lines[2] == "keys: stopped by timer: all keys up after 63 ms"
    checks = [line.split()[0] for line in lines if line.split()[0] in ("BAD", "UNKNOWN", "OK")]
    assert checks[0] == "BAD" and checks == sorted(checks, key=["BAD", "UNKNOWN", "OK"].index)


def test_a_spoiled_summary_is_rebuilt_and_a_full_disk_does_not_hide_it(tmp_path, capsys, monkeypatch):
    def full(*_):
        raise OSError(28, "No space left on device")

    out = write_run(tmp_path, good_run())
    (out / "farm_summary.json").write_bytes(b"\0" * 40)   # what a power cut can leave
    monkeypatch.setattr(report, "write_summary", full)
    code, lines = _report(out, capsys)
    assert code == 1 and lines[0].startswith("unreadable farm_summary.json") and "No space left" in lines[0]
    assert any(line.startswith("UNKNOWN log_whole") for line in lines)   # nobody counted the lost lines


def test_a_closed_run_without_a_bad_check_is_exit_0(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("src.farm.summary.full_pace_hours", lambda folder: END_S / 3600)
    (tmp_path / "pictures").mkdir()
    (tmp_path / "pictures" / "session.json").write_text("{}")
    write_run(tmp_path, good_run(), close=True)
    code, lines = _report(tmp_path, capsys)
    assert code == 0 and lines[0] == "end: stopped (code 0, source timer)"


def test_the_report_is_at_most_60_lines_and_names_a_human_touch(tmp_path, capsys):
    run = good_run()
    run["lines"] = [line for line in run["lines"] if not isinstance(line, records.ReleaseRecord)]
    run["lines"] += [records.SafetyRecord(at(s), -1, -1, None, "x", str(s), False) for s in range(100)]
    run["lines"].append(release(63, "human_input"))
    out = write_run(tmp_path, run)
    _, lines = _report(out, capsys)
    assert len(lines) == 60 and any("--all" in line for line in lines) and lines[-1].startswith("9:58 end:")
    assert "A device that is not the board was used." in lines[2]
    assert len(_report(out, capsys, "--all")[1]) > 100


def test_a_folder_that_is_not_there_is_exit_2(tmp_path):
    done = subprocess.run([sys.executable, "-m", "src.farm.measure.report", str(tmp_path / "none")],
                          capture_output=True, text=True, cwd=Path(__file__).parents[2], timeout=60)
    assert done.returncode == 2 and "not a folder" in done.stderr
