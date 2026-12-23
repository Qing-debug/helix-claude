"""What ends a farm run (`src/farm/safety.py`, DES-B6a unit 2). A fake clock, a list as the log, and no waiting; only
`test_every_pair_of_alarms_has_one_end` runs threads and the real stop control (without its keyboard hook)."""

import itertools
import random
import threading
from collections.abc import Callable
from pathlib import Path

import pytest
from returns.result import Result, Success

from src.farm.farm_log import FarmLog
from src.farm.records import FarmRecord, SafetyRecord
from src.farm.run_end import FinalLook
from src.farm.safety import SafetyMonitor, StopCause, WatchName, restart_rule
from src.route.runtime import StopControl
from src.route.session import StopReport

S = 1_000_000_000
WATCHES: tuple[WatchName, ...] = ("hud-watch", "watch", "human-input")
WAIT_S = 5.0  # the most a test waits for a thread


class Log(FarmLog):
    def __init__(self) -> None:
        self.records: list[SafetyRecord] = []

    def write(self, record: FarmRecord) -> Result[None, str]:
        assert isinstance(record, SafetyRecord)
        self.records.append(record)
        return Success(None)

    def lines(self) -> list[tuple[str, bool]]:
        return [(r.cause, r.first) for r in self.records]


class Rig:
    """A monitor with its clock, log and the reasons `stop` was called with. The clock starts at 100 s."""

    def __init__(self, state_dir: Path, *, log: Log | None = None, stop: Callable[[str], None] | None = None) -> None:
        self.now = 100 * S
        self.log = log if log is not None else Log()
        self.stops: list[str] = []
        self.stop_file = state_dir / "stop_now"
        self.monitor = SafetyMonitor(self.log, state_dir)
        self.monitor.use_clock(lambda: self.now)
        self.monitor.bind(stop if stop is not None else self.stops.append)

    def beat_all(self) -> None:
        for watch in WATCHES:
            self.monitor.beat(watch)

    def armed(self) -> "Rig":
        self.beat_all()
        assert self.monitor.arm() is None
        return self


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def test_codes_and_reasons():
    assert {cause.name: (cause.code, cause.reason) for cause in StopCause} == {
        "DIED": (20, "died"), "UNKNOWN_WINDOW": (21, "unknown_window"), "OTHER_PLAYER": (15, "other_player"),
        "HUMAN_INPUT": (23, "human_input"), "FOCUS_LOST": (24, "focus_lost"), "NO_FOCUS": (24, "no_focus"),
        "NO_EXP": (25, "no_exp"), "RUNE_UNSOLVED": (26, "rune_unsolved"), "SUPPLIES": (27, "supplies"),
        "HUD_UNREADABLE": (28, "hud_unreadable"), "WATCH_DEAD": (29, "watch_dead")}


# --- which cause ends the run

def test_the_first_cause_ends_the_run_and_the_second_is_only_logged(rig: Rig):
    rig.armed()
    rig.monitor.report(StopCause.HUMAN_INPUT, "The mouse moved.")
    rig.monitor.hold(StopCause.DIED, "The character died.")
    assert rig.stops == ["human_input"]
    assert rig.monitor.first() == StopReport(23, "human_input", "The mouse moved.")
    assert rig.log.records == [
        SafetyRecord(100 * S, -1, -1, None, "human_input", "The mouse moved.", True),
        SafetyRecord(100 * S, -1, -1, None, "died", "The character died.", False)]


def test_a_cause_ends_nothing_before_arm_or_after_disarm(rig: Rig):
    """The click on Start is a person's input, and an alarm after the end must not trigger the stop again."""
    rig.monitor.report(StopCause.HUMAN_INPUT, "The mouse moved.")
    rig.armed()
    assert rig.stops == [] and rig.monitor.first() is None
    rig.monitor.disarm()
    rig.monitor.hold(StopCause.DIED, "The character died.")
    rig.now += 60 * S
    rig.monitor.check()  # the watches are silent, but the run is over
    assert rig.stops == [] and rig.monitor.first() is None
    assert rig.log.lines() == [("human_input", False), ("died", False)]


def test_a_moving_mouse_writes_one_line_a_second(rig: Rig):
    rig.armed()
    for _ in range(1001):  # 1 ms apart: 0 to 1.000 s
        rig.monitor.report(StopCause.HUMAN_INPUT, "The mouse moved.")
        rig.now += S // 1000
    assert rig.log.lines() == [("human_input", True), ("human_input", False)]


