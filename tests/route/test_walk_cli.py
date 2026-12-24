"""Plan task B19: the runtime stop control and capture helpers (`src/route/runtime.py`) and the walk CLI (`walk.py`).

No test here installs a real hook except the Windows-only one marked below, and none sends a key."""

import inspect
import itertools
import json
import signal
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.classes import Kanna
from src.input import input_layer, link_repair
from src.input.link import InputError
from src.route import runtime, session, step_log_writer, walk
from src.route.character import CharacterLocator
from src.route.leg_log import LegOutcome, LegRecord, MemorySink, MoveEntry
from src.route.runtime import StopControl
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import STALE, RouteWalker, RunSummary


class Remove:
    """The `remove()` callable a fake `_install_hook` returns; counts its calls."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self) -> None:
        self.calls += 1


@pytest.fixture
def hook(monkeypatch):
    """Replace the real hook with a recording fake; yields its `Remove`."""
    remove = Remove()
    monkeypatch.setattr(StopControl, "_install_hook", lambda self: remove)
    return remove


@pytest.fixture
def saved_sigint():
    """Safety net on top of what close() does: restore the SIGINT handler the test started with."""
    before = signal.getsignal(signal.SIGINT)
    try:
        yield before
    finally:
        signal.signal(signal.SIGINT, before)  # pyright: ignore[reportArgumentType]


def _worker_alive() -> bool:
    return any(t.name == "stop-control" and t.is_alive() for t in threading.enumerate())


def test_trigger_returns_at_once_while_on_stop_blocks(hook, saved_sigint):
    entered = threading.Event()

    def on_stop() -> None:
        entered.set()
        time.sleep(1.0)

    stop = StopControl(on_stop)
    assert is_successful(stop.start())
    try:
        t0 = time.perf_counter()
        stop.trigger()
        elapsed = time.perf_counter() - t0
        assert elapsed < 0.010
        assert entered.wait(1.0)
    finally:
        stop.close()


def test_trigger_twice_calls_on_stop_once(hook, saved_sigint):
    calls: list[int] = []
    done = threading.Event()

    def on_stop() -> None:
        calls.append(1)
        done.set()

    stop = StopControl(on_stop)
    assert is_successful(stop.start())
    try:
        stop.trigger()
        stop.trigger()
        assert done.wait(1.0)
    finally:
        stop.close()
    assert calls == [1]


def test_first_trigger_keeps_its_source_and_time(hook, saved_sigint):
    stop = StopControl(lambda: None)
    stop.trigger("sigint")
    first_ns = stop.trigger_ns
    stop.trigger()
    assert stop.trigger_source == "sigint" and stop.asked == 2  # the second one ends a repair under way (B4 2.7a)
    assert first_ns is not None and stop.trigger_ns == first_ns


def test_sigint_handler_triggers_on_stop_once(hook, saved_sigint):
    ran = threading.Event()
    calls: list[int] = []

    def on_stop() -> None:
        calls.append(1)
        ran.set()

    stop = StopControl(on_stop)
    assert is_successful(stop.start())
    try:
        handler = signal.getsignal(signal.SIGINT)
        assert callable(handler) and handler is not saved_sigint
        handler(signal.SIGINT, None)
        assert stop.trigger_source == "sigint"  # set synchronously
        assert ran.wait(1.0)
    finally:
        stop.close()
    assert calls == [1]


def test_ctrl_c_while_the_main_thread_holds_the_lock_does_not_deadlock(hook, saved_sigint):
    """B19-R M1: the SIGINT handler runs on the main thread, also while main holds the lock (walk's lost-leg sink calls
    trigger() on main; close() runs on main). The non-blocking acquire fails fast on a plain Lock instead of hanging."""
    ran = threading.Event()
    stop = StopControl(ran.set)
    assert is_successful(stop.start())
    try:
        with stop._lock:  # pyright: ignore[reportPrivateUsage]
            assert stop._lock.acquire(blocking=False)  # pyright: ignore[reportPrivateUsage]
            stop._lock.release()  # pyright: ignore[reportPrivateUsage]
            signal.raise_signal(signal.SIGINT)  # the handler runs here, on this thread, inside the lock
            assert stop.trigger_source == "sigint"
        assert ran.wait(1.0)
    finally:
        stop.close()


def test_close_without_trigger_undoes_start(hook, saved_sigint):
    calls: list[int] = []
    stop = StopControl(lambda: calls.append(1))
    assert is_successful(stop.start())
    assert _worker_alive()
    stop.close()
    assert calls == []
    assert not _worker_alive()
    assert hook.calls == 1
    assert signal.getsignal(signal.SIGINT) is saved_sigint
    stop.close()
    assert hook.calls == 1


def test_close_before_start_does_nothing(hook, saved_sigint):
    stop = StopControl(lambda: None)
    stop.close()
    assert signal.getsignal(signal.SIGINT) is saved_sigint
    assert hook.calls == 0


def test_close_keeps_a_handler_installed_after_start(hook, saved_sigint):
    def x(signum, frame) -> None:
        pass

    stop = StopControl(lambda: None)
    assert is_successful(stop.start())
    signal.signal(signal.SIGINT, x)
    stop.close()
    assert signal.getsignal(signal.SIGINT) is x


def test_second_close_keeps_a_handler_installed_after_the_first(hook, saved_sigint):
    def x(signum, frame) -> None:
        pass

    stop = StopControl(lambda: None)
    assert is_successful(stop.start())
    stop.close()
    signal.signal(signal.SIGINT, x)
    stop.close()
    assert signal.getsignal(signal.SIGINT) is x


def test_close_off_the_main_thread_ends_worker_and_hook_but_leaves_sigint(hook, saved_sigint):
    stop = StopControl(lambda: None)
    assert is_successful(stop.start())
    installed = signal.getsignal(signal.SIGINT)
    errors: list[BaseException] = []

    def close() -> None:
        try:
            stop.close()
        except BaseException as exc:
            errors.append(exc)

    th = threading.Thread(target=close)
    th.start()
    th.join(10)
    assert errors == []
    assert signal.getsignal(signal.SIGINT) is installed
    assert not _worker_alive()
    assert hook.calls == 1


def test_previous_handler_none_is_restored_as_default_int_handler(hook, saved_sigint, monkeypatch):
    real_getsignal = signal.getsignal
    real_signal = signal.signal

    def s(signum, frame) -> None:  # the sentinel that stands for "a handler installed from C"
        pass

    real_signal(signal.SIGINT, s)
    try:
        def getsignal(signum):
            value = real_getsignal(signum)
            return None if value is s else value

        def set_signal(signum, handler):
            previous = real_signal(signum, handler)
            return None if previous is s else previous

        monkeypatch.setattr(signal, "getsignal", getsignal)
        monkeypatch.setattr(signal, "signal", set_signal)
        stop = StopControl(lambda: None)
        assert is_successful(stop.start())
        stop.close()
        monkeypatch.undo()
        assert real_getsignal(signal.SIGINT) is signal.default_int_handler
    finally:
        real_signal(signal.SIGINT, saved_sigint)


def test_start_fails_when_the_hook_cannot_be_installed(monkeypatch, saved_sigint):
    def failing_install(self):
        raise OSError("SetWindowsHookExW failed")

    monkeypatch.setattr(StopControl, "_install_hook", failing_install)
    before = {t.ident for t in threading.enumerate()}
    stop = StopControl(lambda: None)
    result = stop.start()
    assert not is_successful(result)
    assert "SetWindowsHookExW failed" in result.failure()
    assert result.failure().startswith("hook: ")
    assert signal.getsignal(signal.SIGINT) is saved_sigint
    assert {t.ident for t in threading.enumerate()} <= before
    stop.close()  # nothing was installed, so there is no remove() to call; it must not raise


def test_start_off_the_main_thread_fails_and_close_removes_the_hook(hook, saved_sigint):
    stop = StopControl(lambda: None)
    results: list[object] = []
    th = threading.Thread(target=lambda: results.append(stop.start()))
    th.start()
    th.join(10)
    assert len(results) == 1
    result = results[0]
    assert isinstance(result, Failure) and str(result.failure()).startswith("sigint: ")
    assert signal.getsignal(signal.SIGINT) is saved_sigint
    assert not _worker_alive()
    stop.close()
    assert hook.calls == 1


def test_start_without_sigint_off_the_main_thread_succeeds_and_installs_no_handler(hook, saved_sigint):
    stop = StopControl(lambda: None)
    results: list[object] = []
    th = threading.Thread(target=lambda: results.append(stop.start(sigint=False)))
    th.start()
    th.join(10)
    assert results == [Success(None)]
    assert signal.getsignal(signal.SIGINT) is saved_sigint
    stop.close()
    assert not _worker_alive()
    assert hook.calls == 1


def test_trigger_before_start_calls_on_stop_once_started(hook, saved_sigint):
    ran = threading.Event()
    stop = StopControl(ran.set)
    stop.trigger("maple_check")
    assert is_successful(stop.start())
    try:
        assert ran.wait(1.0)
    finally:
        stop.close()


# ---- RT-8c piece 4b: the runtime's lines go through `log` (route tab H71); its default prints them on stderr as before

def _raise_x() -> None:
    raise RuntimeError("x")


@pytest.mark.parametrize("given", [True, False])
def test_run_cleanup_line_goes_to_log_or_stderr(capsys, given):
    lines: list[str] = []
    ran: list[str] = []
    steps = [("a", _raise_x), ("b", lambda: ran.append("b"))]
    if given:
        runtime.run_cleanup(steps, log=lines.append)
    else:
        runtime.run_cleanup(steps)
    assert ran == ["b"]  # the next step still runs
    expected = "cleanup failed: a: RuntimeError: x"
    assert lines == ([expected] if given else [])
    assert capsys.readouterr() == ("", "" if given else expected + "\n")


@pytest.mark.parametrize("given", [True, False])
def test_stop_control_close_lines_go_to_log_or_stderr(monkeypatch, saved_sigint, capsys, given):
    """A worker that does not end within the join and a close step that raises: one line each."""
    def broken_remove() -> None:
        raise RuntimeError("gone")

    monkeypatch.setattr(StopControl, "_install_hook", lambda self: broken_remove)
    monkeypatch.setattr(runtime, "_JOIN_S", 0.01)
    release = threading.Event()

    def on_stop() -> None:
        release.wait(5.0)

    lines: list[str] = []
    stop = StopControl(on_stop, log=lines.append) if given else StopControl(on_stop)
    assert is_successful(stop.start(sigint=False))
    stop.trigger()
    try:
        stop.close()
    finally:
        release.set()
        assert stop._worker is not None
        stop._worker.join(5.0)
    expected = ["stop control: the worker thread did not end (on_stop is still running)",
                "stop control: close hook failed: RuntimeError: gone"]
    assert lines == (expected if given else [])
    assert capsys.readouterr() == ("", "" if given else "".join(line + "\n" for line in expected))


def test_stop_control_passes_its_log_to_the_hook(monkeypatch):
    """The hook's own two lines (`remove()` in `_install_keyboard_hook`) go to the stop control's `log`."""
    seen: list[object] = []

    def install(vk, on_key, *, log):
        seen.append(log)
        return lambda: None

    monkeypatch.setattr(runtime, "_install_keyboard_hook", install)
    lines: list[str] = []
    StopControl(lambda: None, log=lines.append)._install_hook()
    assert seen == [lines.append]


def test_runtime_log_defaults_are_the_old_stderr_print(capsys):
    for target in (runtime.run_cleanup, StopControl, runtime._install_keyboard_hook):
        assert inspect.signature(target).parameters["log"].default is runtime._print_error, target
    runtime._print_error("stop control: x")
    assert capsys.readouterr() == ("", "stop control: x\n")


def test_walk_hands_the_sessions_log_to_the_stop_control():
    lines: list[str] = []
    made = walk._make_stop_control(lambda: None, log=lines.append)
    assert isinstance(made, StopControl) and made._log == lines.append


def _shared(frame=None) -> SimpleNamespace:
    return SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=frame)


def test_wait_first_frame_succeeds_once_a_frame_arrives():
    shared = _shared()

    def later() -> None:
        time.sleep(0.1)
        with shared.minimap_frame_lock:
            shared.minimap_frame = np.zeros((4, 4, 3), np.uint8)

    threading.Thread(target=later, daemon=True).start()
    assert runtime.wait_first_frame(shared, 5.0) == Success(None)


def test_wait_first_frame_times_out():
    t0 = time.monotonic()
    result = runtime.wait_first_frame(_shared(), 0.1)
    assert not is_successful(result)
    assert time.monotonic() - t0 < 2.0


@pytest.mark.skipif(sys.platform != "win32", reason="installs a real WH_KEYBOARD_LL hook; sends no key")
def test_real_hook_installs_and_removes():
    remove = runtime._install_keyboard_hook(0x7B, lambda: None)
    assert any(t.name == "stop-hook" and t.is_alive() for t in threading.enumerate())
    remove()
    assert not any(t.name == "stop-hook" and t.is_alive() for t in threading.enumerate())


# ---- the walk CLI (src/route/walk.py) ---------------------------------------------------------------------------------
# Every test below runs `main` over the simulator's seams (SimWorld, SimLink, SimClock); nothing reaches a board.

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
TERRAIN = REPO / "tests" / "fixtures" / "ff2_terrain.json"
REAL_MAKE_POSITIONS = walk._make_positions
OFF_GRAPH = Success((500, 500))  # far outside the minimap: the planner cannot attach it


class LinkWrap:
    """B10's SimLink plus `connect` and `close`, recording calls into the shared `log`."""

    def __init__(self, inner: SimLink, log: list[str]) -> None:
        self.inner = inner
        self.log = log
        self.connect_result: Result[None, str] = Success(None)
        self.plays = 0
        self.release_calls = 0
        self.close_calls = 0
        self.reject = False      # play() fails with REJECTED (no move) while set
        self.on_release = None   # called at each release_all, before it may raise
        self.on_close = None
        self.release_raises: BaseException | None = None
        self.close_raises: BaseException | None = None

    def connect(self, timeout_s=30.0):
        return self.connect_result

    def play(self, steps):
        self.plays += 1
        if self.reject:
            return Failure(InputError.REJECTED)
        return self.inner.play(steps)

    def release_all(self):
        self.release_calls += 1
        self.log.append("release_all")
        if self.on_release is not None:
            self.on_release()
        if self.release_raises is not None:
            raise self.release_raises
        return self.inner.release_all()

    def close(self) -> None:
        self.close_calls += 1
        self.log.append("link.close")
        if self.on_close is not None:
            self.on_close()
        if self.close_raises is not None:
            raise self.close_raises


