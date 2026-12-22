"""Tests for the two parts of the new judging in src/rune_solver/solve.py that walk nowhere (full-bot spec DES-B5a 2.5,
build unit U6a): `wait_outcome`, which only keeps the pictures of the window after the arrow keys, and `judge_look`,
which says from the pictures taken once she stands clear of the rune whether it is still there. The numbers are written
out here on purpose, so a changed default fails a test.
"""

import threading
from collections.abc import Sequence

import numpy as np
import pytest
from rune_fakes import FakeClock, FakeFrames, S, TimedShared

from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.solve import Look, WindowRead, judge_look, wait_outcome

SOLVED, FAILED, UNKNOWN = AttemptOutcome.SOLVED, AttemptOutcome.FAILED, AttemptOutcome.UNKNOWN
PARAMS = RuneParams()
RUNE = (103, 36)  # the icon's centre
CLEAR = (89, 37)  # her dot after the step: 14 px left of it
UNDER = (103, 37)  # her dot on the rune
MS = 1_000_000


def look(ms: int, dot: tuple[int, int] | None = CLEAR, icon: bool = False) -> Look:
    return Look(5 * S + ms * MS, dot, icon)


def absent(*times_ms: int) -> list[Look]:
    return [look(ms) for ms in times_ms]


def judged(looks: Sequence[Look], **params) -> AttemptOutcome:
    return judge_look(looks, RUNE, RuneParams(**params))[0]


# ---- judge_look: what one picture says ----

def test_the_numbers_are_the_designs():
    assert (PARAMS.clear_px, PARAMS.clear_look_s, PARAMS.look_limit_s, PARAMS.panel_life_s) == (9, 1.5, 4.0, 10.5)


def test_one_sighting_is_failed_at_once():
    assert judge_look([look(0, icon=True)], RUNE, PARAMS) == (FAILED, "rune still shown")
    assert judged([*absent(0, 400, 800, 1200, 1499), look(1520, icon=True)]) is FAILED  # 1.499 s of absence is no answer


@pytest.mark.parametrize("dot", [None, UNDER], ids=["no_dot", "on_the_rune"])
def test_a_sighting_counts_wherever_her_dot_is(dot):
    """Only a picture *without* the icon needs her dot clear of it: the icon that is seen is there."""
    assert judged([look(0, dot, icon=True)]) is FAILED


@pytest.mark.parametrize("last_ms, outcome", [(1400, UNKNOWN), (1499, UNKNOWN), (1500, SOLVED)])
def test_absent_for_1_5_s_is_solved_and_1_4_s_is_not(last_ms, outcome):
    assert judged(absent(0, 300, 600, 900, 1200, last_ms)) is outcome


@pytest.mark.parametrize("times, outcome", [((0, 500, 1000, 1600), UNKNOWN), ((0, 500, 1000, 1500, 1600), SOLVED)])
def test_five_looks_at_least(times, outcome):
    """1.6 s with four pictures are too few, the fifth one decides."""
    assert judged(absent(*times)) is outcome


def test_the_texts():
    assert judge_look(absent(0, 400, 800, 1200, 1500), RUNE, PARAMS) == (SOLVED, "rune absent on 5 pictures in 1.5 s")
    assert judge_look(absent(0, 400), RUNE, PARAMS) == (UNKNOWN, "no clear look at the rune")
    assert judge_look([], RUNE, PARAMS) == (UNKNOWN, "no clear look at the rune")


# ---- judge_look: pictures that say nothing ----

@pytest.mark.parametrize("dot, counts", [
    ((95, 36), False), ((94, 36), True), ((111, 36), False), ((112, 36), True),  # 8 and 9 px to each side
    ((103, 28), False), ((103, 27), True), ((103, 44), False), ((103, 45), True),  # and above and below
    ((95, 44), False), (UNDER, False), (None, False),
])
def test_a_picture_with_her_dot_nearer_than_9_px_or_missing_is_no_look(dot, counts):
    assert judged([look(ms, dot) for ms in (0, 400, 800, 1200, 1500)]) is (SOLVED if counts else UNKNOWN)


@pytest.mark.parametrize("dot", [None, (97, 36)], ids=["no_dot", "too_near"])
def test_a_picture_that_is_no_look_starts_the_time_again(dot):
    looks = [*absent(0, 300, 600, 900, 1200), look(1400, dot), *absent(1500, 1800, 2100, 2400, 2700)]
    assert judged(looks) is UNKNOWN  # 1.2 s, then 1.2 s
    assert judged([*looks, look(2999)]) is UNKNOWN
    assert judged([*looks, look(3000)]) is SOLVED  # 1.5 s after the restart, not after the first picture
    assert judged([*absent(0, 300, 600, 900, 1200), look(1400, dot), *absent(1500, 3100)]) is UNKNOWN  # and its count


