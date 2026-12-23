"""Saved frames and outcome cases (plan task C17, contract R7 "Saved frames and outcome cases"; `FrameAppender` is
task C21's).

A folder of frames is `NNNNN.png` files plus one `stamps.csv`:

- `NNNNN.png` is the frame's index, zero-padded to 5 digits, counted from 0 (`00000.png`, `00001.png`, ...). The pixels
  are BGR on disk (`cv2.imencode`'s order), so a frame the caller holds as RGB (`rgb=True`) is converted to BGR to
  write and back to RGB on load, and a round trip is exact. Which order a folder holds is not recorded: the caller
  says it again to `load_frames`, and `rgb` is the only difference between reading a minimap folder and a full-frame one.
- While a PNG is being written it is called `NNNNN.png.tmp`, and it is renamed to `NNNNN.png` (`os.replace`) only when
  fully written, so no `NNNNN.png` is ever a half-written file. A `.tmp` left by a process that died in the write is not
  a frame: `load_frames` never looks at it (it reads the names in `stamps.csv`), and `harness/rune_icon.py` reads only
  image suffixes, which `.tmp` is not. It is not part of the format.
- `stamps.csv` is ASCII with a `\\n` after every line (never `\\r\\n`): the header `index,t_ns`, then one `index,t_ns`
  line per frame in the order written, two integers each (the frame number, and the time the caller gave).
  `load_frames` reads the frames in the order of those lines, so a PNG with no line is not a frame: that is the one
  file a crash can leave (below).

Writing. `FrameAppender.append` writes the PNG (to its `.tmp` name, then renamed) first and then its `stamps.csv` line in one `write` call, followed by
`flush()`, and the frame's index is used only once both are done. So a process that dies at any point leaves at most
one PNG without its stamp (a whole one), and every stamp line that was written belongs to a complete PNG (the process dying, not the
machine losing power: nothing here calls `fsync`). `open` makes the folder (and its parents) and refuses one that
exists and is not empty, so nothing already on disk is overwritten, and writes the header at once, so even a folder
with no frame loads (as no frames). A PNG that cannot be encoded or written is a `Failure` naming it and leaves the
appender usable (the next `append` uses the same index again); a `stamps.csv` write that fails is a `Failure` naming
that file and closes the appender, because the file may now end in half a line. `save_frames` is `open` and one
`append` per frame, so it stops at the first failure and leaves the frames written so far.

`load_frames` returns a `Failure` for anything it cannot read, naming the file (and the line of `stamps.csv`): a
missing folder or `stamps.csv`, a wrong header, a line that is not two integers, a line naming a PNG that is not there,
a PNG that is empty or that OpenCV cannot decode. No function here raises for a bad file or a failed write.

The PNGs go through `cv2.imencode` / `cv2.imdecode` on bytes that `pathlib` and `numpy` write and read, not through
`cv2.imwrite` / `cv2.imread`: those cannot open a path with non-ASCII characters on Windows, and a capture folder is
named after the map, which may be in another language (`burst.py` and `harness/rune_icon.py` do the same). The files
are the same PNGs `cv2.imwrite` makes.

`panel.png` and `panel.json` lie in a round's trip folder, beside `burst/` and the case's `outcome/`, for every round whose
read found a panel, also one that typed nothing (`save_panel`, DES-B5a 2.8). `panel.png` is the picture the read used, cut to
the panel's box plus `PANEL_MARGIN_PX` (BGR). `panel.json` holds `panel_xyxy` (full-frame px), `t_ns` (the picture's stamp),
`read` (the Arrow names of the read) and `pressed` (the Key names typed, or null): `blind_labels score` has the solver's
arrows from there. Neither file is part of the case.

An outcome case is a folder holding what one judging of an answer (`RuneTrip._judge`, a `solve.Judged`) went by, so it
can be replayed (`harness/eval_outcome.py`). Its form is B5a U7a's (DES-B5a 2.8); no case was saved in an older one:

- `case.json`, UTF-8, one JSON object with exactly the keys `CASE_KEYS`: `rune_pos` (2 integers) and `panel_xyxy`
  (4 integers) as lists, `t_keys_done_ns` an integer, `t_space_ns` and `t_panel_ns` an integer or `null`,
  `first_clear` the index in `minimap/` of the first picture taken once she stood clear of the rune (the number of
  pictures when she never got to look), `dots` a list with one entry for each picture from there on, the centre of her
  dot (2 integers) or `null` when it was not found, `read_as` an `AttemptOutcome` value (`"solved"`, ...), `detail` a
  string (the judging's) that encodes as UTF-8 (no lone surrogate), and `read_params` (M1254A, ADJ254-M1-D1 = A1) an
  object holding the settings of the trip's `RuneParams` that its answer was judged with, the fields
  `OUTCOME_READ_FIELDS` in that order: the ones in seconds finite numbers above 0 (written from a float, so `4.0`, and
  read back as floats), the others integers above 0, `outcome_spot_px` at least 0. A replay uses them; a `case.json`
  without one of these keys or settings is not read.
- `minimap/`: the minimap pictures in time order, the window's first and then the look's, a frames folder (above)
  written from RGB, so loaded with `rgb=True`; it is there even when there was no picture (a `stamps.csv` with only its
  header).
- `panel_frame.png`: the full frame taken when the window was over, cut to the panel's box plus `PANEL_MARGIN_PX` on
  each side (`cut_to_panel`; the rest of the monitor is not the game's picture and is never written), from BGR; only when
  there is one.
- `expected.txt`: only a person or `blind_labels score` (H191) writes it: one line, `solved` or `failed`, with or without a
  line end (`\\n` or `\\r\\n`). No file means the case is not labelled yet. `arrows.txt` beside it, also `score`'s, holds
  the four arrow names of the label; nothing here reads it.

`save_outcome_case` checks its values, refuses a folder that exists and is not empty (so no case is overwritten), and
writes `minimap/`, then `panel_frame.png`, then `case.json` last (to `case.json.tmp`, renamed when complete). A folder is a
case only when it holds `case.json`, so a save that stops part way (a write error, or the process dying) leaves a
folder that `load_outcome_cases` does not take for a case, never a case with missing parts. `load_outcome_cases`
checks every key of every `case.json`, and a bad file anywhere is a `Failure` naming it (and the key or line), not a
case left out. A folder that holds an `expected.txt` but no `case.json` is a `Failure` naming the folder too: its label
would otherwise drop out unseen (a folder with no `expected.txt` is skipped, RUNE233-U20ADJ-D1 = B).
"""