# --- arm()

def _nothing(rig: Rig) -> None:
    rig.beat_all()


def _window_then_player(rig: Rig) -> None:
    rig.beat_all()
    rig.monitor.hold(StopCause.OTHER_PLAYER, "a player")
    rig.monitor.hold(StopCause.SUPPLIES, "supplies")
    rig.monitor.hold(StopCause.UNKNOWN_WINDOW, "a window")


def _title_bar_and_no_picture(rig: Rig) -> None:
    rig.beat_all()
    rig.monitor.hold(StopCause.FOCUS_LOST, "another window")
    rig.monitor.hold(StopCause.HUD_UNREADABLE, "no picture")


def _player_who_left(rig: Rig) -> None:
    rig.beat_all()
    rig.monitor.hold(StopCause.OTHER_PLAYER, "a player")
    rig.monitor.clear(StopCause.OTHER_PLAYER)


def _one_never_beat(rig: Rig) -> None:
    rig.monitor.beat("hud-watch")
    rig.monitor.beat("human-input")


def _start_failed(rig: Rig) -> None:
    _one_never_beat(rig)
    rig.monitor.hold(StopCause.WATCH_DEAD, "what to do about it")


def _one_silent(rig: Rig) -> None:
    rig.beat_all()
    rig.now += 3 * S + 1
    rig.monitor.beat("hud-watch")
    rig.monitor.beat("watch")


def _three_seconds_old(rig: Rig) -> None:
    rig.beat_all()
    rig.now += 3 * S


def _over(rig: Rig) -> None:
    rig.beat_all()
    rig.monitor.disarm()


@pytest.mark.parametrize(("before", "refusal"), [
    (_nothing, None),
    (_player_who_left, None),
    (_three_seconds_old, None),
    (_window_then_player, (21, "a window")),
    (_title_bar_and_no_picture, (28, "no picture")),
    (_one_never_beat, (29, "The watch for other players has not answered.")),
    (_start_failed, (29, "what to do about it")),
    (_one_silent, (29, "The watch for a person at the PC has not answered for 3 s.")),
    (_over, (29, "The safety monitor cannot stop the run.")),
])
def test_arm_refuses_while_something_holds(rig: Rig, before: Callable[[Rig], None], refusal: tuple[int, str] | None):
    before(rig)
    report = rig.monitor.arm()
    assert (None if report is None else (report.code, report.detail)) == refusal
    assert rig.stops == [] and rig.monitor.first() is None
    if report is not None:  # not armed: a cause ends nothing, and the refusal is in the log
        assert rig.log.lines()[-1] == (report.reason, True)
        rig.monitor.report(StopCause.DIED, "The character died.")
        assert rig.stops == []


def test_arm_refuses_without_a_way_to_stop(tmp_path: Path):
    monitor = SafetyMonitor(Log(), tmp_path)
    for watch in WATCHES:
        monitor.beat(watch)
    report = monitor.arm()
    assert report is not None and report.code == 29


def test_all_reported_and_the_first_beat(rig: Rig):
    _one_never_beat(rig)
    assert not rig.monitor.all_reported() and rig.monitor.first_beat_ns("watch") is None
    rig.now += S
    rig.monitor.beat("watch")
    rig.now += S
    rig.monitor.beat("watch")
    assert rig.monitor.all_reported() and rig.monitor.first_beat_ns("watch") == 101 * S


# --- the watches

def test_a_silent_watch_ends_the_run(rig: Rig):
    rig.armed()
    rig.now += 3 * S
    rig.monitor.beat("hud-watch")
    assert rig.stops == []
    rig.now += 1
    rig.monitor.beat("hud-watch")
    assert rig.stops == ["watch_dead"]
    assert rig.monitor.first() == StopReport(29, "watch_dead", "The watch for other players has not answered for 3 s.")


def test_the_engines_check_finds_that_all_watches_are_dead(rig: Rig):
    rig.armed()
    rig.now += 3 * S + 1
    rig.monitor.check()
    assert rig.stops == ["watch_dead"]


def test_the_ticks_run_with_the_time_and_one_that_raises_counts_as_a_dead_watch(rig: Rig):
    ticks: list[int] = []
    rig.monitor.add_tick(ticks.append)
    rig.armed()
    rig.monitor.check()
    assert ticks == [100 * S] * 5  # three beats, arm() and check()

    def broken(now: int) -> None:
        raise ValueError("no state")

    rig.monitor.add_tick(broken)
    rig.monitor.beat("watch")  # does not raise: that would kill the watch for players
    assert rig.stops == ["watch_dead"]
    first = rig.monitor.first()
    assert first is not None and first.detail == "The watch for windows and HP stopped working: ValueError: no state."


