"""Brings the game to the front and proves that it gets the keys, before the first key of a farm run (DES-B6b 2.2).

Windows is never asked which window is in front (H56). "In front" means: two pictures in a row show the game uncovered with
an active title bar, and then the character obeys the arrow keys. Until the proof is over only six keys may go out: Alt and
Tab while the game is looked for, the four arrows after those two pictures.

Everything runs on route-run. Every wait asks `stopped()` at least every 0.1 s, and it is asked again right before each
key; no reaction time is drawn, because `InputLayer` would send after that wait whatever happened meanwhile.
"""

import logging
from collections.abc import Callable
from typing import Literal, NoReturn

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.farm.safety import UNKNOWN_WINDOW_S, WatchRules, blind, unsure
from src.input.actions import MAX_TABS
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.route.ports import Clock, PositionSource, RealClock
from src.screen.types import HudState
from src.screen.watch import HudWatch

DEAF = ("The watch for a person at the PC did not hear the board's own keys while the game was in front, so it would not "
        "hear a person either.")

PASS_S = 20.0  # no further Alt+Tab begins after this time
SWITCH_PAUSE_S = 0.5  # Windows needs it to bring a window up; checked by M1
CHECK_S = 1.2  # [first value] at least 4 pictures at 0.2 s
LOOK_BACK_S = 1.0  # the first check may use pictures from just before it

PROOF_S = 20.0  # [first value] no further arrow begins after this time; the usual proof takes 3 to 8 s
STILL_S, STILL_BETWEEN_S = 1.0, 0.3  # before the first arrow, and between two
STILL_LIMIT_S = 5.0  # [first value]
STILL_PX = 1  # the dot jitters by this much
SURE_S = 5.0  # the longest wait for a picture without a doubt
TAP_MS = 240.0  # 3.2 px in the median; `InputLayer.tap` moves her 1.5 px, which cannot be told from the jitter
MOVED_PX = 2
TAP_LOOK_S = 0.5  # after an arrow: until the picture of the minimap shows where she went
MAX_TAPS = 6  # a wall, a knock-back or one short tap must not block the start
HEAR_S = 0.5  # [first value] a report is expected within 20 ms

_SLICE_S = 0.05  # of every wait, so that a stop is seen in time
_READ_S = 0.02  # between two looks for a new picture

_WAYS = {Key.RIGHT: (1, 0), Key.LEFT: (-1, 0), Key.DOWN: (0, 1), Key.UP: (0, -1)}  # minimap pixels, y goes down

_logger = logging.getLogger(__name__)


def _to_logger(text: str, error: bool) -> None:
    _logger.log(logging.ERROR if error else logging.INFO, text)


def _ns(seconds: float) -> int:
    return round(seconds * 1e9)


class _End(Exception):
    """`bring_to_front` ends here with this sentence. Raised, not returned, so that no step in between can overlook a stop
    and send one more key."""


