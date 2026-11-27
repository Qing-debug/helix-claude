"""Shared fakes for the rune tests. Test modules import them with `from rune_fakes import ...` (pytest puts this
directory on sys.path; there is no conftest), as `tests/input/input_fakes.py`.

C14 (the rune watch, build unit U14) made `FakeShared`, `FakeLocator` and `FakeClock`; C15 (the approach, build unit
U16) added `FakeWalker`, `ScriptedPositions` and `SpyLayer`; C21 (the screen capture, build unit U13) added
`FakeFrames`; C16 (the solve attempt, build unit U17) gave `FakeFrames` its `burst` and added `FakePanelDetector`,
`FakeArrowDetector` and `FakeSpin`; C17 (the outcome read, build unit U19) added `TimedShared` and
`RecordingPanelDetector`; later tasks add their own.
"""
import bisect
import threading
from collections.abc import Callable, Sequence

import numpy as np
from returns.result import Failure, Success

from src.route.leg_log import LegOutcome, LegRecord, MoveEntry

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


class FakeFrames:
    """A `FrameSource` (R5). `full_frame` call k returns `script[k]`, the last entry again once the script is used
    up. An array entry is a `Success` of `(frame, t_ns)`, stamped with the clock's `now_ns()` (with no clock, the
    call's number from 0); a string is a `Failure`. Each call counts in `calls` and, with a clock, appends the clock's
    `now` at the call to `times`; then `on_call(k)` runs (k counts from 1), e.g. to move the clock on for a slow grab or
    to set a stop event, and only then is the stamp taken. `stamps` holds the stamps given, in order.

    `burst` call k returns `bursts[k]` (the last entry again; with no entries, a `Failure`): a sequence of stamps is a
    `Success` of black BGR frames the size of the region, one per stamp; a string is a `Failure`. Each call appends
    `(region, duration_s)` to `burst_calls`."""

    def __init__(self, script: Sequence, *, clock=None, on_call: Callable[[int], None] | None = None,
                 bursts: Sequence = ()) -> None:
        self._script = list(script)
        self._clock = clock
        self.on_call = on_call
        self._bursts = list(bursts)
        self.calls = 0
        self.times: list[int] = []
        self.stamps: list[int] = []
        self.burst_calls: list[tuple] = []

    def burst(self, region, duration_s):
        self.burst_calls.append((region, duration_s))
        if not self._bursts:
            return Failure("no burst scripted")
        entry = self._bursts[min(len(self.burst_calls), len(self._bursts)) - 1]
        if isinstance(entry, str):
            return Failure(entry)
        x1, y1, x2, y2 = region
        return Success(tuple((np.zeros((y2 - y1, x2 - x1, 3), np.uint8), t_ns) for t_ns in entry))

    def full_frame(self):
        self.calls += 1
        if self._clock is not None:
            self.times.append(self._clock.now)
        if self.on_call is not None:
            self.on_call(self.calls)
        entry = self._script[min(self.calls, len(self._script)) - 1]
        if isinstance(entry, str):
            return Failure(entry)
        t_ns = self._clock.now_ns() if self._clock is not None else self.calls - 1
        self.stamps.append(t_ns)
        return Success((entry, t_ns))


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


class FakeWalker:
    """A stand-in for `RouteWalker` with only `walk_leg`. Call k returns a `LegRecord` whose outcome is
    `outcomes[k]` (the last one again once the list is used up), with `moves` placeholder move entries and the given
    `off_graph` count. Each call appends `(lap, leg, src, dst)` to `calls` and, with a clock, the clock's `now` to
    `times`; then `on_call(k)` runs (k counts from 1), e.g. to set a stop event or move a `ScriptedPositions`."""

    def __init__(self, outcomes: Sequence[LegOutcome] = (LegOutcome.REACHED,), *, moves: int = 0, off_graph: int = 0,
                 on_call: Callable[[int], None] | None = None, clock=None) -> None:
        self._outcomes = list(outcomes)
        self._moves = moves
        self._off_graph = off_graph
        self.on_call = on_call
        self._clock = clock
        self.calls: list[tuple] = []
        self.times: list[int] = []

    def walk_leg(self, lap, leg, src, dst) -> LegRecord:
        self.calls.append((lap, leg, src, dst))
        if self._clock is not None:
            self.times.append(self._clock.now)
        if self.on_call is not None:
            self.on_call(len(self.calls))
        outcome = self._outcomes[min(len(self.calls), len(self._outcomes)) - 1]
        entry = MoveEntry(0, (0, 0), "walk", "RIGHT", 100.0, 1.0, "ok", (0, 0))
        return LegRecord(lap, leg, None if src is None else src.minimap_position, dst.minimap_position, 0, 0,
                         outcome, (entry,) * self._moves, 0, self._off_graph, 0)


