"""Shared fakes for the rune tests. Test modules import them with `from rune_fakes import ...` (pytest puts this
directory on sys.path; there is no conftest), as `tests/input/input_fakes.py`.

C14 (the rune watch, build unit U14) made `FakeShared`, `FakeLocator` and `FakeClock`; C15 (the approach, build unit
U16) added `FakeWalker`, `ScriptedPositions` and `SpyLayer`; C21 (the screen capture, build unit U13) added
`FakeFrames`; C16 (the solve attempt, build unit U17) gave `FakeFrames` its `burst` and added `FakePanelDetector`,
`FakeArrowDetector` and `FakeSpin`; C17 (the outcome read, build unit U19) added `TimedShared` and
`RecordingPanelDetector`; C18 (the rune trip, build unit U22) added `FakeWatch`, `ScriptedAttempts` (with the
`attempt_result` and `judged_as` builders) and `FailingSink`; C18b (the trip graph, build piece B2) gave
`FakeWalker` its `tg` and scripted `no_route`, and added `ff2_trip_map`; C20 (the rune run, build unit U28) gave
`FakeWatch` its `start` and `stop`; DES-B5a's U5 (the farm's hooks) added `FakeFarm` and gave `ScriptedAttempts.attempt`
the three keywords of the hooks; U6a (the wait for a closed panel) gave `attempt_result` its `t_panel_first_ns`;
U6b (the judging from beside the rune) added `RuneWorld`; later tasks add their own.
"""
import bisect
import threading
from collections.abc import Callable, Sequence
from dataclasses import replace

import numpy as np
from returns.result import Failure, Success

from src.input.link import InputError
from src.input.protocol import Key
from src.route.leg_log import LegOutcome, LegRecord, MoveEntry
from src.route.ports import STALE
from src.route.walker import WalkerConfig
from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.hooks import RuneHooks
from src.rune_solver.solve import AttemptResult, Judged
from src.rune_solver.spawn import RuneMatch
from src.rune_solver.trip_graph import TripMap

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
    """A stand-in for the trip's `TripWalker` (R9b) with `tg`, `walk_leg` and `no_route`. `walk_leg` call k returns a
    `LegRecord` whose outcome is `outcomes[k]` (the last one again once the list is used up), with `moves` placeholder
    move entries and the given `off_graph` count. Each call appends `(lap, leg, src, dst)` to `calls` and, with a clock,
    the clock's `now` to `times`; then `on_call(k)` runs (k counts from 1), e.g. to set a stop event or move a
    `ScriptedPositions`. `tg` is the trip graph (a `TripGraph`; set it directly). `no_route(pos)` call k appends `pos` to
    `route_checks` and returns `no_route[k]` (the last entry again; with no entries, None: a route)."""

    def __init__(self, outcomes: Sequence[LegOutcome] = (LegOutcome.REACHED,), *, moves: int = 0, off_graph: int = 0,
                 on_call: Callable[[int], None] | None = None, clock=None, tg=None,
                 no_route: Sequence[str | None] = ()) -> None:
        self._outcomes = list(outcomes)
        self._moves = moves
        self._off_graph = off_graph
        self.on_call = on_call
        self._clock = clock
        self.tg = tg
        self._no_route = list(no_route)
        self.calls: list[tuple] = []
        self.times: list[int] = []
        self.route_checks: list[tuple[int, int]] = []

    def no_route(self, pos: tuple[int, int]) -> str | None:
        self.route_checks.append(pos)
        return _scripted(self._no_route, len(self.route_checks)) if self._no_route else None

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


def ff2_trip_map(agent, rg, *, build=None, rng=None, config: WalkerConfig = WalkerConfig(),
                 wait_frame=None) -> TripMap:
    """The run's map as C20 hands it to a trip (R9b), for a map loaded through a `MapleAgent`: `rg` (the map's
    `RouteGraph`), the agent's `node_map` and `buildPathGraphFor` (or `build`), the generator `rng` (a seeded one of
    seed 1 when None), `config` and `wait_frame`."""
    return TripMap(rg, agent.node_map, agent.buildPathGraphFor if build is None else build,
                   np.random.default_rng(1) if rng is None else rng, config, wait_frame)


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


