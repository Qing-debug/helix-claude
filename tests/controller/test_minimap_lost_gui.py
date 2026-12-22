"""VIS162-FIX: while the capture has lost the minimap, the windows show "Minimap lost: searching for it" in place of the
frozen picture, and the picture comes back with the next frame. The flag is `SharedInfo.minimap_lost`; a holder without
it (test fakes, the walk CLI's) means nothing is lost. Same real-Tk-root setup as test_gui_startup.py."""
import threading
import tkinter as tk
from types import SimpleNamespace

import pytest
import test_gui_startup
import test_live_minimap
from test_gui_character_buttons import _nothing_drawn, _path_window, _window, _with_icons
from test_gui_startup import FRAME_H, FRAME_W, _console, _frame, _lock_is_free
from test_map_editor_ropes import RecordingLock

from src.gui.gui import MINIMAP_NOT_FOUND_LABEL
from src.gui.live_minimap import NOT_FOUND_PX, NOT_FOUND_TEXT
from src.gui.map_editor import MapEditor
from src.gui.minimap_lost import (CAPTURE_DOWN_TEXT, CAPTURE_GAVE_UP_TEXT, LOST_REFUSAL_TEXT, LOST_TAG, LOST_TEXT,
                                  REFUSAL_TEXTS, capture_gave_up_line, is_lost, read_minimap)

make_gui = test_gui_startup.make_gui  # the fixture, shared (no conftest.py under tests/)
make_minimap = test_live_minimap.make_minimap  # likewise
ICON_AT = test_live_minimap.ICON_AT


def _texts(canvas, tag):
    return [canvas.itemcget(item, "text") for item in canvas.find_withtag(tag) if canvas.type(item) == "text"]


def _editor(gui, shared, canvas_class=tk.Canvas):
    """A stand-in `MapEditor` for `_updateCanvas` (a real canvas, `after` only records)."""
    w, h = FRAME_W * 2, FRAME_H * 2  # RENDER_SCALE 2
    canvas = canvas_class(gui.gui, width=w, height=h)
    scheduled = []
    editor = SimpleNamespace(window=SimpleNamespace(winfo_exists=lambda: True, after=lambda ms, fn: scheduled.append((ms, fn))),
                             minimap_canvas=canvas, minimap_canvas_width=w, minimap_canvas_height=h,
                             minimap_canvas_bg_img_id=None, sharedInfo=shared, _updateCanvas=lambda: None)
    return editor, canvas, scheduled


def test_read_minimap_reads_all_under_the_lock_and_defaults_to_a_working_capture():
    """The message in place of the picture: None, the lost text, the capture's G1 or G2 (CAPRST241 C3). A holder without
    the fields has a working capture; the capture's text wins over the lost text; nothing is lost before a frame."""
    shared = SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=_frame())
    frame, message = read_minimap(shared)
    assert frame is shared.minimap_frame and message is None and _lock_is_free(shared)  # no fields on the holder
    shared.minimap_lost = True
    assert read_minimap(shared)[1] == LOST_TEXT and _lock_is_free(shared)
    shared.capture_down = "ValueError: Invalid Region"  # G1 wins over the lost text
    assert read_minimap(shared)[1] == CAPTURE_DOWN_TEXT and _lock_is_free(shared)
    shared.capture_gave_up = True  # G2 wins over G1 (a give-up leaves `capture_down` set)
    assert read_minimap(shared)[1] == CAPTURE_GAVE_UP_TEXT and _lock_is_free(shared)
    shared.capture_down, shared.capture_gave_up, shared.minimap_lost = None, False, False
    assert read_minimap(shared)[1] is None
    shared.minimap_frame, shared.minimap_lost = None, True
    assert read_minimap(shared) == (None, None)  # lost needs a frame; G1 and G2 do not:
    shared.capture_down = "x"
    assert read_minimap(shared) == (None, CAPTURE_DOWN_TEXT)


def test_the_capture_texts_are_these_words():
    assert CAPTURE_DOWN_TEXT == "Screen capture stopped: starting it again"
    assert CAPTURE_GAVE_UP_TEXT == "Screen capture stopped. Close Helix and start it again."
    shared = SimpleNamespace(minimap_frame_lock=threading.Lock(), capture_down="COMError: lost")
    assert capture_gave_up_line(shared) == ("Screen capture could not be started again (COMError: lost). Helix no longer "
                                            "sees the screen: close Helix and start it again.") and _lock_is_free(shared)


