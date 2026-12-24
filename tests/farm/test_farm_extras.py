"""`FarmExtras` (DES-B2b 2.3 to 2.6): whole farm runs of `RunSession` on the farm simulator's clock, board, game and
watches, with the real engine, monitor, start checks, final look and log. The made-up class has one attack."""

import dataclasses
import json
import random
import subprocess
import sys
import threading
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fakes import FakeRune, active, kit
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.classes.classes import Kanna
from src.classes.kit import Role
from src.classes.table import CLASS_TABLE
from src.farm import start
from src.farm.extras import FarmConfig, FarmExtras, FarmParts, FarmSettings, MeasureParts, _had_farm_file
from src.farm.farm_log import FarmLog
from src.farm.needs_look import read_needs_look
from src.farm.plan import csv_sha256, default_plan, farm_path_for, save_farm_file
from src.farm.safety import SafetyMonitor, StopCause
from src.farm.sim.clock import FarmClock
from src.farm.sim.link import FarmLink
from src.farm.sim.watches import SimFocus, SimHud, SimHuman, SimPlayers, SyncStop
from src.farm.sim.world import FarmWorld
from src.farm.status import FarmStatus, Mode
from src.input.link import InputError
from src.input.protocol import Key, Step
from src.profile.profile import new_profile, save_profile
from src.route import runtime, session
from src.route.session import RunEvent, RunSession, RunSettings
from src.route.sim.link import SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.policy import RuneView
from src.screen.record import PictureRecorder
from src.screen.windows import NoWindows

ROOT = Path(__file__).resolve().parents[2]
MAP = ROOT / "tests" / "fixtures" / "fossil_foundry_2.csv"
TERRAIN = ROOT / "tests" / "fixtures" / "ff2_terrain.json"
S = 1_000_000_000
STRIKE = dataclasses.replace(active("strike", role=Role.FILLER), key=Key.S)


