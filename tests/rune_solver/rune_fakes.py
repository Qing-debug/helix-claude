"""Shared fakes for the rune tests. Test modules import them with `from rune_fakes import ...` (pytest puts this
directory on sys.path; there is no conftest), as `tests/input/input_fakes.py`.

C14 (the rune watch, build unit U14) made `FakeShared`, `FakeLocator` and `FakeClock`; later tasks add their own.
"""
import threading
from collections.abc import Sequence

from returns.result import Success

S = 1_000_000_000


class FakeClock:
    """`now_ns` / `sleep` on one fake time, as `input_fakes.FakeClock`: every `now_ns()` read moves time on 1 µs
    (strictly increasing stamps), `sleep(s)` moves it on `s` seconds. `now` is the time after the last read or sleep,
    so right after a call that read the clock once, `now` is the stamp it got."""

    def __init__(self, start_ns: int = S) -> None:
        self.now = start_ns

    def now_ns(self) -> int:
        self.now += 1_000  # strictly increasing stamps
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += int(seconds * 1e9)


class FakeShared:
    """What the rune watch reads of `SharedInfo` (src/main.py): `minimap_frame_lock` and `minimap_frame` (an RGB
    array or None; set it directly). Every read of `minimap_frame` appends to `reads_locked` whether the lock was held
    at that moment (`Lock.locked()`: held by anyone, so it means "held by the reader" only while no other thread takes
    the lock)."""

    def __init__(self, frame=None) -> None:
        self.minimap_frame_lock = threading.Lock()
        self._frame = frame
        self.reads_locked: list[bool] = []

    @property
    def minimap_frame(self):
        self.reads_locked.append(self.minimap_frame_lock.locked())
        return self._frame

    @minimap_frame.setter
    def minimap_frame(self, frame) -> None:
        self._frame = frame


class FakeLocator:
    """A stand-in for `RuneLocator` with only `locate_all`: call k returns `script[k]` (a `Result`; an exception
    instance in the script is raised instead), and once the script is used up its last entry again (`Success(())` for
    an empty script). Each call appends the frame it was given to `frames` and whether `shared.minimap_frame_lock` was
    held during the call to `locked` (as `FakeShared.reads_locked`, meaningful only while no other thread takes the
    lock). `calls` is the number of calls so far, the raising ones included."""

    def __init__(self, shared, script: Sequence = ()) -> None:
        self._shared = shared
        self._script = list(script)
        self.frames: list = []
        self.locked: list[bool] = []

    @property
    def calls(self) -> int:
        return len(self.frames)

    def locate_all(self, minimap_rgb):
        self.locked.append(self._shared.minimap_frame_lock.locked())
        index = len(self.frames)
        self.frames.append(minimap_rgb)
        if not self._script:
            return Success(())
        entry = self._script[min(index, len(self._script) - 1)]
        if isinstance(entry, BaseException):
            raise entry
        return entry