def test_main_window_shows_lost_in_place_of_the_frozen_picture_and_gets_the_picture_back(make_gui):
    gui, shared, scheduled = make_gui(frame=_frame(), route_tab_factory=None)
    gui._updateCanvas()
    canvas, image_id, first_image = gui.minimap_canvas, gui.minimap_canvas_bg_img_id, gui.minimap_canvas.image
    assert len(canvas.find_all()) == 1 and not canvas.find_withtag(LOST_TAG)

    shared.minimap_lost = True
    gui._updateCanvas()
    gui._updateCanvas()  # drawn once, not again every 10 ms
    assert _texts(canvas, LOST_TAG) == [LOST_TEXT] and len(canvas.find_withtag(LOST_TAG)) == 2
    assert canvas.find_all()[-2:] == canvas.find_withtag(LOST_TAG)  # over the picture
    assert canvas.image is first_image  # the frozen picture is not redrawn
    assert scheduled[-1] == (10, gui._updateCanvas) and _lock_is_free(shared)

    shared.minimap_lost = False
    shared.minimap_frame = _frame(200)
    gui._updateCanvas()
    assert not canvas.find_withtag(LOST_TAG) and len(canvas.find_all()) == 1
    assert gui.minimap_canvas_bg_img_id == image_id and canvas.image is not first_image


def test_main_window_builds_its_canvas_from_a_lost_frame_too(make_gui):
    """The window opened after the minimap was lost: the frame in `shared` is the last one, the flag is up."""
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    shared.minimap_lost = True
    gui._updateCanvas()
    assert gui.minimap_canvas is not None and _texts(gui.minimap_canvas, LOST_TAG) == [LOST_TEXT]


def test_live_minimap_shows_lost_in_place_of_the_frozen_picture(make_minimap):
    gui, shared, minimap = make_minimap(_with_icons(ICON_AT))
    canvas = minimap.canvas
    minimap.draw()
    size = (int(canvas.cget("width")), int(canvas.cget("height")))
    assert canvas.find_withtag("bg") and canvas.find_withtag("character")

    shared.minimap_lost = True
    minimap.draw()
    (text,) = canvas.find_all()  # no picture, no node, no character
    assert canvas.gettags(text) == ("lost",) and canvas.itemcget(text, "text") == LOST_TEXT
    assert (int(canvas.cget("width")), int(canvas.cget("height"))) == size and _lock_is_free(shared)

    shared.minimap_lost = False
    minimap.draw()
    assert not canvas.find_withtag("lost") and canvas.find_withtag("bg") and canvas.find_withtag("character")


def test_live_minimap_before_the_first_frame_says_not_found_even_with_the_flag_up(make_minimap):
    gui, shared, minimap = make_minimap(None)
    shared.minimap_lost = True
    minimap.draw()
    (text,) = minimap.canvas.find_all()
    assert minimap.canvas.itemcget(text, "text") == NOT_FOUND_TEXT


def test_map_editor_shows_lost_over_the_frozen_picture(make_gui):
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    editor, canvas, scheduled = _editor(gui, shared)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    first_image = canvas.image  # type: ignore[attr-defined]
    assert len(canvas.find_all()) == 1 and not canvas.find_withtag(LOST_TAG)

    shared.minimap_lost = True
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert _texts(canvas, LOST_TAG) == [LOST_TEXT] and canvas.image is first_image  # type: ignore[attr-defined]

    shared.minimap_lost = False
    shared.minimap_frame = _frame(200)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert not canvas.find_withtag(LOST_TAG) and canvas.image is not first_image  # type: ignore[attr-defined]
    assert [ms for ms, _ in scheduled] == [10, 10, 10]