class Run:
    """One farm run. Change what is wrong in it before `go`; `at(seconds, call)` is for what happens in the run."""

    def __init__(self, tmp_path: Path, *, rune: FakeRune | None = None, plan: Any = None, **profile: Any) -> None:
        csv = tmp_path / "map.csv"
        csv.write_bytes(MAP.read_bytes())
        rg, rotation, _ = session._load_route(csv, Kanna()).unwrap()
        farm_plan = default_plan(csv.name, csv_sha256(csv), (162, 82), "kanna", [n.minimap_position for n in rotation])
        self.farm_file = farm_path_for(csv, "kanna")
        assert is_successful(save_farm_file(farm_plan, self.farm_file))
        self.out, self.state_dir = tmp_path / "run", tmp_path / "state"
        self.profile = dataclasses.replace(new_profile("kanna", "test", 50).unwrap(), hp_key=Key.H, **profile)
        self.clock = FarmClock()
        sim = SimWorld(load_terrain(TERRAIN).unwrap(), rg.reach_h, rg.reach_v, SimParams(), NoiseConfig.off(),
                       np.random.default_rng(1), (113.0, 60.0))
        self.world = FarmWorld(sim, self.clock, farm_plan, kit(STRIKE), hp_key=Key.H)
        self.link = FarmLink(self.world, self.clock, self.profile.move_keys)
        self.events: list[RunEvent] = []
        self.lines: list[str] = []
        self.first_frame: Any = Success(None)
        self.stop: SyncStop | None = None
        self.log = FarmLog()
        self.settings = FarmSettings(tmp_path / "test.json", csv, self.farm_file, self.out, laps=1, minutes=None,
                                     countdown_s=0.0, seed=1, unattended=False, looked_at=None)
        self.parts = FarmParts(hud=partial(SimHud, self.world, self.clock), players=partial(SimPlayers, self.world, self.clock),
                               human=partial(SimHuman, self.world, self.clock, self.link),
                               focus=partial(SimFocus, self.world), idle_seconds=lambda: 700.0, state_dir=self.state_dir)
        self.rune: Any = rune
        self.plan = plan
        self.extras = self.session = None

    def make(self) -> FarmExtras:
        """The extras and the session, bound as `make_farm_session` binds them."""
        data = CLASS_TABLE["kanna"]
        safety = SafetyMonitor(self.log, self.state_dir)
        extras = FarmExtras(FarmConfig(
            settings=self.settings, profile=self.profile, kit=kit(STRIKE), data=data, moves=data.moves[0],
            shared=self._shared(), layout=SimpleNamespace(), rune=self.rune, safety=safety, log=self.log,  # pyright: ignore[reportArgumentType]
            plan=self.plan, measurement=None if self.plan is None else "M0", parts=self.parts,
            on_event=self.events.append, say=self._say, seed=1))
        s = self.settings
        self.session = RunSession(
            RunSettings(s.map_csv, "kanna", s.laps, s.minutes, s.countdown_s, s.seed, s.out), self._shared(),
            on_event=self.events.append, log=self._say, extras=extras, gate_sends=True, use_stimulus=False,
            start_capture=lambda shared: None, make_link=lambda: self.link, make_clock=lambda: self.clock,
            make_stop=self._make_stop, sleep=self.clock.sleep, wait_first_frame=lambda shared, timeout_s: self.first_frame,
            make_positions=lambda shared: SimPositionSource(self.world.sim, self.clock, 0.0, np.random.default_rng(1)))
        safety.bind(self.session.stop)
        extras.bind(self.session.stop)
        self.extras = extras
        return extras

    def go(self) -> int:
        if self.session is None:
            self.make()
        assert self.session is not None
        return self.session.run()

    def at(self, seconds: float, call: Any) -> None:
        self.clock.at(round(seconds * S), call)

    def f12(self) -> None:
        assert self.session is not None
        self.session.stop("hotkey")

    def _make_stop(self, on_stop: Any, *, log: Any) -> SyncStop:
        self.stop = SyncStop(self.clock, on_stop, log=log)
        return self.stop

    def _shared(self) -> runtime.SharedFrame:
        shared: Any = runtime.SharedFrame()
        shared.minimap_frame = np.zeros((82, 162, 3), np.uint8)
        return shared

    def _say(self, text: str, error: bool) -> None:
        self.lines.append(text)

    def stop_json(self) -> dict:
        return json.loads((self.out / "stop.json").read_text(encoding="utf-8"))

    def records(self, kind: str) -> list[dict]:
        lines = [json.loads(line) for line in (self.out / "farm.jsonl").read_text(encoding="utf-8").splitlines()]
        return [line for line in lines if line["kind"] == kind]

    def texts(self, kind: str) -> list[str]:
        return [event.text for event in self.events if event.kind == kind]


