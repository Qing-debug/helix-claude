import csv
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from src.rune_solver.harness.stage import run

REPO_ROOT = Path(__file__).resolve().parents[2]
PANELS_HEADER = ["panel_id", "image_path", "x1", "y1", "x2", "y2"]


def _write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def _build_helix(helix: Path) -> None:
    """A fake Helix tree with the folders `stage` reads. Nothing here is real data."""
    sb = helix / "modeltraining" / "stage_b" / "dataset"
    for panel_id in ("stage_a_00001", "stage_a_00002"):
        _write(sb / "images" / "test" / f"{panel_id}.png", f"img {panel_id}".encode())
        _write(sb / "labels" / "test" / f"{panel_id}.txt", b"0 0.5 0.5 0.1 0.5\n4 0.2 0.5 0.1 0.5\n")
    _write(sb / "images" / "train" / "stage_a_00009.png", b"train image, not staged")
    _write(sb / "labels" / "train" / "stage_a_00009.txt", b"0 0.5 0.5 0.1 0.5\n")

    sa = helix / "modeltraining" / "stage_a" / "dataset"
    for split in ("train", "val", "test"):
        _write(sa / "images" / split / f"a_{split}.jpg", f"full {split}".encode())
        _write(sa / "labels" / split / f"a_{split}.txt", b"0 0.4968 0.3717 0.2113 0.0804\n")

    rsm = helix / "data" / "rune_spinning_mining"
    _write(rsm / "frames" / "f1.png", b"frame one")
    _write(rsm / "frames" / "f2.png", b"frame two")
    _write(rsm / "frames" / "f9.png", b"frame of a panel outside the test split")
    rows = [
        {"panel_id": "stage_a_00001", "image_path": "data/rune_spinning_mining/frames/f1.png",
         "x1": "1", "y1": "2", "x2": "3", "y2": "4", "final_label": "plain"},
        {"panel_id": "stage_a_00002", "image_path": "data/rune_spinning_mining/frames/f2.png",
         "x1": "5", "y1": "6", "x2": "7", "y2": "8", "final_label": "wobble"},
        {"panel_id": "stage_a_00009", "image_path": "data/rune_spinning_mining/frames/f9.png",
         "x1": "9", "y1": "9", "x2": "10", "y2": "10", "final_label": "plain"},
    ]
    with (rsm / "panels.csv").open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=[*PANELS_HEADER, "final_label"])
        writer.writeheader()
        writer.writerows(rows)

    dedup = helix / "data" / "rune_dedup_DETERMINISTIC" / "kept"
    _write(dedup / "negatives" / "n1.png", b"negative")
    _write(dedup / "stage_a" / "Region A" / "Map 1 x 2 - en" / "s1.jpg", b"spawn frame")
    _write(helix / "debugging_scripts" / "burst_frames" / "2026-08-23_19-44-41-893" / "000001.png", b"burst")


def _snapshot(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes() for p in root.rglob("*") if p.is_file()}


@pytest.fixture
def helix(tmp_path: Path) -> Path:
    root = tmp_path / "helix"
    _build_helix(root)
    return root


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    root = tmp_path / "repo"
    (root / "data").mkdir(parents=True)
    return root


