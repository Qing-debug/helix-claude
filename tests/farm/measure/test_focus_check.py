"""The proofs that allow a start with nobody at the PC (DES-B6b 2.7). No board, no raw input, no question to Windows."""

import gc
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from collections.abc import Callable
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Literal, cast

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success

from src.farm.human_input import Device, RawEvent, RawSource
from src.farm import focus
from src.farm.measure import focus_check
from src.farm.measure.focus_check import (
    CASES, COVER, GAME, PERSON_WINDOW, WINDOWS, Case, Desk, GamePicture, Parts, Pass, Seen, Stretch, _stretch, judge_pass,
    judge_titles, judge_try, main)
from src.farm.start import write_proof
from src.input import link_repair
from src.input.harness import probe, soak
from src.input.link import InputError, SendReport
from src.input.protocol import Done, Key
from src.route.runtime import StopControl
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import PictureWriter
from src.screen.types import ScreenFrame
from src.screen.windows import GameCut
from test_human_input import BOARD, USB_KEYBOARD, USB_MOUSE, Script

GOOD = "trials\nlink_loss_hold probe: PASS\nslowest up after LINK_LOST: 8123 ms\n"
KEY = RawEvent("input", 1, "keyboard")
MOUSE = RawEvent("input", 0, "mouse")


def proof(state: Path, name: str) -> dict:
    path = state / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


REPO = Path(focus_check.__file__).parents[3]
SCREEN_DATA = REPO / "tests" / "screen" / "data"


def picture_of(path: Path) -> np.ndarray:
    picture = cv2.imread(str(path), cv2.IMREAD_COLOR)
    assert picture is not None, path
    return picture


@pytest.fixture(scope="module")
def recording(tmp_path_factory) -> Path:
    """One picture: a real title bar and HUD, everything else black, and the minimap of Fossil Foundry 2 with her dot."""
    layout = load_layout(DEFAULT_LAYOUT).unwrap()
    minimap = picture_of(REPO / "tests" / "fixtures" / "ff2_minimap.png")
    height, width = minimap.shape[:2]
    dot, mask = (picture_of(REPO / "assets" / "chr" / name) for name in ("chr.png", "chr_mask.png"))
    np.copyto(minimap[60:70, 80:90], dot, where=mask > 0)
    bgr = np.vstack([picture_of(SCREEN_DATA / "title-active-warm.png"), picture_of(SCREEN_DATA / "wb-00000.png")])
    x, y = layout.minimap_dx, layout.title_h + layout.minimap_dy[0]
    bgr[y:y + height, x:x + width] = minimap
    folder = tmp_path_factory.mktemp("recording")
    writer = PictureWriter(folder, print)
    writer.open().unwrap()
    writer.add(GameCut(bgr, 1, (0, 0), layout.title_h, (x, y, x + width, y + height), True))
    writer.close()
    return folder


def link_loss(tmp_path: Path, report: str | None, *, heard: tuple[RawEvent, ...] = (KEY,), hours_old: float = 0,
              cuts: str = '{"lost_ns": -9000000000}\n{"lost_ns": -1000000000}\n') -> int:
    """The probe runs while the command listens: its folder and report appear at the first wait. The keys come after 0,
    when the command begins to listen."""
    path = tmp_path / "run" / "link_loss_hold" / "report.txt"
    write_proof("link_loss", "link_loss", {}, tmp_path, made_with="x")
    now = [0]

    def sleep(seconds: float) -> None:
        assert source.done.wait(5)  # the watch has heard all of it: it runs on its own thread
        now[0] += round(seconds * 1e9)
        if not path.parent.exists():
            path.parent.mkdir(parents=True)
            path.with_name(focus_check.CUTS_FILE).write_text(cuts, encoding="utf-8")
            if report is not None:
                path.write_text(report, encoding="utf-8")
                os.utime(path, (time.time(), time.time() - hours_old * 3600))

    source = Script([[RawEvent("arrival", 1)], *([event] for event in heard)], {1: BOARD})
    return main(["link-loss", "--report", str(path)],
                Parts(state_dir=tmp_path, source=lambda: source, sleep=sleep, clock=lambda: now[0]))


def test_link_loss_passes_when_the_probe_did_and_only_the_board_was_heard(tmp_path):
    assert link_loss(tmp_path, GOOD) == 0
    assert proof(tmp_path, "link_loss")["link_loss"]["facts"]["slowest_up_ms"] == 8123
    assert focus_check.CUTS_FILE == probe.LINK_LOSS_FILE  # another name there would refuse every pass


@pytest.mark.parametrize(("report", "more"), [
    (GOOD.replace("link_loss_hold probe", "xlink_loss_hold probe"), {}),
    (GOOD.replace("PASS", "PASS (note)"), {}),
    (GOOD.replace("PASS", "FAIL (left Alt stayed down)"), {}),
    (GOOD.replace("8123 ms", "none"), {}),
    (GOOD.replace("8123 ms", "none ms"), {}),
    (GOOD.replace("link_loss_hold", "delivery"), {}),
    ("", {}),
    (None, {}),
    (GOOD, {"hours_old": 2}),
    (GOOD, {"heard": (KEY, MOUSE)}),
    (GOOD, {"heard": ()}),
    (GOOD, {"cuts": '{"lost_ns": -9000000000}\n{"lost_ns": -999999999}\n'}),  # only what Windows repeated after the cut
    (GOOD, {"cuts": ""}),
    (GOOD, {"cuts": "half a line"}),
])
def test_link_loss_without_a_full_pass_leaves_no_proof(tmp_path, report, more):
    assert link_loss(tmp_path, report, **more) == 1
    assert proof(tmp_path, "link_loss") == {}