class FakeStop:
    """The stop control's surface. `trigger` keeps the first source and time; with `calls_on_stop` it then calls the
    `on_stop` it was built with, as the real worker would."""

    def __init__(self, on_stop, log: list[str], start_result, calls_on_stop: bool, link: LinkWrap) -> None:
        self.on_stop = on_stop
        self.log = log
        self.start_result = start_result
        self.calls_on_stop = calls_on_stop
        self.link = link
        self.trigger_ns: int | None = None
        self.trigger_source: str | None = None
        self.triggers: list[str] = []
        self._real = runtime.StopControl(on_stop)  # never started: it only counts `asked`
        self.plays_at_trigger: int | None = None
        self.close_calls = 0
        self.sigint: bool | None = None  # what start() was called with (choice 16)
        self.log_line: Callable[[str], None] | None = None  # the `log` the session built it with (RT-8c piece 4b)

    @property
    def asked(self) -> int:
        return self._real.asked

    def start(self, sigint: bool = True):
        self.sigint = sigint
        return self.start_result

    def trigger(self, source: str = "hotkey") -> None:
        self.triggers.append(source)
        self._real.trigger(source)
        if self.trigger_source is not None:
            return
        self.trigger_ns = time.perf_counter_ns()
        self.trigger_source = source
        self.plays_at_trigger = self.link.plays
        if self.calls_on_stop:
            self.on_stop()

    def close(self) -> None:
        self.close_calls += 1
        self.log.append("stop.close")


