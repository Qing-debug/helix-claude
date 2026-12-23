"""Tests for one rune solve attempt (plan task C16, tests 1-10 and the "no repeated failed answer" tests; build units
U17 and U18).

Fakes: rune_fakes' FakeFrames, FakePanelDetector, FakeArrowDetector, FakeSpin, SpyLayer and FakeClock, whose `sleep`
moves time, so every wait ends. The real `read_panel` runs on the fake detectors. Test 9 runs the real `InputLayer` over
`RecordingLink`, a link that records the steps and returns Success. No test sends a key anywhere.
"""

import subprocess
import sys
import threading
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pytest
from returns.result import Success
from rune_fakes import S, FakeArrowDetector, FakeClock, FakeFrames, FakePanelDetector, FakeSpin, SpyLayer

from src.input import input_layer
from src.input.input_layer import InputLayer
from src.input.link import InputError, SendReport
from src.input.protocol import Done, Key, Step
from src.input.timing import TimingModel
from src.rune_solver import spinning
from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.burst import burst_region, to_frame_xyxy
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.solve import AttemptResult, attempt

REPO = Path(__file__).resolve().parents[2]
FRAME = np.zeros((100, 200, 3), np.uint8)  # (height, width): a 200 x 100 px screen
PANEL = (40, 20, 160, 60)  # full-frame px
ARRIVED = 777  # t_arrived_ns: Space's stimulus
STATIC = (Arrow.UP, Arrow.LEFT, Arrow.DOWN, Arrow.RIGHT)
STATIC_KEYS = (Key.UP, Key.LEFT, Key.DOWN, Key.RIGHT)
SPIN_13 = (Arrow.UP, Arrow.SPINNING, Arrow.SPINNING, Arrow.RIGHT)  # spinning at indices 1 and 2
BURST_STAMPS = (5 * S + 1, 5 * S + 2, 5 * S + 3)
PARAMS = RuneParams()


def _boxes(*classes: Arrow) -> tuple[ArrowBox, ...]:
    """Arrow boxes in panel-crop px, left to right, 20 px wide and 25 px apart."""
    return tuple(ArrowBox(cls=c, conf=0.9, xyxy=(10.0 + 25 * i, 10.0, 30.0 + 25 * i, 30.0)) for i, c in enumerate(classes))


@dataclass
class Rig:
    clock: FakeClock
    frames: FakeFrames
    layer: SpyLayer
    a: FakePanelDetector
    b: FakeArrowDetector
    spin: FakeSpin
    stop: threading.Event = field(default_factory=threading.Event)

    def run(self, params: RuneParams = PARAMS, **kwargs) -> AttemptResult:
        return attempt(self.frames, self.layer, self.a, self.b, self.spin, self.clock, self.stop, params, ARRIVED,
                       **kwargs)

    def sent(self, name: str) -> list[tuple]:
        return [call for call in self.layer.calls if call[0] == name]


def _rig(*, frames=(FRAME,), panels=(PANEL,), boxes=(_boxes(*STATIC),), spins=(), bursts=(BURST_STAMPS,),
         on_frame=None, on_solve=None, spin_name="fake-spin", tap=None, sequence=None) -> Rig:
    clock = FakeClock()
    stop = threading.Event()
    rig = Rig(clock, FakeFrames(frames, clock=clock, bursts=bursts), SpyLayer(clock=clock), FakePanelDetector(panels),
              FakeArrowDetector(boxes), FakeSpin(spin_name, spins), stop)
    if on_frame is not None:
        rig.frames.on_call = lambda k: on_frame(rig, k)
    if on_solve is not None:
        rig.spin.on_solve = lambda k: on_solve(rig, k)
    if tap is not None:
        rig.layer.fail_next["tap"] = [tap]
    if sequence is not None:
        rig.layer.fail_next["sequence"] = [sequence]
    return rig


def _spin_region() -> tuple[int, int, int, int]:
    boxes = _boxes(*SPIN_13)
    return burst_region(PANEL, [to_frame_xyxy(PANEL, boxes[1]), to_frame_xyxy(PANEL, boxes[2])], (200, 100))


def _names(items) -> tuple[str, ...]:
    return tuple(item.name for item in items)


# ---- Test 1: a static panel ----


