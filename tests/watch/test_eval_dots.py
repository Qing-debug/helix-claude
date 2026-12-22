"""The dot scorer (src/watch/harness/eval_dots.py, Feature D plan Task 3).

Synthetic PNGs in `tmp_path` (never Hong's screenshots), drawn like tests/watch/test_dots.py draws them (a copy of its
helper: the tests directories are not packages, so a test file cannot import another's names): a dark background, a dot as
a filled colour core, a 1 px dark outline, then a light grey ring.
"""

import weakref
from pathlib import Path

import cv2
import numpy as np
import pytest

from src.watch import dots
from src.watch.dots import DOT_CLASSES, DotClass
from src.watch.harness import eval_dots

BG = (20, 24, 30)
OUTLINE_RGB = (95, 95, 95)
RING_RGB = (190, 190, 190)
OUTLINE_PX = 1
RING_PX = 2
STRANGER_RGB = (219, 6, 6)
PARTY_RGB = (210, 146, 44)
OWN_RGB = (226, 206, 48)
DIAMOND_PART_RGB = (230, 172, 24)  # frame_000400.png: the part of the diamond the own dot leaves


def frame(w: int = 120, h: int = 90) -> np.ndarray:
    img = np.empty((h, w, 3), np.uint8)
    img[:] = BG
    return img


def box(img: np.ndarray, x0: int, y0: int, w: int, h: int, rgb) -> None:
    img[y0:y0 + h, x0:x0 + w] = rgb


def draw_dot(img: np.ndarray, cx: int, cy: int, w: int, h: int, rgb) -> None:
    """A whole dot: the grey ring, the dark outline, then a w x h core centred on (cx, cy)."""
    x0, y0 = cx - w // 2, cy - h // 2
    pad = OUTLINE_PX + RING_PX
    box(img, x0 - pad, y0 - pad, w + 2 * pad, h + 2 * pad, RING_RGB)
    box(img, x0 - OUTLINE_PX, y0 - OUTLINE_PX, w + 2 * OUTLINE_PX, h + 2 * OUTLINE_PX, OUTLINE_RGB)
    box(img, x0, y0, w, h, rgb)


def clean_img() -> np.ndarray:
    """What every negative frame holds: only the player's own dot."""
    img = frame()
    draw_dot(img, 60, 40, 6, 6, OWN_RGB)
    return img


def stranger_img() -> np.ndarray:
    img = frame()
    draw_dot(img, 40, 30, 7, 8, STRANGER_RGB)
    return img


def party_img() -> np.ndarray:
    img = frame()
    draw_dot(img, 40, 30, 9, 9, PARTY_RGB)
    return img


def save(path: Path, rgb: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    assert cv2.imwrite(str(path), cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))


def write_frames(folder: Path, images: list[np.ndarray]) -> Path:
    for i, img in enumerate(images):
        save(folder / f"frame_{i:06d}.png", img)
    return folder


def positives_dir(tmp_path: Path, **classes: list[np.ndarray]) -> Path:
    root = tmp_path / "positives"
    root.mkdir(exist_ok=True)
    for name, images in classes.items():
        for i, img in enumerate(images):
            save(root / name / f"p{i}.png", img)
    return root


def negatives_list(tmp_path: Path, *folders: list[np.ndarray]) -> Path:
    """One folder of frame_*.png per list of images, and the list file naming them (absolute paths, one per line)."""
    listed = [write_frames(tmp_path / f"neg{i}", images) for i, images in enumerate(folders)]
    listing = tmp_path / "folders.txt"
    listing.write_text("".join(f"{folder}\n" for folder in listed), encoding="utf-8")
    return listing


def run(positives: Path, listing: Path) -> int:
    return eval_dots.main(["--positives", str(positives), "--negatives", str(listing)])


def verdicts(out: str) -> list[str]:
    return [line for line in out.splitlines() if line.endswith((" PASS", " FAIL"))]


