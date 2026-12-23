"""DES-B2b unit F1: what `RunSession` gives a farm run (the seven members of `FarmMembers`, `gate_sends`, `use_stimulus`,
`_FirstRelease`, `StopReport`), over the seams and fakes of test_session.py."""
import json
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace

import pytest
import test_session
from returns.pipeline import is_successful
from returns.result import Failure, Success
from test_session import FakeExtras, _cleanup_names, _ended, _kinds, _log_stop_now, _no_run_thread_left
from test_walk_cli import _json, _lines, _patch_walk_leg

from src.input import input_layer
from src.input.input_layer import InputError
from src.input.protocol import Key, MoveKeys
from src.route import session
from src.route.session import RunEvent, RunSession, StopReport
from src.route.walker import BetweenLegs, BetweenMoves, HookDid, LapStep, RouteWalker, RunSummary

env = test_session.env  # the fixture, shared
_no_real_blelink = test_session._no_real_blelink  # autouse here too: no test may build a real BleLink
MOUSE = StopReport(22, "human_input", "The mouse was moved.")
NO_HUD = StopReport(28, "hud_lost", "Helix cannot read the HP bar.")
END = "extras.ended"


class FarmFake(FakeExtras):
    """`FakeExtras` with the seven members of a farm run. `reports` is what `stop_report` answers per source."""

    def __init__(self, log: list[str]) -> None:
        super().__init__(log)
        self.keys_of_class = MoveKeys()
        self.ready_answer = Success(None)
        self.plan: Callable[[], None] | None = None
        self.reports: dict[str | None, StopReport] = {}
        self.asked: list[str | None] = []
        self.ends: list[tuple] = []
        self.moves: list[BetweenMoves] = []

    def move_keys(self) -> MoveKeys:
        self._called("move_keys")
        return self.keys_of_class

    @property
    def between_moves(self) -> Callable[[BetweenMoves], HookDid]:
        return self._between_moves

    def _between_moves(self, ev: BetweenMoves) -> HookDid:
        self.moves.append(ev)
        return HookDid.NOTHING

    @property
    def next_rotation(self) -> Callable[[BetweenLegs], LapStep]:
        return self._next_rotation

    def _next_rotation(self, ev: BetweenLegs) -> LapStep:
        return LapStep.GO_ON

    def ready(self):
        self._called("ready")
        return self.ready_answer

    def body(self):
        self._called("body")
        return self.plan

    def stop_report(self, trigger_source: str | None) -> StopReport | None:
        self.asked.append(trigger_source)
        self._called("stop_report")
        return self.reports.get(trigger_source)

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        self.ends.append((code, reason, trigger_source))
        self._called("ended")


@pytest.fixture
def farm(env) -> FarmFake:
    env.lines = []
    env.extras = FarmFake(env.log)
    env.more = {"gate_sends": True}
    return env.extras


def _stop_json(env) -> dict:
    return _json(env.out / "stop.json")


# ---- ready() ---------------------------------------------------------------------------------------------------------

def test_ready_runs_after_the_countdown_and_before_may_walk(env, farm):
    env.countdown_s = 2.0
    env.on_sleep = lambda n: env.log.append(f"sleep {n}")

    def may_walk() -> bool:
        env.log.append("may_walk")
        return True

    env.may_walk = may_walk
    assert env.run() == 0
    at = [env.log.index(name) for name in ("before_countdown", "sleep 1", "sleep 2", "ready", "may_walk", "body")]
    assert at == sorted(at) and env.log.count("ready") == 1
    assert _ended(env.events).text == "max_laps/"


def test_ready_refused_gives_its_code_reason_and_detail(env, farm):
    farm.ready_answer = Failure(NO_HUD)
    env.may_walk = lambda: pytest.fail("asked after a refused start")
    assert env.run() == 28
    assert _stop_json(env) == {"reason": "hud_lost", "detail": NO_HUD.detail, "rune_trips": 0, "trigger_ns": None,
                               "trigger_source": None}
    assert env.lines[-2:] == [("stopped: hud_lost", False), (NO_HUD.detail, True)]
    assert env.walks == 0 and env.link.plays == 0 and "running" not in _kinds(env.events) and "body" not in env.log
    assert farm.ends == [(28, "hud_lost", None)]
    assert _ended(env.events) == RunEvent("ended", "hud_lost/", code=28, data=NO_HUD)
    end = _lines(env.out / "steps.jsonl")[-1]
    assert (end["ev"], end["reason"], end["code"]) == ("end", "hud_lost", 28)


