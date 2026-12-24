"""No run in the game before every point is ok (`src/farm/measure/preflight.py`, DES-B6b unit 5)."""

import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from src.farm import start
from src.farm.measure import preflight
from src.farm.measure.false_alarms import ROOT, reader_sum
from src.farm.measure.preflight import Parts, main
from src.farm.needs_look import mark_running
from src.farm.start import forget_proof, proof_sum, write_proof

NEVER = b"  Possible Settings units: Seconds\r\n  Current AC Power Setting Index: 0x00000000\r\n" \
        b"  Current DC Power Setting Index: 0x00000258\r\n"
GERMAN = "  Einheiten möglicher Einstellungen: Sekunden\r\n  Index der aktuellen Wechselstromeinstellung: 0x0000012c\r\n" \
         "  Index der aktuellen Gleichstromeinstellung: 0x00000000\r\n".encode("cp850")
PROOFS: tuple[tuple[Any, Any], ...] = (("m1", "windows"), ("m1", "person"), ("m2", "pass"), ("m2", "title"),
                                       ("link_loss", "link_loss"))


class Pc:
    """A PC on which every point is ok; a test changes one thing."""

    def __init__(self, folder: Path) -> None:
        self.state_dir = folder
        self.fields: dict[str, Any] = {
            "elevated": lambda: True, "idle": lambda: 600.0, "free": lambda _drive: 100 * 10**9,
            "power": lambda _sub, _setting: NEVER, "grab": lambda: Image.new("RGB", (8, 4)), "ask": self.answer}
        self.asked: list[str] = []
        self.answers: list[str | None] = []
        for name, part in PROOFS:
            write_proof(name, part, {}, folder, made_with=proof_sum(part))
        self.budget()

    def answer(self, question: str) -> str | None:
        self.asked.append(question)
        return self.answers.pop(0) if self.answers else "y"

    def budget(self, **changes: Any) -> None:
        result = {"sha256": reader_sum(ROOT), "alarms": [], "covered_passed": True, "hours": 1.0, "moving_hours": 0.0,
                  "verdict": "not passed"}
        (self.state_dir / "result.json").write_text(json.dumps(result | changes), encoding="utf-8")

    def run(self, *argv: str) -> int:
        return main(["--minutes", "3", "--result", str(self.state_dir / "result.json"), *argv],
                    Parts(**self.fields, state_dir=self.state_dir))


