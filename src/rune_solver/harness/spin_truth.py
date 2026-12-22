"""Spinning clips from the spinning-rune videos (plan task C9; the clips are contract R6b, read by `spin_cases`).

    python -m src.rune_solver.harness.spin_truth init --videos data/runes/spin_videos
    python -m src.rune_solver.harness.spin_truth ingest --videos data/runes/spin_videos --data data/runes
        --out data/runes/spin_truth [--add]
    python -m src.rune_solver.harness.spin_truth check-answers --answers data/runes/spin_videos/answers.csv
        --truth data/runes/spin_truth

Paths are relative to the repo root, or absolute. Exit 0 when done; 2 when the tool could not run or a file has bad
lines (stderr names each with its line number and how to fix it), never a traceback.

- `init` writes `clips.csv` (the header, short `#` lines that explain it and two `#` example rows) and `TELLS.md` (empty headings) into --videos when they
  are absent, each starting with NO_DIRECTION_LINE, and prints the answers.csv header with an example row. It never
  overwrites a file.
- `ingest` reads `<videos>/clips.csv` only, never answers.csv. The whole file is checked first (`read_clips_csv`; two
  rows of one video under 9 s apart are refused, because their scans would overlap and count one rune twice).
  Then each row not yet in --out is scanned (`_scan`) and written as `<out>/clips/<clip_id>/` (the layout
  `spin_cases.load_spin_cases` reads) plus a contact sheet `<out>/sheets/<clip_id>.png`, and a report is printed: per
  clip its size, rate, spinning arrows, window, span and checks (reported, never fixed). Without --add an existing
  --out is refused; with --add the new rows are a new batch and no finished clip (one with clip.json) is rewritten; a
  clip folder an earlier run left without clip.json is deleted and written again only when it holds nothing but the
  tool's own files. --out must lie inside --data, and its clips and sheets folders must not be folder links that lead
  outside it, so the clips stay in the gitignored data folder.
- `check-answers` checks Hong's answers.csv with `spin_cases.load_answers` (its only parser) and prints counts; a row
  with no clip is a bad line here. It prints no direction.

The detectors are a (Stage A, Stage B) pair with `detector.PanelDetector.find` and `detector.ArrowDetector.boxes`;
`run(argv, detectors=...)` takes fakes (the tests); without them `ingest` loads the real models, and only when it has
a row to scan.

Video reading (plan hard rule 11; throwaway run on opencv-python 4.13.0, FFMPEG backend, a 20 fps MJPG .avi and
data/runes/spin_videos/spinninng.mp4, C205-U4P2 notes): `CAP_PROP_POS_MSEC` read after `read()` is the time of the
frame just read (0.0, 50.0, 100.0 for frames 0-2), and after `set(CAP_PROP_POS_MSEC, 1000)` the next `read()` gives
the frame at 1000.0 ms (frame 20). Times are kept as integer nanoseconds from the video's start.
"""

import argparse
import csv
import hashlib
import json
import shutil
import sys
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from itertools import chain
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import PANEL_ARROWS, Arrow, ArrowBox
from src.rune_solver.burst import series_for, to_frame_xyxy
from src.rune_solver.spin_cases import (CLIP_FILE, CLIPS_DIR, FRAMES_FILE, arrow_dir, frame_png, load_answers,
                                        no_clip_message, parse_time)

CLIPS_CSV = "clips.csv"
TELLS_MD = "TELLS.md"
SHEETS_DIR = "sheets"
CLIP_COLUMNS: tuple[str, ...] = ("video", "time", "solved", "map", "notes")
SOLVED: dict[str, bool | None] = {"y": True, "n": False, "-": None}
NO_DIRECTION_LINE = "# No direction anywhere in this file: directions go only in answers.csv."
SCAN_BEFORE_S = 3  # the panel is looked for from this long before the clips.csv time ...
SCAN_AFTER_S = 6  # ... until this long after it
READS_PER_S = 5  # Stage A + B reads per second while scanning for the panel (every picture is read once ready is found)
STILL_AFTER_S = 1.0  # the panel at ready and at ready + this must overlap by at least STILL_IOU
STILL_IOU = 0.9
WINDOW_DELAY_S = 0.3  # the runtime's order: read the panel first, then a 1.2 s burst (RuneParams.burst_s) ...
WINDOW_S = 1.2  # ... so the window is [ready + 0.3 s, ready + 1.5 s); cut shorter than WINDOW_S: window_cut
# 1.2 s (H133): the slowest turn measured on the clips (0.89 s) + one jerk (0.13 s) + spare, so a burst started at any
# moment shows every spinning arrow's full turn and its jerk (Hong: "the bar can be adjust as needed")
GONE_S = 0.2  # a spinning arrow's box missing from every picture for this long has gone (answered, H43); a shorter
# miss ends nothing (Stage A loses the panel, Stage B reads a spinning arrow as static: 0.1 s at most on spinninng.mp4)
SPAN_MAX_S = 10.0  # an arrow still there stops this long after ready, or at the video's end
MIN_FPS = 30
GAME_WH = (1366, 768)  # the game pictures we hold
SHEET_WINDOW_CROPS = 8
SHEET_LAST_SPAN = 3
SHEET_TILE = 64  # px per crop on a contact sheet
_NS = 1_000_000_000

