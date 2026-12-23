"""`HudWatch` (B1a U3): the anchor, the state of one picture, the guard against windows over the bars, and the thread.

The pictures are the ones of `hud_pictures.py` pasted into a black monitor. The capture's stand-in is the real holder of
a run from the command line (`runtime.SharedFrame`), written by the real `LostTracker.publish_screen`. A test that waits
does so for an event, for at most `PATIENCE_S`; none asserts that something is fast.
"""
from __future__ import annotations

import threading
import time
import weakref
from collections import deque
from typing import Any

import cv2
import hud_pictures as hud
import numpy as np
import pytest
from returns.pipeline import is_successful

import src.screen.watch as watch_module
from src.route.runtime import SharedFrame
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.types import Overlay, ScreenFrame
from src.screen.watch import HudWatch
from src.screen.windows import GameCut, NoWindows, WindowLook
from src.vision.minimap_follow import LostTracker

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
S = 1_000_000_000
PERIOD_NS = 200_000_000
AT = (443, 228)                               # the game's top left in the monitor
SMALL, FULL = 33, 73                          # rows from there to the minimap's top, by its style
UNCOVERED = "wb-00000"                        # HP 2078/2243, MP 7973/8073, EXP 98,602[82.35%], level 51
HP_PLACE = (589, 709, 786, 732)               # game px, the numbers of the spec
PATIENCE_S = 10.0                             # what must come at once is given three times this, and has to take less than it
RECORDINGS = ("data/runes/capture/wild_boar_land_2026-12-14", "data/recordings/ff2_2026-10-21")


def monitor(game, at=AT, size=(1920, 1080)):
    screen = np.zeros((size[1], size[0], 3), np.uint8)
    x, y = at
    part = screen[y:y + game.shape[0], x:x + game.shape[1]]
    part[:] = game[:part.shape[0], :part.shape[1]]
    return screen


def frame(game, n=0, *, at=AT, dy: int | None = SMALL, size=(1920, 1080)):
    """Picture number `n`; `dy=None`: the minimap was not found in it."""
    game = hud.picture(game) if isinstance(game, str) else game
    box = None if dy is None else (at[0] + 12, at[1] + dy, at[0] + 202, at[1] + dy + 120)
    return ScreenFrame(monitor(game, at, size), n * PERIOD_NS, box)


def over(box, kind: Any = "unknown", at=AT, first_seen_ns=0):
    """An overlay at `box`, given in game px."""
    return Overlay((box[0] + at[0], box[1] + at[1], box[2] + at[0], box[3] + at[1]), first_seen_ns, kind, "")


class ScriptedFinder:
    """A `WindowFinder` that says what the test gave it, one look per picture, then nothing."""

    def __init__(self, *looks: WindowLook) -> None:
        self.looks = deque(looks)
        self.cuts: list[Any] = []
        self.anchored: list[bool] = []
        self.expected: list[Any] = []

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        self.cuts.append(cut)
        self.anchored.append(anchored)
        return self.looks.popleft() if self.looks else WindowLook((), True, False)

    def expect(self, kind, box, until_ns) -> None:
        self.expected.append((kind, box, until_ns))


def sees(*overlays: Overlay, death=False) -> WindowLook:
    return WindowLook(overlays, True, death)


class Reader:
    """The three callbacks, and what they were given."""

    def __init__(self) -> None:
        self.states: list[Any] = []
        self.errors: list[str] = []
        self.threads: set[str] = set()
        self.beats = 0

    def on_state(self, state) -> None:
        self.threads.add(threading.current_thread().name)
        self.states.append(state)

    def beat(self) -> None:
        self.threads.add(threading.current_thread().name)
        self.beats += 1

    def on_error(self, text) -> None:
        self.threads.add(threading.current_thread().name)
        self.errors.append(text)


def new_watch(shared: Any = None, windows: Any = None, reader: Any = None, **callbacks: Any) -> Any:
    reader = reader or Reader()
    calls = {"on_state": reader.on_state, "beat": reader.beat, "on_error": reader.on_error, **callbacks}
    return HudWatch(shared or SharedFrame(), LAYOUT, windows=windows, **calls)


