"""`RunSession` with the real start checks, focus pass, monitor and end of a farm run on a simulated board (DES-B6b unit 3):
whatever goes wrong at the start, the run ends in one defined way and its note says what the next start may do."""

import dataclasses
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
import test_session
from returns.pipeline import is_successful
from returns.result import Success
from test_session_farm import FarmFake

from src.classes.kanna_moves import KANNA_MOVES
from src.controller.map_format import BLUE_NODE
from src.farm import start
from src.farm.focus import FocusKeeper
from src.farm.needs_look import mark_running, read_needs_look
from src.farm.plan import csv_sha256, default_plan, farm_path_for, save_farm_file
from src.farm.safety import SafetyMonitor, StopCause, WatchRules
from src.farm.start import StartParts, close_run, run_start_checks
from src.profile.active_kit import ActiveKit
from src.screen.types import HudState

env = test_session.env  # the fixture, shared
_no_real_blelink = test_session._no_real_blelink  # autouse here too
S = 1_000_000_000
FINE = HudState(t_ns=0, minimap_seen=True, hud_seen=True, game_box=(0, 0, 1366, 768), title_active=True, hp=0.9, mp=0.9,
                exp=0.5, level=50, exp_points=1000, dead=False, overlays=(), summons={})


class Starter(FarmFake):
    """The extras of a farm run as B2b will build them, with the real checks. The clock of the walk drives the pictures and
    the beats."""

    def __init__(self, log: list[str], state_dir: Path, farm_file: Path) -> None:
        super().__init__(log)
        self.state_dir, self.farm_file = state_dir, farm_file
        self.wrong: dict[str, Any] = {}  # what every picture shows otherwise
        self.silent: str | None = None
        self.focus_mode: Any = "auto"
        self.unattended, self.idle, self.deaf = False, 700.0, False
        self.at: tuple[int, Any] | None = None  # the number of a wait -> what happens then
        self.waits = 0
        self.is_ready = False
        self.stopped = False
        records: Any = SimpleNamespace(write=lambda _record: Success(None))
        self.safety = SafetyMonitor(records, state_dir)

    def prepare(self):
        return mark_running(self.state_dir / "run", self.state_dir)

    def on_stop(self) -> None:
        super().on_stop()
        self.stopped = True

    # the clock and the pictures
    def now_ns(self) -> int:
        assert self.parts is not None
        return self.parts.clock.now_ns()

    def sleep(self, seconds: float) -> None:
        assert self.parts is not None
        self.waits += 1
        self.parts.clock.sleep(max(seconds, 0.01))
        for watch in ("hud-watch", "watch", "human-input"):
            if watch != self.silent:
                self.safety.beat(watch)
        if self.at is not None and self.waits >= self.at[0]:
            self.at, (_, happens) = None, self.at
            happens()

    def latest(self) -> HudState:
        return dataclasses.replace(FINE, t_ns=self.now_ns(), **self.wrong)

    def picture(self) -> None:
        return None

    def wait_newer(self, _after_ns: int, timeout_s: float) -> HudState:
        self.sleep(timeout_s)
        return self.latest()

    def ready(self):
        assert self.parts is not None
        self.is_ready = True
        self.safety.bind(self.stop_run)
        self.safety.use_clock(self.now_ns)
        me: Any = self
        parts = dataclasses.replace(self.parts, clock=me)
        heard = iter(range(10_000))
        focus = FocusKeeper(parts.layer, me, WatchRules(self.safety), parts.positions, lambda: self.stopped, clock=me,
                            board_events=lambda: 0 if self.deaf else next(heard))
        return run_start_checks(StartParts(
            run=parts, farm_file=self.farm_file, kit=ActiveKit(50, (), ()), hud=me, safety=self.safety, focus=focus,
            focus_mode=self.focus_mode, class_key="kanna", moves=KANNA_MOVES[0], measuring=False, unattended=self.unattended,
            stopped=lambda: self.stopped, idle_seconds=lambda: self.idle))

    stop_run: Any = None

    def stop_report(self, trigger_source: str | None):
        first = self.safety.first()
        return first if first is not None and first.reason == trigger_source else None

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        super().ended(code, reason, trigger_source)
        self.safety.disarm()
        me: Any = self
        close_run(code, reason, trigger_source, detail="", reached_ready=self.is_ready, hud=me,
                  run_folder=self.state_dir / "run", state_dir=self.state_dir, now_ns=self.now_ns)


