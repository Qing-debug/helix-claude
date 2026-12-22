"""Runs the sketch itself on the PC (firmware/test/executor_sim.cpp): start-up and identity, then the executor.

The C++ program includes Helix_BLE.ino whole, over the stand-ins for its libraries in firmware/test/stubs/, and plays
200,000 random scenarios (PLAYs, releases, refused notifies, a lost link, a full queue) against the rules of spec DES-B4
2.5: no key stays down, every report is right and on time, every command gets one answer. The other host tests cover only
the headers, so without this one a wrong line in the sketch is seen by nobody until it is on the board.

One thread and a made-up clock: it does not show the real Bluetooth stack or two tasks running at the same time.
Slow (a g++ build and the run); skipped without g++, as tests/input/test_firmware_host.py is.
"""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

FIRMWARE = Path(__file__).resolve().parents[2] / "firmware"
TEST = FIRMWARE / "test"


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("g++") is None, reason="g++ is not on PATH (firmware/README.md, 'Host tests')")
def test_the_sketch_runs_on_the_pc_and_leaves_no_key_down(tmp_path):
    exe = tmp_path / ("executor_sim.exe" if sys.platform == "win32" else "executor_sim")
    build = ["g++", "-std=c++17", "-O2", "-Wall", "-Werror", f"-I{TEST / 'stubs'}", f"-I{FIRMWARE / 'Helix_BLE'}",
             str(TEST / "executor_sim.cpp"), "-o", str(exe)]
    built = subprocess.run(build, capture_output=True, text=True, timeout=300)
    assert built.returncode == 0, built.stderr
    ran = subprocess.run([str(exe)], capture_output=True, text=True, timeout=300)
    assert ran.returncode == 0 and "ALL PASS" in ran.stdout, ran.stdout + ran.stderr
