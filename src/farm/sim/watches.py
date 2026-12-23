"""What stands in a simulated run for the parts that have a thread of their own or ask Windows (DES-B2b 2.8). Here they
are events of the run's clock, on route-run.

Each takes the arguments of the part it stands for after its own, so `functools.partial(SimHud, world, clock)` goes where
the class `HudWatch` goes. What they see is `FarmWorld`; a script changes that, never these.
"""

import threading
import time
from collections.abc import Callable
from functools import partial
from typing import Literal

import numpy as np
from returns.result import Failure, Result, Success

from src.farm.safety import SafetyMonitor, StopCause, WatchRules
from src.farm.sim.clock import FarmClock
from src.farm.sim.link import FarmLink
from src.farm.sim.world import FarmWorld
from src.route import runtime
from src.screen.types import Box, HudState
from src.watch.presence import JOIN_S, LEAVE_S, PresenceEvent

PICTURE_NS = 200_000_000  # between two pictures of the screen
READ_NS = 60_000_000  # from a picture to its state: a look for windows takes 42 to 53 ms (B1b-U2a-2), the numbers the rest
BEAT_NS = 500_000_000  # of the two other watches
PASS_S = 1.0  # what `SimFocus` needs to find the game
EXP_POINTS = 1_000_000  # of a level, every level

_GAME_BOX: Box = (0, 0, 1366, 768)
_ELSEWHERE_S = 0.05


class SimHud:
    """For `HudWatch`. It has no pictures to save or to cut from, only states."""

    def __init__(self, world: FarmWorld, clock: FarmClock, shared: object = None, layout: object = None, *,
                 on_state: Callable[[HudState], None], beat: Callable[[], None],
                 on_error: Callable[[str], None] | None = None, windows: object = None) -> None:
        self._world = world
        self._clock = clock
        self._on_state, self._beat = on_state, beat
        self._state: HudState | None = None
        self._run_thread: int | None = None
        self._ended = False
        self._shown_ns = -1  # of the last `show_now`: a picture from that moment or before, still on its way, is dropped

    def start(self) -> Result[None, str]:
        """On route-run, the one thread whose waiting moves the clock."""
        if self._run_thread is not None or self._ended:
            return Failure("the HUD watch can be started only once")
        self._run_thread = threading.get_ident()
        self._clock.every(PICTURE_NS, self._turn)
        return Success(None)

    def stop(self) -> None:
        self._ended = True
        self._clock.cancel(self._turn)

    def _state_now(self) -> HudState | None:
        world = self._world
        return world.edit(HudState(
            t_ns=self._clock.now_ns(), minimap_seen=True, hud_seen=True, game_box=_GAME_BOX,
            title_active=world.title_active, hp=world.hp, mp=world.mp, exp=world.exp, level=world.level,
            exp_points=round(world.exp * EXP_POINTS), dead=world.hp <= 0, overlays=(), summons={}))

    def show_now(self) -> None:
        """For a script: a picture of this moment that is read at once."""
        self._hand_over(self._state_now())
        self._shown_ns = self._clock.now_ns()

    def _turn(self) -> None:
        self._clock.at(self._clock.now_ns() + READ_NS, partial(self._hand_over, self._state_now()))

    def _hand_over(self, state: HudState | None) -> None:
        if self._ended:
            return
        if state is not None and state.t_ns > self._shown_ns:
            self._state = state
            self._on_state(state)
        self._beat()

    def latest(self) -> HudState | None:
        return self._state

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        """On route-run waiting is what makes the time pass, up to the next picture or the time-out, and after `stop` too:
        whoever waits there asks the clock whether to go on. Any other thread (the recorder's) must leave the clock alone,
        or it would move the time under the walker: it waits a moment of real time and gets nothing."""
        if threading.get_ident() != self._run_thread:
            time.sleep(_ELSEWHERE_S)
            return None
        until_ns = self._clock.now_ns() + round(timeout_s * 1e9)
        while True:
            if not self._ended and self._state is not None and self._state.t_ns > after_ns:
                return self._state
            now_ns, next_ns = self._clock.now_ns(), self._clock.next_ns()
            if now_ns >= until_ns:
                return None
            to_ns = until_ns if next_ns is None else min(until_ns, max(next_ns, now_ns))
            self._clock.advance(to_ns - now_ns)

    def cut(self) -> None:
        return None

    def picture(self) -> np.ndarray | None:
        return None

    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None:
        pass

    def take_expects(self) -> list[object]:
        return []


