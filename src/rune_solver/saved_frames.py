"""Saved frames (plan task C17, contract R7 "Saved frames and outcome cases"; `FrameAppender` is task C21's).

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
"""

import contextlib
import os
import re
from collections.abc import Sequence
from numbers import Integral
from pathlib import Path
from typing import BinaryIO

import cv2
import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

STAMPS_FILE = "stamps.csv"
STAMPS_HEADER = "index,t_ns"
_INTEGER = re.compile(r"-?[0-9]+")


def _png_name(index: int) -> str:
    return f"{index:05d}.png"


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
        if not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3 or frame.shape[2] != 3:
            shape = getattr(frame, "shape", None)
            return Failure(f"cannot write {path}: a frame must be a uint8 height x width x 3 array, "
                           f"got {getattr(frame, 'dtype', type(frame).__name__)} {shape}")
        if isinstance(t_ns, bool) or not isinstance(t_ns, Integral):
            return Failure(f"cannot write {path}: the stamp must be an integer, got {t_ns!r}")
        bgr = cv2.cvtColor(frame, cv2.COLOR_RGB2BGR) if self._rgb else np.ascontiguousarray(frame)
        ok, encoded = cv2.imencode(".png", bgr)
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
