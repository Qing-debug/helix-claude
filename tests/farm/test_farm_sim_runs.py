"""Whole farm runs in the simulator (DES-B2b 2.8, unit F6): the ordinary run, one run per script, and the judge itself.
Each run here is 0.3 to 2 s of real time."""
import dataclasses
from pathlib import Path
from typing import Any

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.classes.classes import Kanna
from src.classes.table import CLASS_TABLE, ClassData
from src.farm import engine, start
from src.farm.choose import ActionKind, choose
from src.farm.needs_look import read_needs_look
from src.farm.plan import csv_sha256, default_plan, farm_path_for, read_farm_file, save_farm_file
from src.farm.sim import run as sim_run
from src.farm.sim.judge import Facts, Verdict, judge_end, judge_order, judge_ordinary
from src.farm.sim.link import FarmLink
from src.farm.sim.run import SimFarm
from src.farm.sim.script import SCRIPTS
from src.farm.sim.world import FarmParams, FarmWorld
from src.gui.run_texts import endedText
from src.input import link_repair
from src.input.protocol import Key
from src.profile.active_kit import ActiveSkill
from src.profile.profile import new_profile, save_profile
from src.route import session
from src.route.walker import HookDid

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
KEYS = {"summon_oni": Key.A, "peacocks_plumage": Key.B, "order_spinning_strike": Key.C, "evils_end": Key.D,
        "soul_shatter_icon": Key.F}
SMALL = ('# minimap_size=162,82\nnodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,'
         'is_right_platform_edge\nblue_node,"(60, 60)",FALSE,FALSE,FALSE,FALSE\nblue_node,"(75, 60)",FALSE,FALSE,FALSE,FALSE\n')


def _files(folder: Path, text: str | None = None, class_key: str = "kanna", keys: dict[str, Key] = KEYS,
           attacks: int = 2) -> tuple[Path, Path]:
    """The CSV with its farm file, and the profile (level 53)."""
    csv = folder / "map.csv"
    csv.write_bytes((FIXTURES / "fossil_foundry_2.csv").read_bytes() if text is None else text.encode())
    stops = [node.minimap_position for node in session._load_route(csv, Kanna()).unwrap()[1]]
    plan = default_plan(csv.name, csv_sha256(csv), (162, 82), class_key, stops)
    plan = dataclasses.replace(plan, stops=tuple(
        dataclasses.replace(stop, attacks=attacks, face="left" if i % 2 else "right") for i, stop in enumerate(plan.stops)))
    assert is_successful(save_farm_file(plan, farm_path_for(csv, class_key)))
    profile = dataclasses.replace(new_profile(class_key, "test", 53).unwrap(), hp_key=Key.H, mp_key=Key.G, keys=keys)
    assert is_successful(save_profile(profile, folder / "test.json"))
    return csv, folder / "test.json"


def _run(folder: Path, minutes: float = 3.0, script: str | None = None, seed: int = 1, name: str = "run",
         files: tuple[Path, Path] | None = None, params: FarmParams = FarmParams()) -> SimFarm:
    csv, profile = files or _files(folder)
    ground = FIXTURES / "ff2_terrain.json" if files is None else None
    farm = SimFarm(csv, profile, out=folder / name, state_dir=folder / f"{name}-state", minutes=minutes, seed=seed,
                   script=None if script is None else SCRIPTS[script], terrain=ground, params=params).build().unwrap()
    farm.go()
    return farm


def _results(verdicts: list[Verdict]) -> dict[str, str]:
    return {verdict.check: verdict.result for verdict in verdicts}


@pytest.mark.parametrize("seed", [1, pytest.param(2, marks=pytest.mark.slow), pytest.param(3, marks=pytest.mark.slow)])
def test_thirty_minutes_pass(tmp_path: Path, seed: int):
    """Monsters hit and casts cost MP: without the potions she dies after a minute, or has no MP left after two."""
    params = FarmParams(hits_per_s=1.0, hp_per_hit=0.02, mp_per_cast=0.01)
    verdicts = _run(tmp_path, minutes=30.0, seed=seed, params=params).verdicts()
    assert _results(verdicts) == {"0": "PASS", "a": "PASS", "b": "PASS", "c": "PASS", "d": "not asked"}, verdicts


