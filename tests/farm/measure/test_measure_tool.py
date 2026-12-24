"""The frame of the measuring tools: `Tool` in whole runs on the simulator, and the one command body. No key, no window."""
import dataclasses
import json
import math
import sys
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Success
from test_farm_extras import Run, _no_sound  # noqa: F401  # pyright: ignore[reportUnusedImport]
from test_farm_session import Files

from src.classes.classes import Kanna
from src.classes.moves import SideKind
from src.farm import run as farm_command
from src.farm.measure import cli
from src.farm.measure.toolkit import MeasureEnd, Tool
from src.farm.needs_look import read_needs_look
from src.farm.plan import read_farm_file
from src.farm.session import MeasureParts, make_farm_session
from src.input.link import InputError
from src.input.protocol import Key
from src.route import planner, runtime, session, side_rule
from src.route.moves import execute
from src.route.planner import MoveKind
from src.route.sim.link import SimPositionSource
from src.route.sim.world import load_terrain

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
S = 1_000_000_000


class Measured(Run):
    """A run whose plan is `body(tool)`. `order` holds "ask" for each yes of `before_key` and "send" for each schedule;
    `began` is how many the start checks had sent."""

    def __init__(self, tmp_path: Path, body: Callable[[Tool], object], before_key: Callable[[], bool] | None = None) -> None:
        super().__init__(tmp_path, plan=self._plan)
        self.body, self.before_key = body, before_key
        self.order: list[str] = []
        self.began, self.ended_ns = 0, 0
        self.cut = False
        self.sends = 0  # of the plan; after a lost link the run's end taps the keys up

    def _plan(self, parts: MeasureParts) -> None:
        ask, play = self.before_key or parts.before_key, self.link.play

        def asked() -> bool:
            yes = ask()
            self.order += ["ask"] * yes
            return yes

        def played(steps: Any) -> Any:
            self.order.append("send")
            return play(steps)
        self.link.play = played  # pyright: ignore[reportAttributeAccessIssue]
        self.began = len(self.link.sent)
        try:
            self.body(Tool(dataclasses.replace(parts, before_key=asked), "M0", read_farm_file(self.farm_file, "kanna").unwrap()))
        except MeasureEnd:
            self.cut = True
        self.ended_ns, self.sends = self.clock.now_ns(), self.order.count("send")


def _far(tool: Tool) -> Any:
    """The rotation's node that lies farthest from where she starts."""
    x, y = tool.still().pos or (0, 0)
    return max(tool.parts.run.node_map.values(),
               key=lambda n: abs(n.minimap_position[0] - x) + abs(n.minimap_position[1] - y))


def _tap(tool: Tool) -> Any:
    return tool.key("tap", lambda: tool.parts.run.layer.tap(Key.X))


def _step(tool: Tool) -> Any:
    step = tool.side_step()
    assert step is not None
    return tool.key("step", lambda: execute(tool.parts.run.layer, step[0], None))


def test_no_key_without_before_key(tmp_path: Path):
    def body(tool: Tool) -> None:
        _tap(tool)
        tool.wait(1.0)
        tool.go_to(_far(tool))
        spot = tool.side_spot()
        assert spot is not None
        tool.go_to(spot)
        assert tool.side_step() is None  # nobody looked where she stands since the way there
        before = tool.still().pos
        _step(tool)
        after = tool.still().pos
        assert before is not None and after is not None and abs(after[0] - before[0]) > 2
    run = Measured(tmp_path, body)
    assert run.go() == 0 and not run.cut, run.lines
    sends = [i for i, what in enumerate(run.order) if what == "send"]
    assert len(sends) > 5 and all(run.order[i - 1] == "ask" for i in sends)
    assert run.world.casts == []  # `go_to` casts nothing, though the run's own walker would at every stop
    lines = run.records("measure")
    assert [line["step"] for line in lines] == [1, 2, 3] and lines[0]["action"] == "tap" and lines[1]["data"] == {"seconds": 1.0}


@pytest.mark.parametrize("what", [_tap, lambda tool: tool.wait(5.0), lambda tool: tool.go_to(_far(tool))])
def test_before_key_false_ends_at_once_with_no_key(tmp_path: Path, what):
    run = Measured(tmp_path, what, before_key=lambda: False)
    assert run.go() == 0 and run.cut
    assert "send" not in run.order and len(run.link.sent) == run.began