def test_a_static_panel_on_the_second_frame_gives_one_space_and_one_sequence_stimulated_by_that_frame():
    rig = _rig(panels=(None, PANEL))
    res = rig.run()
    assert rig.layer.calls == [("tap", (Key.SPACE,), ARRIVED), ("sequence", (STATIC_KEYS,), rig.frames.stamps[1])]
    assert res.outcome is None and res.detail == ""
    assert res.read == _names(STATIC) and res.pressed == _names(STATIC_KEYS)
    assert res.spinning_method is None and res.accuracy_unverified is False
    assert res.burst == () and res.burst_region is None and rig.frames.burst_calls == []
    assert res.panel_xyxy == PANEL and res.t_panel_ns == res.t_read_ns == rig.frames.stamps[1]
    assert res.t_space_ns == rig.layer.times[0] + 1_000  # the clock read right after the tap returned
    assert res.t_keys_done_ns == rig.layer.times[1] + 1_000  # and right after the sequence returned
    assert res.space_failed is False and rig.layer.released == 0
    assert rig.b.crops == [(40, 120, 3)]  # Stage B ran on the panel crop once (the first frame had no panel)


@pytest.mark.parametrize("kwargs, sleeps", [
    ({"panels": (None, PANEL)}, [PARAMS.panel_poll_s]),  # one read with no panel: one poll
    ({"boxes": (_boxes(*SPIN_13),), "spins": (Arrow.DOWN, Arrow.LEFT)}, []),  # panel at once, then a burst
])
def test_the_attempt_sleeps_only_in_the_panel_wait(kwargs, sleeps):
    """C16: the attempt never sleeps outside step 3 (a sleep before Space or the keys would delay them past R)."""
    rig = _rig(**kwargs)
    got: list[float] = []
    sleep = rig.clock.sleep
    rig.clock.sleep = lambda s: (got.append(s), sleep(s))[1]
    res = rig.run()
    assert res.outcome is None and got == sleeps


# ---- Test 2: Review Focus 2, the panel caught mid-animation ----


def test_three_arrows_then_four_gives_exactly_one_sequence_with_the_second_reads_keys():
    rig = _rig(boxes=(_boxes(Arrow.DOWN, Arrow.DOWN, Arrow.DOWN), _boxes(*STATIC)))
    res = rig.run()
    assert rig.sent("sequence") == [("sequence", (STATIC_KEYS,), rig.frames.stamps[1])]
    assert res.outcome is None and res.read == _names(STATIC)


def test_only_three_arrow_reads_end_bad_read_within_the_wait_and_press_nothing():
    rig = _rig(boxes=(_boxes(Arrow.UP, Arrow.LEFT, Arrow.DOWN),))
    res = rig.run()
    assert res.outcome is AttemptOutcome.BAD_READ and res.detail == "wrong count: 3 arrows"
    assert res.read == ("UP", "LEFT", "DOWN") and res.pressed is None and rig.sent("sequence") == []
    assert res.t_space_ns is not None
    assert rig.frames.calls > 1  # read again and again, not given up on the first wrong count
    assert rig.clock.now - res.t_space_ns <= (PARAMS.panel_wait_s + PARAMS.panel_poll_s) * 1e9


@pytest.mark.parametrize("reads, picture", [((_boxes(*STATIC)[:3], _boxes(*STATIC)), 1), ((_boxes(*STATIC)[:3],), -1)],
                         ids=["read", "wrong_count"])
def test_the_picture_the_read_used_is_kept_cut_to_the_panel(reads, picture):
    """Every frame is another grey; the frame itself, the whole monitor, is not kept alive by the cut."""
    frames = [np.full((300, 400, 3), 10 + k, np.uint8) for k in range(100)]
    rig = _rig(frames=frames, panels=((100, 120, 200, 160),), boxes=reads)
    res = rig.run()
    index = picture if picture >= 0 else rig.frames.calls - 1
    assert res.panel_picture is not None and res.panel_picture.shape == (120, 180, 3) and res.panel_picture.base is None
    assert (res.panel_picture == 10 + index).all()
    assert res.t_picture_ns == rig.frames.stamps[index]


# ---- Test 3: no panel ----


def test_no_panel_all_along_ends_no_panel_polling_every_panel_poll_s():
    rig = _rig(panels=(None,))
    res = rig.run()
    assert res.outcome is AttemptOutcome.NO_PANEL and res.detail == "no panel within 2 s"
    assert rig.sent("sequence") == [] and res.pressed is None and res.read is None and res.space_failed is False
    gaps = {b - a for a, b in zip(rig.frames.times, rig.frames.times[1:])}
    assert min(gaps) >= PARAMS.panel_poll_s * 1e9  # a sleep between reads, not a busy loop
    assert max(gaps) < (PARAMS.panel_poll_s + 0.001) * 1e9