def test_link_loss_refuses_a_probe_that_ran_before_it_listened(tmp_path):
    (tmp_path / "run" / "link_loss_hold").mkdir(parents=True)
    assert link_loss(tmp_path, GOOD) == 1
    assert proof(tmp_path, "link_loss") == {}


@pytest.mark.parametrize(("command", "name", "part"), [
    (["windows"], "m1", "windows"), (["windows", "--person"], "m1", "person"), (["pass", "--pictures"], "m2", "pass")])
@pytest.mark.parametrize(("elevated", "answer", "code"), [(False, None, 11), (True, "n", 2)])
def test_a_refused_repeat_touches_no_board_and_leaves_no_proof(tmp_path, monkeypatch, recording, command, name, part,
                                                                         elevated, answer, code):
    def no_board():
        raise AssertionError("the board was asked for")

    def ask(prompt):
        assert answer is not None, "asked without administrator rights"
        return answer

    monkeypatch.setattr("builtins.input", ask)
    if name == "m2":
        command = [*command, str(recording)]
    write_proof(name, part, {}, tmp_path, made_with="x")
    assert main(command, Parts(state_dir=tmp_path, elevated=lambda: elevated, link=no_board, desk=no_board)) == code
    assert proof(tmp_path, name) == {}
    assert soak.PROMPT  # the question is soak's own


ONE, TWO, THREE, FOUR = WINDOWS


@pytest.mark.parametrize(("change", "why"), [
    ({}, None),
    ({"came": [TWO, None, FOUR, None, THREE, ONE, TWO]}, None),  # the list is round: again only after all were there
    ({"came": [TWO, TWO, FOUR, THREE]}, "again before"),
    ({"came": [TWO, ONE, FOUR, THREE]}, "again before"),
    ({"came": [TWO, None, None, FOUR, None, None, None]}, "close some windows"),
    ({"opened": False}, "minimised"),
    ({"slowest_ms": 499.0}, None),
    ({"slowest_ms": 500.0}, "must become 0.7 s"),
    ({"touches": 1}, "took the board for one"),
    ({"board_events": 0}, "did not hear the board"),
])
def test_what_makes_a_pass(change, why):
    said = judge_pass(Pass(**{"start": ONE, "came": [TWO, FOUR, THREE], "board_events": 40, **change}))
    assert said is None if why is None else said is not None and why in said


@pytest.mark.parametrize(("kind", "keys", "to"), [  # she stands at (50, 30); 12.5 px in a second
    ("ground", [("down", "Right", 0), ("up", "Right", 240)], (53, 30)),
    ("ground", [("down", "Left", 0), ("down", "Left", 400), ("up", "Left", 800)], (40, 30)),  # Windows repeats a held key
    ("ground", [("down", "Right", 0), ("back", "", 800)], (60, 30)),  # the window lost the keyboard with the key down
    ("ground", [("down", "Up", 0)], (50, 30)),
    ("wall", [("down", "Right", 0), ("up", "Right", 800), ("down", "Left", 800), ("up", "Left", 1600)], (40, 30)),
    ("rope", [("down", "Right", 0), ("up", "Right", 400), ("down", "Down", 400), ("up", "Down", 1200)], (50, 40)),
    ("deaf", [("down", "Right", 0)], (50, 30)),
])
def test_where_the_stand_ins_character_goes(kind, keys, to):
    game = GamePicture(np.zeros((100, 200, 3), np.uint8), (10, 10, 130, 90), (50, 30))
    game.begin(kind)
    for what, key, ms in keys:
        game.key(what, key, ms * 1_000_000)
    assert game.at(5_000_000_000) == to


FRONT, DEAF_GAME, MANUAL, COVERED = CASES[0], CASES[6], CASES[7], CASES[8]
DISOBEYS = "The game looks active, but the character does not obey the arrow keys."
FREE = cast(Any, SimpleNamespace(anchor_ok=True, title_active=False))


@pytest.mark.parametrize(("case", "refusal", "keys", "state", "why"), [
    (FRONT, None, ["Right"], FREE, None),
    (CASES[1], None, ["Alt_L", "Right"], FREE, None),
    (FRONT, None, ["Alt_L", "Right"], FREE, "in front already"),
    (FRONT, None, ["Right", "other"], FREE, "not one of the six"),
    (FRONT, DISOBEYS, [], FREE, "does not obey"),
    (DEAF_GAME, None, [], FREE, "took the game for ready"),
    (DEAF_GAME, DISOBEYS, [], FREE, None),
    (DEAF_GAME, "The board did not play an arrow key.", [], FREE, "another reason"),
    (MANUAL, "The game is not the active window.", [], FREE, None),
    (MANUAL, "The game is not the active window.", [], None, "proves nothing"),  # no picture came: the same sentence
    (MANUAL, "The game is not the active window.", [], SimpleNamespace(anchor_ok=False, title_active=False), "proves nothing"),
    (MANUAL, "The game is not the active window.", [], SimpleNamespace(anchor_ok=True, title_active=None), "proves nothing"),
    (COVERED, "Helix did not look for the game, because there is no picture of the game.", [], FREE, "another reason"),
])
def test_what_makes_a_try_right(case: Case, refusal, keys, state, why):
    said = judge_try(case, refusal, [Seen("down", GAME, key, 0) for key in keys], state)
    assert said is None if why is None else said is not None and why in said


