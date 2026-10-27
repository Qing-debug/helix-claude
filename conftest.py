"""Two things that must happen before any test imports winrt or ultralytics.

1. Load System32's msvcp140.dll before any test imports winrt, so torch can load in the same pytest process.

winrt-runtime ships an older msvcp140.dll (14.29) in site-packages/winrt. Windows gives every later DLL that asks for
msvcp140.dll the copy already loaded, whatever folder it came from, and torch's c10.dll (linked with MSVC 14.42) fails
to initialise against 14.29: `import torch` after a winrt import raises WinError 1114. tests/input/test_faults.py
imports winrt while pytest collects, before tests/rune_solver, so without this every torch test in a full run fails.
With System32's copy (the installed VC++ redistributable, the one torch loads on its own) in first, winrt and torch
share it. pytest loads this file before collecting (the root is pytest.ini's folder, so it is the default
--confcutdir). It costs about 1 ms and does nothing off Windows or without that file. tests/test_dll_order.py checks
it, and that a missing SystemRoot variable falls back to C:/Windows instead of raising KeyError (which would abort the
session before any test ran). Why it is the one conftest: tests/CLAUDE.md.

2. Point YOLO_CONFIG_DIR at a temp folder, removed when the run ends. ultralytics reads it once, at its first import, and
otherwise writes settings.json and a font cache into the user profile (%APPDATA%/Ultralytics); the detector tests load
the real models in this process, so the variable has to be set here, not in a test. A value already set in the
environment is kept. tests/test_yolo_config_dir.py checks it.
"""
import atexit
import os
import shutil
import sys
import tempfile

if sys.platform == "win32":
    import ctypes

    _SYSTEM_MSVCP = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "msvcp140.dll")
    if os.path.isfile(_SYSTEM_MSVCP):
        ctypes.WinDLL(_SYSTEM_MSVCP)

if "YOLO_CONFIG_DIR" not in os.environ:
    _yolo_config_dir = tempfile.mkdtemp(prefix="helix-yolo-")
    atexit.register(shutil.rmtree, _yolo_config_dir, ignore_errors=True)
    os.environ["YOLO_CONFIG_DIR"] = _yolo_config_dir
