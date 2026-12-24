"""Action builders (plan C3 / C4): turn timing draws into key schedules. Pure; no I/O.

Each builder draws from a `TimingModel`, quantises every drawn float to 100 us (`round(ms * 10)`) and lays the
key transitions on one integer timeline, so the steps of a Plan always add up to the logged wire values. A Sample
points at the two steps of `Plan.steps` that its interval spans. The keys of a class's own moves are arguments;
their defaults are Kanna's, the keys of `MoveKeys()`.
"""
import math
from collections.abc import Sequence
from dataclasses import dataclass

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.protocol import CODE_BY_KEY, MAX_STEP_DELTA, Key, Step, key_name, validate_schedule
from src.input.timing import Sample, TimingModel, TimingType

MAX_SEQUENCE_KEYS = 8  # two steps per key; protocol.MAX_STEPS = 16
CLIP_MARGIN_100US = 150  # 15 ms: a repeated key is lifted at least this long before its next down (C4)
MAX_TABS = 7  # of a window switch: Alt takes 2 of the 16 steps, each Tab 2
MAX_HOLD_MS = MAX_STEP_DELTA / 10  # 6553.5: the hold is one step
MAX_WALK_INTENDED_MS = 13_107.1  # 2 x 6553.55: above this every WALK draw (>= T/2) overflows the 65 535 per-step cap

_DOWN, _UP = True, False
_ARROWS = frozenset({Key.LEFT, Key.RIGHT, Key.UP, Key.DOWN})
_MODIFIERS = (Key.ALT, Key.CTRL, Key.SHIFT)


@dataclass(frozen=True)
class Plan:
    name: str
    steps: tuple[Step, ...]
    samples: tuple[Sample, ...]


def keys_of(steps: Sequence[Step]) -> Key:
    """Every key that is down at some point of the schedule, as one mask."""
    mask = Key(0)
    for step in steps:
        mask |= step.mask
    return mask


def lift_order(mask: Key) -> tuple[Key, ...]:
    """The keys of `mask`, one by one, in the order in which keys that Windows still holds are tapped: Alt, Ctrl and
    Shift first. While one of those is down, a tap of another key is a shortcut (Alt + F4 closes the game, Alt + Tab
    changes the window)."""
    return tuple(key for key in (*_MODIFIERS, *(key for key in CODE_BY_KEY if key not in _MODIFIERS)) if key & mask)


def _wire(ms: float) -> int:
    return round(ms * 10)


def _draw(model: TimingModel, method, *args) -> tuple[float, int]:
    """Call a model draw; return (value, Sample.index = draws before it, A-PF-D1)."""
    ms = method(*args)
    return float(ms), model.draws - 1


class _Builder:
    """Collects key events (absolute 100 us ticks) and the intervals that become Samples."""

    def __init__(self, model: TimingModel) -> None:
        self._model = model
        self._events: list[tuple[int, Key, bool]] = []
        self._spans: list[tuple[TimingType, float, int, int, int]] = []  # type, ms, index, from_ev, to_ev

    def event(self, t: int, key: Key, is_down: bool) -> int:
        self._events.append((t, key, is_down))
        return len(self._events) - 1

    def span(self, t: TimingType, ms: float, index: int, ev_from: int, ev_to: int) -> None:
        self._spans.append((t, ms, index, ev_from, ev_to))

    def build(self, name: str) -> Plan:
        # Time order; at one tick an up goes before a down (so a key is never seen down twice); otherwise
        # creation order.
        order = sorted(range(len(self._events)), key=lambda i: (self._events[i][0], self._events[i][2], i))
        pos = {ev: step for step, ev in enumerate(order)}
        steps: list[Step] = []
        state, prev_t = 0, 0
        for ev in order:
            t, key, is_down = self._events[ev]
            state = (state | int(key)) if is_down else (state & ~int(key))
            steps.append(Step(t - prev_t, Key(state)))
            prev_t = t
        samples = tuple(
            Sample(t, ms, index, _wire(ms), pos[f], pos[to]) for t, ms, index, f, to in self._spans
        )
        return Plan(name, tuple(steps), samples)


