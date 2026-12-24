"""B4-U8: what a run does about keys that a lost Bluetooth link leaves down for Windows (B4 spec 2.7a), over the seams and
fakes of test_session.py. The link here behaves as measured on 2026-12-23: a key stays down when the board vanishes, a
release after the reconnect does not lift it, a tap does."""
import pytest
import test_session
import test_session_farm
from returns.result import Failure
from test_session import HookLink
from test_session_farm import MOUSE
from test_walk_cli import _json

from src.input import input_layer
from src.input.actions import keys_of
from src.input.input_layer import InputError
from src.input.protocol import Key, key_name
from src.watch.presence import PresenceEvent

env = test_session.env  # the fixtures, shared
farm = test_session_farm.farm
_no_real_blelink = test_session._no_real_blelink


class BreakingLink(HookLink):
    """The board vanishes at play `lose_at` (1-based), with every key of that schedule down for Windows; with
    `between`, right after that schedule has ended. `gone`: it never comes back."""

    def __init__(self, inner, log, lose_at: int = 3, between: bool = False, gone: bool = False) -> None:
        super().__init__(inner, log)
        self.lose_at, self.between, self.gone = lose_at, between, gone
        self.alive = True
        self.connects = 0
        self.down: set[str] = set()  # for Windows
        self.tapped: list[str] = []
        self.on_tap = lambda: None  # called while a tap is on its way

    def connect(self, timeout_s=30.0):
        self.connects += 1
        answer = super().connect(timeout_s)
        if self.connects > 1:
            self.log.append("connect")
            if self.gone:
                input_layer._sleep(min(10.0, timeout_s))  # the scan
                return Failure("device 'Guiness' not found in scan")
        self.alive = True
        return answer

    def play(self, steps):
        if not self.alive:
            return Failure(InputError.NOT_CONNECTED)
        if self.connects > 1:
            released = self.log.count("release_all")
            self.on_tap()
            if self.log.count("release_all") > released:  # from another thread: it cuts the tap
                return Failure(InputError.ABORTED)
            key = key_name(keys_of(steps))
            self.tapped.append(key)
            self.log.append(f"tap {key}")
            self.down.discard(key)
            return self.inner.release_all()  # the report of a confirmed schedule; the simulator knows no such move
        if self.plays + 1 == self.lose_at and not self.between:
            self.plays += 1
            self.alive = False
            self.down = {key_name(key) for key in Key if key & keys_of(steps)}
            return Failure(InputError.LINK_LOST)
        played = super().play(steps)
        self.alive = self.plays != self.lose_at
        return played

    def release_all(self):
        answer = super().release_all()
        return answer if self.alive else Failure(InputError.NOT_CONNECTED)


def _break(env, **kw) -> BreakingLink:
    env.link = BreakingLink(env.link.inner, env.log, **kw)
    env.lines = []
    env.more = {"gate_sends": True}
    return env.link


def test_a_walk_that_loses_its_link_connects_once_more_and_taps_each_key_once(env):
    link = _break(env)
    assert env.run() == 1
    assert link.connects == 2 and link.down == set()
    assert link.tapped and len(link.tapped) == len(set(link.tapped))
    stop = _json(env.out / "stop.json")
    assert stop["reason"] == "link_down" and "detail" not in stop
    assert stop["link_repair"] == {"tapped": link.tapped, "left": [], "why": None}
    # right after the clean-up's release: nothing that can wait stands before it, and the link is still open
    at = env.log.index("connect")
    assert env.log[at - 1] == "release_all" and env.log.index("link.close") > env.log.index(f"tap {link.tapped[-1]}")


def test_a_link_lost_with_no_key_down_sends_nothing(env):
    link = _break(env, between=True)
    assert env.run() == 1
    assert link.connects == 1 and link.tapped == [] and "link_repair" not in _json(env.out / "stop.json")


