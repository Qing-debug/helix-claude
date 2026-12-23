"""Tests for what the farm does while a rune trip waits (full-bot spec DES-B5b 2.4, unit V3): `RuneHooks.idle(False)`,
in which it drinks potions or holds, and for the walk to stop 1 after a solved rune (`RuneTrip.walk_to`, 2.5). A monster
hits her in every wait, so a wait without the pause can cost her life. The rig is test_trip.py's, the farm
`rune_fakes.FakeFarm`. The pause right before the interact key, `idle(True)`, is in test_hooks.py; that nothing is
pressed while the panel is open in any visit in test_trip_visit.py; no pause while an answer is judged in
test_trip_judge.py.
"""

import pytest
from rune_fakes import FakeFarm
from test_trip import IN, OUT, TICK_NS, O, Rig, S, _ff2, make, run

from src.input.protocol import Key
from src.route.leg_log import LegOutcome
from src.route.route_graph import RouteGraph

L = LegOutcome
NEARER = (76, 60)  # on the rune's floor, 14 px left of it: a short walk is needed
PAUSE = ("idle", False)
AT_RUNE = ("idle", True)


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def farm_rig(rg, monkeypatch, farm: FakeFarm, *args, **kwargs) -> Rig:
    rig = make(rg, monkeypatch, *args, **kwargs)
    farm.clock = rig.clock
    rig.trip.set_hooks(farm.hooks)
    return rig


# ---- The pause in the waits ----

@pytest.mark.parametrize("drink_s", [0.0, 0.3])
def test_idle_in_every_slice_of_the_retry_wait(rg, monkeypatch, drink_s):
    """2 s after a try. A drink takes its time out of the wait, it does not make it longer."""
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, [IN], [O.FAILED, O.SOLVED])
    farm.on_call = lambda name, k: rig.clock.sleep(drink_s) if k == 5 else None
    _, (first, second) = run(rig)
    times = [t for call, t in zip(farm.calls, farm.times) if call == PAUSE]
    assert 0 <= times[0] - first.end_ns < S // 1000
    assert max(b - a for a, b in zip(times, times[1:])) < (0.051 + drink_s) * S
    assert len(times) == 40 - round(drink_s / 0.05)
    assert 2 * S <= second.start_ns - first.end_ns < 2.01 * S


def test_no_idle_while_the_panel_is_open(rg, monkeypatch):
    """The arrows could not be read, so the panel stays open: a potion key would go into it."""
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, [IN], [O.BAD_READ, O.SOLVED])
    _, records = run(rig)
    assert [rec.outcome for rec in records] == [O.BAD_READ, O.SOLVED] and farm.calls == [AT_RUNE] * 2


def test_idle_before_each_short_walk_and_the_read_is_newer(rg, monkeypatch):
    """Something pushes her in every pause: a walk goes from where she stands after it, with that read's time."""
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, [OUT], [O.SOLVED])
    pushed = {1: (74, 60), 2: (77, 60)}
    walked = iter([NEARER, IN])
    farm.on_call = lambda name, k: rig.positions.set([pushed[k]]) if k in pushed else None
    rig.walker.on_call = lambda k: rig.positions.set([NEARER])
    rig.layer.on_call = lambda name, args: rig.positions.set([next(walked)])
    run(rig)
    assert farm.calls == [PAUSE] * 3 + [AT_RUNE]
    assert [(name, args) for name, args, _ in rig.layer.calls] == [("walk", (Key.RIGHT, 1280.0)), ("walk", (Key.RIGHT, 1040.0))]
    for (_, _, stimulus_ns), paused_ns in zip(rig.layer.calls, farm.times):
        assert paused_ns < stimulus_ns and stimulus_ns - TICK_NS in rig.positions.times


def test_long_idle_is_no_bad_picture_time(rg, monkeypatch):
    """After the walk a hold of 11 s, then one picture without her dot. It is not a minimap that was bad for 10 s."""
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, [OUT], [O.SOLVED])
    farm.on_call = lambda name, k: rig.clock.sleep(11) if k == 1 else None
    rig.walker.on_call = lambda k: rig.positions.set(["no dot", IN])
    result, _ = run(rig)
    assert result.outcome is O.SOLVED