def good_sets(tmp_path: Path) -> tuple[Path, Path]:
    return (positives_dir(tmp_path, stranger=[stranger_img()], party=[party_img()]),
            negatives_list(tmp_path, [clean_img(), clean_img()]))


def test_all_hit_and_clean_negatives_pass(tmp_path, capsys):
    pos = positives_dir(tmp_path, stranger=[stranger_img(), stranger_img()], party=[party_img(), party_img()])
    neg = negatives_list(tmp_path, [clean_img() for _ in range(5)])
    assert run(pos, neg) == 0
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger PASS", "party PASS", "negatives PASS", "negatives (all classes) PASS"]
    assert "stranger: 2/2 frames hit" in out
    assert "party: 2/2 frames hit" in out
    assert "negatives: 5 frames scanned from 1 listed folder(s); counted classes: party, stranger" in out


def test_a_missed_positive_fails_its_class(tmp_path, capsys):
    pos = positives_dir(tmp_path, stranger=[stranger_img(), clean_img()], party=[party_img()])
    neg = negatives_list(tmp_path, [clean_img()])
    assert run(pos, neg) == 1
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger FAIL", "party PASS", "negatives PASS", "negatives (all classes) PASS"]
    assert "stranger: 1/2 frames hit" in out
    assert "p1.png: 0 stranger dots" in out  # the frame with the fewest dots is named


def test_one_counted_dot_on_a_negative_fails(tmp_path, capsys):
    pos, _ = good_sets(tmp_path)
    neg = negatives_list(tmp_path, [clean_img(), clean_img(), stranger_img(), clean_img()])
    assert run(pos, neg) == 1
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger PASS", "party PASS", "negatives FAIL", "negatives (all classes) FAIL"]
    assert "frame_000002.png" in out  # the frame is named, with its dot
    assert "stranger (40.0, 29.5) 7x8 area 56" in out


def test_an_uncounted_dot_on_a_negative_fails_only_the_all_classes_line(tmp_path, capsys, monkeypatch):
    pos, _ = good_sets(tmp_path)
    neg = negatives_list(tmp_path, [clean_img(), party_img()])
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger"}))
    assert run(pos, neg) == 1
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger PASS", "party PASS", "negatives PASS", "negatives (all classes) FAIL"]
    assert "frame_000001.png" in out
    # The scorer reads COUNTED when it runs: with party counted too, the same frame fails the counted line as well.
    monkeypatch.setattr(dots, "COUNTED", frozenset({"stranger", "party"}))
    assert run(pos, neg) == 1
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger PASS", "party PASS", "negatives FAIL", "negatives (all classes) FAIL"]
    assert "counted classes: party, stranger" in out


def test_a_positive_frame_with_only_the_diamond_is_a_miss(tmp_path, capsys):
    # The own dot with the 4x8 diamond part against it (Task 2's own-marker case) is not a party hit.
    img = frame()
    box(img, 30, 30, 6, 6, OWN_RGB)
    box(img, 36, 30, 4, 8, DIAMOND_PART_RGB)
    pos = positives_dir(tmp_path, stranger=[stranger_img()], party=[img])  # every row needs its folder (PD198-R3-EXIT2)
    neg = negatives_list(tmp_path, [clean_img()])
    assert run(pos, neg) == 1
    out = capsys.readouterr().out
    assert verdicts(out) == ["stranger PASS", "party FAIL", "negatives PASS", "negatives (all classes) PASS"]
    assert "party: 0/1 frames hit" in out


def test_missing_folder_exits_2(tmp_path, capsys):
    pos, listing = good_sets(tmp_path)
    missing_listed = tmp_path / "missing_folders.txt"
    missing_listed.write_text(f"{tmp_path / 'no_such_frames'}\n", encoding="utf-8")
    for args, named in [((tmp_path / "no_positives", listing), "no_positives"),
                        ((pos, tmp_path / "no_list.txt"), "no_list.txt"),
                        ((pos, missing_listed), "no_such_frames")]:
        assert run(*args) == 2
        captured = capsys.readouterr()
        assert named in captured.err
        assert verdicts(captured.out) == []  # nothing is scored


