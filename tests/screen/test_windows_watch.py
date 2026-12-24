"""The window finder inside `HudWatch` (B1b U2b): from the picture of a window to the end of the run, what the finder still
knows after something covered the game, and the starts and ends of a watch that cannot see windows."""
from __future__ import annotations

import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import cv2
import hud_pictures as hud
import numpy as np
import pytest
import window_pictures as wp

import src.screen.windows as windows
from src.farm.safety import SafetyMonitor, WatchRules, unsure
from src.route.runtime import SharedFrame
from src.screen.known_windows import load_windows
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import PictureWriter
from src.screen.types import ScreenFrame
from src.screen.watch import HudWatch
from src.screen.windows import OverlayFinder
from src.vision.minimap_follow import LostTracker

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap().for_class("kanna")
S = 1_000_000_000
STOOD = 8                                      # pictures before anything happens
AT = (443, 228)                                # the game's top left in the monitor
WINDOW, WINDOW_AT = wp.solid_window(400, 300, "light"), (480, 210)
BOX = (480, 210, 880, 510)


def frame(game, n, title="active-blue"):
    """Picture number `n`: the whole monitor with the game's title bar and the minimap's place."""
    screen = np.zeros((1080, 1920, 3), np.uint8)
    x, y = AT
    bar = cv2.imread(str(hud.DATA / f"title-{title}.png"), cv2.IMREAD_COLOR)
    assert bar is not None
    screen[y - 31:y, x:x + 1366], screen[y:y + 768, x:x + 1366] = bar, game
    return ScreenFrame(screen, n * wp.PERIOD_NS, (x + 12, y + 33, x + 202, y + 153))


class Farm:
    """The watch and the monitor, wired as `FarmExtras.attach` does it, the start checks passed. The clock stands at the
    newest picture."""

    def __init__(self, folder: Path, shared: object = None) -> None:
        self.now, self.stops = 0, []
        self.monitor = SafetyMonitor(SimpleNamespace(write=lambda record: None), folder)        # type: ignore[arg-type]
        self.monitor.use_clock(lambda: self.now)
        self.monitor.bind(self.stops.append)
        rules = WatchRules(self.monitor)
        self.watch = HudWatch(shared, LAYOUT, on_state=rules.on_state, beat=partial(self.monitor.beat, "hud-watch"),
                              on_error=partial(rules.on_watch_error, "hud-watch"))
        self.on_state = rules.on_state
        for name in ("hud-watch", "watch", "human-input"):
            self.monitor.beat(name)
        rules.focus_pass(active=False)
        assert self.monitor.arm() is None

    def sees(self, picture: ScreenFrame) -> str | None:
        """The answer to "may a key go out" with this picture."""
        state = self.watch.step(picture)
        self.now = picture.t_ns
        self.on_state(state)
        return unsure(state, self.now)


@pytest.mark.parametrize("window, at", [(WINDOW, WINDOW_AT), (wp.made_lie_detector("test"), wp.LIE_DETECTOR_AT["test"])],
                         ids=["unknown window", "Lie Detector"])
def test_window_over_the_game_holds_the_keys_and_ends_the_run(tmp_path, window, at):
    game, farm = hud.picture("wb-00000"), Farm(tmp_path)
    assert [farm.sees(frame(game, n)) for n in range(STOOD)] == [None] * STOOD
    shown = wp.paste(game, window, at)
    doubts, ended = [], None
    for n in range(7):
        doubts.append(farm.sees(frame(shown, STOOD + n)))
        ended = n if ended is None and farm.stops else ended
    assert (doubts[2], ended) == ("something Helix does not know lies over the game", 5)          # 0.4 s and 1.0 s
    assert farm.stops == ["unknown_window"]


def test_title_bar_that_turns_grey_holds_the_keys_at_once_and_ends_the_run(tmp_path):
    game, farm = hud.picture("wb-00000"), Farm(tmp_path)
    assert farm.sees(frame(game, 0)) is None
    assert farm.sees(frame(game, 1, "inactive")) == "the game is not the active window"
    for n in range(2, 5):
        farm.sees(frame(game, n, "inactive"))
    assert farm.stops == ["focus_lost"]