@pytest.mark.parametrize("later", [False, True])
@pytest.mark.parametrize(("source", "code", "reason"), [("human_input", 22, "human_input"), ("hotkey", 0, "cancelled")])
def test_a_trigger_during_ready_wins_over_its_failure(env, farm, later, source, code, reason):
    """The check fails because of the stop, or beside it: the stop is the cause, not the check."""
    env.later_stop = later
    farm.ready_answer = Failure(NO_HUD)
    farm.reports = {"human_input": MOUSE}
    farm.on_call = lambda name: env.session.stop(source) if name == "ready" else None
    assert env.run() == code
    assert (_stop_json(env)["reason"], _stop_json(env)["trigger_source"]) == (reason, source)
    assert _stop_json(env).get("detail") == (MOUSE.detail if code else None)
    assert farm.asked == [source] and env.walks == 0 and farm.ends == [(code, reason, source)]


def test_ready_is_not_called_when_cancelled_in_the_countdown(env, farm):
    env.countdown_s = 3.0
    farm.reports = {"human_input": MOUSE}
    env.on_sleep = lambda n: env.session.stop("human_input") if n == 1 else None
    assert env.run() == 22
    assert "ready" not in env.log and len(env.sleeps) == 1 and farm.asked == ["human_input"]
    assert _stop_json(env)["detail"] == MOUSE.detail


# ---- the exit mapping ------------------------------------------------------------------------------------------------

def _end_as(env, monkeypatch, farm, end: str, source: str | None) -> None:
    """The walk ends as `end`, with the stop control holding `source`."""
    def run(self):
        env.stops[0].trigger_source = source
        if end == "crash":
            raise RuntimeError("kaboom")
        return Success(RunSummary(0, 1, "stopped" if end == "no_route" else end))

    farm.end = "no_route" if end == "no_route" else None
    monkeypatch.setattr(RouteWalker, "run", run)


@pytest.mark.parametrize("end", ["link_down", "no_route", "bad_minimap", "off_map", "unreached", "stopped", "crash"])
def test_stop_report_wins_over_each_end(env, farm, monkeypatch, end):
    farm.reports = {"human_input": MOUSE}
    _end_as(env, monkeypatch, farm, end, "human_input")
    assert env.run() == 22
    payload = _stop_json(env)
    assert (payload["reason"], payload["detail"]) == ("human_input", MOUSE.detail)
    assert payload.get("error") == ("RuntimeError: kaboom" if end == "crash" else None)
    assert farm.ends == [(22, "human_input", "human_input")] and _ended(env.events).data == MOUSE


def test_stop_report_wins_over_another_player(env, farm, monkeypatch):
    cause = StopReport(15, session.OTHER_PLAYER, "Another player came.")
    farm.reports = {session.OTHER_PLAYER: cause}
    _end_as(env, monkeypatch, farm, "stopped", session.OTHER_PLAYER)
    assert env.run() == 15 and _stop_json(env)["detail"] == cause.detail


def test_a_report_with_the_reason_bad_minimap_is_not_rewritten(env, farm, monkeypatch):
    """`capture_broken` and the size line are for the walker's own `bad_minimap` end."""
    farm.reports = {"watch": StopReport(12, "bad_minimap", "The picture stopped.")}
    env.positions.size_changed = ((162, 82), (170, 90))
    _end_as(env, monkeypatch, farm, "stopped", "watch")
    assert env.run() == 12
    assert _stop_json(env)["detail"] == "The picture stopped." and "error" not in _stop_json(env)