class FocusKeeper:
    """`board_events` = how many key events of the board the watch for a person has heard (`HumanInputWatch`). `log` gets
    (text, error), with the board's own name for an error, which no sentence for the user carries (H151)."""

    def __init__(self, layer: InputLayer, hud: HudWatch, rules: WatchRules, positions: PositionSource,
                 stopped: Callable[[], bool], *, board_events: Callable[[], int], clock: Clock | None = None,
                 log: Callable[[str, bool], None] | None = None) -> None:
        self._layer = layer
        self._hud = hud
        self._rules = rules
        self._positions = positions
        self._stopped = stopped
        self._board_events = board_events
        self._clock: Clock = RealClock() if clock is None else clock
        self._log = _to_logger if log is None else log
        self._at: tuple[int, int] | None = None  # her newest place on the minimap

    def bring_to_front(self, mode: Literal["auto", "manual"]) -> Result[None, str]:
        """Once per run, on route-run. Success: the game has the keyboard. Failure: why the run must not start, as a
        sentence for the user, or "stopped". Only "auto" sends Alt+Tab."""
        try:
            began = self._clock.now_ns()
            if not self._checks(began - _ns(LOOK_BACK_S)):
                if mode == "manual":
                    raise _End("The game is not the active window. Click the game during the countdown.")
                self._look_for_the_game(began + _ns(PASS_S))
            self._rules.focus_pass(False)  # on every path: without it `FOCUS_LOST` stays off for the whole run
            self._prove()
        except _End as end:
            return Failure(str(end))
        return Success(None)

    # --- the way to the front

    def _look_for_the_game(self, until_ns: int) -> None:
        """Alt+Tab with 1, 2, 3, ... presses of Tab: each switch puts its window first in Windows' order of last use, so n
        presses reach the window that was n places behind the first one at the beginning, and none twice."""
        why = blind(self._hud.latest(), self._clock.now_ns(), overlay_age_s=UNKNOWN_WINDOW_S)
        if why is not None:
            raise _End(f"Helix did not look for the game, because {why}.")
        self._rules.focus_pass(True)  # a Failure leaves it so: a wrong window over the game must not become the cause
        tries = 0
        while tries < MAX_TABS and self._clock.now_ns() < until_ns:
            tries += 1
            self._end_if_stopped()
            switched = self._layer.switch_window(tries)
            if not is_successful(switched):
                # Nobody knows whether the switch took place, so the order that the count goes by is lost.
                self._refused("Alt+Tab", switched.failure(),
                              "The board did not confirm Alt+Tab, so nobody knows which window is in front.")
            self._wait_until(switched.unwrap().report.done_ns + _ns(SWITCH_PAUSE_S))
            if self._checks(self._clock.now_ns()):
                return
        raise _End(f"The game did not come to the front in {tries} tries.")

    def _checks(self, after_ns: int) -> bool:
        """Whether the pictures after `after_ns` show the game in front: two in a row must say the same. One whose title
        bar cannot be read says nothing and breaks the row."""
        until = self._clock.now_ns() + _ns(CHECK_S)
        last: bool | None = None
        while self._clock.now_ns() < until:
            self._end_if_stopped()
            state = self._hud.wait_newer(after_ns, _SLICE_S)
            if state is None:
                self._clock.sleep(_READ_S)  # a watch that has ended answers at once
                continue
            after_ns = state.t_ns
            says = _in_front(state)
            if says is not None and says == last:
                return says
            last = says
        return False

    # --- the proof

    def _prove(self) -> None:
        """Two arrows in a row, in opposite directions, move her the way they should; then the watch for a person must have
        heard them. A window that is not the game would get at most these arrows."""
        until = self._clock.now_ns() + _ns(PROOF_S)
        if not self._still(STILL_S):
            raise _End("The character did not stand still.")
        heard = self._board_events()  # from here on only the game has the keyboard: the Alt+Tabs went through other windows
        before = False
        for n in range(MAX_TAPS):
            if n > 0:
                self._still(STILL_BETWEEN_S)  # when she does not, the next arrow decides
            moved = self._obeys(Key.LEFT if n % 2 else Key.RIGHT, until)
            if (moved and before) or (n == 1 and not moved and not before and self._rope_obeys(until)):
                self._hears_the_board(heard)
                return
            before = moved
        raise _End("The game looks active, but the character does not obey the arrow keys.")

    def _rope_obeys(self, until_ns: int) -> bool:
        """She may hang on a rope, where Left and Right do nothing. Up walks into a portal, so it goes out only after Down
        has moved her, and then whatever the time is, because she shall not hang lower than before."""
        return self._obeys(Key.DOWN, until_ns) and self._obeys(Key.UP, None)

    def _obeys(self, key: Key, until_ns: int | None) -> bool:
        """Presses the arrow and says whether she went its way. Nothing is pressed while the picture leaves a doubt, the
        title bar included."""
        self._wait_until_sure()
        if until_ns is not None and self._clock.now_ns() >= until_ns:
            raise _End(f"The character did not obey the arrow keys within {PROOF_S:.0f} s.")
        self._read()
        start = self._at
        self._end_if_stopped()
        walked = self._layer.walk(key, TAP_MS)
        if not is_successful(walked):
            self._refused(f"{key.name} arrow", walked.failure(), "The board did not play an arrow key.")
        look_until = walked.unwrap().report.done_ns + _ns(TAP_LOOK_S)
        dx, dy = _WAYS[key]
        while True:
            self._end_if_stopped()
            at = self._read()
            if at is not None and start is not None and (at[0] - start[0]) * dx + (at[1] - start[1]) * dy >= MOVED_PX:
                return True
            if self._clock.now_ns() >= look_until:
                return False
            self._clock.sleep(_READ_S)

    def _hears_the_board(self, before: int) -> None:
        until = self._clock.now_ns() + _ns(HEAR_S)
        while self._board_events() <= before:
            if self._clock.now_ns() >= until:
                raise _End(DEAF)
            self._pause()

    # --- waits

    def _still(self, seconds: float) -> bool:
        """Whether she stays within `STILL_PX` for so long; False after `STILL_LIMIT_S`. Only places that were read count,
        so without a dot she never stands still."""
        until = self._clock.now_ns() + _ns(STILL_LIMIT_S)
        seen: set[tuple[int, int]] = set()
        since = 0
        while (now := self._clock.now_ns()) < until:
            at = self._read()
            if at is not None:
                if not seen or any(max(line) - min(line) > STILL_PX for line in zip(*seen, at, strict=True)):
                    seen, since = set(), now
                seen.add(at)
                if now - since >= _ns(seconds):
                    return True
            self._pause()
        return False

    def _wait_until_sure(self) -> None:
        """Until a picture taken after this call leaves no doubt. `latest` alone may be `STATE_MAX_AGE_S` old, and another
        window may have taken the keyboard since then."""
        asked = self._clock.now_ns()
        until = asked + _ns(SURE_S)
        while True:
            state, now = self._hud.latest(), self._clock.now_ns()
            why = unsure(state, now)
            if why is None and state is not None and state.t_ns > asked:
                return
            if now >= until:  # a picture from before the call is too old by now, so there is a reason
                raise _End(f"Helix pressed no arrow key, because {why}.")
            self._pause()

    def _pause(self) -> None:
        self._end_if_stopped()
        self._clock.sleep(_READ_S)

    def _wait_until(self, t_ns: int) -> None:
        while (left := t_ns - self._clock.now_ns()) > 0:
            self._end_if_stopped()
            self._clock.sleep(min(_SLICE_S, left / 1e9))

    def _end_if_stopped(self) -> None:
        if self._stopped():
            raise _End("stopped")

    def _read(self) -> tuple[int, int] | None:
        """Her place on a new picture of the minimap; None: no new one, or she is not found on it."""
        read = self._positions.read()
        if not is_successful(read):
            return None
        self._at = read.unwrap()
        return self._at

    def _refused(self, what: str, error: InputError, sentence: str) -> NoReturn:
        if error is InputError.ABORTED:
            self._end_if_stopped()  # the stop itself cut the keys: nothing is wrong with the board
        self._log(f"bringing the game to the front: {what} failed: {error}", True)
        raise _End(sentence)


def _in_front(state: HudState) -> bool | None:
    if not state.anchor_ok:
        return False
    return state.title_active
