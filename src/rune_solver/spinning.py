"""Spinning-arrow candidates (contract R6's solver part, task C10): classical angle readers and direction rules.

A spinning arrow shows a different angle in every frame of a burst. A `SpinSolver` turns an `ArrowSeries` (C8: one
square BGR crop per frame) into the direction it really points. `ComposedSolver` builds one from an `AngleReader` (one
crop -> an angle) and a `DirectionRule` (the angle track -> a direction):

- `KeypointsReader` (candidate 2) ports HX `debugging_scripts/opus5.5-2026-09-23-stageb-on-spinning/keypoints.py`
  :26-57, whose own header says "Claude-run, NOT user-verified". Mask the vivid red..green pixels that also differ from
  the crop's background, keep the biggest blob, take its long axis from the image moments, call the red end the tip, and
  read the angle from the base to the tip. HX `docs/learning/rune-cv-workflow/workflow-3-arrow-base-tip.md` "Where it
  can go wrong" applies: faded tails, the green-to-red colouring assumption, the biggest-blob assumption and constants
  that Claude fitted on the same crops.
- `ReversalRule` (candidate 3, HX `pipeline.py` :121-128 TODO): the arrow briefly steps against its spin, and the angle
  there is the real direction.
- `DwellRule`: a baseline, the direction the arrow spends the most time near. If it beats `reversal`, the spin is not
  uniform, and that is a finding to report.
- `ForwardBackForwardRule` (step T, `tell:forward-back-forward`): Hong's one tell in `data/runes/spin_videos/TELLS.md`,
  read literally. The smooth spin jerks forwards, steps back and jerks forwards again where the arrow really points.
- `TellThenReversalRule` (`tell-then-reversal`, ruling C213-D1-BYSCORE): the combined try, Hong's tell first and the
  turn-back (`reversal`) reading only when the tell gives no answer, in one try on the same frames.

Angles are degrees with 0 = right and 90 = up (image y negated), as HX `keypoints.py` :60-61. Every public function
returns a `returns.result` `Success`/`Failure`; the one `except` is in `ComposedSolver.solve`. The pose candidate
(C10b) adds itself to `all_candidates()` later; this module imports no model library.

`METHOD_NAME` and `RETRY_ORDER` are C11 step F's: the judged choice and step J's ranking, from the judge run named at
the constants below. `ACCURACY_UNVERIFIED` stays `True` and `ACCURACY_EVIDENCE` stays `""`: no score clears the label (H126). It comes off
only when Hong says so after trying the bot in game or on other spinning runes (see the constants below).
"""

import math
from collections import Counter
from collections.abc import Sequence
from typing import Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import Arrow
from src.rune_solver.burst import ArrowSeries

# keypoints constants, as HX keypoints.py :23-34 and :54-56 (BG_DIST 40 was fitted by Claude, see the module docstring)
BG_DIST = 40  # a pixel is arrow only if its Lab distance from the crop's background colour exceeds this
SAT_MIN = 150  # OpenCV 8-bit HSV: S and V run 0..255, H 0..180
VAL_MIN = 150
HUE_GREEN_MAX = 85  # H <= 85 is red .. orange .. yellow .. green ...
HUE_RED_MIN = 170  # ... and H >= 170 is the deepest red, which wraps round to just below 0
MIN_MASK_PIXELS = 30  # a smaller blob is not an arrow (C10 step A)
SHAFT_FRACTION = 0.4  # the back 40% of the arrow's length centres the base on the shaft
TIP_SLICE_PX = 2  # the front 2 px centre the tip on the arrowhead's point

# reversal
MAX_STEP_DEG = 150.0  # a bigger folded step is not counted: at a fast spin a step near +-180 can read as backwards

# tell:forward-back-forward (step T). Chosen from the words of Hong's tell, not fitted to his videos; C11 may change them.
SAME_PICTURE_DEG = 6.0  # a smaller change from the last picture is that picture read again: 2 x keypoints' +-3 deg test
JERK_PACE = 2.0  # a forward move at least this many times the spin's usual speed is a jerk