def test_wrong_use_changes_nothing(tmp_path):
    write_proof("link_loss", "link_loss", {}, tmp_path, made_with="x")
    for argv in (["unknown"], ["pass"], ["pass", "--pictures", str(tmp_path / "none")], ["link-loss"], ["windows", "--second-monitor", "x"]):
        with pytest.raises(SystemExit) as end:
            main(argv, Parts(state_dir=tmp_path))
        assert end.value.code == 2
    assert proof(tmp_path, "link_loss")["link_loss"]["passed"] is True
    assert focus_check.EXIT_REFUSED == 2


# --- title: made recordings -------------------------------------------------------------------------------------------

TITLES = {"A": "title-active-warm", "I": "title-inactive", "?": None}


@pytest.fixture(scope="module")
def film_of(recording, tmp_path_factory) -> Callable[..., Path]:
    """A recording with these title bars, one letter per picture; the stamps are 1000, 2000 and so on, the names of the
    old form 00001, 00002."""
    frame = next(iter(focus_check.load_pictures(recording)))
    height = load_layout(DEFAULT_LAYOUT).unwrap().title_h

    def make(titles: str, old: bool = False) -> Path:
        folder = tmp_path_factory.mktemp("titles")
        writer = PictureWriter(folder, print)
        if not old:
            writer.open().unwrap()
        for number, letter in enumerate(titles, 1):
            name, bgr = TITLES[letter], frame.bgr.copy()
            bgr[:height] = 0 if name is None else picture_of(SCREEN_DATA / f"{name}.png")
            if old:
                cv2.imwrite(str(folder / f"{number:05d}.png"), bgr)
            else:
                writer.add(GameCut(bgr, number * 1000, (0, 0), height, frame.minimap_box, True))
        if old:
            rows = "".join(f"{number},{number * 1000}\n" for number in range(1, len(titles) + 1))
            (folder / "stamps.csv").write_text("index,t_ns\n" + rows, encoding="utf-8")
        else:
            writer.close()
        return folder

    return make


def title(state: Path, active: str, inactive: str, *more: str) -> int:
    return main(["title", "--active", active, "--inactive", inactive, *more], Parts(state_dir=state))


@pytest.mark.parametrize(("titles", "active", "why"), [
    ([True] * 200, True, None),
    ([True] * 199, True, "only 199 pictures"),
    ([True, False] * 100, True, None),
    ([True] * 198 + [False, False], True, "pictures 199 and 200 of 200 read as inactive"),
    ([False] * 200, False, None),
    ([False] * 50 + [True, True] + [False] * 150, False, "pictures 51 and 52 of 202 read as active"),
    ([True] * 199 + [None], True, None),
    ([True] * 198 + [None, None], True, "cannot be read on 2 of 200"),
])
def test_what_shows_that_the_title_bar_is_read_right(titles, active, why):
    said = judge_titles(titles, active)
    assert said is None if why is None else said is not None and why in said


@pytest.mark.parametrize(("text", "folder", "names"), [
    ("C:/some/folder", "C:/some/folder", None), ("C:/some/folder:00000-00260", "C:/some/folder", "00000-00260"),
    ("folder:3-5", "folder", "3-5")])
def test_a_stretch_stands_behind_the_last_colon(text, folder, names):
    assert _stretch(text) == Stretch(Path(folder), names)


@pytest.mark.parametrize("old", [False, True])
def test_title_plays_both_ends_of_a_stretch_and_keeps_the_sum_from_before_the_test(tmp_path, monkeypatch, recording, film_of, old):
    monkeypatch.setattr(focus_check, "TITLE_PICTURES", 3)
    film, sums = film_of("IIAAAIII", old), iter(["before", "after"])
    monkeypatch.setattr(focus_check, "proof_sum", lambda part: next(sums))
    names = ("00003-00005", "00006-00008") if old else ("3000-5000", "6000-8000")
    place = next(iter(focus_check.load_pictures(recording))).minimap_box
    assert place is not None
    box = ("--minimap-box", ",".join(map(str, place))) if old else ()
    assert title(tmp_path, f"{film}:{names[0]}", f"{film}:{names[1]}", *box) == 0
    done = proof(tmp_path, "m2")["title"]
    assert done["sum"] == "before"
    assert [list(done["facts"][name].values())[1:] for name in ("active", "inactive")] == [[3, 3, 0, 0], [3, 0, 3, 0]]