@pytest.fixture(autouse=True)
def _no_sound(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(start, "play_end_sound", lambda: None)


@pytest.fixture
def run(tmp_path: Path) -> Run:
    return Run(tmp_path)


# --- whole runs


def test_a_run_farms_and_ends_well(run: Run):

    assert run.go() == 0, run.lines
    assert run.stop_json()["reason"] == "max_laps"
    assert run.records("cast") and not run.records("release")  # no stop, so no release after one
    assert read_needs_look(run.state_dir) is None
    summary = json.loads((run.out / "farm_summary.json").read_text(encoding="utf-8"))
    assert (summary["code"], summary["reason"]) == (0, "max_laps")
    assert run.texts("status")[-1].startswith("Starting: Helix checks the game picture and brings the game to the front.")
    assert isinstance([e for e in run.events if e.kind == "farm"][-1].data, FarmStatus)
    assert "Helix does not drink MP potions: no key in the profile" in run.lines
    assert not {"game-recorder", "farm-release"} & {thread.name for thread in threading.enumerate()}
    kinds = [e.kind for e in run.events]
    assert kinds.index("farm") < kinds.index("running")  # the first status right after the start checks


@pytest.mark.parametrize(("happens", "code", "reason", "source"), [
    (lambda run: run.f12(), 0, "stopped", "hotkey"),
    (lambda run: run.session.stop("timer"), 0, "stopped", "timer"),
    (lambda run: setattr(run.world, "other_player", True), StopCause.OTHER_PLAYER.code, StopCause.OTHER_PLAYER.reason,
     StopCause.OTHER_PLAYER.reason),
], ids=["f12", "timer", "another player"])
def test_a_stop_in_the_walk_lets_go_of_the_keys_and_says_when(run: Run, happens, code, reason, source):
    run.make()
    run.at(12.0, lambda: happens(run))
    assert run.go() == code, run.lines
    stop = run.stop_json()
    assert (stop["reason"], stop["trigger_source"]) == (reason, source)
    (release,) = run.records("release")
    assert (release["source"], release["trigger_ns"]) == (source, stop["trigger_ns"])
    assert release["after_ms"] == (release["done_ns"] - release["trigger_ns"]) / 1e6 and 0 <= release["after_ms"] < 100
    assert max(sent for sent, _ in run.link.sent) <= stop["trigger_ns"]
    assert read_needs_look(run.state_dir) is None  # each of these three may start again by itself


def test_a_board_that_refuses_three_keys_ends_the_run_as_a_lost_link(run: Run):
    play = run.link.play

    def refuses_the_attack(steps: Any) -> Any:
        return Failure(InputError.REJECTED) if any(step.mask & Key.S for step in steps) else play(steps)
    run.link.play = refuses_the_attack  # pyright: ignore[reportAttributeAccessIssue]
    assert run.go() == 1, run.lines
    stop = run.stop_json()
    assert (stop["reason"], stop["trigger_source"]) == ("link_down", "link_down")
    assert "three key presses" in stop["detail"]


def test_a_refused_start_check_gives_its_own_end_and_its_sentence_stays_in_the_note(run: Run):
    run.world.edit = lambda state: dataclasses.replace(state, hp=None)
    assert run.go() == StopCause.HUD_UNREADABLE.code, run.lines
    note = read_needs_look(run.state_dir)
    assert note is not None and run.stop_json()["detail"] in note.detail
    assert run.link.sent == []


@pytest.mark.parametrize(("watch", "fault"), [("hud", OSError("no such thing")), ("players", OSError("no such thing")),
                                              ("human", OSError("no such thing")), ("hud", None)],
                         ids=["hud raises", "players raise", "human raises", "hud refuses"])
def test_a_watch_that_does_not_start_refuses_the_start(run: Run, watch, fault):
    """It beats all the same here, so nothing but the error handed over can refuse the start."""
    make = getattr(run.parts, watch)

    def broken(*args: Any, **kwargs: Any) -> Any:
        made = make(*args, **kwargs)
        start_it = made.start

        def bad_start() -> Any:
            start_it()
            if fault is not None:
                raise fault
            return Failure("no such thing")
        made.start = bad_start
        return made
    run.parts = dataclasses.replace(run.parts, **{watch: broken})
    assert run.go() == StopCause.WATCH_DEAD.code, run.lines
    assert "no such thing" in run.stop_json()["detail"] and run.link.sent == []


@pytest.mark.parametrize("code", [3, 4])
def test_a_run_that_never_got_its_parts_closes_its_note(run: Run, monkeypatch, code):
    """Without a picture (3) or a board (4) it has no clock and no watches yet. A note that stayed at "running" would
    block every start, and after 4 the next one may come by itself."""
    if code == 3:
        run.first_frame = Failure("no picture")
    else:
        monkeypatch.setattr(run.link, "connect", lambda: Failure("no board"))
    assert run.go() == code, run.lines
    note = read_needs_look(run.state_dir)
    assert note is None if code == 4 else note is not None and note.state == "ended"
    assert run.link.sent == [] and not any("cleanup failed" in line for line in run.lines)


def test_ended_goes_on_after_a_step_that_fails(run: Run, monkeypatch):
    extras = run.make()
    ended: list[str] = []
    stop_recorder = PictureRecorder.stop
    monkeypatch.setattr(PictureRecorder, "stop", lambda self: (stop_recorder(self), ended.append("recorder"), 1 / 0))
    monkeypatch.setattr("src.farm.extras.close_run", lambda *a, **k: ended.append("look"))
    closing = run.log.close
    monkeypatch.setattr(run.log, "close", lambda end: (ended.append("log"), closing(end))[1])
    monkeypatch.setattr(SimHuman, "stop", lambda self: ended.append("human"))
    monkeypatch.setattr(SimPlayers, "close", lambda self: ended.append("players"))
    monkeypatch.setattr(SimHud, "stop", lambda self: ended.append("hud"))
    assert run.go() == 0
    # the look needs the running watch, the recording holds the look, the summary counts the pictures
    assert ended == ["look", "recorder", "log", "human", "players", "hud"]
    extras.on_stop()  # F12 still works until the session has closed its stop control


# --- a measurement plan


def test_a_plan_runs_in_place_of_the_walk(tmp_path: Path):
    got: list[MeasureParts] = []
    run = Run(tmp_path, plan=got.append)
    extras = run.make()
    assert run.go() == 0, run.lines
    assert run.stop_json()["reason"] == "plan_done" and not run.records("cast")
    assert got[0].before_key() is True and extras._engine is not None and extras._engine._p.measuring
    farm = json.loads((run.out / "session.json").read_text(encoding="utf-8"))["farm"]
    assert farm["measurement"] == "M0" and farm["solve_runes"] is False


def test_a_plan_that_calls_link_failed_ends_with_1_link_down(tmp_path: Path):
    run = Run(tmp_path, plan=lambda parts: parts.link_failed("the board is gone"))
    assert run.go() == 1
    stop = run.stop_json()
    assert (stop["reason"], stop["detail"]) == ("link_down", "the board is gone")


def test_a_lost_link_after_f12_is_f12s_stop(tmp_path: Path):
    run = Run(tmp_path)

    def plan(parts: MeasureParts) -> None:
        run.f12()
        parts.link_failed("the board is gone")
    run.plan = plan
    assert run.go() == 0
    assert (run.stop_json()["reason"], run.stop_json()["trigger_source"]) == ("stopped", "hotkey")


@pytest.mark.parametrize(("phase", "rune"), [("ready", False), ("ready", True), ("plan", False)],
                         ids=["ready", "ready, and the rune part raises", "plan"])
def test_the_keys_are_let_go_while_the_phase_still_runs(tmp_path: Path, phase, rune):
    """A key that was past the gate when the stop came is down then, and no walker is there to let go of it."""
    heard = threading.Event()
    in_time: list[bool] = []

    def stop_here() -> None:
        run.f12()
        in_time.append(heard.wait(5))

    class Front(SimFocus):
        def bring_to_front(self, mode: Any) -> Any:
            if phase == "ready":
                stop_here()
            return super().bring_to_front(mode)
    run = Run(tmp_path, plan=None if rune else lambda parts: stop_here(), rune=FakeRune() if rune else None)
    if rune:
        run.rune.raises["on_stop"] = "boom"
    run.parts = dataclasses.replace(run.parts, focus=partial(Front, run.world))
    release = run.link.release_all
    run.link.release_all = lambda: (heard.set(), release())[1]  # pyright: ignore[reportAttributeAccessIssue]
    assert run.go() == 0, run.lines
    assert in_time == [True]
    assert run.stop_json()["reason"] == ("cancelled" if phase == "ready" else "stopped")
    assert len(run.records("release")) == 1


@pytest.mark.parametrize("runs", [12, pytest.param(200, marks=pytest.mark.slow)])
def test_no_key_begins_after_a_stop_at_any_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, runs):
    """Stops at made-up moments of the start checks and of a plan that presses keys without asking anybody: the gate and
    the guard hold it, and the last thing the board hears is a release."""
    monkeypatch.setattr(session, "_git_head", lambda: None)  # a child process in every run
    rng = random.Random(7)
    in_ready = in_plan = 0
    for i in range(runs):
        folder = tmp_path / str(i)
        folder.mkdir()
        began: list[int] = []

        def plan(parts: MeasureParts) -> None:
            began.append(run.clock.now_ns())
            for _ in range(40):
                parts.run.layer.tap(Key.S)
                run.clock.sleep(rng.uniform(0.0, 0.1))
        run = Run(folder, plan=plan)
        order: list[str] = []
        play, release = run.link.play, run.link.release_all

        def played(steps: list[Step], play=play, order=order, run=run) -> Any:
            order.append("play")
            return play(steps)

        def released(release=release, order=order) -> Any:
            order.append("release")
            return release()
        run.link.play, run.link.release_all = played, released  # pyright: ignore[reportAttributeAccessIssue]
        run.make()
        run.at(rng.uniform(0.0, 14.0), run.f12)
        assert run.go() == 0, run.lines
        assert run.stop is not None
        trigger_ns = run.stop.trigger_ns
        if trigger_ns is None:  # the plan was over first
            continue
        in_ready, in_plan = in_ready + (not began), in_plan + bool(began)
        late = [sent for sent, _ in run.link.sent if sent > trigger_ns + 60_000_000]
        assert late == [] and order[-1] == "release", (i, trigger_ns, late)
    assert min(in_ready, in_plan) >= runs // 10