def _hold_plan(name: str, model: TimingModel, key: Key, hold_ms: float | None = None) -> Plan:
    """`key` down, up after HOLD. A given `hold_ms` is kept as it is: no draw, no Sample."""
    b = _Builder(model)
    ms, i = _draw(model, model.hold) if hold_ms is None else (hold_ms, None)
    down = b.event(0, key, _DOWN)
    up = b.event(_wire(ms), key, _UP)
    if i is not None:
        b.span(TimingType.HOLD, ms, i, down, up)
    return b.build(name)


def _chord_plan(name: str, model: TimingModel, first: Key, second: Key, hold_ms: float | None = None) -> Plan:
    """`first` down, `second` down after CHORD_OFFSET, `second` up after HOLD (or a given `hold_ms`, as in
    `_hold_plan`), `first` up after RELEASE_LAG."""
    b = _Builder(model)
    c_ms, c_i = _draw(model, model.chord_offset)
    h_ms, h_i = _draw(model, model.hold) if hold_ms is None else (hold_ms, None)
    r_ms, r_i = _draw(model, model.release_lag)
    t_second_down = _wire(c_ms)
    t_second_up = t_second_down + _wire(h_ms)
    first_down = b.event(0, first, _DOWN)
    second_down = b.event(t_second_down, second, _DOWN)
    second_up = b.event(t_second_up, second, _UP)
    first_up = b.event(t_second_up + _wire(r_ms), first, _UP)
    b.span(TimingType.CHORD_OFFSET, c_ms, c_i, first_down, second_down)
    if h_i is not None:
        b.span(TimingType.HOLD, h_ms, h_i, second_down, second_up)
    b.span(TimingType.RELEASE_LAG, r_ms, r_i, second_up, first_up)
    return b.build(name)


def _presses(b: _Builder, model: TimingModel, keys: Sequence[Key], start: int) -> list[tuple[int, int]]:
    """Press `keys` in order from tick `start` on: key downs GAP apart, each held HOLD; a repeat is lifted early (C4
    clip rule). Returns the up of each key, as (event, tick)."""
    # Draw order: hold_0, gap_0, hold_1, gap_1, ..., hold_last.
    holds: list[tuple[float, int]] = []
    gaps: list[tuple[float, int]] = []
    for n in range(len(keys)):
        holds.append(_draw(model, model.hold))
        if n < len(keys) - 1:
            gaps.append(_draw(model, model.gap))
    down_t = [start]
    for ms, _ in gaps:
        down_t.append(down_t[-1] + _wire(ms))

    down_ev = [b.event(down_t[n], key, _DOWN) for n, key in enumerate(keys)]
    ups: list[tuple[int, int]] = []
    for n, key in enumerate(keys):
        h_ms, h_i = holds[n]
        up_t = down_t[n] + _wire(h_ms)
        kind = TimingType.HOLD
        # C4 says "key i+1 equals key i"; the same lift-early applies to the next later press of the same key,
        # otherwise the key would go down while still down and the schedule would be invalid
        # (A-P3-D1, docs/decisions.md).
        nxt = next((j for j in range(n + 1, len(keys)) if keys[j] == key), None)
        if nxt is not None and up_t > down_t[nxt] - CLIP_MARGIN_100US:
            up_t = down_t[nxt] - CLIP_MARGIN_100US
            kind = TimingType.HOLD_CLIPPED
        up_ev = b.event(up_t, key, _UP)
        ups.append((up_ev, up_t))
        b.span(kind, h_ms, h_i, down_ev[n], up_ev)
        if n < len(keys) - 1:
            g_ms, g_i = gaps[n]
            b.span(TimingType.GAP, g_ms, g_i, down_ev[n], down_ev[n + 1])
    return ups


def tap(model: TimingModel, key: Key) -> Plan:
    return _hold_plan("tap", model, key)


def jump(model: TimingModel, key: Key = Key.ALT) -> Plan:
    return _hold_plan("jump", model, key)


def teleport(model: TimingModel, direction: Key, key: Key = Key.E) -> Plan:
    return _chord_plan("teleport", model, direction, key)


def drop(model: TimingModel, jump: Key = Key.ALT) -> Plan:
    return _chord_plan("drop", model, Key.DOWN, jump)


def jump_off(model: TimingModel, direction: Key, jump: Key = Key.ALT) -> Plan:
    return _chord_plan("jump_off", model, direction, jump)


