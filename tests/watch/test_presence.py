"""The presence tracker (src/watch/presence.py, Feature D plan Task 4): the 2-second rule.

Times are in ns on a fake clock; frames come every 100 ms unless a test says otherwise. Every time is a whole number of
tenths of a second times 100 ms in ns, so no float rounding enters a comparison.
"""

import pytest

from src.rune_solver.rune_params import RuneParams
from src.watch.dots import Dot
from src.watch.presence import JOIN_S, PICTURE_GAP_S, Presence, PresenceEvent
from src.watch.watcher import WATCH_FPS

S = 1_000_000_000
STEP = S // 10  # one frame every 100 ms

STRANGER = Dot("stranger", 40.0, 30.0, 7, 8, 50)


def at(seconds: float) -> int:
    """`seconds` as ns, through whole tenths (exact integers)."""
    return round(seconds * 10) * STEP


def feed_span(p: Presence, start_s: float, end_s: float, dot: bool) -> list[PresenceEvent]:
    """Feed one frame every 100 ms from start_s to end_s inclusive, each with the stranger dot or with none; the events."""
    events: list[PresenceEvent] = []
    for k in range(round(start_s * 10), round(end_s * 10) + 1):
        event = p.feed(k * STEP, (STRANGER,) if dot else ())
        if event is not None:
            events.append(event)
    return events


def kinds(events: list[PresenceEvent]) -> list[tuple[str, int]]:
    return [(e.kind, e.t_ns) for e in events]


def test_joined_after_two_seconds_of_dots():
    p = Presence()
    assert feed_span(p, 0.0, 1.9, dot=True) == []
    assert not p.present
    event = p.feed(at(2.0), (STRANGER,))
    assert event == PresenceEvent("joined", at(2.0), (STRANGER,))
    assert p.present


def test_not_joined_before_two_seconds():
    p = Presence()
    events = feed_span(p, 0.0, 1.9, dot=True) + feed_span(p, 2.0, 6.0, dot=False)
    assert events == []
    assert not p.present


def test_joined_fires_once():
    p = Presence()
    assert kinds(feed_span(p, 0.0, 10.0, dot=True)) == [("joined", at(2.0))]


def test_a_short_gap_does_not_restart_the_count():
    # dot frames at 1.0 and 1.5 are 0.5 s apart: at most GAP_S, so the stretch from 0.0 goes on
    p = Presence()
    events = feed_span(p, 0.0, 1.0, dot=True) + feed_span(p, 1.1, 1.4, dot=False) + feed_span(p, 1.5, 2.0, dot=True)
    assert kinds(events) == [("joined", at(2.0))]


def test_a_long_gap_restarts_the_count():
    # dot frames at 1.0 and 1.8 are 0.8 s apart: the count starts again at 1.8
    p = Presence()
    events = feed_span(p, 0.0, 1.0, dot=True) + feed_span(p, 1.1, 1.7, dot=False) + feed_span(p, 1.8, 4.0, dot=True)
    assert kinds(events) == [("joined", at(3.8))]


def test_left_after_two_seconds_without_dots():
    p = Presence()
    assert kinds(feed_span(p, 0.0, 4.9, dot=True)) == [("joined", at(2.0))]
    assert feed_span(p, 5.0, 6.9, dot=False) == []
    assert p.present
    event = p.feed(at(7.0), ())
    assert event == PresenceEvent("left", at(7.0), ())
    assert not p.present
    assert feed_span(p, 7.1, 12.0, dot=False) == []  # "left" fires once


def test_a_dot_frame_restarts_the_absence_count():
    # spec: "Left" fires when 2.0 s of new frames have had no player; one frame with a player in between restarts it
    p = Presence()
    events = feed_span(p, 0.0, 4.9, dot=True) + feed_span(p, 5.0, 6.0, dot=False)
    events += feed_span(p, 6.1, 6.1, dot=True) + feed_span(p, 6.2, 9.0, dot=False)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(8.2))]


def test_rejoin_after_left_is_a_new_joined():
    p = Presence()
    events = feed_span(p, 0.0, 4.9, dot=True) + feed_span(p, 5.0, 7.5, dot=False) + feed_span(p, 7.6, 12.0, dot=True)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(7.0)), ("joined", at(9.6))]