def test_an_empty_negatives_folder_exits_2(tmp_path, capsys):
    # PD197-T1 review item: a listed folder with no frame_*.png must not score zero frames and print PASS.
    pos, _ = good_sets(tmp_path)
    empty = tmp_path / "empty_frames"
    empty.mkdir()
    listing = tmp_path / "folders.txt"
    listing.write_text(f"{empty}\n", encoding="utf-8")
    assert run(pos, listing) == 2
    captured = capsys.readouterr()
    assert str(empty) in captured.err
    assert verdicts(captured.out) == []


def test_a_run_folder_listed_instead_of_its_frames_folder_exits_2(tmp_path, capsys):
    # The frames sit in <run>/frames/, and the scorer does not recurse: listing the run folder finds none.
    pos, _ = good_sets(tmp_path)
    run_folder = tmp_path / "run"
    write_frames(run_folder / "frames", [clean_img(), clean_img()])
    listing = tmp_path / "folders.txt"
    listing.write_text(f"{run_folder}\n", encoding="utf-8")
    assert run(pos, listing) == 2
    captured = capsys.readouterr()
    assert str(run_folder) in captured.err
    assert verdicts(captured.out) == []


def test_a_good_folder_does_not_hide_an_empty_one(tmp_path, capsys):
    pos, listing = good_sets(tmp_path)
    empty = tmp_path / "empty_frames"
    empty.mkdir()
    with listing.open("a", encoding="utf-8") as f:
        f.write(f"{empty}\n")
    assert run(pos, listing) == 2
    assert str(empty) in capsys.readouterr().err


def test_a_positives_folder_with_no_class_row_exits_2(tmp_path, capsys):
    pos = positives_dir(tmp_path, stranger=[stranger_img()], friend=[party_img()])
    neg = negatives_list(tmp_path, [clean_img()])
    assert run(pos, neg) == 2
    captured = capsys.readouterr()
    assert "friend" in captured.err
    assert "FAIL" not in captured.out + captured.err
    assert verdicts(captured.out) == []


@pytest.mark.parametrize("present", ["stranger", "party"])
def test_a_class_row_with_no_folder_exits_2(tmp_path, capsys, present):
    # PD198-R3-EXIT2: exit 0 would pass every class while one was never scored.
    images = {"stranger": [stranger_img()], "party": [party_img()]}
    missing = "party" if present == "stranger" else "stranger"
    pos = positives_dir(tmp_path, **{present: images[present]})
    neg = negatives_list(tmp_path, [clean_img()])
    assert run(pos, neg) == 2
    captured = capsys.readouterr()
    assert f"'{missing}'" in captured.err  # the class
    assert str(pos / missing) in captured.err  # and the folder expected
    assert captured.out == ""
    assert verdicts(captured.out) == []


@pytest.mark.parametrize("what", ["empty class folder", "no class folder", "empty list file", "unreadable positive",
                                  "unreadable negative"])
def test_a_setup_that_would_score_nothing_exits_2(tmp_path, capsys, what):
    pos, listing = good_sets(tmp_path)
    if what == "empty class folder":
        (pos / "stranger" / "p0.png").unlink()
    elif what == "no class folder":
        pos = tmp_path / "bare"
        pos.mkdir()
    elif what == "empty list file":
        listing.write_text("\n", encoding="utf-8")
    elif what == "unreadable positive":
        (pos / "stranger" / "p0.png").write_bytes(b"not a png")
    else:
        (tmp_path / "neg0" / "frame_000001.png").write_bytes(b"not a png")
    assert run(pos, listing) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert verdicts(captured.out) == []  # a frame that cannot be read is not scored as a clean negative


