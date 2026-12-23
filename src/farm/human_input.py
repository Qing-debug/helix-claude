"""A person who uses this PC ends the farm run (DES-B6b 2.1).

`HumanInputWatch` hears every key, mouse movement, click and media key through Windows' raw input, also while another
window is in front. Raw input names the device of each event, so the board's own keys can be told from a person's.
`idle_seconds` says how long nobody used the PC; it is only for the time before a run, because the board's keys reset it.

Privacy: nothing here may keep, log, return or show which key was pressed, because that would be a key log. One line reads
a key code (`WindowsRawSource._is_f12`), into a local variable, to leave out F12, which belongs to the stop control.

No other code of the program may register raw input: Windows would give all of it to the later one, and this watch would go
deaf without an error.
"""

import contextlib
import ctypes
import logging
import threading
import time
from collections.abc import Callable
from ctypes import wintypes
from dataclasses import dataclass
from typing import Literal, Protocol

from returns.result import Failure, Result, Success

from src.farm.safety import SafetyMonitor, StopCause
from src.input.protocol import BOARD_PNP

NEXT_S = 0.25  # the longest wait for an event; the watch beats after it
BEAT_S = 0.2  # not more often than this, however much input there is
OPEN_S = 2.0  # until Windows has registered the watch
BOARD_S = 3.0  # until Windows lists the board: `BleLink.connect` may return earlier
END_S = 2.0  # until the thread has ended

Device = Literal["mouse", "keyboard", "media"]

_SPOKEN: dict[Device, str] = {"mouse": "mouse", "keyboard": "keyboard", "media": "volume or media keys"}
_NOT_THE_BOARD = "Something that is not the Helix board gave input to this PC."
_NOT_ALLOWED = "Windows did not let Helix watch the mouse and keyboard."
_NO_BOARD = "Windows does not list the Helix board as a keyboard under its own name. Pair it again."
_STOPPED = "The watch for a person at the PC stopped working."
_TWICE = "HumanInputWatch.start was called a second time; a watch hears one run, build a new one."
_HANGS = f"The watch for a person at the PC did not end within {END_S:g} s."

_BLE_KEYBOARD = "{00001812-0000-1000-8000-00805f9b34fb}"  # the Bluetooth service "human interface device"
_BOARD_ID = "_vid&{:02x}{:04x}_pid&{:04x}_".format(*BOARD_PNP)

_monotonic = time.monotonic  # the clock of the beats; a seam for the tests
_log = logging.getLogger("src.farm.human_input")


def is_board(device_name: str) -> bool:
    """Whether Windows' name of a device is that of a Helix board: a Bluetooth keyboard with our numbers. A board that is
    still paired under its old numbers is not one, so the start is refused and its keys are not taken for a person's."""
    name = device_name.lower()
    return _BLE_KEYBOARD in name and _BOARD_ID in name


@dataclass(frozen=True)
class RawEvent:
    """One message of raw input. `device` is Windows' handle, 0 when it names none. There is no field for the key."""

    kind: Literal["input", "arrival", "removal"]
    device: int
    what: Device | None = None
    f12: bool = False


class RawSource(Protocol):
    """Where the events come from. All but `wake` only on the thread `human-input`: a window and its registration belong
    to the thread that made them."""

    def open(self) -> None:
        """Starts listening; an `OSError` when Windows refuses. The devices that are there already arrive as events."""
        ...

    def next(self, timeout_s: float) -> list[RawEvent] | None:
        """Waits up to `timeout_s` for events and returns at the first input; None = `wake` was called."""
        ...

    def name(self, device: int) -> str | None:
        """Windows' name of a device; None = it gives none."""
        ...

    def close(self) -> None:
        """Stops listening; also after an `open` that failed half-way."""
        ...

    def wake(self) -> None:
        """Any thread: ends a `next` that is waiting."""
        ...


# --- Windows

_WM_QUIT = 0x0012
_WM_INPUT_DEVICE_CHANGE = 0x00FE
_WM_INPUT = 0x00FF
_GIDC_ARRIVAL = 1
_HWND_MESSAGE = -3  # the parent of a window that is never shown and only gets messages
_RIDEV_REMOVE = 0x00000001
_RIDEV_INPUTSINK = 0x00000100  # also while another window is in front
_RIDEV_DEVNOTIFY = 0x00002000  # say which devices come and go
_RID_INPUT = 0x10000003
_RID_HEADER = 0x10000005
_RIDI_DEVICENAME = 0x20000007
_FAILED = 0xFFFFFFFF  # (UINT)-1 of the raw input functions, and WAIT_FAILED
_PM_REMOVE = 0x0001
_QS_ALLINPUT = 0x04FF
_MWMO_INPUTAVAILABLE = 0x0004  # do not wait when something is still in the queue
_VK_F12 = 0x7B