@pytest.mark.parametrize(("active", "inactive", "why"), [
    ("AIIA", "IIII", "--active: pictures 2 and 3 of 4 read as inactive"),
    ("AAAA", "IAAI", "--inactive: pictures 2 and 3 of 4 read as active"),
    ("AAA?", "IIII", "--active: the title bar cannot be read on 1 of 4"),
    ("AAA", "IIII", "--active: only 3 pictures"),
])
def test_title_leaves_no_proof_when(tmp_path, monkeypatch, capsys, film_of, active, inactive, why):
    monkeypatch.setattr(focus_check, "TITLE_PICTURES", 4)
    write_proof("m2", "title", {}, tmp_path, made_with="x")
    write_proof("m2", "pass", {}, tmp_path, made_with=None)
    assert title(tmp_path, str(film_of(active)), str(film_of(inactive))) == 1
    assert list(proof(tmp_path, "m2")) == ["pass"]
    assert why in capsys.readouterr().out


def test_a_stretch_that_is_not_there_changes_nothing(tmp_path, capsys, film_of):
    new, old = str(film_of("AA")), str(film_of("AA", old=True))
    box = ("--minimap-box", "40,60,200,140")
    write_proof("m2", "title", {}, tmp_path, made_with="x")
    for active, more, why in ((f"{new}:1000-3000", (), "there are no pictures 1000-3000"), (f"{new}:2000-1000", (), "no pictures"),
                              (f"{old}:00001-00003", box, "no pictures 00001-00003"), (old, (), "--minimap-box"),
                              (old, ("--minimap-box", "200,60,40,140"), "invalid"), (f"{new}/none", (), "not a folder"),
                              (str(tmp_path), box, "there are no pictures")):
        with pytest.raises(SystemExit) as end:
            title(tmp_path, active, new, *more)
        assert end.value.code == 2
        assert why in capsys.readouterr().err
    assert proof(tmp_path, "m2")["title"]["passed"] is True


# --- rehearsals: the whole command on a PC that is not there ----------------------------------------------------------

BOARD_NO, MOUSE_NO, KEYBOARD_NO = 1, 2, 3
KEYSYMS = {Key.LEFT: "Left", Key.RIGHT: "Right", Key.UP: "Up", Key.DOWN: "Down", Key.ALT: "Alt_L", Key.TAB: "Tab"}


class Room(RawSource):
    """The windows of a PC by their last use, the board as the link, and raw input. `Unseen` shows none of the windows."""

    def __init__(self) -> None:
        self.order = ["a browser", "a terminal"]  # the first has the keyboard
        self.minimised: set[str] = set()
        self.names: dict[int, str | None] = {BOARD_NO: BOARD, MOUSE_NO: USB_MOUSE, KEYBOARD_NO: USB_KEYBOARD}
        self.raw: queue.SimpleQueue[RawEvent | None] = queue.SimpleQueue()
        self.raw.put(RawEvent("arrival", BOARD_NO))
        self.calls: list[str] = []
        self.let_go = threading.Event()
        self.desk: Unseen | None = None
        self.idle_since = time.perf_counter() - 700
        # what a test changes
        self.agent = True  # brings the tool's window to the front
        self.raised = WINDOWS[0]  # which one of `windows`
        self.keys_from: int | None = BOARD_NO  # None: nobody hears the board
        self.connecting_is_input = False
        self.up_after_s = 0.0
        self.deaf_from_try = 99  # from this try on the game ignores every key
        self.f12: Callable[[], None] = lambda: None  # of the stop control that is running
        self.acts: dict[str, Callable[[], object]] = {}  # a word of the prompt -> what the person does then

    # the windows
    def tell(self, name: str, what: Literal["front", "back", "down", "up"], key: str = "") -> None:
        if self.desk is not None and name in self.desk._labels:
            self.desk._todo.put(partial(self.desk._event, name, what, cast(Any, SimpleNamespace(keysym=key))))

    def bring(self, name: str) -> None:
        self.tell(self.order[0], "back")
        self.order.remove(name)
        self.order.insert(0, name)
        self.minimised.discard(name)
        self.tell(name, "front")

    # the board
    def connect(self, timeout_s: float = 30.0):
        self.calls.append("connect")
        if self.connecting_is_input:
            self.idle_since = time.perf_counter()
        return Success(None)

    def close(self) -> None:  # of the link and of the raw input
        self.calls.append("close")

    def release_all(self):
        self.calls.append("release")
        self.let_go.set()
        return Success(sent())

    def play(self, steps):
        self.calls.append("play")
        self.let_go.clear()
        down, tabs = Key(0), 0
        for step in steps:
            if Key.ALT not in down and self.let_go.wait(step.delta_100us / 10_000):
                time.sleep(self.up_after_s)
                self._change(down, Key(0))
                return Failure(InputError.ABORTED)
            tabs += Key.TAB in step.mask and Key.TAB not in down
            self._change(down, step.mask)
            down = step.mask
        if tabs:
            self.bring(self.order[tabs % len(self.order)])
        return Success(sent())

    def _change(self, before: Key, after: Key) -> None:
        for key in before ^ after:
            self.tell(self.order[0], "down" if key in after else "up", KEYSYMS[key])
            if self.keys_from is not None:
                self.raw.put(RawEvent("input", self.keys_from, "keyboard"))

    # raw input
    def open(self) -> None:
        pass

    def next(self, timeout_s: float):
        try:
            event = self.raw.get(timeout=timeout_s)
        except queue.Empty:
            return []
        return None if event is None else [event]

    def name(self, device: int) -> str | None:
        return self.names.get(device)

    def wake(self) -> None:
        self.raw.put(None)

    # the person
    def touch(self, device: int, what: Device) -> None:
        self.raw.put(RawEvent("input", device, what))

    def reads(self, text: str) -> None:
        for word, act in self.acts.items():
            if text.startswith("NOW") and word in text:
                threading.Timer(0.1, act).start()  # the arrow is down by then