class AngleReader(Protocol):
    name: str

    def read(self, crop_bgr: np.ndarray) -> Result[float, str]:
        """The arrow's angle in degrees (0 right, 90 up) in one square BGR crop, or a Failure."""
        ...


class DirectionRule(Protocol):
    name: str

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        """One of the four directions from the angle track (one entry per crop, None where unreadable), or a Failure."""
        ...


class SpinSolver(Protocol):
    name: str

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        """One of `DIRECTIONS`, or a Failure. Never raises."""
        ...


def _nearest_direction(angle_deg: float) -> Arrow:
    """The direction whose +-45 degree sector holds the angle: 0 RIGHT, 90 UP, 180 LEFT, 270 DOWN.

    A boundary angle (45, 135, ...) belongs to the sector that starts there, so the choice is deterministic."""
    sector = int(((angle_deg + 45.0) % 360.0) // 90.0) % 4  # % 4: Python's float % can return exactly 360.0
    return (Arrow.RIGHT, Arrow.UP, Arrow.LEFT, Arrow.DOWN)[sector]


def _fold(step_deg: float) -> float:
    """A step between two angles folded into (-180, 180]."""
    folded = step_deg % 360.0
    return folded - 360.0 if folded > 180.0 else folded


class KeypointsReader:
    """Candidate 2: the arrow's base and tip from a colour mask and image moments (a port of HX `keypoints.py`).

    Expects a square 8-bit BGR crop with the arrow centred (C8's square). A crop with no vivid arrow, fewer than
    `MIN_MASK_PIXELS` arrow pixels, or an arrow with no green-to-red gradient is a Failure.
    """

    name: str = "keypoints"

    def read(self, crop_bgr: np.ndarray) -> Result[float, str]:
        if not isinstance(crop_bgr, np.ndarray) or crop_bgr.dtype != np.uint8 or crop_bgr.ndim != 3 \
                or crop_bgr.shape[2] != 3:
            return Failure("the crop is not an 8-bit BGR image")
        side = crop_bgr.shape[0]
        if crop_bgr.shape[1] != side:
            return Failure(f"the crop is {crop_bgr.shape[1]} x {side} px, not a square")

        # HX arrow_mask :26-36. The disc is the largest circle in the square; the corners outside it are background.
        yy, xx = np.mgrid[:side, :side]
        disc = (xx + 0.5 - side / 2) ** 2 + (yy + 0.5 - side / 2) ** 2 <= (side / 2) ** 2
        if disc.all():
            return Failure(f"the {side} x {side} px crop has no corner outside the disc to sample the background")
        lab = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2LAB).astype(np.float64)
        far_from_background = np.linalg.norm(lab - np.median(lab[~disc], axis=0), axis=2) > BG_DIST
        hue_img, saturation, value = cv2.split(cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2HSV))  # 8-bit: H in 0..180
        vivid = disc & far_from_background & (saturation > SAT_MIN) & (value > VAL_MIN) \
            & ((hue_img <= HUE_GREEN_MAX) | (hue_img >= HUE_RED_MIN))
        if not vivid.any():  # connectedComponentsWithStats gives only the background row, and argmax of nothing raises
            return Failure("no arrow-coloured pixels in the crop")
        _, labels, stats, _ = cv2.connectedComponentsWithStats(vivid.astype(np.uint8), connectivity=8)
        arrow = labels == 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))  # label 0 is the background
        pixels = int(arrow.sum())
        if pixels < MIN_MASK_PIXELS:
            return Failure(f"only {pixels} arrow-coloured pixels in the biggest blob (need {MIN_MASK_PIXELS})")

        # HX keypoints :39-57
        moments = cv2.moments(arrow.astype(np.uint8), binaryImage=True)
        theta = 0.5 * math.atan2(2 * moments["mu11"], moments["mu20"] - moments["mu02"])  # image coords, mod 180
        axis = np.array([math.cos(theta), math.sin(theta)])
        ys, xs = np.nonzero(arrow)
        px, py = xs + 0.5, ys + 0.5  # pixel i covers i..i+1
        centre_x, centre_y = px.mean(), py.mean()
        along = (px - centre_x) * axis[0] + (py - centre_y) * axis[1]
        hue = hue_img[ys, xs].astype(np.float64)
        hue[hue >= HUE_RED_MIN] -= 180  # deep red wraps to just below 0, so red < orange < yellow < green
        covariance = float(np.cov(along, hue)[0, 1])
        if covariance == 0.0:
            return Failure("the arrow has no green-to-red gradient, so its tip can't be told from its tail")
        if covariance > 0:  # hue rises along the axis, so it points at the green tail: flip
            axis, along = -axis, -along
        normal = np.array([-axis[1], axis[0]])
        across = (px - centre_x) * normal[0] + (py - centre_y) * normal[1]
        low, high = along.min() - 0.5, along.max() + 0.5  # the outer pixel edges, not centres
        centre = np.array([centre_x, centre_y])
        base = centre + axis * low + normal * across[along < low + SHAFT_FRACTION * (high - low)].mean()
        tip = centre + axis * high + normal * across[along > high - TIP_SLICE_PX].mean()
        # image y points down, so the angle negates it
        return Success(math.degrees(math.atan2(-(tip[1] - base[1]), tip[0] - base[0])) % 360.0)


