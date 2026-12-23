"""Tests for where the rune trip presses the interact key and how long it waits between rounds, in
src/rune_solver/trip.py (full-bot spec DES-B5a 2.6 and 2.7, build unit U4b): the reach of 7.5 px (H165), the height
offset of 1 px (H166), the walk to the rune's exact spot after an interact key that opened no panel, and the two waits
(H193). The numbers are written out here on purpose, so a changed default fails a test. The rig is test_trip.py's, with
scripted attempts; the last test walks on the simulator.

The rune's icon is at (90, 56) on Fossil Foundry 2's floor (line y 60): the character's dot belongs 1 px below it and
the read 3 px below the dot, so its ground point is (90, 60).
"""

import threading

import numpy as np
import pytest
from rune_fakes import FakeClock, FakeWatch, ScriptedAttempts, attempt_result
from test_trip import (KEYS_1, POLL_NS, READ_1, RUNE, HookSink, O, Rig, S, _ff2, kept, make, run, sighting, tried,
                       trip_map)

import src.rune_solver.trip as trip_module
from src.input.input_layer import InputLayer
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.leg_log import LegOutcome
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld
from src.route.walker import WalkerConfig
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.trip import RuneTrip, ground_point

ICON = (90, 56)
SPOT = (90, 60)  # its ground point
NEAR = (85, 60)  # 5 px left of it: in reach, but not the exact spot

BOX = (100, 100, 300, 140)
NO_PANEL = attempt_result(O.NO_PANEL, t_space_ns=0)  # the interact key went out and no panel came
REFUSED = attempt_result(O.NO_PANEL, detail="interact key refused: REJECTED")  # it did not go out (H154)
WRONG_COUNT = attempt_result(O.BAD_READ, t_space_ns=0, read=READ_1[:3], panel_xyxy=BOX)  # a panel, not read
IGNORED = attempt_result(O.ARROWS_IGNORED, detail="arrow keys: rejected", t_space_ns=0, read=READ_1, panel_xyxy=BOX)
UNKNOWN = tried(READ_1, KEYS_1, O.UNKNOWN)
FAIL = tried(READ_1, KEYS_1, O.FAILED)
SOLVE = tried(READ_1, KEYS_1, O.SOLVED)


@pytest.fixture(scope="module")
def rg() -> RouteGraph:
    return _ff2().rg


def rig_at(rg, monkeypatch, reads, attempts, **kwargs) -> Rig:
    return make(rg, monkeypatch, reads, attempts, rune_pos=kwargs.pop("rune_pos", ICON), **kwargs)


def walks(rig: Rig) -> list[tuple]:
    return [args for name, args, _ in rig.layer.calls if name == "walk"]


# ---- The waits (2.7) ----

@pytest.mark.parametrize("first", [FAIL, UNKNOWN, NO_PANEL, WRONG_COUNT, IGNORED],
                         ids=["failed", "unknown", "no_panel", "bad_read", "arrows_ignored"])
def test_wait_is_2_s_after_the_interact_key(rg, monkeypatch, first):
    rig = rig_at(rg, monkeypatch, [SPOT], [first, SOLVE])
    _, records = run(rig, ICON)
    assert len(records) == 2
    assert 2 * S <= records[1].start_ns - records[0].end_ns < 2 * S + POLL_NS


def test_wait_is_half_a_second_when_not_reached(rg, monkeypatch):
    """No key opened a panel or could have, so nothing in the game has to pass: a walk that did not get there, and an
    interact key the board refused."""
    rig = rig_at(rg, monkeypatch, [(60, 60)], [REFUSED, SOLVE], legs=[LegOutcome.TIMED_OUT, LegOutcome.REACHED],
                 leg_moves=3)
    rig.walker.on_call = lambda k: rig.positions.set([SPOT]) if k == 2 else None
    _, records = run(rig, ICON)
    assert [rec.outcome for rec in records] == [O.UNREACHED, O.NO_PANEL, O.SOLVED]
    for before, after in zip(records, records[1:]):
        assert S // 2 <= after.start_ns - before.end_ns < S // 2 + POLL_NS


