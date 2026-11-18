"""Tests for `spin_cases` (plan task C9, contract R6b): the clip reader and the answers reader, on a tmp_path layout.

The layout written here is the one `ingest` writes (`clips/<clip_id>/{clip.json, arrow<i>/NNNN.png,
arrow<i>/frames.json}`), with literal names so the on-disk contract is pinned, not just the module's constants.
"""

import json
from collections.abc import Sequence
from pathlib import Path

import cv2
import numpy as np
import pytest
from returns.pipeline import is_successful

from src.rune_solver.arrows import Arrow
from src.rune_solver.spin_cases import Answers, SpinCase, load_answers, load_spin_cases, parse_time

UP, DOWN, LEFT, RIGHT, SPIN = Arrow.UP, Arrow.DOWN, Arrow.LEFT, Arrow.RIGHT, Arrow.SPINNING
T0_NS = 5_000_000_000
STEP_NS = 16_666_667  # 60 fps


def _write_clip(root: Path, clip_id: str, *, video: str = "a.mp4", time_s: int = 83,
                stage_b: Sequence[Arrow] = (UP, SPIN, LEFT, SPIN), window: Sequence[int] = (1, 2, 3, 4),
                frames: int = 6, window_cut: bool = False, solved: bool | None = True, map_name: str = "Map A",
                batch: str = "20261118T120000Z", fps: float = 60.0, padded: bool = False) -> Path:
    """One clip folder; arrow i's frame k is a 9 x 9 square of grey 10 * i + k, so a test can tell crops apart."""
    spinning = [i for i, cls in enumerate(stage_b) if cls is SPIN]
    boxes = [[100.0 + 40 * i, 20.0, 130.0 + 40 * i, 50.5] for i in range(len(stage_b))]
    clip = {
        "video": video, "video_sha256": "0" * 64, "time_s": time_s, "fps": fps, "frame_wh": [1366, 768],
        "panel_xyxy": [90, 10, 260, 60] if boxes else None, "boxes": boxes, "stage_b": [int(c) for c in stage_b],
        "spinning": spinning, "window_ms": [300, 1300], "span_ms": [0, 2000], "window_cut": window_cut,
        "solved": solved, "map": map_name, "batch": batch,
    }
    clip_dir = root / "clips" / clip_id
    clip_dir.mkdir(parents=True)
    (clip_dir / "clip.json").write_text(json.dumps(clip), encoding="utf-8")
    for i in spinning:
        arrow_dir = clip_dir / f"arrow{i}"
        arrow_dir.mkdir()
        entries = [{"t_ns": T0_NS + k * STEP_NS, "window": k in window} for k in range(frames)]
        (arrow_dir / "frames.json").write_text(json.dumps({"padded": padded, "frames": entries}), encoding="utf-8")
        for k in range(frames):
            assert cv2.imwrite(str(arrow_dir / f"{k:04d}.png"), np.full((9, 9, 3), 10 * i + k, dtype=np.uint8))
    return clip_dir


def _cases(root: Path, span: bool = False) -> tuple[SpinCase, ...]:
    result = load_spin_cases(root, span=span)
    assert is_successful(result), result.failure()
    return result.unwrap()


def _grey(case: SpinCase) -> list[int]:
    return [int(crop[0, 0, 0]) for crop in case.series.crops]


# --- load_spin_cases ---------------------------------------------------------------------------------------------

def test_window_cases_are_the_spinning_arrows_window_frames(tmp_path: Path) -> None:
    _write_clip(tmp_path, "a_83", solved=None, padded=True)
    _write_clip(tmp_path, "b_200", video="b.mp4", time_s=200, stage_b=(SPIN, DOWN, RIGHT, UP), window=(0, 1),
                frames=3, fps=20.0, map_name="Map B", batch="20261118T130000Z", solved=False)
    cases = _cases(tmp_path)
    assert [(c.clip_id, c.arrow_index) for c in cases] == [("a_83", 1), ("a_83", 3), ("b_200", 0)]
    first = cases[0]
    assert (first.fps, first.map, first.solved, first.batch) == (60.0, "Map A", None, "20261118T120000Z")
    assert first.series.index == 1
    assert first.series.box_xyxy == (140.0, 20.0, 170.0, 50.5)
    assert first.series.padded is True
    assert _grey(first) == [11, 12, 13, 14]
    assert first.series.t_ns == tuple(T0_NS + k * STEP_NS for k in (1, 2, 3, 4))
    assert all(crop.shape == (9, 9, 3) and crop.dtype == np.uint8 for crop in first.series.crops)
    assert _grey(cases[1]) == [31, 32, 33, 34]
    last = cases[2]
    assert (last.fps, last.map, last.solved, last.batch) == (20.0, "Map B", False, "20261118T130000Z")
    assert _grey(last) == [0, 1]
    assert last.series.padded is False


