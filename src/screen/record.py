"""The recorder of the game pictures (B1a spec 2.8, thread `game-recorder`): `PictureRecorder` saves what `HudWatch`
cuts out of the screen, `load_pictures` reads it back so that `HudWatch.step` reads it like a live picture, and
`python -m src.screen.record export <folder> --last-s 10 --every-s 1 --out <dir>` writes PNG files for an agent to look
at. `python -m src.screen.record keep <folder> [--windows <list>]` makes a finished recording small: it deletes pictures
(`_keep`). The recorder takes the watch's newest cut only: it grabs nothing, presses nothing and asks Windows nothing.

A recording is a folder. `seg-000001.hxp` and so on hold the pictures, a new file every 60 s. A record is the bytes
`HXP1`, the length of a JSON header (4 bytes, little endian), the header and the blobs: the whole picture as JPEG, then
as PNG the parts that are read pixel by pixel (the layout's `exact_boxes`, the minimap with 10 px around it, the title
bar), which the reader pastes back over the JPEG. `session.json` says what the recording is, `expects.jsonl` holds the
`HudWatch.expect` calls. Times are pictures' stamps (`perf_counter_ns`); boxes are px of the saved cut. In a thinned
recording `session.json` has the entry `thinned`, and the pictures are in `kept-000001.hxp`, the same records as before.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import msvcrt
import os
import shutil
import struct
import sys
import threading
from collections.abc import Callable, Iterable, Iterator, Sequence
from contextlib import contextmanager, suppress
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

# `keep`, spec b1b 2.10
KEPT_FILE = "kept-000001.hxp"
THIN_ROW_NS = 10_000_000_000               # one picture for each 10 s stays everywhere: 0.1 GB per hour [first value]
END_CLIP_S = 60
CLIP_S = {"alarm": (10, 5), "overlay": (3, 2), "rune": (5, 0), "unread": (2, 8)}     # seconds before and after
UNREAD_NS = 1_000_000_000                  # a number that nobody could read for this long is worth a clip
UNREAD_CLIPS_PER_HOUR = 40
SPARE_BYTES = 2**30                        # stay free on the drive while the kept pictures lie beside the old ones


def _free_bytes(folder: Path) -> int:
    return shutil.disk_usage(folder).free


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _encode(extension: str, picture: np.ndarray, params: list[int]) -> bytes:
    done, data = cv2.imencode(extension, picture, params)
    if not done:
        raise OSError(f"cv2 cannot write a {extension} picture")
    return data.tobytes()


def _packed(header: dict[str, Any], blobs: Sequence[bytes]) -> bytes:
    """One record of a file."""
    text = json.dumps(header, separators=(",", ":")).encode()
    return b"".join([MAGIC, struct.pack("<I", len(text)), text, *blobs])


def _write_session(folder: Path, session: dict[str, Any]) -> None:
    part = folder / "session.json.part"
    with open(part, "w", encoding="utf-8") as file:
        file.write(json.dumps(session, indent=1) + "\n")
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, folder / "session.json")                # never half a file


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
    return _packed({
        "t_ns": int(cut.t_ns), "origin": [int(v) for v in cut.origin], "size": [width, height],
        "game_y": int(cut.game_y),
        "minimap_box": None if cut.minimap_box is None else [int(v) for v in cut.minimap_box],
        "anchored": bool(cut.anchored), "short": short,
        "blobs": [{"box": box, "codec": codec, "bytes": len(data)} for box, codec, data in blobs],
    }, [data for _, _, data in blobs])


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
        self._short_segments: list[Path] = []    # of the short mode that is on: the only files it ever deletes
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
        _write_session(self.out, self._session)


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


def _thinned(recording: Path) -> dict[str, Any] | None:
    """What `keep` wrote about the recording; None while the kept file does not count or is not there."""
    if not (recording / KEPT_FILE).is_file():
        return None
    return json.loads((recording / "session.json").read_text(encoding="utf-8")).get("thinned")


def _picture_files(recording: Path) -> list[Path]:
    """The kept file counts from the moment `session.json` says so: until then it may be half written, and from then on
    some of the others may be deleted."""
    return [recording / KEPT_FILE] if _thinned(recording) else sorted(recording.glob("seg-*.hxp"))


def _records(folder: Path) -> Iterator[tuple[dict[str, Any], Callable[[], list[bytes]]]]:
    """Each record's header, in the order of time, and a function that reads its blobs, to be called before the next
    record is asked for."""
    yield from _records_in(_picture_files(_recording(folder)))


def _records_in(files: Iterable[Path]) -> Iterator[tuple[dict[str, Any], Callable[[], list[bytes]]]]:
    """A file ends at a record that is not whole (a crash in the last write); that is said once."""
    said = False
    for path in files:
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
    most 0.5 s apart and both anchored. So a rune burst, a cover and the short mode do not count. Of a thinned recording:
    the hours it had when it was whole."""
    thinned = _thinned(_recording(folder))
    if thinned is not None:
        return float(thinned["full_pace_hours"])
    total, before = 0, None
    for header, _ in _records(folder):
        full = header["anchored"] and not header["short"]
        if full and before is not None and 0 <= header["t_ns"] - before <= FULL_PACE_GAP_NS:
            total += header["t_ns"] - before
        before = header["t_ns"] if full else None
    return total / 3600e9