@pytest.mark.parametrize("over_title", [False, True], ids=["title bar free", "title bar covered"])
def test_program_that_lay_over_the_game_before_the_click_is_no_window(tmp_path, over_title):
    game, farm = hud.picture("wb-00000"), Farm(tmp_path)
    before = wp.paste(game, wp.solid_window(500, 350, "dark"), (480, 0 if over_title else 210))
    for n in range(STOOD):                                                # the countdown: no rule of a run is on yet
        picture = frame(before, n, "inactive")
        if over_title:
            picture.bgr[AT[1] - 31:AT[1], AT[0] + 480:AT[0] + 980] = 45
        assert farm.watch.step(picture).title_active is (None if over_title else False)
    assert [farm.sees(frame(game, STOOD + n)) for n in range(8)] == [None] * 8 and farm.stops == []
    shown = wp.paste(game, WINDOW, WINDOW_AT)                             # and one that comes afterwards is found
    for n in range(7):
        farm.sees(frame(shown, STOOD + 8 + n))
    assert farm.stops == ["unknown_window"]


def test_window_stays_listed_when_another_program_was_in_front_for_a_moment(tmp_path):
    game, farm = hud.picture("wb-00000"), Farm(tmp_path)
    for n in range(STOOD):
        farm.sees(frame(game, n))
    shown = wp.paste(game, WINDOW, WINDOW_AT)
    for n in range(7):
        farm.sees(frame(shown, STOOD + n, "inactive" if n == 2 else "active-blue"))
    assert farm.stops == ["unknown_window"]


