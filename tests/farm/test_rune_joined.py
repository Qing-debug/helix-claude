"""Whole farm runs with the real rune part from the sighting to the solve (DES-B5b, unit V5), as Hong farms: on a map
without farm points (H260). Real are the engine, the session, `RuneRunExtras`, the trip with its rounds, the judging and
the watch's looks; made up are the game around the rune (`Game`), what the two models read, and the spinning arrow.
The ends that `test_farm_runes.py` shows with a scripted round are not repeated here."""
import dataclasses
import json
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from returns.result import Success
from test_farm_sim_runs import FIXTURES, _files

import src.rune_solver.run as rune_run
from src.farm.plan import farm_path_for
from src.farm.sim import run as sim_run
from src.farm.sim.judge import End, judge_end, read_lines
from src.farm.sim.link import FarmLink
from src.farm.sim.run import SimFarm
from src.input.link import InputError
from src.input.protocol import Key
from src.route import session
from src.route.sim.link import read_of
from src.rune_solver import solve, trip
from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.attempt_log import ATTEMPTS_FILE
from src.rune_solver.spawn import RuneMatch
from src.rune_solver.watch import RuneWatch

S = 1_000_000_000
ICON = (113, 57)  # over the ground at (113, 60)
SHOWN_S = 20.0  # she farms by then
PANEL = (40, 20, 160, 60)
ARROWS = {Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT}
#   what the panels show, one after the other; the second arrow spins
ANSWERS = [(Key.UP, Key.LEFT, Key.DOWN, Key.RIGHT), (Key.DOWN, Key.LEFT, Key.DOWN, Key.RIGHT),
           (Key.LEFT, Key.LEFT, Key.UP, Key.UP), (Key.RIGHT, Key.LEFT, Key.LEFT, Key.DOWN)]


class Watch(RuneWatch):
    """The real watch, whose looks are events of the run's clock and not a thread."""

    def start(self) -> None:
        self._clock.every(S, self.look)  # type: ignore[attr-defined]

    def stop(self) -> None:
        self._clock.cancel(self.look)  # type: ignore[attr-defined]


class Link(FarmLink):
    game: "Game"

    def _apply(self, presses: list[Any], t_end: int) -> None:
        keys = tuple(press.key for press in presses)
        if self._ended_ns is None and self.game.takes(keys, t_end):
            self.sent.append((self._sent_ns, keys))
        else:
            super()._apply(presses, t_end)


