"""`python tools/screen_cost.py [--seconds S]`: what the whole-monitor picture costs the capture of the minimap (M4 part
a, B1a spec 2.10). No key, no board and no window; it needs the game visible on the captured monitor.

The arms: the picture off, one every 0.2 s, the same with `HudWatch` and the recorder at work, one every 0.5 s. Each
runs S seconds (default 60), in this order and then reversed, so the default takes about 8 minutes and a quarter. For
each run it prints the minimap pictures per second, the longest gap between two, the CPU time of the whole process, the
searches for the minimap (the capture makes one at least every 22 s) with the longest of them, and the longest gap
between two screen pictures around a search. The two recording runs save what they see into
`data/farm/screen_cost/<UTC time>/` of the main checkout (about 160 MB at the default; it shows names).

Exit codes: 0 every run was measured; 1 a run had no minimap picture, the capture broke, or a recording run failed or
read the HUD in, or saved, under half of the pictures its period gives, so it did not carry its load; 2 refused; 3 no minimap."""
import argparse
import math
import sys
import threading
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import pairwise
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script, sys.path[0] is tools/; imports are rooted at `src.` and `tools.`
    sys.path.insert(0, str(REPO))

import cv2  # noqa: E402
from returns.pipeline import is_successful  # noqa: E402

from src.farm import needs_look  # noqa: E402
from src.farm.measure.record_game import HudRecording, saved_pictures  # noqa: E402
from src.route import runtime  # noqa: E402

ARMS: tuple[tuple[str, float | None, bool], ...] = (       # name, seconds between two screen pictures, recording
    ("off", None, False), ("0.2", 0.2, False), ("0.2 with HudWatch and recorder", 0.2, True), ("0.5", 0.5, False))
ORDER = ARMS + ARMS[::-1]
SECONDS = 60.0
LOAD_PART = 0.5              # a recording run had its load with at least this part of the pictures its period gives
SETTLE_S = 2.0               # after the period is switched and before a run is counted
FIRST_FRAME_S = 10
SEARCH_THREAD = "minimap-capture"
SEARCH_MATCHES = 4           # the template matches of one search: one per corner
_pause = time.sleep


class StampedFrame(runtime.SharedFrame):
    """The capture's holder, keeping the stamp of every picture that is stored in it."""

    def __init__(self) -> None:
        self.minimap_stamps: list[int] = []
        self.screen_stamps: list[int] = []
        super().__init__()

    def __setattr__(self, name: str, value: Any) -> None:
        super().__setattr__(name, value)
        if name == "minimap_frame_ns" and value is not None:
            self.minimap_stamps.append(value)
        elif name == "screen" and value is not None:
            self.screen_stamps.append(value.t_ns)


@contextmanager
def _searches() -> Iterator[list[tuple[int, int]]]:
    """Collects (start, end) of every minimap search made while inside, by wrapping `cv2.matchTemplate` for the capture
    thread: `SEARCH_MATCHES` calls of it are one search. To be entered before the capture starts."""
    match, found = cv2.matchTemplate, []
    began, calls = 0, 0

    def timed(*args: Any, **kwargs: Any) -> Any:
        nonlocal began, calls
        if threading.current_thread().name != SEARCH_THREAD:
            return match(*args, **kwargs)
        if calls == 0:
            began = time.perf_counter_ns()
        result = match(*args, **kwargs)
        calls += 1
        if calls == SEARCH_MATCHES:
            found.append((began, time.perf_counter_ns()))
            calls = 0
        return result

    cv2.matchTemplate = timed
    try:
        yield found
    finally:
        cv2.matchTemplate = match


def _ms(ns: int | None) -> str:
    return "-" if ns is None else f"{ns / 1e6:.0f}"


def _run(shared: Any, searches: list[tuple[int, int]], number: int, seconds: float, out: Path) -> list[str]:
    """One run of `ORDER`: prints its figures and returns what of it was not measured."""
    name, period, hud = ORDER[number - 1]
    folder = out / f"run-{number}"
    shared.screen_period_s = period
    recording = None
    if hud:
        recording = HudRecording(shared, folder)
        started = recording.start()
        if not is_successful(started):
            print(started.failure())
            return [f"run {number} ({started.failure()})"]
    try:
        _pause(SETTLE_S)
        start, cpu = time.perf_counter_ns(), time.process_time()
        _pause(seconds)
        end, cpu = time.perf_counter_ns(), time.process_time() - cpu
    finally:
        if recording is not None:
            recording.stop()

    took = (end - start) / 1e9
    minimap = [ns for ns in list(shared.minimap_stamps) if start <= ns <= end]
    found = [(began, done) for began, done in list(searches) if start <= began <= end]
    around = max((b - a for a, b in pairwise(list(shared.screen_stamps))
                  if start <= a and b <= end and any(a < done and b > began for began, done in found)), default=None)
    print(f"run {number}/{len(ORDER)}, {name}: {len(minimap) / took:.1f} minimap pictures/s, "
          f"longest gap {_ms(max((b - a for a, b in pairwise(minimap)), default=None))} ms, "
          f"CPU {cpu:.1f} s ({100 * cpu / took:.0f} % of one core), {len(found)} searches, "
          f"longest {_ms(max((done - began for began, done in found), default=None))} ms, "
          f"longest screen gap while searching {_ms(around)} ms", flush=True)

    wrong = [] if minimap else ["no minimap picture"]
    if shared.capture_down is not None or shared.capture_restarts:   # from then on the matches may not come in fours
        wrong.append("the capture broke")
    if recording is not None:
        saved = saved_pictures(folder)
        print(f"  HUD: {recording.states} pictures read, anchor_ok "
              f"{100 * recording.anchor_ok / max(recording.states, 1):.1f} %, saved {saved}", flush=True)
        if recording.failed is not None:
            wrong.append(recording.failed)
        least = LOAD_PART * seconds / (period or seconds)
        if recording.anchor_ok < least:
            wrong.append(f"the HUD was read in {recording.anchor_ok} pictures, under {least:.0f}")
        if saved is None or saved < least:
            wrong.append(f"{saved} pictures were saved, under {least:.0f}")
    return [f"run {number} ({what})" for what in wrong]


def _seconds(text: str) -> float:
    value = float(text)
    if not (value > 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds above 0")
    return value


def main(argv: Sequence[str] | None = None, state_dir: Path = needs_look.STATE_DIR) -> int:
    parser = argparse.ArgumentParser(prog="python tools/screen_cost.py", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--seconds", type=_seconds, default=SECONDS, help=f"of each run (default {SECONDS:g})")
    try:
        args = parser.parse_args(argv)
    except SystemExit as done:                                # argparse's own exit: 2, or 0 after --help
        return done.code if isinstance(done.code, int) else 2

    shared: Any = StampedFrame()                              # Any: the holder declares no type for the period
    out = state_dir / "screen_cost" / f"{datetime.now(UTC):%Y%m%d-%H%M%S}"
    wrong: list[str] = []
    with _searches() as searches:                             # before the capture starts: the first match is a search's
        runtime.start_capture(shared)
        first = runtime.wait_first_frame(shared, FIRST_FRAME_S)
        if not is_successful(first):
            print(first.failure())
            return 3
        for number in range(1, len(ORDER) + 1):
            wrong += _run(shared, searches, number, args.seconds, out)

    if out.exists():
        size = sum(path.stat().st_size for path in out.rglob("*") if path.is_file())
        print(f"the pictures of the recording runs are in {out} ({size / 2**30:.3f} GB)")
    if wrong:
        print("not measured: " + ", ".join(wrong))
        return 1
    print("every arm was measured")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
