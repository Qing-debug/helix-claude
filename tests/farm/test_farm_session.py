"""`make_farm_session` and `python -m src.farm.run`: what is refused before anything starts, what the session is given,
and one whole run from files on the simulator. Nothing here sends a key or opens a window."""

import dataclasses
import json
import sys
import time
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fakes import FakeRune
from returns.pipeline import is_successful
from returns.result import Failure, Success
from test_farm_extras import Run

from src.classes.table import CLASS_TABLE
from src.farm import run as command
from src.farm import session as farm_session
from src.farm.needs_look import read_needs_look
from src.farm.plan import read_farm_file, save_farm_file
from src.farm.session import FarmSettings, make_farm_session
from src.farm.sim.link import FarmLink
from src.farm.sim.watches import SimFocus, SimHud, SimHuman, SimPlayers
from src.farm.sim.world import FarmWorld
from src.input.protocol import Key
from src.profile.active_kit import kit_for
from src.profile.profile import save_profile
from src.route import runtime
from src.route.sim.link import SimPositionSource


class Files(Run):
    """The files of one run, and what `make_farm_session` is called with."""

    def __init__(self, tmp_path: Path, **profile: Any) -> None:
        super().__init__(tmp_path)
        self.profile = dataclasses.replace(self.profile, **{
            "keys": {"soul_shatter_icon": Key.S}, "solve_runes": False, "focus": "manual", **profile})
        assert is_successful(save_profile(self.profile, self.settings.profile))
        self.shared = self._shared()
        self.shared.screen_period_s = 0.2
        self.args: dict[str, Any] = {}

    def set(self, **settings: Any) -> None:
        self.settings = dataclasses.replace(self.settings, **settings)

    def build(self, *, capture_running: bool = True, **more: Any) -> Any:
        return make_farm_session(self.settings, self.shared, capture_running=capture_running, log=self._say,
                                 on_event=self.events.append, parts=self.parts, **more)

    def given(self, **how: Any) -> dict[str, Any]:
        """What `RunSession` is given."""
        assert is_successful(made := self.build(**how)), made
        return self.args


@pytest.fixture
def files(tmp_path: Path) -> Files:
    return Files(tmp_path)


@pytest.fixture
def recorded(monkeypatch: pytest.MonkeyPatch):
    """`Files.given` works from here on: the session is not built, only its arguments are kept."""
    def record(on: Files) -> Files:
        def session(settings: Any, shared: Any, **kwargs: Any) -> Any:
            on.args = {"settings": settings, "shared": shared, **kwargs}
            return SimpleNamespace(stop=lambda reason: None)
        monkeypatch.setattr(farm_session, "RunSession", session)
        return on
    return record


def test_a_whole_run_from_the_files(files: Files):
    """The real session, both stops bound, on the simulator's clock, link and watches."""
    files.set(seed=None)
    kit = kit_for(CLASS_TABLE["kanna"].kit, files.profile).unwrap()
    files.world = FarmWorld(files.world.sim, files.clock, read_farm_file(files.farm_file, "kanna").unwrap(), kit,
                            hp_key=Key.H)
    files.link = FarmLink(files.world, files.clock, files.profile.move_keys)
    world, clock = files.world, files.clock
    files.parts = dataclasses.replace(files.parts, hud=partial(SimHud, world, clock), focus=partial(SimFocus, world),
                                      players=partial(SimPlayers, world, clock),
                                      human=partial(SimHuman, world, clock, files.link))
    made = files.build(
        use_stimulus=False, make_link=lambda: files.link, make_clock=lambda: files.clock, make_stop=files._make_stop,
        sleep=files.clock.sleep, wait_first_frame=lambda shared, timeout_s: Success(None),
        make_positions=lambda shared: SimPositionSource(files.world.sim, files.clock, 0.0, np.random.default_rng(1)))
    assert not files.out.exists() and read_needs_look(files.state_dir) is None  # nothing before `run()`
    assert made.unwrap().run() == 0, files.lines
    assert files.stop_json()["reason"] == "max_laps"
    assert files.records("cast")
    written = json.loads((files.out / "session.json").read_text(encoding="utf-8"))
    assert written["farm"]["class_key"] == "kanna" and isinstance(written["seed"], int)
    assert written["farm"]["watched"] is True  # and so the start asked for no proofs: there are none here


def _twice(files: Files) -> None:
    files.settings.profile.write_text(files.settings.profile.read_text(encoding="utf-8").replace('"H"', '"S"'),
                                      encoding="utf-8")


def _left(name: str):
    def leave(files: Files) -> None:
        files.out.mkdir()
        (files.out / name).write_text("", encoding="utf-8")
    return leave