def test_no_decision_within_4_s_is_unknown():
    """The 4 s run from the first picture. What comes later is not looked at, so a saved case replays to the same."""
    near = [look(ms, UNDER) for ms in range(0, 2500, 100)]
    assert judged([*near, *absent(2500, 2900, 3300, 3700, 4000)]) is SOLVED
    assert judged([*near, *absent(2501, 2900, 3300, 3700, 4001)]) is UNKNOWN
    assert judged([*near, look(4001, icon=True)]) is UNKNOWN
    assert judged([*near, look(4000, icon=True)]) is FAILED


def test_a_solved_rune_reads_as_solved_after_a_bad_start():
    """The wider reach of B5a-U3-D1: a rune that is really gone was `UNKNOWN` when the minimap stood still in the 3 s
    window. Now a stand-still or a covered place only costs time inside the 4 s."""
    assert judged([look(0), look(1800, None), *absent(2000, 2400, 2800, 3200, 3500)]) is SOLVED


def test_judge_look_takes_the_runs_numbers():
    looks = absent(0, 500, 1000)
    assert judged(looks, clear_look_s=1.0, gone_frames=3) is SOLVED
    assert judged(looks, clear_look_s=1.0, gone_frames=3, clear_px=15) is UNKNOWN
    assert judged(looks, clear_look_s=1.0, gone_frames=3, look_limit_s=0.9) is UNKNOWN


# ---- wait_outcome ----

FULL = np.zeros((60, 80, 3), np.uint8)
FRAME_NS = 30 * MS


def pictures(n: int) -> list[np.ndarray]:
    return [np.full((8, 8, 3), k % 250, np.uint8) for k in range(n)]


def window(maps: Sequence[np.ndarray], *, frames=(FULL,), on_read=None, stop: threading.Event | None = None,
           late_s: float = 0.0) -> tuple[WindowRead, FakeClock, FakeFrames]:
    """`wait_outcome` after arrow keys that were done at 1 s, called `late_s` later: minimap k comes 30 ms after k - 1,
    the first one before the keys."""
    clock = FakeClock()
    done_ns = clock.now
    clock.sleep(late_s)
    shared = TimedShared(clock, [(done_ns - 5 * MS + k * FRAME_NS, m) for k, m in enumerate(maps)], on_read=on_read)
    source = FakeFrames(frames, clock=clock)
    got = wait_outcome(shared, source, done_ns, clock, threading.Event() if stop is None else stop, PARAMS)  # pyright: ignore[reportArgumentType]
    assert all(shared.reads_locked)
    return got, clock, source


def test_the_window_keeps_every_new_minimap_of_3_s_and_then_one_full_picture():
    maps = pictures(150)
    got, clock, source = window(maps)
    assert 98 <= len(got.minimaps) <= 101  # 3 s of a new one every 30 ms; none is judged, so none ends the window
    assert [int(m[0, 0, 0]) for m, _ in got.minimaps] == list(range(len(got.minimaps)))  # none twice, none left out
    stamps = [t_ns for _, t_ns in got.minimaps]
    assert stamps == sorted(stamps) and stamps[0] >= S and 4 * S - 40 * MS < stamps[-1] <= 4 * S
    assert source.calls == 1 and source.times[0] > 4 * S  # after the window, not in it
    assert got.panel_frame is not None and got.panel_frame[0] is FULL and got.panel_frame[1] == source.stamps[0]
    assert not got.stopped and clock.now < 4 * S + 100 * MS


def test_the_kept_minimaps_are_copies():
    maps = pictures(3)
    got, _, _ = window(maps)
    maps[0][:] = 99
    assert int(got.minimaps[0][0][0, 0, 0]) == 0


def test_a_minimap_that_stands_still_is_kept_once():
    got, _, _ = window(pictures(1))
    assert len(got.minimaps) == 1 and not got.stopped


def test_a_window_with_no_minimap_and_no_full_picture():
    got, _, source = window([], frames=("no new screen frame within 0.5 s",))
    assert got == WindowRead(minimaps=(), panel_frame=None, stopped=False) and source.calls == 1


def test_the_window_runs_from_the_keys_not_from_the_call():
    _, clock, source = window(pictures(150), late_s=1.0)
    assert 4 * S < source.times[0] < 4 * S + 100 * MS


def test_a_stop_ends_the_window_with_no_full_picture():
    stop = threading.Event()
    got, clock, source = window(pictures(150), stop=stop, on_read=lambda k: stop.set() if k == 10 else None)
    assert got.stopped and got.panel_frame is None and source.calls == 0
    assert 0 < len(got.minimaps) <= 10 and clock.now < S + 300 * MS  # what was seen until then is kept


def test_a_stop_in_the_windows_last_wait_takes_no_full_picture():
    stop = threading.Event()
    clock_reads = {"n": 0}

    def on_read(k):
        clock_reads["n"] = k

    window(pictures(150), on_read=on_read)
    last = clock_reads["n"]
    got, _, source = window(pictures(150), stop=stop, on_read=lambda k: stop.set() if k == last else None)
    assert got.stopped and got.panel_frame is None and source.calls == 0