def test_only_frame_failures_end_no_panel_naming_the_frame_failure():
    rig = _rig(frames=("no new screen frame within 0.5 s",))
    res = rig.run()
    assert res.outcome is AttemptOutcome.NO_PANEL
    assert res.detail == "no panel within 2 s (last frame failure: no new screen frame within 0.5 s)"
    assert rig.a.calls == 0 and rig.sent("sequence") == [] and res.space_failed is False
    assert rig.frames.calls > 1  # a frame failure is waited out, not an end
    gaps = {b - a for a, b in zip(rig.frames.times, rig.frames.times[1:])}
    assert min(gaps) >= PARAMS.panel_poll_s * 1e9


# ---- Test 4: a model error ----


@pytest.mark.parametrize("stage", ["A", "B"])
def test_a_model_failure_ends_bad_read_after_one_read(stage):
    rig = _rig(panels=("broken",)) if stage == "A" else _rig(boxes=("broken",))
    res = rig.run()
    assert res.outcome is AttemptOutcome.BAD_READ and res.detail == f"Stage {stage}: broken"
    assert rig.frames.calls == 1 and rig.sent("sequence") == []


# ---- Test 5: spinning arrows ----


def test_spinning_arrows_take_one_burst_and_are_solved_left_to_right(monkeypatch):
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, Arrow.LEFT))
    res = rig.run()
    region = _spin_region()
    assert rig.frames.burst_calls == [(region, PARAMS.burst_s)]
    assert rig.spin.indices == [1, 2]
    boxes = _boxes(*SPIN_13)
    assert [s.box_xyxy for s in rig.spin.series] == [to_frame_xyxy(PANEL, boxes[1]), to_frame_xyxy(PANEL, boxes[2])]
    assert rig.sent("sequence") == [("sequence", ((Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT),), BURST_STAMPS[-1])]
    assert res.outcome is None and res.t_read_ns == BURST_STAMPS[-1] and res.t_panel_ns == rig.frames.stamps[0]
    assert res.read == ("UP", "SPINNING", "SPINNING", "RIGHT") and res.pressed == ("UP", "DOWN", "LEFT", "RIGHT")
    assert res.spinning_method == "fake-spin" and res.accuracy_unverified is True
    assert res.burst_region == region and [t for _, t in res.burst] == list(BURST_STAMPS)

    monkeypatch.setattr(spinning, "METHOD_NAME", "fake-spin")
    monkeypatch.setattr(spinning, "ACCURACY_UNVERIFIED", False)
    assert _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN,)).run().accuracy_unverified is False
    other = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN,), spin_name="another").run()
    assert other.accuracy_unverified is True and other.spinning_method == "another"


# ---- Test 6: spinning failures ----


def test_a_burst_failure_ends_bad_read_with_no_sequence():
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN,), bursts=("burst got no frames",))
    res = rig.run()
    assert res.outcome is AttemptOutcome.BAD_READ and res.detail == "burst: burst got no frames"
    assert rig.sent("sequence") == [] and rig.spin.indices == [] and res.burst == ()


def test_arrow_2s_solve_failure_ends_bad_read_naming_arrow_2_and_keeps_the_burst():
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, "no turn-back found"))
    res = rig.run()
    assert res.outcome is AttemptOutcome.BAD_READ and res.detail == "arrow 2: no turn-back found"
    assert rig.sent("sequence") == [] and rig.spin.indices == [1, 2]
    assert [t for _, t in res.burst] == list(BURST_STAMPS) and res.burst_region == _spin_region()
    assert res.spinning_method == "fake-spin"


def test_a_solver_answer_that_is_no_direction_ends_bad_read_from_the_key_map():
    res = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, Arrow.SPINNING)).run()
    assert res.outcome is AttemptOutcome.BAD_READ and res.detail.startswith("arrow 2: spinning arrow has no key")


# ---- Test 7: stops (Review Focus 5) ----


def test_a_stop_set_before_the_call_sends_nothing_and_reads_nothing():
    rig = _rig()
    rig.stop.set()
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED
    assert rig.layer.calls == [] and rig.frames.calls == 0 and rig.layer.released == 0


def test_a_stop_set_in_the_panel_wait_ends_stopped_with_no_sequence():
    rig = _rig(panels=(None,), on_frame=lambda r, k: r.stop.set() if k == 2 else None)
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and rig.frames.calls == 2  # seen before the third read
    assert rig.sent("sequence") == [] and rig.layer.released == 0


