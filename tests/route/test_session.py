"""Route-tab spec 5.6 and 8: `RunSession` (src/route/session.py) over the simulator's seams.

Every run here uses the simulator's `SimPositionSource` and `SimLink`, a fake first-frame wait, a fake stop control,
`SimClock` and a recording `sleep`; the autouse `_no_real_blelink` fails any test that would build a real `BleLink`.
The small fakes are imported flat from test_walk_cli.py (RTB-PF m8)."""

import dataclasses
import inspect
import math
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import numpy as np
import pytest
from returns.result import Failure, Success
from test_walk_cli import (
    BELOW_THE_SESSION,
    FIXTURE,
    REPO,
    TERRAIN,
    FakeStop,
    LinkWrap,
    LostAfter,
    _alive_names,
    _drifting_off_graph,
    _json,
    _lines,
    _patch_walk_leg,
    _raise_kaboom,
    break_below_the_session,
)

from src.classes.classes import Kanna
from src.input import input_layer
from src.input.link import BleLink
from src.route import runtime, session
from src.route.harness import record_minimap
from src.route.harness.record_minimap import INDEX_NAME
from src.route.leg_log import LegOutcome
from src.route.session import RunEvent, RunParts, RunSession, RunSettings
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import STALE, BetweenLegs, RouteWalker, RunSummary


@pytest.fixture(autouse=True)
def _no_real_blelink(monkeypatch):
    """A test that forgets `make_link=` fails here instead of scanning for the board. The class is patched, not
    `session.BleLink`: the `make_link=BleLink` default was bound when `RunSession.__init__` was defined. `pytest.fail`
    raises `Failed`, a `BaseException`, so `run()`'s `except Exception` paths do not swallow it."""
    def refuse(self, *args, **kwargs) -> None:
        pytest.fail("real BleLink in a test")

    monkeypatch.setattr(BleLink, "__init__", refuse)


class HookLink(LinkWrap):
    """`LinkWrap` whose `connect` first calls `on_connect` (a Stop pressed while the board connects)."""

    def __init__(self, inner: SimLink, log: list[str]) -> None:
        super().__init__(inner, log)
        self.on_connect: Callable[[], None] | None = None

    def connect(self):
        if self.on_connect is not None:
            self.on_connect()
        return super().connect()


class HookStop(FakeStop):
    """`FakeStop` whose `start` first calls `on_start` (a Stop between the last flag check and the start)."""

    on_start: Callable[[], None] | None = None

    def start(self, sigint: bool = True):
        if self.on_start is not None:
            self.on_start()
        return super().start(sigint)


class LaterStop(HookStop):
    """`HookStop` built with `calls_on_stop=False`: like the real `StopControl` (runtime.py `_work`), `trigger` sets
    `trigger_source` at once and `on_stop` runs later on another thread, here when `deliver()` is called or at
    `close()` (the real worker's last chance, `_end_worker`)."""

    delivered = False

    def deliver(self) -> None:
        if self.trigger_source is not None and not self.delivered:
            self.delivered = True
            worker = threading.Thread(target=self.on_stop, name="stop-worker")
            worker.start()
            worker.join()

    def close(self) -> None:
        self.deliver()
        super().close()