def test_hotkey_first_keeps_exit_0(env, farm, monkeypatch):
    farm.reports = {"human_input": MOUSE}

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 1):
            env.session.stop("hotkey")
            env.session.stop("human_input")  # later: it changes nothing

    _patch_walk_leg(monkeypatch, before)
    assert env.run() == 0
    assert _stop_json(env)["reason"] == "stopped" and "detail" not in _stop_json(env)
    assert farm.asked == ["hotkey"] and farm.ends == [(0, "stopped", "hotkey")] and _ended(env.events).data is None


@pytest.mark.parametrize(("end", "source", "code", "reason"), [
    ("link_down", None, 1, "link_down"), ("no_route", None, 14, "no_route"), ("bad_minimap", None, 12, "bad_minimap"),
    ("off_map", None, 10, "off_map"), ("unreached", None, 13, "unreached"), ("crash", "hotkey", 7, "error"),
    ("stopped", "off_graph", 10, "off_graph"), ("stopped", "timer", 0, "stopped"),
    ("stopped", session.OTHER_PLAYER, 15, session.OTHER_PLAYER), ("max_laps", None, 0, "max_laps"),
])
def test_none_keeps_todays_mapping(env, farm, monkeypatch, end, source, code, reason):
    _end_as(env, monkeypatch, farm, end, source)
    assert env.run() == code
    assert _stop_json(env)["reason"] == reason and "detail" not in _stop_json(env)
    assert farm.asked == [source] and farm.ends == [(code, reason, source)]


def _fail_leg(env, monkeypatch, lap: int, leg: int) -> None:
    """The board refuses every key of one leg, so it fails until the run ends `unreached` (H153)."""
    def before(at_lap: int, at_leg: int) -> None:
        env.link.reject = (at_lap, at_leg) == (lap, leg)

    _patch_walk_leg(monkeypatch, before)


@pytest.mark.parametrize("farmed", [False, True])
@pytest.mark.parametrize(("lap", "leg", "stop"), [(0, 0, 1), (1, 0, 2), (1, 3, 5), (1, -1, 1), (2, -1, 1)])
def test_stop_json_names_the_stop_that_failed(env, request, monkeypatch, farmed, lap, leg, stop):
    """Counted from 1, as the walker's end line counts it: lap 0 walks to stop 1, and a lap's last leg (`leg` -1 here)
    goes back to stop 1. In every run, not only in a farm run."""
    if farmed:
        request.getfixturevalue("farm")
    env.lines, env.laps = [], 2
    env.positions.world.pos = tuple(map(float, env.rotation[1].minimap_position))  # not at stop 1: lap 0 has a way to go
    _fail_leg(env, monkeypatch, lap, leg % len(env.rotation))
    assert env.run() == 13
    assert (_stop_json(env)["reason"], _stop_json(env)["stop"]) == ("unreached", stop)
    assert [text for text, _ in env.lines if text.startswith(f"the character did not reach stop {stop} at ")]


def test_only_an_unreached_end_names_a_stop(env, farm, monkeypatch):
    """A user's stop on the third failed leg wins over `unreached`, and so does the extras' own cause: neither has it."""
    _fail_leg(env, monkeypatch, 1, 0)
    real = RouteWalker.run
    source = ["hotkey"]

    def run(self):
        ended = real(self)
        env.stops[-1].trigger_source = source[0]
        return ended

    monkeypatch.setattr(RouteWalker, "run", run)
    assert env.run() == 0
    assert _stop_json(env)["reason"] == "stopped" and "stop" not in _stop_json(env)
    farm.reports, source[0] = {"human_input": MOUSE}, "human_input"
    env.out = env.out.with_name("second")
    assert env.run() == 22
    assert _stop_json(env)["reason"] == "human_input" and "stop" not in _stop_json(env)


def test_an_unreached_end_without_a_leg_names_no_stop(env, farm, monkeypatch):
    _end_as(env, monkeypatch, farm, "unreached", None)
    assert env.run() == 13
    assert "stop" not in _stop_json(env)


# ---- body() ----------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("source", "code", "reason"), [(None, 0, "plan_done"), ("hotkey", 0, "stopped"),
                                                       ("human_input", 22, "human_input")])
