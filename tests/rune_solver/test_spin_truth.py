"""Tests for `harness/spin_truth.py` (plan task C9, piece 2): init, the clips.csv check, ingest, batches, contact
sheets and check-answers, on small synthetic MJPG .avi videos written here and a scripted fake detector pair.

Each video frame carries its frame number in a strip of 12 black or white 8 x 8 blocks along its top edge. The fake
Stage A reads it back, so the fakes see exactly the scene a test scripted for that frame: frame k is at k / FPS s
(opencv's FFMPEG backend gives CAP_PROP_POS_MSEC = k * 50.0 for a 20 fps MJPG .avi; throwaway run, C205-U4P2 notes).
A spinning arrow is drawn as a line that turns once a second, so its crops change from frame to frame.
"""

import csv
import json
import math
import re
from collections.abc import Callable, Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful
from returns.result import Result, Success

from src.rune_solver.arrows import Arrow, ArrowBox
from src.rune_solver.harness import spin_truth
from src.rune_solver.spin_cases import load_spin_cases

FPS = 20
W, H = 160, 96
PANEL = (40, 40, 124, 72)  # frame px
MOVED = (60, 40, 144, 72)  # the same panel 20 px to the right: IoU with PANEL is 2048 / 3328 = 0.62
BOXES = ((2.0, 4.0, 18.0, 28.0), (22.0, 4.0, 38.0, 28.0), (42.0, 4.0, 58.0, 28.0), (62.0, 4.0, 78.0, 28.0))  # crop px
BITS = 12
ANGLE = {0: 90.0, 1: 270.0, 2: 180.0, 3: 0.0}  # a static arrow's drawn angle by Stage B class
GONE = -1  # in a scene's classes: no box at that place (that arrow was answered and disappeared, H43)
Scene = Callable[[int], tuple[int, ...] | None]  # frame number -> Stage B class per box shown, or None (no panel)


def scene(*parts: tuple[float, float, tuple[int, ...]]) -> Scene:
    """(start s, end s, classes) parts; a part with fewer than 4 classes shows the rightmost boxes (the leftmost
    arrows were answered and disappeared, H43), and a GONE class shows no box at that place."""
    def at(k: int) -> tuple[int, ...] | None:
        for start, end, classes in parts:
            if round(start * FPS) <= k < round(end * FPS):
                return classes
        return None
    return at


def frame_number(frame: np.ndarray) -> int:
    return sum(1 << bit for bit in range(BITS) if frame[2:6, 8 * bit + 2:8 * bit + 6].mean() > 127)


def write_video(path: Path, seconds: float, at: Scene) -> Path:
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"MJPG"), FPS, (W, H))
    assert writer.isOpened()
    for k in range(round(seconds * FPS)):
        frame = np.full((H, W, 3), 30, dtype=np.uint8)
        for bit in range(BITS):
            frame[0:8, 8 * bit:8 * bit + 8] = 255 if k >> bit & 1 else 0
        classes = at(k)
        if classes is not None:
            x1, y1, x2, y2 = PANEL
            frame[y1:y2, x1:x2] = 90
            for (bx1, by1, bx2, by2), cls in zip(BOXES[len(BOXES) - len(classes):], classes, strict=True):
                if cls == GONE:
                    continue
                cx, cy = x1 + (bx1 + bx2) / 2, y1 + (by1 + by2) / 2
                angle = math.radians(360.0 * k / FPS if cls == Arrow.SPINNING else ANGLE[cls])
                tip = (round(cx + 9 * math.cos(angle)), round(cy - 9 * math.sin(angle)))
                cv2.line(frame, (round(cx), round(cy)), tip, (230, 230, 230), 2)
        writer.write(frame)
    writer.release()
    return path


class FakePanel:
    def __init__(self, at: Scene, moved_from: int | None = None) -> None:
        self.at = at
        self.moved_from = moved_from  # from this frame on the panel box is MOVED, not PANEL
        self.shown: tuple[int, ...] | None = None

    def find(self, frame_bgr: np.ndarray) -> Result[tuple[int, int, int, int] | None, str]:
        k = frame_number(frame_bgr)
        self.shown = self.at(k)
        if self.shown is None:
            return Success(None)
        return Success(MOVED if self.moved_from is not None and k >= self.moved_from else PANEL)


class FakeArrows:
    def __init__(self, panel: FakePanel) -> None:
        self.panel = panel

    def boxes(self, crop_bgr: np.ndarray) -> Result[tuple[ArrowBox, ...], str]:
        assert crop_bgr.shape[:2] == (PANEL[3] - PANEL[1], PANEL[2] - PANEL[0])  # Stage B gets the panel crop
        shown = self.panel.shown or ()
        boxes = BOXES[len(BOXES) - len(shown):]
        return Success(tuple(ArrowBox(cls=Arrow(c), conf=0.9, xyxy=b) for c, b in zip(shown, boxes, strict=True)
                             if c != GONE))


def clips_csv(videos: Path, *rows: str) -> Path:
    path = videos / "clips.csv"
    path.write_text("\n".join(("video,time,solved,map,notes", *rows)) + "\n", encoding="utf-8")
    return path


def setup(tmp_path: Path, rows: Sequence[str], seconds: float, at: Scene) -> tuple[Path, Path, Path]:
    data = tmp_path / "data" / "runes"
    videos = data / "spin_videos"
    videos.mkdir(parents=True)
    write_video(videos / "a.avi", seconds, at)
    clips_csv(videos, *rows)
    return videos, data, data / "spin_truth"


def ingest(tmp_path: Path, videos: Path, data: Path, out: Path, at: Scene, *extra: str,
           moved_from: int | None = None) -> int:
    panel = FakePanel(at, moved_from)
    argv = ["ingest", "--videos", str(videos), "--data", str(data), "--out", str(out), *extra]
    return spin_truth.run(argv, repo_root=tmp_path, detectors=(panel, FakeArrows(panel)))