@pytest.fixture
def env(monkeypatch, tmp_path):
    """FF2 terrain, noise off, start at (113, 60), one SimClock everywhere, one lap, no countdown, a shared frame set.
    The fake stop control calls `on_stop` from `trigger`; with `env.later_stop` it calls it later from another thread,
    as the real worker does (`LaterStop`). `RouteWalker.run` counts its calls."""
    rg, rotation, _ropes = session._load_route(FIXTURE, Kanna()).unwrap()
    clock = SimClock()
    params = SimParams()
    world = SimWorld(load_terrain(TERRAIN).unwrap(), rg.reach_h, rg.reach_v, params, NoiseConfig.off(),
                     np.random.default_rng(0), (113.0, 60.0))
    e = SimpleNamespace(log=[], calls=[], stops=[], events=[], sleeps=[], walks=0, out=tmp_path / "run",
                        rotation=rotation, shared=runtime.SharedFrame(), map_csv=FIXTURE, laps=1, countdown_s=0.0,
                        first=Success(None), stop_start=Success(None), on_start=None, on_sleep=None, may_walk=None,
                        make_clock=lambda: clock, session=None, later_stop=False, on_event=None)
    e.shared.minimap_frame = np.zeros((4, 6, 3), np.uint8)
    e.link = HookLink(SimLink(world, clock, params), e.log)
    e.positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))

    def make_positions(shared):
        e.calls.append("make_positions")
        return e.positions

    def start_capture(shared) -> None:
        e.calls.append("start_capture")

    def wait_first_frame(shared, timeout_s):
        e.calls.append("wait_first_frame")
        return e.first

    def make_stop(on_stop, *, log):
        if e.later_stop:
            stop = LaterStop(on_stop, e.log, e.stop_start, False, e.link)
        else:
            stop = HookStop(on_stop, e.log, e.stop_start, True, e.link)
        stop.on_start = e.on_start
        stop.log_line = log
        e.stops.append(stop)
        return stop

    def sleep(seconds: float) -> None:
        e.sleeps.append(seconds)
        if e.on_sleep is not None:
            e.on_sleep(len(e.sleeps))

    real_run = RouteWalker.run

    def counting_run(self):
        e.walks += 1
        return real_run(self)

    monkeypatch.setattr(RouteWalker, "run", counting_run)
    monkeypatch.setattr(input_layer, "_clock", clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", clock.sleep)

    def build() -> RunSession:
        settings = RunSettings(map_csv=e.map_csv, character="kanna", laps=e.laps, minutes=None,
                               countdown_s=e.countdown_s, seed=1, out=e.out)
        on_event = e.on_event if e.on_event is not None else e.events.append
        lines = getattr(e, "lines", None)  # a test that sets `env.lines` gets the run's lines there (RT-8c piece 4)
        logged = {} if lines is None else {"log": lambda text, error: lines.append((text, error))}
        e.session = RunSession(settings, e.shared, on_event=on_event, make_positions=make_positions,
                               wait_first_frame=wait_first_frame, make_link=lambda: e.link, make_clock=e.make_clock,
                               make_stop=make_stop, start_capture=start_capture, may_walk=e.may_walk, sleep=sleep,
                               extras=getattr(e, "extras", None),  # C20 piece a: a test that sets `env.extras` (R11)
                               **logged)
        return e.session

    def run() -> int:
        code = build().run()
        assert isinstance(code, int)
        return code

    e.build = build
    e.run = run
    return e


def _kinds(events: list[RunEvent]) -> list[str]:
    return [event.kind for event in events]


def _ended(events: list[RunEvent]) -> RunEvent:
    """The one `ended` event, which is the last event posted."""
    ended = [event for event in events if event.kind == "ended"]
    assert len(ended) == 1 and events[-1] is ended[0]
    return ended[0]


def _no_run_thread_left() -> bool:
    return not ({"record", "route-stop-guard", "walk-timer", "step-log"} & _alive_names())


# ---- events and the countdown --------------------------------------------------------------------------------------

def test_events_in_order(env):
    env.countdown_s = 5.0
    assert env.run() == 0
    assert _kinds(env.events) == ["status"] + ["countdown"] * 5 + ["running", "ended"]
    assert [event.seconds_left for event in env.events if event.kind == "countdown"] == [5, 4, 3, 2, 1]
    ended = _ended(env.events)
    assert ended.code == 0 and ended.text == "max_laps/"
    assert env.sleeps == [1.0] * 5
    assert env.walks == 1


def test_route_load_finishes_before_the_first_event(env, monkeypatch):
    """`_load_route` swaps stdout; the Tk thread swaps it too once it sees an event, so no event may come first (DBG115)."""
    real_load = session._load_route
    seen: list[int] = []

    def load(map_csv, character):
        result = real_load(map_csv, character)
        seen.append(len(env.events))  # the events posted by the time the load returns
        return result

    monkeypatch.setattr(session, "_load_route", load)
    assert env.run() == 0
    assert seen == [0]


# ---- stop(): the cancel flag before StopControl.start(), trigger(source) after ---------------------------------------

def test_stop_during_connect_cancels(env):
    window: list[int] = []

    def on_connect() -> None:
        window.append(time.perf_counter_ns())
        env.session.stop("button")
        window.append(time.perf_counter_ns())
        env.session.stop("window_close")  # the flag keeps its first call only (spec 5.6)

    env.link.on_connect = on_connect
    assert env.run() == 0
    stop_json = _json(env.out / "stop.json")
    assert stop_json == {"reason": "cancelled", "trigger_ns": stop_json["trigger_ns"], "trigger_source": "button"}
    assert window[0] <= stop_json["trigger_ns"] <= window[1]
    assert env.walks == 0 and env.stops == []
    assert env.log == ["release_all", "link.close"]  # release_all is the first cleanup call on the link
    ended = _ended(env.events)
    assert ended.code == 0 and ended.text == "cancelled/button"


def test_no_real_blelink_guard():
    with pytest.raises(pytest.fail.Exception):
        BleLink()


def test_stop_right_after_start(env, capsys):
    run_session = env.build()
    before = time.perf_counter_ns()
    run_session.stop("button")
    after = time.perf_counter_ns()
    assert run_session.run() == 0
    stop_json = _json(env.out / "stop.json")
    assert stop_json == {"reason": "cancelled", "trigger_ns": stop_json["trigger_ns"], "trigger_source": "button"}
    assert before <= stop_json["trigger_ns"] <= after
    assert [path.name for path in env.out.iterdir()] == ["stop.json"]
    assert capsys.readouterr().err == ""
    assert env.log == [] and env.stops == []
    assert _ended(env.events).text == "cancelled/button"


def test_stop_between_last_check_and_stop_control_start(env):
    env.countdown_s = 3.0
    window: list[int] = []

    def on_start() -> None:
        window.append(time.perf_counter_ns())
        env.session.stop("button")
        window.append(time.perf_counter_ns())

    env.on_start = on_start
    assert env.run() == 0
    assert _kinds(env.events).count("countdown") == 1  # the countdown sees the trigger at its first check
    stop_json = _json(env.out / "stop.json")
    assert stop_json["reason"] == "cancelled" and stop_json["trigger_source"] == "button"
    assert window[0] <= stop_json["trigger_ns"] <= window[1]  # the flag's stamp, not the later trigger's
    assert env.stops[0].triggers == ["button"]
    assert env.walks == 0
    assert _no_run_thread_left()


def test_flag_set_while_connect_fails(env):
    env.link.connect_result = Failure("x")
    env.link.on_connect = lambda: env.session.stop("button")
    assert env.run() == 4  # the step's own failure wins
    assert not (env.out / "stop.json").exists()
    ended = _ended(env.events)
    assert ended.code == 4 and ended.text == "none/"


def test_stop_during_countdown(env):
    env.countdown_s = 5.0

    def on_sleep(n: int) -> None:
        if n == 2:
            env.session.stop("button")

    env.on_sleep = on_sleep
    assert env.run() == 0
    assert _kinds(env.events).count("countdown") == 2
    stop_json = _json(env.out / "stop.json")
    assert stop_json == {"reason": "cancelled", "trigger_ns": env.stops[0].trigger_ns, "trigger_source": "button"}
    end = _lines(env.out / "steps.jsonl")[-1]
    assert (end["ev"], end["reason"], end["code"]) == ("end", "cancelled", 0)
    assert env.walks == 0
    assert env.log[-3:] == ["release_all", "link.close", "stop.close"]
    assert _no_run_thread_left()  # the stop never reached a walker that will not run (no stop guard left)


@pytest.mark.parametrize("source", ["button", "window_close", "app_focus"])
def test_stop_while_walking(env, monkeypatch, source):
    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 1):
            env.session.stop(source)

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 0
    stop_json = _json(env.out / "stop.json")
    assert stop_json["trigger_source"] == source and stop_json["reason"] == "stopped"
    assert env.stops[0].triggers == [source]
    assert _ended(env.events).text == f"{stop_json['reason']}/{source}"
    assert env.log[-3:] == ["release_all", "link.close", "stop.close"]
    assert _no_run_thread_left()


def test_may_walk_false_is_countdown_focus(env):
    asked: list[bool] = []

    def may_walk() -> bool:
        asked.append(False)
        return False

    env.countdown_s = 2.0
    env.may_walk = may_walk
    assert env.run() == 0
    assert asked == [False]  # asked once, when the countdown ends
    stop_json = _json(env.out / "stop.json")
    assert stop_json == {"reason": "cancelled", "trigger_ns": env.stops[0].trigger_ns,
                         "trigger_source": "countdown_focus"}
    assert env.walks == 0
    assert _ended(env.events).text == "cancelled/countdown_focus"
    assert _no_run_thread_left()


def test_may_walk_true_walks(env):
    env.may_walk = lambda: True
    assert env.run() == 0
    assert env.walks == 1
    assert _json(env.out / "stop.json")["reason"] == "max_laps"


# ---- the real stop control's later on_stop (RT-3 review m4, RT-3-S1) -------------------------------------------------

