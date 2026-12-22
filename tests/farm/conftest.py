"""Safety nets for the tests of src/farm."""

import os
import sys
from collections.abc import Iterator

import pytest

from src.farm.needs_look import STATE_DIR

_FILE_EVENTS = frozenset({"open", "os.rename", "os.remove", "os.mkdir", "os.rmdir", "os.listdir", "os.scandir",
                          "os.utime", "shutil.rmtree"})


@pytest.fixture(scope="session")
def _file_events() -> list[list[str] | None]:
    """One audit hook for the whole session, because Python cannot take one away again. It writes into the list that lies
    in the box; an empty box (outside the tests of this folder) costs one comparison per event."""
    box: list[list[str] | None] = [None]
    real = os.path.normcase(STATE_DIR) + os.sep

    def hook(event: str, args: tuple[object, ...]) -> None:
        touches = box[0]
        if touches is None or event not in _FILE_EVENTS:
            return
        for arg in args[:2]:  # os.rename has two paths
            if isinstance(arg, (str, os.PathLike)) and (os.path.normcase(os.path.abspath(arg)) + os.sep).startswith(real):
                touches.append(f"{event} {os.fspath(arg)}")

    sys.addaudithook(hook)
    return box


@pytest.fixture(autouse=True)
def real_state_dir_touches(_file_events: list[list[str] | None]) -> Iterator[list[str]]:
    """Fails a test that opens, writes, lists or removes anything in the real STATE_DIR, on any thread: the file there
    says whether the bot may start on this PC, so a test that forgets `state_dir=tmp_path` could free a blocked start.
    (A bare question whether a file exists raises no audit event and is not seen.)"""
    touches: list[str] = []
    _file_events[0] = touches
    yield touches
    _file_events[0] = None
    assert not touches, f"the test touched the real {STATE_DIR}; pass state_dir=tmp_path: {touches}"
