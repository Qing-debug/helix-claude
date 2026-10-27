# tests

## Layout

- Mirrors `src/`: `tests/controller`, `tests/input`, `tests/route`, `tests/rune_solver`, plus three root-level files: `tests/test_smoke.py`; `tests/test_dll_order.py`, which exists because winrt's old `msvcp140.dll` breaks `import torch` when it loads first, and fails if the root `conftest.py` stops loading System32's copy ahead of it (see Traps); and `tests/test_yolo_config_dir.py`, which checks the temp `YOLO_CONFIG_DIR` the same conftest sets (see Traps). Shared data in `tests/fixtures/` (`fossil_foundry_2.csv`, `ff2_terrain.json`).
- No `__init__.py` and no `conftest.py` anywhere under `tests/`; the one conftest is the repo-root `conftest.py` (see Traps), which holds no fixtures. pytest puts each test file's directory on `sys.path`, so basenames must be unique across `tests/` (plan hard rule 8) and helpers are imported flat (`from input_fakes import ...`; the fakes are described in `src/input/CLAUDE.md`).

## Speed

- The `slow` marker (`pytest.ini`, with `--strict-markers`) is for tests of about 0.5 s or more and subprocess tests: 43 today, 42 in `tests/input` and one in `tests/route` (`test_detection_check.py`, the `python -I` import proof). `python -m pytest --collect-only -m slow -q` gives the count. `python -m pytest -m "not slow"` is the fast loop; `tools/check.py` runs it and `tools/check.py --full` runs everything (times in the root CLAUDE.md).
- `tests/controller` takes about 1.5 s and `tests/route` about 5 s; nearly all the rest of the full run is `tests/input`.

## Traps

- Patch the module where the code under test looks the name up. `_clock` and `_sleep` are separate globals in several modules, so the probe tests patch each one: the `clock` fixture (test_probe.py:221-228) sets them on `soak`, `input_layer` and `probe`, and patches `soak._process_names`. A move that leaves a re-export behind makes such a patch miss without any error; `tests/input/test_guard_targets.py` pins the harness names that are patched and the module each must be defined in.
- The 10 skips are the wire-only rejects in `tests/input/test_protocol.py` (marked at :71, reason at :45): the PC never builds such a frame. They do run, in `firmware/test/test_protocol.cpp`, which `tests/input/test_firmware_host.py` builds and runs with g++ (slow; skipped if g++ is not on PATH).
- `tests/input/test_guard_targets.py` is skipped off Windows; `tests/route/test_import_rules.py` reads the `src/route` sources as text (AST) and imports no `src` module.
- winrt and torch in one process: winrt-runtime ships an old `msvcp140.dll` (14.29), and whichever copy loads first serves the whole process, so `import torch` after any winrt import (tests/input/test_faults.py:11, faults.py:44) fails with WinError 1114 on `c10.dll`. The repo-root `conftest.py` loads System32's copy before collection; `tests/test_dll_order.py` fails if winrt's copy gets in first (it also runs the conftest with `SystemRoot` unset: the conftest falls back to `C:\Windows` rather than raise `KeyError` and abort the session). Torch tests import torch in-process; don't add a child process or a torch-importing conftest for this. `pytest --noconftest` brings the failure back.
- ultralytics writes `settings.json` and a font cache into `%APPDATA%/Ultralytics` when it is first imported, and reads `YOLO_CONFIG_DIR` only then. The repo-root `conftest.py` sets that variable to a folder under the temp directory (removed at exit; a value already in the environment is kept), so the detector tests, which load the real models in the pytest process, leave the user profile alone. A test cannot set it itself: an earlier test may already have imported ultralytics. `tests/test_yolo_config_dir.py` checks it.

## basedpyright baseline

- `basedpyright` (a `tools/check.py` step) reports only errors that are not in `.basedpyright/baseline.json` (146 entries when this was written). Its `include` in `pyproject.toml` is `src` plus `tests/input/input_fakes.py`.
- When you fix a baselined error, a plain `basedpyright` run rewrites the baseline smaller: commit the rewritten file with your change (`tools/check.py` warns while it is uncommitted).
- When code with a baselined error moves to another file, run `basedpyright --writebaseline` (it exits 1 even though it wrote) and check that the entry count did not rise. Don't use `--writebaseline` to hide a new error.