def test_span_true_gives_every_span_frame(tmp_path: Path) -> None:
    _write_clip(tmp_path, "a_83")
    cases = _cases(tmp_path, span=True)
    assert [c.arrow_index for c in cases] == [1, 3]
    assert _grey(cases[0]) == [10, 11, 12, 13, 14, 15]
    assert cases[0].series.t_ns == tuple(T0_NS + k * STEP_NS for k in range(6))


def test_window_cut_clip_is_left_out_of_window_cases_and_kept_in_span(tmp_path: Path) -> None:
    _write_clip(tmp_path, "a_83", window_cut=True, window=(1, 2))
    _write_clip(tmp_path, "b_200", video="b.mp4", time_s=200)
    assert [c.clip_id for c in _cases(tmp_path)] == ["b_200", "b_200"]
    assert [c.clip_id for c in _cases(tmp_path, span=True)] == ["a_83", "a_83", "b_200", "b_200"]


def test_clip_without_spinning_arrow_or_panel_gives_no_case(tmp_path: Path) -> None:
    _write_clip(tmp_path, "a_83", stage_b=(UP, DOWN, LEFT, RIGHT))
    _write_clip(tmp_path, "b_200", video="b.mp4", time_s=200, stage_b=())  # no panel found: no boxes
    assert _cases(tmp_path) == ()
    assert _cases(tmp_path, span=True) == ()


def test_missing_crop_is_a_failure_naming_it(tmp_path: Path) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    (clip_dir / "arrow3" / "0002.png").unlink()
    result = load_spin_cases(tmp_path)
    assert not is_successful(result)
    assert str(clip_dir / "arrow3" / "0002.png") in result.failure()


def test_unreadable_crop_is_a_failure_naming_it(tmp_path: Path) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    (clip_dir / "arrow1" / "0001.png").write_bytes(b"not a png")
    result = load_spin_cases(tmp_path)
    assert not is_successful(result)
    assert str(clip_dir / "arrow1" / "0001.png") in result.failure()


def test_crop_outside_the_window_is_not_read_for_window_cases(tmp_path: Path) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    (clip_dir / "arrow1" / "0005.png").unlink()  # span-only frame
    assert len(_cases(tmp_path)) == 2
    assert not is_successful(load_spin_cases(tmp_path, span=True))


@pytest.mark.parametrize("missing", ["root", "clips"])
def test_missing_truth_folder_is_a_failure_naming_it(tmp_path: Path, missing: str) -> None:
    root = tmp_path / "spin_truth"
    if missing == "clips":
        root.mkdir()
    result = load_spin_cases(root)
    assert not is_successful(result)
    assert str(root if missing == "root" else root / "clips") in result.failure()


def test_clip_folder_without_clip_json_is_a_failure_naming_it(tmp_path: Path) -> None:
    (tmp_path / "clips" / "a_83").mkdir(parents=True)
    result = load_spin_cases(tmp_path)
    assert not is_successful(result)
    assert str(tmp_path / "clips" / "a_83" / "clip.json") in result.failure()


@pytest.mark.parametrize(("key", "value"), [
    ("fps", 0),
    ("fps", "60"),
    ("boxes", [[1, 2, 3]]),
    ("spinning", [7]),
    ("spinning", [1]),  # leaves out box 3, whose stage_b class is 4 (spinning)
    ("spinning", [0, 1, 3]),  # names box 0, a static UP
    ("stage_b", [0, 9, 2, 4]),
    ("window_cut", "no"),
    ("solved", "y"),
    ("map", None),
    ("batch", 3),
    ("time_s", -1),
])
def test_bad_clip_json_field_is_a_failure_naming_file_and_key(tmp_path: Path, key: str, value: object) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    path = clip_dir / "clip.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data[key] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    result = load_spin_cases(tmp_path)
    assert not is_successful(result)
    assert str(path) in result.failure() and key in result.failure()