# --- making a finished recording small ---------------------------------------------------------------------------------

KILLED = ("If its program was killed, keep never makes it small and the folder stays whole: write the pictures you want with "
          "python -m src.screen.record export, then move the folder to another drive or delete it yourself")


class _Refused(Exception):
    """Exit 2, with this text; nothing was changed."""


def _keep(folder: Path, windows: Path | None) -> int:
    """Keeps the pictures of the clips and one for each 10 s, and deletes the others; every other file stays as it is.

    The clips are the last 60 s, a farm run's rune visits, and either those of the list `windows` (`{"sha256", "hours",
    "windows": [{"from_ns", "to_ns", "why"}]}`, written by `src.farm.measure.false_alarms`) or, without a list, what the
    farm run's own records name (`_run_clips`).

    The order is the safety of it: copy, flush to the disk, read back and compare, say so in `session.json`, and only then
    delete. A crash before that sentence leaves the recording as it was, one after it leaves it thinned with some old
    files too many; the same command again finishes it."""
    recording = _under_data(folder)
    run = recording.parent if (recording.parent / "farm.jsonl").is_file() else None
    _ended_session(recording, run)               # refuses before the lock puts a file into a run that is still written
    with _alone(recording):
        session = _ended_session(recording, run)         # again: another keep may have thinned it since
        seen = [(header["t_ns"], sum(blob["bytes"] for blob in header["blobs"])) for header, _ in _records(recording)]
        if not seen:
            raise _Refused(f"{recording} holds no picture")
        stamps = [t_ns for t_ns, _ in seen]
        thinned = _thin_entry(recording, run, windows, stamps[0], stamps[-1])
        before = session.get("thinned")
        if before is None:
            kept = _stays(stamps, thinned["clips"])
            needed = sum(size for t_ns, size in seen if t_ns in kept) + SPARE_BYTES
            if _free_bytes(recording) < needed:
                raise _Refused(f"the drive of {recording} is too full to copy the pictures that stay: it needs "
                               f"{math.ceil(needed / 2**30 * 10) / 10} GB free")
            try:
                _copy(recording, kept)
                _write_session(recording, session | {"thinned": thinned | {
                    "time": _now(), "pictures": len(kept), "full_pace_hours": full_pace_hours(recording)}})
            except OSError:
                with suppress(OSError):
                    (recording / KEPT_FILE).unlink()
                raise
            print(f"{recording}: {len(kept)} of {len(stamps)} pictures stay, "
                  f"{(recording / KEPT_FILE).stat().st_size / 2**20:.0f} of "
                  f"{sum(path.stat().st_size for path in recording.glob('seg-*.hxp')) / 2**20:.0f} MB")
        elif _thinned(recording) is None or before.get("pictures") != len(stamps):       # never the last copy of a picture
            raise _Refused(f"{recording / KEPT_FILE} does not hold the {before.get('pictures')} pictures it should (deleted "
                           "or damaged?), so nothing more is deleted here; look at what is left with "
                           "python -m src.screen.record export")
        elif any(before.get(name) != value for name, value in thinned.items()):
            raise _Refused(f"{recording} was thinned already, with other clips, and what it deleted then is gone; if old "
                           "seg- files are still there, run keep as it was run then, with the same list or with none")
        else:
            print(f"{recording} was thinned already: {len(stamps)} pictures")
        held = []
        for path in sorted(recording.glob("seg-*.hxp")):
            try:
                path.unlink()
            except OSError:
                held.append(path.name)
        if held:
            print(f"these old files could not be deleted (another program holds them?), so run this again: "
                  f"{', '.join(held)}", file=sys.stderr)
        return 1 if held else 0


def _under_data(folder: Path) -> Path:
    """The recording of `folder`, when it lies in the `data/` of a checkout; links are followed first."""
    try:
        recording = _recording(folder).resolve()
    except FileNotFoundError as error:
        raise _Refused(str(error)) from None
    if not any(parent.name == "data" and (parent.parent / ".git").exists() for parent in recording.parents):
        raise _Refused(f"{recording} is not in the data folder of a Helix checkout")
    return recording