def clip_json(out: Path, clip_id: str) -> dict[str, object]:
    return json.loads((out / "clips" / clip_id / "clip.json").read_text(encoding="utf-8"))


def frames_json(out: Path, clip_id: str, index: int) -> dict[str, object]:
    return json.loads((out / "clips" / clip_id / f"arrow{index}" / "frames.json").read_text(encoding="utf-8"))


def snapshot(folder: Path) -> dict[str, bytes]:
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in sorted(folder.rglob("*")) if p.is_file()}


def report_line(text: str, clip_id: str) -> str:
    return next(line for line in text.splitlines() if line.startswith(f"{clip_id}: "))


def err_line(text: str, lineno: int) -> str:
    """The bad-line message for clips.csv line `lineno`."""
    return next(line for line in text.splitlines() if line.startswith(f"line {lineno}, "))


# a 22 s video with two runes: the first answered from 7.8 s (its leftmost arrow, spinning, disappears; its other
# spinning arrow stays until the panel closes at 10 s), the second closes at 17.8 s; every span ends at or after
# ready + 1.5 s (the end of the 1.2 s window, H133), so no window is cut
TWO = scene((6.0, 7.8, (4, 2, 4, 3)), (7.8, 10.0, (2, 4, 3)), (16.0, 17.8, (4, 4, 4, 4)))


# --- 1. the clips.csv check --------------------------------------------------------------------------------------

def test_clips_csv_bad_lines_are_each_named_in_one_run_and_exit_2(tmp_path: Path,
                                                                   capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, [
        "a.avi,1:7,y,Map A,",  # line 2: not a time
        "a.avi,0:02,maybe,Map A,",  # line 3: solved
        "zzz.avi,0:03,y,Map A,",  # line 4: no such video
        "a.avi,0:30,n,Map A,",  # line 5: past the 10 s video's end
        "a.avi,0:08,-,Map A,a good row",  # line 6
        "a.avi,0:08,y,Map A,panel near the top, small",  # line 7: a comma in the notes
        "a.avi,0:08,y,Arcana, Cave of Life,",  # line 8: a comma in the map
        "a.avi,0:08,y,Map A",  # line 9: a part missing
        "junk.mp4,0:03,y,Map A,",  # line 10: a file that is not a video
    ], seconds=10, at=scene())
    (videos / "junk.mp4").write_bytes(b"this is not a video")
    assert ingest(tmp_path, videos, data, out, scene()) == 2
    err = capsys.readouterr().err
    for line, part in ((2, "time"), (3, "solved"), (4, "video"), (5, "time")):
        assert f"line {line}, the {part} part:" in err
    assert "column" not in err  # clips.csv speaks of a row's five parts, so the messages do too
    assert "line 6" not in err
    junk = err_line(err, 10)
    assert "the video part: 'junk.mp4' cannot be opened as a video" in junk
    assert "plays in a video player" in junk and "remove its row" in junk
    assert "8 bad line(s)" in err and "write the time as m:ss or h:mm:ss" in err and "y, n or -" in err
    for line in (7, 8):  # a comma inside map or notes: the way out is quotes, not another comma
        text = err_line(err, line)
        assert "6 parts, not 5" in text and "double quotes" in text and "leave the comma out" in text
        assert "end the row with a comma" not in text
    assert "4 parts, not 5" in err_line(err, 9) and "end the row with a comma" in err_line(err, 9)
    assert not out.exists()


def test_good_clips_csv_parses(tmp_path: Path) -> None:
    videos = tmp_path / "v"
    videos.mkdir()
    write_video(videos / "a.avi", 30, scene())
    (videos / "clips.csv").write_text(
        "﻿# No direction anywhere in this file: directions go only in answers.csv.\n"
        "Video,Time,Solved,Map,Notes\n\n"
        'a.avi,0:03,Y,Map A,"panel near the top, small"\n'
        "# a comment\n"
        "a.avi,0:00:15,-,Map B,\n"
        'a.avi, 0:25, n, Map C, "near the top, small"\n', encoding="utf-8")  # a space after each comma
    rows = spin_truth.read_clips_csv(videos / "clips.csv", videos)
    assert is_successful(rows), rows.failure()
    assert [(r.line, r.video, r.time_s, r.solved, r.map, r.notes, r.clip_id) for r in rows.unwrap()] == [
        (4, "a.avi", 3, True, "Map A", "panel near the top, small", "a_3"),
        (6, "a.avi", 15, None, "Map B", "", "a_15"),
        (7, "a.avi", 25, False, "Map C", "near the top, small", "a_25")]


def test_two_rows_of_one_video_under_9_s_apart_are_refused(tmp_path: Path) -> None:
    videos = tmp_path / "v"
    videos.mkdir()
    write_video(videos / "a.avi", 20, scene())
    write_video(videos / "b.avi", 20, scene())
    path = clips_csv(videos, "a.avi,0:05,y,Map A,", "b.avi,0:06,y,Map A,", "a.avi,0:13,n,Map A,")
    failure = spin_truth.read_clips_csv(path, videos).failure()
    assert "line 4, the time part:" in failure and "line 2" in failure and "keep one row per rune" in failure
    assert "line 3" not in failure
    clips_csv(videos, "a.avi,0:05,y,Map A,", "a.avi,0:14,n,Map A,")  # exactly 9 s apart: the scans just touch
    assert is_successful(spin_truth.read_clips_csv(path, videos))
    clips_csv(videos, "a.avi,0:05,y,Map A,", "A.avi,0:12,y,Map A,")  # the same video written in another case
    failure = spin_truth.read_clips_csv(path, videos).failure()
    assert "line 3, the time part:" in failure and "line 2" in failure