def test_a_stop_set_while_the_panel_frame_is_grabbed_ends_stopped_before_the_keys():
    rig = _rig(on_frame=lambda r, k: r.stop.set())  # the read that finds the panel; static arrows
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and res.read == _names(STATIC) and rig.sent("sequence") == []


def test_a_stop_set_before_the_burst_takes_no_burst():
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN,), on_frame=lambda r, k: r.stop.set())
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and rig.frames.burst_calls == [] and rig.sent("sequence") == []


def test_a_stop_set_by_the_solver_ends_stopped_with_the_burst_kept():
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, Arrow.LEFT), on_solve=lambda r, k: r.stop.set())
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and rig.sent("sequence") == [] and rig.layer.released == 0
    assert [t for _, t in res.burst] == list(BURST_STAMPS) and res.burst_region == _spin_region()


# ---- Test 8: input errors ----


def test_space_aborted_ends_stopped_with_no_frame_read():
    rig = _rig(tap=InputError.ABORTED)
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and rig.frames.calls == 0 and len(rig.layer.calls) == 1
    assert rig.layer.released == 0


@pytest.mark.parametrize("error", [InputError.LINK_LOST, InputError.NOT_CONNECTED])
def test_space_link_errors_end_link_down(error):
    rig = _rig(tap=error)
    res = rig.run()
    assert res.outcome is AttemptOutcome.LINK_DOWN and rig.frames.calls == 0 and len(rig.layer.calls) == 1


def test_space_ack_timeout_still_reads_the_panel_and_sends_the_keys():
    rig = _rig(tap=InputError.ACK_TIMEOUT)
    res = rig.run()
    assert res.outcome is None and rig.sent("sequence") == [("sequence", (STATIC_KEYS,), rig.frames.stamps[0])]
    assert "ACK_TIMEOUT" in res.detail and res.space_failed is True


def test_space_write_failed_and_no_panel_ends_no_panel_with_space_failed():
    rig = _rig(tap=InputError.WRITE_FAILED, panels=(None,))
    res = rig.run()
    assert res.outcome is AttemptOutcome.NO_PANEL and res.space_failed is True and rig.sent("sequence") == []
    assert res.detail == "interact key: WRITE_FAILED; no panel within 2 s"


def test_sequence_aborted_ends_stopped_with_pressed_filled():
    rig = _rig(sequence=InputError.ABORTED)
    res = rig.run()
    assert res.outcome is AttemptOutcome.STOPPED and res.pressed == _names(STATIC_KEYS) and rig.layer.released == 0


@pytest.mark.parametrize("error", [InputError.NOT_CONNECTED, InputError.LINK_LOST])
def test_sequence_link_errors_end_link_down(error):
    res = _rig(sequence=error).run()
    assert res.outcome is AttemptOutcome.LINK_DOWN and res.pressed == _names(STATIC_KEYS)


def test_sequence_write_failed_leaves_the_outcome_to_c17_and_names_the_error():
    res = _rig(sequence=InputError.WRITE_FAILED).run()
    assert res.outcome is None and res.detail == "arrow keys: WRITE_FAILED" and res.space_failed is False
    assert res.t_keys_done_ns is not None


# ---- H154: a key list the board refused is not a key press (DES-B5a 2.2) ----

REFUSED = [InputError.REJECTED, InputError.TOO_LONG]


@pytest.mark.parametrize("error", REFUSED)
def test_refused_arrow_keys_are_arrows_ignored(error):
    res = _rig(sequence=error).run()
    assert res.outcome is AttemptOutcome.ARROWS_IGNORED and res.pressed is None and res.arrows_cut is False
    assert res.detail == f"arrow keys: {error}; chose UP LEFT DOWN RIGHT"
    assert res.read == _names(STATIC)


@pytest.mark.parametrize("error", [InputError.NOTIFY_FAILED, InputError.WRITE_FAILED, InputError.ACK_TIMEOUT])
def test_uncertain_arrow_errors_still_read_the_outcome(error):
    res = _rig(sequence=error).run()
    assert res.outcome is None and res.pressed == _names(STATIC_KEYS) and res.detail == f"arrow keys: {error}"
    assert res.t_keys_done_ns is not None


@pytest.mark.parametrize("error", list(InputError))
def test_arrows_played_in_part_are_marked(error):
    """Only NOTIFY_FAILED means the board played part of the list: any other error is not known to."""
    res = _rig(sequence=error).run()
    assert res.arrows_cut is (error is InputError.NOTIFY_FAILED)


