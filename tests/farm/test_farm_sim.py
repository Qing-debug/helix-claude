"""The parts of the farm simulator (DES-B2b 2.8, unit F5): the clock, the world, the board and the watches. Whole runs are
F6's."""

import dataclasses
import threading
from functools import partial

import numpy as np
import pytest
from fakes import active, kit
from returns.pipeline import is_successful
from returns.result import Failure, Success

from src.classes.kit import Role, SkillKind
from src.farm.farm_log import FarmLog
from src.farm.focus import FocusKeeper
from src.farm.plan import FarmPlan, StopPlan
from src.farm.run_end import take_final_look
from src.farm.safety import SafetyMonitor, StopCause, WatchRules
from src.farm.sim.clock import FarmClock
from src.farm.sim.link import FarmLink
from src.farm.sim.watches import READ_NS, SimFocus, SimHud, SimHuman, SimPlayers, SyncStop
from src.farm.sim.world import FarmParams, FarmWorld
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key, Step
from src.input.timing import TimingModel
from src.route.sim.link import SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimPlatform, SimTerrain, SimWorld

S = 1_000_000_000
MS = 1_000_000

STRIKE = dataclasses.replace(active("strike", role=Role.FILLER), key=Key.S)  # its lock: 0.9 s
FOX = dataclasses.replace(active("fox", SkillKind.KEEP_UP, cooldown_s=60, duration_s=50), key=Key.F)
ORDER = dataclasses.replace(active("order", cooldown_s=12, needs=("fox",)), key=Key.O)


def farm(*, face="right", points=4, seed=1, noise=NoiseConfig.off(), params=FarmParams(), **keys):
    """She stands at x 50 on a floor 200 px wide, at the only stop; its monsters lie 0 to 6.25 px ahead of `face`."""
    clock = FarmClock()
    floor = SimTerrain((200, 80), (SimPlatform("floor", False, ((0, 40), (200, 40))),))
    sim = SimWorld(floor, 20, 20, SimParams(), noise, np.random.default_rng(seed), (50, 40))
    stop = StopPlan(index=0, pos=(50, 40), attacks=1, face=face, place=(), spawn_points=points, move_attack=0.0)
    plan = FarmPlan("made_up.csv", "", (200, 80), "made_up", (stop,), None, (), None)
    world = FarmWorld(sim, clock, plan, kit(STRIKE, FOX, ORDER), params=params, **keys)
    return clock, world, FarmLink(world, clock)


def press(*keys: Key, ms: int = 100) -> list[Step]:
    """The keys go down one after the other within 20 ms and up in the other order after `ms`."""
    steps, mask = [], Key(0)
    for key in keys:
        mask |= key
        steps.append(Step(100, mask))
    for i, key in enumerate(reversed(keys)):
        mask &= ~key
        steps.append(Step(100 if i else ms * 10, mask))
    return steps


def watches(clock, world, link, tmp_path):
    """The real monitor and rules behind the simulated watches, started; a cause of a stop is in `safety.first()`."""
    safety = SafetyMonitor(FarmLog(), tmp_path)
    safety.use_clock(clock.now_ns)
    rules = WatchRules(safety)
    hud = SimHud(world, clock, on_state=rules.on_state, beat=partial(safety.beat, "hud-watch"))
    players = SimPlayers(world, clock, on_event=rules.on_presence, beat=partial(safety.beat, "watch"))
    human = SimHuman(world, clock, link, safety)
    hud.start(), players.start(), human.start()
    return safety, rules, hud, human


# --- the clock


def test_events_fire_in_order_at_their_time():
    clock, seen = FarmClock(start_ns=0), []

    def note(name):
        seen.append((name, clock.now_ns()))

    clock.every(4, lambda: note("every 4"))
    clock.at(8, lambda: note("at 8"))
    clock.at(5, lambda: (note("at 5"), clock.at(6, lambda: note("set by an event"))))
    clock.advance(9)
    assert seen == [("every 4", 4), ("at 5", 5), ("set by an event", 6), ("at 8", 8), ("every 4", 8)]
    assert clock.now_ns() == 9


def test_an_event_can_end_itself():
    clock, seen = FarmClock(start_ns=0), []

    def once():
        seen.append(clock.now_ns())
        clock.cancel(once)

    clock.every(3, once)
    clock.advance(10)
    assert seen == [3]


def test_an_event_may_not_advance():
    clock = FarmClock()
    clock.at(clock.now_ns() + 1, lambda: clock.sleep(1))
    with pytest.raises(RuntimeError):
        clock.sleep(2)
    clock.sleep(1)  # and the clock is not stuck afterwards


