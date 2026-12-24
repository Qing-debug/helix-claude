"""The ends of a whole farm run that no other test shows (DES-B6a, unit 6), as Hong farms: on a map without farm points
(H260). The other ends are the `SCRIPTS` of the simulator (`test_farm_sim_runs.py`)."""
import random
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from returns.pipeline import is_successful
from returns.result import Failure
from test_farm_sim_runs import FIXTURES, _files

from src.farm.needs_look import read_needs_look
from src.farm.plan import farm_path_for
from src.farm.safety import StopCause
from src.farm.session import FarmParts
from src.farm.sim import run as sim_run
from src.farm.sim.judge import End
from src.farm.sim.run import SimFarm
from src.farm.sim.script import EVENT_S, Script
from src.farm.start import refuse_start
from src.input import link_repair
from src.input.link import InputError
from src.input.protocol import Key
from src.route import session


@pytest.fixture
def sounds(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """The end sounds, which are what calls Hong."""
    heard: list[str] = []
    monkeypatch.setattr(sim_run, "FarmParts",
                        lambda **parts: FarmParts(**{**parts, "end_sound": lambda: heard.append("sound")}))
    return heard


def _farm(folder: Path, start: Callable[[SimFarm], None], end: End, seed: int = 1) -> tuple[SimFarm, list[str]]:
    """The run, and whether each call to the board pressed or released, in order."""
    csv, profile = _files(folder)
    farm_path_for(csv, "kanna").unlink()
    farm = SimFarm(csv, profile, out=folder / "run", state_dir=folder / "state", minutes=4.0, seed=seed,
                   script=Script("", start, end), terrain=FIXTURES / "ff2_terrain.json").build().unwrap()
    told: list[str] = []
    play, release = farm.link.play, farm.link.release_all
    farm.link.play = lambda steps: (told.append("play"), play(steps))[1]  # type: ignore[method-assign]
    farm.link.release_all = lambda: (told.append("release"), release())[1]  # type: ignore[method-assign]
    return farm, told


def _safety(farm: SimFarm) -> Any:
    extras: Any = farm.session and farm.session._extras
    return extras._cfg.safety


def _her_dot_is_gone(farm: SimFarm) -> None:
    run: Any = farm.session
    make = run._make_positions

    def positions(shared: Any) -> Any:
        source = make(shared)
        farm.at(EVENT_S, lambda: setattr(source, "miss_p", 1.0))
        return source
    run._make_positions = positions


def _agent_stops(farm: SimFarm) -> None:
    (farm.state_dir / "stop_now").touch()


def _dies_as_the_time_is_up(farm: SimFarm) -> None:
    farm.stop("timer")
    farm.world.hp = 0.0


def _at(seconds: float, act: Callable[[SimFarm], object]) -> Callable[[SimFarm], None]:
    return lambda farm: farm.at(seconds, lambda: act(farm))


@pytest.mark.parametrize(("start", "end"), [
    pytest.param(_at(EVENT_S, lambda farm: setattr(farm.world, "lock_until_ns", 10**18)), End(13, "unreached"),
                 id="no key does anything"),
    pytest.param(_at(EVENT_S, lambda farm: setattr(farm.world.sim, "position_at", lambda t_ns: (80.0, 5.0))),
                 End(10, "off_map"), id="she stands off every platform"),
    pytest.param(_her_dot_is_gone, End(12, "bad_minimap"), id="her dot is not on the minimap"),
    pytest.param(_at(EVENT_S, lambda farm: setattr(farm.huds[0], "latest", lambda: 1 / 0)), End(7, "error"),
                 id="the engine breaks"),
    pytest.param(_at(EVENT_S, _agent_stops), End(0, "stopped", "agent"), id="an agent stops the walk"),
    pytest.param(_at(1.0, _agent_stops), End(0, "cancelled", "agent"), id="an agent stops the start checks"),
    pytest.param(_at(EVENT_S, _dies_as_the_time_is_up), End(0, "stopped", "timer"), id="she dies as the time is up"),
])
def test_an_end_that_calls_somebody(tmp_path: Path, sounds: list[str], start: Callable[[SimFarm], None], end: End):
    farm, told = _farm(tmp_path, start, end)
    during: list[Any] = []
    farm.at(0.5, lambda: during.append(read_needs_look(farm.state_dir)))
    farm.go()
    assert during[0].state == "running"  # a run that is cut off blocks the next start too
    (verdict,) = farm.verdicts()  # exit, reason, source, note, and no key after a stop
    assert verdict.result == "PASS", verdict
    assert told[-1] == "release" and sounds == ["sound"]
    assert not is_successful(refuse_start(unattended=False, looked_at=None, state_dir=farm.state_dir))


def test_a_link_lost_in_the_start_checks_leaves_no_key_down(tmp_path: Path, sounds: list[str]):
    """Neither the walker nor the engine is there yet: the check itself ends the run."""
    farm, _ = _farm(tmp_path, _at(2.0, lambda farm: farm.link.fail_next.extend([InputError.LINK_LOST] * 9)), End(24, "no_focus"))
    assert farm.go() == 24
    stop = farm.facts().stop
    assert stop["reason"] == "no_focus" and stop["link_repair"] == {"tapped": ["RIGHT"], "left": [], "why": None}
    assert farm.link.sent[-1][1] == (Key.RIGHT,) and sounds == ["sound"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="B6a-6 F1: no alarm, the note is taken away and the next start is free")
@pytest.mark.parametrize("cause", ["other_player", "timer"])
def test_keys_that_stay_down_call_somebody_whatever_ended_the_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                                  sounds: list[str], cause: str):
    """The link breaks for good in a key press, and in that moment comes a cause after which a run may start again by
    itself. Windows keeps the key down, so she walks on or attacks until a person presses it."""
    monkeypatch.setattr(link_repair, "LIFT_LIMIT_S", 0.01)  # of real time: the simulated sleep takes none

    def break_off(farm: SimFarm) -> None:
        play = farm.link.play

        def lost(steps: Any) -> Any:
            if cause == "other_player":
                _safety(farm).report(StopCause.OTHER_PLAYER, "Another player is on the map.")
            elif any(step.mask & (Key.C | Key.D | Key.F) for step in steps):  # in the walker's own press it is link_down
                farm.stop("timer")
            else:
                return play(steps)
            return Failure(InputError.LINK_LOST)
        farm.link.play = lost  # type: ignore[method-assign]
        farm.link.connect = lambda timeout_s=30.0: Failure("gone")  # type: ignore[method-assign]
    farm, _ = _farm(tmp_path, _at(EVENT_S, break_off), End(0, ""))
    farm.go()
    stop = farm.facts().stop
    if not (stop["trigger_source"] == cause and stop["link_repair"]["left"]):
        raise RuntimeError(f"not the case this test is about: {stop}")
    assert "Press and release each of them once" in str(read_needs_look(farm.state_dir))
    assert sounds == ["sound"]


