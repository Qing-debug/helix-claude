"""What the screen has to show for a farm run to end, and when a key may go out (`src/farm/safety.py`, DES-B6a unit 3).

Made-up `HudState`s on the real `SafetyMonitor`; no thread, no waiting. The rules go by the stamps of the pictures, so
the clock stands an hour ahead of them, except where a test sets it (`Rig.at`)."""

import dataclasses
import itertools
import random
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

import pytest
from returns.result import Result, Success

from src.farm.farm_log import FarmLog
from src.farm.records import FarmRecord
from src.farm.safety import SafetyMonitor, WatchName, WatchRules, blind, can_start, may_press, unsure
from src.route.session import StopReport
from src.screen.types import HudState, Overlay
from src.screen.watch import HudWatch
from src.watch.presence import PresenceEvent

S = 1_000_000_000
T0 = 100 * S  # the stamp of second 0 of every test
WATCHES: tuple[WatchName, ...] = ("hud-watch", "watch", "human-input")

# A picture with nothing wrong. Without MP, like that of a class that has none: only `can_start` may ask for it.
FINE = HudState(t_ns=T0, minimap_seen=True, hud_seen=True, game_box=(0, 0, 1366, 768), title_active=True, hp=0.9, mp=None,
                exp=0.5, level=200, exp_points=1000, dead=False, overlays=(), summons={})
NO_MINIMAP = {"minimap_seen": False}
NO_BARS = {"hud_seen": False, "hp": None}
INACTIVE = {"title_active": False}


def ns(seconds: float) -> int:
    return round(seconds * S)


def seen(at_s: float, **fields: Any) -> HudState:
    return dataclasses.replace(FINE, t_ns=T0 + ns(at_s), **fields)


def window(first_s: float, box: tuple[int, int, int, int] = (100, 200, 500, 450), kind: Any = "unknown") -> dict[str, Any]:
    return {"overlays": (Overlay(box, T0 + ns(first_s), kind, ""),)}


class Log(FarmLog):
    def __init__(self) -> None:
        pass

    def write(self, record: FarmRecord) -> Result[None, str]:
        return Success(None)


class Rig:
    """The rules on a monitor whose three watches beat."""

    def __init__(self, state_dir: Path) -> None:
        self.now = T0
        self.stops: list[str] = []
        self.monitor = SafetyMonitor(Log(), state_dir)
        self.monitor.use_clock(lambda: self.now)
        self.monitor.bind(self.stops.append)
        self.rules = WatchRules(self.monitor)
        self.beat_all()

    def beat_all(self) -> None:
        for watch in WATCHES:
            self.monitor.beat(watch)

    def armed(self) -> "Rig":
        assert self.monitor.arm() is None
        self.now += 3600 * S
        return self

    def at(self, at_s: float) -> "Rig":
        self.now = T0 + ns(at_s)
        return self

    def on(self, at_s: float = 0.0) -> "Rig":
        """The game was brought to the front at `at_s`: all rules count from here."""
        self.at(at_s).rules.focus_pass(False)
        self.now += 3600 * S
        return self

    def clock_runs(self, from_s: float, to_s: float) -> None:
        """The watches beat every half second and no picture comes."""
        for half in range(round(from_s * 2), round(to_s * 2) + 1):
            self.at(half / 2).beat_all()

    def end(self, states: Sequence[HudState]) -> tuple[float, str] | None:
        """When and why the run ends in these pictures."""
        for state in states:
            self.rules.on_state(state)
            if self.stops:
                return (state.t_ns - T0) / S, self.stops[0]
        return None


@pytest.fixture
def rig(tmp_path: Path) -> Rig:
    return Rig(tmp_path)


def play(*script: tuple[float, dict[str, Any]], start_s: float = 0.0) -> Iterator[HudState]:
    """Pictures every 0.2 s: each entry says how many seconds they show the same thing."""
    n = 0
    for seconds, fields in script:
        for _ in range(round(seconds / 0.2)):
            yield seen(start_s + n * 0.2, **fields)
            n += 1


# --- the rules, one at a time

