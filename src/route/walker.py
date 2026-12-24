"""Walker: one leg of the route as a closed loop (plan task B12, contract C10; design choice DC4).

`RouteWalker.walk_leg` reads the character's position, asks the planner for the next move toward the leg's target,
plays it through the input layer, waits for the character to settle, and repeats from the measured position until
the target is reached, the leg times out, the stop flag is set, or the link is down. It also counts position misses,
off-graph positions and stalls (no new best cost-to-go for `stall_s`). `run` cycles the rotation in laps and writes
the leg and lap records; `stop_now` stops it from another thread (plan task B13, contract C10, decision PB-D4).

Where the plan is silent:
- `MoveEntry.t_ns` is the clock reading taken right after the position read that the move was planned from, the same
  reading that is passed as the layer's `stimulus_ns` when `use_stimulus` is on.
- The settle window (`settle_timeout_s`) is measured from the moment the move's layer call returns, so it includes
  the `min_settle_s` sleep; polling stops once that much time has passed.
- In the settle, a failed read (a miss or a stale frame) is skipped: it is not counted in `misses`, and "two
  consecutive successful reads" compares each successful read with the previous successful read of the same settle.
- A leg's stop flag is checked before every settle poll, not during the `min_settle_s` sleep, so a stop is noticed
  within `min_settle_s`.
- `walk_leg` returns its `LegRecord` and does not write it: `run` writes the leg records to the sink.
- `run` is one-shot: the stop flag and the "run finished" flag are never cleared, so a walker runs once. A stop
  before `run` starts ends it at the first leg.
- `run` releases the keys once on every return path, the empty-rotation `Failure` included (nothing was sent, so the
  call is harmless), and also when an exception leaves it.
- A sink `Failure` is reported through `log` (by default on stderr) once per run, the first one, whether it came from
  `write_leg` or `write_lap`.
- A lap record's `start_ns` is its first leg's `start_ns` and its `end_ns` is its last leg's `end_ns`; a leg that
  ends `STOPPED`, `LINK_DOWN` or `OFF_MAP` is written to the sink and counted in `RunSummary.legs`, its lap is not.
- `max_laps` of 0 (or less) walks the approach leg only and returns reason `"max_laps"`.
- The still rule (off-graph fix, QB213/QB215): while the character cannot be placed on the map, `_Stillness` times how
  long the same position has been read in a row (by the clock; one new position or one miss restarts it, a STALE read
  does not). At `standing_s` the position is attached to the nearest platform line within `standing_band_px`
  (`locate.attach_standing`) and the walker plans from that point; with no line that close it logs one line and ends
  the leg `OFF_MAP` (the run ends too, as for `STOPPED`). A character the strict rules place (`locate.attach`) never
  starts the timer, whether or not the planner finds a path, and every move sent restarts it.
- The rope rule (rope fix, H88, H93, C10 option B): a read the map cannot place (neither `next_move` nor
  `locate.attach` places it), or a placed read that the move sent from that very read left unchanged (a no-op), inside a
  marked rope's zone (`RopeZones.at`, one dict lookup, asked for those reads only), held `rope_still_s` gets
  `planner.rope_move`'s moves in order: blinks to the nearer platform in reach, then one jump off; a move sent restarts
  the 0.1 s hold. With the order used up, a read the map places goes on with the planner's move (the order starts
  again); a read the map cannot place ends the leg `OFF_MAP` with one line. A rope move is not progress (`best` is
  unchanged) and never counts toward a stall by itself; its order restarts when a placed read has moved since the move
  sent from it, when `attach` places the read, or when the read is on another rope. A read outside every zone follows
  the still rule above, unchanged.
- Waiting for a picture (WALKFIX Task 7, QB283 2a): the five waits of `walk_leg` and the settle's wait after a failed
  or stale read end at the next picture, at most `poll_s` later, when the walker has a waiter (`wait_frame`: the session
  passes its position source's `wait_new`). With none (the simulator, the tests' fakes) each is `clock.sleep(poll_s)`
  as before. The still and rope timers count the clock (`_Stillness`), not reads, so reading more often moves neither
  `standing_s` nor `rope_still_s`. In the settle a successful read is still followed by `clock.sleep(poll_s)`
  (WALKFIX170-D1 A), so the two reads it compares are at least `poll_s` apart however often pictures arrive: two
  pictures a few milliseconds apart are equal while the character still walks (one px per 80 ms). Item 3 replaces it.
- Bad pictures (Hong's H152; `bad_picture.BadStretch`): with `WalkerConfig.bad_picture` set (the stop seconds; None,
  the default, turns the rule off), every read of the leg, in `walk_leg` and in the settle, goes to the leg's stretch
  with the clock reading the walker already takes for it: a good read ends the stretch, a failed one (STALE or no
  frame: no new picture; a miss: the dot not found) adds the time since the read before. The stretch starts again at
  the leg's start and at each settle's start. When a failed read in `walk_leg` brings it to the stop seconds, the
  walker logs the stretch's end line and ends the leg `BAD_MINIMAP` instead of waiting, and the run ends as for
  `OFF_MAP` (its lap is not written). The settle never ends the leg on it: its bad tail carries into the next read.
  Nothing else changes for a failed read (the wait, `misses`, the still timer), and no line comes before the stop.
- Failed legs (Hong's H153): with `WalkerConfig.failed_legs_stop` set (how many failed legs stop the run; None, the
  default, keeps the rule before it: a timed-out leg goes on to the next stop and nothing is logged), each stop of the
  rotation, the approach's included, is a slot `_run_laps` walks until a leg reaches it. A leg that ends `TIMED_OUT`,
  with moves or not, is a failed leg: it is counted and the same stop is walked again, with the same lap and leg
  labels, as a new leg record; a leg that reaches its stop sets the count back to zero (LEG237-D1 A: one line in
  `_walk_slot`), so the count spans lap boundaries and a stop is tried at most `failed_legs_stop` times. The stop flag
  is tested after the failed leg is written and before any line: when it is set (the session's sink, F12 or
  `--minutes` ended the run) nothing is logged and the retry's first pass ends it `STOPPED`. Otherwise a failed leg
  that sent a move logs one line, and the failed leg that brings the count to `failed_legs_stop` logs the end line
  instead and ends the run with reason `"unreached"`, its lap not written. A lap record's `legs` is the number of leg
  records in the lap, retries included (LEG237-D3 A): `n` when no leg was retried. `max_laps` of 0 walks the approach
  slot only, with its retries.
- The step observer (route view, contract V2) is optional: it is called at the V2 points of `walk_leg` on the walker's
  thread, and after its first exception it is reported once through `log` and not called again this run. With no
  observer nothing else happens: each call site is one `is not None` test.
- The `between_legs` hook (Feature C, C19, R10, N3PC67-D5): `WalkerConfig.between_legs`, when set, is called with
  `BetweenLegs(lap, leg, record)` on the walker's thread in `run` (`_run_laps`, from `_walk_slot`), right after each
  leg's record is written and before the next leg, the approach leg (lap 0) included, only for a leg that ended
  `REACHED` or `TIMED_OUT` and only when the stop flag is not set (so never after a leg that ends `STOPPED`,
  `LINK_DOWN`, `OFF_MAP` or `BAD_MINIMAP`, nor after a stop). A failed leg that is tried again (H153) gets it, after
  its per-leg line; the failed leg that ends the run with reason `"unreached"` does not (the end returns before the
  hook, LEG237-PLAN 2.3). For a lap's last leg it comes before the lap record is written, and the lap record is
  still built from the leg records alone. No `try` wraps it: an exception from it leaves `run` through its `finally`
  (keys released). With no hook nothing else happens, and the field is out of `WalkerConfig`'s repr (`repr=False`).
- The `between_moves` hook (the farming engine, design 2.2, DES-B2a 2.1): `WalkerConfig.between_moves`, when set, is asked
  with a `BetweenMoves` in `_pass`, after the stop check (7) and before the send, so only for a read the map placed and a
  move the planner chose: never for a rope move (`_rope_rule` counts the try before the send, so a hook that acted there
  would use up tries for moves that were never sent), nor after a failed read, during a wait or a settle, or at the stop.
  The stop flag is looked at again right after it. `NOTHING` sends the move as if there were no hook, and its time
  counts for the leg. `ACTED` (it sent keys) and `HELD` (it only waited) send no move: the next pass reads and plans
  again. Their time is left out of the leg's time-out and of the stall rule by moving `_Leg.start_ns` and
  `last_progress` (the record's `start_ns` stays): the time held whole, the time acted up to `HOOK_LEG_CAP_S` in one leg,
  so a hook that always acts cannot keep a leg alive for ever. Both start the bad-picture stretch again, because
  `BadStretch.bad` would add the hook's whole time to the next bad read. Both also end the rope rule's comparison with
  the last move (`_Leg.sent_from`): it was made for this read already, and comparing the next read again would start a
  used-up rope order from the beginning in place of the planner's move that was put off. `BetweenMoves.settled` is
  about this walker's last settle, also one of the leg before: True when it ended with two equal reads, False when it
  ran out of time and before the first move; `_settle` itself returns the same shape for both, so the flag is
  `_steady`.
- The `next_rotation` hook (the same): `WalkerConfig.next_rotation`, when set, is asked with the same event right after
  each `between_legs` call that did not stop the run (never without a `between_legs` hook). `RESTART` leaves the rest of
  the lap out, also another try of a failed leg, starts the count of failed legs again and goes on with leg 0 of the next
  lap. The lap cut short is written with `LapRecord.cut` and counts neither for `max_laps` nor in
  `RunSummary.laps_completed`; it uses up its lap number. After a lap's last leg, when that leg reached stop 1, the lap
  is whole and not cut, and in lap 0 `RESTART` only starts the count again, because lap 1 begins with leg 0 anyway.
  Neither hook is wrapped in a `try`, and both are out of the config's repr, as `between_legs`.
"""

