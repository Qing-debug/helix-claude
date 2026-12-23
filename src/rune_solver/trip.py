"""The rune trip (plan contract R9; plan task C15, build units U15 and U16, task C18, build units U22 and U23, and task
C18b, H157: the rune as a temporary destination node).

`ground_point` is the point the walker reads when the character stands at the rune; `in_reach` says whether a read is
close enough to press Space. `Approach.run` takes the character there: the trip walker's `walk_leg` to the rune's own
node on the trip graph, then short final walks (C15 steps 1-6); after each final walk, `Approach.leave_rope` (C15 step
7) gets the character off a rope when the walk left a read the map places, inside a marked rope's zone, exactly
unchanged. Before every `walk_leg` but its first, and after one that timed out, the approach asks the trip walker for a
route from a read the trip graph places (C18b rules 3b and 3c); none ends it `NO_ROUTE`. While the minimap picture is
bad, no key is sent, and once it has been bad for `bad_minimap_stop_s` (10 s) in a row in any of the approach's reads
(`bad_picture.BadStretch`, the walker's rule, H152) the approach ends with `BAD_MINIMAP`, which ends the run (H150);
the end line says why in plain words through `log` (H151), and leave_rope's hold also tells the start of the problem
(H150).

The trip graph (C18b rules 1, 2, 5 and 7; `trip_graph.py`, R9b): the rune's node is an orange node exactly at the
rune's ground point (or the map node already there), added last to a copy of the map's `node_map` and built as the
runtime builds a map, with no keep-out; the map's own graph is never changed. The trip walker walks it with the map's
ropes and the trip's `log`, and its stop flag is the trip's `stop` event, so a stop ends a trip `walk_leg` at its next
check. A rope grab on the way is the walker's rope rule (H88, H93), and a `walk_leg` that ends `OFF_MAP` ends the trip
lost (H149).

`RuneTrip.run` (C18) is the rune's whole trip: one cycle per attempt record (the retry wait, a fresh read, the
approach when it is needed, the solve attempt and its judging), until the rune is solved or gone, a stop, a
link down, a bad minimap, a lost character, or no route to the rune. C18b: the trip graph, its `TripWalker` and its
`Approach` are built in the first cycle after the stop and gone checks, and again only when the rune's ground point
has moved (rule 2); a build that fails ends the trip `NO_ROUTE` (`trip graph: <text>`). A fresh read that is out of
reach and not on a rope gets the route check before the approach (rule 3a; a read in reach needs no route). A trip
that ends `NO_ROUTE` first sends one plain line through `log` (rule 4: the rune's icon point and its ground point,
the read when there is one, and "no key was pressed for this rune" while no trip of this rune number in the run has
made a `walk_leg` or an attempt, Ruling RUNE248-NOKEY-D1 = B); the run stops (C19, C20). Every other `UNREACHED`
that is not lost is retried with no limit but a visit's (DC5, orch240-3), `unreached_wait_s` after the round (H193). A
trip that does not end the run walks back first when its trip graph added the rune's own node (`added`) and its last
read is one the map's own graph places by neither `attach` nor `attach_standing`: one `walk_leg` to `back_node`, no
record, no line, the result unchanged; no walk when `back_node` finds no map node (rule 6).

Build unit U22 made the cycle and the rope parts of steps 3 and 4 (a fresh read on a rope goes to the approach,
RUNE225-F1R-D1 = A; a Space that opened no panel on a rope gets the walker's rope order, RUNE225-U05-ADJ-D1 = A; its
stop or link down is told as `Approach.run` tells it, RUNE236-U22R2-D1 = A). Build unit U23a made step 5: with a
`save_dir`, each attempt's burst and outcome case are saved in `<save_dir>/rune<rune:03d>_trip<t:02d>_attempt<n:03d>/`
(`RuneTrip._save`; `t` counts the `RuneTrip`'s trips of that rune from 1, so a second trip of a rune never meets the
first one's folders, RUNE246-U23aR-D1 = A); a save that fails is told in the record's `detail` and the trip goes on.
Build unit U23b added the trip number and the rune's failed answers (DC9, PC201): every attempt gets as `avoid` the
`(read, pressed)` of each earlier attempt that sent its keys and did not end SOLVED. H154: an attempt whose arrow keys were refused (`ARROWS_IGNORED`, nothing pressed) or played only in
part (`arrows_cut`) rules out no answer.
DES-B5a 1.3 (U4a): one cycle without its retry wait is `RuneTrip._round`, which writes the cycle's record and gives a
`RoundResult`; `run` is the loop around it and alone waits, keeps the failed answers, counts `TripResult.tries` and
ends the trip.
DES-B5b 2.2 and 2.3 (V2): with a `VisitLimit` a trip is a farm's visit, which also ends when its tries or its time are
used up. A round that has begun is finished; no new one begins after the time, and there is no wait for one that could
not. The farm walks on after a visit however it ended, so `_finish` first waits until no rune panel is open and brings
her back onto the map, for every end that is not in `ENDS_THE_RUN` and not lost. The failed answers belong to the rune,
not to the trip: they are in the `RuneBook`, so the next trip of the same rune, also under a new watch number, avoids
them, and an answer judged SOLVED joins them once the rune is seen again (`RuneTrip.see`).
DES-B5a 2.6 and 2.7 (U4b): the wait before a round is `_wait_s` of the round before (2 s after an interact key that went
out, 0.5 s after none did, H193). A round whose interact key opened no panel makes the next ones press at the rune's
exact spot (`_Trip.exact`, `exact_px`), until a panel opens: both the trip's own test and `Approach.run` take that
smaller reach. When the exact spot cannot be reached (the five final walks are used up, or the map has no route to it)
but she is within `reach_px`, she presses from there. An approach that ends in reach on x but not on y tells the measured
height once per rune number (`_height_line`).
DES-B5a 2.1 (U5): a farm gives its wishes as `RuneHooks` (`RuneTrip.set_hooks`). Then a round, once she is at the rune
(`_arrive`), first lets the farm use the pause (`idle(True)`: drink or wait, never move her) and reads again
(`_idle`); that read is the interact key's stimulus and the guard's time. The solve attempt gets the farm's interact
key, guard and `panel_seen`. Without hooks a round makes the same calls as before.
DES-B5a 2.5, point 2 (U6a): a round can end with the rune panel open (its arrows not read, the guard's no, arrow keys
refused, an answer just typed), and Left and Right are walking keys and panel answers. `_Trip.panel` says so, and
`_wait_panel_closed` waits until it is closed: in the next round before anything walks, pauses or presses, and in
`_finish` before the walk back and the rotation's next leg.
DES-B5b 2.4 (V3): a farm drinks its potions also while a trip only waits (`_idle_in_wait`, the farm's `idle(False)`): in
the retry wait while no panel is known to be open, before the approach's reads of step 3, and after every bad read of
the approach's reader. Never while a panel is known to be open (`trip.panel`), so not in the wait for a closed panel,
and never in `leave_rope` and in the step away and the look after an answer (`_step_clear`, `_look`). After an interact
key that showed no panel the pause comes in the retry wait, at once: a panel nobody saw is not known to be open (spec
part 5), and the next round's interact key would go into it as well. `RuneTrip.walk_to` (2.5) is the walk to stop 1
after a solved rune.
DES-B5a 2.5 (U6b): standing on the rune she hides its icon, so an answer is judged from beside it (`RuneTrip._judge`):
the window after the arrow keys, the wait until the panel is closed, a step clear of the icon (`_step_clear`), a look at
its place (`_look`, `solve.judge_look`). With a `save_dir` the pictures it went by are saved as an outcome case (`_save`),
whatever the judging came to. An answer that could not be judged may have solved the rune; then the interact key opens nothing, and once she steps away again, so that the watch can see
that the rune is gone (`_Trip.unjudged`, `_look_again`).
"""

import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
from returns.pipeline import is_successful
from returns.result import Result

from src.controller.node import Node
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.route.bad_picture import BadStretch
from src.route.leg_log import LegOutcome, LegRecord
from src.route.locate import attach, attach_standing
from src.route.moves import execute
from src.route.planner import rope_move
from src.route.ports import STALE, Clock, PositionSource
from src.route.position import DOT_TO_FOOT_PX
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.rune_solver.attempt_log import AttemptOutcome, RuneAttempt, RuneSink
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.hooks import RuneHooks
from src.rune_solver.policy import VisitLimit
from src.rune_solver.rune_book import RuneBook, RuneEntry
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.runtime import FrameSource
from src.rune_solver.saved_frames import save_frames, save_outcome_case, save_panel
from src.rune_solver.solve import AttemptResult, Judged, Look, attempt, judge_look, rune_here, wait_outcome
from src.rune_solver.spawn import RuneLocator
from src.rune_solver.spinning import SpinSolver
from src.rune_solver.trip_graph import TripMap, TripWalker, back_node, build_trip_graph
from src.rune_solver.watch import RuneSighting, RuneWatch

_NS_PER_S = 1_000_000_000
_LINK_DOWN = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})  # as the walker's `_LINK_DOWN`


def ground_point(rune_pos: tuple[int, int], params: RuneParams) -> tuple[int, int]:
    """The foot point (H85) when the character stands at the rune with its dot `rune_dy_px` below the icon's centre.

    RUNE222-U03-D1 = B: `rune_dy_px` keeps R7's meaning (dot y minus icon y), so the foot point adds DOT_TO_FOOT_PX.
    """
    x, y = rune_pos
    return (x, y + params.rune_dy_px + DOT_TO_FOOT_PX)


def in_reach(char_pos: tuple[int, int], rune_pos: tuple[int, int], params: RuneParams,
             reach: float | None = None) -> bool:
    """Whether the raw read `char_pos` is within reach of the rune: `reach_px` on x (`reach` when given: the exact
    spot's `exact_px`) and `same_platform_px` on y, measured from `ground_point`."""
    gx, gy = ground_point(rune_pos, params)
    reach_x = params.reach_px if reach is None else reach
    return abs(char_pos[0] - gx) <= reach_x and abs(char_pos[1] - gy) <= params.same_platform_px


def _unplaced_on_rope(rg: RouteGraph, ropes: RopeZones, pos: tuple[int, int]) -> bool:
    """A read the strict attach cannot place, inside a marked rope's zone: the character on that rope (H88, H93). The
    walker's own test (its `_plan` asks the zones for a read neither `next_move` nor `attach` places). C15 step 4 and
    C18 step 3 both call it, so the approach and the trip cannot differ (RUNE225-F1R-D1 = A). Never True with
    `RopeZones.EMPTY`."""
    return ropes.at(pos) is not None and not is_successful(attach(rg, pos))


def _clear_of(dot: tuple[int, int], rune_pos: tuple[int, int], clear_px: int) -> bool:
    """Whether her dot is far enough from the rune's icon not to hide it: `clear_px` on x or on y (the watch's rule)."""
    return abs(dot[0] - rune_pos[0]) >= clear_px or abs(dot[1] - rune_pos[1]) >= clear_px


