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
    # A fresh process, so the first `import ultralytics` really happens: earlier tests may already have imported it in
    # the pytest process, and then this import would check nothing. YOLO_CONFIG_DIR is set to tmp_path for the child
    # only. The pytest process already has the variable set by the root conftest.py, so keeping settings.json out of the
    # user profile is not the reason, and neither is the winrt/torch DLL clash (the conftest solves it, tests/CLAUDE.md:24).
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
        "forbidden_modules": ["src.rune_solver", "src.profile", "src.farm"],
    }
    assert by_name["h rune_solver not gui/main"] == {
        "name": "h rune_solver not gui/main",
        "type": "forbidden",
        "source_modules": ["src.rune_solver"],
        "forbidden_modules": ["src.gui", "src.profile", "src.farm", "src.main"],
    }
