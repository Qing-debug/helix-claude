"""One rune solve attempt (plan contract R7, `AttemptResult` and `attempt`; plan task C16, build unit U17).

`attempt` presses the interact key (Space), waits for the rune panel, reads its four arrows, works out the spinning ones from one burst
and presses the arrow keys in one `InputLayer.sequence`, one tap per arrow, left to right (Hong, QB91). Every way it
can fail comes back as an `AttemptResult` whose `outcome` names it; it never raises, and it needs no `try`, because
every call it makes returns a `Result`. A stop seen at any step before the arrow keys ends it `STOPPED` with nothing
more sent. `outcome is None` means the arrow keys were sent and C17 reads what happened.

Refused is not sent (H154): a list the board surely did not play (`_REFUSED`) is no key press. The arrow keys end
`ARROWS_IGNORED` with `pressed` None (the chosen answer is in `detail`); Space ends `NO_PANEL` at once, with no panel
wait. A list the board played only in part (`NOTIFY_FAILED`) is still a try, marked `arrows_cut`.

No repeated failed answer (DC9, PC201; build unit U18): `avoid` holds the rune's `(read, pressed)` pairs that already
failed (C18 passes them). When a read with a spinning arrow would press one of them again, the next methods of
`spinning.RETRY_ORDER` solve the same burst, in order, and the first new answer is pressed ("retry method <name>" in
`detail`); with none new, the shipped answer is pressed again and `detail` says so. A read with no spinning arrow
ignores `avoid`.

The stimuli are DC6's: Space carries `t_arrived_ns`, the arrow keys the stamp of the frame the panel was read on, or of
the last burst frame when an arrow spun. `clock` must be the clock of those stamps (perf_counter_ns) at runtime. The
attempt never calls `release_all` and sleeps only in the panel wait.

With a farm (DES-B5a 2.1, 2.4; `hooks.RuneHooks`), three keywords: `interact_key` replaces Space; `may_press` is asked
right before the interact key (with that key's stimulus) and right before the arrow keys (with theirs, so its pictures
are newer than the burst), and a no ends the attempt `GUARDED` without that key; `panel_seen` hears where the panel is
the moment Stage A gives its first box. The guard may take 1 s, so the stop event is looked at again after it. None of
them is caught: a hook that raises is a bug in the farm, and it ends the run (2.4).

The outcome part (contract R7's `PANEL_SAME_IOU`, `OutcomeRead` and `read_outcome`; plan task C17, build unit U19)
reads what the arrow keys did, by DC4's rule: the rune icon gone from the minimap for `gone_frames` frames in a row
within `outcome_window_s` of the keys is `SOLVED`; the rune still shown at the window's end with the panel gone from
the screen is `FAILED`; anything else is `UNKNOWN`. It reads the shared minimap itself at frame rate, by the watch's
frame-identity rule (`watch.py`, C14 step 1), because `gone_frames` looks at the watch's 1 Hz would outlast the
window. Where the plan is silent or says two things:
- The first look may be older than the keys (it is whatever the capture thread last published, and no frame stamp is
  read), so a window with one look or none has seen no new minimap frame and is `UNKNOWN` "no new minimap frame"
  (plan C17 test 5: a frozen minimap is matched once and reads so). Counting looks, not frames taken, makes the live
  read and the replay of the saved looks (U21) agree.
- A locator `Failure` takes the frame (it is not matched again) but is no look: it neither adds to nor ends a run of
  absent looks.
- `panel_frame` is kept whenever the panel check's `full_frame` succeeded, a `find` failure too.

`read_outcome` is wrong whenever she stands within 5 px of the icon, because her dot hides it: every wrong answer then
reads as `SOLVED`. DES-B5a 2.5 replaces it. `wait_outcome` and `judge_look` (U6a) are the two parts that walk nowhere;
`trip.RuneTrip._judge` joins them with the step away between them (U6b), and `read_outcome` goes in U7a.
"""

import threading
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import partial

import numpy as np
from returns.pipeline import is_successful