@pytest.mark.parametrize("longer_ms", [0, 250])
def test_without_a_farm_file_an_attack_follows_every_teleport(tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                              longer_ms: int):
    """H260. With a lock that is longer than Helix thinks, teleports get lost, and she goes on all the same."""
    csv, profile = _files(tmp_path)
    farm_path_for(csv, "kanna").unlink()
    real = FarmWorld._cast

    def cast(world: FarmWorld, skill: ActiveSkill, *args: Any) -> Any:
        return real(world, dataclasses.replace(skill, lock_ms=skill.lock_ms + longer_ms), *args)
    monkeypatch.setattr(FarmWorld, "_cast", cast)
    farm = _run(tmp_path, 5.0, files=(csv, profile))
    facts, results = farm.facts(), _results(farm.verdicts())
    assert (facts.code, facts.stop["trigger_source"]) == (0, "timer"), farm.verdicts()
    assert (facts.lost > 0) == (longer_ms > 0)
    if not longer_ms:
        assert (results["0"], results["c"]) == ("PASS", "PASS"), farm.verdicts()


def test_waves_are_asked_on_the_small_map(tmp_path: Path):
    farm = _run(tmp_path, files=_files(tmp_path, SMALL, attacks=1))
    assert set(_results(farm.verdicts()).values()) == {"PASS"}, farm.verdicts()
    facts = farm.facts()
    for missed, result in ((1, "PASS"), (2, "FAIL")):
        casts = [cast for cast in facts.casts if not 5 <= cast.refill < 5 + missed]
        assert _results(judge_ordinary(dataclasses.replace(facts, casts=casts)))["d"] == result


@pytest.mark.parametrize("name", sorted(SCRIPTS))
def test_every_script_ends_as_it_must(tmp_path: Path, name: str, monkeypatch: pytest.MonkeyPatch):
    sounds: list[str] = []
    monkeypatch.setattr(start, "play_end_sound", lambda: sounds.append(name))
    verdicts = _run(tmp_path, SCRIPTS[name].minutes, name).verdicts()
    assert not sounds  # a made-up run is silent also when it leaves a needs-a-look note
    assert all(verdict.result == "PASS" for verdict in verdicts), verdicts


def test_farm_file_problems_end_before_the_first_key(tmp_path: Path):
    """A safe spot that is no place of the map: `validate_farm` refuses it in the start checks (DES-B8, unit U5), and
    the window names it."""
    csv, profile = _files(tmp_path)
    farm_file = farm_path_for(csv, "kanna")
    plan = read_farm_file(farm_file, "kanna").unwrap()
    assert is_successful(save_farm_file(dataclasses.replace(plan, safe_spot=(1, 1)), farm_file))
    farm = _run(tmp_path, files=(csv, profile))
    facts = farm.facts()
    assert (facts.code, facts.stop["reason"]) == (5, "farm_file") and "(1, 1)" in facts.stop["detail"]
    assert facts.sent == [] and facts.casts == [] and not any(event.kind == "running" for event in farm.events)
    ended = farm.events[-1]
    said = endedText(ended.code, ended.text, farm.out, "", looks=facts.note, ran=False, auto=False)
    assert said == ("Could not start: The safe spot (1, 1) is not a point of the map file. Use the position of a point that is "
                    "in the file, or leave it out. Ask Claude to correct the farm points of this map.")


def test_a_class_that_only_walks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    kanna = CLASS_TABLE["kanna"]
    monkeypatch.setitem(CLASS_TABLE, "walker", ClassData("walker", "Walker", kanna.character, kanna.moves, ()))
    farm = _run(tmp_path, files=_files(tmp_path, class_key="walker", keys={}))
    assert _results(farm.verdicts())["0"] == "PASS" and "FAIL" not in _results(farm.verdicts()).values()

    def stands_still(engine_: Any, ev: Any) -> HookDid:  # from 60 s on: nothing else ends this run, she has no attack
        if engine_._clock.now_ns() < 60e9:
            return between_moves(engine_, ev)
        engine_._clock.sleep(0.2)
        return HookDid.HELD
    between_moves = engine.FarmEngine.between_moves
    monkeypatch.setattr(engine.FarmEngine, "between_moves", stands_still)
    stood = _run(tmp_path, name="stood", files=(farm.map_csv, farm.profile_file))
    assert "she reached no stop for" in stood.verdicts()[0].text


