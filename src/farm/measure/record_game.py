"""`python -m src.farm.measure.record_game --minutes M --label L [--out DIR]`: record the game picture with what the HUD
says; `... record_game list`: every recording with its hours and size (B1a spec 2.9).

It needs the game visible on the captured monitor. It builds no link to the board, no key hook and no `StopControl`,
asks Windows nothing and needs no administrator rights. A recording goes into the main checkout's `data/` whichever
checkout runs the tool (`data/farm/pictures/<UTC time>-<label>/pictures/`), because it shows names and because what
lies in a worktree goes with it. It ends after M minutes, at Ctrl+C, when the watch or the writing fails, or after
`NO_PICTURE_S` without a new picture (a capture that gave up, or a monitor on which nothing moves).

Exit codes: 0 pictures saved; 1 none saved, a failure, or no new picture; 2 refused; 3 no minimap."""
from __future__ import annotations

import argparse
import json
import re
import time
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.farm import needs_look
from src.route import runtime
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import PictureRecorder, full_pace_hours
from src.screen.types import SCREEN_PERIOD_S, HudState
from src.screen.watch import HudWatch

MAX_MINUTES = 240
PERIOD_S = 0.2               # seconds between two whole-monitor pictures while `SCREEN_PERIOD_S` is still None (before M4)
FIRST_FRAME_S = 10           # the longest wait for the first minimap frame
NO_PICTURE_S = 10            # a recording without a new picture for this long ends
POLL_S = 0.1
_RECORDING_ENDED = "pictures: the recording ended"   # how `PictureRecorder` says that a write failed: it has no flag
_pause = time.sleep


class HudRecording:
    """A `HudWatch` and a `PictureRecorder` on `shared`'s whole-monitor pictures (the caller switches them on), writing
    into `out`/pictures, with counts of the pictures the watch read and of what was readable in them. The capture cost
    tools load the PC with this too. `failed` holds the line that said so once a part of it has failed."""

    def __init__(self, shared: object, out: Path, *, log: Callable[[str], None] = print,
                 watch: type[HudWatch] = HudWatch) -> None:
        self._shared, self._out, self._print, self._watch_type = shared, Path(out), log, watch
        self._watch: HudWatch | None = None
        self._recorder: PictureRecorder | None = None
        self.states = self.anchor_ok = self.hp = self.mp = self.exp = self.level = self.complete = 0
        self.failed: str | None = None

    def start(self) -> Result[None, str]:
        layout = load_layout(DEFAULT_LAYOUT)
        if not is_successful(layout):
            return Failure(layout.failure())
        self._watch = self._watch_type(self._shared, layout.unwrap(), on_state=self._count, beat=lambda: None,
                                       on_error=self._watch_failed)
        watching = self._watch.start()
        if not is_successful(watching):
            return watching
        self._recorder = PictureRecorder(self._watch, self._out / "pictures", self._log)
        recording = self._recorder.start()
        if not is_successful(recording):
            self._watch.stop()
            return recording
        return Success(None)

    def stop(self) -> None:
        """The watch first, so that the recorder's last picture is the last one there is."""
        if self._watch is not None:
            self._watch.stop()
        if self._recorder is not None:
            self._recorder.stop()

    def _count(self, state: HudState) -> None:
        anchored = state.minimap_seen and state.hud_seen             # `anchor_ok` of the spec
        self.states += 1
        self.anchor_ok += anchored
        self.hp += state.hp is not None
        self.mp += state.mp is not None
        self.exp += state.exp is not None
        self.level += state.level is not None
        self.complete += anchored and None not in (state.hp, state.mp, state.exp)

    def _watch_failed(self, text: str) -> None:
        self.failed = f"the HUD watch failed: {text}"
        self._print(self.failed)

    def _log(self, line: str) -> None:
        if line.startswith(_RECORDING_ENDED):
            self.failed = line
        self._print(line)


def _size(folder: Path) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file())


def _wait(recording: HudRecording, seconds: float) -> str | None:
    """Waits until the time is over or a part of the recording failed; returns why it ended for want of pictures."""
    now = time.monotonic()
    end, seen, changed = now + seconds, recording.states, now
    while recording.failed is None:
        now = time.monotonic()
        if recording.states != seen:
            seen, changed = recording.states, now
        if now - changed >= NO_PICTURE_S:
            return f"no new picture for {NO_PICTURE_S:g} s"
        if now >= end:
            break
        _pause(min(POLL_S, end - now))
    return None