def test_map_editor_draws_with_the_lock_free(make_gui, monkeypatch):
    """G9-217: the editor's redraw reads the frame under `minimap_frame_lock` and makes every Tk call after releasing it
    (src/gui/CLAUDE.md), so the vision thread's publish never waits on a Tk call. `ImageTk.PhotoImage` is probed too:
    it is a Tk call (map_editor.py:1752) and would otherwise be free to move back under the lock."""
    import src.gui.map_editor as map_editor

    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    lock_free_at = []
    real_photo = map_editor.ImageTk.PhotoImage

    def recording_photo(image):
        lock_free_at.append(("PhotoImage", _lock_is_free(shared)))
        return real_photo(image)

    class RecordingCanvas(tk.Canvas):
        def create_image(self, *args, **kwargs):  # type: ignore[override]
            lock_free_at.append(("create_image", _lock_is_free(shared)))
            return super().create_image(*args, **kwargs)

        def itemconfig(self, *args, **kwargs):  # type: ignore[override]
            lock_free_at.append(("itemconfig", _lock_is_free(shared)))
            return super().itemconfig(*args, **kwargs)

    monkeypatch.setattr(map_editor.ImageTk, "PhotoImage", recording_photo)
    editor, _, _ = _editor(gui, shared, RecordingCanvas)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    shared.minimap_frame = _frame(200)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert lock_free_at == [("PhotoImage", True), ("create_image", True),
                            ("PhotoImage", True), ("itemconfig", True)]


def test_map_editor_redraw_that_raises_frees_the_lock_and_schedules_the_next_pass(make_gui, monkeypatch):
    """G9-217: one bad redraw does not end the editor's 10 ms loop (as gui.py's `_updateCanvas`): the next pass is
    scheduled. The lock check after the raise is only a guard against a manual acquire without a release: a `with`
    block releases on an exception, so it holds before the fix too. The lock-free test above is what pins the lock."""
    import src.gui.map_editor as map_editor

    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)

    def broken_photo(_image):
        raise RuntimeError("bad frame")

    monkeypatch.setattr(map_editor.ImageTk, "PhotoImage", broken_photo)
    editor, _, scheduled = _editor(gui, shared)
    try:
        MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    except RuntimeError:
        pass
    assert [ms for ms, _ in scheduled] == [10] and _lock_is_free(shared)


# ---- CAPRST241 C3: the capture's own texts (H156) -------------------------------------------------------------------

def test_main_window_shows_the_capture_texts_over_the_picture_and_clears_them_with_the_next_picture(make_gui):
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    gui._updateCanvas()
    canvas, first_image = gui.minimap_canvas, gui.minimap_canvas.image
    shared.minimap_lost = True
    gui._updateCanvas()
    assert _texts(canvas, LOST_TAG) == [LOST_TEXT]

    shared.capture_down = "ValueError: Invalid Region"  # G1 wins over the lost text, in place
    gui._updateCanvas()
    assert _texts(canvas, LOST_TAG) == [CAPTURE_DOWN_TEXT] and len(canvas.find_withtag(LOST_TAG)) == 2
    shared.capture_gave_up = True  # G2 after the tries ran out
    gui._updateCanvas()
    assert _texts(canvas, LOST_TAG) == [CAPTURE_GAVE_UP_TEXT] and len(canvas.find_withtag(LOST_TAG)) == 2
    assert canvas.image is first_image and _lock_is_free(shared)  # the frozen picture is not redrawn

    shared.capture_down, shared.capture_gave_up, shared.minimap_lost = None, False, False  # the next picture
    shared.minimap_frame = _frame(200)
    gui._updateCanvas()
    assert not canvas.find_withtag(LOST_TAG) and canvas.image is not first_image


def test_main_window_before_the_first_frame_says_the_capture_state_on_its_label(make_gui):
    gui, shared, _ = make_gui(route_tab_factory=None)
    label = gui.minimap_status_label
    assert label.cget("text") == MINIMAP_NOT_FOUND_LABEL
    shared.capture_down = "COMError: x"
    gui._updateCanvas()
    assert label.cget("text") == CAPTURE_DOWN_TEXT and gui.minimap_canvas is None
    shared.capture_gave_up = True
    gui._updateCanvas()
    assert label.cget("text") == CAPTURE_GAVE_UP_TEXT
    shared.capture_down, shared.capture_gave_up = None, False  # working again, still no minimap found
    gui._updateCanvas()
    assert label.cget("text") == MINIMAP_NOT_FOUND_LABEL


def test_the_console_box_says_once_outside_a_run_that_the_capture_gave_up(make_gui):
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    sentence = ("Screen capture could not be started again (COMError: lost). Helix no longer sees the screen: close "
                "Helix and start it again.")
    shared.capture_down = "COMError: lost"
    gui._updateCanvas()
    assert sentence not in gui.gui_console.get("1.0", "end")  # restarting: the minimap area says it, the box waits
    shared.capture_gave_up = True
    gui._updateCanvas()
    gui._updateCanvas()
    assert gui.gui_console.get("1.0", "end").count(sentence) == 1


