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
from test_walk_cli import FIXTURE, _alive_names, _json

from src.route import runtime, session, walk
from src.route.session import PLAYERS_FILE, RunEvent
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
    _assert_walk_as_without(env, env.run())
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
    _assert_walk_as_without(env, env.run())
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
    _assert_walk_as_without(env, env.run())
    assert env.lines.count((LEFT_LINE, False)) == 1
    assert _players(env.events) == [JOINED_TEXT, ""]
    assert _players_lines(env.out)[1] == {"event": "left", "t_ns": 456, "wall_utc": WALL.isoformat(), "dots": []}


def test_a_detection_does_not_change_the_exit_code_or_stop_json(env, monkeypatch, wall):
    """"joined" and "left" arrive on another thread while the walker runs; the run ends as one without them."""
    factory = env.make_watcher = Factory()
    counting_run = test_session.RouteWalker.run  # the env's counting wrapper

    def run_with_reports(self):
        _on_thread(lambda: factory.built[0].on_event(JOINED))
        result = counting_run(self)
        _on_thread(lambda: factory.built[0].on_event(LEFT))
        return result

    monkeypatch.setattr(test_session.RouteWalker, "run", run_with_reports)
    _assert_walk_as_without(env, env.run())
    assert _players(env.events) == [JOINED_TEXT, ""]
    assert [line["event"] for line in _players_lines(env.out)] == ["joined", "left"]


# ---- failures ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("where", ["make_watcher", "start"])
def test_a_watcher_that_raises_on_start_does_not_stop_the_walk(env, monkeypatch, where):
    env.lines = []
    names = _cleanup_names(monkeypatch)
    boom = RuntimeError("no watcher")
    factory = env.make_watcher = Factory(raises=boom) if where == "make_watcher" else Factory(start_raises=boom)
    _assert_walk_as_without(env, env.run())
    line = "Not watching for other players: RuntimeError: no watcher. The walk goes on."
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
    line = "Not watching for other players: x. The walk goes on."
    assert [entry for entry in env.lines if "x." in entry[0]] == [(line, True)]
    assert _warnings(env.events) == [line]


def test_a_report_failure_does_not_say_not_watching(env):
    env.lines = []
    env.make_watcher = Factory(lambda w: _on_thread(lambda: w.on_error("x", False)))
    _assert_walk_as_without(env, env.run())
    line = "Could not report another player: x. Watching and the walk go on."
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
    line = "Not watching for other players: x. The walk goes on."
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
    _assert_walk_as_without(env, env.run())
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
