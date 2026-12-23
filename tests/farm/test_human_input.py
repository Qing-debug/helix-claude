"""A person at the PC ends the run (`src/farm/human_input.py`, DES-B6b unit 1). No test hears the real mouse or keyboard:
the watch gets a scripted `RawSource`, and `WindowsRawSource` gets a stand-in for Windows' raw input (`Windows`), only its
message queue is the real one. So nothing here opens a window or registers for input, and typing on the PC changes nothing.
"""

import ctypes
import random
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from returns.result import Success

from src.farm import human_input
from src.farm.human_input import HumanInputWatch, RawEvent, RawSource, WindowsRawSource, is_board
from src.farm.safety import SafetyMonitor, StopCause, WatchName

BOARD = (r"\\?\HID#{00001812-0000-1000-8000-00805f9b34fb}_Dev_VID&0102e5_PID&0000_REV&0210_1020ba4e2771&Col01"
         r"#a&1f&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}")
BOARD_MEDIA = BOARD.replace("Col01", "Col02")
OLD_BOARD = BOARD.replace("0102e5", "0205ac").replace("PID&0000", "PID&820a")  # as Windows lists it until the new pairing
BLE_MOUSE = BOARD.replace("0102e5", "02046d").replace("PID&0000", "PID&b034")
USB_KEYBOARD = r"\\?\HID#VID_046D&PID_C31C&MI_00#8&2&0&0000#{884b96c3-56ef-11d1-bc8c-00a0c91405dd}"
USB_MOUSE = r"\\?\HID#VID_046D&PID_C077#7&3&0&0000#{378de44c-56ef-11d1-bc8c-00a0c91405dd}"

KEYBOARD = "Someone used the keyboard of this PC."
MOUSE = "Someone used the mouse of this PC."
MEDIA = "Someone used the volume or media keys of this PC."
UNNAMED = "Something that is not the Helix board gave input to this PC."
STOPPED = "The watch for a person at the PC stopped working."
NOT_ALLOWED = "Windows did not let Helix watch the mouse and keyboard."
NO_BOARD = "Windows does not list the Helix board as a keyboard under its own name. Pair it again."

HERE = [RawEvent("arrival", 1)]  # the board, device 1 in every script
WAIT_S = 5.0  # the most a test waits for a thread


class Monitor(SafetyMonitor):
    """Keeps what the watch says, in order; the log of the watch writes into the same list."""

    def __init__(self) -> None:
        self.beats = 0
        self.said: list[tuple[object, ...]] = []

    def beat(self, watch: WatchName) -> None:
        assert watch == "human-input"
        self.beats += 1

    def report(self, cause: StopCause, detail: str) -> None:
        self.said.append(("report", cause, detail))

    def hold(self, cause: StopCause, detail: str) -> None:
        self.said.append(("hold", cause, detail))

    def log(self, text: str, error: bool) -> None:
        self.said.append(("log", text, error))


def held(text: str) -> tuple[object, ...]:
    return "hold", StopCause.WATCH_DEAD, text


def touched(text: str) -> tuple[object, ...]:
    return "report", StopCause.HUMAN_INPUT, text


class Script(RawSource):
    """Hands out `batches` one by one, without waiting; then it waits like the real one. `names` is what Windows would
    answer at that moment."""

    def __init__(self, batches: Iterable[list[RawEvent]], names: dict[int, str | None] | None = None) -> None:
        self.names: dict[int, str | None] = {1: BOARD} if names is None else names
        self.batches = iter(batches)
        self.done = threading.Event()  # everything was handed out and worked on
        self.woken = threading.Event()
        self.closed = 0

    def open(self) -> None:
        pass

    def next(self, timeout_s: float) -> list[RawEvent] | None:
        for batch in self.batches:
            return batch
        self.done.set()
        return None if self.woken.wait(timeout_s) else []

    def name(self, device: int) -> str | None:
        return self.names.get(device)

    def close(self) -> None:
        self.closed += 1

    def wake(self) -> None:
        self.woken.set()


def watch_on(source: RawSource, log: Callable[[str, bool], None] | None = None) -> tuple[HumanInputWatch, Monitor]:
    monitor = Monitor()
    return HumanInputWatch(monitor, source=lambda: source, log=log or monitor.log), monitor


def hear(source: Script) -> tuple[HumanInputWatch, Monitor]:
    """Runs a script that begins with the board from start to end."""
    watch, monitor = watch_on(source)
    assert watch.start() == Success(None)
    assert source.done.wait(WAIT_S)
    watch.stop()
    return watch, monitor


def no_thread_left() -> bool:
    return all(thread.name != "human-input" for thread in threading.enumerate())