def sent() -> SendReport:
    now = time.perf_counter_ns()
    return SendReport(1, now, now, now, now, None, Done(1, 0, None, 0, 0, ()))


class Unseen(Desk):
    """Its Tk root is withdrawn and never shown; it opens no other window. The rest is the real one."""

    def __init__(self, room: Room) -> None:
        super().__init__()
        self.room = room
        room.desk = self

    def _own_pixels(self) -> None:
        pass

    def _open(self, name, at, size, text, letters) -> None:
        self._labels[name] = cast(Any, SimpleNamespace(configure=lambda text: self.room.reads(text)))
        self.room.order.insert(1, name)
        if self.room.agent and name in (WINDOWS[-1], PERSON_WINDOW):
            self.room.bring(name if name == PERSON_WINDOW else self.room.raised)

    def _open_game(self, game, at) -> None:
        begin, tries = game.begin, iter(range(1, 99))
        game.begin = lambda kind: begin("deaf" if next(tries) >= self.room.deaf_from_try else kind)
        self._game = game
        self._open(GAME, at, (0, 0), "", 0)
        if self.room.agent:
            self.room.bring(GAME)

    def _cover(self, box) -> None:
        self._open(COVER, (0, 0), (0, 0), "", 0)

    def _to_front(self, name) -> None:
        if self.room.order[0] in self._labels:  # Windows lets only the program in front choose
            self.room.bring(name)

    def _minimise(self, name) -> None:
        first = self.room.order[0]
        self.room.minimised.add(name)
        self.room.order.append(self.room.order.pop(self.room.order.index(name)))
        if name == first:
            self.room.tell(name, "back")
            self.room.tell(self.room.order[0], "front")

    def _is_open(self, name) -> bool:
        return name not in self.room.minimised

    def _handle(self, name) -> int:
        return 1000 + list(self._labels).index(name)


class Hidden(Desk):
    """The real windows of the tool, each withdrawn before Tk has shown it."""

    def _own_pixels(self) -> None:
        pass

    def _window(self, name, at, size) -> tk.Toplevel:
        top = super()._window(name, at, size)
        top.withdraw()
        return top


def unseen[D](make: Callable[[], D]) -> D:
    """Tk now and then fails for a moment to read its own files on this PC (`_open_window` in test_gui_startup.py)."""
    for _ in range(3):
        try:
            return make()
        except tk.TclError:
            time.sleep(0.3)
    try:
        return make()
    except tk.TclError as error:
        pytest.skip(f"Tk cannot open a display here: {error}")


def film(room: Room, shared: Any) -> None:
    """The capture: what the monitor of the game shows of `room`, until the rehearsal is over."""
    titles = [picture_of(SCREEN_DATA / f"title-{state}.png") for state in ("inactive", "active-warm")]
    screen_ns = 0
    while (desk := room.desk) is not None and (game := desk._game) is not None:
        now = time.perf_counter_ns()
        x1, y1, x2, y2 = game.box
        minimap, seen = game.minimap(now), COVER not in room.order
        if seen:
            with shared.minimap_frame_new:
                shared.minimap_frame, shared.minimap_frame_ns = cv2.cvtColor(minimap, cv2.COLOR_BGR2RGB), now
                shared.minimap_frame_new.notify_all()
        if now - screen_ns >= shared.screen_period_s * 1e9:
            screen_ns = now
            whole = np.vstack([titles[room.order[0] == GAME], game.bgr])
            top = whole.shape[0] - game.bgr.shape[0]
            whole[y1 + top:y2 + top, x1:x2] = minimap if seen else 200
            with shared.screen_new:
                shared.screen = ScreenFrame(whole, now, (x1, y1 + top, x2, y2 + top) if seen else None)
                shared.screen_new.notify_all()
        time.sleep(0.02)


def rehearse(monkeypatch, state: Path, room: Room, command: list[str], **numbers: float) -> int:
    class Hook(StopControl):
        def _install_hook(self):
            room.f12 = partial(self.trigger, "hotkey")
            return lambda: None

    monkeypatch.setattr("builtins.input", lambda prompt: "y")
    for name, value in ({"PASSES": 2, "REPEAT_MS": 60.0, "SWITCH_PAUSE_S": 0.15, "SLOW_S": 0.15, "QUIET_S": 0.2,
                         "FRONT_WAIT_S": 0.3, "HOLD_MS": 400.0, "READY_S": 0.05, "LATE_S": 0.1,
                         "LAST_WORD_S": 0.1} | numbers).items():
        monkeypatch.setattr(focus_check, name, value)
    gc.collect()  # a Tk of an earlier test, collected on one of the threads below, would end this process (Tcl_Panic)
    code = main(command, Parts(
        state_dir=state, elevated=lambda: True, link=lambda: room, source=lambda: room,
        idle=lambda: time.perf_counter() - room.idle_since, desk=lambda: unseen(lambda: Unseen(room)), stop_control=Hook,
        capture=lambda shared: threading.Thread(target=film, args=(room, shared), daemon=True).start()))
    room.desk = None
    gc.collect()
    return code


