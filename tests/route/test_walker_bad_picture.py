"""The walker's bad-picture rule (Hong's H152, plan BADPIC235 row U1): 10 s of bad reads in a row end the run.

With `WalkerConfig.bad_picture` set, every read of a leg (in `walk_leg` and in the settle) goes to the leg's
`bad_picture.BadStretch` with the clock reading the walker already takes; a failed read in `walk_leg` that brings the
stretch to 10 s logs one end line and ends the leg `BAD_MINIMAP`, which ends the run. The rigs are
`test_walker_standing`'s (a `SimClock`, a scripted source `fn(elapsed_ns) -> Result`, a layer that moves nothing, the
step observer) and `test_walker_wake`'s `Pictures` (a picture every 4 ms; a read with no newer picture is STALE). The
walker's own work takes no fake time unless a test gives it some.
"""

from types import SimpleNamespace

import numpy as np
import pytest
from returns.result import Failure, Success
from test_walker_standing import CSV, Rec, RecordingLayer, ScriptedSource, _load, _write_map, steps
from test_walker_wake import CUT_OFF, FLOOR, Pictures

from src.route import walker as walker_module
from src.route.bad_picture import BAD_PICTURE_STOP_S, BadStretch
from src.route.leg_log import LegOutcome, MemorySink
from src.route.sim.link import SimClock
from src.route.walker import STALE, RouteWalker, WalkerConfig

S = 1_000_000_000
MS = 1_000_000
PLAY_NS = 300 * MS   # how long a key's play takes in the rig that gives it time
TAIL = ("; the run stops here, and no key was sent while the picture was bad. Check that the game is shown on the "
        "captured monitor (the second monitor, not the main display) with its minimap open")


def _end_line(dst, parts: str) -> str:
    return (f"minimap problem: the minimap picture was bad for 10 s in a row while the bot was walking to "
            f"({dst[0]}, {dst[1]}) on the minimap ({parts})" + TAIL)


@pytest.fixture(scope="module")
def ff2():
    return _load(CSV)


@pytest.fixture(scope="module")
def floor(tmp_path_factory):
    return _load(_write_map(tmp_path_factory.mktemp("badpic") / "floor.csv", FLOOR))


@pytest.fixture(scope="module")
def cut_off(tmp_path_factory):
    return _load(_write_map(tmp_path_factory.mktemp("badpic") / "cut_off.csv", CUT_OFF))


class SlowLayer(RecordingLayer):
    """A `RecordingLayer` whose every play takes `PLAY_NS` of fake time; a play is logged at its end."""

    def _play(self, kind):
        self.clock.advance(PLAY_NS)
        return super()._play(kind)


def _rig(world, source_of, *, bad_picture=BAD_PICTURE_STOP_S, leg_timeout_s=None, layer_of=RecordingLayer,
         clock=None, max_laps=None):
    """A walker over `world` with the rule at `bad_picture` seconds (None: off); `source_of(clock, layer)` builds the
    position source, so a script can look at the keys already played."""
    clock = SimClock() if clock is None else clock
    layer = layer_of(clock)
    source = source_of(clock, layer)
    rec, lines, sink = Rec(), [], MemorySink()
    config = WalkerConfig(use_stimulus=False, leg_timeout_s=leg_timeout_s, max_laps=max_laps, bad_picture=bad_picture)
    walker = RouteWalker(world.rg, world.rotation, layer, source, clock, sink, np.random.default_rng(0), config,
                         observer=rec, log=lines.append)
    return SimpleNamespace(walker=walker, clock=clock, source=source, layer=layer, rec=rec, lines=lines, sink=sink)


def _scripted(fn):
    return lambda clock, layer: ScriptedSource(clock, fn)


def _leg(world, rig, dst_xy):
    return rig.walker.walk_leg(1, 0, None, world.nodes[dst_xy])


# --- the stop --------------------------------------------------------------------------------------------------------


def test_stale_from_the_leg_start_stops_at_10_s_with_one_end_line(floor):
    """No new picture from the leg's start: the read at exactly 10 s ends the leg `BAD_MINIMAP`, with the end line as the
    only line (no line before it), no key, and the read-failed events of every read up to it."""
    rig = _rig(floor, _scripted(lambda t: Failure(STALE)))
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP
    assert record.end_ns - record.start_ns == 10 * S
    assert rig.lines == [_end_line(FLOOR[1], "it stopped updating for 10.0 s")]
    assert rig.layer.plays == [] and record.moves == () and record.misses == 0
    assert len(rig.rec.of("read_failed")) == 201   # reads at 0, 50 ms, ..., 10 s
    assert rig.rec.of("leg_end")[0][2] == "bad_minimap"