def until(condition) -> None:
    end = time.monotonic() + PATIENCE_S
    while not condition():
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.001)


def waiting(watch, after_ns) -> tuple[threading.Thread, list]:
    """A thread that waits long for a state after `after_ns`, and the list it puts the answer in."""
    got = []
    waiter = threading.Thread(target=lambda: got.append(watch.wait_newer(after_ns, 3 * PATIENCE_S)), daemon=True)
    waiter.start()
    until(lambda: watch._new._waiters or got)
    return waiter, got


def answers_none_at_once(watch) -> bool:
    began = time.monotonic()
    return watch.wait_newer(-1, 3 * PATIENCE_S) is None and time.monotonic() - began < PATIENCE_S


@pytest.fixture
def live():
    """Makes watches that run on a thread, and ends them after the test. Gives (watch, reader, publish)."""
    watches = []

    def make(windows=None, **callbacks):
        shared: Any = SharedFrame()
        reader = Reader()
        shared.screen_period_s = 0.2
        tracker = LostTracker(shared)
        watch = new_watch(shared, windows, reader, **callbacks)
        watches.append(watch)

        def publish(picture):
            def stored():                     # the capture drops a picture while a reader holds the lock
                tracker.publish_screen(picture)
                return shared.screen is picture
            until(stored)
        assert is_successful(watch.start())
        return watch, reader, publish

    yield make
    for watch in watches:
        watch.stop()
        assert not watch._thread.is_alive()


# --- the anchor (2.3) -------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("dy", [SMALL, FULL])
def test_both_minimap_styles_anchor(dy):
    watch = new_watch()
    state = watch.step(frame(UNCOVERED, dy=dy))
    assert state.game_box == (443, 228, 443 + 1366, 228 + 768)
    assert (state.minimap_seen, state.hud_seen, state.anchor_ok) == (True, True, True)
    assert (state.hp, state.mp, state.exp) == (hud.share("2078/2243"), hud.share("7973/8073"), pytest.approx(0.8235))
    assert (state.exp_points, state.dead, state.overlays, state.summons) == (98602, False, (), {})
    assert (state.t_ns, state.level) == (0, None)                          # a level needs two pictures
    assert watch.step(frame(UNCOVERED, 1, dy=dy)).level == 51


def test_minimap_changes_its_style_and_the_game_stays():
    watch = new_watch()
    states = [watch.step(frame(UNCOVERED, n, dy=dy)) for n, dy in enumerate([FULL, FULL, SMALL, FULL])]
    assert [(s.anchor_ok, s.game_box[:2]) for s in states] == [(True, AT)] * 4


@pytest.mark.parametrize("dy", [0, 50, 140])
def test_unknown_style_found_by_scan(dy, monkeypatch):
    watch = new_watch()
    assert watch.step(frame(UNCOVERED, dy=dy)).game_box == (*AT, AT[0] + 1366, AT[1] + 768)
    monkeypatch.setattr(watch_module, "SCAN_ROWS", -1)                     # found once, it is tried first
    moved = watch.step(frame(UNCOVERED, 1, dy=dy, at=(300, 200)))
    assert (moved.anchor_ok, moved.game_box[:2]) == (True, (300, 200))


def test_scan_reaches_140_rows_and_needs_a_better_landmark():
    assert new_watch().step(frame(UNCOVERED, dy=141)).game_box is None
    game = hud.picture(UNCOVERED)
    x1, y1, x2, y2 = LAYOUT.landmark_box
    game[y1:y2, x1:x1 + 10] = 0                                            # a score between 0.90 and 0.98
    assert LAYOUT.landmark_min <= LAYOUT.landmark_score(game) < watch_module.SCAN_MIN
    assert new_watch().step(frame(game, dy=50)).game_box is None
    assert new_watch().step(frame(game, dy=SMALL)).game_box is not None


def test_scan_once_per_second_of_picture_time():
    """Behind a covered landmark every picture would ask for one."""
    watch = new_watch()
    scores = []
    score = watch._score
    watch._score = lambda bgr, origin: scores.append(origin) or score(bgr, origin)
    counts = []
    for n in range(7):
        scores.clear()
        watch.step(frame(np.zeros((768, 1366, 3), np.uint8), n))
        counts.append(len(scores) > 100)
    assert counts == [True, False, False, False, False, True, False]