from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.input.protocol import Key
from src.route.ports import Clock
from src.rune_solver import spinning
from src.rune_solver.arrows import Arrow, ArrowBox, PanelRead, keys_for
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.burst import ArrowSeries, burst_region, crop_arrow_series, to_frame_xyxy
from src.rune_solver.detector import ArrowDetector, PanelDetector, ReadError, read_panel
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.runtime import FrameSource
from src.rune_solver.spawn import RuneLocator, RuneMatch
from src.rune_solver.spinning import SpinSolver

_NS_PER_S = 1_000_000_000
_LINK_DOWN = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})  # as trip.py's and the walker's
_REFUSED = frozenset({InputError.REJECTED, InputError.TOO_LONG})  # H154: the key list surely did not play (the board
#   answered so, or the PC never sent it)
PANEL_EXPECT_S = 12.0  # how long after its picture a panel's box counts as expected: the game's 10 s and the outcome
PANEL_MOVED_IOU = 0.9  # a box that overlaps the last reported one less than this is reported again (a panel that is
#   still opening gives a small first box)
_NO_NEW_ANSWER = "no retry method gives a new answer: pressed the shipped answer again"


@dataclass(frozen=True)
class AttemptResult:
    outcome: AttemptOutcome | None  # None: the arrow keys were sent and C17 reads the result; else NO_PANEL,
    #   BAD_READ, ARROWS_IGNORED, GUARDED, STOPPED or LINK_DOWN (SOLVED / FAILED / UNKNOWN are C17's)
    read: tuple[str, ...] | None  # Arrow names of the last read that found a panel (a WRONG_COUNT read too)
    pressed: tuple[str, ...] | None  # Key names passed to sequence; None if nothing was sent (not called, the guard
    #   said no, or the list was refused, H154)
    detail: str  # "" or the reason; an input error that did not end the attempt is named here
    spinning_method: str | None  # spin.name when any arrow read SPINNING
    accuracy_unverified: bool  # False when no arrow spun; else not (spin.name == METHOD_NAME and not ACCURACY_UNVERIFIED)
    panel_xyxy: tuple[int, int, int, int] | None  # full-frame px of the panel read (C17's "panel gone" check)
    burst: tuple[tuple[np.ndarray, int], ...]  # the burst frames, () when none was taken (C18 saves them)
    burst_region: tuple[int, int, int, int] | None
    t_space_ns: int | None  # clock time when the Space tap returned; None when nothing went out (not called, refused)
    t_panel_ns: int | None  # the stamp of the frame read_panel succeeded on (C22 measures panel_wait_s, N4 B21)
    t_read_ns: int | None  # the arrows' stimulus (DC6): the panel frame's stamp, or the last burst frame's
    t_keys_done_ns: int | None  # clock time when sequence returned: C17's outcome window starts here
    space_failed: bool = False  # the Space tap was refused, or returned an error that did not end the attempt (C16
    #   step 2): the key may never have reached the game, so C18 step 4 sends no rope key after it (RUNE225-F1R-m1)
    arrows_cut: bool = False  # NOTIFY_FAILED on the arrow keys: the board played only part of the list, so the answer
    #   was never fully typed and C18 rules it out for no later attempt (H154)
    t_panel_first_ns: int | None = None  # the stamp of this attempt's first picture with a panel box, whatever the
    #   arrow model then said of it; None: no box. The game closes the panel about 10 s after it (DES-B5a 2.5)