class ReversalRule:
    """Candidate 3: the arrow briefly steps against its spin, and the angle there is the real direction.

    Each step between two readable neighbouring frames is folded into (-180, 180]. Steps bigger than `MAX_STEP_DEG`
    are not counted at all, neither for the spin sign nor as reversals. The spin sign is the sign of the median counted
    step; a reversal is a counted step against it. The angle at a reversal is the angle the arrow had reached before
    stepping back, and goes to the nearest of the four directions. The most common direction wins; a tie, no reversal,
    no spin and no readable angle are Failures.
    """

    name: str = "reversal"

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        frames = len(angles)
        if not any(angle is not None for angle in angles):
            return Failure(f"no readable angle in {frames} frames")
        steps: list[tuple[float, float]] = []  # (angle before the step, folded step)
        for before, after in zip(angles, angles[1:]):
            if before is None or after is None:
                continue
            step = _fold(after - before)
            if abs(step) <= MAX_STEP_DEG:
                steps.append((before, step))
        if not steps:
            return Failure(f"no usable angle step in {frames} frames")
        median = float(np.median([step for _, step in steps]))
        if median == 0.0:
            return Failure(f"the median angle step is 0 in {frames} frames: no spin direction to reverse")
        sign = 1.0 if median > 0 else -1.0
        votes = Counter(_nearest_direction(before) for before, step in steps if step * sign < 0)
        if not votes:
            return Failure(f"no reversal in {frames} frames")
        ranked = votes.most_common()
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            tied = ", ".join(direction.name for direction, count in ranked if count == ranked[0][1])
            return Failure(f"tie between {tied} with {ranked[0][1]} reversals each")
        return Success(ranked[0][0])


