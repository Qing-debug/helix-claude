"""Feature D plan Task 6: `RunSession` starts the watcher beside the recorder, shows and records what it reports.

Every run uses test_session.py's `env` (the simulator's seams, shared as test_gui_startup's `make_gui` is: there is no
conftest.py under tests/). A fake `make_watcher` records how it was built and lets a test call `on_event` and
`on_error`, from another thread where the watcher thread would."""

import json
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta, timezone

import pytest
import test_session
from returns.result import Success
from test_walk_cli import FIXTURE, _alive_names, _json

from src.route import runtime, session, walk
from src.route.session import PLAYERS_FILE, RunEvent
from src.route.walker import RouteWalker, RunSummary
from src.watch.dots import Dot
from src.watch.presence import PresenceEvent
from src.watch.watcher import Watcher

env = test_session.env  # the fixture, shared
_no_real_blelink = test_session._no_real_blelink  # autouse here too: no test may build a real BleLink

WALL = datetime(2026, 11, 17, 12, 34, 56, tzinfo=UTC)
HHMMSS = WALL.astimezone().strftime("%H:%M:%S")  # local time, as the Saved runs list shows it
STRANGER = Dot("stranger", 40.0, 30.0, 7, 8, 40)
JOINED = PresenceEvent("joined", 123, (STRANGER,))
LEFT = PresenceEvent("left", 456, ())
JOINED_LINE = f"Another player is on this map: 1 stranger, seen for 2 s ({HHMMSS})."
JOINED_TEXT = f"Another player is on this map (since {HHMMSS})."
LEFT_LINE = f"The other player has left the map ({HHMMSS})."
STOP_LINE = "Helix ends the walk when another player is on this map, and lets go of the keys."


class FakeWatcher:
    """What `make_watcher` returns: `start` runs the test's `on_start(self)` first; it and `close` are counted."""

    def __init__(self, shared: object, on_event: Callable[[PresenceEvent], None],
                 on_error: Callable[[str, bool], None], count_party: bool,
                 on_start: Callable[["FakeWatcher"], None] | None, start_raises: Exception | None) -> None:
        self.shared = shared
        self.on_event = on_event
        self.on_error = on_error
        self.count_party = count_party
        self.on_start = on_start
        self.start_raises = start_raises
        self.starts = 0
        self.closes = 0

    def start(self) -> None:
        self.starts += 1
        if self.on_start is not None:
            self.on_start(self)
        if self.start_raises is not None:
            raise self.start_raises

    def close(self) -> None:
        self.closes += 1


class Factory:
    """A fake `make_watcher`: builds one `FakeWatcher` per call and keeps it; `raises` makes the call itself raise."""

    def __init__(self, on_start: Callable[[FakeWatcher], None] | None = None, *, start_raises: Exception | None = None,
                 raises: Exception | None = None) -> None:
        self.on_start = on_start
        self.start_raises = start_raises
        self.raises = raises
        self.built: list[FakeWatcher] = []

    def __call__(self, shared: object, *, on_event: Callable[[PresenceEvent], None],
                 on_error: Callable[[str, bool], None], count_party: bool) -> FakeWatcher:
        if self.raises is not None:
            raise self.raises
        watcher = FakeWatcher(shared, on_event, on_error, count_party, self.on_start, self.start_raises)
        self.built.append(watcher)
        return watcher


def _on_thread(call: Callable[[], None]) -> None:
    """Run `call` on a thread named as the watcher's, as the real watcher calls back, and wait for it."""
    thread = threading.Thread(target=call, name="watch")
    thread.start()
    thread.join()


def _cleanup_names(monkeypatch) -> list[str]:
    """The names of the cleanup steps `run()` hands `runtime.run_cleanup`, in order (the steps still run)."""
    names: list[str] = []
    real = runtime.run_cleanup

    def spy(steps, *, log):
        names.extend(name for name, _ in steps)
        return real(steps, log=log)

    monkeypatch.setattr(runtime, "run_cleanup", spy)
    return names


