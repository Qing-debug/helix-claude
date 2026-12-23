"""The recorder of the game pictures (B1a U4, spec 2.8): `PictureWriter`, `PictureRecorder`, `load_pictures`,
`load_expects`, `full_pace_hours` and `python -m src.screen.record export`.

The pictures come from a `HudWatch` fed through `step` (the ones of `hud_pictures.py` pasted into a black monitor), or
are made by hand: a tiny `GameCut` where only the stamps and the files matter. Free space is faked. A test that waits
does so for an event, for at most `PATIENCE_S`.
"""
from __future__ import annotations

import hashlib
import json
import struct
import threading
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import hud_pictures as hud
import numpy as np
import pytest
from returns.pipeline import is_successful

import src.screen.record as record
from src.route.runtime import SharedFrame
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import (ExpectCall, PictureRecorder, PictureWriter, full_pace_hours, load_expects,
                               load_pictures)
from src.screen.types import ScreenFrame
from src.screen.watch import HudWatch
from src.screen.windows import GameCut, WindowLook

LAYOUT = load_layout(DEFAULT_LAYOUT).unwrap()
S = 1_000_000_000
GB = 2**30
AT = (443, 228)                      # the game's top left in the monitor
MOVED = (300, 200)
SMALL = 33                           # rows from there to the minimap's top
PATIENCE_S = 10.0
EXACT = [(24, 729, 64, 748), (589, 709, 786, 756), (0, 757, 1366, 768), (325, 729, 579, 752)]      # spec 2.8, game px
SAME_FIELDS = ("t_ns", "minimap_seen", "hud_seen", "hp", "mp", "exp", "level", "exp_points", "dead")


def monitor(game, at=AT):
    screen = np.zeros((1080, 1920, 3), np.uint8)
    x, y = at
    screen[y:y + 768, x:x + 1366] = game
    return screen


def frame(game, t_ns, *, at=AT, dy: int | None = SMALL):
    """`dy=None`: the minimap was not found in it."""
    game = hud.picture(game) if isinstance(game, str) else game
    box = None if dy is None else (at[0] + 12, at[1] + dy, at[0] + 202, at[1] + dy + 120)
    return ScreenFrame(monitor(game, at), t_ns, box)


def new_watch(windows: Any = None) -> HudWatch:
    return HudWatch(SharedFrame(), LAYOUT, windows=windows, on_state=lambda _: None, beat=lambda: None,
                    on_error=lambda _: None)


def tiny(t_ns, anchored=True, shade=0) -> GameCut:
    """A cut too small to hold any exact box: for what concerns stamps and files only."""
    return GameCut(bgr=np.full((48, 64, 3), shade, np.uint8), t_ns=t_ns, origin=(0, 0), game_y=0, minimap_box=None,
                   anchored=anchored)


@pytest.fixture
def space(monkeypatch):
    """The free bytes of the drive, as the writer sees them; a test changes `space["free"]`."""
    free = {"free": 100 * GB}
    monkeypatch.setattr(record, "_free_bytes", lambda _: free["free"])
    return free


@pytest.fixture
def lines() -> list[str]:
    return []


def opened(out: Path, lines: list[str]) -> PictureWriter:
    writer = PictureWriter(out, lines.append)
    assert is_successful(writer.open())
    return writer


def written(out: Path, lines: list[str], cuts) -> PictureWriter:
    writer = opened(out, lines)
    for cut in cuts:
        writer.add(cut)
    writer.close()
    return writer


def seconds(folder: Path) -> list[float]:
    return [picture.t_ns / S for picture in load_pictures(folder)]


def segments(folder: Path) -> list[str]:
    return sorted(path.name for path in folder.glob("seg-*.hxp"))


def session(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))


def raw_records(path: Path) -> list[tuple[dict, list[bytes]]]:
    """The file as spec 2.8 words it, read without the module under test."""
    data, at, records = path.read_bytes(), 0, []
    while at < len(data):
        assert data[at:at + 4] == b"HXP1"
        (length,) = struct.unpack("<I", data[at + 4:at + 8])
        header = json.loads(data[at + 8:at + 8 + length])
        at += 8 + length
        blobs = []
        for blob in header["blobs"]:
            blobs.append(data[at:at + blob["bytes"]])
            at += blob["bytes"]
        records.append((header, blobs))
    return records


def noise_cut(t_ns=5 * S) -> GameCut:
    """A cut as the watch makes it, with noise all over: JPEG cannot keep a pixel of that."""
    bgr = np.random.default_rng(1).integers(0, 256, (799, 1366, 3), np.uint8)
    return GameCut(bgr=bgr, t_ns=t_ns, origin=AT, game_y=31, minimap_box=(12, 64, 202, 184), anchored=True)


