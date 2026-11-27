"""Tests for the outcome part of src.rune_solver.solve (plan task C17, build unit U19): `read_outcome` reads what the
arrow keys did from the shared minimap at frame rate (DC4) and, when the rune is still shown at the window's end,
checks the panel once.

The rig: `FakeClock`; `TimedShared` with a new minimap every 30 ms from the keys (frame k is due 5 ms + 30k ms after
`t_keys_done_ns`, so no frame is due at a poll's exact time); `FakeFrames` (the panel check's frame);
`RecordingPanelDetector`; and a real `RuneLocator` on test_spawn.py's synthetic icon pasted on its seeded-noise
minimaps (ruling RUNE221-PLAN-D3 = A, as C14 test 12), behind `_Spy`, which records each call and can fail chosen
ones. `RuneParams()` defaults: `gone_frames=5`, `outcome_window_s=3`, `outcome_poll_s=0.02`, `outcome_spot_px=4`.
`MIN_SCORE` is the 0.9 placeholder, so nothing here says anything about the real icon.

Tests 1-11 are the plan's numbered tests (4b included). Test 5 follows the plan's test text where it and step 3
disagree (a frozen minimap is matched once and reads "no new minimap frame"; DECISION NEEDED RUNE232-U19-D1).
"""
import functools
import threading
from dataclasses import fields, replace
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.result import Failure, Success
from rune_fakes import S, FakeClock, FakeFrames, FakeLocator, RecordingPanelDetector, TimedShared

from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.solve import PANEL_SAME_IOU, AttemptResult, OutcomeRead, read_outcome
from src.rune_solver.spawn import RuneLocator, RuneMatch

SOLVED, FAILED, UNKNOWN, STOPPED = (AttemptOutcome.SOLVED, AttemptOutcome.FAILED, AttemptOutcome.UNKNOWN,
                                    AttemptOutcome.STOPPED)
PARAMS = RuneParams()
T_KEYS = 10 * S  # the result's t_keys_done_ns
WINDOW_END = T_KEYS + 3 * S
FIRST_NS = 5_000_000  # frame k is due at T_KEYS + FIRST_NS + k * FRAME_NS
FRAME_NS = 30_000_000
IN_WINDOW = 100  # frames 0-99 are due in the window (frame 99 at T_KEYS + 2.975 s)
N_FRAMES = 120  # the timeline runs on past the window's end
PANEL = (400, 300, 600, 400)  # panel_xyxy, 200 x 100
FULL = np.zeros((60, 80, 3), np.uint8)  # the panel check's BGR frame; only its identity matters