@dataclass
class _Progress:
    """What the attempt has found so far; `end` makes the `AttemptResult` from it."""

    spin_name: str
    read: tuple[str, ...] | None = None
    pressed: tuple[str, ...] | None = None
    details: list[str] = field(default_factory=list)
    panel_xyxy: tuple[int, int, int, int] | None = None
    burst: tuple[tuple[np.ndarray, int], ...] = ()
    burst_region: tuple[int, int, int, int] | None = None
    t_space_ns: int | None = None
    t_panel_ns: int | None = None
    t_read_ns: int | None = None
    t_keys_done_ns: int | None = None
    space_failed: bool = False
    arrows_cut: bool = False
    t_panel_first_ns: int | None = None

    def end(self, outcome: AttemptOutcome | None, detail: str = "") -> AttemptResult:
        spun = self.read is not None and Arrow.SPINNING.name in self.read
        # read at call time, so a later C11 change of the constants needs no edit here (C16)
        verified = self.spin_name == spinning.METHOD_NAME and not spinning.ACCURACY_UNVERIFIED
        return AttemptResult(
            outcome=outcome, read=self.read, pressed=self.pressed,
            detail="; ".join(text for text in (*self.details, detail) if text),
            spinning_method=self.spin_name if spun else None, accuracy_unverified=spun and not verified,
            panel_xyxy=self.panel_xyxy, burst=self.burst, burst_region=self.burst_region, t_space_ns=self.t_space_ns,
            t_panel_ns=self.t_panel_ns, t_read_ns=self.t_read_ns, t_keys_done_ns=self.t_keys_done_ns,
            space_failed=self.space_failed, arrows_cut=self.arrows_cut, t_panel_first_ns=self.t_panel_first_ns)


def _names(boxes: tuple[ArrowBox, ...]) -> tuple[str, ...]:
    return tuple(box.cls.name for box in boxes)


def _key_name(key: Key) -> str:
    name = key.name
    assert name is not None  # keys_for gives single keys (arrows.py `_KEY_FOR`), never a combined flag
    return name


def _key_names(keys: Sequence[Key]) -> tuple[str, ...]:
    return tuple(_key_name(key) for key in keys)