import math
import sys
import threading
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field, replace
from enum import Enum
from typing import Protocol

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.node import Node
from src.input.input_layer import ActionRecord, InputLayer
from src.input.link import InputError
from src.route.bad_picture import BadStretch
from src.route.leg_log import LapRecord, LegOutcome, LegRecord, LegSink, MoveEntry
from src.route.locate import attach, attach_standing
from src.route.moves import execute
from src.route.params import MovementParams
from src.route.planner import Decision, Move, next_move, rope_move
from src.route.ports import STALE, Clock, PositionSource, StepObserver
from src.route.ports import RealClock as RealClock  # re-exported, so `walker.RealClock` is `ports.RealClock`
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph

_NS_PER_S = 1_000_000_000
_LINK_DOWN = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})
_ENDS_THE_RUN = (LegOutcome.STOPPED, LegOutcome.LINK_DOWN, LegOutcome.OFF_MAP, LegOutcome.BAD_MINIMAP)
_HOOKED = (LegOutcome.REACHED, LegOutcome.TIMED_OUT)  # the outcomes the between_legs hook follows (C19)
_NO_NEW_PICTURE = (STALE, "no frame")  # the failed reads that are the bad-picture rule's stale kind (H152)
_GUARD_PERIOD_S = 0.05  # the stop guard sends release_all this often, in wall time (PB-D4)
_GUARD_JOIN_S = 1.0     # how long run waits for the stop guard to end
HOOK_LEG_CAP_S = 10.0   # how much time of acting between moves is left out of one leg's time-out; the rest counts
_HOOK_CAP_NS = round(HOOK_LEG_CAP_S * _NS_PER_S)


