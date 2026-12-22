"""The walker's two hooks for the farming engine (full bot, design 2.2, DES-B2a 2.1, unit E1): `between_moves`, asked
before each planned move, and `next_rotation`, asked right after each `between_legs` call.

Two rigs: `_scripted` (a `SimClock`, a source that reads what a script says and a layer that moves nothing, from
`test_walker_standing` and `test_walker_rope`) for the times, and `_sim` (the simulated world under a real
`InputLayer`) for whole laps. A hook acts or holds by moving the clock. That a walker with both hooks `None` makes the
same calls as before is what `test_walker_trace.py`'s digests say.
"""

from dataclasses import fields
from types import SimpleNamespace

import numpy as np
import pytest
from returns.result import Failure, Success
from test_walker_rope import FLOOR_RIGHT, RIGHT_ROPE_READ, ZONES, RopeLayer
from test_walker_standing import CSV, FIXTURES, Rec, S, ScriptedSource, _load, steps

from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.timing import TimingModel
from src.route import walker as walker_module
from src.route.bad_picture import BAD_PICTURE_STOP_S
from src.route.leg_log import LapRecord, LegOutcome, MemorySink, lap_to_json
from src.route.params import MovementParams
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import (
    HOOK_LEG_CAP_S,
    STALE,
    BetweenLegs,
    BetweenMoves,
    HookDid,
    LapStep,
    RouteWalker,
    RunSummary,
    WalkerConfig,
)

FLOOR_MID = (82, 60)          # rotation[1]; FLOOR_RIGHT is rotation[0]
NO_STOP = (95, 60)            # on the floor, no stop of the rotation and outside every rope zone
OFF_THE_LINE = (82, 55)       # over the floor: `attach` cannot place it, the still rule snaps it to FLOOR_MID
PLACED_ROPE_READ = (106, 44)  # on the right rope, within 3 px of the mid-right platform: the map places it (C10)
PARAMS = MovementParams()
PASS_S = PARAMS.min_settle_s + PARAMS.poll_s   # what one move takes in the scripted rig: its settle


@pytest.fixture(scope="module")
def ff2():
    return _load(CSV)


class Asked:
    """A `between_moves` hook that keeps every event; `answer(ev, number)` gives what it did (default: NOTHING)."""

    def __init__(self, answer=lambda ev, number: HookDid.NOTHING):
        self.events, self.answer = [], answer

    def __call__(self, ev):
        self.events.append(ev)
        return self.answer(ev, len(self.events) - 1)


class RefusingLayer(RopeLayer):
    """A `RopeLayer` that refuses its first two plays (the link takes no key, but it is not down)."""

    def _play(self, kind):
        if len(self.plays) < 2:
            self.plays.append((self.clock.now_ns(), "refused"))
            return Failure(InputError.WRITE_FAILED)
        return super()._play(kind)


def _once_per_move(clock_of, seconds, did):
    """The engine's rule (one attack per planned move): act or hold once per (lap, leg, moves_sent), else NOTHING."""
    asked = set()

    def answer(ev, number):
        if (ev.lap, ev.leg, ev.moves_sent) in asked:
            return HookDid.NOTHING
        asked.add((ev.lap, ev.leg, ev.moves_sent))
        clock_of().sleep(seconds)
        return did

    return answer


def _scripted(world, fn, *, layer_of=RopeLayer, leg_timeout_s=20.0, **config):
    clock = SimClock()
    source, layer = ScriptedSource(clock, fn), layer_of(clock)
    rec, lines, sink = Rec(), [], MemorySink()
    walker = RouteWalker(world.rg, world.rotation, layer, source, clock, sink, np.random.default_rng(0),
                         WalkerConfig(use_stimulus=False, leg_timeout_s=leg_timeout_s, **config),
                         observer=rec, log=lines.append, ropes=ZONES)
    return SimpleNamespace(walker=walker, clock=clock, source=source, layer=layer, rec=rec, lines=lines, sink=sink)