def test_a_log_that_raises_never_leaves_the_monitor(tmp_path: Path):
    class Broken(Log):
        def write(self, record: FarmRecord) -> Result[None, str]:
            raise OSError("disk full")

    rig = Rig(tmp_path, log=Broken()).armed()
    rig.monitor.report(StopCause.DIED, "The character died.")
    assert rig.stops == ["died"]


# --- the agent's stop file

@pytest.mark.parametrize("armed", [False, True])
def test_the_stop_file_ends_the_run_once(rig: Rig, armed: bool):
    if armed:
        rig.armed()
    else:
        rig.monitor.beat("watch")
    rig.stop_file.touch()
    rig.now += S // 5 - 1
    rig.monitor.beat("watch")
    assert rig.stops == []  # looked for only every 0.2 s
    rig.now += 1
    rig.monitor.beat("watch")
    rig.now += S
    rig.monitor.beat("watch")
    assert rig.stops == ["agent"] and rig.monitor.first() is None
    assert rig.log.records == [SafetyRecord(100 * S + S // 5, -1, -1, None, "agent_stop", "An agent asked for the stop.", True)]


def test_a_stop_file_after_a_cause_is_logged_as_second_and_after_disarm_left_alone(rig: Rig):
    rig.armed()
    rig.monitor.report(StopCause.OTHER_PLAYER, "a player")
    rig.stop_file.touch()
    rig.now += S
    rig.monitor.check()
    assert rig.log.lines() == [("other_player", True), ("agent_stop", False)]
    second = Rig(rig.stop_file.parent)
    second.monitor.disarm()
    second.monitor.beat("watch")
    assert second.stops == [] and rig.stop_file.exists()


def test_a_stop_file_seen_before_bind_is_not_lost(tmp_path: Path):
    stops: list[str] = []
    monitor = SafetyMonitor(Log(), tmp_path)
    (tmp_path / "stop_now").touch()
    monitor.check()
    monitor.bind(stops.append)
    monitor.check()
    assert stops == ["agent"]


# --- locks and stamps

def test_stop_and_log_are_called_without_the_lock(tmp_path: Path):
    """The session asks `first()` while it holds the lock that `stop` needs: with the monitor's lock held around `stop`,
    neither thread would go on and no key would be let go."""
    answered: list[bool] = []

    def ask() -> None:
        asker = threading.Thread(target=rig.monitor.first, daemon=True)
        asker.start()
        asker.join(1.0)
        answered.append(not asker.is_alive())

    class Asking(Log):
        def write(self, record: FarmRecord) -> Result[None, str]:
            ask()
            return super().write(record)

    rig = Rig(tmp_path, log=Asking(), stop=lambda reason: ask()).armed()
    rig.monitor.add_tick(lambda now: ask())
    rig.stop_file.touch()
    rig.now += S
    rig.monitor.beat("watch")  # the tick, the agent's stop, its line
    rig.monitor.report(StopCause.DIED, "The character died.")  # the stop, its line
    assert answered == [True] * 5


def test_a_line_is_stamped_before_the_stop(tmp_path: Path):
    """The log is where "how long from the alarm to the last key" is read from."""
    def slow(reason: str) -> None:
        rig.now += S // 2

    rig = Rig(tmp_path, stop=slow).armed()
    rig.monitor.report(StopCause.DIED, "The character died.")
    rig.stop_file.touch()
    rig.monitor.beat("watch")
    assert [r.t_ns for r in rig.log.records] == [100 * S, 100 * S + S // 2]


# --- several at once

class NoHook(StopControl):
    def _install_hook(self) -> Callable[[], None]:
        return lambda: None


OTHER_SOURCES = ("hotkey", "sigint", "button", "window_close", "timer", "off_graph", "no_position")


def test_every_pair_of_alarms_has_one_end(tmp_path: Path):
    """Two alarms in the same moment, on two threads: one of them ends the run, the keys are let go once, and
    `stop.json` can name the sentence of the one that did."""
    pairs = [*itertools.permutations(StopCause, 2), *itertools.product(StopCause, OTHER_SOURCES)]
    for one, other in pairs:
        released = threading.Event()
        releases: list[int] = []
        control = NoHook(lambda: (releases.append(1), released.set())[1])
        assert control.start(sigint=False) == Success(None)
        rig = Rig(tmp_path, stop=control.trigger).armed()
        barrier = threading.Barrier(2)

        def alarm(what: StopCause | str) -> None:
            barrier.wait(WAIT_S)
            if isinstance(what, StopCause):
                rig.monitor.report(what, what.name)
            else:
                control.trigger(what)

        threads = [threading.Thread(target=alarm, args=(what,), daemon=True) for what in (one, other)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(WAIT_S)
        assert released.wait(WAIT_S), (one, other)
        control.close()
        first = rig.monitor.first()
        assert first is not None and releases == [1], (one, other)
        assert [r.cause for r in rig.log.records if r.first] == [first.reason], (one, other)
        if isinstance(other, StopCause):
            assert control.trigger_source == first.reason, (one, other)
        else:
            assert first == one.report(one.name) and control.trigger_source in (one.reason, other), (one, other)


def test_any_order_of_calls_keeps_the_rules(tmp_path: Path):
    """300 made-up runs of 40 calls: at most one cause stops the run, only while armed, and `first()` names it; a run
    that starts has nothing that holds and three living watches."""
    rng = random.Random(286)
    armed_runs = stopped_runs = 0
    for run in range(300):
        rig = Rig(tmp_path)
        holding: set[StopCause] = set()
        armed = over = False
        for step in range(40):
            stops_before = len(rig.stops)
            may_stop = armed and not over and not rig.stops
            call = rng.choice(("beat", "beat", "beat", "report", "hold", "clear", "clear", "clear", "wait", "arm", "arm", "disarm"))
            cause = rng.choice(list(StopCause))
            if call == "beat":
                rig.beat_all()
            elif call == "report":
                rig.monitor.report(cause, "x")
            elif call == "hold":
                rig.monitor.hold(cause, "x")
                holding.add(cause)
            elif call == "clear":
                rig.monitor.clear(cause)
                holding.discard(cause)
            elif call == "wait":
                rig.now += rng.randrange(5 * S)
            elif call == "arm" and not armed and not over:
                armed = rig.monitor.arm() is None
                assert not (armed and holding), (run, step)
                assert not armed or rig.monitor.all_reported(), (run, step)
            elif call == "disarm" and rng.random() < 0.2:
                rig.monitor.disarm()
                over = True
            assert len(rig.stops) == stops_before or may_stop, (run, step)
            if call == "report" and may_stop:
                assert rig.stops == [cause.reason], (run, step)
            first = rig.monitor.first()
            assert rig.stops == ([] if first is None else [first.reason]), (run, step)
        armed_runs += armed
        stopped_runs += bool(rig.stops)
    assert armed_runs > 100 and stopped_runs > 50  # the made-up runs reach both


# --- restart_rule

PEOPLE_AND_TIMER = ("timer", "hotkey", "sigint", "button", "window_close", "app_focus", "countdown_focus")
REASONS = (None, "max_laps", "plan_done", "stopped", "cancelled", "error", "link_down", "no_route", "bad_minimap",
           "off_map", "unreached", *(cause.reason for cause in StopCause), "something new")
SOURCES = (None, *PEOPLE_AND_TIMER, "agent", "off_graph", "no_position", *(cause.reason for cause in StopCause), "?")


def test_only_the_ends_on_the_list_may_restart():
    """An end that nobody thought of must block: the next run would go on into a Lie Detector."""
    may = {(0, reason, source) for reason in ("max_laps", "plan_done") for source in (None, *PEOPLE_AND_TIMER)}
    may |= {(0, reason, source) for reason in ("stopped", "cancelled") for source in PEOPLE_AND_TIMER}
    may |= {(23, "human_input", source) for source in SOURCES} | {(15, "other_player", source) for source in SOURCES}
    may |= {(code, reason, source) for code in (2, 4, 5, 9, 11) for reason in REASONS for source in SOURCES}
    clear = FinalLook(True, 10, "clear", None)
    covered = FinalLook(False, 10, "not clear: covered: the minimap", None)
    for end in itertools.product(range(41), REASONS, SOURCES):
        expected = "may_restart" if end in may else "needs_look"
        assert restart_rule(*end, None) == expected, end
        assert restart_rule(*end, clear) == expected, end
        assert restart_rule(*end, covered) == "needs_look", end