_WATCHED = ((1, 6), (1, 2), (12, 1))  # usage page and usage: keyboards, mice (touchpads too), media keys
_DEVICE_BY_TYPE: dict[int, Device] = {0: "mouse", 1: "keyboard", 2: "media"}


class _RawInputDevice(ctypes.Structure):
    _fields_ = [("usage_page", wintypes.USHORT), ("usage", wintypes.USHORT), ("flags", wintypes.DWORD),
                ("hwnd", wintypes.HWND)]


class _RawInputHeader(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("size", wintypes.DWORD), ("device", wintypes.HANDLE),
                ("wparam", wintypes.WPARAM)]


class _RawKeyboard(ctypes.Structure):
    _fields_ = [("header", _RawInputHeader), ("make_code", wintypes.USHORT), ("flags", wintypes.USHORT),
                ("reserved", wintypes.USHORT), ("vkey", wintypes.USHORT), ("message", wintypes.UINT),
                ("extra", wintypes.ULONG)]


class _LastInputInfo(ctypes.Structure):
    _fields_ = [("size", wintypes.UINT), ("tick", wintypes.DWORD)]


# Each `WinDLL` call gives an object with its own argument types. Without them Python cuts 64-bit handles.
_user32 = ctypes.WinDLL("user32", use_last_error=True)
_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
_user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    ctypes.c_int, wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
_user32.CreateWindowExW.restype = wintypes.HWND
_user32.DestroyWindow.argtypes = [wintypes.HWND]
_user32.RegisterRawInputDevices.argtypes = [ctypes.POINTER(_RawInputDevice), wintypes.UINT, wintypes.UINT]
_user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT), wintypes.UINT]
_user32.GetRawInputData.restype = wintypes.UINT
_user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE, wintypes.UINT, wintypes.LPVOID, ctypes.POINTER(wintypes.UINT)]
_user32.GetRawInputDeviceInfoW.restype = wintypes.UINT
_user32.MsgWaitForMultipleObjectsEx.argtypes = [
    wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD]