@contextmanager
def _alone(recording: Path) -> Iterator[None]:
    """One `keep` at a time on a recording: a second one that began before the first had finished could write a poorer
    copy over the good one. Windows frees the lock when its holder dies."""
    path = recording / "keep.lock"
    try:
        with open(path, "ab") as file:
            try:
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise _Refused(f"another keep command works on {recording}") from None
            try:
                yield
            finally:
                msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        with suppress(OSError):              # another one has it open
            path.unlink()


def _ended_session(recording: Path, run: Path | None) -> dict[str, Any]:
    """`session.json` of a recording that has ended, whose run has ended too and needs no look any more."""
    try:
        session = json.loads((recording / "session.json").read_text(encoding="utf-8"))
        known = session["format"] == FORMAT
    except (OSError, ValueError, KeyError, TypeError):
        known, session = False, {}
    if not known:
        raise _Refused(f"{recording} is not a recording of the game's pictures")
    if "ended" not in session:
        raise _Refused(f"{recording} is still being written: session.json names no end. {KILLED}")
    if run is None:
        return session
    if not (run / "stop.json").is_file():       # a recording that broke off ends before its run
        raise _Refused(f"the run {run} has not ended: it has no stop.json. {KILLED}")
    for parent in run.parents:                  # a worktree's run has its note in the main checkout, which lies around it
        note = parent / "data" / "farm" / "needs_look.json"
        if not note.exists():
            continue
        try:
            named = Path(json.loads(note.read_text(encoding="utf-8"))["run_folder"]).resolve()
        except (OSError, ValueError, KeyError, TypeError):
            named = run
        if named == run:
            raise _Refused(f"somebody still has to look at the end of this run ({note}): "
                           "python -m src.farm.needs_look show")
    return session


def _thin_entry(recording: Path, run: Path | None, windows: Path | None, first_ns: int, last_ns: int) -> dict[str, Any]:
    """What `session.json` will say about the input. `sha256` (the readers that judged the recording) and `hours` (what
    counts for them) are the list's; a recording that nobody judged has none."""
    entry: dict[str, Any] = {"sha256": None, "hours": 0.0}
    if windows is not None:
        try:
            listed = json.loads(windows.read_text(encoding="utf-8"))
            entry = {"sha256": str(listed["sha256"]), "hours": float(listed["hours"])}
            clips = [(int(clip["from_ns"]), int(clip["to_ns"]), str(clip["why"])) for clip in listed["windows"]]
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise _Refused(f"{windows} is no list of windows with sha256 and hours: {type(error).__name__}: "
                           f"{error}") from None
        if (windows.name not in (f"keep-{recording.name}.json", f"keep-{recording.parent.name}.json")
                or any(to_ns < first_ns or from_ns > last_ns for from_ns, to_ns, _ in clips)):
            raise _Refused(f"{windows} is the list of another recording: its name says so, or a window outside this one's "
                           "time")
        if run is not None:
            clips += _visits(run)            # the list has a rune only from the moment its panel was seen
    elif run is not None:
        clips = _run_clips(run, recording, (last_ns - first_ns) / 3600e9)
    else:
        raise _Refused(f"no farm run belongs to {recording}, so its clips must come from a list: --windows")
    clips.append((last_ns - END_CLIP_S * 10**9, last_ns, "stop"))
    return entry | {"clips": [{"from_ns": a, "to_ns": b, "why": why} for a, b, why in sorted(clips)]}


