"""What every measurement plan does (DES-B9 2.7): ask before a key, send it, write it down, wait, walk to a place, stand
still, make one small step to the side. A plan runs in place of the walk, on route-run, from `MeasureParts`.

Every key goes out right after `before_key()` said yes, also those of `go_to` and of a wait: it holds while the start's
and the monitor's rules hold, drinks, and says no once the run is ending. Then `MeasureEnd` ends the plan at once.
"""

import dataclasses
from collections.abc import Callable

from returns.pipeline import is_successful
from returns.result import Result

from src.farm.engine import REFUSED_IN_A_ROW
from src.farm.plan import FarmPlan, Node, _cut_off  # `Node` through `plan`, the one module of src.farm that may import it
from src.farm.records import MeasureRecord
from src.farm.session import MeasureParts
from src.input.input_layer import ActionRecord
from src.input.link import InputError
from src.input.protocol import Key
from src.route.harness.measure_moves import _POLL_S, _SETTLE_TIMEOUT_S, _STABLE_S, _Settle
from src.route.leg_log import LegOutcome, MemorySink
from src.route.locate import attach
from src.route.planner import _SIDE_MOVES, Move, MoveKind
from src.route.walker import BetweenMoves, HookDid, RouteWalker

SLICE_S = 0.25   # a wait asks again after this long
HELD_S = 0.02    # `before_key` with nothing to do is back in under 1 ms; longer: it held or drank
WALK_MS = 400.0  # the step of a class with no side move: 5 px at 12.5 px/s
WALK_ROOM_PX = 10  # platform left beyond such a step's start
END_PX = 3       # an end that does not stop her: a side move ends at least this far before it (it varies by 1 to 2 px)
LEAST_PX = 5     # a shorter step does not show for sure whether she moved

_NS = 1_000_000_000
_NO_LINK = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})


class MeasureEnd(Exception):
    """The run is ending: the plan returns at once and presses nothing more."""


class Lost(Exception):
    """She is where a farm run ends with 10, 12 or 13. Let it through too: the run ends with 7, and the next start waits
    until somebody has looked. A plan that returned would end as `plan_done`, after which the next run may start by itself."""