def attempt(frames: FrameSource, layer: InputLayer, a: PanelDetector, b: ArrowDetector, spin: SpinSolver,
            clock: Clock, stop: threading.Event, params: RuneParams, t_arrived_ns: int,
            avoid: frozenset[tuple[tuple[str, ...], tuple[str, ...]]] = frozenset(),
            interact_key: Key = Key.SPACE, may_press: Callable[[int], bool] | None = None,
            panel_seen: Callable[[tuple[int, int, int, int], int], None] | None = None) -> AttemptResult:
    """One solve attempt from the moment the character stands at the rune (C16 steps 1-7). Never raises, unless a hook
    does. The last three keywords are the farm's (`hooks.RuneHooks`); left out, the key is Space and nobody is asked.

    `avoid`: this rune's failed `(read, pressed)` pairs from C18; an answer that would repeat one takes the next method
    of `spinning.RETRY_ORDER` whose answer is new, named in `detail` (DC9, PC201)."""
    progress = _Progress(spin.name)
    # 1. A stop before anything is sent
    if stop.is_set():
        return progress.end(AttemptOutcome.STOPPED, "stopped before the interact key")
    refused = _guard(progress, may_press, t_arrived_ns, stop, "before the interact key")
    if refused is not None:
        return refused

    # 2. The interact key, with the read that put the character in reach as its stimulus (DC6)
    tapped = layer.tap(interact_key, stimulus_ns=t_arrived_ns)
    if not is_successful(tapped) and tapped.failure() in _REFUSED:
        progress.space_failed = True  # H154: nothing went out, so no panel wait and no rope key after it
        return progress.end(AttemptOutcome.NO_PANEL, f"interact key refused: {tapped.failure()}")
    progress.t_space_ns = clock.now_ns()
    if not is_successful(tapped):
        error = tapped.failure()
        if error is InputError.ABORTED:
            return progress.end(AttemptOutcome.STOPPED, f"interact key: {error}")
        if error in _LINK_DOWN:
            return progress.end(AttemptOutcome.LINK_DOWN, f"interact key: {error}")
        # The key may have reached the game (after an uncertain error InputLayer has already released the keys,
        # input_layer.py:98-102); if it did not, the panel wait ends NO_PANEL.
        progress.details.append(f"interact key: {error}")
        progress.space_failed = True

    # 3. The panel wait
    waited = _wait_for_panel(progress, frames, a, b, clock, stop, params, _PanelReport(progress, panel_seen))
    if isinstance(waited, AttemptResult):
        return waited
    panel, frame_wh = waited

    # 4. Spinning arrows: one burst for all of them, then one solve per arrow, left to right
    directions = [box.cls for box in panel.arrows]
    spinning_at = [i for i, box in enumerate(panel.arrows) if box.cls is Arrow.SPINNING]
    series_of: dict[int, ArrowSeries] = {}  # each spinning arrow's series, kept for the retry methods
    if not spinning_at:
        progress.t_read_ns = panel.t_ns
    else:
        if stop.is_set():
            return progress.end(AttemptOutcome.STOPPED, "stopped before the burst")
        boxes = {i: to_frame_xyxy(panel.panel_xyxy, panel.arrows[i]) for i in spinning_at}
        region = burst_region(panel.panel_xyxy, list(boxes.values()), frame_wh)
        burst = frames.burst(region, params.burst_s)
        if not is_successful(burst):
            return progress.end(AttemptOutcome.BAD_READ, f"burst: {burst.failure()}")
        progress.burst, progress.burst_region = burst.unwrap(), region
        for i in spinning_at:
            series = crop_arrow_series(progress.burst, region, i, boxes[i])
            if not is_successful(series):
                return progress.end(AttemptOutcome.BAD_READ, f"arrow {i}: {series.failure()}")
            series_of[i] = series.unwrap()
            solved = spin.solve(series_of[i])
            if not is_successful(solved):
                return progress.end(AttemptOutcome.BAD_READ, f"arrow {i}: {solved.failure()}")
            directions[i] = solved.unwrap()
        progress.t_read_ns = progress.burst[-1][1]

    # 5. The keys, left to right
    keys = keys_for(directions)
    if not is_successful(keys):
        return progress.end(AttemptOutcome.BAD_READ, keys.failure())
    chosen = keys.unwrap()

    # No repeated failed answer (DC9, PC201): a spinning read whose answer already failed on this rune
    if spinning_at and (progress.read, _key_names(chosen)) in avoid:
        retried = _retry(spin.name, progress.read, directions, series_of, avoid)
        if retried is None:
            progress.details.append(_NO_NEW_ANSWER)
        else:
            name, chosen = retried
            progress.details.append(f"retry method {name}")

    # 6. A stop before the arrow keys (the burst is kept)
    if stop.is_set():
        return progress.end(AttemptOutcome.STOPPED, "stopped before the arrow keys")
    names = _key_names(chosen)
    refused = _guard(progress, may_press, progress.t_read_ns, stop, "before the arrow keys", f"chose {' '.join(names)}")
    if refused is not None:
        return refused

    # 7. The arrow keys: one sequence, the read as its stimulus (DC6)
    progress.pressed = names
    sent = layer.sequence(chosen, stimulus_ns=progress.t_read_ns)
    progress.t_keys_done_ns = clock.now_ns()
    if not is_successful(sent):
        error = sent.failure()
        if error is InputError.ABORTED:
            return progress.end(AttemptOutcome.STOPPED, f"arrow keys: {error}")
        if error in _LINK_DOWN:
            return progress.end(AttemptOutcome.LINK_DOWN, f"arrow keys: {error}")
        if error in _REFUSED:  # H154: nothing was pressed, so no outcome to read and no answer to rule out
            progress.pressed = None
            return progress.end(AttemptOutcome.ARROWS_IGNORED, f"arrow keys: {error}; chose {' '.join(names)}")
        progress.arrows_cut = error is InputError.NOTIFY_FAILED
        return progress.end(None, f"arrow keys: {error}")  # the keys may have reached the game: C17 reads it
    return progress.end(None)


