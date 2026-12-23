"""The final look after a farm run and the end sound (`src/farm/run_end.py`, DES-B6a 2.7). A fake clock, a stand-in for
the HUD watch that plays a script, and no sound: `winsound.PlaySound` is replaced in every test that comes near it."""

import threading
import winsound
from collections.abc import Callable, Sequence
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any, cast

import cv2
import numpy as np
import pytest

from src.farm import run_end
from src.farm.run_end import FinalLook, judge_look, play_end_sound, take_final_look
from src.screen.types import HudState, Overlay
from src.screen.watch import HudWatch

S = 1_000_000_000
STEP = S // 5  # one picture every 0.2 s
START = 100 * S

GOOD = HudState(t_ns=0, minimap_seen=True, hud_seen=True, game_box=(0, 0, 1366, 768), title_active=False, hp=0.9, mp=0.8,
                exp=0.5, level=150, exp_points=None, dead=False, overlays=(), summons={})
NO_MINIMAP = replace(GOOD, minimap_seen=False)
NO_BARS = replace(GOOD, hud_seen=False)  # a window over the landmark beside the bars: the numbers can still be read
NOTHING = replace(GOOD, minimap_seen=False, hud_seen=False, hp=None, mp=None, dead=None)
WINDOW_ON_BAR = replace(GOOD, hp=None, dead=None, overlays=(Overlay((500, 700, 700, 760), 0, "known", "menu"),))
ALIVE_UNKNOWN = replace(GOOD, hp=0.0, dead=None)  # the number says 0, the bar does not
DEAD = replace(GOOD, hp=0.0, dead=True)

CLEAR = "clear"
ONE_BAD = "clear (one picture could not be read)"
IS_DEAD = "not clear: the character is dead"
OVER = "; something lay over the game"


def script(states: Sequence[HudState], start_ns: int = START) -> list[HudState]:
    """The states 0.2 s apart; the first one 0.2 s after `start_ns`."""
    return [replace(state, t_ns=start_ns + (i + 1) * STEP) for i, state in enumerate(states)]


def window(state: HudState, age_ns: int, kind: Any = "unknown") -> Callable[[int], HudState]:
    """`state` with a 300x200 window over the game that is `age_ns` old at the time the picture gets."""
    return lambda t_ns: replace(state, t_ns=t_ns, overlays=(Overlay((5, 6, 305, 206), t_ns - age_ns, kind, ""),))


# --- judge_look

@pytest.mark.parametrize("states, text", [
    ([GOOD] * 10, CLEAR),
    ([GOOD] * 4 + [NOTHING] + [GOOD] * 5, ONE_BAD),
    ([GOOD] * 7 + [ALIVE_UNKNOWN] + [GOOD] * 2, ONE_BAD),
    ([GOOD] * 8 + [NO_MINIMAP] + [GOOD], "not clear: covered: the minimap"),
    ([GOOD] * 5 + [NO_MINIMAP, GOOD, NO_MINIMAP, GOOD, GOOD], "not clear: covered: the minimap"),
    ([GOOD] * 8 + [NO_BARS] * 2, "not clear: covered: the HP and MP bars"),
    ([GOOD] * 8 + [WINDOW_ON_BAR] * 2, "not clear: covered: the HP and MP bars"),
    ([GOOD] * 8 + [NOTHING] * 2, "not clear: covered: the whole display"),
    ([GOOD] * 8 + [ALIVE_UNKNOWN] * 2, "not clear: cannot tell whether the character is alive"),
    ([GOOD] * 6 + [ALIVE_UNKNOWN] * 2 + [NO_MINIMAP] * 2, "not clear: covered: the minimap"),
    ([GOOD] * 4 + [DEAD] + [GOOD] * 5, IS_DEAD),
    ([NO_MINIMAP] + [DEAD] * 9, IS_DEAD + OVER),
    ([replace(DEAD, hp=None)] * 10, IS_DEAD + OVER),
], ids=["good", "one bad in the middle", "two good after the bad one", "one good after the bad one", "two bad", "no bars",
        "a known window on the HP bar", "no display", "alive unknown", "covered goes before alive unknown", "dead once",
        "covered, then dead", "dead with a window on the HP bar"])
def test_judge_look(states: list[HudState], text: str):
    assert judge_look(script(states), START, START + 2 * S) == (text.startswith("clear"), text)