def test_a_new_joined_counts_from_its_own_first_dot_frame():
    # spec: after "left", the next 2 s of presence is a new "joined". With leave_s shorter than gap_s, "left" (1.3) comes
    # within gap_s of the last dot frame before it (1.0); the dots from 1.4 still start a new count, so the new "joined"
    # is at 2.4, a full join_s later, not at 1.4 (the stretch from 0.0 carried on).
    p = Presence(join_s=1.0, leave_s=0.2, gap_s=0.5)
    events = feed_span(p, 0.0, 1.0, dot=True) + feed_span(p, 1.1, 1.3, dot=False) + feed_span(p, 1.4, 3.0, dot=True)
    assert kinds(events) == [("joined", at(1.0)), ("left", at(1.3)), ("joined", at(2.4))]


def test_stale_frames_count_as_neither():
    # Joined, then no new frame for 3 s (minimap lost, a map change): no "left", and the dots after it are the same presence.
    p = Presence()
    events = feed_span(p, 0.0, 3.0, dot=True) + feed_span(p, 6.0, 10.0, dot=True)
    assert kinds(events) == [("joined", at(2.0))]
    assert p.present

    # Before "joined", the same 3 s ends the stretch: the next dot frame starts a new count (not joined at 4.0, which
    # counting the gap as presence would give).
    p = Presence()
    events = feed_span(p, 0.0, 1.0, dot=True) + feed_span(p, 4.0, 7.0, dot=True)
    assert kinds(events) == [("joined", at(6.0))]


def test_a_stale_gap_ends_the_absence_stretch():
    # Not at 9.0 (the span across the gap), not at 10.0 (1.0 s before the gap plus 1.0 s after): at 11.0.
    p = Presence()
    events = feed_span(p, 0.0, 4.9, dot=True) + feed_span(p, 5.0, 6.0, dot=False) + feed_span(p, 9.0, 12.0, dot=False)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(11.0))]


def test_a_feed_gap_of_exactly_gap_s_ends_no_stretch():
    # The plan: a gap between two fed frames "longer than gap_s" ends the stretch in progress; one of exactly 0.5 s does not.
    # Presence: dot frames to 1.0, no frame until 1.5, dot frames from 1.5: the count from 0.0 goes on (not joined at 3.5).
    p = Presence()
    events = feed_span(p, 0.0, 1.0, dot=True) + feed_span(p, 1.5, 4.9, dot=True)
    # Absence: dotless frames 5.0-6.0, no frame until 6.5, dotless from 6.5: the count from 5.0 goes on (not left at 8.5).
    events += feed_span(p, 5.0, 6.0, dot=False) + feed_span(p, 6.5, 9.0, dot=False)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(7.0))]


@pytest.mark.parametrize(("pause_s", "joined_s"), [(0.6, 2.1), (1.4, 2.9), (1.5, 3.0)])
def test_a_pause_of_the_capture_does_not_restart_the_count(pause_s, joined_s):
    # CHUNK-SCREEN-D1: no new picture for up to PICTURE_GAP_S, with the dot on both sides: the player was there all along.
    p = Presence()
    events = feed_span(p, 0.0, 1.5, dot=True) + feed_span(p, 1.5 + pause_s, 9.0, dot=True)
    assert kinds(events) == [("joined", at(joined_s))]


def test_a_longer_pause_restarts_the_count():
    p = Presence()
    events = feed_span(p, 0.0, 1.5, dot=True) + feed_span(p, 3.1, 9.0, dot=True)  # 1.6 s without a picture
    assert kinds(events) == [("joined", at(5.1))]


def test_a_player_gone_after_the_pause_is_not_joined():
    p = Presence()
    events = feed_span(p, 0.0, 1.9, dot=True) + feed_span(p, 3.3, 9.0, dot=False)
    assert events == []
    assert not p.present