def _print_error(text: str) -> None:
    """`RouteWalker`'s `log` default: the line on stderr, as the CLI prints it."""
    print(text, file=sys.stderr)


class FrameWaiter(Protocol):
    """Waits until a picture newer than the last one read is there, for at most `timeout_s` (`MinimapPositionSource.wait_new`)."""

    def __call__(self, timeout_s: float) -> object: ...


class _Stillness:
    """How long the same position has been read in a row. `see` takes a read and the clock's time for it and returns
    the seconds since this position was first read in the current run of it; a different position starts a new run at
    0, and so does the first read after `reset`. Time, not poll counts: the walker's poll period is not the rule."""

    def __init__(self) -> None:
        self._pos: tuple[int, int] | None = None
        self._since_ns = 0

    def see(self, pos: tuple[int, int], t_ns: int) -> float:
        if pos != self._pos:
            self._pos = pos
            self._since_ns = t_ns
        return (t_ns - self._since_ns) / _NS_PER_S

    def reset(self) -> None:
        self._pos = None


@dataclass
class _Leg:
    """What one `walk_leg` call carries from one pass of its loop to the next: its locals before the split into the
    steps below (cleanup piece W1-7, R20), nothing more. One per call; only `walk_leg` and its steps see it."""

    lap: int
    leg: int
    dst: Node
    params: MovementParams
    clock: Clock
    timeout_ns: float | None
    stall_ns: float
    start_ns: int  # what the time-out counts from; `_ask` moves it, the record's `start_ns` is another value
    last_progress: int
    best: float = math.inf
    entries: list[MoveEntry] = field(default_factory=list)
    misses: int = 0
    off_graph: int = 0
    stalls: int = 0
    still: _Stillness = field(default_factory=_Stillness)  # the character cannot be placed on the map: how long it has read the same
    rope_at: int | None = None  # the rope the last rope move was for (an index into the zones), None before one
    rope_tries: int = 0  # how many moves of rope_move's order have been sent for it
    sent_from: tuple[int, int] | None = None  # the read the last move was sent from; the same read again: no-op. None: do not compare
    sent: int = 0  # the moves that went out; `entries` holds the refused sends too
    hook_ns: int = 0  # the acting time of `between_moves` left out so far, at most `_HOOK_CAP_NS`
    bad: BadStretch | None = None  # the bad-picture rule's stretch (H152); None with the rule off


# what step 5 of a pass gives the send: the position planned from, the decision, and whether it is a rope move
_Planned = tuple[tuple[int, int], Decision, bool]


@dataclass(frozen=True)
class BetweenLegs:
    """What the `between_legs` hook is given (Feature C, C19, R10): the leg just written and its lap and index."""

    lap: int
    leg: int
    record: LegRecord


class HookDid(Enum):
    """What the `between_moves` hook did."""

    NOTHING = "nothing"  # no key and no wait: the walker sends `next_move`
    ACTED = "acted"      # it sent keys: the walker reads the position and plans again
    HELD = "held"        # it sent no key but waited: the walker reads the position and plans again


@dataclass(frozen=True)
class BetweenMoves:
    """What the `between_moves` hook is given: the move the walker is about to send, and what it was planned from."""

    lap: int              # `lap` and `leg` as in `BetweenLegs`: a failed leg that is walked again keeps its numbers
    leg: int
    moves_sent: int       # the moves this leg has sent; the same number as last time: no move went out since
    pos: tuple[int, int]  # the position this pass planned from
    read_ns: int          # the clock right after that read
    next_move: Move       # what the walker sends when the hook does nothing
    settled: bool         # the last move ended with the character standing still; False: it ran out of time, or no move yet