def test_ending_run_inside_go_to_sends_nothing_more(tmp_path: Path):
    def body(tool: Tool) -> None:
        far = _far(tool)
        run.clock.at(run.clock.now_ns() + 2 * S, run.f12)
        tool.go_to(far)
    run = Measured(tmp_path, body)
    assert run.go() == 0 and run.cut and run.stop_json()["reason"] == "stopped"
    assert run.stop is not None and run.stop.trigger_ns is not None
    sent = [sent_ns for sent_ns, _ in run.link.sent[run.began:]]
    assert sent and max(sent) <= run.stop.trigger_ns
    assert run.ended_ns - run.stop.trigger_ns < 2 * S


def test_three_refused_sends_end_with_link_down(tmp_path: Path):
    got: list[bool] = []

    def body(tool: Tool) -> None:
        refused = InputError.WRITE_FAILED
        run.link.fail_next = [refused] * 2
        got.extend(_tap(tool) is not None for _ in range(3))  # the third goes out: the count begins again
        run.link.fail_next = [refused] * 9
        got.extend(_tap(tool) is not None for _ in range(9))
    run = Measured(tmp_path, body)
    assert run.go() == 1 and run.cut
    assert got[:3] == [False, False, True] and run.sends == 6
    assert run.stop_json()["reason"] == "link_down" and "three" in run.stop_json()["detail"]
    assert [line["error"] for line in run.records("measure")] == ["WRITE_FAILED"] * 2 + [None] + ["WRITE_FAILED"] * 3


@pytest.mark.parametrize("what", [_tap, lambda tool: tool.go_to(_far(tool))])
def test_a_lost_link_ends_with_link_down(tmp_path: Path, what):
    def body(tool: Tool) -> None:
        run.link.fail_next = [InputError.LINK_LOST]
        what(tool)
    run = Measured(tmp_path, body)
    assert run.go() == 1 and run.cut and run.sends == 1
    assert run.stop_json()["reason"] == "link_down"


@pytest.mark.parametrize(("read", "outcome"), [(lambda x, y: Failure("size"), "bad_minimap"),
                                               (lambda x, y: Success((x, y + 60)), "off_map"), (None, "timed_out")])
def test_a_lost_character_does_not_end_as_a_finished_plan(tmp_path: Path, read, outcome):
    """A farm run ends with 12, 10 or 13 there (H153). After `plan_done` the next run could start by itself."""
    took_s: list[float] = []

    def body(tool: Tool) -> None:
        far, start = _far(tool), tool.pos or (0, 0)
        home = min(tool.parts.run.node_map.values(), key=lambda n: math.dist(n.minimap_position, start))
        if read is not None:
            def lost() -> Any:
                run.world.hp = 0.3  # and no potion any more
                return read(*start)
            tool.parts.run.positions.read = lost  # pyright: ignore[reportAttributeAccessIssue]
        for node, dead_s in ((far, 45), (home, 1000)):  # her keys do nothing so long; a try takes 20 s
            began_ns = run.clock.now_ns()
            run.world.lock_until_ns = began_ns + dead_s * S
            try:
                tool.go_to(node)
            finally:
                took_s.append((run.clock.now_ns() - began_ns) / S)
    run = Measured(tmp_path, body)
    assert run.go() == 7 and not run.cut
    end = run.stop_json()
    assert end["reason"] == "error" and "Lost" in end["error"] and f"({outcome})" in end["error"]
    assert read_needs_look(run.state_dir) is not None
    if read is None:  # the third try gets there, and the next way has three of its own
        assert len(took_s) == 2 and 45 < took_s[0] < 60 < took_s[1] < 70
    else:  # at once
        assert len(took_s) == 1 and "send" not in run.order


def test_a_potion_before_a_key_is_written_down(tmp_path: Path):
    """A trial that times this key is void then."""
    held: list[float] = []

    def body(tool: Tool) -> None:
        _tap(tool)
        held.append(tool.held_s)
        run.world.hp = 0.3
        run.clock.sleep(1.0)  # until a picture shows it
        _tap(tool)
        held.append(tool.held_s)
        _tap(tool)
        held.append(tool.held_s)
    run = Measured(tmp_path, body)
    assert run.go() == 0, run.lines
    assert run.records("drink") and held[0] == held[2] == 0.0 and held[1] > 0.02
    assert [("held_s" in line["data"]) for line in run.records("measure")] == [False, True, False]


# --- the step to the side

def _tool(csv: str, **params: Any) -> Tool:
    rg = session._load_route(FIXTURES / csv, Kanna()).unwrap()[0]
    rg.params = dataclasses.replace(rg.params, **params)
    return Tool(SimpleNamespace(run=SimpleNamespace(rg=rg, clock=None)), "M0", None)  # pyright: ignore[reportArgumentType]