import contextlib
import json
import math
import os
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from numbers import Integral
from pathlib import Path
from typing import TYPE_CHECKING, BinaryIO

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.rune_params import OUTCOME_READ_FIELDS, RuneParams

if TYPE_CHECKING:  # solve.py imports the input layer and the detectors; saving a case needs none of them
    from src.rune_solver.solve import Judged

STAMPS_FILE = "stamps.csv"
STAMPS_HEADER = "index,t_ns"
_INTEGER = re.compile(r"-?[0-9]+")

CASE_FILE = "case.json"
CASE_KEYS = ("rune_pos", "panel_xyxy", "t_keys_done_ns", "t_space_ns", "t_panel_ns", "first_clear", "dots", "read_as",
             "detail", "read_params")
EXPECTED_FILE = "expected.txt"
EXPECTED_LABELS = ("solved", "failed")
MINIMAP_DIR = "minimap"
PANEL_FILE = "panel_frame.png"
PANEL_PICTURE_FILE = "panel.png"  # these two lie beside the case, in the round's folder
PANEL_INFO_FILE = "panel.json"
PANEL_MARGIN_PX = 40  # DES-B5a 2.8: how much of a full frame around the panel's box may be kept
_OUTCOMES = frozenset(outcome.value for outcome in AttemptOutcome)
_READ_PARAM_KINDS = {name: type(getattr(RuneParams(), name)) for name in OUTCOME_READ_FIELDS}  # float or int


def _png_name(index: int) -> str:
    return f"{index:05d}.png"