def _sim(world, start, *, noise=None, max_laps=2, **config):
    clock = SimClock()
    sim_world = SimWorld(load_terrain(FIXTURES / "ff2_terrain.json").unwrap(), world.rg.reach_h, world.rg.reach_v,
                         SimParams(), NoiseConfig.off() if noise is None else noise, np.random.default_rng(1), start)
    link, sink = SimLink(sim_world, clock, SimParams()), MemorySink()
    positions = SimPositionSource(sim_world, clock, miss_p=0, rng=np.random.default_rng(2))
    walker = RouteWalker(world.rg, world.rotation, InputLayer(link, TimingModel(np.random.default_rng(3))), positions,
                         clock, sink, np.random.default_rng(0),
                         WalkerConfig(use_stimulus=False, leg_timeout_s=120.0, max_laps=max_laps, **config))
    return SimpleNamespace(walker=walker, clock=clock, link=link, sink=sink)


def _leg(world, rig, dst_xy, lap=1, leg=0):
    return rig.walker.walk_leg(lap, leg, None, world.nodes[dst_xy])


def _took_s(record):
    return (record.end_ns - record.start_ns) / S


def _labels(rig):
    return [(r.lap, r.leg) for r in rig.sink.legs]


def _laps(rig):
    return [(r.lap, r.legs, r.all_reached, r.cut) for r in rig.sink.laps]


def _restart_at(*labels):
    return lambda ev: LapStep.RESTART if (ev.lap, ev.leg) in labels else LapStep.GO_ON


# --- between_moves: when it is asked, and with what --------------------------------------------------------------


def test_hook_none_changes_nothing(ff2):
    assert [f.name for f in fields(WalkerConfig)][-2:] == ["between_moves", "next_rotation"]
    assert WalkerConfig().between_moves is None and WalkerConfig().next_rotation is None
    # the trace test writes both reprs into every pinned digest
    assert repr(WalkerConfig(between_moves=print, next_rotation=print)) == repr(WalkerConfig())
    assert repr(LapRecord(1, 2, 3, 4, True, True)) == \
        "LapRecord(lap=1, start_ns=2, end_ns=3, legs=4, all_reached=True)"
    # and no lap line changes: `cut` is False in every lap of a walker that has no hook
    rig = _sim(ff2, FLOOR_RIGHT)
    rig.walker.run()
    assert [lap.cut for lap in rig.sink.laps] == [False, False]


def test_nothing_sends_the_same_moves(ff2):
    hook = Asked()
    hooked = _sim(ff2, FLOOR_MID, noise=NoiseConfig(), max_laps=5, between_moves=hook,
                  between_legs=lambda ev: None, next_rotation=lambda ev: LapStep.GO_ON)
    plain = _sim(ff2, FLOOR_MID, noise=NoiseConfig(), max_laps=5)

    assert hooked.walker.run() == plain.walker.run()

    assert hooked.sink.legs == plain.sink.legs and hooked.sink.laps == plain.sink.laps
    assert hooked.link.plays == plain.link.plays == len(hook.events)
    assert hooked.clock.now_ns() == plain.clock.now_ns()


def test_acted_replans_and_sends_no_move(ff2):
    asked, plays = set(), []

    def once_per_move(ev, number):
        plays.append(rig.link.plays)
        if (ev.lap, ev.leg, ev.moves_sent) in asked:
            return HookDid.NOTHING
        asked.add((ev.lap, ev.leg, ev.moves_sent))
        rig.clock.sleep(0.9)
        return HookDid.ACTED

    hook = Asked(once_per_move)
    rig = _sim(ff2, FLOOR_MID, between_moves=hook)
    plain = _sim(ff2, FLOOR_MID)

    assert rig.walker.run() == plain.walker.run()

    acted, then = hook.events[::2], hook.events[1::2]
    assert len(acted) == len(then) == plain.link.plays == rig.link.plays
    assert plays[::2] == plays[1::2]                      # no move went out between an ACTED and the next question
    for first, second in zip(acted, then):                # read again and planned again: here the same move
        assert second.read_ns >= first.read_ns + round(0.9 * S)
        assert (second.pos, second.next_move) == (first.pos, first.next_move)
    moves = [[(m.pos, m.kind, m.direction, m.walk_ms, m.settled) for m in leg.moves] for leg in rig.sink.legs]
    assert moves == [[(m.pos, m.kind, m.direction, m.walk_ms, m.settled) for m in leg.moves]
                     for leg in plain.sink.legs]


