"""Spinning clips and Hong's answers (contract R6b, task C9). Pure: numpy, cv2 and returns; no model library.

`load_spin_cases` reads the clips that `harness/spin_truth.py ingest` writes under the truth root (passed by path; the
real one is `data/runes/spin_truth`, hard rule 9). One case per spinning arrow; it holds no answer and no split:

    clips/<clip_id>/clip.json              the clip (fields below); no direction, no split (R6b)
    clips/<clip_id>/arrow<i>/NNNN.png      arrow i's C8 square in span frame NNNN (`frame_png`: 0000, 0001, ...)
    clips/<clip_id>/arrow<i>/frames.json   {"padded": bool, "frames": [{"t_ns": int, "window": bool}, ...]}:
                                           entry k is NNNN.png with k = NNNN; t_ns strictly increases

clip.json keys read here: `video` (the clips.csv cell), `time_s`, `fps`, `boxes` (frame px, one per Stage B box, left
to right; [] when no panel, else exactly 4), `stage_b` (Stage B class id per box, `Arrow` values), `spinning` (exactly
the indices of the class-4 boxes), `window_cut`, `solved`
(true, false or null), `map` and `batch`. The others ingest writes (`video_sha256`, `frame_wh`, `panel_xyxy`,
`window_ms`, `span_ms`, `span_ms_by_arrow`) are not read: each arrow's frames.json already holds exactly its own span
(ingest ends each spinning arrow on its own, C213-D2). A clip with a spinning arrow whose window was cut under 1.2 s
(`window_cut`, one flag per clip) is left out of the window cases and kept with `span=True`.

`load_answers` is the one parser of Hong's `answers.csv` (`video,time,directions`, H127); only `eval_spin judge` and
`spin_truth check-answers` call it (C11 test 8). Its messages never repeat a cell (a time cell may hold the directions
when those two parts are swapped), because check-answers prints them and is a format check that shows no direction (C9).
They count letters from 1, left to right, as Hong reads them.
"""

import csv
import json
import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.arrows import PANEL_ARROWS, Arrow
from src.rune_solver.burst import ArrowSeries

CLIPS_DIR = "clips"
CLIP_FILE = "clip.json"
FRAMES_FILE = "frames.json"
ANSWER_COLUMNS: tuple[str, ...] = ("video", "time", "directions")
JOIN_TOLERANCE_S = 1  # an answers.csv row joins the clip of the same video whose time is within this many seconds
LETTERS: Mapping[str, Arrow] = {"U": Arrow.UP, "D": Arrow.DOWN, "L": Arrow.LEFT, "R": Arrow.RIGHT}
_TIME_HELP = "write the time as m:ss or h:mm:ss, e.g. 1:23 or 0:01:23"
_DIRECTIONS_HELP = (f"write {PANEL_ARROWS} letters U, D, L or R, left to right, separated by spaces, e.g. U D L R")
_UTF8_HELP = ("it is not saved as UTF-8 (Notepad's \"Unicode\" and Excel's \"Unicode text\" are UTF-16); save it as "
              "UTF-8: in Notepad, Save As with Encoding UTF-8; in Excel, Save As \"CSV UTF-8\"")
NO_CLIP_HELP = (f"the video and time parts: no clip of this video within {JOIN_TOLERANCE_S} s of this time; check the "
                f"video name (as in clips.csv) and that the time is m:ss or h:mm:ss, e.g. 1:23; if this rune is new, run "
                f"spin_truth ingest --add first; to leave this row out, start it with #")
_CLIP_KEYS = ("video", "time_s", "fps", "boxes", "stage_b", "spinning", "window_cut", "solved", "map", "batch")


@dataclass(frozen=True)
class SpinCase:  # one spinning arrow of one clip; holds no answer
    clip_id: str
    arrow_index: int
    series: ArrowSeries  # window frames; span=True: the whole span
    fps: float
    map: str
    solved: bool | None  # None when the clip does not show it
    batch: str


@dataclass(frozen=True)
class Answers:
    by_arrow: Mapping[tuple[str, int], Arrow]  # (clip_id, arrow_index) -> Hong's direction, spinning arrows only
    flagged: Mapping[str, str]  # clip_id -> reason (a static letter differs from Stage B); still scored
    unmatched_lines: tuple[int, ...]  # answers.csv lines with no clip