def test_the_count_starts_at_the_leg_start_when_a_read_takes_time(floor):
    """U1R minor-2: each read takes 0.25 ms of fake time, so the first read ends 0.25 ms after the leg's start. The
    stretch counts from the leg's start (its restart), not from that first read: the read that ends at exactly 10 s
    stops the leg (the 200th: 200 x 0.25 ms of reads + 199 x 50 ms of waits)."""
    class CostlySource(ScriptedSource):
        def read(self):
            self.clock.advance(250_000)
            return super().read()

    rig = _rig(floor, lambda clock, layer: CostlySource(clock, lambda t: Failure(STALE)))
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP
    assert record.end_ns - record.start_ns == 10 * S
    assert len(rig.source.reads) == 200
    assert rig.lines == [_end_line(FLOOR[1], "it stopped updating for 10.0 s")]


def test_no_frame_counts_as_stopped_updating_and_still_as_a_miss(floor):
    """`"no frame"` (no picture at all) is the stale kind for the rule, and `misses` counts it as before."""
    rig = _rig(floor, _scripted(lambda t: Failure("no frame")))
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP and record.end_ns - record.start_ns == 10 * S
    assert rig.lines == [_end_line(FLOOR[1], "it stopped updating for 10.0 s")]
    assert record.misses == 201


def test_stale_then_missed_stops_at_10_s_and_names_both(floor):
    rig = _rig(floor, _scripted(steps((0, Failure(STALE)), (4, Failure("miss")))))
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP and record.end_ns - record.start_ns == 10 * S
    assert len(rig.lines) == 1
    assert "(it stopped updating for 4.0 s and the character's dot could not be found on it for 6.0 s)" in rig.lines[0]
    assert record.misses == 121   # the misses from 4 s to 10 s, counted as before


def test_the_run_ends_bad_minimap_with_no_key_after_the_last_good_read(floor):
    """`run`: good reads for 1 s (the walker sends keys toward the first node), then no new picture for ever. The leg
    ends `BAD_MINIMAP` 10 s after the last good read, the run ends with reason `bad_minimap` and its keys released, the
    leg is written and no lap, and the only line is the end line. `max_laps` 1 bounds the run: were `BAD_MINIMAP` not
    to end it, it would walk lap 1 and end `max_laps` rather than run for ever."""
    rig = _rig(floor, _scripted(steps((0, Success(FLOOR[1])), (1, Failure(STALE)))), max_laps=1)
    result = rig.walker.run()

    assert result.unwrap().reason == "bad_minimap"
    assert result.unwrap().legs == 1 and result.unwrap().laps_completed == 0
    assert [r.outcome for r in rig.sink.legs] == [LegOutcome.BAD_MINIMAP] and rig.sink.laps == []
    assert rig.layer.releases >= 1
    last_good = max(t for t, result in rig.source.reads if result == Success(FLOOR[1]))
    assert rig.layer.plays and max(t for t, _ in rig.layer.plays) <= last_good
    assert rig.sink.legs[0].end_ns - last_good == 10 * S
    assert rig.lines == [_end_line(FLOOR[0], "it stopped updating for 10.0 s")]


# --- what does not stop ----------------------------------------------------------------------------------------------


def test_one_stale_read_after_each_settle_never_stops(floor):
    """Pictures every 4 ms, a position that never changes, no waiter: the read after each settle is STALE (the settle
    took the newest picture), then a good one. 30 s of that is far more than 10 s of STALE reads in all, and the leg
    runs to its timeout."""
    rig = _rig(floor, lambda clock, layer: Pictures(clock, lambda k: Success(FLOOR[0])), leg_timeout_s=30.0)
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.TIMED_OUT and rig.lines == []
    stale = [e for e in rig.rec.of("read_failed") if e[2] == STALE]
    assert len(stale) > 100 and len(rig.layer.plays) > 100


def test_a_good_read_at_9_9_s_restarts_the_count(cut_off):
    """No new picture for 9.9 s, one good read (placed, with no path to the target: no key, the walker waits), then no
    new picture again: the stop comes 10 s after the good read, at 19.9 s, not at 10 s."""
    rig = _rig(cut_off, _scripted(steps((0, Failure(STALE)), (9.9, Success((81, 60))), (9.95, Failure(STALE)))))
    record = _leg(cut_off, rig, (80, 10))

    assert record.outcome == LegOutcome.BAD_MINIMAP
    assert record.end_ns - record.start_ns == 19_900 * MS
    assert [e[1] - record.start_ns for e in rig.rec.of("no_plan")] == [9_900 * MS]
    assert rig.layer.plays == []


def test_a_settle_all_bad_then_bad_reads_stop_10_s_after_the_settle_start(floor):
    """Each key's play takes 300 ms. After the second key the pictures stop: its settle (2 s) sees only STALE reads and
    the walker's reads after it too. The stretch starts at the settle's start (the play's end), not at the read the key
    was planned from 300 ms earlier, and the settle's bad tail carries into the reads after it: the stop is 10 s after
    the settle's start."""
    def source_of(clock, layer):
        return ScriptedSource(clock, lambda t: Failure(STALE) if len(layer.plays) >= 2 else Success(FLOOR[0]))

    rig = _rig(floor, source_of, layer_of=SlowLayer)
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP and len(rig.layer.plays) == 2
    settle_start = rig.layer.plays[1][0]
    assert record.end_ns - settle_start == 10 * S
    settled = rig.rec.of("settled")[-1]
    assert settled[2] is None and settled[1] - settle_start == 2 * S   # the settle timed out with no position
    assert len(rig.lines) == 1