def _guard(progress: _Progress, may_press: Callable[[int], bool] | None, after_ns: int, stop: threading.Event,
           place: str, chose: str = "") -> AttemptResult | None:
    """The farm's guard before a key (DES-B5a 2.1, steps 5 and 8): None when the key may go out, else the attempt's end.
    A stop that came during the question wins over its answer, because the run is ending. `chose` is the answer that is
    now not typed."""
    if may_press is None:
        return None
    allowed = may_press(after_ns)
    if stop.is_set():
        return progress.end(AttemptOutcome.STOPPED, f"stopped {place}")
    if not allowed:
        return progress.end(AttemptOutcome.GUARDED, "; ".join(text for text in (place, chose) if text))
    return None


class _PanelReport:
    """Hears of every panel box before its arrows are read. It keeps the stamp of the attempt's first one, from which the
    trip knows how long the panel can stay open (DES-B5a 2.5). And it tells the farm, when there is one, where the panel
    is (2.4): on the first box, and again on a box that overlaps the last reported one less than `PANEL_MOVED_IOU`. A
    panel nobody announced is an unknown window, which ends the run after 1 s."""

    def __init__(self, progress: _Progress,
                 panel_seen: Callable[[tuple[int, int, int, int], int], None] | None) -> None:
        self._progress = progress
        self._panel_seen = panel_seen
        self._reported: tuple[int, int, int, int] | None = None

    def box(self, t_ns: int, box: tuple[int, int, int, int]) -> None:
        """`box` was seen in the picture taken at `t_ns`."""
        if self._progress.t_panel_first_ns is None:
            self._progress.t_panel_first_ns = t_ns
        if self._panel_seen is None:
            return
        if self._reported is not None and _iou(box, self._reported) >= PANEL_MOVED_IOU:
            return
        self._reported = box
        self._panel_seen(box, t_ns + round(PANEL_EXPECT_S * _NS_PER_S))


def _retry(spin_name: str, read: tuple[str, ...] | None, directions: Sequence[Arrow],
           series_of: Mapping[int, ArrowSeries], avoid: frozenset[tuple[tuple[str, ...], tuple[str, ...]]]
           ) -> tuple[str, tuple[Key, ...]] | None:
    """DC9's switch: the first method after `spin_name` in `spinning.RETRY_ORDER` (all of them when the name is not
    there) whose answer on the same series, with the static arrows as read, is not a failed pair in `avoid`.

    Returns that method's name and keys, or None when none gives a new answer. A method that fails on an arrow, or a
    name no candidate of `spinning.all_candidates()` has, gives no answer. Both are read at call time, as METHOD_NAME."""
    order = spinning.RETRY_ORDER
    after = order[order.index(spin_name) + 1:] if spin_name in order else order
    by_name = {candidate.name: candidate for candidate in spinning.all_candidates()}
    for name in after:
        solver = by_name.get(name)
        if solver is None:
            continue
        answer = list(directions)
        for i, series in series_of.items():
            solved = solver.solve(series)
            if not is_successful(solved):
                break
            answer[i] = solved.unwrap()
        else:
            keys = keys_for(answer)
            if is_successful(keys) and (read, _key_names(keys.unwrap())) not in avoid:
                return name, keys.unwrap()
    return None


