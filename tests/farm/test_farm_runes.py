"""Whole farm runs with the real rune part (full-bot spec DES-B5b 2.5 and 2.6, unit V4): `farm_rune_extras`, the real trip
with its walks and its wait for a closed panel, the real engine and session, on the farm simulator. The watch, the
pictures and the models are stand-ins, and a round at the rune is a script; the round itself is played in V5's runs."""

import dataclasses
import json
import random
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from returns.result import Result, Success
from test_farm_extras import Run

import src.rune_solver.run as rune_run
from src.farm import engine
from src.farm.status import Mode
from src.input.protocol import Key, Step
from src.route import session
from src.rune_solver import trip
from src.rune_solver.attempt_log import AttemptOutcome as O
from src.rune_solver.hooks import RuneHooks
from src.rune_solver.trip import RoundResult, RuneTrip
from src.rune_solver.watch import RuneSighting

S = 1_000_000_000
RUNE = (113, 57)  # over the ground she starts on
NOWHERE = (150, 5)  # in the air: no platform under it that she could walk to


class Seen:
    """In place of `RuneWatch`: a rune at `pos` from second 1 on, looked at once a second, until `gone`."""

    absent_looks = 3

    def __init__(self, clock: Any, pos: tuple[int, int]) -> None:
        self.clock, self.pos, self.gone, self.error = clock, pos, False, None

    def latest(self) -> RuneSighting | None:
        now_s = self.clock.now_ns() // S
        if now_s < 1:
            return None
        return RuneSighting(1, self.pos, S, now_s * S, not self.gone, 3 if self.gone else 0, None)

    def sightings(self) -> tuple[RuneSighting, ...]:
        seen = self.latest()
        return () if seen is None else (seen,)

    def fault(self) -> str | None:
        return self.error

    def start(self) -> None:
        pass

    stop = start


class RuneRun(Run):
    """A farm run of one lap with a rune. `rounds` holds what each round at the rune does: a call that gives its outcome
    (the last one again); None = the real round. The panel shows in the pictures while `panel_until_ns` is ahead."""

    def __init__(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, rounds: list[Any] | None, pos=RUNE,
                 **numbers: float) -> None:
        super().__init__(tmp_path)
        self.profile = dataclasses.replace(self.profile, rune=numbers)  # the rune policy's
        self.rounds, self.ended_ns, self.panel_until_ns = rounds, [], 0
        self.watch = Seen(self.clock, pos)
        self.loads: list[str] = []
        find = lambda frame: Success((1, 1, 9, 9) if self.clock.now_ns() < self.panel_until_ns else None)  # noqa: E731
        icon = SimpleNamespace(locate=lambda frame: Success((0, 0)))
        for name, made in {
                "_load_locator": lambda: self._loaded("icon", icon), "_load_character": lambda: self._loaded("dot", icon),
                "_load_detectors": lambda: self._loaded("models", (SimpleNamespace(find=find), object())),
                "_warm_up": lambda panel, arrow: Success(()), "_make_camera": object,
                "_start_capture": None,  # calling it is an error: the pictures come from somebody else
                "_make_frames": lambda camera: SimpleNamespace(
                    full_frame=lambda: Success((np.zeros((4, 4, 3), np.uint8), self.clock.now_ns()))),
                "_make_watch": lambda shared, locator, clock, character: self.watch}.items():
            monkeypatch.setattr(rune_run, name, made)
        if rounds is not None:
            monkeypatch.setattr(RuneTrip, "_round", lambda self_, state, lap, leg: self._round(state))
        monkeypatch.setattr(session, "_git_head", lambda: None)
        self.rune = rune_run.farm_rune_extras(self.out / "runes")
        self.rune.use_running_capture()  # as `make_farm_session` does when the app fills the shared picture
        assert self.loads == []  # the app builds the run on its window's thread

    def _loaded(self, name: str, what: Any) -> Result[Any, str]:
        self.loads.append(name)
        return Success(what)

    def _round(self, state: Any) -> RoundResult:
        assert self.rounds is not None
        self.clock.sleep(3.0)
        outcome = self.rounds[min(len(self.ended_ns), len(self.rounds) - 1)]()
        now = self.clock.now_ns()
        self.ended_ns.append(now)
        opened = outcome in (O.BAD_READ, O.SOLVED, O.FAILED)
        if self.panel_until_ns > now:
            state.panel = now  # as the real round leaves a panel that nobody answered
        return RoundResult(outcome, outcome in (O.SOLVED, O.FAILED), opened, opened, None, now, None, "")

    def keys_after(self, t_ns: int) -> list[tuple[int, Any]]:
        return [(sent, keys) for sent, keys in self.link.sent if sent > t_ns]


def solved(run: RuneRun) -> O:
    run.watch.gone = True
    return O.SOLVED


@pytest.mark.parametrize("ends, code, reason", [
    (O.NO_ROUTE, 14, "no_route"), (O.BAD_MINIMAP, 12, "bad_minimap"), (O.LINK_DOWN, 1, "link_down")])
def test_a_visit_that_ends_the_run_is_named_in_stop_json_and_sends_nothing_more(tmp_path, monkeypatch, ends, code, reason):
    run = RuneRun(tmp_path, monkeypatch, [lambda: ends])
    assert run.go() == code, run.lines
    stop = run.stop_json()
    assert (stop["reason"], stop["rune_ended_by"], stop["trigger_source"]) == (reason, ends.value, None)
    assert stop["rune_watch_fault"] is None and stop["rune_sightings"][0]["last_seen_ns"] > S
    assert json.loads((run.out / "session.json").read_text(encoding="utf-8"))["trips_dir"] == str(run.out / "runes")
    assert len(run.ended_ns) == 1 and run.keys_after(run.ended_ns[0]) == []