def test_two_videos_whose_names_differ_only_in_capitals_at_one_time_are_refused(tmp_path: Path) -> None:
    videos = tmp_path / "v"
    videos.mkdir()
    write_video(videos / "a.avi", 20, scene())
    write_video(videos / "A.mkv", 20, scene())  # another file, but its clip folder A_5 is a_5's folder on Windows
    path = clips_csv(videos, "a.avi,0:05,y,Map A,", "A.mkv,0:05,y,Map A,")
    result = spin_truth.read_clips_csv(path, videos)
    assert not is_successful(result)
    line = err_line(result.failure(), 3)
    assert "the video part:" in line and "A.mkv" in line and "a.avi (line 2)" in line and "rename one" in line
    assert "line 2," not in result.failure()


# --- 2. ingest of a 2-clip video ---------------------------------------------------------------------------------

def test_ingest_writes_each_clip_its_window_and_span(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,", "a.avi,0:15,-,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    report = capsys.readouterr().out

    clip = clip_json(out, "a_5")
    assert "directions" not in clip and "split" not in clip
    assert clip["video"] == "a.avi" and clip["time_s"] == 5 and isinstance(clip["time_s"], int)
    assert (clip["fps"], clip["frame_wh"], clip["panel_xyxy"]) == (20.0, [160, 96], list(PANEL))
    assert clip["boxes"] == [[b[0] + 40, b[1] + 40, b[2] + 40, b[3] + 40] for b in BOXES]
    assert (clip["stage_b"], clip["spinning"]) == ([4, 2, 4, 3], [0, 2])
    assert (clip["window_cut"], clip["solved"], clip["map"]) == (False, True, "Map A")
    assert isinstance(clip["batch"], str) and clip["batch"]
    assert len(str(clip["video_sha256"])) == 64
    # ready at 6 s; arrow 0 disappears at 7.8 s, arrow 2 at 10 s: each span keeps every picture before its own arrow
    # goes (C216-CUTFIX)
    assert clip["span_ms_by_arrow"] == {"0": [6000, 7800], "2": [6000, 10000]}
    assert clip["span_ms"] == [6000, 10000]
    assert spin_truth.WINDOW_S == 1.2  # the capture length, H133
    assert clip["window_ms"] == [6300, 7500]  # arrow 0's span ends after the window does: not cut
    later = clip_json(out, "a_15")
    assert later["solved"] is None and later["span_ms"] == [16000, 17800]
    assert later["span_ms_by_arrow"] == {str(i): [16000, 17800] for i in range(4)}

    frames = frames_json(out, "a_5", 0)
    entries = frames["frames"]
    assert isinstance(entries, list) and frames["padded"] is False
    stamps = [e["t_ns"] for e in entries]
    assert all(b > a for a, b in zip(stamps, stamps[1:]))
    assert stamps[0] == 6_000_000_000 and stamps[-1] == 7_750_000_000  # span frame 0 is ready; the last is before 7.8 s
    window = [e["t_ns"] for e in entries if e["window"]]
    assert abs(len(window) - FPS * 1.2) <= 1
    assert window[0] - stamps[0] == 300_000_000
    pngs = sorted(p.name for p in (out / "clips" / "a_5" / "arrow0").glob("*.png"))
    assert pngs == [f"{k:04d}.png" for k in range(len(stamps))]

    cases = load_spin_cases(out)
    assert is_successful(cases), cases.failure()
    assert [(c.clip_id, c.arrow_index) for c in cases.unwrap()] == [
        ("a_15", 0), ("a_15", 1), ("a_15", 2), ("a_15", 3), ("a_5", 0), ("a_5", 2)]
    first = cases.unwrap()[4]
    assert all(crop.shape == (30, 30, 3) for crop in first.series.crops)  # C8's square for a 16 x 24 box
    assert not np.array_equal(first.series.crops[0], first.series.crops[5])  # the arrow turns

    for clip_id in ("a_5", "a_15"):
        sheet = cv2.imdecode(np.fromfile(out / "sheets" / f"{clip_id}.png", dtype=np.uint8), cv2.IMREAD_COLOR)
        assert sheet is not None and sheet.shape[0] > 64
        line = report_line(report, clip_id)
        assert "160x96" in line and "20 fps" in line
        assert "fps 20 is under 30" in line and "frame size 160x96 is not the game's 1366x768" in line
        assert clip_json(out, clip_id)["checks"] == ["fps 20 is under 30", "frame size 160x96 is not the game's 1366x768"]
    assert "6 spinning arrow(s)" in report


# --- 3. batches ----------------------------------------------------------------------------------------------------

def test_existing_out_is_refused_without_add_and_add_makes_a_new_batch(tmp_path: Path,
                                                                        capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    first = {**snapshot(out / "clips" / "a_5"), "sheet": (out / "sheets" / "a_5.png").read_bytes()}
    capsys.readouterr()

    assert ingest(tmp_path, videos, data, out, TWO) == 2
    err = capsys.readouterr().err
    assert str(out) in err and "--add" in err

    clips_csv(videos, "a.avi,0:05,y,Map A,", "a.avi,0:15,-,Map A,")
    assert ingest(tmp_path, videos, data, out, TWO, "--add") == 0
    assert {**snapshot(out / "clips" / "a_5"), "sheet": (out / "sheets" / "a_5.png").read_bytes()} == first
    batches = (clip_json(out, "a_5")["batch"], clip_json(out, "a_15")["batch"])
    assert all(isinstance(b, str) and b for b in batches) and batches[0] != batches[1]


def test_add_writes_again_a_clip_folder_left_without_clip_json(tmp_path: Path,
                                                                capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    folder = out / "clips" / "a_5"
    (folder / "clip.json").unlink()  # a run that stopped part-way: clip.json is written last
    capsys.readouterr()

    strays = ((folder / "my notes.txt", "my notes.txt"), (folder / "arrow0" / "0000 copy.png", "0000 copy.png"),
              (folder / "backup" / "0000.png", "backup"))  # a folder that is not an arrow folder, holding a frame name
    for stray, shown in strays:  # not the tool's: nothing is deleted
        stray.parent.mkdir(exist_ok=True)
        stray.write_text("mine", encoding="utf-8")
        before = snapshot(folder)
        assert ingest(tmp_path, videos, data, out, TWO, "--add") == 2
        err = capsys.readouterr().err
        assert "a_5 (clips.csv line 2)" in err and str(folder) in err and shown in err
        assert "never writes" in err and f"Move the folder {folder} somewhere outside {out}" in err and "--add" in err
        assert snapshot(folder) == before
        stray.unlink()
        if stray.parent.name == "backup":
            stray.parent.rmdir()

    assert ingest(tmp_path, videos, data, out, TWO, "--add") == 0  # only the tool's own files left: written again
    report = capsys.readouterr().out
    assert "nothing to add" not in report
    assert "a_5" in report and "stopped part-way" in report and "no clip.json" in report
    assert clip_json(out, "a_5")["time_s"] == 5
    cases = load_spin_cases(out)
    assert is_successful(cases), cases.failure()
    assert [(c.clip_id, c.arrow_index) for c in cases.unwrap()] == [("a_5", 0), ("a_5", 2)]
    assert ingest(tmp_path, videos, data, out, TWO, "--add") == 0  # now it is done: nothing to add
    assert "nothing to add" in capsys.readouterr().out


def test_a_stop_while_the_sheet_is_written_leaves_the_clip_unfinished_so_add_writes_both_again(
        tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    real = spin_truth._write_png

    def stop_at_the_sheet(path: Path, image: np.ndarray) -> None:
        if path.parent.name == "sheets":
            raise KeyboardInterrupt  # Ctrl-C while the contact sheet is written
        real(path, image)

    monkeypatch.setattr(spin_truth, "_write_png", stop_at_the_sheet)
    with pytest.raises(KeyboardInterrupt):
        ingest(tmp_path, videos, data, out, TWO)
    monkeypatch.setattr(spin_truth, "_write_png", real)
    assert not (out / "clips" / "a_5" / "clip.json").exists()  # clip.json is written last: the clip is not finished
    assert not (out / "sheets" / "a_5.png").exists()
    capsys.readouterr()

    assert ingest(tmp_path, videos, data, out, TWO, "--add") == 0
    assert "nothing to add" not in capsys.readouterr().out
    assert clip_json(out, "a_5")["time_s"] == 5
    assert (out / "sheets" / "a_5.png").is_file()  # --add made the sheet too


def test_an_empty_picture_stops_the_run_with_a_plain_message(tmp_path: Path, capsys: pytest.CaptureFixture[str],
                                                             monkeypatch: pytest.MonkeyPatch) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    real = spin_truth._write_png
    monkeypatch.setattr(spin_truth, "_write_png", lambda path, image: real(path, image[:0]))  # opencv refuses it
    assert ingest(tmp_path, videos, data, out, TWO) == 2
    err = capsys.readouterr().err
    assert "a_5 (clips.csv line 2)" in err and "empty" in err and "take this row out of clips.csv" in err
    assert "OpenCV" not in err and "--add" in err
    assert not (out / "clips" / "a_5").exists()  # the half-written folder is removed


def test_a_clip_folder_another_run_finishes_meanwhile_is_not_deleted(tmp_path: Path,
                                                                    capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    folder = out / "clips" / "a_5"
    finished = (folder / "clip.json").read_bytes()
    (folder / "clip.json").unlink()
    capsys.readouterr()

    class OtherRun(FakePanel):  # a second run of the tool writes a_5's clip.json while this run scans a_5
        def find(self, frame_bgr: np.ndarray) -> Result[tuple[int, int, int, int] | None, str]:
            if not (folder / "clip.json").exists():
                (folder / "clip.json").write_bytes(finished)
            return super().find(frame_bgr)

    panel = OtherRun(TWO)
    argv = ["ingest", "--videos", str(videos), "--data", str(data), "--out", str(out), "--add"]
    assert spin_truth.run(argv, repo_root=tmp_path, detectors=(panel, FakeArrows(panel))) == 2
    err = capsys.readouterr().err
    assert str(folder) in err and "has one now" in err and "another run" in err
    assert (folder / "clip.json").read_bytes() == finished


@pytest.mark.parametrize("linked", ["clips", "sheets"])
def test_a_clips_or_sheets_folder_link_that_leads_outside_data_is_refused(tmp_path: Path,
                                                                          capsys: pytest.CaptureFixture[str],
                                                                          linked: str) -> None:
    winapi = pytest.importorskip("_winapi")  # a junction: a folder link any Windows user can make
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    (out / linked).rename(outside / linked)
    link = out / linked
    winapi.CreateJunction(str(outside / linked), str(link))  # <out>/<linked> now leads outside --data
    try:
        clips_csv(videos, "a.avi,0:05,y,Map A,", "a.avi,0:16,y,Map A,")  # a new row, whose files would go there
        before = snapshot(outside)
        capsys.readouterr()
        assert ingest(tmp_path, videos, data, out, TWO, "--add") == 2
        err = capsys.readouterr().err
        assert str(link) in err and str((outside / linked).resolve()) in err and str(data) in err
        assert f"Delete the folder link {link}" in err and "does not delete" in err and "Move the folder" not in err
        assert snapshot(outside) == before  # nothing written outside --data
        assert not (out / "clips" / "a_16").exists()
    finally:
        link.rmdir()  # removes the junction only, not what it leads to


def test_a_clip_folder_that_is_a_link_outside_data_is_not_deleted(tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    winapi = pytest.importorskip("_winapi")
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=22, at=TWO)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    outside = tmp_path / "outside"
    outside.mkdir()
    folder = out / "clips" / "a_5"
    folder.rename(outside / "a_5")
    winapi.CreateJunction(str(outside / "a_5"), str(folder))  # the clip folder itself now leads outside --data
    try:
        (outside / "a_5" / "clip.json").unlink()  # a stopped run, and only the tool's own files are left
        before = snapshot(outside)
        capsys.readouterr()
        assert ingest(tmp_path, videos, data, out, TWO, "--add") == 2
        err = capsys.readouterr().err
        assert str(folder) in err and str((outside / "a_5").resolve()) in err and str(data) in err
        assert "outside the data folder" in err and "--add" in err
        assert f"Delete the folder link {folder}" in err and "does not delete" in err and "Move the folder" not in err
        assert snapshot(outside) == before
    finally:
        folder.rmdir()  # removes the junction only, not what it leads to


# --- 4. no panel, not 4 boxes, no spinning arrow -----------------------------------------------------------------

def test_clip_with_no_panel_or_no_spinning_arrow_is_reported_and_is_not_a_case(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    at = scene((16.0, 20.0, (0, 1, 2, 3)), (31.0, 35.0, (4, 2, 3)))
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,", "a.avi,0:15,y,Map A,", "a.avi,0:30,n,Map A,"],
                              seconds=40, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    report = capsys.readouterr().out
    assert "no panel found" in report_line(report, "a_3")
    assert "no spinning arrow" in report_line(report, "a_15")
    assert "not 4 boxes" in report_line(report, "a_30")
    no_panel = clip_json(out, "a_3")
    assert (no_panel["boxes"], no_panel["stage_b"], no_panel["spinning"]) == ([], [], [])
    static = clip_json(out, "a_15")
    assert (static["stage_b"], static["spinning"], static["span_ms_by_arrow"]) == ([0, 1, 2, 3], [], {})
    assert not list((out / "clips" / "a_15").glob("arrow*"))
    sheets = sorted(p.name for p in (out / "sheets").iterdir())
    assert sheets == ["a_15.png"]  # a sheet needs a ready panel: none for no panel (a_3) or never 4 boxes (a_30)
    cases = load_spin_cases(out, span=True)
    assert is_successful(cases) and cases.unwrap() == ()


def test_a_panel_that_moves_after_ready_is_reported(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    at = scene((4.0, 8.0, (4, 2, 3, 1)))  # ready at 4 s (frame 80); the boxes never change
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    assert "the panel moved" not in report_line(capsys.readouterr().out, "a_3")

    moved = data / "spin_truth_moved"
    assert ingest(tmp_path, videos, data, moved, at, moved_from=90) == 0  # the box shifts 20 px at 4.5 s
    assert "the panel moved: IoU 0.62 between ready and ready + 1 s (under 0.9)" in report_line(
        capsys.readouterr().out, "a_3")
    checks = clip_json(moved, "a_3")["checks"]
    assert isinstance(checks, list) and any(str(c).startswith("the panel moved") for c in checks)


# --- 5. missing folders; init ------------------------------------------------------------------------------------

def test_missing_videos_or_data_folder_exits_2_naming_it(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=12, at=scene())
    missing = tmp_path / "nope"
    assert ingest(tmp_path, missing, data, out, scene()) == 2
    assert str(missing) in capsys.readouterr().err
    assert ingest(tmp_path, videos, missing, missing / "spin_truth", scene()) == 2
    assert str(missing) in capsys.readouterr().err
    assert spin_truth.run(["init", "--videos", str(missing)], repo_root=tmp_path) == 2
    assert str(missing) in capsys.readouterr().err
    assert not out.exists()

    elsewhere = tmp_path / "elsewhere" / "spin_truth"  # --out must lie inside --data
    assert ingest(tmp_path, videos, data, elsewhere, scene()) == 2
    err = capsys.readouterr().err
    assert str(elsewhere) in err and str(data) in err and "not inside --data" in err
    assert ingest(tmp_path, videos, data, data, scene()) == 2  # --data itself is not inside --data
    assert "not inside --data" in capsys.readouterr().err
    assert not elsewhere.exists() and not out.exists()


def test_init_writes_clips_csv_and_tells_md_and_never_overwrites(tmp_path: Path,
                                                                  capsys: pytest.CaptureFixture[str]) -> None:
    videos = tmp_path / "v"
    videos.mkdir()
    assert spin_truth.run(["init", "--videos", str(videos)], repo_root=tmp_path) == 0
    printed = capsys.readouterr().out
    clips = (videos / "clips.csv").read_text(encoding="utf-8").splitlines()
    tells = (videos / "TELLS.md").read_text(encoding="utf-8").splitlines()
    first = "# No direction anywhere in this file: directions go only in answers.csv."
    assert clips[0] == first and tells[0] == first
    assert clips[1] == "video,time,solved,map,notes"
    assert all(line.startswith("#") for line in clips[2:])  # the rest is the explanation and two examples, as comments
    assert max(len(line) for line in clips) <= 110  # short lines: readable in an editor without word wrap
    examples = [line for line in clips if line.startswith("# EXAMPLE ROW")]
    assert len(examples) == 2
    for example in examples:  # each example, without its start, is a row of five parts
        assert len(next(csv.reader([example.split(": ", 1)[1]]))) == 5
    assert any("double quotes" in line and "notes" in line for line in clips)  # a comma inside map or notes
    assert any("copy only what comes after the colon" in line for line in clips)  # the copy hint names the colon
    assert [line for line in tells if line.startswith("## ")]
    assert not re.search(r"\b(left|right|up|down)\b", "\n".join(tells), re.IGNORECASE)  # no direction, even as an example
    assert "video,time,directions" in printed
    parsed = spin_truth.read_clips_csv(videos / "clips.csv", videos)
    assert is_successful(parsed) and parsed.unwrap() == ()  # the template is a valid, empty clip list

    (videos / "clips.csv").write_text("mine\n", encoding="utf-8")
    (videos / "TELLS.md").write_text("my tells\n", encoding="utf-8")
    assert spin_truth.run(["init", "--videos", str(videos)], repo_root=tmp_path) == 0
    assert (videos / "clips.csv").read_text(encoding="utf-8") == "mine\n"
    assert (videos / "TELLS.md").read_text(encoding="utf-8") == "my tells\n"


# --- 6. the inputs are only read -----------------------------------------------------------------------------------

def test_videos_clips_csv_and_answers_csv_are_byte_identical_after_the_run(tmp_path: Path) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:05,y,Map A,"], seconds=12, at=TWO)
    (videos / "answers.csv").write_text("video,time,directions\na.avi,0:05,U D L R\n", encoding="utf-8")
    (videos / "TELLS.md").write_text("my tells\n", encoding="utf-8")
    before = snapshot(videos)
    assert ingest(tmp_path, videos, data, out, TWO) == 0
    assert spin_truth.run(["check-answers", "--answers", str(videos / "answers.csv"), "--truth", str(out)],
                          repo_root=tmp_path) == 0
    assert spin_truth.run(["init", "--videos", str(videos)], repo_root=tmp_path) == 0
    assert snapshot(videos) == before


# --- 7. check-answers ----------------------------------------------------------------------------------------------

def truth_clip(truth: Path, clip_id: str, video: str, time_s: int, stage_b: Sequence[int]) -> None:
    """clip.json only: load_answers reads no crop."""
    folder = truth / "clips" / clip_id
    folder.mkdir(parents=True)
    clip = {"video": video, "time_s": time_s, "fps": 60.0, "boxes": [[0.0, 0.0, 10.0, 10.0]] * len(stage_b),
            "stage_b": list(stage_b), "spinning": [i for i, c in enumerate(stage_b) if c == 4],
            "window_cut": False, "solved": None, "map": "Map A", "batch": "20261118T120000Z"}
    (folder / "clip.json").write_text(json.dumps(clip), encoding="utf-8")


def test_check_answers_names_each_bad_line_and_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    truth = tmp_path / "truth"
    truth_clip(truth, "a_83", "a.avi", 83, [4, 2, 4, 3])
    answers = tmp_path / "answers.csv"
    answers.write_text("video,time,directions\n"
                       "a.avi,1:23,U R L\n"  # line 2: three directions
                       "a.avi,1:23,U X L D\n"  # line 3: a letter X
                       "b.avi,0:10,U D L R\n", encoding="utf-8")  # line 4: no clip
    argv = ["check-answers", "--answers", str(answers), "--truth", str(truth)]
    assert spin_truth.run(argv, repo_root=tmp_path) == 2
    printed = capsys.readouterr()
    for line in (2, 3, 4):
        assert f"line {line}," in printed.err
    assert "U R L" not in printed.err + printed.out and "U X L D" not in printed.err + printed.out

    answers.write_text("video,time,directions\nb.avi,0:10,U D L R\n", encoding="utf-8")  # only a row with no clip
    assert spin_truth.run(argv, repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "line 2, the video and time parts: no clip" in err and "U D L R" not in err


def test_a_row_with_no_clip_says_how_to_fix_it_for_a_new_rune_and_for_a_row_to_leave_out(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """C208-JUDGE-UNM-D1 = C: the help text of a row with no clip (check-answers and `eval_spin judge` both print it)."""
    truth = tmp_path / "truth"
    truth_clip(truth, "a_83", "a.avi", 83, [4, 2, 4, 3])
    answers = tmp_path / "answers.csv"
    answers.write_text("video,time,directions\nb.avi,0:10,U D L R\n", encoding="utf-8")
    assert spin_truth.run(["check-answers", "--answers", str(answers), "--truth", str(truth)], repo_root=tmp_path) == 2
    err = capsys.readouterr().err
    assert "check the video name (as in clips.csv)" in err  # the older fixes stay
    assert "if this rune is new, run spin_truth ingest --add first" in err
    assert "to leave this row out, start it with #" in err
    assert "U D L R" not in err


def test_check_answers_good_file_prints_counts(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    truth = tmp_path / "truth"
    truth_clip(truth, "a_83", "a.avi", 83, [4, 2, 4, 3])  # static LEFT at letter 2, RIGHT at letter 4
    truth_clip(truth, "b_20", "b.avi", 20, [4, 4, 4, 4])
    answers = tmp_path / "answers.csv"
    answers.write_text("video,time,directions\na.avi,0:01:23,U D D R\n", encoding="utf-8")  # joins a_83 at 1:23
    assert spin_truth.run(["check-answers", "--answers", str(answers), "--truth", str(truth)], repo_root=tmp_path) == 0
    out = capsys.readouterr().out
    assert "clips: 2 (2 with spinning arrows)" in out
    assert "answered: 1 of the 2 clips with spinning arrows; unanswered: b_20" in out
    assert "spinning arrows answered: 2 of 6" in out
    assert "flagged for a recheck: 1" in out and "a_83: answers.csv line 2: letter 2 from the left" in out
    assert "U D D R" not in out


# --- 8. each spinning arrow's span ends at the picture before its own box goes (C213-D2, C216-CUTFIX) -----------

# ready at 4 s (pictures every 0.05 s, the old checks every 0.2 s): arrow 0 (static) is answered at 4.4 s and
# disappears; spinning arrow 1 disappears at 5.05 s, between two 0.2 s checks; spinning arrow 2 reads static for 4
# pictures from 5.4 s (0.15 s, a 0.2 s check among them), then reads static for good from 6.65 s; the panel is lost
# for 4 pictures from 5.8 s; spinning arrow 3 stays until the panel closes at 8 s
OWN_ENDS = scene((4.0, 4.4, (2, 4, 4, 4)), (4.4, 5.05, (GONE, 4, 4, 4)), (5.05, 5.4, (GONE, GONE, 4, 4)),
                 (5.4, 5.6, (GONE, GONE, 1, 4)), (5.6, 5.8, (GONE, GONE, 4, 4)), (6.0, 6.65, (GONE, GONE, 4, 4)),
                 (6.65, 8.0, (GONE, GONE, 3, 4)))


def test_each_spinning_arrow_ends_at_the_picture_before_its_own_box_goes(tmp_path: Path) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=OWN_ENDS)
    assert ingest(tmp_path, videos, data, out, OWN_ENDS) == 0
    clip = clip_json(out, "a_3")
    assert clip["spinning"] == [1, 2, 3]
    # arrow 0's disappearance at 4.4 s ends no spinning arrow; arrow 1's box gone from 5.05 s ends it there (the 0.2 s
    # checks first missed it at 5.2 s, and the old rule ended it at 4.9 s); arrow 2's 0.15 s of static pictures and the
    # 0.15 s with no panel end nothing; arrow 2 static from 6.65 s ends it there; arrow 3 goes with the panel at 8 s
    assert clip["span_ms_by_arrow"] == {"1": [4000, 5050], "2": [4000, 6650], "3": [4000, 8000]}
    assert clip["span_ms"] == [4000, 8000]
    assert clip["window_ms"] == [4300, 5050] and clip["window_cut"] is True  # arrow 1's window: 0.75 s, under 1.2 s
    last = {}
    for index in (1, 2, 3):
        entries = frames_json(out, "a_3", index)["frames"]
        assert isinstance(entries, list)
        last[index] = (entries[-1]["t_ns"], max(e["t_ns"] for e in entries if e["window"]))
    assert last == {1: (5_000_000_000, 5_000_000_000), 2: (6_600_000_000, 5_450_000_000),
                    3: (7_950_000_000, 5_450_000_000)}  # windows 2 and 3 run to ready + 1.5 s
    entries = frames_json(out, "a_3", 2)["frames"]
    assert isinstance(entries, list)
    stamps = [e["t_ns"] for e in entries]
    assert stamps ==[4_000_000_000 + k * 50_000_000 for k in range(len(stamps))]  # the short misses' pictures stay
    window_cases = load_spin_cases(out)
    assert is_successful(window_cases) and window_cases.unwrap() == ()
    span_cases = load_spin_cases(out, span=True)
    assert is_successful(span_cases)
    assert [c.series.t_ns[-1] for c in span_cases.unwrap()] == [5_000_000_000, 6_600_000_000, 7_950_000_000]


# ready at 4 s, all four spinning; arrow 0's box is gone from shortly before the reading stops (the video's end, or
# ready + SPAN_MAX_S), so its run of misses is still under GONE_S when no picture is left (review C214-SPINBUILD-R)
@pytest.mark.parametrize("seconds, gone_s, stop_ms", [
    (8.1, 8.0, 8100),  # the last frame is at 8.05 s: the arrows still there end at the video's end, 8.1 s
    (20.0, 13.9, 14000),  # ready + 10 s = 14 s is the last picture read: the arrows still there end at 14 s
], ids=["video_end", "span_max"])
def test_a_miss_pending_when_the_reading_stops_ends_that_arrow(tmp_path: Path, seconds: float, gone_s: float,
                                                               stop_ms: int) -> None:
    at = scene((4.0, gone_s, (4, 4, 4, 4)), (gone_s, seconds, (GONE, 4, 4, 4)))
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=seconds, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    clip = clip_json(out, "a_3")
    gone_ms = round(gone_s * 1000)
    assert clip["span_ms_by_arrow"] == {"0": [4000, gone_ms], **{str(i): [4000, stop_ms] for i in (1, 2, 3)}}
    assert clip["span_ms"] == [4000, stop_ms]
    entries = frames_json(out, "a_3", 0)["frames"]
    assert isinstance(entries, list)
    assert entries[-1]["t_ns"] == (gone_ms - 50) * 1_000_000  # the picture before its box went, none after


def test_the_window_cut_check_names_each_cut_arrow_with_its_own_window(tmp_path: Path) -> None:
    # ready at 4 s, all four spinning: arrow 0 gone from 4.8 s (span to 4.8 s), arrow 1 from 5.2 s (span to 5.2 s)
    at = scene((4.0, 4.8, (4, 4, 4, 4)), (4.8, 5.2, (GONE, 4, 4, 4)), (5.2, 8.0, (GONE, GONE, 4, 4)))
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    clip = clip_json(out, "a_3")
    assert clip["window_ms"] == [4300, 4800] and clip["window_cut"] is True
    assert "window cut under 1.2 s for arrow(s) 0 (500 ms), 1 (900 ms): left out of the window cases" in clip["checks"]


# a late ready (C216-CUTFIX, spinninng.mp4's case): the four arrows turn from 4.05 s, but the 0.2 s reads find the
# panel with no arrow on it (4.0 s), no panel (4.2 s, 4.6 s) and arrow 0 misread as static (4.4 s), so ready comes at
# 4.8 s; before that, the panel shows with no arrow from 3.8 s, and a 0.1 s turning stretch at 3.5 s lies 0.2 s before it
LATE = scene((3.5, 3.6, (4, 4, 4, 4)), (3.8, 4.05, ()), (4.05, 4.2, (4, 4, 4, 4)), (4.3, 4.4, (4, 4, 4, 4)),
             (4.4, 4.5, (2, 4, 4, 4)), (4.5, 4.6, (4, 4, 4, 4)), (4.7, 8.0, (4, 4, 4, 4)))


def test_a_late_ready_keeps_each_arrows_pictures_back_to_the_first_with_it_turning(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=LATE)
    assert ingest(tmp_path, videos, data, out, LATE) == 0
    assert "ready at 4.8 s" in report_line(capsys.readouterr().out, "a_3")
    clip = clip_json(out, "a_3")
    assert clip["spinning"] == [0, 1, 2, 3]
    assert clip["window_ms"] == [5100, 6300] and clip["window_cut"] is False  # the window stays tied to ready
    # every arrow from 4.05 s: the 0.1 s gaps (no panel at 4.2 and 4.6 s, arrow 0 static at 4.4 s) are bridged; the
    # panel with no arrow (3.8 to 4.05 s) and the stretch at 3.5 s, 0.2 s of misses before it, are not kept
    assert clip["span_ms_by_arrow"] == {str(i): [4050, 8000] for i in range(4)}
    assert clip["span_ms"] == [4050, 8000]
    entries = frames_json(out, "a_3", 0)["frames"]
    assert isinstance(entries, list)
    stamps = [e["t_ns"] for e in entries]
    assert stamps == [4_050_000_000 + k * 50_000_000 for k in range(79)]  # 4.05 to 7.95 s, every picture
    assert [e["t_ns"] for e in entries if e["window"]] == [5_100_000_000 + k * 50_000_000 for k in range(24)]
    span_cases = load_spin_cases(out, span=True)
    assert is_successful(span_cases)
    assert [c.series.t_ns[0] for c in span_cases.unwrap()] == [4_050_000_000] * 4


# --- 9. ready: the first of two reads in a row with 4 boxes and the same classes (review C205-U4P3-R I1) ----------

@pytest.mark.parametrize("parts, ready_s, start_s, first_s", [
    # spinninng.mp4: one misread, then no panel twice: 0.4 s with no panel before ready, so nothing earlier is kept
    (((4.0, 4.2, (2, 4, 4, 4)), (4.6, 8.0, (4, 4, 4, 4))), 4.6, 4.6, 4.6),
    # arrow 0 read static before ready is not kept; arrows 1 to 3, spinning there, start at 4.0 s (C216-CUTFIX)
    (((4.0, 4.2, (2, 4, 4, 4)), (4.2, 8.0, (4, 4, 4, 4))), 4.2, 4.2, 4.0),
    # 0.15 s of three boxes, or of no panel, before ready is bridged: every arrow starts at 4.0 s (C216-CUTFIX)
    (((4.0, 4.2, (4, 4, 4, 4)), (4.2, 4.4, (4, 4, 4)), (4.4, 8.0, (4, 4, 4, 4))), 4.4, 4.0, 4.0),
    (((4.0, 4.2, (4, 4, 4, 4)), (4.4, 8.0, (4, 4, 4, 4))), 4.4, 4.0, 4.0),  # no panel clears the waiting candidate
], ids=["then_no_panel", "then_other_classes", "then_three_boxes", "same_classes_after_a_read_with_no_panel"])
def test_a_single_4_box_read_followed_by_a_different_read_is_not_ready(
        tmp_path: Path, parts: tuple[tuple[float, float, tuple[int, ...]], ...], ready_s: float, start_s: float,
        first_s: float) -> None:
    at = scene(*parts)  # reads every 0.2 s from 0 s: the first 4-box read is at 4.0 s, and the next read differs
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    clip = clip_json(out, "a_3")
    ready_ms, start_ms, first_ms = round(ready_s * 1000), round(start_s * 1000), round(first_s * 1000)
    assert (clip["stage_b"], clip["spinning"]) == ([4, 4, 4, 4], [0, 1, 2, 3])
    assert clip["window_ms"] == [ready_ms + 300, ready_ms + 1500] and clip["window_cut"] is False
    assert clip["span_ms"] == [first_ms, 8000]
    assert clip["span_ms_by_arrow"] == {"0": [start_ms, 8000], **{str(i): [first_ms, 8000] for i in (1, 2, 3)}}
    entries = frames_json(out, "a_3", 0)["frames"]
    assert isinstance(entries, list)
    stamps = [e["t_ns"] for e in entries]  # every frame from the start on, those before the read that confirmed it too
    assert stamps == [start_ms * 1_000_000 + k * 50_000_000 for k in range(len(stamps))] and stamps[-1] == 7_950_000_000


def test_4_boxes_never_twice_in_a_row_with_the_same_classes_gives_no_ready(
        tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    at = scene((4.0, 4.2, (4, 4, 4, 4)), (4.4, 4.6, (2, 4, 4, 4)), (4.6, 4.8, (4, 4, 4)), (5.0, 5.2, (4, 4, 4, 4)))
    videos, data, out = setup(tmp_path, ["a.avi,0:03,y,Map A,"], seconds=10, at=at)
    assert ingest(tmp_path, videos, data, out, at) == 0
    line = report_line(capsys.readouterr().out, "a_3")
    assert "Stage B found 4 boxes on the panel between 0:00 and 0:09, but never in two reads in a row with the same " \
           "classes" in line
    clip = clip_json(out, "a_3")
    assert (clip["boxes"], clip["stage_b"], clip["spinning"], clip["span_ms"], clip["span_ms_by_arrow"]) == (
        [], [], [], None, None)
    assert not list((out / "clips" / "a_3").glob("arrow*")) and not (out / "sheets" / "a_3.png").exists()