def test_finder_that_breaks_in_a_run_ends_it(tmp_path, monkeypatch):
    shared = SharedFrame()
    shared.screen_period_s = 0.2
    farm, tracker = Farm(tmp_path, shared), LostTracker(shared)

    def broken(*_: object, **__: object) -> None:
        raise RuntimeError("no memory")
    monkeypatch.setattr(farm.watch.windows, "look", broken)
    assert farm.watch.start().unwrap() is None
    end = time.monotonic() + 10
    while not farm.stops and time.monotonic() < end:
        tracker.publish_screen(frame(hud.picture("wb-00000"), time.perf_counter_ns() // wp.PERIOD_NS))
        time.sleep(0.01)
    farm.watch.stop()
    assert farm.stops == ["watch_dead"]


def test_missing_title_picture_refuses_the_start(tmp_path, monkeypatch):
    monkeypatch.setattr(windows, "LIE_DETECTOR_TITLE", tmp_path / "gone.png")
    shared = SharedFrame()
    shared.screen_period_s = 0.2
    watch = HudWatch(shared, LAYOUT, on_state=lambda _: None, beat=lambda: None, on_error=lambda _: None)
    assert "gone.png" in watch.start().failure()
    assert watch.step(frame(hud.picture("wb-00000"), 0)).title_active is None                     # a reason of `unsure`


# --- the game was covered -----------------------------------------------------------------------------------------------

COVER = np.tile(wp.solid_window(683, 384, "light"), (2, 2, 1))
COVERED = 3                                    # pictures


def seen_after(finder, uncovered, *, origin=(0, 0)):
    """The overlays of every picture: the game, something over all of it, and then the pictures `uncovered`."""
    game = wp.made_game((400, 200))
    pictures = [(game, True)] * STOOD + [(COVER, False)] * COVERED + [(picture, True) for picture in uncovered]
    return [finder.look(wp.game_cut(picture, n * wp.PERIOD_NS, anchored=anchored,
                                    origin=(0, 0) if n < STOOD + COVERED else origin), anchored=anchored).overlays
            for n, (picture, anchored) in enumerate(pictures)]


@pytest.mark.parametrize("origin", [(0, 0), (-70, 40)], ids=["same place", "the game was moved"])
@pytest.mark.parametrize("opens", [0, 1])
def test_window_right_after_the_game_was_covered_is_found(opens, origin):
    """Without going back the first uncovered picture is a jump, and this window is never found."""
    game = wp.made_game((400, 200))
    seen = seen_after(OverlayFinder(), [game] * opens + [wp.paste(game, WINDOW, WINDOW_AT)] * 4, origin=origin)
    first = STOOD + COVERED + opens
    box = tuple(v + origin[n % 2] for n, v in enumerate(BOX))
    assert seen[first] == ()
    for overlays in seen[first + 1:]:
        assert len(overlays) == 1 and overlays[0].first_seen_ns == first * wp.PERIOD_NS
        assert all(abs(a - b) <= 32 for a, b in zip(overlays[0].box, box))


@pytest.mark.parametrize("origin", [(0, 0), (-70, 40)], ids=["same place", "the game was moved"])
def test_uncovered_game_is_no_window(origin):
    seen = seen_after(OverlayFinder(), [wp.made_game((400, 200))] * 8, origin=origin)
    assert seen[STOOD + COVERED:] == [()] * 8


def test_window_that_covers_the_minimap_itself_keeps_its_age():
    game, finder = wp.made_game((400, 200)), OverlayFinder()
    shown = wp.paste(game, WINDOW, WINDOW_AT)
    first = []
    for n in range(STOOD + 6):
        anchored = not STOOD <= n < STOOD + 3
        look = finder.look(wp.game_cut(game if n < STOOD else shown, n * wp.PERIOD_NS), anchored=anchored)
        first.append([over.first_seen_ns // wp.PERIOD_NS for over in look.overlays])
    assert first == [[]] * (STOOD + 1) + [[STOOD]] * 5


def test_reading_that_fails_while_the_game_is_visible_makes_no_window():
    """An animation of three looks, and only every third picture has the anchor. When the pictures between are dropped,
    the same look comes twice in a row and stands there like a window."""
    game, finder = wp.made_game((400, 200)), OverlayFinder()
    for n in range(STOOD + 20):
        moving = n - STOOD
        picture = game if moving < 0 else wp.paste(game, wp.noise(256, 192, moving % 3), (800, 256))
        look = finder.look(wp.game_cut(picture, n * wp.PERIOD_NS), anchored=moving < 0 or moving % 3 == 0)
        assert look.overlays == (), n


def test_play_lists_each_overlay_with_its_life(tmp_path, capsys):
    """A window that opens in picture 8 and is gone in picture 15, written down as a run does it."""
    game, watch = hud.picture("wb-00000"), HudWatch(None, LAYOUT, on_state=lambda _: None, beat=lambda: None,
                                                    on_error=print, windows=windows.NoWindows())
    writer = PictureWriter(tmp_path / "pictures", print)
    writer.open()
    for n in range(20):
        watch.step(frame(wp.paste(game, WINDOW, WINDOW_AT) if 8 <= n < 15 else game, n))
        cut = watch.cut()
        assert cut is not None
        writer.add(cut)
    writer.close()
    capsys.readouterr()

    assert windows.main(["play", str(tmp_path), "--class-key", "kanna"]) == 0
    out = capsys.readouterr().out
    assert "20 pictures, title bar active: True 20, False 0, None 0" in out
    [life] = [line for line in out.splitlines() if "first seen" in line]
    assert life.split()[2:4] == ["1.6", "listed"] and "listed      1.8 to      2.8" in life and "unknown" in life


def test_learn_command_adds_an_entry_and_needs_the_lie_detector_pictures(tmp_path, monkeypatch, capsys):
    """Three pictures of one window over another world each time."""
    game, window = hud.picture("wb-00000"), wp.noise(304, 208, 7)
    writer = PictureWriter(tmp_path / "pictures", print)
    writer.open()
    for n in range(3):
        behind = wp.paste(game, wp.noise(400, 300, 20 + n), (480, 240))
        watch = HudWatch(None, LAYOUT, on_state=lambda _: None, beat=lambda: None, on_error=print,
                         windows=windows.NoWindows())
        watch.step(frame(wp.paste(behind, window, (528, 288)), n))
        cut = watch.cut()
        assert cut is not None
        writer.add(cut)
    writer.close()
    monkeypatch.setattr(windows, "DEFAULT_WINDOWS", tmp_path / "windows.json")
    (tmp_path / "windows.json").write_text('{"windows": []}', encoding="utf-8")
    pictures = [str(tmp_path / f"{kind}.png") for kind in ("test", "warning")]
    monkeypatch.setattr(windows, "LIE_DETECTOR_PICTURES", pictures)
    line = ["learn", str(tmp_path), "--at", "0", "0.2", "0.4", "--box", "512", "272", "848", "512", "--name", "new"]

    assert windows.main(line) == 2
    assert "Lie Detector" in capsys.readouterr().err
    for path, kind in zip(pictures, ("test", "warning"), strict=True):
        cv2.imwrite(path, wp.made_lie_detector(kind))
    assert windows.main(line) == 0
    [entry] = load_windows(tmp_path / "windows.json").unwrap().entries
    assert entry.name == "new" and entry.mask[16:-16, 16:-16].mean() > 0.9 and entry.mask[:16].mean() < 0.3
    assert windows.main([*line[:3], "0", "0.02", "0.4", *line[6:]]) == 2                  # two times, one picture
    assert "2 pictures" in capsys.readouterr().err


def test_play_of_a_folder_without_pictures_says_so(tmp_path, capsys):
    assert windows.main(["play", str(tmp_path / "nothing")]) == 1
    assert "no pictures in" in capsys.readouterr().err