def test_copies_the_staged_sets_and_writes_panels_csv_and_manifest(helix, repo):
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 0
    out = repo / "data" / "runes"

    def same(rel: str, src: Path) -> None:
        assert (out / rel).read_bytes() == src.read_bytes(), rel

    sb = helix / "modeltraining" / "stage_b" / "dataset"
    same("stage_b/images/test/stage_a_00001.png", sb / "images" / "test" / "stage_a_00001.png")
    same("stage_b/labels/test/stage_a_00002.txt", sb / "labels" / "test" / "stage_a_00002.txt")
    assert not (out / "stage_b" / "images" / "train").exists()
    same("stage_a/images/val/a_val.jpg", helix / "modeltraining/stage_a/dataset/images/val/a_val.jpg")
    same("stage_a/labels/test/a_test.txt", helix / "modeltraining/stage_a/dataset/labels/test/a_test.txt")
    same("frames/f1.png", helix / "data/rune_spinning_mining/frames/f1.png")
    assert not (out / "frames" / "f9.png").exists()
    same("negatives/n1.png", helix / "data/rune_dedup_DETERMINISTIC/kept/negatives/n1.png")
    same("spawn_frames/Region A/Map 1 x 2 - en/s1.jpg",
         helix / "data/rune_dedup_DETERMINISTIC/kept/stage_a/Region A/Map 1 x 2 - en/s1.jpg")
    same("bursts/2026-08-23_19-44-41-893/000001.png",
         helix / "debugging_scripts/burst_frames/2026-08-23_19-44-41-893/000001.png")

    with (out / "panels.csv").open(encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert list(rows[0].keys()) == PANELS_HEADER
    assert [r["panel_id"] for r in rows] == ["stage_a_00001", "stage_a_00002"]
    assert rows[0]["image_path"] == "frames/f1.png"
    assert rows[1]["image_path"] == "frames/f2.png"

    manifest = json.loads((out / "MANIFEST.json").read_text(encoding="utf-8"))
    assert set(manifest) == {"source", "helix_head", "copied"}
    assert manifest["helix_head"] is None  # the fake tree has no git repository
    copied = {rel: sha for rel, sha in manifest["copied"]}
    on_disk = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - {"MANIFEST.json"}
    assert set(copied) == on_disk
    for rel, sha in copied.items():
        assert hashlib.sha256((out / rel).read_bytes()).hexdigest() == sha, rel


def test_helix_tree_is_byte_identical_after_the_run(helix, repo):
    before = _snapshot(helix)
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 0
    assert _snapshot(helix) == before


def test_missing_helix_source_refuses_before_writing(helix, repo, capsys):
    shutil.rmtree(helix / "data" / "rune_dedup_DETERMINISTIC" / "kept" / "negatives")
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 2
    assert "negatives" in capsys.readouterr().err
    assert not (repo / "data" / "runes").exists()


@pytest.mark.parametrize(
    "existing",
    [
        ("MANIFEST.json",),
        ("stage_b",),
        ("frames",),
        ("panels.csv",),
    ],
)
def test_refuses_an_out_that_already_holds_a_staging(helix, repo, capsys, existing):
    out = repo / "data" / "runes"
    target = out.joinpath(*existing)
    if target.suffix:
        _write(target, b"old")
    else:
        (target / "old.txt").parent.mkdir(parents=True)
        (target / "old.txt").write_bytes(b"old")
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 2
    err = capsys.readouterr().err
    assert str(target) in err
    assert not (out / "stage_a").exists()


def test_an_out_holding_another_tools_subfolder_is_not_refused(helix, repo):
    _write(repo / "data" / "runes" / "spawn" / "base" / "report.txt", b"another tool")
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 0
    assert (repo / "data" / "runes" / "stage_b" / "images" / "test" / "stage_a_00001.png").exists()


@pytest.mark.parametrize("out", ["data", "elsewhere"])
def test_refuses_an_out_that_is_not_inside_the_repos_data_folder(helix, repo, capsys, out):
    assert run(["--helix", str(helix), "--out", out], repo_root=repo) == 2
    assert out in capsys.readouterr().err
    assert not (repo / "elsewhere").exists()


def test_refuses_a_helix_folder_without_the_stage_b_dataset(helix, repo, capsys):
    shutil.rmtree(helix / "modeltraining" / "stage_b" / "dataset")
    assert run(["--helix", str(helix), "--out", "data/runes"], repo_root=repo) == 2
    assert str(helix / "modeltraining" / "stage_b" / "dataset") in capsys.readouterr().err
    assert not (repo / "data" / "runes").exists()


@pytest.mark.slow
def test_cli_refusal_exits_2_without_writing(helix, tmp_path):
    outside = tmp_path / "outside"
    proc = subprocess.run(
        [sys.executable, "-m", "src.rune_solver.harness.stage", "--helix", str(helix), "--out", str(outside)],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 2
    assert not outside.exists()