def _xy(pos: tuple[int, int]) -> str:
    return f"({pos[0]}, {pos[1]})"


def _print_error(text: str) -> None:
    """`Approach`'s `log` default: the line on stderr, as the walker's own default (walker.py `_print_error`)."""
    print(text, file=sys.stderr)


def _walking_to(rune_pos: tuple[int, int]) -> str:
    """The place in a bad-picture end line (`BadStretch.end_text`, after "while the bot") for the walk to a rune:
    step 3's read and the step-5 hold."""
    return f"was walking to the rune at {_xy(rune_pos)} on the minimap"


def _stepping_clear(rune_pos: tuple[int, int]) -> str:
    """The place in a bad-picture end line for the reads around the step away from the rune."""
    return f"was stepping away from the rune at {_xy(rune_pos)} on the minimap"


def _walking_to_stop(pos: tuple[int, int]) -> str:
    """The place in a bad-picture end line for the read before the walk to stop 1."""
    return f"was walking to stop 1 at {_xy(pos)} on the minimap"


def _off_the_rope(held: tuple[int, int]) -> str:
    """The place in a bad-picture end line for leave_rope's reads (read b and the rope hold)."""
    return f"waited to get the character off the rope at {_xy(held)}"


def _no_key(no_key_yet: bool) -> str:
    return ", and no key was pressed for this rune" if no_key_yet else ""


def _no_route_line(rune: int, rune_pos: tuple[int, int], point: tuple[int, int], char_pos: tuple[int, int],
                   rune_dy_px: int, no_key_yet: bool) -> str:
    """C18b rule 4's plain line for a route check that found no route from the read `char_pos` to the rune's ground
    point `point` (`ground_point(rune_pos, ...)`): text a while no trip of this rune number in the run has made a
    walk_leg or an attempt (`no_key_yet`, Ruling RUNE248-NOKEY-D1 = B), else text b. It names both points and says
    which is which, because the route is asked for the second (ruling RDEST242-ADJREV (a))."""
    return (f"rune {rune} at {_xy(rune_pos)}: the map has no route from where the character stands, {_xy(char_pos)}, "
            f"to the rune's ground point, {_xy(point)}, so the bot cannot go to it; the run stops here"
            f"{_no_key(no_key_yet)}. {_xy(rune_pos)} is the centre of the rune's icon on the minimap. {_xy(point)} is "
            "where the bot takes the rune to stand. If that point is on the platform under the rune, add a node near "
            f"it in the map editor; if not, the rune's height offset (rune_dy_px, now {rune_dy_px}) is wrong and has to "
            "be measured.")


def _no_graph_line(rune: int, rune_pos: tuple[int, int], point: tuple[int, int], text: str, no_key_yet: bool) -> str:
    """C18b rule 4's text c: the trip graph for the rune's ground point `point` could not be built (`text`, the
    build's Failure); the no-key clause when it holds (`no_key_yet`)."""
    return (f"rune {rune} at {_xy(rune_pos)}: the rune's ground point, {_xy(point)}, could not be added to the map's "
            f"routes ({text}); the run stops here{_no_key(no_key_yet)}. {_xy(rune_pos)} is the centre of the rune's "
            f"icon on the minimap, and {_xy(point)} is where the bot takes the rune to stand on the ground.")


def _height_line(rune: int, rune_pos: tuple[int, int], dot_y: int, params: RuneParams) -> str:
    """The console line for a rune she reaches sideways but not in height (DES-B5a 2.6): it names the measured dot y
    minus icon y, which is what `rune_dy_px` holds, so that a wrong setting is seen."""
    def off(dy: int) -> str:
        return f"{abs(dy)} px {'above' if dy < 0 else 'below'}"

    dy = dot_y - rune_pos[1]
    return (f"rune {rune} at {_xy(rune_pos)}: the character stands close enough sideways, but not in height, so the "
            f"interact key is not pressed. Its dot on the minimap is at y {dot_y}, {off(dy)} the centre of the rune's "
            f"icon; the bot expects {off(params.rune_dy_px)} (rune_dy_px, now {params.rune_dy_px}) and allows "
            f"{params.same_platform_px} px either way. If this comes at every rune, rune_dy_px is wrong: {dy} is the "
            "value measured here.")


@dataclass(frozen=True)
class ApproachResult:
    """How `Approach.run` ended (R9)."""

    outcome: AttemptOutcome | None  # None: in reach; else UNREACHED, STOPPED, LINK_DOWN or BAD_MINIMAP (H150, H152:
    #   the minimap picture was bad for 10 s in a row in the approach's reads or the walker's leg; it ends the run, and
    #   `detail` says why in plain words, H151), or NO_ROUTE (H157: the trip graph has no route from a read it places
    #   to the rune's node, C18b rule 3; `detail` is the planner's text; it ends the run too)
    char_pos: tuple[int, int] | None  # the last position read (leave_rope's reads included)
    target: tuple[int, int]  # the rune node's minimap position (H157)
    legs: int  # walk_leg calls
    walks: int  # final-approach walks sent
    t_arrived_ns: int | None  # clock time of the read that found the character in reach (Space's stimulus, DC6)
    detail: str
    lost: bool  # the character is lost: walk_leg TIMED_OUT with no move (the 20 s leg timeout, H153), or walk_leg
    #   OFF_MAP (H85, H88; RUNE222-U03-D2 = A). Bad pictures are not lost (Hong, QB98, H44): BAD_MINIMAP (H152)
    lost_source: str | None  # why `lost` (RUNE224-U04-D1 = A): "no_position" or "off_graph" for the no-move
    #   TIMED_OUT, by session._LostLegSink's rule ("off_graph" when the record's off_graph count is not 0), "off_map"
    #   for OFF_MAP; None when `lost` is False
    dot_y: int | None = None  # the dot's y in the last read when the run ended in reach on x but not on y; else None


@dataclass
class _Run:
    """The counts of one `Approach.run` so far, and its result for each way it ends."""

    target: tuple[int, int]
    legs: int = 0
    walks: int = 0
    char_pos: tuple[int, int] | None = None
    rope_keys: int = 0  # the rope keys `leave_rope` sent in this run (per run: RUNE225-F1R-m3)

    def end(self, outcome: AttemptOutcome | None, detail: str, *, t_arrived_ns: int | None = None,
            lost: bool = False, lost_source: str | None = None, dot_y: int | None = None) -> ApproachResult:
        if self.rope_keys:
            detail = f"{detail}; rope keys: {self.rope_keys}"
        return ApproachResult(outcome, self.char_pos, self.target, self.legs, self.walks, t_arrived_ns, detail, lost,
                              lost_source, dot_y)


@dataclass(frozen=True)
class RopeExit:
    """What `Approach.leave_rope` did (R9, RUNE225-U05-D1 = A)."""

    outcome: AttemptOutcome | None  # None: the caller goes on (no trigger, the read moved, or the order is used up);
    #   else STOPPED, LINK_DOWN or BAD_MINIMAP (H150, H152: the picture of read b or the hold stayed bad; ends the run)
    keys: tuple[str, ...]  # the rope keys sent, in order, as "<MoveKind value> <Key name>", e.g. "teleport UP"
    detail: str = ""  # for BAD_MINIMAP, what was wrong with the picture, for how long, and that the run stops (H151)


@dataclass(frozen=True)
class _Stop:
    """Why one of the approach's reads ended with no position (BADPIC235 PLANR I2): STOPPED with "stopped", or
    BAD_MINIMAP with the end line the approach logged (H151, H152)."""

    outcome: AttemptOutcome
    detail: str


def _leg_end(record: LegRecord, r: _Run, stop_s: float) -> ApproachResult | None:
    """C15 step 2: the result a `walk_leg` record ends the run with, or None to go on (REACHED). `stop_s` is the
    bad-picture stop seconds, for BAD_MINIMAP's detail."""
    where = f"walk to {_xy(r.target)}"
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
    if outcome is LegOutcome.BAD_MINIMAP:
        # The walker's leg saw only bad pictures for stop_s and logged its end line (H152); not lost, ends the run.
        return r.end(AttemptOutcome.BAD_MINIMAP, f"{where}: the minimap picture was bad for {stop_s:g} s in a row")
    # TIMED_OUT: lost only with no move (the 20 s leg timeout, H153; B19-D1's lost character, N4 B6)
    lost = not record.moves
    source = ("off_graph" if record.off_graph != 0 else "no_position") if lost else None
    return r.end(AttemptOutcome.UNREACHED, f"{where} timed out", lost=lost, lost_source=source)


def _do_nothing() -> None:
    """`Approach`'s `idle` default: no farm."""


