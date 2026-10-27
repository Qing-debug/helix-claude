"""Rune solver dependency pins and the import-linter contracts that guard the rune package."""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


def test_requirements_rune_pins_are_exact():
    lines = (REPO / "requirements-rune.txt").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "-r requirements.txt",
        "torch==2.12.1",
        "torchvision==0.27.1",
        "ultralytics==8.4.90",
    ]
    assert not any("onnx" in line.lower() for line in lines)


def test_requirements_dev_includes_rune_file():
    lines = [
        line.strip() for line in (REPO / "requirements-dev.txt").read_text(encoding="utf-8").splitlines()
    ]
    assert "-r requirements-rune.txt" in lines
    assert "-r requirements.txt" not in lines


@pytest.mark.slow
@pytest.mark.skipif(sys.platform != "win32", reason="D1 pins PyPI's Windows CPU wheel; Linux PyPI torch is CUDA")
def test_rune_stack_imports_on_cpu(tmp_path):
    # A subprocess only to keep ultralytics' settings.json out of the user profile: it reads YOLO_CONFIG_DIR at import
    # time, and an in-process import (earlier tests may already have imported it) could not be redirected to tmp_path.
    # The winrt/torch DLL clash is not the reason: the root conftest.py solves it (tests/CLAUDE.md:18).
    env = {**os.environ, "YOLO_CONFIG_DIR": str(tmp_path)}
    code = "import ultralytics, torch, torchvision; print('TORCH_CUDA', torch.version.cuda)"
    done = subprocess.run([sys.executable, "-c", code], cwd=REPO, env=env, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    # ultralytics prints its first-run settings notice to stdout, so match a marker line, not the whole output.
    assert "TORCH_CUDA None" in done.stdout.splitlines()


def test_import_linter_contracts_g_and_h():
    with (REPO / "pyproject.toml").open("rb") as f:
        contracts = tomllib.load(f)["tool"]["importlinter"]["contracts"]
    by_name = {c["name"]: c for c in contracts}
    assert by_name["g route not rune_solver"] == {
        "name": "g route not rune_solver",
        "type": "forbidden",
        "source_modules": ["src.route"],
        "forbidden_modules": ["src.rune_solver"],
    }
    assert by_name["h rune_solver not gui/main"] == {
        "name": "h rune_solver not gui/main",
        "type": "forbidden",
        "source_modules": ["src.rune_solver"],
        "forbidden_modules": ["src.gui", "src.main"],
    }