# --- the files (spec 2.8) ---------------------------------------------------------------------------------------------

def test_a_record_holds_the_picture_and_the_parts_read_exactly(tmp_path, lines, space):
    cut = noise_cut()
    written(tmp_path, lines, [cut])
    [(header, blobs)] = raw_records(tmp_path / "seg-000001.hxp")
    assert (header["t_ns"], header["origin"], header["size"]) == (5 * S, list(AT), [1366, 799])
    assert (header["game_y"], header["minimap_box"], header["anchored"]) == (31, [12, 64, 202, 184], True)
    assert [(blob["box"], blob["codec"]) for blob in header["blobs"]][0] == ([0, 0, 1366, 799], "jpg")
    parts = [(x1, y1 + 31, x2, y2 + 31) for x1, y1, x2, y2 in EXACT] + [(2, 54, 212, 194), (0, 0, 1366, 31)]
    assert sorted(tuple(blob["box"]) for blob in header["blobs"][1:]) == sorted(parts)
    assert {blob["codec"] for blob in header["blobs"][1:]} == {"png"}
    assert blobs[0] == cv2.imencode(".jpg", cut.bgr, [cv2.IMWRITE_JPEG_QUALITY, 70])[1].tobytes()
    [picture] = load_pictures(tmp_path)
    assert (picture.t_ns, picture.minimap_box, picture.bgr.shape) == (5 * S, (12, 64, 202, 184), (799, 1366, 3))
    for x1, y1, x2, y2 in parts:
        assert np.array_equal(picture.bgr[y1:y2, x1:x2], cut.bgr[y1:y2, x1:x2]), (x1, y1, x2, y2)
    assert not np.array_equal(picture.bgr, cut.bgr)


@pytest.mark.parametrize("minimap, part", [((4, 5, 194, 125), [0, 0, 204, 135]),
                                           ((1200, 700, 1362, 795), [1190, 690, 1366, 799])])
def test_the_parts_end_at_the_edge_of_the_picture(tmp_path, lines, space, minimap, part):
    written(tmp_path, lines, [replace(noise_cut(), minimap_box=minimap)])
    [(header, _)] = raw_records(tmp_path / "seg-000001.hxp")
    assert part in [blob["box"] for blob in header["blobs"]]
    assert len(list(load_pictures(tmp_path))) == 1