# --- the board


def test_schedule_in_the_lock_is_lost():
    clock, world, link = farm()
    assert is_successful(link.play(press(Key.S)))
    free_ns = clock.now_ns() + 900 * MS  # the lock of `active`
    clock.advance(free_ns - clock.now_ns() - 1)
    assert is_successful(link.play(press(Key.RIGHT)))  # the board does not know that the game ignores it
    assert (link.lost, world.sim.pos) == (1, (50, 40))
    clock, world, link = farm()
    link.play(press(Key.S))
    clock.advance(900 * MS)
    link.play(press(Key.RIGHT))
    assert link.lost == 0 and world.sim.pos[0] > 50


def test_release_all_aborts_the_running_schedule():
    clock, world, link = farm()
    clock.at(clock.now_ns() + 80 * MS, link.release_all)  # 50 ms after the 30 ms of the radio: Right and S are down
    assert link.play(press(Key.RIGHT, Key.S)) == Failure(InputError.ABORTED)
    assert (world.casts, link.steps_played) == ([], 2)
    link.release_all()  # with nothing playing it ends nothing
    assert is_successful(link.play(press(Key.S)))
    assert [cast.skill_id for cast in world.casts] == ["strike"]
    assert [keys for _, keys in link.sent] == [(Key.RIGHT, Key.S), (Key.S,)]


# --- the world


@pytest.mark.parametrize("ends_ns, refills_and_kills", [
    ((2 * S, 7_559_999_999, 15_119_999_999), [(0, 4), (0, 0), (1, 4)]),
    ((2 * S, 7_560_000_000, 15_120_000_000), [(0, 4), (1, 4), (2, 4)]),
])
def test_refill_at_multiples_of_7_56_s(ends_ns, refills_and_kills):
    clock, world, link = farm()
    for t_ns in ends_ns:
        clock.advance(t_ns - 140 * MS - clock.now_ns())  # the radio 30 ms, the key down after 10 ms and up after 100
        link.play(press(Key.S))
        assert clock.now_ns() == t_ns
    assert [(cast.refill, cast.kills) for cast in world.casts] == refills_and_kills
    assert all(cast.met == 4 for cast in world.casts)  # the places are there, with a monster or without


@pytest.mark.parametrize("face, key, met", [("right", Key.RIGHT, 4), ("right", Key.LEFT, 0), ("left", Key.LEFT, 4),
                                            ("left", Key.RIGHT, 0), (None, Key.RIGHT, 4)])
def test_wrong_facing_kills_nothing(face, key, met):
    _, world, link = farm(face=face)
    link.play(press(key, Key.S))
    assert (world.casts[0].met, world.casts[0].kills) == (met, met)


@pytest.mark.parametrize("face, turn", [("right", None), ("left", Key.LEFT)])
def test_an_attack_in_the_air_hits_where_she_is(face, turn):
    clock = FarmClock()
    terrain = SimTerrain((200, 80), (SimPlatform("top", True, ((0, 16), (200, 16))),
                                     SimPlatform("floor", False, ((0, 40), (200, 40)))))
    sim = SimWorld(terrain, 20, 20, SimParams(), NoiseConfig.off(), np.random.default_rng(1), (50, 16))
    stop = StopPlan(index=0, pos=(50, 40), attacks=1, face=face, place=(), spawn_points=4, move_attack=0.0)
    world = FarmWorld(sim, clock, FarmPlan("made_up.csv", "", (200, 80), "made_up", (stop,), None, (), None), kit(STRIKE))
    link = FarmLink(world, clock)
    link.play(press(Key.DOWN, Key.ALT))  # the fall takes 0.65 s
    if turn:
        link.play(press(turn))  # an arrow in the fall turns her and does not land her
    link.play(press(Key.S))
    assert world.casts[0].met == 0 and 16 < sim.position_at(clock.now_ns())[1] < 40  # and she goes on falling
    clock.sleep(1)
    link.play(press(Key.S))
    assert world.casts[1].met == 4


def test_another_player_counts_after_2_s():
    clock, world, _ = farm()
    began, seen = clock.now_ns(), []
    SimPlayers(world, clock, on_event=lambda event: seen.append((event.kind, (event.t_ns - began) / S))).start()
    world.other_player = True
    clock.at(began + 5 * S, lambda: setattr(world, "other_player", False))
    clock.sleep(10)
    assert seen == [("joined", 2.5), ("left", 7.0)]