@pytest.mark.parametrize("kind", [SideKind.TELEPORT, SideKind.NONE])
@pytest.mark.parametrize(("csv", "ground"), [("fossil_foundry_2.csv", "ff2_terrain.json"),
                                             ("wild_boar_land.csv", "wild_boar_land.ground.json")])
def test_side_step_never_leaves_the_platform(csv, ground, kind):
    """From every node, both ways, against the ground of the real map and not only the walker's own reading of the nodes."""
    tool, terrain = _tool(csv, side_kind=kind), load_terrain(FIXTURES / ground).unwrap()
    steps = turns = 0
    for platform in tool._rg.terrain.platforms:
        for node in platform:
            x, y = tool._stands = node.minimap_position
            ways = set()
            for _ in range(2):
                step = tool.side_step()
                if step is None:
                    continue
                steps += 1
                move, (to_x, index) = step
                sign = 1 if move.direction is Key.RIGHT else -1
                assert tool._rg.terrain.platforms[index] is platform and sign * (to_x - x) >= 5
                assert platform[0].minimap_position[0] <= to_x <= platform[-1].minimap_position[0]
                here, there = terrain.surface_below(x, y - 6), terrain.surface_below(to_x, y - 6)
                assert here is not None and there is not None and here[0] == there[0], (x, y, to_x)
                ways.add(sign)
            turns += len(ways) == 2
    assert steps > 4 and turns  # left and right in turn where both are safe


def test_the_spot_is_one_she_can_get_to(monkeypatch: pytest.MonkeyPatch):
    """A node that is cut off is only a note at the start (`farm_notes`), so the widest platform may be one of those."""
    tool = _tool("fossil_foundry_2.csv")
    widest = tool.side_spot()
    monkeypatch.setattr("src.farm.measure.toolkit._cut_off", lambda rg, name: [widest])
    assert widest is not None and tool.side_spot() not in (None, widest)


def test_another_class_steps_with_its_own_move(monkeypatch: pytest.MonkeyPatch):
    """The Hero of 4.12, whose side move is not built yet: a rule and a move of his kind stand in."""
    rule = SimpleNamespace(landing=lambda rg, platform, px, sign: (px + sign * 12, platform))
    monkeypatch.setattr(side_rule, "SIDE_RULES", {**side_rule.SIDE_RULES, SideKind.AIR_JUMP: rule})
    monkeypatch.setattr("src.route.route_graph.SIDE_RULES", side_rule.SIDE_RULES)
    monkeypatch.setitem(planner._SIDE_MOVES, SideKind.AIR_JUMP, MoveKind.JUMP_OFF)  # pyright: ignore[reportArgumentType]
    tool = _tool("fossil_foundry_2.csv", side_kind=SideKind.AIR_JUMP)
    spot = tool.side_spot()
    assert spot is not None
    x = spot.minimap_position[0]
    tool._stands = spot.minimap_position
    step = tool.side_step()
    assert step is not None and step[0].kind is MoveKind.JUMP_OFF and abs(step[1][0] - x) == 12


# --- the command

def _argv(files: Files, *more: str) -> list[str]:
    return ["--map", str(files.settings.map_csv), "--profile", str(files.settings.profile), *more]


def _never(*args: Any) -> Any:
    raise AssertionError("not to be called")


WHAT = cli.Measurement("M0", "locks", "Measures nothing.", _never)


@pytest.fixture
def elevated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(runtime, "is_elevated", lambda: True)