class LapStep(Enum):
    """What the `next_rotation` hook answers."""

    GO_ON = "go_on"      # the rotation goes on as without the hook
    RESTART = "restart"  # this lap ends here; the next one starts with its leg 0, from stop 1


@dataclass(frozen=True)
class WalkerConfig:
    use_stimulus: bool = True  # pass stimulus_ns to InputLayer (runtime); the simulator uses False
    leg_timeout_s: float | None = None
    max_laps: int | None = None
    # Feature C's hook (C19): called in `_walk_slot` between legs; repr=False keeps the repr the trace test pins
    between_legs: Callable[[BetweenLegs], None] | None = field(default=None, repr=False)
    # the bad-picture rule's stop seconds (H152), None = off; repr=False keeps the repr the trace test pins
    bad_picture: float | None = field(default=None, repr=False)
    # how many failed legs in a row stop the run (H153), None = off (a timed-out leg goes on to the next stop); repr=False
    # keeps the repr the trace test pins
    failed_legs_stop: int | None = field(default=None, repr=False)
    # the farming engine's two hooks (module docstring), None = today's walk; repr=False keeps the repr the trace test pins
    between_moves: Callable[[BetweenMoves], HookDid] | None = field(default=None, repr=False)
    next_rotation: Callable[[BetweenLegs], LapStep] | None = field(default=None, repr=False)


@dataclass(frozen=True)
class RunSummary:
    laps_completed: int  # whole laps; one that `next_rotation` cut short is not counted
    legs: int
    reason: str  # "max_laps" | "stopped" | "link_down" | "off_map" | "bad_minimap" | "unreached" (H153)


@dataclass
class _Tally:
    """What `_run_laps` counts across its slots: the legs walked (`RunSummary.legs`) and the failed legs in a row (H153);
    and whether the `next_rotation` hook asked for a new lap after the leg just walked."""

    legs: int = 0
    failed: int = 0
    restart: bool = False