class DwellRule:
    """Baseline: the direction whose +-45 degree sector holds the most time.

    A frame holds from its stamp to the next frame's (the last one as long as the one before it). Frames with no
    readable angle hold no time for any direction. A tie, fewer than 2 frames, stamps that go backwards or do not
    advance, and no readable angle are Failures.
    """

    name: str = "dwell"

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        frames = len(angles)
        if frames < 2 or len(series.t_ns) != frames:
            return Failure(f"need at least 2 frames and one stamp each, got {frames} angles and {len(series.t_ns)} stamps")
        if not any(angle is not None for angle in angles):
            return Failure(f"no readable angle in {frames} frames")
        gaps = [later - earlier for earlier, later in zip(series.t_ns, series.t_ns[1:])]
        if min(gaps) < 0:
            return Failure("the frame stamps go backwards")
        holds = [*gaps, gaps[-1]]
        time_in: Counter[Arrow] = Counter()
        for angle, hold in zip(angles, holds):
            if angle is not None:
                time_in[_nearest_direction(angle)] += hold
        ranked = time_in.most_common()
        if ranked[0][1] == 0:
            return Failure("no time elapses between the frames")
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            tied = ", ".join(direction.name for direction, time in ranked if time == ranked[0][1])
            return Failure(f"tie between {tied} at {ranked[0][1]} ns each")
        return Success(ranked[0][0])


def _picture_tracks(angles: Sequence[float | None], t_ns: Sequence[int]) -> list[list[tuple[float, int]]]:
    """The pictures of an angle track as unbroken runs of (unwrapped angle, stamp of the picture's first frame).

    A frame within `SAME_PICTURE_DEG` of the last picture's angle shows that picture again and adds nothing. An
    unreadable frame, or a folded step bigger than `MAX_STEP_DEG`, ends the run; runs of one picture are dropped."""
    tracks: list[list[tuple[float, int]]] = [[]]
    last_read = 0.0  # the angle the reader gave for the current run's last picture
    for angle, stamp in zip(angles, t_ns):
        if angle is None:
            tracks.append([])
            continue
        track = tracks[-1]
        if not track:
            track.append((angle, stamp))
        else:
            step = _fold(angle - last_read)
            if abs(step) > MAX_STEP_DEG:
                tracks.append([(angle, stamp)])
            elif abs(step) < SAME_PICTURE_DEG:
                continue  # the same picture: keep measuring from its first frame
            else:
                track.append((track[-1][0] + step, stamp))
        last_read = angle
    return [track for track in tracks if len(track) >= 2]