@pytest.mark.parametrize("then", ["stop", "gone"])
def test_the_half_second_wait_still_sees_a_stop_and_a_gone_rune(rg, monkeypatch, then):
    def on_write(rec):
        if rec.attempt != 1:
            return
        if then == "stop":
            rig.clock.alarm_ns = rec.end_ns + S // 5
        else:
            rig.watch.add(rec.end_ns + S // 5, sighting(pos=ICON, present=False, looks_absent=rig.watch.absent_looks))

    rig = rig_at(rg, monkeypatch, [SPOT], [REFUSED, SOLVE], on_write=on_write)
    result, records = run(rig, ICON)
    assert result.outcome is (O.STOPPED if then == "stop" else O.RUNE_GONE)
    assert len(records) == 2 and records[1].start_ns - records[0].end_ns < S // 2
    assert len(rig.attempts.attempts) == 1


# ---- Reach and height (H165, H166) ----

@pytest.mark.parametrize("dx", [-7, 7])
def test_presses_at_7_px_without_walking(rg, monkeypatch, dx):
    read = (SPOT[0] + dx, SPOT[1])
    rig = rig_at(rg, monkeypatch, [read], [SOLVE])
    _, (rec,) = run(rig, ICON)
    assert (rec.outcome, rec.char_pos) == (O.SOLVED, read)
    assert rig.walker.calls == [] and rig.layer.calls == []


@pytest.mark.parametrize("dx", [-8, 8])
def test_walks_from_8_px(rg, monkeypatch, dx):
    rig = rig_at(rg, monkeypatch, [(SPOT[0] + dx, SPOT[1])], [SOLVE])
    rig.walker.on_call = lambda k: rig.positions.set([SPOT])
    _, (rec,) = run(rig, ICON)
    assert (rec.outcome, rec.char_pos) == (O.SOLVED, SPOT)
    assert len(rig.walker.calls) == 1


def test_height_2_px_off_passes_and_5_does_not(rg, monkeypatch):
    """The dot belongs 1 px below the icon. She stands on the floor (dot at y 57): 3 px and 1 px above the icon pass
    or are 2 px off, 6 px below it is 5 px off."""
    rig = rig_at(rg, monkeypatch, [SPOT], [SOLVE], rune_pos=(90, 58))  # the dot is 1 px above the icon
    _, (rec,) = run(rig, (90, 58))
    assert rec.outcome is O.SOLVED
    rig = rig_at(rg, monkeypatch, [SPOT], [SOLVE], rune_pos=(90, 51),  # the dot is 6 px below the icon
                 on_write=lambda rec: rig.stop.set())
    _, records = run(rig, (90, 51))
    assert (records[0].outcome, records[0].detail) == (O.UNREACHED, "in reach on x, |dy| = 5 > same_platform_px")
    assert rig.attempts.attempts == [] and walks(rig) == []


def test_the_measured_height_is_said_once_per_rune(rg, monkeypatch):
    """So a wrong `rune_dy_px` is seen: the number in the line is the dot's y minus the icon's, what the setting
    means. Once for each rune number, in its later rounds and in its later trips too."""
    lines: list[str] = []
    high = (90, 51)
    rig = rig_at(rg, monkeypatch, [SPOT], [], rune_pos=high, log=lines.append,
                 on_write=lambda rec: rig.stop.set() if len(rig.sink.attempts) % 3 == 0 else None)
    for rune, said in ((RUNE, 1), (RUNE, 1), (RUNE + 1, 2)):
        rig.stop.clear()
        rig.watch.add(rig.clock.now, sighting(rune, high))
        rig.trip.run(sighting(rune, high), 1, 2)
        if "rune 4 is rune 3 again (same place)" in lines:  # the number is new, the rune is not (DES-B5b 2.2)
            lines.remove("rune 4 is rune 3 again (same place)")
        assert len(lines) == said, lines
    assert lines[0] == ("rune 3 at (90, 51): the character stands close enough sideways, but not in height, so the "
                        "interact key is not pressed. Its dot on the minimap is at y 57, 6 px below the centre of the "
                        "rune's icon; the bot expects 1 px below (rune_dy_px, now 1) and allows 3 px either way. If "
                        "this comes at every rune, rune_dy_px is wrong: 6 is the value measured here.")
    assert lines[1].startswith("rune 4 at (90, 51): ")


# ---- The exact spot after a missed press (2.6) ----

def test_no_panel_walks_to_the_exact_spot_then_presses(rg, monkeypatch):
    """5 px off is in reach, so the first press comes from there. It opens no panel, so the next one comes from the
    rune's own x: a walk_leg to the rune's node, then the short walk for the 3 px it left, which is in reach too."""
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE])
    rig.walker.on_call = lambda k: rig.positions.set([(87, 60)])
    rig.layer.on_call = lambda name, args: rig.positions.set([SPOT]) if name == "walk" else None
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, NEAR), (O.SOLVED, SPOT)]
    assert [call[3].minimap_position for call in rig.walker.calls] == [SPOT]
    assert walks(rig) == [(Key.RIGHT, 240.0)]  # 3 px at 12.5 px/s