def write_png(path: Path, frame: np.ndarray, rgb: bool) -> Result[None, str]:
    """Write `frame` to `path` through its `.tmp` name, so no half-written file ever has the name `path`."""
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3
            or frame.size == 0):
        shape = getattr(frame, "shape", None)
        return Failure(f"cannot write {path}: a frame must be a uint8 height x width x 3 array, "
                       f"got {getattr(frame, 'dtype', type(frame).__name__)} {shape}")
    ok, encoded = cv2.imencode(".png", cv2.cvtColor(frame, cv2.COLOR_RGB2BGR) if rgb else np.ascontiguousarray(frame))
    if not ok:
        return Failure(f"cannot encode {path} as PNG")
    partial = path.with_name(path.name + ".tmp")
    try:
        partial.write_bytes(encoded.tobytes())
        os.replace(partial, path)
    except OSError as error:
        with contextlib.suppress(OSError):
            partial.unlink(missing_ok=True)
        return Failure(f"cannot write {path}: {error}")
    return Success(None)


class FrameAppender:
    """`save_frames`' layout written one frame at a time (see the module docstring). Make one with `open`.

    `count` is the number of frames appended so far. One thread appends; nothing here is locked.
    """

    def __init__(self, directory: Path, rgb: bool, stamps: BinaryIO) -> None:
        self._directory = directory
        self._rgb = rgb
        self._stamps: BinaryIO | None = stamps
        self.count = 0

    @classmethod
    def open(cls, directory: Path, rgb: bool) -> Result["FrameAppender", str]:
        """Make `directory` (and its parents) and write the `stamps.csv` header. `Failure` if the path is a file, is a
        folder that is not empty, or cannot be made."""
        directory = Path(directory)
        stamps: BinaryIO | None = None
        try:
            if directory.exists() and not directory.is_dir():
                return Failure(f"cannot save frames in {directory}: it is a file, not a folder")
            if directory.is_dir() and any(directory.iterdir()):
                return Failure(f"cannot save frames in {directory}: the folder is not empty")
            directory.mkdir(parents=True, exist_ok=True)
            stamps = (directory / STAMPS_FILE).open("xb")
            stamps.write((STAMPS_HEADER + "\n").encode("ascii"))
            stamps.flush()
        except OSError as error:
            if stamps is not None:
                with contextlib.suppress(OSError):
                    stamps.close()
            return Failure(f"cannot create {directory / STAMPS_FILE}: {error}")
        return Success(cls(directory, rgb, stamps))

    def append(self, frame: np.ndarray, t_ns: int) -> Result[Path, str]:
        """Write the next frame's PNG and then its stamp line; `Success` holds the PNG's path."""
        path = self._directory / _png_name(self.count)
        if self._stamps is None:
            return Failure(f"cannot write {path}: the appender for {self._directory} is closed")
        if isinstance(t_ns, bool) or not isinstance(t_ns, Integral):
            return Failure(f"cannot write {path}: the stamp must be an integer, got {t_ns!r}")
        png = write_png(path, frame, self._rgb)
        if not is_successful(png):
            return Failure(png.failure())
        stamps_path = self._directory / STAMPS_FILE
        try:
            self._stamps.write(f"{self.count},{int(t_ns)}\n".encode("ascii"))
            self._stamps.flush()
        except OSError as error:
            self.close()  # the file may end in half a line
            return Failure(f"cannot write {stamps_path}: {error}")
        self.count += 1
        return Success(path)

    def close(self) -> None:
        """Close `stamps.csv`. Safe to call again; `append` after it is a `Failure`."""
        stamps, self._stamps = self._stamps, None
        if stamps is not None:
            with contextlib.suppress(OSError):
                stamps.close()


def save_frames(directory: Path, frames: Sequence[tuple[np.ndarray, int]], rgb: bool) -> Result[Path, str]:
    """Write `frames` (`(frame, t_ns)` pairs) into a new folder, `NNNNN.png` and `stamps.csv`; `Success` holds the
    folder. The folder and its parents are made; an existing non-empty folder or a write error is a `Failure` naming the
    path. A write error leaves the frames written before it."""
    opened = FrameAppender.open(directory, rgb)
    if not is_successful(opened):
        return Failure(opened.failure())
    appender = opened.unwrap()
    try:
        for frame, t_ns in frames:
            written = appender.append(frame, t_ns)
            if not is_successful(written):
                return Failure(written.failure())
    finally:
        appender.close()
    return Success(Path(directory))


