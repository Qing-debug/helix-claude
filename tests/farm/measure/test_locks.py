"""M6 on the simulator: `FarmLink` loses every key sent in the lock of the last cast. The world's kit has the true locks, the
plan's kit does not know them. No key, no window."""
import argparse
import dataclasses
import json
from pathlib import Path
from typing import Any

import pytest
from fakes import active, kit
from test_farm_extras import _no_sound  # noqa: F401  # pyright: ignore[reportUnusedImport]
from test_farm_session import Files
from test_measure_tool import S, Measured, _argv, elevated, simulated  # noqa: F401  # pyright: ignore[reportUnusedImport]

from src.classes.kit import Role, SkillKind
from src.classes.moves import SideKind
from src.farm.measure import cli, locks
from src.farm.measure.toolkit import Tool
from src.input.link import InputError
from src.input.protocol import Key
from src.profile.active_kit import ActiveSkill

STRIKE = dataclasses.replace(active("strike", role=Role.FILLER), key=Key.S)
OTHER = dataclasses.replace(active("other", cooldown_s=8.0), key=Key.D)
ONI = dataclasses.replace(active("oni", SkillKind.KEEP_UP, Role.SETUP, cooldown_s=60.0, duration_s=55.0), key=Key.F)


def _true_locks(world: Any, locks_ms: dict[ActiveSkill, int]) -> None:
    world._kit = kit(*(dataclasses.replace(skill, lock_ms=ms) for skill, ms in locks_ms.items()))
    world._by_key = {skill.key: skill for skill in world._kit.skills}


class Locked(Measured):
    """`written` is the result file's content."""

    def __init__(self, tmp_path: Path, locks_ms: dict[ActiveSkill, int], *, skills: list[str] | None = None,
                 trials: int | None = None, change: Any = lambda run, tool: None) -> None:
        def body(tool: Tool) -> None:
            tool.parts = dataclasses.replace(tool.parts, kit=kit(*locks_ms))
            change(self, tool)
            results = cli.Results(tmp_path / "m6.json", {})
            locks._run(tool, results, argparse.Namespace(skills=skills, trials=trials))
            results.finish()
        super().__init__(tmp_path, body)
        _true_locks(self.world, locks_ms)
        assert self.go() == 0 and not self.cut, self.lines
        self.written = json.loads((tmp_path / "m6.json").read_text(encoding="utf-8"))
        self.found = self.written["results"]
        sends = [i for i, what in enumerate(self.order) if what == "send"]
        unasked = [i for i in sends if self.order[i - 1] != "ask"]  # a potion: the question itself presses it
        assert len(sends) > len(unasked) == len(self.records("drink"))
        assert not [cast for cast in self.world.casts if cast.wasted]  # a cast that does nothing would have no lock


@pytest.mark.parametrize(("true_ms", "side"), [(0, None), (330, None), (640, None), (1190, None), (640, SideKind.NONE)])
def test_lock_found_within_100_ms(tmp_path: Path, true_ms, side):
    def change(run: Locked, tool: Tool) -> None:
        if side is not None:  # a class with no side move: the step is a walk
            tool._rg.params = dataclasses.replace(tool._rg.params, side_kind=side)
    run = Locked(tmp_path, {STRIKE: true_ms}, change=change)
    found = run.found["strike"]
    assert 0 <= found["lock_ms"] - true_ms <= 100, found
    assert [trial["moved"] for trial in found["trials"]] == [trial["delay_ms"] >= true_ms for trial in found["trials"]]
    assert len(found["trials"]) == 12
    if true_ms:
        assert found["why"] is None and run.written["lines"][0].startswith(f"strike: lock_ms={found['lock_ms']}  # M6 ")
    else:  # a key that does nothing looks the same
        assert "its key did nothing" in found["why"] and run.written["lines"] == []


