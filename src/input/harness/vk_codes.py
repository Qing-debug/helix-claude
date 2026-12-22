"""The Windows virtual-key codes of the bot's keys (C2), as plain data.

listener.py and the offline checkers (analyze.py, and realism.py through it) both use these. They live here, not in
listener.py, because listener.py calls ctypes.WinDLL at import time and the offline checkers must import without
touching Windows (W0-4).
"""
from src.input.protocol import Key

# The Windows VK each key arrives as in the LL hook (learn.microsoft.com/en-us/windows/win32/inputdev/virtual-key-codes;
# read back from the dev PC's layout with MapVirtualKeyExW, 2026-12-22).
VK_BY_KEY: dict[Key, int] = {
    Key.LEFT: 0x25, Key.RIGHT: 0x27, Key.UP: 0x26, Key.DOWN: 0x28, Key.E: 0x45, Key.SPACE: 0x20,
    Key.A: 0x41, Key.B: 0x42, Key.C: 0x43, Key.D: 0x44, Key.F: 0x46, Key.G: 0x47, Key.H: 0x48, Key.I: 0x49, Key.J: 0x4A,
    Key.K: 0x4B, Key.L: 0x4C, Key.M: 0x4D,
    Key.N: 0x4E, Key.O: 0x4F, Key.P: 0x50, Key.Q: 0x51, Key.R: 0x52, Key.S: 0x53, Key.T: 0x54, Key.U: 0x55, Key.V: 0x56,
    Key.W: 0x57, Key.X: 0x58, Key.Y: 0x59, Key.Z: 0x5A,
    Key.N0: 0x30, Key.N1: 0x31, Key.N2: 0x32, Key.N3: 0x33, Key.N4: 0x34, Key.N5: 0x35, Key.N6: 0x36, Key.N7: 0x37,
    Key.N8: 0x38, Key.N9: 0x39,
    Key.F1: 0x70, Key.F2: 0x71, Key.F3: 0x72, Key.F4: 0x73, Key.F5: 0x74, Key.F6: 0x75, Key.F7: 0x76, Key.F8: 0x77,
    Key.F9: 0x78, Key.F10: 0x79, Key.F11: 0x7A,
    Key.ALT: 0xA4,  # VK_LMENU (left Alt; arrives as WM_SYSKEYDOWN/UP)
    Key.CTRL: 0xA2, Key.SHIFT: 0xA0, Key.TAB: 0x09, Key.ENTER: 0x0D, Key.ESC: 0x1B,
    Key.INSERT: 0x2D, Key.DELETE: 0x2E, Key.HOME: 0x24, Key.END: 0x23, Key.PAGE_UP: 0x21, Key.PAGE_DOWN: 0x22,
    # The punctuation holds for the US layout (0409) only, everything above for any QWERTY layout.
    Key.MINUS: 0xBD, Key.EQUALS: 0xBB, Key.LEFT_BRACKET: 0xDB, Key.RIGHT_BRACKET: 0xDD, Key.BACKSLASH: 0xDC,
    Key.SEMICOLON: 0xBA, Key.QUOTE: 0xDE, Key.GRAVE: 0xC0, Key.COMMA: 0xBC, Key.PERIOD: 0xBE, Key.SLASH: 0xBF,
}
# The keys the listener's hook swallows (`should_block`), so only the soak's own seven, not every key the bot can press:
# built from the whole table it would switch off the PC's keyboard for as long as a soak runs.
BOT_VKS: frozenset[int] = frozenset(
    VK_BY_KEY[key] for key in (Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN, Key.E, Key.ALT, Key.SPACE))