@pytest.mark.parametrize("stage_b", [(SPIN, LEFT, SPIN), (UP, SPIN, LEFT, SPIN, DOWN)])
def test_clip_whose_box_count_is_not_0_or_4_is_a_failure(tmp_path: Path, stage_b: tuple[Arrow, ...]) -> None:
    """answers.csv letter i is joined to box i, so 3 or 5 boxes would score Hong's letters against the wrong arrows."""
    root = tmp_path / "spin_truth"
    clip_dir = _write_clip(root, "a_83", stage_b=stage_b)
    for result in (load_spin_cases(root), load_answers(_answers(tmp_path, "a.mp4,1:23,U R L D"), root)):
        assert not is_successful(result)
        assert str(clip_dir / "clip.json") in result.failure() and "boxes" in result.failure()


def test_clip_json_missing_a_key_or_not_json_is_a_failure(tmp_path: Path) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    path = clip_dir / "clip.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    del data["stage_b"]
    path.write_text(json.dumps(data), encoding="utf-8")
    assert "stage_b" in load_spin_cases(tmp_path).failure()
    path.write_text("{not json", encoding="utf-8")
    assert str(path) in load_spin_cases(tmp_path).failure()


@pytest.mark.parametrize("frames_json", [
    {"padded": False},
    {"padded": 1, "frames": [{"t_ns": 1, "window": True}]},
    {"padded": False, "frames": []},
    {"padded": False, "frames": [{"t_ns": 1.5, "window": True}]},
    {"padded": False, "frames": [{"t_ns": 1, "window": "y"}]},
    {"padded": False, "frames": [{"t_ns": 2, "window": True}, {"t_ns": 2, "window": True}]},
    [1, 2],
])
def test_bad_frames_json_is_a_failure_naming_it(tmp_path: Path, frames_json: object) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    path = clip_dir / "arrow1" / "frames.json"
    path.write_text(json.dumps(frames_json), encoding="utf-8")
    result = load_spin_cases(tmp_path, span=True)
    assert not is_successful(result)
    assert str(path) in result.failure()


def test_arrow_with_no_window_frame_is_a_failure_unless_span(tmp_path: Path) -> None:
    _write_clip(tmp_path, "a_83", window=())
    assert "window" in load_spin_cases(tmp_path).failure()
    assert len(_cases(tmp_path, span=True)) == 2


def test_crops_of_different_sizes_are_a_failure(tmp_path: Path) -> None:
    clip_dir = _write_clip(tmp_path, "a_83")
    assert cv2.imwrite(str(clip_dir / "arrow1" / "0002.png"), np.zeros((7, 9, 3), dtype=np.uint8))
    result = load_spin_cases(tmp_path)
    assert not is_successful(result)
    assert str(clip_dir / "arrow1") in result.failure()


# --- parse_time ----------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("text", "seconds"), [
    ("1:23", 83), ("0:01:23", 83), (" 01:23 ", 83), ("0:00", 0), ("75:10", 4510), ("1:02:03", 3723),
])
def test_parse_time_reads_m_ss_and_h_mm_ss(text: str, seconds: int) -> None:
    assert parse_time(text).unwrap() == seconds


@pytest.mark.parametrize("text", ["", "83", "1:5", "1:60", "1:2:03", "0:61:00", "a:bc", "-1:00", "1:23.5", "1:23:45:6"])
def test_parse_time_refuses_other_text_and_says_how_to_write_it(text: str) -> None:
    result = parse_time(text)
    assert not is_successful(result)
    assert "m:ss" in result.failure() and "h:mm:ss" in result.failure()


# --- load_answers --------------------------------------------------------------------------------------------------

def _answers(tmp_path: Path, *rows: str, header: str = "video,time,directions") -> Path:
    path = tmp_path / "answers.csv"
    path.write_text("\n".join((header, *rows)) + "\n", encoding="utf-8")
    return path


def _truth(tmp_path: Path) -> Path:
    """Clip a_83 (static UP at 0, LEFT at 2; spinning 1, 3) and clip b_200 (spinning 0; static DOWN, RIGHT, UP)."""
    root = tmp_path / "spin_truth"
    _write_clip(root, "a_83")
    _write_clip(root, "b_200", video="b.mp4", time_s=200, stage_b=(SPIN, DOWN, RIGHT, UP))
    return root


def _loaded(answers_csv: Path, truth: Path) -> Answers:
    result = load_answers(answers_csv, truth)
    assert is_successful(result), result.failure()
    return result.unwrap()


def test_load_answers_joins_the_spinning_letters(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, "a.mp4,1:23,U R L D", "b.mp4,3:20,L D R U"), truth)
    assert dict(answers.by_arrow) == {("a_83", 1): RIGHT, ("a_83", 3): DOWN, ("b_200", 0): LEFT}
    assert dict(answers.flagged) == {}
    assert answers.unmatched_lines == ()


