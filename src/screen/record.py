"""The recorder of the game pictures (B1a spec 2.8, thread `game-recorder`): `PictureRecorder` saves what `HudWatch`
cuts out of the screen, `load_pictures` reads it back so that `HudWatch.step` reads it like a live picture, and
`python -m src.screen.record export <folder> --last-s 10 --every-s 1 --out <dir>` writes PNG files for an agent to look
at. It takes the watch's newest cut only: it grabs nothing, presses nothing and asks Windows nothing.

A recording is a folder. `seg-000001.hxp` and so on hold the pictures, a new file every 60 s. A record is the bytes
`HXP1`, the length of a JSON header (4 bytes, little endian), the header and the blobs: the whole picture as JPEG, then
as PNG the parts that are read pixel by pixel (the layout's `exact_boxes`, the minimap with 10 px around it, the title
bar), which the reader pastes back over the JPEG. `session.json` says what the recording is, `expects.jsonl` holds the
`HudWatch.expect` calls. Times are pictures' stamps (`perf_counter_ns`); boxes are px of the saved cut.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import struct
import sys
import threading
from collections.abc import Callable, Iterator, Sequence
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO

import cv2
import numpy as np
from returns.result import Failure, Result, Success

from src.screen.layout import DEFAULT_LAYOUT, HudLayout, load_layout
from src.screen.types import SCREEN_PERIOD_S, Box, ScreenFrame
from src.screen.watch import ExpectCall, HudWatch
from src.screen.windows import GameCut

MAGIC = b"HXP1"
FORMAT = 1
JPEG_QUALITY = 70             # 188 to 208 kB per picture; no number reads right from JPEG alone, hence the PNG parts
MINIMAP_MARGIN = 10           # px around the minimap saved exactly, so that the dot finder works on recordings
SEGMENT_NS = 60_000_000_000
SHORT_SEGMENT_NS = 30_000_000_000
SHORT_SEGMENTS_KEPT = 3       # the newest three: at least the newest 60 s
PICTURES_FLOOR_BYTES = 4 * 2**30           # below: the short mode. Above the walk's own limits (src/route/session.py)
PICTURES_START_FREE_BYTES = 6 * 2**30      # to begin with the full pace, and to return to it
FREE_CHECK_PICTURES = 50      # pictures saved between two looks at the free space (10 s)
COVERED_KEPT_NS = 10_000_000_000           # a covered or moved game is saved this long: it may show other windows
FULL_PACE_GAP_NS = 500_000_000             # two pictures further apart add no time to `full_pace_hours`
WAIT_S = 0.5                  # the longest wait for a new state
IDLE_S = 0.05                 # pause when none came: a watch that has ended answers at once
JOIN_S = 5.0                  # the longest `stop` waits for the thread


def _free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _encode(extension: str, picture: np.ndarray, params: list[int]) -> bytes:
    done, data = cv2.imencode(extension, picture, params)
    if not done:
        raise OSError(f"cv2 cannot write a {extension} picture")
    return data.tobytes()


def _exact_parts(cut: GameCut, layout: HudLayout) -> list[Box]:
    """What is saved without loss, in the cut's px."""
    height, width = cut.bgr.shape[:2]
    boxes = [(x1, y1 + cut.game_y, x2, y2 + cut.game_y) for x1, y1, x2, y2 in layout.exact_boxes]
    if cut.minimap_box is not None:
        x1, y1, x2, y2 = cut.minimap_box
        boxes.append((x1 - MINIMAP_MARGIN, y1 - MINIMAP_MARGIN, x2 + MINIMAP_MARGIN, y2 + MINIMAP_MARGIN))
    boxes.append((0, 0, width, cut.game_y))          # the title bar
    inside = [(max(0, int(x1)), max(0, int(y1)), min(width, int(x2)), min(height, int(y2))) for x1, y1, x2, y2 in boxes]
    return [box for box in inside if box[0] < box[2] and box[1] < box[3]]