def _read_png(path: Path) -> Result[np.ndarray, str]:
    try:
        data = np.fromfile(path, dtype=np.uint8)
    except OSError as error:
        return Failure(f"cannot read {path}: {error}")
    if data.size == 0:
        return Failure(f"empty image file: {path}")
    try:
        frame = cv2.imdecode(data, cv2.IMREAD_COLOR)
    except cv2.error as error:
        return Failure(f"unreadable image: {path}: {error}")
    if frame is None:
        return Failure(f"unreadable image: {path}")
    return Success(frame)


def load_frames(directory: Path, rgb: bool) -> Result[tuple[tuple[np.ndarray, int], ...], str]:
    """Read a folder `save_frames` or `FrameAppender` wrote: the `(frame, t_ns)` pairs in `stamps.csv` order, as RGB if
    `rgb` else BGR. A `Failure` names the file (and the `stamps.csv` line) that cannot be read."""
    directory = Path(directory)
    stamps_path = directory / STAMPS_FILE
    if not directory.is_dir():
        return Failure(f"frames folder not found: {directory}")
    try:
        text = stamps_path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return Failure(f"cannot read {stamps_path}: {error}")
    lines = text.splitlines()
    if not lines or lines[0] != STAMPS_HEADER:
        return Failure(f"{stamps_path} line 1: expected the header {STAMPS_HEADER!r}, got {lines[0] if lines else ''!r}")
    frames: list[tuple[np.ndarray, int]] = []
    for number, line in enumerate(lines[1:], start=2):
        fields = line.split(",")
        if len(fields) != 2 or not all(_INTEGER.fullmatch(field) for field in fields):
            return Failure(f"{stamps_path} line {number}: expected two integers 'index,t_ns', got {line!r}")
        png = directory / _png_name(int(fields[0]))
        if not png.is_file():
            return Failure(f"{stamps_path} line {number} names {png}, which is missing")
        image = _read_png(png)
        if not is_successful(image):
            return Failure(image.failure())
        frame = image.unwrap()
        frames.append((cv2.cvtColor(frame, cv2.COLOR_BGR2RGB) if rgb else frame, int(fields[1])))
    return Success(tuple(frames))


@dataclass(frozen=True)
class OutcomeCase:
    name: str  # the case folder's path relative to the root, with `/` (any depth, N4 Q12); "." for the root itself
    rune_pos: tuple[int, int]
    panel_xyxy: tuple[int, int, int, int]
    t_keys_done_ns: int
    t_space_ns: int | None
    t_panel_ns: int | None  # Space → panel time for C22 step M (N4 B21)
    minimaps: tuple[tuple[np.ndarray, int], ...]  # RGB; from index `first_clear` on she stands clear of the rune
    first_clear: int
    dots: tuple[tuple[int, int] | None, ...]  # her dot in each picture from `first_clear` on
    panel_frame: np.ndarray | None  # BGR, the panel's part of the full frame (`cut_to_panel`)
    read_as: str  # the outcome the judging gave at the time ("solved", ...)
    detail: str  # the judging's detail at the time (C22 step O reports a wrong case with its read_as and detail)
    expected: str | None  # expected.txt: "solved" or "failed"; None = not labelled yet
    read_params: dict[str, int | float]  # the settings the trip judged with, `OUTCOME_READ_FIELDS` order


def cut_to_panel(full_frame: np.ndarray, panel_xyxy: tuple[int, int, int, int]) -> np.ndarray:
    """The only part of a full frame that may be written to disk (design 2.4, privacy): the rune panel's box and
    `PANEL_MARGIN_PX` around it, as far as the frame goes."""
    x1, y1, x2, y2 = panel_xyxy
    margin = PANEL_MARGIN_PX
    return full_frame[max(0, y1 - margin):max(0, y2 + margin), max(0, x1 - margin):max(0, x2 + margin)]


def save_panel(folder: Path, picture: np.ndarray, panel_xyxy: tuple[int, int, int, int], t_ns: int,
               read: tuple[str, ...], pressed: tuple[str, ...] | None) -> Result[None, str]:
    """Write `panel.png` and then `panel.json` into a round's `folder`, which is made (layout in the module docstring).
    `picture` is already cut (`cut_to_panel`). A `Failure` names the file."""
    info = folder / PANEL_INFO_FILE
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return Failure(f"cannot create {folder}: {error}")
    written = write_png(folder / PANEL_PICTURE_FILE, picture, rgb=False)
    if not is_successful(written):
        return written
    try:
        info.write_text(json.dumps({"panel_xyxy": [int(v) for v in panel_xyxy], "t_ns": int(t_ns), "read": list(read),
                                    "pressed": None if pressed is None else list(pressed)}) + "\n", encoding="utf-8")
    except OSError as error:
        return Failure(f"cannot write {info}: {error}")
    return Success(None)