def saved_pictures(out: Path) -> int | None:
    """The pictures the recorder says it saved; None when it could not complete its `session.json`."""
    try:
        return int(json.loads((out / "pictures" / "session.json").read_text(encoding="utf-8"))["pictures"])
    except (OSError, ValueError, KeyError):
        return None


def _report(recording: HudRecording, out: Path) -> int | None:
    def share(count: int) -> str:
        return f"{100 * count / max(recording.states, 1):.1f} %"

    saved = saved_pictures(out)
    print(f"pictures saved: {'unknown (session.json was not completed)' if saved is None else saved}")
    print(f"of the {recording.states} pictures read: anchor_ok {share(recording.anchor_ok)}, HP {share(recording.hp)}, "
          f"MP {share(recording.mp)}, EXP {share(recording.exp)}, level {share(recording.level)}")
    print(f"anchor_ok with HP, MP and EXP: {share(recording.complete)}")
    print(f"full-pace hours: {full_pace_hours(out):.3f}")
    print(f"{_size(out) / 2**30:.3f} GB written")
    if saved == 0:
        print("no picture was saved")
    return saved


def _record(out: Path, minutes: float) -> int:
    shared: Any = runtime.SharedFrame()                       # Any: the holder declares no type for the period
    shared.screen_period_s = SCREEN_PERIOD_S or PERIOD_S      # before the capture starts
    runtime.start_capture(shared)
    first = runtime.wait_first_frame(shared, FIRST_FRAME_S)
    if not is_successful(first):
        print(first.failure())
        return 3
    recording = HudRecording(shared, out)
    started = recording.start()
    if not is_successful(started):
        print(started.failure())
        return 1
    print(f"recording into {out} for {minutes:g} minutes; Ctrl+C ends it and keeps what is saved", flush=True)
    silence = None
    try:
        silence = _wait(recording, minutes * 60)
    except KeyboardInterrupt:
        print("stopped by Ctrl+C")
    finally:
        recording.stop()
    if silence is not None:
        print(silence)
    saved = _report(recording, out)
    return 1 if silence or recording.failed or not saved else 0


def _list(pictures: Path) -> int:
    folders = sorted(p for p in pictures.iterdir() if p.is_dir()) if pictures.is_dir() else []
    if not folders:
        print(f"no recordings in {pictures}")
    code = 0
    for folder in folders:
        try:
            print(f"{folder.name}: {full_pace_hours(folder):.2f} hours, {_size(folder) / 2**30:.3f} GB")
        except (OSError, ValueError, KeyError) as error:
            print(f"{folder.name}: cannot be read: {error}")
            code = 1
    return code


def _may_write(out: Path, data: Path) -> bool:
    """`out` lies inside `data` (`..` and links followed) and is absent or an empty folder."""
    try:
        where, inside = out.resolve(), data.resolve()
        if where == inside or not where.is_relative_to(inside):
            return False
        return not where.exists() or (where.is_dir() and next(where.iterdir(), None) is None)
    except OSError:
        return False


def _minutes(text: str) -> float:
    value = float(text)
    if not 0 < value <= MAX_MINUTES:                          # False for nan too
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of minutes above 0 and at most {MAX_MINUTES}")
    return value


def _label(text: str) -> str:
    if not re.fullmatch(r"[A-Za-z0-9_-]+", text):
        raise argparse.ArgumentTypeError(f"{text!r} may hold only letters, digits, - and _")
    return text


def main(argv: Sequence[str] | None = None, state_dir: Path = needs_look.STATE_DIR) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.record_game", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", nargs="?", choices=["list"], help="list the recordings instead of making one")
    parser.add_argument("--minutes", type=_minutes, help=f"how long to record, at most {MAX_MINUTES}")
    parser.add_argument("--label", type=_label, help="the end of the recording's folder name")
    parser.add_argument("--out", type=Path, help="a new or empty folder inside the main checkout's data/")
    try:
        args = parser.parse_args(argv)
        if args.command is None and (args.minutes is None or args.label is None):
            parser.error("--minutes and --label are needed")
    except SystemExit as done:                                # argparse's own exit: 2, or 0 after --help
        return done.code if isinstance(done.code, int) else 2
    if args.command == "list":
        return _list(state_dir / "pictures")
    data = state_dir.parent
    out = args.out or state_dir / "pictures" / f"{datetime.now(UTC):%Y%m%d-%H%M%S}-{args.label}"
    if not _may_write(out, data):
        print(f"refused: --out must be a new or empty folder inside {data}; {out} is not")
        return 2
    return _record(out, args.minutes)


if __name__ == "__main__":
    raise SystemExit(main())