class ScriptedPositions:
    """A `PositionSource` returning scripted reads: read k returns `script[k]`, the last entry again once the script is
    used up. An `(x, y)` entry is a `Success`, a string a `Failure` (`STALE`, or any other text for a miss). `set`
    replaces the script and starts it again (for a callback that moves the character). With a clock, every read appends
    the clock's `now` to `times` (the moment just before the reader takes its own stamp). `on_read(k)` runs before read k
    (k counts from 1), e.g. to set a stop event."""

    def __init__(self, script: Sequence, *, clock=None, on_read: Callable[[int], None] | None = None) -> None:
        self._script = list(script)
        self._k = 0
        self._clock = clock
        self.on_read = on_read
        self.reads = 0
        self.times: list[int] = []

    def set(self, script: Sequence) -> None:
        self._script = list(script)
        self._k = 0

    def read(self):
        self.reads += 1
        if self.on_read is not None:
            self.on_read(self.reads)
        if self._clock is not None:
            self.times.append(self._clock.now)
        entry = self._script[min(self._k, len(self._script) - 1)]
        self._k += 1
        if isinstance(entry, str):
            return Failure(entry)
        return Success(entry)


class SpyLayer:
    """Duck-types `InputLayer`: records every `walk`, `tap`, `sequence`, `teleport`, `jump_off` and `drop` call in
    `calls` as `(name, args, stimulus_ns)` (args without the stimulus), with a clock the clock's `now` in `times`, and
    returns `Success(None)` unless `fail_next[name]` holds an `InputError`, which is popped and returned as a `Failure`.
    `on_call(name, args)` runs after the call is recorded, e.g. to move a `ScriptedPositions`. `release_all` is counted
    in `released`."""

    def __init__(self, *, clock=None, on_call: Callable[[str, tuple], None] | None = None) -> None:
        self._clock = clock
        self.on_call = on_call
        self.calls: list[tuple[str, tuple, int | None]] = []
        self.times: list[int] = []
        self.fail_next: dict[str, list] = {}
        self.released = 0

    def _call(self, name: str, args: tuple, stimulus_ns: int | None):
        self.calls.append((name, args, stimulus_ns))
        if self._clock is not None:
            self.times.append(self._clock.now)
        if self.on_call is not None:
            self.on_call(name, args)
        pending = self.fail_next.get(name)
        if pending:
            return Failure(pending.pop(0))
        return Success(None)

    def walk(self, direction, intended_ms, stimulus_ns=None):
        return self._call("walk", (direction, intended_ms), stimulus_ns)

    def tap(self, key, stimulus_ns=None):
        return self._call("tap", (key,), stimulus_ns)

    def sequence(self, keys, stimulus_ns=None):
        return self._call("sequence", (tuple(keys),), stimulus_ns)

    def teleport(self, direction, stimulus_ns=None):
        return self._call("teleport", (direction,), stimulus_ns)

    def jump_off(self, direction, stimulus_ns=None):
        return self._call("jump_off", (direction,), stimulus_ns)

    def drop(self, stimulus_ns=None):
        return self._call("drop", (), stimulus_ns)

    def release_all(self):
        self.released += 1
        return Success(None)


def _scripted(script: list, calls: int):
    """Entry `calls` (counting from 1) of a script, the last one again once it is used up."""
    return script[min(calls, len(script)) - 1]