# --- whose input it is


@pytest.mark.parametrize(("name", "board"), [
    (BOARD, True), (BOARD_MEDIA, True), (BOARD.upper(), True), (BOARD.lower(), True),
    (OLD_BOARD, False), (BLE_MOUSE, False), (USB_KEYBOARD, False), (USB_MOUSE, False), ("", False),
    (r"\\?\HID#x_Dev_VID&0102e5_PID&0000_REV&0210#y", False)])  # our numbers, but no Bluetooth keyboard
def test_is_board(name, board):
    assert is_board(name) is board


@pytest.mark.parametrize(("name", "what", "f12", "sentence", "counted"), [
    (BOARD, "keyboard", False, None, 1),
    (BOARD, "keyboard", True, None, 1),
    (BOARD_MEDIA, "media", False, None, 0),
    (USB_KEYBOARD, "keyboard", False, KEYBOARD, 0),
    (USB_KEYBOARD, "keyboard", True, None, 0),  # F12 stops the run by the stop control, from any keyboard
    (USB_MOUSE, "mouse", False, MOUSE, 0),
    (USB_KEYBOARD, "media", False, MEDIA, 0),
    (OLD_BOARD, "keyboard", False, KEYBOARD, 0),
    (None, "mouse", False, UNNAMED, 0),
    (USB_MOUSE, None, False, UNNAMED, 0)])
def test_who_counts_as_a_person(name, what, f12, sentence, counted):
    for device in (0, 7):  # 0: Windows names no device (a touchpad, input made by a program); its name is asked all the same
        watch, monitor = hear(Script([HERE, [RawEvent("input", device, what, f12)]], {1: BOARD, device: name}))
        assert monitor.said == ([touched(sentence)] if sentence else [])
        assert watch.board_events() == counted


def test_the_last_keys_of_a_board_that_left_are_nobody():
    """The link broke: Windows says "removed" first and hands over the board's last keys after it, without a name. A run
    that ended with "somebody used this PC" for it could start again by itself."""
    names: dict[int, str | None] = {1: BOARD}
    key, no_name = RawEvent("input", 1, "keyboard"), RawEvent("input", 0, "mouse")

    def link_breaks() -> Iterator[list[RawEvent]]:
        yield HERE
        del names[1]
        yield [RawEvent("removal", 1), key, RawEvent("input", 0, "keyboard")]
        yield [no_name]  # the board has no mouse
        names[7] = USB_KEYBOARD
        yield [RawEvent("input", 7, "keyboard")]
        names[2] = BOARD
        yield [RawEvent("arrival", 2), RawEvent("input", 0, "keyboard")]
        names[3] = BOARD  # back under a new number before Windows says that the old one is gone
        yield [RawEvent("arrival", 3), RawEvent("removal", 2), RawEvent("input", 0, "keyboard")]

    _, monitor = hear(Script(link_breaks(), names))
    assert monitor.said == [touched(UNNAMED), touched(KEYBOARD), touched(UNNAMED), touched(UNNAMED)]


def test_devices_that_come_and_go_keep_their_names_apart():
    """300 made-up histories of plugging, unplugging and typing, where Windows gives the numbers 2 to 4 out again and does
    not always announce a device. A touch counts for the device that has the number at that moment."""
    rng = random.Random(286)
    for _ in range(300):
        names: dict[int, str | None] = {1: BOARD}
        expected: list[tuple[object, ...]] = []
        presses = 0

        def history(names=names, expected=expected) -> Iterator[list[RawEvent]]:
            nonlocal presses
            yield HERE
            for _ in range(rng.randrange(5, 25)):
                device = rng.randrange(2, 5)
                if device in names and rng.random() < 0.4:
                    del names[device]
                    yield [RawEvent("removal", device)]
                elif device not in names:
                    names[device] = rng.choice((BOARD, USB_KEYBOARD, USB_MOUSE))
                    if rng.random() < 0.7:
                        yield [RawEvent("arrival", device)]
                else:
                    what = rng.choice(("keyboard", "mouse"))
                    if names[device] != BOARD:
                        expected.append(touched(KEYBOARD if what == "keyboard" else MOUSE))
                    elif what == "keyboard":
                        presses += 1
                    yield [RawEvent("input", device, what)]

        watch, monitor = hear(Script(history(), names))
        assert monitor.said == expected
        assert watch.board_events() == presses


@pytest.mark.parametrize(("step_s", "batch"), [(0.25, []), (0.001, [RawEvent("input", 7, "mouse")])],
                         ids=["nobody there", "1000 events a second"])
