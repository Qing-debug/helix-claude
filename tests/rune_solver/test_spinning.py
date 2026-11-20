"""Spinning-arrow candidates (task C10, contract R6): the `keypoints` angle reader, the `reversal` and `dwell` rules,
`ComposedSolver` and the candidate list.

Everything here is synthetic: an arrow drawn with `cv2.fillPoly` (green tail to red head, HX's colouring) on a flat
background, rotated by a scripted angle per frame. No `data/`, no HX path, no model.
"""

import math
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver import spinning
from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries, arrow_square
from src.rune_solver.spinning import (
    ACCURACY_EVIDENCE,
    ACCURACY_UNVERIFIED,
    CANDIDATES,
    METHOD_NAME,
    ComposedSolver,
    DirectionRule,
    DwellRule,
    ForwardBackForwardRule,
    KeypointsReader,
    ReversalRule,
    TellThenReversalRule,
    all_candidates,
    is_combined,
    shipped_solver,
)

REPO = Path(__file__).resolve().parents[2]

# The arrow in its own frame: x along the arrow with the tip at +x, y across. Shaft 8 wide and 28 long, head 16 wide and
# 12 long; 40 px end to end, as the game's sprite is (~41 px).
ARROW_POLYGON = np.array([(-20, -4), (8, -4), (8, -8), (20, 0), (8, 8), (8, 4), (-20, 4)], dtype=np.float64)
HALF_LENGTH = 20.0
_LEFT, _TOP, _RIGHT, _BOTTOM = arrow_square((0.0, 0.0, 40.0, 16.0))  # C8's square for a 40 x 16 box
SIDE = _RIGHT - _LEFT
GREY = (128, 128, 128)
# Brown close to the head's warm hues: it passes the saturation, value and hue gates (H 14, S 195, V 170 in OpenCV's
# 8-bit HSV), so only the distance-from-background gate keeps it out of the mask.
BROWN = (40, 100, 170)
BACKGROUNDS = {"grey": GREY, "brown": BROWN}


def draw_arrow(angle_deg: float, background_bgr: tuple[int, int, int]) -> np.ndarray:
    """A SIDE x SIDE BGR crop of the arrow pointing `angle_deg` (0 right, 90 up), green at the tail to red at the tip."""
    theta = math.radians(angle_deg)
    forward = np.array([math.cos(theta), -math.sin(theta)])  # image y points down
    sideways = np.array([math.sin(theta), math.cos(theta)])
    centre = np.array([(SIDE - 1) / 2, (SIDE - 1) / 2])  # fillPoly vertices sit on pixel centres
    points = centre + ARROW_POLYGON[:, :1] * forward + ARROW_POLYGON[:, 1:] * sideways
    shape = np.zeros((SIDE, SIDE), np.uint8)
    cv2.fillPoly(shape, [np.round(points * 16).astype(np.int32)], 255, lineType=cv2.LINE_8, shift=4)
    ys, xs = np.nonzero(shape)
    along = (xs - centre[0]) * forward[0] + (ys - centre[1]) * forward[1]
    hue = np.round(60 * (1 - np.clip((along + HALF_LENGTH) / (2 * HALF_LENGTH), 0, 1)))  # 60 = green .. 0 = red
    hsv = np.stack([hue, np.full_like(hue, 255), np.full_like(hue, 255)], axis=1).astype(np.uint8)[:, None, :]
    crop = np.empty((SIDE, SIDE, 3), np.uint8)
    crop[:] = background_bgr
    crop[ys, xs] = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)[:, 0, :]
    return crop


def angle_error(read: float, truth: float) -> float:
    return abs((read - truth + 180.0) % 360.0 - 180.0)


def series_of(crops: Sequence[np.ndarray], t_ns: Sequence[int] | None = None) -> ArrowSeries:
    stamps = tuple(range(0, len(crops) * 12_000_000, 12_000_000)) if t_ns is None else tuple(t_ns)
    return ArrowSeries(index=0, box_xyxy=(0.0, 0.0, 40.0, 16.0), crops=tuple(crops), t_ns=stamps, padded=False)