@pytest.mark.parametrize("drink_s", [0.0, 0.3])
def test_idle_during_bad_pictures_still_ends_after_10_s(rg, monkeypatch, drink_s):
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, ["no dot"], log=lambda text: None)
    farm.on_call = lambda name, k: rig.clock.sleep(drink_s)
    result, _ = run(rig)
    assert result.outcome is O.BAD_MINIMAP and 10 * S <= rig.clock.now - S < (10.05 + drink_s + 0.01) * S
    assert farm.calls == [PAUSE] * (rig.positions.reads - 1) and rig.layer.calls == []


@pytest.mark.parametrize("reads, attempts, k", [
    ([IN], [O.FAILED], 3),  # in the retry wait: its second slice
    ([OUT], [], 1),  # before the first short walk
    (["no dot"], [], 2),  # while the picture is bad
], ids=["retry_wait", "short_walk", "bad_picture"])
def test_stop_inside_idle_sends_nothing(rg, monkeypatch, reads, attempts, k):
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, reads, attempts)
    farm.on_call = lambda name, n: rig.stop.set() if n == k else None
    rig.walker.on_call = lambda n: rig.positions.set([NEARER])
    result, _ = run(rig)
    assert result.outcome is O.STOPPED and rig.layer.calls == []
    assert len(farm.calls) == k and rig.clock.now - farm.times[-1] < 0.06 * S


def test_no_idle_once_a_stop_has_come(rg, monkeypatch):
    """F12 at the end of a walk: the pause that would follow could drink."""
    farm = FakeFarm()
    rig = farm_rig(rg, monkeypatch, farm, [OUT])
    rig.walker.on_call = lambda k: rig.stop.set()
    result, _ = run(rig)
    assert result.outcome is O.STOPPED and farm.calls == []


# ---- The walk to stop 1 ----

def stop_1():
    return _ff2().rotation[0]


@pytest.mark.parametrize("legs, moves, result, walks", [
    ([L.REACHED], 1, None, 1),
    ([L.TIMED_OUT, L.REACHED], 1, None, 2),  # skills on the way took the first walk's time
    ([L.TIMED_OUT], 1, O.UNREACHED, 2),
    ([L.TIMED_OUT], 0, O.UNREACHED, 1),  # lost: the rotation's next leg ends the run if she is
    ([L.OFF_MAP], 1, O.UNREACHED, 1),
    ([L.STOPPED], 1, O.STOPPED, 1),
    ([L.LINK_DOWN], 1, O.LINK_DOWN, 1),
    ([L.BAD_MINIMAP], 1, O.BAD_MINIMAP, 1),
    ([L.TIMED_OUT, L.LINK_DOWN], 1, O.LINK_DOWN, 2),
])
def test_how_the_walk_to_stop_1_ends(rg, monkeypatch, legs, moves, result, walks):
    logged: list[str] = []
    rig = make(rg, monkeypatch, [OUT], legs=legs, leg_moves=moves, log=logged.append)
    assert rig.trip.walk_to(stop_1().minimap_position, 5, 6) is result
    assert rig.walker.calls == [(5, 6, None, stop_1())] * walks and logged == [] and rig.layer.calls == []


@pytest.mark.parametrize("walks", [0, 1])
def test_no_route_to_stop_1_farms_on(rg, monkeypatch, walks):
    """A rune without a route ends the run (H157); here only the wait at stop 1 is lost. Also when she was knocked off her
    way in the first walk: a second one would stand still for 20 s without a potion."""
    logged: list[str] = []
    rig = make(rg, monkeypatch, [OUT], legs=[L.TIMED_OUT], leg_moves=1, log=logged.append,
               no_route=[None] * walks + ["no path from (70, 60) to (9, 9)"])
    assert rig.trip.walk_to(stop_1().minimap_position, 5, 6) is O.UNREACHED
    assert logged == ["cannot walk to stop 1 from here: no path from (70, 60) to (9, 9); farming on"]
    assert len(rig.walker.calls) == walks and rig.walker.route_checks == [OUT] * (walks + 1)


@pytest.mark.parametrize("stop, result", [(True, O.STOPPED), (False, O.BAD_MINIMAP)])
def test_no_place_no_walk_to_stop_1(rg, monkeypatch, stop, result):
    logged: list[str] = []
    rig = make(rg, monkeypatch, ["no dot"], log=logged.append)
    if stop:
        rig.stop.set()
    assert rig.trip.walk_to(stop_1().minimap_position, 5, 6) is result and rig.walker.calls == []
    assert [text.startswith("minimap problem:") for text in logged] == [True] * (not stop)