def _record(cut: GameCut, layout: HudLayout, short: bool) -> bytes:
    height, width = cut.bgr.shape[:2]
    blobs = [([0, 0, width, height], "jpg", _encode(".jpg", cut.bgr, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY]))]
    blobs += [([x1, y1, x2, y2], "png", _encode(".png", cut.bgr[y1:y2, x1:x2], [cv2.IMWRITE_PNG_COMPRESSION, 1]))
              for x1, y1, x2, y2 in _exact_parts(cut, layout)]
    header = json.dumps({
        "t_ns": int(cut.t_ns), "origin": [int(v) for v in cut.origin], "size": [width, height],
        "game_y": int(cut.game_y),
        "minimap_box": None if cut.minimap_box is None else [int(v) for v in cut.minimap_box],
        "anchored": bool(cut.anchored), "short": short,
        "blobs": [{"box": box, "codec": codec, "bytes": len(data)} for box, codec, data in blobs],
    }, separators=(",", ":")).encode()
    return b"".join([MAGIC, struct.pack("<I", len(header)), header, *(data for _, _, data in blobs)])


class PictureWriter:
    """The files of one recording. One thread at a time."""

    def __init__(self, out: Path, log: Callable[[str], None], *, layout_path: Path = DEFAULT_LAYOUT) -> None:
        self.out, self._log, self._layout_path = Path(out), log, Path(layout_path)
        self._layout: HudLayout | None = None
        self._session: dict[str, Any] = {}
        self._file: BinaryIO | None = None
        self._segment = 0                        # the number of the newest segment
        self._segment_ns = 0                     # the stamp of its first picture
        self._short = False
        self._short_segments: list[Path] = []    # of the short mode that is on: the only files that are ever deleted
        self._held_said = False
        self._covered_ns: int | None = None      # the first picture of the stretch without an anchor
        self._pictures = self._left_out = self._expects = 0
        self._closed = False

    def open(self) -> Result[None, str]:
        """Makes the folder and `session.json`. Refused for a folder that already holds a recording."""
        loaded = load_layout(self._layout_path)
        if isinstance(loaded, Failure):
            return Failure(loaded.failure())
        self._layout = loaded.unwrap()
        try:
            self.out.mkdir(parents=True, exist_ok=True)
            if any(next(self.out.glob(name), None) for name in ("*.hxp", "session.json", "expects.jsonl")):
                return Failure(f"{self.out} already holds a recording")
            self._short = _free_bytes(self.out) < PICTURES_START_FREE_BYTES
            self._session = {
                "format": FORMAT, "layout": str(self._layout_path),
                "layout_sha256": hashlib.sha256(self._layout_path.read_bytes()).hexdigest(),
                "started": _now(), "screen_period_s": SCREEN_PERIOD_S,
                "short_mode": [[None, None]] if self._short else [],       # [from, to] stamps; None = the start, the end
            }
            self._save_session()
        except OSError as error:
            return Failure(f"no pictures can be saved in {self.out}: {error}")
        if self._short:
            self._log(f"pictures: less than {PICTURES_START_FREE_BYTES / 2**30:g} GB free, "
                      "so only the newest 60 s are kept")
        return Success(None)

    def add(self, cut: GameCut) -> None:
        """Saves one picture, unless the game has been covered for too long. In the order of time. Raises OSError."""
        assert self._layout is not None, "open() first"
        if cut.anchored:
            self._covered_ns = None
        else:
            if self._covered_ns is None:
                self._covered_ns = cut.t_ns
            if cut.t_ns - self._covered_ns > COVERED_KEPT_NS:
                self._left_out += 1
                return
        if self._pictures and self._pictures % FREE_CHECK_PICTURES == 0:
            self._choose_pace(cut.t_ns)
        data = _record(cut, self._layout, self._short)
        if self._file is None or cut.t_ns - self._segment_ns >= (SHORT_SEGMENT_NS if self._short else SEGMENT_NS):
            self._new_segment(cut.t_ns)
        assert self._file is not None
        self._file.write(data)
        self._file.flush()
        self._pictures += 1

    def add_expect(self, call: ExpectCall) -> None:
        """One line of `expects.jsonl`, on disk at once; no mode drops it. Raises OSError."""
        line = json.dumps({"t_ns": int(call.t_ns), "kind": call.kind, "box": [int(v) for v in call.box],
                           "until_ns": int(call.until_ns)})
        with open(self.out / "expects.jsonl", "a", encoding="utf-8") as file:
            file.write(line + "\n")
        self._expects += 1

    def close(self, error: str | None = None) -> None:
        """Completes `session.json`; a second call does nothing. Raises OSError."""
        if self._closed:
            return
        self._closed = True
        try:
            self._close_file()
        finally:
            self._session |= {"ended": _now(), "pictures": self._pictures, "left_out_covered": self._left_out,
                              "expects": self._expects}
            if error is not None:
                self._session["error"] = error
            self._save_session()

    def _choose_pace(self, t_ns: int) -> None:
        free = _free_bytes(self.out)
        if not self._short and free < PICTURES_FLOOR_BYTES:
            self._short = True
            self._session["short_mode"].append([int(t_ns), None])
            self._log(f"pictures: less than {PICTURES_FLOOR_BYTES / 2**30:g} GB free, "
                      "so from now on only the newest 60 s are kept")
        elif self._short and free >= PICTURES_START_FREE_BYTES:
            self._short = False
            self._session["short_mode"][-1][1] = int(t_ns)
        else:
            return
        self._close_file()               # the next picture begins a segment of the new pace
        self._short_segments = []        # what the short mode that ended has left stays

    def _new_segment(self, t_ns: int) -> None:
        self._close_file()
        self._segment += 1
        path = self.out / f"seg-{self._segment:06d}.hxp"
        self._file = open(path, "xb")            # never over a file that is there
        self._segment_ns = t_ns
        if not self._short:
            return
        self._short_segments.append(path)
        for old in self._short_segments[:-SHORT_SEGMENTS_KEPT]:
            try:
                old.unlink(missing_ok=True)
            except OSError:
                continue                 # a reader holds it: tried again at the next segment, and the others go
            self._short_segments.remove(old)
        if len(self._short_segments) > 2 * SHORT_SEGMENTS_KEPT and not self._held_said:
            self._held_said = True
            self._log(f"pictures: old segments in {self.out} cannot be deleted (another program holds them?), "
                      "so the drive goes on filling up")

    def _close_file(self) -> None:
        file, self._file = self._file, None
        if file is not None:
            file.close()

    def _save_session(self) -> None:
        part = self.out / "session.json.part"
        part.write_text(json.dumps(self._session, indent=1) + "\n", encoding="utf-8")
        os.replace(part, self.out / "session.json")          # never half a file