@pytest.mark.slow
def test_the_agent_may_raise_any_window_of_ours(tmp_path, monkeypatch):
    room = Room()
    room.raised = WINDOWS[3]
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 0


@pytest.mark.slow
def test_the_title_bar_of_the_stand_in_has_the_size_of_its_own_monitor():
    """In a process of its own: the setting holds for the whole thread. The window is never shown."""
    code = """
import ctypes, sys
from ctypes import wintypes as w
import numpy as np
from src.farm.measure import focus_check as fc
class Hidden(fc.Desk):
    def _window(self, name, at, size):
        top = super()._window(name, at, size)
        top.withdraw()
        return top
desk = Hidden()
desk._open_game(fc.GamePicture(np.zeros((768, 1366, 3), np.uint8), (20, 40, 200, 140), (60, 60)), (3940, 663))
top = desk._tops[fc.GAME]
top.update()
u = ctypes.WinDLL("user32")
u.GetWindowRect.argtypes = u.GetClientRect.argtypes = [w.HWND, ctypes.POINTER(w.RECT)]
u.GetDpiForWindow.argtypes = [w.HWND]
handle, outer, inner = int(top.frame(), 16), w.RECT(), w.RECT()
u.GetWindowRect(handle, ctypes.byref(outer))
u.GetClientRect(handle, ctypes.byref(inner))
side = (outer.right - outer.left - inner.right) // 2
above = outer.bottom - outer.top - inner.bottom - side
dpi = u.GetDpiForWindow(handle)
want = sum(u.GetSystemMetricsForDpi(n, dpi) for n in (4, 33, 92))
canvas = top.winfo_children()[0]
print(above, want, canvas.winfo_x(), canvas.winfo_y())
sys.exit(not (above == want and canvas.winfo_x() == canvas.winfo_y() == 0))
"""
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr


@pytest.mark.slow
def test_windows_passes_on_a_pc_where_all_is_well(tmp_path, monkeypatch):
    room = Room()
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 0
    facts = proof(tmp_path, "m1")["windows"]["facts"]
    assert len(facts["passes"]) == 2 and 0 <= facts["slowest_ms"] < 150
    assert room.calls[-3:] == ["release", "close", "close"]


def quiet_is_broken(room: Room, monkeypatch) -> None:
    say = focus_check._say
    monkeypatch.setattr(focus_check, "_say", lambda text: (say(text), text.startswith("Now ") and room.touch(MOUSE_NO, "mouse")))


def another_program_is_in_front(room: Room, monkeypatch) -> None:
    """Tk took a window of ours for the one in front, but the keys go elsewhere."""
    monkeypatch.setattr(room, "_change", lambda before, after: None)


def board_breaks(room: Room, monkeypatch) -> None:
    def play(steps):
        room.calls.append("play")
        raise RuntimeError("a fault of ours")
    monkeypatch.setattr(room, "play", play)


@pytest.mark.slow
@pytest.mark.parametrize(("fault", "code", "keys", "why"), [
    ({"agent": False}, 3, False, f"'{WINDOWS[0]}' to the front, without a key and without the mouse. Its window handle is 1000:"),
    (another_program_is_in_front, 3, True, "did not reach the test window"),
    ({"connecting_is_input": True}, 1, False, "reset Windows' idle time"),
    ({"keys_from": KEYBOARD_NO}, 1, True, "took the board for one"),
    ({"keys_from": None}, 1, True, "did not hear the board"),
    ({"order": ["a program"] * 9}, 1, True, "close some windows"),
    (quiet_is_broken, 1, True, "while nobody was there: Someone used the mouse"),
    (board_breaks, 1, True, "a fault of ours"),
])
def test_windows_leaves_no_proof_and_no_key_down_when(tmp_path, monkeypatch, capsys, fault, code, keys, why):
    room = Room()
    if callable(fault):
        fault(room, monkeypatch)
    else:
        for name, value in fault.items():
            setattr(room, name, value)
    write_proof("m1", "windows", {}, tmp_path, made_with=None)
    assert rehearse(monkeypatch, tmp_path, room, ["windows"], PASSES=1) == code
    assert proof(tmp_path, "m1") == {}
    assert why in capsys.readouterr().out
    assert ("play" in room.calls) is keys
    assert room.calls[-1] == "close" and "release" in room.calls[-3:]


@pytest.mark.slow
@pytest.mark.parametrize(("back", "taps"), [(True, 1), (False, 0)])
def test_a_link_that_breaks_in_a_hold_leaves_no_key_down(tmp_path, monkeypatch, capsys, back, taps):
    room = Room()
    played: list[Any] = []
    play, connect = room.play, room.connect

    def breaks(steps):
        played.append(steps)
        return Failure(InputError.LINK_LOST) if len(played) == 1 else play(steps)

    monkeypatch.setattr(room, "play", breaks)
    monkeypatch.setattr(room, "connect", lambda timeout_s=30.0: connect() if back or not played else Failure("no board"))
    monkeypatch.setattr(link_repair, "LIFT_PAUSE_S", 0.05)
    monkeypatch.setattr(link_repair, "LIFT_LIMIT_S", 0.3)
    write_proof("m1", "windows", {}, tmp_path, made_with=None)
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 1
    assert proof(tmp_path, "m1") == {}
    assert len(played) == 1 + taps and all(step.mask in (Key(0), Key.RIGHT) for step in played[-1])
    assert ("on this PC's own keyboard: RIGHT (the board did not come back" in capsys.readouterr().out) is not back