class LostAfter:
    """Delegates to `inner` until `lost` is set (or after `reads` reads), then returns `lost_read` for ever."""

    def __init__(self, inner, lost_read, reads: int | None = None) -> None:
        self.inner = inner
        self.lost_read = lost_read
        self.reads = reads
        self.lost = False

    def read(self):
        if self.lost:
            return self.lost_read() if callable(self.lost_read) else self.lost_read
        if self.reads is not None:
            self.reads -= 1
            if self.reads <= 0:
                self.lost = True
        return self.inner.read()


def _drifting_off_graph():
    """A lost character that is never still: far outside the minimap, a pixel further at every read. (A character read
    still there for 0.5 s ends its leg `off_map`, QB213; this one keeps the leg watchdog, B19-D1, under test: 20 s since
    H153, 60 s before.)"""
    reads = itertools.count(500)
    return lambda: Success((next(reads), 500))


def _alive_names() -> set[str]:
    return {t.name for t in threading.enumerate() if t.is_alive()}


def _alive_idents() -> set[int | None]:
    return {t.ident for t in threading.enumerate() if t.is_alive()}


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.fixture
def sim(monkeypatch, tmp_path):
    """The end-to-end seams of plan B19: FF2 terrain, noise off, start at (113, 60), one SimClock everywhere."""
    rg, rotation, _ropes = session._load_route(FIXTURE, Kanna()).unwrap()
    clock = SimClock()
    params = SimParams()
    world = SimWorld(load_terrain(TERRAIN).unwrap(), rg.reach_h, rg.reach_v, params, NoiseConfig.off(),
                     np.random.default_rng(0), (113.0, 60.0))
    env = SimpleNamespace(log=[], stops=[], out=tmp_path / "run", clock=clock, world=world, rotation=rotation,
                          capture_calls=0, link_calls=0, stop_start=Success(None), stop_calls_on_stop=False,
                          frame=None)
    env.link = LinkWrap(SimLink(world, clock, params), env.log)
    env.positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))

    def start_capture(shared) -> None:
        env.capture_calls += 1
        if env.frame is not None:
            with shared.minimap_frame_lock:
                shared.minimap_frame = env.frame

    def make_link():
        env.link_calls += 1
        return env.link

    def make_stop(on_stop, *, log):
        stop = FakeStop(on_stop, env.log, env.stop_start, env.stop_calls_on_stop, env.link)
        stop.log_line = log
        env.stops.append(stop)
        return stop

    monkeypatch.setattr(walk, "_start_capture", start_capture)
    monkeypatch.setattr(walk, "_wait_first_frame", lambda shared, timeout_s: Success(None))
    monkeypatch.setattr(walk, "_make_positions", lambda shared: env.positions)
    monkeypatch.setattr(walk, "_make_link", make_link)
    monkeypatch.setattr(walk, "_make_clock", lambda: clock)
    monkeypatch.setattr(walk, "_make_stop_control", make_stop)
    monkeypatch.setattr(walk, "_is_elevated", lambda: True)  # the walk CLI never relaunches; unelevated it exits 11
    monkeypatch.setattr(walk, "_countdown_s", 0)
    for module in (input_layer, link_repair):
        monkeypatch.setattr(module, "_clock", clock.now_ns)
        monkeypatch.setattr(module, "_sleep", clock.sleep)

    def main(*extra: str) -> int:
        code = walk.main(["--map", str(FIXTURE), "--supervised", "--out", str(env.out), *extra])
        assert isinstance(code, int)
        return code

    env.main = main
    return env


