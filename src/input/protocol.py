"""Wire protocol version 2, PC side. Pure: no I/O. Mirrors firmware/Helix_BLE/protocol.h.

A schedule is a list of `Step`s, each with the mask of the keys that are down after it; on the wire each step is one
key event (`DOWN_BIT` | key code). Frozen for every later version, so that any PC can name any board as too old or too
new: the first four bytes of a command (ver, op, seq) and the whole REJECTED answer.

All multi-byte fields are little-endian. Shared golden vectors: firmware/test/vectors.json.
"""
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from enum import IntEnum, IntFlag

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

VER = 2
OP_PLAY, OP_RELEASE_ALL, OP_PING = 0x01, 0x02, 0x03
KIND_ACCEPTED, KIND_DONE, KIND_REJECTED, KIND_PONG = 0x81, 0x82, 0x83, 0x84

DOWN_BIT = 0x80  # of a step's event byte: the key goes down; clear: it goes up
MOD_MIN = 0x78  # the key code of modifier bit 0 (left Ctrl)

MAX_STEPS = 16
MAX_KEYS_DOWN = 6  # places for keys in a HID keyboard report; the modifiers have their own byte
MAX_STEP_DELTA = 65_535  # u16 field; PC-side per-step cap (PA-adj1-D2)
MAX_TOTAL_DELTA = 100_000  # 10 s in 100 us units
_FAIL_STEP_NONE = 0xFF

_HEADER = struct.Struct("<BBH")  # ver, op/kind, seq
_STEP = struct.Struct("<HB")  # delta_100us, event
_ACCEPTED = struct.Struct("<BBHI")
_DONE_HEAD = struct.Struct("<BBHBBhIB")  # ... status, fail_step, rc, t0_us, n
_REJECTED = struct.Struct("<BBHB")
_PONG = struct.Struct("<BBHHHHHBI")


def play_len(n_steps: int) -> int:
    """Bytes in a PLAY command of `n_steps` steps: header, step count byte, steps. play_len(MAX_STEPS) is protocol.h MAX_CMD."""
    return _HEADER.size + 1 + _STEP.size * n_steps


class DoneStatus(IntEnum):
    """DONE `status` (protocol.h `DoneStatus`). `Done.status` stays the raw int, so an unknown status still decodes."""
    OK = 0
    NOTIFY_FAILED = 1
    DISCONNECTED = 2
    ABORTED = 3


class RejectReason(IntEnum):
    """REJECTED `reason` (protocol.h `Reject`). `Rejected.reason` stays the raw int. QUEUE_FULL and HID_NOT_SUBSCRIBED
    come from the board's write handler and executor, never from its parser."""
    BAD_VERSION = 1
    BAD_LENGTH = 2
    BAD_SCHEDULE = 3
    QUEUE_FULL = 4
    UNKNOWN_OP = 5
    HID_NOT_SUBSCRIBED = 6