CLIPS_TEMPLATE = "\n".join((
    NO_DIRECTION_LINE,
    ",".join(CLIP_COLUMNS),
    "# A line that starts with # is ignored, so these explaining lines and the two example rows change nothing.",
    "# Under the header above, write one row for each rune, with five parts separated by commas:",
    "#   video = the file name of the video, exactly as it appears in this folder",
    "#   time = how far into the video the rune's four arrows first appear, as minutes:seconds",
    "#     (1:23 means 1 minute 23 seconds; for a video over an hour write hours:minutes:seconds, like 1:02:05)",
    "#   solved = y if the video shows the game accepting the player's answer,",
    "#     n if it shows the game not accepting it, - if the video shows neither",
    "#   map = the name of the map, any words",
    "#   notes = anything you want to say, any words, or nothing at all (then still end the row with a comma)",
    "# If a video name, a map or your notes have a comma in them, put that part in double quotes.",
    "# A video with several runes gets one row for each rune, but two rows of the same video must be",
    "# at least 9 seconds apart: the tool looks from 3 seconds before to 6 seconds after each time you give,",
    "# so two rows closer than that would find the same rune twice.",
    "# To use an example row, copy only what comes after the colon that follows EXAMPLE ROW and its number:",
    "# EXAMPLE ROW 1: spin1.mp4,1:23,y,Arcana,the panel is near the top of the screen",
    '# EXAMPLE ROW 2: "Screen recording, part 2.mp4",0:01:05,-,Lachelein,"the video ends, so no result shows"',
)) + "\n"
TELLS_TEMPLATE = (f"{NO_DIRECTION_LINE}\n\n"
                  "This file is for your tells. A tell is something you look at to work out which way a spinning "
                  "arrow really points, for example a way its pointing end looks different from its other end. "
                  "Write only what you really use, in your own words.\n\n"
                  "Give each tell its own heading: a line that starts with ## and a name, as the three empty "
                  "headings below do. Under a heading, say what you look at, what it looks like, and when it works "
                  "or does not work. If you have more than three tells, add more headings the same way; if you "
                  "have fewer, delete the headings you do not need.\n\n"
                  "Do not write the direction of any particular arrow here, such as which way the third arrow in "
                  "spin1.mp4 points: every direction goes only in answers.csv, which keeps your tells and "
                  "your answers apart.\n\n"
                  "## Tell 1\n\n## Tell 2\n\n## Tell 3\n")
ANSWERS_EXAMPLE = ("\nThe two files above are for you to read and fill in. You make a third file yourself, answers.csv, "
                   "because this tool never creates it.\n"
                   "Make a new plain text file called answers.csv (not answers.csv.txt) in the same folder as the "
                   "other two, with the header line below as its first line.\n"
                   "Then write one row for each rune. A row has three parts separated by commas:\n"
                   "  video = the file name, as in clips.csv\n"
                   "  time = the same time as in that rune's clips.csv row (1:23 and 0:01:23 mean the same time)\n"
                   "  directions = the real direction of the rune's four arrows from left to right, as you read them "
                   "by eye: one letter each (U for up, D for down, L for left, R for right), with a space between "
                   "the letters\n"
                   "The example row after the header starts with # so it is ignored; write your own rows without "
                   "the #:\n"
                   "video,time,directions\n"
                   "# example: spin1.mp4,1:23,U L D R\n")
_UTF8_HELP = "it is not saved as UTF-8; save it as UTF-8 (in Excel: Save As \"CSV UTF-8\")"
_SETTINGS = (f"settings: the panel is looked for from {SCAN_BEFORE_S} s before to {SCAN_AFTER_S} s after the clips.csv "
             f"time, {READS_PER_S} reads a second; ready = the first of two reads in a row that both give "
             f"{PANEL_ARROWS} boxes with the same classes; still = IoU >= "
             f"{STILL_IOU} between ready and ready + {STILL_AFTER_S:g} s; window = ready + {WINDOW_DELAY_S:g} s for "
             f"{WINDOW_S:g} s; each spinning arrow's span = from the first picture before ready that reaches ready "
             f"with it spinning at its place (gaps under {GONE_S:g} s kept), or ready, until the picture before its "
             f"own box is gone or not spinning, checked on every picture, for {GONE_S:g} s (at most {SPAN_MAX_S:g} s "
             f"after ready)")

_Box = tuple[int, int, int, int]


class PanelFinder(Protocol):
    """Stage A, as `detector.PanelDetector` has it: the panel box in frame pixels, or None."""

    def find(self, frame_bgr: np.ndarray) -> Result[_Box | None, str]: ...


class ArrowFinder(Protocol):
    """Stage B, as `detector.ArrowDetector` has it: every arrow box on the panel crop, left to right."""

    def boxes(self, crop_bgr: np.ndarray) -> Result[tuple[ArrowBox, ...], str]: ...


Detectors = tuple[PanelFinder, ArrowFinder]


@dataclass(frozen=True)
class ClipRow:
    """One checked clips.csv row."""

    line: int
    video: str  # the file name in --videos as written: clip.json `video`, the join key for answers.csv
    time_s: int  # parse_time's whole seconds
    solved: bool | None
    map: str
    notes: str

    @property
    def clip_id(self) -> str:
        return f"{Path(self.video).stem}_{self.time_s}"


@dataclass(frozen=True)
class _Arrow:
    index: int
    padded: bool
    frames: tuple[tuple[np.ndarray, int, bool], ...]  # (C8 square, t_ns, inside the window), span order


@dataclass(frozen=True)
class _Clip:
    clip_id: str
    info: dict[str, Any]  # clip.json
    arrows: tuple[_Arrow, ...]
    panel_bgr: np.ndarray | None  # the panel at ready, for the sheet
    panel_boxes: tuple[ArrowBox, ...]  # Stage B at ready, panel-crop pixels


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _ms(t_ns: int) -> float:
    return round(t_ns / 1_000_000, 3)


def _bad_lines(path: Path, bad: list[tuple[int, str]]) -> str:
    return f"{path}: {len(bad)} bad line(s); fix each and run again:\n" + "\n".join(text for _, text in sorted(bad))


# --- init --------------------------------------------------------------------------------------------------------

def init(videos: Path) -> Result[str, str]:
    """Write clips.csv and TELLS.md into `videos` when absent; never overwrite."""
    if not videos.is_dir():
        return Failure(f"--videos folder not found: {videos}")
    lines: list[str] = []
    for name, text in ((CLIPS_CSV, CLIPS_TEMPLATE), (TELLS_MD, TELLS_TEMPLATE)):
        path = videos / name
        try:
            with path.open("x", encoding="utf-8", newline="") as handle:  # "x": fails if the file exists
                handle.write(text)
        except FileExistsError:
            lines.append(f"{path} exists: left as it is")
            continue
        except OSError as error:
            return Failure(f"cannot write {path}: {error}")
        lines.append(f"wrote {path}")
    return Success("\n".join(lines) + "\n" + ANSWERS_EXAMPLE)


# --- the clips.csv check -------------------------------------------------------------------------------------------

def _video_seconds(path: Path) -> Result[float, str]:
    capture = cv2.VideoCapture(str(path))
    try:
        if not capture.isOpened():
            return Failure("cannot be opened as a video")
        fps, count = capture.get(cv2.CAP_PROP_FPS), capture.get(cv2.CAP_PROP_FRAME_COUNT)
    finally:
        capture.release()
    if not (fps > 0 and count > 0):
        return Failure("has no frame rate or length that can be read")
    return Success(count / fps)


