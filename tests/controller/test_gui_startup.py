"""The main window's startup (issue 1, decision H18): it appears at once instead of sleeping and looping until the
game's minimap exists, and the buttons that need the minimap work from the first frame on.

Unlike the other GUI tests, these build a real `MapleGUI` on a real Tk root (withdrawn, never shown, no mainloop), so
they are skipped where Tk cannot open a display. `after` callbacks never run; the run control's drain is called by hand."""
import threading
import time
import tkinter as tk
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import src.gui.gui as gui_module
import src.gui.setup_rows as setup_rows
from src.controller.controller import Controller

FRAME_H, FRAME_W = 20, 30


def _shared(frame=None):
    return SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=frame)


def _frame(value=0):
    return np.full((FRAME_H, FRAME_W, 3), value, dtype=np.uint8)


def _lock_is_free(shared) -> bool:
    free = shared.minimap_frame_lock.acquire(blocking=False)
    if free:
        shared.minimap_frame_lock.release()
    return free


def _open_window(shared, **options):
    """A MapleGUI on a new Tk root. On the dev PC, Tk now and then fails to read its own init files ("couldn't read
    file ... init.tcl: No error") for a moment, so try a few times before skipping the test."""
    for attempt in range(4):
        try:
            return gui_module.MapleGUI(controller=Controller(sharedInfo=shared), sharedInfo=shared, **options)
        except tk.TclError as err:
            if attempt == 3:
                pytest.skip(f"Tk cannot open a display here: {err}")
            threading.Event().wait(0.3)  # not time.sleep: one test patches it to prove the window never sleeps


_FACTORY_DEFAULT = object()  # "not given": MapleGUI's own default applies; None is a real value (no run control)


@pytest.fixture
def make_gui(monkeypatch):
    """A set-up window (its `_setupGUI` run) with no minimap frame yet; `after` only records, so nothing is re-run.
    `time.sleep` raises for the whole test: the old startup wait (sleep 5 s, then retry every 10 s) must make a test
    fail at once, not hang it. `make(route_tab_factory=...)` is handed to `MapleGUI` only when given, so the tests of
    the run control can pass a fake and the rest get MapleGUI's default (src/gui/CLAUDE.md)."""
    made = []

    def no_sleep(seconds):
        raise AssertionError(f"the main window slept {seconds} s")

    monkeypatch.setattr(time, "sleep", no_sleep)
    monkeypatch.setattr(setup_rows, "PROFILES_DIR", Path("no such folder"))  # not the PC's own profiles

    def make(frame=None, route_tab_factory=_FACTORY_DEFAULT):
        shared = _shared(frame)
        options = {} if route_tab_factory is _FACTORY_DEFAULT else {"route_tab_factory": route_tab_factory}
        gui = _open_window(shared, **options)
        made.append(gui)
        gui.gui.withdraw()
        scheduled = []
        monkeypatch.setattr(gui.gui, "after", lambda ms, func: scheduled.append((ms, func)))
        gui._setupGUI()
        return gui, shared, scheduled

    yield make
    for gui in made:
        gui.gui.destroy()


def _console(gui) -> str:
    """Every message the window's list holds, one per line and without the times (`MessageLog`)."""
    return "".join(f"{message.text}\n" for message in gui.message_log.since(0)) + "\n"


def test_the_window_is_there_without_a_minimap_and_notices_the_first_frame(make_gui):
    gui, shared, _ = make_gui()  # its patched `time.sleep` raises, so a window that waits for the game fails here
    gui.route_tab.drainEvents()
    assert not gui.minimap_seen and _lock_is_free(shared)

    shared.minimap_frame = _frame()
    gui.route_tab.drainEvents()
    assert gui.minimap_seen and _lock_is_free(shared)


@pytest.mark.parametrize("button", ["drawBlueNodeOnCharacter", "drawOrangeNodeOnCharacter", "openMapEditor"])
def test_buttons_that_need_the_minimap_say_so_before_it_exists(make_gui, monkeypatch, button):
    gui, _, _ = make_gui()

    def must_not_run(*args):
        raise AssertionError("used the minimap before the first frame")

    monkeypatch.setattr(gui, "_findCharacter", must_not_run)
    monkeypatch.setattr(gui_module, "MapEditor", must_not_run)

    getattr(gui, button)()

    assert gui_module.MINIMAP_NOT_FOUND_MESSAGE in _console(gui)
    assert gui.node_count == 0
    assert gui.map_editor is None


def test_draw_and_clear_buttons_work_once_the_first_frame_has_arrived(make_gui, monkeypatch):
    gui, _, _ = make_gui(frame=_frame())
    gui.watchMinimap()
    monkeypatch.setattr(gui, "_findCharacter", lambda: (5, 6))  # where the finder works is test_gui_character_buttons.py

    minimap = gui.route_tab.live_minimap
    minimap.draw_blue_button.invoke()
    minimap.draw_orange_button.invoke()

    assert gui.node_count == 2
    assert gui_module.MINIMAP_NOT_FOUND_MESSAGE not in _console(gui)
    assert "Identifier: 2, Type of Node: Orange Node | Character Position: (5,6)" in _console(gui)
    minimap.draw()
    assert len(minimap.canvas.find_withtag("drawn")) == 2
    assert [minimap.canvas.itemcget(item, "text") for item in minimap.canvas.find_withtag("drawn_label")] == ["1", "2"]

    minimap.clear_nodes_button.invoke()
    minimap.draw()

    assert minimap.canvas.find_withtag("drawn") == () and minimap.canvas.find_withtag("drawn_label") == ()
    assert minimap.canvas.find_withtag("bg")  # the picture stays


def test_map_editor_opens_once_the_first_frame_has_arrived(make_gui, monkeypatch):
    gui, _, _ = make_gui(frame=_frame())
    gui.watchMinimap()
    opened = []

    def fake_editor(root, controller, shared):
        opened.append((root, controller, shared))
        return SimpleNamespace(window=SimpleNamespace(protocol=lambda *args: None))

    monkeypatch.setattr(gui_module, "MapEditor", fake_editor)

    gui.openMapEditor()

    assert len(opened) == 1 and gui.map_editor is not None
    assert gui_module.MINIMAP_NOT_FOUND_MESSAGE not in _console(gui)