class Key(IntFlag):
    """The keys the bot can send, one bit each; a set of keys that are down is a mask of them.

    Append only: saved runs hold these numbers. Left out on purpose: F12 (it ends the run), Windows, Menu and Print
    Screen (they open windows and take the focus), Caps, Num and Scroll Lock (they stay switched after the run). A mask
    can be wider than 64 bits, so never put one into a numpy array. For a key's name use `key_name`, not `.name`."""
    LEFT = 1
    RIGHT = 2
    UP = 4
    DOWN = 8
    E = 16
    ALT = 32
    SPACE = 64
    A = 1 << 7
    B = 1 << 8
    C = 1 << 9
    D = 1 << 10
    F = 1 << 11
    G = 1 << 12
    H = 1 << 13
    I = 1 << 14
    J = 1 << 15
    K = 1 << 16
    L = 1 << 17
    M = 1 << 18
    N = 1 << 19
    O = 1 << 20
    P = 1 << 21
    Q = 1 << 22
    R = 1 << 23
    S = 1 << 24
    T = 1 << 25
    U = 1 << 26
    V = 1 << 27
    W = 1 << 28
    X = 1 << 29
    Y = 1 << 30
    Z = 1 << 31
    N0 = 1 << 32
    N1 = 1 << 33
    N2 = 1 << 34
    N3 = 1 << 35
    N4 = 1 << 36
    N5 = 1 << 37
    N6 = 1 << 38
    N7 = 1 << 39
    N8 = 1 << 40
    N9 = 1 << 41
    F1 = 1 << 42
    F2 = 1 << 43
    F3 = 1 << 44
    F4 = 1 << 45
    F5 = 1 << 46
    F6 = 1 << 47
    F7 = 1 << 48
    F8 = 1 << 49
    F9 = 1 << 50
    F10 = 1 << 51
    F11 = 1 << 52
    CTRL = 1 << 53
    SHIFT = 1 << 54
    TAB = 1 << 55
    ENTER = 1 << 56
    ESC = 1 << 57
    INSERT = 1 << 58
    DELETE = 1 << 59
    HOME = 1 << 60
    END = 1 << 61
    PAGE_UP = 1 << 62
    PAGE_DOWN = 1 << 63
    MINUS = 1 << 64
    EQUALS = 1 << 65
    LEFT_BRACKET = 1 << 66
    RIGHT_BRACKET = 1 << 67
    BACKSLASH = 1 << 68
    SEMICOLON = 1 << 69
    QUOTE = 1 << 70
    GRAVE = 1 << 71
    COMMA = 1 << 72
    PERIOD = 1 << 73
    SLASH = 1 << 74


# The key code of a PLAY step: the HID usage of page 0x07 (0x04 to 0x65), or MOD_MIN + n for modifier bit n.
CODE_BY_KEY: dict[Key, int] = {
    Key.LEFT: 0x50, Key.RIGHT: 0x4F, Key.UP: 0x52, Key.DOWN: 0x51, Key.E: 0x08, Key.ALT: 0x7A, Key.SPACE: 0x2C,
    Key.A: 0x04, Key.B: 0x05, Key.C: 0x06, Key.D: 0x07, Key.F: 0x09, Key.G: 0x0A, Key.H: 0x0B, Key.I: 0x0C, Key.J: 0x0D,
    Key.K: 0x0E, Key.L: 0x0F, Key.M: 0x10,
    Key.N: 0x11, Key.O: 0x12, Key.P: 0x13, Key.Q: 0x14, Key.R: 0x15, Key.S: 0x16, Key.T: 0x17, Key.U: 0x18, Key.V: 0x19,
    Key.W: 0x1A, Key.X: 0x1B, Key.Y: 0x1C, Key.Z: 0x1D,
    Key.N1: 0x1E, Key.N2: 0x1F, Key.N3: 0x20, Key.N4: 0x21, Key.N5: 0x22, Key.N6: 0x23, Key.N7: 0x24, Key.N8: 0x25,
    Key.N9: 0x26, Key.N0: 0x27,
    Key.F1: 0x3A, Key.F2: 0x3B, Key.F3: 0x3C, Key.F4: 0x3D, Key.F5: 0x3E, Key.F6: 0x3F, Key.F7: 0x40, Key.F8: 0x41,
    Key.F9: 0x42, Key.F10: 0x43, Key.F11: 0x44,
    Key.CTRL: 0x78, Key.SHIFT: 0x79, Key.TAB: 0x2B, Key.ENTER: 0x28, Key.ESC: 0x29,
    Key.INSERT: 0x49, Key.DELETE: 0x4C, Key.HOME: 0x4A, Key.END: 0x4D, Key.PAGE_UP: 0x4B, Key.PAGE_DOWN: 0x4E,
    Key.MINUS: 0x2D, Key.EQUALS: 0x2E, Key.LEFT_BRACKET: 0x2F, Key.RIGHT_BRACKET: 0x30, Key.BACKSLASH: 0x31,
    Key.SEMICOLON: 0x33, Key.QUOTE: 0x34, Key.GRAVE: 0x35, Key.COMMA: 0x36, Key.PERIOD: 0x37, Key.SLASH: 0x38,
}
_ALL_KEYS = sum(CODE_BY_KEY)
_MODIFIERS = sum(key for key, code in CODE_BY_KEY.items() if code >= MOD_MIN)