@pytest.mark.parametrize(("wrong", "words"), [
    (lambda f: f.settings.profile.write_text("{", encoding="utf-8"), "test.json"),
    (lambda f: f.settings.profile.write_text(f.settings.profile.read_text(encoding="utf-8").replace(
        '"move_numbers": {}', '"move_numbers": {"wings": {"value": 1, "source": "x"}}'), encoding="utf-8"), "wings"),
    (_twice, "S"),
    (lambda f: f.set(farm_file=f.farm_file.with_name("other.kanna.farm.json")), "the farm file of this map and class is"),
    (lambda f: f.farm_file.write_text("{", encoding="utf-8"), "map.kanna.farm.json"),
    (_left("rune_attempts.jsonl"), "rune_attempts.jsonl"),
    (_left("farm.jsonl"), "farm.jsonl"),
    (_left("farm_summary.json"), "farm_summary.json"),
    (lambda f: setattr(f.shared, "screen_period_s", None), "switched off"),
])
def test_what_is_wrong_is_said_before_anything_starts(files: Files, recorded, wrong, words):
    recorded(files)
    wrong(files)
    made = files.build()
    assert isinstance(made, Failure) and words in made.failure()
    assert files.args == {} and read_needs_look(files.state_dir) is None


def test_without_an_attack_an_unattended_run_needs_a_limit(tmp_path: Path, recorded):
    """The engine ends a run without EXP only when she has an attack."""
    files = recorded(Files(tmp_path, keys={}))
    files.set(unattended=True, laps=None, minutes=None)
    assert "needs an end" in files.build().failure()
    assert is_successful(files.build(plan=lambda parts: None, measurement="M1"))
    files.set(minutes=3.0)
    assert is_successful(files.build())


def test_without_an_attack_a_map_without_a_farm_file_is_refused(tmp_path: Path, recorded):
    """She would only walk, a watched run too, and no end for missing EXP is on (TELE-R-fable m2)."""
    files = recorded(Files(tmp_path, keys={}))
    files.farm_file.unlink()
    assert "Give the main attack its key" in files.build().failure()
    assert is_successful(files.build(plan=lambda parts: None, measurement="M1"))


def test_minutes_no_timer_can_count_are_refused(tmp_path: Path, recorded):
    """From the profile: the command checks only its own."""
    assert "minutes must be" in recorded(Files(tmp_path, minutes=1e9)).build().failure()


def test_a_second_player_watch_cannot_be_given(files: Files, recorded):
    with pytest.raises(TypeError, match="make_watcher"):
        recorded(files).build(make_watcher=object)