def test_called_with_lap_leg_and_successful_sends(ff2):
    hook = Asked()
    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), layer_of=RefusingLayer, leg_timeout_s=1.0, between_moves=hook)

    record = _leg(ff2, rig, FLOOR_RIGHT, lap=4, leg=3)
    first_leg = list(hook.events)
    _leg(ff2, rig, FLOOR_RIGHT, lap=4, leg=4)

    assert [m.input for m in record.moves[:3]] == ["WRITE_FAILED", "WRITE_FAILED", "ok"]
    # the two refused sends do not count, and neither do the moves of the leg before
    assert [ev.moves_sent for ev in first_leg] == [0, 0, 0, *range(1, len(first_leg) - 2)] and len(first_leg) > 4
    assert {(ev.lap, ev.leg) for ev in first_leg} == {(4, 3)}
    assert (hook.events[len(first_leg)].leg, hook.events[len(first_leg)].moves_sent) == (4, 0)
    # each event names the read the move was planned from and the move that went out after it
    planned = [(e[1], e[2], e[3], e[4], e[5]) for e in rig.rec.of("planned")]
    assert planned == [(ev.read_ns, ev.pos, ev.next_move.kind.value, ev.next_move.direction.name, ev.next_move.walk_ms)
                       for ev in hook.events]


def test_settled_is_false_before_the_first_move_and_after_a_settle_that_timed_out(ff2):
    restless, reads = [False], []

    def fn(elapsed_ns):
        reads.append(elapsed_ns)
        return Success((82 + len(reads) % 2, 60) if restless[0] else FLOOR_MID)

    def answer(ev, number):
        restless[0] = number == 2                         # the settle after the third move never sees two equal reads
        return HookDid.NOTHING

    hook = Asked(answer)
    rig = _scripted(ff2, fn, leg_timeout_s=4.0, between_moves=hook)
    _leg(ff2, rig, FLOOR_RIGHT)
    first_leg = [ev.settled for ev in hook.events]
    assert first_leg[:3] == [False, True, True]
    waited_s = (hook.events[3].read_ns - hook.events[2].read_ns) / S
    assert waited_s >= PARAMS.settle_timeout_s            # the settle ran out of time
    assert first_leg[3:] == [False] + [True] * (len(first_leg) - 4) and len(first_leg) > 5

    _leg(ff2, rig, FLOOR_RIGHT)                           # a new leg's first question: about the last leg's last settle
    assert hook.events[len(first_leg)].settled is True


def test_not_called_on_a_rope_move_and_rope_tries_unchanged(ff2):
    hook = Asked(lambda ev, number: HookDid.ACTED)
    rig = _scripted(ff2, steps((0, Success(RIGHT_ROPE_READ))), between_moves=hook)

    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.OFF_MAP
    assert rig.layer.keys == [("teleport", "UP"), ("teleport", "UP"), ("jump_off", "RIGHT")]
    assert hook.events == []


def test_on_a_placed_rope_read_only_the_planners_moves_are_asked_about(ff2):
    hook = Asked()
    rig = _scripted(ff2, steps((0, Success(PLACED_ROPE_READ))), leg_timeout_s=5.0, between_moves=hook)
    plain = _scripted(ff2, steps((0, Success(PLACED_ROPE_READ))), leg_timeout_s=5.0)

    _leg(ff2, rig, FLOOR_RIGHT)
    _leg(ff2, plain, FLOOR_RIGHT)

    planned = rig.rec.of("planned")
    rope_moves = [e for e in planned if e[7] is None]
    assert rope_moves and rig.layer.plays == plain.layer.plays
    assert [ev.read_ns for ev in hook.events] == [e[1] for e in planned if e[7] is not None]


@pytest.mark.parametrize("did", [HookDid.ACTED, HookDid.HELD])
def test_the_planners_move_still_goes_out_after_a_used_up_rope_order(ff2, did):
    """The read never changes, so each planner's move is a no-op on the rope and the rope's order follows it. A hook that
    acts before the planner's move must only put it off: the moves are those of a walk with no hook, in the same order."""
    def sent(rig):
        return [(e[3], e[4], "rope" if e[7] is None else "planner") for e in rig.rec.of("planned")]

    hook = Asked(_once_per_move(lambda: rig.clock, 1.3, did))
    rig = _scripted(ff2, steps((0, Success(PLACED_ROPE_READ))), between_moves=hook)
    plain = _scripted(ff2, steps((0, Success(PLACED_ROPE_READ))))
    _leg(ff2, rig, FLOOR_RIGHT)
    _leg(ff2, plain, FLOOR_RIGHT)

    moves = sent(rig)
    assert moves == sent(plain)[:len(moves)]
    planners = [move for move in moves if move[2] == "planner"]
    assert len(planners) >= 10 and len(moves) > 3 * len(planners)
    assert len({(ev.lap, ev.leg, ev.moves_sent) for ev in hook.events}) - len(planners) in (0, 1)   # 1: the leg's end