class SimPlayers:
    """For `Watcher`, the watch for other players. As the real one it says so only when `world.other_player` has been seen
    for 2 s: a start that does not wait for it must not look safe here."""

    def __init__(self, world: FarmWorld, clock: FarmClock, shared: object = None, *,
                 on_event: Callable[[PresenceEvent], None], on_error: Callable[[str, bool], None] | None = None,
                 count_party: bool = True, beat: Callable[[], None] | None = None) -> None:
        self._world = world
        self._clock = clock
        self._on_event, self._beat = on_event, beat
        self._present = False
        self._changed_ns: int | None = None  # since when the dots say otherwise

    def start(self) -> None:
        self._clock.every(BEAT_NS, self._turn)

    def close(self, join_s: float = 0.0) -> None:
        self._clock.cancel(self._turn)

    def _turn(self) -> None:
        now_ns = self._clock.now_ns()
        if self._world.other_player == self._present:
            self._changed_ns = None
        elif self._changed_ns is None:
            self._changed_ns = now_ns
        elif now_ns - self._changed_ns >= (LEAVE_S if self._present else JOIN_S) * 1e9:
            self._present, self._changed_ns = not self._present, None
            self._on_event(PresenceEvent("joined" if self._present else "left", now_ns, ()))
        if self._beat is not None:
            self._beat()


class SimHuman:
    """For `HumanInputWatch`: `world.person_at_pc` is noticed at the next beat. It hears the keys that `link` played, as
    the real watch hears the board's; without them `FocusKeeper` takes it for deaf and the run does not start."""

    def __init__(self, world: FarmWorld, clock: FarmClock, link: FarmLink, safety: SafetyMonitor, *,
                 log: Callable[[str, bool], None] | None = None) -> None:
        self._world = world
        self._clock = clock
        self._link = link
        self._safety = safety

    def start(self) -> Result[None, str]:
        self._clock.every(BEAT_NS, self._turn)
        return Success(None)

    def stop(self) -> None:
        self._clock.cancel(self._turn)

    def board_events(self) -> int:
        return self._link.steps_played

    def _turn(self) -> None:
        if self._world.person_at_pc:
            self._safety.report(StopCause.HUMAN_INPUT, "Someone used the keyboard of this PC.")
        self._safety.beat("human-input")


class SimFocus:
    """For `FocusKeeper`, in scripts that need an Alt+Tab pass or a refusal: it sends no key and proves nothing. Every
    other run uses the real one."""

    def __init__(self, world: FarmWorld, layer: object, hud: object, rules: WatchRules, positions: object,
                 stopped: Callable[[], bool], *, board_events: Callable[[], int] | None = None, clock: FarmClock,
                 log: Callable[[str, bool], None] | None = None) -> None:
        self._world = world
        self._rules = rules
        self._stopped = stopped
        self._clock = clock

    def bring_to_front(self, mode: Literal["auto", "manual"]) -> Result[None, str]:
        if mode == "auto":
            self._rules.focus_pass(True)
            self._clock.sleep(PASS_S)
            if self._stopped():
                return Failure("stopped")
            self._world.title_active = True
        elif not self._world.title_active:
            return Failure("The game is not the active window. Click the game during the countdown.")
        self._rules.focus_pass(False)  # without it `FOCUS_LOST` stays off for the whole run
        return Success(None)


class SyncStop(runtime.StopControl):
    """A stop control without a key hook, a SIGINT handler or a thread. The first `trigger` calls `on_stop` itself, on the
    caller's thread: virtual seconds would pass before a real worker thread woke up, and the simulator would count keys
    after the stop that no real run sends. Its time stamp is the simulated clock's, as every other of the run."""

    def __init__(self, clock: FarmClock, on_stop: Callable[[], None], *,
                 log: Callable[[str], None] = lambda text: None) -> None:
        super().__init__(on_stop, log=log)
        self._clock = clock

    def start(self, sigint: bool = True) -> Result[None, str]:
        return Success(None)

    def trigger(self, source: str = "hotkey") -> None:
        with self._lock:
            first, closed = not self._triggered, self._closed
            super().trigger(source)
            if first:
                self.trigger_ns = self._clock.now_ns()
        if first and not closed:  # after `close` nobody waits for a stop, as with the real one
            self._on_stop()