@pytest.mark.parametrize(("fields", "limit_s", "code", "reason", "detail"), [
    ({"dead": True}, 0.2, 20, "died", "The character died."),
    (window(0.0), 1.0, 21, "unknown_window", "Something Helix does not know lay over the game for 1.0 s, 400x250 pixels at "
                                             "(100, 200). It may be the game's bot test."),
    (NO_MINIMAP, 1.0, 21, "unknown_window", "The minimap was covered or gone for 1.0 s."),
    (NO_BARS, 1.0, 21, "unknown_window", "The HP and MP bars were covered or gone for 1.0 s."),
    (NO_MINIMAP | NO_BARS, 1.0, 21, "unknown_window", "The game's display is gone: a disconnect, a notice, the login screen or "
                                                      "a window over everything."),
    (INACTIVE, 0.6, 24, "focus_lost", "The game is no longer the window that gets the keys."),
    ({"hp": None}, 10.0, 28, "hud_unreadable", "Helix could not read the HP bar for 10 s."),
    ({"dead": None}, 10.0, 28, "hud_unreadable", "Helix could not read whether the character is alive for 10 s."),
    ({"title_active": None}, 10.0, 28, "hud_unreadable", "Helix could not read the title bar for 10 s."),
], ids=["died", "window", "no minimap", "no bars", "no display", "inactive", "no HP", "dead unknown", "no title"])
def test_a_rule_ends_the_run_at_its_limit_and_not_before(rig: Rig, fields: dict[str, Any], limit_s: float, code: int,
                                                         reason: str, detail: str):
    rig.armed().on()
    before = [*itertools.takewhile(lambda t: t < limit_s - 0.01, itertools.count(0.0, 0.2)), limit_s - 0.001]
    if reason == "died":  # two pictures, whatever lies between them
        before = [0.0]
    assert rig.end([seen(t, **fields) for t in before]) is None
    rig.rules.on_state(seen(limit_s, **fields))
    assert rig.stops == [reason]
    assert rig.monitor.first() == StopReport(code, reason, detail)


@pytest.mark.parametrize(("script", "end"), [
    ([(0.2, {"dead": True}), (0.2, {}), (0.2, {"dead": True})], None),
    ([(0.2, {"dead": True}), (0.2, {"dead": None}), (0.2, {"dead": True})], (0.4, "died")),
    ([(1.0, NO_MINIMAP), (0.2, {}), (1.0, NO_MINIMAP)], None),
    ([(0.6, NO_MINIMAP), (0.6, NO_BARS)], (1.0, "unknown_window")),
    ([(0.6, INACTIVE), (0.2, {}), (0.6, INACTIVE)], None),
    ([(0.6, INACTIVE), (0.4, {"title_active": None}), (0.2, INACTIVE)], (1.0, "focus_lost")),
    ([(0.6, INACTIVE), (0.2, INACTIVE | NO_MINIMAP), (0.6, INACTIVE)], None),
    ([(9.8, {"hp": None}), (0.2, {}), (9.8, {"hp": None})], None),
    ([(6.0, {"hp": None}), (6.0, {"title_active": None})], (10.0, "hud_unreadable")),
], ids=["alive between", "unknown between", "minimap back", "one cover after the other", "active between",
        "title unknown between", "covered between", "read between", "one unread after the other"])
def test_what_starts_a_rule_again_and_what_does_not(rig: Rig, script: list[tuple[float, dict[str, Any]]],
                                                    end: tuple[float, str] | None):
    assert rig.armed().on().end([*play(*script)]) == end


def test_a_new_effect_in_every_picture_never_ends_the_run(rig: Rig):
    """A fight shows another monster or skill in every picture; one clock for all of them would add them up."""
    assert rig.armed().on().end([seen(t / 5, **window((t - 2) / 5)) for t in range(300)]) is None


def test_a_window_keeps_its_age_when_it_looks_different_and_while_no_picture_comes(rig: Rig):
    """The Lie Detector's field moves, and a rune's pictures leave a hole of up to 2 s."""
    states = [seen(0.0), seen(0.2, **window(0.0)), seen(1.6, **window(0.0, box=(90, 210, 520, 440)))]
    assert rig.armed().on().end(states) == (1.6, "unknown_window")


def test_a_cover_in_a_single_picture_after_a_hole_does_not_end_the_run(rig: Rig):
    assert rig.armed().on().end([seen(0.0), seen(3.0, **NO_MINIMAP), seen(3.2)]) is None


def test_a_picture_that_comes_again_or_late_does_not_count(rig: Rig):
    dead = [seen(0.4, dead=True), seen(0.4, dead=True), seen(0.2, dead=True)]
    assert rig.armed().on().end(dead) is None


# --- no picture

def test_no_picture_for_ten_seconds_ends_the_run(rig: Rig):
    rig.armed().clock_runs(0.0, 5.0)
    rig.rules.on_state(seen(5.0))
    rig.clock_runs(5.0, 14.5)
    assert rig.stops == []
    rig.clock_runs(15.0, 15.0)
    assert rig.monitor.first() == StopReport(28, "hud_unreadable", "No new picture of the game came for 10 s.")


def test_a_capture_that_never_hands_over_a_picture_ends_the_run(rig: Rig):
    """And pictures that stop after bad ones: the ten seconds hold both."""
    rig.armed().clock_runs(0.0, 9.5)
    assert rig.stops == []
    rig.rules.on_state(seen(9.6, hp=None))
    rig.clock_runs(10.0, 10.0)
    assert rig.monitor.first() == StopReport(28, "hud_unreadable", "Helix could not read the HP bar for 10 s.")