class FakePanelDetector:
    """A stand-in for `PanelDetector` with only `find`, so the real `read_panel` runs on it: call k returns
    `script[k]` (the last entry again): an `(x1, y1, x2, y2)` tuple or None is a `Success`, a string a `Failure`
    (`read_panel` makes it a MODEL error). `calls` counts the calls."""

    def __init__(self, script: Sequence) -> None:
        self._script = list(script)
        self.calls = 0

    def find(self, frame_bgr):
        self.calls += 1
        entry = _scripted(self._script, self.calls)
        return Failure(entry) if isinstance(entry, str) else Success(entry)


class FakeArrowDetector:
    """A stand-in for `ArrowDetector` with only `boxes`: call k returns `script[k]` (the last entry again): a tuple
    of `ArrowBox`es (left to right, as the real one gives them) is a `Success`, so `read_panel` makes `WRONG_COUNT` of
    three; a string is a `Failure` (a MODEL error). Each call appends the crop's shape to `crops`."""

    def __init__(self, script: Sequence) -> None:
        self._script = list(script)
        self.crops: list[tuple] = []

    def boxes(self, crop_bgr):
        self.crops.append(crop_bgr.shape)
        entry = _scripted(self._script, len(self.crops))
        return Failure(entry) if isinstance(entry, str) else Success(tuple(entry))


class FakeSpin:
    """A `SpinSolver` (R6) named `name`: call k returns `script[k]` (the last entry again): an `Arrow` is a `Success`,
    a string a `Failure`. Each call appends the series' index to `indices` and the series to `series`; then
    `on_solve(k)` runs (k counts from 1), e.g. to set a stop event."""

    def __init__(self, name: str = "fake-spin", script: Sequence = (), *,
                 on_solve: Callable[[int], None] | None = None) -> None:
        self.name = name
        self._script = list(script)
        self.on_solve = on_solve
        self.indices: list[int] = []
        self.series: list = []

    def solve(self, series):
        self.indices.append(series.index)
        self.series.append(series)
        if self.on_solve is not None:
            self.on_solve(len(self.indices))
        entry = _scripted(self._script, len(self.indices))
        return Failure(entry) if isinstance(entry, str) else Success(entry)


class RecordingPanelDetector(FakePanelDetector):
    """A `FakePanelDetector` (scripted `find` results, `calls` counted) that also appends each frame `find` was given
    to `frames` and, with a clock, the clock's `now` at the call to `times` (C17's panel check)."""

    def __init__(self, script: Sequence, *, clock=None) -> None:
        super().__init__(script)
        self._clock = clock
        self.frames: list = []
        self.times: list[int] = []

    def find(self, frame_bgr):
        self.frames.append(frame_bgr)
        if self._clock is not None:
            self.times.append(self._clock.now)
        return super().find(frame_bgr)


class TimedShared:
    """What C17's outcome read takes of `SharedInfo`, on the `FakeClock`'s time: `minimap_frame_lock` and
    `minimap_frame`, the latest frame of `frames` (`(t_ns, frame)` pairs in time order; a frame may be None) due at
    the clock's `now` (`t_ns <= now`, read without moving the clock), None before the first is due, and the same object
    while it stays the latest. Every read counts in `reads`, appends to `reads_locked` whether the lock was held (as
    `FakeShared.reads_locked`), then runs `on_read(k)` (k counts from 1), e.g. to set the stop event."""

    def __init__(self, clock, frames: Sequence, *, on_read: Callable[[int], None] | None = None) -> None:
        self.minimap_frame_lock = threading.Lock()
        self._clock = clock
        self._times = [t_ns for t_ns, _ in frames]
        assert self._times == sorted(self._times), "frames must be in time order"
        self._frames = [frame for _, frame in frames]
        self.on_read = on_read
        self.reads = 0
        self.reads_locked: list[bool] = []

    @property
    def minimap_frame(self):
        self.reads += 1
        self.reads_locked.append(self.minimap_frame_lock.locked())
        if self.on_read is not None:
            self.on_read(self.reads)
        due = bisect.bisect_right(self._times, self._clock.now)
        return self._frames[due - 1] if due else None
