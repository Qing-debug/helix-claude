"""The rune trip's approach (plan contract R9, approach part; plan task C15, build units U15 and U16).

`ground_point` is the point the walker reads when the character stands at the rune; `target_node` is the map node the
approach walks to; `in_reach` says whether a read is close enough to press Space. `Approach.run` takes the character
there: B's `walk_leg` to the target node, then short final walks (C15 steps 1-6); after each final walk,
`Approach.leave_rope` (C15 step 7) gets the character off a rope when the walk left a read the map places, inside a
marked rope's zone, exactly unchanged. While the minimap picture is bad in leave_rope's hold, no key is sent, and
once it has been bad for `bad_minimap_stop_s` (10 s) in all the approach ends with `BAD_MINIMAP`, which ends the run
(H150); both the start of the problem and the end are told in plain words through `log` (H151). The rune trip itself
(C18) comes in a later unit.
"""

import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.controller.node import Node
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.route.leg_log import LegOutcome, LegRecord
from src.route.locate import attach, attach_standing
from src.route.moves import execute
from src.route.planner import rope_move
from src.route.ports import STALE, Clock, PositionSource
from src.route.position import DOT_TO_FOOT_PX
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.walker import RouteWalker
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import RuneParams

_NS_PER_S = 1_000_000_000
_LINK_DOWN = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})  # as the walker's `_LINK_DOWN`


def ground_point(rune_pos: tuple[int, int], params: RuneParams) -> tuple[int, int]:
    """The foot point (H85) when the character stands at the rune with its dot `rune_dy_px` below the icon's centre.

    RUNE222-U03-D1 = B: `rune_dy_px` keeps R7's meaning (dot y minus icon y), so the foot point adds DOT_TO_FOOT_PX.
    """
    x, y = rune_pos
    return (x, y + params.rune_dy_px + DOT_TO_FOOT_PX)


def target_node(rg: RouteGraph, rune_pos: tuple[int, int], params: RuneParams) -> Result[tuple[Node, int], str]:
    """The node the approach walks to, and its platform index.

    `attach` of the ground point; if that fails, the loose attach (RUNE222-U03-D3 = C'): `attach_standing` snaps it to
    the nearest platform line within standing_band_px, and `attach` places the snapped point. Both failing returns
    the Failure of `attach` on the ground point. The node is the one on the anchor's platform nearest by x (ties go to
    platform order).
    """
    ground = ground_point(rune_pos, params)
    anchored = attach(rg, ground)
    if not is_successful(anchored):
        snapped = attach_standing(rg, ground)
        if not is_successful(snapped):
            return Failure(anchored.failure())
        anchored = attach(rg, snapped.unwrap())
        if not is_successful(anchored):
            return Failure(anchored.failure())
    anchor = anchored.unwrap()
    # A1-A3 always set the platform index (route/locate.py); the Optional is the type of Anchor.platform.
    assert anchor.platform is not None
    gx = ground[0]
    node = min(rg.terrain.platforms[anchor.platform], key=lambda n: abs(n.minimap_position[0] - gx))
    return Success((node, anchor.platform))


def in_reach(char_pos: tuple[int, int], rune_pos: tuple[int, int], params: RuneParams) -> bool:
    """Whether the raw read `char_pos` is within reach of the rune: `reach_px` on x and `same_platform_px` on y,
    measured from `ground_point`."""
    gx, gy = ground_point(rune_pos, params)
    return abs(char_pos[0] - gx) <= params.reach_px and abs(char_pos[1] - gy) <= params.same_platform_px


def _unplaced_on_rope(rg: RouteGraph, ropes: RopeZones, pos: tuple[int, int]) -> bool:
    """A read the strict attach cannot place, inside a marked rope's zone: the character on that rope (H88, H93). The
    walker's own test (its `_plan` asks the zones for a read neither `next_move` nor `attach` places). C15 step 4 and
    C18 step 3 both call it, so the approach and the trip cannot differ (RUNE225-F1R-D1 = A). Never True with
    `RopeZones.EMPTY`."""
    return ropes.at(pos) is not None and not is_successful(attach(rg, pos))