def blank_series(count: int, t_ns: Sequence[int] | None = None) -> ArrowSeries:
    return series_of([np.zeros((4, 4, 3), np.uint8) for _ in range(count)], t_ns)


def track_with_turn(turn_deg: float, per_frame: float, before: int = 12, after: int = 12) -> list[float]:
    """Angles moving `per_frame` deg per frame that reach `turn_deg` after `before` steps, step back half a step, and
    then carry on in the original direction."""
    angles = [(turn_deg - per_frame * before) % 360.0]
    for _ in range(before):
        angles.append((angles[-1] + per_frame) % 360.0)
    angles.append((angles[-1] - per_frame / 2) % 360.0)
    for _ in range(after):
        angles.append((angles[-1] + per_frame) % 360.0)
    return angles


def decided(rule: DirectionRule, angles: Sequence[float | None],
            t_ns: Sequence[int] | None = None) -> Result[Arrow, str]:
    return rule.decide(blank_series(len(angles), t_ns), angles)


def test_1_keypoints_reads_each_of_24_angles_within_3_degrees_on_both_backgrounds():
    reader = KeypointsReader()
    assert reader.name == "keypoints"
    for background_name, background in BACKGROUNDS.items():
        errors: dict[int, float] = {}
        for truth in range(0, 360, 15):
            read = reader.read(draw_arrow(truth, background))
            assert is_successful(read), (background_name, truth, read)
            assert 0.0 <= read.unwrap() < 360.0
            errors[truth] = angle_error(read.unwrap(), truth)
        worst = max(errors, key=lambda truth: errors[truth])
        assert errors[worst] <= 3.0, (background_name, worst, errors[worst])

    # only the biggest blob is the arrow: a 4 x 4 orange speck inside the disc, away from the arrow, changes nothing
    for background in BACKGROUNDS.values():
        specked = draw_arrow(60.0, background)
        specked[2:6, SIDE // 2 - 2:SIDE // 2 + 2] = (0, 128, 255)  # BGR orange: vivid, inside the HSV hue range
        assert (specked != draw_arrow(60.0, background)).any()
        read = reader.read(specked)
        assert is_successful(read) and angle_error(read.unwrap(), 60.0) <= 3.0

    # nothing to read: a blank crop, a crop with no square shape, a crop that is not 8-bit BGR, an arrow of one hue
    for background in BACKGROUNDS.values():
        blank = np.empty((SIDE, SIDE, 3), np.uint8)
        blank[:] = background
        read = reader.read(blank)
        assert not is_successful(read)
        assert "arrow-coloured" in read.failure()
    assert not is_successful(reader.read(draw_arrow(30.0, GREY)[:, : SIDE - 5]))  # not square
    assert not is_successful(reader.read(draw_arrow(30.0, GREY)[:, :, 0]))  # one channel
    assert not is_successful(reader.read(draw_arrow(30.0, GREY).astype(np.float32)))  # not 8-bit
    assert not is_successful(reader.read(np.zeros((2, 2, 3), np.uint8)))  # smaller than its own corner sample
    one_hue = draw_arrow(30.0, GREY)
    one_hue[np.any(one_hue != GREY, axis=2)] = (0, 0, 255)  # the arrow, all red
    assert not is_successful(reader.read(one_hue))  # no green-to-red gradient: head and tail can't be told apart


def test_1b_keypoints_refuses_a_blob_under_30_pixels_and_reads_one_of_exactly_30():
    """A vivid blob that passes every colour gate but is smaller than `MIN_MASK_PIXELS` is not an arrow (C10 step A);
    one of exactly `MIN_MASK_PIXELS` is (C205-R12 U2-m1: without that side `<` and `<=` read the same)."""
    reader = KeypointsReader()
    assert spinning.MIN_MASK_PIXELS == 30
    for background in BACKGROUNDS.values():
        tiny = np.empty((SIDE, SIDE, 3), np.uint8)
        tiny[:] = background
        centre = SIDE // 2
        tiny[centre - 2:centre + 3, centre - 2:centre + 3] = (0, 0, 255)  # a 25-pixel red square inside the disc
        read = reader.read(tiny)
        assert not is_successful(read)
        assert "only 25" in read.failure() and "need 30" in read.failure(), read.failure()

        exact = np.empty((SIDE, SIDE, 3), np.uint8)
        exact[:] = background
        exact[centre - 2:centre + 3, centre - 3:centre] = (0, 255, 0)  # BGR green: 3 columns of 5 pixels ...
        exact[centre - 2:centre + 3, centre:centre + 3] = (0, 0, 255)  # ... beside 3 red ones: 30 pixels, one blob
        assert np.any(exact != background, axis=2).sum() == spinning.MIN_MASK_PIXELS
        read = reader.read(exact)
        assert is_successful(read), read
        assert angle_error(read.unwrap(), 0.0) <= 3.0  # red on the right is the tip: it points right


def test_2_reversal_finds_the_direction_where_the_spin_steps_back():
    rule = ReversalRule()
    assert rule.name == "reversal"
    # spinning anticlockwise (+12 deg/frame, angles rise) with one step back at 90 and at 180 degrees
    assert decided(rule, track_with_turn(90.0, 12.0)).unwrap() is Arrow.UP
    assert decided(rule, track_with_turn(180.0, 12.0)).unwrap() is Arrow.LEFT
    # spinning the other way with a step back at 270; the track crosses 0 on its way there
    assert decided(rule, track_with_turn(270.0, -12.0)).unwrap() is Arrow.DOWN
    assert decided(rule, track_with_turn(0.0, 12.0)).unwrap() is Arrow.RIGHT  # a turn at 0: the angles wrap around 360
    # the step back lands in the right sector whichever of the four it is near, and a slightly-off turn is rounded
    assert decided(rule, track_with_turn(100.0, 12.0)).unwrap() is Arrow.UP
    assert decided(rule, track_with_turn(265.0, -12.0)).unwrap() is Arrow.DOWN

    # no step back
    steady = [(12.0 * k) % 360.0 for k in range(30)]
    failure = decided(rule, steady)
    assert not is_successful(failure)
    assert failure.failure() == "no reversal in 30 frames"

    # a step near +-180 is not a reversal: +190 folds to -170, which would be one against the spin if it were counted
    track = [(12.0 * k) % 360.0 for k in range(10)]  # 0 .. 108
    track += [(track[-1] + 190.0) % 360.0]
    for _ in range(12):
        track.append((track[-1] + 12.0) % 360.0)
    assert len(track) == 23
    assert not is_successful(decided(rule, track))
    # ... also after a real reversal: that one still decides alone (counted, the vote would tie)
    real = track_with_turn(90.0, 12.0)
    after_jump = [*real, (real[-1] + 190.0) % 360.0]
    for _ in range(10):
        after_jump.append((after_jump[-1] + 12.0) % 360.0)
    assert decided(rule, after_jump).unwrap() is Arrow.UP

    # several reversals: the most common direction wins, a tie is a Failure
    two_up = track_with_turn(90.0, 12.0) + track_with_turn(90.0, 12.0) + track_with_turn(180.0, 12.0)
    assert decided(rule, two_up).unwrap() is Arrow.UP
    tie = track_with_turn(90.0, 12.0) + track_with_turn(180.0, 12.0)
    tied = decided(rule, tie)
    assert not is_successful(tied)
    assert "tie" in tied.failure()

    # unreadable frames: all None fails, a few None keep the rest usable, a single readable frame has no step
    assert not is_successful(decided(rule, [None] * 20))
    assert "no readable angle" in decided(rule, [None] * 20).failure()
    gappy: list[float | None] = list(track_with_turn(90.0, 12.0))
    gappy[3] = None
    gappy[20] = None
    assert decided(rule, gappy).unwrap() is Arrow.UP
    assert not is_successful(decided(rule, [10.0]))
    assert not is_successful(decided(rule, []))
    # no spin at all: the median step is 0, so there is no direction to step against
    assert not is_successful(decided(rule, [45.0] * 10))
    # a mismatch between the angles and the series is the caller's bug but still a Failure, never an exception
    assert not is_successful(rule.decide(blank_series(5), [1.0, 2.0, 3.0]))


def test_3_dwell_picks_the_direction_that_holds_the_most_time():
    rule = DwellRule()
    assert rule.name == "dwell"
    # one turn at 12 deg/frame, then a stall around 0 degrees: most frames are in the RIGHT sector
    angles = [(12.0 * k) % 360.0 for k in range(30)] + [355.0, 0.0, 3.0, 0.0, 358.0, 2.0, 0.0, 1.0] * 3
    assert decided(rule, angles).unwrap() is Arrow.RIGHT
    # all four sectors get the same number of frames, but the frames at 90 degrees are held three times as long
    cycle = [0.0, 90.0, 180.0, 270.0] * 5
    stamps = [0]
    for angle in cycle[:-1]:
        stamps.append(stamps[-1] + (30_000_000 if angle == 90.0 else 10_000_000))
    assert decided(rule, cycle, stamps).unwrap() is Arrow.UP
    # sector edges: 40 degrees is RIGHT, 50 is UP; None frames hold no time
    assert decided(rule, [40.0, 40.0, 50.0]).unwrap() is Arrow.RIGHT
    assert decided(rule, [None, 50.0, 50.0, None, 40.0]).unwrap() is Arrow.UP
    # a tie, no readable angle, one frame, no time elapsed, stamps that go backwards, a length mismatch: all Failure
    assert "tie" in decided(rule, [0.0, 180.0, 0.0, 180.0]).failure()
    assert "no readable angle" in decided(rule, [None] * 6).failure()
    assert not is_successful(decided(rule, [10.0]))
    assert not is_successful(decided(rule, [10.0, 100.0], [5, 5]))
    assert not is_successful(decided(rule, [10.0, 100.0, 200.0], [0, 20, 10]))
    assert not is_successful(rule.decide(blank_series(4), [1.0, 2.0]))


class _Reader:
    def __init__(self, name: str, angles: Sequence[float | None]) -> None:
        self.name = name
        self._angles = iter(angles)
        self.calls = 0

    def read(self, crop_bgr: np.ndarray) -> Result[float, str]:
        self.calls += 1
        angle = next(self._angles)
        return Failure("unreadable") if angle is None else Success(angle)


class _RaisingReader:
    name = "boom"

    def read(self, crop_bgr: np.ndarray) -> Result[float, str]:
        raise ValueError("reader exploded")


class _FixedRule:
    def __init__(self, name: str, answer: Result[Arrow, str]) -> None:
        self.name = name
        self._answer = answer
        self.calls = 0

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        self.calls += 1
        return self._answer


class _RaisingRule:
    name = "explode"

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        raise RuntimeError("rule exploded")


def test_4_composed_solver_names_short_series_and_raising_parts():
    solver = ComposedSolver(KeypointsReader(), ReversalRule())
    assert solver.name == "keypoints+reversal"
    assert ComposedSolver(_Reader("r", []), _FixedRule("x", Success(Arrow.UP))).name == "r+x"

    # a series of 0 or 1 crops fails before the reader or rule is touched
    reader, rule = _Reader("r", [1.0, 2.0]), _FixedRule("x", Success(Arrow.UP))
    for count in (0, 1):
        result = ComposedSolver(reader, rule).solve(blank_series(count))
        assert not is_successful(result)
        assert "at least 2" in result.failure()
    assert reader.calls == 0 and rule.calls == 0

    # a reader or a rule that raises is a Failure naming the part, not an exception
    for raising in (ComposedSolver(_RaisingReader(), _FixedRule("x", Success(Arrow.UP))),
                    ComposedSolver(_Reader("r", [1.0, 2.0, 3.0]), _RaisingRule())):
        result = raising.solve(blank_series(3))
        assert not is_successful(result)
        assert raising.name in result.failure() and "exploded" in result.failure()

    # a rule's answer must be one of the four directions: SPINNING, or a bare int, is a Failure
    for bad in (Arrow.SPINNING, 3):
        result = ComposedSolver(_Reader("r", [1.0, 2.0]), _FixedRule("x", Success(bad))).solve(blank_series(2))
        assert not is_successful(result)
    good = ComposedSolver(_Reader("r", [1.0, 2.0]), _FixedRule("x", Success(Arrow.LEFT))).solve(blank_series(2))
    assert good.unwrap() is Arrow.LEFT

    # when the rule fails, the reader's failures are in the message
    result = ComposedSolver(_Reader("r", [None, None, 5.0]), _FixedRule("x", Failure("rule says no"))).solve(blank_series(3))
    assert "rule says no" in result.failure() and "2 of 3" in result.failure() and "unreadable" in result.failure()

    # the real reader and rule on a rendered series: 12 deg/frame, a step back at 90 degrees
    for background_name, background in BACKGROUNDS.items():
        crops = [draw_arrow(angle, background) for angle in track_with_turn(90.0, 12.0)]
        result = solver.solve(series_of(crops))
        assert is_successful(result), (background_name, result)
        assert result.unwrap() is Arrow.UP


def test_5_candidates_are_unique_and_the_shipped_solver_is_one_of_them():
    names = [candidate.name for candidate in CANDIDATES]
    assert names and len(names) == len(set(names))
    assert {"keypoints+reversal", "keypoints+dwell"} <= set(names)
    assert all(candidate in all_candidates() for candidate in CANDIDATES)
    assert shipped_solver().name == METHOD_NAME
    assert shipped_solver() in all_candidates()
    assert isinstance(METHOD_NAME, str)
    # RETRY_ORDER (C11 step F, DC9): the shipped name first, each name once, every name a candidate C16 can look up
    retry = spinning.RETRY_ORDER
    assert isinstance(retry, tuple) and retry[0] == METHOD_NAME and len(retry) == len(set(retry))
    assert set(retry) <= {candidate.name for candidate in all_candidates()}  # C16 looks names up there (C10b adds pose)
    # C11 keeps this pin: the flag is set exactly while there is no evidence
    assert isinstance(ACCURACY_UNVERIFIED, bool) and isinstance(ACCURACY_EVIDENCE, str)
    assert ACCURACY_UNVERIFIED == (ACCURACY_EVIDENCE == "")
    for candidate in CANDIDATES:
        result = candidate.solve(blank_series(0))
        assert not is_successful(result)


def test_5b_a_method_name_that_is_no_candidate_is_reported_when_asked_for(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(spinning, "METHOD_NAME", "no such method")
    with pytest.raises(LookupError, match="no such method"):
        spinning.shipped_solver()


def test_6_importing_spinning_imports_no_ultralytics_torch_src_vision_or_src_route():
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        "import src.rune_solver.spinning\n"
        "print(any(m in sys.modules for m in ('ultralytics', 'torch', 'src.vision', 'src.route')))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "False"


def track_of(start_deg: float, steps: Sequence[float]) -> list[float]:
    """The angles from `start_deg` after each of `steps` (deg per frame), kept in 0..360."""
    angles = [start_deg % 360.0]
    for step in steps:
        angles.append((angles[-1] + step) % 360.0)
    return angles


def track_with_jerk(middle_deg: float, pace: float, before: int = 12, after: int = 12, back_steps: int = 2,
                    jump: float = 3.0) -> list[float]:
    """A spin of `pace` deg per frame with Hong's Tell 1 in it (TELLS.md): a forward jerk of `jump` x `pace`,
    `back_steps` steps of one pace backwards, a forward jerk of the same size, then the steady pace again.

    The jerk covers the angles from where it starts to where it ends; `middle_deg` is the middle of that stretch."""
    jerk, back = jump * pace, back_steps * pace
    start = middle_deg - (jerk - back / 2)  # the stretch runs from start to start + 2 * jerk - back
    return track_of(start - pace * before,
                    [pace] * before + [jerk] + [-pace] * back_steps + [jerk] + [pace] * after)


def test_7_tell_forward_back_forward_reads_the_middle_of_hongs_jerk():
    """Step T, Hong's Tell 1 (`data/runes/spin_videos/TELLS.md`): the arrow spins at a smooth, constant pace, and where
    it really points it jerks forwards, jerks backwards and jerks forwards again; the nearest of the four directions to
    where that happens is the answer. Built on synthetic tracks only (C10 Data rules)."""
    rule = ForwardBackForwardRule()
    assert rule.name == "tell:forward-back-forward"

    # the jerk's middle at each of the four directions, both spin senses, wrapping through 0
    assert decided(rule, track_with_jerk(90.0, 12.0)).unwrap() is Arrow.UP
    assert decided(rule, track_with_jerk(180.0, 12.0)).unwrap() is Arrow.LEFT
    assert decided(rule, track_with_jerk(270.0, -12.0)).unwrap() is Arrow.DOWN
    assert decided(rule, track_with_jerk(0.0, 12.0)).unwrap() is Arrow.RIGHT
    assert decided(rule, track_with_jerk(0.0, -12.0)).unwrap() is Arrow.RIGHT
    # one step back, or three with bigger jerks, is still his pattern
    assert decided(rule, track_with_jerk(90.0, 12.0, back_steps=1)).unwrap() is Arrow.UP
    assert decided(rule, track_with_jerk(180.0, -12.0, back_steps=3, jump=4.0)).unwrap() is Arrow.LEFT

    # the middle of the stretch decides, not where the jerk starts or how far it reaches: a jerk from 10 to 58 has its
    # middle at 34 (RIGHT) and reaches 46 (UP) before stepping back; one from 30 to 78 starts at 30 (RIGHT) and has its
    # middle at 54 (UP)
    assert decided(rule, track_with_jerk(34.0, 12.0)).unwrap() is Arrow.RIGHT
    assert decided(rule, track_with_jerk(54.0, 12.0)).unwrap() is Arrow.UP

    # a 60 fps video of a 30-pictures-a-second spin shows each picture twice, read a little differently each time: the
    # small wobble between the two copies is not a step back
    doubled = [(angle + wobble) % 360.0 for angle in track_with_jerk(180.0, 12.0) for wobble in (0.0, -2.0)]
    assert decided(rule, doubled).unwrap() is Arrow.LEFT
    steady_doubled = [(12.0 * k + wobble) % 360.0 for k in range(30) for wobble in (0.0, -2.0)]
    assert "no forward jerk" in decided(rule, steady_doubled).failure()

    # his whole pattern is needed, not any one part of it
    no_pattern = {
        "a step back alone": track_with_turn(90.0, 12.0),
        "a forward jump alone": track_of(0.0, [12.0] * 8 + [36.0] + [12.0] * 8),
        "a jump and steps back with no second jump": track_of(0.0, [12.0] * 8 + [36.0, -12.0, -12.0] + [12.0] * 8),
        "only the end, as at the start of a clip": track_of(0.0, [-12.0, -12.0, 36.0] + [12.0] * 12),
        "a steady step between the steps back and the second jump":
            track_of(0.0, [12.0] * 8 + [36.0, -12.0, 12.0, 36.0] + [12.0] * 8),
    }
    for what, track in no_pattern.items():
        result = decided(rule, track)
        assert not is_successful(result), what
        assert "no forward jerk" in result.failure(), (what, result)

    # the pace is per second, not per frame: the same jumps over three frames' time (frames the video dropped) are the
    # steady pace, not jerks
    track = track_of(0.0, [12.0] * 8 + [36.0, -12.0, -12.0, 36.0] + [12.0] * 8)
    even = [12_000_000 * k for k in range(len(track))]
    assert decided(rule, track, even).unwrap() is Arrow.UP  # 96 .. 144, middle 120
    slow_jumps = [0]
    for step in [12.0] * 8 + [36.0, -12.0, -12.0, 36.0] + [12.0] * 8:
        slow_jumps.append(slow_jumps[-1] + (36_000_000 if step == 36.0 else 12_000_000))
    assert "no forward jerk" in decided(rule, track, slow_jumps).failure()

    # several jerks: the most common direction wins, a tie is a Failure
    two_up = track_with_jerk(90.0, 12.0) + track_with_jerk(90.0, 12.0) + track_with_jerk(180.0, 12.0)
    assert decided(rule, two_up).unwrap() is Arrow.UP
    tied = decided(rule, track_with_jerk(90.0, 12.0) + track_with_jerk(180.0, 12.0))
    assert not is_successful(tied)
    assert "tie" in tied.failure()

    # unreadable frames: a few away from the jerk change nothing; one inside it breaks that jerk
    gappy: list[float | None] = list(track_with_jerk(90.0, 12.0))
    gappy[3] = None
    gappy[-3] = None
    assert decided(rule, gappy).unwrap() is Arrow.UP
    broken: list[float | None] = list(track_with_jerk(90.0, 12.0))
    broken[14] = None  # frames 12 .. 16 are the jerk: start, jump, back, back, jump
    assert "no forward jerk" in decided(rule, broken).failure()
    # a step near +-180 breaks the track too (test 7b); the pictures after it are a new track, read as usual
    after_half_turn = track_of(224.0, [12.0] * 8 + [190.0] + [12.0] * 8 + [36.0, -12.0, -12.0, 36.0] + [12.0] * 8)
    assert decided(rule, after_half_turn).unwrap() is Arrow.DOWN  # the jerk runs 246 .. 294 (224 + 382), middle 270
    # nothing to read: all None, no frames, one frame, no spin, angles that don't match the stamps, stamps backwards
    assert "no readable angle" in decided(rule, [None] * 20).failure()
    assert not is_successful(decided(rule, []))
    assert not is_successful(decided(rule, [10.0]))
    assert not is_successful(decided(rule, [45.0] * 10))
    assert not is_successful(rule.decide(blank_series(5), [1.0, 2.0, 3.0]))
    assert not is_successful(decided(rule, track, list(reversed(even))))

    # registered: every reader with this rule is a candidate (C10 step C), and the real reader decides a drawn series
    solver = ComposedSolver(KeypointsReader(), rule)
    assert solver.name == "keypoints+tell:forward-back-forward"
    assert solver.name in {candidate.name for candidate in all_candidates()}
    for background_name, background in BACKGROUNDS.items():
        crops = [draw_arrow(angle, background) for angle in track_with_jerk(270.0, -15.0)]
        result = solver.solve(series_of(crops))
        assert is_successful(result), (background_name, result)
        assert result.unwrap() is Arrow.DOWN


def test_7b_a_step_near_half_a_turn_ends_the_track_so_it_is_never_the_step_back(monkeypatch: pytest.MonkeyPatch):
    """Review C211-C10T-R minor 1: a step near +-180 can't be told forwards from backwards, so it ends the track."""
    rule = ForwardBackForwardRule()
    near_half_turn = track_of(0.0, [12.0] * 8 + [36.0, 190.0, 36.0] + [12.0] * 8)
    assert "no forward jerk" in decided(rule, near_half_turn).failure()
    # the break is what refuses it: with no break, the 190 (read as -170) is the step back between two jerks
    monkeypatch.setattr(spinning, "MAX_STEP_DEG", 180.0)  # no folded step is bigger than 180
    assert is_successful(decided(rule, near_half_turn))


def test_7c_two_jerks_need_a_step_back_between_and_a_move_counts_in_one_pattern_at_most():
    """Review C211-C10T-R minor 2: the two halves of the docstring's pattern rule that test 7 left open."""
    rule = ForwardBackForwardRule()
    two_jerks = track_of(0.0, [12.0] * 8 + [36.0, 36.0] + [12.0] * 8)
    assert "no forward jerk" in decided(rule, two_jerks).failure()
    # jerk, back, jerk, back, jerk: the middle jerk ends the first pattern and does not start a second. Alone it reads
    # UP (60 .. 120, middle 90); with one LEFT jerk on another track it ties, where counting it twice would win UP
    triple = track_of(324.0, [12.0] * 8 + [36.0, -12.0, 36.0, -12.0, 36.0] + [12.0] * 8)
    assert decided(rule, triple).unwrap() is Arrow.UP
    with_left = triple + [None] + track_with_jerk(180.0, 12.0)
    assert "tie between UP, LEFT with 1 jerks each" in decided(rule, with_left).failure()


def test_7d_a_slow_spin_is_measured_from_each_pictures_first_read():
    """Review C211-C10T-R minor 3: a frame under SAME_PICTURE_DEG from the last picture repeats it, and the next frame
    is still measured from that picture's first read, so a spin slower than SAME_PICTURE_DEG a frame still moves
    (here every second frame); measuring from each repeat would see no move at all."""
    rule = ForwardBackForwardRule()
    assert "no forward jerk" in decided(rule, track_of(0.0, [4.0] * 30)).failure()  # moves, but no jerk
    slow_pattern = track_of(0.0, [4.0] * 16 + [16.0, -8.0, 16.0] + [4.0] * 16)  # 64 .. 88, middle 76
    assert decided(rule, slow_pattern).unwrap() is Arrow.UP


def test_7e_uneven_picture_timing_is_a_documented_limit():
    """Review C211-C10T-R minor 4, a limit documented in `ForwardBackForwardRule`, not fixed: a move's speed is its
    step over the time between the two pictures' first frames, so a picture shown a frame longer or shorter than the
    others changes the speed of the move after it. With each picture shown 2 frames, one frame of shift brings a 3x
    jerk, or a steady step, to exactly JERK_PACE x the pace, which counts as a jerk; two frames take a jerk under it."""
    rule = ForwardBackForwardRule()

    def first_frames(shown: Sequence[int]) -> list[int]:
        """Each picture's first-frame stamp, from how many 16 ms frames each picture is shown."""
        stamps = [0]
        for frames in shown[:-1]:
            stamps.append(stamps[-1] + frames * 16_000_000)
        return stamps

    pattern = track_of(0.0, [15.0] * 8 + [45.0, -15.0, 45.0] + [15.0] * 8)  # 120 .. 195, middle 157.5
    even = [2] * len(pattern)
    assert decided(rule, pattern, first_frames(even)).unwrap() is Arrow.LEFT
    late = list(even)
    late[8] = late[10] = 3  # the picture before each jerk shown 3 frames: each jerk reads 2x the pace, still a jerk
    assert decided(rule, pattern, first_frames(late)).unwrap() is Arrow.LEFT
    later = list(even)
    later[8] = 4  # shown 4 frames: the first jerk reads 1.5x the pace, not a jerk, so no pattern
    assert "no forward jerk" in decided(rule, pattern, first_frames(later)).failure()
    # the other way: a steady step after a picture shown 1 frame reads 2x, a jerk, so a step back and one real jerk
    # after it read as his whole pattern
    no_first_jerk = track_of(0.0, [15.0] * 8 + [15.0, -15.0, 45.0] + [15.0] * 8)
    assert "no forward jerk" in decided(rule, no_first_jerk, first_frames(even)).failure()
    early = list(even)
    early[8] = 1
    assert is_successful(decided(rule, no_first_jerk, first_frames(early)))


def test_8_the_combined_try_reads_the_tell_first_then_the_turn_back_in_one_try():
    """Ruling C213-D1-BYSCORE: Hong's tell first; only when it gives no answer, the turn-back reading on the same
    track; both failing is one Failure naming both."""
    rule = TellThenReversalRule()
    # the tell and the turn-back disagree here: the jerk's stretch has its middle at 220 (LEFT), and the one step back
    # starts from 227.5 (DOWN); the combined try answers the tell's LEFT
    disagree = track_with_jerk(220.0, 15.0, back_steps=1)
    assert decided(ForwardBackForwardRule(), disagree).unwrap() is Arrow.LEFT
    assert decided(ReversalRule(), disagree).unwrap() is Arrow.DOWN
    assert decided(rule, disagree).unwrap() is Arrow.LEFT
    # no jerk, one half step back at 270: the tell has no answer, the turn-back reads DOWN
    turn_only = track_with_turn(270.0, 15.0)
    assert "no forward jerk" in decided(ForwardBackForwardRule(), turn_only).failure()
    assert decided(rule, turn_only).unwrap() is Arrow.DOWN
    # a smooth spin with no step back: both fail, and the Failure names both
    smooth = track_of(0.0, [15.0] * 24)
    failure = decided(rule, smooth).failure()
    assert "tell:forward-back-forward: no forward jerk" in failure and "then reversal: no reversal" in failure

    # registered after the other rules, and the only kind of name `is_combined` knows
    solver = ComposedSolver(KeypointsReader(), rule)
    assert solver.name == "keypoints+tell-then-reversal"
    names = [candidate.name for candidate in all_candidates()]
    assert names[-1] == solver.name
    assert [name for name in names if is_combined(name)] == [solver.name]