class PictureRecorder:
    """The thread `game-recorder`: saves the watch's newest picture and its `expect` calls into `out`. There is no
    queue, so a slow disk loses pictures and never holds up hud-watch. An error is one log line and the end of the
    recording; nothing is raised into the run."""

    def __init__(self, hud: HudWatch, out: Path, log: Callable[[str], None], *,
                 layout_path: Path = DEFAULT_LAYOUT) -> None:
        self._hud, self._log = hud, log
        self._writer = PictureWriter(out, log, layout_path=layout_path)
        self._stopping = threading.Event()
        self._thread: threading.Thread | None = None
        self._seen_ns = -1                       # the newest state that was waited for
        self._saved_ns: int | None = None        # the stamp of the newest cut that was saved

    def start(self) -> Result[None, str]:
        if self._thread is not None or self._stopping.is_set():
            return Failure("the picture recorder can be started only once")
        opened = self._writer.open()
        if isinstance(opened, Failure):
            return opened
        self._thread = threading.Thread(target=self._run, name="game-recorder", daemon=True)
        self._thread.start()
        return Success(None)

    def stop(self) -> None:
        """Saves what is there, completes `session.json` and ends the thread; waits for it at most 5 s. Twice is fine."""
        self._stopping.set()
        if self._thread is not None and self._thread is not threading.current_thread():
            self._thread.join(JOIN_S)

    def _run(self) -> None:
        try:
            while not self._stopping.is_set():
                state = self._hud.wait_newer(self._seen_ns, WAIT_S)
                if state is None:
                    self._stopping.wait(IDLE_S)
                else:
                    self._seen_ns = state.t_ns
                self._save()
            self._save()                         # what came with the stop
            self._writer.close()
        except Exception as error:
            text = f"{type(error).__name__}: {error}"
            try:
                self._writer.close(text)
            except OSError:
                pass                             # one line, not two
            self._log(f"pictures: the recording ended: {text}")

    def _save(self) -> None:
        cut = self._hud.cut()
        if cut is not None and cut.t_ns != self._saved_ns:
            self._writer.add(cut)
            self._saved_ns = cut.t_ns
        for call in self._hud.take_expects():
            self._writer.add_expect(call)