class Game:
    """One run and the rune in it. The interact key opens the panel for 10 s when she stands at the rune; the arrow keys go
    into an open panel and move nobody. The first `wrong` answers are wrong. `reads`: how many arrows the model finds."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch, *, wrong: int = 0, reads: int = 4,
                 minutes: float = 3.0) -> None:
        self.wrong, self.reads = wrong, reads
        self.here = False
        self.gone_ns: int | None = None
        self.panel = (0, 0)
        self.opened: list[int] = []
        self.answers: list[tuple[int, tuple[Key, ...]]] = []
        self.typed: list[tuple[Key, ...]] = []  # arrow keys that were no answer and went into the open panel
        self.avoided: list[int] = []  # how many failed answers each attempt was told
        self.told: list[str] = []
        spin = SimpleNamespace(name="made up", solve=lambda series: Success(Arrow.LEFT))
        character = SimpleNamespace(locate=lambda frame: Success((int(frame[0, 0, 0]), int(frame[0, 0, 1]))))
        rune = SimpleNamespace(locate_all=lambda frame: Success((RuneMatch(ICON, 1.0),) if frame[0, 0, 2] else ()))
        models = (SimpleNamespace(find=lambda frame: Success(PANEL if frame.any() else None)),
                  SimpleNamespace(boxes=lambda crop: Success(self._boxes())))
        real = solve.attempt

        def attempt(*args: Any, **kwargs: Any) -> Any:
            self.avoided.append(len(kwargs["avoid"]))
            return real(*args, **kwargs)
        for place, name, made in (
                (rune_run, "_load_locator", lambda: Success(rune)), (rune_run, "_load_character", lambda: Success(character)),
                (rune_run, "_load_detectors", lambda: Success(models)),
                (rune_run, "_warm_up", lambda panel, arrow: Success(())), (rune_run, "_make_camera", object),
                (rune_run, "_make_frames", lambda camera: SimpleNamespace(full_frame=self._full_frame, burst=self._burst)),
                (rune_run, "_make_watch", self._watch), (rune_run, "shipped_solver", lambda: spin),
                (trip, "attempt", attempt), (session, "_git_head", lambda: None), (sim_run, "FarmLink", Link),
                (sim_run, "SimRune", lambda world: rune_run.farm_rune_extras(folder / "run" / "runes"))):
            monkeypatch.setattr(place, name, made)
        csv, profile = _files(folder)
        farm_path_for(csv, "kanna").unlink()
        self.farm = SimFarm(csv, profile, out=folder / "run", state_dir=folder / "state", minutes=minutes,
                            terrain=FIXTURES / "ff2_terrain.json").build().unwrap()
        self.clock, self.world, self.link = self.farm.clock, self.farm.world, self.farm.link
        self.link.game = self  # type: ignore[attr-defined]
        play, release = self.link.play, self.link.release_all
        self.link.play = lambda steps: (self.told.append("play"), play(steps))[1]  # type: ignore[method-assign]
        self.link.release_all = lambda: (self.told.append("release"), release())[1]  # type: ignore[method-assign]
        self.farm.at(SHOWN_S, lambda: setattr(self, "here", True))

    # --- what Helix sees

    def _watch(self, shared: Any, locator: Any, clock: Any, character: Any) -> Watch:
        def picture() -> None:
            x, y = read_of(self.world.sim.position_at(clock.now_ns()), self.world.sim.params)
            hidden = not self._is_there() or max(abs(x - ICON[0]), abs(y - 3 - ICON[1])) <= 5  # under her own dot
            frame = np.zeros((82, 162, 3), np.uint8)
            frame[0, 0] = x, y - 3, not hidden
            shared.minimap_frame = frame
        clock.every(40_000_000, picture)
        return Watch(shared, locator, clock, dot=lambda frame: character.locate(frame).unwrap())

    def _is_there(self) -> bool:
        return self.here and (self.gone_ns is None or self.clock.now_ns() < self.gone_ns)

    def _is_open(self, t_ns: int) -> bool:
        return self.panel[0] <= t_ns < self.panel[1]

    def _full_frame(self) -> Any:
        self.clock.sleep(0.01)
        now = self.clock.now_ns()
        return Success((np.full((100, 200, 3), self._is_open(now), np.uint8), now))

    def _burst(self, region: tuple[int, int, int, int], seconds: float) -> Any:
        x1, y1, x2, y2 = region
        frames = []
        for i in range(3):
            self.clock.sleep(seconds / 3)
            frames.append((np.full((y2 - y1, x2 - x1, 3), i, np.uint8), self.clock.now_ns()))
        return Success(tuple(frames))

    def _boxes(self) -> tuple[ArrowBox, ...]:
        shown = [Arrow[key.name] for key in ANSWERS[(len(self.opened) - 1) % 4]]
        shown[1] = Arrow.SPINNING
        return tuple(ArrowBox(arrow, 0.9, (5.0 + 28 * i, 10.0, 25.0 + 28 * i, 30.0))
                     for i, arrow in enumerate(shown[:self.reads]))

    # --- what the keys do

    def takes(self, keys: tuple[Key, ...], t_ns: int) -> bool:
        if keys == (Key.SPACE,) and self._is_there() and t_ns >= self.world.lock_until_ns:
            x, y = self.world.sim.position_at(t_ns)
            if abs(x - ICON[0]) <= 7.5 and abs(y - ICON[1] - 3) <= 3:
                self.opened.append(t_ns)
                self.panel = (t_ns + S // 5, t_ns + S // 5 + 10 * S)
        if self.link._back or not (self._is_open(t_ns) and ARROWS & set(keys)):  # back: the taps that lift keys
            return False
        if len(keys) == 4:
            self.answers.append((t_ns, keys))
            self.panel = (self.panel[0], t_ns + 3 * S // 10)
            if len(self.answers) > self.wrong:
                self.gone_ns = t_ns + S // 2
        else:
            self.typed.append(keys)
        return True

    # --- the run and what it left

    def go(self) -> int:
        code = self.farm.go()
        assert self.typed == []  # whatever happens: no arrow key goes into an open panel, but an answer
        # after a lost link one tap of each key that may be down is the last thing, else a release
        assert self.told[-1] == ("play" if self.stop().get("link_repair", {}).get("tapped") else "release")
        return code

    def lines(self, name: str) -> list[dict[str, Any]]:
        return read_lines(self.farm.out / name)

    def stop(self) -> dict[str, Any]:
        return json.loads((self.farm.out / "stop.json").read_text(encoding="utf-8"))

    def visits(self) -> list[dict[str, Any]]:
        return self.farm.facts().of("runevisit")

    def sent(self, from_ns: int, to_ns: int) -> list[tuple[Key, ...]]:
        return [keys for t_ns, keys in self.link.sent if from_ns <= t_ns < to_ns]


def test_a_rune_solved_at_once_then_stop_1_seven_seconds_and_a_new_lap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    game = Game(tmp_path, monkeypatch)
    assert game.go() == 0, game.farm.lines
    assert [keys for _, keys in game.answers] == [ANSWERS[0]]
    (visit,) = game.visits()
    assert (visit["outcome"], visit["tries"]) == ("solved", 1)
    first_ns = visit["first_seen_ns"]
    assert game.answers[0][0] - first_ns < 45 * S and visit["end_ns"] - visit["t_ns"] < 70 * S
    after = [leg for leg in game.lines("legs.jsonl") if leg["start_ns"] >= visit["end_ns"]]
    stop_1 = game.farm.plan.stops[0].pos
    x, y = after[0]["moves"][0]["pos"]
    assert max(abs(x - stop_1[0]), abs(y - stop_1[1])) <= 4
    assert after[0]["lap"] > visit["lap"] and tuple(after[0]["to"]) == game.farm.plan.stops[1].pos
    walked = [(t_ns, keys) for t_ns, keys in game.link.sent if visit["end_ns"] <= t_ns < after[0]["start_ns"]
              and ARROWS & set(keys)]
    assert after[0]["start_ns"] - max((t for t, _ in walked), default=visit["end_ns"]) >= 7 * S
    assert game.stop()["rune_ended_by"] is None and len(game.stop()["rune_sightings"]) == 1


def test_four_wrong_answers_then_a_round_of_stops_and_a_visit_that_knows_them(tmp_path: Path,
                                                                             monkeypatch: pytest.MonkeyPatch):
    game = Game(tmp_path, monkeypatch, wrong=5, minutes=6.0)
    assert game.go() == 0, game.farm.lines
    first, second = game.visits()
    assert [(v["rune"], v["outcome"], v["tries"]) for v in (first, second)] == [(1, "failed", 4), (1, "solved", 2)]
    assert game.avoided == [0, 1, 2, 3, 4, 4]  # the fifth panel is the first one's again
    between = [leg for leg in game.lines("legs.jsonl") if first["end_ns"] <= leg["end_ns"] <= second["t_ns"]]
    assert len({tuple(leg["to"]) for leg in between if leg["outcome"] == "reached"}) == len(game.farm.plan.stops)


@pytest.mark.slow
def test_a_rune_that_is_never_solved_ends_the_run_when_no_exp_comes_any_more(tmp_path: Path,
                                                                            monkeypatch: pytest.MonkeyPatch):
    game = Game(tmp_path, monkeypatch, wrong=999, minutes=40.0)
    share = {5: 0.5, 10: 0.35, 15: 0.2, 20: 0.0}  # of the EXP, by the minutes since the rune came (wiki, notes R1b-farming)
    whole = game.world.params
    for minute, left in share.items():
        game.farm.at(SHOWN_S + minute * 60, lambda left=left: setattr(
            game.world, "params", dataclasses.replace(whole, exp_per_kill=whole.exp_per_kill * left)))
    assert game.go() == 26, game.farm.lines
    stop, visits = game.stop(), game.visits()
    assert stop["reason"] == "rune_unsolved" and {visit["rune"] for visit in visits} == {1}
    ended_ns = game.farm.facts().trigger_ns
    assert ended_ns is not None and 20 <= (ended_ns - visits[0]["first_seen_ns"]) / (60 * S) <= 31


def test_low_hp_in_the_wait_for_the_next_try_is_drunk_away_there(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    game = Game(tmp_path, monkeypatch, wrong=1)
    waits: list[int] = []
    real = trip.RuneTrip._retry_wait

    def wait(self_: Any, *args: Any) -> Any:
        if not waits:
            game.world.hp = 0.4
        waits.append(game.clock.now_ns())
        return real(self_, *args)
    monkeypatch.setattr(trip.RuneTrip, "_retry_wait", wait)
    assert game.go() == 0, game.farm.lines
    assert game.sent(waits[0], waits[0] + 2 * S) == [(Key.H,)]  # the wait is 2 s long (H193)
    assert len(game.answers) == 2


def test_a_panel_that_could_not_be_read_is_closed_before_she_walks(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """`go` checks the arrow keys. The attacks of the farm hold one too."""
    game = Game(tmp_path, monkeypatch, reads=3)
    assert game.go() == 0, game.farm.lines
    assert game.visits()[0]["outcome"] == "bad_read" and len(game.opened) >= 2
    assert any(ARROWS & set(keys) for t_ns, keys in game.link.sent if t_ns > game.opened[0] + 10 * S)


# ---- the run ends inside the visit ----

def _f12(game: Game) -> None:
    game.farm.stop("hotkey")


def _dies(game: Game) -> None:
    game.world.hp = 0.0


def _link_breaks(game: Game) -> None:
    game.link.fail_next.extend([InputError.LINK_LOST] * 9)


def _parts(game: Game) -> dict[str, int]:
    """The moments of a visit with a wrong and a right answer, each inside the part it is named after."""
    (visit,) = game.visits()
    wrong_ns = game.answers[0][0]
    tries = game.lines(ATTEMPTS_FILE)
    sent = [t_ns for t_ns, _ in game.link.sent]
    step_ns = next(t_ns for t_ns in sent if t_ns > wrong_ns)
    way_ns = next(t_ns for t_ns, keys in game.link.sent if t_ns > visit["end_ns"] and ARROWS & set(keys))
    lap_ns = next(leg["start_ns"] for leg in game.lines("legs.jsonl") if leg["start_ns"] > visit["end_ns"])
    return {
        "the way to the rune": next(t_ns for t_ns in sent if t_ns > visit["t_ns"]) + 30_000_000,
        "the interact key": max(t_ns for t_ns in sent if t_ns < game.opened[0]) + 20_000_000,
        "the wait for the panel": game.opened[0] + S // 10,
        "the burst": game.opened[0] + S,
        "the arrow keys": max(t_ns for t_ns in sent if t_ns < wrong_ns) + 100_000_000,
        "the outcome window": wrong_ns + 3 * S // 2,
        "the step away": step_ns + 30_000_000,
        "the wait for the next try": tries[0]["end_ns"] + S,
        "the look after the right answer": tries[1]["end_ns"] - S // 2,
        "the way to stop 1": way_ns + 30_000_000,
        "the wait at stop 1": lap_ns - 3 * S,
    }


@pytest.mark.parametrize(("act", "end", "late_s"), [
    pytest.param(_f12, End(0, "stopped", "hotkey", note=False), 0.0, id="F12"),
    pytest.param(_dies, End(20, "died", "died"), 0.5, id="died", marks=pytest.mark.slow),
    pytest.param(_link_breaks, End(1, "link_down", "link_down", or_no_line=True), 8.0, id="link", marks=pytest.mark.slow)])
def test_the_run_ends_in_any_part_of_a_visit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, act: Callable[[Game], None],
                                             end: End, late_s: float):
    """The end has its own name, no key begins after it, none stays down, and the run is over soon. `late_s`: how long
    after the event Helix may notice it; a lost link only at the next key, which the wait at stop 1 puts off."""
    def play(name: str) -> Game:
        folder = tmp_path / name
        folder.mkdir()
        return Game(folder, monkeypatch, wrong=1)
    whole = play("whole")
    assert whole.go() == 0, whole.farm.lines
    parts = _parts(whole)
    assert sorted(parts.values()) == list(parts.values()), parts  # each lies where its name says
    for i, (part, at_ns) in enumerate(parts.items()):
        game = play(str(i))
        game.clock.at(at_ns, lambda game=game: act(game))
        game.go()
        facts = game.farm.facts()
        if facts.trigger_ns is None:  # nobody stopped the run: the trip met the lost link itself
            facts = dataclasses.replace(facts, trigger_ns=at_ns)
        verdict = judge_end(facts, end)
        assert verdict.result == "PASS", (part, verdict, game.farm.lines[-5:])
        assert facts.end_ns <= at_ns + (late_s + 5) * S, part  # the trip hears it too, and does not go on without keys
        assert facts.trigger_ns is not None and at_ns <= facts.trigger_ns <= at_ns + late_s * S, part