class ForwardBackForwardRule:
    """Step T, Hong's Tell 1 in `data/runes/spin_videos/TELLS.md`. His words, typos kept: "the arrow spins at a fairly
    smooth and constant pace, but when it gets to the underlying direction its "actually" pointing it, that smoothness
    is disrupted: it jerks forwards, jerks backwards and then jerks forwards. [...] the closest direction where this
    occurs is the direction its pointing at (where the only acceptable directions are up, right, left and down)."

    Read literally on the angle track:
    - Pictures (`_picture_tracks`): a 60 fps video of a slower game shows each picture twice, and the reader's angle
      wobbles between the copies, so a change under `SAME_PICTURE_DEG` is no move.
    - Moves: each move between two pictures has a speed, its step over the time between the pictures' first frames.
      The pace is the median speed; the spin sign is the sign of the median signed speed.
    - His pattern: a forward jerk (a move with the spin at `JERK_PACE` times the pace or more), one or more moves
      against the spin, and a forward jerk, with no other move between them. A move belongs to one pattern at most.
    - The answer: the middle of the stretch of angles a pattern covers, from the picture before its first jerk to the
      picture after its last, goes to the nearest of the four directions. With several patterns the most common
      direction wins; a tie, no pattern, no move and no readable angle are Failures.
    - Limit (review C211-C10T-R, not fixed): the speed comes from the pictures' first-frame stamps, so a picture shown
      a frame longer or shorter than the others changes the speed of the move after it. With pictures shown 2 frames
      each, a 3x jerk after a picture shown 3 frames, and a steady step after one shown 1 frame, both read exactly
      `JERK_PACE` x the pace and count as jerks; a jerk after a picture shown 4 frames does not (test 7e). The 60 fps
      clips show 30-34 pictures a second (C213-SPINFIT), so some pictures there are shown 1 frame.
    """

    name: str = "tell:forward-back-forward"

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        frames = len(angles)
        if len(series.t_ns) != frames:
            return Failure(f"need one stamp per angle, got {frames} angles and {len(series.t_ns)} stamps")
        if not any(angle is not None for angle in angles):
            return Failure(f"no readable angle in {frames} frames")
        if any(later <= earlier for earlier, later in zip(series.t_ns, series.t_ns[1:])):
            return Failure("the frame stamps do not advance")
        tracks = _picture_tracks(angles, series.t_ns)
        speeds = [[(after - before) / (t_after - t_before) for (before, t_before), (after, t_after)
                   in zip(track, track[1:])] for track in tracks]  # degrees per ns, one per move
        every = [speed for track_speeds in speeds for speed in track_speeds]
        if not every:
            return Failure(f"no move between two pictures in {frames} frames")
        median = float(np.median(every))
        if median == 0.0:
            return Failure(f"the median move is 0 in {frames} frames: no spin direction")
        sign = 1.0 if median > 0 else -1.0
        jerk_speed = JERK_PACE * float(np.median(np.abs(every)))
        votes: Counter[Arrow] = Counter()
        for track, track_speeds in zip(tracks, speeds):
            kinds = ["jerk" if speed * sign > 0 and abs(speed) >= jerk_speed else "back" if speed * sign < 0
                     else "steady" for speed in track_speeds]
            first = 0
            while first < len(kinds):
                if kinds[first] != "jerk":
                    first += 1
                    continue
                last = first + 1
                while last < len(kinds) and kinds[last] == "back":
                    last += 1
                if last > first + 1 and last < len(kinds) and kinds[last] == "jerk":
                    stretch = [angle for angle, _ in track[first:last + 2]]  # move k runs from picture k to k + 1
                    votes[_nearest_direction((min(stretch) + max(stretch)) / 2)] += 1
                    last += 1
                first = last
        if not votes:
            return Failure(f"no forward jerk, step back and forward jerk in {frames} frames")
        ranked = votes.most_common()
        if len(ranked) > 1 and ranked[0][1] == ranked[1][1]:
            tied = ", ".join(direction.name for direction, count in ranked if count == ranked[0][1])
            return Failure(f"tie between {tied} with {ranked[0][1]} jerks each")
        return Success(ranked[0][0])


class TellThenReversalRule:
    """The combined try (ruling C213-D1-BYSCORE; Hong, page orch213-1: "I dont care which way you read it as long as we
    answer the runes correctly"): `ForwardBackForwardRule` (his tell) on the angle track and, only when it gives no
    answer, `ReversalRule` (the turn-back reading) on the same track, in one try. Both failing is one Failure naming
    both reasons. C11's ranking puts it first when it ties with another candidate (`is_combined`)."""

    name: str = "tell-then-reversal"

    def __init__(self) -> None:
        self.tell = ForwardBackForwardRule()
        self.reversal = ReversalRule()

    def decide(self, series: ArrowSeries, angles: Sequence[float | None]) -> Result[Arrow, str]:
        told = self.tell.decide(series, angles)
        if is_successful(told):
            return told
        turned = self.reversal.decide(series, angles)
        if is_successful(turned):
            return turned
        return Failure(f"{self.tell.name}: {told.failure()}; then {self.reversal.name}: {turned.failure()}")


