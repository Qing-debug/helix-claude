"""Passive full-screen capture for rune spawn sets (rune plan task C21; contracts R5 `FrameSource`, R7 `FrameAppender`).

    python -m src.rune_solver.harness.record_screen --out data/runes/capture/<map>_<date> --minutes M [--every-s 5] [--max-frames 1000]

Run from the repo root beside Hong's play ([Hong] H-2), with the game on the captured monitor (monitor 2, `get_camera(0,
1)`, the minimap thread's camera). It grabs one whole-screen frame every `--every-s` seconds and writes each with
`FrameAppender` (`src/rune_solver/saved_frames.py`, R7): `NNNNN.png` (BGR on disk) and then its `index,t_ns` line in
`stamps.csv`, flushed, so a crash leaves at most one PNG without its stamp; `load_frames(out, rgb=False)` reads the folder
back. It sends no key, starts no minimap thread and never writes `index.jsonl`: that name marks a B17 minimap recording
to C12's reader (`rune_icon.load_minimaps`), which crops every other image as a full frame. It saves frames for spawn
sets only, never outcome cases: an `OutcomeCase` needs the time the solving keys were done (R7), which a tool that sends
no key cannot know.

`capture` polls `frames.full_frame()` (R5: a BGR frame and the camera's stamp, or a `Failure`). The schedule is
`src/route/harness/record_minimap.py`'s: poll k is due at start + k * `every_s`, so the time a poll takes is not added to
the interval, and a poll that runs late is not caught up: it runs at once and the next one is due one interval after it,
not several at once. The end test runs after each poll: `seconds` have passed, `max_frames` frames are saved, or `stop`
is set (a `stop` already set still makes the first poll). A `Success` is appended with the stamp `full_frame` gave
(`rgb=False`: camera frames are BGR); a `Failure` is a miss, counted and logged once per distinct text as
`record_screen: <text>` (on a screen where nothing changes every poll is a miss: `full_frame` gets no new picture within
its time-out); an append `Failure` ends the capture with that `Failure`, and the frames saved before it stay. A
`KeyboardInterrupt` (Ctrl+C) during `capture` closes the appender, logs `stopped (Ctrl+C)` and ends the capture as `stop`
does, with the counts so far.

`--out` names the folder after the map, because C12's `rune_icon` uses a flat root's own name as each crop's `map`:
`<map>` is the map's HX folder name up to ` x <n>` (for example `Arcana - X`, exact case and spacing) when the map is in
HX, so C13's map key puts the map's HX crops and its captured crops on one side of the split (RR71b N7); a map not in HX
takes any name, used the same way every time.

Exit codes: 0 at least one frame saved; 1 none saved, or a write failed (the frames saved before it stay); 2 refused, always
before the camera is made: an `--out` that does not resolve inside `data/runes/capture/` (or is that folder itself), is a
file or holds anything, `--minutes` not finite and above 0, `--every-s` not finite and at least 0.5 (a full-frame PNG
write takes a noticeable part of a second), either one so large that its nanoseconds are not finite (1e300), `--max-frames`
below 1. At the end it prints `<saved> frames, <misses> misses in <out>`, the mean PNG size and the next commands
(`rune_icon sheets`, then `draft` for Hong's label check, H-3).

Imports: the camera (`src.vision.camera`, bettercam, Windows only) and `CameraFrameSource` are imported inside
`_make_frames`, and `RealClock` inside `_make_clock`; `Clock` and `FrameSource` are imported under `TYPE_CHECKING` only
(annotations). `src/route/walker.py` re-exports `RealClock` and imports `src.input` at module level, and C20 makes
`src/rune_solver/runtime.py` import the walker (N4 B17, RR71b N6), so this module imports no `src.vision`, bettercam or
`src.input` module and loads anywhere (plan hard rules 2, 5 and 9).
"""

import argparse
import math
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.saved_frames import FrameAppender

if TYPE_CHECKING:
    from src.route.ports import Clock
    from src.rune_solver.runtime import FrameSource

_REPO = Path(__file__).resolve().parents[3]
_CAPTURE = _REPO / "data" / "runes" / "capture"  # every --out must lie inside it

DEFAULT_EVERY_S = 5.0
DEFAULT_MAX_FRAMES = 1000
MIN_EVERY_S = 0.5  # a full-frame PNG write takes a noticeable part of a second


@dataclass(frozen=True)
class CaptureCount:
    saved: int   # frames appended
    misses: int  # polls whose `full_frame` was a `Failure`


def _check_arguments(every_s: float, seconds: float, max_frames: int) -> Result[None, str]:
    # the nanosecond values `capture` rounds below must be finite too: 1e300 s * 1e9 is inf, and `round(inf)` raises
    if not (math.isfinite(seconds * 1e9) and seconds > 0):
        return Failure(f"the capture time (--minutes) must be a finite number above 0 (and not so large that its "
                       f"nanoseconds overflow), got {seconds!r} s")
    if not (math.isfinite(every_s * 1e9) and every_s >= MIN_EVERY_S):
        return Failure(f"--every-s must be a finite number of at least {MIN_EVERY_S:g} (a full-frame PNG write takes "
                       f"a noticeable part of a second; not so large that its nanoseconds overflow), got {every_s!r}")
    if isinstance(max_frames, bool) or not isinstance(max_frames, int) or max_frames < 1:
        return Failure(f"--max-frames must be a whole number of at least 1, got {max_frames!r}")
    return Success(None)