# --- reading back ------------------------------------------------------------------------------------------------------

def _recording(folder: Path) -> Path:
    """`folder` itself, or its `pictures/` when it is a run folder."""
    folder = Path(folder)
    if (folder / "pictures").is_dir():
        return folder / "pictures"
    if not folder.is_dir():
        raise FileNotFoundError(f"no recording: {folder} is not a folder")
    return folder


def _header(file: BinaryIO, size: int) -> tuple[dict[str, Any], list[int]]:
    """The header of the record that begins here and the lengths of its blobs; ValueError and the like when the record
    is not whole."""
    start = file.read(8)
    if len(start) < 8 or start[:4] != MAGIC:
        raise ValueError("no record begins here")
    (length,) = struct.unpack("<I", start[4:])
    text = file.read(length)
    if len(text) < length:
        raise ValueError("the header is cut off")
    header = json.loads(text)
    lengths = [int(blob["bytes"]) for blob in header["blobs"]]
    if file.tell() + sum(lengths) > size:
        raise ValueError("the blobs are cut off")
    return header, lengths


def _blobs(file: BinaryIO, at: int, lengths: list[int]) -> list[bytes]:
    file.seek(at)
    return [file.read(length) for length in lengths]


def _records(folder: Path) -> Iterator[tuple[dict[str, Any], Callable[[], list[bytes]]]]:
    """Each record's header, in the order of time, and a function that reads its blobs, to be called before the next
    record is asked for. A file ends at a record that is not whole (a crash in the last write); that is said once."""
    said = False
    for path in sorted(_recording(folder).glob("seg-*.hxp")):
        try:
            file = open(path, "rb")
        except FileNotFoundError:
            continue                 # a recording that still runs in the short mode has deleted it
        with file:
            size = os.fstat(file.fileno()).st_size
            while file.tell() < size:
                try:
                    header, lengths = _header(file, size)
                except (ValueError, KeyError, TypeError):
                    if not said:
                        print(f"{path}: a record is cut off; the rest of the file is left out", file=sys.stderr)
                        said = True
                    break
                at = file.tell()
                yield header, partial(_blobs, file, at, lengths)
                file.seek(at + sum(lengths))


def _frame(header: dict[str, Any], blobs: list[bytes]) -> ScreenFrame:
    """The JPEG with the exact parts pasted over it; ValueError when a blob is no picture."""
    pictures: list[np.ndarray] = []
    for blob in blobs:
        picture = cv2.imdecode(np.frombuffer(blob, np.uint8), cv2.IMREAD_COLOR)
        if picture is None:
            raise ValueError("a blob is no picture")
        pictures.append(picture)
    bgr = pictures[0]
    for entry, part in zip(header["blobs"][1:], pictures[1:]):
        x1, y1, x2, y2 = entry["box"]
        bgr[y1:y2, x1:x2] = part
    box = header["minimap_box"]
    return ScreenFrame(bgr, header["t_ns"], None if box is None else tuple(box))