def test_negatives_are_read_from_the_list_file(tmp_path, capsys):
    pos, _ = good_sets(tmp_path)
    listing = negatives_list(tmp_path, [clean_img(), clean_img()], [clean_img(), clean_img()])
    write_frames(tmp_path / "not_listed", [stranger_img(), stranger_img(), stranger_img()])  # would fail if it were read
    assert run(pos, listing) == 0
    out = capsys.readouterr().out
    assert "negatives: 4 frames scanned from 2 listed folder(s)" in out
    assert verdicts(out)[-2:] == ["negatives PASS", "negatives (all classes) PASS"]


def test_frames_are_loaded_one_at_a_time(monkeypatch, tmp_path):
    pos = positives_dir(tmp_path, stranger=[stranger_img(), stranger_img()], party=[party_img(), party_img()])
    neg = negatives_list(tmp_path, [clean_img() for _ in range(5)])
    real = eval_dots.load_frame
    loaded: list[weakref.ReferenceType[np.ndarray]] = []
    alive_at_each_load: list[int] = []

    def spy(path: Path):
        alive_at_each_load.append(sum(ref() is not None for ref in loaded))
        rgb = real(path)
        assert rgb is not None
        loaded.append(weakref.ref(rgb))
        return rgb

    monkeypatch.setattr(eval_dots, "load_frame", spy)
    assert run(pos, neg) == 0
    assert len(loaded) == 9  # 4 positives, 5 negatives, each read once
    # When a frame is loaded, at most the previous one (still named by the loop's variable) is alive: no list of frames.
    assert max(alive_at_each_load) <= 1


def test_the_scorer_passes_the_classes_explicitly(monkeypatch, tmp_path):
    # find_dots' default is DOT_CLASSES as of the module's definition (PD198-R2 m1): scoring code names the classes.
    seen: list[tuple[tuple, dict]] = []
    real = dots.find_dots

    def spy(rgb, *args, **kwargs):
        seen.append((args, kwargs))
        return real(rgb, *args, **kwargs)

    monkeypatch.setattr(dots, "find_dots", spy)
    pos, listing = good_sets(tmp_path)
    assert run(pos, listing) == 0
    assert len(seen) == 4
    assert all(args == () and kwargs == {"classes": dots.DOT_CLASSES} for args, kwargs in seen)


def test_a_class_row_added_to_DOT_CLASSES_is_scored(monkeypatch, tmp_path, capsys):
    friend = DotClass("friend", (((110, 150, 180), (120, 255, 255)),))
    monkeypatch.setattr(dots, "DOT_CLASSES", DOT_CLASSES + (friend,))
    img = frame()
    draw_dot(img, 40, 30, 7, 8, (30, 60, 220))  # HSV H 115
    pos = positives_dir(tmp_path, stranger=[stranger_img()], party=[party_img()], friend=[img])
    neg = negatives_list(tmp_path, [clean_img()])
    assert run(pos, neg) == 0
    assert verdicts(capsys.readouterr().out) == ["stranger PASS", "party PASS", "friend PASS", "negatives PASS",
                                                 "negatives (all classes) PASS"]


def test_the_dot_ranges_are_printed_for_tuning(tmp_path, capsys):
    pos = positives_dir(tmp_path, stranger=[stranger_img()], party=[party_img()])
    neg = negatives_list(tmp_path, [clean_img(), party_img(), party_img()])
    run(pos, neg)
    out = capsys.readouterr().out
    h, s, v = (int(c) for c in cv2.cvtColor(np.array([[STRANGER_RGB]], np.uint8), cv2.COLOR_RGB2HSV)[0, 0])
    # the one party dot of the positives and the two of the negatives are counted apart
    positives_part, negatives_part = out.split("dots found in negative frames")
    positives_part = positives_part.split("dots found in positive frames")[1]
    assert f"stranger: n=1, H {h}-{h}, S {s}-{s}, V {v}-{v}, w 7-7, h 8-8, area 56-56" in positives_part
    assert "party: n=1," in positives_part
    assert "party: n=2," in negatives_part
    assert "stranger:" not in negatives_part  # no stranger dot on the negatives