@pytest.mark.parametrize("did", [HookDid.ACTED, HookDid.HELD])
def test_a_character_back_on_the_old_read_after_the_hook_is_not_a_move_that_did_nothing(ff2, did):
    """The first move leaves the rope's read; a knockback during the hook puts the character on it again. That says
    nothing about the move, so the planner's next move goes out and no rope move."""
    knocked = []

    def answer(ev, number):
        if ev.moves_sent != 1 or knocked:
            return HookDid.NOTHING
        rig.clock.sleep(2.0)
        knocked.append(rig.clock.now_ns())
        return did

    def fn(elapsed_ns):
        return Success(FLOOR_MID if rig.layer.plays and not knocked else PLACED_ROPE_READ)

    rig = _scripted(ff2, fn, between_moves=Asked(answer))
    rig.source.on_read = lambda elapsed: rig.walker._stop.set() if len(rig.layer.plays) == 2 else None
    _leg(ff2, rig, FLOOR_RIGHT)

    planned = rig.rec.of("planned")
    assert [(e[2], e[7] is None) for e in planned] == [(PLACED_ROPE_READ, False)] * 2
    assert planned[1][1] == knocked[0]                    # at once, not after the rope rule's 0.1 s


def test_pos_is_the_snapped_point_and_the_still_time_goes_on_after_the_hook(ff2):
    def answer(ev, number):
        if number == 0:
            rig.clock.sleep(1.0)
            return HookDid.ACTED
        return HookDid.NOTHING

    hook = Asked(answer)
    rig = _scripted(ff2, steps((0, Success(OFF_THE_LINE))), leg_timeout_s=1.0, between_moves=hook)
    record = _leg(ff2, rig, FLOOR_RIGHT)

    first, second = hook.events[:2]
    assert first.pos == second.pos == FLOOR_MID
    assert rig.rec.of("planned")[0][1:3] == (second.read_ns, second.pos)
    assert first.read_ns - record.start_ns == round(PARAMS.standing_s * S)
    assert second.read_ns - first.read_ns == S            # no second 0.5 s of standing still


def test_read_ns_is_the_reads_time_not_the_askings(ff2, monkeypatch):
    planner = walker_module.next_move

    def slow(*args):
        rig.clock.sleep(0.02)
        return planner(*args)

    monkeypatch.setattr(walker_module, "next_move", slow)
    hook = Asked()
    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), leg_timeout_s=1.0, between_moves=hook)
    _leg(ff2, rig, FLOOR_RIGHT)

    assert hook.events[0].read_ns == rig.source.reads[0][0]
    assert {ev.read_ns for ev in hook.events} <= {t_ns for t_ns, _ in rig.source.reads}


def test_not_called_after_a_failed_read_or_at_the_stop(ff2):
    hook = Asked()
    script = steps((0, Failure("miss")), (0.3, Failure(STALE)), (0.6, Success((150, 10))), (0.8, Success(FLOOR_MID)),
                   (0.95, Success(FLOOR_RIGHT)))          # (150, 10): off the map, held less than the still rule's 0.5 s
    rig = _scripted(ff2, script, between_moves=hook)

    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.REACHED and record.misses > 0 and record.off_graph > 0
    assert [ev.pos for ev in hook.events] == [FLOOR_MID]
    assert len(record.moves) == 1


# --- between_moves: the leg's time -------------------------------------------------------------------------------


@pytest.mark.parametrize("calls, each_s, left_out_s", [
    (1, 9.0, 9.0),
    (1, 11.0, HOOK_LEG_CAP_S),    # 11 s of acting and 19 s of walking: still running; and 21 s of walking: over
    (15, 1.0, HOOK_LEG_CAP_S),    # one cap for the whole leg, not one per call
])
def test_acted_time_is_left_out_up_to_10_s(ff2, calls, each_s, left_out_s):
    def answer(ev, number):
        if number % 1000 >= calls:
            return HookDid.NOTHING
        rig.clock.sleep(each_s)
        return HookDid.ACTED

    hook = Asked(answer)
    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=hook)
    for _ in range(2):                                    # the second leg has a cap of its own
        record = _leg(ff2, rig, FLOOR_RIGHT)
        assert record.outcome == LegOutcome.TIMED_OUT
        assert 20.0 + left_out_s < _took_s(record) <= 20.0 + left_out_s + PASS_S + 1e-6
        hook.events.clear()