@pytest.mark.slow
def test_a_lost_link_that_shows_only_at_the_last_release_leaves_no_key_down(tmp_path, monkeypatch):
    """The board has gone, and Windows says so only after the arrow and the layer's own release have timed out."""
    room = Room()
    played: list[Any] = []
    play, release = room.play, room.release_all
    answers = iter([InputError.ACK_TIMEOUT, InputError.NOT_CONNECTED])

    def breaks(steps):
        played.append(steps)
        return Failure(InputError.ACK_TIMEOUT) if len(played) == 1 else play(steps)

    def lost():
        answer = next(answers, None) if played else None
        return release() if answer is None else Failure(answer)

    monkeypatch.setattr(room, "play", breaks)
    monkeypatch.setattr(room, "release_all", lost)
    monkeypatch.setattr(link_repair, "LIFT_PAUSE_S", 0.05)
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 1
    assert len(played) == 2 and all(step.mask in (Key(0), Key.RIGHT) for step in played[1])


def person(room: Room, **other) -> None:
    room.acts = {"mouse": lambda: room.touch(MOUSE_NO, "mouse"), "letter": lambda: room.touch(KEYBOARD_NO, "keyboard"),
                 "volume": lambda: room.touch(KEYBOARD_NO, "media"), "F12": lambda: room.f12(), **other}


@pytest.mark.slow
def test_person_passes_and_the_proof_has_the_sum_from_before_the_test(tmp_path, monkeypatch):
    room = Room()
    person(room)
    sums = iter(["before", "after"])
    monkeypatch.setattr(focus_check, "proof_sum", lambda part: next(sums))
    assert rehearse(monkeypatch, tmp_path, room, ["windows", "--person"], RELEASE_MAX_S=2.0) == 0
    done = proof(tmp_path, "m1")["person"]
    assert done["sum"] == "before"
    assert [done["facts"][what]["heard"] for what in ("mouse", "letter", "volume", "F12")] == [
        "Someone used the mouse of this PC.", "Someone used the keyboard of this PC.",
        "Someone used the volume or media keys of this PC.", "F12"]
    assert room.calls.count("play") == 4


@pytest.mark.slow
@pytest.mark.parametrize(("fault", "code", "plays", "why"), [
    ({"agent": False}, 3, 0, "did not come to the front"),
    ({"mouse": lambda room: None}, 1, 3, "mouse: nothing of that kind came in 3 holds"),
    ({"letter": lambda room: room.touch(MOUSE_NO, "mouse")}, 1, 4, "letter: nothing of that kind came in 3 holds"),
    ({"up_after_s": 0.3}, 1, 1, "ms after the touch"),
    ({"F12": lambda room: (room.touch(KEYBOARD_NO, "keyboard"), room.f12())}, 1, 4, "F12 was heard as a person's key"),
    ({"F12": lambda room: room.touch(MOUSE_NO, "mouse")}, 1, 6, "F12: nothing of that kind came in 3 holds"),
    ({"letter": lambda room: room.bring("a browser")}, 3, 2, "no longer in front"),
])
def test_person_leaves_no_proof_when(tmp_path, monkeypatch, capsys, fault, code, plays, why):
    room = Room()
    person(room, **{word: partial(act, room) for word, act in fault.items() if callable(act)})
    for name, value in fault.items():
        if not callable(value):
            setattr(room, name, value)
    write_proof("m1", "person", {}, tmp_path, made_with="x")
    late = 0.2 if "up_after_s" in fault else 2.0
    assert rehearse(monkeypatch, tmp_path, room, ["windows", "--person"], RELEASE_MAX_S=late) == code
    assert proof(tmp_path, "m1") == {}
    assert why in capsys.readouterr().out
    assert room.calls.count("play") == plays


@pytest.mark.slow
def test_a_touch_after_the_arrow_came_up_by_itself_is_a_hold_to_repeat(tmp_path, monkeypatch):
    room = Room()
    waits = iter([0.6])  # the first move of the mouse comes 0.3 s after the hold of 0.4 s has ended, the second in time

    def mouse() -> None:
        time.sleep(next(waits, 0.0))
        room.touch(MOUSE_NO, "mouse")

    person(room, mouse=mouse)
    assert rehearse(monkeypatch, tmp_path, room, ["windows", "--person"], RELEASE_MAX_S=2.0, LATE_S=1.0) == 0
    assert room.calls.count("play") == 5


@pytest.mark.slow
def test_each_real_window_has_a_handle_of_its_own():
    gc.collect()
    desk = unseen(Hidden)
    handles: list[int] = []

    def test() -> None:
        for name in WINDOWS[:2]:
            desk.open(name, (0, 0))
            handles.append(desk.handle(name))

    desk.run(test)
    gc.collect()
    assert len(set(handles)) == 2 and 0 not in handles