def _xy(pos: tuple[int, int]) -> str:
    return f"({pos[0]}, {pos[1]})"


def _print_error(text: str) -> None:
    """`Approach`'s `log` default: the line on stderr, as the walker's own default (walker.py `_print_error`)."""
    print(text, file=sys.stderr)


def _bad_minimap_text(held: tuple[int, int], stale_ns: int, missed_ns: int, limit_s: float) -> str:
    """The end of the rope hold on a bad minimap (H150), in plain words (H151): what was wrong, for how long, and
    that the run stops because of it."""
    parts = []
    if stale_ns:
        parts.append(f"it stopped updating for {stale_ns / _NS_PER_S:.1f} s")
    if missed_ns:
        parts.append(f"the character's dot could not be found on it for {missed_ns / _NS_PER_S:.1f} s")
    return (f"minimap problem: the minimap picture was bad for {limit_s:g} s in all while the bot waited to get the "
            f"character off the rope at {_xy(held)} ({' and '.join(parts)}); the run stops here, and no key was sent "
            f"while the picture was bad")


@dataclass(frozen=True)
class ApproachResult:
    """How `Approach.run` ended (R9)."""

    outcome: AttemptOutcome | None  # None: in reach; else UNREACHED, STOPPED, LINK_DOWN or BAD_MINIMAP (H150: the
    #   rope hold's minimap picture stayed bad; it ends the run, and `detail` says why in plain words, H151)
    char_pos: tuple[int, int] | None  # the last position read (leave_rope's reads included)
    target: tuple[int, int] | None  # the target node's minimap position; None if the rune did not attach
    legs: int  # walk_leg calls
    walks: int  # final-approach walks sent
    t_arrived_ns: int | None  # clock time of the read that found the character in reach (Space's stimulus, DC6)
    detail: str
    lost: bool  # the character is lost: walk_leg TIMED_OUT with no move (the 60 s leg timeout, H44), or walk_leg
    #   OFF_MAP (H85, H88; RUNE222-U03-D2 = A). A 2 s no-position read is not lost (Hong, QB98, H44)
    lost_source: str | None  # why `lost` (RUNE224-U04-D1 = A): "no_position" or "off_graph" for the no-move
    #   TIMED_OUT, by session._LostLegSink's rule ("off_graph" when the record's off_graph count is not 0), "off_map"
    #   for OFF_MAP; None when `lost` is False


@dataclass
class _Run:
    """The counts of one `Approach.run` so far, and its result for each way it ends."""

    target: tuple[int, int] | None
    legs: int = 0
    walks: int = 0
    char_pos: tuple[int, int] | None = None
    rope_keys: int = 0  # the rope keys `leave_rope` sent in this run (per run: RUNE225-F1R-m3)

    def end(self, outcome: AttemptOutcome | None, detail: str, *, t_arrived_ns: int | None = None,
            lost: bool = False, lost_source: str | None = None) -> ApproachResult:
        if self.rope_keys:
            detail = f"{detail}; rope keys: {self.rope_keys}"
        return ApproachResult(outcome, self.char_pos, self.target, self.legs, self.walks, t_arrived_ns, detail, lost,
                              lost_source)


@dataclass(frozen=True)
class RopeExit:
    """What `Approach.leave_rope` did (R9, RUNE225-U05-D1 = A)."""

    outcome: AttemptOutcome | None  # None: the caller goes on (no trigger, the read moved, no read, or the order is
    #   used up); else STOPPED, LINK_DOWN or BAD_MINIMAP (H150: the hold's minimap picture stayed bad; ends the run)
    keys: tuple[str, ...]  # the rope keys sent, in order, as "<MoveKind value> <Key name>", e.g. "teleport UP"
    detail: str = ""  # for BAD_MINIMAP, what was wrong with the picture, for how long, and that the run stops (H151)