def cast(model: TimingModel, key: Key, hold_with: Key | None = None,
         hold_ms: float | None = None) -> Result[Plan, str]:
    """One press of `key`; with `hold_with`, inside a press of that arrow. A given `hold_ms` is kept exactly: a caller
    that wants it to vary draws it itself. Every refusal comes before the first draw."""
    if key not in CODE_BY_KEY:
        return Failure(f"cast: needs exactly one key, got {key!r}")
    # Arrows only: this keeps Alt + F4 (closes the game) and Ctrl + Esc (opens the Start menu) out of reach whatever
    # keys a profile has.
    if hold_with is not None and hold_with not in _ARROWS:
        return Failure(f"cast: only an arrow can be held around the key, got {hold_with!r}")
    if key == hold_with:
        return Failure(f"cast: {key_name(key)} cannot be pressed while it is held")
    if hold_ms is not None and not 0.1 <= hold_ms <= MAX_HOLD_MS:  # also refuses nan
        return Failure(f"cast: hold_ms must be 0.1 to {MAX_HOLD_MS}, got {hold_ms!r}")
    if hold_with is None:
        return Success(_hold_plan("cast", model, key, hold_ms))
    return Success(_chord_plan("cast", model, hold_with, key, hold_ms))


def switch_window(model: TimingModel, n: int) -> Result[Plan, str]:
    """Alt held around `n` presses of Tab. Alt and Tab are Windows' keys, not the class's. Always the last step is Alt
    up, with Tab up before it; the longest possible plan takes 6.41 s."""
    if not 1 <= n <= MAX_TABS:
        return Failure(f"switch_window: 1 to {MAX_TABS} presses of Tab, got {n!r}")
    b = _Builder(model)
    c_ms, c_i = _draw(model, model.chord_offset)
    alt_down = b.event(0, Key.ALT, _DOWN)
    b.span(TimingType.CHORD_OFFSET, c_ms, c_i, alt_down, alt_down + 1)  # the next event is the first Tab down
    tab_up, t_tab_up = _presses(b, model, [Key.TAB] * n, _wire(c_ms))[-1]
    r_ms, r_i = _draw(model, model.release_lag)
    alt_up = b.event(t_tab_up + _wire(r_ms), Key.ALT, _UP)
    b.span(TimingType.RELEASE_LAG, r_ms, r_i, tab_up, alt_up)
    return Success(b.build("switch_window"))


def walk(model: TimingModel, direction: Key, intended_ms: float) -> Result[Plan, str]:
    # TimingModel.walk raises ValueError on these (A-P2); a builder returns a Failure instead.
    if not (math.isfinite(intended_ms) and intended_ms >= 0):
        return Failure(f"walk: intended_ms must be finite and >= 0, got {intended_ms!r}")
    # Every WALK draw is >= intended_ms / 2 (C4), so beyond this it exceeds the per-step cap whatever is drawn;
    # failing here also keeps TimingModel.walk from raising OverflowError at intended_ms ** 2 for absurd values.
    if intended_ms > MAX_WALK_INTENDED_MS:
        return Failure(f"walk: intended_ms {intended_ms!r} exceeds {MAX_WALK_INTENDED_MS} (per-step delta cap)")
    b = _Builder(model)
    ms, i = _draw(model, model.walk, intended_ms)
    down = b.event(0, direction, _DOWN)
    up = b.event(_wire(ms), direction, _UP)
    b.span(TimingType.WALK, ms, i, down, up)
    plan = b.build("walk")
    checked = validate_schedule(plan.steps)  # C1 per-step cap; returned unchanged
    if not is_successful(checked):
        return checked
    return Success(plan)


def sequence(model: TimingModel, keys: Sequence[Key]) -> Result[Plan, str]:
    """Press `keys` in order: key downs GAP apart, each held HOLD; a repeat is lifted early (C4 clip rule)."""
    if len(keys) > MAX_SEQUENCE_KEYS:
        return Failure(
            f"sequence: more than {MAX_SEQUENCE_KEYS} keys ({len(keys)}); "
            "each key takes a down and an up step and a PLAY has at most 16"
        )
    b = _Builder(model)
    _presses(b, model, keys, 0)
    plan = b.build("sequence")
    checked = validate_schedule(plan.steps)
    if not is_successful(checked):
        return checked
    return Success(plan)