@dataclass(frozen=True)
class _Clip:
    clip_id: str
    folder: Path
    video: str
    time_s: float
    fps: float
    boxes: tuple[tuple[float, float, float, float], ...]
    stage_b: tuple[Arrow, ...]
    spinning: tuple[int, ...]  # sorted
    window_cut: bool
    solved: bool | None
    map: str
    batch: str


def arrow_dir(index: int) -> str:
    """The folder name of arrow `index` inside a clip folder."""
    return f"arrow{index}"


def frame_png(k: int) -> str:
    """The file name of span frame `k` inside an arrow folder (entry k of frames.json)."""
    return f"{k:04d}.png"


def _time_seconds(text: str) -> Result[int, str]:
    """`parse_time`'s rule; the Failure text does not repeat `text`, so answers.csv can use it (a time cell there may
    hold the directions when the time and directions parts are swapped, review C205-U4P1-R I1)."""
    parts = text.strip().split(":")
    if len(parts) not in (2, 3) or not all(part.isascii() and part.isdigit() for part in parts):
        return Failure(f"not a time; {_TIME_HELP}")
    if any(len(part) != 2 or int(part) >= 60 for part in parts[1:]):
        return Failure(f"not a time (minutes and seconds after a colon are two digits, 00 to 59); {_TIME_HELP}")
    seconds = 0
    for part in parts:
        seconds = seconds * 60 + int(part)
    return Success(seconds)