def _patch_walk_leg(monkeypatch, before) -> None:
    """Wrap the frozen `RouteWalker.walk_leg` so a test can act just before leg (lap, leg) starts."""
    original = RouteWalker.walk_leg

    def walk_leg(self, lap, leg, src, dst):
        before(lap, leg)
        return original(self, lap, leg, src, dst)

    monkeypatch.setattr(RouteWalker, "walk_leg", walk_leg)


def _raise_kaboom(self):
    raise RuntimeError("kaboom")


def test_main_refuses_without_supervised(sim, capsys):
    assert walk.main(["--map", str(FIXTURE), "--out", str(sim.out)]) == 2
    assert "--supervised" in capsys.readouterr().err
    assert sim.capture_calls == 0


def test_connect_failure_exits_4_without_release_all(sim):
    sim.link.connect_result = Failure("no board")
    assert sim.main("--laps", "1") == 4
    assert sim.link.release_calls == 0
    assert sim.link.close_calls == 1
    assert not (sim.out / "stop.json").exists()


def test_end_to_end_over_the_simulator(sim):
    assert sim.main("--laps", "1") == 0
    assert len(_lines(sim.out / "legs.jsonl")) == 1 + len(sim.rotation) == 8
    assert len(_lines(sim.out / "laps.jsonl")) == 1
    session_json = _json(sim.out / "session.json")
    assert session_json["leg_timeout_s"] == 20.0 and session_json["failed_legs_stop"] == 3  # H153
    assert session_json["map"] == str(FIXTURE) and len(session_json["map_sha256"]) == 64
    assert isinstance(session_json["seed"], int)
    assert session_json["count_party"] is True  # the CLI walk has no flag: the default counts party members (H124)
    assert sim.link.release_calls >= 1 and sim.link.close_calls >= 1
    assert _json(sim.out / "stop.json") == {"reason": "max_laps", "trigger_ns": None, "trigger_source": None}
    assert sim.stops[0].close_calls == 1


# (a)-(c) failure exits (PB-B19)

def test_a_run_failure_exits_6(sim, monkeypatch, capsys):
    monkeypatch.setattr(RouteWalker, "run", lambda self: Failure("boom"))
    assert sim.main("--laps", "1") == 6
    assert "walk failed: boom" in capsys.readouterr().err
    assert _json(sim.out / "stop.json") == {"reason": "error", "error": "boom", "trigger_ns": None,
                                            "trigger_source": None}
    assert sim.link.release_calls >= 1 and sim.link.close_calls >= 1


def test_b_run_raising_exits_7(sim, monkeypatch, capsys):
    monkeypatch.setattr(RouteWalker, "run", _raise_kaboom)
    assert sim.main("--laps", "1") == 7
    assert "walk crashed: RuntimeError: kaboom" in capsys.readouterr().err
    stop = _json(sim.out / "stop.json")
    assert stop["reason"] == "error" and stop["error"] == "RuntimeError: kaboom"
    assert sim.link.release_calls >= 1 and sim.link.close_calls >= 1


def test_c_link_down_summary_exits_1(sim, monkeypatch, capsys):
    monkeypatch.setattr(RouteWalker, "run", lambda self: Success(RunSummary(0, 0, "link_down")))
    assert sim.main("--laps", "1") == 1
    err = capsys.readouterr().err
    assert "walk failed" not in err and "walk crashed" not in err
    assert _json(sim.out / "stop.json")["reason"] == "link_down"


# (d) exit 3, (e) exit 5

def test_d_no_first_frame_exits_3(sim, monkeypatch):
    monkeypatch.setattr(walk, "_wait_first_frame", lambda shared, timeout_s: Failure("timeout"))
    assert sim.main("--laps", "1") == 3
    assert sim.link_calls == 0
    assert not (sim.out / "stop.json").exists()


def test_d_character_not_found_exits_3(sim):
    sim.positions = SimpleNamespace(read=lambda: Failure("miss"))
    assert sim.main("--laps", "1") == 3
    assert sim.link_calls == 0
    assert not (sim.out / "stop.json").exists()


def test_e_missing_map_exits_5(sim, tmp_path):
    code = walk.main(["--map", str(tmp_path / "nope.csv"), "--supervised", "--out", str(sim.out)])
    assert code == 5
    assert sim.link_calls == 0
    assert sim.capture_calls == 0


def test_e_character_icon_failure_exits_5(sim, monkeypatch):
    monkeypatch.setattr(walk, "_make_positions", REAL_MAKE_POSITIONS)
    monkeypatch.setattr(CharacterLocator, "from_files", staticmethod(lambda *args: Failure("no icon")))
    assert sim.main("--laps", "1") == 5
    assert sim.link_calls == 0
    assert sim.capture_calls == 0


# (f) the --minutes timer

def test_f_timer_stops_the_run(sim):
    sim.stop_calls_on_stop = True
    t0 = time.monotonic()
    assert sim.main("--minutes", "0.02") == 0
    assert time.monotonic() - t0 < 10.0
    stop = _json(sim.out / "stop.json")
    assert stop["reason"] == "stopped" and stop["trigger_source"] == "timer" and stop["trigger_ns"] is not None


def test_f_timer_is_cancelled_and_joined_when_the_laps_end_first(sim):
    sim.stop_calls_on_stop = True
    before = _alive_idents()
    assert sim.main("--laps", "1", "--minutes", "60") == 0
    assert sim.stops[0].triggers == []
    assert _json(sim.out / "stop.json")["trigger_source"] is None
    assert _alive_idents() <= before


# --laps below 1 (B19-R M3)

@pytest.mark.parametrize("laps", ["0", "-1", "-5"])
def test_laps_below_one_exits_2_before_anything_starts(sim, laps, capsys):
    assert sim.main("--laps", laps) == 2
    assert "--laps must be at least 1" in capsys.readouterr().err
    assert sim.capture_calls == 0 and sim.link_calls == 0 and sim.stops == []
    assert sim.log == []
    assert not sim.out.exists()


def test_one_lap_is_accepted(sim):
    assert sim.main("--laps", "1") == 0


# spec 5.13: the walk no longer starts a viewer, so --view is an unknown option

def test_view_is_rejected_with_exit_2(sim, capsys):
    assert sim.main("--laps", "1", "--view") == 2  # --laps 1: if --view were ever accepted again the walk would end
    assert "unrecognized arguments: --view" in capsys.readouterr().err
    assert sim.capture_calls == 0