@pytest.mark.slow
def test_ctrl_c_while_the_arrow_is_held_ends_the_test_and_lets_go(tmp_path, monkeypatch):
    def ctrl_c() -> None:
        raise KeyboardInterrupt

    room = Room()
    person(room, mouse=lambda: room.desk and room.desk._todo.put(ctrl_c))  # it lands in what Tk is just running
    write_proof("m1", "person", {}, tmp_path, made_with="x")
    with pytest.raises(KeyboardInterrupt):
        rehearse(monkeypatch, tmp_path, room, ["windows", "--person"])
    assert room.calls == ["connect", "play", "release", "close", "close"]
    assert proof(tmp_path, "m1") == {}


@pytest.mark.slow
def test_the_real_window_of_the_stand_in_goes_on_drawing_her_where_its_keys_take_her():
    game = GamePicture(np.zeros((768, 1366, 3), np.uint8), (0, 0, 120, 80), (50, 30))
    drawn: list[tuple[int, int]] = []
    minimap = game.minimap
    game.minimap = lambda t_ns: (drawn.append(game.at(t_ns)), minimap(t_ns))[1]

    def body(desk: Desk) -> None:
        desk.open_game(game, (0, 0))
        desk.cover((0, 0, 200, 200))
        desk.do(lambda: desk._event(GAME, "down", cast(Any, SimpleNamespace(keysym="Right"))))
        time.sleep(0.3)
        desk.do(lambda: desk._tops[GAME].event_generate("<FocusOut>"))  # Tk's own event: her key is let go
        time.sleep(0.2)

    def run(desk: Desk) -> None:
        desk.run(lambda: body(desk))

    gc.collect()
    run(unseen(Hidden))
    gc.collect()
    assert len(drawn) > 10 and drawn[0] == (50, 30)
    assert drawn[-1] == drawn[-5] and 53 <= drawn[-1][0] <= 58


@pytest.mark.slow
@pytest.mark.alone  # on the rope one Down and one Up must each show within 0.5 s of real time
def test_pass_brings_the_stand_in_to_the_front_in_every_good_case_and_in_no_bad_one(tmp_path, monkeypatch, recording):
    room = Room()
    # A drawn hold can be so short that Up moves her 1 px on the picture: about 15 of 1000 tries on the rope fail by chance
    monkeypatch.setattr(focus_check.TimingModel, "walk", lambda model, intended_ms: intended_ms)
    monkeypatch.setattr(focus, "STILL_S", 0.3)
    assert rehearse(monkeypatch, tmp_path, room, ["pass", "--pictures", str(recording)], TRIES=1, SCREEN_PERIOD_S=0.1) == 0
    tries = proof(tmp_path, "m2")["pass"]["facts"]["tries"]
    assert [one["refusal"] is None for one in tries] == [True] * 6 + [False] * 3
    assert room.calls[-3:] == ["release", "close", "close"]


@pytest.mark.slow
@pytest.mark.parametrize(("fault", "code", "keys", "why"), [
    ({"agent": False}, 3, False, "did not come to the front"),
    ({"deaf_from_try": 2}, 1, True, "try 2 of 5: The game looks active, but the character does not obey"),
    ({"keys_from": KEYBOARD_NO}, 1, True, "the watch for a person heard something"),
    ({"keys_from": None}, 1, True, "did not hear the board's own keys"),
])
def test_pass_leaves_no_proof_when(tmp_path, monkeypatch, capsys, recording, fault, code, keys, why):
    room = Room()
    for name, value in fault.items():
        setattr(room, name, value)
    write_proof("m2", "pass", {}, tmp_path, made_with=None)
    monkeypatch.setattr(focus, "STILL_S", 0.3)
    assert rehearse(monkeypatch, tmp_path, room, ["pass", "--pictures", str(recording)], SCREEN_PERIOD_S=0.1) == code
    assert proof(tmp_path, "m2") == {}
    assert why in capsys.readouterr().out
    assert ("play" in room.calls) is keys
    assert room.calls[-1] == "close" and "release" in room.calls[-3:]


def test_an_old_proof_that_cannot_be_taken_away_stops_the_test(tmp_path, monkeypatch):
    room = Room()
    monkeypatch.setattr(focus_check, "forget_proof", lambda part, state_dir: Failure("locked"))
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 1
    assert room.calls == []


def test_the_parts_that_may_run_beside_the_game_load_neither_tk_nor_the_question_for_the_front_window(tmp_path, film_of):
    """link-loss and title run with the game open: what asks Windows for the window in front must not even be loaded (H56)."""
    look = ("import sys; from pathlib import Path; from src.farm.measure import focus_check as f; "
            "args = ['title', '--active', sys.argv[1], '--inactive', sys.argv[1]]; "
            "assert f.main(args, f.Parts(state_dir=Path(sys.argv[2]))) == 1; "  # one picture is too few
            "sys.exit(any(n in sys.modules for n in ('tkinter', 'src.input.harness.soak', 'src.input.harness.listener')))")
    done = subprocess.run([sys.executable, "-c", look, str(film_of("A")), str(tmp_path)], cwd=REPO, check=False)
    assert done.returncode == 0