def test_a_hook_that_always_acts_ends_the_leg_after_30_s_with_no_move(ff2):
    def answer(ev, number):
        rig.clock.sleep(1.0)
        return HookDid.ACTED

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.TIMED_OUT and record.moves == () and rig.layer.plays == []
    assert 30.0 < _took_s(record) <= 31.0


def test_held_time_is_left_out_whole(ff2):
    def answer(ev, number):
        if number < 3:
            rig.clock.sleep(15.0)
            return HookDid.HELD
        if number == 3:                                   # the 45 s held have used nothing of the acting cap
            rig.clock.sleep(11.0)
            return HookDid.ACTED
        return HookDid.NOTHING

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.TIMED_OUT
    assert 45.0 + 10.0 + 20.0 < _took_s(record) <= 75.0 + PASS_S + 1e-6


def test_the_time_of_nothing_counts(ff2):
    def answer(ev, number):
        rig.clock.sleep(5.0 if number == 0 else 0.0)
        return HookDid.NOTHING

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=Asked(answer))

    assert 20.0 < _took_s(_leg(ff2, rig, FLOOR_RIGHT)) <= 20.0 + PASS_S + 1e-6


@pytest.mark.parametrize("did, seconds", [(HookDid.HELD, 30.0), (HookDid.ACTED, 9.5)])
def test_the_stall_count_is_moved_by_the_same_time(ff2, did, seconds):
    def answer(ev, number):
        if number != 5:
            return HookDid.NOTHING
        rig.clock.sleep(seconds)
        return did

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), leg_timeout_s=PARAMS.stall_s - 1.0,
                    between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert _took_s(record) > PARAMS.stall_s and record.stalls == 0
    longer = _scripted(ff2, steps((0, Success(FLOOR_MID))), leg_timeout_s=PARAMS.stall_s + 1.0)
    assert _leg(ff2, longer, FLOOR_RIGHT).stalls == 1     # the same walk without a hook does stall in that time


@pytest.mark.parametrize("did, number, seconds, left_out_s", [
    (HookDid.ACTED, 0, 11.0, HOOK_LEG_CAP_S),   # the capped time, as for the time-out: 1 s earlier than with all 11
    (HookDid.ACTED, 10, 2.0, 2.0),              # in the middle of the wait: the time before the hook still counts
    (HookDid.HELD, 10, 30.0, 30.0),
])
def test_the_stall_comes_later_by_the_time_left_out_and_no_more(ff2, did, number, seconds, left_out_s):
    def answer(ev, asked):
        if asked != number:
            return HookDid.NOTHING
        rig.clock.sleep(seconds)
        return did

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), leg_timeout_s=PARAMS.stall_s + 1.0,
                    between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    (stall,) = rig.rec.of("stall")
    after_s = (stall[1] - record.start_ns) / S - left_out_s
    assert PARAMS.stall_s < after_s <= PARAMS.stall_s + PASS_S + 1e-6


def test_record_start_is_not_moved(ff2):
    def answer(ev, number):
        rig.clock.sleep(2.0 if number < 4 else 0.0)
        return (HookDid.ACTED, HookDid.HELD)[number % 2] if number < 4 else HookDid.NOTHING

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), leg_timeout_s=1.0, between_moves=Asked(answer))
    begin = rig.clock.now_ns()
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.start_ns == begin and record.end_ns == rig.clock.now_ns()
    assert _took_s(record) > 9.0


# --- between_moves: the bad-picture rule, the stop, an exception -------------------------------------------------