def test_nothing_is_guessed_before_the_game_was_found():
    finder = ScriptedFinder()
    watch = new_watch(windows=finder)
    for n, dy in enumerate([SMALL, None]):
        state = watch.step(frame("wb-00327", n, dy=dy))                    # a minimap, no HUD
        assert (state.minimap_seen, state.hud_seen, state.game_box) == (dy is not None, False, None)
        assert (state.hp, state.mp, state.exp, state.level, state.exp_points, state.dead) == (None,) * 6
    assert (watch.cut(), watch.picture()) == (None, None)
    assert (finder.cuts, finder.anchored) == ([None, None], [False, False])


def test_window_moved_new_origin_same_picture():
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(frame(UNCOVERED, 1, at=(100, 60)))
    assert (state.anchor_ok, state.game_box) == (True, (100, 60, 1466, 828))
    assert state.hp == hud.share("2078/2243")


def test_covered_minimap_keeps_origin():
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(frame(UNCOVERED, 1, dy=None))
    assert (state.minimap_seen, state.hud_seen, state.anchor_ok) == (False, True, False)
    assert (state.game_box[:2], state.hp) == (AT, hud.share("2078/2243"))
    assert (watch.cut().minimap_box, watch.cut().anchored) == (None, False)


def test_game_gone_keeps_the_last_place():
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(frame(np.full((768, 1366, 3), 90, np.uint8), 1, dy=None))
    assert (state.minimap_seen, state.hud_seen, state.game_box[:2]) == (False, False, AT)
    assert (state.hp, state.mp, state.exp, state.dead) == (None,) * 4


@pytest.mark.parametrize("name", ["wb-00255", "wb-00327"])                 # both bars covered from x 660 on; no HUD
def test_covered_hp_bar_makes_hud_unseen(name):
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(frame(name, 1))
    assert (state.minimap_seen, state.hud_seen, state.anchor_ok, state.hp) == (True, False, False, None)
    assert state.game_box[:2] == AT


def test_what_anchored_needs():
    """The minimap, the landmark and the HP: the state says so, and `look` is told the same."""
    no_landmark = hud.picture(UNCOVERED)
    x1, y1, x2, y2 = LAYOUT.landmark_box
    no_landmark[y1:y2, x1:x2] = 0
    finder = ScriptedFinder()
    watch = new_watch(windows=finder)
    states = [watch.step(frame(game, n, dy=dy)) for n, (game, dy) in enumerate([
        (UNCOVERED, SMALL), (UNCOVERED, None), (no_landmark, SMALL), ("wb-00255", SMALL), (UNCOVERED, SMALL)])]
    assert [(s.minimap_seen, s.hud_seen, s.hp is not None) for s in states] == [
        (True, True, True), (False, True, True), (True, False, True), (True, False, False), (True, True, True)]
    assert [s.anchor_ok for s in states] == [True, False, False, False, True]
    assert finder.anchored == [cut.anchored for cut in finder.cuts] == [s.anchor_ok for s in states]


@pytest.mark.parametrize("at", [(-30, 228), (443, 400), (700, 228)])
def test_half_off_screen_is_not_anchored(at):
    screen = np.zeros((1080, 1920, 3), np.uint8)
    game, (x, y) = hud.picture(UNCOVERED), at
    part = game[:1080 - y, max(0, -x):1920 - x]
    screen[y:y + part.shape[0], max(0, x):max(0, x) + part.shape[1]] = part
    box = (x + 32, y + SMALL, x + 202, y + SMALL + 120) if x < 0 else (x + 12, y + SMALL, x + 202, y + SMALL + 120)
    state = new_watch().step(ScreenFrame(screen, 0, box))
    assert (state.minimap_seen, state.hud_seen, state.game_box) == (True, False, None)


def test_monitor_became_smaller_than_the_games_old_place():
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(ScreenFrame(np.zeros((720, 1280, 3), np.uint8), S, None))
    assert (state.game_box, state.hud_seen, state.hp, watch.cut()) == (None, False, None, None)
    assert watch.step(frame(UNCOVERED, 9)).anchor_ok


