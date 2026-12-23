"""No key unless the game is the window that gets the keys (`src/farm/focus.py`, DES-B6b unit 2).

`FakeDesk` is the PC as the keeper meets it: windows in the order of their last use, the game's pictures, her dot, the
board. It stands on one made-up clock, so nothing waits. The keys go through the real `InputLayer`, and the desk reads the
steps the board would play."""

import random
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.farm.farm_log import FarmLog
from src.farm.focus import FocusKeeper
from src.farm.records import FarmRecord
from src.farm.safety import SafetyMonitor, WatchName, WatchRules
from src.input.input_layer import InputLayer
from src.input.link import InputError, SendReport
from src.input.protocol import Done, Key, Step
from src.input.timing import TimingModel
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.title import read_title
from src.screen.types import HudState

S = 1_000_000_000
PICTURE_NS = S // 5  # of the whole screen
FRAME_NS = S // 30  # of the minimap
ARROWS = {Key.LEFT: (-1, 0), Key.RIGHT: (1, 0), Key.UP: (0, -1), Key.DOWN: (0, 1)}
STOPPED = Failure("stopped")
NOT_FOUND = Failure("The game did not come to the front in 7 tries.")
NOT_OBEYED = Failure("The game looks active, but the character does not obey the arrow keys.")
DEAF = Failure("The watch for a person at the PC did not hear the board's own keys while the game was in front, so it "
               "would not hear a person either.")
TITLES = Path(__file__).parents[1] / "screen" / "data"


class Press(NamedTuple):
    key: Key
    t_ns: int
    window: str  # that had the keyboard