def _leg_end(record: LegRecord, r: _Run) -> ApproachResult | None:
    """C15 step 2: the result a `walk_leg` record ends the run with, or None to go on (REACHED)."""
    where = f"walk to {_xy(r.target)}" if r.target is not None else "walk"
    outcome = record.outcome
    if outcome is LegOutcome.REACHED:
        return None
    if outcome is LegOutcome.STOPPED:
        return r.end(AttemptOutcome.STOPPED, f"{where} stopped")
    if outcome is LegOutcome.LINK_DOWN:
        return r.end(AttemptOutcome.LINK_DOWN, f"{where}: link down")
    if outcome is LegOutcome.OFF_MAP:
        # The walker's still rule found no platform within 6 px, or its rope rule could not get the character off a
        # rope; it printed its one line. C18 ends the trip; the next rotation leg ends the run off_map (U03-D2 = A).
        return r.end(AttemptOutcome.UNREACHED, f"{where} ended off the map", lost=True, lost_source="off_map")
    # TIMED_OUT: lost only with no move (the 60 s leg timeout, B19-D1's lost character, N4 B6)
    lost = not record.moves
    source = ("off_graph" if record.off_graph != 0 else "no_position") if lost else None
    return r.end(AttemptOutcome.UNREACHED, f"{where} timed out", lost=lost, lost_source=source)