# --- prepare, hooks, reports


@pytest.mark.parametrize(("rune", "words"), [({"visits": 3}, "visits"), ({"visit_s": -1.0}, "visit_s")])
def test_a_wrong_rune_number_or_name_is_refused_and_leaves_no_note(tmp_path: Path, rune, words):
    run = Run(tmp_path)
    run.profile = dataclasses.replace(run.profile, rune=rune)
    assert run.go() == 5
    assert any(words in line for line in run.lines)
    assert read_needs_look(run.state_dir) is None


def test_an_unattended_start_without_the_proofs_is_refused(run: Run, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("src.farm.start.BOT_TEST_SEEN", True)
    run.settings = dataclasses.replace(run.settings, unattended=True, looked_at=0.0)
    assert run.make().session_keys()["farm"]["watched"] is False
    assert run.go() == 5
    assert read_needs_look(run.state_dir) is None and run.link.sent == []


def test_the_hooks_change_nothing_before_the_start_checks(run: Run):
    extras = run.make()
    ev: Any = None
    assert extras.between_moves(ev).value == "nothing" and extras.next_rotation(ev).value == "go_on"
    extras.between_legs(ev)
    extras.on_stop()  # a Stop in the app before the run has its parts


def test_a_report_is_given_only_for_its_own_stop(run: Run):
    extras = run.make()
    safety = extras._cfg.safety
    safety.use_clock(run.clock.now_ns)
    extras.link_failed("gone")
    assert extras.stop_report(None) is None and extras.stop_report("hotkey") is None
    report = extras.stop_report("link_down")
    assert report is not None and (report.code, report.reason, report.detail) == (1, "link_down", "gone")


@pytest.mark.parametrize("needs", [Key.M, None])
def test_the_mp_key_decides_whether_the_start_needs_the_mp_bar(tmp_path: Path, needs):
    run = Run(tmp_path, mp_key=needs)
    run.world.edit = lambda state: dataclasses.replace(state, mp=None)
    assert run.go() == (0 if needs is None else StopCause.HUD_UNREADABLE.code), run.lines


# --- runes


def test_a_rune_watch_that_stops_working_is_told_once_and_farming_goes_on(tmp_path: Path):
    rune = FakeRune()
    run = Run(tmp_path, rune=rune)
    run.at(12.0, lambda: setattr(rune, "fault", "every look failed: boom"))
    assert run.go() == 0, run.lines
    assert [line["reason"] for line in run.records("runewatch")] == ["every look failed: boom"]
    assert sum("the rune watch stopped working" in line for line in run.lines) == 1
    assert run.texts("warning") == ["Helix cannot look for runes in this run, so it will not solve any."]
    assert rune.hooks is not None and rune.hooks.interact_key == run.profile.interact_key
    assert json.loads((run.out / "session.json").read_text(encoding="utf-8"))["rune_part"] == 1


def test_a_rune_watch_that_never_started_is_told_too_and_no_rune_is_visited(tmp_path: Path):
    rune = FakeRune()
    rune.raises["before_countdown"] = "no camera"
    rune.seen = RuneView(1, True, 0, 0, 0, None, None)
    run = Run(tmp_path, rune=rune)
    assert run.go() == 0, run.lines
    assert [line["reason"] for line in run.records("runewatch")] == ["RuntimeError: no camera"]
    assert "visit" not in rune.calls


def test_a_rune_part_that_raises_at_the_end_loses_neither_the_release_nor_the_files(tmp_path: Path):
    rune = FakeRune()
    rune.raises = {name: "boom" for name in ("on_stop", "after_walk", "cleanup after_keys", "cleanup after_logs")}
    run = Run(tmp_path, rune=rune)
    run.make()
    run.at(12.0, run.f12)
    assert run.go() == 0, run.lines
    assert run.stop_json()["reason"] == "stopped" and len(run.records("release")) == 1
    assert read_needs_look(run.state_dir) is None


def test_what_happens_after_the_walk_does_not_change_its_end(tmp_path: Path):
    rune = FakeRune()
    run = Run(tmp_path, rune=rune)
    safety = run.make()._cfg.safety
    rune.after_walk = lambda: safety.report(StopCause.DIED, "She died.")  # type: ignore[method-assign]
    assert run.go() == 0, run.lines
    assert run.stop_json()["reason"] == "max_laps"


def test_a_visit_that_ends_the_run_ends_the_walk_and_the_engine(tmp_path: Path):
    """No stop comes from outside then, and this rune part does not stop the walker either. On another thread, because
    a walk that is not ended asks the engine without end."""
    rune = FakeRune()
    rune.seen, rune.outcome, rune.end = RuneView(1, True, 0, 0, 0, None, None), AttemptOutcome.NO_ROUTE, "no_route"
    run = Run(tmp_path, rune=rune)
    extras = run.make()
    codes: list[int] = []
    walk = threading.Thread(target=lambda: codes.append(run.go()), daemon=True)
    walk.start()
    walk.join(30)
    if walk.is_alive():
        run.f12()
        pytest.fail("the walk went on after a visit that ended the run")
    assert codes == [14], run.lines
    assert run.stop_json()["reason"] == "no_route" and rune.calls.count("visit") == 1
    assert extras._stop.is_set()


def test_each_change_of_a_rune_is_told_once(run: Run):
    extras = run.make()

    def status(view: RuneView) -> FarmStatus:
        return FarmStatus(0, Mode.FARM, 0, None, None, None, None, None, 0, 0, 0, view)
    empty = RuneView(None, False, None, 0, 0, None, None)
    for view in (empty, RuneView(3, True, 0, 0, 0, None, None), RuneView(3, True, 0, 0, 0, None, None),
                 RuneView(3, True, 0, 1, 1, 5, AttemptOutcome.FAILED), empty,
                 RuneView(3, False, 0, 2, 3, 6, AttemptOutcome.SOLVED), RuneView(4, True, 0, 0, 0, None, None)):
        extras._on_status(status(view))
    assert run.texts("rune") == ["Rune 3 is on the map.", "Rune 3 not solved yet, 1 try so far.", "Rune 3 solved.",
                                 "Rune 4 is on the map."]


def test_an_app_that_raises_does_not_end_the_run(run: Run):
    extras = run.make()

    def broken(event: RunEvent) -> None:
        raise RuntimeError("the window is gone")
    extras._cfg = dataclasses.replace(extras._cfg, on_event=broken)
    assert run.go() == 0, run.lines
    assert sum("the window is gone" in line for line in run.lines) == 1


def test_a_farm_file_that_was_lost_since_the_last_run_is_said_once(run: Run, tmp_path: Path):
    def earlier(name: str, day: int, sha: str | None, legs: str) -> None:
        folder = tmp_path / name
        folder.mkdir()
        farm = {"farm_file": f"..\\maps\\{run.farm_file.name}", "farm_file_sha256": sha}
        (folder / "session.json").write_text(json.dumps({"start_utc": f"2026-01-0{day}T00:00:00+00:00", "farm": farm}))
        (folder / "legs.jsonl").write_text(legs)

    earlier("with farm points, refused before its first leg", 1, "ab", "")
    earlier("without, refused before its first leg", 2, None, "")
    run.farm_file.unlink()
    assert run.go() == 0, run.lines
    assert [text for text in run.texts("warning") if "had farm points, and now there are none" in text]
    assert not _had_farm_file(run.farm_file, {tmp_path})  # the run just made had none either


def test_session_json_holds_what_the_summary_reads(run: Run):
    assert is_successful(save_profile(run.profile, run.settings.profile))
    farm = run.make().session_keys()["farm"]
    assert farm["kit"] == {"strike": {"kind": "ATTACK", "key": "S", "lock_ms": 900, "lock_measured": False,
                                      "cooldown_s": 0.0, "duration_s": None, "needs": []}}
    assert farm["profile"]["class_key"] == farm["class_key"] == "kanna"
    assert farm["farm_file_sha256"] == csv_sha256(run.farm_file) and farm["after_rune_wait_s"] == 7.0


@pytest.mark.slow
def test_the_solver_is_not_loaded_without_runes():
    code = ("import sys; sys.path.insert(0, '.'); import src.farm.run; "
            "print([m for m in ('src.rune_solver.run', 'src.rune_solver.solve', 'ultralytics', 'torch') if m in sys.modules])")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert done.stdout.strip() == "[]", done.stderr


def test_without_a_finder_for_unknown_windows_no_key_goes_out(tmp_path: Path):
    run = Run(tmp_path, focus="auto")
    make_hud, sent, play = run.parts.hud, [], run.link.play
    assert make_hud is not None

    def hud(*args: Any, **kwargs: Any) -> Any:
        made = make_hud(*args, **kwargs)
        made.windows = NoWindows()
        return made
    run.parts = dataclasses.replace(run.parts, hud=hud)
    run.link.play = lambda steps: (sent.append(steps), play(steps))[1]  # type: ignore[method-assign]
    assert run.go() == 29
    assert sent == [] and run.stop_json()["reason"] == "watch_dead"


def test_a_cause_after_a_refused_start_is_not_the_runs(tmp_path: Path):
    run = Run(tmp_path)
    run.parts = dataclasses.replace(run.parts, focus=lambda *args, **kwargs: SimpleNamespace(
        bring_to_front=lambda mode: Failure("not in front")))
    safety, release = run.make()._cfg.safety, run.link.release_all

    def touched_meanwhile() -> Any:
        safety.report(StopCause.HUMAN_INPUT, "Somebody used the PC.")
        return release()
    run.link.release_all = touched_meanwhile  # type: ignore[method-assign]
    assert run.go() == 24
    assert run.stop_json()["trigger_source"] is None


def test_a_link_that_is_gone_at_the_stop_writes_no_release_line(run: Run):
    """The summary's check `keys_released` takes that line as the proof that the keys were up."""
    def die() -> None:
        run.link.release_all = lambda: Failure(InputError.NOT_CONNECTED)  # type: ignore[method-assign]
        run.f12()
    run.at(12.0, die)
    assert run.go() == 0
    assert run.stop_json()["reason"] == "stopped" and run.records("release") == []


def test_a_farm_log_that_cannot_be_opened_is_told_once(run: Run):
    run.log.open = lambda out: Failure("farm.jsonl: the disk is full")  # type: ignore[method-assign]
    assert run.go() == 2
    assert [line for line in run.lines if "farm" in line and "json" in line and "disk" not in line] == []
