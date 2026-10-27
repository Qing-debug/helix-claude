"""Load System32's msvcp140.dll before any test imports winrt, so torch can load in the same pytest process.

winrt-runtime ships an older msvcp140.dll (14.29) in site-packages/winrt. Windows gives every later DLL that asks for
msvcp140.dll the copy already loaded, whatever folder it came from, and torch's c10.dll (linked with MSVC 14.42) fails
to initialise against 14.29: `import torch` after a winrt import raises WinError 1114. tests/input/test_faults.py
imports winrt while pytest collects, before tests/rune_solver, so without this every torch test in a full run fails.
With System32's copy (the installed VC++ redistributable, the one torch loads on its own) in first, winrt and torch
share it. pytest loads this file before collecting (the root is pytest.ini's folder, so it is the default
--confcutdir). It costs about 1 ms and does nothing off Windows or without that file. tests/test_dll_order.py checks
it. Why it is the one conftest: tests/CLAUDE.md.
"""
import os
import sys

if sys.platform == "win32":
    import ctypes

    _SYSTEM_MSVCP = os.path.join(os.environ["SystemRoot"], "System32", "msvcp140.dll")
    if os.path.isfile(_SYSTEM_MSVCP):
        ctypes.WinDLL(_SYSTEM_MSVCP)