def _is_int(value: object) -> bool:
    return isinstance(value, Integral) and not isinstance(value, bool)


def _are_ints(value: object, size: int) -> bool:
    return isinstance(value, (list, tuple)) and len(value) == size and all(_is_int(v) for v in value)


_NO_READ_PARAMS = (f": it holds the settings the trip judged with ({', '.join(OUTCOME_READ_FIELDS)}), so this "
                   "case was saved before cases recorded their settings and cannot be replayed")


def _case_problem(case: Mapping[str, object]) -> str:
    """'' when `case` has exactly `CASE_KEYS` with the types of the module docstring, else the problem, naming the key.
    Lists and tuples are both taken (`case.json` holds lists, a caller passes tuples)."""
    for key in CASE_KEYS:
        if key not in case:
            return f"missing key {key!r}" + (_NO_READ_PARAMS if key == "read_params" else "")
    for key in case:
        if key not in CASE_KEYS:
            return f"unexpected key {key!r}"
    for key, size in (("rune_pos", 2), ("panel_xyxy", 4)):
        value = case[key]
        if not _are_ints(value, size):
            return f"key {key!r} must be {size} integers, got {value!r}"
    if not _is_int(case["t_keys_done_ns"]):
        return f"key 't_keys_done_ns' must be an integer, got {case['t_keys_done_ns']!r}"
    for key in ("t_space_ns", "t_panel_ns"):
        if case[key] is not None and not _is_int(case[key]):
            return f"key {key!r} must be an integer or null, got {case[key]!r}"
    first_clear, dots = case["first_clear"], case["dots"]
    if not isinstance(first_clear, Integral) or isinstance(first_clear, bool) or first_clear < 0:
        return f"key 'first_clear' must be an integer of at least 0, got {first_clear!r}"
    if not isinstance(dots, (list, tuple)):
        return f"key 'dots' must be a list, got {dots!r}"
    for index, dot in enumerate(dots):
        if dot is not None and not _are_ints(dot, 2):
            return f"key 'dots' entry {index} must be 2 integers or null, got {dot!r}"
    read_as = case["read_as"]
    if not isinstance(read_as, str) or read_as not in _OUTCOMES:
        return f"key 'read_as' must be one of {', '.join(sorted(_OUTCOMES))}, got {read_as!r}"
    detail = case["detail"]
    if not isinstance(detail, str):
        return f"key 'detail' must be a string, got {detail!r}"
    try:
        detail.encode("utf-8")
    except UnicodeEncodeError:  # a lone surrogate: `case.json` is UTF-8 and could not hold it
        return f"key 'detail' must be text that encodes as UTF-8, got {detail!r}"
    return _read_params_problem(case["read_params"])


def _read_params_problem(value: object) -> str:
    """'' when `value` is an object with exactly the `OUTCOME_READ_FIELDS`, each with the type and limit of the module
    docstring, else the problem, naming 'read_params' and the field."""
    if not isinstance(value, Mapping):
        return f"key 'read_params' must be an object with the fields {', '.join(OUTCOME_READ_FIELDS)}, got {value!r}"
    fields: Mapping[str, object] = value
    for name in OUTCOME_READ_FIELDS:
        if name not in fields:
            return f"key 'read_params' is missing the field {name!r}"
    for name in fields:
        if name not in OUTCOME_READ_FIELDS:
            return f"key 'read_params' has the unexpected field {name!r}"
    for name, kind in _READ_PARAM_KINDS.items():
        got = fields[name]
        if kind is int:
            least = 0 if name == "outcome_spot_px" else 1
            if not (isinstance(got, Integral) and not isinstance(got, bool) and not got < least):
                return f"key 'read_params' field {name!r} must be an integer of at least {least}, got {got!r}"
            continue
        try:
            number = float(got) if isinstance(got, (int, float)) and not isinstance(got, bool) else math.nan
        except OverflowError:  # a whole number too big for a float
            number = math.nan
        if not (math.isfinite(number) and number > 0):
            return f"key 'read_params' field {name!r} must be a finite number above 0, got {got!r}"
    return ""


