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

import pytest
from returns.result import Failure, Success

from src.farm.human_input import Device, RawEvent, RawSource
from src.farm.measure import focus_check
from src.farm.measure.focus_check import PERSON_WINDOW, WINDOWS, Desk, Parts, Pass, judge_pass, main
from src.farm.start import write_proof
from src.input.harness import probe, soak
from src.input.link import InputError, SendReport
from src.input.protocol import Done, Key
from src.route.runtime import StopControl
from test_human_input import BOARD, USB_KEYBOARD, USB_MOUSE, Script

GOOD = "trials\nlink_loss_hold probe: PASS\nslowest up after LINK_LOST: 8123 ms\n"
KEY = RawEvent("input", 1, "keyboard")
MOUSE = RawEvent("input", 0, "mouse")


def proof(state: Path, name: str) -> dict:
    path = state / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def link_loss(tmp_path: Path, report: str | None, *, heard: tuple[RawEvent, ...] = (KEY,), hours_old: float = 0,
              cuts: str = '{"lost_ns": -9000000000}\n{"lost_ns": -1000000000}\n') -> int:
    """The probe runs while the command listens: its folder and report appear at the first wait. The keys come after 0,
    when the command begins to listen."""
    path = tmp_path / "run" / "link_loss_hold" / "report.txt"
    write_proof("link_loss", "link_loss", {}, tmp_path, made_with=None)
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


@pytest.mark.parametrize(("command", "part"), [(["windows"], "windows"), (["windows", "--person"], "person")])
@pytest.mark.parametrize(("elevated", "answer", "code"), [(False, None, 11), (True, "n", 2)])
def test_a_refused_repeat_touches_no_board_and_leaves_no_proof(tmp_path, monkeypatch, command, part, elevated, answer, code):
    def no_board():
        raise AssertionError("the board was asked for")

    def ask(prompt):
        assert answer is not None, "asked without administrator rights"
        return answer

    monkeypatch.setattr("builtins.input", ask)
    write_proof("m1", part, {}, tmp_path, made_with="x")
    assert main(command, Parts(state_dir=tmp_path, elevated=lambda: elevated, link=no_board, desk=no_board)) == code
    assert proof(tmp_path, "m1") == {}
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


def test_wrong_use_changes_nothing(tmp_path):
    write_proof("link_loss", "link_loss", {}, tmp_path, made_with=None)
    for argv in (["title"], ["link-loss"], ["windows", "--second-monitor", "x"]):
        with pytest.raises(SystemExit) as end:
            main(argv, Parts(state_dir=tmp_path))
        assert end.value.code == 2
    assert proof(tmp_path, "link_loss")["link_loss"]["passed"] is True
    assert focus_check.EXIT_REFUSED == 2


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
        self.keys_from: int | None = BOARD_NO  # None: nobody hears the board
        self.connecting_is_input = False
        self.up_after_s = 0.0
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
    def connect(self):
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
            self.room.bring(name if name == PERSON_WINDOW else WINDOWS[0])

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


def unseen(room: Room) -> Unseen:
    """Tk now and then fails for a moment to read its own files on this PC (`_open_window` in test_gui_startup.py)."""
    for _ in range(3):
        try:
            return Unseen(room)
        except tk.TclError:
            time.sleep(0.3)
    try:
        return Unseen(room)
    except tk.TclError as error:
        pytest.skip(f"Tk cannot open a display here: {error}")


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
        idle=lambda: time.perf_counter() - room.idle_since, desk=lambda: unseen(room), stop_control=Hook))
    room.desk = None
    gc.collect()
    return code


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


def board_breaks(room: Room, monkeypatch) -> None:
    def play(steps):
        room.calls.append("play")
        raise RuntimeError("a fault of ours")
    monkeypatch.setattr(room, "play", play)


@pytest.mark.slow
@pytest.mark.parametrize(("fault", "code", "keys", "why"), [
    ({"agent": False}, 3, False, "did not come to the front"),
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


def test_an_old_proof_that_cannot_be_taken_away_stops_the_test(tmp_path, monkeypatch):
    room = Room()
    monkeypatch.setattr(focus_check, "forget_proof", lambda part, state_dir: Failure("locked"))
    assert rehearse(monkeypatch, tmp_path, room, ["windows"]) == 1
    assert room.calls == []


def test_the_part_that_may_run_beside_the_game_loads_neither_tk_nor_the_question_for_the_front_window():
    """link-loss runs with the game open: what asks Windows for the window in front must not even be loaded (H56)."""
    look = ("import sys; from src.farm.measure import focus_check; "
            "sys.exit(any(n in sys.modules for n in ('tkinter', 'src.input.harness.soak', 'src.input.harness.listener')))")
    assert subprocess.run([sys.executable, "-c", look], cwd=Path(focus_check.__file__).parents[3], check=False).returncode == 0