def test_the_sentence_names_all_that_could_not_be_read_since_the_last_good_picture(rig: Rig):
    rig.armed().on().end([*play((6.0, {"hp": None}), (6.0, {"title_active": None}))])
    assert rig.monitor.first() == StopReport(28, "hud_unreadable", "Helix could not read the HP bar and the title bar "
                                                                  "for 10 s.")


# --- while Helix brings the game to the front

def test_before_the_pass_only_the_title_bar_does_not_count(rig: Rig):
    rig.armed()
    assert rig.end([*play((5.0, INACTIVE))]) is None
    assert rig.end([*play((2.0, NO_MINIMAP), start_s=5.0)]) == (6.0, "unknown_window")


def test_wrong_windows_during_the_pass_do_not_end_the_run(rig: Rig):
    """Two of 0.8 s, one after the other, and then nothing readable for longer than any limit."""
    rig.armed().at(0.0).rules.focus_pass(True)
    first, second = window(0.0) | INACTIVE, window(0.8) | NO_MINIMAP | INACTIVE
    assert rig.end([*play((0.8, first), (0.8, second), (12.0, NO_MINIMAP | NO_BARS | INACTIVE))]) is None
    rig.clock_runs(0.0, 25.0)
    assert rig.stops == []


def test_a_death_during_the_pass_ends_the_run(rig: Rig):
    rig.armed().rules.focus_pass(True)
    assert rig.end([*play((0.4, {"dead": True}))]) == (0.2, "died")


@pytest.mark.parametrize(("fields", "end"), [
    (window(0.0), (13.0, "unknown_window")), (NO_MINIMAP, (13.0, "unknown_window")), (INACTIVE, (12.6, "focus_lost")),
    ({"hp": None}, (22.0, "hud_unreadable")),
], ids=["window", "cover", "inactive", "unread"])
def test_what_stays_after_the_pass_counts_from_its_end(rig: Rig, fields: dict[str, Any], end: tuple[float, str]):
    """The pass lasts 12 s, and the first picture handed over after it was taken 0.3 s before its end."""
    rig.armed().at(0.0).rules.focus_pass(True)
    assert rig.end([*play((11.8, fields))]) is None
    rig.on(12.0)
    assert rig.end([seen(11.7, **fields), *play((11.0, fields), start_s=12.0)]) == end


# --- what holds at the start

def test_a_window_refuses_the_start_until_it_is_gone(rig: Rig):
    rig.end([*play((1.2, window(0.0)))])
    refusal = rig.monitor.arm()
    assert refusal is not None and refusal.code == 21
    rig.rules.on_state(seen(1.4))
    assert rig.monitor.arm() is None


def test_another_player_refuses_the_start_until_he_is_gone_and_ends_the_run(rig: Rig):
    rig.rules.on_presence(PresenceEvent("joined", T0, ()))
    there = StopReport(15, "other_player", "Another player is on the map.")
    assert rig.monitor.arm() == there
    rig.rules.on_presence(PresenceEvent("left", T0, ()))
    rig.armed().rules.on_presence(PresenceEvent("joined", T0, ()))
    assert rig.stops == ["other_player"] and rig.monitor.first() == there


def test_a_watch_that_ended_ends_the_run(rig: Rig):
    rig.armed().rules.on_watch_error("watch", "no minimap picture")
    assert rig.stops == ["watch_dead"]
    assert rig.monitor.first() == StopReport(29, "watch_dead", "The watch for other players stopped working: no minimap "
                                                               "picture.")


# --- all rules together

_KINDS: list[dict[str, Any]] = [
    {}, {}, {"dead": True}, {"dead": None}, NO_MINIMAP, NO_BARS, INACTIVE, INACTIVE | {"hp": None}, {"title_active": None},
    {"title_active": None, "dead": None}]


def _made_up(rng: random.Random) -> list[HudState]:
    states, t = [], 0.0
    for _ in range(rng.randint(2, 10)):
        fields = dict(rng.choice(_KINDS))
        if rng.random() < 0.3:
            fields |= window(t)
        until = t + rng.choice((0.2, 0.4, 0.8, 1.2, 6.0))
        while t < until:
            states.append(seen(t, **fields))
            t += rng.choice((0.1, 0.2, 0.2, 0.7))
    return states