@pytest.mark.parametrize("error", REFUSED)
def test_refused_interact_key_ends_at_once(error):
    rig = _rig(tap=error, panels=(None,))
    res = rig.run()
    assert res.outcome is AttemptOutcome.NO_PANEL and res.detail == f"interact key refused: {error}"
    assert rig.frames.calls == 0 and rig.sent("sequence") == [] and res.pressed is None
    # nothing went out: no stamp of a sent key, and no rope key after it (the trip reads space_failed)
    assert res.t_space_ns is None and res.space_failed is True


# ---- Test 9: a real InputLayer over a recording link ----

_REPORT = SendReport(seq=1, sent_ns=1, written_ns=2, accepted_ns=3, done_ns=4, accepted=None,
                     done=Done(seq=1, status=0, fail_step=None, rc=0, t0_us=0, late_us=()))
_KEY_OF = {Arrow.UP: Key.UP, Arrow.DOWN: Key.DOWN, Arrow.LEFT: Key.LEFT, Arrow.RIGHT: Key.RIGHT}


class RecordingLink:
    """A `Link` (input_layer.py `Link`) that records each `play`'s steps and each `release_all` in `events`, in order,
    and returns Success."""

    def __init__(self) -> None:
        self.events: list[tuple] = []

    def play(self, steps):
        self.events.append(("play", tuple(steps)))
        return Success(_REPORT)

    def release_all(self):
        self.events.append(("release_all",))
        return Success(_REPORT)


def _downs(steps: tuple[Step, ...]) -> list[Key]:
    """The key that goes down at each step that presses one, in order (a step changes exactly one key, protocol.py)."""
    downs: list[Key] = []
    held = Key(0)
    for step in steps:
        if step.mask & ~held:
            downs.append(step.mask & ~held)
        held = step.mask
    return downs


