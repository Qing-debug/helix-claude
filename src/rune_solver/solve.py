"""One rune solve attempt (plan contract R7, `AttemptResult` and `attempt`; plan task C16, build unit U17).

`attempt` presses Space, waits for the rune panel, reads its four arrows, works out the spinning ones from one burst
and presses the arrow keys in one `InputLayer.sequence`, one tap per arrow, left to right (Hong, QB91). Every way it
can fail comes back as an `AttemptResult` whose `outcome` names it; it never raises, and it needs no `try`, because
every call it makes returns a `Result`. A stop seen at any step before the arrow keys ends it `STOPPED` with nothing
more sent. `outcome is None` means the arrow keys were sent and C17 reads what happened.

No repeated failed answer (DC9, PC201; build unit U18): `avoid` holds the rune's `(read, pressed)` pairs that already
failed (C18 passes them). When a read with a spinning arrow would press one of them again, the next methods of
`spinning.RETRY_ORDER` solve the same burst, in order, and the first new answer is pressed ("retry method <name>" in
`detail`); with none new, the shipped answer is pressed again and `detail` says so. A read with no spinning arrow
ignores `avoid`.

The stimuli are DC6's: Space carries `t_arrived_ns`, the arrow keys the stamp of the frame the panel was read on, or of
the last burst frame when an arrow spun. `clock` must be the clock of those stamps (perf_counter_ns) at runtime. The
attempt never calls `release_all` and sleeps only in the panel wait. C17 adds the outcome part to this module.
"""

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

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
from src.rune_solver.spinning import SpinSolver

_NS_PER_S = 1_000_000_000
_LINK_DOWN = frozenset({InputError.LINK_LOST, InputError.NOT_CONNECTED})  # as trip.py's and the walker's
_NO_NEW_ANSWER = "no retry method gives a new answer: pressed the shipped answer again"


@dataclass(frozen=True)
class AttemptResult:
    outcome: AttemptOutcome | None  # None: the arrow keys were sent and C17 reads the result; else NO_PANEL,
    #   BAD_READ, STOPPED or LINK_DOWN (SOLVED / FAILED / UNKNOWN are C17's)
    read: tuple[str, ...] | None  # Arrow names of the last read that found a panel (a WRONG_COUNT read too)
    pressed: tuple[str, ...] | None  # Key names passed to sequence; None if sequence was not called
    detail: str  # "" or the reason; an input error that did not end the attempt is named here
    spinning_method: str | None  # spin.name when any arrow read SPINNING
    accuracy_unverified: bool  # False when no arrow spun; else not (spin.name == METHOD_NAME and not ACCURACY_UNVERIFIED)
    panel_xyxy: tuple[int, int, int, int] | None  # full-frame px of the panel read (C17's "panel gone" check)
    burst: tuple[tuple[np.ndarray, int], ...]  # the burst frames, () when none was taken (C18 saves them)
    burst_region: tuple[int, int, int, int] | None
    t_space_ns: int | None  # clock time when the Space tap returned
    t_panel_ns: int | None  # the stamp of the frame read_panel succeeded on (C22 measures panel_wait_s, N4 B21)
    t_read_ns: int | None  # the arrows' stimulus (DC6): the panel frame's stamp, or the last burst frame's
    t_keys_done_ns: int | None  # clock time when sequence returned: C17's outcome window starts here
    space_failed: bool = False  # the Space tap returned an error that did not end the attempt (C16 step 2): the key may
    #   never have reached the game, so C18 step 4 sends no rope key after it (RUNE225-F1R-m1)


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
            space_failed=self.space_failed)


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
            avoid: frozenset[tuple[tuple[str, ...], tuple[str, ...]]] = frozenset()) -> AttemptResult:
    """One solve attempt from the moment the character stands at the rune (C16 steps 1-7). Never raises.

    `avoid`: this rune's failed `(read, pressed)` pairs from C18; an answer that would repeat one takes the next method
    of `spinning.RETRY_ORDER` whose answer is new, named in `detail` (DC9, PC201)."""
    progress = _Progress(spin.name)
    # 1. A stop before anything is sent
    if stop.is_set():
        return progress.end(AttemptOutcome.STOPPED, "stopped before Space")

    # 2. Space, with the read that put the character in reach as its stimulus (DC6)
    tapped = layer.tap(Key.SPACE, stimulus_ns=t_arrived_ns)
    progress.t_space_ns = clock.now_ns()
    if not is_successful(tapped):
        error = tapped.failure()
        if error is InputError.ABORTED:
            return progress.end(AttemptOutcome.STOPPED, f"Space: {error}")
        if error in _LINK_DOWN:
            return progress.end(AttemptOutcome.LINK_DOWN, f"Space: {error}")
        # The key may have reached the game (after an uncertain error InputLayer has already released the keys,
        # input_layer.py:98-102); if it did not, the panel wait ends NO_PANEL.
        progress.details.append(f"Space: {error}")
        progress.space_failed = True

    # 3. The panel wait
    waited = _wait_for_panel(progress, frames, a, b, clock, stop, params)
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

    # 7. The arrow keys: one sequence, the read as its stimulus (DC6)
    progress.pressed = _key_names(chosen)
    sent = layer.sequence(chosen, stimulus_ns=progress.t_read_ns)
    progress.t_keys_done_ns = clock.now_ns()
    if not is_successful(sent):
        error = sent.failure()
        if error is InputError.ABORTED:
            return progress.end(AttemptOutcome.STOPPED, f"arrow keys: {error}")
        if error in _LINK_DOWN:
            return progress.end(AttemptOutcome.LINK_DOWN, f"arrow keys: {error}")
        return progress.end(None, f"arrow keys: {error}")  # the keys may have reached the game: C17 reads it
    return progress.end(None)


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
                    stop: threading.Event, params: RuneParams) -> tuple[PanelRead, tuple[int, int]] | AttemptResult:
    """C16 step 3: read frames until a panel with four arrows shows or `panel_wait_s` has passed since Space.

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
        read = read_panel(frame, t_ns, a, b)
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
