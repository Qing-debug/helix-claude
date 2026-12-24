"""The repair after a lost Bluetooth link (B4 2.7a): the one key that is sent after a run has ended.

It stands in a file of its own because the proof `link_loss` of an unattended start (`src/farm/start.py`) holds the sum of
this file: any change here, a comment too, voids the proof, and the probe `link_loss_hold` has to be run again. So nothing
else goes in here. Which keys may be down is `InputLayer.left_down` (input_layer.py).
"""
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from returns.pipeline import is_successful
from returns.result import Result

from src.input import actions
from src.input.input_layer import InputLayer, Link
from src.input.link import SendReport
from src.input.protocol import Key, key_name

# Seams the tests monkeypatch, as in input_layer.py
_clock = time.perf_counter_ns
_sleep = time.sleep

LIFT_LIMIT_S = 30.0  # from its start; after that no key is sent
LIFT_PAUSE_S = 1.0  # between the reconnect and the first tap, as measured on 2026-12-23; also between two tries to connect


class ReconnectLink(Link, Protocol):
    """A link that can be connected again after it was lost."""

    def connect(self, timeout_s: float = 30.0) -> Result[object, str]: ...


@dataclass(frozen=True)
class LinkRepair:
    """What `lift_after_link_loss` did."""

    tapped: tuple[Key, ...]  # one tap each, confirmed by the board: these are up
    left: tuple[Key, ...]  # may still be down for Windows: a person has to press and release each of them once
    why: str | None  # why there are keys in `left`; None without any
    report: SendReport | None  # of the last tap in `tapped`: with `left` empty, all keys are up since its `done_ns`


def lift_after_link_loss(link: ReconnectLink, layer: InputLayer, *, stopped: Callable[[], bool] = lambda: False,
                         may_tap: Callable[[], bool] = lambda: True,
                         sleep: Callable[[float], None] | None = None) -> LinkRepair | None:
    """The one time that keys are sent after a run has ended (B4 2.7a, O-B4-1): connect once more and tap each key of
    `layer.left_down()` once, because Windows keeps a key down whose board has gone, so she would walk on for hours.

    Its limits: it does nothing (None) unless the link was lost while keys may have been down, so never after a stop with
    the link alive. No key is tapped twice: the layer's list is emptied before anything else, so a second call does
    nothing, and the first tap that the board does not confirm is the last one. Nothing is sent when the board does not
    come back within `LIFT_LIMIT_S`, nor once `stopped()` (asked before each try to connect and before each tap; for a
    stop asked for since this began) or not `may_tap()`. What was not tapped is in `left`, for a person to press.

    `link` is the bare link, not the layer's: a run's `InputLayer` sends nothing once it has been stopped, and
    `_FirstRelease` must not take the release below for the moment at which the keys came up. Runs on the thread of the
    layer's actions, after the last of them."""
    keys = layer._take_left_down()
    if not keys:
        return None
    pause = _sleep if sleep is None else sleep
    deadline_ns = _clock() + int(LIFT_LIMIT_S * 1e9)
    tapped: list[Key] = []
    last: SendReport | None = None

    def end(why: str | None) -> LinkRepair:
        return LinkRepair(tuple(tapped), keys[len(tapped):], why, last)

    why = "the board did not come back"
    while True:
        left_s = (deadline_ns - _clock()) / 1e9
        if stopped():
            return end("a stop was asked for before the board was back")
        if left_s <= 0:
            return end(why)
        connected = link.connect(timeout_s=left_s)
        if is_successful(connected):
            break
        why = f"the board did not come back: {connected.failure()}"
        pause(min(LIFT_PAUSE_S, max(0.0, (deadline_ns - _clock()) / 1e9)))
    link.release_all()  # for a board that never lost its power and still holds the key; for Windows it lifts nothing
    pause(LIFT_PAUSE_S)
    for key in keys:
        if stopped():
            return end("a stop was asked for before the tap")
        if _clock() >= deadline_ns:
            return end(f"the board came back too late (limit {LIFT_LIMIT_S:g} s)")
        if not may_tap():
            return end("not tapped: the test window is not in front")
        played = link.play(actions.tap(layer._model, key).steps)
        if not is_successful(played):
            return end(f"the board did not confirm the tap of {key_name(key)}: {played.failure()}")
        tapped.append(key)
        last = played.unwrap()
    return end(None)