def test_body_runs_in_place_of_the_walker(env, farm, source, code, reason):
    ran: list[str] = []
    farm.reports = {"human_input": MOUSE}

    def plan() -> None:
        ran.append(threading.current_thread().name)
        assert _kinds(env.events)[-1] == "running"
        if source is not None:
            env.session.stop(source)

    farm.plan = plan
    assert env.run() == code
    assert ran == [threading.current_thread().name] and env.walks == 0
    assert _stop_json(env)["reason"] == reason and farm.ends == [(code, reason, source)]
    assert env.log.index("after_walk") < env.log.index("stop_report") and "end_reason" not in env.log
    assert _no_run_thread_left()


def test_a_body_that_crashes_is_exit_7(env, farm):
    def plan() -> None:
        raise RuntimeError("kaboom")

    farm.plan = plan
    assert env.run() == 7
    assert (_stop_json(env)["reason"], _stop_json(env)["error"]) == ("error", "RuntimeError: kaboom")
    assert farm.ends == [(7, "error", None)] and "after_walk" in env.log


def test_walker_is_not_handed_over_with_a_body(env, farm, monkeypatch):
    """`stop_now` starts a guard thread that ends only with `walker.run()`: here it would run for ever."""
    _log_stop_now(monkeypatch, env.log)
    farm.plan = lambda: env.session.stop("hotkey")
    assert env.run() == 0
    assert "stop_now" not in env.log and "on_stop" in env.log and _no_run_thread_left()


# ---- ended() ---------------------------------------------------------------------------------------------------------

def test_ended_once_after_link_close_and_before_stop_close(env, farm, monkeypatch):
    cleaned = _cleanup_names(monkeypatch)
    assert env.run() == 0
    assert cleaned[0][-3:] == ["link.close", END, "stop.close"]
    assert env.log[-3:] == ["link.close", "ended", "stop.close"] and farm.ends == [(0, "max_laps", None)]


@pytest.mark.parametrize("code", [3, 4, 2, 9])
def test_ended_gets_the_code_of_each_early_return(env, farm, code):
    if code == 3:
        env.first = Failure("no picture")
    elif code == 4:
        env.link.connect_result = Failure("no board")
    elif code == 2:
        farm.opened = Failure("no folder")
    else:
        env.stop_start = Failure("no hook")
    assert env.run() == code
    assert farm.ends == [(code, None, None)] and farm.asked == []


def test_ended_after_a_cancel_before_the_countdown(env, farm):
    env.link.on_connect = lambda: env.session.stop("hotkey")
    assert env.run() == 0
    assert farm.ends == [(0, "cancelled", "hotkey")]


def test_ended_gets_7_and_none_after_an_exception(env, farm):
    """An exception that leaves run(): never the stale 0, although a stop was asked for."""
    def after_walk(name: str) -> None:
        if name == "after_walk":
            env.session.stop("hotkey")
            raise OSError("boom")

    farm.on_call = after_walk
    with pytest.raises(OSError, match="boom"):
        env.run()
    assert farm.ends == [(7, None, "hotkey")] and _ended(env.events).code is None


def test_ended_is_not_called_when_prepare_refused(env, farm):
    farm.prepared = Failure("no kit")
    assert env.run() == 5
    assert farm.ends == []


def test_ended_event_comes_after_extras_ended(env, farm):
    seen: list[list[str]] = []
    farm.on_call = lambda name: seen.append(_kinds(env.events)) if name == "ended" else None
    assert env.run() == 0
    assert len(seen) == 1 and "ended" not in seen[0]


def test_an_ended_that_raises_is_one_line_and_the_rest_goes_on(env, farm):
    def ended(name: str) -> None:
        if name == "ended":
            raise OSError("disk")

    farm.on_call = ended
    assert env.run() == 0
    assert (f"cleanup failed: {END}: OSError: disk", True) in env.lines and env.log[-1] == "stop.close"


# ---- what the walker and the input layer get -------------------------------------------------------------------------