@pytest.mark.parametrize("dx, walked", [(-2, 0), (2, 0), (-3, 1), (3, 1)])
def test_the_exact_spot_is_2_px_wide_on_each_side(rg, monkeypatch, dx, walked):
    rig = rig_at(rg, monkeypatch, [(SPOT[0] + dx, SPOT[1])], [NO_PANEL, SOLVE])
    rig.walker.on_call = lambda k: rig.positions.set([SPOT])
    run(rig, ICON)
    assert len(rig.walker.calls) == walked


def test_exact_not_reached_presses_from_reach(rg, monkeypatch):
    """Five short walks that do not move her: she presses from where she is, because that is in reach, and the key's
    stimulus is the approach's last read. A round is not lost over it."""
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, NEAR), (O.SOLVED, NEAR)]
    assert walks(rig) == [(Key.RIGHT, 400.0)] * 5
    assert rig.layer.times[-1] < rig.attempts.attempts[1]["t_arrived_ns"] <= records[1].end_ns


def test_exact_not_reached_and_out_of_reach_is_unreached(rg, monkeypatch):
    """The same five walks, but the last read is 9 px off: `UNREACHED`, as without the exact spot."""
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE], on_write=lambda rec: rig.stop.set()
                 if rec.attempt == 2 else None)
    rig.walker.on_call = lambda k: rig.positions.set([(81, 60)])
    _, records = run(rig, ICON)
    assert records[1].outcome is O.UNREACHED
    assert records[1].detail == "not in reach after 5 walks: char (81, 60), rune (90, 56)"


def test_no_route_to_the_exact_spot_presses_from_reach(rg, monkeypatch):
    """She stands in reach where the map has no way to the rune's own spot. A press from there needs no route, so the
    exact spot must not end the run `NO_ROUTE` (which it does from out of reach)."""
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE], no_route=["no path from (85, 60) to (90, 60)"])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, NEAR), (O.SOLVED, NEAR)]
    assert rig.walker.route_checks == [NEAR] and rig.walker.calls == []


@pytest.mark.parametrize("leg", [LegOutcome.REACHED, LegOutcome.TIMED_OUT], ids=["pushed_off", "timed_out"])
def test_no_route_during_the_walk_to_the_exact_spot_presses_from_reach(rg, monkeypatch, leg):
    """The same after the approach has begun: the route was there, and the read after its walk_leg is in reach (4 px
    left, 3 px high) but on no platform of the rune's, or the walk ran out of time; from there the map has no way."""
    beside = (86, 57)
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE], legs=[leg], leg_moves=3,
                 no_route=[None, "no path from (86, 57) to (90, 60)"])
    monkeypatch.setattr(trip_module.Approach, "_platform", lambda self, pos: None if pos == beside else self._walker.tg.platform)
    monkeypatch.setattr(trip_module.Approach, "_standing_platform", lambda self, pos: None)
    rig.walker.on_call = lambda k: rig.positions.set([beside])
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [(O.NO_PANEL, NEAR), (O.SOLVED, beside)]
    assert rig.walker.route_checks == [NEAR, beside] and len(rig.walker.calls) == 1
    assert rig.attempts.attempts[1]["t_arrived_ns"] <= records[1].end_ns