def _clock(seconds: float) -> str:
    """Seconds as `m:ss`, the form `parse_time` reads back."""
    whole = round(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def parse_time(text: str) -> Result[int, str]:
    """`m:ss` or `h:mm:ss` (whole seconds) to seconds: `1:23` and `0:01:23` are both 83. Anything else is a Failure
    that quotes `text` (fine for clips.csv, which holds no direction; `load_answers` never quotes a cell)."""
    seconds = _time_seconds(text)
    if not is_successful(seconds):
        return Failure(f"{text!r} is {seconds.failure()}")
    return seconds


def _is_int(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _read_json(path: Path) -> Result[Any, str]:
    if not path.is_file():
        return Failure(f"missing file: {path}")
    try:
        return Success(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, UnicodeDecodeError, ValueError) as error:  # json.JSONDecodeError is a ValueError
        return Failure(f"cannot read {path}: {error}")


def _read_png(path: Path) -> Result[np.ndarray, str]:
    # np.fromfile, not cv2.imread: cv2.imread can't open non-ASCII Windows paths (as burst.py)
    if not path.is_file():
        return Failure(f"missing crop: {path}")
    try:
        data = np.fromfile(path, dtype=np.uint8)
        image = cv2.imdecode(data, cv2.IMREAD_COLOR) if data.size else None
    except (OSError, cv2.error) as error:
        return Failure(f"unreadable crop: {path}: {error}")
    if image is None:
        return Failure(f"unreadable crop: {path}")
    return Success(image)


def _read_clip(folder: Path) -> Result[_Clip, str]:
    path = folder / CLIP_FILE
    loaded = _read_json(path)
    if not is_successful(loaded):
        return Failure(loaded.failure())
    data = loaded.unwrap()
    if not isinstance(data, dict):
        return Failure(f"{path}: not a JSON object")
    missing = [key for key in _CLIP_KEYS if key not in data]
    if missing:
        return Failure(f"{path}: missing keys {missing}")
    video, time_s, fps = data["video"], data["time_s"], data["fps"]
    boxes, stage_b, spinning = data["boxes"], data["stage_b"], data["spinning"]
    problem = ""
    if not isinstance(video, str) or not video:
        problem = "video must be the clips.csv video name"
    elif not _is_number(time_s) or time_s < 0:
        problem = "time_s must be a number of seconds, 0 or more"
    # the exact-time join of answers.csv rows needs parse_time's whole seconds (review C205-U4P1-RR n2)
    elif time_s != int(time_s):
        problem = "time_s must be whole seconds, as parse_time gives"
    elif not _is_number(fps) or fps <= 0:
        problem = "fps must be a number above 0"
    # answers.csv letter i is joined to box i, so a panel is all PANEL_ARROWS boxes or none (review C205-U4P1-R I3)
    elif not isinstance(boxes, list) or len(boxes) not in (0, PANEL_ARROWS) or not all(
            isinstance(box, list) and len(box) == 4 and all(_is_number(v) for v in box) for box in boxes):
        problem = f"boxes must be [] (no panel) or {PANEL_ARROWS} boxes [x1, y1, x2, y2], left to right"
    elif not isinstance(stage_b, list) or len(stage_b) != len(boxes) or not all(
            _is_int(cls) and Arrow.UP <= cls <= Arrow.SPINNING for cls in stage_b):
        problem = "stage_b must hold one Stage B class id (0-4) per box"
    elif not isinstance(spinning, list) or not all(_is_int(i) for i in spinning) or sorted(spinning) != [
            i for i, cls in enumerate(stage_b) if cls == Arrow.SPINNING]:
        problem = "spinning must list exactly the box indices whose stage_b class is 4 (spinning)"
    elif not isinstance(data["window_cut"], bool):
        problem = "window_cut must be true or false"
    elif data["solved"] is not None and not isinstance(data["solved"], bool):
        problem = "solved must be true, false or null"
    elif not isinstance(data["map"], str):
        problem = "map must be text"
    elif not isinstance(data["batch"], str) or not data["batch"]:
        problem = "batch must be the ingest's stamp"
    if problem:
        return Failure(f"{path}: {problem}")
    return Success(_Clip(
        clip_id=folder.name, folder=folder, video=video, time_s=float(time_s), fps=float(fps),
        boxes=tuple((float(b[0]), float(b[1]), float(b[2]), float(b[3])) for b in boxes),
        stage_b=tuple(Arrow(cls) for cls in stage_b), spinning=tuple(sorted(spinning)),
        window_cut=data["window_cut"], solved=data["solved"], map=data["map"], batch=data["batch"]))


def _read_clips(root: Path) -> Result[tuple[_Clip, ...], str]:
    """Every clip folder under `root/clips`, in clip_id order."""
    root = Path(root)
    if not root.is_dir():
        return Failure(f"spinning clips folder not found: {root}")
    clips_dir = root / CLIPS_DIR
    if not clips_dir.is_dir():
        return Failure(f"no {CLIPS_DIR} folder in {root}: {clips_dir}")
    clips: list[_Clip] = []
    for folder in sorted((p for p in clips_dir.iterdir() if p.is_dir()), key=lambda p: p.name):
        clip = _read_clip(folder)
        if not is_successful(clip):
            return Failure(clip.failure())
        clips.append(clip.unwrap())
    return Success(tuple(clips))


def _read_frames(folder: Path) -> Result[tuple[bool, tuple[tuple[int, bool], ...]], str]:
    """frames.json of one arrow folder: (padded, ((t_ns, in window), ...))."""
    path = folder / FRAMES_FILE
    loaded = _read_json(path)
    if not is_successful(loaded):
        return Failure(loaded.failure())
    data = loaded.unwrap()
    if not isinstance(data, dict) or not isinstance(data.get("padded"), bool) or not isinstance(
            data.get("frames"), list):
        return Failure(f"{path}: must be an object with padded (true or false) and frames (a list)")
    entries: list[tuple[int, bool]] = []
    for k, entry in enumerate(data["frames"]):
        if not isinstance(entry, dict) or not _is_int(entry.get("t_ns")) or not isinstance(entry.get("window"), bool):
            return Failure(f"{path}: frame {k} must be {{\"t_ns\": integer, \"window\": true or false}}")
        if entries and entry["t_ns"] <= entries[-1][0]:
            return Failure(f"{path}: frame {k}'s t_ns does not come after frame {k - 1}'s")
        entries.append((entry["t_ns"], entry["window"]))
    if not entries:
        return Failure(f"{path}: no frames")
    return Success((data["padded"], tuple(entries)))


def _case(clip: _Clip, index: int, span: bool) -> Result[SpinCase, str]:
    folder = clip.folder / arrow_dir(index)
    frames = _read_frames(folder)
    if not is_successful(frames):
        return Failure(frames.failure())
    padded, entries = frames.unwrap()
    chosen = [(k, t_ns) for k, (t_ns, in_window) in enumerate(entries) if span or in_window]
    if not chosen:
        return Failure(f"{folder / FRAMES_FILE}: no frame inside the window")
    crops: list[np.ndarray] = []
    for k, _ in chosen:
        crop = _read_png(folder / frame_png(k))
        if not is_successful(crop):
            return Failure(crop.failure())
        crops.append(crop.unwrap())
    if any(crop.shape != crops[0].shape for crop in crops):
        return Failure(f"{folder}: the crops are not all the same size")
    series = ArrowSeries(index=index, box_xyxy=clip.boxes[index], crops=tuple(crops),
                         t_ns=tuple(t_ns for _, t_ns in chosen), padded=padded)
    return Success(SpinCase(clip_id=clip.clip_id, arrow_index=index, series=series, fps=clip.fps, map=clip.map,
                            solved=clip.solved, batch=clip.batch))


def load_spin_cases(root: Path, span: bool = False) -> Result[tuple[SpinCase, ...], str]:
    """One case per spinning arrow, by clip_id then arrow index. Window frames, or with `span=True` the whole span
    (window_cut clips included). A missing or unreadable file is a Failure naming it."""
    clips = _read_clips(root)
    if not is_successful(clips):
        return Failure(clips.failure())
    cases: list[SpinCase] = []
    for clip in clips.unwrap():
        if clip.window_cut and not span:
            continue
        for index in clip.spinning:
            case = _case(clip, index, span)
            if not is_successful(case):
                return Failure(case.failure())
            cases.append(case.unwrap())
    return Success(tuple(cases))


def _parse_answer_row(cells: list[str]) -> Result[tuple[str, int, tuple[Arrow, ...]], str]:
    """One data row to (video, seconds, letters); the Failure text is 'the <name> part: problem; fix', the word the
    printed answers.csv help uses (spin_truth.ANSWERS_EXAMPLE)."""
    if len(cells) != len(ANSWER_COLUMNS):
        return Failure(f"{len(cells)} parts, not {len(ANSWER_COLUMNS)}; write video,time,directions")
    video, time_text, directions = (cell.strip() for cell in cells)
    if not video:
        return Failure("the video part: empty; write the video's file name as in clips.csv")
    seconds = _time_seconds(time_text)  # not parse_time: its Failure quotes the cell
    if not is_successful(seconds):
        return Failure(f"the time part: {seconds.failure()}")
    letters = directions.upper().split()
    if len(letters) != PANEL_ARROWS:
        return Failure(f"the directions part: {len(letters)} letters, not {PANEL_ARROWS}; {_DIRECTIONS_HELP}")
    for n, letter in enumerate(letters, start=1):
        if letter not in LETTERS:
            return Failure(f"the directions part: letter {n} is not U, D, L or R; {_DIRECTIONS_HELP}")
    return Success((video, seconds.unwrap(), tuple(LETTERS[letter] for letter in letters)))


def no_clip_message(answers_csv: Path, lines: Sequence[int]) -> str:
    """What `spin_truth check-answers` and `eval_spin judge` print when answers.csv rows match no clip: each line
    number with `NO_CLIP_HELP`, one text for both (decision C208-JUDGE-UNM-D1)."""
    return (f"{answers_csv}: {len(lines)} bad line(s); fix each and run again:\n"
            + "\n".join(f"line {number}, {NO_CLIP_HELP}" for number in sorted(lines)))


def load_answers(answers_csv: Path, truth_root: Path) -> Result[Answers, str]:
    """Join Hong's answers.csv to the clips under `truth_root` (same video, time within JOIN_TOLERANCE_S).

    The whole file is checked first: every bad line (format, a row matching two clips, a second row for one clip) is
    named in one Failure with its line number, the part and how to fix it. When two clips of one video are within
    JOIN_TOLERANCE_S of a row, the one at exactly the row's time wins; only with none at exactly that time is the row
    a bad line. A row with no clip is not a bad line: it is listed in `unmatched_lines`. A clip with no row is not an
    error (unanswered)."""
    answers_csv = Path(answers_csv)
    if not answers_csv.is_file():
        return Failure(f"answers file not found: {answers_csv}")
    clips_result = _read_clips(truth_root)
    if not is_successful(clips_result):
        return Failure(clips_result.failure())
    clips = clips_result.unwrap()
    try:
        text = answers_csv.read_text(encoding="utf-8-sig")  # -sig: Notepad and Excel may save a BOM
    except UnicodeDecodeError:
        return Failure(f"cannot read {answers_csv}: {_UTF8_HELP}")
    except OSError as error:
        return Failure(f"cannot read {answers_csv}: {error}")
    if "\x00" in text:  # UTF-16 without a byte-order mark reads as UTF-8 with a NUL beside each ASCII letter
        return Failure(f"cannot read {answers_csv}: {_UTF8_HELP}")

    bad: list[tuple[int, str]] = []  # (line, message)
    unmatched: list[int] = []
    rows: dict[str, tuple[int, tuple[Arrow, ...]]] = {}  # clip_id -> (line, letters)
    header_seen = False
    for lineno, line in enumerate(text.splitlines(), start=1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            cells = next(csv.reader([line], skipinitialspace=True))  # `a.mp4, "U R L D"`: the quotes still hold
        except csv.Error as error:
            bad.append((lineno, f"line {lineno}, not CSV: {error}"))
            continue
        if not header_seen:
            if [cell.strip().lower() for cell in cells] != list(ANSWER_COLUMNS):
                return Failure(f"{answers_csv}: line {lineno}, header: the first line that is not a # comment must be "
                               f"the header {','.join(ANSWER_COLUMNS)}")
            header_seen = True
            continue
        row = _parse_answer_row(cells)
        if not is_successful(row):
            bad.append((lineno, f"line {lineno}, {row.failure()}"))
            continue
        video, seconds, letters = row.unwrap()
        matches = [clip for clip in clips if clip.video == video and abs(clip.time_s - seconds) <= JOIN_TOLERANCE_S]
        if len(matches) > 1:  # clips under 2 s apart: the one at exactly this time wins (review C205-U4P1-R m1)
            matches = [clip for clip in matches if clip.time_s == seconds] or matches
        if not matches:
            unmatched.append(lineno)
        elif len(matches) > 1:
            names = ", ".join(f"{clip.clip_id} at {_clock(clip.time_s)}" for clip in matches)
            bad.append((lineno, f"line {lineno}, the time part: matches more than one clip ({names}); "
                                f"write the time of the one you read exactly as listed here"))
        elif matches[0].clip_id in rows:
            first = rows[matches[0].clip_id][0]
            bad.append((lineno, f"line {lineno}, the time part: a second row for clip {matches[0].clip_id} (first "
                                f"at line {first}); keep one row per clip"))
        else:
            rows[matches[0].clip_id] = (lineno, letters)
    if not header_seen:
        return Failure(f"{answers_csv}: no header; the first line that is not a # comment must be "
                       f"{','.join(ANSWER_COLUMNS)}")
    if bad:  # rows with no clip are listed too, so one run names every line to fix (spin_truth check-answers)
        bad.extend((lineno, f"line {lineno}, {NO_CLIP_HELP}") for lineno in unmatched)
        return Failure(f"{answers_csv}: {len(bad)} bad line(s); fix each and run again:\n"
                       + "\n".join(message for _, message in sorted(bad)))

    by_arrow: dict[tuple[str, int], Arrow] = {}
    flagged: dict[str, str] = {}
    for clip in clips:
        if clip.clip_id not in rows:
            continue
        lineno, letters = rows[clip.clip_id]
        for index in clip.spinning:
            if index < len(letters):
                by_arrow[(clip.clip_id, index)] = letters[index]
        differ = [index for index, cls in enumerate(clip.stage_b[:len(letters)])
                  if index not in clip.spinning and cls is not letters[index]]
        if differ:  # counted from 1, as Hong reads the letters (review C205-U4P1-R I2)
            where = ", ".join(str(index + 1) for index in differ)
            if len(differ) == 1:
                what = (f"letter {where} from the left is a static arrow that the detector (Stage B) read as a "
                        f"different direction; recheck that letter")
            else:
                what = (f"letters {where} from the left are static arrows that the detector (Stage B) read as "
                        f"different directions; recheck those letters")
            flagged[clip.clip_id] = f"answers.csv line {lineno}: {what}"
    return Success(Answers(by_arrow=by_arrow, flagged=flagged, unmatched_lines=tuple(unmatched)))