def _warnings(events: list[RunEvent]) -> list[str]:
    return [event.text for event in events if event.kind == "warning"]


def _players(events: list[RunEvent]) -> list[str]:
    return [event.text for event in events if event.kind == "players"]


def _players_lines(out) -> list[dict]:
    return [json.loads(line) for line in (out / PLAYERS_FILE).read_text(encoding="utf-8").splitlines()]


def _assert_walk_as_without(env, code: int) -> None:
    """The run ended as one without a watcher does (test_session.py `test_events_in_order`)."""
    assert code == 0
    assert env.walks == 1
    assert test_session._ended(env.events).text == "max_laps/"
    assert _json(env.out / "stop.json") == {"reason": "max_laps", "trigger_ns": None, "trigger_source": None}


def _assert_ended_by_other_player(env, code: int) -> None:
    """The run ended because of a "joined" (H164): its own reason, trigger source and exit code, and no thread left."""
    assert code == 15
    assert env.walks == 1
    ended = test_session._ended(env.events)
    assert (ended.code, ended.text) == (15, "other_player/other_player")
    stop_json = _json(env.out / "stop.json")
    assert isinstance(stop_json["trigger_ns"], int)
    assert stop_json == {"reason": "other_player", "trigger_ns": stop_json["trigger_ns"],
                         "trigger_source": "other_player"}
    assert test_session._no_run_thread_left()


def _wrap_walk(monkeypatch, before: Callable[[], None] | None = None, after: Callable[[], None] | None = None,
               reason: str | None = None) -> None:
    """Call `before` once the walker is handed over, before its first move, and `after` when the real walk has ended,
    before the session reads how; with `reason` the walk's summary then carries that reason, as if the walker's own
    rule had ended it. The real `run` always runs, so the walker's stop guard ends as in a real run."""
    counting_run = RouteWalker.run  # the env's counting wrapper

    def run(self):
        if before is not None:
            before()
        result = counting_run(self)
        if after is not None:
            after()
        return result if reason is None else Success(RunSummary(0, 4, reason))

    monkeypatch.setattr(RouteWalker, "run", run)


class RealStop(runtime.StopControl):
    """The real stop control with its worker thread, without the F12 hook and the SIGINT handler."""

    def _install_hook(self) -> Callable[[], None]:
        return lambda: None

    def start(self, sigint: bool = True):
        return super().start(sigint=False)


@pytest.fixture
def wall(monkeypatch):
    monkeypatch.setattr(session, "_wall_now", lambda: WALL)


# ---- start and cleanup ------------------------------------------------------------------------------------------------

def test_watcher_starts_at_running_and_closes_after_record(env, monkeypatch):
    seen: dict[str, object] = {}

    def on_start(watcher: FakeWatcher) -> None:
        seen["record alive"] = "record" in _alive_names()
        seen["kinds"] = test_session._kinds(env.events)

    names = _cleanup_names(monkeypatch)
    env.make_watcher = factory = Factory(on_start)
    _assert_walk_as_without(env, env.run())
    [watcher] = factory.built
    assert watcher.shared is env.shared
    assert watcher.starts == 1 and watcher.closes == 1
    assert seen["record alive"] is True  # started after the recorder thread
    assert "running" not in seen["kinds"]  # and before the `running` event
    assert names[names.index("record") + 1] == "watch"
    assert test_session._kinds(env.events)[-2:] == ["running", "ended"]


@pytest.mark.parametrize("count_party", [True, False])
def test_the_party_setting_reaches_the_watcher_and_session_json(env, count_party):
    """PD194-D1, H124: `RunSettings.count_party` is the watcher's `count_party` keyword and a `session.json` key."""
    env.count_party = count_party
    env.make_watcher = factory = Factory()
    _assert_walk_as_without(env, env.run())
    [watcher] = factory.built
    assert watcher.count_party is count_party
    assert _json(env.out / "session.json")["count_party"] is count_party