class Approach:
    """Walks the character to within reach of a rune (C15). Every wait is `clock.sleep(poll_s)`: there is no frame
    waiter (R9; C20 passes none). `log` takes the approach's console lines: only the rope hold's minimap notices
    (H150, H151); the session passes its `_error_line`, as to the walker."""

    def __init__(self, rg: RouteGraph, walker: RouteWalker, layer: InputLayer, positions: PositionSource,
                 clock: Clock, stop: threading.Event, params: RuneParams = RuneParams(),
                 use_stimulus: bool = True, ropes: RopeZones = RopeZones.EMPTY,
                 log: Callable[[str], None] = _print_error) -> None:
        self._rg = rg
        self._walker = walker
        self._layer = layer
        self._positions = positions
        self._clock = clock
        self._stop = stop
        self._params = params
        self._use_stimulus = use_stimulus
        self._ropes = ropes  # the map's zones, the walker's own (RUNE222-U03-D3 = C')
        self._log = log
        self._last_pos: tuple[int, int] | None = None  # the last successful read, whoever read it (`_read_position`)

    def run(self, rune_pos: tuple[int, int], lap: int, leg: int) -> ApproachResult:
        """C15 steps 1-6. `lap` and `leg` are the rotation leg that just ended, passed to `walk_leg` as labels only;
        its record is written nowhere (hard rule 6 keeps rune trips out of legs.jsonl). Never raises."""
        params = self._params
        moves = self._rg.params
        found = target_node(self._rg, rune_pos, params)
        if not is_successful(found):  # step 1: no walk_leg and no key
            return _Run(None).end(AttemptOutcome.UNREACHED, str(found.failure()))
        node, platform = found.unwrap()
        r = _Run(node.minimap_position)
        gx, gy = ground_point(rune_pos, params)
        walk_needed = True  # every run starts with a walk_leg
        while True:
            # Step 2.
            if self._stop.is_set():
                return r.end(AttemptOutcome.STOPPED, "stopped")
            if walk_needed:
                if r.legs == params.approach_legs:
                    return r.end(AttemptOutcome.UNREACHED,
                                 f"off the rune's platform after {r.legs} walks to {_xy(node.minimap_position)}")
                r.legs += 1
                ended = _leg_end(self._walker.walk_leg(lap, leg, None, node), r)
                if ended is not None:
                    return ended
                walk_needed = False
            # Step 3.
            read = self._read()
            if read is None:
                return r.end(AttemptOutcome.UNREACHED, "no position read")
            if isinstance(read, AttemptOutcome):
                return r.end(read, "stopped")
            pos, t = read
            r.char_pos = pos
            # Step 4: on a rope (back to walk_leg, whose rope rule gets the character off it), then in reach.
            if _unplaced_on_rope(self._rg, self._ropes, pos):
                walk_needed = True
                continue
            if in_reach(pos, rune_pos, params):
                return r.end(None, f"in reach at {_xy(pos)}", t_arrived_ns=t)
            # Step 5: off the rune's platform (the knock-off case) goes back to walk_leg, never a final walk across.
            on = self._platform(pos)
            if on is None:  # the strict attach cannot place it: the still check (H85)
                held = self._hold(pos, t, r)
                if held is None:
                    return r.end(AttemptOutcome.UNREACHED, "no position read")
                if isinstance(held, AttemptOutcome):
                    return r.end(held, "stopped")
                on = self._standing_platform(pos) if held else None
            if on != platform:
                walk_needed = True
                continue
            # Step 6: one final walk from the raw read.
            if r.walks == params.approach_walks:
                return r.end(AttemptOutcome.UNREACHED,
                             f"not in reach after {r.walks} walks: char {_xy(pos)}, rune {_xy(rune_pos)}")
            dx = gx - pos[0]
            if abs(dx) <= params.reach_px:  # in reach on x, so out on y: a walk cannot mend dy (N4 B10)
                return r.end(AttemptOutcome.UNREACHED, f"in reach on x, |dy| = {abs(gy - pos[1])} > same_platform_px")
            intended_ms = min(abs(dx) * 1000 / moves.walk_px_per_s, moves.max_walk_ms)
            sent = self._layer.walk(Key.RIGHT if dx > 0 else Key.LEFT, intended_ms,
                                    stimulus_ns=t if self._use_stimulus else None)
            if not is_successful(sent):
                error = sent.failure()
                if error is InputError.ABORTED:
                    return r.end(AttemptOutcome.STOPPED, "final walk aborted")
                if error in _LINK_DOWN:
                    return r.end(AttemptOutcome.LINK_DOWN, f"final walk: {error.name}")
                return r.end(AttemptOutcome.UNREACHED, f"final walk failed: {error.name}")
            r.walks += 1
            settled, stopped = self._settle()
            if settled is not None:
                r.char_pos = settled
            if stopped:
                return r.end(AttemptOutcome.STOPPED, "stopped")
            # Step 7, from the read the walk was sent from: a walk that left a placed read on a rope unchanged.
            left = self.leave_rope(pos, node)
            r.rope_keys += len(left.keys)
            r.char_pos = self._last_pos  # leave_rope's reads come after the settle's (U16R m2)
            if left.outcome is AttemptOutcome.STOPPED:
                return r.end(left.outcome, "stopped")
            if left.outcome is AttemptOutcome.BAD_MINIMAP:
                return r.end(left.outcome, left.detail)
            if left.outcome is not None:  # LINK_DOWN
                return r.end(left.outcome, "rope key: link down")

    def leave_rope(self, sent_from: tuple[int, int], target: Node) -> RopeExit:
        """C15 step 7: the walker's no-op rope rule (H93 update; walker.py `_plan` and `_rope_rule`) for a key the
        caller sent from `sent_from`. When that read is placed (`attach`) and inside a marked rope's zone, and the next
        reads equal it for rope_still_s, it sends `planner.rope_move`'s order through `moves.execute`, one key per
        hold, the settle after each; otherwise it sends nothing. The order goes toward `target`'s x. The trigger, the
        hold and the counter are written out because they live inside the frozen `walk_leg` (hard rule 6, H140); test
        14f compares them with the walker's. Writes no console line but the hold's two minimap notices (H150, H151),
        touches no run's count. Never raises."""
        rope = self._ropes.at(sent_from)
        if rope is None or not is_successful(attach(self._rg, sent_from)):  # a: an unplaced zone read is step 4's
            return RopeExit(None, ())
        moves = self._rg.params
        mark = self._ropes.mark(rope)
        tries = 0
        keys: tuple[str, ...] = ()
        while True:
            read = self._read()  # b: the stop event, then a read as step 3's
            if isinstance(read, AttemptOutcome):
                return RopeExit(read, keys)
            if read is None or read[0] != sent_from:  # no read (H44), or the key moved the character
                return RopeExit(None, keys)
            held = self._rope_hold(sent_from, read[1], keys)  # c
            if isinstance(held, RopeExit):
                return held
            move = rope_move(mark, sent_from, target, tries, self._rg.reach_v, moves.rope_blink_tries)  # d
            if move is None:  # the order is used up: the caller's own key is next, and its no-op starts it again
                return RopeExit(None, keys)
            sent = execute(self._layer, move, held if self._use_stimulus else None)  # e
            if not is_successful(sent):  # no key was sent
                error = sent.failure()
                if error is InputError.ABORTED:
                    return RopeExit(AttemptOutcome.STOPPED, keys)
                return RopeExit(AttemptOutcome.LINK_DOWN if error in _LINK_DOWN else None, keys)
            assert move.direction is not None  # `rope_move` gives its moves a direction; basedpyright cannot see it
            tries += 1
            keys += (f"{move.kind.value} {move.direction.name}",)
            _, stopped = self._settle()
            if stopped:
                return RopeExit(AttemptOutcome.STOPPED, keys)

    def _rope_hold(self, held: tuple[int, int], t0: int, keys: tuple[str, ...]) -> int | RopeExit:
        """C15 step 7 c, the walker's rope hold (`_rope_rule` on its `_Stillness`): from leave_rope's read `held` at
        `t0`, re-read every poll_s, the stop event checked before each poll. Returns the clock time of the read of
        `held` that comes at least rope_still_s after the hold's start. A STALE read is skipped; a miss restarts the
        hold from the next read (the walker's `still.reset()`). Else a `RopeExit` with `keys`: STOPPED; None on a
        different read (the character moved).

        A bad picture (a STALE read: the minimap stopped updating; a miss: the character's dot was not found) sends no
        key (H150, Hong: "the bot should not move until we can ascertain the capture is correctly readin the
        minimap"). Each bad read adds the time since the read before it to the hold's bad time, which a good read
        never resets, so good and bad reads that alternate still add up. The first bad read logs one notice; once the
        bad time reaches bad_minimap_stop_s (10 s) the hold logs the end line and returns BAD_MINIMAP with it as
        `detail`, which ends the run (H151: both name the problem in plain words)."""
        moves = self._rg.params
        clock = self._clock
        limit_s = self._params.bad_minimap_stop_s
        start: int | None = t0  # the read the hold counts from; None after a miss, until the next read
        seen = t0  # the clock time of the last read of `held`
        last = t0  # the clock time of the read before this one
        stale_ns = missed_ns = 0  # the hold's bad time so far, by kind
        while start is None or seen - start < moves.rope_still_s * _NS_PER_S:
            clock.sleep(moves.poll_s)
            if self._stop.is_set():
                return RopeExit(AttemptOutcome.STOPPED, keys)
            read = self._read_position()
            t = clock.now_ns()
            since, last = t - last, t
            if not is_successful(read):
                stale = read.failure() == STALE
                if not stale_ns and not missed_ns:  # the first bad read of this hold: one notice (H150)
                    what = ("the minimap picture stopped updating" if stale
                            else "the character's dot could not be found on the minimap")
                    self._log(f"minimap problem: {what}, while the bot waited to get the character off the rope at "
                              f"{_xy(held)}; it sends no key until the minimap shows the character again, and stops "
                              f"the run if the picture stays bad for {limit_s:g} s in all")
                if stale:
                    stale_ns += since
                else:
                    missed_ns += since
                    start = None
                if stale_ns + missed_ns >= limit_s * _NS_PER_S:
                    text = _bad_minimap_text(held, stale_ns, missed_ns, limit_s)
                    self._log(text)
                    return RopeExit(AttemptOutcome.BAD_MINIMAP, keys, text)
                continue
            if read.unwrap() != held:
                return RopeExit(None, keys)
            seen = t
            if start is None:
                start = t
        return seen

    def _read_position(self) -> Result[tuple[int, int], str]:
        """`positions.read()`, keeping a successful read in `_last_pos` (every read of the approach goes through here,
        so `run`'s `char_pos` can cover leave_rope's reads, U16R m2)."""
        read = self._positions.read()
        if is_successful(read):
            self._last_pos = read.unwrap()
        return read

    def _platform(self, pos: tuple[int, int]) -> int | None:
        """The platform `attach` places `pos` on, or None."""
        anchored = attach(self._rg, pos)
        return anchored.unwrap().platform if is_successful(anchored) else None

    def _standing_platform(self, pos: tuple[int, int]) -> int | None:
        """The platform of H85's loose attach of a read held still: `attach_standing` snaps it to the nearest line
        within standing_band_px, and `attach` places the snapped point; None with no line that close."""
        snapped = attach_standing(self._rg, pos)
        return self._platform(snapped.unwrap()) if is_successful(snapped) else None

    def _read(self) -> tuple[tuple[int, int], int] | AttemptOutcome | None:
        """C15 step 3: `positions.read()` every poll_s until a Success, for at most settle_timeout_s (a STALE read or a
        miss is skipped), the stop event checked before each poll. Returns the read and the clock time right after
        it; STOPPED; or None when no read came (not a lost character: Hong, QB98, H44)."""
        moves = self._rg.params
        clock = self._clock
        start_ns = clock.now_ns()
        while True:
            if self._stop.is_set():
                return AttemptOutcome.STOPPED
            read = self._read_position()
            t = clock.now_ns()
            if is_successful(read):
                return read.unwrap(), t
            if t - start_ns >= moves.settle_timeout_s * _NS_PER_S:
                return None
            clock.sleep(moves.poll_s)

    def _hold(self, held: tuple[int, int], t0: int, r: _Run) -> bool | AttemptOutcome | None:
        """C15 step 5's still check, H85's rule as the walker's still rule applies it: from the step-3 read `held` at
        `t0`, re-read every poll_s, the stop event checked before each poll. True once `held` is read again at least
        standing_s after `t0`; False when a different read or a miss ends the hold (the walker restarts its timer on
        both); a STALE read neither restarts nor ends it. STOPPED; or None when no successful read came for
        settle_timeout_s."""
        moves = self._rg.params
        clock = self._clock
        last_ok_ns = t0
        while True:
            clock.sleep(moves.poll_s)
            if self._stop.is_set():
                return AttemptOutcome.STOPPED
            read = self._read_position()
            t = clock.now_ns()
            if not is_successful(read):
                if read.failure() != STALE:
                    return False
                if t - last_ok_ns >= moves.settle_timeout_s * _NS_PER_S:
                    return None
                continue
            r.char_pos = read.unwrap()
            if r.char_pos != held:
                return False
            if t - t0 >= moves.standing_s * _NS_PER_S:
                return True
            last_ok_ns = t

    def _settle(self) -> tuple[tuple[int, int] | None, bool]:
        """After a final walk, the walker's settle rule (`RouteWalker._settle`) as it runs with no frame waiter,
        written out because the walker's is private: sleep min_settle_s, then read until two consecutive successful
        reads are equal or settle_timeout_s has passed since the settle began, sleeping poll_s after every read,
        failed or not; the stop event checked before each poll. Returns `(the last successful read or None,
        stopped)`."""
        moves = self._rg.params
        clock = self._clock
        start_ns = clock.now_ns()
        clock.sleep(moves.min_settle_s)
        last: tuple[int, int] | None = None
        while clock.now_ns() - start_ns < moves.settle_timeout_s * _NS_PER_S:
            if self._stop.is_set():
                return last, True
            read = self._read_position()
            if is_successful(read):
                current = read.unwrap()
                if current == last:
                    return current, False
                last = current
            clock.sleep(moves.poll_s)
        return last, False
