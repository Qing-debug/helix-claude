"""The repo-root conftest.py points ultralytics at a temp folder, so a test run never writes settings.json (or its
font and cache files) into the user profile. ultralytics reads YOLO_CONFIG_DIR once, when it is first imported."""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]


def test_yolo_config_dir_is_an_existing_folder_under_the_temp_directory():
    config = Path(os.environ["YOLO_CONFIG_DIR"])
    assert config.is_dir()
    assert config.resolve().is_relative_to(Path(tempfile.gettempdir()).resolve())


@pytest.mark.slow
def test_a_fresh_ultralytics_import_puts_its_settings_file_in_that_folder():
    code = "import ultralytics.utils as u; print(u.SETTINGS_FILE)"
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=300)
    assert done.returncode == 0, done.stderr[-2000:]
    settings = Path(done.stdout.strip().splitlines()[-1])
    assert settings.resolve().is_relative_to(Path(os.environ["YOLO_CONFIG_DIR"]).resolve())
    assert settings.is_file()