BOARD_PNP: tuple[int, int, int] = (1, 0x02E5, 0x0000)  # source, vendor, product (protocol.h `identity`)

# A key's name is its member name, except the digits: "1", never "N1".
_KEY_BY_NAME: dict[str, Key] = {
    name[1:] if name[0] == "N" and name[1:].isdigit() else name: key for name, key in Key.__members__.items()}
_NAME_BY_KEY: dict[Key, str] = {key: name for name, key in _KEY_BY_NAME.items()}


def key_from_name(name: str) -> Result[Key, str]:
    """The key of a name a person may have typed ("Q", "1", "ctrl")."""
    wanted = name.strip().upper()
    if wanted == "F12":
        return Failure("unknown key 'F12': F12 ends the run and cannot be used")
    key = _KEY_BY_NAME.get(wanted)
    return Failure(f"unknown key '{name.strip()}'") if key is None else Success(key)


def key_name(key: Key) -> str:
    """The reverse of `key_from_name`, for exactly one key; ValueError for none or several."""
    name = _NAME_BY_KEY.get(key)
    if name is None:
        raise ValueError(f"key_name needs exactly one key, got {key!r}")
    return name


@dataclass(frozen=True)
class MoveKeys:
    """The keys of a character class's own moves. Which of them a class needs follows from its moves."""
    jump: Key = Key.ALT
    teleport: Key | None = Key.E  # None: the class has no teleport
    up: Key | None = None  # the key of an up jump that has one of its own, or of the skill that serves as one


@dataclass(frozen=True)
class Step:
    delta_100us: int
    mask: Key


@dataclass(frozen=True)
class Accepted:
    seq: int
    t0_us: int


@dataclass(frozen=True)
class Done:
    seq: int
    status: int
    fail_step: int | None
    rc: int
    t0_us: int
    late_us: tuple[int, ...]


@dataclass(frozen=True)
class Rejected:
    seq: int
    reason: int
    board_ver: int = VER  # the wire version of the board that refused


@dataclass(frozen=True)
class Pong:
    seq: int
    itvl_units: int
    latency: int
    timeout_units: int
    mtu: int
    bonded: bool
    encrypted: bool
    authenticated: bool
    subscribed: bool  # flags bit3
    board_us: int


def validate_schedule(steps: Sequence[Step]) -> Result[None, str]:
    """Return the first failure, in this order: (1) step count; (2) per step: unknown key, per-step delta, exactly one
    key changed, at most six keys down (modifiers not counted); (3) last mask; (4) total delta. The board checks its
    events by the same rules (protocol.h `parse`); there "exactly one key" reads: no down of a key that is down, no up
    of a key that is up."""
    n = len(steps)
    if not 1 <= n <= MAX_STEPS:
        return Failure(f"step count {n} outside 1..{MAX_STEPS}")
    prev = 0
    total = 0
    for i, s in enumerate(steps):
        mask = int(s.mask)
        if mask & ~_ALL_KEYS:
            return Failure(f"step {i}: unknown key in mask {mask:#x}")
        if not 0 <= s.delta_100us <= MAX_STEP_DELTA:
            return Failure(f"step {i}: per-step delta {s.delta_100us} outside 0..{MAX_STEP_DELTA}")
        changed = prev ^ mask
        if changed == 0 or changed & (changed - 1):
            return Failure(f"step {i}: must change exactly one key, changed mask {changed:#x}")
        if (mask & ~_MODIFIERS).bit_count() > MAX_KEYS_DOWN:
            return Failure(f"step {i}: more than six keys down at once (modifiers not counted), mask {mask:#x}")
        prev = mask
        total += s.delta_100us
    if prev != 0:
        return Failure(f"last mask must be 0 (closed schedule), got {prev:#x}")
    if total > MAX_TOTAL_DELTA:
        return Failure(f"total delta {total} exceeds {MAX_TOTAL_DELTA} (10 s)")
    return Success(None)