# --- the state of one picture -------------------------------------------------------------------------------------------

def test_no_windows_never_lets_a_key_out():
    look = NoWindows().look(None, anchored=True)
    assert look == WindowLook((), None, False)
    assert NoWindows().expect("rune_panel", (0, 0, 1, 1), 5) is None
    watch = new_watch()
    assert isinstance(watch.windows, NoWindows)
    assert watch.step(frame(UNCOVERED)).title_active is None               # a reason of `unsure`


def test_what_the_finder_says_is_in_the_state():
    overlays = (over((10, 20, 300, 400)), over((700, 100, 900, 300), "known"))
    state = new_watch(windows=ScriptedFinder(WindowLook(overlays, False, False))).step(frame(UNCOVERED))
    assert (state.overlays, state.title_active, state.dead, state.hp) == (overlays, False, False,
                                                                         hud.share("2078/2243"))


@pytest.mark.parametrize("y, title_rows", [(228, 31), (31, 31), (30, 30), (0, 0)])
def test_cut_is_a_copy_with_the_title_bar(y, title_rows):
    finder, at = ScriptedFinder(), (443, y)
    watch = new_watch(windows=finder)
    picture = frame(UNCOVERED, 3, at=at)
    picture.bgr[max(0, y - 40):y, :] = 7                                   # the rows above the game
    watch.step(picture)
    cut = watch.cut()
    assert (cut.t_ns, cut.origin, cut.game_y, cut.anchored) == (3 * PERIOD_NS, (443, y - title_rows), title_rows, True)
    assert cut.minimap_box == (12, SMALL + title_rows, 202, SMALL + title_rows + 120)
    assert np.array_equal(cut.bgr, picture.bgr[y - title_rows:y + 768, 443:443 + 1366])
    assert not np.shares_memory(cut.bgr, picture.bgr)
    assert cut.bgr.base is None                                            # nothing keeps the whole monitor alive
    assert finder.cuts[0].bgr is cut.bgr
    copy = watch.picture()
    assert np.array_equal(copy, cut.bgr) and not np.shares_memory(copy, cut.bgr)


def test_minimap_outside_the_cut_is_not_in_it():
    """The game moved and its HUD is covered at the new place: the last origin stays, the minimap is somewhere else."""
    watch = new_watch()
    watch.step(frame(UNCOVERED))
    state = watch.step(frame("wb-00327", 1, at=(100, 60)))
    assert (state.minimap_seen, state.anchor_ok, watch.cut().minimap_box) == (True, False, None)


# --- a window over the bars ---------------------------------------------------------------------------------------------

def dying(current=0, maximum=2268):
    """The HUD of a death: 0 of 2268 and an empty bar."""
    game = hud.picture(UNCOVERED)
    hud.blank_box(game, LAYOUT.hp.number_box, 700)
    hud.write_text(game, LAYOUT.hp.number_box, f"{current}/{maximum}", LAYOUT.fonts["hpmp"])
    hud.set_bar(game, LAYOUT.hp.bar_rows, *LAYOUT.hp.bar_x, current / maximum)
    return game


def test_window_over_the_hp_bar_is_never_death():
    """"0/2268" is also what is left of 900/2268 under a window over the bar's left part. The finder lists a window from
    its second picture on, and `DIED` needs two states."""
    watch = new_watch(windows=ScriptedFinder(sees(), sees(over((300, 600, 700, 760)))))
    first, second = watch.step(frame(dying())), watch.step(frame(dying(), 1))
    assert (first.hp, first.dead) == (0.0, True)
    assert (second.hp, second.dead) == (None, None)


def test_death_window_is_death_whatever_lies_over_the_bar():
    for overlays in [(over(HP_PLACE, "death"),), (over(HP_PLACE),), ()]:
        state = new_watch(windows=ScriptedFinder(sees(*overlays, death=True))).step(frame(UNCOVERED))
        assert state.dead is True


def test_death_window_over_the_bar_hides_nothing():
    state = new_watch(windows=ScriptedFinder(sees(over(HP_PLACE, "death")))).step(frame(dying()))
    assert (state.hp, state.dead) == (0.0, True)