class FakeWatch:
    """A stand-in for `RuneWatch` with `latest`, `sightings` and `absent_looks`, on the `FakeClock`'s time: `script`
    holds `(t_ns, RuneSighting)` pairs in time order. `latest()` returns the sighting of the last pair due at the
    clock's `now` (`t_ns <= now`, read without moving the clock), None before the first; `sightings()` the first due
    entry of each rune number, with the `last_seen_ns` of its last due one, oldest first; `absent_looks` is the constructor's value. `add(t_ns, sighting)` appends a
    pair no earlier than the last one, e.g. from a callback. `looks` counts the `latest` calls. `start` and `stop` count
    their calls in `starts` and `stops` and append `"watch.start"` / `"watch.stop"` to `events` when it is a list (a
    rig's event log); `stop` then raises `stop_raises` when it is set."""

    def __init__(self, clock, script: Sequence = (), *, absent_looks: int = 3) -> None:
        self._clock = clock
        self._script = list(script)
        assert [t for t, _ in self._script] == sorted(t for t, _ in self._script), "script must be in time order"
        self._absent_looks = absent_looks
        self.looks = 0
        self.starts = 0
        self.stops = 0
        self.events: list | None = None
        self.stop_raises: BaseException | None = None
        self.broken: str | None = None  # what `fault` says

    def start(self) -> None:
        self.starts += 1
        if self.events is not None:
            self.events.append("watch.start")

    def stop(self) -> None:
        self.stops += 1
        if self.events is not None:
            self.events.append("watch.stop")
        if self.stop_raises is not None:
            raise self.stop_raises

    def fault(self) -> str | None:
        return self.broken

    @property
    def absent_looks(self) -> int:
        return self._absent_looks

    def add(self, t_ns: int, sighting) -> None:
        assert not self._script or t_ns >= self._script[-1][0], "pairs must be added in time order"
        self._script.append((t_ns, sighting))

    def _due(self) -> list:
        return [sighting for t_ns, sighting in self._script if t_ns <= self._clock.now]

    def latest(self):
        self.looks += 1
        due = self._due()
        return due[-1] if due else None

    def sightings(self):
        entries: dict = {}
        for sighting in self._due():
            entries[sighting.rune] = replace(entries.get(sighting.rune, sighting), last_seen_ns=sighting.last_seen_ns)
        return tuple(entries.values())


SENT_KEYS = ("UP", "DOWN", "LEFT", "RIGHT")
LONG_AGO_NS = -60 * S  # a panel first seen then has closed by itself long before any time a `FakeClock` shows


def attempt_result(outcome: AttemptOutcome | None = None, **fields) -> AttemptResult:
    """An `AttemptResult`: with outcome None, an attempt that sent four arrow keys (`read` and `pressed`
    `SENT_KEYS`, a panel box, the clock fields 0, as the judging needs); with an outcome, one that ended with
    it and sent no arrow key. `fields` replace any field. A result with a panel box has a `t_panel_first_ns`, as a real
    one; left out, it is `LONG_AGO_NS`, so a trip knows of a panel and need not wait for it to close (U6a)."""
    sent = outcome is None
    values: dict = dict(outcome=outcome, read=SENT_KEYS if sent else None, pressed=SENT_KEYS if sent else None,
                        detail="", spinning_method=None, accuracy_unverified=False,
                        panel_xyxy=(100, 100, 300, 140) if sent else None, burst=(), burst_region=None,
                        t_space_ns=0 if sent else None, t_panel_ns=0 if sent else None, t_read_ns=0 if sent else None,
                        t_keys_done_ns=0 if sent else None)
    values.update(fields)
    if values["panel_xyxy"] is not None:
        values.setdefault("t_panel_first_ns", LONG_AGO_NS)
    return AttemptResult(**values)