class Tool:
    """One per plan. `pos` is the last position read, `held_s` how long the last question before a key took when it held
    or drank, else 0: a trial that times this key against the one before is void then."""

    def __init__(self, parts: MeasureParts, measurement: str, farm: FarmPlan) -> None:
        self.parts, self.measurement, self.farm = parts, measurement, farm
        self.pos: tuple[int, int] | None = None
        self.held_s = 0.0
        self._rg, self._clock = parts.run.rg, parts.run.clock
        self._stands: tuple[int, int] | None = None  # where `still` found her; None after a key or a way
        self._step = 0
        self._refused = 0  # keys in a row
        self._failed = 0  # tries of `go_to` in a row
        self._last_sign = 0  # of `side_step`

    def ask(self) -> float:
        """Before every key: raises `MeasureEnd` when the run is ending, else gives `held_s`."""
        asked_ns = self._clock.now_ns()
        if not self.parts.before_key():
            raise MeasureEnd
        took_s = (self._clock.now_ns() - asked_ns) / _NS
        self.held_s = took_s if took_s > HELD_S else 0.0
        return self.held_s

    def key(self, action: str, send: Callable[[], Result[ActionRecord, InputError]],
            **data: float | str) -> ActionRecord | None:
        """Asks, sends and writes one `measure` line. None: the board refused it. `send` may first wait out the last few
        ms before the key's moment, no more: nothing asks again."""
        self.ask()
        t_ns = self._clock.now_ns()
        self._stands = None  # also after a refusal: some of them leave open whether the key went down
        got = send()
        if is_successful(got):
            self._refused = 0
            sent = got.unwrap()
            self._write(t_ns, action, sent.report.done_ns, None, data)
            return sent
        error = got.failure()
        self._write(t_ns, action, None, error.name, data)
        if error is InputError.ABORTED:
            self.ask()  # the run's end lets go of the keys
        self._refused += 1
        if error in _NO_LINK:
            self._link_down(f"the board is gone ({error.name})")
        if self._refused == REFUSED_IN_A_ROW:
            self._link_down(f"the board refused three key presses in a row ({error.name})")
        return None

    def wait(self, seconds: float, action: str = "wait") -> None:
        """A hold or a potion in it counts as waited: what is waited for goes on meanwhile."""
        t_ns = self._clock.now_ns()
        end_ns = t_ns + round(seconds * _NS)
        held_s = self.ask()
        while (left_s := (end_ns - self._clock.now_ns()) / _NS) > 0:
            self._clock.sleep(min(SLICE_S, left_s))
            held_s += self.ask()
        self.held_s = held_s
        self._write(t_ns, action, self._clock.now_ns(), None, {"seconds": seconds})

    def go_to(self, node: Node) -> bool:
        """Walks to a node of the map, casting nothing on the way. False: she did not get there in two tries. Raises `Lost`
        where a farm run ends: off the map, a bad minimap, no move in a whole try, or the third failed try in a row (H153)."""
        run = self.parts.run
        config = dataclasses.replace(run.config, between_legs=None, next_rotation=None, between_moves=self._between_moves)
        # a walker of its own, because the run's asks the engine, which casts. Never `stop_now` on it: the thread that
        # starts ends only with `run()`
        walker = RouteWalker(run.rg, (node,), run.layer, run.positions, run.clock, MemorySink(), run.rng, config,
                             log=lambda text: run.log(text, True), ropes=run.ropes, wait_frame=run.wait_frame)
        self._stands = None
        for _ in range(2):
            self.ask()
            leg = walker.walk_leg(0, 0, None, node)
            outcome = leg.outcome
            if outcome is LegOutcome.LINK_DOWN:
                self._link_down("the board is gone")
            if outcome is LegOutcome.REACHED:
                self._failed = 0
                return True
            self._failed += 1
            if outcome is not LegOutcome.TIMED_OUT or not leg.moves or self._failed == config.failed_legs_stop:
                self.ask()  # a run that is ending says so itself
                raise Lost(f"she did not get to {node.minimap_position} on the minimap ({outcome.value})")
        return False

    def still(self, track_peak: bool = False) -> _Settle:
        """Waits until she has stood in one place for 0.5 s, at most 5 s. The loop of `measure_moves._Session._settle`
        without its stop flag: when unit T2 makes a function of that one, call it here."""
        start_ns = since_ns = self._clock.now_ns()
        last: tuple[int, int] | None = None
        peak_y: int | None = None
        settled = False
        while True:
            now_ns = self._clock.now_ns()
            read = self.parts.run.positions.read()
            if is_successful(read):
                pos = read.unwrap()
                if track_peak and (peak_y is None or pos[1] < peak_y):
                    peak_y = pos[1]
                if pos != last:
                    last, since_ns = pos, now_ns
                elif now_ns - since_ns >= _STABLE_S * _NS:
                    settled = True
            if settled or now_ns - start_ns >= _SETTLE_TIMEOUT_S * _NS:
                self.pos, self._stands = last or self.pos, last if settled else None
                return _Settle(last, settled, (since_ns - start_ns) / _NS, peak_y)
            self._clock.sleep(_POLL_S)

    def side_spot(self) -> Node | None:
        """The node with the most room on both sides from which a side step is safe, among those she can get to; None: the
        map has none."""
        cut_off = _cut_off(self._rg, "her")
        best: tuple[int, Node] | None = None
        for index, platform in enumerate(self._rg.terrain.platforms):
            for node in (node for node in platform if node not in cut_off):
                x = node.minimap_position[0]
                room = min(self._room(index, x, sign) for sign in (1, -1))
                if any(self._landing(index, x, sign) is not None for sign in (1, -1)) and (best is None or room > best[0]):
                    best = room, node
        return None if best is None else best[1]

    def side_step(self) -> tuple[Move, tuple[int, int]] | None:
        """The class's side move, or a short walk for a class with none, and `(x, platform index)` where it ends: always on
        this platform. First toward the longer free way, then left and right in turn. It goes from where the last `still`
        found her. None: that one failed or a key came after it, or no step is safe there, so `go_to` the spot again."""
        stands = self._stands
        at = None if stands is None else attach(self._rg, stands).value_or(None)
        if stands is None or at is None or (platform := at.platform) is None:
            return None
        x = stands[0]
        safe = {sign: landing for sign in (1, -1) if (landing := self._landing(platform, x, sign)) is not None}
        if not safe:
            return None
        sign = max(safe, key=lambda sign: (sign != self._last_sign, self._room(platform, x, sign)))
        self._last_sign = sign
        kind = _SIDE_MOVES.get(self._rg.params.side_kind)
        way = Key.RIGHT if sign > 0 else Key.LEFT
        return Move(MoveKind.WALK, way, WALK_MS) if kind is None else Move(kind, way, None), safe[sign]

    # ---

    def _room(self, platform: int, x: int, sign: int) -> int:
        """Platform left toward `sign`, in px."""
        nodes = self._rg.terrain.platforms[platform]
        return sign * ((nodes[-1] if sign > 0 else nodes[0]).minimap_position[0] - x)

    def _landing(self, platform: int, x: int, sign: int) -> tuple[int, int] | None:
        """Where a side step from `x` toward `sign` ends, or None when it is too short to be seen, or may leave the platform:
        the rule of the class's move also gives a place beyond an end that does not stop her, or on the next platform."""
        room = self._room(platform, x, sign)
        if self._rg.params.side_kind not in _SIDE_MOVES:
            walked = round(WALK_MS / 1000 * self._rg.params.walk_px_per_s)
            return (x + sign * walked, platform) if room >= WALK_ROOM_PX else None
        landing = self._rg.side_landing(platform, x, sign)
        if landing is None or landing[1] != platform or sign * (landing[0] - x) < LEAST_PX:
            return None
        nodes = self._rg.terrain.platforms[platform]
        stops = self._rg.is_stop_end(nodes[-1] if sign > 0 else nodes[0], sign)
        return landing if stops or room - sign * (landing[0] - x) >= END_PX else None

    def _between_moves(self, ev: BetweenMoves) -> HookDid:
        self.pos = ev.pos
        return HookDid.ACTED if self.ask() else HookDid.NOTHING  # after a hold or a potion the walker plans again

    def _link_down(self, text: str) -> None:
        self.parts.link_failed(text)
        raise MeasureEnd

    def _write(self, t_ns: int, action: str, done_ns: int | None, error: str | None, data: dict[str, float | str]) -> None:
        self._step += 1
        held = {"held_s": round(self.held_s, 3)} if self.held_s else {}
        self.parts.log.write(MeasureRecord(t_ns, 0, 0, self.pos, self.measurement, self._step, action, done_ns, error,
                                           {**data, **held}))