@pytest.mark.parametrize("kind", ["unknown", "known", "rune_panel"])
@pytest.mark.parametrize("pixel, hidden", [
    ((650, 720), {"hp", "dead"}), ((650, 740), {"mp"}), ((650, 762), {"exp", "exp_points"}), ((40, 740), {"level"}),
    ((650, 690), set()), ((300, 740), set())])
def test_window_over_a_bar_makes_it_unknown(pixel, hidden, kind):
    x, y = pixel
    window = over((x, y, x + 1, y + 1), kind)
    for at, unknown in ((AT, hidden), ((200, 100), set())):                # the game elsewhere: the window is beside it
        watch = new_watch(windows=ScriptedFinder(sees(), sees(window)))
        state = [watch.step(frame(UNCOVERED, n, at=at)) for n in range(2)][1]
        fields = ("hp", "dead", "mp", "exp", "exp_points", "level")
        assert {name for name in fields if getattr(state, name) is None} == unknown


@pytest.mark.parametrize("box, covers", [
    ((500, 600, 589, 800), False), ((500, 600, 590, 800), True), ((786, 600, 900, 800), False),
    ((785, 600, 900, 800), True), ((500, 600, 900, 709), False), ((500, 600, 900, 710), True),
    ((500, 732, 900, 800), False), ((500, 731, 900, 800), True)])
def test_place_of_the_hp_bar(box, covers):
    state = new_watch(windows=ScriptedFinder(sees(over(box)))).step(frame(UNCOVERED))
    assert (state.hp is None) is covers


def test_effects_over_the_hp_bars_place_do_not_cover_the_game():
    """Skill effects one after the other, each listed for a moment, whose boxes reach the bar while the number reads: the
    HP is not told, but the game is not covered. Else `UNKNOWN_WINDOW` would add them up to its 1.0 s."""
    finder = ScriptedFinder(*(sees(over(HP_PLACE, first_seen_ns=(n - 1) * PERIOD_NS)) for n in range(1, 8)))
    watch = new_watch(windows=finder)
    for n in range(1, 8):
        state = watch.step(frame(UNCOVERED, n))
        assert (state.hud_seen, state.anchor_ok, watch.cut().anchored) == (True, True, True)
        assert (state.hp, state.dead) == (None, None)
    assert finder.anchored == [True] * 7


def test_window_that_hides_the_hp_number_makes_the_hud_unseen():
    watch = new_watch(windows=ScriptedFinder(sees(over((660, 600, 1000, 760)))))
    state = watch.step(frame("wb-00255"))
    assert (state.minimap_seen, state.hud_seen, state.anchor_ok, watch.cut().anchored) == (True, False, False, False)


def test_half_a_level_would_read_as_another_one():
    """Why the level has a place too: with its second digit hidden, 51 reads as 5."""
    game = hud.picture(UNCOVERED)
    game[700:768, 38:300] = 0
    window = over((38, 700, 300, 768))
    unguarded, guarded = new_watch(), new_watch(windows=ScriptedFinder(sees(), sees(window)))
    states = [[watch.step(frame(game, n)) for n in range(2)][1] for watch in (unguarded, guarded)]
    assert [s.level for s in states] == [5, None]


# --- waiting, expecting, the thread --------------------------------------------------------------------------------------

def test_wait_newer_in_time(live):
    watch, _, publish = live()
    assert watch.latest() is None
    publish(frame(UNCOVERED, 1))
    first = watch.wait_newer(0, PATIENCE_S)
    assert (first.t_ns, watch.latest()) == (PERIOD_NS, first)
    waiter, got = waiting(watch, first.t_ns)
    publish(frame(UNCOVERED, 2))
    waiter.join(PATIENCE_S)
    assert [s.t_ns for s in got] == [2 * PERIOD_NS]


@pytest.mark.parametrize("timeout_s", [0.05, 0.0, -1.0])
def test_wait_newer_time_out(timeout_s):
    watch = new_watch()
    watch.step(frame(UNCOVERED, 1))
    began = time.monotonic()
    assert watch.wait_newer(PERIOD_NS, timeout_s) is None                  # not the state of that very stamp
    assert time.monotonic() - began >= timeout_s
    assert watch.wait_newer(PERIOD_NS - 1, timeout_s).t_ns == PERIOD_NS    # one that is there needs no time


