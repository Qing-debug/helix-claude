"""Tests for the rune run's helpers in `src/rune_solver/runtime.py` (rune plan task C20, piece b, contract R11).

The plan's tests 1, 4 and 4b (RUNE250-U26); its tests 2 (`combined_stop`) and 3 (`LostLegSink`) were removed with
those helpers (ruling RUNE221-PLAN-D1 = A: B's stop path and lost-leg sink are the session's). No simulator: the
helpers are driven by hand with `BetweenLegs` events, attempt records and C19's `FakeTrip`.

Caps, so no mutant can hang a test: `Log` fails after `LOG_CAP` lines, `CappedClock.now_ns` after `READ_CAP` reads,
the hooks and sinks here after `CALL_CAP` calls, and `FakeTrip.run` on a trip past its script.
"""
import json

import pytest
from returns.result import Failure, Success
from rune_fakes import S, FailingSink, FakeClock
from test_rotation import FakeTrip, event

from src.rune_solver.attempt_log import AttemptOutcome as O
from src.rune_solver.attempt_log import MemoryRuneSink, RuneAttempt
from src.rune_solver.runtime import HookSlot, PrintingRuneSink, TripLog
from src.rune_solver.trip import TripResult
from src.rune_solver.watch import RuneSighting

LOG_CAP = 10
READ_CAP = 10
CALL_CAP = 5


class Log:
    """The session's `log(text, error)`: keeps each call in `lines` (and in `events`, when given); fails the test after
    `LOG_CAP` lines."""

    def __init__(self, events: list | None = None) -> None:
        self.lines: list[tuple[str, bool]] = []
        self._events = events

    def __call__(self, text: str, error: bool) -> None:
        if len(self.lines) >= LOG_CAP:
            raise AssertionError(f"more than {LOG_CAP} log lines")
        self.lines.append((text, error))
        if self._events is not None:
            self._events.append(("log", text))


class CappedClock(FakeClock):
    """`FakeClock` whose `now_ns()` fails the test after `READ_CAP` reads."""

    def __init__(self) -> None:
        super().__init__()
        self.reads = 0

    def now_ns(self) -> int:
        self.reads += 1
        if self.reads > READ_CAP:
            raise AssertionError(f"now_ns() read more than {READ_CAP} times")
        return super().now_ns()


class Hook:
    """A `between_legs` hook that keeps each event; fails the test after `CALL_CAP` calls."""

    def __init__(self) -> None:
        self.got: list = []

    def __call__(self, ev) -> None:
        if len(self.got) >= CALL_CAP:
            raise AssertionError(f"hook called more than {CALL_CAP} times")
        self.got.append(ev)


class CappedFailingSink(FailingSink):
    """C18's `FailingSink`, failing the test after `CALL_CAP` writes."""

    def write_attempt(self, rec):
        if len(self.attempts) >= CALL_CAP:
            raise AssertionError(f"more than {CALL_CAP} writes")
        return super().write_attempt(rec)


class OrderedSink:
    """A `RuneSink` that notes each write in `events` and returns `result` itself; fails the test after `CALL_CAP`
    writes."""

    def __init__(self, events: list, result) -> None:
        self.attempts: list = []
        self._events = events
        self._result = result

    def write_attempt(self, rec):
        if len(self.attempts) >= CALL_CAP:
            raise AssertionError(f"more than {CALL_CAP} writes")
        self.attempts.append(rec)
        self._events.append(("write", rec.attempt))
        return self._result


def record(rune: int, attempt: int, outcome: O, detail: str) -> RuneAttempt:
    return RuneAttempt(rune=rune, attempt=attempt, start_ns=S, end_ns=S + 1, rune_pos=(106, 42), char_pos=(104, 42),
                       read=None, pressed=None, spinning_method=None, accuracy_unverified=False, outcome=outcome,
                       detail=detail, burst_dir=None)


# ---- Test 1: HookSlot ----


def test_1_hook_slot_raises_before_set_forwards_after_it_and_refuses_a_second_set():
    slot = HookSlot()
    ev = event(lap=2, leg=3)
    with pytest.raises(RuntimeError, match=r"^between_legs hook not set$"):
        slot(ev)

    hook, other = Hook(), Hook()
    slot.set(hook)
    slot(ev)
    assert len(hook.got) == 1 and hook.got[0] is ev  # the same BetweenLegs

    with pytest.raises(RuntimeError, match=r"^between_legs hook already set$"):
        slot.set(other)
    slot(ev)  # the first hook is kept
    assert len(hook.got) == 2 and hook.got[1] is ev
    assert other.got == []


# ---- Test 4: PrintingRuneSink ----


def test_4_printing_sink_forwards_logs_the_attempt_line_and_returns_the_inner_failure():
    inner = CappedFailingSink("disk full")
    log = Log()
    rec = record(3, 2, O.FAILED, "panel still shown")

    got = PrintingRuneSink(inner, log).write_attempt(rec)

    assert got == Failure("disk full")
    assert len(inner.attempts) == 1 and inner.attempts[0] is rec
    assert log.lines == [("rune 3 attempt 2: failed (panel still shown)", False)]


def test_4_printing_sink_writes_first_adds_no_brackets_for_an_empty_detail_and_returns_the_inner_result_itself():
    events: list = []
    written = Success(None)
    inner = OrderedSink(events, written)
    log = Log(events)
    rec = record(1, 1, O.SOLVED, "")

    got = PrintingRuneSink(inner, log).write_attempt(rec)

    assert got is written
    assert inner.attempts == [rec]
    assert events == [("write", 1), ("log", "rune 1 attempt 1: solved")]
    assert log.lines == [("rune 1 attempt 1: solved", False)]