def test_the_default_setting_counts_party_members(env):
    """A `RunSettings` built without the field counts them (H124), and its session.json says so."""
    assert session.RunSettings(map_csv=env.map_csv, character="kanna", laps=1, minutes=None, countdown_s=0.0, seed=1,
                               out=env.out).count_party is True
    env.make_watcher = factory = Factory()
    _assert_walk_as_without(env, env.run())
    assert factory.built[0].count_party is True and _json(env.out / "session.json")["count_party"] is True


def test_no_watcher_without_make_watcher(env, monkeypatch):
    env.lines = []
    names = _cleanup_names(monkeypatch)
    _assert_walk_as_without(env, env.run())
    assert "watch" not in names
    assert not [text for text, _ in env.lines if "watching" in text.lower() or "player" in text.lower()]
    assert _warnings(env.events) == [] and _players(env.events) == []
    assert not (env.out / PLAYERS_FILE).exists()


@pytest.mark.parametrize("count_party", [True, False])
def test_the_real_watcher_runs_and_ends_with_the_run(env, count_party):
    """`Watcher` matches `MakeWatcher` (walk.py passes the class; it takes `count_party`); the env's one frame has no dot."""
    env.count_party = count_party
    env.make_watcher = Watcher
    _assert_walk_as_without(env, env.run())
    assert _warnings(env.events) == [] and _players(env.events) == []
    assert "watch" not in _alive_names()


# ---- what a report shows and records ----------------------------------------------------------------------------------

def test_joined_logs_a_line_posts_players_and_writes_the_file(env, wall):
    env.lines = []
    env.make_watcher = Factory(lambda w: _on_thread(lambda: w.on_event(JOINED)))
    _assert_ended_by_other_player(env, env.run())
    assert env.lines.count((JOINED_LINE, False)) == 1
    assert _players(env.events) == [JOINED_TEXT]
    assert _players_lines(env.out) == [{"event": "joined", "t_ns": 123, "wall_utc": WALL.isoformat(),
                                        "dots": [{"class": "stranger", "x": 40.0, "y": 30.0}]}]


def test_the_clock_in_the_lines_is_local_time_whatever_zone_the_wall_clock_has(env, monkeypatch):
    """PD199-R6 m1: the wall clock is in a zone that is not the PC's own (one hour east of it), so a line that printed
    the wall's own hour, as UTC (`now.strftime`) does, fails on any PC, one at UTC+0 included."""
    elsewhere = timezone(WALL.astimezone().utcoffset() + timedelta(hours=1))
    shifted = WALL.astimezone(elsewhere)
    assert shifted.strftime("%H:%M:%S") != HHMMSS  # the premise: the wall's own hour is not the local one
    monkeypatch.setattr(session, "_wall_now", lambda: shifted)
    env.lines = []

    def both(w: FakeWatcher) -> None:
        _on_thread(lambda: w.on_event(JOINED))
        _on_thread(lambda: w.on_event(LEFT))

    env.make_watcher = Factory(both)
    _assert_ended_by_other_player(env, env.run())
    assert env.lines.count((JOINED_LINE, False)) == 1 and env.lines.count((LEFT_LINE, False)) == 1
    assert _players(env.events) == [JOINED_TEXT, ""]


def test_joined_counts_each_class():
    party = Dot("party", 9.0, 9.0, 9, 9, 60)
    assert session._joined_line((STRANGER, party, STRANGER), "01:02:03") == (
        "Another player is on this map: 1 party, 2 stranger, seen for 2 s (01:02:03).")


def test_left_logs_a_line_and_posts_an_empty_players_event(env, wall):
    env.lines = []

    def both(w: FakeWatcher) -> None:
        _on_thread(lambda: w.on_event(JOINED))
        _on_thread(lambda: w.on_event(LEFT))

    env.make_watcher = Factory(both)
    _assert_ended_by_other_player(env, env.run())
    assert env.lines.count((LEFT_LINE, False)) == 1
    assert _players(env.events) == [JOINED_TEXT, ""]
    assert _players_lines(env.out)[1] == {"event": "left", "t_ns": 456, "wall_utc": WALL.isoformat(), "dots": []}