def test_a_layout_that_does_not_load_is_refused(files: Files, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(farm_session, "DEFAULT_LAYOUT", files.out / "no_hud.json")
    assert "no_hud.json" in files.build().failure()


def test_the_pictures_of_the_game_are_switched_on_for_an_own_capture(files: Files, recorded, monkeypatch):
    recorded(files).shared.screen_period_s = None
    monkeypatch.setattr(farm_session, "SCREEN_PERIOD_S", None)             # M4's undo (B1a 2.10)
    assert "switched off" in files.build(capture_running=False).failure()
    monkeypatch.setattr(farm_session, "SCREEN_PERIOD_S", 0.2)
    assert is_successful(files.build(capture_running=False)) and files.shared.screen_period_s == 0.2


def test_who_starts_the_capture(tmp_path: Path, recorded, monkeypatch):
    """Two captures of one screen, or none, would leave the run without a picture."""
    monkeypatch.setattr(farm_session, "SCREEN_PERIOD_S", 0.2)
    files, used, trips = recorded(Files(tmp_path, solve_runes=True)), [], []
    rune: Any = FakeRune()
    rune.start_capture, rune.use_running_capture = lambda shared: None, lambda: used.append(True)
    files.parts = dataclasses.replace(files.parts, rune=lambda folder: (trips.append(folder), rune)[1])
    assert files.given(capture_running=False)["start_capture"] is rune.start_capture and used == []
    assert files.given(capture_running=True)["start_capture"] is None and used == [True]
    assert trips == [files.out / "runes"] * 2  # check_out has refused a folder with an earlier run's
    assert files.given(capture_running=False, plan=lambda parts: None, measurement="M1")[
        "start_capture"] is runtime.start_capture
    assert len(trips) == 2  # a measurement looks for no runes


def test_runes_on_builds_the_real_rune_part(tmp_path: Path, recorded, monkeypatch):
    monkeypatch.setattr(farm_session, "SCREEN_PERIOD_S", 0.2)
    given = recorded(Files(tmp_path, solve_runes=True)).given(capture_running=False)
    rune = given["extras"]._cfg.rune
    assert given["start_capture"] == rune.start_capture and rune._trips == tmp_path / "run" / "runes"


def test_the_solver_is_loaded_only_with_runes_on(tmp_path: Path, recorded, monkeypatch):
    monkeypatch.setitem(sys.modules, "src.rune_solver.run", None)  # an import of it raises now
    files = recorded(Files(tmp_path, solve_runes=True))
    files.given(plan=lambda parts: None, measurement="M1")
    assert is_successful(save_profile(dataclasses.replace(files.profile, solve_runes=False), files.settings.profile))
    files.given()


def test_the_settings_reach_the_session(files: Files, recorded):
    """The profile's time limit counts only when the start names none, and "manual" keeps the countdown for the click."""
    plan = read_farm_file(files.farm_file, "kanna").unwrap()
    assert is_successful(save_farm_file(dataclasses.replace(plan, portals=((20, 40),)), files.farm_file))
    assert is_successful(save_profile(dataclasses.replace(files.profile, minutes=30.0), files.settings.profile))
    recorded(files).set(minutes=2.0, countdown_s=5.0, count_party=False, seed=0, laps=None)
    may_walk = lambda: True  # noqa: E731
    given = files.given(may_walk=may_walk, sigint=False)
    settings = given["settings"]
    assert (settings.minutes, settings.countdown_s, settings.count_party, settings.seed) == (2.0, 5.0, False, 0)
    assert given["may_walk"] is may_walk and given["sigint"] is False and given["gate_sends"] is True
    assert given["portals"] == ((20, 40),)
    files.set(minutes=None)
    assert files.given()["settings"].minutes == 30.0


def test_no_countdown_when_helix_brings_the_game_to_the_front(tmp_path: Path, recorded):
    files = recorded(Files(tmp_path, focus="auto"))
    files.set(countdown_s=5.0)
    assert files.given()["settings"].countdown_s == 0.0
    files.set(focus="manual")  # the settings go before the profile
    given = files.given()
    assert given["settings"].countdown_s == 5.0 and given["extras"]._cfg.profile.focus == "manual"


# --- the command

@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[tuple[FarmSettings, dict[str, Any]]]:
    calls: list[tuple[FarmSettings, dict[str, Any]]] = []

    def make(settings: FarmSettings, shared: Any, **kwargs: Any) -> Any:
        calls.append((settings, kwargs))
        return Success(SimpleNamespace(run=lambda: 24))
    monkeypatch.setattr(command, "make_farm_session", make)
    monkeypatch.setattr(runtime, "is_elevated", lambda: True)
    return calls


def _argv(files: Files, *more: str) -> list[str]:
    return ["--map", str(files.settings.map_csv), "--profile", str(files.settings.profile), *more]


def test_the_command_starts_an_unattended_run_and_gives_its_code(files: Files, started):
    looked_at = time.time()
    assert command.main(_argv(files, "--looked-at", repr(looked_at), "--minutes", "3")) == 24
    [(settings, kwargs)] = started
    assert settings.focus is None and settings.unattended and settings.looked_at == looked_at and settings.farm_file == files.farm_file
    assert (settings.minutes, settings.laps) == (3.0, None) and settings.out.parent == command.RUNS
    assert kwargs["capture_running"] is False and kwargs["sigint"] is True


def test_a_crash_is_7(files: Files, started, monkeypatch, capsys):
    """Not Python's 1, which is the code of a lost link."""
    def crash() -> int:
        raise RuntimeError("wiring")
    monkeypatch.setattr(command, "make_farm_session", lambda *args, **kwargs: Success(SimpleNamespace(run=crash)))
    assert command.main(_argv(files, "--looked-at", "1")) == 7 and "wiring" in capsys.readouterr().err

    def broken(*args: Any, **kwargs: Any) -> Any:  # before there is a session: an import inside, for example
        raise ImportError("no solver")
    monkeypatch.setattr(command, "make_farm_session", broken)
    assert command.main(_argv(files, "--looked-at", "1")) == 7 and "no solver" in capsys.readouterr().err


def test_only_the_switch_makes_it_a_watched_run(files: Files, started, capsys):
    assert command.main(_argv(files, "--watched")) == 24
    [(settings, _)] = started
    assert not settings.unattended and settings.looked_at is None
    assert settings.focus == "manual" and "title bar of the game" in capsys.readouterr().out  # no Alt+Tab, whatever the profile says


@pytest.mark.parametrize("more", [
    [], ["--looked-at", "1", "--watched"], ["--looked-at", "nan"], ["--looked-at", "1", "--laps", "0"], ["--looked-at", "1", "--minutes", "0"],
    ["--looked-at", "1", "--minutes", "nan"], ["--looked-at", "1", "--seed", "-1"],
    ["--looked-at", "1", "--map", "."]])
def test_wrong_arguments_are_refused_with_2(files: Files, started, more, capsys):
    assert command.main(_argv(files, *more)) == 2 and started == []


def test_without_administrator_rights_nothing_starts(files: Files, started, monkeypatch, capsys):
    monkeypatch.setattr(runtime, "is_elevated", lambda: False)
    assert command.main(_argv(files, "--looked-at", "1")) == 11 and started == []


def test_a_refused_start_is_5_and_one_line(files: Files, started, monkeypatch, capsys):
    monkeypatch.setattr(command, "make_farm_session", lambda *args, **kwargs: Failure("no plan"))
    assert command.main(_argv(files, "--looked-at", "1")) == 5
    assert capsys.readouterr().err == "error: no plan\n"
    files.settings.profile.unlink()
    assert command.main(_argv(files, "--looked-at", "1")) == 5