def test_load_answers_joins_within_one_second_in_either_time_form(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, "a.mp4,0:01:24,U R L D", "b.mp4,3:19,L D R U"), truth)
    assert set(answers.by_arrow) == {("a_83", 1), ("a_83", 3), ("b_200", 0)}
    answers = _loaded(_answers(tmp_path, "a.mp4,1:25,U R L D", "b.mp4,3:18,L D R U"), truth)
    assert dict(answers.by_arrow) == {}
    assert answers.unmatched_lines == (2, 3)


def test_clip_with_no_answers_row_is_not_an_error(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, "b.mp4,3:20,L D R U"), truth)
    assert dict(answers.by_arrow) == {("b_200", 0): LEFT}
    assert answers.unmatched_lines == ()


def test_static_letter_that_differs_from_stage_b_flags_the_clip_and_keeps_its_spinning_letters(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, "a.mp4,1:23,U R R D", "b.mp4,3:20,L D R U"), truth)
    assert dict(answers.by_arrow) == {("a_83", 1): RIGHT, ("a_83", 3): DOWN, ("b_200", 0): LEFT}
    assert list(answers.flagged) == ["a_83"]
    reason = answers.flagged["a_83"]
    assert "letter 3 from the left" in reason and "line 2" in reason  # counted from 1, as Hong reads (R I2)
    for name in ("UP", "DOWN", "LEFT", "RIGHT"):  # the reason names no direction (check-answers prints it)
        assert name not in reason


def test_rows_with_no_clip_are_listed_by_line(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, "c.mp4,1:23,U R L D", "a.mp4,1:23,U R L D", "a.mp4,9:00,U D L R"), truth)
    assert answers.unmatched_lines == (2, 4)
    assert set(answers.by_arrow) == {("a_83", 1), ("a_83", 3)}