def test_the_console_box_waits_for_the_run_to_end_before_saying_the_give_up(make_gui):
    """During a run its own lines say it (`RunSession`); the box's sentence comes once the run is not live."""
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    live = [True]
    gui.route_tab = SimpleNamespace(isRunLive=lambda: live[0])  # type: ignore[assignment]
    shared.capture_down, shared.capture_gave_up = "COMError: lost", True
    gui._updateCanvas()
    assert "Helix no longer sees the screen" not in gui.gui_console.get("1.0", "end")
    live[0] = False
    gui._updateCanvas()
    gui._updateCanvas()
    assert gui.gui_console.get("1.0", "end").count("Helix no longer sees the screen") == 1


def test_live_minimap_shows_the_capture_texts_and_the_picture_comes_back(make_minimap):
    gui, shared, minimap = make_minimap(_with_icons(ICON_AT))
    canvas = minimap.canvas
    minimap.draw()
    shared.capture_down = "ValueError: Invalid Region"
    minimap.draw()
    (text,) = canvas.find_all()
    assert canvas.gettags(text) == ("lost",) and canvas.itemcget(text, "text") == CAPTURE_DOWN_TEXT
    shared.capture_gave_up = True
    minimap.draw()
    (text,) = canvas.find_all()
    assert canvas.itemcget(text, "text") == CAPTURE_GAVE_UP_TEXT and _lock_is_free(shared)
    shared.capture_down, shared.capture_gave_up = None, False
    minimap.draw()
    assert not canvas.find_withtag("lost") and canvas.find_withtag("bg") and canvas.find_withtag("character")


def test_live_minimap_before_the_first_frame_says_the_capture_text_not_found_yet(make_minimap):
    gui, shared, minimap = make_minimap(None)
    minimap.draw()
    (text,) = minimap.canvas.find_all()
    assert minimap.canvas.itemcget(text, "text") == NOT_FOUND_TEXT
    shared.capture_gave_up = True
    minimap.draw()
    (text,) = minimap.canvas.find_all()
    assert minimap.canvas.itemcget(text, "text") == CAPTURE_GAVE_UP_TEXT
    assert (int(minimap.canvas.cget("width")), int(minimap.canvas.cget("height"))) == NOT_FOUND_PX


def test_map_editor_shows_the_capture_texts_over_the_frozen_picture(make_gui):
    gui, shared, _ = make_gui(frame=_frame(), route_tab_factory=None)
    editor, canvas, _ = _editor(gui, shared)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    first_image = canvas.image  # type: ignore[attr-defined]
    shared.minimap_lost, shared.capture_down = True, "COMError: x"
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert _texts(canvas, LOST_TAG) == [CAPTURE_DOWN_TEXT] and canvas.image is first_image  # type: ignore[attr-defined]
    shared.capture_gave_up = True
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert _texts(canvas, LOST_TAG) == [CAPTURE_GAVE_UP_TEXT] and len(canvas.find_withtag(LOST_TAG)) == 2
    shared.minimap_lost, shared.capture_down, shared.capture_gave_up = False, None, False
    shared.minimap_frame = _frame(200)
    MapEditor._updateCanvas(editor)  # type: ignore[arg-type]
    assert not canvas.find_withtag(LOST_TAG) and canvas.image is not first_image  # type: ignore[attr-defined]


# -- LOST171 (Hong's sweep165-1 = B): the buttons that read the frame refuse while the minimap is lost ----------------------

def test_is_lost_reads_the_flag_under_the_lock_and_defaults_to_not_lost():
    shared = SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=_frame())
    assert is_lost(shared) is False and _lock_is_free(shared)  # no flag on the holder: not lost
    shared.capture_down = "ValueError: Invalid Region"  # a capture that broke with the minimap in sight is not "lost" (H156)
    assert is_lost(shared) is False
    shared.minimap_lost = True
    assert is_lost(shared) is True and _lock_is_free(shared)
    # `_lock_is_free` only shows the lock is not left held; a recording lock shows it was taken, once, and let go (LOST181 m3)
    shared.minimap_frame_lock = RecordingLock()
    assert is_lost(shared) is True and shared.minimap_frame_lock.taken == 1 and not shared.minimap_frame_lock.held