def test_a_wasted_cast_does_nothing_and_says_why():
    clock, world, link = farm(params=FarmParams(mp_per_cast=0.3))
    link.play(press(Key.DOWN, Key.O))  # the fox is not out
    assert world.lock_until_ns == 0 and world.mp == 1.0
    for key, wait_s in ((Key.F, 0), (Key.O, 1), (Key.O, 1), (Key.F, 49), (Key.O, 0), (Key.S, 0), (Key.S, 1)):
        clock.sleep(wait_s)
        link.play(press(key))
    assert [(cast.skill_id, cast.wasted) for cast in world.casts] == [
        ("order", "needs"), ("fox", None), ("order", None), ("order", "cooldown"), ("fox", "cooldown"),
        ("order", "needs"), ("strike", None), ("strike", "mp")]


def test_hits_potions_and_levels():
    clock, world, link = farm(params=FarmParams(hits_per_s=2, hp_per_hit=0.1, exp_per_kill=0.3), hp_key=Key.H, mp_key=Key.M)
    world.mp = 0.5
    clock.sleep(2.4)  # 4 hits
    link.play(press(Key.H, ms=20))  # its end: 2.46 s; the potion: 2.96 s, after the hit at 2.5 s
    clock.sleep(0.49)
    assert world.hp == pytest.approx(0.5)
    clock.sleep(0.01)
    assert world.hp == pytest.approx(0.9)
    link.play(press(Key.M))
    clock.sleep(0.5)
    assert world.mp == pytest.approx(0.9)
    link.play(press(Key.S))
    assert (world.level, world.exp) == (51, pytest.approx(0.2))  # four kills of 0.3
    clock.sleep(1)  # the lock of the strike
    world.hp = 0.0
    link.play(press(Key.H))
    assert link.lost == 0
    clock.sleep(0.5)
    assert world.hp == 0.0  # the dead do not drink


def test_first_move_is_the_first_of_3_px():
    clock, world, link = farm()
    link.play(press(Key.RIGHT, ms=200))  # 12.5 px a second: 2.5 px
    assert world.first_move_ns is None
    link.play(press(Key.RIGHT, ms=280))
    assert world.first_move_ns == clock.now_ns()


def test_same_script_same_world():
    def run(seed):
        clock, world, link = farm(seed=seed, noise=NoiseConfig(no_op_p=0.2, overshoot_p=0.3, knockback_p=0.2),
                                  params=FarmParams(hits_per_s=3, mp_per_cast=0.05), hp_key=Key.H, mp_key=Key.M)
        states = []
        hud = SimHud(world, clock, on_state=states.append, beat=lambda: None)
        hud.start()
        clock.at(20 * S + 60 * MS, link.release_all)
        script = np.random.default_rng(5)  # the same schedules for every seed of the world
        keys = [(Key.RIGHT,), (Key.LEFT,), (Key.S,), (Key.F,), (Key.DOWN, Key.O), (Key.H,), (Key.M,)]
        for _ in range(60):
            link.play(press(*keys[script.integers(len(keys))], ms=int(script.integers(60, 400))))
            clock.sleep(float(script.uniform(0, 1)))
        return states, world.casts, link.lost, link.sent, link.steps_played, world.sim.effects

    first, second = run(1), run(1)
    assert first == second
    assert first[2] > 0 and any(cast.kills for cast in first[1])  # there is something to compare
    assert run(2)[5] != first[5]


# --- the watches


def test_wait_newer_advances_only_on_the_run_thread():
    clock, world, link = farm()
    began = clock.now_ns()
    hud = SimHud(world, clock, on_state=lambda state: None, beat=lambda: None)
    hud.start()
    first = hud.wait_newer(0, 5.0)
    assert first is not None and first.t_ns == began + 200 * MS
    read_ns = clock.now_ns()
    assert read_ns == first.t_ns + READ_NS  # reading takes time: it shows the past
    assert hud.wait_newer(0, 5.0) is first and clock.now_ns() == read_ns  # it is there already: no wait
    assert hud.wait_newer(first.t_ns, 0.05) is None and clock.now_ns() == read_ns + 50 * MS

    world.edit = lambda state: None  # no picture comes any more
    assert hud.wait_newer(first.t_ns, 3.0) is None and clock.now_ns() == read_ns + 3_050 * MS