def test_beats_four_or_five_times_a_second(monkeypatch, step_s, batch):
    """Fewer than one beat in 3 s would end the run; a beat per event would look for the agent's stop file each time."""
    clock = [50.0]
    monkeypatch.setattr(human_input, "_monotonic", lambda: clock[0])

    def ten_seconds() -> Iterator[list[RawEvent]]:
        yield HERE
        while clock[0] < 60.0:
            clock[0] += step_s
            yield batch

    _, monitor = hear(Script(ten_seconds()))
    assert 40 <= monitor.beats <= 52


# --- start and stop


def test_start_waits_for_a_board_that_comes_late():
    """200 other devices come and go meanwhile."""
    def late() -> Iterator[list[RawEvent]]:
        for device in range(100, 300):
            yield [RawEvent("arrival", device)]
            yield [RawEvent("removal", device)]
        time.sleep(0.2)
        yield HERE

    watch, monitor = watch_on(Script(late()))
    assert watch.start() == Success(None)
    watch.stop()
    assert monitor.said == [] and no_thread_left()


@pytest.mark.parametrize("name", [OLD_BOARD, USB_KEYBOARD])
def test_start_fails_without_the_board(monkeypatch, name):
    monkeypatch.setattr(human_input, "BOARD_S", 0.05)
    source = Script([HERE], {1: name})
    watch, monitor = watch_on(source)
    assert watch.start().failure() == NO_BOARD
    assert monitor.said == [held(NO_BOARD)]
    assert source.closed == 1 and no_thread_left()


def test_open_fails():
    class Refused(Script):
        def open(self) -> None:
            raise ctypes.WinError(87, "RegisterRawInputDevices: wrong parameter")

    source = Refused([HERE])
    watch, monitor = watch_on(source)
    assert watch.start().failure() == NOT_ALLOWED
    assert monitor.said == [held(NOT_ALLOWED), ("log", "OSError: [WinError 87] RegisterRawInputDevices: wrong parameter",
                                                True)]
    assert source.closed == 1 and no_thread_left()


def test_a_thread_that_hangs_blocks_neither_start_nor_stop(monkeypatch):
    monkeypatch.setattr(human_input, "OPEN_S", 0.05)
    monkeypatch.setattr(human_input, "END_S", 0.05)
    free = threading.Event()

    class HangsInOpen(Script):
        def open(self) -> None:
            free.wait(WAIT_S)

    class HangsInNext(Script):
        def next(self, timeout_s: float) -> list[RawEvent] | None:
            for batch in self.batches:
                return batch
            free.wait(WAIT_S)
            return None

    try:
        first, monitor = watch_on(HangsInOpen([HERE]))
        assert first.start().failure() == NOT_ALLOWED
        assert monitor.said[0] == held(NOT_ALLOWED) and [line[0] for line in monitor.said[1:]] == ["log", "log"]
        second, monitor = watch_on(HangsInNext([HERE]))
        assert is_successful(second.start())
        second.stop()
        second.stop()
        assert [line[0] for line in monitor.said] == ["log"]
    finally:
        free.set()  # or the threads would still be there in the next test


def breaks_after(*batches: list[RawEvent]) -> Iterator[list[RawEvent]]:
    yield from batches
    raise RuntimeError("no more messages")


def test_a_watch_that_breaks_tells_the_monitor_first():
    """Also when the log raises: a run nobody watches must not go on because of a full disk."""
    def full_disk(text: str, error: bool) -> None:
        raise OSError(28, "disk full")

    for log, lines in ((None, [("log", "RuntimeError: no more messages", True)]), (full_disk, [])):
        source = Script(breaks_after(HERE))
        watch, monitor = watch_on(source, log)
        watch.start()
        watch.stop()
        assert monitor.said == [held(STOPPED), *lines]
        assert source.closed == 1


def test_start_says_at_once_when_the_watch_breaks_before_the_board_is_there():
    watch, monitor = watch_on(Script(breaks_after()))
    began = time.monotonic()
    assert watch.start().failure() == STOPPED
    assert time.monotonic() - began < human_input.BOARD_S / 2
    watch.stop()
    assert monitor.said[0] == held(STOPPED) and held(NO_BOARD) not in monitor.said


def test_an_end_nobody_asked_for_is_a_dead_watch():
    source = Script([HERE])
    watch, monitor = watch_on(source)
    assert is_successful(watch.start())
    source.wake()  # not `stop`: the number of an ended thread, used by other code of the program
    deadline = time.monotonic() + WAIT_S
    while not monitor.said and time.monotonic() < deadline:
        time.sleep(0.005)
    assert monitor.said[0] == held(STOPPED)
    watch.stop()