# (h) the --minutes range

@pytest.mark.parametrize("minutes", ["0", "-1", "nan", "inf", "1e6"])
def test_h_minutes_out_of_range_exits_2(sim, minutes):
    assert sim.main("--minutes", minutes) == 2
    assert sim.capture_calls == 0


def test_h_half_a_minute_is_accepted(sim):
    assert sim.main("--laps", "1", "--minutes", "0.5") == 0


# (i) --record (B19-record-D1)

def test_i_record_saves_the_shared_frame_once(sim):
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    assert sim.main("--laps", "1", "--record") == 0
    assert len((sim.out / "frames" / "index.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert (sim.out / "frames" / "frame_000000.png").exists()
    assert "record" not in _alive_names()


def test_i_record_with_a_run_failure(sim, monkeypatch):
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    monkeypatch.setattr(RouteWalker, "run", lambda self: Failure("boom"))
    assert sim.main("--laps", "1", "--record") == 6
    assert "record" not in _alive_names()


def test_i_record_never_starts_when_connect_fails(sim):
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    sim.link.connect_result = Failure("x")
    assert sim.main("--laps", "1", "--record") == 4
    assert not (sim.out / "frames").exists()


@pytest.mark.parametrize("extra", [(), ("--record",)])
def test_record_is_accepted_and_every_walk_records(sim, extra):
    sim.frame = np.zeros((4, 4, 3), np.uint8)
    assert sim.main("--laps", "1", *extra) == 0
    assert len((sim.out / "frames" / "index.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert _json(sim.out / "session.json")["record"] is True


def test_the_cli_starts_the_stop_control_with_sigint(sim):
    assert sim.main("--laps", "1") == 0
    assert [stop.sigint for stop in sim.stops] == [True]


def test_the_moved_names_live_in_session():
    assert callable(session._load_route) and isinstance(session._LostLegSink, type)
    assert session.CLASSES == {"kanna": Kanna}
    assert not hasattr(walk, "_load_route")


# (j) cleanup order (PB-amend2-D1, B19-record-D1)

def test_j_cleanup_order(sim):
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    timer_alive: list[bool] = []
    at_close: list[tuple[bool, bool]] = []
    sim.link.on_release = lambda: timer_alive.append("walk-timer" in _alive_names())
    sim.link.on_close = lambda: at_close.append(("record" in _alive_names(), (sim.out / "stop.json").exists()))
    assert sim.main("--laps", "1", "--minutes", "60", "--record") == 0
    assert timer_alive[-1] is False
    assert at_close == [(False, True)]
    assert sim.log[-3:] == ["release_all", "link.close", "stop.close"]


def test_j_cleanup_order_when_run_raises(sim, monkeypatch):
    monkeypatch.setattr(RouteWalker, "run", _raise_kaboom)
    assert sim.main("--laps", "1", "--minutes", "60", "--record") == 7
    assert sim.log[-3:] == ["release_all", "link.close", "stop.close"]


# (k) cleanup raises (PB-amend2c-D1)

def test_k_link_close_raising_keeps_the_exit_code(sim, capsys):
    sim.link.close_raises = RuntimeError("x")
    assert sim.main("--laps", "1") == 0
    assert "cleanup failed: link.close: RuntimeError: x" in capsys.readouterr().err
    assert sim.stops[0].close_calls == 1


def test_k_link_close_raising_after_a_run_failure(sim, monkeypatch, capsys):
    sim.link.close_raises = RuntimeError("x")
    monkeypatch.setattr(RouteWalker, "run", lambda self: Failure("boom"))
    assert sim.main("--laps", "1") == 6
    err = capsys.readouterr().err
    assert "walk failed: boom" in err and "cleanup failed: link.close: RuntimeError: x" in err


def test_k_link_close_raising_after_run_raised(sim, monkeypatch, capsys):
    sim.link.close_raises = RuntimeError("x")
    monkeypatch.setattr(RouteWalker, "run", _raise_kaboom)
    assert sim.main("--laps", "1") == 7
    err = capsys.readouterr().err
    assert "walk crashed: RuntimeError: kaboom" in err and "cleanup failed: link.close: RuntimeError: x" in err


def test_k_release_all_and_close_both_raising(sim, monkeypatch, capsys):
    original = RouteWalker.run

    def run(self):
        try:
            return original(self)
        finally:
            sim.link.release_raises = RuntimeError("r")

    monkeypatch.setattr(RouteWalker, "run", run)
    sim.link.close_raises = RuntimeError("c")
    assert sim.main("--laps", "1") == 0
    failed = [line for line in capsys.readouterr().err.splitlines() if line.startswith("cleanup failed:")]
    assert failed == ["cleanup failed: release_all: RuntimeError: r", "cleanup failed: link.close: RuntimeError: c"]


BELOW_THE_SESSION = [  # RT-8c piece 4b: one line from each component below the session, in the order a run prints them
    "leg log write failed (not reported again this run): disk full",  # the walker's sink failure
    "route view observer failed, not called again this run: RuntimeError: boom",  # the walker's observer guard
    "step log write failed (not reported again this run): bad event",  # the step log's writer
    "step log: bad event",  # the session's own line about it
    "cleanup failed: link.close: RuntimeError: x",  # run_cleanup
    "stop control: close hook failed: RuntimeError: y",  # what the stop control prints, through the log it was given
]


def break_below_the_session(monkeypatch, link) -> None:
    """Make the walker, the step log and run_cleanup each print one line (BELOW_THE_SESSION's first five)."""
    real_run = RouteWalker.run

    def boom() -> None:
        raise RuntimeError("boom")

    def run(self):
        self._log(Failure("disk full"))
        self._emit(boom)  # drops the step log as observer: its only event left is the cleanup's `end`
        return real_run(self)

    monkeypatch.setattr(RouteWalker, "run", run)
    monkeypatch.setattr(step_log_writer, "event_line", lambda event: Failure("bad event"))
    link.close_raises = RuntimeError("x")


def test_k_lines_below_the_session_print_on_stderr_as_before(sim, monkeypatch, capsys):
    """The CLI is unchanged (RT-8c piece 4b): the walker's, the step log's, run_cleanup's and the stop control's lines
    reach stderr through the session's default log, word for word, and none reaches stdout."""
    sim.frame = np.zeros((4, 6, 3), np.uint8)  # minimap.png can be written, so the step log starts
    break_below_the_session(monkeypatch, sim.link)
    assert sim.main("--laps", "1") == 0
    stop = sim.stops[0]
    assert stop.log_line is not None
    stop.log_line("stop control: close hook failed: RuntimeError: y")
    out, err = capsys.readouterr()
    assert err.splitlines() == BELOW_THE_SESSION
    assert not any(line in out for line in BELOW_THE_SESSION)


def test_k_keyboard_interrupt_in_a_step_is_reraised_after_the_last_step(sim):
    sim.link.close_raises = KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        walk.main(["--map", str(FIXTURE), "--supervised", "--out", str(sim.out), "--laps", "1"])
    assert sim.stops[0].close_calls == 1


# (l) the stop control fails to start (PB-amend2c-D2)

def test_l_stop_control_start_failure_exits_9(sim, capsys):
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    sim.stop_start = Failure("hook")
    before = _alive_idents()
    assert sim.main("--laps", "1", "--record", "--minutes", "60") == 9
    assert "stop control failed: hook" in capsys.readouterr().err
    assert sim.link.plays == 0
    assert sim.link.release_calls >= 1 and sim.link.close_calls == 1
    assert sim.stops[0].close_calls == 1
    for name in ("stop.json", "session.json", "frames"):
        assert not (sim.out / name).exists(), name
    assert _alive_idents() <= before
    assert not {"walk-timer", "record"} & _alive_names()


# B19-D1 (ruling, as Hong: A widened): a leg that times out with no move ends the run, exit 10

def _leg(outcome: LegOutcome, moves: int = 0, misses: int = 0, off_graph: int = 0) -> LegRecord:
    entry = MoveEntry(1, (0, 0), "walk", "LEFT", 100.0, 1.0, "ok", (0, 0))
    return LegRecord(1, 0, (0, 0), (1, 1), 0, 1, outcome, (entry,) * moves, misses, off_graph, 0)


@pytest.mark.parametrize(("rec", "expected"), [
    (_leg(LegOutcome.TIMED_OUT, off_graph=3, misses=2), ["off_graph", "stop_now"]),
    (_leg(LegOutcome.TIMED_OUT, misses=5), ["no_position", "stop_now"]),
    (_leg(LegOutcome.TIMED_OUT), ["no_position", "stop_now"]),  # no new frame at all: every read was stale
    (_leg(LegOutcome.TIMED_OUT, moves=2, off_graph=3), []),      # moves were sent: the walker goes on
    (_leg(LegOutcome.REACHED), []),
])
def test_lost_leg_sink_triggers_then_stops_the_walker(rec, expected):
    inner = MemorySink()
    calls: list[str] = []
    sink = session._LostLegSink(inner)
    sink.arm(calls.append, lambda: calls.append("stop_now"))
    assert sink.write_leg(rec) == Success(None)
    assert inner.legs == [rec]
    assert calls == expected


def test_misses_from_the_approach_leg_exit_12_bad_minimap(sim, capsys):
    """H152 (plan BADPIC235 row U2; it replaces B19-D1's `no_position` timeout, then 60 s, 20 s since H153, for a leg
    with only bad pictures): the pre-check read succeeds, then the character's dot is never found. The first leg ends
    `bad_minimap` 10 s after its start with no key, the run exits 12 with `stop.json` reason `bad_minimap` and nothing
    triggers the stop control. The walker's end line is the only line on stderr; `stopped: bad_minimap` follows on
    stdout."""
    sim.frame = np.zeros((4, 6, 3), np.uint8)  # minimap.png can be written, so the step log starts (no other line)
    sim.positions = LostAfter(sim.positions, Failure("miss"), reads=1)  # main's pre-check read succeeds
    assert sim.main("--laps", "1") == 12
    out, err = capsys.readouterr()
    assert len(err.splitlines()) == 1
    assert err.startswith("minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to ")
    assert "(the character's dot could not be found on it for 10.0 s)" in err
    assert out.splitlines()[-1] == "stopped: bad_minimap"
    legs = _lines(sim.out / "legs.jsonl")
    assert [leg["outcome"] for leg in legs] == ["bad_minimap"] and legs[0]["moves"] == [] and legs[0]["misses"] > 0
    assert legs[0]["end_ns"] - legs[0]["start_ns"] == 10 * 10**9
    assert _json(sim.out / "stop.json") == {"reason": "bad_minimap", "trigger_ns": None, "trigger_source": None}
    assert sim.stops[0].triggers == [] and sim.link.plays == 0
    assert _json(sim.out / "session.json")["bad_minimap_stop_s"] == 10.0
    steps = _lines(sim.out / "steps.jsonl")
    assert [ev["outcome"] for ev in steps if ev.get("ev") == "leg_end"] == ["bad_minimap"]
    assert (steps[-1]["ev"], steps[-1]["reason"], steps[-1]["code"]) == ("end", "bad_minimap", 12)


def test_lost_mid_lap_off_graph_exits_10_and_sends_no_move_after_the_trigger(sim, monkeypatch, capsys):
    positions = LostAfter(sim.positions, _drifting_off_graph())
    sim.positions = positions

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 2):
            positions.lost = True

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 10  # the fake stop control never calls on_stop: the sink stops the walker
    stop = sim.stops[0]
    assert stop.triggers == ["off_graph"] and sim.link.plays == stop.plays_at_trigger
    legs = _lines(sim.out / "legs.jsonl")
    assert legs[-2]["outcome"] == "timed_out" and legs[-2]["off_graph"] > 0 and legs[-2]["moves"] == []
    assert legs[-1]["outcome"] == "stopped" and legs[-1]["moves"] == []
    assert _json(sim.out / "stop.json")["reason"] == "off_graph"
    assert "stopped: off_graph (off_graph)" in capsys.readouterr().out


def test_bad_pictures_on_the_last_leg_of_the_last_lap_exit_12(sim, monkeypatch):
    """No new picture from the last leg of the last lap: that leg ends `bad_minimap`, the run exits 12, and the lap is
    not written (as for `off_map`)."""
    positions = LostAfter(sim.positions, Failure(STALE))
    sim.positions = positions
    last = len(sim.rotation) - 1

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, last):
            positions.lost = True

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 12
    legs = _lines(sim.out / "legs.jsonl")
    assert len(legs) == 1 + len(sim.rotation) and legs[-1]["outcome"] == "bad_minimap"
    assert _lines(sim.out / "laps.jsonl") == []
    assert _json(sim.out / "stop.json")["reason"] == "bad_minimap"


def test_lost_off_graph_on_the_last_leg_of_the_last_lap_exits_10(sim, monkeypatch):
    """B19-D1: a lost leg ends the run with exit 10 also when it was the last leg of the last lap. The character drifts
    off the graph from the last leg on (never still, so not `off_map`; good reads, so not `bad_minimap`): that leg
    times out with no move, `_LostLegSink` triggers `off_graph`, `stop.json` reason is `off_graph`. Since H153 the
    walker retries the stop after a timed-out leg, and the sink's stop makes that retry end `stopped` at once, before
    the lap is written: `legs.jsonl` ends with the `stopped` retry and `laps.jsonl` is empty (plan LEG237 2.1
    step 8)."""
    positions = LostAfter(sim.positions, _drifting_off_graph())
    sim.positions = positions
    last = len(sim.rotation) - 1

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, last):
            positions.lost = True

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 10
    legs = _lines(sim.out / "legs.jsonl")
    assert len(legs) == 2 + len(sim.rotation)
    assert legs[-2]["outcome"] == "timed_out" and legs[-2]["moves"] == [] and legs[-2]["off_graph"] > 0
    assert legs[-1]["outcome"] == "stopped" and legs[-1]["moves"] == []
    assert (legs[-1]["lap"], legs[-1]["leg"]) == (legs[-2]["lap"], legs[-2]["leg"]) == (1, last)  # the same stop again
    assert sim.stops[0].triggers == ["off_graph"]
    assert _lines(sim.out / "laps.jsonl") == []
    assert _json(sim.out / "stop.json")["reason"] == "off_graph"


# H153 (LEG237-D1 = A, LEG237-D2 = A): a leg that sent moves and timed out is retried at the same stop; the third failed
# leg in a row ends the run `unreached`, exit 13

def test_three_failed_legs_at_one_stop_exit_13_unreached(sim, monkeypatch, capsys):
    """The board refuses every key from the first leg of lap 1 on: each try sends moves and runs out of its 20 s. The
    walker walks the same stop three times, logs a line after the first two tries and its end line after the third,
    and walks no further leg. Exit 13, `stop.json` reason `unreached` with the stop's number (from 1) and no
    stop-control trigger, then the `stopped: unreached` line every stop.json write prints; the lap is not written."""
    sim.frame = np.zeros((4, 6, 3), np.uint8)  # minimap.png can be written, so the step log starts (no other line)
    walked: list[tuple[int, int]] = []

    def before(lap: int, leg: int) -> None:
        walked.append((lap, leg))
        sim.link.reject = (lap, leg) == (1, 0)

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 13
    assert walked == [(0, 0), (1, 0), (1, 0), (1, 0)]  # no leg after the third try, so no key after it
    legs = _lines(sim.out / "legs.jsonl")
    assert len(legs) == 4
    tries = legs[1:]
    assert all(leg["outcome"] == "timed_out" and len(leg["moves"]) > 0 for leg in tries)
    assert len({(leg["lap"], leg["leg"], tuple(leg["from"]), tuple(leg["to"])) for leg in tries}) == 1
    assert all(leg["end_ns"] - leg["start_ns"] >= 20 * 10**9 for leg in tries)
    assert _lines(sim.out / "laps.jsonl") == []
    assert _json(sim.out / "stop.json") == {"reason": "unreached", "stop": 2, "trigger_ns": None,
                                            "trigger_source": None}
    assert sim.stops[0].triggers == []
    assert sim.link.release_calls >= 1 and sim.link.close_calls == 1
    out, err = capsys.readouterr()
    errors = err.splitlines()
    assert len(errors) == 3
    assert [line.endswith(f"(try {j} of 3); trying the same stop again") for j, line in enumerate(errors[:2], 1)] == [
        True, True]
    assert all(line.startswith("leg to stop 2 at ") and ": not reached in 20 s although " in line
               for line in errors[:2])
    assert errors[2].startswith("the character did not reach stop 2 at ")
    assert " in 3 tries of 20 s each; the run stops here." in errors[2]
    assert out.splitlines()[-1] == "stopped: unreached"
    steps = _lines(sim.out / "steps.jsonl")
    assert (steps[-1]["ev"], steps[-1]["reason"], steps[-1]["code"]) == ("end", "unreached", 13)


def test_a_failed_leg_then_a_reached_retry_ends_the_run_normally(sim, monkeypatch, capsys):
    """The board refuses every key of the first try at lap 1's first stop only: that leg times out with moves, the
    retry reaches the same stop and the run goes on to its laps' end (exit 0, `max_laps`). The lap record counts both
    tries (LEG237-D3 = A) and is not all reached; one per-leg line, no end line."""
    sim.frame = np.zeros((4, 6, 3), np.uint8)
    walked: list[tuple[int, int]] = []

    def before(lap: int, leg: int) -> None:
        walked.append((lap, leg))
        sim.link.reject = walked.count((1, 0)) == 1 and (lap, leg) == (1, 0)

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 0
    legs = _lines(sim.out / "legs.jsonl")
    assert len(legs) == 2 + len(sim.rotation)
    assert legs[1]["outcome"] == "timed_out" and len(legs[1]["moves"]) > 0
    assert legs[2]["outcome"] == "reached" and (legs[2]["lap"], legs[2]["leg"]) == (1, 0)
    assert [leg["outcome"] for leg in legs[3:]] == ["reached"] * (len(sim.rotation) - 1)
    laps = _lines(sim.out / "laps.jsonl")
    assert len(laps) == 1 and laps[0]["legs"] == len(sim.rotation) + 1 and laps[0]["all_reached"] is False
    assert sim.stops[0].triggers == []
    assert _json(sim.out / "stop.json")["reason"] == "max_laps"
    errors = capsys.readouterr().err.splitlines()
    assert len(errors) == 1 and errors[0].endswith("(try 1 of 3); trying the same stop again")


# B19-D2 (ruling, as Hong: A widened): an --out that already holds a run is refused, exit 2

@pytest.mark.parametrize("name", ["session.json", "stop.json", "legs.jsonl", "laps.jsonl", "frames/index.jsonl"])
def test_out_holding_a_walk_file_is_refused(sim, capsys, name):
    path = sim.out / name
    path.parent.mkdir(parents=True)
    path.write_text("old\n", encoding="utf-8")
    listing = sorted(p.relative_to(sim.out).as_posix() for p in sim.out.rglob("*"))
    assert sim.main("--laps", "1", "--record") == 2
    assert f"{path} already exists; choose a new --out" in capsys.readouterr().err
    assert sim.capture_calls == 0
    assert sorted(p.relative_to(sim.out).as_posix() for p in sim.out.rglob("*")) == listing
    assert path.read_text(encoding="utf-8") == "old\n"


def test_out_naming_a_file_is_refused(sim, capsys):
    sim.out.write_text("not a folder\n", encoding="utf-8")
    assert sim.main("--laps", "1") == 2
    assert "is not a folder" in capsys.readouterr().err
    assert sim.capture_calls == 0


def test_lost_leg_with_the_stop_controls_own_stop_also_firing_exits_10(sim, monkeypatch):
    """B19-R M4(b): the stop control's on_stop (walker.stop_now) fires inside trigger, then the sink's own stop_now."""
    sim.stop_calls_on_stop = True
    positions = LostAfter(sim.positions, _drifting_off_graph())
    sim.positions = positions

    def before(lap: int, leg: int) -> None:
        if (lap, leg) == (1, 2):
            positions.lost = True

    _patch_walk_leg(monkeypatch, before)
    assert sim.main("--laps", "1") == 10
    stop = sim.stops[0]
    assert stop.triggers == ["off_graph"] and sim.link.plays == stop.plays_at_trigger
    legs = _lines(sim.out / "legs.jsonl")
    assert legs[-2]["outcome"] == "timed_out" and legs[-2]["moves"] == []
    assert legs[-1]["outcome"] == "stopped" and legs[-1]["moves"] == []
    assert _json(sim.out / "stop.json")["reason"] == "off_graph"
    assert sim.link.release_calls >= 1 and sim.link.close_calls == 1 and stop.close_calls == 1


# Off-graph fix Task 7 (QB213, QB215; OFFG-R6 m3): a character read still, off the map, ends the run with exit 10

def test_a_still_off_map_read_exits_10_with_the_walkers_line_only(sim, capsys):
    """The pre-check read succeeds, then the character is read at (500, 500) for ever: the first leg stands 0.5 s
    (QB213), finds no platform within 6 px and ends `off_map`. Exit 10, `stop.json` reason `off_map`, no key, and the
    walker's one line on stderr is the only console line about it (Hong's QB215, "Console line only"); the session's
    own `stopped: off_map` is the line every stop.json write prints, on stdout. The 20 s watchdog (B19-D1, H153) never
    fires and nothing triggers the stop control."""
    sim.frame = np.zeros((4, 6, 3), np.uint8)  # minimap.png can be written, so the step log starts (no other line)
    sim.positions = LostAfter(sim.positions, OFF_GRAPH, reads=1)  # main's pre-check read succeeds
    assert sim.main("--laps", "1") == 10
    out, err = capsys.readouterr()
    assert err.splitlines() == ["the character is standing at (500, 500), more than 6 px from any platform of the "
                                "map; ending the run"]
    assert "stopped: off_map" in out.splitlines()
    legs = _lines(sim.out / "legs.jsonl")
    assert [leg["outcome"] for leg in legs] == ["off_map"] and legs[0]["moves"] == []
    stop = _json(sim.out / "stop.json")
    assert stop["reason"] == "off_map" and stop["trigger_source"] is None and stop["trigger_ns"] is None
    steps = _lines(sim.out / "steps.jsonl")
    assert [ev["outcome"] for ev in steps if ev.get("ev") == "leg_end"] == ["off_map"]
    assert (steps[-1]["ev"], steps[-1]["reason"], steps[-1]["code"]) == ("end", "off_map", 10)
    assert sim.stops[0].triggers == []
    assert sim.link.plays == 0
    assert sim.link.release_calls >= 1 and sim.link.close_calls == 1 and sim.stops[0].close_calls == 1


# B19-R M2: a seed numpy rejects

def test_negative_seed_exits_2_before_capture(sim, capsys):
    assert sim.main("--laps", "1", "--seed", "-1") == 2
    assert "--seed must be a non-negative integer, got -1" in capsys.readouterr().err
    assert sim.capture_calls == 0 and sim.link_calls == 0
    assert not sim.out.exists()


def test_a_seed_above_64_bits_is_accepted(sim):
    assert sim.main("--laps", "1", "--seed", str(2**70)) == 0
    assert _json(sim.out / "session.json")["seed"] == 2**70


# B19-R M4(a): the leg log cannot be opened after connect

def test_leg_log_open_failure_exits_2_with_keys_released_and_link_closed(sim, monkeypatch, capsys):
    monkeypatch.setattr(session.JsonlLegLog, "open", classmethod(lambda cls, directory: Failure("cannot open")))
    assert sim.main("--laps", "1") == 2
    assert "error: cannot open" in capsys.readouterr().err
    assert sim.link.plays == 0
    assert sim.link.release_calls >= 1 and sim.link.close_calls == 1
    assert sim.stops == []  # the stop control is never built
    assert sim.log[-2:] == ["release_all", "link.close"]
    assert not (sim.out / "stop.json").exists() and not (sim.out / "session.json").exists()


def test_wait_first_frame_ends_early_once_the_capture_gave_up():
    """CAPRST241-D7: with no frame and the capture's tries run out, no frame will come, so the wait ends at its next poll
    with `runtime.CAPTURE_GAVE_UP_TEXT`, not after its 30 s; also when the give-up lands during the wait. A frame that is
    there still passes (the session refuses then, test_session's `test_start_is_refused_when_the_capture_gave_up`)."""
    assert runtime.CAPTURE_GAVE_UP_TEXT == ("Helix's screen capture has stopped and could not be started again; "
                                            "close Helix and start it again")
    shared = _shared()
    shared.capture_gave_up = True
    t0 = time.monotonic()
    assert runtime.wait_first_frame(shared, 30.0) == Failure(runtime.CAPTURE_GAVE_UP_TEXT)
    later = _shared()
    later.capture_gave_up = False

    def give_up() -> None:
        time.sleep(0.1)
        with later.minimap_frame_lock:
            later.capture_gave_up = True

    threading.Thread(target=give_up, daemon=True).start()
    assert runtime.wait_first_frame(later, 30.0) == Failure(runtime.CAPTURE_GAVE_UP_TEXT)
    assert time.monotonic() - t0 < 5.0
    shared.minimap_frame = np.zeros((4, 4, 3), np.uint8)
    assert runtime.wait_first_frame(shared, 30.0) == Success(None)


def test_the_exit_list_names_the_screen_capture():
    """H156: exit 3 also covers a capture that gave up (CAPRST241-D7) and exit 12 a 10 s stop with the capture down,
    `stop.json` reason `capture_broken` (CAPRST241-D1 = A, no new code)."""
    doc = " ".join((walk.__doc__ or "").split())
    assert "3 no first frame or no character found, or Helix's screen capture had stopped and could not be started" in doc
    assert "(H152); `stop.json` reason `capture_broken` when Helix's screen capture had stopped working" in doc