@pytest.mark.parametrize("gated", [True, False])
def test_gate_sends_blocks_a_key_after_trigger(env, farm, monkeypatch, gated):
    """A key still in its reaction wait when the stop comes is not sent, from the moment of the trigger: here `on_stop`
    has not run yet. Without the gate the same key goes out (the walker's own 50 ms guard is for that)."""
    env.more = {"gate_sends": gated}
    env.later_stop = True
    got: list = []

    def plan() -> None:
        monkeypatch.setattr(input_layer, "_sleep", lambda s: env.session.stop("human_input"))
        got.append(farm.parts.layer.walk(Key.LEFT, 100.0, stimulus_ns=input_layer._clock()))
        assert "on_stop" not in env.log

    farm.plan = plan
    env.run()
    assert env.link.plays == (0 if gated else 1)
    assert (got[0] == Failure(InputError.ABORTED)) is gated


def test_the_walk_gets_the_farms_keys_and_hooks(env, farm):
    farm.keys_of_class = MoveKeys(jump=Key.SPACE)
    env.more = {"gate_sends": True, "use_stimulus": False}
    env.link.on_connect = lambda: env.log.append("connect")
    assert env.run() == 0
    config = farm.parts.config
    assert (config.between_moves, config.next_rotation) == (farm.between_moves, farm.next_rotation)
    assert config.between_legs == farm.between_legs and config.use_stimulus is False
    assert farm.parts.layer._keys == MoveKeys(jump=Key.SPACE) and farm.moves
    assert env.log.index("connect") < env.log.index("move_keys") < env.log.index("open")


@pytest.mark.parametrize("extras", [False, True])
def test_defaults_leave_walk_and_rune_run_as_they_are(env, extras, monkeypatch):
    """A plain walk, and extras without the seven members (the rune run until F1's second piece)."""
    built: list = []
    real = session.InputLayer
    monkeypatch.setattr(session, "InputLayer", lambda *a, **k: (built.append(real(*a, **k)), built[-1])[1])
    walkers: list[RouteWalker] = []
    real_init = RouteWalker.__init__
    monkeypatch.setattr(RouteWalker, "__init__", lambda self, *a, **k: (walkers.append(self), real_init(self, *a, **k))[1])
    cleaned = _cleanup_names(monkeypatch)
    env.lines = []
    if extras:
        env.extras = FakeExtras(env.log)
    assert env.run() == 0
    assert (built[0]._stopped, built[0]._keys) == (None, MoveKeys())
    config = walkers[0]._config
    assert (config.use_stimulus, config.between_moves, config.next_rotation) == (True, None, None)
    assert END not in cleaned[0]
    assert ("Focus the game window. Starting in 0 s. F12 stops.", False) in env.lines
    assert set(_stop_json(env)) - {"rune_trips"} == {"reason", "trigger_ns", "trigger_source"}
    assert _ended(env.events) == RunEvent("ended", "max_laps/", code=0)


def test_extras_with_some_of_the_seven_are_refused(env):
    """Left out by mistake, `ready` or `stop_report` would be skipped without a word."""
    class Half(FakeExtras):
        def ready(self):
            return Success(None)

    env.extras = Half(env.log)
    with pytest.raises(TypeError, match="Half has ready but not move_keys, between_moves"):
        env.build()


@pytest.mark.parametrize(("countdown_s", "line"), [(0.0, "Bringing the game to the front. F12 stops."),
                                                   (2.0, "Focus the game window. Starting in 2 s. F12 stops.")])
def test_the_start_line_of_a_gated_run(env, farm, countdown_s, line):
    env.countdown_s = countdown_s
    assert env.run() == 0
    assert [text for text, _ in env.lines if text.endswith("F12 stops.")] == [line]


# ---- _FirstRelease and RunParts' two last fields ----------------------------------------------------------------------

class ScriptLink:
    """A link whose `release_all` gives the next of `answers`; an exception is raised."""

    def __init__(self, *answers) -> None:
        self.answers = list(answers)

    def play(self, steps):
        return ("played", steps)

    def release_all(self):
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return answer


def _report(done_ns: int) -> SimpleNamespace:
    return SimpleNamespace(done_ns=done_ns)


def test_first_release_that_fails_is_not_the_one_kept():
    late, early = _report(30), _report(20)
    link = ScriptLink(Failure(InputError.LINK_LOST), Success(late), Success(early), Success(_report(40)))
    first = session._FirstRelease(link, lambda: True)
    assert first.release_all() == Failure(InputError.LINK_LOST) and first.first() is None
    assert first.release_all() == Success(late) and first.first() is late
    first.release_all()  # sent later on another thread, answered earlier
    first.release_all()
    assert first.first() is early