def test_a_rune_without_a_route_ends_the_run_with_14(tmp_path, monkeypatch):
    """The real round: no script."""
    run = RuneRun(tmp_path, monkeypatch, None, NOWHERE)
    assert run.go() == 14, run.lines
    assert run.stop_json()["reason"] == "no_route" and any("rune 1" in line for line in run.lines)


@pytest.mark.parametrize("ends", [O.FAILED, O.BAD_READ, O.GUARDED, O.UNREACHED, O.RUNE_GONE, O.SOLVED])
def test_after_every_other_end_the_farm_goes_on(tmp_path, monkeypatch, ends):
    run = RuneRun(tmp_path, monkeypatch, [lambda: solved(run) if ends is O.SOLVED else ends], visit_s=10.0)
    assert run.go() == 0, run.lines
    stop = run.stop_json()
    assert (stop["reason"], stop["rune_ended_by"]) == ("max_laps", None)
    visits = run.records("runevisit")
    assert visits[0]["outcome"] == ends.value and visits[0]["end_ns"] - visits[0]["t_ns"] < 15 * S
    assert any(Key.S in keys for _, keys in run.keys_after(run.ended_ns[-1]))  # she attacks again
    said = " ".join(run.lines)
    assert ("not solved in this visit" in said or "in this visit" in said or "is gone" in said) is (ends is not O.SOLVED)


def test_nothing_is_typed_into_a_panel_that_a_visit_leaves_open(tmp_path, monkeypatch):
    def left_open() -> O:
        run.panel_until_ns = run.clock.now_ns() + 6 * S
        return O.BAD_READ
    run = RuneRun(tmp_path, monkeypatch, [left_open], visit_s=1.0)
    assert run.go() == 0, run.lines
    after = run.keys_after(run.ended_ns[0])
    assert after and min(sent for sent, _ in after) > run.panel_until_ns


@pytest.mark.parametrize("runs", [16, pytest.param(150, marks=pytest.mark.slow)])
def test_no_key_begins_after_a_stop_at_any_moment_of_a_run_with_runes(tmp_path, monkeypatch, runs):
    """F12 at made-up moments: on the legs, in the round, in the wait for a closed panel, on the way to stop 1 and in the
    wait there. The run always ends as stopped, and the last thing the board hears is a release."""
    rng = random.Random(11)
    modes = set()
    for i in range(runs):
        folder = tmp_path / str(i)
        folder.mkdir()

        def ends() -> O:
            if rng.random() < 0.6:
                return solved(run)
            run.panel_until_ns = run.clock.now_ns() + 5 * S
            return O.BAD_READ
        run = RuneRun(folder, monkeypatch, [ends], visit_s=1.0)
        order: list[str] = []
        play, release = run.link.play, run.link.release_all

        def played(steps: list[Step], play=play, order=order) -> Any:
            order.append("play")
            return play(steps)

        def released(release=release, order=order) -> Any:
            order.append("release")
            return release()
        run.link.play, run.link.release_all = played, released  # pyright: ignore[reportAttributeAccessIssue]

        def f12(run=run) -> None:
            now = None if run.extras is None else run.extras._engine
            modes.add(None if now is None else (now.status().mode, now._target is not None))
            run.f12()
        run.at(rng.uniform(4.0, 25.0), f12)
        code = run.go()
        assert run.stop is not None
        trigger_ns = run.stop.trigger_ns
        if trigger_ns is None:  # the lap was over first
            continue
        stop = run.stop_json()
        assert (code, stop["trigger_source"]) == (0, "hotkey"), (i, run.lines)
        assert stop["reason"] in ("stopped", "cancelled")  # the second: just before the walk
        late = [sent for sent, _ in run.link.sent if sent > trigger_ns + 60_000_000]
        assert late == [] and order[-1] == "release", (i, trigger_ns, late)
    assert modes >= {(Mode.FARM, False), (Mode.RUNE, False), (Mode.FARM, True)}  # the last: on the way to stop 1, or there


def test_a_watch_that_fails_in_a_visit_ends_no_run_but_no_rune_is_visited_again(tmp_path, monkeypatch):
    def breaks() -> O:
        run.watch.error = "its thread has ended"
        return O.FAILED
    run = RuneRun(tmp_path, monkeypatch, [breaks], visit_s=1.0, laps_between=0)
    assert run.go() == 0, run.lines
    assert len(run.ended_ns) == 1 and run.stop_json()["rune_watch_fault"] == "its thread has ended"


def test_the_farms_wishes_and_an_early_stop_reach_the_trip(tmp_path, monkeypatch):
    run = RuneRun(tmp_path, monkeypatch, [lambda: O.RUNE_GONE])
    run.rune.on_stop()  # while the run was being built, before there was a trip
    run.go()
    hooks = run.rune._trip._hooks
    assert isinstance(hooks, RuneHooks) and hooks.interact_key is run.profile.interact_key
    assert run.rune._trip._stop.is_set()


def test_the_engine_and_the_trip_agree_on_what_ends_a_run():
    assert engine.ENDS_THE_RUN == trip.ENDS_THE_RUN  # two lists, because the engine must not load the solver