@pytest.mark.usefixtures("elevated")
def test_the_command_uses_make_farm_session(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    files, calls = Files(tmp_path), []

    def make(settings: Any, shared: Any, **kwargs: Any) -> Any:
        calls.append((settings, kwargs))
        return Success(SimpleNamespace(run=lambda: 24)) if len(calls) == 1 else Failure("no plan")
    monkeypatch.setattr(cli, "make_farm_session", make)
    monkeypatch.setattr("src.input.link.BleLink.__init__", _never)
    looked_at = time.time()
    assert cli.main(WHAT, _argv(files, "--looked-at", repr(looked_at))) == 24
    settings, kwargs = calls[0]
    assert settings.unattended is True and settings.looked_at == looked_at and settings.farm_file == files.farm_file
    assert (settings.minutes, settings.laps, settings.countdown_s, settings.focus) == (3.0, None, 0.0, None)
    assert settings.out.parent == cli.RUNS and settings.out.name.endswith("Z-M0")
    assert kwargs["capture_running"] is False and kwargs["measurement"] == "M0" and callable(kwargs["plan"])
    assert cli.main(WHAT, _argv(files, "--looked-at", "1")) == 5
    assert capsys.readouterr().err == "error: no plan\n"


@pytest.mark.usefixtures("elevated")
def test_what_is_wrong_is_refused_before_there_is_a_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    files = Files(tmp_path)
    monkeypatch.setattr(cli, "make_farm_session", _never)
    for more in ([], ["--looked-at", "nan"], ["--looked-at", "1", "--minutes", "0"], ["--looked-at", "1", "--watched"]):
        assert cli.main(WHAT, _argv(files, *more)) == 2
    assert cli.main(WHAT, _argv(files, "--looked-at", "1")) == 7  # a crash: not Python's 1, the code of a lost link
    monkeypatch.setattr(runtime, "is_elevated", lambda: False)
    assert cli.main(WHAT, _argv(files, "--looked-at", "1")) == 11
    monkeypatch.setattr(runtime, "is_elevated", lambda: True)
    files.farm_file.write_text("{", encoding="utf-8")
    assert cli.main(WHAT, _argv(files, "--looked-at", "1")) == 5


@pytest.mark.usefixtures("elevated")
def test_watched_starts_as_the_farm_command_does(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys):
    files, calls = Files(tmp_path), []

    def make(settings: Any, shared: Any, **kwargs: Any) -> Any:
        calls.append(settings)
        return Success(SimpleNamespace(run=lambda: 24))
    monkeypatch.setattr(cli, "make_farm_session", make)
    assert cli.main(WHAT, _argv(files, "--watched")) == 24
    [settings] = calls
    assert not settings.unattended and settings.looked_at is None
    assert (settings.focus, settings.countdown_s) == ("manual", 5.0)  # no Alt+Tab: he clicks the game
    assert farm_command._WATCHED in capsys.readouterr().out  # the farm command's words


def simulated(files: Files, monkeypatch: pytest.MonkeyPatch) -> None:
    """`cli.main` runs on the simulator from here on. The start is an attended one, which asks for no proofs."""
    def make(settings: Any, shared: Any, **kwargs: Any) -> Any:
        made = make_farm_session(
            dataclasses.replace(settings, unattended=False), files.shared, **{**kwargs, "capture_running": True, "sigint": False},
            parts=files.parts, use_stimulus=False, make_link=lambda: files.link, make_clock=lambda: files.clock,
            make_stop=files._make_stop, sleep=files.clock.sleep, wait_first_frame=lambda shared, timeout_s: Success(None),
            make_positions=lambda shared: SimPositionSource(files.world.sim, files.clock, 0.0, np.random.default_rng(1)))
        files.session = made.unwrap() if is_successful(made) else None
        return made
    monkeypatch.setattr(cli, "make_farm_session", make)


@pytest.mark.usefixtures("elevated")
@pytest.mark.parametrize("cut", [False, True])
def test_a_plan_leaves_its_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, cut):
    """Finished: `plan_done`. Cut by the time limit: what it has. And the tool never reads the console."""
    monkeypatch.setattr(sys, "stdin", None)
    monkeypatch.setattr("builtins.input", _never)
    files = Files(tmp_path)
    simulated(files, monkeypatch)

    def body(tool: Tool, results: cli.Results, args: Any) -> None:
        results.put("one", {"lock": args.reps}, "lock_ms=640  # M0")
        if cut:
            files.clock.at(files.clock.now_ns() + S, lambda: files.session.stop("timer"))  # pyright: ignore[reportOptionalMemberAccess]
        tool.wait(60.0)
        results.put("two", None)
    what = cli.Measurement("M0", "locks", "", body, lambda parser: parser.add_argument("--reps", type=int, default=7))
    assert cli.main(what, _argv(files, "--looked-at", "1", "--out", str(files.out))) == 0
    assert files.stop_json()["reason"] == ("stopped" if cut else "plan_done")
    written = json.loads((files.out / "measure_M0.json").read_text(encoding="utf-8"))
    assert written == {"measurement": "M0", "class_key": "kanna", "level": 50, "map": "map.csv", "complete": not cut,
                       "results": {"one": {"lock": 7}, **({} if cut else {"two": None})}, "lines": ["lock_ms=640  # M0"]}
    farm = json.loads((files.out / "session.json").read_text(encoding="utf-8"))["farm"]
    assert farm["measurement"] == "M0"