def test_comments_blank_lines_lower_case_letters_a_bom_and_any_case_header_are_accepted(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    path = tmp_path / "answers.csv"
    path.write_text("# my readings\nVideo,TIME,Directions\n\n# a.mp4,1:23,U D L R\na.mp4,1:23,u r l d\n",
                    encoding="utf-8-sig")
    answers = _loaded(path, truth)
    assert dict(answers.by_arrow) == {("a_83", 1): RIGHT, ("a_83", 3): DOWN}


def test_a_space_after_a_comma_before_a_quoted_part_keeps_the_quotes_working(tmp_path: Path) -> None:
    """Hong types the file by hand: `a.mp4, "1:23", "U R L D"` reads as `a.mp4,1:23,U R L D` (csv's
    skipinitialspace, as clips.csv's reader does; review C205-U4P3-R fyi)."""
    truth = _truth(tmp_path)
    answers = _loaded(_answers(tmp_path, 'a.mp4, "1:23", "U R L D"', '"b.mp4", 3:20, L D R U'), truth)
    assert dict(answers.by_arrow) == {("a_83", 1): RIGHT, ("a_83", 3): DOWN, ("b_200", 0): LEFT}
    assert dict(answers.flagged) == {} and answers.unmatched_lines == ()


@pytest.mark.parametrize("encoding", ["utf-16", "utf-16-le"])  # with and without a byte-order mark
def test_answers_file_not_saved_as_utf8_says_to_save_it_as_utf8(tmp_path: Path, encoding: str) -> None:
    truth = _truth(tmp_path)
    path = tmp_path / "answers.csv"
    path.write_text("video,time,directions\na.mp4,1:23,U R L D\n", encoding=encoding)
    result = load_answers(path, truth)
    assert not is_successful(result)
    assert str(path) in result.failure() and "save it as UTF-8" in result.failure()


def test_bad_lines_are_one_failure_with_every_line_number(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    path = _answers(tmp_path,
                    "a.mp4,1:23,U R L",      # line 2: three directions
                    "b.mp4,3:20,L X R U",    # line 3: a letter X
                    "a.mp4,1:2x,U R L D",    # line 4: bad time
                    "a.mp4,1:23",            # line 5: two columns
                    ",1:23,U R L D",         # line 6: no video
                    "c.mp4,1:23,U D L R",    # line 7: good format, no clip: listed beside the format errors
                    "a.mp4,D U R L,1:23")    # line 8: time and directions swapped
    result = load_answers(path, truth)
    assert not is_successful(result)
    message = result.failure()
    assert str(path) in message and "7 bad line(s)" in message
    for line in (2, 3, 4, 5, 6):
        assert f"line {line}," in message
    # so that one run of spin_truth check-answers names every line to fix (C205-U4P2)
    assert "line 7, the video and time parts: no clip" in message
    assert message.index("line 6,") < message.index("line 7,") < message.index("line 8,")
    assert "line 8, the time part" in message
    assert "line 2, the directions part: 3 letters" in message and "line 3, the directions part: letter 2" in message
    assert "line 4, the time part" in message and "line 5, 2 parts, not 3" in message
    assert "line 6, the video part: empty" in message
    assert "column" not in message  # the printed answers.csv help speaks of three parts, so the messages do too
    # it never echoes a cell: a time cell may hold the directions (review C205-U4P1-R I1)
    assert "U R L" not in message and "L X R U" not in message and "D U R L" not in message


def test_second_row_for_the_same_clip_is_a_bad_line(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    result = load_answers(_answers(tmp_path, "a.mp4,1:23,U R L D", "a.mp4,1:24,U L L D"), truth)
    assert not is_successful(result)
    assert "line 3," in result.failure() and "a_83" in result.failure() and "line 2" in result.failure()
    assert "line 3, the time part: a second row" in result.failure() and "column" not in result.failure()


def test_row_at_one_of_two_clips_1_s_apart_joins_that_clip(tmp_path: Path) -> None:
    """Both clips are within 1 s of each row; the one at exactly the row's time wins (review C205-U4P1-R m1)."""
    root = tmp_path / "spin_truth"
    _write_clip(root, "a_83")
    _write_clip(root, "a_84", time_s=84, stage_b=(SPIN, DOWN, RIGHT, UP))
    answers = _loaded(_answers(tmp_path, "a.mp4,1:23,U R L D", "a.mp4,1:24,L D R U"), root)
    assert dict(answers.by_arrow) == {("a_83", 1): RIGHT, ("a_83", 3): DOWN, ("a_84", 0): LEFT}


def test_row_between_two_close_clips_is_a_bad_line_whose_fix_works(tmp_path: Path) -> None:
    """A row 1 s from each of two clips is a bad line that names both clips' times; writing one of those times, as
    the fix text says, joins that clip."""
    root = tmp_path / "spin_truth"
    _write_clip(root, "a_83")
    _write_clip(root, "a_85", time_s=85, stage_b=(SPIN, DOWN, RIGHT, UP))
    result = load_answers(_answers(tmp_path, "a.mp4,1:24,L D R U"), root)
    assert not is_successful(result)
    message = result.failure()
    assert "line 2," in message and "a_83 at 1:23" in message and "a_85 at 1:25" in message
    assert "line 2, the time part: matches more than one clip" in message and "column" not in message
    answers = _loaded(_answers(tmp_path, "a.mp4,1:25,L D R U"), root)
    assert dict(answers.by_arrow) == {("a_85", 0): LEFT}


@pytest.mark.parametrize("header", ["video,time", "clip,time,directions", "a.mp4,1:23,U R L D"])
def test_wrong_header_is_a_failure(tmp_path: Path, header: str) -> None:
    truth = _truth(tmp_path)
    result = load_answers(_answers(tmp_path, "a.mp4,1:23,U R L D", header=header), truth)
    assert not is_successful(result)
    assert "video,time,directions" in result.failure()


def test_missing_answers_file_or_truth_is_a_failure_naming_it(tmp_path: Path) -> None:
    truth = _truth(tmp_path)
    missing_csv = tmp_path / "nope.csv"
    assert str(missing_csv) in load_answers(missing_csv, truth).failure()
    missing_truth = tmp_path / "no_truth"
    assert str(missing_truth) in load_answers(_answers(tmp_path, "a.mp4,1:23,U R L D"), missing_truth).failure()


def test_clip_json_time_s_that_is_not_whole_seconds_is_a_failure(tmp_path: Path) -> None:
    # ingest writes parse_time's whole seconds; the exact-time join of answers.csv rows relies on it (C205-U4P1-RR n2)
    clip_dir = _write_clip(tmp_path, "a_83", time_s=83)
    path = clip_dir / "clip.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    data["time_s"] = 83.0
    path.write_text(json.dumps(data), encoding="utf-8")
    assert is_successful(load_spin_cases(tmp_path))  # 83.0 is whole
    data["time_s"] = 83.5
    path.write_text(json.dumps(data), encoding="utf-8")
    for result in (load_spin_cases(tmp_path), load_answers(_answers(tmp_path, "a.mp4,1:23,U R L D"), tmp_path)):
        message = result.failure()
        assert str(path) in message and "time_s must be whole seconds" in message