def test_the_refusal_says_the_minimap_is_lost_and_being_searched_for():
    assert LOST_REFUSAL_TEXT.startswith(LOST_TEXT)  # the one wording of "lost", not a second copy of it


@pytest.mark.parametrize("button", ["drawBlueNodeOnCharacter", "drawOrangeNodeOnCharacter", "showPathToGoalNode"])
@pytest.mark.parametrize("lost", [False, True])
@pytest.mark.parametrize("gave_up, says", [(False, "Helix's screen capture stopped, and Helix is starting it again. Press the "
                                                   "button again when the minimap is back."),
                                           (True, CAPTURE_GAVE_UP_TEXT)])
def test_the_buttons_refuse_in_the_windows_words_while_the_capture_is_down_or_gave_up(make_gui, monkeypatch, button, lost,
                                                                                      gave_up, says):
    """INT2R m2, m3: the frame is frozen then too, with the minimap in sight (`lost` False) or not, and the button says what
    the window says. After the give-up nothing comes back, so it does not say to try again."""
    gui, connected = _path_window(make_gui, _with_icons(ICON_AT), monkeypatch)
    shared = gui.sharedInfo
    shared.capture_down, shared.capture_gave_up, shared.minimap_lost = "ValueError: Invalid Region", gave_up, lost

    getattr(gui, button)()

    said = _console(gui)
    assert said.count(says) == 1 and ("again when the minimap is back" in said) is not gave_up
    assert LOST_TEXT not in said and "Character Position" not in said
    assert gui._character_locator is None and connected == [] and _lock_is_free(shared)
    _nothing_drawn(gui)

    shared.capture_down, shared.capture_gave_up, shared.minimap_lost = None, False, False  # the next picture
    getattr(gui, button)()
    assert _console(gui).count(says) == 1 and gui._character_locator is not None


def test_every_message_has_a_refusal():
    assert set(REFUSAL_TEXTS) == {LOST_TEXT, CAPTURE_DOWN_TEXT, CAPTURE_GAVE_UP_TEXT}
    assert all(REFUSAL_TEXTS[message].startswith(message) for message in (LOST_TEXT, CAPTURE_GAVE_UP_TEXT))


@pytest.mark.parametrize("button, node_type", [("drawBlueNodeOnCharacter", "Blue Node"),
                                               ("drawOrangeNodeOnCharacter", "Orange Node")])
def test_the_draw_buttons_refuse_while_the_minimap_is_lost_and_work_again_with_the_next_frame(make_gui, button, node_type):
    gui, shared = _window(make_gui, _with_icons(ICON_AT))
    shared.minimap_lost = True

    getattr(gui, button)()

    assert _console(gui).count(LOST_REFUSAL_TEXT) == 1 and "Character Position" not in _console(gui)
    assert "Character not found" not in _console(gui)
    assert gui._character_locator is None  # the frozen frame was not even searched
    _nothing_drawn(gui)
    assert _lock_is_free(shared)

    shared.minimap_lost = False
    getattr(gui, button)()
    assert gui.node_count == 1 and f"Type of Node: {node_type}" in _console(gui)
    assert _console(gui).count(LOST_REFUSAL_TEXT) == 1


def test_the_path_button_refuses_while_the_minimap_is_lost(make_gui, monkeypatch, capsys):
    gui, connected = _path_window(make_gui, _with_icons(ICON_AT), monkeypatch)
    gui.sharedInfo.minimap_lost = True
    capsys.readouterr()  # drop what loading the map printed

    gui.showPathToGoalNode()

    assert _console(gui).count(LOST_REFUSAL_TEXT) == 1 and connected == [] and gui._character_locator is None
    assert capsys.readouterr().out == ""

    gui.sharedInfo.minimap_lost = False
    gui.showPathToGoalNode()
    assert len(connected) == 1


def test_a_lost_minimap_does_not_stop_the_buttons_that_read_no_frame(make_gui):
    """Clearing the drawn nodes and the editor's open button look at no frame: the lost message is the main window's own."""
    gui, shared = _window(make_gui, _with_icons(ICON_AT))
    gui.drawBlueNodeOnCharacter()
    shared.minimap_lost = True

    gui._clearDrawnNodesOnGUIMinimap()

    assert gui.minimap_canvas.find_withtag("node") == () and LOST_REFUSAL_TEXT not in _console(gui)