def test_4_printing_sink_tells_refused_arrow_keys_by_their_value():
    log = Log()
    rec = record(3, 2, O.ARROWS_IGNORED, "arrow keys: REJECTED; chose UP")

    PrintingRuneSink(OrderedSink([], Success(None)), log).write_attempt(rec)

    assert log.lines == [("rune 3 attempt 2: arrow_input_ignored (arrow keys: REJECTED; chose UP)", False)]


# ---- Test 4b: TripLog ----


def test_4_printing_sink_says_a_repeated_round_once_a_minute():
    """A rune she cannot reach comes back every 1.6 s with the same words: one line a minute, every record kept. Other
    words, another rune and a round that pressed the arrows are always said."""
    lines: list[str] = []
    inner = MemoryRuneSink()
    sink = PrintingRuneSink(inner, lambda text, error: lines.append(text))

    def write(n, end_s, outcome=O.UNREACHED, detail="too high", rune=1, pressed=None):
        sink.write_attempt(RuneAttempt(rune, n, 0, round(end_s * 1e9), (90, 51), (90, 60), pressed, pressed, None, False,
                                       outcome, detail, None))

    for n in range(1, 41):  # 1.6 s to 64 s
        write(n, 1.6 * n)
    assert lines == ["rune 1 attempt 1: unreached (too high)", "rune 1 attempt 39: unreached (too high)"]
    write(41, 65.6, detail="off the platform")
    write(42, 67.2)
    write(1, 68.8, rune=2)
    keys = ("UP", "UP", "LEFT", "DOWN")
    write(2, 75, O.FAILED, "", 2, keys)
    write(3, 82, O.FAILED, "", 2, keys)
    assert lines[2:] == ["rune 1 attempt 41: unreached (off the platform)", "rune 1 attempt 42: unreached (too high)",
                         "rune 2 attempt 1: unreached (too high)", "rune 2 attempt 2: failed", "rune 2 attempt 3: failed"]
    assert len(inner.attempts) == 45


def test_4b_trip_log_prints_before_the_trip_returns_its_result_and_keeps_one_entry_per_trip():
    clock = CappedClock()
    log = Log()
    first = RuneSighting(4, (106, 42), S + 100, S + 900, True, 0, S + 50)
    again = RuneSighting(4, (107, 42), S + 100, S + 20 * S, True, 0, S + 50)  # tripped again after SOLVED (R10)
    lost = TripResult(4, 2, O.UNREACHED, (100, 42), lost="off_graph")
    solved = TripResult(4, 1, O.SOLVED, (106, 42))
    starts: list = []

    def during(k: int) -> None:  # inside trip k: the start line is already logged, and the trip takes 7 s
        assert len(log.lines) == k
        starts.append(clock.now)
        clock.sleep(7.0)

    trip = FakeTrip([lost, solved], during=during)
    trip_log = TripLog(trip, clock, log)

    assert trip_log.run(first, 2, 5) is lost
    end_1 = clock.now
    assert trip_log.run(again, 3, 1) is solved

    assert trip.calls == [(first, 2, 5), (again, 3, 1)]
    assert log.lines == [("rune 4 at (106, 42): trip starts after leg (2, 5)", False),
                         ("rune 4 at (107, 42): trip starts after leg (3, 1)", False)]
    entries = trip_log.entries
    assert isinstance(entries, tuple) and len(entries) == 2
    assert starts[0] + 7 * S <= entries[0]["end_ns"] <= end_1  # read on the clock after the trip
    assert starts[1] + 7 * S <= entries[1]["end_ns"] <= clock.now
    assert entries == (
        {"rune": 4, "pos": [106, 42], "first_seen_ns": S + 100, "prev_look_ns": S + 50, "lap": 2, "leg": 5,
         "outcome": "unreached", "attempts": 2, "lost": "off_graph", "end_ns": entries[0]["end_ns"]},
        {"rune": 4, "pos": [107, 42], "first_seen_ns": S + 100, "prev_look_ns": S + 50, "lap": 3, "leg": 1,
         "outcome": "solved", "attempts": 1, "lost": None, "end_ns": entries[1]["end_ns"]},
    )
    assert json.loads(json.dumps(list(entries))) == list(entries)  # plain JSON values, as stop.json will hold them


def test_4b_trip_log_keeps_a_first_look_sighting_s_null_prev_look_and_has_no_entry_before_a_trip():
    clock = CappedClock()
    trip_log = TripLog(FakeTrip([TripResult(1, 1, O.STOPPED, None)]), clock, Log())
    assert trip_log.entries == ()

    trip_log.run(RuneSighting(1, (90, 57), S, S, True, 0, None), 1, 1)

    (entry,) = trip_log.entries
    assert entry["prev_look_ns"] is None  # the rune was there before the run: its spawn time is unknown (R11)
    assert entry["outcome"] == "stopped" and entry["lost"] is None


def test_hook_slot_lets_the_hooks_exception_out():
    """U26R m1 (mutant R1, RUNE250-U26R): a hook's exception leaves `HookSlot.__call__` unchanged, so it reaches
    `RouteWalker.run`'s `finally` (keys released) and the session's exit 7 (R10)."""
    from src.rune_solver.runtime import HookSlot

    error = ValueError("boom")

    def hook(ev) -> None:
        raise error

    slot = HookSlot()
    slot.set(hook)
    with pytest.raises(ValueError) as caught:
        slot(object())  # pyright: ignore[reportArgumentType]
    assert caught.value is error