def judged_as(outcome: AttemptOutcome, detail: str = "", **fields) -> Judged:
    """A `Judged` with `outcome` and `detail` that went by no picture; `fields` replace any other field."""
    return Judged(outcome, detail, **fields)


_READ_BACK = frozenset({AttemptOutcome.SOLVED, AttemptOutcome.FAILED, AttemptOutcome.UNKNOWN})


class ScriptedAttempts:
    """Stand-ins for `solve.attempt` and `RuneTrip._judge`; `install(monkeypatch, module)` puts them into `module`, which
    is `src.rune_solver.trip`. Attempt call k uses `script[k]` (the last entry again):
    - an `AttemptOutcome` is shorthand: SOLVED, FAILED or UNKNOWN is an attempt that sent its keys
      (`attempt_result()`) and a judging of that outcome (`judged_as`); any other outcome is an attempt that
      ended with it (`attempt_result(outcome)`), with no judging; NO_PANEL and BAD_READ sent the interact key,
      and BAD_READ has a panel box;
    - an `AttemptResult` is returned as it is, with no judging;
    - an `(AttemptResult, Judged)` pair gives both.
    The judging gives the current entry's `Judged`, and fails the test (AssertionError) when it has none. As
    after the real one, no panel is known to be open then, unless a stop came. `RuneTrip._look_again` finds nothing and
    presses nothing (`NO_PANEL`), so a script may have NO_PANEL after UNKNOWN.
    Each call appends its arguments, a dict by parameter name, to `attempts` / `outcomes` and, with a clock, the
    clock's `now` to `attempt_times` / `outcome_times`; then `on_attempt(k)` / `on_outcome(k)` runs (k counts from
    1), e.g. to set the stop event or move the character."""

    def __init__(self, script: Sequence, *, clock=None, on_attempt: Callable[[int], None] | None = None,
                 on_outcome: Callable[[int], None] | None = None) -> None:
        self._script = [self._entry(entry) for entry in script]
        self._clock = clock
        self.on_attempt = on_attempt
        self.on_outcome = on_outcome
        self.attempts: list[dict] = []
        self.outcomes: list[dict] = []
        self.attempt_times: list[int] = []
        self.outcome_times: list[int] = []
        self._current: tuple | None = None

    @staticmethod
    def _entry(entry) -> tuple:
        if isinstance(entry, AttemptOutcome):
            if entry in _READ_BACK:
                return attempt_result(), judged_as(entry)
            if entry is AttemptOutcome.NO_PANEL:
                return attempt_result(entry, t_space_ns=0), None
            if entry is AttemptOutcome.BAD_READ:
                return attempt_result(entry, t_space_ns=0, panel_xyxy=(100, 100, 300, 140)), None
            return attempt_result(entry), None
        if isinstance(entry, AttemptResult):
            return entry, None
        result, read = entry
        return result, read

    def install(self, monkeypatch, module) -> "ScriptedAttempts":
        monkeypatch.setattr(module, "attempt", self.attempt)
        monkeypatch.setattr(module.RuneTrip, "_judge", lambda _, *args: self.judge(*args))
        monkeypatch.setattr(module.RuneTrip, "_look_again", lambda *_: (AttemptOutcome.NO_PANEL, ""))
        return self

    def attempt(self, frames, layer, a, b, spin, clock, stop, params, t_arrived_ns, avoid=frozenset(),
                interact_key=Key.SPACE, may_press=None, panel_seen=None):
        self.attempts.append(dict(frames=frames, layer=layer, a=a, b=b, spin=spin, clock=clock, stop=stop,
                                  params=params, t_arrived_ns=t_arrived_ns, avoid=avoid, interact_key=interact_key,
                                  may_press=may_press, panel_seen=panel_seen))
        if self._clock is not None:
            self.attempt_times.append(self._clock.now)
        self._current = _scripted(self._script, len(self.attempts))
        if self.on_attempt is not None:
            self.on_attempt(len(self.attempts))
        return self._current[0]

    def judge(self, trip, res, approach, walker, lap, leg):
        self.outcomes.append(dict(trip=trip, result=res, rune_pos=trip.rune_pos, approach=approach, walker=walker,
                                  lap=lap, leg=leg))
        if self._clock is not None:
            self.outcome_times.append(self._clock.now)
        assert self._current is not None and self._current[1] is not None, \
            "judged after an attempt that scripted no judging"
        if self.on_outcome is not None:
            self.on_outcome(len(self.outcomes))
        read = self._current[1]
        if read.outcome is not AttemptOutcome.STOPPED:
            trip.panel = None
        return read