@pytest.mark.parametrize("last, text", [
    (window(GOOD, 4 * S // 10), "not clear: window 300x200 at (5, 6)"),
    (window(GOOD, 4 * S // 10 - 1), CLEAR),
    (window(GOOD, 5 * S, "known"), CLEAR),
    (window(DEAD, 5 * S), IS_DEAD + OVER),
    (window(DEAD, 0), IS_DEAD),
    (window(DEAD, 5 * S, "death"), IS_DEAD),
], ids=["0.4 s old", "younger", "a known one", "she died behind it", "a flash while dead", "the death window"])
def test_judge_look_at_a_window_in_the_last_picture(last: Callable[[int], HudState], text: str):
    states = [*script([GOOD] * 9), last(START + 2 * S)]
    assert judge_look(states, START, START + 2 * S) == (text.startswith("clear"), text)


def test_a_window_that_went_away_is_clear():
    """A skill effect, or a notice that closed by itself: only the last picture counts for windows."""
    states = [*script([GOOD] * 5), window(GOOD, S)(START + 6 * STEP), replace(GOOD, t_ns=START + 2 * S)]
    assert judge_look(states, START, START + 2 * S) == (True, CLEAR)


def test_judge_look_needs_pictures_until_the_end():
    assert judge_look([], START, START + 2 * S) == (False, "not clear: no fresh picture")
    assert judge_look([replace(GOOD, t_ns=START)], START, START + 2 * S) == (False, "not clear: no fresh picture")
    until = script([GOOD] * 5)  # the last one at 1.0 s
    assert judge_look(until, START, START + 2 * S) == (True, CLEAR)
    assert judge_look(until, START, START + 2 * S + 1) == (False, "not clear: the pictures stopped")
    covered = script([GOOD, NO_MINIMAP, GOOD])
    assert judge_look(covered, START, START + 2 * S) == (False, "not clear: the pictures stopped" + OVER)


def test_look_open_leaves_out_pictures_from_before_the_look():
    """The budget hands over a recording's older states too. Counted, one of them would end the look at 2 s, and the one
    misread picture at its end would block where the live look goes on and excuses it."""
    last_one_bad = script([GOOD] * 9 + [NOTHING])
    for older in (NOTHING, DEAD):
        assert run_end.look_open([replace(older, t_ns=START - S), *last_one_bad], START, START + 2 * S)


# --- take_final_look

class Hud:
    """Plays `states`, 0.2 s apart on its own clock, which `wait_newer` and the sleeps of `run_end` move. When they are
    used up it waits out the time like a watch without new pictures; `stopped`: it answers at once."""

    def __init__(self, states: Sequence[HudState] = (), *, stopped: bool = False,
                 picture: np.ndarray | None = None) -> None:
        self.now, self.states, self.stopped, self.shown = START, script(states), stopped, picture
        self.calls = 0

    def sleep(self, seconds: float) -> None:
        self.now += round(seconds * S)

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        self.calls += 1
        if self.stopped:
            return None
        ends = self.now + round(timeout_s * S)
        state = next((state for state in self.states if state.t_ns > after_ns), None)
        if state is None or state.t_ns > ends:
            self.now = ends
            return None
        self.now = max(self.now, state.t_ns)
        return state

    def picture(self) -> np.ndarray | None:
        return self.shown


@pytest.fixture
def look(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., tuple[FinalLook, float]]:
    """Takes the look with a stand-in; returns it and how many seconds it took."""
    def take(hud: Hud, folder: Path = tmp_path) -> tuple[FinalLook, float]:
        monkeypatch.setattr(run_end, "time", SimpleNamespace(sleep=hud.sleep))
        taken = take_final_look(cast(HudWatch, hud), folder, now_ns=lambda: hud.now)
        return taken, (hud.now - START) / S
    return take


@pytest.mark.parametrize("states, seconds, pictures, text", [
    ([GOOD] * 20, 2.0, 10, CLEAR),
    ([GOOD] * 9 + [NOTHING] + [GOOD] * 10, 2.4, 12, ONE_BAD),
    ([GOOD] * 8 + [NOTHING] + [GOOD] * 10, 2.2, 11, ONE_BAD),
    ([GOOD] * 9 + [NOTHING] * 10, 2.2, 11, "not clear: covered: the whole display"),
    ([GOOD] * 8 + [NOTHING], 3.0, 9, "not clear: the pictures stopped" + OVER),
    ([GOOD] * 9 + [NOTHING, GOOD], 3.0, 11, "not clear: covered: the whole display"),
    ([GOOD] * 8 + [DEAD, NO_MINIMAP] + [GOOD] * 10, 2.0, 10, IS_DEAD + OVER),
], ids=["good", "last one bad", "last but one bad", "two bad", "bad, then nothing", "bad, then one good", "dead"])
def test_the_look_is_longer_only_while_one_bad_picture_is_open(look, states: list[HudState], seconds: float,
                                                              pictures: int, text: str):
    taken, took = look(Hud(states))
    assert (taken.text, taken.clear, taken.pictures) == (text, text.startswith("clear"), pictures)
    assert took == pytest.approx(seconds, abs=1e-6)


def test_a_stopped_watch_does_not_burn_a_core(look):
    hud = Hud(stopped=True)
    taken, took = look(hud)
    assert taken == FinalLook(False, 0, "not clear: no fresh picture", None)
    assert took == pytest.approx(2.0, abs=1e-6)
    assert hud.calls < 100


def test_a_look_that_breaks_off_is_not_clear(look, monkeypatch: pytest.MonkeyPatch):
    """Raised, the error would leave the note at "running", without why the run ended."""
    hud = Hud([NO_MINIMAP])
    answer = hud.wait_newer

    def break_off(after_ns: int, timeout_s: float) -> HudState | None:
        if hud.calls == 1:
            raise RuntimeError("no memory")
        return answer(after_ns, timeout_s)

    monkeypatch.setattr(hud, "wait_newer", break_off)
    assert look(hud)[0] == FinalLook(False, 1, "not clear: the look broke off: RuntimeError: no memory" + OVER, None)


def test_a_picture_from_before_the_look_is_not_fresh(look):
    hud = Hud()
    hud.states = [replace(GOOD, t_ns=START - 1)]
    assert look(hud)[0] == FinalLook(False, 0, "not clear: no fresh picture", None)


def test_the_last_picture_is_saved(look, tmp_path: Path):
    folder = tmp_path / "Läufe 메이플"  # cv2.imwrite writes nothing under such a name and says True
    folder.mkdir()
    shown = np.random.default_rng(1).integers(0, 256, (40, 60, 3), dtype=np.uint8)
    taken, _ = look(Hud([GOOD] * 10, picture=shown), folder)
    assert taken.clear and taken.picture == folder / "end.png"
    saved = cv2.imdecode(np.frombuffer(taken.picture.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    assert saved is not None and np.array_equal(saved, shown)


def test_the_look_counts_without_a_saved_picture(look, tmp_path: Path):
    """The game was never found, and the disk refuses."""
    assert look(Hud([GOOD] * 10))[0] == FinalLook(True, 10, CLEAR, None)
    shown = np.zeros((4, 4, 3), np.uint8)
    assert look(Hud([GOOD] * 10, picture=shown), tmp_path / "gone")[0] == FinalLook(True, 10, CLEAR, None)


# --- the sound

@pytest.mark.filterwarnings("error::pytest.PytestUnhandledThreadExceptionWarning")
def test_the_end_sound(monkeypatch: pytest.MonkeyPatch):
    """On a PC without a sound device it raises; the end of the run then prints no error."""
    played: list[tuple[str, int]] = []

    def no_sound(name: str, flags: int) -> None:
        played.append((name, flags))
        raise RuntimeError("Failed to play sound")

    monkeypatch.setattr(winsound, "PlaySound", no_sound)
    play_end_sound()
    assert played == [("SystemHand", winsound.SND_ALIAS)]


def test_a_sound_that_hangs_does_not_hold_the_end(monkeypatch: pytest.MonkeyPatch):
    assert run_end.SOUND_S == 3.0
    monkeypatch.setattr(run_end, "SOUND_S", 0.05)
    free, over = threading.Event(), threading.Event()

    def hang(_name: str, _flags: int) -> None:
        free.wait(10)
        over.set()

    monkeypatch.setattr(winsound, "PlaySound", hang)
    play_end_sound()
    returned_first = not over.is_set()
    free.set()
    assert returned_first and over.wait(5)
