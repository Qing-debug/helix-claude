"""The proofs that allow a start with nobody at the PC (DES-B6b 2.7). No board, no raw input, no question to Windows."""

import json
import os
import time
from pathlib import Path

import pytest

from src.farm.human_input import RawEvent
from src.farm.measure import focus_check
from src.farm.measure.focus_check import WINDOWS, Parts, Pass, judge_pass, main
from src.farm.start import write_proof
from src.input.harness import soak
from test_human_input import BOARD, Script

GOOD = "trials\nlink_loss_hold probe: PASS\nslowest up after LINK_LOST: 8123 ms\n"
KEY = RawEvent("input", 1, "keyboard")
MOUSE = RawEvent("input", 0, "mouse")


def proof(state: Path, name: str) -> dict:
    path = state / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def link_loss(tmp_path: Path, report: str | None, *, heard: tuple[RawEvent, ...] = (KEY,), hours_old: float = 0) -> int:
    """The probe runs while the command listens: its folder and report appear at the first wait."""
    path = tmp_path / "run" / "link_loss_hold" / "report.txt"
    write_proof("link_loss", "link_loss", {}, tmp_path, made_with=None)
    now = [0]

    def sleep(seconds: float) -> None:
        now[0] += round(seconds * 1e9)
        if not path.parent.exists():
            path.parent.mkdir(parents=True)
            if report is not None:
                path.write_text(report, encoding="utf-8")
                os.utime(path, (time.time(), time.time() - hours_old * 3600))

    source = Script([[RawEvent("arrival", 1)], *([event] for event in heard)], {1: BOARD})
    return main(["link-loss", "--report", str(path)],
                Parts(state_dir=tmp_path, source=lambda: source, sleep=sleep, clock=lambda: now[0]))


def test_link_loss_passes_when_the_probe_did_and_only_the_board_was_heard(tmp_path):
    assert link_loss(tmp_path, GOOD) == 0
    assert proof(tmp_path, "link_loss")["link_loss"]["facts"]["slowest_up_ms"] == 8123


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