@pytest.mark.parametrize(("never", "failed"), [((ActionKind.CAST,), "0abc"), (("attack", "move_attack"), "0a")])
def test_the_judge_fails_an_engine_that_casts_too_little(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, never, failed):
    def lazy(*args: Any) -> Any:
        action = choose(*args)
        return None if action is not None and (action.kind in never or action.why in never) else action
    monkeypatch.setattr(engine, "choose", lazy)
    monkeypatch.setattr(engine, "NO_EXP_S", 1e9)  # else the run ends by itself, and check 0 fails for that alone
    results = _results(_run(tmp_path).verdicts())
    assert [check for check in "0abc" if results[check] == "FAIL"] == list(failed), results


def test_the_judge_fails_an_empty_log(tmp_path: Path):
    good = _run(tmp_path).facts()
    empty = dataclasses.replace(good, records=[], legs=[], laps=[], casts=[], sent=[], first_move_ns=None)
    assert set(_results(judge_ordinary(empty)).values()) == {"FAIL"}
    assert judge_order(empty).result == "FAIL"


def test_the_judge_sees_a_key_at_the_moment_of_the_stop(tmp_path: Path):
    farm = _run(tmp_path, script="hotkey")
    facts: Facts = farm.facts()
    assert facts.trigger_ns is not None and farm.script is not None
    late = dataclasses.replace(facts, sent=[*facts.sent, (facts.trigger_ns, (Key.F,))])
    assert "1 schedules began after the stop" in judge_end(late, farm.script.end).text


@pytest.mark.parametrize("change", ["once more", "another key", "none sent"])
def test_the_judge_allows_only_the_named_taps_after_a_lost_link(tmp_path: Path, change: str):
    farm = _run(tmp_path, SCRIPTS["link_down"].minutes, "link_down")
    facts: Facts = farm.facts()
    assert farm.script is not None and judge_end(facts, farm.script.end).result == "PASS"
    assert facts.stop["link_repair"]["tapped"]
    end_ns, keys = facts.sent[-1]
    sent = {"once more": [*facts.sent, (end_ns, keys)], "another key": [*facts.sent[:-1], (end_ns, (Key.F,))],
            "none sent": facts.sent[:-1]}[change]
    assert "schedules began after the stop" in judge_end(dataclasses.replace(facts, sent=sent), farm.script.end).text


def test_keys_that_nobody_could_lift_stand_in_the_note(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """The board is gone for good at night: the note is what Hong reads in the morning."""
    monkeypatch.setattr(link_repair, "LIFT_LIMIT_S", 0.01)  # of real time: the simulated sleep takes none
    monkeypatch.setattr(FarmLink, "connect", lambda self, timeout_s=30.0: Failure("gone") if self.plays else Success(None))
    farm = _run(tmp_path, SCRIPTS["link_down"].minutes, "link_down")
    assert farm.facts().stop["link_repair"]["tapped"] == []
    assert "Press and release each of them once" in str(read_needs_look(farm.state_dir))


def test_the_judge_sees_a_stop_that_comes_too_late(tmp_path: Path):
    farm = _run(tmp_path, script="hud_unreadable")
    facts = farm.facts()
    assert facts.trigger_ns is not None and farm.script is not None
    late = dataclasses.replace(facts, trigger_ns=facts.trigger_ns + 3_000_000_000)
    assert "the stop came at" in judge_end(late, farm.script.end).text


def test_same_seed_same_log(tmp_path: Path):
    logs = [(_run(tmp_path, 5.0, "storm", name=name).out / "farm.jsonl").read_bytes() for name in ("one", "two")]
    assert logs[0] == logs[1] and b'"release"' in logs[0]


def test_the_command(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    csv, profile = _files(tmp_path, SMALL, attacks=1)
    given = ["--map", str(csv), "--profile", str(profile), "--minutes", "2"]
    assert sim_run.main([*given, "--out", str(tmp_path / "a")]) == 0
    assert capsys.readouterr().out.count("PASS") == 5
    assert sim_run.main([*given, "--out", str(tmp_path / "b"), "--script", "no_exp"]) == 1  # 2 minutes are too short for it
    assert "FAIL  e: exit 0, stopped, expected 25, no_exp" in capsys.readouterr().out