def test_wait_newer_stop():
    watch = new_watch()
    watch.step(frame(UNCOVERED, 1))
    waiter, got = waiting(watch, PERIOD_NS)
    watch.stop()
    waiter.join(PATIENCE_S)
    assert got == [None]
    assert answers_none_at_once(watch)                                     # although a state is there
    assert watch.latest().t_ns == PERIOD_NS


def test_wait_newer_failure(live):
    def broken(state):
        raise RuntimeError("no")

    watch, reader, publish = live(on_state=broken)
    waiter, got = waiting(watch, PERIOD_NS)
    publish(frame(UNCOVERED, 1))
    waiter.join(PATIENCE_S)
    assert got == [None]
    until(lambda: reader.errors)
    assert answers_none_at_once(watch)


def test_beat_without_pictures(live, monkeypatch):
    assert watch_module.PICTURE_WAIT_S <= 0.5
    monkeypatch.setattr(watch_module, "PICTURE_WAIT_S", 0.01)
    watch, reader, publish = live()
    until(lambda: reader.beats >= 3)
    assert (reader.states, watch.latest()) == ([], None)
    publish(None)                                                          # switched off: a wake-up without a picture
    beats = reader.beats
    until(lambda: reader.beats >= beats + 3)
    publish(frame(UNCOVERED, 1))
    until(lambda: reader.states)
    beats = reader.beats
    until(lambda: reader.beats >= beats + 3)                               # the same picture again is not a new one
    assert (len(reader.states), reader.errors, reader.threads) == (1, [], {"hud-watch"})


@pytest.mark.parametrize("name, text", [
    ("on_state", "ZeroDivisionError: on_state"), ("beat", "ZeroDivisionError: beat"), ("look", "ValueError: look")])
def test_exception_in_callback_reports_once_and_ends(live, capsys, name, text):
    def broken(*_, **__):
        raise ValueError(name) if name == "look" else ZeroDivisionError(name)

    finder = ScriptedFinder()
    if name == "look":
        finder.look = broken
    watch, reader, publish = live(finder, **({} if name == "look" else {name: broken}))
    publish(frame(UNCOVERED, 1))
    watch._thread.join(PATIENCE_S)
    assert not watch._thread.is_alive()
    assert reader.errors == [text]
    assert text in capsys.readouterr().err                                 # the traceback
    if name == "on_state":
        assert watch.latest().t_ns == PERIOD_NS                            # it stays, and gets old
    publish(frame(UNCOVERED, 2))
    assert reader.errors == [text]


def test_on_error_that_raises_is_printed_and_dropped(live, capsys, monkeypatch):
    died = []
    monkeypatch.setattr(threading, "excepthook", died.append)

    def broken(*_):
        raise RuntimeError("again")

    watch, _, publish = live(on_state=broken, on_error=broken)
    publish(frame(UNCOVERED, 1))
    watch._thread.join(PATIENCE_S)
    assert (watch._thread.is_alive(), died) == (False, [])
    assert capsys.readouterr().err.count("RuntimeError: again") >= 2
    assert answers_none_at_once(watch)


def test_failure_is_reported_when_the_console_is_broken(live, monkeypatch):
    class Broken:
        def write(self, *_):
            raise OSError("the console is gone")

        def flush(self):
            pass

    def broken(state):
        raise ValueError("no")

    monkeypatch.setattr(threading, "excepthook", lambda _: None)
    watch, reader, publish = live(on_state=broken)
    monkeypatch.setattr("sys.stderr", Broken())
    publish(frame(UNCOVERED, 1))
    watch._thread.join(PATIENCE_S)
    assert reader.errors == ["ValueError: no"]
    assert answers_none_at_once(watch)