# ---- a "joined" ends the walk (H164) ------------------------------------------------------------------------------------

def test_joined_ends_the_walk_with_other_player_exit_15(env, monkeypatch, wall):
    """"joined" arrives on the watcher's thread while the walker runs: the walker is stopped, as F12 stops it."""
    env.lines = []
    factory = env.make_watcher = Factory()
    summaries: list[RunSummary] = []
    counting_run = RouteWalker.run

    def run(self):
        _on_thread(lambda: factory.built[0].on_event(JOINED))
        result = counting_run(self)
        summaries.append(result.unwrap())
        return result

    monkeypatch.setattr(RouteWalker, "run", run)
    _assert_ended_by_other_player(env, env.run())
    assert [summary.reason for summary in summaries] == ["stopped"]
    assert env.stops[0].triggers == ["other_player"]
    assert _players(env.events) == [JOINED_TEXT]
    assert [line["event"] for line in _players_lines(env.out)] == ["joined"]
    at = env.lines.index((JOINED_LINE, False))
    assert env.lines[at + 1] == (STOP_LINE, False)
    assert env.lines.count((STOP_LINE, False)) == 1
    assert env.lines[-1] == ("stopped: other_player (other_player)", False)


def test_the_stop_is_asked_before_anything_is_reported(env, monkeypatch, wall):
    """A report that fails cannot keep the walk going."""
    class Breaking(list):
        def append(self, item) -> None:  # the env's log appends (text, error)
            if item[0] == JOINED_LINE:
                raise RuntimeError("log broke")
            super().append(item)

    env.lines = Breaking()
    factory = env.make_watcher = Factory()

    def deliver() -> None:  # stands in for `Watcher._deliver` (src/watch/watcher.py), which FakeWatcher lacks
        watcher = factory.built[0]
        try:
            watcher.on_event(JOINED)
        except Exception as exc:
            watcher.on_error(f"{type(exc).__name__}: {exc}", False)

    _wrap_walk(monkeypatch, before=lambda: _on_thread(deliver))
    _assert_ended_by_other_player(env, env.run())
    line = "Could not report another player: RuntimeError: log broke. The walk stops all the same."
    assert env.lines.count((line, True)) == 1
    assert _warnings(env.events) == [line]


@pytest.mark.parametrize("first", ["hotkey", "joined"])
def test_the_first_stop_keeps_its_source(env, monkeypatch, first):
    """F12 and "joined" one after the other: the one that came first is the run's end, whole (reason, source, code)."""
    factory = env.make_watcher = Factory()

    def both() -> None:
        if first == "hotkey":
            env.stops[0].trigger("hotkey")
        _on_thread(lambda: factory.built[0].on_event(JOINED))
        if first == "joined":
            env.session.stop("button")

    _wrap_walk(monkeypatch, before=both)
    code = env.run()
    if first == "joined":
        assert env.stops[0].triggers == ["other_player", "button"]
        _assert_ended_by_other_player(env, code)
    else:
        assert env.stops[0].triggers == ["hotkey", "other_player"]
        assert code == 0 and test_session._ended(env.events).text == "stopped/hotkey"
        stop_json = _json(env.out / "stop.json")
        assert (stop_json["reason"], stop_json["trigger_source"]) == ("stopped", "hotkey")