def test_the_settle_hands_its_misses_to_the_stretch_by_kind(floor):
    """U1R minor-1: after the second key the dot is not found for the settle's first second, then no new picture
    comes. The settle's misses (0.15 s to 1.0 s, counted from its start) go to the dot kind and the STALE reads after
    them, in the settle and in the walker's reads, to the stale kind: the end line names both, 9.0 s and 1.0 s."""
    def source_of(clock, layer):
        def fn(t):
            if len(layer.plays) < 2:
                return Success(FLOOR[0])
            return Failure("miss") if clock.now_ns() - layer.plays[1][0] <= 1 * S else Failure(STALE)
        return ScriptedSource(clock, fn)

    rig = _rig(floor, source_of, layer_of=SlowLayer)
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.BAD_MINIMAP and len(rig.layer.plays) == 2
    assert record.end_ns - rig.layer.plays[1][0] == 10 * S
    assert rig.lines == [_end_line(FLOOR[1], "it stopped updating for 9.0 s and the character's dot could not be "
                                             "found on it for 1.0 s")]


class _Spy(BadStretch):
    """A `BadStretch` that keeps the stretch's length after each bad read."""

    seen: list[int] = []

    def bad(self, t_ns: int, stale: bool) -> bool:
        stop = super().bad(t_ns, stale)
        _Spy.seen.append(self.stale_ns + self.missed_ns)
        return stop


def test_the_stale_read_after_a_settle_adds_well_under_1_ms(floor, monkeypatch):
    """PLANR I1: the settle hands each good read to the stretch with the loop's own clock reading, so the STALE read
    right after it adds only the time between the two reads. Each read here takes 0.2 ms of fake time (a locator
    run): the STALE read adds 0.4 ms at most, where a settle that did not hand its reads over would add 200 ms."""
    class CostlyPictures(Pictures):
        def read(self):
            result = super().read()
            self.clock.advance(200_000)
            return result

    _Spy.seen = []
    monkeypatch.setattr(walker_module, "BadStretch", _Spy)
    rig = _rig(floor, lambda clock, layer: CostlyPictures(clock, lambda k: Success(FLOOR[0])), leg_timeout_s=3.0)
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.TIMED_OUT and len(rig.layer.plays) >= 5
    assert len(_Spy.seen) >= 5 and max(_Spy.seen) < 1 * MS, _Spy.seen


# --- what the rule leaves as it was ----------------------------------------------------------------------------------


def test_misses_are_still_counted_and_restart_the_still_timer(ff2):
    """A read the map cannot place, held, with one miss at 0.3 s: the miss is counted and restarts the 0.5 s still timer,
    so the attach and the first key come at 0.85 s, the same with the rule on as off."""
    fn = steps((0, Success((70, 22))), (0.3, Failure("miss")), (0.35, Success((70, 22))))
    records = []
    for bad_picture in (BAD_PICTURE_STOP_S, None):
        rig = _rig(ff2, _scripted(fn), bad_picture=bad_picture, leg_timeout_s=1.0)
        records.append(_leg(ff2, rig, (101, 24)))
        assert rig.lines == []
    on, off = records
    assert on.misses == 1 and on.moves[0].t_ns - on.start_ns == 850 * MS
    assert (on.outcome, on.moves, on.misses, on.off_graph, on.stalls) == (off.outcome, off.moves, off.misses,
                                                                          off.off_graph, off.stalls)


def test_with_the_rule_off_bad_pictures_run_to_the_leg_timeout(floor):
    """`bad_picture=None` (the default): 15 s of no new picture is the old wait, to the leg's timeout, with no line."""
    assert WalkerConfig().bad_picture is None
    assert "bad_picture" not in repr(WalkerConfig(bad_picture=10.0))
    rig = _rig(floor, _scripted(lambda t: Failure(STALE)), bad_picture=None, leg_timeout_s=15.0)
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.TIMED_OUT and rig.lines == []
    assert record.end_ns - record.start_ns > 15 * S


def test_a_stop_ends_the_leg_stopped_not_bad_minimap(floor):
    """The stop flag is checked before the read, as before: a stop at 5 s of bad pictures ends the leg `STOPPED`."""
    rig = _rig(floor, _scripted(lambda t: Failure(STALE)))
    rig.source.on_read = lambda elapsed: rig.walker._stop.set() if elapsed >= 5 * S else None
    record = _leg(floor, rig, FLOOR[1])

    assert record.outcome == LegOutcome.STOPPED and rig.lines == []
