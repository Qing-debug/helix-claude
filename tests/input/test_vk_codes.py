"""The bot's virtual-key tables: their values, and that they live in a pure module, so the offline checkers never
import listener.py (W0-4)."""
import string
import subprocess
import sys
from pathlib import Path

import pytest

from src.input.harness import analyze, listener, vk_codes
from src.input.protocol import Key

REPO = Path(__file__).resolve().parents[2]

LISTENER = "src.input.harness.listener"


def _loaded_after_importing(module: str) -> set[str]:
    """The names in `sys.modules` of a fresh interpreter that did nothing but `import src.input.harness.<module>`.

    A child process, because this process has already imported the listener. `-I` drops the current directory from
    `sys.path`, so the repo root is added by hand. It sees every way a module can be reached (`from x import listener`,
    a relative import, an import inside a function that runs at import time), which a scan of the source does not.
    """
    code = ("import sys; sys.path.insert(0, sys.argv[1]); import src.input.harness." + module
            + "; print('\\n'.join(sys.modules))")
    done = subprocess.run([sys.executable, "-I", "-c", code, str(REPO)], capture_output=True, text=True, timeout=120,
                          check=True)
    return set(done.stdout.split())


def test_every_key_has_its_windows_code():
    # learn.microsoft.com/en-us/windows/win32/inputdev/virtual-key-codes; the punctuation row is the US layout's
    codes = {Key.LEFT: 0x25, Key.UP: 0x26, Key.RIGHT: 0x27, Key.DOWN: 0x28, Key.SPACE: 0x20, Key.TAB: 0x09,
             Key.ENTER: 0x0D, Key.ESC: 0x1B, Key.SHIFT: 0xA0, Key.CTRL: 0xA2, Key.ALT: 0xA4,
             Key.PAGE_UP: 0x21, Key.PAGE_DOWN: 0x22, Key.END: 0x23, Key.HOME: 0x24, Key.INSERT: 0x2D, Key.DELETE: 0x2E,
             Key.SEMICOLON: 0xBA, Key.EQUALS: 0xBB, Key.COMMA: 0xBC, Key.MINUS: 0xBD, Key.PERIOD: 0xBE, Key.SLASH: 0xBF,
             Key.GRAVE: 0xC0, Key.LEFT_BRACKET: 0xDB, Key.BACKSLASH: 0xDC, Key.RIGHT_BRACKET: 0xDD, Key.QUOTE: 0xDE}
    codes |= {Key[letter]: ord(letter) for letter in string.ascii_uppercase}
    codes |= {Key[f"N{digit}"]: ord(digit) for digit in string.digits}
    codes |= {Key[f"F{n}"]: 0x6F + n for n in range(1, 12)}
    assert vk_codes.VK_BY_KEY == codes
    assert len(set(codes.values())) == 75


def test_only_the_seven_old_keys_are_swallowed():
    # BOT_VKS is what the listener blocks for a whole soak: with the whole table in it the PC's keyboard would be dead
    old = (Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN, Key.E, Key.ALT, Key.SPACE)
    assert vk_codes.BOT_VKS == {vk_codes.VK_BY_KEY[k] for k in old}
    assert len(vk_codes.BOT_VKS) == 7
    assert len(vk_codes.VK_BY_KEY) == 75
    assert not listener.should_block(vk_codes.VK_BY_KEY[Key.Q], True)


def test_the_tables_are_one_object_under_every_name():
    assert listener.VK_BY_KEY is vk_codes.VK_BY_KEY
    assert listener.BOT_VKS is vk_codes.BOT_VKS
    assert analyze.VK_BY_KEY is vk_codes.VK_BY_KEY
    assert analyze.BOT_VKS is vk_codes.BOT_VKS


@pytest.mark.parametrize("module", ["analyze", "realism", "vk_codes", "constants", "command_mix"])
def test_the_offline_checkers_do_not_load_the_listener(module):
    assert LISTENER not in _loaded_after_importing(module)


@pytest.mark.parametrize("module", ["analyze", "vk_codes", "constants"])
def test_these_load_no_windows_api(module):
    # realism is left out: it imports numpy, which loads ctypes
    assert "ctypes" not in _loaded_after_importing(module)