@pytest.mark.parametrize("did", [HookDid.HELD, HookDid.ACTED])
def test_one_bad_read_after_a_10_s_hold_does_not_end_the_run(ff2, did):
    bad = [0]

    def fn(elapsed_ns):
        bad[0] -= 1
        return Failure(STALE) if bad[0] >= 0 else Success(FLOOR_MID)

    def answer(ev, number):
        if number != 1:
            return HookDid.NOTHING
        rig.clock.sleep(11.0)
        bad[0] = 1
        return did

    rig = _scripted(ff2, fn, bad_picture=BAD_PICTURE_STOP_S, between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.TIMED_OUT and rig.lines == []
    assert len(rig.rec.of("read_failed")) == 1


def test_the_bad_picture_time_counts_from_the_end_of_the_hold(ff2):
    ended_ns = []

    def answer(ev, number):
        rig.clock.sleep(11.0)
        ended_ns.append(rig.clock.now_ns())
        return HookDid.HELD

    rig = _scripted(ff2, lambda elapsed_ns: Failure(STALE) if ended_ns else Success(FLOOR_MID),
                    bad_picture=BAD_PICTURE_STOP_S, between_moves=Asked(answer))
    record = _leg(ff2, rig, FLOOR_RIGHT)

    assert record.outcome == LegOutcome.BAD_MINIMAP and len(ended_ns) == 1
    assert record.end_ns - ended_ns[0] == 10 * S


@pytest.mark.parametrize("did", list(HookDid))
def test_stop_during_the_hook_sends_nothing_more(ff2, did):
    def answer(ev, number):
        if number == 2:
            rig.walker.stop_now()
            return did
        return HookDid.NOTHING

    hook = Asked(answer)
    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=hook)

    assert rig.walker.run() == Success(RunSummary(0, 1, "stopped"))

    assert len(hook.events) == 3 and len(rig.layer.plays) == 2
    assert [r.outcome for r in rig.sink.legs] == [LegOutcome.STOPPED]


def test_exception_in_the_hook_releases_the_keys(ff2):
    def answer(ev, number):
        assert rig.layer.releases == 0
        raise RuntimeError("the hook failed")

    rig = _scripted(ff2, steps((0, Success(FLOOR_MID))), between_moves=Asked(answer))

    with pytest.raises(RuntimeError, match="the hook failed"):
        rig.walker.run()

    assert rig.layer.releases == 1 and rig.layer.plays == [] and rig.sink.legs == []


# --- next_rotation -----------------------------------------------------------------------------------------------


def test_next_rotation_is_asked_right_after_between_legs_with_the_same_event(ff2):
    calls = []

    def go_on(ev):
        calls.append(("next_rotation", ev))
        return LapStep.GO_ON

    rig = _sim(ff2, FLOOR_RIGHT, max_laps=1, between_legs=lambda ev: calls.append(("between_legs", ev)),
               next_rotation=go_on)
    rig.walker.run()

    assert [name for name, _ in calls] == ["between_legs", "next_rotation"] * len(rig.sink.legs)
    assert all(first is second for (_, first), (_, second) in zip(calls[::2], calls[1::2]))
    assert all(isinstance(ev, BetweenLegs) for _, ev in calls)


def test_next_rotation_is_not_asked_after_a_stop_in_between_legs(ff2):
    asked = []
    rig = _sim(ff2, FLOOR_RIGHT, between_legs=lambda ev: rig.walker.stop_now(), next_rotation=asked.append)

    assert rig.walker.run() == Success(RunSummary(0, 2, "stopped"))
    assert asked == []


def test_restart_begins_lap_plus_one_with_leg_0(ff2):
    n = len(ff2.rotation)
    rig = _sim(ff2, FLOOR_RIGHT, max_laps=1, between_legs=lambda ev: None, next_rotation=_restart_at((1, 2)))

    assert rig.walker.run() == Success(RunSummary(1, 4 + n, "max_laps"))

    assert _labels(rig) == [(0, 0), (1, 0), (1, 1), (1, 2)] + [(2, i) for i in range(n)]
    after = rig.sink.legs[4]
    assert (after.src, after.dst) == (ff2.rotation[0].minimap_position, ff2.rotation[1].minimap_position)
    assert _laps(rig) == [(1, 3, True, True), (2, n, True, False)]
    assert (rig.sink.laps[0].start_ns, rig.sink.laps[0].end_ns) == (rig.sink.legs[1].start_ns, rig.sink.legs[3].end_ns)


def test_restart_in_lap_0_is_go_on(ff2):
    rig = _sim(ff2, FLOOR_MID, between_legs=lambda ev: None, next_rotation=_restart_at((0, 0)))
    plain = _sim(ff2, FLOOR_MID)

    assert rig.walker.run() == plain.walker.run()
    assert rig.sink.legs == plain.sink.legs and rig.sink.laps == plain.sink.laps