def _looks_problem(first_clear: int, dots: Sequence[object], pictures: int) -> str:
    """'' when every picture from `first_clear` on has its entry in `dots`, else the problem."""
    if first_clear + len(dots) == pictures:
        return ""
    return (f"keys 'first_clear' ({first_clear}) and 'dots' ({len(dots)} entries) do not fit the {pictures} pictures in "
            f"{MINIMAP_DIR}/")


def _optional_int(value: int | None) -> int | None:
    return None if value is None else int(value)


def save_outcome_case(directory: Path, rune_pos: tuple[int, int], panel_xyxy: tuple[int, int, int, int],
                      t_keys_done_ns: int, t_space_ns: int | None, t_panel_ns: int | None,
                      judged: Judged, params: RuneParams) -> Result[Path, str]:
    """Write one outcome case into a new folder (layout in the module docstring); `Success` holds the folder.

    The folder and its parents are made. A value `case.json` could not hold, or a folder that exists and is not empty,
    is a `Failure` before anything is written; a write error is a `Failure` naming the path, and leaves a folder with
    no `case.json` (not a case). Never writes `expected.txt` (a person does, C22). Of `judged.panel_frame`, the whole
    monitor, only the panel's part is written (`cut_to_panel`). `params` is the `RuneParams` the trip judged with: only its
    `OUTCOME_READ_FIELDS` are written, as `read_params`."""
    directory = Path(directory)
    case_path = directory / CASE_FILE
    case = {"rune_pos": rune_pos, "panel_xyxy": panel_xyxy, "t_keys_done_ns": t_keys_done_ns,
            "t_space_ns": t_space_ns, "t_panel_ns": t_panel_ns, "first_clear": judged.first_clear, "dots": judged.dots,
            "read_as": judged.outcome, "detail": judged.detail,
            "read_params": {name: getattr(params, name) for name in OUTCOME_READ_FIELDS}}
    problem = _case_problem(case) or _looks_problem(judged.first_clear, judged.dots, len(judged.minimaps))
    if problem:
        return Failure(f"cannot write {case_path}: {problem}")
    try:
        if directory.exists() and not directory.is_dir():
            return Failure(f"cannot save an outcome case in {directory}: it is a file, not a folder")
        if directory.is_dir() and any(directory.iterdir()):
            return Failure(f"cannot save an outcome case in {directory}: the folder is not empty")
        directory.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        return Failure(f"cannot create {directory}: {error}")
    minimaps = save_frames(directory / MINIMAP_DIR, judged.minimaps, rgb=True)
    if not is_successful(minimaps):
        return Failure(minimaps.failure())
    if judged.panel_frame is not None:
        panel = write_png(directory / PANEL_FILE, cut_to_panel(judged.panel_frame[0], panel_xyxy), rgb=False)
        if not is_successful(panel):
            return Failure(panel.failure())
    written = {"rune_pos": [int(v) for v in rune_pos], "panel_xyxy": [int(v) for v in panel_xyxy],
               "t_keys_done_ns": int(t_keys_done_ns), "t_space_ns": _optional_int(t_space_ns),
               "t_panel_ns": _optional_int(t_panel_ns), "first_clear": int(judged.first_clear),
               "dots": [None if dot is None else [int(v) for v in dot] for dot in judged.dots],
               "read_as": AttemptOutcome(judged.outcome).value, "detail": judged.detail,
               "read_params": {name: _READ_PARAM_KINDS[name](getattr(params, name)) for name in OUTCOME_READ_FIELDS}}
    partial = case_path.with_name(CASE_FILE + ".tmp")
    try:
        partial.write_bytes((json.dumps(written, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        os.replace(partial, case_path)
    except OSError as error:
        with contextlib.suppress(OSError):
            partial.unlink(missing_ok=True)
        return Failure(f"cannot write {case_path}: {error}")
    return Success(directory)


def _read_expected(path: Path) -> Result[str | None, str]:
    if not path.exists():
        return Success(None)
    try:
        text = path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return Failure(f"cannot read {path}: {error}")
    label = text.removesuffix("\n").removesuffix("\r") if text.endswith("\n") else text
    if label not in EXPECTED_LABELS:
        return Failure(f"{path}: expected one line, 'solved' or 'failed', got {text!r}")
    return Success(label)


def _load_case(root: Path, folder: Path) -> Result[OutcomeCase, str]:
    case_path = folder / CASE_FILE
    try:
        text = case_path.read_bytes().decode("utf-8")
    except (OSError, UnicodeDecodeError) as error:
        return Failure(f"cannot read {case_path}: {error}")
    try:
        case = json.loads(text)
    except json.JSONDecodeError as error:
        return Failure(f"{case_path} line {error.lineno}: not valid JSON: {error.msg}")
    except (ValueError, RecursionError) as error:  # an integer too long to convert, or nesting too deep
        return Failure(f"{case_path}: not valid JSON: {error}")
    if not isinstance(case, dict):
        return Failure(f"{case_path}: expected a JSON object with the keys {', '.join(CASE_KEYS)}")
    problem = _case_problem(case)
    if problem:
        return Failure(f"{case_path}: {problem}")
    expected = _read_expected(folder / EXPECTED_FILE)
    if not is_successful(expected):
        return Failure(expected.failure())
    minimaps = load_frames(folder / MINIMAP_DIR, rgb=True)
    if not is_successful(minimaps):
        return Failure(minimaps.failure())
    problem = _looks_problem(case["first_clear"], case["dots"], len(minimaps.unwrap()))
    if problem:
        return Failure(f"{case_path}: {problem}")
    panel_frame: np.ndarray | None = None
    if (folder / PANEL_FILE).exists():
        panel = _read_png(folder / PANEL_FILE)
        if not is_successful(panel):
            return Failure(panel.failure())
        panel_frame = panel.unwrap()
    return Success(OutcomeCase(
        name=folder.relative_to(root).as_posix(), rune_pos=tuple(case["rune_pos"]),
        panel_xyxy=tuple(case["panel_xyxy"]), t_keys_done_ns=case["t_keys_done_ns"], t_space_ns=case["t_space_ns"],
        t_panel_ns=case["t_panel_ns"], minimaps=minimaps.unwrap(), first_clear=case["first_clear"],
        dots=tuple(None if dot is None else tuple(dot) for dot in case["dots"]), panel_frame=panel_frame,
        read_as=case["read_as"],
        detail=case["detail"], expected=expected.unwrap(),
        read_params={name: _READ_PARAM_KINDS[name](case["read_params"][name]) for name in OUTCOME_READ_FIELDS}))


def load_outcome_cases(root: Path) -> Result[tuple[OutcomeCase, ...], str]:
    """Every folder at any depth under `root` (`root` too) that holds a `case.json`, sorted by its path relative to
    `root` (folder by folder, so a trip's cases stay together). A `Failure` names the file and the bad key or line; one
    bad case fails the whole load, so no case is left out unseen. A folder that holds an `expected.txt` but no
    `case.json` is a `Failure` naming the folder (RUNE233-U20ADJ-D1 = B): a label a person gave is never dropped unseen
    (a save cut part way, or the label put in the wrong folder). One with no `expected.txt` is skipped."""
    root = Path(root)
    if not root.is_dir():
        return Failure(f"outcome cases folder not found: {root}")
    try:
        case_folders = {path.parent for path in root.rglob(CASE_FILE, case_sensitive=True)}
        labelled = [path.parent for path in root.rglob(EXPECTED_FILE) if path.is_file()]
    except OSError as error:
        return Failure(f"cannot search {root} for outcome cases: {error}")
    for folder in sorted(labelled, key=lambda folder: folder.relative_to(root).parts):
        if folder not in case_folders:
            return Failure(f"{folder}: labelled, but not a whole outcome case (it holds {EXPECTED_FILE} but no "
                           f"{CASE_FILE}): its save was cut part way, or the label is in the wrong folder")
    folders = sorted(case_folders, key=lambda folder: folder.relative_to(root).parts)
    cases: list[OutcomeCase] = []
    for folder in folders:
        case = _load_case(root, folder)
        if not is_successful(case):
            return Failure(case.failure())
        cases.append(case.unwrap())
    return Success(tuple(cases))