def test_lock_over_1500_is_marked(tmp_path: Path):
    """And the next skill is measured all the same, each cast only when it can be cast again."""
    run = Locked(tmp_path, {OTHER: 330, STRIKE: 1600})
    assert list(run.found) == ["strike", "other"]
    assert run.found["strike"]["over_1500"] and run.found["strike"]["lock_ms"] is None
    assert len(run.found["strike"]["trials"]) == 2  # one alone could be a step that the game missed
    assert not run.found["other"]["over_1500"] and 330 <= run.found["other"]["lock_ms"] <= 430
    assert len(run.written["lines"]) == 1


def _after_a_cast(what: str, casts: range) -> Any:
    """For `Locked`: it happens right after each of these casts, counted from 1. The third is the first one whose step comes
    in a lock of 640 ms."""
    def change(run: Locked, tool: Tool) -> None:
        cast, count = tool.parts.run.layer.cast, iter(range(1, 1000))

        def then(*args: Any, **more: Any) -> Any:
            got = cast(*args, **more)
            if next(count) in casts:
                if what == "drink":
                    run.world.hp = 0.3
                elif what == "knock":  # by a monster
                    run.world.sim.knockback(6.0, run.clock.now_ns())
                elif what == "dead":  # from the next cast on it does nothing
                    _true_locks(run.world, {STRIKE: 0})
                elif what == "missed":  # the game loses the step of this trial
                    run.world.lock_until_ns += 1_200_000_000
                else:
                    run.link.fail_next = [InputError.WRITE_FAILED]
            return got
        tool.parts.run.layer.cast = then  # pyright: ignore[reportAttributeAccessIssue]
    return change


@pytest.mark.parametrize(("what", "cast"), [("drink", 1), ("knock", 3), ("refusal", 3)])
def test_void_trial_after_a_drink_is_repeated(tmp_path: Path, what, cast):
    run = Locked(tmp_path, {STRIKE: 640}, change=_after_a_cast(what, range(cast, cast + 1)))
    found = run.found["strike"]
    assert 640 <= found["lock_ms"] <= 740 and len(found["trials"]) == 12
    assert len(run.world.casts) == 13
    assert len(run.records("drink")) == (what == "drink")


@pytest.mark.parametrize(("what", "cast", "true_ms", "wrong"), [("dead", 3, 640, range(300, 640)),
                                                                ("missed", 2, 330, range(750, 900))])
def test_a_wrong_lock_time_is_in_doubt(tmp_path: Path, what, cast, true_ms, wrong):
    """Casts that stop working make it too short, a step that the game loses too long. In both, five of five step."""
    run = Locked(tmp_path, {STRIKE: true_ms}, change=_after_a_cast(what, range(cast, cast + 1)))
    found = run.found["strike"]
    assert found["lock_ms"] in wrong and "measure again" in found["why"] and run.written["lines"] == []


def test_a_skill_whose_trials_all_fail_is_given_up(tmp_path: Path):
    run = Locked(tmp_path, {STRIKE: 640}, change=_after_a_cast("knock", range(1, 1000)))
    found = run.found["strike"]
    assert found["lock_ms"] is None and not found["over_1500"] and "something else moved her" in found["why"]
    assert len(found["trials"]) == 2 and len(run.world.casts) == 2 + 6 and run.written["lines"] == []


def test_a_needed_summon_is_cast_first(tmp_path: Path):
    order = dataclasses.replace(active("order", cooldown_s=12.0, needs=("oni",)), key=Key.D)
    oni = dataclasses.replace(ONI, duration_s=43.8)  # still out when the fourth cast is due, gone while she stands still for it
    run = Locked(tmp_path, {order: 640, oni: 900}, skills=["order"])
    casts = [cast.skill_id for cast in run.world.casts]
    assert casts[0] == "oni" and casts.count("order") == 12 and casts.count("oni") >= 3  # again when she has gone
    assert list(run.found) == ["order"] and 640 <= run.found["order"]["lock_ms"] <= 740


