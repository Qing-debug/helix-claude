"""DES-B7 unit A1: the message list (`src/gui/messages.py`, spec 2.2)."""
from datetime import datetime
from types import SimpleNamespace

import pytest

from src.gui.messages import MessageList, MessageLog, _only_copy
import test_gui_startup

make_gui = test_gui_startup.make_gui
AT = datetime(2026, 12, 23, 14, 3, 22)


def test_message_log_keeps_the_newest_2000():
    log = MessageLog()
    for n in range(2001):
        log.add(f"{n}\n")
    assert [m.text for m in log.since(0)] == [str(n) for n in range(1, 2001)]
    assert [m.text for m in log.since(1999)] == ["1999", "2000"] and log.since(log.seq) == []
    log.clear()
    log.add("after", error=True)
    assert [(m.text, m.error) for m in log.since(0)] == [("after", True)]


@pytest.fixture
def shown(make_gui, monkeypatch):
    """A list of 300 by 150 px in the withdrawn main window, on a log of its own that keeps 100 messages."""
    monkeypatch.setattr(MessageLog, "MAX", 100)
    log = MessageLog(now=lambda: AT)
    made = MessageList(make_gui()[0].gui, log)
    made.place(width=300, height=150)
    made.update_idletasks()
    return made, log


def _lines(made):
    return made.text.get("1.0", "end-1c").splitlines()


def _fill(made, log, count):
    for n in range(count):
        log.add(f"message {n}")
    made.refresh()
    made.update_idletasks()


def test_list_shows_what_the_log_keeps(shown):
    made, log = shown
    log.add("first\nits second line\n")
    log.add("next")
    made.refresh()
    made.refresh()
    assert _lines(made) == ["14:03:22  first", "          its second line", "14:03:22  next"]
    _fill(made, log, 99)  # takes "first" off, both lines
    assert _lines(made)[:2] == ["14:03:22  next", "14:03:22  message 0"] and len(_lines(made)) == 100
    _fill(made, log, 250)  # more than the log keeps since the last look
    assert len(_lines(made)) == 100 and _lines(made)[-1] == "14:03:22  message 249"
    made.clear_button.invoke()
    assert _lines(made) == [] and len(log) == 0
    _fill(made, log, 1)
    assert _lines(made) == ["14:03:22  message 0"]


def test_list_keeps_its_place_when_scrolled_up(shown):
    made, log = shown
    _fill(made, log, 60)
    assert made.text.dlineinfo("end-1c")  # it follows the end
    _fill(made, log, 10)
    assert made.text.dlineinfo("end-1c")
    made.place(width=300, height=100)  # made smaller while it shows the end: it keeps following
    made.update_idletasks()
    _fill(made, log, 1)
    assert made.text.dlineinfo("end-1c")
    made.place(width=300, height=150)
    made.update_idletasks()
    log.clear()
    _fill(made, log, 70)
    made.text.yview("30.0")
    made.update_idletasks()
    made.place(width=300, height=100)  # scrolled up, then made smaller: it stays where it was
    made.update_idletasks()
    assert made.text.get("@0,0 linestart", "@0,0 lineend") == "14:03:22  message 29"
    made.place(width=300, height=150)
    made.update_idletasks()
    log.clear()
    _fill(made, log, 70)
    made.text.yview("30.0")
    top = made.text.get("@0,0 linestart", "@0,0 lineend")
    _fill(made, log, 50)  # the oldest 20 go meanwhile
    assert made.text.get("@0,0 linestart", "@0,0 lineend") == top == "14:03:22  message 29"


def test_list_accepts_no_typing(shown):
    """The binding and its answers. A real key event reaches a widget only while the window has the keyboard, and a test
    never takes that from the game."""
    text = shown[0].text
    assert "_only_copy" in text.bind("<Key>") and text.bind("<<PasteSelection>>")
    plain, control = 0, 4
    for state, key in ((plain, "a"), (plain, "c"), (plain, "Return"), (plain, "Delete"), (control, "v"), (control, "x")):
        assert _only_copy(SimpleNamespace(state=state, keysym=key)) == "break", key
    for key in ("c", "C", "a"):  # C: with Caps Lock on
        assert _only_copy(SimpleNamespace(state=control, keysym=key)) is None