def capture(frames: FrameSource, appender: FrameAppender, every_s: float, seconds: float, max_frames: int,
            clock: Clock, stop: threading.Event | None = None,
            log: Callable[[str], None] | None = None) -> Result[CaptureCount, str]:
    """Append one `frames.full_frame()` every `every_s` seconds until `seconds` pass, `max_frames` are saved or `stop`
    is set (see the module docstring). The caller owns `appender` and closes it; a Ctrl+C closes it here too."""
    checked = _check_arguments(every_s, seconds, max_frames)
    if not is_successful(checked):
        return Failure(checked.failure())
    interval_ns = round(every_s * 1e9)
    limit_ns = round(seconds * 1e9)
    saved = misses = 0
    logged: set[str] = set()
    try:
        start = clock.now_ns()
        due = start
        while True:
            got = frames.full_frame()
            if is_successful(got):
                frame, t_ns = got.unwrap()
                written = appender.append(frame, t_ns)
                if not is_successful(written):
                    return Failure(written.failure())
                saved += 1
            else:
                misses += 1
                text = got.failure()
                if text not in logged:
                    logged.add(text)
                    if log is not None:
                        log(f"record_screen: {text}")
            if saved >= max_frames or (stop is not None and stop.is_set()) or clock.now_ns() - start >= limit_ns:
                break
            due += interval_ns
            wait_ns = due - clock.now_ns()
            if wait_ns > 0:
                clock.sleep(wait_ns / 1e9)
            else:
                due = clock.now_ns()  # running late: this poll runs now, the next one an interval later, no catching up
    except KeyboardInterrupt:
        appender.close()
        if log is not None:
            log("stopped (Ctrl+C)")
    return Success(CaptureCount(saved, misses))


def _make_frames() -> FrameSource:
    """The whole-screen source over monitor 2's shared camera (seam: the tests replace it)."""
    from src.rune_solver.runtime import CameraFrameSource
    from src.vision.camera import get_camera  # Windows only (bettercam); never at module level

    return CameraFrameSource(get_camera(0, 1))


def _make_clock() -> Clock:
    """`RealClock` (seam: the tests replace it). From `ports`, not `walker`, which imports `src.input`."""
    from src.route.ports import RealClock

    return RealClock()


def _resolve_out(out: Path) -> Result[Path, str]:
    """`out` resolved, if it is a new or empty folder inside `data/runes/capture/` (not that folder itself)."""
    resolved = out.resolve()
    root = _CAPTURE.resolve()
    if resolved == root or not resolved.is_relative_to(root):
        return Failure(f"--out must be a folder inside {root}, got {resolved}")
    try:
        if resolved.exists() and not resolved.is_dir():
            return Failure(f"--out {resolved} is a file, not a folder")
        if resolved.is_dir() and any(resolved.iterdir()):
            return Failure(f"--out {resolved} already holds files; give a new folder")
    except OSError as error:
        return Failure(f"cannot look at --out {resolved}: {error}")
    return Success(resolved)


def _shown(path: Path) -> str:
    """`path` relative to the repo (forward slashes), as the next commands take it; the full path outside the repo."""
    try:
        return path.relative_to(_REPO.resolve()).as_posix()
    except ValueError:
        return str(path)


def _say(line: str) -> None:
    print(line, flush=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.record_screen",
        description="Save a full-screen frame of the captured monitor every few seconds, for rune spawn sets (rune plan "
                    "C21). Sends no key.")
    parser.add_argument("--out", type=Path, required=True,
                        help="a new folder inside data/runes/capture/, named <map>_<date>, for example "
                             "\"data/runes/capture/Arcana - X_2026-11-27\" (<map>: the map's HX folder name up to "
                             "' x <n>' when the map is in HX, else any name, used the same way every time)")
    parser.add_argument("--minutes", type=float, required=True, help="how long to capture")
    parser.add_argument("--every-s", type=float, default=DEFAULT_EVERY_S,
                        help=f"seconds between frames (default {DEFAULT_EVERY_S:g}, at least {MIN_EVERY_S:g})")
    parser.add_argument("--max-frames", type=int, default=DEFAULT_MAX_FRAMES,
                        help=f"stop after this many frames (default {DEFAULT_MAX_FRAMES})")
    args = parser.parse_args(argv)

    out = _resolve_out(args.out)
    if not is_successful(out):
        print(f"error: {out.failure()}", file=sys.stderr)
        return 2
    seconds = args.minutes * 60
    checked = _check_arguments(args.every_s, seconds, args.max_frames)
    if not is_successful(checked):
        print(f"error: {checked.failure()}", file=sys.stderr)
        return 2
    out_dir = out.unwrap()

    frames = _make_frames()
    clock = _make_clock()
    opened = FrameAppender.open(out_dir, rgb=False)
    if not is_successful(opened):
        print(f"error: {opened.failure()}", file=sys.stderr)
        return 1
    appender = opened.unwrap()
    try:
        result = capture(frames, appender, args.every_s, seconds, args.max_frames, clock, log=_say)
    finally:
        appender.close()
    if not is_successful(result):
        print(f"error: {result.failure()} ({appender.count} frames saved before it stay in {out_dir})", file=sys.stderr)
        return 1
    count = result.unwrap()
    print(f"{count.saved} frames, {count.misses} misses in {out_dir}")
    if count.saved == 0:
        print("error: no frame was saved; is anything changing on the captured monitor (monitor 2)?", file=sys.stderr)
        return 1
    sizes = [path.stat().st_size for path in out_dir.glob("*.png")]
    if sizes:
        print(f"mean PNG size {sum(sizes) / len(sizes) / 1024:.1f} KiB over {len(sizes)} files")
    frames_arg = _shown(out_dir)
    set_arg = f"data/runes/spawn/{out_dir.name}"
    print(f"next: python -m src.rune_solver.harness.rune_icon sheets --frames \"{frames_arg}\" --out \"{set_arg}\"")
    print(f"then: python -m src.rune_solver.harness.rune_icon draft --set \"{set_arg}\" --icon assets/rune "
          "(its labels are for Hong's check, H-3)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