@pytest.fixture
def starter(env, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Starter:
    csv = tmp_path / "map.csv"
    csv.write_bytes(test_session.FIXTURE.read_bytes())
    plan = default_plan(csv.name, csv_sha256(csv), (162, 82), "kanna", [node.minimap_position for node in env.rotation])
    plan = dataclasses.replace(plan, game_px_per_minimap_px=8.0)
    farm_file = farm_path_for(csv, "kanna")
    assert is_successful(save_farm_file(plan, farm_file)) and all(node.nodetype == BLUE_NODE for node in env.rotation)
    env.map_csv = csv
    env.shared.minimap_frame = np.zeros((82, 162, 3), np.uint8)
    env.extras = Starter(env.log, tmp_path / "state", farm_file)
    env.more = {"gate_sends": True}
    monkeypatch.setattr(start, "play_end_sound", lambda: None)
    env.extras.stop_run = lambda reason: env.session.stop(reason)
    return env.extras


def test_a_start_with_nothing_wrong_walks(env, starter: Starter):
    assert env.run() == 0
    assert env.walks == 1 and starter.ends == [(0, "max_laps", None)]
    assert read_needs_look(starter.state_dir) is None


def _changed_map(starter: Starter) -> None:
    csv = starter.farm_file.with_name("map.csv")
    csv.write_bytes(csv.read_bytes() + b"# saved again\n")


def _unmeasured(starter: Starter, monkeypatch: pytest.MonkeyPatch) -> None:
    """One number of the class without a source; which numbers the route uses is worked out on the real map."""
    starter.unattended = True
    monkeypatch.setattr(start, "unsourced", lambda _moves: ("down_teleport_px", "side.usual_px"))


FAULTS: dict[str, tuple[Any, tuple[int, str]]] = {
    "map saved again": (lambda s, _m: _changed_map(s), (5, "farm_file")),
    "no farm file": (lambda s, _m: setattr(s, "farm_file", s.farm_file.with_name("other.kanna.farm.json")), (5, "farm_file")),
    "not measured": (_unmeasured, (5, "not_measured")),
    "dead": (lambda s, _m: s.wrong.update(dead=True), (20, "died")),
    "covered": (lambda s, _m: s.wrong.update(hud_seen=False), (21, "unknown_window")),
    "no EXP": (lambda s, _m: s.wrong.update(exp=None), (28, "hud_unreadable")),
    "silent watch": (lambda s, _m: setattr(s, "silent", "human-input"), (29, "watch_dead")),
    "just used": (lambda s, _m: (setattr(s, "unattended", True), setattr(s, "idle", 5.0)), (23, "human_input")),
    "deaf": (lambda s, _m: setattr(s, "deaf", True), (29, "watch_dead")),
    "wrong window": (lambda s, _m: (setattr(s, "focus_mode", "manual"), s.wrong.update(title_active=False)), (24, "no_focus")),
}


@pytest.mark.parametrize("seed", range(20))
def test_a_start_with_a_fault_has_one_defined_end(env, starter: Starter, monkeypatch: pytest.MonkeyPatch, seed: int):
    chance = random.Random(seed)
    if seed < 10:
        name = list(FAULTS)[seed]
        plant, (code, reason) = FAULTS[name]
        plant(starter, monkeypatch)
    else:  # something ends the run at any moment of the start
        source, code, reason = chance.choice([("touch", 23, "human_input"), ("player", 15, "other_player"),
                                              ("hotkey", 0, "cancelled")])
        cause = {"touch": StopCause.HUMAN_INPUT, "player": StopCause.OTHER_PLAYER}.get(source)
        starter.at = (chance.randrange(75, 95) if cause else chance.randrange(1, 95),
                      (lambda: starter.safety.report(cause, "seen")) if cause else lambda: env.session.stop("hotkey"))
    assert env.run() == code
    assert starter.ends[0][:2] == (code, reason) and len(starter.ends) == 1
    assert env.walks == 0
    note = read_needs_look(starter.state_dir)
    restarts = starter.wrong == {} and code in (0, 5, 15, 23)
    assert note is None if restarts else (note is not None and (note.state, note.code, note.reason) == ("ended", code, reason))