ICON_W, ICON_H = 13, 11
RUNE_TL = (97, 31)  # the rune icon's top-left on the minimap
RUNE_POS = (RUNE_TL[0] + ICON_W // 2, RUNE_TL[1] + ICON_H // 2)  # (103, 36): its centre, as the watch reports it


def _icon() -> tuple[np.ndarray, np.ndarray]:
    """test_spawn.py's synthetic rune icon (13 x 11 RGB) and its boolean mask."""
    cx, cy = ICON_W // 2, ICON_H // 2
    yy, xx = np.mgrid[0:ICON_H, 0:ICON_W]
    on = ((xx - cx) / 6.3) ** 2 + ((yy - cy) / 5.3) ** 2 <= 1.0
    grey = (40 + 9 * xx + 6 * yy).astype(np.int32)
    distance = np.hypot(xx - cx, yy - cy)
    grey[(distance > 2.5) & (distance < 3.6)] = 245
    grey[cy, cx] = 10
    grey[8:10, 2:5] = 15
    rgb = np.stack([grey, grey // 2 + 20, 255 - grey // 2], axis=2).clip(0, 255).astype(np.uint8)
    return rgb, on


ICON_RGB, ICON_ON = _icon()
ICON_GRAY = cv2.cvtColor(ICON_RGB, cv2.COLOR_RGB2GRAY)
ICON_MASK = ICON_ON.astype(np.uint8) * 255
LOCATOR = RuneLocator(ICON_GRAY, ICON_MASK)


def _load_chr() -> tuple[np.ndarray, np.ndarray]:
    chr_dir = Path(__file__).resolve().parents[2] / "assets" / "chr"
    icon_bgr = cv2.imread(str(chr_dir / "chr.png"), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(chr_dir / "chr_mask.png"), cv2.IMREAD_GRAYSCALE)
    assert icon_bgr is not None and mask is not None
    return cv2.cvtColor(icon_bgr, cv2.COLOR_BGR2RGB), mask > 0


CHR_RGB, CHR_ON = _load_chr()


def _paste(frame: np.ndarray, tl: tuple[int, int], icon: np.ndarray, on: np.ndarray) -> None:
    x, y = tl
    h, w = on.shape
    frame[y:y + h, x:x + w][on] = icon[on]


@functools.cache
def _background(seed: int) -> np.ndarray:
    """C14 test 12's 162 x 82 seeded-noise minimap with three platform lines (read-only: `_minimap` copies it)."""
    noise = np.random.default_rng(seed).integers(-10, 11, size=(82, 162, 1))
    frame = np.repeat(30 + noise, 3, axis=2).astype(np.uint8)
    frame[[28, 45, 60], :, :] = 120
    frame.flags.writeable = False
    return frame


def _minimap(k: int, rune_at: tuple[int, int] | None = RUNE_TL, others=(), chr_at=None) -> np.ndarray:
    """A new minimap object on the background of seed k % 10: the rune icon with its top-left at `rune_at` (None: no
    rune), the same icon at each of `others`, then the chr icon at `chr_at` (over the rune)."""
    frame = _background(k % 10).copy()
    for tl in ((rune_at,) if rune_at is not None else ()) + tuple(others):
        _paste(frame, tl, ICON_RGB, ICON_ON)
    if chr_at is not None:
        _paste(frame, chr_at, CHR_RGB, CHR_ON)
    return frame


def _maps(kinds: str, n: int = N_FRAMES, **kwargs) -> list[np.ndarray]:
    """One minimap per letter, `H` the rune here, `A` absent; the last letter repeats up to `n` frames."""
    kinds = kinds + kinds[-1] * (n - len(kinds))
    return [_minimap(k, RUNE_TL if kind == "H" else None, **kwargs) for k, kind in enumerate(kinds)]


def _due(k: int) -> int:
    return T_KEYS + FIRST_NS + k * FRAME_NS


def _index(t_ns: int) -> int:
    """The frame shown at clock time `t_ns`: the latest one due."""
    return (t_ns - T_KEYS - FIRST_NS) // FRAME_NS


SENT = AttemptResult(outcome=None, read=("UP", "UP", "LEFT", "DOWN"), pressed=("UP", "UP", "LEFT", "DOWN"), detail="",
                     spinning_method=None, accuracy_unverified=False, panel_xyxy=PANEL, burst=(), burst_region=None,
                     t_space_ns=T_KEYS - 2 * S, t_panel_ns=T_KEYS - S, t_read_ns=T_KEYS - S, t_keys_done_ns=T_KEYS)


class _Spy:
    """A locator stand-in that records, per call, the frame and whether the frame lock was held, and returns the
    inner locator's result, or `Failure("bad frame: test")` on the calls in `fail_on` (counting from 1)."""

    def __init__(self, inner, shared, fail_on=()) -> None:
        self._inner = inner
        self._shared = shared
        self._fail_on = set(fail_on)
        self.frames: list = []
        self.locked: list[bool] = []

    @property
    def calls(self) -> int:
        return len(self.frames)

    def locate_all(self, minimap_rgb):
        self.locked.append(self._shared.minimap_frame_lock.locked())
        self.frames.append(minimap_rgb)
        if len(self.frames) in self._fail_on:
            return Failure("bad frame: test")
        return self._inner.locate_all(minimap_rgb)


class _Rig:
    """`read_outcome` over a `TimedShared` showing `minimaps[k]` from `_due(k)` (or the `timeline` given as is)."""

    def __init__(self, minimaps=(), *, timeline=None, start_ns: int = T_KEYS, panel=(None,), full=(FULL,),
                 locator=lambda shared: _Spy(LOCATOR, shared), on_read=None, result: AttemptResult = SENT) -> None:
        self.clock = FakeClock(start_ns)
        self.timeline = timeline if timeline is not None else [(_due(k), m) for k, m in enumerate(minimaps)]
        self.shared = TimedShared(self.clock, self.timeline, on_read=on_read)
        self.locator = locator(self.shared)
        self.frames = FakeFrames(list(full), clock=self.clock)
        self.a = RecordingPanelDetector(list(panel), clock=self.clock)
        self.stop = threading.Event()
        self.result = result

    def run(self, rune_pos: tuple[int, int] = RUNE_POS, params: RuneParams = PARAMS) -> OutcomeRead:
        return read_outcome(self.shared, self.locator, self.frames, self.a, self.result, rune_pos, self.clock,
                            self.stop, params)

    def no_panel_check(self) -> bool:
        return self.frames.calls == 0 and self.a.calls == 0


def test_0_the_constants_and_the_fields_the_plan_names():
    assert PANEL_SAME_IOU == 0.5
    assert (PARAMS.outcome_poll_s, PARAMS.outcome_spot_px, PARAMS.gone_frames, PARAMS.outcome_window_s) == (
        0.02, 4, 5, 3.0)
    assert [f.name for f in fields(OutcomeRead)] == [
        "outcome", "detail", "looks", "absent_run", "panel_gone", "minimaps", "panel_frame", "t_end_ns"]


def test_1_the_rune_on_two_frames_then_absent_is_solved_on_the_5th_absent_frame():
    rig = _Rig(_maps("HHA"))
    read = rig.run()
    assert read.outcome is SOLVED and read.detail == "rune absent on 5 frames"
    assert read.looks == 7 and read.absent_run == 5
    assert [_index(t) for _, t in read.minimaps] == list(range(7))  # frames 0-6, each looked at once
    assert read.panel_gone is None and read.panel_frame is None
    assert rig.no_panel_check()
    assert read.t_end_ns < WINDOW_END


def test_2_the_rune_staying_with_the_panel_gone_is_failed_after_the_window():
    rig = _Rig(_maps("H"))
    read = rig.run()
    assert read.outcome is FAILED and read.detail == "rune still shown, panel gone"
    assert read.panel_gone is True
    assert read.looks == IN_WINDOW and read.absent_run == 0
    assert rig.shared.reads == 150  # one read per 20 ms poll over the 3 s window
    assert rig.frames.calls == 1 and rig.a.calls == 1
    assert rig.frames.times[0] > WINDOW_END and rig.a.times[0] > WINDOW_END  # after the window's end
    assert rig.a.frames[0] is FULL
    assert read.panel_frame is not None and read.panel_frame[0] is FULL
    assert read.panel_frame[1] == rig.frames.stamps[0]
    assert read.t_end_ns > rig.a.times[0]


# The Stage A box against panel_xyxy (400, 300, 600, 400): IoU below PANEL_SAME_IOU is the panel gone, at or above it
# the panel still shown. The two IoU 1/3 boxes are the panel shifted half its width or height (they tell `_iou`'s min
# and max apart); the last box lies off both axes (no overlap on either).
@pytest.mark.parametrize("box, iou, outcome", [
    ((400, 300, 600, 330), 0.3, FAILED), ((400, 300, 600, 349), 0.49, FAILED), ((400, 300, 600, 350), 0.5, UNKNOWN),
    ((400, 300, 600, 380), 0.8, UNKNOWN), ((500, 350, 700, 450), 5000 / 35000, FAILED),
    ((300, 250, 500, 350), 5000 / 35000, FAILED), ((420, 310, 620, 410), 16200 / 23800, UNKNOWN),
    ((500, 300, 700, 400), 1 / 3, FAILED), ((400, 350, 600, 450), 1 / 3, FAILED), ((700, 500, 800, 600), 0.0, FAILED)])
def test_2_a_box_below_panel_same_iou_is_the_panel_gone(box, iou, outcome):
    rig = _Rig(_maps("H"), panel=(box,))
    read = rig.run()
    assert read.outcome is outcome, iou
    if outcome is UNKNOWN:
        assert read.detail == "panel still shown" and read.panel_gone is False
    else:
        assert read.detail == "rune still shown, panel gone" and read.panel_gone is True
    assert read.panel_frame is not None and read.panel_frame[0] is FULL


def test_3_a_broken_run_restarts_and_a_window_ending_on_3_absent_frames_is_unknown():
    rig = _Rig(_maps("AAAAHAAAAH"))
    read = rig.run()
    assert read.outcome is not SOLVED
    assert read.outcome is FAILED and read.looks == IN_WINDOW  # the rune stayed to the end: the panel check ran
    assert rig.a.calls == 1
    rig = _Rig(_maps("H" * (IN_WINDOW - 3) + "A"))  # frames 97-99, the window's last three, absent
    read = rig.run()
    assert read.outcome is UNKNOWN and read.detail == "rune absent on the last 3 frames only"
    assert read.absent_run == 3 and read.looks == IN_WINDOW
    assert read.panel_gone is None and rig.no_panel_check()


def test_4_another_icon_is_not_the_rune_and_a_small_move_is_still_the_rune():
    other = (RUNE_TL[0] + 30, RUNE_TL[1])  # 30 px away
    frame = _minimap(0, others=(other,))
    assert {m.pos for m in LOCATOR.locate_all(frame).unwrap()} == {RUNE_POS, (RUNE_POS[0] + 30, RUNE_POS[1])}
    rig = _Rig(_maps("HHA", others=(other,)))
    read = rig.run()
    assert read.outcome is SOLVED and read.looks == 7


# The rune moved by (dx, dy) all window: up to outcome_spot_px (4) on each axis it is still here (the panel check runs
# and finds no panel: FAILED), from 5 on either axis it is another icon and the rune is absent (SOLVED).
@pytest.mark.parametrize("dx, dy, outcome", [
    (3, 0, FAILED), (4, 0, FAILED), (-4, 0, FAILED), (0, 4, FAILED), (0, -4, FAILED), (4, -4, FAILED),
    (5, 0, SOLVED), (-5, 0, SOLVED), (0, 5, SOLVED), (0, -5, SOLVED)])
def test_4_a_rune_moved_up_to_outcome_spot_px_is_still_here(dx, dy, outcome):
    moved = (RUNE_TL[0] + dx, RUNE_TL[1] + dy)
    assert LOCATOR.locate(_minimap(0, moved)).unwrap() == (RUNE_POS[0] + dx, RUNE_POS[1] + dy)
    rig = _Rig([_minimap(k, moved) for k in range(N_FRAMES)])
    assert rig.run().outcome is outcome


def _chr_cover(chr_tl: tuple[int, int]) -> float:
    """The part of the rune's mask pixels the chr icon with its top-left at `chr_tl` covers."""
    rune = np.zeros((82, 162), bool)
    _paste(rune, RUNE_TL, np.ones_like(ICON_ON), ICON_ON)
    covered = np.zeros_like(rune)
    _paste(covered, chr_tl, np.ones_like(CHR_ON), CHR_ON)
    return float((rune & covered).sum() / ICON_ON.sum())


def test_4b_the_character_icon_beside_the_rune_does_not_read_as_solved():
    # The chr icon's centre at the in-reach offset (reach_px on x, rune_dy_px on y) from the rune's centre covers more
    # than 10% of the rune's mask pixels, so it moves out along x until it covers at most 10% (as C13 test 4).
    ch, cw = CHR_ON.shape
    dx, dy = PARAMS.reach_px, PARAMS.rune_dy_px
    assert (dx, dy) == (3, 0)

    def chr_tl(dx: int) -> tuple[int, int]:
        return RUNE_POS[0] + dx - cw // 2, RUNE_POS[1] + dy - ch // 2

    assert _chr_cover(chr_tl(dx)) > 0.10
    while _chr_cover(chr_tl(dx)) > 0.10:
        dx += 1
    cover = _chr_cover(chr_tl(dx))
    assert (dx, round(cover, 3)) == (9, 0.063)  # the cover used: 7 of the rune's 111 mask pixels
    loose = RuneLocator(ICON_GRAY, ICON_MASK, min_score=0.8)
    rig = _Rig([_minimap(k, chr_at=chr_tl(dx)) for k in range(N_FRAMES)], locator=lambda shared: _Spy(loose, shared))
    read = rig.run()
    assert read.outcome is not SOLVED
    assert read.outcome is FAILED and read.absent_run == 0 and rig.a.calls == 1  # the panel check ran


def test_5_a_frozen_minimap_and_no_minimap_are_no_new_minimap_frame():
    frozen = _minimap(0)
    rig = _Rig(timeline=[(T_KEYS - FRAME_NS, frozen)])  # one object all along, published before the keys
    read = rig.run()
    assert read.outcome is UNKNOWN and read.detail == "no new minimap frame in 3 s"
    assert rig.locator.calls == 1 and read.looks == 1  # matched once: the identity rule
    assert read.panel_gone is None and rig.no_panel_check()
    rig = _Rig(timeline=[(_due(k), None) for k in range(N_FRAMES)])
    read = rig.run()
    assert read.outcome is UNKNOWN and read.detail == "no new minimap frame in 3 s"
    assert rig.locator.calls == 0 and read.looks == 0 and read.minimaps == ()
    assert rig.shared.reads == 150 and rig.no_panel_check()


def test_5b_one_look_after_a_locator_failure_reads_as_the_replay_of_the_saved_case_does():
    # The first frame taken fails the locator, the next one is a look, then the minimap freezes. Only the looks are
    # saved (C18), so U21's replay of this case has one saved minimap and takes it as its first frame: both reads must
    # be "no new minimap frame", not the panel check (RUNE232-U19R m1).
    shown, frozen = _minimap(0), _minimap(1)
    live = _Rig(timeline=[(T_KEYS - FRAME_NS, shown), (_due(0), frozen)],
                locator=lambda shared: _Spy(LOCATOR, shared, fail_on=(1,)))
    read = live.run()
    assert live.locator.calls == 2 and read.looks == 1
    assert read.outcome is UNKNOWN
    assert read.detail == "no new minimap frame in 3 s (last locator failure: bad frame: test)"
    assert read.panel_gone is None and live.no_panel_check()
    replay = _Rig(timeline=[(T_KEYS - FRAME_NS, read.minimaps[0][0])])  # the saved look, the only frame there is
    again = replay.run()
    assert (again.outcome, again.looks) == (read.outcome, read.looks)
    assert again.detail == "no new minimap frame in 3 s" and replay.no_panel_check()


def test_6_locator_failures_are_no_look_and_neither_add_to_nor_break_the_run():
    rig = _Rig(_maps("H"), locator=lambda shared: FakeLocator(shared, [Failure("bad frame: test")]))
    read = rig.run()
    assert read.outcome is UNKNOWN
    assert read.detail == "no new minimap frame in 3 s (last locator failure: bad frame: test)"
    assert rig.locator.calls == IN_WINDOW and read.looks == 0 and read.minimaps == ()
    assert rig.no_panel_check()
    absent, here, failed = Success(()), Success((RuneMatch(RUNE_POS, 0.95),)), Failure("bad frame: test")
    script = [absent, absent, failed, absent, failed, absent, absent, here]
    rig = _Rig(_maps("H"), locator=lambda shared: FakeLocator(shared, script))
    read = rig.run()
    assert read.outcome is SOLVED and read.detail == "rune absent on 5 frames"
    assert rig.locator.calls == 7 and read.looks == 5


def test_7_the_window_is_counted_from_t_keys_done_ns():
    rig = _Rig(_maps("H"), start_ns=T_KEYS + S)  # the read starts 1 s after the keys
    read = rig.run()
    stamps = [t for _, t in read.minimaps]
    assert all(T_KEYS + S < t <= WINDOW_END for t in stamps)
    # the frame shown at the start (frame 33, due at 0.995 s) and then each frame due in the remaining 2 s, once
    assert [_index(t) for t in stamps] == list(range(_index(T_KEYS + S), IN_WINDOW))
    assert read.looks == IN_WINDOW - 33
    assert rig.shared.reads == 100  # 2 s of 20 ms polls: no read after the window's end
    assert rig.frames.times[0] > WINDOW_END and read.outcome is FAILED


def test_8_a_stop_ends_the_read_stopped_with_no_panel_check_and_no_further_look():
    rig = _Rig(_maps("H"), on_read=lambda k: rig.stop.set() if k == 3 else None)
    read = rig.run()
    assert read.outcome is STOPPED and read.detail == "stopped in the outcome window"
    assert rig.shared.reads == 3
    assert rig.locator.calls == 2 and read.looks == 2  # read 1 (at the keys) shows no frame yet; 2 and 3 are looks
    assert read.panel_gone is None and read.panel_frame is None and rig.no_panel_check()
    assert read.t_end_ns < WINDOW_END


def test_9_a_failed_panel_check_is_unknown():
    rig = _Rig(_maps("H"), full=("no frame: test",))
    read = rig.run()
    assert read.outcome is UNKNOWN and read.detail == "panel check: no frame: test"
    assert read.panel_gone is None and read.panel_frame is None
    assert rig.frames.calls == 1 and rig.a.calls == 0
    rig = _Rig(_maps("H"), panel=("Stage A: test",))
    read = rig.run()
    assert read.outcome is UNKNOWN and read.detail == "panel check: Stage A: test"
    assert read.panel_gone is None
    assert read.panel_frame is not None and read.panel_frame[0] is FULL and rig.a.calls == 1


@pytest.mark.parametrize("change", [{"outcome": AttemptOutcome.NO_PANEL}, {"t_keys_done_ns": None},
                                    {"panel_xyxy": None}], ids=["no_panel", "no_t_keys_done_ns", "no_panel_xyxy"])
def test_10_a_result_whose_keys_were_not_sent_is_a_value_error(change):
    rig = _Rig(_maps("H"), result=replace(SENT, **change))
    with pytest.raises(ValueError):
        rig.run()
    assert rig.shared.reads == 0 and rig.no_panel_check()


class _CopyProbe(np.ndarray):
    """A frame whose `copy()` records whether `lock` was held at that moment (as test_watch.py's)."""

    lock: threading.Lock
    copies_locked: list[bool]

    def copy(self, *args, **kwargs):
        self.copies_locked.append(self.lock.locked())
        return super().copy(*args, **kwargs)


def test_11_the_locator_runs_outside_the_lock_on_a_copy_and_minimaps_holds_exactly_the_looks():
    published = [m.view(_CopyProbe) for m in _maps("HA")]
    rig = _Rig(published, locator=lambda shared: _Spy(LOCATOR, shared, fail_on={3}))
    for probe in published:
        probe.lock, probe.copies_locked = rig.shared.minimap_frame_lock, []
    read = rig.run()
    # calls: 1 here, 2 absent, 3 a Failure (no look), 4-7 absent -> SOLVED on call 7 with 6 looks
    assert read.outcome is SOLVED and rig.locator.calls == 7 and read.looks == 6
    assert rig.locator.locked == [False] * 7  # matched outside the frame lock
    assert rig.shared.reads_locked and all(rig.shared.reads_locked)  # the frame is read under it
    assert [probe.copies_locked for probe in published[:7]] == [[True]] * 7  # and copied under it, once each
    assert all(probe.copies_locked == [] for probe in published[7:])
    looked = [frame for i, frame in enumerate(rig.locator.frames) if i != 2]
    assert len(read.minimaps) == len(looked) and all(a is b for (a, _), b in zip(read.minimaps, looked))
    assert [_index(t) for _, t in read.minimaps] == [0, 1, 3, 4, 5, 6]
    stamps = [t for _, t in read.minimaps]
    assert stamps == sorted(stamps) and len(set(stamps)) == 6
    for (copy, _), k in zip(read.minimaps, [0, 1, 3, 4, 5, 6]):
        assert copy is not published[k] and np.array_equal(copy, published[k])
    published[0][:] = 200  # the capture thread never does this; the matched copy must not change if it did
    assert not np.array_equal(read.minimaps[0][0], published[0])