def test_f12_and_joined_at_the_same_moment_give_one_whole_end(env, monkeypatch):
    """Two threads ask the real stop control at once: either may win, but reason, source and code are one stop's."""
    factory = env.make_watcher = Factory()
    controls: list[RealStop] = []

    def make_stop(on_stop, *, log):
        controls.append(RealStop(on_stop, log=log))
        return controls[-1]

    def both() -> None:
        barrier = threading.Barrier(2)

        def ask(call: Callable[[], None]) -> None:
            barrier.wait(5)
            call()

        asks = [threading.Thread(target=ask, args=(call,)) for call in (
            lambda: controls[0].trigger("hotkey"), lambda: factory.built[0].on_event(JOINED))]
        for thread in asks:
            thread.start()
        for thread in asks:
            thread.join()
        assert stopped.wait(5)  # `stop_now` has run, so the walk stops at its first check

    stopped = _watch_stop_now(monkeypatch, [])
    _wrap_walk(monkeypatch, before=both)
    run_session = env.build()
    run_session._make_stop = make_stop
    code = run_session.run()
    stop_json = _json(env.out / "stop.json")
    end = (code, stop_json["reason"], stop_json["trigger_source"])
    assert end in {(0, "stopped", "hotkey"), (15, "other_player", "other_player")}
    assert test_session._ended(env.events).text == f"{end[1]}/{end[2]}"
    assert env.link.plays == 0
    assert test_session._no_run_thread_left()