def test_exact_lasts_until_a_panel_opened(rg, monkeypatch):
    """Rounds that open no panel keep it: a second miss, a walk that did not arrive, a refused key. A panel ends it,
    also one that could not be read: then 5 px off is good enough again."""
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, NO_PANEL, REFUSED, WRONG_COUNT, SOLVE],
                 legs=[LegOutcome.REACHED, LegOutcome.TIMED_OUT, LegOutcome.REACHED], leg_moves=3)
    rig.walker.on_call = lambda k: rig.positions.set([SPOT] if k != 2 else [NEAR])
    rig.sink.on_write = lambda rec: rig.positions.set([NEAR])  # knocked 5 px to the left after every round
    _, records = run(rig, ICON)
    assert [(rec.outcome, rec.char_pos) for rec in records] == [
        (O.NO_PANEL, NEAR), (O.NO_PANEL, SPOT), (O.UNREACHED, NEAR), (O.NO_PANEL, SPOT), (O.BAD_READ, SPOT),
        (O.SOLVED, NEAR)]


@pytest.mark.parametrize("first", [FAIL, WRONG_COUNT, REFUSED, attempt_result(O.BAD_READ, t_space_ns=0)],
                         ids=["failed", "bad_read", "interact_key_refused", "model_error"])
def test_only_a_sent_key_with_no_panel_asks_for_the_exact_spot(rg, monkeypatch, first):
    rig = rig_at(rg, monkeypatch, [NEAR], [first, SOLVE])
    _, records = run(rig, ICON)
    assert records[1].char_pos == NEAR and rig.walker.calls == []


def test_a_new_trip_starts_without_the_exact_spot(rg, monkeypatch):
    rig = rig_at(rg, monkeypatch, [NEAR], [NO_PANEL, SOLVE], on_write=lambda rec: rig.stop.set())
    run(rig, ICON)
    rig.stop.clear()
    rig.trip.run(sighting(pos=ICON), 1, 2)
    assert rig.walker.calls == [] and rig.sink.attempts[-1].char_pos == NEAR


@pytest.mark.parametrize("start", [(84, 60), (97, 60)])
def test_sim_the_second_press_comes_from_the_exact_spot(monkeypatch, start):
    """The real walker and the real short walks on the simulator: the first press comes from the start, 6 px left or
    7 px right of the rune's spot, the second from within 2 px of it."""
    ff2 = _ff2()
    params = SimParams()
    world = SimWorld(ff2.terrain, ff2.rg.reach_h, ff2.rg.reach_v, params, NoiseConfig.off(), np.random.default_rng(1),
                     start)
    clock = SimClock()
    layer = InputLayer(SimLink(world, clock, params), TimingModel(np.random.default_rng(2001)))
    positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1001))
    tm = trip_map(ff2.rg, rng=np.random.default_rng(3001), config=WalkerConfig(use_stimulus=False, leg_timeout_s=60.0))
    scripted = ScriptedAttempts([NO_PANEL, SOLVE]).install(monkeypatch, trip_module)
    at: list[tuple[float, float]] = []
    scripted.on_attempt = lambda k: at.append(world.pos)
    sink = HookSink()
    watch = FakeWatch(FakeClock(), [(0, sighting(pos=ICON))])  # its own clock: the one entry is always due
    trip = RuneTrip(tm, layer, positions, object(), watch, object(), object(),  # pyright: ignore[reportArgumentType]
                    object(), object(), object(), clock, sink, threading.Event(), use_stimulus=False)  # pyright: ignore[reportArgumentType]
    kept(trip.run(sighting(pos=ICON), 1, 2), sink.attempts)
    assert ground_point(ICON, RuneParams()) == SPOT
    assert at[0] == start
    assert abs(round(at[1][0]) - SPOT[0]) <= 2 and round(at[1][1]) == SPOT[1]