def encode_play(seq: int, steps: Sequence[Step]) -> Result[bytes, str]:
    checked = validate_schedule(steps)
    if not is_successful(checked):
        return Failure(checked.failure())
    body = b""
    prev = Key(0)
    for s in steps:
        changed = Key(prev ^ s.mask)  # exactly one key: checked above
        body += _STEP.pack(s.delta_100us, CODE_BY_KEY[changed] | (DOWN_BIT if s.mask & changed else 0))
        prev = s.mask
    return Success(_HEADER.pack(VER, OP_PLAY, seq & 0xFFFF) + bytes([len(steps)]) + body)


def encode_release_all(seq: int) -> bytes:
    return _HEADER.pack(VER, OP_RELEASE_ALL, seq & 0xFFFF)


def encode_ping(seq: int) -> bytes:
    return _HEADER.pack(VER, OP_PING, seq & 0xFFFF)


def decode_notification(data: bytes) -> Result[Accepted | Done | Rejected | Pong, str]:
    if len(data) < _HEADER.size:
        return Failure(f"notification too short: {len(data)} bytes")
    ver, kind, seq = _HEADER.unpack_from(data)
    if kind == KIND_REJECTED and len(data) == _REJECTED.size:  # the same in every version: it names the board's
        return Success(Rejected(seq, _REJECTED.unpack(data)[3], ver))
    if ver != VER:
        return Failure(f"unsupported notification version {ver}")
    if kind == KIND_ACCEPTED:
        if len(data) != _ACCEPTED.size:
            return Failure(f"ACCEPTED must be {_ACCEPTED.size} bytes, got {len(data)}")
        return Success(Accepted(seq, _ACCEPTED.unpack(data)[3]))
    if kind == KIND_DONE:
        if len(data) < _DONE_HEAD.size:
            return Failure(f"DONE too short: {len(data)} bytes")
        _, _, _, status, fail_step, rc, t0_us, n = _DONE_HEAD.unpack_from(data)
        if len(data) != _DONE_HEAD.size + 2 * n:
            return Failure(f"DONE with n={n} must be {_DONE_HEAD.size + 2 * n} bytes, got {len(data)}")
        late = struct.unpack_from(f"<{n}H", data, _DONE_HEAD.size)
        return Success(Done(seq, status, None if fail_step == _FAIL_STEP_NONE else fail_step, rc, t0_us, late))
    if kind == KIND_REJECTED:
        return Failure(f"REJECTED must be {_REJECTED.size} bytes, got {len(data)}")
    if kind == KIND_PONG:
        if len(data) != _PONG.size:
            return Failure(f"PONG must be {_PONG.size} bytes, got {len(data)}")
        _, _, _, itvl, latency, timeout, mtu, flags, board_us = _PONG.unpack(data)
        return Success(Pong(seq, itvl, latency, timeout, mtu, bool(flags & 1), bool(flags & 2), bool(flags & 4),
                            bool(flags & 8), board_us))
    return Failure(f"unknown notification kind {kind:#x}")


def transitions(steps: Sequence[Step]) -> list[tuple[int, Key, bool]]:
    """(t_100us_from_start, key, is_down) per key change, in order. Exactly one per step in a valid schedule."""
    out: list[tuple[int, Key, bool]] = []
    prev = Key(0)
    t = 0
    for s in steps:
        t += s.delta_100us
        changed = int(prev ^ s.mask) & _ALL_KEYS
        while changed:  # by set bit, lowest first, not a loop over all 75 keys: the route view calls this per sent move
            bit = changed & -changed
            out.append((t, Key(bit), bool(s.mask & bit)))
            changed ^= bit
        prev = s.mask
    return out