class ComposedSolver:
    """A `SpinSolver` from a reader and a rule; `name` is `f"{reader.name}+{rule.name}"`.

    The one place that catches: a reader or rule that raises becomes a Failure naming this solver.
    """

    def __init__(self, reader: AngleReader, rule: DirectionRule) -> None:
        self.reader = reader
        self.rule = rule
        self.name = f"{reader.name}+{rule.name}"

    def solve(self, series: ArrowSeries) -> Result[Arrow, str]:
        try:
            crops = len(series.crops)
            if crops < 2:
                return Failure(f"{self.name}: need at least 2 crops, got {crops}")
            angles: list[float | None] = []
            unreadable: list[str] = []
            for crop in series.crops:
                read = self.reader.read(crop)
                if is_successful(read):
                    angles.append(read.unwrap())
                else:
                    angles.append(None)
                    unreadable.append(read.failure())
            decided = self.rule.decide(series, angles)
            if not is_successful(decided):
                note = f" (the reader failed on {len(unreadable)} of {crops} crops; first: {unreadable[0]})" \
                    if unreadable else ""
                return Failure(f"{self.name}: {decided.failure()}{note}")
            direction = decided.unwrap()
            if not isinstance(direction, Arrow) or direction is Arrow.SPINNING:
                return Failure(f"{self.name}: the rule answered {direction!r}, not one of the four directions")
            return Success(direction)
        except Exception as error:  # the one catch: a reader or rule is not trusted to return a Result
            return Failure(f"{self.name}: {type(error).__name__}: {error}")


_KEYPOINTS = KeypointsReader()
_REVERSAL = ReversalRule()
_DWELL = DwellRule()
_TELL_FORWARD_BACK_FORWARD = ForwardBackForwardRule()
_TELL_THEN_REVERSAL = TellThenReversalRule()
# step T's tell rule after the two from step B, then the combined try; C11's ranking gives a tie to the combined try
# (`is_combined`) and keeps this order otherwise
_RULES: tuple[DirectionRule, ...] = (_REVERSAL, _DWELL, _TELL_FORWARD_BACK_FORWARD, _TELL_THEN_REVERSAL)

CANDIDATES: tuple[SpinSolver, ...] = tuple(
    ComposedSolver(reader, rule) for reader in (_KEYPOINTS,) for rule in _RULES)

# C11 step F: `judging.shipped_constants` of the judge run of 2026-11-20 on Hong's answers.csv (run log utc
# 2026-11-20T20:51:47Z, ingest batch 20261120T204401.367958Z; its summary.txt is in this commit's body, the run in
# `.superpowers/orchestrator/2026-10-21-phase1/notes/C217-JUDGE.md`): 14 of 14 spinning arrows right out of fold on 5
# runes, against Hong's reading, not game-confirmed. The combined try ties the turn-back reading (14 right, 0 wrong
# each) and takes the tie (C214-SPINBUILD-R-D1 = B). Classical candidates only: C10b's pose candidates mean a new judge
# run and a new step F. `tests/rune_solver/test_eval_spin.py` replays that run and pins both values.
METHOD_NAME: str = "keypoints+tell-then-reversal"  # the ship round's choice
RETRY_ORDER: tuple[str, ...] = (  # step J's ranking, METHOD_NAME first (DC9): C16 takes the next name for a new answer
    "keypoints+tell-then-reversal", "keypoints+reversal", "keypoints+tell:forward-back-forward", "keypoints+dwell")
ACCURACY_UNVERIFIED: bool = True  # stays True: no judging score clears it (C11 step F, H126); only Hong's word does
ACCURACY_EVIDENCE: str = ""  # "" while unverified; once Hong says so: "<decision id>, <date>: <his words>"


def is_combined(name: str) -> bool:
    """Whether a candidate name is a combined try (`<reader>+tell-then-reversal`): C11's ranking puts it before any
    candidate it ties with (ruling C213-D1-BYSCORE)."""
    return name.endswith(f"+{TellThenReversalRule.name}")


def all_candidates() -> tuple[SpinSolver, ...]:
    """Every candidate. C10b adds the pose reader's combinations here."""
    return CANDIDATES


def shipped_solver() -> SpinSolver:
    """The candidate named `METHOD_NAME`. A name that matches none is a configuration error (LookupError)."""
    for candidate in all_candidates():
        if candidate.name == METHOD_NAME:
            return candidate
    raise LookupError(f"METHOD_NAME {METHOD_NAME!r} names no candidate; the candidates are "
                      f"{[candidate.name for candidate in all_candidates()]}")