def test_round_trip_states_equal(tmp_path, lines, space):
    """The same numbers are read from the saved pictures as from the live ones."""
    names = ["wb-00000", "wb-00000", "wb-00001", "wb-00002", "wb-00073", "wb-00117", "wb-00864", "wb-00000"]
    watch, writer = new_watch(), opened(tmp_path, lines)
    states, origins = [], []
    for n, name in enumerate(names):
        state = watch.step(frame(name, n * S // 5, dy=None if n == 3 else SMALL))
        cut = watch.cut()
        assert cut is not None
        writer.add(cut)
        states.append(state)
        origins.append(cut.origin)
    writer.close()
    replayed = new_watch()
    pictures = list(load_pictures(tmp_path))
    assert len(pictures) == len(states)
    for picture, state, (x, y) in zip(pictures, states, origins):
        again = replayed.step(picture)
        for name in SAME_FIELDS:
            assert getattr(again, name) == getattr(state, name), (name, state.t_ns)
        x1, y1, x2, y2 = state.game_box
        assert again.game_box == (x1 - x, y1 - y, x2 - x, y2 - y)
    assert len({(s.hp, s.exp_points, s.level) for s in states}) >= 4


def test_a_new_segment_every_60_s(tmp_path, lines, space):
    written(tmp_path, lines, [tiny(n * S) for n in range(150)])
    assert segments(tmp_path) == ["seg-000001.hxp", "seg-000002.hxp", "seg-000003.hxp"]
    assert [len(raw_records(tmp_path / name)) for name in segments(tmp_path)] == [60, 60, 30]
    assert seconds(tmp_path) == list(range(150))
    assert lines == []


def test_the_run_folder_and_its_pictures_folder_both_load(tmp_path, lines, space):
    written(tmp_path / "run" / "pictures", lines, [tiny(S)])
    assert seconds(tmp_path / "run") == seconds(tmp_path / "run" / "pictures") == [1]


def test_a_folder_that_is_not_there_is_an_error(tmp_path):
    with pytest.raises(FileNotFoundError):
        list(load_pictures(tmp_path / "nothing"))


def test_session_json_at_the_start_and_at_the_end(tmp_path, lines, space):
    writer = opened(tmp_path, lines)
    at_start = session(tmp_path)
    assert (at_start["format"], at_start["screen_period_s"]) == (1, None)
    assert at_start["layout"].endswith("gms_hud.json") and len(at_start["layout_sha256"]) == 64
    assert at_start["started"] and "ended" not in at_start
    writer.add(tiny(S))
    writer.close()
    writer.close("too late")                                  # a second call does nothing
    at_end = session(tmp_path)
    assert "error" not in at_end and at_end["layout_sha256"] == hashlib.sha256(DEFAULT_LAYOUT.read_bytes()).hexdigest()
    assert at_end["ended"] and (at_end["pictures"], at_end["left_out_covered"], at_end["expects"]) == (1, 0, 0)
    assert at_end["short_mode"] == [] and at_end["layout_sha256"] == at_start["layout_sha256"]


@pytest.mark.parametrize("cut_to", [3, 30, -1])
def test_cut_off_last_record_is_skipped(tmp_path, lines, space, capsys, cut_to):
    """A crash in the middle of the last write: the length is not whole, the header is not, the last blob is not."""
    written(tmp_path, lines, [tiny(n * S) for n in range(3)])
    path = tmp_path / "seg-000001.hxp"
    data = path.read_bytes()
    last = data.rindex(b"HXP1")
    path.write_bytes(data[:last + cut_to] if cut_to > 0 else data[:cut_to])
    assert seconds(tmp_path) == [0, 1]
    assert capsys.readouterr().err.count("cut off") == 1
    assert full_pace_hours(tmp_path) == 0


def test_other_bytes_where_a_record_should_begin_end_the_file(tmp_path, lines, space, capsys):
    written(tmp_path, lines, [tiny(n * S) for n in range(3)])
    path = tmp_path / "seg-000001.hxp"
    data = bytearray(path.read_bytes())
    at = data.index(b"HXP1", 4)
    data[at:at + 4] = b"HXP2"
    path.write_bytes(data)
    assert seconds(tmp_path) == [0]
    assert capsys.readouterr().err.count("cut off") == 1


@pytest.mark.parametrize("name", ["seg-000004.hxp", "session.json", "expects.jsonl"])
def test_a_folder_with_any_part_of_a_recording_is_refused(tmp_path, lines, space, name):
    (tmp_path / name).write_bytes(b"keep")
    assert "already holds a recording" in PictureWriter(tmp_path, lines.append).open().failure()
    assert [(path.name, path.read_bytes()) for path in tmp_path.iterdir()] == [(name, b"keep")]


def test_never_writes_over_a_segment(tmp_path, lines, space):
    writer = opened(tmp_path, lines)
    (tmp_path / "seg-000001.hxp").write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        writer.add(tiny(0))
    assert (tmp_path / "seg-000001.hxp").read_bytes() == b"keep"


def test_zeros_at_the_end_count_as_cut_off(tmp_path, lines, space, capsys):
    """After a power cut a file can have its length and not its content."""
    written(tmp_path, lines, [tiny(n * S) for n in range(3)])
    path = tmp_path / "seg-000001.hxp"
    data = path.read_bytes()
    last = data.rindex(b"HXP1")
    path.write_bytes(data[:last] + b"\0" * (len(data) - last))
    (tmp_path / "seg-000002.hxp").write_bytes(b"\0" * 100)
    assert seconds(tmp_path) == [0, 1]
    assert capsys.readouterr().err.count("cut off") == 1


def test_a_picture_that_cannot_be_decoded_is_left_out(tmp_path, lines, space, capsys):
    written(tmp_path, lines, [tiny(n * S) for n in range(3)])
    path = tmp_path / "seg-000001.hxp"
    data = bytearray(path.read_bytes())
    at = data.index(b"\xff\xd8", data.index(b"HXP1", 4))          # the second record's picture
    data[at:at + 100] = b"\0" * 100
    path.write_bytes(data)
    assert seconds(tmp_path) == [0, 2]
    assert capsys.readouterr().err.count("cannot be decoded") == 1


def test_a_picture_with_a_damaged_size_is_left_out(tmp_path, lines, space, capsys):
    """The JPEG header names a size OpenCV does not take. Two of them: still one line."""
    written(tmp_path, lines, [tiny(n * S) for n in range(3)])
    path = tmp_path / "seg-000001.hxp"
    data = bytearray(path.read_bytes())
    second = data.index(b"HXP1", 4)
    for start in (second, data.index(b"HXP1", second + 4)):
        at = data.index(b"\xff\xc0", start)                   # the JPEG's frame header: length, bits, height, width
        data[at + 5:at + 9] = b"\xff" * 4
    path.write_bytes(data)
    assert seconds(tmp_path) == [0]
    assert capsys.readouterr().err.count("cannot be decoded") == 1


# --- free space (spec 2.8, "What is kept") ----------------------------------------------------------------------------

@pytest.mark.slow
def test_low_space_keeps_60_s_and_all_older_full_pace(tmp_path, lines, space):
    writer = opened(tmp_path, lines)
    space["free"] = 4 * GB                                   # at least 4 GB: still the full pace
    for n in range(150):
        writer.add(tiny(n * S))
    assert lines == []
    space["free"] = 4 * GB - 1
    for n in range(150, 450):
        writer.add(tiny(n * S))
        kept = [header["t_ns"] // S for name in segments(tmp_path) for header, _ in raw_records(tmp_path / name)]
        assert kept[:150] == list(range(150))
        newest = list(range(max(150, n - 60), n + 1))
        assert kept[-len(newest):] == newest and len(kept) <= 150 + 90
    assert kept[150:] == list(range(360, 450))
    assert len(lines) == 1 and "60 s" in lines[0]
    space["free"] = 6 * GB - 1                               # not yet 6 GB again
    for n in range(450, 500):
        writer.add(tiny(n * S))
    assert seconds(tmp_path)[150] == 420
    space["free"] = 6 * GB
    for n in range(500, 700):
        writer.add(tiny(n * S))
    writer.close()
    kept = seconds(tmp_path)
    assert kept[:150] == list(range(150))
    assert kept[150:] == list(range(420, 700))                # the last short ones stay, and nothing is deleted any more
    assert len(lines) == 1                                   # one line when it begins, none when it ends
    assert session(tmp_path)["short_mode"] == [[150 * S, 500 * S]]


def test_free_space_is_looked_at_every_50_pictures(tmp_path, lines, space):
    writer = opened(tmp_path, lines)
    space["free"] = 0
    for n in range(50):
        writer.add(tiny(n * S))
    assert lines == []
    writer.add(tiny(50 * S))
    assert len(lines) == 1
    writer.close()


@pytest.mark.parametrize("free, short", [(6 * GB - 1, True), (6 * GB, False)])
def test_start_below_limit_is_short_mode(tmp_path, lines, space, free, short):
    space["free"] = free
    writer = opened(tmp_path, lines)
    assert len(lines) == short
    for n in range(40):
        writer.add(tiny(n * S))
    writer.close()
    assert [header["short"] for header, _ in raw_records(tmp_path / "seg-000001.hxp")][0] is short
    assert len(segments(tmp_path)) == (2 if short else 1)     # short segments are 30 s long
    assert session(tmp_path)["short_mode"] == ([[None, None]] if short else [])


def test_never_deletes_outside_its_folder(tmp_path, lines, space, monkeypatch):
    other = tmp_path / "other" / "pictures"
    written(other, lines, [tiny(n * S) for n in range(3)])
    out = tmp_path / "run" / "pictures"
    out.mkdir(parents=True)
    bystanders = [out / "notes.txt", out / "seg-old.txt", tmp_path / "run" / "session.json"]
    for path in bystanders:
        path.write_text("keep", encoding="utf-8")
    before = {path: path.read_bytes() for path in [*other.iterdir(), *bystanders]}
    deleted: list[Path] = []
    unlink = Path.unlink

    def spy(path, *args, **kwargs):
        deleted.append(path)
        unlink(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", spy)
    space["free"] = 0
    written(out, lines, [tiny(n * S) for n in range(300)])
    assert len(deleted) == 7 and all(path.parent == out and path.suffix == ".hxp" for path in deleted)
    assert {path: path.read_bytes() for path in before} == before


def test_a_segment_that_a_reader_holds_is_deleted_later(tmp_path, lines, space):
    """On Windows an open file cannot be deleted: the recording goes on and tries again."""
    space["free"] = 0
    writer = opened(tmp_path, lines)
    writer.add(tiny(0))
    with open(tmp_path / "seg-000001.hxp", "rb"):
        for n in range(1, 130):
            writer.add(tiny(n * S))
    for n in range(130, 160):
        writer.add(tiny(n * S))
    writer.close()
    assert segments(tmp_path) == ["seg-000004.hxp", "seg-000005.hxp", "seg-000006.hxp"]


def test_a_second_short_mode_leaves_what_the_first_one_kept(tmp_path, lines, space):
    space["free"] = 0
    writer = opened(tmp_path, lines)
    for n in range(300):
        if n in (50, 100):
            space["free"] = 100 * GB if n == 50 else 0
        writer.add(tiny(n * S))
    writer.close()
    assert segments(tmp_path) == [f"seg-{n:06d}.hxp" for n in (1, 2, 3, 8, 9, 10)]
    assert seconds(tmp_path) == [*range(100), *range(220, 300)]


def test_a_new_pace_begins_a_new_segment(tmp_path, lines, space):
    writer = opened(tmp_path, lines)
    space["free"] = 0
    for n in range(60):
        writer.add(tiny(n * S // 5))
    writer.close()
    assert [len(raw_records(tmp_path / name)) for name in segments(tmp_path)] == [50, 10]


def test_one_held_segment_does_not_keep_the_others(tmp_path, lines, space):
    """Else a reader that stays in one file turns the short mode off, and the drive fills up."""
    space["free"] = 0
    writer = opened(tmp_path, lines)
    writer.add(tiny(0))
    with open(tmp_path / "seg-000001.hxp", "rb"):
        for n in range(1, 300):
            writer.add(tiny(n * S))
        assert segments(tmp_path) == ["seg-000001.hxp", "seg-000008.hxp", "seg-000009.hxp", "seg-000010.hxp"]
        assert len(lines) == 1                 # one held segment is not worth a line
    writer.close()


def test_segments_that_all_stay_are_said_once(tmp_path, lines, space):
    """Else the only line says the newest 60 s are kept while every segment stays and the drive fills."""
    space["free"] = 0
    writer = opened(tmp_path, lines)
    readers = []
    for n in range(360):                       # short segments of 30 s, each held open as soon as it is there
        writer.add(tiny(n * S))
        if n % 30 == 0:
            readers.append(open(tmp_path / segments(tmp_path)[-1], "rb"))
        if n == 179:                           # six held: not said yet
            assert len(lines) == 1
    assert len(segments(tmp_path)) == 12
    assert len(lines) == 2 and "cannot be deleted" in lines[1]
    for reader in readers:
        reader.close()
    writer.close()


def test_the_free_space_is_the_drives_free_space(tmp_path, monkeypatch):
    asked = []
    monkeypatch.setattr(record.shutil, "disk_usage",
                        lambda path: asked.append(path) or SimpleNamespace(total=9 * GB, used=8 * GB, free=GB))
    assert record._free_bytes(tmp_path) == GB and asked == [tmp_path]


def test_a_segment_that_goes_while_the_recording_is_read_is_left_out(tmp_path, lines, space):
    """A recording that still runs in the short mode takes its oldest segment away under a reader."""
    written(tmp_path, lines, [tiny(n * 60 * S) for n in range(3)])
    pictures = load_pictures(tmp_path)
    assert next(pictures).t_ns == 0
    (tmp_path / "seg-000002.hxp").rename(tmp_path / "gone")
    assert [picture.t_ns for picture in pictures] == [120 * S]


# --- covered or moved game --------------------------------------------------------------------------------------------

def test_covered_only_10_s(tmp_path, lines, space):
    covered = {*range(5, 36), *range(41, 61)}
    written(tmp_path, lines, [tiny(n * S, anchored=n not in covered) for n in range(61)])
    assert seconds(tmp_path) == [*range(0, 16), *range(36, 52)]
    assert session(tmp_path)["left_out_covered"] == 29


# --- hours ------------------------------------------------------------------------------------------------------------

def test_full_pace_hours_leaves_gaps_out(tmp_path, lines, space, monkeypatch):
    monkeypatch.setattr(record, "FREE_CHECK_PICTURES", 1)
    writer = opened(tmp_path, lines)
    for tenths, anchored in [(0, True), (2, True), (4, True), (50, True), (52, True), (54, False), (56, True),
                             (58, True), (63, True), (69, True)]:
        writer.add(tiny(tenths * S // 10, anchored=anchored))
    full = 0.2 + 0.2 + 0.2 + 0.2 + 0.5          # not the gap of 4.6 s, the two beside the cover, the last of 0.6 s
    space["free"] = 0
    for tenths in (71, 73, 75):
        writer.add(tiny(tenths * S // 10))
    space["free"] = 100 * GB
    for tenths in (77, 79):
        writer.add(tiny(tenths * S // 10))
    writer.close()
    assert full_pace_hours(tmp_path) == pytest.approx((full + 0.2) / 3600)


def test_a_stamp_that_goes_back_takes_no_hours_away(tmp_path, lines, space):
    written(tmp_path, lines, [tiny(tenths * S // 10) for tenths in (100, 102, 50, 52)])
    assert full_pace_hours(tmp_path) == pytest.approx(0.4 / 3600)


# --- the expect calls -------------------------------------------------------------------------------------------------

def test_expects_round_trip(tmp_path, lines, space):
    space["free"] = 0                                        # the short mode never drops them
    watch, writer = new_watch(), opened(tmp_path, lines)
    watch.step(frame("wb-00000", S))
    before = time.perf_counter_ns()
    watch.expect("rune_panel", (AT[0] + 600, AT[1] + 300, AT[0] + 800, AT[1] + 360), 77 * S)
    watch.expect("rune_panel", (AT[0] + 601, AT[1] + 300, AT[0] + 800, AT[1] + 360), 78 * S)
    calls = watch.take_expects()
    for call in reversed(calls):                             # the reader sorts them
        writer.add_expect(call)
    writer.add_expect(ExpectCall(calls[1].t_ns + 1, "rune_panel", (np.int64(1), np.int64(2), np.int64(3), np.int64(4)),
                                 np.int64(79 * S)))          # the boxes of the models are numpy's numbers
    assert len(load_expects(tmp_path)) == 3                  # each one is on disk at once
    writer.close()
    loaded = load_expects(tmp_path)
    assert loaded[:2] == calls and loaded[2].box == (1, 2, 3, 4)
    assert loaded[0].box == (600, 331, 800, 391) and before <= loaded[0].t_ns <= loaded[1].t_ns
    assert session(tmp_path)["expects"] == 3


def test_a_cut_off_expects_line_is_left_out(tmp_path, lines, space, capsys):
    writer = opened(tmp_path, lines)
    call = ExpectCall(S, "rune_panel", (1, 2, 3, 4), 2 * S)
    writer.add_expect(call)
    with open(tmp_path / "expects.jsonl", "a", encoding="utf-8") as file:
        file.write('{"t_ns": 5, "ki')
    assert load_expects(tmp_path) == [call]
    assert "cut off" in capsys.readouterr().err


def test_no_expects_file_no_expects(tmp_path, lines, space):
    written(tmp_path, lines, [tiny(S)])
    assert load_expects(tmp_path) == []


def test_replayed_expect_box_lies_on_the_panel_after_a_move(tmp_path, lines, space):
    """The window moves after the call: the saved box is in the cut's px, so it still lies on the panel."""
    panel = (600, 300, 800, 360)                             # game px
    game = hud.picture("wb-00000")
    game[panel[1]:panel[3], panel[0]:panel[2]] = (0, 200, 0)

    class Finder:
        def __init__(self) -> None:
            self.calls: list[Any] = []

        def look(self, cut, *, anchored):
            return WindowLook((), None, False)

        def expect(self, kind, box, until_ns):
            self.calls.append((kind, box, until_ns))

    now = time.perf_counter_ns()
    watch, writer = new_watch(), opened(tmp_path, lines)
    for n, at in enumerate([AT, AT, MOVED, MOVED]):
        watch.step(frame(game, now + (2 * n - 1) * 100 * S, at=at))       # the call lies between the first two
        cut = watch.cut()
        assert cut is not None
        writer.add(cut)
        if n == 0:
            watch.expect("rune_panel", (panel[0] + at[0], panel[1] + at[1], panel[2] + at[0], panel[3] + at[1]),
                         now + 9 * S)
        for call in watch.take_expects():
            writer.add_expect(call)
    writer.close()

    finder = Finder()
    replayed = new_watch(finder)
    expects, given = load_expects(tmp_path), 0
    pictures = list(load_pictures(tmp_path))
    for picture in pictures:                                  # the replay rule of spec 2.8
        while given < len(expects) and expects[given].t_ns < picture.t_ns:
            replayed.expect(expects[given].kind, expects[given].box, expects[given].until_ns)
            given += 1
        replayed.step(picture)
    [(kind, (x1, y1, x2, y2), until_ns)] = finder.calls
    assert (kind, until_ns) == ("rune_panel", now + 9 * S)
    for picture in pictures:
        inside = picture.bgr[y1 + 2:y2 - 2, x1 + 2:x2 - 2].reshape(-1, 3).mean(axis=0)
        assert np.abs(inside - (0, 200, 0)).max() < 10
        assert picture.bgr[y1 - 3, x1 - 3].max() < 40         # and it is the panel's place, not a larger one


# --- the thread -------------------------------------------------------------------------------------------------------

def until(condition) -> None:
    end = time.monotonic() + PATIENCE_S
    while not condition():
        assert time.monotonic() < end, "it did not come"
        time.sleep(0.001)


@pytest.fixture
def recorders():
    made: list[PictureRecorder] = []
    yield made
    for recorder in made:
        recorder.stop()
        assert recorder._thread is None or not recorder._thread.is_alive()


def recorder_of(watch, out: Path, lines: list[str], recorders: list, **more) -> PictureRecorder:
    recorder = PictureRecorder(watch, out, lines.append, **more)
    recorders.append(recorder)
    return recorder


@pytest.mark.slow
def test_thread_saves_every_new_picture_and_every_expect(tmp_path, lines, space, recorders):
    watch = new_watch()
    recorder = recorder_of(watch, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    assert recorder._thread is not None and recorder._thread.name == "game-recorder" and recorder._thread.daemon
    for n in range(3):
        watch.step(frame("wb-00000", (n + 1) * S))
        until(lambda: len(seconds(tmp_path)) == n + 1)
    watch.expect("rune_panel", (AT[0], AT[1], AT[0] + 10, AT[1] + 10), 5 * S)
    until(lambda: load_expects(tmp_path))                     # also when no picture comes
    recorder.stop()
    recorder.stop()
    assert seconds(tmp_path) == [1, 2, 3]
    assert session(tmp_path)["ended"] and session(tmp_path)["pictures"] == 3 and lines == []


def test_stop_writes_what_is_there(tmp_path, lines, space, recorders):
    watch = new_watch()
    recorder = recorder_of(watch, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    watch.step(frame("wb-00000", S))
    watch.expect("rune_panel", (AT[0], AT[1], AT[0] + 10, AT[1] + 10), 5 * S)
    recorder.stop()
    assert seconds(tmp_path) == [1] and len(load_expects(tmp_path)) == 1


@pytest.mark.slow
def test_no_picture_before_the_game_is_found(tmp_path, lines, space, recorders):
    """A state without a cut must not make the loop turn on and on."""
    watch = new_watch()
    recorder = recorder_of(watch, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    watch.step(frame("wb-00000", S, dy=None))
    assert watch.cut() is None
    until(lambda: recorder._seen_ns == S)
    recorder.stop()
    assert seconds(tmp_path) == [] and lines == []


class FakeHud:
    """Has the three things the recorder takes from a `HudWatch`."""

    def __init__(self) -> None:
        self.waits = 0
        self.gate = threading.Event()
        self.gate.set()

    def wait_newer(self, after_ns, timeout_s):
        self.waits += 1                       # None at once, as after the watch has ended

    def cut(self):
        return None

    def take_expects(self):
        self.gate.wait(3 * PATIENCE_S)
        return []


def test_a_watch_that_has_ended_does_not_spin(tmp_path, lines, space, recorders):
    fake = FakeHud()
    recorder = recorder_of(fake, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    until(lambda: fake.waits >= 2)
    before = fake.waits
    time.sleep(0.3)
    assert fake.waits - before < 30
    recorder.stop()


def test_stop_waits_at_most_join_s(tmp_path, lines, space, recorders, monkeypatch):
    monkeypatch.setattr(record, "JOIN_S", 0.1)
    fake = FakeHud()
    fake.gate.clear()
    recorder = recorder_of(fake, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    until(lambda: fake.waits >= 1)
    began = time.monotonic()
    recorder.stop()
    assert time.monotonic() - began < PATIENCE_S and recorder._thread.is_alive()
    fake.gate.set()
    until(lambda: not recorder._thread.is_alive())


def test_a_picture_that_comes_with_the_stop_is_saved(tmp_path, lines, space, recorders):
    class Last(FakeHud):
        def cut(self):
            return tiny(2 * S if recorder._stopping.is_set() else S)

        def take_expects(self):
            recorder._stopping.set()
            return []

    recorder = recorder_of(Last(), tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    until(lambda: not recorder._thread.is_alive())
    assert seconds(tmp_path) == [1, 2]


@pytest.mark.parametrize("full", [False, True])
def test_any_error_is_one_line_and_the_log_may_call_stop(tmp_path, lines, space, recorders, full):
    """Also when `session.json` cannot be completed."""
    def no_space():
        raise OSError(28, "No space left on device")

    class Broken(FakeHud):
        def cut(self):
            if full:
                recorder._writer._save_session = no_space
            raise RuntimeError("broken")

    def log(line):
        recorder.stop()
        lines.append(line)

    recorder = PictureRecorder(Broken(), tmp_path, log)
    recorders.append(recorder)
    assert is_successful(recorder.start())
    until(lambda: not recorder._thread.is_alive())
    assert lines == ["pictures: the recording ended: RuntimeError: broken"]
    assert ("error" in session(tmp_path)) is not full


def test_write_error_one_line_and_end(tmp_path, lines, space, recorders):
    watch = new_watch()
    recorder = recorder_of(watch, tmp_path, lines, recorders)
    assert is_successful(recorder.start())
    watch.step(frame("wb-00000", S))
    until(lambda: seconds(tmp_path) == [1])
    (tmp_path / "seg-000002.hxp").mkdir()                     # the next segment cannot be made
    watch.step(frame("wb-00000", 70 * S))
    until(lambda: not recorder._thread.is_alive())
    watch.step(frame("wb-00000", 80 * S))                     # the run goes on
    recorder.stop()
    assert len(lines) == 1 and "the recording ended" in lines[0] and "seg-000002.hxp" in lines[0]
    assert [name for name in segments(tmp_path)] == ["seg-000001.hxp", "seg-000002.hxp"]
    assert len(raw_records(tmp_path / "seg-000001.hxp")) == 1
    assert session(tmp_path)["ended"] and "seg-000002.hxp" in session(tmp_path)["error"]


@pytest.mark.slow
def test_start_is_refused(tmp_path, lines, space, recorders):
    watch = new_watch()
    broken = recorder_of(watch, tmp_path / "a", lines, recorders, layout_path=tmp_path / "no.json")
    assert "no.json" in broken.start().failure()
    held = tmp_path / "held"
    written(held, lines, [tiny(S)])
    again = recorder_of(watch, held, lines, recorders)
    assert "already holds a recording" in again.start().failure()
    assert seconds(held) == [1]
    (tmp_path / "file").write_text("", encoding="utf-8")
    assert not is_successful(recorder_of(watch, tmp_path / "file", lines, recorders).start())
    once = recorder_of(watch, tmp_path / "once", lines, recorders)
    assert is_successful(once.start()) and "only once" in once.start().failure()
    stopped = recorder_of(watch, tmp_path / "stopped", lines, recorders)
    stopped.stop()
    assert "only once" in stopped.start().failure()


# --- export -----------------------------------------------------------------------------------------------------------

def test_export_writes_png(tmp_path, lines, space, capsys):
    folder, out = tmp_path / "rec", tmp_path / "png"
    written(folder, lines, [tiny(n * S // 2, shade=n * 8) for n in range(30)])        # 0 to 14.5 s
    assert record.main(["export", str(folder), "--last-s", "10", "--every-s", "1", "--out", str(out)]) == 0
    names = sorted(path.name for path in out.iterdir())
    assert len(names) == 11 and names[0].endswith("-10.0s-before-end.png") and names[-1].endswith("-0.0s-before-end.png")
    last = cv2.imread(str(out / names[-1]))
    assert np.array_equal(last, list(load_pictures(folder))[-1].bgr)
    assert "11 pictures" in capsys.readouterr().out


def test_export_after_a_gap_keeps_the_distance(tmp_path, lines, space):
    folder, out = tmp_path / "rec", tmp_path / "png"
    written(folder, lines, [tiny(tenths * S // 10) for tenths in (0, *range(80, 101, 2))])
    assert record.main(["export", str(folder), "--last-s", "10", "--every-s", "1", "--out", str(out)]) == 0
    assert [path.name[6:] for path in sorted(out.iterdir())] == [f"{n}.0s-before-end.png" for n in (10, 2, 1, 0)]


def test_export_refuses_a_folder_with_files(tmp_path, lines, space, capsys):
    folder, out = tmp_path / "rec", tmp_path / "png"
    written(folder, lines, [tiny(n * S) for n in range(12)])
    assert record.main(["export", str(folder), "--out", str(out)]) == 0
    before = {path.name: path.read_bytes() for path in out.iterdir()}
    assert record.main(["export", str(folder), "--last-s", "3", "--out", str(out)]) == 1
    assert {path.name: path.read_bytes() for path in out.iterdir()} == before
    assert "not empty" in capsys.readouterr().out


def test_export_of_a_recording_that_goes_on_ends_where_it_began(tmp_path, lines, space, monkeypatch):
    folder, out = tmp_path / "rec", tmp_path / "png"
    writer = opened(folder, lines)
    for n in range(5):
        writer.add(tiny(n * S))
    frames = record._frames

    def later(*args):
        writer.add(tiny(5 * S))
        return frames(*args)

    monkeypatch.setattr(record, "_frames", later)
    assert record.main(["export", str(folder), "--last-s", "2", "--out", str(out)]) == 0
    writer.close()
    assert [path.name[6:] for path in sorted(out.iterdir())] == [f"{n}.0s-before-end.png" for n in (2, 1, 0)]


def test_export_of_nothing_says_so(tmp_path, capsys):
    assert record.main(["export", str(tmp_path), "--out", str(tmp_path / "png")]) == 1
    assert record.main(["export", str(tmp_path / "nothing"), "--out", str(tmp_path / "png")]) == 1
    assert "no pictures" in capsys.readouterr().out
    assert not (tmp_path / "png").exists()
    for wrong in (["--every-s", "0"], ["--last-s", "-1"], ["--last-s", "nan"]):
        with pytest.raises(SystemExit) as stop:
            record.main(["export", str(tmp_path), "--out", str(tmp_path / "png"), *wrong])
        assert stop.value.code == 2