class FakeDesk:
    """Every call from outside but `play` counts as one in `calls`; `stop_at_call` makes the run stop at that one."""

    def __init__(self, *windows: str, over: tuple[str, ...] = ()) -> None:
        self.order = list(windows or ("game",))  # the first one has the keyboard
        self.over = set(over)  # windows that hide the game while they have it
        self.now = self.began = 100 * S
        self.x, self.y = 100.0, 50.0
        self.px_s = 20.0  # the shortest tap of 240 ms (120 ms) is 2.4 px
        self.wall = 1000.0  # she comes no further to the right
        self.on_rope = False
        self.drift_px_s = 0.0
        self.jitter = False
        self.knocks: dict[int, tuple[float, float]] = {}  # number of the arrow -> what hits her while it is down
        self.short: set[int] = set()  # arrows too short to move her
        self.dot_seen = True
        self.fields: Callable[[int], dict[str, Any]] = lambda _t_ns: {}  # what a picture shows otherwise
        self.doubt_s = 0.0  # so long the HP bar cannot be read, at the beginning and after each arrow
        self.events: list[tuple[int, Callable[[], None]]] = []
        self.watched: Callable[[HudState], None] = lambda _state: None
        self.lag_s = 0.0  # of the board, before the first key
        self.refuses: dict[int, InputError] = {}  # number of the play -> its error
        self.hears: Callable[[Key], bool] = lambda _key: True
        self.heard_later_s = 0.0

        self.plays: list[tuple[int, int]] = []  # when each began, and at which call
        self.presses: list[Press] = []
        self.visited: list[str] = []
        self.passes: list[tuple[bool, int]] = []  # focus_pass, and how many keys had gone out by then
        self.log: list[tuple[str, bool]] = []
        self.calls = 0
        self.stop_at_call: int | None = None
        self.stop_ns: int | None = None
        self.told_to_stop = False
        self._held = Key(0)
        self._heard = 0
        self._arrows = 0
        self._doubt_until = 0
        self._frame_ns = self._reads = 0
        self._state: HudState | None = None
        self._picture_ns = self.now

    def keeper(self, rules: Any = None) -> FocusKeeper:
        self._doubt_until = self.now + round(self.doubt_s * S)
        self._advance(S // 2)
        self.began = self.now
        layer = InputLayer(self, TimingModel(np.random.default_rng(1)))
        parts: Any = self
        return FocusKeeper(layer, parts, rules or parts, self, self.stopped, board_events=self.board_events, clock=self,
                           log=lambda text, error: self.log.append((text, error)))

    def stop(self, _reason: str = "") -> None:
        if self.stop_ns is None:
            self.stop_ns = self.now

    def steal(self, window: str) -> None:
        """Another window takes the keyboard by itself."""
        self.order.insert(0, window)

    def arrows(self) -> list[Key]:
        return [press.key for press in self.presses if press.key in ARROWS]

    # --- the world

    def _advance(self, by_ns: int) -> None:
        until = self.now + by_ns
        assert until < self.began + 200 * S, "it never ends"
        while True:
            t = min([until, self._picture_ns, *(at for at, _ in self.events)])
            self._move((t - self.now) / S)
            self.now = max(self.now, t)
            due = [event for at, event in self.events if at <= self.now]
            self.events = [(at, event) for at, event in self.events if at > self.now]
            for event in due:
                event()
            if self._picture_ns <= self.now:
                self._picture_ns += PICTURE_NS
                self._state = self._picture()
                self.watched(self._state)
            if self.now >= until:
                return

    def _move(self, seconds: float) -> None:
        self.x += self.drift_px_s * seconds
        if self.order[0] != "game" or self._arrows - 1 in self.short:
            return
        for key, (dx, dy) in ARROWS.items():
            if key in self._held and self.on_rope == (dy != 0):
                self.x = min(self.wall, self.x + dx * self.px_s * seconds)
                self.y += dy * self.px_s * seconds

    def _picture(self) -> HudState:
        seen = self.order[0] not in self.over
        fields: dict[str, Any] = {
            "minimap_seen": seen, "hud_seen": seen, "title_active": self.order[0] == "game" if seen else None,
            "hp": 0.9 if self.now >= self._doubt_until else None, "dead": False, **self.fields(self.now)}
        return HudState(t_ns=self.now, game_box=(0, 0, 1366, 768), mp=None, exp=0.5, level=200, exp_points=1000,
                        overlays=(), summons={}, **fields)

    # --- the board

    def play(self, steps: Any) -> Result[SendReport, InputError]:
        self.plays.append((self.now, self.calls))
        error = self.refuses.get(len(self.plays) - 1)
        if error is not None:
            return Failure(error)
        self._advance(round(self.lag_s * S))
        tabs = 0
        step: Step
        for step in steps:
            self._advance(step.delta_100us * 100_000)
            pressed, lifted = step.mask & ~self._held, self._held & ~step.mask
            self._held = step.mask
            if self.hears(pressed | lifted):
                self.events.append((self.now + round(self.heard_later_s * S), self._hear))
            if pressed:
                self.presses.append(Press(pressed, self.now, self.order[0]))
            if pressed in ARROWS:
                dx, dy = self.knocks.get(self._arrows, (0.0, 0.0))
                self.x, self.y = self.x + dx, self.y + dy
                self._arrows += 1
            elif lifted in ARROWS:
                self._doubt_until = self.now + round(self.doubt_s * S)
            tabs += pressed == Key.TAB
            if lifted == Key.ALT:
                self.order.insert(0, self.order.pop(tabs % len(self.order)))
                self.visited.append(self.order[0])
        self._advance(1_000_000)
        return Success(SendReport(0, 0, 0, None, self.now, None, Done(0, 0, None, 0, 0, ())))

    def release_all(self) -> Any:
        return Failure(InputError.LINK_LOST)

    def _hear(self) -> None:
        self._heard += 1

    # --- what the keeper asks

    def _call(self) -> None:
        self.calls += 1
        assert self.calls < 100_000, "it never ends"
        if self.calls == self.stop_at_call:
            self.stop()

    def stopped(self) -> bool:
        self._call()
        self.told_to_stop = self.stop_ns is not None
        return self.told_to_stop

    def board_events(self) -> int:
        self._call()
        return self._heard

    def now_ns(self) -> int:
        self._call()
        return self.now

    def sleep(self, seconds: float) -> None:
        self._call()
        self._advance(max(1, round(seconds * S)))

    def latest(self) -> HudState | None:
        self._call()
        return self._state

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        self._call()
        until = self.now + round(timeout_s * S)
        while self._state is None or self._state.t_ns <= after_ns:
            if self.now >= until:
                return None
            self._advance(min(until, max(self._picture_ns, self.now + 1)) - self.now)
        return self._state

    def read(self) -> Result[tuple[int, int], str]:
        self._call()
        if self.now - self._frame_ns < FRAME_NS:
            return Failure("stale")
        self._frame_ns = self.now
        if not self.dot_seen or self.order[0] in self.over:
            return Failure("no dot")
        self._reads += 1
        return Success((round(self.x) + (self.jitter and self._reads % 2), round(self.y)))

    def focus_pass(self, active: bool) -> None:
        self._call()
        self.passes.append((active, len(self.presses)))


def without_hp(_t_ns: int) -> dict[str, Any]:
    return {"hp": None}


# --- the way to the front


@pytest.mark.parametrize("mode", ["auto", "manual"])
def test_a_game_in_front_gets_only_the_arrows_of_the_proof(mode):
    desk = FakeDesk("game", "editor")
    assert desk.keeper().bring_to_front(mode) == Success(None)
    assert [press.key for press in desk.presses] == [Key.RIGHT, Key.LEFT]
    assert desk.passes == [(False, 0)]  # without this call the rule for a lost window stays off for the whole run


@pytest.mark.parametrize("k", range(2, 9))
def test_the_game_is_the_kth_window(k):
    windows = [f"w{n}" for n in range(1, k)] + ["game", "last"]
    desk = FakeDesk(*windows, over=("w2", "w3"))
    assert desk.keeper().bring_to_front("auto") == Success(None)
    assert desk.visited == windows[1:k]  # each window once, in the order of its last use
    assert [press.window for press in desk.presses if press.key in ARROWS] == ["game", "game"]
    assert desk.passes == [(True, 0), (False, len(desk.presses) - 2)]


def test_a_game_that_is_too_far_back_gets_no_arrow():
    desk = FakeDesk(*(f"w{n}" for n in range(1, 9)), "game")
    assert desk.keeper().bring_to_front("auto") == NOT_FOUND
    assert desk.arrows() == []
    assert desk.passes == [(True, 0)]  # the rules go on resting: a wrong window over the game must not become the cause


def test_manual_mode_sends_no_key_to_another_window():
    desk = FakeDesk("editor", "game")
    assert desk.keeper().bring_to_front("manual") == Failure(
        "The game is not the active window. Click the game during the countdown.")
    assert (desk.presses, desk.passes) == ([], [])


@pytest.mark.parametrize(("fields", "why"), [
    ({"minimap_seen": False, "title_active": True}, "the minimap or the HP and MP bars are covered"),
    ({"dead": True}, "Helix cannot see whether the character is alive")])
def test_no_alt_tab_when_the_game_is_covered_or_she_is_dead(fields, why):
    desk = FakeDesk("editor", "game")
    desk.fields = lambda _t_ns: fields
    assert desk.keeper().bring_to_front("auto") == Failure(f"Helix did not look for the game, because {why}.")
    assert (desk.presses, desk.passes) == ([], [])


@pytest.mark.parametrize("titles", [(None,), (True, None), (True, False)])
def test_a_title_bar_that_is_not_read_as_active_twice_in_a_row_never_passes(titles):
    desk = FakeDesk()
    desk.fields = lambda t_ns: {"title_active": titles[t_ns // PICTURE_NS % len(titles)]}
    assert desk.keeper().bring_to_front("auto") == NOT_FOUND
    assert desk.arrows() == []


def test_a_real_active_title_bar_lets_the_arrows_out():
    """The keeper asks for the plain `True`: a reader that says "active" in another way would refuse every start."""
    picture = cv2.imread(str(TITLES / "title-active-night-jpeg.png"), cv2.IMREAD_COLOR)
    assert picture is not None
    active = read_title(picture, load_layout(DEFAULT_LAYOUT).unwrap())
    desk = FakeDesk()
    desk.fields = lambda _t_ns: {"title_active": active}
    desk.keeper().bring_to_front("manual")
    assert [press.key for press in desk.presses] == [Key.RIGHT, Key.LEFT]


@pytest.mark.parametrize("error", InputError)
def test_a_switch_the_board_did_not_confirm_ends_the_pass(error):
    desk = FakeDesk("editor", "browser", "game")
    desk.refuses = {1: error}
    assert desk.keeper().bring_to_front("auto") == Failure(
        "The board did not confirm Alt+Tab, so nobody knows which window is in front.")
    assert len(desk.plays) == 2
    assert [error.value in text and is_error for text, is_error in desk.log] == [True]


def test_no_try_begins_after_20_s():
    desk = FakeDesk(*(f"w{n}" for n in range(1, 9)))
    desk.lag_s = 5.0
    result = desk.keeper().bring_to_front("auto")
    began_s = [(t_ns - desk.began) / S for t_ns, _ in desk.plays]
    assert result == Failure(f"The game did not come to the front in {len(began_s)} tries.")
    assert 2 < len(began_s) < 7 and began_s[-1] < 20


# --- the proof


@pytest.mark.parametrize(("world", "keys"), [
    pytest.param({"wall": 100.0}, "RLR", id="wall on her right"),
    pytest.param({"short": {1}}, "RLRL", id="one tap too short"),
    pytest.param({"on_rope": True}, "RLDU", id="on a rope"),
    pytest.param({"short": {0, 1}}, "RLDRL", id="the rope test fails and is not the end")])
def test_she_obeys(world, keys):
    desk = FakeDesk()
    vars(desk).update(world)
    assert desk.keeper().bring_to_front("auto") == Success(None)
    assert "".join((key.name or "")[0] for key in desk.arrows()) == keys


@pytest.mark.parametrize(("knocks", "keys"), [
    pytest.param({}, "RLDRLRL", id="nothing moves her: no Up, which would walk into a portal"),
    pytest.param({0: (5, 0)}, "RLRLRL", id="one knock-back the way of the key"),
    pytest.param({0: (-5, 0), 1: (5, 0)}, "RLDRLRL", id="two knock-backs against the keys"),
    pytest.param({2: (0, 5)}, "RLDURLRL", id="she falls during the rope test")])
def test_keys_that_reach_another_window_prove_nothing(knocks, keys):
    desk = FakeDesk()
    desk.px_s, desk.jitter, desk.knocks = 0.0, True, knocks
    assert desk.keeper().bring_to_front("auto") == NOT_OBEYED
    assert "".join((key.name or "")[0] for key in desk.arrows()) == keys


@pytest.mark.parametrize("world", [{"drift_px_s": 5.0}, {"dot_seen": False}])
def test_no_arrow_while_she_moves_by_herself_or_is_not_seen(world):
    desk = FakeDesk()
    vars(desk).update(world)
    assert desk.keeper().bring_to_front("auto") == Failure("The character did not stand still.")
    assert desk.presses == []


def test_no_arrow_while_the_picture_leaves_a_doubt():
    desk = FakeDesk()
    desk.fields = without_hp
    assert desk.keeper().bring_to_front("auto") == Failure(
        "Helix pressed no arrow key, because the HP bar cannot be read.")
    assert desk.presses == []


def test_no_second_arrow_once_another_window_is_active():
    desk = FakeDesk()
    keeper = desk.keeper()
    desk.short = {0}
    desk.events = [(desk.now + round(1.6 * S), lambda: desk.steal("chat"))]  # the first arrow goes out at 1.0 to 1.2 s
    assert keeper.bring_to_front("auto") == Failure(
        "Helix pressed no arrow key, because the game is not the active window.")
    assert desk.arrows() == [Key.RIGHT]


def test_no_arrow_on_a_picture_from_before_another_window_took_the_keyboard():
    desk = FakeDesk()
    keeper = desk.keeper()

    def steal_while_no_picture_comes() -> None:
        desk.steal("chat")
        desk._picture_ns += S

    desk.events = [(desk.now + round(0.9 * S), steal_while_no_picture_comes)]
    assert keeper.bring_to_front("auto") == Failure(
        "Helix pressed no arrow key, because the game is not the active window.")
    assert desk.presses == []


@pytest.mark.parametrize("error", InputError)
def test_an_arrow_the_board_did_not_play_ends_the_proof(error):
    desk = FakeDesk()
    desk.refuses = {1: error}
    assert desk.keeper().bring_to_front("auto") == Failure("The board did not play an arrow key.")
    assert len(desk.plays) == 2
    assert [error.value in text and is_error for text, is_error in desk.log] == [True]


def test_the_proof_ends_after_20_s():
    desk = FakeDesk()
    desk.px_s, desk.doubt_s, desk.lag_s = 0.0, 4.0, 1.0
    assert desk.keeper().bring_to_front("auto") == Failure("The character did not obey the arrow keys within 20 s.")
    assert 15 < (desk.plays[-1][0] - desk.began) / S < 20.5  # its 20 s begin after at most 0.4 s


def test_up_follows_a_down_that_moved_her_after_the_20_s_too():
    desk = FakeDesk()
    desk.on_rope, desk.doubt_s, desk.lag_s = True, 4.8, 2.0
    assert desk.keeper().bring_to_front("auto") == Success(None)
    assert desk.arrows() == [Key.RIGHT, Key.LEFT, Key.DOWN, Key.UP]
    assert (desk.plays[-1][0] - desk.began) / S > 20.5


@pytest.mark.parametrize(("hears", "later_s", "result"), [
    pytest.param(lambda _key: False, 0.0, DEAF, id="nothing"),
    pytest.param(lambda key: key in (Key.ALT, Key.TAB), 0.0, DEAF, id="only Alt+Tab, before the game was in front"),
    pytest.param(lambda key: key in ARROWS, 1.3, Success(None), id="late, but in time")])
def test_a_watch_that_does_not_hear_the_board_ends_the_start(hears, later_s, result):
    desk = FakeDesk("editor", "game")
    desk.hears, desk.heard_later_s = hears, later_s
    assert desk.keeper().bring_to_front("auto") == result
    assert desk.arrows() == [Key.RIGHT, Key.LEFT]


# --- the stop


def rope_desk() -> FakeDesk:
    desk = FakeDesk("editor", "browser", "game")
    desk.on_rope = True
    return desk


def test_no_key_after_a_stop_at_any_point():
    whole = rope_desk()
    assert whole.keeper().bring_to_front("auto") == Success(None)
    assert len(whole.plays) == 6
    before_a_key = {call - n for _, call in whole.plays for n in range(10)}
    for k in sorted(before_a_key | set(range(1, whole.calls, 41))):
        desk = rope_desk()
        desk.stop_at_call = k
        result = desk.keeper().bring_to_front("auto")
        assert desk.stop_ns is not None
        assert all(call < k for _, call in desk.plays), k
        assert result == STOPPED if desk.told_to_stop else is_successful(result), k
        assert desk.now - desk.stop_ns <= S // 10, k


def test_random_desks_never_get_a_key_they_must_not():
    ends: set[str] = set()
    for seed in range(300):
        rng = random.Random(seed)
        names = [f"w{n}" for n in range(rng.randrange(9))]
        names.insert(rng.randrange(len(names) + 1), "game")
        desk = FakeDesk(*names, over=tuple(name for name in names if name != "game" and rng.random() < 0.3))
        desk.px_s, desk.on_rope = rng.choice([20.0, 20.0, 0.0]), rng.random() < 0.2
        desk.doubt_s = rng.choice([0.0, 0.0, 0.0, 3.0])
        keeper = desk.keeper()
        stolen_ns: list[int] = []
        if rng.random() < 0.5:
            stolen_ns.append(desk.now + round(rng.uniform(0, 8) * S))
            desk.events.append((stolen_ns[0], lambda desk=desk: desk.steal("chat")))
        if rng.random() < 0.5:
            desk.events.append((desk.now + round(rng.uniform(0, 8) * S), desk.stop))
        if rng.random() < 0.2:
            desk.refuses = {rng.randrange(6): rng.choice(list(InputError))}
        result = keeper.bring_to_front(rng.choice(["auto", "auto", "manual"]))
        ends.add("" if is_successful(result) else result.failure())

        for press in desk.presses:
            assert press.key in (Key.ALT, Key.TAB, *ARROWS), seed
            if press.key in ARROWS and press.window != "game":  # it lost the keyboard after the last picture
                assert stolen_ns and 0 <= press.t_ns - stolen_ns[0] <= PICTURE_NS + S // 100, seed
        if desk.stop_ns is not None:
            assert all(t_ns <= desk.stop_ns for t_ns, _ in desk.plays), seed
        if desk.told_to_stop:
            assert result == STOPPED, seed
    assert len(ends) > 6, ends  # the desks reach the different ends


# --- with the real rules


class Log(FarmLog):
    def __init__(self) -> None:
        pass

    def write(self, record: FarmRecord) -> Result[None, str]:
        return Success(None)


def guarded(desk: FakeDesk, state_dir: Path) -> tuple[SafetyMonitor, FocusKeeper]:
    monitor = SafetyMonitor(Log(), state_dir)
    monitor.use_clock(lambda: desk.now)
    monitor.bind(desk.stop)
    rules = WatchRules(monitor)
    watches: tuple[WatchName, ...] = ("hud-watch", "watch", "human-input")

    def watched(state: HudState) -> None:
        rules.on_state(state)
        for watch in watches:
            monitor.beat(watch)

    desk.watched = watched
    keeper = desk.keeper(rules)
    assert monitor.arm() is None
    return monitor, keeper


def test_wrong_windows_during_alt_tab_do_not_end_the_start(tmp_path):
    desk = FakeDesk("editor", "browser", "player", "game", over=("browser", "player"))
    monitor, keeper = guarded(desk, tmp_path)
    assert keeper.bring_to_front("auto") == Success(None)
    assert monitor.first() is None


def test_a_window_that_takes_the_keyboard_in_the_proof_ends_the_start(tmp_path):
    desk = FakeDesk("editor", "game")
    desk.px_s = 0.0
    monitor, keeper = guarded(desk, tmp_path)
    desk.events.append((desk.now + 5 * S, lambda: desk.steal("chat")))
    assert keeper.bring_to_front("auto") == STOPPED
    first = monitor.first()
    assert first is not None and first.reason == "focus_lost"