class FakeFarm:
    """A stand-in for the farm behind `RuneHooks`: `hooks` holds its three callables and `interact_key`. `may_press`
    call k answers `answers[k]`, True once they are used up. Each call is kept in `calls` as `(name, argument)`
    (`panel_seen`'s argument is the pair `(box, until_ns)`) and, with a `clock`, its `now` in `times`; then
    `on_call(name, k)` runs (k counts the calls of that name from 1), e.g. to move the character or set a stop event."""

    def __init__(self, answers: Sequence[bool] = (), *, interact_key: Key = Key.SPACE, clock=None,
                 on_call: Callable[[str, int], None] | None = None) -> None:
        self._answers = list(answers)
        self.clock = clock
        self.on_call = on_call
        self.calls: list[tuple] = []
        self.times: list[int] = []
        self.hooks = RuneHooks(interact_key, self._may_press, self._panel_seen, self._idle)

    def _call(self, name: str, argument) -> int:
        self.calls.append((name, argument))
        if self.clock is not None:
            self.times.append(self.clock.now)
        k = sum(call[0] == name for call in self.calls)
        if self.on_call is not None:
            self.on_call(name, k)
        return k

    def _may_press(self, after_ns: int) -> bool:
        k = self._call("may_press", after_ns)
        return self._answers[k - 1] if k <= len(self._answers) else True

    def _panel_seen(self, box: tuple[int, int, int, int], until_ns: int) -> None:
        self._call("panel_seen", (box, until_ns))

    def _idle(self, before_interact: bool) -> None:
        self._call("idle", before_interact)

    def asked(self) -> list[int]:
        """The `after_ns` of every `may_press` call."""
        return [argument for name, argument in self.calls if name == "may_press"]

    def seen(self) -> list[tuple]:
        """The `(box, until_ns)` of every `panel_seen` call."""
        return [argument for name, argument in self.calls if name == "panel_seen"]


class FailingSink:
    """A `RuneSink` whose `write_attempt` returns `Failure(text)`; every record it was given is in `attempts`."""

    def __init__(self, text: str = "disk full") -> None:
        self.text = text
        self.attempts: list = []

    def write_attempt(self, rec):
        self.attempts.append(rec)
        return Failure(self.text)