@pytest.mark.parametrize("arrows", [STATIC, (Arrow.LEFT, Arrow.LEFT, Arrow.DOWN, Arrow.LEFT)])
def test_a_real_input_layer_plays_space_then_the_arrows_left_to_right_one_down_per_arrow(monkeypatch, arrows):
    """C16 test 9. The input layer's clock and sleep are the attempt's FakeClock (as tests/route/test_walk_cli.py:576-577),
    so both reaction waits run on fake time."""
    clock = FakeClock()
    monkeypatch.setattr(input_layer, "_clock", clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", clock.sleep)
    link = RecordingLink()
    layer = InputLayer(link, TimingModel(np.random.default_rng(9)))
    frames = FakeFrames((FRAME,), clock=clock)
    res = attempt(frames, layer, FakePanelDetector((PANEL,)), FakeArrowDetector((_boxes(*arrows),)), FakeSpin(), clock,
                  threading.Event(), PARAMS, clock.now_ns())
    assert res.outcome is None and res.detail == ""
    assert [event[0] for event in link.events] == ["play", "play"]  # exactly two plays and no release_all
    space, keys = link.events[0][1], link.events[1][1]
    assert _downs(space) == [Key.SPACE] and {step.mask for step in space} == {Key.SPACE, Key(0)}
    assert _downs(keys) == [_KEY_OF[arrow] for arrow in arrows]  # left to right, one down per arrow
    assert {step.mask for step in keys} <= {Key(0), *_KEY_OF.values()}
    assert res.pressed == tuple(_KEY_OF[arrow].name for arrow in arrows)


# ---- No repeated failed answer (DC9, PC201) ----

R = spinning.RETRY_ORDER  # as shipped (C11 step F); the tests only patch which solver each name finds
SPUN = ("UP", "SPINNING", "SPINNING", "RIGHT")  # the read of SPIN_13
SHIPPED = ("UP", "DOWN", "LEFT", "RIGHT")  # pressed when the solver answers DOWN, LEFT
NEVER = "this candidate was not to be asked"


def _retry_rig(monkeypatch, scripts: dict[str, tuple], *, spin_name: str = R[0], **kwargs) -> tuple[Rig, dict]:
    """A rig whose panel spins at indices 1 and 2 and whose solver, named `spin_name`, answers DOWN, LEFT; each name of
    RETRY_ORDER finds, through `spinning.all_candidates()`, a FakeSpin scripted with `scripts[name]` (with none, it
    fails)."""
    candidates = {name: FakeSpin(name, scripts.get(name, (NEVER,))) for name in R}
    monkeypatch.setattr(spinning, "all_candidates", lambda: tuple(candidates.values()))
    rig = _rig(boxes=(_boxes(*SPIN_13),), spins=(Arrow.DOWN, Arrow.LEFT), spin_name=spin_name, **kwargs)
    return rig, candidates


def test_retry_order_as_shipped_starts_with_the_shipped_method_and_has_three_more():
    assert R[0] == spinning.METHOD_NAME and len(R) >= 4  # the tests below take R[1] to R[3]


def test_a_repeated_failed_answer_is_replaced_by_the_next_method_of_retry_order_on_the_same_burst(monkeypatch):
    rig, c = _retry_rig(monkeypatch, {R[0]: (Arrow.RIGHT,), R[1]: (Arrow.LEFT, Arrow.UP), R[2]: (Arrow.DOWN,)})
    res = rig.run(avoid=frozenset({(SPUN, SHIPPED)}))
    assert rig.sent("sequence") == [("sequence", ((Key.UP, Key.LEFT, Key.UP, Key.RIGHT),), BURST_STAMPS[-1])]
    assert res.outcome is None and res.pressed == ("UP", "LEFT", "UP", "RIGHT") and res.read == SPUN
    assert res.detail == f"retry method {R[1]}"
    assert c[R[1]].indices == [1, 2] and all(a is b for a, b in zip(c[R[1]].series, rig.spin.series, strict=True))
    assert rig.frames.burst_calls == [(_spin_region(), PARAMS.burst_s)]  # one burst, solved again, not taken again
    assert c[R[0]].indices == [] and c[R[2]].indices == [] and c[R[3]].indices == []
    assert res.t_read_ns == BURST_STAMPS[-1] and res.spinning_method == R[0]  # R7: spin.name; the switch is in detail


def test_a_retry_method_that_repeats_a_failed_answer_or_fails_is_passed_over(monkeypatch):
    rig, c = _retry_rig(monkeypatch, {R[1]: (Arrow.DOWN, Arrow.LEFT), R[2]: (Arrow.UP, "no turn-back found"),
                                      R[3]: (Arrow.RIGHT,)})
    # a failed pair of another read does not count against R[3]'s answer
    avoid = frozenset({(SPUN, SHIPPED), (("UP", "SPINNING", "SPINNING", "LEFT"), ("UP", "RIGHT", "RIGHT", "RIGHT"))})
    res = rig.run(avoid=avoid)
    assert res.outcome is None and res.pressed == ("UP", "RIGHT", "RIGHT", "RIGHT")
    assert res.detail == f"retry method {R[3]}"
    assert c[R[1]].indices == [1, 2] and c[R[2]].indices == [1, 2] and c[R[3]].indices == [1, 2]


def test_a_retry_answer_with_no_key_is_passed_over_and_raises_nothing(monkeypatch):
    rig, c = _retry_rig(monkeypatch, {R[1]: (Arrow.SPINNING,), R[2]: (Arrow.RIGHT,)})
    res = rig.run(avoid=frozenset({(SPUN, SHIPPED)}))
    assert res.outcome is None and res.pressed == ("UP", "RIGHT", "RIGHT", "RIGHT")
    assert res.detail == f"retry method {R[2]}" and c[R[1]].indices == [1, 2]


@pytest.mark.parametrize("script", [(Arrow.DOWN, Arrow.LEFT), ("no turn-back found",)], ids=["repeat", "fail"])
def test_every_method_repeating_or_failing_presses_the_shipped_answer_and_says_so(monkeypatch, script):
    rig, c = _retry_rig(monkeypatch, {name: script for name in R[1:]})
    res = rig.run(avoid=frozenset({(SPUN, SHIPPED)}))
    assert rig.sent("sequence") == [("sequence", ((Key.UP, Key.DOWN, Key.LEFT, Key.RIGHT),), BURST_STAMPS[-1])]
    assert res.outcome is None and res.pressed == SHIPPED
    assert res.detail == "no retry method gives a new answer: pressed the shipped answer again"
    assert all(c[name].indices[:1] == [1] for name in R[1:]) and c[R[0]].indices == []


@pytest.mark.parametrize("avoid", [None, frozenset(), frozenset({(("UP", "SPINNING", "SPINNING", "LEFT"), SHIPPED)}),
                                   frozenset({(SPUN, ("UP", "LEFT", "DOWN", "RIGHT"))})],
                         ids=["default", "empty", "another read", "another answer"])
def test_an_avoid_without_the_answer_presses_the_shipped_method_as_before(monkeypatch, avoid):
    rig, c = _retry_rig(monkeypatch, {name: (Arrow.UP,) for name in R})
    res = rig.run() if avoid is None else rig.run(avoid=avoid)
    assert res.outcome is None and res.pressed == SHIPPED and res.detail == ""
    assert all(candidate.indices == [] for candidate in c.values())


def test_a_read_with_no_spinning_arrow_ignores_avoid(monkeypatch):
    _, c = _retry_rig(monkeypatch, {name: (Arrow.UP,) for name in R})
    rig = _rig()  # the static panel
    res = rig.run(avoid=frozenset({(_names(STATIC), _names(STATIC_KEYS))}))
    assert rig.sent("sequence") == [("sequence", (STATIC_KEYS,), rig.frames.stamps[0])]
    assert res.detail == "" and rig.frames.burst_calls == []
    assert all(candidate.indices == [] for candidate in c.values())


@pytest.mark.parametrize("spin_name, first", [(R[1], R[2]), ("fake-spin", R[0])], ids=["second", "not in the order"])
def test_the_retry_starts_after_the_solvers_own_place_in_retry_order(monkeypatch, spin_name, first):
    """The next methods are those after the solver's name; a solver named nowhere in RETRY_ORDER (a test's) has all of
    them next. The solver's own name is not tried again."""
    rig, c = _retry_rig(monkeypatch, {name: (Arrow.UP,) for name in R}, spin_name=spin_name)
    res = rig.run(avoid=frozenset({(SPUN, SHIPPED)}))
    assert res.pressed == ("UP", "UP", "UP", "RIGHT") and res.detail == f"retry method {first}"
    assert [name for name in R if c[name].indices] == [first]


def test_a_stop_set_by_a_retry_method_ends_stopped_before_the_keys_with_the_burst_kept(monkeypatch):
    rig, c = _retry_rig(monkeypatch, {R[1]: (Arrow.UP,)})
    c[R[1]].on_solve = lambda k: rig.stop.set()
    res = rig.run(avoid=frozenset({(SPUN, SHIPPED)}))
    assert res.outcome is AttemptOutcome.STOPPED and rig.sent("sequence") == [] and res.pressed is None
    assert [t for _, t in res.burst] == list(BURST_STAMPS) and rig.layer.released == 0


# ---- Test 10: every failure is an AttemptResult; the stamps are set exactly when their step ran ----

SPACE, PANEL_T, READ, KEYS = "t_space_ns", "t_panel_ns", "t_read_ns", "t_keys_done_ns"
SPINNY = {"boxes": (_boxes(*SPIN_13),), "spins": (Arrow.DOWN, Arrow.LEFT)}
CASES = {
    "stop before Space": ({}, AttemptOutcome.STOPPED, ()),
    "Space aborted": ({"tap": InputError.ABORTED}, AttemptOutcome.STOPPED, (SPACE,)),
    "Space link lost": ({"tap": InputError.LINK_LOST}, AttemptOutcome.LINK_DOWN, (SPACE,)),
    "Space write failed": ({"tap": InputError.WRITE_FAILED}, None, (SPACE, PANEL_T, READ, KEYS)),
    "no panel": ({"panels": (None,)}, AttemptOutcome.NO_PANEL, (SPACE,)),
    "frame failures": ({"frames": ("no frame",)}, AttemptOutcome.NO_PANEL, (SPACE,)),
    "wrong count": ({"boxes": (_boxes(Arrow.UP),)}, AttemptOutcome.BAD_READ, (SPACE,)),
    "Stage A model": ({"panels": ("x",)}, AttemptOutcome.BAD_READ, (SPACE,)),
    "Stage B model": ({"boxes": ("x",)}, AttemptOutcome.BAD_READ, (SPACE,)),
    "stop in the wait": ({"panels": (None,), "on_frame": lambda r, k: r.stop.set()}, AttemptOutcome.STOPPED, (SPACE,)),
    "stop before the burst": ({**SPINNY, "on_frame": lambda r, k: r.stop.set()}, AttemptOutcome.STOPPED,
                              (SPACE, PANEL_T)),
    "burst failure": ({**SPINNY, "bursts": ("x",)}, AttemptOutcome.BAD_READ, (SPACE, PANEL_T)),
    "solve failure": ({**SPINNY, "spins": ("x",)}, AttemptOutcome.BAD_READ, (SPACE, PANEL_T)),
    "no key for the answer": ({**SPINNY, "spins": (Arrow.SPINNING,)}, AttemptOutcome.BAD_READ, (SPACE, PANEL_T, READ)),
    "stop in the solve": ({**SPINNY, "on_solve": lambda r, k: r.stop.set()}, AttemptOutcome.STOPPED,
                          (SPACE, PANEL_T, READ)),
    "stop before the keys": ({"on_frame": lambda r, k: r.stop.set()}, AttemptOutcome.STOPPED, (SPACE, PANEL_T, READ)),
    "keys aborted": ({"sequence": InputError.ABORTED}, AttemptOutcome.STOPPED, (SPACE, PANEL_T, READ, KEYS)),
    "keys not connected": ({"sequence": InputError.NOT_CONNECTED}, AttemptOutcome.LINK_DOWN,
                           (SPACE, PANEL_T, READ, KEYS)),
    "keys write failed": ({"sequence": InputError.WRITE_FAILED}, None, (SPACE, PANEL_T, READ, KEYS)),
    "keys too long": ({"sequence": InputError.TOO_LONG}, AttemptOutcome.ARROWS_IGNORED,
                      (SPACE, PANEL_T, READ, KEYS)),
    "keys rejected": ({"sequence": InputError.REJECTED}, AttemptOutcome.ARROWS_IGNORED,
                      (SPACE, PANEL_T, READ, KEYS)),
    "keys played in part": ({"sequence": InputError.NOTIFY_FAILED}, None, (SPACE, PANEL_T, READ, KEYS)),
    "Space refused": ({"tap": InputError.REJECTED}, AttemptOutcome.NO_PANEL, ()),
    "spinning solved": (SPINNY, None, (SPACE, PANEL_T, READ, KEYS)),
}


@pytest.mark.parametrize("name", list(CASES))
def test_every_path_returns_an_attempt_result_with_the_stamps_of_the_steps_that_ran(name):
    kwargs, outcome, stamped = CASES[name]
    rig = _rig(**kwargs)
    if name == "stop before Space":
        rig.stop.set()
    res = rig.run()  # raises nothing
    assert isinstance(res, AttemptResult) and res.outcome == outcome
    assert {key for key in (SPACE, PANEL_T, READ, KEYS) if getattr(res, key) is not None} == set(stamped)
    taps, sequences = rig.sent("tap"), rig.sent("sequence")
    assert len(taps) == (SPACE in stamped or name == "Space refused") and len(sequences) == (KEYS in stamped)
    assert (res.pressed is not None) == (KEYS in stamped and outcome is not AttemptOutcome.ARROWS_IGNORED)
    if SPACE in stamped:
        assert res.t_space_ns == rig.layer.times[0] + 1_000
    if PANEL_T in stamped:
        assert res.t_panel_ns == rig.frames.stamps[-1]
    if KEYS in stamped:
        assert res.t_keys_done_ns == rig.layer.times[1] + 1_000 and sequences[0][2] == res.t_read_ns
    assert rig.layer.released == 0


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_importing_solve_imports_no_model_capture_or_vision_module():
    code = ("import sys; import src.rune_solver.solve; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in ('ultralytics', 'torch', 'bettercam') "
            "or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- DES-B5a U6a: when the panel was first seen ----


@pytest.mark.parametrize("kwargs, first", [
    pytest.param({"panels": (None, PANEL)}, 1, id="read_at_once"),
    pytest.param({"panels": (None, PANEL), "boxes": (_boxes(*STATIC)[:3], _boxes(*STATIC))}, 1, id="read_later"),
    pytest.param({"boxes": (_boxes(*STATIC)[:3],)}, 0, id="wrong_count"),
    pytest.param({"panels": (None, PANEL), "boxes": ("out of memory",)}, 1, id="arrow_model_fails"),
    pytest.param({"panels": (PANEL, None), "boxes": (_boxes(*STATIC)[:3],)}, 0, id="seen_once"),
])
def test_the_panels_first_picture_is_kept_whatever_the_arrows_are(kwargs, first):
    """From it the game's 10 s run, so the trip knows how long a panel can stay open. `t_panel_ns` is another picture:
    the one that was read."""
    rig = _rig(**kwargs)
    res = rig.run()
    assert res.t_panel_first_ns == rig.frames.stamps[first]


def test_no_box_gives_no_first_picture():
    assert _rig(panels=(None,)).run().t_panel_first_ns is None
    assert _rig(tap=InputError.REJECTED).run().t_panel_first_ns is None