@pytest.fixture
def pc(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Pc:
    monkeypatch.setattr(start, "BOT_TEST_SEEN", True)
    return Pc(tmp_path)


def test_the_first_session_can_start(pc: Pc, capsys: pytest.CaptureFixture[str]):
    """The first sessions collect the moving hours, so only a gate asks for them."""
    assert pc.run() == 0 and pc.asked == [] and "NO  " not in capsys.readouterr().out
    assert pc.run("--gate") == 1
    assert "0.00 of 0.10 moving hours" in capsys.readouterr().out
    pc.budget(hours=1.0, moving_hours=0.1)
    assert pc.run("--gate") == 0


def _set(**fields: Any) -> Any:
    return lambda pc: pc.fields.update(fields)


BOTH = [  # what goes wrong, the words, with somebody at the PC too
    (_set(elevated=lambda: False), "Run as administrator", True),
    (lambda pc: mark_running(pc.state_dir / "run", pc.state_dir), "was cut off", True),
    (_set(free=lambda _drive: 5 * 10**9), "only 5.0 GB", True),
    (_set(power=lambda sub, _setting: GERMAN if sub == "SUB_VIDEO" else NEVER), "after 5 minutes", True),
    (_set(power=lambda sub, _setting: b"" if sub == "SUB_SLEEP" else NEVER), "no answer", True),
    (lambda pc: forget_proof("pass", pc.state_dir), "focus_check pass", False),
    (_set(idle=lambda: 61.0), "wait 9 more minutes", False),
    (_set(idle=lambda: None), "does not say", False),
    (lambda pc: pc.budget(sha256="0" * 64), "other readers", False),
    (lambda pc: pc.budget(alarms=[{"cause": "died"}]), "1 false alarms", False),
    (lambda pc: pc.budget(covered_passed=False), "covered-window", False),
    (lambda pc: pc.budget(hours=0.9), "0.90 of 1.00 hours", False),
    (lambda pc: (pc.state_dir / "result.json").unlink(), "is not there", False),
    (lambda pc: (pc.state_dir / "result.json").write_text("[1]"), "cannot be read", False),
]


@pytest.mark.parametrize(("fault", "words", "watched_too"), BOTH, ids=[words for _, words, _ in BOTH])
def test_each_point_alone_refuses(pc: Pc, capsys: pytest.CaptureFixture[str], fault: Any, words: str, watched_too: bool):
    fault(pc)
    assert pc.run() == 1
    refused = [line for line in capsys.readouterr().out.splitlines() if line.startswith("NO  ")]
    assert len(refused) == 1 and words in refused[0]
    assert pc.run("--watched") == int(watched_too)


def test_without_a_person_no_run_while_the_bot_test_was_never_seen(pc: Pc, monkeypatch, capsys):
    monkeypatch.undo()  # as the code stands
    assert not start.BOT_TEST_SEEN
    assert pc.run() == 1 and "H261" in capsys.readouterr().out
    assert pc.run("--watched") == 0


def test_only_a_person_says_yes(pc: Pc, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch):
    assert pc.run("--watched") == 0 and len(pc.asked) == len(preflight.QUESTIONS)
    pc.answers = [" Yes"]
    assert pc.run("--watched") == 0
    for answer in ("n", "", "ja", None):
        pc.asked, pc.answers = [], ["y", answer]
        assert pc.run("--watched") == 1 and len(pc.asked) == 2
    pc.fields["ask"] = preflight._ask  # an agent's shell is no console, whatever comes through it
    monkeypatch.setattr("builtins.input", lambda _prompt: "y")
    monkeypatch.setattr("sys.stdin", (pc.state_dir / "m1.json").open())
    capsys.readouterr()
    assert pc.run("--watched") == 1 and "nobody can answer here" in capsys.readouterr().out


def test_the_picture_is_taken_also_after_a_no_and_can_be_deleted(pc: Pc, capsys: pytest.CaptureFixture[str]):
    file = pc.state_dir / "both.png"
    pc.fields["elevated"] = lambda: False
    assert pc.run("--look", str(file)) == 1 and file.exists()
    looked_at = [line for line in capsys.readouterr().out.splitlines() if line.startswith("looked_at=")]
    assert abs(float(looked_at[0].split("=")[1]) - time.time()) < 10
    assert pc.run("--look", str(file)) == 2  # never over a file that is there
    assert main(["--forget", str(file)]) == 0 and not file.exists()


def test_a_picture_that_fails_is_a_no(pc: Pc):
    def locked() -> Image.Image:
        raise OSError("screen grab failed")
    pc.fields["grab"] = locked
    assert pc.run("--look", str(pc.state_dir / "both.png")) == 1


def test_forget_deletes_nothing_else(pc: Pc):
    foreign, old = pc.state_dir / "foreign.png", pc.state_dir / "old.png"
    Image.new("RGB", (8, 4)).save(foreign)
    pc.run("--look", str(old))
    os.utime(old, (time.time() - 90_000,) * 2)
    for file in (foreign, old, pc.state_dir / "m1.json", pc.state_dir / "none.png"):
        assert main(["--forget", str(file)]) == 2
    assert foreign.exists() and old.exists() and (pc.state_dir / "m1.json").exists()


@pytest.mark.parametrize("argv", [[], ["--minutes", "0"], ["--minutes", "3", "--watched", "--gate"],
                                  ["--minutes", "3", "--look", str(preflight.STATE_DIR.parent / "x.png")],
                                  ["--minutes", "3", "--look", "x.jpg"]])
def test_wrong_use(argv: list[str]):
    assert main(argv) == 2