class RuneWorld:
    """The game around one rune, on a `FakeClock`: what a `RuneTrip` reads (positions, minimap pictures, full frames, the
    panel model, the rune locator, her dot) follows from what it pressed. `enter(rig)` puts it into a test_trip rig.

    `foot` is the walker's read (her dot is 3 px above it), `icon` the rune icon's centre. The interact key opens the
    panel 0.2 s later for 10 s, unless `opens` is False or the rune is gone. The four arrow keys close it after `closes_s`
    and, with `right`, take the rune away after 0.5 s. A walk moves her `gain` of the way, or, while the panel is open,
    goes into it as an answer (`typed`). A minimap picture comes every 40 ms, none from `frozen[0]` to `frozen[1]`; the
    icon is on it unless the rune is gone, her dot is within 5 px of it, or her pet is on it (from `pet[0]` to `pet[1]`).
    `no_dot`: her dot is not found. `missed`: the full frames, counted from 1 after the arrow keys, on which the model misses an open panel."""

    BOX = (40, 20, 160, 60)

    def __init__(self, clock, icon: tuple[int, int], foot: tuple[int, int], *, right: bool = True, closes_s: float = 0.3,
                 gain: float = 1.0) -> None:
        self.clock, self.icon, self.foot = clock, icon, foot
        self.right, self.closes_s, self.gain = right, closes_s, gain
        self.opens = True
        self.no_dot = False
        self.missed: frozenset[int] = frozenset()
        self.gone_ns: int | None = None
        self.panel = self.pet = self.frozen = (0, 0)
        self.typed: list[Key] = []
        self.grabs = 0  # full frames since the arrow keys
        self.minimap_frame_lock = threading.Lock()
        self._picture = -1
        self._frame: np.ndarray | None = None

    def enter(self, rig) -> "RuneWorld":
        trip = rig.trip
        trip._positions = trip._frames = trip._shared = trip._locator = trip._a = self
        trip._b = FakeArrowDetector([tuple(ArrowBox(arrow, 0.9, (10.0 + 25 * i, 10.0, 30.0 + 25 * i, 30.0))
                                           for i, arrow in enumerate((Arrow.UP, Arrow.LEFT, Arrow.DOWN, Arrow.RIGHT)))])
        trip._spin = FakeSpin()
        trip._dot = self.dot
        self._layer = rig.layer
        rig.layer.on_call = self.key
        rig.walker.on_call = lambda k: self.leg(rig.walker.calls[-1][3].minimap_position)
        return self

    def _in(self, span: tuple[int, int]) -> bool:
        return span[0] <= self.clock.now < span[1]

    def _gone(self) -> bool:
        return self.gone_ns is not None and self.clock.now >= self.gone_ns

    # what she does
    def key(self, name: str, args: tuple) -> None:
        now = self.clock.now
        pending = self._layer.fail_next.get(name)
        if pending and pending[0] is not InputError.NOTIFY_FAILED:  # nothing of it reaches the game
            return
        if name == "tap" and self.opens and not self._gone():
            self.panel = (now + S // 5, now + S // 5 + 10 * S)
        elif name == "sequence":
            self.panel, self.grabs = (self.panel[0], now + round(self.closes_s * S)), 0
            if self.right:
                self.gone_ns = now + S // 2
        elif name == "walk":
            direction, ms = args
            if self._in(self.panel):
                self.typed.append(direction)
                return
            px = round(ms * 12.5 / 1000 * self.gain)
            self.foot = (self.foot[0] + (px if direction is Key.RIGHT else -px), self.foot[1])
            self.clock.sleep(ms / 1000)

    def leg(self, to: tuple[int, int]) -> None:
        assert not self._in(self.panel), "a walk_leg while the panel is open"
        self.foot = to

    # what the trip reads
    def read(self):
        return Failure(STALE) if self._in(self.frozen) else Success(self.foot)

    @property
    def minimap_frame(self):
        now = self.clock.now
        if now // 40_000_000 != self._picture and not self._in(self.frozen):
            self._picture = now // 40_000_000
            x, y = self.foot[0], self.foot[1] - 3
            hidden = (max(abs(x - self.icon[0]), abs(y - self.icon[1])) <= 5 or self._in(self.pet)
                      or self._gone())
            self._frame = np.array([[[x, y, not hidden]]], np.uint8)
        return self._frame

    def locate_all(self, minimap_rgb):
        return Success((RuneMatch(self.icon, 1.0),) if minimap_rgb[0, 0, 2] else ())

    def dot(self, minimap_rgb) -> tuple[int, int] | None:
        return None if self.no_dot else (int(minimap_rgb[0, 0, 0]), int(minimap_rgb[0, 0, 1]))

    def full_frame(self):
        self.clock.sleep(0.01)
        self.grabs += 1
        shown = self._in(self.panel) and self.grabs not in self.missed
        return Success((np.full((300, 400, 3), shown, np.uint8), self.clock.now))

    def find(self, frame_bgr):
        return Success(self.BOX if frame_bgr.any() else None)