def _clip_row(lineno: int, cells: list[str], videos: Path, lengths: dict[str, Result[float, str]]
              ) -> Result[ClipRow, str]:
    """One data row; the Failure text is 'the <name> part: problem; fix' (clips.csv calls a cell a part)."""
    if len(cells) > len(CLIP_COLUMNS):  # the likeliest slip: a comma inside the map or the notes
        return Failure(f"{len(cells)} parts, not {len(CLIP_COLUMNS)}: a comma inside the video name, the map or the "
                       f"notes cuts that part in two; put the part that has the comma in double quotes, for example "
                       f"\"near the top, small\", or leave the comma out; an extra comma at the end of the row also "
                       f"adds a part")
    if len(cells) < len(CLIP_COLUMNS):
        return Failure(f"{len(cells)} parts, not {len(CLIP_COLUMNS)}; write {','.join(CLIP_COLUMNS)} (notes may be "
                       f"empty: end the row with a comma)")
    video, time_text, solved, map_name, notes = (cell.strip() for cell in cells)
    if not video or Path(video).name != video:
        return Failure("the video part: write the file name of a video in the videos folder, e.g. spin1.mp4")
    if not (videos / video).is_file():
        return Failure(f"the video part: {video!r} is not in {videos}; write the file name of a video in that folder")
    seconds = parse_time(time_text)
    if not is_successful(seconds):
        return Failure(f"the time part: {seconds.failure()}")
    if solved.lower() not in SOLVED:
        return Failure(f"the solved part: {solved!r} is not y, n or -; write y if the clip shows the game accepting the "
                       f"player's answer, n if it shows the game not accepting it, - if the clip does not show")
    if video not in lengths:
        lengths[video] = _video_seconds(videos / video)
    length = lengths[video]
    if not is_successful(length):
        return Failure(f"the video part: {video!r} {length.failure()}; check that the file plays in a video player, or "
                       f"remove its row")
    if seconds.unwrap() > length.unwrap():
        return Failure(f"the time part: {time_text} is past the video's end ({_clock(length.unwrap())}); write the time "
                       f"the panel appears")
    return Success(ClipRow(line=lineno, video=video, time_s=seconds.unwrap(), solved=SOLVED[solved.lower()],
                           map=map_name, notes=notes))


def read_clips_csv(path: Path, videos: Path) -> Result[tuple[ClipRow, ...], str]:
    """Check the whole clips.csv first: every bad line is named in one Failure with its line number, part and how to
    fix it (H16's style). Blank and # lines are skipped; the header is the first other line (any case); a BOM is
    accepted. A time past the video's length (frame count / fps) is a bad line, and so is a row whose time is under
    SCAN_BEFORE_S + SCAN_AFTER_S (9 s) from an earlier row of the same video (the two scan windows overlap)."""
    if not path.is_file():
        return Failure(f"clips file not found: {path}; run init, then write one row per rune")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError:
        return Failure(f"cannot read {path}: {_UTF8_HELP}")
    except OSError as error:
        return Failure(f"cannot read {path}: {error}")
    if "\x00" in text:  # UTF-16 without a byte-order mark
        return Failure(f"cannot read {path}: {_UTF8_HELP}")
    bad: list[tuple[int, str]] = []
    rows: list[ClipRow] = []
    lengths: dict[str, Result[float, str]] = {}
    header_seen = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            cells = next(csv.reader([line], skipinitialspace=True))  # `Map A, "x, y"`: the quotes still hold
        except csv.Error as error:
            bad.append((lineno, f"line {lineno}, not CSV: {error}"))
            continue
        if not header_seen:
            if [cell.strip().lower() for cell in cells] != list(CLIP_COLUMNS):
                return Failure(f"{path}: line {lineno}, header: the first line that is not a # comment must be the "
                               f"header {','.join(CLIP_COLUMNS)}")
            header_seen = True
            continue
        row = _clip_row(lineno, cells, videos, lengths)
        if is_successful(row):
            rows.append(row.unwrap())
        else:
            bad.append((lineno, f"line {lineno}, {row.failure()}"))
    if not header_seen:
        return Failure(f"{path}: no header; the first line that is not a # comment must be {','.join(CLIP_COLUMNS)}")
    seen: dict[str, ClipRow] = {}
    for row in rows:  # two videos with one name before the dot, at one time, would share a clip folder
        first = seen.setdefault(row.clip_id.casefold(), row)  # any case: Windows' A_5 and a_5 are one folder
        if first is not row and first.video.casefold() != row.video.casefold():
            bad.append((row.line, f"line {row.line}, the video part: {row.video} and {first.video} (line {first.line}) "
                                  f"have the same name before the dot (capital letters do not count) and the same "
                                  f"time, so both clips would be saved in one folder, {first.clip_id}; rename one of "
                                  f"the two videos"))
    scan_s = SCAN_BEFORE_S + SCAN_AFTER_S
    for index, row in enumerate(rows):  # two scans of one video that overlap would find the same rune twice
        near = next((e for e in rows[:index] if e.video.casefold() == row.video.casefold()
                     and abs(e.time_s - row.time_s) < scan_s), None)
        if near is not None:
            bad.append((row.line, f"line {row.line}, the time part: {_clock(row.time_s)} is under {scan_s} s from line "
                                  f"{near.line} (same video, at {_clock(near.time_s)}): the panel is looked for from "
                                  f"{SCAN_BEFORE_S} s before to {SCAN_AFTER_S} s after each time, so both rows would "
                                  f"find the same rune and count its arrows twice; keep one row per rune"))
    if bad:
        return Failure(_bad_lines(path, bad))
    return Success(tuple(rows))


# --- ingest ----------------------------------------------------------------------------------------------------------

def load_detectors() -> Result[Detectors, str]:
    """The real Stage A and Stage B models (ultralytics is imported inside `detector`'s load only)."""
    from src.rune_solver.detector import ArrowDetector, PanelDetector

    panel = PanelDetector.load()
    if not is_successful(panel):
        return Failure(f"cannot load the Stage A panel detector: {panel.failure()}")
    arrows = ArrowDetector.load()
    if not is_successful(arrows):
        return Failure(f"cannot load the Stage B arrow detector: {arrows.failure()}")
    return Success((panel.unwrap(), arrows.unwrap()))


