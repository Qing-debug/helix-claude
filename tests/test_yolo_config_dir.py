"""The repo-root conftest.py points ultralytics at a temp folder, so a test run never writes settings.json (or its
font and cache files) into the user profile. ultralytics reads YOLO_CONFIG_DIR once, when it is first imported."""
import importlib.util
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def _run_conftest():
    spec = importlib.util.spec_from_file_location("conftest_for_yolo_config_dir", REPO / "conftest.py")
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(importlib.util.module_from_spec(spec))


def test_yolo_config_dir_is_an_existing_folder():
    # Under the temp directory only when the conftest made it; a value preset in the environment is kept (next tests).
    assert Path(os.environ["YOLO_CONFIG_DIR"]).is_dir()


def test_the_conftest_makes_a_folder_under_the_temp_directory_when_the_variable_is_not_set(monkeypatch):
    monkeypatch.delenv("YOLO_CONFIG_DIR", raising=False)
    _run_conftest()  # also registers a second rmtree at exit, for the folder it makes here
    config = Path(os.environ["YOLO_CONFIG_DIR"])
    assert config.is_dir()
    assert config.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())


def test_the_conftest_keeps_a_value_already_set_in_the_environment(monkeypatch, tmp_path):
    monkeypatch.setenv("YOLO_CONFIG_DIR", str(tmp_path))
    _run_conftest()
    assert os.environ["YOLO_CONFIG_DIR"] == str(tmp_path)


@pytest.mark.slow
def test_a_fresh_ultralytics_import_puts_its_settings_file_in_that_folder():
    code = "import ultralytics.utils as u; print(u.SETTINGS_FILE)"
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    settings = Path(done.stdout.strip().splitlines()[-1])
    assert settings.resolve().is_relative_to(Path(os.environ["YOLO_CONFIG_DIR"]).resolve())
    assert settings.is_file()
