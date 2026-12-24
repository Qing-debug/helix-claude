"""The main window as a whole (DES-B7 2.1): the Windows focus record the app-focus stop relies on (spec route-tab 9), the
close button, what a low window cuts, and the History button.

Same real-Tk-root setup as test_gui_startup.py (skipped where Tk cannot open a display; root withdrawn, no mainloop).
What a run greys out is in test_route_tab.py (`test_controls_locked_during_run_and_back_after`)."""
import sys
import tkinter as tk
from types import SimpleNamespace

import pytest

import test_gui_startup
from src.gui.route_tab import NO_MINIMAP_TEXT
from test_gui_startup import _frame

make_gui = test_gui_startup.make_gui  # the fixture, shared (no conftest.py under tests/)

WM_SETFOCUS = 0x0007  # Microsoft Learn: WM_SETFOCUS, "sent to a window after it has gained the keyboard focus"
WM_KILLFOCUS = 0x0008  # WM_KILLFOCUS, "sent to a window immediately before it loses the keyboard focus"


@pytest.mark.skipif(sys.platform != "win32", reason="sends Windows' own focus messages to Tk's window")
def test_focus_record_follows_windows_focus_messages(make_gui, monkeypatch):
    """Tk's real Windows path, in-process: WM_SETFOCUS and WM_KILLFOCUS sent to one of the app's own widgets (the
    Laps field) become <FocusIn>/<FocusOut>, and `focus_get()` (Tk's own record, no Windows call) follows them.
    Nothing is shown, no focus moves on screen, no key is sent and no other window is addressed. A generated
    <FocusIn> cannot replace this: it fires the binding but leaves the record unchanged. Not covered: that Windows
    sends WM_KILLFOCUS when another program takes the keyboard (Hong's check by hand, spec 9)."""
    import ctypes
    from ctypes import wintypes

    gui, _, _ = make_gui(route_tab_factory=None)
    root = gui.gui
    monkeypatch.delattr(root, "after")  # make_gui's recorder would swallow after_idle: use Tk's own
    print("Tk patch level:", root.tk.call("info", "patchlevel"))

    reread = []

    def schedule_reread(event=None):
        root.after_idle(lambda: reread.append(root.focus_get()))

    root.bind("<FocusIn>", schedule_reread, add="+")
    root.bind("<FocusOut>", schedule_reread, add="+")
    send_message = ctypes.WinDLL("user32").SendMessageW
    send_message.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    send_message.restype = wintypes.LPARAM
    hwnd = gui.rows.laps_entry.winfo_id()

    send_message(hwnd, WM_SETFOCUS, 0, 0)
    root.update()
    assert root.focus_get() is not None
    assert reread and reread[-1] is not None

    reread.clear()
    send_message(hwnd, WM_KILLFOCUS, 0, 0)
    root.update()
    assert root.focus_get() is None
    assert reread and reread[-1] is None
    assert root.state() == "withdrawn"


def test_close_handler_is_installed(make_gui, monkeypatch):
    gui, _, _ = make_gui(route_tab_factory=None)
    destroyed = []
    real_destroy = gui.gui.destroy
    monkeypatch.setattr(gui.gui, "destroy", lambda: destroyed.append(True))

    name = gui.gui.protocol("WM_DELETE_WINDOW")
    assert name  # set: Tk's own default would be an empty string
    gui.gui.tk.call(name)  # what the window manager's close button runs

    assert destroyed == [True]
    monkeypatch.setattr(gui.gui, "destroy", real_destroy)  # make_gui's teardown destroys the real root


def test_close_hands_destroy_to_the_run_control(make_gui):
    closed = []
    gui, _, _ = make_gui(route_tab_factory=lambda parent, owner: SimpleNamespace(onAppClose=closed.append))

    gui._onClose()

    assert closed == [gui.gui.destroy]


def _make_all(widget) -> None:
    """Have Windows make each widget now: Tk lays out nothing inside one that was never made (the root is withdrawn)."""
    widget.winfo_id()
    for child in widget.winfo_children():
        _make_all(child)


@pytest.mark.parametrize("messages", [False, True], ids=["saved_runs", "messages"])
def test_a_low_window_cuts_the_picture_and_not_the_controls(make_gui, messages):
    """Hong's screen may be lower than the window: Stop, the status line, the draw buttons and the list stay whole."""
    gui, _, _ = make_gui(frame=_frame())
    tab, main = gui.route_tab, gui.main_frame
    if messages:
        tab.toggleHistory()
    tab.live_minimap.canvas.configure(width=648, height=1200)  # a tall minimap
    _make_all(main)
    main.pack_forget()  # the withdrawn root has no size of its own: give the frame a low window's
    main.pack_propagate(False)
    main.place(x=0, y=0, width=1120, height=800)
    gui.gui.update()

    shown = tab.message_list if messages else tab.runs_list
    for widget in (tab.stop_button, tab.history_button, tab.live_minimap.draw_blue_button, shown):
        bottom = widget.winfo_rooty() + widget.winfo_height() - main.winfo_rooty()
        assert bottom <= 800 and widget.winfo_height() >= widget.winfo_reqheight(), widget
    assert 50 < tab.live_minimap.canvas.winfo_height() < 1200


@pytest.mark.parametrize("messages", [False, True], ids=["History", "Saved runs"])
def test_a_long_status_text_is_not_cut_beside_the_history_button(make_gui, messages):
    """An end sentence that fills its line lost its last letters behind the button (up to 65 px)."""
    gui, _, _ = make_gui()
    tab, main = gui.route_tab, gui.main_frame
    if messages:
        tab.toggleHistory()
    _make_all(main)
    main.pack_forget()
    main.pack_propagate(False)
    main.place(x=0, y=0, width=1120, height=1000)
    line = next(w for w in tab.history_button.master.winfo_children() if str(w.cget("textvariable")))
    for text in (NO_MINIMAP_TEXT, "i " * 400):  # the second fills every line to its end
        tab.status_var.set(text)
        gui.gui.update()
        assert line.winfo_width() >= line.winfo_reqwidth() and line.winfo_height() >= line.winfo_reqheight()


def test_history_shows_the_messages_in_place_of_the_saved_runs_and_opens_no_window(make_gui):
    gui, _, _ = make_gui()
    tab = gui.route_tab
    shown = lambda: tab.message_list.text.get("1.0", "end")  # noqa: E731
    gui.note("while hidden")
    assert "while hidden" not in shown()  # a hidden list costs nothing in a run

    tab.history_button.invoke()
    gui.note("while shown")
    assert "while hidden" in shown() and "while shown" in shown()
    assert tab.message_list.winfo_manager() == "pack" and tab.runs_list.master.master.winfo_manager() == ""
    assert tab.history_button.cget("text") == "Saved runs"

    tab.history_button.invoke()
    assert tab.message_list.winfo_manager() == "" and tab.runs_list.master.master.winfo_manager() == "pack"
    assert tab.history_button.cget("text") == "History"
    assert not [w for w in gui.gui.winfo_children() if isinstance(w, tk.Toplevel)]