def test_recorder_thread_does_not_move_the_clock():
    clock, world, _ = farm()
    hud = SimHud(world, clock, on_state=lambda state: None, beat=lambda: None)
    hud.start()
    clock.sleep(1)
    before, answers = clock.now_ns(), []
    thread = threading.Thread(target=lambda: answers.append(hud.wait_newer(0, 10.0)), daemon=True)
    thread.start()
    thread.join(5)
    assert (answers, clock.now_ns()) == ([None], before)


def test_the_final_look_ends_also_after_the_watch_was_stopped(tmp_path):
    clock, world, _ = farm()
    hud = SimHud(world, clock, on_state=lambda state: None, beat=lambda: None)
    hud.start()
    clock.sleep(1)
    began = clock.now_ns()
    look = take_final_look(hud, tmp_path, now_ns=clock.now_ns)
    assert look.clear and look.pictures >= 9
    hud.stop()
    look = take_final_look(hud, tmp_path, now_ns=clock.now_ns)
    assert not look.clear and look.pictures == 0
    assert clock.now_ns() <= began + 6 * S


def set_world(**fields):
    return lambda world: [setattr(world, name, value) for name, value in fields.items()]


@pytest.mark.parametrize("change, cause", [
    (set_world(other_player=True), StopCause.OTHER_PLAYER),
    (set_world(person_at_pc=True), StopCause.HUMAN_INPUT),
    (set_world(hp=0.0), StopCause.DIED),
    (set_world(title_active=False), StopCause.FOCUS_LOST),
    (set_world(edit=lambda state: None), StopCause.HUD_UNREADABLE),
])
def test_what_a_script_changes_ends_the_run_by_its_cause(change, cause, tmp_path):
    clock, world, link = farm()
    safety, rules, _, _ = watches(clock, world, link, tmp_path)
    stops = []
    safety.bind(stops.append)
    clock.sleep(1)
    rules.focus_pass(False)
    assert safety.arm() is None
    clock.sleep(10)
    assert stops == []
    change(world)
    clock.sleep(30)
    assert stops == [cause.reason]


def test_board_events_count_the_played_steps(tmp_path):
    """The real `FocusKeeper` proves on the simulator that the keys arrive; one that hears nothing refuses the run."""
    def focus(deaf):
        clock, world, link = farm()
        _, rules, hud, human = watches(clock, world, link, tmp_path)
        clock.sleep(1)
        layer = InputLayer(link, TimingModel(np.random.default_rng(3)))
        positions = SimPositionSource(world.sim, clock, 0.0, np.random.default_rng(4))
        keeper = FocusKeeper(layer, hud, rules, positions, lambda: False, clock=clock, log=lambda text, error: None,
                             board_events=(lambda: 0) if deaf else human.board_events)
        return keeper.bring_to_front("auto"), human.board_events(), link

    answer, heard, link = focus(deaf=False)
    assert answer == Success(None)
    assert heard == 2 * len(link.sent) > 0 and {keys for _, keys in link.sent} == {(Key.RIGHT,), (Key.LEFT,)}
    assert not is_successful(focus(deaf=True)[0])


def test_sim_focus(tmp_path):
    clock, world, link = farm()
    safety, rules, hud, _ = watches(clock, world, link, tmp_path)
    stops = []
    safety.bind(stops.append)
    world.title_active = False
    keeper = SimFocus(world, None, hud, rules, None, lambda: False, clock=clock)
    assert not is_successful(keeper.bring_to_front("manual"))
    assert keeper.bring_to_front("auto") == Success(None)
    clock.sleep(1)
    assert safety.arm() is None
    world.title_active = False
    clock.sleep(10)
    assert stops == [StopCause.FOCUS_LOST.reason]  # the rule is on after the pass


def test_sync_stop_stamps_with_the_simulated_clock():
    clock, _, link = farm()
    stopped = []
    stop = partial(SyncStop, clock)(lambda: stopped.append((stop.trigger_source, stop.trigger_ns, link.release_all())),
                                    log=print)
    assert is_successful(stop.start())
    asked_ns = clock.now_ns() + 60 * MS
    clock.at(asked_ns, lambda: stop.trigger("timer"))
    clock.at(asked_ns + 1, lambda: stop.trigger("hotkey"))
    assert link.play(press(Key.RIGHT)) == Failure(InputError.ABORTED)  # `on_stop` ran within the schedule
    assert [(source, t_ns) for source, t_ns, _ in stopped] == [("timer", asked_ns)]
    stop.close()
    after = SyncStop(clock, lambda: stopped.append("closed"))
    after.close()
    after.trigger()
    assert len(stopped) == 1