def test_stop_twice_and_from_callback(live):
    stopped = []

    def stop(state):
        watch.stop()
        stopped.append(state.t_ns)

    watch, reader, publish = live(on_state=stop)
    publish(frame(UNCOVERED, 1))
    watch._thread.join(PATIENCE_S)
    assert (watch._thread.is_alive(), stopped, reader.errors) == (False, [PERIOD_NS], [])
    watch.stop()
    watch.stop()


def test_picture_that_comes_with_the_stop_is_left():
    shared, reader = SharedFrame(), Reader()
    watch = new_watch(shared, reader=reader)
    LostTracker(shared).publish_screen(frame(UNCOVERED, 1))
    watch.stop()
    assert watch._turn(None) is None
    assert (reader.states, reader.beats, watch.latest()) == ([], 0, None)


def test_stop_does_not_wait_for_a_picture(live, monkeypatch):
    monkeypatch.setattr(watch_module, "PICTURE_WAIT_S", 1000.0)
    watch, _, _ = live()
    until(lambda: watch._shared.screen_new._waiters)
    monkeypatch.setattr(watch_module, "JOIN_S", PATIENCE_S)
    watch.stop()
    assert not watch._thread.is_alive()


def test_stop_waits_at_most_a_second_for_a_long_callback(live, monkeypatch):
    assert watch_module.JOIN_S == 1.0
    monkeypatch.setattr(watch_module, "JOIN_S", 0.02)
    begun, go_on = threading.Event(), threading.Event()

    def long(state):
        begun.set()
        go_on.wait(PATIENCE_S)

    watch, reader, publish = live(on_state=long)
    publish(frame(UNCOVERED, 1))
    assert begun.wait(PATIENCE_S)
    watch.stop()
    assert watch._thread.is_alive()
    go_on.set()
    watch._thread.join(PATIENCE_S)


def test_start_refused_when_period_is_off():
    shared: Any = SharedFrame()
    watch = new_watch(shared)
    assert watch.start().failure() == "the whole-monitor picture is switched off"
    shared.screen_period_s = 0.2                                           # a refused start may be tried again
    assert is_successful(watch.start())
    assert watch.start().failure() == "the HUD watch can be started only once"
    watch.stop()
    assert (watch._thread.name, watch._thread.daemon) == ("hud-watch", True)
    assert watch.start().failure() == "the HUD watch can be started only once"


def test_start_refused_without_the_holders_fields_or_after_stop():
    watch = new_watch(object())
    assert watch.start().failure() == "the screen capture hands over no whole-monitor picture"
    watch.stop()                                                           # never started: nothing to wake or join
    shared: Any = SharedFrame()
    shared.screen_period_s = 0.2
    watch = new_watch(shared)
    watch.stop()
    assert watch.start().failure() == "the HUD watch can be started only once"
    assert watch._thread is None


def test_expect_reaches_finder_and_queue_in_cut_px():
    finder = ScriptedFinder()
    watch = new_watch(windows=finder)
    watch.step(frame(UNCOVERED))
    before = time.perf_counter_ns()
    watch.expect("rune_panel", (843, 428, 1043, 528), 5 * S)
    watch.step(frame(UNCOVERED, 1, at=(100, 60)))
    watch.expect("rune_panel", (843, 428, 1043, 528), 6 * S)
    after = time.perf_counter_ns()
    assert finder.expected == [("rune_panel", (843, 428, 1043, 528), 5 * S), ("rune_panel", (843, 428, 1043, 528), 6 * S)]
    first, second = watch.take_expects()
    assert (first.kind, first.box, first.until_ns) == ("rune_panel", (400, 231, 600, 331), 5 * S)
    assert (second.kind, second.box, second.until_ns) == ("rune_panel", (743, 399, 943, 499), 6 * S)
    assert before <= first.t_ns <= second.t_ns <= after
    assert watch.take_expects() == []


def test_expect_without_a_cut_is_not_queued():
    finder = ScriptedFinder()
    watch = new_watch(windows=finder)
    watch.expect("rune_panel", (1, 2, 3, 4), S)
    assert (finder.expected, watch.take_expects()) == ([("rune_panel", (1, 2, 3, 4), S)], [])


