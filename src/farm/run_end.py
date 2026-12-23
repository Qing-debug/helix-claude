"""The end of a farm run (DES-B6a 2.7): the final look, which says whether anything on the screen needs a person before the
next run may start, and the end sound. Both run on `route-run`, after the keys are up and `stop.json` is written.

`look_open` and `judge_look` are pure and count in picture stamps, so the false-alarm budget asks them about recorded
pictures. Not here: whether the next run may start (`safety.restart_rule`) and the needs-a-look note (`needs_look`)."""

import contextlib
import threading
import time
import winsound
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2

from src.screen.types import HudState, Overlay
from src.screen.watch import HudWatch

HOLD_AFTER_S = 0.4  # an unknown thing over the game counts from this age on [first value]
FINAL_LOOK_S = 2.0
LOOK_MORE_S = 1.0  # the look goes on for at most this much longer, while one bad picture is neither confirmed nor excused
SOUND_S = 3.0  # the longest wait for the end sound

_FRESH_S = 1.0  # the newest picture may be this old at the end of the look
_GOOD_AFTER_BAD = 2  # good pictures that excuse one bad picture before them
_ENDED_WATCH_WAIT_S = 0.05  # a watch that has ended answers at once: without a pause the look would burn a core

_NS = 1_000_000_000


@dataclass(frozen=True)
class FinalLook:
    """What the screen showed in the seconds after the keys were let go."""

    clear: bool  # nothing on it needs a person: the next run may start by itself
    pictures: int  # fresh ones seen
    text: str  # "clear", or what was in the way; `needs_look` reads "covered", "window" and "something lay over the game" in it
    picture: Path | None  # the saved last picture, None when there is none


def look_open(states: Sequence[HudState], start_ns: int, now_ns: int) -> bool:
    """Whether the look has to go on: for 2 s, and up to 1 s more while its only bad picture is still open, so that one
    misread picture at the very end is excused, or confirmed, by those after it."""
    if now_ns < start_ns + FINAL_LOOK_S * _NS:
        return True
    fresh = [state for state in states if state.t_ns > start_ns]  # as `judge_look`: the budget hands over older ones too
    if now_ns >= start_ns + (FINAL_LOOK_S + LOOK_MORE_S) * _NS or any(state.dead is True for state in fresh):
        return False
    return len(_bad(fresh)) == 1 and not _excused(fresh)


def judge_look(states: Sequence[HudState], start_ns: int, end_ns: int) -> tuple[bool, str]:
    """Whether the look is clear, and `FinalLook.text`. The first thing that is wrong names it."""
    fresh = [state for state in states if state.t_ns > start_ns]
    if not fresh:
        return False, "not clear: no fresh picture"
    if fresh[-1].t_ns < end_ns - _FRESH_S * _NS:
        return _not_clear("the pictures stopped", fresh)
    if any(state.dead is True for state in fresh):
        return _not_clear("the character is dead", fresh)
    if _bad(fresh) and not _excused(fresh):
        covered = _what_was_covered(fresh)
        if covered is None:
            return _not_clear("cannot tell whether the character is alive", fresh)
        return False, f"not clear: covered: {covered}"
    window = _window(fresh[-1])
    if window is not None:
        x1, y1, x2, y2 = window.box
        return False, f"not clear: window {x2 - x1}x{y2 - y1} at ({x1}, {y1})"
    return True, "clear (one picture could not be read)" if _bad(fresh) else "clear"


def take_final_look(hud: HudWatch, run_folder: Path, *,
                    now_ns: Callable[[], int] = time.perf_counter_ns) -> FinalLook:
    """Looks at the game for 2 to 3 s and saves the last picture as `<run_folder>/end.png`. `hud` must still run. Never
    raises. `now_ns` is the clock of the picture stamps."""
    states: list[HudState] = []
    try:
        start_ns = now_ns()
        _collect(hud, states, start_ns, now_ns)
        clear, text = judge_look(states, start_ns, now_ns())
    except Exception as error:
        clear, text = _not_clear(f"the look broke off: {type(error).__name__}: {error}", states)
    return FinalLook(clear, len(states), text, _save_picture(hud, run_folder / "end.png"))


def play_end_sound() -> None:
    """Windows' "Critical Stop", so that somebody in the room hears that a run needs a look. Returns after at most 3 s.
    Not `SND_ASYNC`: that returns at once, and the command line's process would end before the sound."""
    def play() -> None:
        with contextlib.suppress(RuntimeError):  # no sound device, or no sound set in Windows
            winsound.PlaySound("SystemHand", winsound.SND_ALIAS)

    player = threading.Thread(target=play, name="end-sound", daemon=True)
    with contextlib.suppress(RuntimeError):  # Windows gives no thread
        player.start()
        player.join(SOUND_S)


def _collect(hud: HudWatch, states: list[HudState], start_ns: int, now_ns: Callable[[], int]) -> None:
    after_ns = start_ns
    while look_open(states, start_ns, now := now_ns()):
        ends_ns = start_ns + round(FINAL_LOOK_S * _NS)
        if now >= ends_ns:
            ends_ns += round(LOOK_MORE_S * _NS)
        state = hud.wait_newer(after_ns, (ends_ns - now) / _NS)
        if state is not None:
            states.append(state)
            after_ns = state.t_ns
        elif (left_s := (ends_ns - now_ns()) / _NS) > 0:
            time.sleep(min(_ENDED_WATCH_WAIT_S, left_s))


def _bad(states: Sequence[HudState]) -> list[int]:
    """Where the states are that show the game covered or do not know whether the character is alive."""
    return [i for i, state in enumerate(states) if not state.anchor_ok or state.dead is None]


def _excused(states: Sequence[HudState]) -> bool:
    """Whether the bad state is the only one, a misread picture, because enough good ones came after it."""
    bad = _bad(states)
    return len(bad) == 1 and len(states) - 1 - bad[0] >= _GOOD_AFTER_BAD


def _what_was_covered(states: Sequence[HudState]) -> str | None:
    """What the first state with something covered does not show; None: every state shows all of it."""
    for state in states:
        if not state.minimap_seen:
            return "the minimap" if state.hud_seen else "the whole display"
        if not state.hud_seen or state.hp is None:
            return "the HP and MP bars"
    return None


def _window(state: HudState) -> Overlay | None:
    """An unknown window over the game that is not just a skill's flash."""
    return next((over for over in state.overlays
                 if over.kind == "unknown" and state.t_ns - over.first_seen_ns >= HOLD_AFTER_S * _NS), None)


def _not_clear(why: str, states: Sequence[HudState]) -> tuple[bool, str]:
    """For a reason that does not itself name a cover or a window: says when there was one too, because then an agent may
    clear the note only with a second agent's answer (H186 c)."""
    over = _what_was_covered(states) is not None or (len(states) > 0 and _window(states[-1]) is not None)
    return False, f"not clear: {why}" + ("; something lay over the game" if over else "")


def _save_picture(hud: HudWatch, path: Path) -> Path | None:
    """Not `cv2.imwrite`: under a folder name with a non-ASCII letter it writes nothing and says True."""
    try:
        bgr = hud.picture()
        if bgr is None:
            return None
        path.write_bytes(cv2.imencode(".png", bgr)[1].tobytes())
    except Exception:  # the look counts without its picture
        return None
    return path