class RouteWalker:
    def __init__(
        self,
        rg: RouteGraph,
        rotation: Sequence[Node],
        layer: InputLayer,
        positions: PositionSource,
        clock: Clock,
        sink: LegSink,
        rng: np.random.Generator,
        config: WalkerConfig = WalkerConfig(),
        *,
        observer: StepObserver | None = None,
        log: Callable[[str], None] = _print_error,
        ropes: RopeZones = RopeZones.EMPTY,
        wait_frame: FrameWaiter | None = None,
    ) -> None:
        self._rg = rg
        self._rotation = tuple(rotation)
        self._layer = layer
        self._positions = positions
        self._clock = clock
        self._sink = sink
        self._rng = rng
        self._config = config
        self._stop = threading.Event()  # set by stop_now; walk_leg only reads it
        self._steady = False  # the last settle ended with two equal reads (`BetweenMoves.settled`)
        self._finished = threading.Event()  # "run finished": set once run is about to return
        self._lock = threading.Lock()  # makes "start the stop guard" and "set run finished" one step each
        self._guard: threading.Thread | None = None
        self._sink_failure_printed = False
        self._observer = observer
        self._log_line = log  # the app run's log goes to the message list (route tab H71); `_log` is the sink check
        self._ropes = ropes  # the map's rope zones (H88); `RopeZones.EMPTY` for a map with no rope file
        self._wait_frame = wait_frame  # wakes the walker's idle waits on a new picture (QB283 2a); None: sleep `poll_s`

    def walk_leg(self, lap: int, leg: int, src: Node | None, dst: Node) -> LegRecord:
        """Walk from the character's current position to `dst`; the record says how the leg ended."""
        params = self._rg.params
        clock = self._clock
        timeout_ns = None if self._config.leg_timeout_s is None else self._config.leg_timeout_s * _NS_PER_S
        stall_ns = params.stall_s * _NS_PER_S
        start_ns = clock.now_ns()
        if self._observer is not None:
            self._emit(self._observer.leg, start_ns, lap, leg, None if src is None else src.minimap_position,
                       dst.minimap_position)
        s = _Leg(lap, leg, dst, params, clock, timeout_ns, stall_ns, start_ns, last_progress=start_ns)
        if self._config.bad_picture is not None:
            s.bad = BadStretch(self._config.bad_picture)
            s.bad.restart(start_ns)
        outcome = None
        while outcome is None:
            outcome = self._pass(s)

        record = LegRecord(
            lap=lap,
            leg=leg,
            src=None if src is None else src.minimap_position,
            dst=dst.minimap_position,
            start_ns=start_ns,
            end_ns=clock.now_ns(),
            outcome=outcome,
            moves=tuple(s.entries),
            misses=s.misses,
            off_graph=s.off_graph,
            stalls=s.stalls,
        )
        if self._observer is not None:
            self._emit(self._observer.leg_end, record.end_ns, record.outcome.value, record.misses, record.off_graph,
                       record.stalls)
        return record

    def _pass(self, s: _Leg) -> LegOutcome | None:
        """One pass of `walk_leg`'s loop: the checks 1 to 3, a read (4), the move it gives (5), the progress (6), the
        stop check before the send (7) and the `between_moves` hook, the send and the settle (8). Returns how the leg
        ended, or None for the next pass (the loop's `continue` and its end)."""
        if self._stop.is_set():  # 1
            return LegOutcome.STOPPED
        now = s.clock.now_ns()
        if s.timeout_ns is not None and now - s.start_ns > s.timeout_ns:  # 2
            return LegOutcome.TIMED_OUT
        self._count_stall(s, now)  # 3

        got = self._read(s)  # 4
        if got is None or isinstance(got, LegOutcome):
            return got
        read_pos, read_ns = got

        chosen = self._plan(s, read_pos, read_ns)  # 5
        if chosen is None or isinstance(chosen, LegOutcome):
            return chosen
        pos, decision, on_rope = chosen
        move = decision.move
        if move is None:
            if self._observer is not None:
                self._emit(self._observer.reached, read_ns, pos)
            return LegOutcome.REACHED

        self._progress(s, decision, on_rope, now)  # 6
        if self._stop.is_set():  # 7
            return LegOutcome.STOPPED
        if self._config.between_moves is not None and not on_rope:
            did = self._ask(self._config.between_moves, s, move, pos, read_ns)
            if self._stop.is_set():
                return LegOutcome.STOPPED
            if did is not HookDid.NOTHING:
                return None
        return self._send(s, move, decision, pos, read_pos, read_ns)

    def _ask(self, hook: Callable[[BetweenMoves], HookDid], s: _Leg, move: Move, pos: tuple[int, int],
             read_ns: int) -> HookDid:
        """Ask the `between_moves` hook about `move`. The time it acted (up to `HOOK_LEG_CAP_S` in one leg) or held is
        left out of the leg's time-out and of the stall rule, the bad-picture stretch starts again after it, and the next
        read is not compared with the last move's. No `try`: an exception leaves `run` through its `finally`."""
        asked_ns = s.clock.now_ns()
        did = hook(BetweenMoves(s.lap, s.leg, s.sent, pos, read_ns, move, self._steady))
        if did is HookDid.NOTHING:
            return did
        now = s.clock.now_ns()
        spent = now - asked_ns
        if did is HookDid.ACTED:
            spent = min(spent, _HOOK_CAP_NS - s.hook_ns)
            s.hook_ns += spent
        s.start_ns += spent
        s.last_progress += spent
        s.sent_from = None  # this read was compared with the last move already: the move put off is still owed
        if s.bad is not None:
            s.bad.restart(now)
        return did

    def _count_stall(self, s: _Leg, now: int) -> None:
        """Check 3: no new best cost-to-go for `stall_s` counts a stall and starts the wait for one again."""
        if now - s.last_progress > s.stall_ns:
            s.stalls += 1
            s.last_progress = now
            if self._observer is not None:
                self._emit(self._observer.stall, now, s.best)

    def _read(self, s: _Leg) -> tuple[tuple[int, int], int] | LegOutcome | None:
        """Step 4: one position read and the clock right after it. A failed read (a miss is counted and restarts the
        still timer, a STALE one does neither) is reported and waited on, and gives None; with the bad-picture rule on,
        one that brings the stretch to its stop seconds logs the end line and gives `BAD_MINIMAP`, with no wait."""
        read = self._positions.read()
        read_ns = s.clock.now_ns()
        if not is_successful(read):
            if read.failure() != STALE:
                s.misses += 1
                s.still.reset()
            if self._observer is not None:
                self._emit(self._observer.read_failed, read_ns, read.failure())
            if s.bad is not None and s.bad.bad(read_ns, stale=read.failure() in _NO_NEW_PICTURE):
                x, y = s.dst.minimap_position
                self._log_line(s.bad.end_text(f"was walking to ({x}, {y}) on the minimap"))
                return LegOutcome.BAD_MINIMAP
            self._wait(s.params.poll_s)
            return None
        if s.bad is not None:
            s.bad.good(read_ns)
        return read.unwrap(), read_ns

    def _plan(self, s: _Leg, pos: tuple[int, int], read_ns: int) -> _Planned | LegOutcome | None:
        """Step 5: the planner's move from the read `pos`, or the rope rule's or the still rule's where they apply.
        Returns the position planned from, the decision and whether it is a rope move; `OFF_MAP` when the leg ends; or
        None after a wait."""
        planned = next_move(self._rg, pos, s.dst, self._rng)
        rope = None  # the marked rope this pass gives the rope rule's move for, if any
        if is_successful(planned):
            if pos == s.sent_from:  # the move sent from this very read left it the same: it did nothing (C10, H93)
                rope = self._ropes.at(pos)  # asked only after a no-op: a placed read that moved costs no lookup
            if rope is None:
                s.still.reset()
                s.rope_at, s.rope_tries = None, 0
        else:
            s.off_graph += 1
            if self._observer is not None:
                self._emit(self._observer.no_plan, read_ns, pos, planned.failure())
            if is_successful(attach(self._rg, pos)):  # placed by A1-A3, but no path: waiting is as today
                s.still.reset()
                s.rope_at, s.rope_tries = None, 0
                self._wait(s.params.poll_s)
                return None
            rope = self._ropes.at(pos)  # a read the map cannot place always asks the zones (a placed read asks only after a no-op, above)
        if rope is not None:  # on a marked rope (H88), or a placed read there that a move left unchanged (C10)
            return self._rope_rule(s, rope, pos, read_ns, planned)
        if not is_successful(planned):
            return self._still_rule(s, pos, read_ns)
        return pos, planned.unwrap(), False

    def _rope_rule(self, s: _Leg, rope: int, pos: tuple[int, int], read_ns: int,
                   planned: Result[Decision, str]) -> _Planned | LegOutcome | None:
        """The rope rule's part of step 5 (H88, H93, C10 option B): once the read has held `rope_still_s`, the next move
        of `planner.rope_move`'s order for this rope, a rope move; with the order used up, the planner's move for a read
        the map places, else `OFF_MAP` with one line."""
        params = s.params
        if s.still.see(pos, read_ns) < params.rope_still_s:
            self._wait(params.poll_s)
            return None
        if rope != s.rope_at:
            s.rope_at, s.rope_tries = rope, 0
        mark = self._ropes.mark(rope)
        rope_choice = rope_move(mark, pos, s.dst, s.rope_tries, self._rg.reach_v, params.rope_blink_tries)
        if rope_choice is None and is_successful(planned):
            # the order is used up, but the map places this read: the run goes on (ROPE158-C10B-p2-D1). The order
            # starts again and the planner's move is sent; a read the map cannot place still ends the run below.
            s.rope_at, s.rope_tries = None, 0
            return pos, planned.unwrap(), False
        if rope_choice is None:
            self._log_line(f"the character is on the rope at x {mark.x}, at ({pos[0]}, {pos[1]}), and "
                           "could not get off it; ending the run")
            return LegOutcome.OFF_MAP
        s.rope_tries += 1
        return pos, Decision(rope_choice, s.best if math.isfinite(s.best) else 0.0, None), True

    def _still_rule(self, s: _Leg, pos: tuple[int, int], read_ns: int) -> _Planned | LegOutcome | None:
        """The still rule's part of step 5 (H85): a read the map cannot place, held `standing_s`, is attached to the
        nearest platform line within `standing_band_px` and planned from there; with no line that close, `OFF_MAP`
        with one line."""
        params = s.params
        if s.still.see(pos, read_ns) < params.standing_s:
            self._wait(params.poll_s)
            return None
        snapped = attach_standing(self._rg, pos)  # standing where the map cannot place it
        if not is_successful(snapped):
            self._log_line(f"the character is {snapped.failure()}; ending the run")
            return LegOutcome.OFF_MAP
        pos = snapped.unwrap()
        s.rope_at, s.rope_tries = None, 0  # standing on a platform line: off the rope, so its order starts again
        planned = next_move(self._rg, pos, s.dst, self._rng)
        if not is_successful(planned):
            self._wait(params.poll_s)
            return None
        return pos, planned.unwrap(), False

    def _progress(self, s: _Leg, decision: Decision, on_rope: bool, now: int) -> None:
        """Step 6: a new best cost-to-go is progress. A rope move is never progress, and it never trips the stall count
        on its own."""
        if on_rope:
            s.last_progress = now
        elif decision.cost_to_go_s < s.best - s.params.progress_eps_s:
            s.best = decision.cost_to_go_s
            s.last_progress = now

    def _send(self, s: _Leg, move: Move, decision: Decision, pos: tuple[int, int], read_pos: tuple[int, int],
              read_ns: int) -> LegOutcome | None:
        """Step 8: send `move` through the input layer and settle. Returns `LINK_DOWN` or `STOPPED` when the leg ends,
        else None."""
        if self._observer is not None:
            self._emit(
                self._observer.planned, read_ns, pos, move.kind.value,
                None if move.direction is None else move.direction.name, move.walk_ms, decision.cost_to_go_s,
                None if decision.toward is None else decision.toward.minimap_position,
            )
        stimulus_ns = read_ns if self._config.use_stimulus else None
        sent = execute(self._layer, move, stimulus_ns)
        failure = None if is_successful(sent) else sent.failure()
        s.still.reset()  # a move was sent: a no-op needs another 0.5 s in a row before the next loose attach
        # the read, not a snapped point: the next read is compared with it. A send that failed pressed no key, so
        # the same read after it is not a move that did nothing (C10 option B, ROPE159-C10B-F1 M3)
        s.sent_from = read_pos if failure is None else None
        if failure is None:
            s.sent += 1
        if self._observer is not None:
            self._emit(self._observer.sent, s.clock.now_ns(), *_sent_values(sent))
        entry = MoveEntry(
            t_ns=read_ns,
            pos=pos,
            kind=move.kind.value,
            direction=None if move.direction is None else move.direction.name,
            walk_ms=move.walk_ms,
            cost_to_go_s=decision.cost_to_go_s,
            input="ok" if failure is None else failure.name,
            settled=None,
        )
        if failure in _LINK_DOWN:
            s.entries.append(entry)
            return LegOutcome.LINK_DOWN

        settled, stopped = self._settle(s)
        if self._observer is not None:
            self._emit(self._observer.settled, s.clock.now_ns(), settled, stopped)
        s.entries.append(replace(entry, settled=settled))
        if stopped:
            return LegOutcome.STOPPED
        return None

    def run(self) -> Result[RunSummary, str]:
        """Walk the approach leg (lap 0), then laps 1, 2, ... of the rotation until stopped, the link is down or
        `max_laps` laps are done. Returns `Failure` for an empty rotation."""
        try:
            if not self._rotation:
                return Failure("rotation is empty: there is no first node to walk to")
            return Success(self._run_laps())
        finally:
            try:
                self._layer.release_all()
            finally:
                with self._lock:
                    self._finished.set()
                    guard = self._guard
                if guard is not None:
                    guard.join(timeout=_GUARD_JOIN_S)

    def stop_now(self) -> None:
        """Stop the run from any thread, any number of times: the walker sees the flag at its next check, the keys
        are released now (cutting a `play` in flight), and a daemon guard thread keeps releasing them every 50 ms
        until `run` has finished, so a move that starts inside `InputLayer`'s reaction wait is cut too (PB-D4)."""
        self._stop.set()
        self._layer.release_all()
        with self._lock:
            if self._guard is None and not self._finished.is_set():
                self._guard = threading.Thread(target=self._guard_loop, name="route-stop-guard", daemon=True)
                self._guard.start()

    def _guard_loop(self) -> None:
        while True:
            time.sleep(_GUARD_PERIOD_S)
            if self._finished.is_set():
                return
            self._layer.release_all()

    def _run_laps(self) -> RunSummary:
        rotation = self._rotation
        n = len(rotation)
        self._sink_failure_printed = False
        tally = _Tally()
        laps = 0

        ended = self._walk_slot(0, 0, None, 0, [], tally)
        if ended is not None:
            return RunSummary(laps, tally.legs, ended)
        if tally.restart:  # lap 1 begins with leg 0 anyway: only the count of failed legs starts again
            tally.restart, tally.failed = False, 0

        lap = 1
        while self._config.max_laps is None or laps < self._config.max_laps:  # a cut lap has a number but does not count
            records: list[LegRecord] = []
            cut = False
            for i in range(n):
                ended = self._walk_slot(lap, i, rotation[i], (i + 1) % n, records, tally)
                if ended is not None:
                    return RunSummary(laps, tally.legs, ended)
                if tally.restart:
                    tally.restart, tally.failed = False, 0
                    cut = i < n - 1 or records[-1].outcome != LegOutcome.REACHED
                    break
            all_reached = all(r.outcome == LegOutcome.REACHED for r in records)
            self._log(self._sink.write_lap(
                LapRecord(lap, records[0].start_ns, records[-1].end_ns, len(records), all_reached, cut)))
            if not cut:
                laps += 1
            lap += 1
        return RunSummary(laps, tally.legs, "max_laps")

    def _walk_slot(
        self, lap: int, leg: int, src: Node | None, stop: int, records: list[LegRecord], tally: _Tally
    ) -> str | None:
        """One slot of `_run_laps` (H153): walk to rotation stop `stop`, appending and writing each leg record, and with
        `failed_legs_stop` set walk the same stop again after a failed (`TIMED_OUT`) leg. Returns the run's end reason,
        or None to go on to the next slot (the stop was reached, or, with the rule off, any leg that does not end the
        run) or, with `tally.restart` set, to the next lap."""
        dst = self._rotation[stop]
        stop_after = self._config.failed_legs_stop
        while True:
            record = self.walk_leg(lap, leg, src, dst)
            records.append(record)
            self._log(self._sink.write_leg(record))
            tally.legs += 1
            if record.outcome in _ENDS_THE_RUN:
                return _reason(record)
            if record.outcome == LegOutcome.REACHED:
                tally.failed = 0  # LEG237-D1 A: a reached stop starts the count again (the one place of the reset)
                self._between_legs(lap, leg, record, tally)
                return None
            if stop_after is None:  # the rule off: a timed-out leg goes on to the next stop, as before H153
                self._between_legs(lap, leg, record, tally)
                return None
            tally.failed += 1
            if self._stop.is_set():  # (a) the run was ended in or after this leg: no line; the retry ends it STOPPED
                continue
            where = f"stop {stop + 1} at ({dst.minimap_position[0]}, {dst.minimap_position[1]})"
            seconds = f"{self._config.leg_timeout_s:g} s"
            if tally.failed < stop_after:  # (b) one line for a failed leg that sent a move, then the same stop again
                if record.moves:
                    sent = "1 move was" if len(record.moves) == 1 else f"{len(record.moves)} moves were"
                    self._log_line(f"leg to {where}: not reached in {seconds} although {sent} sent "
                                   f"(try {tally.failed} of {stop_after}); trying the same stop again")
                self._between_legs(lap, leg, record, tally)  # C19: this failed leg is retried; end (c) returns before the hook
                if tally.restart:
                    return None
                continue
            self._log_line(f"the character did not reach {where} in {stop_after} tries of {seconds} each; the run "  # (c)
                           "stops here. Is the game window in front, and is the character free to move?")
            return "unreached"

    def _between_legs(self, lap: int, leg: int, record: LegRecord, tally: _Tally) -> None:
        """Call the config's `between_legs` hook (Feature C, C19, R10) for the leg just written, when it is set, the leg
        ended `REACHED` or `TIMED_OUT` and no stop has come, then ask the `next_rotation` hook, when it is set and there
        is still no stop, whether the lap ends here (`tally.restart`). No `try`: an exception leaves `run` through its
        `finally`."""
        hook = self._config.between_legs
        if hook is not None and record.outcome in _HOOKED and not self._stop.is_set():
            ev = BetweenLegs(lap, leg, record)
            hook(ev)
            ask = self._config.next_rotation
            if ask is not None and not self._stop.is_set():
                tally.restart = ask(ev) is LapStep.RESTART

    def _log(self, written: Result[None, str]) -> None:
        """A sink `Failure` is reported once per run and the walk goes on."""
        if not is_successful(written) and not self._sink_failure_printed:
            self._sink_failure_printed = True
            self._log_line(f"leg log write failed (not reported again this run): {written.failure()}")

    def _emit(self, call: Callable[..., None], *args: object) -> None:
        """Call one observer method. Its first exception is reported through `log` once and the observer is dropped
        for the rest of the run (plan choice 2), so an observer bug never ends a walk."""
        try:
            call(*args)
        except Exception as exc:
            self._observer = None
            self._log_line(f"route view observer failed, not called again this run: {type(exc).__name__}: {exc}")

    def _wait(self, seconds: float) -> None:
        """The walker's idle wait: until the next picture, for at most `seconds`, when it has a waiter; else a sleep."""
        if self._wait_frame is not None:
            self._wait_frame(seconds)
        else:
            self._clock.sleep(seconds)

    def _settle(self, s: _Leg) -> tuple[tuple[int, int] | None, bool]:
        """Wait for the character to stop moving after a move.

        Sleeps `min_settle_s`, then reads until two consecutive successful reads are equal (that position is the
        result) or `settle_timeout_s` has passed since the settle began (the last successful read, or None). After a
        successful read it sleeps `poll_s`, so the two reads it compares are at least `poll_s` apart however often
        pictures arrive (WALKFIX170-D1 A); after a failed or stale read it waits for the next picture (`_wait`).
        With the bad-picture rule on, the leg's stretch starts again at the settle's start and gets every read, with the
        loop's own clock reading; the settle never ends the leg on it.
        Returns `(settled, stopped)`; `stopped` is True when the stop flag was set before a poll. `_steady` keeps whether
        it ended with two equal reads, which the result does not tell.
        """
        params = self._rg.params
        clock = self._clock
        start_ns = clock.now_ns()
        if s.bad is not None:
            s.bad.restart(start_ns)
        timeout_ns = params.settle_timeout_s * _NS_PER_S
        self._steady = False
        clock.sleep(params.min_settle_s)
        last: tuple[int, int] | None = None
        while (now := clock.now_ns()) - start_ns < timeout_ns:
            if self._stop.is_set():
                return last, True
            read = self._positions.read()
            if is_successful(read):
                if s.bad is not None:
                    s.bad.good(now)
                current = read.unwrap()
                if current == last:
                    self._steady = True
                    return current, False
                last = current
                clock.sleep(params.poll_s)  # WALKFIX170-D1 A: the two reads compared stay poll_s apart (item 3 replaces this)
            else:
                if s.bad is not None:
                    s.bad.bad(now, stale=read.failure() in _NO_NEW_PICTURE)
                self._wait(params.poll_s)  # no new picture yet, or a miss: wake on the next picture (QB283 2a)
        return last, False


def _reason(record: LegRecord) -> str:
    """The `RunSummary.reason` for a leg that ends the run."""
    if record.outcome == LegOutcome.STOPPED:
        return "stopped"
    if record.outcome == LegOutcome.BAD_MINIMAP:
        return "bad_minimap"
    return "off_map" if record.outcome == LegOutcome.OFF_MAP else "link_down"


def _sent_values(
    sent: Result[ActionRecord, InputError],
) -> tuple[str, float | None, float | None, tuple[tuple[int, int], ...]]:
    """The `sent` observer values after `execute` (contract V2): `input`, `reaction_ms`, `waited_ms` and `keys`. On
    success they are `"ok"`, the reaction draw's ms (None without a stimulus), the wait and the played steps as
    `(delta_100us, mask)`; on failure the error's name, None, None and `()`."""
    if not is_successful(sent):
        return sent.failure().name, None, None, ()
    rec = sent.unwrap()
    reaction_ms = None if rec.reaction is None else rec.reaction.ms
    return "ok", reaction_ms, rec.waited_ms, tuple((step.delta_100us, int(step.mask)) for step in rec.plan.steps)
