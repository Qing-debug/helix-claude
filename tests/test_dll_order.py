"""The repo-root conftest.py loads System32's msvcp140.dll before winrt does (its docstring says why)."""
import ctypes
import importlib.util
import os
import sys
from ctypes import wintypes
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows DLL loading")

SYSTEM_MSVCP = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "msvcp140.dll")
CONFTEST = Path(__file__).resolve().parents[1] / "conftest.py"


def _loaded_msvcp140() -> list[str]:
    """Paths of the modules named exactly msvcp140.dll in this process (numpy's msvcp140-<hash>.dll is another name)."""
    kernel32 = ctypes.WinDLL("kernel32")
    psapi = ctypes.WinDLL("psapi")
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    psapi.EnumProcessModules.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD,
                                         ctypes.POINTER(wintypes.DWORD)]
    psapi.GetModuleFileNameExW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
    process = kernel32.GetCurrentProcess()
    modules = (wintypes.HMODULE * 4096)()
    needed = wintypes.DWORD()
    assert psapi.EnumProcessModules(process, modules, ctypes.sizeof(modules), ctypes.byref(needed))
    paths = []
    for module in modules[: needed.value // ctypes.sizeof(wintypes.HMODULE)]:
        name = ctypes.create_unicode_buffer(1024)
        psapi.GetModuleFileNameExW(process, module, name, len(name))
        if os.path.basename(name.value).lower() == "msvcp140.dll":
            paths.append(os.path.normcase(name.value))
    return paths


@pytest.mark.skipif(not os.path.isfile(SYSTEM_MSVCP), reason="no VC++ redistributable in System32")
def test_winrt_shares_the_system_msvcp140():
    from winrt.windows.devices.radios import Radio  # noqa: F401  (the import tests/input/test_faults.py:11 makes)

    assert _loaded_msvcp140() == [os.path.normcase(SYSTEM_MSVCP)]


def test_the_root_conftest_does_not_need_the_systemroot_variable(monkeypatch):
    monkeypatch.delenv("SystemRoot")
    spec = importlib.util.spec_from_file_location("conftest_without_systemroot", CONFTEST)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))  # a KeyError here would abort every pytest session