def _look(frame: np.ndarray, detectors: Detectors) -> Result[tuple[_Box | None, tuple[ArrowBox, ...]], str]:
    """Stage A on the frame, then Stage B on the panel crop: (panel, boxes left to right), (None, ()) with no panel."""
    finder, reader = detectors
    found = finder.find(frame)
    if not is_successful(found):
        return Failure(f"Stage A: {found.failure()}")
    panel = found.unwrap()
    if panel is None:
        return Success((None, ()))
    x1, y1, x2, y2 = panel
    boxes = reader.boxes(frame[y1:y2, x1:x2])
    if not is_successful(boxes):
        return Failure(f"Stage B: {boxes.failure()}")
    return Success((panel, boxes.unwrap()))


def _frames(capture: cv2.VideoCapture, start_ns: int) -> Iterator[tuple[np.ndarray, int]]:
    """Frames from `start_ns` on, each with its time from CAP_PROP_POS_MSEC read after the read (module docstring). A
    frame before `start_ns` or not after the one before is skipped, so t_ns strictly increases."""
    capture.set(cv2.CAP_PROP_POS_MSEC, start_ns / 1_000_000)
    last = -1
    while True:
        ok, frame = capture.read()
        if not ok or frame is None:
            return
        t_ns = round(capture.get(cv2.CAP_PROP_POS_MSEC) * 1_000_000)
        if t_ns < start_ns or t_ns <= last:
            continue
        last = t_ns
        yield np.asarray(frame), t_ns


def _next_read(next_ns: int, t_ns: int, step_ns: int) -> int:
    while next_ns <= t_ns:
        next_ns += step_ns
    return next_ns