@pytest.mark.parametrize(("none_to_s", "joined_s"), [(2.4, 2.5), (2.8, 4.9)])
def test_a_pause_is_not_time_without_a_dot(none_to_s, joined_s):
    # 0.6 s without a picture from 1.5, then pictures without a dot: only these count against gap_s (0.4 s goes on with
    # the count, 0.8 s restarts it at the next dot).
    p = Presence()
    events = feed_span(p, 0.0, 1.5, dot=True) + feed_span(p, 2.1, none_to_s, dot=False)
    events += feed_span(p, none_to_s + 0.1, 9.0, dot=True)
    assert kinds(events) == [("joined", at(joined_s))]


@pytest.mark.parametrize(("dot_from_s", "joined_s"), [(2.5, 2.5), (2.8, 4.8)])
def test_time_without_a_dot_before_a_pause_still_counts(dot_from_s, joined_s):
    # No dot at 1.6 to 1.9, then no picture until 2.5: these 0.4 s without a dot in pictures stay counted after the pause. A
    # dot at 2.5 goes on with the count; pictures without one up to 2.7 make 0.7 s and restart it at 2.8.
    p = Presence()
    events = feed_span(p, 0.0, 1.5, dot=True) + feed_span(p, 1.6, 1.9, dot=False)
    events += feed_span(p, 2.5, dot_from_s - 0.1, dot=False) + feed_span(p, dot_from_s, 9.0, dot=True)
    assert kinds(events) == [("joined", at(joined_s))]


def test_a_pause_of_the_capture_is_not_absence():
    p = Presence()
    events = feed_span(p, 0.0, 3.0, dot=True) + feed_span(p, 3.1, 4.0, dot=False) + feed_span(p, 4.6, 9.0, dot=False)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(6.6))]


def test_the_limit_covers_a_rune_burst():
    # A burst (at most 0.1 s over its length) plus one look of the watcher stays inside the limit, and every "joined" has
    # pictures with a dot behind it. A longer burst later fails here.
    assert RuneParams().burst_s + 0.1 + 1 / WATCH_FPS <= PICTURE_GAP_S < JOIN_S


@pytest.mark.parametrize("start_s", [0.0, 5000.0])
def test_already_there_at_start_counts(start_s):
    # pd192-3: a player already there when the walk starts is "joined" 2 s after Start, like any arrival. The second case is
    # a clock that does not start at 0 (the watcher feeds monotonic time).
    p = Presence()
    events = feed_span(p, start_s, start_s + 3.0, dot=True)
    assert kinds(events) == [("joined", at(start_s + 2.0))]


def test_backwards_time_is_ignored():
    # A dot frame stamped back in time would, if taken, put the last dot frame at 0.3 and make 1.1 a 0.8 s gap.
    p = Presence()
    assert feed_span(p, 0.0, 1.0, dot=True) == []
    assert p.feed(at(0.3), (STRANGER,)) is None
    assert kinds(feed_span(p, 1.1, 2.5, dot=True)) == [("joined", at(2.0))]

    # A dotless frame stamped back in time would, if taken, make 6.1 a 5.1 s gap and restart the absence count there.
    p = Presence()
    events = feed_span(p, 0.0, 4.9, dot=True) + feed_span(p, 5.0, 6.0, dot=False)
    assert p.feed(at(1.0), ()) is None
    events += feed_span(p, 6.1, 8.0, dot=False)
    assert kinds(events) == [("joined", at(2.0)), ("left", at(7.0))]


@pytest.mark.parametrize("cls", ["stranger", "party"])
def test_the_tracker_does_not_filter_by_class(cls):
    # The dots fed are already counted (dots.counted); the tracker takes any class, so adding "party" to COUNTED (PD194-D1)
    # needs no change here.
    dot = Dot(cls, 10.0, 10.0, 9, 9, 60)
    p = Presence()
    events = [e for k in range(0, 21) if (e := p.feed(k * STEP, (dot,))) is not None]
    assert events == [PresenceEvent("joined", at(2.0), (dot,))]


def test_the_times_can_be_set():
    p = Presence(join_s=1.0, leave_s=0.5, gap_s=0.2, picture_gap_s=0.2)
    events = feed_span(p, 0.0, 0.3, dot=True) + feed_span(p, 0.6, 2.0, dot=True)  # 0.3 s gap: restarts at 0.6
    events += feed_span(p, 2.1, 3.0, dot=False)
    assert kinds(events) == [("joined", at(1.6)), ("left", at(2.6))]