def _by_the_table(states: Sequence[HudState]) -> tuple[float, str] | None:
    """The same rules, worked out anew from all pictures so far at each of them."""
    for i, state in enumerate(states):
        t, so_far = state.t_ns, states[:i + 1]
        deaths = [s.dead for s in so_far if s.dead is not None]
        covered = [*itertools.takewhile(lambda s: not s.anchor_ok, reversed(so_far))]
        behind = [s for s in itertools.takewhile(lambda s: s.anchor_ok and s.title_active is not True, reversed(so_far))
                  if s.title_active is False]
        read = [s.t_ns for s in so_far if None not in (s.hp, s.dead, s.title_active)]
        holds = {
            "died": deaths[-2:] == [True, True],
            "unknown_window": (any(t - over.first_seen_ns >= S for over in state.overlays)
                               or (covered != [] and t - covered[-1].t_ns >= S)),
            "focus_lost": state.title_active is False and behind != [] and t - behind[-1].t_ns >= 0.6 * S,
            "hud_unreadable": t - max(read, default=T0) >= 10 * S}
        for reason, now in holds.items():
            if now:
                return (t - T0) / S, reason
    return None


def test_made_up_runs_end_where_the_table_says(tmp_path: Path):
    rng = random.Random(286)
    ends: list[str | None] = []
    for _ in range(400):
        states = _made_up(rng)
        end = _by_the_table(states)
        assert Rig(tmp_path).armed().on().end(states) == end
        ends.append(None if end is None else end[1])
    assert set(ends) == {None, "died", "unknown_window", "focus_lost", "hud_unreadable"}


# --- the questions before a key

ACTIVE = "the game is not the active window"
COVERED = "the minimap or the HP and MP bars are covered"
ALIVE = "Helix cannot see whether the character is alive"
OVER = "something Helix does not know lies over the game"


@pytest.mark.parametrize(("fields", "age_s", "reason"), [
    ({}, 2.0, None), ({}, 2.001, "the last picture of the game is too old"),
    (NO_MINIMAP, 0.0, COVERED), (NO_BARS, 0.0, COVERED), (INACTIVE, 0.0, ACTIVE), ({"title_active": None}, 0.0, ACTIVE),
    ({"hp": None}, 0.0, "the HP bar cannot be read"), ({"dead": True}, 0.0, ALIVE), ({"dead": None}, 0.0, ALIVE),
    (window(-0.4), 0.0, OVER), (window(-0.399), 0.0, None), (window(-9.0, kind="known"), 0.0, None)])
def test_unsure_and_blind(fields: dict[str, Any], age_s: float, reason: str | None):
    state, now = seen(0.0, **fields), T0 + ns(age_s)
    assert unsure(state, now) == reason
    assert blind(state, now) == (None if reason == ACTIVE else reason)


def test_without_a_picture_nothing_is_sure():
    assert unsure(None, T0) == blind(None, T0) == can_start(None, T0, False) == "there is no picture of the game"


@pytest.mark.parametrize(("fields", "needs_mp", "reason"), [
    ({"mp": 0.5} | INACTIVE, True, None), ({}, False, None), ({}, True, "the MP bar"),
    ({"exp": None}, False, "the EXP number"), ({"hp": None}, False, "the HP bar cannot be read"),
    (window(-1.0), False, OVER), (window(-0.999), False, None)])
def test_can_start(fields: dict[str, Any], needs_mp: bool, reason: str | None):
    assert can_start(seen(0.0, **fields), T0, needs_mp) == reason


class Hud(HudWatch):
    """Hands over each picture 0.05 s after it was taken; waiting moves the clock on."""

    def __init__(self, states: Sequence[HudState]) -> None:
        self.now = T0
        self.states = states

    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None:
        until = self.now + ns(timeout_s)
        newer = [s for s in self.states if s.t_ns > after_ns]
        if not newer or newer[0].t_ns + ns(0.05) > until:
            self.now = until
            return None
        self.now = max(self.now, newer[0].t_ns + ns(0.05))
        return [s for s in newer if s.t_ns + ns(0.05) <= self.now][-1]


@pytest.mark.parametrize(("states", "answer"), [
    ([seen(0.1), seen(0.3)], True),
    ([seen(0.1, **window(0.1)), seen(0.3, **window(0.1))], False),
    ([seen(0.1), seen(0.3, **window(0.3))], True),
    ([seen(0.1), seen(0.9, **window(0.3))], False),
    ([seen(0.1), seen(0.3, **INACTIVE)], False),
    ([seen(0.0), seen(0.3)], False),
    ([seen(0.6), seen(0.9)], True),
    ([seen(0.6), seen(1.1)], False),
], ids=["nothing", "window in both", "effect in the second", "window from a skipped picture", "not in front",
        "one is not newer", "just in time", "second too late"])
def test_may_press(states: list[HudState], answer: bool):
    hud = Hud(states)
    assert may_press(hud, T0, now_ns=lambda: hud.now) is answer
    assert hud.now <= T0 + S  # the two waits share the one second