class Approach:
    """Walks the character to within reach of a rune (C15). Every wait is `clock.sleep(poll_s)`: there is no frame
    waiter (R9; C20 passes none). `log` takes the approach's console lines: only its minimap problem lines, the end
    line of a bad stretch (H152) and the rope hold's start notice (H150, H151); `RuneTrip` hands it its own `log`,
    which C20 sets to the session's (RUNE235-U22R1-D1 = A). `idle` is the farm's pause in a wait (DES-B5b 2.4): it may
    drink or hold for seconds, never move her; no read from before it is used after it.

    One bad-picture count (`BadStretch`) lives through the approach, so its reads stop only after
    bad_minimap_stop_s of bad pictures in a row. It counts from the last good read or the start of the wait:
    `restart_wait()` starts a new wait, and is called where reads resume after a key or other code's work (`run`'s
    start and every `walk_leg` return, each settle's start; `RuneTrip` before its step-3 read and its post-solve
    leave_rope), never inside a wait (BADPIC235 PLANR C1)."""

    def __init__(self, walker: TripWalker, layer: InputLayer, positions: PositionSource,
                 clock: Clock, stop: threading.Event, params: RuneParams = RuneParams(),
                 use_stimulus: bool = True, ropes: RopeZones = RopeZones.EMPTY,
                 log: Callable[[str], None] = _print_error, idle: Callable[[], None] = _do_nothing) -> None:
        self._walker = walker  # the trip's own walker, which holds the trip graph (H157, C18b rule 5)
        self._layer = layer
        self._positions = positions
        self._clock = clock
        self._stop = stop
        self._params = params
        self._use_stimulus = use_stimulus
        self._ropes = ropes  # the map's zones, the walker's own (RUNE222-U03-D3 = C')
        self._log = log
        self._idle = idle
        self._last_pos: tuple[int, int] | None = None  # the last successful read, whoever read it (`_read_position`)
        self._bad = BadStretch(params.bad_minimap_stop_s)  # the approach's bad stretch (H152)

    @property
    def _rg(self) -> RouteGraph:
        """The trip graph's route graph, `walker.tg.rg` (C18b rule 5): the map's nodes plus the rune's node."""
        return self._walker.tg.rg

    def restart_wait(self) -> None:
        """A new wait starts now: the bad stretch counts from here (H152; BADPIC235 PLANR C1)."""
        self._bad.restart(self._clock.now_ns())

    def _idle_and_read(self, where: str) -> tuple[tuple[int, int], int] | _Stop:
        """Step 3 of `run`: the farm's pause, then `_read`. A pause that took longer than `poll_s` starts a new wait: a
        hold of seconds is no time with bad pictures. A shorter one did nothing, so the count goes on."""
        start_ns = self._clock.now_ns()
        self._idle()
        if self._clock.now_ns() - start_ns > self._rg.params.poll_s * _NS_PER_S:
            self.restart_wait()
        return self._read(where)

    def run(self, rune_pos: tuple[int, int], lap: int, leg: int, reach: float | None = None) -> ApproachResult:
        """C15 steps 1-6 on the trip graph (H157, C18b rules 3 and 5). `rune_pos` is the rune the walker's trip
        graph was built for: the target is the rune's node, `walker.tg.node`, and the rune's platform is
        `walker.tg.platform`. `lap` and `leg` are the rotation leg that just ended, passed to `walk_leg` as labels
        only; its record is written nowhere (hard rule 6 keeps rune trips out of legs.jsonl). `reach` replaces
        `reach_px` in the arrival test (step 4) and in the final walks (step 6) together: `exact_px` when she has to
        walk to the rune's exact spot (DES-B5a 2.6); once those walks are used up, `reach_px` is good enough. Never
        raises."""
        params = self._params
        reach_x = params.reach_px if reach is None else reach
        moves = self._rg.params
        tg = self._walker.tg
        node, platform = tg.node, tg.platform  # step 1: the rune's node (C15, amended by H157)
        r = _Run(node.minimap_position)
        gx, gy = ground_point(rune_pos, params)
        where = _walking_to(rune_pos)
        walk_needed = True  # every run starts with a walk_leg
        sent_back: tuple[tuple[int, int], int] | None = None  # the step-3 read that sent the loop back to walk_leg
        self.restart_wait()
        while True:
            # Step 2.
            if self._stop.is_set():
                return r.end(AttemptOutcome.STOPPED, "stopped")
            if walk_needed:
                if r.legs == params.approach_legs:
                    return r.end(AttemptOutcome.UNREACHED,
                                 f"off the rune's platform after {r.legs} walks to {_xy(node.minimap_position)}")
                if sent_back is not None:  # rule 3b: the route check before every walk_leg but the run's first,
                    #   on the step-5 read that sent the loop back (a step-4 rope read is unplaced: no verdict)
                    no_route = self._walker.no_route(sent_back[0])
                    if no_route is not None:
                        return self._no_way(r, sent_back, rune_pos, no_route)
                r.legs += 1
                record = self._walker.walk_leg(lap, leg, None, node)
                self.restart_wait()  # the walker's reads are its own: the approach's wait starts again
                if record.outcome is LegOutcome.TIMED_OUT:  # rule 3c: one step-3 read, then the route check
                    read = self._idle_and_read(where)
                    if isinstance(read, _Stop):  # STOPPED, or BAD_MINIMAP with its end line (H152)
                        return r.end(read.outcome, read.detail)
                    r.char_pos = read[0]
                    no_route = self._walker.no_route(read[0])
                    if no_route is not None:
                        return self._no_way(r, read, rune_pos, no_route)
                ended = _leg_end(record, r, self._bad.stop_s)
                if ended is not None:
                    return ended
                walk_needed = False
            # Step 3.
            read = self._idle_and_read(where)
            if isinstance(read, _Stop):
                return r.end(read.outcome, read.detail)
            pos, t = read
            r.char_pos = pos
            # Step 4: on a rope (back to walk_leg, whose rope rule gets the character off it), then in reach.
            if _unplaced_on_rope(self._rg, self._ropes, pos):
                walk_needed, sent_back = True, None  # an unplaced read: never a route verdict (rule 3b)
                continue
            if in_reach(pos, rune_pos, params, reach_x):
                return r.end(None, f"in reach at {_xy(pos)}", t_arrived_ns=t)
            # Step 5: off the rune's platform (the knock-off case) goes back to walk_leg, never a final walk across.
            on = self._platform(pos)
            if on is None:  # the strict attach cannot place it: the still check (H85)
                held = self._hold(pos, t, r, where)
                if isinstance(held, _Stop):
                    return r.end(held.outcome, held.detail)
                on = self._standing_platform(pos) if held else None
            if on != platform:
                walk_needed, sent_back = True, read
                continue
            # Step 6: one final walk from the raw read.
            if r.walks == params.approach_walks:
                if in_reach(pos, rune_pos, params):  # only the exact spot was missed: Space works from here too
                    return r.end(None, f"in reach at {_xy(pos)}, not at the rune's exact spot after {r.walks} walks",
                                 t_arrived_ns=t)
                return r.end(AttemptOutcome.UNREACHED,
                             f"not in reach after {r.walks} walks: char {_xy(pos)}, rune {_xy(rune_pos)}")
            dx = gx - pos[0]
            if abs(dx) <= reach_x:  # in reach on x, so out on y: a walk cannot mend dy (N4 B10)
                return r.end(AttemptOutcome.UNREACHED, f"in reach on x, |dy| = {abs(gy - pos[1])} > same_platform_px",
                             dot_y=pos[1] - DOT_TO_FOOT_PX)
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

    def _no_way(self, r: _Run, read: tuple[tuple[int, int], int], rune_pos: tuple[int, int],
                no_route: str) -> ApproachResult:
        """The end for the read `read` (its time second) that the trip graph places and gives no route from: in reach
        when it is within `reach_px`, because the interact key works from there and needs no route (H157; only the
        exact spot was missed, or a walk that timed out ended there), else `NO_ROUTE`, which ends the run."""
        pos, t = read
        if in_reach(pos, rune_pos, self._params):
            return r.end(None, f"in reach at {_xy(pos)}, no route to the rune's exact spot", t_arrived_ns=t)
        return r.end(AttemptOutcome.NO_ROUTE, no_route)

    def leave_rope(self, sent_from: tuple[int, int], target: Node) -> RopeExit:
        """C15 step 7: the walker's no-op rope rule (H93 update; walker.py `_plan` and `_rope_rule`) for a key the
        caller sent from `sent_from`. When that read is placed (`attach`) and inside a marked rope's zone, and the next
        reads equal it for rope_still_s, it sends `planner.rope_move`'s order through `moves.execute`, one key per
        hold, the settle after each; otherwise it sends nothing. The order goes toward `target`'s x. The trigger, the
        hold and the counter are written out because they live inside the frozen `walk_leg` (hard rule 6, H140); test
        14f compares them with the walker's. Writes no console line but the minimap problem lines (H150-H152),
        touches no run's count. Never raises. It does not restart the bad-picture wait: from `run` it follows the
        settle, whose bad tail carries into read b; `RuneTrip` restarts it before its own call."""
        rope = self._ropes.at(sent_from)
        if rope is None or not is_successful(attach(self._rg, sent_from)):  # a: an unplaced zone read is step 4's
            return RopeExit(None, ())
        moves = self._rg.params
        mark = self._ropes.mark(rope)
        tries = 0
        keys: tuple[str, ...] = ()
        while True:
            read = self._read(_off_the_rope(sent_from), idle=False)  # b: the stop event, then a read as step 3's
            if isinstance(read, _Stop):  # STOPPED (no detail, as before), or BAD_MINIMAP with its end line
                return RopeExit(read.outcome, keys,
                                read.detail if read.outcome is AttemptOutcome.BAD_MINIMAP else "")
            if read[0] != sent_from:  # the key moved the character
                return RopeExit(None, keys)
            held = self._rope_hold(sent_from, read[1], keys)  # c
            if isinstance(held, RopeExit):
                return held
            move = rope_move(mark, sent_from, target, tries, self._rg.reach_v, moves.rope_blink_tries)  # d
            if move is None:  # the order is used up: the caller's own key is next, and its no-op starts it again
                return RopeExit(None, keys)
            sent = execute(self._layer, move, held if self._use_stimulus else None)  # e
            if not is_successful(sent):  # refused, or uncertain: then the key may have gone out and InputLayer released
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
        minimap"). Each read goes to the approach's bad stretch (`BadStretch`, whose last read is read b at `t0`): a
        bad read adds the time since the read before it, and a good read sets it back to 0, so only bad reads in a
        row count (H152, Hong: "Yes the rope co8unting should"). The hold's first bad read logs one notice, once per
        hold even after a good read (`noticed`); once the stretch reaches bad_minimap_stop_s (10 s) the hold logs the
        end line and returns BAD_MINIMAP with it as `detail`, which ends the run (H151: both name the problem in
        plain words)."""
        moves = self._rg.params
        clock = self._clock
        start: int | None = t0  # the read the hold counts from; None after a miss, until the next read
        seen = t0  # the clock time of the last read of `held`
        noticed = False  # the hold has logged its one notice (H150; once per hold, BADPIC236 PLANR I1)
        while start is None or seen - start < moves.rope_still_s * _NS_PER_S:
            clock.sleep(moves.poll_s)
            if self._stop.is_set():
                return RopeExit(AttemptOutcome.STOPPED, keys)
            read = self._read_position()
            t = clock.now_ns()
            if not is_successful(read):
                stale = read.failure() == STALE
                if not noticed:  # the first bad read of this hold: one notice (H150)
                    noticed = True
                    what = ("the minimap picture stopped updating" if stale
                            else "the character's dot could not be found on the minimap")
                    self._log(f"minimap problem: {what}, while the bot waited to get the character off the rope at "
                              f"{_xy(held)}; it sends no key until the minimap shows the character again, and stops "
                              f"the run if the picture stays bad for {self._bad.stop_s:g} s in a row")
                if not stale:
                    start = None
                if self._bad.bad(t, stale):
                    stop = self._bad_stop(_off_the_rope(held))
                    return RopeExit(stop.outcome, keys, stop.detail)
                continue
            self._bad.good(t)  # a good read ends the bad stretch (H152: in a row)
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

    def _bad_stop(self, where: str) -> _Stop:
        """The bad stretch reached bad_minimap_stop_s: logs its end line, `where` being the place (H151), and
        returns BAD_MINIMAP with that line as the detail."""
        text = self._bad.end_text(where)
        self._log(text)
        return _Stop(AttemptOutcome.BAD_MINIMAP, text)

    def _read(self, where: str, idle: bool = True) -> tuple[tuple[int, int], int] | _Stop:
        """C15 step 3: `positions.read()` every poll_s until a Success, the stop event checked before each poll; each
        read goes to the bad stretch. Returns the read and the clock time right after it; `_Stop` STOPPED; or
        `_Stop` BAD_MINIMAP once the picture has been bad for bad_minimap_stop_s in a row, with the end line, whose
        place is `where` (H152, which replaced the 2 s give-up: a bad picture is never a lost character, Hong, QB98,
        H44). After each bad read the farm has its pause, whose time counts as bad like the rest, or the 10 s would never
        be over; `idle` False: none, for the reads between the interact key and the end of the look."""
        clock = self._clock
        poll_s = self._rg.params.poll_s
        while True:
            if self._stop.is_set():
                return _Stop(AttemptOutcome.STOPPED, "stopped")
            read = self._read_position()
            t = clock.now_ns()
            if is_successful(read):
                self._bad.good(t)
                return read.unwrap(), t
            if self._bad.bad(t, read.failure() == STALE):
                return self._bad_stop(where)
            if idle:
                self._idle()
            clock.sleep(poll_s)

    def _hold(self, held: tuple[int, int], t0: int, r: _Run, where: str) -> bool | _Stop:
        """C15 step 5's still check, H85's rule as the walker's still rule applies it: from the step-3 read `held` at
        `t0`, re-read every poll_s, the stop event checked before each poll; each read goes to the bad stretch. True
        once `held` is read again at least standing_s after `t0`; False when a different read or a miss ends the
        hold (the walker restarts its timer on both); a STALE read neither restarts nor ends it. `_Stop` STOPPED, or
        `_Stop` BAD_MINIMAP once the picture has been bad for bad_minimap_stop_s in a row (H152; `where` is the end
        line's place).

        After a miss it waits, as step 3's read, for a good read or the stop before it returns False: `run` then
        goes back to `walk_leg`, whose leg restarts its own count, so a bad tail handed over there would let the stop
        come up to 20 s after the picture went bad (Hong, orch236-1 = A, QB432: close this gap)."""
        moves = self._rg.params
        clock = self._clock
        while True:
            clock.sleep(moves.poll_s)
            if self._stop.is_set():
                return _Stop(AttemptOutcome.STOPPED, "stopped")
            read = self._read_position()
            t = clock.now_ns()
            if not is_successful(read):
                stale = read.failure() == STALE
                if self._bad.bad(t, stale):
                    return self._bad_stop(where)
                if stale:
                    continue
                waited = self._read(where)  # the miss ends the hold; no walk_leg until a good read (orch236-1 = A)
                if isinstance(waited, _Stop):
                    return waited
                r.char_pos = waited[0]
                return False
            self._bad.good(t)
            r.char_pos = read.unwrap()
            if r.char_pos != held:
                return False
            if t - t0 >= moves.standing_s * _NS_PER_S:
                return True

    def _settle(self) -> tuple[tuple[int, int] | None, bool]:
        """After a final walk, the walker's settle rule (`RouteWalker._settle`) as it runs with no frame waiter,
        written out because the walker's is private: sleep min_settle_s, then read until two consecutive successful
        reads are equal or settle_timeout_s has passed since the settle began, sleeping poll_s after every read,
        failed or not; the stop event checked before each poll. Returns `(the last successful read or None,
        stopped)`. The settle is a new wait (it follows a key): it restarts the bad stretch at its start and hands it
        every read, stamped with the loop's own clock reading, but never ends on it (H152; the read after it
        carries the bad tail on)."""
        moves = self._rg.params
        clock = self._clock
        start_ns = clock.now_ns()
        self._bad.restart(start_ns)
        clock.sleep(moves.min_settle_s)
        last: tuple[int, int] | None = None
        while (now := clock.now_ns()) - start_ns < moves.settle_timeout_s * _NS_PER_S:
            if self._stop.is_set():
                return last, True
            read = self._read_position()
            if is_successful(read):
                self._bad.good(now)
                current = read.unwrap()
                if current == last:
                    return current, False
                last = current
            else:
                self._bad.bad(now, read.failure() == STALE)
            clock.sleep(moves.poll_s)
        return last, False


# ---- The trip (C18) ----

# The trip outcomes that end the run too: the caller stops the walker (R10; BAD_MINIMAP H150, NO_ROUTE H157)
ENDS_THE_RUN = frozenset({AttemptOutcome.STOPPED, AttemptOutcome.LINK_DOWN, AttemptOutcome.BAD_MINIMAP,
                          AttemptOutcome.NO_ROUTE})
# Step 7: the outcomes of a round that end the trip; so does UNREACHED with `lost`
_TRIP_ENDS = ENDS_THE_RUN | {AttemptOutcome.SOLVED, AttemptOutcome.RUNE_GONE}
_HELD = frozenset({AttemptOutcome.GUARDED, AttemptOutcome.NO_PANEL})  # with no interact key sent: she stood at the rune
_CLOSED_POLL_S = 0.2  # `_wait_panel_closed`: from the start of one look for the panel to the next
_CLOSED_PICTURES = 2  # and how many pictures in a row without a box say that it is closed
_EDGE_PX = 2  # `_step_clear` stays this far from the end of a platform line
_STEP_WALKS = 2  # and sends this many walks: the step, and one more for the rest of the way
_NOT_CLEAR = (AttemptOutcome.UNKNOWN, "could not step clear of the rune")

Answer = tuple[tuple[str, ...], tuple[str, ...]]  # one answer to a rune: (Arrow names read, Key names pressed)


@dataclass(frozen=True)
class RoundResult:
    """How one `RuneTrip._round` ended (DES-B5a 1.3): what the loop around it needs to go on, wait or end."""

    outcome: AttemptOutcome  # the round's record's
    is_try: bool  # the board accepted the four arrow keys, or may have: the record's `pressed` is not None (H154)
    interact_sent: bool  # Space went out, or may have (False: no attempt, or the key was refused)
    panel_opened: bool  # the panel model gave a box, whatever the arrow model then said of it
    answer: Answer | None  # the answer of a try, SOLVED too; None after a list played only in part (`arrows_cut`),
    #   because that answer was never fully typed. The caller adds it to the failed answers unless SOLVED
    end_ns: int  # clock time when the round was over, the record's: the retry wait counts from here
    end_pos: tuple[int, int] | None  # the last position read in the trip
    detail: str  # the record's
    lost: str | None = None  # as `TripResult.lost`


@dataclass(frozen=True)
class TripResult:
    """How `RuneTrip.run` ended (R9; C20 reads it)."""

    rune: int
    attempts: int  # the records written, one per cycle
    outcome: AttemptOutcome  # the last record's outcome; STOPPED also for a stop that came after it, in `_finish`
    end_pos: tuple[int, int] | None  # the last position read in the trip
    lost: str | None = None  # RUNE224-U04-D1 = A: the ending approach's lost_source ("no_position", "off_graph" or
    #   "off_map") when the trip ended UNREACHED with `lost` (N4 B6); None on every other end
    tries: int = field(default=0, compare=False)  # the rounds with `RoundResult.is_try`; left out of ==


@dataclass
class _Trip:
    """One trip's state: the rune, its latest position, its trip number, the cycle number, its trip graph, the failed
    answers and what has been read and logged."""

    rune: int
    rune_pos: tuple[int, int]
    trip_no: int = 1  # the RuneTrip's trip number for this rune, from 1: step 5's folders (RUNE246-U23aR-D1 = A)
    n: int = 0  # the current cycle, and so the attempt number of its record (`run` counts it up, not `_round`)
    built: tuple[TripWalker, Approach] | None = None  # the trip graph's walker and approach (C18b rule 2), None
    #   until the first round has built them
    end_pos: tuple[int, int] | None = None  # the last position read in the trip
    sink_failed: bool = False  # a sink Failure was printed (once per trip)
    failed: frozenset[Answer] = frozenset()  # DC9: the rune's failed answers, every later attempt's `avoid`; a copy of
    #   `RuneEntry.failed`, so a new trip starts with those of the trips before; `run` adds them, `_round` only reads them
    tries: int = 0  # the rounds so far with `is_try`,
    panels: int = 0  # with `panel_opened`,
    sent: int = 0  # with `interact_sent`,
    held: int = 0  # and those at the rune whose interact key the guard or the board refused; `run` counts all four
    visit_start_ns: int | None = None  # when the visit began; None: a trip without a limit
    exact: bool = False  # the last interact key that went out opened no panel, so the next round presses at the rune's
    #   exact spot (`exact_px`, DES-B5a 2.6); `_round` sets it, and clears it when a panel opened
    panel: int | None = None  # the stamp of the first picture of a rune panel that may still be open (DES-B5a 2.5);
    #   None: no panel is known to be open. `_round` and `_look_again` set it, `_wait_panel_closed` alone clears it
    unjudged: bool = False  # the trip's last judged answer ended UNKNOWN, so it may have solved the rune. `_round` sets
    #   it, and clears it on the next judged answer; `_look_again` clears it when the rune is seen
    no_key_yet: bool = True  # C18b rule 4's flag: no trip of this rune number in the run (this one included) has
    #   made a walk_leg or an attempt yet, so its no-route line may say "no key was pressed for this rune"; `run`
    #   starts it from `RuneTrip._keyed` (per rune number, not per trip: Ruling RUNE248-NOKEY-D1 = B)


def _visit_line(trip: _Trip, outcome: AttemptOutcome, took_s: float) -> str:
    """The console line after a visit that did not solve its rune (DES-B5b 2.3)."""
    if outcome is AttemptOutcome.RUNE_GONE:
        return f"rune {trip.rune} is gone"
    rounds = "1 round" if trip.n == 1 else f"{trip.n} rounds"
    if trip.panels:
        tries = "1 try" if trip.tries == 1 else f"{trip.tries} tries"
        return f"rune {trip.rune}: not solved in this visit ({tries} in {rounds}, {took_s:.0f} s)"
    if trip.sent:
        return (f"rune {trip.rune}: no rune window was seen in this visit ({rounds}, {took_s:.0f} s): wrong place, wrong "
                "interact key, or no usable picture of the game; the reader was never asked")
    if trip.held:
        return (f"rune {trip.rune}: the character stood at the rune, but the interact key was not pressed in this visit "
                f"({rounds}, {took_s:.0f} s): the safety check before the key said no, or the board refused the key; the "
                "attempt lines of this rune say which")
    return f"rune {trip.rune}: not reached in this visit ({rounds}, {took_s:.0f} s)"


class RuneTrip:
    """One rune's trip (C18, R9): one cycle per `RuneAttempt` record. `trip_map` is the run's map (R9b): the trip
    builds its own trip graph, `TripWalker` and `Approach` from it in its first cycle, and again when the rune's ground
    point has moved (H157, C18b rule 2). `stop` is the event C20's `on_stop`
    sets beside `walker.stop_now()`, so the trip also sees a stop outside `walk_leg`, and it is the trip walker's stop
    flag (C18b rule 7); every wait of the cycle checks it at least
    every `poll_s` (the retry wait, the fresh read; the approach, the attempt and the outcome read check it in theirs).
    `use_stimulus` is for the approach's walks only (the attempt's keys always carry theirs, DC6); `ropes` and `log`
    go to the trip's `Approach`: `log` takes its console lines, the approach's minimap problem lines (H150-H152), and
    the trip's own no-route line before its `no_route` record (C18b rule 4); C20 passes the session's console line,
    and the default writes the line on stderr (RUNE235-U22R1-D1 = A).
    `save_dir` is C18 step 5's folder (U23a): None saves nothing; C20 passes one under the gitignored `data/` (hard
    rule 8), and the trip writes nowhere else. The trips are counted per rune number and step 5's folder names carry
    that count, so a second trip of the same rune (C19's test 9) saves beside the first and overwrites nothing
    (U23b, RUNE246-U23aR-D1 = A). Rule 4's no-key flag is kept per rune number too: once a trip of a rune number has
    made a walk_leg or an attempt, no later trip of that number says "no key was pressed for this rune" (Ruling
    RUNE248-NOKEY-D1 = B). `book` is the run's `RuneBook` (DES-B5b 2.2; None: one of its own): the trip alone writes its
    `failed` and `solved`."""

    def __init__(self, trip_map: TripMap, layer: InputLayer, positions: PositionSource,
                 frames: FrameSource, watch: RuneWatch, shared, locator: RuneLocator,
                 a: PanelDetector, b: ArrowDetector, spin: SpinSolver,
                 clock: Clock, sink: RuneSink, stop: threading.Event, params: RuneParams = RuneParams(),
                 use_stimulus: bool = True, save_dir: Path | None = None,
                 ropes: RopeZones = RopeZones.EMPTY, log: Callable[[str], None] = _print_error,
                 dot: Callable[[np.ndarray], tuple[int, int] | None] | None = None,
                 book: RuneBook | None = None) -> None:
        self._trip_map = trip_map  # the run's map (R9b), read, never changed
        self._layer = layer
        self._positions = positions
        self._frames = frames
        self._watch = watch
        self._shared = shared  # the watch's, duck-typed as there; the judging reads it at frame rate
        self._locator = locator
        self._a = a
        self._b = b
        self._spin = spin
        self._clock = clock
        self._sink = sink
        self._stop = stop
        self._params = params
        self._use_stimulus = use_stimulus
        self._save_dir = save_dir  # C18 step 5 (U23a)
        self._trips: dict[int, int] = {}  # the trips run so far, per rune number (step 5's folders, U23b)
        self._height_said: set[int] = set()  # the rune numbers `_height_line` was logged for (once per number)
        self._keyed: set[int] = set()  # the rune numbers a trip has made a walk_leg or an attempt for (C18b rule 4's
        #   flag, per rune number: Ruling RUNE248-NOKEY-D1 = B)
        self._ropes = ropes
        self._log = log
        self._dot = dot  # the centre of her dot on an RGB minimap picture, minimap px, for `_look`; None: not looked
        #   for, so no answer is ever SOLVED
        self._hooks: RuneHooks | None = None  # the farm's wishes (`set_hooks`); None: a run without a farm
        self._book = RuneBook() if book is None else book
        self._again_said: set[int] = set()  # the watch numbers `see` has told to be a rune known before

    def set_hooks(self, hooks: RuneHooks | None) -> None:
        """The farm's wishes for every later round (DES-B5a 2.1), set before the first one; None: as without a farm."""
        self._hooks = hooks

    def _idle_in_wait(self) -> None:
        """The farm's pause while the trip only waits (DES-B5b 2.4): potions and holds, no movement. Nothing without a
        farm or once a stop has come. Not to be called while `trip.panel` is set."""
        if self._hooks is not None and not self._stop.is_set():
            self._hooks.idle(False)

    def see(self, sighting: RuneSighting) -> RuneEntry:
        """The book's entry of the rune `sighting` shows (`RuneBook.see`). Says once per watch number when that number is
        a rune known before: every line and record of a trip has the watch's number, a farm's view the rune's first."""
        entry = self._book.see(sighting)
        if entry.rune != sighting.rune and sighting.rune not in self._again_said:
            self._again_said.add(sighting.rune)
            self._log(f"rune {sighting.rune} is rune {entry.rune} again (same place)")
        return entry

    def run(self, sighting: RuneSighting, lap: int, leg: int, limit: VisitLimit | None = None) -> TripResult:
        """The trip of `sighting`'s rune (C18): rounds (`_round`) with the retry wait between them until one ends the
        trip (step 7, R9). `lap` and `leg` are the rotation leg that just ended, for the approach's `walk_leg` labels
        only. Never raises, as `_round`.

        With a `limit` the trip is a farm's visit (DES-B5b 2.3): it also ends after `max_tries` rounds with `is_try`, and
        no round begins later than `max_s` after the visit did, the first walk to the rune included. A round that has
        begun is finished. None: the supervised run, which goes on until the rune is solved or gone."""
        clock = self._clock
        trip_no = self._trips.get(sighting.rune, 0) + 1  # this rune's trip number, for step 5's folders
        self._trips[sighting.rune] = trip_no
        entry = self.see(sighting)
        if entry.rune in self._keyed:  # keys were pressed for this rune under another watch number
            self._keyed.add(sighting.rune)
        trip = _Trip(sighting.rune, sighting.pos, trip_no=trip_no, failed=entry.failed,
                     no_key_yet=sighting.rune not in self._keyed)
        until_ns: int | None = None  # with a limit: no round begins at this time or later
        if limit is not None:
            trip.visit_start_ns = clock.now_ns()
            until_ns = trip.visit_start_ns + round(limit.max_s * _NS_PER_S)
        last: RoundResult | None = None
        while True:
            trip.n += 1
            if last is not None:  # Step 1: the retry wait (DC5, H193), from the second cycle on.
                ended = self._retry_wait(trip, last.end_ns, self._wait_s(last))
                if ended is not None:  # STOPPED or RUNE_GONE
                    last = ended
                    break
                if until_ns is not None and clock.now_ns() >= until_ns:  # the wait took longer than it had to
                    trip.n -= 1  # this round never began, so it has no record
                    break
            last = self._round(trip, lap, leg)  # steps 2 to 6
            trip.tries += last.is_try
            trip.panels += last.panel_opened
            trip.sent += last.interact_sent
            trip.held += last.outcome in _HELD and not last.interact_sent
            if last.outcome is AttemptOutcome.SOLVED:
                entry.solved = (last.answer, last.end_ns)  # wrong after all if the rune is seen later (`RuneBook.see`)
            elif last.answer is not None:  # every later attempt at this rune gets it in `avoid` (DC9, PC201)
                entry.failed |= {last.answer}
                trip.failed = entry.failed
            # Step 7: the end, or the next cycle.
            if last.outcome in _TRIP_ENDS or last.lost is not None:
                break
            if limit is not None and until_ns is not None and (
                    trip.tries >= limit.max_tries
                    or last.end_ns + round(self._wait_s(last) * _NS_PER_S) >= until_ns):  # no wait for a round too late
                break
        if last.interact_sent and trip.panel is None and last.outcome in (AttemptOutcome.NO_PANEL, AttemptOutcome.BAD_READ):
            trip.panel = last.end_ns  # none was seen, but one can open late, or the camera or the model gave no answer.
            #   Only a visit's limit ends a trip here, and the farm walks at once, without the retry wait
        if sighting.rune in self._keyed:  # `_round` keeps the watch's number; the next trip may have another
            self._keyed.add(entry.rune)
        return self._finish(trip, last.outcome, last.lost, lap, leg)

    def _finish(self, trip: _Trip, outcome: AttemptOutcome, lost: str | None, lap: int, leg: int) -> TripResult:
        """The trip's end (DES-B5b 2.3). An end of the run, or a lost character: nothing more is sent. After every other
        end she walks next, here or on the rotation's next leg, so a panel that may still be open is waited for first,
        because the walk's arrow keys would be typed into it; a stop in that wait is the trip's outcome. Then the walk
        back onto the map (`_back_onto_the_map`), and after a visit that did not solve the rune one line."""
        if outcome not in ENDS_THE_RUN and lost is None:
            if self._wait_panel_closed(trip) is not None:
                outcome = AttemptOutcome.STOPPED
            else:
                self._back_onto_the_map(trip, lap, leg)
                if trip.visit_start_ns is not None and outcome is not AttemptOutcome.SOLVED:
                    took_s = (self._clock.now_ns() - trip.visit_start_ns) / _NS_PER_S
                    self._log(_visit_line(trip, outcome, took_s))
        return TripResult(trip.rune, trip.n, outcome, trip.end_pos, lost, trip.tries)

    def walk_to(self, pos: tuple[int, int], lap: int, leg: int) -> AttemptOutcome | None:
        """Take her to stop 1, the map node at `pos`, for the farm's wait there after a solved rune (DES-B5b 2.5). None:
        she is there. `UNREACHED`: she is not, and the farm goes on without the wait; also when the map has no route from
        where she stands, which ends nothing here, unlike a rune without one (H157). An outcome of `ENDS_THE_RUN`: that.
        Two walks at most, because the farm's skills on the way can use up the first one's 20 s. Only after a visit
        that ended `SOLVED`: that one has waited until no rune panel is open, and here nothing waits for one."""
        def no_way(text: str) -> AttemptOutcome:
            self._log(f"cannot walk to stop 1 from here: {text}; farming on")
            return AttemptOutcome.UNREACHED

        made = self._build(pos)
        if isinstance(made, str):
            return no_way(f"trip graph: {made}")
        walker, approach = made
        for _ in range(self._params.approach_legs):
            approach.restart_wait()
            read = approach._read(_walking_to_stop(pos))
            if isinstance(read, _Stop):
                return read.outcome
            no_route = walker.no_route(read[0])  # also before the second walk: a monster may have knocked her down, and
            #   a walk without a route stands still for its 20 s, in which the farm is not asked and drinks nothing
            if no_route is not None:
                return no_way(no_route)
            record = walker.walk_leg(lap, leg, None, walker.tg.node)
            ended = _leg_end(record, _Run(pos), approach._bad.stop_s)
            if ended is None:
                return None
            if ended.lost or ended.outcome is not AttemptOutcome.UNREACHED:  # only a walk that moved her and ran out
                #   of time is worth a second one; a lost character is for the rotation's next leg
                return ended.outcome
        return AttemptOutcome.UNREACHED

    def _round(self, trip: _Trip, lap: int, leg: int) -> RoundResult:
        """One whole round of the trip, C18's steps 2 to 6 (DES-B5a 1.3): from the stop and gone checks to its one
        record, numbered `trip.n`. The caller counts `trip.n` up before it, waits between rounds, and adds the answer
        to `trip.failed`, which a round only reads. Never raises: `Approach.run`, `attempt` and the judging never
        raise, so there is no `try`; a farm's hook that raises is let through (DES-B5a 2.4). Never calls `release_all`
        (R7: `stop_now` does) and writes no `walk_leg` record (hard rule 6)."""
        params = self._params
        clock = self._clock
        # Step 2: a stop or a gone rune (the first cycle too: the rune may have gone since the hook looked). Between the
        # two, not a key before the panel an earlier round left open is closed (DES-B5a 2.5); the wait can take 10 s, so
        # the gone check and the rune's place come after it.
        start_ns = now_ns = clock.now_ns()
        if self._stop.is_set():
            return self._end(trip, start_ns, start_ns, None, AttemptOutcome.STOPPED, "stopped before the attempt")
        if trip.panel is not None:
            if self._wait_panel_closed(trip) is not None:
                return self._end(trip, start_ns, clock.now_ns(), None, AttemptOutcome.STOPPED,
                                 "stopped while the rune panel was open")
            now_ns = clock.now_ns()
        seen = self._sighting(trip.rune)
        if seen is None:
            return self._end(trip, start_ns, now_ns, None, AttemptOutcome.RUNE_GONE, "rune gone before the attempt")
        trip.rune_pos = seen.pos  # the same rune number, so within the watch's moved_px (R8)
        # C18b rule 2: the trip graph, its walker and its approach, built in the first cycle after the gone check
        # and again only when the rune's ground point moved (the watch may move the rune by up to moved_px). A
        # build that fails ends the trip: rule 4's line c, then one NO_ROUTE record `trip graph: <text>`.
        point = ground_point(trip.rune_pos, params)
        if trip.built is None or trip.built[0].tg.point != point:
            made = self._build(point)
            if isinstance(made, str):
                return self._no_route(trip, start_ns, clock.now_ns(), None, f"trip graph: {made}",
                                      _no_graph_line(trip.rune, trip.rune_pos, point, made, trip.no_key_yet))
            trip.built = made
        walker, approach = trip.built
        # Step 3: to the rune; with a farm, its pause there and a fresh read (DES-B5a 2.1, step 4).
        reach = params.exact_px if trip.exact else None  # after an interact key that opened no panel, "in reach" is
        #   the rune's exact spot (DES-B5a 2.6)
        hooks = self._hooks
        arrived = self._arrive(trip, walker, approach, start_ns, lap, leg, reach)
        if hooks is not None and not isinstance(arrived, RoundResult):
            arrived = self._idle(trip, walker, approach, hooks, arrived[0], start_ns, lap, leg, reach)
        if isinstance(arrived, RoundResult):
            return arrived
        char_pos, t_arrived_ns = arrived
        # Step 4: the attempt, then its judging when the arrow keys were sent. A refused list (TOO_LONG, REJECTED)
        # comes back as ARROWS_IGNORED (H154), so nothing is judged and the next cycle follows.
        res = attempt(self._frames, self._layer, self._a, self._b, self._spin, clock, self._stop, params,
                      t_arrived_ns, avoid=trip.failed,  # the trip's failed answers (DC9, PC201; U23b)
                      interact_key=Key.SPACE if hooks is None else hooks.interact_key,
                      may_press=None if hooks is None else hooks.may_press,
                      panel_seen=None if hooks is None else hooks.panel_seen)
        trip.no_key_yet = False  # an attempt was made (C18b rule 4), for this rune number in the run
        self._keyed.add(trip.rune)
        # The panel may be open from here on, also after the arrow keys: set before the judging, whose step away would
        # else type into it (DES-B5a 2.5).
        if res.t_panel_first_ns is not None:
            trip.panel = res.t_panel_first_ns
        judged: Judged | None = None  # None: no arrow key was sent, so there is nothing to judge
        outcome, judged_text = res.outcome, ""
        if outcome is None:
            judged = self._judge(trip, res, approach, walker, lap, leg)
            outcome, judged_text = judged.outcome, judged.detail
        # A Space that did nothing on a rope (RUNE225-U05-ADJ-D1 = A): Space was sent (space_failed False) and no
        # panel came. From the read Space's stimulus came from (step 3's in-reach read, or the approach's), the
        # walker's no-op rope order toward the rune node's x (C15 step 7; C18b rule 5: `tg.node`).
        rope_texts: tuple[str, ...] = ()
        if outcome is AttemptOutcome.NO_PANEL and not res.space_failed:
            approach.restart_wait()  # a new wait: the attempt read no position (BADPIC235 PLANR C1)
            left = approach.leave_rope(char_pos, walker.tg.node)
            trip.end_pos = approach._last_pos  # leave_rope's reads come last (the approach's, U16R m2)
            if left.keys:
                rope_texts += (f"off the rope: {', '.join(left.keys)}",)
            if left.outcome is not None:  # STOPPED, LINK_DOWN or BAD_MINIMAP (H150): step 7 ends the trip
                outcome = left.outcome
                # The text Approach.run gives for the same exit (RUNE236-U22R2-D1 = A)
                rope_texts += ("stopped" if outcome is AttemptOutcome.STOPPED
                               else "rope key: link down" if outcome is AttemptOutcome.LINK_DOWN
                               else left.detail,)
        # An answer nobody could judge may have solved the rune. Then the interact key opens nothing, and here, on the
        # icon's place, her own dot keeps the watch from seeing that the rune is gone (DES-B5a 2.5, point 6).
        again_text = ""
        if res.outcome is None:  # judged. A panel box alone settles nothing: the model can see one that is not there
            trip.unjudged = outcome is AttemptOutcome.UNKNOWN
        elif trip.unjudged and outcome is AttemptOutcome.NO_PANEL and res.t_space_ns is not None:
            outcome, again_text = self._look_again(trip, approach, walker, lap, leg)
        end_ns = clock.now_ns()  # after the rope keys and the look again: the retry wait starts when they are done
        # Step 5: the burst and the outcome case under save_dir; a save that failed is a "save: ..." text.
        burst_dir, save_texts = self._save(trip, res, judged)
        detail = "; ".join(text for text in (res.detail, judged_text, *rope_texts, again_text, *save_texts) if text)
        # Step 6: the record.
        self._record(trip, start_ns, end_ns, char_pos, outcome, detail, res, burst_dir)
        # A try's answer (DC9, PC201), but not after a list the board played only in part (`arrows_cut`, H154).
        answer = (res.read, res.pressed) if res.read is not None and res.pressed is not None else None
        done = RoundResult(outcome, is_try=res.pressed is not None, interact_sent=res.t_space_ns is not None,
                           panel_opened=res.t_panel_first_ns is not None, answer=None if res.arrows_cut else answer,
                           end_ns=end_ns, end_pos=trip.end_pos, detail=detail)
        # Where the next round presses (DES-B5a 2.6); a round that shows neither leaves it as it was.
        if done.panel_opened:
            trip.exact = False
        elif outcome is AttemptOutcome.NO_PANEL and done.interact_sent:
            trip.exact = True
        return done

    def _arrive(self, trip: _Trip, walker: TripWalker, approach: Approach, start_ns: int, lap: int, leg: int,
                reach: float | None) -> tuple[tuple[int, int], int] | RoundResult:
        """C18 step 3: a fresh read, and the approach when that read is not at the rune within `reach` (None: `reach_px`).
        The read she arrived with and its time, which is the interact key's stimulus; or the round's end. A read within
        `reach_px` never ends it `NO_ROUTE`, because the key works from there (ruling B5a-U4b-D1 = A)."""
        params = self._params
        clock = self._clock
        point = walker.tg.point
        # The fresh read (Review Focus 4), C15 step 3's read: every poll_s until a Success, the stop event checked
        # before each poll, BAD_MINIMAP once the picture has been bad for bad_minimap_stop_s in a row (H152; the
        # approach's own reader, so the two cannot differ). A new wait: the hook, the attempt and the retry wait
        # before it read nothing (BADPIC235 PLANR C1).
        approach.restart_wait()
        read = approach._read(_walking_to(trip.rune_pos))
        if isinstance(read, _Stop):  # STOPPED, or BAD_MINIMAP with its end line (H151)
            return self._end(trip, start_ns, clock.now_ns(), None, read.outcome, read.detail)
        char_pos, t = read
        trip.end_pos = char_pos
        # In reach and not on a rope (RUNE225-F1R-D1 = A, C15 step 4's test): a read the strict attach cannot
        # place inside a marked rope's zone is never given Space; the approach's walk_leg gets it off the rope.
        on_rope = _unplaced_on_rope(walker.tg.rg, self._ropes, char_pos)
        if not on_rope and in_reach(char_pos, trip.rune_pos, params, reach):
            return char_pos, t
        if not on_rope:  # C18b rule 3a: out of reach and not on a rope, the route check before the approach
            no_route = walker.no_route(char_pos)
            if no_route is not None and in_reach(char_pos, trip.rune_pos, params):  # only the exact spot has no
                #   route, and Space works from here too: that is no reason to end the trip, and with it the run
                return char_pos, t
            if no_route is not None:  # the trip graph places the read and has no route from it: the trip ends
                #   with rule 4's line (a before any walk_leg and attempt for this rune number in the run, else b)
                return self._no_route(trip, start_ns, clock.now_ns(), char_pos, no_route,
                                      _no_route_line(trip.rune, trip.rune_pos, point, char_pos, params.rune_dy_px,
                                                     trip.no_key_yet))
        # Out of reach, or on a rope: the approach.
        approached = approach.run(trip.rune_pos, lap, leg, reach)
        if approached.legs:  # a walk_leg was made: rule 4's "no key was pressed" no longer holds, for
            #   this trip and every later trip of this rune number
            trip.no_key_yet = False
            self._keyed.add(trip.rune)
        if approached.char_pos is not None:
            char_pos = trip.end_pos = approached.char_pos
        if approached.dot_y is not None and trip.rune not in self._height_said:
            self._height_said.add(trip.rune)
            self._log(_height_line(trip.rune, trip.rune_pos, approached.dot_y, params))
        if approached.outcome is not None:
            end_ns = clock.now_ns()
            outcome = approached.outcome
            if outcome is AttemptOutcome.NO_ROUTE:  # H157, rules 3b and 3c: the read the approach checked
                #   (its char_pos) has no route to the rune's node; rule 4's line b (it walked first)
                return self._no_route(trip, start_ns, end_ns, char_pos, approached.detail,
                                      _no_route_line(trip.rune, trip.rune_pos, point, char_pos,
                                                     params.rune_dy_px, trip.no_key_yet))
            # STOPPED, LINK_DOWN, BAD_MINIMAP; UNREACHED, with the approach's lost_source when `lost` (N4 B6),
            # else the next cycle follows (DC5)
            return self._end(trip, start_ns, end_ns, char_pos, outcome, approached.detail,
                             lost=approached.lost_source if approached.lost else None)
        assert approached.t_arrived_ns is not None  # an approach that ends in reach gives its read's time (R9)
        return char_pos, approached.t_arrived_ns

    def _idle(self, trip: _Trip, walker: TripWalker, approach: Approach, hooks: RuneHooks, pos: tuple[int, int],
              start_ns: int, lap: int, leg: int, reach: float | None) -> tuple[tuple[int, int], int] | RoundResult:
        """DES-B5a 2.1, step 4: the farm's pause right before the interact key, at the read `pos` she arrived with, then
        a fresh read, which is what `_arrive` returns. Moved out of reach meanwhile (a monster pushed her), she goes back
        once and the farm gets its pause again; the second time the round ends. She is measured by the reach that let
        her in: where only the exact spot was missed and `reach_px` was good enough, it still is."""
        params = self._params
        for last in (False, True):
            near = reach if in_reach(pos, trip.rune_pos, params, reach) else None
            hooks.idle(True)
            approach.restart_wait()  # a new wait: the farm's pause read no position (BADPIC235 PLANR C1)
            read = approach._read(_walking_to(trip.rune_pos))
            if isinstance(read, _Stop):
                return self._end(trip, start_ns, self._clock.now_ns(), pos, read.outcome, read.detail)
            pos = trip.end_pos = read[0]
            if (in_reach(pos, trip.rune_pos, params, near)
                    and not _unplaced_on_rope(walker.tg.rg, self._ropes, pos)):
                return read
            if not last:
                arrived = self._arrive(trip, walker, approach, start_ns, lap, leg, reach)
                if isinstance(arrived, RoundResult):
                    return arrived
                pos = arrived[0]
        return self._end(trip, start_ns, self._clock.now_ns(), pos, AttemptOutcome.UNREACHED, "moved while idle")

    def _build(self, point: tuple[int, int]) -> tuple[TripWalker, Approach] | str:
        """C18b rule 2: the trip graph for the ground point `point`, its `TripWalker` (whose stop flag is the trip's
        event, rule 7) and an `Approach` on that walker; or, when the graph cannot be built, the build's Failure text
        (rule 4: line c holds it, and the record's detail is `trip graph: <text>`)."""
        made = build_trip_graph(self._trip_map, point)
        if not is_successful(made):
            return made.failure()
        walker = TripWalker(made.unwrap(), self._trip_map, self._layer, self._positions, self._clock, self._stop,
                            log=self._log, ropes=self._ropes)
        approach = Approach(walker, self._layer, self._positions, self._clock, self._stop, self._params,
                            self._use_stimulus, self._ropes, self._log, self._idle_in_wait)
        return walker, approach

    def _back_onto_the_map(self, trip: _Trip, lap: int, leg: int) -> None:
        """C18b rule 6, for a trip after which the run goes on (`_finish`): one `walk_leg` of the trip walker to
        `back_node` (the map node the trip graph reaches most cheaply from the rune's node) when all hold: the trip graph
        has the rune's own node (`added`), the last read (`trip.end_pos`) exists, and the map's own graph places that
        read by neither `attach` nor `attach_standing` (the two tests the rotation walker will apply, H85: it would end
        the run off the map, also after a visit that only failed). `back_node` None: no walk. The walk writes no record
        and no line, and its outcome changes nothing (a stop is seen by the rotation walker too; a failed walk back
        leaves the next rotation leg to H85, H149 and H153)."""
        if trip.built is None:
            return
        walker = trip.built[0]
        pos = trip.end_pos
        rg = self._trip_map.rg  # the map's own graph, not the trip graph
        if (not walker.tg.added or pos is None  # not None here (a built trip has read); narrows the type
                or is_successful(attach(rg, pos)) or is_successful(attach_standing(rg, pos))):
            return
        node = back_node(walker.tg, self._trip_map)
        if node is not None:
            walker.walk_leg(lap, leg, None, node)

    def _wait_panel_closed(self, trip: _Trip) -> AttemptOutcome | None:
        """DES-B5a 2.5, point 2: wait until the rune panel an earlier round left open is closed (`trip.panel`, which this
        clears). Left and Right are walking keys and panel answers, so nothing walks, and the interact key is not
        pressed, before this has returned None; `STOPPED` when a stop came first. No panel known to be open: at once.

        Closed is: `_CLOSED_PICTURES` full frames in a row, `_CLOSED_POLL_S` apart, with no box from the panel model, or
        `panel_life_s` since the panel's first picture, when the game itself has closed it. One picture is not enough,
        because an effect can hide the panel for a moment. A box anywhere is the panel (one first seen while it opened had
        another box), and a failed grab or model run says nothing, so it counts as open."""
        if trip.panel is None:
            return None
        clock = self._clock
        until_ns = trip.panel + round(self._params.panel_life_s * _NS_PER_S)
        without = 0  # pictures without a box, in a row
        while True:
            if self._stop.is_set():
                return AttemptOutcome.STOPPED
            now_ns = clock.now_ns()
            if without == _CLOSED_PICTURES or now_ns >= until_ns:
                trip.panel = None
                return None
            found = self._frames.full_frame().bind(lambda grabbed: self._a.find(grabbed[0]))
            without = without + 1 if is_successful(found) and found.unwrap() is None else 0
            next_ns = min(now_ns + round(_CLOSED_POLL_S * _NS_PER_S), until_ns)
            if without < _CLOSED_PICTURES:
                clock.sleep(max(0, next_ns - clock.now_ns()) / _NS_PER_S)

    def _judge(self, trip: _Trip, res: AttemptResult, approach: Approach, walker: TripWalker, lap: int,
               leg: int) -> Judged:
        """Did the answer `res` typed solve the rune (DES-B5a 2.5)? The outcome with its text for the record (`SOLVED`,
        `FAILED`, `UNKNOWN`, or `STOPPED`, `LINK_DOWN`, `BAD_MINIMAP` from the way there), and the pictures it went by,
        those of a judging that ended before the look too. Its order is the point: the
        window in which the game shows what the keys did, then the wait until the panel is closed, and only then a step,
        because Left and Right are panel answers too; and the look only from beside the rune, because on it she hides the
        icon after every answer. `lap` and `leg` are labels, as in `Approach.run`."""
        assert res.t_keys_done_ns is not None  # `attempt` stamps it whenever the arrow keys went out, or may have
        window = wait_outcome(self._shared, self._frames, res.t_keys_done_ns, self._clock, self._stop, self._params)
        seen: tuple[tuple[np.ndarray, Look], ...] = ()
        if window.stopped:
            outcome, detail = AttemptOutcome.STOPPED, "stopped in the outcome window"
        elif self._wait_panel_closed(trip) is not None:
            outcome, detail = AttemptOutcome.STOPPED, "stopped while the rune panel was open"
        else:
            ended = self._step_clear(trip, approach, walker, lap, leg)
            outcome, detail, seen = self._look(trip) if ended is None else (*ended, ())
        return Judged(outcome, detail, window.minimaps + tuple((picture, look.t_ns) for picture, look in seen),
                      len(window.minimaps), tuple(look.dot for _, look in seen), window.panel_frame)

    def _step_clear(self, trip: _Trip, approach: Approach, walker: TripWalker, lap: int,
                    leg: int) -> tuple[AttemptOutcome, str] | None:
        """DES-B5a 2.5, point 3: she stands clear of the rune's icon (`_clear_of`) when this returns None; else why the
        round ends. No key when she is clear already (knocked back, or off a rope). One walk along her platform line, and
        one more when it was too short; where the line has no room for that (`_clear_x`), one `walk_leg` to a map node.
        No panel may be open. `trip.end_pos` is its last read, because `_back_onto_the_map` goes by it."""
        icon = trip.rune_pos
        where = _stepping_clear(icon)
        moves = walker.tg.rg.params
        walks = 0
        target_x = 0
        approach.restart_wait()  # a new wait: the attempt and the panel wait read no position
        while True:
            read = approach._read(where, idle=False)
            trip.end_pos = approach._last_pos
            if isinstance(read, _Stop):
                return read.outcome, read.detail
            (x, y), t = read
            if _clear_of((x, y - DOT_TO_FOOT_PX), icon, self._params.clear_px):
                return None
            if walks == _STEP_WALKS:
                return _NOT_CLEAR
            if walks == 0:
                room = self._clear_x(approach, walker, (x, y), icon[0])
                if room is None:
                    node = self._clear_node(walker, icon)
                    if node is None:
                        return _NOT_CLEAR
                    record = walker.walk_leg(lap, leg, None, node)
                    approach.restart_wait()  # as after the approach's own legs
                    ended = _leg_end(record, _Run(node.minimap_position), approach._bad.stop_s)
                    if ended is not None and ended.outcome is not None and ended.outcome in _TRIP_ENDS:
                        return ended.outcome, ended.detail
                    walks = _STEP_WALKS
                    continue
                target_x = room
            sent = self._layer.walk(Key.RIGHT if target_x > x else Key.LEFT,
                                    min(abs(target_x - x) * 1000 / moves.walk_px_per_s, moves.max_walk_ms),
                                    stimulus_ns=t if self._use_stimulus else None)
            if not is_successful(sent):
                error = sent.failure()
                outcome = (AttemptOutcome.STOPPED if error is InputError.ABORTED
                           else AttemptOutcome.LINK_DOWN if error in _LINK_DOWN else AttemptOutcome.UNKNOWN)
                return outcome, f"step away from the rune: {error.name}"
            walks += 1
            _, stopped = approach._settle()
            if stopped:
                trip.end_pos = approach._last_pos
                return AttemptOutcome.STOPPED, "stopped while stepping away from the rune"

    def _clear_x(self, approach: Approach, walker: TripWalker, pos: tuple[int, int], icon_x: int) -> int | None:
        """Where the step from `pos` goes on her platform line: `step_px` from the icon, on the side she is on already
        (right when on neither) if the line goes `_EDGE_PX` further than that, else on the other side; where neither is
        that long, as far as the longer one goes, if that is clear. None: no room, or no platform under `pos`."""
        params = self._params
        platform = approach._platform(pos)
        if platform is None:
            platform = approach._standing_platform(pos)
        if platform is None:
            return None
        line = [node.minimap_position[0] for node in walker.tg.rg.terrain.platforms[platform]]
        room = {1: max(line) - icon_x - _EDGE_PX, -1: icon_x - min(line) - _EDGE_PX}  # px from the icon, by side
        here = -1 if pos[0] < icon_x else 1
        for side in (here, -here):
            if room[side] >= params.step_px:
                return icon_x + side * params.step_px
        side = here if room[here] >= room[-here] else -here
        return icon_x + side * room[side] if room[side] >= params.clear_px else None

    def _clear_node(self, walker: TripWalker, icon: tuple[int, int]) -> Node | None:
        """The map node to go to when her platform has no room for the step: the one the trip graph reaches most cheaply
        from the rune's node (as `back_node`) of those that are clear of the icon wherever a leg to them ends
        (`arrive_px`) and have a way back to the rune: without one, a wrong answer would end the run `NO_ROUTE`."""
        tg = walker.tg
        far = self._params.clear_px + tg.rg.params.arrive_px
        reached: list[tuple[float, int, Node]] = []
        for k, node in enumerate(self._trip_map.node_map.values()):
            x, y = node.minimap_position
            cost = tg.rg.cost_to(tg.node, node)
            if _clear_of((x, y - DOT_TO_FOOT_PX), icon, far) and is_successful(cost):
                reached.append((cost.unwrap(), k, node))
        return next((node for _, _, node in sorted(reached, key=lambda entry: entry[:2])
                     if walker.no_route(node.minimap_position) is None), None)

    def _look(self, trip: _Trip) -> tuple[AttemptOutcome, str, tuple[tuple[np.ndarray, Look], ...]]:
        """DES-B5a 2.5, point 4, from the moment she stands clear: every new minimap picture is a `Look`, until
        `judge_look` has an answer, or `look_limit_s` is over on this clock, which goes on when no new picture comes. The
        picture that is there at the start may be older than her step, so it is none; nor is one that cannot be
        matched. The outcome, its text, and each picture (an RGB copy) with its `Look`."""
        params = self._params
        clock = self._clock
        until_ns = clock.now_ns() + round(params.look_limit_s * _NS_PER_S)
        with self._shared.minimap_frame_lock:
            last_frame = self._shared.minimap_frame
        looks: list[Look] = []
        pictures: list[np.ndarray] = []
        while True:
            if self._stop.is_set():
                return AttemptOutcome.STOPPED, "stopped while looking at the rune", tuple(zip(pictures, looks, strict=True))
            copy = None
            t_ns = 0
            with self._shared.minimap_frame_lock:
                frame = self._shared.minimap_frame
                if frame is not None and frame is not last_frame:
                    copy, last_frame, t_ns = frame.copy(), frame, clock.now_ns()
            if copy is not None:  # matched outside the lock, so the capture thread never waits on matching
                found = self._locator.locate_all(copy)
                if is_successful(found):
                    looks.append(Look(t_ns, None if self._dot is None else self._dot(copy),
                                      rune_here(found.unwrap(), trip.rune_pos, params.outcome_spot_px)))
                    pictures.append(copy)
            judged = judge_look(looks, trip.rune_pos, params)
            if judged[0] is not AttemptOutcome.UNKNOWN or clock.now_ns() > until_ns:
                return *judged, tuple(zip(pictures, looks, strict=True))
            clock.sleep(params.outcome_poll_s)

    def _look_again(self, trip: _Trip, approach: Approach, walker: TripWalker, lap: int,
                    leg: int) -> tuple[AttemptOutcome, str]:
        """DES-B5a 2.5, point 6: after an answer that could not be judged and an interact key that opened no panel she
        steps clear of the rune's place and waits for the watch's answer. The round's outcome and its text: `RUNE_GONE`
        when the watch has given the rune up, else `NO_PANEL`, as without the look; `STOPPED`, `LINK_DOWN`, `BAD_MINIMAP`
        from the step. Not `SOLVED`, because nobody knows who solved it.

        The watch decides, and not `_look`: the rotation starts no second trip for a rune number that ended `RUNE_GONE`,
        so a rune that is only hidden (her pet rests on it) must not be called gone while it keeps its number."""
        clock = self._clock
        trip.panel = clock.now_ns()  # none was seen, but one that opened late would take the step as an answer
        if self._wait_panel_closed(trip) is not None:
            return AttemptOutcome.STOPPED, "stopped before the second look"
        ended = self._step_clear(trip, approach, walker, lap, leg)
        if ended is not None:
            return (AttemptOutcome.NO_PANEL if ended[0] is AttemptOutcome.UNKNOWN else ended[0]), ended[1]
        clear_ns = clock.now_ns()
        until_ns = clear_ns + round(self._params.look_limit_s * _NS_PER_S)
        while True:
            if self._stop.is_set():
                return AttemptOutcome.STOPPED, "stopped while looking at the rune"
            seen = self._sighting(trip.rune)
            if seen is None:
                return AttemptOutcome.RUNE_GONE, "an answer before was not judged, and the rune is gone"
            if seen.last_seen_ns > clear_ns:
                trip.unjudged = False
                return AttemptOutcome.NO_PANEL, "looked again: rune still shown"
            if clock.now_ns() > until_ns:  # the minimap stands still, or her dot is not found
                return AttemptOutcome.NO_PANEL, "looked again: no clear look at the rune"
            clock.sleep(self._trip_map.rg.params.poll_s)

    def _wait_s(self, last: RoundResult) -> float:
        """How long after `last`'s end the next round may start (H193, DES-B5a 2.7): `retry_wait_s` when the interact
        key went out or may have, else `unreached_wait_s`, because then nothing in the game has to pass."""
        return self._params.retry_wait_s if last.interact_sent else self._params.unreached_wait_s

    def _retry_wait(self, trip: _Trip, prev_end_ns: int, wait_s: float) -> RoundResult | None:
        """C18 step 1 (DC5): wait until `prev_end_ns + wait_s` in slices of min(poll_s, the time left), each
        with `clock.sleep`. Before each slice a stop, then a gone rune, ends the trip with a record whose start_ns
        and end_ns are that moment, nothing read or pressed, told as a round's end. None when the wait is over. In
        each slice the farm has its pause (DES-B5b 2.4), but not while the rune panel may be open (`trip.panel`); it can
        take seconds, so the time left is worked out after it, and the wait can end later than it had to."""
        poll_s = self._trip_map.rg.params.poll_s
        until_ns = prev_end_ns + round(wait_s * _NS_PER_S)
        while True:
            now_ns = self._clock.now_ns()
            if self._stop.is_set():
                return self._end(trip, now_ns, now_ns, None, AttemptOutcome.STOPPED, "stopped in the retry wait")
            if self._sighting(trip.rune) is None:
                return self._end(trip, now_ns, now_ns, None, AttemptOutcome.RUNE_GONE,
                                 "rune gone during the retry wait")
            if now_ns >= until_ns:
                return None
            if trip.panel is None:
                self._idle_in_wait()
            left_ns = until_ns - self._clock.now_ns()
            if left_ns > 0 and not self._stop.is_set():
                self._clock.sleep(min(poll_s, left_ns / _NS_PER_S))

    def _sighting(self, rune: int) -> RuneSighting | None:
        """The watch's sighting of `rune`, or None when the rune is gone (R9): `latest()` is None, has another rune
        number, or is not present with looks_absent >= the watch's absent_looks. One `latest()` call, so the test and
        the position come from the same sighting."""
        seen = self._watch.latest()
        if seen is None or seen.rune != rune or (not seen.present and seen.looks_absent >= self._watch.absent_looks):
            return None
        return seen

    def _save(self, trip: _Trip, res: AttemptResult, judged: Judged | None) -> tuple[str | None, tuple[str, ...]]:
        """C18 step 5, only with a `save_dir`: into `<save_dir>/rune<rune:03d>_trip<trip_no:02d>_attempt<n:03d>/` (the
        trip number keeps a second trip of the rune, whose attempts count from 1 again, out of the first one's folders:
        RUNE246-U23aR-D1 = A) go cycle `trip.n`'s picture of the panel, as `panel.png` and `panel.json`, when the attempt
        read one (`save_panel`), its burst, as `burst/`, when the attempt took one (BGR, `save_frames`), and its outcome
        case, as `outcome/`, when the answer was judged (`save_outcome_case`). Returns the record's
        `burst_dir` (None when no burst was saved) and a "save: ..." text for each save that failed; the record is still
        written and the trip goes on."""
        if self._save_dir is None:
            return None, ()
        folder = self._save_dir / f"rune{trip.rune:03d}_trip{trip.trip_no:02d}_attempt{trip.n:03d}"
        burst_dir: str | None = None
        texts: list[str] = []
        if res.panel_picture is not None and res.panel_xyxy is not None and res.t_picture_ns is not None:
            panel = save_panel(folder, res.panel_picture, res.panel_xyxy, res.t_picture_ns, res.read or (), res.pressed)
            if not is_successful(panel):
                texts.append(f"save: {panel.failure()}")
        if res.burst:
            saved = save_frames(folder / "burst", res.burst, rgb=False)
            if is_successful(saved):
                burst_dir = str(saved.unwrap())
            else:
                texts.append(f"save: {saved.failure()}")
        if judged is not None:
            case_dir = folder / "outcome"
            if res.panel_xyxy is None or res.t_keys_done_ns is None:
                missing = " and ".join(name for name, value in (("panel_xyxy", res.panel_xyxy),
                                                                ("t_keys_done_ns", res.t_keys_done_ns))
                                       if value is None)
                texts.append(f"save: cannot save the outcome case in {case_dir}: the attempt has no {missing}")
            else:
                saved = save_outcome_case(case_dir, trip.rune_pos, res.panel_xyxy, res.t_keys_done_ns,
                                          res.t_space_ns, res.t_panel_ns, judged, self._params)
                if not is_successful(saved):
                    texts.append(f"save: {saved.failure()}")
        return burst_dir, tuple(texts)

    def _record(self, trip: _Trip, start_ns: int, end_ns: int, char_pos: tuple[int, int] | None,
                outcome: AttemptOutcome, detail: str, res: AttemptResult | None = None,
                burst_dir: str | None = None) -> None:
        """C18 step 6: the cycle's `RuneAttempt` to the sink; with no attempt (`res` None) read and pressed are None,
        spinning_method None, accuracy_unverified False; `burst_dir` is step 5's. A sink Failure is printed on stderr
        once per trip (`rune log: ...`) and the trip goes on (as the walker's `_log`)."""
        rec = RuneAttempt(trip.rune, trip.n, start_ns, end_ns, trip.rune_pos, char_pos,
                          res.read if res is not None else None, res.pressed if res is not None else None,
                          res.spinning_method if res is not None else None,
                          res.accuracy_unverified if res is not None else False,
                          outcome, detail, burst_dir)
        written = self._sink.write_attempt(rec)
        if not is_successful(written) and not trip.sink_failed:
            trip.sink_failed = True
            print(f"rune log: {written.failure()}", file=sys.stderr)

    def _end(self, trip: _Trip, start_ns: int, end_ns: int, char_pos: tuple[int, int] | None,
             outcome: AttemptOutcome, detail: str, lost: str | None = None) -> RoundResult:
        """The end of a cycle that made no attempt: its record, and its result (nothing sent, no panel)."""
        self._record(trip, start_ns, end_ns, char_pos, outcome, detail)
        return RoundResult(outcome, is_try=False, interact_sent=False, panel_opened=False, answer=None, end_ns=end_ns,
                           end_pos=trip.end_pos, detail=detail, lost=lost)

    def _no_route(self, trip: _Trip, start_ns: int, end_ns: int, char_pos: tuple[int, int] | None, detail: str,
                  line: str) -> RoundResult:
        """C18b rule 4: the plain `line` through `log` (H151), then the trip's one NO_ROUTE record with `detail`; the
        trip ends, and the run stops (C19, C20)."""
        self._log(line)
        return self._end(trip, start_ns, end_ns, char_pos, AttemptOutcome.NO_ROUTE, detail)