@pytest.mark.xfail(strict=True, raises=AssertionError, reason="B6a-6 F2: it is taken for a crash and blocks the next start")
def test_ctrl_c_while_it_connects_is_a_persons_stop(tmp_path: Path, sounds: list[str]):
    """F12 and Ctrl+C are listened for only once the board is connected; until then Ctrl+C raises."""
    farm, _ = _farm(tmp_path, lambda farm: None, End(0, "cancelled"))

    def connect(timeout_s: float = 30.0) -> Any:
        raise KeyboardInterrupt
    farm.link.connect = connect  # type: ignore[method-assign]
    try:
        farm.go()
    except KeyboardInterrupt:
        pass
    assert read_needs_look(farm.state_dir) is None and not sounds


RUNS = 8


def test_no_key_after_the_first_of_three_alarms_at_any_moment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(session, "_git_head", lambda: None)  # a child process in every run
    rng = random.Random(11)
    for i in range(RUNS):
        alarms = [(rng.uniform(0.0, 40.0), rng.choice([*StopCause, "hotkey", "timer", "agent"])) for _ in range(3)]

        def begin(farm: SimFarm, alarms=alarms) -> None:
            for at_s, what in alarms:
                if isinstance(what, StopCause):
                    farm.at(at_s, lambda what=what: _safety(farm).report(what, "made up"))
                else:
                    farm.at(at_s, lambda what=what: _agent_stops(farm) if what == "agent" else farm.stop(what))
        folder = tmp_path / str(i)
        folder.mkdir()
        farm, told = _farm(folder, begin, End(0, ""), seed=i + 1)
        farm.go()
        facts = farm.facts()
        assert facts.trigger_ns is not None, (i, alarms)
        late = [sent_ns for sent_ns, _ in facts.sent if sent_ns >= facts.trigger_ns]
        assert not late and told[-1] == "release", (i, alarms, facts.stop)