def _iou(a: _Box, b: _Box) -> float:
    width = max(0, min(a[2], b[2]) - max(a[0], b[0]))
    height = max(0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = width * height
    union = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / union if union > 0 else 0.0


def _video_checks(fps: float, frame_wh: tuple[int, int]) -> list[str]:
    checks: list[str] = []
    if fps < MIN_FPS:
        checks.append(f"fps {fps:g} is under {MIN_FPS}")
    if frame_wh != GAME_WH:
        checks.append(f"frame size {frame_wh[0]}x{frame_wh[1]} is not the game's {GAME_WH[0]}x{GAME_WH[1]}")
    return checks


def _spinning_at(panel: _Box | None, boxes: Sequence[ArrowBox],
                 spots: dict[int, tuple[float, float, float, float]]) -> set[int]:
    """The arrows of `spots` (index -> its box at ready, frame px) whose place holds a spinning box in this read: one
    whose centre lies within half the ready box's width and height of the ready box's centre. None with no panel."""
    if panel is None:
        return set()
    seen: set[int] = set()
    for box in boxes:
        if box.cls is not Arrow.SPINNING:
            continue
        x1, y1, x2, y2 = to_frame_xyxy(panel, box)
        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
        seen.update(i for i, (a1, b1, a2, b2) in spots.items()
                    if abs(cx - (a1 + a2) / 2) <= (a2 - a1) / 2 and abs(cy - (b1 + b2) / 2) <= (b2 - b1) / 2)
    return seen


def _scan(row: ClipRow, capture: cv2.VideoCapture, info: dict[str, Any], detectors: Detectors) -> Result[_Clip, str]:
    """Find ready, follow each spinning arrow's span and cut its C8 squares (plan C9 `ingest`). Ready is the first of
    two reads in a row that both give 4 boxes with the same classes, so one misread at the first panel cannot turn a
    spinning arrow into a static one for good (review C205-U4P3-R I1). After ready every picture is read while an
    arrow is followed: a spinning arrow ends at the first picture of a run of pictures with no spinning box at its
    place (its box gone, or read as a static class) that lasts GONE_S, so its span keeps every picture up to the one
    before its box first goes (C216-CUTFIX, Hong's pick A on orch215-1). A shorter run (Stage B misreads a spinning
    arrow as static now and then, Stage A loses the panel for a picture or two) ends nothing and its pictures stay, and
    another arrow's going never ends one (ruling C213-D2: a pressed arrow's box goes, H43, and the others look the
    same after it). The one exception is a run still open when the reading stops (the video's end, or ready +
    SPAN_MAX_S): it has no later picture to clear it, so it ends the arrow at its first picture.

    Ready can come late (the finder misses the panel or misreads an arrow at the 5 Hz reads while the arrows already
    turn): a second pass reads every picture from the scan's start to ready, and each arrow's span starts at the
    first picture with its spinning box at its place from which ready is reached without a GONE_S run of misses
    (C216-CUTFIX). A kept picture before ready therefore lies at or after one where Stage B read that arrow spinning at
    its place. Before the arrows appear there is normally no arrow to read there, and GONE_S of those pictures ends the
    reach back; only a false spinning read at that empty place less than GONE_S before the real first read lets the
    pictures in between in. The window stays tied to ready (the runtime's order)."""
    step = _NS // READS_PER_S
    start = max(0, row.time_s - SCAN_BEFORE_S) * _NS
    end = (row.time_s + SCAN_AFTER_S) * _NS
    checks: list[str] = []
    frames = _frames(capture, start)
    ready: tuple[np.ndarray, int, _Box, tuple[ArrowBox, ...]] | None = None
    candidate: tuple[np.ndarray, int, _Box, tuple[ArrowBox, ...]] | None = None  # the read before, if it gave 4 boxes
    since: list[tuple[np.ndarray, int]] = []  # the frames after `candidate`: the span's if the next read agrees
    most = -1  # the most boxes Stage B found on a panel; -1: no panel
    four = False  # some read gave 4 boxes
    next_ns = start
    for frame, t_ns in frames:
        if t_ns > end:
            break
        if t_ns < next_ns:
            if candidate is not None:
                since.append((frame, t_ns))
            continue
        next_ns = _next_read(next_ns, t_ns, step)
        look = _look(frame, detectors)
        if not is_successful(look):
            return Failure(look.failure())
        panel, boxes = look.unwrap()
        if panel is not None:
            most = max(most, len(boxes))
        if panel is None or len(boxes) != PANEL_ARROWS:
            candidate, since = None, []
            continue
        four = True
        if candidate is not None and tuple(box.cls for box in boxes) == tuple(box.cls for box in candidate[3]):
            ready = candidate
            since.append((frame, t_ns))
            break
        candidate, since = (frame, t_ns, panel, boxes), []
    if ready is None:
        where = f"between {_clock(start / _NS)} and {_clock(end / _NS)}"
        if most < 0:
            checks.append(f"no panel found {where}")
        elif four:
            checks.append(f"not {PANEL_ARROWS} boxes twice in a row: Stage B found {PANEL_ARROWS} boxes on the panel "
                          f"{where}, but never in two reads in a row with the same classes")
        else:
            checks.append(f"not {PANEL_ARROWS} boxes: Stage B found at most {most} on the panel {where}")
        info["checks"] = checks + info["checks"]
        return Success(_Clip(row.clip_id, info, (), None, ()))

    frame0, ready_ns, panel0, boxes0 = ready
    region = (0, 0, frame0.shape[1], frame0.shape[0])
    boxes_frame = tuple(to_frame_xyxy(panel0, box) for box in boxes0)
    classes0 = tuple(box.cls for box in boxes0)
    spinning = tuple(i for i, cls in enumerate(classes0) if cls is Arrow.SPINNING)
    crops: dict[int, list[tuple[np.ndarray, int]]] = {i: [] for i in spinning}
    padded: dict[int, bool] = {i: False for i in spinning}
    following = list(spinning)  # the spinning arrows not yet ended
    missed: dict[int, int] = {}  # arrow -> the first picture of the run of pictures that miss it, while it lasts
    ends: dict[int, int] = {}  # arrow -> the first picture of the run that ended it (its box gone for GONE_S)

    def take(frame: np.ndarray, t_ns: int) -> Result[None, str]:
        cut = series_for([(frame, t_ns)], region, boxes_frame, following)
        if not is_successful(cut):
            return Failure(cut.failure())
        for series in cut.unwrap():
            crops[series.index].append((series.crops[0], t_ns))
            padded[series.index] = series.padded
        return Success(None)

    taken = take(frame0, ready_ns)
    if not is_successful(taken):
        return Failure(taken.failure())
    still_at = ready_ns + round(STILL_AFTER_S * _NS)
    limit = ready_ns + round(SPAN_MAX_S * _NS)
    gone = round(GONE_S * _NS)
    still_read = False
    still: float | None = None  # IoU at ready + 1 s; None: no panel there
    last = ready_ns
    for frame, t_ns in chain(since, frames):  # `since`: read after ready, while the scan waited for its match
        if t_ns > limit:
            break
        last = t_ns
        if following:
            taken = take(frame, t_ns)
            if not is_successful(taken):
                return Failure(taken.failure())
        elif t_ns < still_at:
            continue  # every arrow has ended: only the still check at ready + STILL_AFTER_S is left to read
        look = _look(frame, detectors)
        if not is_successful(look):
            return Failure(look.failure())
        panel, boxes = look.unwrap()
        if not still_read and t_ns >= still_at:
            still_read, still = True, (None if panel is None else _iou(panel0, panel))
        seen = _spinning_at(panel, boxes, {i: boxes_frame[i] for i in following})
        for i in tuple(following):
            if i in seen:
                missed.pop(i, None)
            elif t_ns - missed.setdefault(i, t_ns) >= gone:
                ends[i] = missed.pop(i)
                following.remove(i)
        if not following and still_read:
            break
    # a run of misses still open when the reading stops (the video's end, or ready + SPAN_MAX_S) has no later picture
    # to clear it: it ends that arrow at its first picture, so no picture without the arrow's box enters its span
    # (review C214-SPINBUILD-R)
    ends.update(missed)

    # a late ready (C216-CUTFIX): read every picture from the scan's start to ready again; each arrow keeps the
    # pictures back to the first one with its spinning box at its place from which ready is reached without a run of
    # misses lasting GONE_S (the shorter runs inside stay, as after ready)
    lead: dict[int, list[tuple[np.ndarray, int]]] = {i: [] for i in spinning}  # crops before ready
    opened: dict[int, int] = {}  # arrow -> the first picture of its current stretch before ready
    lost: dict[int, int] = {}  # arrow -> the first picture of the run of pictures that miss it, before ready
    for frame, t_ns in (_frames(capture, start) if spinning else ()):
        if t_ns >= ready_ns:
            break
        look = _look(frame, detectors)
        if not is_successful(look):
            return Failure(look.failure())
        cut = series_for([(frame, t_ns)], region, boxes_frame, spinning)
        if not is_successful(cut):
            return Failure(cut.failure())
        for series in cut.unwrap():
            lead[series.index].append((series.crops[0], t_ns))
        panel, boxes = look.unwrap()
        seen = _spinning_at(panel, boxes, {i: boxes_frame[i] for i in spinning})
        for i in spinning:
            if i in seen:
                opened.setdefault(i, t_ns)
                lost.pop(i, None)
            elif t_ns - lost.setdefault(i, t_ns) >= gone:
                opened.pop(i, None)
    span_starts = {i: opened.get(i, ready_ns) for i in spinning}

    fps = float(info["fps"])
    period = round(_NS / fps) if fps > 0 else 0
    still_there = min(limit, last + period)  # the end of an arrow not ended when the reading stopped
    # an arrow's span ends at the first picture without its box, so it keeps the picture before; the ready frame was
    # read before any arrow went: it always stays
    span_ends = {i: max(ends.get(i, still_there), ready_ns + 1) for i in spinning}
    span_end = max(span_ends.values(), default=max(still_there, ready_ns + 1))
    window_start = ready_ns + round(WINDOW_DELAY_S * _NS)
    full_end = ready_ns + round((WINDOW_DELAY_S + WINDOW_S) * _NS)
    window_ends = {i: min(full_end, end) for i, end in span_ends.items()}
    window_end = min(window_ends.values(), default=full_end)  # the window every spinning arrow has
    cut_short = [i for i, end in window_ends.items() if end - window_start < round(WINDOW_S * _NS)]
    window_cut = bool(cut_short)
    arrows = tuple(_Arrow(index=i, padded=padded[i], frames=tuple(
        (crop, t_ns, window_start <= t_ns < window_ends[i])
        for crop, t_ns in chain(lead[i], crops[i]) if span_starts[i] <= t_ns < span_ends[i])) for i in spinning)

    if not spinning:
        checks.append("no spinning arrow: Stage B read none (a check on Stage B only, not a spinning case)")
    if not still_read:
        checks.append(f"the panel could not be checked for movement: the video ends before ready + "
                      f"{STILL_AFTER_S:g} s")
    elif still is None:
        checks.append(f"no panel at ready + {STILL_AFTER_S:g} s, so whether it held still is unknown")
    elif still < STILL_IOU:
        checks.append(f"the panel moved: IoU {still:.2f} between ready and ready + {STILL_AFTER_S:g} s (under "
                      f"{STILL_IOU})")
    if window_cut:
        each = ", ".join(f"{i} ({max(0, window_ends[i] - window_start) // 1_000_000} ms)" for i in cut_short)
        checks.append(f"window cut under {WINDOW_S:g} s for arrow(s) {each}: left out of the window cases")
    info.update({
        "panel_xyxy": list(panel0), "boxes": [list(box) for box in boxes_frame],
        "stage_b": [int(cls) for cls in classes0], "spinning": list(spinning),
        "window_ms": [_ms(window_start), _ms(max(window_start, window_end))],
        "span_ms": [_ms(min(span_starts.values(), default=ready_ns)), _ms(span_end)],
        "span_ms_by_arrow": {str(i): [_ms(span_starts[i]), _ms(end)] for i, end in span_ends.items()},
        "window_cut": window_cut, "checks": checks + info["checks"],
    })
    x1, y1, x2, y2 = panel0
    return Success(_Clip(row.clip_id, info, arrows, frame0[y1:y2, x1:x2].copy(), boxes0))


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _ingest_clip(row: ClipRow, video: Path, batch: str, detectors: Detectors) -> Result[_Clip, str]:
    try:
        sha = _sha256(video)
    except OSError as error:
        return Failure(f"cannot read {video}: {error}")
    capture = cv2.VideoCapture(str(video))
    try:
        if not capture.isOpened():
            return Failure(f"cannot open {video}")
        fps = float(capture.get(cv2.CAP_PROP_FPS))
        frame_wh = (int(capture.get(cv2.CAP_PROP_FRAME_WIDTH)), int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        info: dict[str, Any] = {
            "video": row.video, "video_sha256": sha, "time_s": row.time_s, "fps": fps, "frame_wh": list(frame_wh),
            "panel_xyxy": None, "boxes": [], "stage_b": [], "spinning": [], "window_ms": None, "span_ms": None,
            "span_ms_by_arrow": None, "window_cut": False, "solved": row.solved, "map": row.map, "batch": batch,
            "checks": _video_checks(fps, frame_wh),
        }
        return _scan(row, capture, info, detectors)
    finally:
        capture.release()


def _write_png(path: Path, image: np.ndarray) -> None:
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise OSError(f"cannot encode {path} as PNG")
    np.asarray(data).tofile(path)  # not cv2.imwrite, which cannot write non-ASCII Windows paths


def _banner(text: str, width: int) -> np.ndarray:
    strip = np.zeros((18, width, 3), dtype=np.uint8)
    cv2.putText(strip, text, (4, 13), cv2.FONT_HERSHEY_SIMPLEX, 0.4, (255, 255, 255), 1, cv2.LINE_AA)
    return strip


def _tile(crop: np.ndarray) -> np.ndarray:
    return np.asarray(cv2.resize(crop, (SHEET_TILE, SHEET_TILE), interpolation=cv2.INTER_NEAREST))


def _sheet(clip: _Clip) -> np.ndarray | None:
    """The panel at ready with Stage B's class id per box (4 = spinning; ids only, never a direction letter), then per
    spinning arrow 8 evenly spaced window crops and, after a gap, its last 3 span frames (H43). None with no ready panel
    (no panel found, or none that gave 4 boxes with the same classes in two reads in a row: there is no ready frame
    to draw)."""
    if clip.panel_bgr is None:
        return None
    gap = SHEET_TILE // 2
    width = (SHEET_WINDOW_CROPS + SHEET_LAST_SPAN) * SHEET_TILE + gap
    panel = clip.panel_bgr
    scale = min(width / panel.shape[1], 4 * SHEET_TILE / panel.shape[0])
    size = (max(1, round(panel.shape[1] * scale)), max(1, round(panel.shape[0] * scale)))
    big = np.zeros((size[1] + 14, width, 3), dtype=np.uint8)
    big[14:, :size[0]] = np.asarray(cv2.resize(panel, size, interpolation=cv2.INTER_NEAREST))
    for i, box in enumerate(clip.panel_boxes):
        x1, y1, x2, y2 = (round(v * scale) for v in box.xyxy)
        colour = (0, 0, 255) if box.cls is Arrow.SPINNING else (0, 255, 0)
        cv2.rectangle(big, (x1, y1 + 14), (x2, y2 + 14), colour, 1)
        cv2.putText(big, f"{i}:{int(box.cls)}", (x1, 11), cv2.FONT_HERSHEY_SIMPLEX, 0.4, colour, 1, cv2.LINE_AA)
    rows = [_banner(f"{clip.clip_id}: Stage B class id per box (4 = spinning)", width), big]
    for arrow in clip.arrows:
        window = [crop for crop, _, in_window in arrow.frames if in_window]
        picks = [window[k] for k in sorted({round(x) for x in np.linspace(0, len(window) - 1, SHEET_WINDOW_CROPS)})
                 ] if window else []
        last = [crop for crop, _, _ in arrow.frames[-SHEET_LAST_SPAN:]]
        rows.append(_banner(f"arrow {arrow.index}: {len(picks)} window crops | last {len(last)} span frames", width))
        strip = np.zeros((SHEET_TILE, width, 3), dtype=np.uint8)
        for k, crop in enumerate(picks):
            strip[:, k * SHEET_TILE:(k + 1) * SHEET_TILE] = _tile(crop)
        x0 = SHEET_WINDOW_CROPS * SHEET_TILE + gap
        for k, crop in enumerate(last):
            strip[:, x0 + k * SHEET_TILE:x0 + (k + 1) * SHEET_TILE] = _tile(crop)
        rows.append(strip)
    return np.vstack(rows)


def _write_clip(out: Path, clip: _Clip) -> Result[None, str]:
    """`<out>/clips/<clip_id>/` and the sheet, clip.json last (it marks the clip done, so a stop at any point before it
    leaves a clip that `--add` writes again, sheet included); a folder left half-written is removed."""
    folder = out / CLIPS_DIR / clip.clip_id
    try:
        folder.mkdir(parents=True)
    except OSError as error:
        return Failure(f"cannot make {folder}: {error}")
    try:
        for arrow in clip.arrows:
            arrow_folder = folder / arrow_dir(arrow.index)
            arrow_folder.mkdir()
            for k, (crop, _, _) in enumerate(arrow.frames):
                _write_png(arrow_folder / frame_png(k), crop)
            entries = [{"t_ns": t_ns, "window": in_window} for _, t_ns, in_window in arrow.frames]
            (arrow_folder / FRAMES_FILE).write_text(json.dumps({"padded": arrow.padded, "frames": entries}) + "\n",
                                                    encoding="utf-8")
        sheet = _sheet(clip)
        if sheet is not None:
            (out / SHEETS_DIR).mkdir(exist_ok=True)
            _write_png(out / SHEETS_DIR / f"{clip.clip_id}.png", sheet)
        (folder / CLIP_FILE).write_text(json.dumps(clip.info, indent=1) + "\n", encoding="utf-8")  # last: the clip is done
    except (OSError, cv2.error) as error:  # cv2.error: opencv cannot save or resize an empty picture
        shutil.rmtree(folder, ignore_errors=True)
        if isinstance(error, cv2.error):
            return Failure(f"cannot write {folder}: one of this clip's pictures is empty (the panel or an arrow box "
                           f"found in the video has no size), so it cannot be saved as a file; the folder is removed "
                           f"again. The clips before it are written: take this row out of clips.csv for now and run "
                           f"again with --add")
        return Failure(f"cannot write {folder}: {error}")
    return Success(None)


def _report_line(clip: _Clip) -> str:
    info = clip.info
    parts = [f"{info['frame_wh'][0]}x{info['frame_wh'][1]} at {info['fps']:g} fps"]
    if info["span_ms"] is not None:
        ready_ms = info["window_ms"][0] - WINDOW_DELAY_S * 1000  # the span may start before ready (a late ready)
        boxes = info["boxes"]
        sizes = ", ".join(f"{i} ({boxes[i][2] - boxes[i][0]:.0f}x{boxes[i][3] - boxes[i][1]:.0f} px)"
                          for i in info["spinning"])
        spans = ", ".join(f"{i} ({end - start:.0f} ms)" for i, (start, end) in info["span_ms_by_arrow"].items())
        parts += [f"ready at {ready_ms / 1000:.1f} s", f"spinning arrows {sizes or 'none'}",
                  f"window {info['window_ms'][1] - info['window_ms'][0]:.0f} ms",
                  f"span per arrow {spans or 'none'}"]
    checks = "; ".join(info["checks"]) or "none"
    return f"{clip.clip_id}: " + ", ".join(parts) + f"; checks: {checks}"


def _inside(path: Path, folder: Path) -> bool:
    path, folder = path.resolve(), folder.resolve()
    return path != folder and path.is_relative_to(folder)


def _not_the_tools(folder: Path) -> str | None:
    """The first thing in a clip folder that `_write_clip` never writes (its path inside the folder), or None. Besides
    clip.json the tool writes only arrow<i> folders holding frame PNGs (0000.png, ...) and frames.json; a link or a
    junction is never its own."""
    arrows = {arrow_dir(i) for i in range(PANEL_ARROWS)}
    for entry in sorted(folder.iterdir()):
        if entry.is_symlink() or entry.is_junction() or entry.name not in arrows or not entry.is_dir():
            return entry.name
        for item in sorted(entry.iterdir()):
            stem = item.name.removesuffix(".png")
            frame = stem.isascii() and stem.isdigit() and frame_png(int(stem)) == item.name
            if item.is_symlink() or item.is_junction() or not (frame or item.name == FRAMES_FILE) or not item.is_file():
                return str(Path(entry.name) / item.name)
    return None


def _why_keep(folder: Path, out: Path, data: Path) -> str | None:
    """Why a clip folder that had no clip.json when the run started must not be deleted now, or None to delete it.
    Checked just before the delete, so a folder that a link (symlink or junction) takes outside --data, one another run
    finished meanwhile, or one holding anything the tool did not write, is left alone (review C205-U4P2-RR, ruling C)."""
    if not _inside(folder, data):  # both resolved; ingest's first check leaves only the clip folder itself a link
        return (f"its folder {folder} has no clip.json, so an earlier run stopped while writing it, and this run would "
                f"delete that folder and write it again. But {folder} is a folder link to {folder.resolve()}, which is "
                f"outside the data folder {data}, and this tool never deletes anything outside the data folder, so it "
                f"is left as it is. The clips before it are written. Delete the folder link {folder} yourself (that "
                f"does not delete the folder it leads to or anything in it), then run again with --add")
    if (folder / CLIP_FILE).is_file():
        return (f"its folder {folder} had no clip.json when this run started, but it has one now, so another run of "
                f"this tool is probably writing the same clips at the same time; the folder is left as it is. The "
                f"clips before it are written: wait until the other run has finished, then run again with --add")
    try:
        stray = _not_the_tools(folder)
    except OSError as error:
        return (f"its folder {folder} has no clip.json, so an earlier run stopped while writing it, but the folder "
                f"cannot be looked into ({error}), so it is left as it is. The clips before it are written. Move the "
                f"folder {folder} somewhere outside {out} yourself, then run again with --add")
    if stray is not None:
        return (f"its folder {folder} has no clip.json, so an earlier run stopped while writing it, and this run would "
                f"delete that folder and write it again. But the folder also holds {stray}, which this tool never "
                f"writes, so it is left as it is in case that is yours. The clips before it are written. Move the "
                f"folder {folder} somewhere outside {out} (keep what you need from it), then run again with --add, "
                f"which writes this clip again from the start")
    return None


def ingest(videos: Path, data: Path, out: Path, add: bool, detectors: Detectors | None) -> Result[str, str]:
    """Scan every clips.csv row not yet in `out` as one new batch; the report text, or a Failure naming the problem.
    A model error stops the run; the clips written before it stay, and a run with --add does the rest. A clip folder
    without clip.json (a run stopped part-way; clip.json is written last) is not done: --add replaces it and says so,
    but only when, just before the delete, it lies inside --data with links followed, still has no clip.json and holds
    nothing the tool did not write (`_why_keep`); otherwise the run stops and says which folder to move or which folder
    link to delete."""
    if not videos.is_dir():
        return Failure(f"--videos folder not found: {videos}")
    if not data.is_dir():
        return Failure(f"--data folder not found: {data}")
    if not _inside(out, data):
        return Failure(f"--out {out} is not inside --data {data}; the clips go under the data folder")
    for name in (CLIPS_DIR, SHEETS_DIR):  # a folder link there would put new clips or sheets outside --data
        if not _inside(out / name, data):
            return Failure(f"{out / name} is a folder link to {(out / name).resolve()}, which is outside --data "
                           f"{data}, and the clips and sheets must stay under the data folder. Delete the folder link "
                           f"{out / name} yourself (that does not delete the folder it leads to or anything in it), "
                           f"then run again")
    if out.exists() and not add:
        return Failure(f"--out {out} already exists; to add the clips.csv rows that are not in it yet, as a new "
                       f"batch, run again with --add")
    checked = read_clips_csv(videos / CLIPS_CSV, videos)
    if not is_successful(checked):
        return Failure(checked.failure())
    rows = checked.unwrap()
    if not rows:
        return Failure(f"{videos / CLIPS_CSV} has no rows; write one row per rune under the header")
    todo = [row for row in rows if not (out / CLIPS_DIR / row.clip_id / CLIP_FILE).is_file()]  # clip.json is written last
    if not todo:
        return Success(f"nothing to add: every clips.csv row is in {out} already\n")
    if detectors is None:
        loaded = load_detectors()
        if not is_successful(loaded):
            return Failure(loaded.failure())
        detectors = loaded.unwrap()
    batch = datetime.now(UTC).strftime("%Y%m%dT%H%M%S.%fZ")
    lines = [f"ingest batch {batch}: {len(todo)} new clip(s) from {videos / CLIPS_CSV} "
             f"({len(rows) - len(todo)} already in {out})", _SETTINGS]
    spinning = cut = 0
    for row in todo:
        clip = _ingest_clip(row, videos / row.video, batch, detectors)
        if not is_successful(clip):
            return Failure(f"{row.clip_id} (clips.csv line {row.line}): {clip.failure()}; the clips before it are "
                           f"written: fix the problem and run again with --add")
        folder = out / CLIPS_DIR / row.clip_id
        if folder.exists():  # no clip.json: a run stopped part-way through this clip; start the folder again
            kept = _why_keep(folder, out, data)
            if kept is not None:
                return Failure(f"{row.clip_id} (clips.csv line {row.line}): {kept}")
            try:
                shutil.rmtree(folder)
            except OSError as error:
                return Failure(f"cannot remove {folder}, which an earlier run left part-way written: {error}; delete "
                               f"that folder by hand and run again with --add")
            lines.append(f"{row.clip_id}: its folder {folder} had no clip.json, because an earlier run stopped "
                         f"part-way; it is written again")
        written = _write_clip(out, clip.unwrap())
        if not is_successful(written):
            return Failure(f"{row.clip_id} (clips.csv line {row.line}): {written.failure()}")
        lines.append(_report_line(clip.unwrap()))
        spinning += len(clip.unwrap().info["spinning"])
        cut += bool(clip.unwrap().info["window_cut"])
    lines.append(f"total: {len(todo)} clip(s), {spinning} spinning arrow(s), {cut} window(s) cut short; "
                 f"sheets in {out / SHEETS_DIR}")
    return Success("\n".join(lines) + "\n")


# --- check-answers ---------------------------------------------------------------------------------------------------

def check_answers(answers: Path, truth: Path) -> Result[str, str]:
    """Hong's answers.csv against the clips: counts, or every bad line (a row with no clip included). No direction."""
    loaded = load_answers(answers, truth)
    if not is_successful(loaded):
        return Failure(loaded.failure())
    result = loaded.unwrap()
    if result.unmatched_lines:
        return Failure(no_clip_message(answers, result.unmatched_lines))
    spinning: dict[str, list[int]] = {}
    for folder in sorted(p for p in (truth / CLIPS_DIR).iterdir() if p.is_dir()):  # load_answers checked each
        spinning[folder.name] = json.loads((folder / CLIP_FILE).read_text(encoding="utf-8"))["spinning"]
    with_spin = {clip_id: indices for clip_id, indices in spinning.items() if indices}
    answered = [clip_id for clip_id, indices in with_spin.items()
                if any((clip_id, i) in result.by_arrow for i in indices)]
    unanswered = [clip_id for clip_id in with_spin if clip_id not in answered]
    lines = [f"answers file: {answers}",
             f"clips: {len(spinning)} ({len(with_spin)} with spinning arrows)",
             f"answered: {len(answered)} of the {len(with_spin)} clips with spinning arrows; unanswered: "
             f"{', '.join(unanswered) or 'none'}",
             f"spinning arrows answered: {len(result.by_arrow)} of {sum(len(v) for v in with_spin.values())}",
             f"flagged for a recheck: {len(result.flagged)} (a static letter differs from the detector; the spinning "
             f"letters still count)"]
    lines += [f"  {clip_id}: {reason}" for clip_id, reason in sorted(result.flagged.items())]
    return Success("\n".join(lines) + "\n")


def run(argv: Sequence[str], repo_root: Path | None = None, detectors: Detectors | None = None) -> int:
    """CLI entry. Exit 0 done, 2 the tool could not run or a file has bad lines (message on stderr)."""
    parser = argparse.ArgumentParser(prog="python -m src.rune_solver.harness.spin_truth",
                                     description="Spinning clips from the spinning-rune videos (plan task C9).")
    commands = parser.add_subparsers(dest="command", required=True)
    init_parser = commands.add_parser("init", help="write clips.csv and TELLS.md templates (never overwrites)")
    init_parser.add_argument("--videos", required=True, type=Path, help="the videos folder")
    ingest_parser = commands.add_parser("ingest", help="turn the clips.csv rows into clips")
    ingest_parser.add_argument("--videos", required=True, type=Path, help="the videos folder with clips.csv; only read")
    ingest_parser.add_argument("--data", required=True, type=Path, help="the data/runes folder")
    ingest_parser.add_argument("--out", required=True, type=Path, help="the clips folder, inside --data")
    ingest_parser.add_argument("--add", action="store_true", help="add the rows not in --out yet as a new batch")
    check_parser = commands.add_parser("check-answers", help="check answers.csv's format and join; prints counts")
    check_parser.add_argument("--answers", required=True, type=Path, help="Hong's answers.csv; only read")
    check_parser.add_argument("--truth", required=True, type=Path, help="the clips folder ingest wrote")
    args = parser.parse_args(list(argv))
    root = _repo_root() if repo_root is None else repo_root
    if args.command == "init":
        result = init(root / args.videos)
    elif args.command == "ingest":
        result = ingest(root / args.videos, root / args.data, root / args.out, args.add, detectors)
    else:
        result = check_answers(root / args.answers, root / args.truth)
    if not is_successful(result):
        print(result.failure(), file=sys.stderr)
        return 2
    print(result.unwrap(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
