"""Stages Helix's rune data into the gitignored data/runes/ (plan contract R2, task C2).

    python -m src.rune_solver.harness.stage --helix PATH --out data/runes

Reads the Helix checkout at --helix and never writes there. Copies the R2 sets, writes panels.csv (the Stage B test
panels, image_path rewritten to frames/<name>) and MANIFEST.json (the sha256 of every file written). Refuses (exit 2)
when --out is not inside the repo's data/ folder, when --helix has no Stage B dataset, or when --out already holds a
staging. Every check and every source file is validated before the first write.
"""

import argparse
import csv
import hashlib
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.rune_solver.eval_sets import PANEL_COLUMNS

STAGE_A_DATASET = Path("modeltraining/stage_a/dataset")
STAGE_B_DATASET = Path("modeltraining/stage_b/dataset")
PANELS_CSV = Path("data/rune_spinning_mining/panels.csv")
NEGATIVES = Path("data/rune_dedup_DETERMINISTIC/kept/negatives")
SPAWN_FRAMES = Path("data/rune_dedup_DETERMINISTIC/kept/stage_a")
BURST_FRAMES = Path("debugging_scripts/burst_frames")
SPLITS = ("train", "val", "test")
# What an existing staging holds (R2). A later tool's own subfolder under data/runes/ is not in this list.
STAGED_NAMES = ("MANIFEST.json", "panels.csv", "stage_a", "stage_b", "frames", "negatives", "spawn_frames", "bursts")


@dataclass(frozen=True)
class _Copy:
    src: Path
    rel: str  # relative to --out, POSIX separators


@dataclass(frozen=True)
class _Plan:
    copies: tuple[_Copy, ...]
    panels: tuple[dict[str, str], ...]  # panels.csv rows, image_path already rewritten


@dataclass(frozen=True)
class StageSummary:
    out: Path
    files: int
    frames_joined: int


def _repo_root() -> Path:
    return Path(__file__).resolve().parents[3]


def _tree(src_dir: Path, rel_prefix: str) -> Result[tuple[_Copy, ...], str]:
    """Every file under src_dir (recursively), copied to rel_prefix/<the same relative path>."""
    if not src_dir.is_dir():
        return Failure(f"missing Helix folder: {src_dir}")
    files = sorted(p for p in src_dir.rglob("*") if p.is_file())
    return Success(tuple(_Copy(p, f"{rel_prefix}/{p.relative_to(src_dir).as_posix()}") for p in files))


def _panel_rows(helix: Path, panel_ids: set[str]) -> Result[tuple[dict[str, str], ...], str]:
    path = helix / PANELS_CSV
    if not path.is_file():
        return Failure(f"missing Helix file: {path}")
    try:
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            missing = [c for c in PANEL_COLUMNS if c not in (reader.fieldnames or ())]
            if missing:
                return Failure(f"{path}: missing columns {missing}")
            rows = tuple({c: row[c] for c in PANEL_COLUMNS} for row in reader if row["panel_id"] in panel_ids)
    except (OSError, UnicodeDecodeError, csv.Error) as exc:
        return Failure(f"{path}: cannot read panels.csv: {exc}")
    return Success(rows)


def _plan(helix: Path) -> Result[_Plan, str]:
    trees: list[Result[tuple[_Copy, ...], str]] = []
    for split in SPLITS:
        for kind in ("images", "labels"):
            trees.append(_tree(helix / STAGE_A_DATASET / kind / split, f"stage_a/{kind}/{split}"))
    stage_b_images = _tree(helix / STAGE_B_DATASET / "images" / "test", "stage_b/images/test")
    trees.append(stage_b_images)
    trees.append(_tree(helix / STAGE_B_DATASET / "labels" / "test", "stage_b/labels/test"))
    trees.append(_tree(helix / NEGATIVES, "negatives"))
    trees.append(_tree(helix / SPAWN_FRAMES, "spawn_frames"))
    burst_dirs = helix / BURST_FRAMES
    if not burst_dirs.is_dir():
        return Failure(f"missing Helix folder: {burst_dirs}")
    for burst in sorted(p for p in burst_dirs.iterdir() if p.is_dir()):
        trees.append(_tree(burst, f"bursts/{burst.name}"))

    copies: list[_Copy] = []
    for tree in trees:
        if not is_successful(tree):
            return Failure(tree.failure())
        copies.extend(tree.unwrap())

    panel_ids = {Path(c.rel).stem for c in stage_b_images.unwrap()}  # every failed tree returned above
    rows_result = _panel_rows(helix, panel_ids)
    if not is_successful(rows_result):
        return Failure(rows_result.failure())

    frame_src: dict[str, Path] = {}
    panels: list[dict[str, str]] = []
    for row in rows_result.unwrap():
        src = helix / row["image_path"]
        if not src.is_file():
            return Failure(f"missing frame for panel {row['panel_id']}: {src}")
        name = Path(row["image_path"]).name
        if frame_src.setdefault(name, src) != src:
            return Failure(f"two frames are named {name!r}: {frame_src[name]} and {src}")
        panels.append({**row, "image_path": f"frames/{name}"})
    copies.extend(_Copy(src, f"frames/{name}") for name, src in frame_src.items())
    return Success(_Plan(copies=tuple(copies), panels=tuple(panels)))