def _run_clips(run: Path, recording: Path, hours: float) -> list[tuple[int, int, str]]:
    """From the run's own records: every cause that ended it (`safety`), every time without a key because of a window or
    something else that hid the game (`hold`), every rune visit whatever came of it (`runevisit`) and every rune panel, and
    at most 40 numbers per hour that could not be read."""
    path = run / "farm.jsonl"
    try:
        head, *lines = [json.loads(line) for line in path.read_bytes().splitlines()]
        if (head["kind"], head["version"]) != ("head", 1):
            raise ValueError("its first line is not that of version 1")
        spans = [("alarm", line["t_ns"], line["t_ns"]) for line in lines if line["kind"] == "safety"]
        spans += [("overlay", line["t_ns"], line["end_ns"]) for line in lines if line["kind"] == "hold"]
        spans += [("rune", line["t_ns"], line["end_ns"]) for line in lines if line["kind"] == "runevisit"]
        unread = _unread([line for line in lines if line["kind"] == "hud"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise _Refused(f"{path} cannot be read, so nobody knows which windows the run met (a list can say it: "
                       f"--windows): {type(error).__name__}: {error}") from None
    most = max(1, math.ceil(UNREAD_CLIPS_PER_HOUR * hours))
    step = max(1.0, len(unread) / most)
    spans += [("unread", t_ns, t_ns) for t_ns in (unread[int(i * step)] for i in range(min(most, len(unread))))]
    spans += [("rune", call.t_ns, call.until_ns) for call in load_expects(recording)]
    return [_clip(*span) for span in spans]


def _visits(run: Path) -> list[tuple[int, int, str]]:
    """The rune visits of a farm run whose windows come from a list. A line that cannot be read names none: the list is
    the way out for a run whose `farm.jsonl` is damaged."""
    clips = []
    for line in (run / "farm.jsonl").read_bytes().splitlines():
        with suppress(ValueError, KeyError, TypeError):
            entry = json.loads(line)
            if entry["kind"] == "runevisit":
                clips.append(_clip("rune", entry["t_ns"], entry["end_ns"]))
    return clips


def _clip(why: str, from_ns: int, to_ns: int) -> tuple[int, int, str]:
    before_s, after_s = CLIP_S[why]
    return from_ns - before_s * 10**9, to_ns + after_s * 10**9, why


def _unread(huds: list[dict[str, Any]]) -> list[int]:
    """When a number of the HUD began to be unreadable for a second or more. The run writes a line at every change between
    readable and not, and at least one a second."""
    huds.sort(key=lambda line: line["t_ns"])
    began = set()
    for name in ("hp", "exp", "exp_points", "level"):
        since = None
        for line in huds:
            if line[name] is not None:
                since = None
            elif since is None:
                since = line["t_ns"]
            elif line["t_ns"] - since >= UNREAD_NS:
                began.add(since)
    return sorted(began)


def _stays(stamps: Sequence[int], clips: Sequence[dict[str, Any]]) -> set[int]:
    """The stamps in a clip and the first of each 10 s, so the recording's first picture always."""
    row: dict[int, int] = {}
    for t_ns in stamps:
        row.setdefault((t_ns - stamps[0]) // THIN_ROW_NS, t_ns)
    return {t_ns for t_ns in stamps if any(clip["from_ns"] <= t_ns <= clip["to_ns"] for clip in clips)} | {*row.values()}


def _copy(recording: Path, kept: set[int]) -> None:
    """The records of these stamps, unchanged, into the kept file, on the disk and read back. Raises OSError when what is
    read there is not what was asked for."""
    path, written, read, there = recording / KEPT_FILE, hashlib.sha256(), hashlib.sha256(), set()
    with open(path, "wb") as file:               # over what a crash may have left
        for header, blobs in _records(recording):
            if header["t_ns"] in kept:
                data = _packed(header, blobs())
                file.write(data)
                written.update(data)
        file.flush()
        os.fsync(file.fileno())
    for header, blobs in _records_in([path]):
        read.update(_packed(header, blobs()))
        there.add(header["t_ns"])
    if there != kept or read.digest() != written.digest():
        raise OSError(f"{path} does not hold what was written to it")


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
    keep = commands.add_parser("keep", help="make a finished recording small: most of its pictures are deleted",
                               description="Keeps the pictures of the last 60 s, one for each 10 s and the clips, and "
                               "deletes the others for good. The clips are every rune visit of a farm run and the windows of "
                               "the list. Without a list they are what the farm run's own records name: what ended it, every "
                               "time it pressed nothing because of a window, every rune visit, numbers it could not read. An "
                               "unknown window of less than 1 s that came and went while the run was not looking is in no "
                               "record, so its pictures go; and a run thinned without a list never counts for the false-alarm "
                               "budget. So judge it first (src.farm.measure.false_alarms writes the list). Exit 0 done, 1 not "
                               "finished (nothing is lost, run it again), 2 refused, nothing changed.")
    keep.add_argument("folder", type=Path, help="a run folder of a farm run, or a recording in data/")
    keep.add_argument("--windows", type=Path, help="the list of its windows that false_alarms wrote (keep-<folder>.json); "
                      "without it the farm run's own records name them")
    args = parser.parse_args(argv)
    if args.command == "export":
        return _export(args.folder, args.last_s, args.every_s, args.out)
    try:
        return _keep(args.folder, args.windows)
    except _Refused as why:
        print(f"nothing was changed: {why}", file=sys.stderr)
        return 2
    except OSError as error:
        print(f"not finished, but no picture is lost; run this again: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