_user32.MsgWaitForMultipleObjectsEx.restype = wintypes.DWORD
_user32.PeekMessageW.argtypes = [
    ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
_user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
_user32.DispatchMessageW.restype = ctypes.c_ssize_t
_user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
_user32.GetLastInputInfo.argtypes = [ctypes.POINTER(_LastInputInfo)]
_kernel32.GetTickCount.restype = wintypes.DWORD


def _refused(call: str) -> OSError:
    """Windows' reason for the call that just failed."""
    code = ctypes.get_last_error()
    return ctypes.WinError(code, f"{call}: {ctypes.FormatError(code).strip()}")


class WindowsRawSource:
    """Raw input of this PC, through a window that is never shown and never takes the focus. There is no window procedure
    in Python: `next` reads the messages out of the thread's queue."""

    def __init__(self) -> None:
        self._window: int | None = None
        self._lock = threading.Lock()  # guards `_thread_id`
        self._thread_id: int | None = None  # set only while the source is open

    def open(self) -> None:
        self._window = _user32.CreateWindowExW(0, "Static", None, 0, 0, 0, 0, 0, _HWND_MESSAGE, None, None, None)
        if not self._window:
            raise _refused("CreateWindowExW")
        if not self._register(_RIDEV_INPUTSINK | _RIDEV_DEVNOTIFY, self._window):
            raise _refused("RegisterRawInputDevices")
        with self._lock:
            self._thread_id = threading.get_native_id()

    def next(self, timeout_s: float) -> list[RawEvent] | None:
        if _user32.MsgWaitForMultipleObjectsEx(0, None, int(timeout_s * 1000), _QS_ALLINPUT,
                                               _MWMO_INPUTAVAILABLE) == _FAILED:
            raise _refused("MsgWaitForMultipleObjectsEx")
        events: list[RawEvent] = []
        message = wintypes.MSG()
        # Up to the first input, not until the queue is empty: each call here may wait 5 ms for a busy Python thread, so a
        # moving mouse can fill the queue faster than it is emptied, and nobody would hear of it before the mouse rests.
        heard = False
        while not heard and _user32.PeekMessageW(ctypes.byref(message), None, 0, 0, _PM_REMOVE):
            if message.message == _WM_QUIT:
                return None
            if message.message == _WM_INPUT:
                events.append(self._read(message.lParam))
                heard = True
            elif message.message == _WM_INPUT_DEVICE_CHANGE:
                device = ctypes.c_size_t(message.lParam).value  # as in the header, where a handle has no sign
                events.append(RawEvent("arrival" if message.wParam == _GIDC_ARRIVAL else "removal", device))
            _user32.DispatchMessageW(ctypes.byref(message))  # Windows frees the input here, so only after `_read`
        return events

    def name(self, device: int) -> str | None:
        length = wintypes.UINT(0)  # in characters
        _user32.GetRawInputDeviceInfoW(device, _RIDI_DEVICENAME, None, ctypes.byref(length))
        length.value += 1
        text = ctypes.create_unicode_buffer(length.value)
        if _user32.GetRawInputDeviceInfoW(device, _RIDI_DEVICENAME, text, ctypes.byref(length)) == _FAILED:
            return None
        return text.value or None

    def close(self) -> None:
        with self._lock:
            self._thread_id = None
        if self._window:
            self._register(_RIDEV_REMOVE, None)
            _user32.DestroyWindow(self._window)
            self._window = None

    def wake(self) -> None:
        with self._lock:  # an ended thread's number may already belong to a thread of another program
            if self._thread_id is not None:
                _user32.PostThreadMessageW(self._thread_id, _WM_QUIT, 0, 0)

    @staticmethod
    def _register(flags: int, window: int | None) -> bool:
        devices = (_RawInputDevice * len(_WATCHED))(*(_RawInputDevice(page, usage, flags, window)
                                                      for page, usage in _WATCHED))
        return bool(_user32.RegisterRawInputDevices(devices, len(devices), ctypes.sizeof(_RawInputDevice)))

    def _read(self, raw_input: int) -> RawEvent:
        header = _RawInputHeader()
        size = wintypes.UINT(ctypes.sizeof(header))
        if _user32.GetRawInputData(raw_input, _RID_HEADER, ctypes.byref(header), ctypes.byref(size),
                                   ctypes.sizeof(header)) == _FAILED:
            return RawEvent("input", 0)  # nobody knows whose, so it counts as a person's
        what = _DEVICE_BY_TYPE.get(header.type)
        return RawEvent("input", header.device or 0, what, f12=what == "keyboard" and self._is_f12(raw_input))

    @staticmethod
    def _is_f12(raw_input: int) -> bool:
        """The only place that sees a key code. It must not leave this method in any other form than this yes or no."""
        data = _RawKeyboard()
        size = wintypes.UINT(ctypes.sizeof(data))
        got = _user32.GetRawInputData(raw_input, _RID_INPUT, ctypes.byref(data), ctypes.byref(size),
                                      ctypes.sizeof(_RawInputHeader))
        return got != _FAILED and data.vkey == _VK_F12


def idle_seconds() -> float | None:
    """How long ago this PC last had any input, the board's keys included; None = Windows gave no answer. Any thread."""
    last = _LastInputInfo(size=ctypes.sizeof(_LastInputInfo))
    if not _user32.GetLastInputInfo(ctypes.byref(last)):
        return None
    idle_ms = (_kernel32.GetTickCount() - last.tick) & 0xFFFFFFFF  # both count 32 bits and start again after 49.7 days
    # Input made by a program brings its own time, which may lie ahead of the clock: that was just now, not 49 days ago.
    return 0.0 if idle_ms >= 1 << 31 else idle_ms / 1000


# --- the watch


def _to_logger(text: str, error: bool) -> None:
    _log.log(logging.ERROR if error else logging.INFO, text)


class HumanInputWatch:
    """One per run, on a thread of its own (`human-input`). Every input that is not the board's and not F12 goes to the
    monitor as `HUMAN_INPUT`, which ends an armed run. `log` gets Windows' error texts, which no sentence for the user
    carries; the monitor always hears first, because a log may be slow or raise."""

    def __init__(self, safety: SafetyMonitor, *, source: Callable[[], RawSource] = WindowsRawSource,
                 log: Callable[[str, bool], None] | None = None) -> None:
        self._safety = safety
        self._source = source()
        self._log = log if log is not None else _to_logger
        self._thread: threading.Thread | None = None
        self._opened = threading.Event()  # `open` has returned or raised
        self._open_error: Exception | None = None
        self._board_seen = threading.Event()  # or the thread died: `_died`
        self._died = False
        self._started = False
        self._stopping = threading.Event()
        self._names: dict[int, str] = {}  # only on human-input
        self._board_left = False  # only on human-input: Windows has taken the board off its list
        self._board_events = 0  # only human-input writes it

    def start(self) -> Result[None, str]:
        """Once, after the board has connected. Waits at most 5 s until Windows lists the board, normally under 0.1 s. A
        Failure has already told the monitor (`WATCH_DEAD`), so the run cannot start."""
        if self._started:  # the events of the first start are spent: it would say Success and hear nothing
            return self._refuse(_STOPPED, _TWICE)
        self._started = True
        self._thread = threading.Thread(target=self._run, name="human-input", daemon=True)
        self._thread.start()
        if not self._opened.wait(OPEN_S):
            return self._refuse(_NOT_ALLOWED, f"Windows did not answer within {OPEN_S:g} s.")
        if self._open_error is not None:
            return self._refuse(_NOT_ALLOWED, _text_of(self._open_error))
        if not self._board_seen.wait(BOARD_S):
            return self._refuse(_NO_BOARD)
        return Failure(_STOPPED) if self._died else Success(None)

    def board_events(self) -> int:
        """How many key events of the board this watch has heard. Any thread. It shows that the watch is not deaf: silence
        alone looks the same as nobody there."""
        return self._board_events

    def stop(self) -> None:
        """Ends the watch, within 2 s. Any thread but human-input; also twice, and without `start`."""
        if not self._end():
            self._tell(_HANGS)

    def _end(self) -> bool:
        """False = the thread hangs. It is a daemon and speaks only to a monitor whose run is over or never starts."""
        thread, self._thread = self._thread, None
        if thread is None:
            return True
        self._stopping.set()
        self._source.wake()
        thread.join(END_S)
        return not thread.is_alive()

    def _refuse(self, text: str, why: str | None = None) -> Result[None, str]:
        ended = self._end()
        self._safety.hold(StopCause.WATCH_DEAD, text)
        if why is not None:
            self._tell(why)
        if not ended:
            self._tell(_HANGS)
        return Failure(text)

    def _tell(self, text: str) -> None:
        with contextlib.suppress(Exception):
            self._log(text, True)

    # --- on human-input

    def _run(self) -> None:
        try:
            try:
                self._source.open()
            except Exception as error:
                self._open_error = error  # `start` is waiting for it and tells the monitor
                return
            finally:
                self._opened.set()
            self._listen()
        except Exception as error:
            self._safety.hold(StopCause.WATCH_DEAD, _STOPPED)
            self._died = True
            self._board_seen.set()  # `start` may still be waiting
            self._tell(_text_of(error))
        finally:
            self._source.close()

    def _listen(self) -> None:
        beaten: float | None = None
        while not self._stopping.is_set():
            events = self._source.next(NEXT_S)
            if events is None:
                if self._stopping.is_set():
                    return
                raise RuntimeError("somebody else ended the message queue")
            for event in events:  # before the beat, which looks at the disk
                self._take(event)
            now = _monotonic()
            if beaten is None or now - beaten >= BEAT_S:
                self._safety.beat("human-input")
                beaten = now

    def _take(self, event: RawEvent) -> None:
        if event.kind == "arrival":
            self._learn(event.device)
        elif event.kind == "removal":
            name = self._names.pop(event.device, "")  # Windows may give the number to another device
            if is_board(name) and name not in self._names.values():  # else it is back already, under a new number
                self._board_left = True
        else:
            name = self._names.get(event.device) or self._learn(event.device)
            if is_board(name):
                if event.what == "keyboard":
                    self._board_events += 1
            elif not name and self._board_left and event.what in ("keyboard", "media"):
                pass  # the board's last keys: Windows says "removed" before it hands them over. The run ends by the link.
            elif not event.f12:
                self._safety.report(StopCause.HUMAN_INPUT, _NOT_THE_BOARD if not name or event.what is None
                                    else f"Someone used the {_SPOKEN[event.what]} of this PC.")

    def _learn(self, device: int) -> str:
        name = self._names[device] = self._source.name(device) or ""
        if is_board(name):
            self._board_left = False
            self._board_seen.set()
        return name


def _text_of(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"