@pytest.mark.parametrize(("reason", "code"), [("link_down", 1), ("off_map", 10), ("bad_minimap", 12), ("max_laps", 0)])
def test_the_walkers_own_end_wins_over_other_player(env, monkeypatch, reason, code):
    """A "joined" that lands after the walker's last stop check, in the moment its own rule ends the run: the walker's
    end stays; `stop.json` still says who asked for a stop."""
    factory = env.make_watcher = Factory()
    _wrap_walk(monkeypatch, after=lambda: _on_thread(lambda: factory.built[0].on_event(JOINED)), reason=reason)
    assert env.run() == code
    stop_json = _json(env.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == (reason, "other_player")
    assert test_session._ended(env.events).text == f"{reason}/other_player"


@pytest.mark.parametrize(("reason", "code", "stop_reason"), [("bad_minimap", 12, "bad_minimap"),
                                                             ("unreached", 0, "stopped")])
def test_f12_before_joined_at_the_walkers_own_end(env, monkeypatch, reason, code, stop_reason):
    """F12, then "joined", both in the moment the walker's own rule ends the run: the end is as with F12 alone."""
    factory = env.make_watcher = Factory()

    def both() -> None:
        env.stops[0].trigger("hotkey")
        _on_thread(lambda: factory.built[0].on_event(JOINED))

    _wrap_walk(monkeypatch, after=both, reason=reason)
    assert env.run() == code
    assert test_session._ended(env.events).text == f"{stop_reason}/hotkey"


def test_other_player_wins_over_unreached(env, monkeypatch):
    """As a user's stop does (test_session.py `test_a_users_stop_wins_over_unreached`)."""
    factory = env.make_watcher = Factory()
    _wrap_walk(monkeypatch, after=lambda: _on_thread(lambda: factory.built[0].on_event(JOINED)), reason="unreached")
    _assert_ended_by_other_player(env, env.run())


def test_a_joined_while_the_end_is_worked_out_does_not_mix_two_ends(env, monkeypatch):
    """The stop's source is read once: a "joined" right after that read leaves the walker's `unreached` end whole. Read
    a second time, it would turn the run into `stopped`, exit 0, as if the user had stopped it."""
    factory = env.make_watcher = Factory()

    class LateJoin(test_session.HookStop):
        armed = False
        _source: str | None = None

        @property
        def trigger_source(self) -> str | None:
            source = self._source
            if self.armed:
                self.armed = False
                _on_thread(lambda: factory.built[0].on_event(JOINED))
            return source

        @trigger_source.setter
        def trigger_source(self, source: str | None) -> None:
            self._source = source

    monkeypatch.setattr(test_session, "HookStop", LateJoin)

    def arm() -> None:
        env.stops[0].armed = True

    _wrap_walk(monkeypatch, after=arm, reason="unreached")
    assert env.run() == 13
    assert env.stops[0].triggers == ["other_player"]  # it did land
    assert _json(env.out / "stop.json")["reason"] == "unreached"


@pytest.mark.parametrize("when", ["the watcher starts", "running is posted", "the walk begins"])
def test_joined_before_the_first_key_sends_no_key(env, monkeypatch, when):
    factory = env.make_watcher = Factory()

    def joined() -> None:
        _on_thread(lambda: factory.built[0].on_event(JOINED))

    def on_event(event: RunEvent) -> None:
        env.events.append(event)
        if event.kind == "running" and when == "running is posted":
            joined()

    env.on_event = on_event
    if when == "the watcher starts":
        factory.on_start = lambda watcher: _on_thread(lambda: watcher.on_event(JOINED))
    if when == "the walk begins":
        _wrap_walk(monkeypatch, before=joined)
    _assert_ended_by_other_player(env, env.run())
    assert env.link.plays == 0


def test_no_key_is_sent_after_the_stop(env):
    """"joined" lands after the third move: the keys are let go during the call itself and no move follows."""
    factory = env.make_watcher = Factory()
    real_play = env.link.play
    releases: list[int] = []

    def play(steps):
        played = real_play(steps)
        if env.link.plays == 3:
            releases.append(env.link.release_calls)
            _on_thread(lambda: factory.built[0].on_event(JOINED))
            releases.append(env.link.release_calls)
        return played

    env.link.play = play
    _assert_ended_by_other_player(env, env.run())
    assert env.stops[0].plays_at_trigger == 3  # the stop came after real moves
    assert env.link.plays == 3
    assert releases[1] > releases[0]  # `stop_now`'s own release, not the cleanup's


def _watch_stop_now(monkeypatch, names: list[str]) -> threading.Event:
    """Record the name of each thread that calls the walker's `stop_now`; the event is set once a call has ended."""
    stopped = threading.Event()
    real_stop_now = RouteWalker.stop_now

    def stop_now(self) -> None:
        names.append(threading.current_thread().name)
        real_stop_now(self)
        stopped.set()

    monkeypatch.setattr(RouteWalker, "stop_now", stop_now)
    return stopped


def test_the_real_stop_control_stops_the_walker_off_the_watch_thread(env, monkeypatch):
    """The watcher's thread only asks; `stop_now`, which talks to the link, runs on the stop control's worker."""
    factory = env.make_watcher = Factory()
    names: list[str] = []
    stopped = _watch_stop_now(monkeypatch, names)

    def joined() -> None:
        _on_thread(lambda: factory.built[0].on_event(JOINED))
        assert stopped.wait(5)

    _wrap_walk(monkeypatch, before=joined)
    run_session = env.build()
    run_session._make_stop = RealStop
    _assert_ended_by_other_player(env, run_session.run())
    assert names == ["stop-control"]
    assert env.link.plays == 0


# ---- failures ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("where", ["make_watcher", "start"])
def test_a_watcher_that_raises_on_start_does_not_stop_the_walk(env, monkeypatch, where):
    env.lines = []
    names = _cleanup_names(monkeypatch)
    boom = RuntimeError("no watcher")
    factory = env.make_watcher = Factory(raises=boom) if where == "make_watcher" else Factory(start_raises=boom)
    _assert_walk_as_without(env, env.run())
    line = ("Not watching for other players: RuntimeError: no watcher. The walk goes on, but it will not stop if "
            "another player comes.")
    assert env.lines.count((line, True)) == 1
    assert _warnings(env.events) == [line]
    kinds = test_session._kinds(env.events)
    assert kinds.index("warning") < kinds.index("running")
    assert not [text for text, _ in env.lines if text.startswith("cleanup failed")]
    if where == "make_watcher":  # no watcher object: no cleanup step for it
        assert factory.built == [] and "watch" not in names
    else:  # built, so closed although its start raised
        assert factory.built[0].closes == 1 and names[names.index("record") + 1] == "watch"


def test_watcher_error_logs_one_line_and_posts_a_warning(env):
    env.lines = []
    env.make_watcher = Factory(lambda w: _on_thread(lambda: w.on_error("x", True)))
    _assert_walk_as_without(env, env.run())
    line = "Not watching for other players: x. The walk goes on, but it will not stop if another player comes."
    assert [entry for entry in env.lines if "x." in entry[0]] == [(line, True)]
    assert _warnings(env.events) == [line]


def test_a_report_failure_does_not_say_not_watching(env):
    env.lines = []
    env.make_watcher = Factory(lambda w: _on_thread(lambda: w.on_error("x", False)))
    _assert_walk_as_without(env, env.run())
    line = "Could not report another player: x. The walk stops all the same."
    assert [entry for entry in env.lines if "x." in entry[0]] == [(line, True)]
    assert _warnings(env.events) == [line]
    assert not [text for text, _ in env.lines if "Not watching" in text]
    assert not [event for event in env.events if "Not watching" in event.text]


@pytest.mark.parametrize("which", ["log", "on_event"])
def test_the_watch_error_sink_never_raises(env, which):
    """PD199-R5: an `on_error` that raises would leave the watcher's thread dead with its end unset."""
    raised: list[BaseException] = []

    class Breaking(list):
        def append(self, item) -> None:  # the env's log appends (text, error)
            if "Not watching" in item[0]:
                raise RuntimeError("log broke")
            super().append(item)

    def on_event(event: RunEvent) -> None:
        if event.kind == "warning":
            raise RuntimeError("queue broke")
        env.events.append(event)

    if which == "log":
        env.lines = Breaking()
    else:
        env.lines = []
        env.on_event = on_event

    def report(w: FakeWatcher) -> None:
        try:
            w.on_error("x", True)
        except BaseException as exc:
            raised.append(exc)

    env.make_watcher = Factory(lambda w: _on_thread(lambda: report(w)))
    _assert_walk_as_without(env, env.run())
    assert raised == []
    line = "Not watching for other players: x. The walk goes on, but it will not stop if another player comes."
    if which == "log":  # the warning still reaches the Route tab
        assert _warnings(env.events) == [line]
    else:  # the line is still logged
        assert (line, True) in env.lines


def test_a_players_file_write_error_is_one_line(env, monkeypatch, wall):
    env.lines = []
    opened: list[str] = []

    def broken_open(path, *args, **kwargs):
        opened.append(str(path))
        raise PermissionError("denied")

    monkeypatch.setattr(session, "open", broken_open, raising=False)

    def both(w: FakeWatcher) -> None:
        _on_thread(lambda: w.on_event(JOINED))
        _on_thread(lambda: w.on_event(LEFT))

    env.make_watcher = Factory(both)
    _assert_ended_by_other_player(env, env.run())
    errors = [text for text, error in env.lines if error and PLAYERS_FILE in text]
    assert errors == [f"cannot write {PLAYERS_FILE}: PermissionError: denied; other players are not recorded in the "
                      "run folder from here on"]
    assert len(opened) == 1  # no further writes
    assert _warnings(env.events) == []
    assert _players(env.events) == [JOINED_TEXT, ""]  # both still shown and logged
    assert (JOINED_LINE, False) in env.lines and (LEFT_LINE, False) in env.lines


# ---- the walk CLI -----------------------------------------------------------------------------------------------------

def test_walk_cli_passes_the_watcher(monkeypatch, tmp_path):
    passed: dict[str, object] = {}

    class Spy:
        def __init__(self, settings, shared, **kwargs) -> None:
            passed.update(kwargs)

        def run(self) -> int:
            return 0

    monkeypatch.setattr(walk, "_is_elevated", lambda: True)
    monkeypatch.setattr(session, "RunSession", Spy)
    assert walk.main(["--map", str(FIXTURE), "--supervised", "--out", str(tmp_path / "run")]) == 0
    assert passed["make_watcher"] is Watcher