def test_a_second_start_is_refused():
    """The events of the first start are spent: a second one would say Success and hear nothing."""
    source = Script([HERE])
    watch, monitor = hear(source)
    assert watch.start().failure() == STOPPED
    assert monitor.said[0] == held(STOPPED) and [line[0] for line in monitor.said[1:]] == ["log"]
    assert source.closed == 1 and no_thread_left()


def test_stop_without_start():
    watch, monitor = watch_on(Script([]))
    watch.stop()
    assert monitor.said == []


# --- Windows

ODD_KEY = 0xB6E3  # no real key has this code, so it cannot be in any text by chance
WM_QUIT, WM_DEVICE, WM_INPUT = 0x12, 0xFE, 0xFF
MOUSE_TYPE, KEYBOARD_TYPE, HID_TYPE = 0, 1, 2
FAILED = 0xFFFFFFFF


class Windows:
    """Stands in for user32: raw input is made up here (`inputs`: number → type, device, key code), and there is no window.
    The message queue is the real one, of the thread that calls."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        real = human_input._user32
        self.MsgWaitForMultipleObjectsEx = real.MsgWaitForMultipleObjectsEx
        self.PeekMessageW = real.PeekMessageW
        self.DispatchMessageW = real.DispatchMessageW
        self.real_post = real.PostThreadMessageW
        self.inputs: dict[int, tuple[int, int, int]] = {}
        self.names: dict[int, str] = {}
        self.registered: list[list[tuple[int, int, int, int | None]]] = []
        self.windows: list[int | None] = []  # the parents of the windows that are open
        self.quits: list[int] = []  # the threads that were woken
        self.refuse_register = False
        monkeypatch.setattr(human_input, "_user32", self)

    def post(self, message: int, wparam: int, lparam: int) -> None:
        assert self.real_post(threading.get_native_id(), message, wparam, lparam)

    def PostThreadMessageW(self, thread_id, message, wparam, lparam):
        self.quits.append(thread_id)
        return self.real_post(thread_id, message, wparam, lparam)

    def CreateWindowExW(self, *args):
        self.windows.append(args[8])
        return 4711

    def DestroyWindow(self, window):
        assert window == 4711
        self.windows.pop()
        return 1

    def RegisterRawInputDevices(self, devices, count, size):
        assert size == 16
        self.registered.append([(d.usage_page, d.usage, d.flags, d.hwnd) for d in devices[:count]])
        if self.refuse_register:
            ctypes.set_last_error(87)
        return not self.refuse_register

    def GetRawInputData(self, handle, command, data, size, header_size):
        out = data._obj
        assert header_size == 24 and size._obj.value == ctypes.sizeof(out)
        if handle not in self.inputs:
            return FAILED
        kind, device, key = self.inputs[handle]
        block = bytearray(40)  # RAWINPUTHEADER (type, size, device, wparam), then RAWKEYBOARD with VKey at offset 6
        block[0:4] = kind.to_bytes(4, "little")
        block[8:16] = device.to_bytes(8, "little")
        block[30:32] = key.to_bytes(2, "little")
        length = {0x10000005: 24, 0x10000003: 40}[command]
        assert length == ctypes.sizeof(out)
        ctypes.memmove(ctypes.addressof(out), bytes(block[:length]), length)
        return length

    def GetRawInputDeviceInfoW(self, device, command, text, length):
        assert command == 0x20000007
        name = self.names.get(device)
        if name is None:
            return FAILED
        room, length._obj.value = length._obj.value, len(name) + 1
        if text is None:
            return 0
        if room < len(name) + 1:
            return FAILED
        text.value = name
        return len(name) + 1


def test_messages_become_events(monkeypatch):
    windows = Windows(monkeypatch)
    source = WindowsRawSource()
    windows.inputs = {101: (MOUSE_TYPE, 7, 0x7B), 102: (KEYBOARD_TYPE, 8, 0x41), 103: (KEYBOARD_TYPE, 8, 0x7B),
                      104: (HID_TYPE, 9, 0x7B), 105: (MOUSE_TYPE, 0, 0), 107: (KEYBOARD_TYPE, 2**64 - 5, 0x41)}
    assert source.next(0.01) == []
    windows.post(WM_DEVICE, 1, 8)
    windows.post(WM_DEVICE, 2, 8)
    windows.post(WM_DEVICE, 1, -5)  # the same number as in input 107
    for number in range(101, 108):  # Windows does not know 106
        windows.post(WM_INPUT, 1, number)
    got: list[RawEvent] = []
    while batch := source.next(0.01):
        assert [event.kind for event in batch].count("input") <= 1  # else a mouse that never rests is never reported
        got += batch
    assert got == [
        RawEvent("arrival", 8), RawEvent("removal", 8), RawEvent("arrival", 2**64 - 5),
        RawEvent("input", 7, "mouse"), RawEvent("input", 8, "keyboard"), RawEvent("input", 8, "keyboard", f12=True),
        RawEvent("input", 9, "media"), RawEvent("input", 0, "mouse"), RawEvent("input", 0),
        RawEvent("input", 2**64 - 5, "keyboard")]
    windows.names = {8: BOARD}
    assert source.name(8) == BOARD and source.name(0) is None


def test_open_registers_and_close_takes_it_back(monkeypatch):
    windows = Windows(monkeypatch)
    source = WindowsRawSource()
    source.open()
    assert windows.windows == [-3]  # HWND_MESSAGE: never shown, never in front
    source.close()
    source.close()
    assert windows.windows == []
    # INPUTSINK (hears while the game is in front) and DEVNOTIFY; then REMOVE, which Windows takes only without a window
    assert windows.registered == [[(1, 6, 0x2100, 4711), (1, 2, 0x2100, 4711), (12, 1, 0x2100, 4711)],
                                  [(1, 6, 1, None), (1, 2, 1, None), (12, 1, 1, None)]]
    source.wake()
    assert windows.quits == []  # the thread's number may belong to another program by now


def test_a_refused_registration_leaves_no_window(monkeypatch):
    windows = Windows(monkeypatch)
    windows.refuse_register = True
    watch, monitor = watch_on(WindowsRawSource())
    assert watch.start().failure() == NOT_ALLOWED
    assert windows.windows == [] and no_thread_left()
    text = monitor.said[1][1]
    assert isinstance(text, str) and text.startswith("OSError: [WinError 87] RegisterRawInputDevices: ")


def test_no_key_code_leaves_the_source(monkeypatch, caplog):
    """The whole way with Windows' messages: a person's key ends the run, stop wakes the thread, and the key's code is in
    nothing that is said, logged or kept."""
    windows = Windows(monkeypatch)
    windows.names = {1: BOARD, 8: USB_KEYBOARD}
    windows.inputs = {101: (KEYBOARD_TYPE, 1, ODD_KEY), 102: (KEYBOARD_TYPE, 8, ODD_KEY)}
    events: list[RawEvent] = []
    heard = threading.Event()

    class Typed(WindowsRawSource):
        def open(self) -> None:
            super().open()
            windows.post(WM_DEVICE, 1, 1)
            for number in windows.inputs:
                windows.post(WM_INPUT, 1, number)

        def next(self, timeout_s: float) -> list[RawEvent] | None:
            if events:
                heard.set()
            got = super().next(WAIT_S if events else timeout_s)  # longer than the test allows `stop`: only a wake ends it
            events.extend(got or [])
            return got

    source = Typed()
    monitor = Monitor()
    watch = HumanInputWatch(monitor, source=lambda: source)
    caplog.set_level(0)
    assert watch.start() == Success(None)
    assert heard.wait(WAIT_S)
    began = time.monotonic()
    watch.stop()
    assert time.monotonic() - began < 1.0 and no_thread_left()
    assert monitor.said == [touched(KEYBOARD)] and watch.board_events() == 1
    kept = repr((events, monitor.said, vars(watch), vars(source), caplog.text)).lower()
    assert str(ODD_KEY) not in kept and f"{ODD_KEY:x}" not in kept


@pytest.mark.parametrize(("now", "last", "idle"), [
    (605_000, 5_000, 600.0),
    (5, 0xFFFFFFF0, 0.021),  # the counter began again 5 ms ago
    (1_000, 1_005, 0.0),  # input made by a program brings its own time: just now, not 49 days ago
    (1_000, None, None)])
def test_idle_seconds(monkeypatch, now, last, idle):
    class Input:
        def GetLastInputInfo(self, info):
            assert info._obj.size == 8
            info._obj.tick = last or 0
            return last is not None

    class Clock:
        def GetTickCount(self):
            return now

    monkeypatch.setattr(human_input, "_user32", Input())
    monkeypatch.setattr(human_input, "_kernel32", Clock())
    assert human_input.idle_seconds() == idle


def test_no_other_code_registers_raw_input():
    """Windows gives all raw input to the one who registered last, so a second place would make this watch deaf."""
    src = Path(human_input.__file__).parents[1]
    users = [path.name for path in src.rglob("*.py") if b"RegisterRawInputDevices" in path.read_bytes()]
    assert users == ["human_input.py"]