def _check_out(out: Path, repo_root: Path) -> Result[None, str]:
    data = (repo_root / "data").resolve()
    resolved = out.resolve()
    if resolved == data or not resolved.is_relative_to(data):
        return Failure(f"--out {out} is not inside {repo_root / 'data'}; the staging goes under the repo's data/ folder")
    for name in STAGED_NAMES:
        if (out / name).exists():
            return Failure(f"{out / name} already exists, so {out} holds a staging; delete it to restage")
    return Success(None)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _helix_head(helix: Path) -> str | None:
    if not (helix / ".git").exists():
        return None
    try:
        proc = subprocess.run(
            ["git", "-C", str(helix), "rev-parse", "--short", "HEAD"], capture_output=True, text=True, check=False
        )
    except OSError:
        return None
    head = proc.stdout.strip()
    return head if proc.returncode == 0 and head else None


def _write(plan: _Plan, out: Path, helix: Path) -> Result[StageSummary, str]:
    copied: list[tuple[str, str]] = []
    for copy in plan.copies:
        dst = out / copy.rel
        try:
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(copy.src, dst)
        except OSError as exc:
            return Failure(f"cannot copy {copy.src} to {dst}: {exc}")
        copied.append((copy.rel, _sha256(dst)))

    panels_path = out / "panels.csv"
    with panels_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=PANEL_COLUMNS)
        writer.writeheader()
        writer.writerows(plan.panels)
    copied.append(("panels.csv", _sha256(panels_path)))

    manifest = {
        "source": str(helix.resolve()),
        "helix_head": _helix_head(helix),
        "copied": [[rel, sha] for rel, sha in sorted(copied)],
    }
    (out / "MANIFEST.json").write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return Success(StageSummary(out=out, files=len(copied) + 1, frames_joined=len(plan.panels)))


def stage(helix: Path, out: Path, repo_root: Path) -> Result[StageSummary, str]:
    """Validates everything first, then copies. `out` is absolute; it must sit under repo_root/data/."""
    if not (helix / STAGE_B_DATASET).is_dir():
        return Failure(f"{helix} is not a Helix checkout: {helix / STAGE_B_DATASET} not found")
    checked = _check_out(out, repo_root)
    if not is_successful(checked):
        return Failure(checked.failure())
    plan = _plan(helix)
    if not is_successful(plan):
        return Failure(plan.failure())
    return _write(plan.unwrap(), out, helix)


def run(argv: Sequence[str], repo_root: Path | None = None) -> int:
    """CLI entry. Returns the exit code: 0 staged, 2 refused or failed (the message goes to stderr)."""
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.harness.stage", description="Stage Helix's rune data into data/runes/ (R2)."
    )
    parser.add_argument("--helix", required=True, type=Path, help="Helix checkout; only read")
    parser.add_argument("--out", required=True, type=Path, help="staging folder under the repo's data/ folder")
    args = parser.parse_args(list(argv))
    root = _repo_root() if repo_root is None else repo_root
    result = stage(args.helix, root / args.out, root)
    if not is_successful(result):
        print(result.failure(), file=sys.stderr)
        return 2
    summary = result.unwrap()
    print(f"staged {summary.files} files and joined {summary.frames_joined} frames into {summary.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(run(sys.argv[1:]))