def _wait_for_panel(progress: _Progress, frames: FrameSource, a: PanelDetector, b: ArrowDetector, clock: Clock,
                    stop: threading.Event, params: RuneParams, report: _PanelReport
                    ) -> tuple[PanelRead, tuple[int, int]] | AttemptResult:
    """C16 step 3: read frames until a panel with four arrows shows or `panel_wait_s` has passed since the interact
    key; `report` hears of each box before its arrows are read.

    Returns the read and the (width, height) of its frame, or the attempt's end."""
    assert progress.t_space_ns is not None  # step 2 set it
    wait_ns = params.panel_wait_s * _NS_PER_S
    wrong_count: int | None = None  # the arrow count of the last WRONG_COUNT read
    frame_error: str | None = None  # the last frame Failure's text
    while clock.now_ns() - progress.t_space_ns <= wait_ns:
        if stop.is_set():
            return progress.end(AttemptOutcome.STOPPED, "stopped in the panel wait")
        grabbed = frames.full_frame()
        if not is_successful(grabbed):
            frame_error = grabbed.failure()
            clock.sleep(params.panel_poll_s)
            continue
        frame, t_ns = grabbed.unwrap()
        read = read_panel(frame, t_ns, a, b, partial(report.box, t_ns))
        if is_successful(read):
            panel = read.unwrap()
            progress.read, progress.panel_xyxy, progress.t_panel_ns = _names(panel.arrows), panel.panel_xyxy, t_ns
            return panel, (frame.shape[1], frame.shape[0])
        failure = read.failure()
        if failure.error is ReadError.MODEL:
            return progress.end(AttemptOutcome.BAD_READ, failure.detail)  # a model error does not mend itself
        if failure.error is ReadError.WRONG_COUNT:  # caught mid-animation (Review Focus 2): read again
            wrong_count = len(failure.boxes)
            progress.read, progress.panel_xyxy = _names(failure.boxes), failure.panel_xyxy
        clock.sleep(params.panel_poll_s)
    if wrong_count is not None:
        return progress.end(AttemptOutcome.BAD_READ, f"wrong count: {wrong_count} arrows")
    detail = f"no panel within {params.panel_wait_s:g} s"
    if frame_error is not None:
        detail += f" (last frame failure: {frame_error})"
    return progress.end(AttemptOutcome.NO_PANEL, detail)


# The outcome part (C17, piece 3c; uses RuneParams.outcome_poll_s and outcome_spot_px)
PANEL_SAME_IOU: float = 0.5  # a Stage A box with IoU >= this against panel_xyxy is the panel still shown


@dataclass(frozen=True)
class OutcomeRead:
    outcome: AttemptOutcome  # SOLVED, FAILED, UNKNOWN or STOPPED
    detail: str  # why, e.g. "rune absent on 5 frames", "panel still shown", "no new minimap frame"
    looks: int  # minimap frames matched in the window
    absent_run: int  # consecutive frames with no rune at rune_pos at the end of the read
    panel_gone: bool | None  # None: not checked (SOLVED early, STOPPED, or the check failed)
    minimaps: tuple[tuple[np.ndarray, int], ...]  # the RGB minimap copies matched, with their clock stamps (C18 saves)
    panel_frame: tuple[np.ndarray, int] | None  # the BGR full frame of the panel check, with its stamp
    t_end_ns: int


@dataclass
class _Window:
    """What the outcome window has seen so far; `end` makes the `OutcomeRead` from it."""

    clock: Clock
    absent_run: int = 0
    minimaps: list[tuple[np.ndarray, int]] = field(default_factory=list)

    def end(self, outcome: AttemptOutcome, detail: str, panel_gone: bool | None = None,
            panel_frame: tuple[np.ndarray, int] | None = None) -> OutcomeRead:
        return OutcomeRead(outcome=outcome, detail=detail, looks=len(self.minimaps), absent_run=self.absent_run,
                           panel_gone=panel_gone, minimaps=tuple(self.minimaps), panel_frame=panel_frame,
                           t_end_ns=self.clock.now_ns())


def rune_here(matches: tuple[RuneMatch, ...], rune_pos: tuple[int, int], spot_px: int) -> bool:
    """A match within `spot_px` of `rune_pos` on both axes is the rune; any other is another icon (Review Focus 3)."""
    return any(abs(m.pos[0] - rune_pos[0]) <= spot_px and abs(m.pos[1] - rune_pos[1]) <= spot_px for m in matches)