def _cancelled_before_the_walk(env, capsys, source: str) -> None:
    assert _kinds(env.events) == ["status", "ended"]  # countdown 0: no countdown event, no `running`
    stop_json = _json(env.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("cancelled", source)
    assert env.walks == 0
    assert not (env.out / "frames").exists()  # no recorder
    assert _ended(env.events).text == f"cancelled/{source}"
    assert capsys.readouterr().out.splitlines()[-1] == f"stopped: cancelled ({source})"
    assert env.stops[0].delivered  # on_stop ran at the latest in the cleanup, with no walker handed over
    assert _no_run_thread_left()


def test_stop_pending_at_start_with_no_countdown(env, capsys):
    """RT-3-S1 (kept): a stop pending when the stop control starts, with a 0 s countdown, cancels at the gate even
    though `on_stop` has not run yet; `may_walk` is not asked."""
    asked: list[bool] = []

    def may_walk() -> bool:
        asked.append(True)
        return True

    env.later_stop = True
    env.may_walk = may_walk
    env.on_start = lambda: env.session.stop("button")
    assert env.run() == 0
    assert asked == []
    _cancelled_before_the_walk(env, capsys, "button")


def test_may_walk_false_with_no_countdown(env, capsys):
    """`may_walk()` False triggers `countdown_focus`; the gate cancels before the later `on_stop` has run."""
    asked: list[bool] = []

    def may_walk() -> bool:
        asked.append(False)
        return False

    env.later_stop = True
    env.may_walk = may_walk
    assert env.run() == 0
    assert asked == [False]
    _cancelled_before_the_walk(env, capsys, "countdown_focus")


def test_on_stop_after_the_gates_trigger_check_cancels(env, monkeypatch, capsys):
    """Review m4: a stop lands after the gate read `trigger_source`, and the worker runs `on_stop` before the gate's
    second check; the run cancels and the walker is never handed over."""
    real = RunSession._stop_asked_now

    def stop_lands_first(self) -> bool:
        self.stop("button")
        env.stops[-1].deliver()
        return real(self)

    env.later_stop = True
    monkeypatch.setattr(RunSession, "_stop_asked_now", stop_lands_first)
    assert env.run() == 0
    assert env.session._walking is None
    _cancelled_before_the_walk(env, capsys, "button")


def test_stop_after_the_gate_stops_the_walk_at_its_first_check(env, monkeypatch):
    """A stop between the countdown's end and `walker.run()` (here while `running` is posted): `on_stop` finds no
    walker yet, so `_hand_over` stops it; the walk starts and ends at its first check, `stopped/<source>`."""
    def on_event(event: RunEvent) -> None:
        env.events.append(event)
        if event.kind == "running":
            env.session.stop("button")

    env.on_event = on_event
    assert env.run() == 0
    assert env.walks == 1
    assert env.stops[0].plays_at_trigger == env.link.plays  # no move played after the stop
    stop_json = _json(env.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("stopped", "button")
    assert _ended(env.events).text == "stopped/button"
    assert _no_run_thread_left()


@pytest.mark.parametrize("when", ["before_the_error", "in_the_cleanup"])
def test_error_before_the_walk_leaves_no_stop_guard(env, monkeypatch, when):
    """Review m3: an exception after the countdown but before `walker.run()`, with a stop landing before it or in the
    cleanup before `stop.close`, leaves no `route-stop-guard` thread (the walker is handed over only at `run()`)."""
    def on_event(event: RunEvent) -> None:
        env.events.append(event)
        if event.kind == "running":
            if when == "before_the_error":
                env.session.stop("button")
            raise RuntimeError("tab gone")

    real_close = env.link.close

    def close() -> None:
        if when == "in_the_cleanup":
            env.session.stop("button")
        real_close()

    monkeypatch.setattr(env.link, "close", close)
    env.on_event = on_event
    with pytest.raises(RuntimeError, match="tab gone"):
        env.build().run()
    assert _ended(env.events).code is None
    assert env.walks == 0
    assert env.stops[0].triggers == ["button"]
    assert _no_run_thread_left()


@pytest.mark.parametrize("stop_before_run", [True, False])
def test_failed_stop_json_still_ends_with_its_reason(env, monkeypatch, capsys, stop_before_run):
    """Review m2: `stop.json`'s reason and source reach `ended` even when writing the file fails."""
    real_write = session._write_json

    def write(path, payload) -> None:
        if path.name == "stop.json":
            raise OSError("disk full")
        real_write(path, payload)

    monkeypatch.setattr(session, "_write_json", write)
    run_session = env.build()
    if stop_before_run:
        run_session.stop("button")
    assert run_session.run() == 0
    assert _ended(env.events).text == ("cancelled/button" if stop_before_run else "max_laps/")
    assert "cleanup failed: stop.json: OSError: disk full\n" in capsys.readouterr().err


# ---- the order inside run(), exit codes and recording ----------------------------------------------------------------

@pytest.mark.parametrize("broken", [None, "map", "icon"])
def test_start_capture_order(env, tmp_path, broken):
    if broken == "map":
        env.map_csv = tmp_path / "nope.csv"
    elif broken == "icon":
        env.positions = Failure("no icon")
    code = env.run()
    if broken is None:
        assert code == 0
        assert env.calls == ["make_positions", "start_capture", "wait_first_frame"]
    else:
        assert code == 5
        assert "start_capture" not in env.calls
    assert _ended(env.events).code == code


_REASONS = {0: "max_laps", 1: "link_down", 6: "error", 10: "off_graph", 12: "bad_minimap", 13: "unreached"}


@pytest.mark.parametrize("case", ["0", "1", "2", "3-frame", "3-character", "4", "5", "6", "9", "10", "12", "13"])
def test_exit_codes(env, monkeypatch, tmp_path, case):
    expected = int(case.split("-")[0])
    if case == "1":
        monkeypatch.setattr(RouteWalker, "run", lambda self: Success(RunSummary(0, 0, "link_down")))
    elif case == "2":
        monkeypatch.setattr(session.JsonlLegLog, "open", classmethod(lambda cls, directory: Failure("cannot open")))
    elif case == "3-frame":
        env.first = Failure("timeout")
    elif case == "3-character":
        env.positions = SimpleNamespace(read=lambda: Failure("miss"))
    elif case == "4":
        env.link.connect_result = Failure("no board")
    elif case == "5":
        env.map_csv = tmp_path / "nope.csv"
    elif case == "6":
        monkeypatch.setattr(RouteWalker, "run", lambda self: Failure("boom"))  # as test_i_record_with_a_run_failure
    elif case == "9":
        env.stop_start = Failure("no hook")
    elif case == "10":  # a lost character that is read but never placed (with the bad-picture rule on, H152, a leg
        # of misses ends `bad_minimap` at 10 s, case 12, so `no_position` no longer happens in a session)
        env.positions = LostAfter(env.positions, _drifting_off_graph(), reads=1)  # run()'s own read succeeds
    elif case == "12":
        env.positions = LostAfter(env.positions, Failure("miss"), reads=1)
    elif case == "13":  # H153: the third failed leg in a row (the walk itself is in test_walk_cli's exit-13 test)
        monkeypatch.setattr(RouteWalker, "run", lambda self: Success(RunSummary(0, 4, "unreached")))
    assert env.run() == expected
    ended = _ended(env.events)
    assert ended.code == expected
    if expected in _REASONS:
        source = "off_graph" if expected == 10 else ""
        assert ended.text == f"{_REASONS[expected]}/{source}"
        assert _json(env.out / "stop.json")["reason"] == _REASONS[expected]
    else:
        assert ended.text == "none/"
        assert not (env.out / "stop.json").exists()
    assert _no_run_thread_left()


def test_off_map_run_exits_10(env, monkeypatch):
    """Off-graph fix Task 7 (QB213, QB215 "Console line only"): a walker that ends `off_map` makes the walk exit 10
    (the character was lost), `stop.json` reason `off_map` and `ended` text `off_map/`. The walker's own line is the
    console line: the session adds no error line of its own, only the `stopped: off_map` line every stop.json write
    gets (the run's last line)."""
    env.lines = []
    monkeypatch.setattr(RouteWalker, "run", lambda self: Success(RunSummary(0, 3, "off_map")))
    assert env.run() == 10
    ended = _ended(env.events)
    assert ended.code == 10 and ended.text == "off_map/"
    stop_json = _json(env.out / "stop.json")
    assert stop_json["reason"] == "off_map"
    assert stop_json["trigger_source"] is None and stop_json["trigger_ns"] is None  # no stop control trigger
    end = _lines(env.out / "steps.jsonl")[-1]
    assert (end["ev"], end["reason"], end["code"]) == ("end", "off_map", 10)  # the step log ends with the same code
    assert [source for stop in env.stops for source in stop.triggers] == []
    assert [text for text, error in env.lines if error] == []
    assert env.lines[-1] == ("stopped: off_map", False)
    assert _no_run_thread_left()


def test_a_minimap_that_stops_updating_mid_run_exits_12_bad_minimap(env, monkeypatch):
    """H152 (plan BADPIC235 row U2, ruling BADPIC235-REPLAN-D1 A): from leg 2 of lap 1 no new picture comes. The leg
    ends `bad_minimap` 10 s after its start with no key, and the run exits 12 with `stop.json` reason `bad_minimap` (no
    stop-control trigger) and `ended` text `bad_minimap/`. The walker's end line is the only error line, followed by the
    `stopped: bad_minimap` line every stop.json write prints, as for `off_map`. `session.json` records the 10 s."""
    env.lines = []
    positions = LostAfter(env.positions, Failure(STALE))
    env.positions = positions
    plays_when_lost: list[int] = []

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 2):
            positions.lost = True
            plays_when_lost.append(env.link.plays)

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 12
    ended = _ended(env.events)
    assert ended.code == 12 and ended.text == "bad_minimap/"
    stop_json = _json(env.out / "stop.json")
    assert stop_json == {"reason": "bad_minimap", "trigger_ns": None, "trigger_source": None}
    assert [source for stop in env.stops for source in stop.triggers] == []
    assert plays_when_lost and env.link.plays == plays_when_lost[0]  # no key after the pictures stopped
    errors = [text for text, error in env.lines if error]
    assert len(errors) == 1 and errors[0].startswith("minimap problem: the minimap picture was bad for 10 s in a row")
    assert "(it stopped updating for 10.0 s)" in errors[0]
    assert env.lines[-2:] == [(errors[0], True), ("stopped: bad_minimap", False)]
    legs = _lines(env.out / "legs.jsonl")
    assert [leg["outcome"] for leg in legs][-1] == "bad_minimap" and len(legs) == 4 and legs[-1]["moves"] == []  # the approach, legs 0 to 2
    assert legs[-1]["end_ns"] - legs[-1]["start_ns"] == 10 * 10**9
    end = _lines(env.out / "steps.jsonl")[-1]
    assert (end["ev"], end["reason"], end["code"]) == ("end", "bad_minimap", 12)
    assert _json(env.out / "session.json")["bad_minimap_stop_s"] == 10.0
    assert _no_run_thread_left()


@pytest.mark.parametrize(("reason", "source", "code", "stop_reason"), [
    ("link_down", "off_graph", 1, "link_down"),
    ("off_map", "off_graph", 10, "off_map"),
    ("bad_minimap", "off_graph", 12, "bad_minimap"),
    ("unreached", "off_graph", 13, "unreached"),
    ("stopped", "off_graph", 10, "off_graph"),
    ("stopped", "no_position", 10, "no_position"),
])
def test_the_end_mapping_keeps_its_order_when_a_lost_trigger_also_fired(env, monkeypatch, reason, source, code,
                                                                        stop_reason):
    """The end mapping is keyed on the walker's reason, in order: `link_down`, `off_map`, `bad_minimap` (H152),
    `unreached` (H153), then a lost trigger (`off_graph` or `no_position`, both of `_LOST_SOURCES`), then any other
    reason. A run whose stop control also holds a lost trigger keeps the walker's reason for the first four.
    (`no_position` is a guard no RunSession reaches with the rule on; this case keeps it pinned.)"""
    def run(self):
        env.stops[0].trigger_source = source
        return Success(RunSummary(0, 1, reason))

    monkeypatch.setattr(RouteWalker, "run", run)
    assert env.run() == code
    assert _json(env.out / "stop.json")["reason"] == stop_reason
    assert _ended(env.events).text == f"{stop_reason}/{source}"


@pytest.mark.parametrize("source", ["hotkey", "timer", "sigint", "button", "app_focus"])
def test_a_users_stop_wins_over_unreached(env, monkeypatch, source):
    """LEG238-L1R f-4: a user's stop that lands after the walker's last stop-flag check on its third failed leg leaves
    the walker's reason `unreached` with the stop control's source set. The user's stop wins: `stop.json` reason
    `stopped` with that source, exit 0, `ended` text `stopped/<source>` (the walker's end line has already printed)."""
    def run(self):
        env.stops[0].trigger_source = source
        return Success(RunSummary(0, 4, "unreached"))

    monkeypatch.setattr(RouteWalker, "run", run)
    assert env.run() == 0
    assert _json(env.out / "stop.json")["reason"] == "stopped"
    assert _ended(env.events).text == f"stopped/{source}"


def test_the_leg_limit_is_longer_than_the_bad_picture_stop():
    """H153 with H152 (LEG237 2.2, BADPIC237-U1R (b)): at a leg limit of 10 s or less, steady bad pictures would end
    each leg `timed_out` first and the run would stop `unreached` instead of `bad_minimap`."""
    assert session.LEG_TIMEOUT_S == 20.0 and session.FAILED_LEGS_STOP == 3
    assert session.LEG_TIMEOUT_S > session.BAD_PICTURE_STOP_S


def test_recording_always_on(env):
    assert env.run() == 0
    assert len(_lines(env.out / "frames" / "index.jsonl")) == 1


@pytest.mark.slow
def test_session_imports_no_tk():
    code = ("import sys; sys.path.insert(0, '.'); import src.route.session; "
            "sys.exit(1 if 'tkinter' in sys.modules else 0)")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr


# ---- run() never ends without an `ended` event -----------------------------------------------------------------------

def test_walker_exception_posts_one_ended_with_code_7(env, monkeypatch):
    monkeypatch.setattr(RouteWalker, "run", _raise_kaboom)
    assert env.run() == 7
    ended = _ended(env.events)
    assert ended.code == 7 and ended.text == "error/"


def test_exception_outside_the_walk_posts_ended_none_and_reraises(env):
    def broken_clock():
        raise RuntimeError("boom")

    env.make_clock = broken_clock
    with pytest.raises(RuntimeError, match="boom"):
        env.build().run()
    ended = _ended(env.events)
    assert ended.code is None and ended.text == "the run stopped unexpectedly: RuntimeError: boom"
    assert env.log == ["release_all", "link.close"]  # the cleanup still ran, keys first


# ---- the recorder wrapper (spec 5.6 "Recording is always on") --------------------------------------------------------

def _warnings(events: list[RunEvent]) -> list[str]:
    return [event.text for event in events if event.kind == "warning"]


def _low_space_text(out_dir) -> str:
    """Built from the constant, as C1 says, so RT-13 part B changes the constant only."""
    return (f"Recording stopped: less than {session.RECORD_FLOOR_BYTES / 2**30:g} GB free on "
            f"{session.drive_name(out_dir)}. The walk goes on.")


class NewFrames:
    """A `shared` whose `minimap_frame` is a new array on every read, so `record` saves a frame at every poll."""

    def __init__(self) -> None:
        self.minimap_frame_lock = threading.Lock()
        self.minimap_frame_ns = None  # a holder with no stamp; `shared_frames` reads it with the frame

    @property
    def minimap_frame(self) -> np.ndarray:
        return np.zeros((4, 6, 3), np.uint8)


def test_recorder_oserror_is_one_warning(env, monkeypatch, capsys):
    def full_disk(*args, **kwargs) -> bool:
        raise OSError("disk full")

    monkeypatch.setattr(record_minimap.cv2, "imwrite", full_disk)  # the env's frame is set: record saves at once
    assert env.run() == 0
    assert _warnings(env.events) == ["Recording stopped: OSError: disk full. The walk goes on."]
    assert env.walks == 1
    assert "record failed: OSError: disk full\n" in capsys.readouterr().err  # RT-3-S2 (kept)


def test_record_guarded_failure_is_one_warning(tmp_path, capsys):
    out_dir = tmp_path / "frames"
    out_dir.mkdir()
    (out_dir / INDEX_NAME).write_text("", encoding="utf-8")  # record refuses to overwrite: a Failure
    events: list[RunEvent] = []
    session._record_guarded(NewFrames(), out_dir, threading.Event(), events.append)
    assert len(events) == 1 and events[0].kind == "warning"
    assert events[0].text.startswith("Recording stopped: ") and events[0].text.endswith(". The walk goes on.")
    assert "already exists" in events[0].text
    err = capsys.readouterr().err  # the old line, word for word (RT-3-S2)
    assert err.startswith("record failed: ") and "already exists" in err and err.count("\n") == 1


def test_record_guarded_stops_below_the_floor(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(session, "DISK_CHECK_FRAMES", 3)
    monkeypatch.setattr(session, "RECORD_FPS", 1000.0)
    monkeypatch.setattr(session, "free_bytes", lambda path: session.RECORD_FLOOR_BYTES - 1)
    out_dir = tmp_path / "run" / "frames"
    events: list[RunEvent] = []
    session._record_guarded(NewFrames(), out_dir, threading.Event(), events.append)  # nothing else sets the event
    assert len(_lines(out_dir / INDEX_NAME)) == 3  # the 3rd frame is saved before record's stop check
    assert [(event.kind, event.text) for event in events] == [("warning", _low_space_text(out_dir))]
    assert capsys.readouterr().err == (f"record stopped: less than {session.RECORD_FLOOR_BYTES / 2**30:g} GB free on "
                                       f"{session.drive_name(out_dir)}\n")  # RT-3-S2 (kept)


def test_disk_check_constants():
    assert session.DISK_CHECK_FRAMES == 600 and session.RECORD_FPS == 10.0


def test_recorder_numbers_follow_the_measured_rate():
    """Choice 15 (RT-13-R): the refusal is max(2 GB, 4 h of recording) and the floor max(1 GB, 2 h), each rounded up to
    0.5 GB, with the rate being the one-decimal constant the tab shows. The other recorder tests build their texts from
    the constants, so only this one pins the numbers."""
    rate = session.RECORD_GB_PER_HOUR
    assert rate > 0 and round(rate, 1) == rate
    refusal = math.ceil(max(2.0, 4 * rate) * 2) / 2
    floor = math.ceil(max(1.0, 2 * rate) * 2) / 2
    assert session.START_FREE_BYTES == refusal * 2**30
    assert session.RECORD_FLOOR_BYTES == floor * 2**30


def test_low_space_in_a_run(env, monkeypatch):
    monkeypatch.setattr(session, "DISK_CHECK_FRAMES", 1)
    monkeypatch.setattr(session, "free_bytes", lambda path: session.RECORD_FLOOR_BYTES - 1)
    assert env.run() == 0
    assert _warnings(env.events) == [_low_space_text(env.out / "frames")]
    assert env.walks == 1  # the walk goes on


def test_free_bytes_uses_the_nearest_existing_parent(tmp_path):
    assert abs(session.free_bytes(tmp_path / "a" / "b") - shutil.disk_usage(tmp_path).free) < 100 * 2**20


# ---- RT-8c piece 4: the run's lines (H71; RDO110-D3 A) -------------------------------------------------------------


def test_session_log_default_prints_as_before(capsys):
    """The CLI passes no `log`: the default prints each line as before, an error line on stderr and the rest on stdout
    (walk's tests are the oracle for the words)."""
    assert inspect.signature(RunSession).parameters["log"].default is session._print_line
    session._print_line("walk failed: x", True)
    session._print_line("stopped: max_laps", False)
    assert capsys.readouterr() == ("stopped: max_laps\n", "walk failed: x\n")


def test_session_lines_go_to_log(env, tmp_path, capsys):
    """With `log` given (the Route tab's), each line the run prints goes to it with its error flag and nothing to the
    terminal: the cancel's `stopped:` line, a failed first frame's `error:` line and the recorder's failure line."""
    env.lines = []
    run_session = env.build()
    run_session.stop("button")
    assert run_session.run() == 0
    assert env.lines == [("stopped: cancelled (button)", False)]
    env.lines = []
    env.first = Failure("no frame")
    assert env.run() == 3
    assert env.lines == [("error: no first frame: no frame", True)]
    out_dir = tmp_path / "frames_log"
    out_dir.mkdir()
    (out_dir / INDEX_NAME).write_text("", encoding="utf-8")  # record refuses to overwrite: a Failure
    lines: list[tuple[str, bool]] = []
    session._record_guarded(NewFrames(), out_dir, threading.Event(), lambda event: None,
                            lambda text, error: lines.append((text, error)))
    assert len(lines) == 1 and lines[0][0].startswith("record failed: ") and lines[0][1] is True
    assert capsys.readouterr() == ("", "")


def test_lines_below_the_session_go_to_log(env, monkeypatch, capsys):
    """RT-8c piece 4b (H71; ruling orch 111): with `log` given, the lines printed below the session (the walker's two,
    the step log's, run_cleanup's and the stop control's) reach it as error lines, in order, and none the terminal.
    The CLI's side, word for word on stderr, is `test_k_lines_below_the_session_print_on_stderr_as_before`."""
    env.lines = []
    break_below_the_session(monkeypatch, env.link)
    assert env.run() == 0
    stop = env.stops[0]
    assert stop.log_line is not None
    stop.log_line("stop control: close hook failed: RuntimeError: y")
    assert [(text, error) for text, error in env.lines if error] == [(text, True) for text in BELOW_THE_SESSION]
    assert ("stopped: max_laps", False) in env.lines
    assert capsys.readouterr() == ("", "")


def test_session_hands_its_error_line_to_each_component(env, monkeypatch):
    """The session builds the walker, the step log and the stop control, and calls run_cleanup, with one `log`: its
    error line, which is its own `log` with the error flag set."""
    env.lines = []
    seen: dict[str, object] = {}
    real_cleanup = runtime.run_cleanup

    def cleanup(steps, *, log):
        seen["run_cleanup"] = log
        real_cleanup(steps, log=log)

    monkeypatch.setattr(runtime, "run_cleanup", cleanup)

    def run(self):
        seen["walker"] = self._log_line
        seen["step_log"] = vars(self._observer)["_log"]  # the observer is the session's StepLog
        return Success(RunSummary(0, 0, "max_laps"))

    monkeypatch.setattr(RouteWalker, "run", run)
    made = env.build()
    assert made.run() == 0
    seen["stop_control"] = env.stops[0].log_line
    assert seen == dict.fromkeys(("run_cleanup", "walker", "step_log", "stop_control"), made._error_line)
    made._error_line("x")
    assert env.lines[-1] == ("x", True)


# ---- the map's rope file (rope fix, Task 6, H88, C11) -----------------------------------------------------------------

def _copy_map(tmp_path, *, ropes_text=None):
    """FF2's map copied to a tmp folder, with `ropes_text` as the rope file beside it (none: no file)."""
    csv = tmp_path / "map.csv"
    shutil.copy(FIXTURE, csv)
    if ropes_text is not None:
        csv.with_suffix(".ropes.json").write_text(ropes_text, encoding="utf-8")
    return csv


def test_a_bad_rope_file_refuses_the_walk_before_anything_starts(env, tmp_path):
    env.map_csv = _copy_map(tmp_path, ropes_text="not json")
    env.lines = []

    assert env.run() == 5
    assert env.calls == [] and env.walks == 0   # no positions, no capture, no link: refused with the map load
    assert _ended(env.events).code == 5
    texts = [text for text, error in env.lines if error]
    assert any("map.ropes.json" in text and "the file is not JSON" in text and "How to fix it" in text for text in texts)
    assert not (env.out / "legs.jsonl").exists()


def test_a_map_without_a_rope_file_starts_as_today(env, tmp_path, monkeypatch):
    seen = []
    real_init = RouteWalker.__init__

    def spy(self, *args, **kwargs):
        seen.append(kwargs["ropes"])
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(RouteWalker, "__init__", spy)
    env.map_csv = _copy_map(tmp_path)

    assert env.run() == 0
    assert env.walks == 1 and seen[0].at((106, 49)) is None   # an empty table: no zone anywhere


def test_the_walker_gets_the_zones_of_the_rope_file(env, monkeypatch):
    seen = []
    real_init = RouteWalker.__init__

    def spy(self, *args, **kwargs):
        seen.append(kwargs["ropes"])
        real_init(self, *args, **kwargs)

    monkeypatch.setattr(RouteWalker, "__init__", spy)

    assert env.run() == 0
    assert [seen[0].at((106, 49)), seen[0].at((46, 35)), seen[0].at((90, 35))] == [1, 0, None]   # FF2's two ropes


# ---- C20 piece a: the RunSession seam for the rune run (R11; plan C20 tests a2-a8 and amendment (5)) ----------------

WALK_KEYS = {"seed", "params", "leg_timeout_s", "failed_legs_stop", "bad_minimap_stop_s", "map", "map_sha256",
             "git_head", "start_utc", "class", "laps", "minutes", "record"}  # session.json's keys without extras


class FakeExtras:
    """A recording `RunExtras` (plan C20 piece a): each call appends its name to `log`, the rig's event log (where
    `LinkWrap` and `FakeStop` append `release_all`, `link.close` and `stop.close`); its results are set per test.
    `on_call(name)` runs at each call, so a test can look at the run's state at that moment. Each `cleanup` phase
    lists one step, which appends `step:<phase>` when it runs."""

    def __init__(self, log: list[str]) -> None:
        self.log = log
        self.prepared = Success(None)
        self.opened = Success(None)
        self.end: str | None = None
        self.keys: dict = {"rune_solver": "fake", "rune_models": ["panel", "arrow"]}
        self.stop_extra: dict = {"rune_trips": 0}
        self.on_stop_raises: Exception | None = None
        self.cleanup_raises: Exception | None = None
        self.on_call: Callable[[str], None] | None = None
        self.legs: list[BetweenLegs] = []
        self.parts: RunParts | None = None
        self.summaries: list[RunSummary] = []

    def _called(self, name: str) -> None:
        self.log.append(name)
        if self.on_call is not None:
            self.on_call(name)

    def prepare(self):
        self._called("prepare")
        return self.prepared

    def open(self, out):
        self._called("open")
        return self.opened

    def between_legs(self, ev: BetweenLegs) -> None:
        self.legs.append(ev)
        self._called("between_legs")

    def attach(self, parts: RunParts) -> None:
        self.parts = parts
        self._called("attach")

    def on_stop(self) -> None:
        self._called("on_stop")
        if self.on_stop_raises is not None:
            raise self.on_stop_raises

    def session_keys(self) -> dict:
        self._called("session_keys")
        return dict(self.keys)

    def before_countdown(self) -> None:
        self._called("before_countdown")

    def after_walk(self) -> None:
        self._called("after_walk")

    def end_reason(self, summary: RunSummary) -> str | None:
        self.summaries.append(summary)
        self._called("end_reason")
        return self.end

    def cleanup(self, phase):
        self._called(f"cleanup:{phase}")
        if self.cleanup_raises is not None:
            raise self.cleanup_raises
        return [(f"extras.{phase}", lambda: self._called(f"step:{phase}"))]

    def stop_keys(self) -> dict:
        self._called("stop_keys")
        return dict(self.stop_extra)


@pytest.fixture
def extras(env) -> FakeExtras:
    """`env` with a `FakeExtras` passed as `RunSession(..., extras=)`; `connect` appends `connect` to the log."""
    env.extras = FakeExtras(env.log)
    env.link.on_connect = lambda: env.log.append("connect")
    return env.extras


def _cleanup_names(monkeypatch) -> list[list[str]]:
    """The names of the steps each `runtime.run_cleanup` call is given, in order."""
    seen: list[list[str]] = []
    real = runtime.run_cleanup

    def run_cleanup(steps, **kwargs):
        seen.append([name for name, _ in steps])
        return real(steps, **kwargs)

    monkeypatch.setattr(runtime, "run_cleanup", run_cleanup)
    return seen


def _log_stop_now(monkeypatch, log: list[str]) -> None:
    """Wrap `RouteWalker.stop_now` so each call appends `stop_now` to `log` (C20 a5)."""
    real = RouteWalker.stop_now

    def stop_now(self) -> None:
        log.append("stop_now")
        real(self)

    monkeypatch.setattr(RouteWalker, "stop_now", stop_now)


def test_extras_none_is_the_default():
    """C20 a1's premise: `extras` is keyword-only and defaults to None (a1 itself: every other test here runs so)."""
    param = inspect.signature(RunSession).parameters["extras"]
    assert (param.kind, param.default) == (inspect.Parameter.KEYWORD_ONLY, None)


def test_extras_calls_come_in_order_on_a_full_run(env, extras, monkeypatch):
    """C20 a2: prepare (before capture), open (after connect and the leg log), attach, session_keys, before_countdown,
    the walk's between_legs, after_walk, end_reason; the after_keys steps after `release_all` and before `record`,
    stop_keys inside the stop.json step, the after_logs steps after `leg_log` and before `link.close`."""
    at: dict[str, object] = {}

    def on_call(name: str) -> None:
        if name == "prepare":
            at[name] = list(env.calls)
        elif name == "open":
            at[name] = (list(env.calls), (env.out / session.LEGS_FILE).exists())
        elif name == "stop_keys":
            at[name] = (env.out / "stop.json").exists()

    extras.on_call = on_call
    ran: list[RouteWalker] = []
    real_run = RouteWalker.run

    def run(self):
        ran.append(self)
        return real_run(self)

    monkeypatch.setattr(RouteWalker, "run", run)
    cleaned = _cleanup_names(monkeypatch)
    assert env.run() == 0
    walk = [i for i, name in enumerate(env.log) if name == "between_legs"]
    assert walk and env.log.index("before_countdown") < walk[0] and walk[-1] < env.log.index("after_walk")
    assert [name for name in env.log if name != "between_legs"] == [
        "prepare", "connect", "open", "attach", "session_keys", "before_countdown",
        "release_all",  # the walker's own, as walker.run() ends
        "after_walk", "end_reason",
        "cleanup:after_keys", "cleanup:after_logs",  # asked while the cleanup builds its list
        "release_all", "step:after_keys", "stop_keys", "step:after_logs", "link.close", "stop.close"]
    assert cleaned == [["release_all", "extras.after_keys", "record", "stop.json", "step_log", "leg_log",
                        "extras.after_logs", "link.close", "stop.close"]]
    assert at == {"prepare": ["make_positions"],
                  "open": (["make_positions", "start_capture", "wait_first_frame"], True),
                  "stop_keys": False}  # called in the stop.json step, before the file is written
    parts = extras.parts
    assert parts is not None and len(ran) == 1
    walker = ran[0]
    assert parts.walker is walker and parts.clock is env.make_clock() and parts.ropes is walker._ropes
    assert extras.summaries == [RunSummary(1, len(walk), "max_laps")]


def test_extras_run_parts_are_the_walkers_own_objects(env, extras, monkeypatch):
    """C20 amendment (5) (H157): `RunParts` carries all 13 fields; `rng`, `config` and `wait_frame` are the objects the
    walker was built with, `config.between_legs` is the extras' hook, and `node_map` and `build_path_graph` are the map
    agent's (a trip builds its graph from them, R9b)."""
    ran: list[RouteWalker] = []
    real_run = RouteWalker.run
    monkeypatch.setattr(RouteWalker, "run", lambda self: (ran.append(self), real_run(self))[1])
    assert env.run() == 0
    parts = extras.parts
    assert parts is not None and len(dataclasses.fields(RunParts)) == 13
    walker = ran[0]
    assert parts.rng is walker._rng and parts.config is walker._config and parts.wait_frame is walker._wait_frame
    assert parts.config.between_legs == extras.between_legs
    assert parts.rg is walker._rg and parts.layer is walker._layer and parts.positions is env.positions
    assert parts.shared is env.shared and parts.log == env.session._log
    nodes = list(parts.node_map.values())
    assert all(any(stop is node for node in nodes) for stop in walker._rotation)
    assert isinstance(parts.build_path_graph(dict(parts.node_map)), Success)


def test_extras_prepare_failure_exits_5_before_capture_and_link(env, extras):
    """C20 a3: a `prepare` Failure is `error: <text>` and exit 5; no capture started, no link made, no stop control."""
    extras.prepared = Failure("the rune models did not load")
    env.lines = []
    assert env.run() == 5
    assert env.calls == ["make_positions"] and env.stops == []
    assert env.log == ["prepare", "cleanup:after_keys", "cleanup:after_logs", "step:after_keys", "step:after_logs"]
    assert ("error: the rune models did not load", True) in env.lines
    assert not (env.out / "stop.json").exists()


def test_extras_open_failure_exits_2_after_connect_and_releases_the_keys(env, extras):
    """C20 a3: an `open` Failure is `error: <text>` and exit 2, after connect; the keys are released and the link closed."""
    extras.opened = Failure("rune_attempts.jsonl could not be opened")
    env.lines = []
    assert env.run() == 2
    assert env.log == ["prepare", "connect", "open", "cleanup:after_keys", "cleanup:after_logs", "release_all",
                       "step:after_keys", "step:after_logs", "link.close"]
    assert ("error: rune_attempts.jsonl could not be opened", True) in env.lines
    assert env.stops == [] and not (env.out / "stop.json").exists()


@pytest.mark.parametrize("step", ["prepare", "open"])
def test_extras_prepare_and_open_run_before_their_cancel_check(env, extras, monkeypatch, step):
    """C20 a2/a3 (U25R m2): a stop flagged before `extras.prepare` (while the route loads) or before `extras.open` (while
    the leg log opens) still lets that call run, because each cancel check comes after its step: a run cancelled there
    asks the extras for cleanup steps and `stop_keys` only after they were prepared and opened. Ends 0, `cancelled`."""
    if step == "prepare":
        real_load = session._load_route

        def load(map_csv, character):
            result = real_load(map_csv, character)
            env.session.stop("button")
            return result

        monkeypatch.setattr(session, "_load_route", load)
    else:
        real_open = session.JsonlLegLog.open

        def open_log(*args, **kwargs):
            result = real_open(*args, **kwargs)
            env.session.stop("button")
            return result

        monkeypatch.setattr(session.JsonlLegLog, "open", open_log)
    assert env.run() == 0
    assert step in env.log and env.walks == 0
    stop_json = _json(env.out / "stop.json")
    assert stop_json["reason"] == "cancelled" and stop_json["trigger_source"] == "button"
    assert _ended(env.events).text == "cancelled/button"


def _leg_ends(env) -> list[tuple[int, int, str]]:
    return [(rec["lap"], rec["leg"], rec["outcome"]) for rec in _lines(env.out / session.LEGS_FILE)]


def _hooked(extras: FakeExtras) -> list[tuple[int, int, str]]:
    return [(ev.lap, ev.leg, str(ev.record.outcome)) for ev in extras.legs]


def _time_out_once(monkeypatch, at: tuple[int, int], keep_moves: bool) -> list:
    """Wrap `RouteWalker.walk_leg` so the first leg `at` (lap, leg) comes back `TIMED_OUT`, with its moves or none."""
    original = RouteWalker.walk_leg
    done: list = []

    def walk_leg(self, lap, leg, src, dst):
        rec = original(self, lap, leg, src, dst)
        if (lap, leg) == at and not done:
            done.append(rec)
            rec = dataclasses.replace(rec, outcome=LegOutcome.TIMED_OUT, moves=rec.moves if keep_moves else (),
                                      off_graph=0)
        return rec

    monkeypatch.setattr(RouteWalker, "walk_leg", walk_leg)
    return done


def test_extras_between_legs_follows_each_reached_leg(env, extras):
    """C20 a4: the hook reaches the walker; one `BetweenLegs` per leg in `legs.jsonl`, all reached here."""
    assert env.run() == 0
    ends = _leg_ends(env)
    assert len(ends) > 2 and all(outcome == "reached" for _, _, outcome in ends)
    assert _hooked(extras) == ends


def test_extras_between_legs_follows_a_timed_out_leg_that_made_a_move(env, extras, monkeypatch):
    """C20 a4 (R10): a TIMED_OUT leg that sent a move gets the hook too (the walker then tries the same stop again)."""
    done = _time_out_once(monkeypatch, (1, 1), keep_moves=True)
    assert env.run() == 0
    assert done and done[0].moves  # the leg really moved
    ends = _leg_ends(env)
    assert (1, 1, "timed_out") in ends and _hooked(extras) == ends


def test_extras_between_legs_never_follows_a_lost_leg(env, extras, monkeypatch):
    """C20 a4: a TIMED_OUT leg with no move is the lost-leg sink's, which stops the walker: no hook after it."""
    _time_out_once(monkeypatch, (1, 1), keep_moves=False)
    assert env.run() == 10
    assert _json(env.out / "stop.json")["reason"] == "no_position"
    assert (1, 1, "timed_out") in _leg_ends(env)
    assert [(lap, leg) for lap, leg, _ in _hooked(extras)] == [(0, 0), (1, 0)]


def test_extras_on_stop_runs_before_the_walker_stops(env, extras, monkeypatch):
    """C20 a5: `_on_stop` calls `extras.on_stop()` before `walker.stop_now()`."""
    _log_stop_now(monkeypatch, env.log)

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 1):
            env.session.stop("button")

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 0
    assert env.log.count("on_stop") == 1 and env.log.index("on_stop") + 1 == env.log.index("stop_now")
    assert _json(env.out / "stop.json")["reason"] == "stopped"


def test_extras_on_stop_runs_for_a_stop_in_the_countdown(env, extras, monkeypatch):
    """C20 a5: a stop in the countdown reaches `extras.on_stop` though the walker was never handed over."""
    _log_stop_now(monkeypatch, env.log)
    env.countdown_s = 5.0
    env.on_sleep = lambda n: env.session.stop("button") if n == 2 else None
    assert env.run() == 0
    assert "on_stop" in env.log and "stop_now" not in env.log and "after_walk" not in env.log
    assert env.walks == 0 and _json(env.out / "stop.json")["reason"] == "cancelled"


def test_without_extras_a_stop_logs_no_extras_line(env, monkeypatch):
    """C20 a1 at `_on_stop`: with `extras=None` a stop calls nothing of the extras, so it logs no error line (a
    mutant that calls `extras.on_stop()` on None would log `on_stop failed: extras: AttributeError: ...`)."""
    env.lines = []

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 1):
            env.session.stop("button")

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 0
    assert _json(env.out / "stop.json")["reason"] == "stopped"
    assert [text for text, error in env.lines if error] == []