def test_no_picture_is_kept_while_the_next_one_is_waited_for(live):
    """One is 6 MB: the capture's third one at once."""
    _, reader, publish = live()
    picture = frame(UNCOVERED, 1)
    alive = weakref.ref(picture.bgr)
    publish(picture)
    until(lambda: reader.states)
    del picture
    publish(None)
    until(lambda: alive() is None)


def test_live_and_step_give_equal_states(live):
    """Also played back from cuts, as the recorder's pictures are: the same but for the place on the monitor."""
    names = ["wb-00000", "wb-00001", "wb-00255", "wb-00002", "wb-00327", "wb-00003", "wb-00408", "wb-00413", "wb-00430"]
    frames = [frame(name, n + 1, dy=None if n == 3 else FULL if n < 5 else SMALL, at=AT if n < 6 else (100, 60))
              for n, name in enumerate(names)]
    watch, reader, publish = live()
    cuts = []
    for picture in frames:
        publish(picture)
        until(lambda: len(reader.states) == len(cuts) + 1)
        cuts.append(watch.cut())
    stepped = new_watch()
    assert [stepped.step(picture) for picture in frames] == reader.states
    assert len({(s.hp, s.exp_points, s.level) for s in reader.states}) >= 7
    replayed = new_watch()
    for cut, state in zip(cuts, reader.states):
        again = replayed.step(ScreenFrame(cut.bgr, cut.t_ns, cut.minimap_box))
        assert again.game_box == (0, cut.game_y, 1366, cut.game_y + 768)
        for name in ("t_ns", "minimap_seen", "hud_seen", "hp", "mp", "exp", "level", "exp_points", "dead"):
            assert getattr(again, name) == getattr(state, name), (name, state.t_ns)


# --- the two recordings (local, slow) -------------------------------------------------------------------------------------

# Pictures with a minimap whose HUD is covered, each looked at by hand.
NOT_USABLE = {
    "00255",                                  # an item's description over the bars from x 660 on
    "00325", "00326", "00327",                # a screenshot tool dims the monitor
}


class Replay:
    """A camera for the capture's own loop: each picture of a folder until the loop has handed it over whole."""

    class Over(BaseException):
        pass

    def __init__(self, folder, shared, on_screen) -> None:
        self.files, self.shared, self.on_screen = iter(sorted(folder.glob("*.png"))), shared, on_screen
        self.now, self.ns, self.name, self.picture = 0.0, 0, "", None

    def clock(self) -> float:
        return self.now

    def grab_stamped(self, region):
        screen = self.shared.screen
        if self.picture is not None and screen is not None and screen.t_ns == self.ns:
            self.on_screen(self.name, screen)
            self.picture = None
        while self.picture is None:
            file = next(self.files, None)
            if file is None:
                raise Replay.Over
            self.name, self.picture = file.stem, cv2.imread(str(file), cv2.IMREAD_COLOR)     # None: a cut-off file
            self.now, self.ns = self.now + 0.001, self.ns + S
        if region is None:
            return self.picture, self.ns
        x1, y1, x2, y2 = region
        return self.picture[y1:y2, x1:x2], self.ns


@pytest.mark.slow
@pytest.mark.parametrize("recording", RECORDINGS)
def test_every_usable_picture_of_a_recording_is_anchored(recording, monkeypatch):
    """The capture's own loop finds the minimap in the pictures, `HudWatch` reads what the loop hands over."""
    folder = hud.local(recording)
    if folder is None:
        pytest.skip(f"{recording} is not on this PC")
    pytest.importorskip("bettercam", exc_type=ImportError)
    from src.vision import vision

    shared: Any = SharedFrame()
    watch, states = new_watch(), {}
    shared.screen_period_s = 0.0005
    camera = Replay(folder, shared, lambda name, screen: states.update({name: watch.step(screen)}))
    monkeypatch.setattr(vision, "_monotonic", camera.clock)
    monkeypatch.setattr(vision._ScreenPictures, "between_corners", lambda *_: None)      # it would need newer pictures
    with pytest.raises(Replay.Over):
        vision.capture_and_process_minimap(shared, camera=camera)
    seen = [name for name, state in states.items() if state.minimap_seen]
    assert len(seen) > 250
    assert {name for name in seen if not states[name].anchor_ok} - NOT_USABLE == set()