def _frames(folder: Path, wanted: Callable[[int], bool]) -> Iterator[ScreenFrame]:
    """The pictures whose stamp `wanted` takes; only they are read from the disk and decoded."""
    said = False
    for header, blobs in _records(folder):
        if not wanted(header["t_ns"]):
            continue
        try:
            frame = _frame(header, blobs())
        except ValueError:
            if not said:
                print(f"{folder}: a picture cannot be decoded and is left out", file=sys.stderr)
                said = True
            continue
        yield frame


def load_pictures(folder: Path) -> Iterator[ScreenFrame]:
    """The pictures of a recording (or of a run folder) in the order of time. `bgr` is the saved cut and `minimap_box`
    is in its px, so `HudWatch.step` reads it like a live one. Raises FileNotFoundError when there is no folder."""
    yield from _frames(folder, lambda _: True)


def load_expects(folder: Path) -> list[ExpectCall]:
    """The `HudWatch.expect` calls of a recording by their times, boxes in the cut's px; empty when there is no file.
    Replay: before `step` of a picture with stamp t, give `hud.expect` each call with `t_ns` < t not yet given."""
    path = _recording(folder) / "expects.jsonl"
    if not path.is_file():
        return []
    calls = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            calls.append(ExpectCall(entry["t_ns"], entry["kind"], tuple(entry["box"]), entry["until_ns"]))
        except (ValueError, KeyError, TypeError):
            print(f"{path}: a line is cut off and left out", file=sys.stderr)
    return sorted(calls, key=lambda call: call.t_ns)


def full_pace_hours(folder: Path) -> float:
    """The hours recorded at the full pace with the game visible: the time between neighbouring pictures that are at
    most 0.5 s apart and both anchored. So a rune burst, a cover and the short mode do not count."""
    total, before = 0, None
    for header, _ in _records(folder):
        full = header["anchored"] and not header["short"]
        if full and before is not None and 0 <= header["t_ns"] - before <= FULL_PACE_GAP_NS:
            total += header["t_ns"] - before
        before = header["t_ns"] if full else None
    return total / 3600e9


# --- python -m src.screen.record ---------------------------------------------------------------------------------------

def _export(folder: Path, last_s: float, every_s: float, out: Path) -> int:
    """PNG files of the last `last_s` seconds, one picture each `every_s`."""
    try:
        stamps = [header["t_ns"] for header, _ in _records(folder)]
    except FileNotFoundError:
        stamps = []
    if not stamps:
        print(f"no pictures in {folder}")
        return 1
    if out.is_dir() and any(out.iterdir()):
        print(f"{out} is not empty: old pictures in it could be taken for these; name a new folder")
        return 1
    end = stamps[-1]
    due, step = end - round(last_s * 1e9), max(1, round(every_s * 1e9))

    def wanted(t_ns: int) -> bool:
        nonlocal due
        if not due <= t_ns <= end:           # later ones: the recording still runs
            return False
        due += ((t_ns - due) // step + 1) * step
        return True

    out.mkdir(parents=True, exist_ok=True)
    count = 0
    for picture in _frames(folder, wanted):
        name = f"{count:05d}-{(end - picture.t_ns) / 1e9:.1f}s-before-end.png"
        (out / name).write_bytes(_encode(".png", picture.bgr, []))
        count += 1
    print(f"{count} pictures written to {out}")
    return 0


def _seconds(text: str) -> float:
    value = float(text)
    if not (value > 0 and math.isfinite(value)):
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds above 0")
    return value


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.screen.record", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    export = commands.add_parser("export", help="write PNG files of the end of a recording, to look at")
    export.add_argument("folder", type=Path, help="a recording, or a run folder with pictures/ in it")
    export.add_argument("--last-s", type=_seconds, default=10.0)
    export.add_argument("--every-s", type=_seconds, default=1.0)
    export.add_argument("--out", type=Path, required=True,
                        help="a new folder that git ignores (in data/ or scripts/): the pictures show the names of the "
                             "character and of other players")
    args = parser.parse_args(argv)
    return _export(args.folder, args.last_s, args.every_s, args.out)


if __name__ == "__main__":
    raise SystemExit(main())