@pytest.mark.parametrize(("true_ms", "lock_ms", "delays"), [(330, 900, [900, 900, 900]), (0, 900, [900, 900, 900]),
                                                            (980, 1000, [900, 1000, 1000, 1000])])
def test_a_check_of_the_lock_time_in_use(tmp_path: Path, true_ms, lock_ms, delays):
    found = Locked(tmp_path, {STRIKE: true_ms}, trials=4).found["strike"]
    assert found["lock_ms"] == lock_ms and [trial["delay_ms"] for trial in found["trials"][:-1]] == delays
    assert found["trials"][-1]["delay_ms"] < 100 and (found["why"] is None) == (true_ms > 0)  # a key that does nothing


def test_what_cannot_be_measured_says_why(tmp_path: Path):
    up = dataclasses.replace(STRIKE, skill=dataclasses.replace(STRIKE.skill, arrow="up"))

    def change(run: Locked, tool: Tool) -> None:  # a portal at the place where she would hold Up
        spot = tool.side_spot()
        assert spot is not None
        tool.farm = dataclasses.replace(tool.farm, portals=(spot.minimap_position,))
    run = Locked(tmp_path, {up: 640}, skills=["strike", "gone"], change=change)
    assert "beside a portal" in run.found["strike"]["why"] and "not among the active skills" in run.found["gone"]["why"]
    assert run.world.casts == [] and run.written["lines"] == []


@pytest.mark.usefixtures("elevated")
@pytest.mark.parametrize("whole", [True, False])
def test_results_are_kept_when_the_time_ends(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, whole):
    """The whole command, to its end and cut by the time limit in its second skill."""
    files = Files(tmp_path, keys={"soul_shatter_icon": Key.S, "evils_end": Key.D})
    _true_locks(files.world, {STRIKE: 640, OTHER: 330})
    simulated(files, monkeypatch)
    if not whole:
        files.clock.at(files.clock.now_ns() + 72 * S, lambda: files.session.stop("timer"))  # pyright: ignore[reportOptionalMemberAccess]
    assert cli.main(locks.WHAT, _argv(files, "--looked-at", "1", "--out", str(files.out))) == 0
    assert files.stop_json()["reason"] == ("plan_done" if whole else "stopped")
    written = json.loads((files.out / "measure_M6.json").read_text(encoding="utf-8"))
    assert written["complete"] is whole and list(written["results"]) == ["soul_shatter_icon", "evils_end"][:1 + whole]
    assert len(written["lines"]) == 1 + whole and 640 <= written["results"]["soul_shatter_icon"]["lock_ms"] <= 740


@pytest.mark.usefixtures("elevated")
def test_a_watched_run_on_a_map_without_farm_points(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    files = Files(tmp_path, keys={"soul_shatter_icon": Key.S})
    _true_locks(files.world, {STRIKE: 640})
    files.farm_file.unlink()
    simulated(files, monkeypatch)
    assert cli.main(locks.WHAT, _argv(files, "--watched", "--out", str(files.out))) == 0, files.lines
    farm = json.loads((files.out / "session.json").read_text(encoding="utf-8"))["farm"]
    assert farm["watched"] and farm["after_move_skill"] and files.stop_json()["reason"] == "plan_done"
    written = json.loads((files.out / "measure_M6.json").read_text(encoding="utf-8"))
    assert written["complete"] and 640 <= written["results"]["soul_shatter_icon"]["lock_ms"] <= 740
    assert [cast.skill_id for cast in files.world.casts] == ["strike"] * 12  # no attack after a teleport: only the trials


@pytest.mark.usefixtures("elevated")
@pytest.mark.parametrize("more", [["--trials", "1"], ["--trials", "x"], ["--skills", "a,,b"]])
def test_wrong_arguments(tmp_path: Path, more):
    assert cli.main(locks.WHAT, _argv(Files(tmp_path), "--looked-at", "1", *more)) == 2