@pytest.mark.parametrize("source", ["hotkey", "sigint", "timer"])
def test_a_raising_extras_on_stop_still_stops_the_walk(env, extras, monkeypatch, source):
    """C20 a5b (RUNE224-U05b I1): `on_stop` runs on the stop worker's thread with no `try` around it; a raise in
    `extras.on_stop` is one error line and the walker is still stopped (F12, Ctrl+C and `--minutes` each)."""
    extras.on_stop_raises = RuntimeError("boom")
    env.later_stop = True
    env.lines = []
    hooked: list = []
    monkeypatch.setattr(threading, "excepthook", hooked.append)
    _log_stop_now(monkeypatch, env.log)

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 1):
            env.stops[0].trigger(source)
            env.stops[0].deliver()

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 0
    assert env.log.count("stop_now") == 1
    stop_json = _json(env.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("stopped", source)
    assert [text for text, error in env.lines if error] == ["on_stop failed: extras: RuntimeError: boom"]
    assert hooked == []


@pytest.mark.parametrize(("walker_reason", "end", "source", "code", "stop_reason"), [
    ("stopped", "link_down", None, 1, "link_down"),
    ("max_laps", "no_position", None, 10, "no_position"),
    ("max_laps", "off_graph", None, 10, "off_graph"),
    ("max_laps", "off_map", None, 10, "off_map"),
    ("max_laps", "no_route", None, 14, "no_route"),  # also a trip after the last leg of a --laps run (test 13d)
    ("stopped", "no_route", "hotkey", 14, "no_route"),  # no user-stop guard: the trigger's source goes into stop.json
    ("max_laps", "bad_minimap", None, 12, "bad_minimap"),
    ("max_laps", None, None, 0, "max_laps"),  # None: today's mapping
    ("off_map", None, None, 10, "off_map"),
    ("stopped", None, "hotkey", 0, "stopped"),
])
def test_extras_end_reason_maps_to_the_exit_code(env, extras, monkeypatch, walker_reason, end, source, code,
                                                 stop_reason):
    """C20 a6 (and H157's `no_route` → 14, H150's trip `bad_minimap` → 12): the extras' end is read from the summary."""
    summary = RunSummary(0, 1, walker_reason)

    def run(self):
        env.stops[0].trigger_source = source
        return Success(summary)

    monkeypatch.setattr(RouteWalker, "run", run)
    extras.end = end
    env.lines = []
    assert env.run() == code
    stop_json = _json(env.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == (stop_reason, source)
    assert extras.summaries == [summary]
    assert env.lines[-1] == (f"stopped: {stop_reason}" + ("" if source is None else f" ({source})"), False)


def test_a_trip_no_route_ends_14_after_the_trips_own_line(env, extras):
    """C20 amendment (5) at the seam: the trip's own line (through `RunParts.log`, with the error flag), then the
    session's `stopped: no_route`, in that order; exit 14, `stop.json` reason `no_route`."""
    def on_call(name: str) -> None:
        if name == "after_walk":
            assert extras.parts is not None
            extras.parts.log("rune trip: no route to the rune", True)

    extras.on_call = on_call
    extras.end = "no_route"
    env.lines = []
    assert env.run() == 14
    assert _json(env.out / "stop.json")["reason"] == "no_route"
    assert env.lines[-2:] == [("rune trip: no route to the rune", True), ("stopped: no_route", False)]
    assert _ended(env.events).text == "no_route/"


def test_extras_end_reason_is_not_asked_without_a_summary(env, extras, monkeypatch):
    """C20 step 9: a walk that raised has no summary, so `end_reason` is not asked; `after_walk` still runs."""
    monkeypatch.setattr(RouteWalker, "run", _raise_kaboom)
    extras.end = "no_route"
    assert env.run() == 7
    assert "after_walk" in env.log and "end_reason" not in env.log
    assert _json(env.out / "stop.json")["reason"] == "error"


def test_extras_keys_land_in_session_json_and_stop_json(env, extras):
    """C20 a7: `session_keys` after the walk's own keys (no key in both), `stop_keys` in `stop.json`."""
    assert env.run() == 0
    assert not set(extras.keys) & WALK_KEYS
    data = _json(env.out / "session.json")
    assert set(data) == WALK_KEYS | set(extras.keys)
    assert {key: data[key] for key in extras.keys} == extras.keys
    assert _json(env.out / "stop.json") == {"reason": "max_laps", "rune_trips": 0, "trigger_ns": None,
                                            "trigger_source": None}


def test_a_raising_extras_cleanup_still_writes_stop_json_and_closes(env, extras):
    """C20 a8 (RUNE224-U05b M2): a raise in `extras.cleanup` is one error line per phase and adds no steps; `stop.json`
    is still written with the run's own reason, and the link and the stop control are still closed."""
    extras.cleanup_raises = RuntimeError("boom")
    env.lines = []
    assert env.run() == 0
    assert _json(env.out / "stop.json")["reason"] == "max_laps"
    assert env.log[-2:] == ["link.close", "stop.close"] and not any(name.startswith("step:") for name in env.log)
    assert [text for text, error in env.lines if error] == ["cleanup failed: extras: RuntimeError: boom"] * 2