def test_a_board_that_does_not_come_back_gets_no_key_and_the_end_line_names_them(env):
    link = _break(env, gone=True)
    began = []
    link.on_connect = lambda: began.append(input_layer._clock())
    assert env.run() == 1
    assert link.tapped == [] and link.down
    assert input_layer._clock() - began[1] <= 31e9  # 30 s in all, however long a scan takes
    stop = _json(env.out / "stop.json")
    assert set(stop["link_repair"]["left"]) == link.down and stop["link_repair"]["tapped"] == []
    text, error = env.lines[-1]
    assert error and text == stop["detail"]
    assert text.startswith("These keys may still be down for Windows: ") and "arrow" in text
    assert text.endswith("Press and release each of them once on this PC's own keyboard.")


def test_a_stop_during_the_repair_ends_it_before_the_next_key(env):
    link = _break(env)
    link.on_connect = lambda: link.connects > 1 and env.session.stop("hotkey")
    env.run()
    assert link.tapped == [] and link.down
    assert set(_json(env.out / "stop.json")["link_repair"]["left"]) == link.down


@pytest.mark.parametrize("moment", ["while it connects", "in the middle of a tap"])
def test_another_player_who_comes_during_the_repair_does_not_end_it(env, moment):
    """Nobody is at the PC then to lift the keys by hand."""
    link = _break(env)
    seen = PresenceEvent("joined", 1, ())
    if moment == "while it connects":
        link.on_connect = lambda: link.connects > 1 and env.session._on_players(seen)
    else:
        link.on_tap = lambda: env.session._on_players(seen)
    env.run()
    assert link.tapped and link.down == set() and _json(env.out / "stop.json")["link_repair"]["left"] == []


def test_a_stop_with_the_link_alive_sends_no_key(env, farm):
    """Also not for a key whose way up nobody has confirmed: the link is there, and the release goes over it."""
    link = _break(env, lose_at=99)

    def plan() -> None:
        link.inner.fail_next.append(InputError.ACK_TIMEOUT)
        farm.parts.layer.walk(Key.LEFT, 100.0)
        env.session.stop("hotkey")
    farm.plan = plan
    env.run()
    assert link.connects == 1 and link.tapped == [] and link.plays == 1


@pytest.mark.parametrize("source", ["human_input", "hotkey", "other_player", "link_down"])
def test_whatever_ended_the_run_the_keys_are_lifted_and_the_release_time_is_the_last_tap(env, farm, source):
    link = _break(env, lose_at=1)
    farm.reports["human_input"] = MOUSE

    def plan() -> None:
        assert farm.parts.layer.jump_off(Key.RIGHT) == Failure(InputError.LINK_LOST)
        env.session.stop(source)
    farm.plan = plan
    env.run()
    assert link.tapped == ["ALT", "RIGHT"] and link.down == set()  # Alt first: with it down, other keys are shortcuts
    stop = _json(env.out / "stop.json")
    assert stop["trigger_source"] == source and stop["link_repair"]["left"] == []
    assert farm.parts.released() is not None and farm.parts.released() is env.session._repair.report


def test_a_farm_run_with_keys_left_down_has_no_release_time_and_says_so_everywhere(env, farm):
    link = _break(env, lose_at=1, gone=True)
    farm.reports["human_input"] = MOUSE

    def plan() -> None:
        farm.parts.layer.jump_off(Key.RIGHT)
        env.session.stop("human_input")
    farm.plan = plan
    assert env.run() == MOUSE.code
    assert link.tapped == [] and farm.parts.released() is None
    left = farm.parts.keys_left()
    assert "left Alt, right arrow" in left
    ended = [event for event in env.events if event.kind == "ended"]
    assert ended[0].data.detail == _json(env.out / "stop.json")["detail"] == f"{MOUSE.detail} {left}"


def test_a_repair_that_raises_still_names_the_keys(env, farm):
    link = _break(env, lose_at=1)

    def plan() -> None:
        farm.parts.layer.jump_off(Key.RIGHT)
        env.session.stop("hotkey")

    def boom() -> None:
        if link.connects > 1:
            raise RuntimeError("the link's thread is gone")
    farm.plan, link.on_connect = plan, boom
    env.run()
    assert _json(env.out / "stop.json")["link_repair"]["left"] == ["ALT", "RIGHT"]