def test_a_release_sent_before_the_trigger_does_not_count():
    """It counts by the moment it was sent, so also when the trigger comes while the link works on it."""
    ending = [False]

    class Slow(ScriptLink):
        def release_all(self):
            ending[0] = True
            return super().release_all()

    kept = _report(2)
    first = session._FirstRelease(Slow(Success(_report(1)), Success(kept)), lambda: ending[0])
    first.release_all()
    assert first.first() is None
    first.release_all()
    assert first.first() is kept


def test_the_links_answer_and_its_exception_pass_through():
    odd = object()
    first = session._FirstRelease(ScriptLink(odd, OSError("gone")), lambda: True)
    assert first.play((1,)) == ("played", (1,))
    assert first.release_all() is odd and first.first() is None  # an answer it cannot read is still the caller's
    with pytest.raises(OSError, match="gone"):
        first.release_all()


def test_a_hanging_release_does_not_hold_up_the_next():
    hang, entered = threading.Event(), threading.Event()
    kept = _report(5)

    class Hanging(ScriptLink):
        def release_all(self):
            if threading.current_thread().name == "hangs":
                entered.set()
                hang.wait(10)
            return super().release_all()

    first = session._FirstRelease(Hanging(Success(kept), Success(_report(9))), lambda: True)
    slow = threading.Thread(target=first.release_all, name="hangs", daemon=True)
    slow.start()
    try:
        assert entered.wait(5)
        start = time.perf_counter()
        assert first.release_all() == Success(kept)
        assert time.perf_counter() - start < 0.25 and slow.is_alive() and first.first() is kept
    finally:
        hang.set()
        slow.join(5)


def test_ending_takes_no_lock(env, farm):
    """Another thread holds `_stop_lock` (the simulator's stop control runs the first `stop_now` under it): a release is
    back at once all the same, and it counts."""
    done: list = []

    def plan() -> None:
        env.session.stop("hotkey")
        held, free = threading.Event(), threading.Event()

        def hold() -> None:
            with env.session._stop_lock:
                held.set()
                free.wait(10)

        holder = threading.Thread(target=hold, daemon=True)
        holder.start()
        assert held.wait(5)
        try:
            worker = threading.Thread(target=lambda: done.append(farm.parts.layer.release_all()), daemon=True)
            worker.start()
            worker.join(2)
            done.append(worker.is_alive())
        finally:
            free.set()
            holder.join(5)
        done.append(farm.parts.released())

    farm.plan = plan
    assert env.run() == 0
    assert is_successful(done[0]) and done[1] is False and done[2] is done[0].unwrap()


@pytest.mark.parametrize("gated", [False, True])
def test_no_object_between_without_gate_sends(env, farm, gated):
    env.more = {"gate_sends": gated}
    farm.plan = lambda: env.session.stop("hotkey")
    assert env.run() == 0
    assert (farm.parts.layer._link is env.link) is not gated
    assert (farm.parts.released() is not None) is gated  # the cleanup's own release, sent after the stop


def test_run_parts_trigger_reads_the_control_that_came_later(env, farm):
    """`attach` comes before the stop control is made; the two fields are asked in the cleanup."""
    seen: list = []
    farm.on_call = lambda name: seen.append(farm.parts.trigger()) if name in ("attach", "step:after_keys") else None
    farm.plan = lambda: env.session.stop("hotkey")
    assert env.run() == 0
    assert seen == [(None, None), (env.stops[0].trigger_ns, "hotkey")] and seen[1][0] is not None
    assert json.loads((env.out / "stop.json").read_text(encoding="utf-8"))["trigger_ns"] == seen[1][0]


def test_run_parts_defaults_are_nothing():
    assert session.RunParts.trigger() == (None, None) and session.RunParts.released() is None
    assert RunSession.__init__.__kwdefaults__["gate_sends"] is False
    assert RunSession.__init__.__kwdefaults__["use_stimulus"] is True