def _iou(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> float:
    """Intersection over union of two (x1, y1, x2, y2) boxes. Both come from `PanelDetector.find`, which never gives
    a box with no width or height, so the union is never 0."""
    inter = max(0, min(a[2], b[2]) - max(a[0], b[0])) * max(0, min(a[3], b[3]) - max(a[1], b[1]))
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union


def read_outcome(shared, locator: RuneLocator, frames: FrameSource, a: PanelDetector, result: AttemptResult,
                 rune_pos: tuple[int, int], clock: Clock, stop: threading.Event, params: RuneParams) -> OutcomeRead:
    """What the arrow keys of `result` did (DC4; C17 steps 1-4). `rune_pos` is the rune icon's centre in minimap
    pixels (the watch's sighting). `shared` is duck-typed as in `RuneWatch` (`minimap_frame_lock`, `minimap_frame`).

    Only for `result.outcome is None` (the keys were sent): ValueError if not, or if `t_keys_done_ns` or `panel_xyxy`
    is None (a caller bug; only C18 calls it, after keys were sent). Otherwise never raises."""
    # 1. Only after the arrow keys were sent
    if result.outcome is not None:
        raise ValueError(f"read_outcome needs a result whose arrow keys were sent (outcome None), got {result.outcome}")
    if result.t_keys_done_ns is None:
        raise ValueError("read_outcome needs the result's t_keys_done_ns")
    if result.panel_xyxy is None:
        raise ValueError("read_outcome needs the result's panel_xyxy")

    # 2. The window: the minimap at frame rate, by C14's frame-identity rule
    window = _Window(clock)
    end_ns = result.t_keys_done_ns + round(params.outcome_window_s * _NS_PER_S)
    last_frame = None  # a reference, not an id() (a freed frame's id can be given to a new one; C14)
    locator_error: str | None = None  # the last locator Failure's text
    while clock.now_ns() <= end_ns:
        if stop.is_set():
            return window.end(AttemptOutcome.STOPPED, "stopped in the outcome window")
        copy = None
        t_ns = 0
        with shared.minimap_frame_lock:
            frame = shared.minimap_frame
            if frame is not None and frame is not last_frame:
                copy = frame.copy()
                last_frame = frame
                t_ns = clock.now_ns()
        if copy is not None:  # matched outside the lock, so the capture thread never waits on matching
            found = locator.locate_all(copy)
            if not is_successful(found):
                locator_error = found.failure()  # no look
            else:
                window.minimaps.append((copy, t_ns))
                if rune_here(found.unwrap(), rune_pos, params.outcome_spot_px):
                    window.absent_run = 0
                else:
                    window.absent_run += 1
                    if window.absent_run == params.gone_frames:
                        return window.end(AttemptOutcome.SOLVED, f"rune absent on {window.absent_run} frames")
        clock.sleep(params.outcome_poll_s)

    # 3. Window over without SOLVED
    if len(window.minimaps) <= 1:  # the first look may predate the keys, so one look is no new minimap frame
        detail = f"no new minimap frame in {params.outcome_window_s:g} s"
        if locator_error is not None:
            detail += f" (last locator failure: {locator_error})"
        return window.end(AttemptOutcome.UNKNOWN, detail)
    if window.absent_run > 0:  # the window ended inside a run shorter than gone_frames
        return window.end(AttemptOutcome.UNKNOWN, f"rune absent on the last {window.absent_run} frames only")

    # 4. The last look saw the rune: the panel check, once
    grabbed = frames.full_frame()
    if not is_successful(grabbed):
        return window.end(AttemptOutcome.UNKNOWN, f"panel check: {grabbed.failure()}")
    panel_frame = grabbed.unwrap()
    found_panel = a.find(panel_frame[0])
    if not is_successful(found_panel):
        return window.end(AttemptOutcome.UNKNOWN, f"panel check: {found_panel.failure()}", panel_frame=panel_frame)
    box = found_panel.unwrap()
    if box is None or _iou(box, result.panel_xyxy) < PANEL_SAME_IOU:
        return window.end(AttemptOutcome.FAILED, "rune still shown, panel gone", panel_gone=True,
                          panel_frame=panel_frame)
    return window.end(AttemptOutcome.UNKNOWN, "panel still shown", panel_gone=False, panel_frame=panel_frame)


# ---- The new judging (DES-B5a 2.5, U6a): the two parts of it that walk nowhere; `trip.RuneTrip._judge` joins them ----

@dataclass(frozen=True)
class WindowRead:
    """What `wait_outcome` saw after the arrow keys; it judges nothing."""

    minimaps: tuple[tuple[np.ndarray, int], ...]  # each new RGB minimap picture of the window, a copy, with its clock stamp
    panel_frame: tuple[np.ndarray, int] | None  # the BGR full frame taken when the window was over, with its stamp; None:
    #   the grab failed, or a stop came
    stopped: bool  # a stop ended the window


@dataclass(frozen=True)
class Look:
    """One new minimap picture, taken after she stepped clear of the rune."""

    t_ns: int
    dot: tuple[int, int] | None  # the centre of her dot, minimap px, as `CharacterLocator` gives it (not the walker's
    #   point 3 px below it); None: not found
    icon: bool  # a rune icon was matched within `outcome_spot_px` of the rune


def wait_outcome(shared, frames: FrameSource, t_keys_done_ns: int, clock: Clock, stop: threading.Event,
                 params: RuneParams) -> WindowRead:
    """Lets the game show what the arrow keys did: keeps every new minimap picture until `outcome_window_s` after
    `t_keys_done_ns`, then takes one full frame. It judges nothing, because she still stands on the icon and hides it,
    whether the answer was right or not. `shared` as in `read_outcome`, and a new picture by the same rule (a frame
    object not taken before), so the first one may be older than the keys. Never raises."""
    minimaps: list[tuple[np.ndarray, int]] = []
    end_ns = t_keys_done_ns + round(params.outcome_window_s * _NS_PER_S)
    last_frame = None  # a reference, not an id() (as in read_outcome)
    while clock.now_ns() <= end_ns and not stop.is_set():
        with shared.minimap_frame_lock:
            frame = shared.minimap_frame
            if frame is not None and frame is not last_frame:
                minimaps.append((frame.copy(), clock.now_ns()))
                last_frame = frame
        clock.sleep(params.outcome_poll_s)
    if stop.is_set():
        return WindowRead(tuple(minimaps), None, stopped=True)
    return WindowRead(tuple(minimaps), frames.full_frame().value_or(None), stopped=False)


def judge_look(looks: Sequence[Look], rune_pos: tuple[int, int], params: RuneParams) -> tuple[AttemptOutcome, str]:
    """Is the rune at `rune_pos` (its icon's centre, minimap px) still there? The outcome and its text, from the pictures
    since she stood clear of it, in time order. Pure, so a saved case replays to the same answer.

    - The icon seen on one picture: `FAILED`, wherever her dot is. A solved rune's icon is long gone by now.
    - Not seen for `clear_look_s` on at least `gone_frames` pictures in a row: `SOLVED`. A picture counts for this only
      with her dot at least `clear_px` from the rune, on x or on y (the watch's rule, `RuneWatch._hidden`): nearer, or
      with no dot found, it says nothing, and the time starts again at the next one that counts.
    - Neither within `look_limit_s` of the first picture: `UNKNOWN`. So `UNKNOWN` on the pictures so far means "take
      another one" until that time has passed, which only the caller's clock can tell when no new picture comes."""
    limit_ns = round(params.look_limit_s * _NS_PER_S)
    clear_ns = round(params.clear_look_s * _NS_PER_S)
    absent = 0  # the pictures in a row that count and show no icon, and the time of the first of them
    since_ns = 0
    for look in looks:
        if look.t_ns - looks[0].t_ns > limit_ns:
            break
        if look.icon:
            return AttemptOutcome.FAILED, "rune still shown"
        if look.dot is None or (abs(look.dot[0] - rune_pos[0]) < params.clear_px
                                and abs(look.dot[1] - rune_pos[1]) < params.clear_px):
            absent = 0
            continue
        if absent == 0:
            since_ns = look.t_ns
        absent += 1
        away_ns = look.t_ns - since_ns
        if absent >= params.gone_frames and away_ns >= clear_ns:
            return AttemptOutcome.SOLVED, f"rune absent on {absent} pictures in {away_ns / _NS_PER_S:.1f} s"
    return AttemptOutcome.UNKNOWN, "no clear look at the rune"