def test_restart_in_lap_0_resets_the_count(ff2):
    rig = _scripted(ff2, steps((0, Success(NO_STOP))), leg_timeout_s=1.0, failed_legs_stop=3,
                    between_legs=lambda ev: None, next_rotation=_restart_at((0, 0)))

    assert rig.walker.run() == Success(RunSummary(0, 4, "unreached"))

    assert _labels(rig) == [(0, 0), (1, 0), (1, 0), (1, 0)]   # three tries of the same stop, as the end line says
    assert "(try 1 of 3)" in rig.lines[1] and "in 3 tries of 1 s each" in rig.lines[-1]


def test_restart_after_a_failed_leg_resets_the_count(ff2):
    failed = []

    def second_failure(ev):
        failed.extend([ev] if ev.record.outcome == LegOutcome.TIMED_OUT else [])
        return LapStep.RESTART if len(failed) == 2 else LapStep.GO_ON

    rig = _scripted(ff2, steps((0, Success(FLOOR_RIGHT))), leg_timeout_s=1.0, failed_legs_stop=3,
                    between_legs=lambda ev: None, next_rotation=second_failure)

    assert rig.walker.run() == Success(RunSummary(0, 6, "unreached"))

    assert _labels(rig) == [(0, 0), (1, 0), (1, 0), (2, 0), (2, 0), (2, 0)]
    assert _laps(rig) == [(1, 2, False, True)]


@pytest.mark.parametrize("restart, legs, laps", [((0, 0), 3, []), ((1, 2), 6, [(1, 3, True, True)])])
def test_a_stop_after_a_restart_leaves_the_next_lap_unwritten(ff2, restart, legs, laps):
    """The answer is used once: a stop right after the next lap's leg 0, where the hook is not asked again, cuts no
    second lap."""
    after = restart[0] + 1
    rig = _sim(ff2, FLOOR_RIGHT, between_legs=lambda ev: rig.walker.stop_now() if ev.lap == after else None,
               next_rotation=_restart_at(restart))

    assert rig.walker.run() == Success(RunSummary(0, legs, "stopped"))
    assert _labels(rig)[-2:] == [(after, 0), (after, 1)] and _laps(rig) == laps


def test_restart_after_the_last_leg_is_a_whole_lap(ff2):
    last = len(ff2.rotation) - 1
    rig = _sim(ff2, FLOOR_RIGHT, between_legs=lambda ev: None, next_rotation=_restart_at((1, last), (2, last)))
    plain = _sim(ff2, FLOOR_RIGHT)

    assert rig.walker.run() == plain.walker.run()
    assert rig.sink.legs == plain.sink.legs and rig.sink.laps == plain.sink.laps
    assert [lap.cut for lap in rig.sink.laps] == [False, False]


def test_restart_after_a_last_leg_that_failed_cuts_the_lap(ff2):
    n = len(ff2.rotation)
    rig = _scripted(ff2, steps((0, Success(NO_STOP))), leg_timeout_s=1.0, max_laps=1, between_legs=lambda ev: None,
                    next_rotation=_restart_at((1, n - 1)))   # the failed-leg rule off: a failed leg goes on

    assert rig.walker.run() == Success(RunSummary(1, 1 + 2 * n, "max_laps"))
    assert _laps(rig) == [(1, n, False, True), (2, n, False, False)]


def test_cut_laps_do_not_count_for_max_laps(ff2):
    n = len(ff2.rotation)
    rig = _sim(ff2, FLOOR_RIGHT, max_laps=2, between_legs=lambda ev: None, next_rotation=_restart_at((1, 2), (3, 0)))

    assert rig.walker.run() == Success(RunSummary(2, 1 + 3 + n + 1 + n, "max_laps"))
    assert _laps(rig) == [(1, 3, True, True), (2, n, True, False), (3, 1, True, True), (4, n, True, False)]


def test_cut_is_written_only_when_true():
    whole = lap_to_json(LapRecord(3, 0, 5 * S, 7, True))
    assert "cut" not in whole
    assert lap_to_json(LapRecord(3, 0, 5 * S, 7, True, cut=True)) == {**whole, "cut": True}


def test_the_event_is_frozen_and_the_cap_is_10_s():
    assert HOOK_LEG_CAP_S == 10.0
    assert BetweenMoves.__dataclass_params__.frozen
    assert [f.name for f in fields(BetweenMoves)] == ["lap", "leg", "moves_sent", "pos", "read_ns", "next_move",
                                                     "settled"]
