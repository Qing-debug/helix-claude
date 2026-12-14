"""STATUS261-T3a: `src.main.capture_say`, the `say` the capture thread gets. It prints every line as before and also puts
the four minimap-search lines on `SharedInfo.minimap_lines` for the window; the three capture-state lines are only printed.
Importing `src.main` starts nothing (the thread starts in `main()`; `tests/route/test_elevation.py` imports it too)."""

import queue
import threading
import time
from pathlib import Path

import numpy as np

import src.main as main_module
import src.vision.minimap_follow as follow

REPO = Path(__file__).resolve().parents[2]


def drained(q):
    out = []
    while True:
        try:
            out.append(q.get_nowait())
        except queue.Empty:
            return out


def test_shared_info_has_the_line_queue():
    shared = main_module.SharedInfo()
    assert isinstance(shared.minimap_lines, queue.SimpleQueue) and shared.minimap_lines.empty()


def test_capture_say_prints_every_line_and_queues_only_the_search_lines(capsys):
    shared = main_module.SharedInfo()
    say = main_module.capture_say(shared)
    capture_lines = [follow.CAPTURE_BROKE_LINE.format(error="ValueError: x"), follow.CAPTURE_BACK_LINE.format(n=1),
                     follow.CAPTURE_GAVE_UP_LINE.format(tries=4, error="ValueError: x")]
    for line in (*follow.SEARCH_LINES, *capture_lines, "Minimap frame is detected to be black. Retrying minimap detection..."):
        say(line)
    printed = capsys.readouterr().out.splitlines()
    assert printed == [*follow.SEARCH_LINES, *capture_lines,
                       "Minimap frame is detected to be black. Retrying minimap detection..."]
    assert drained(shared.minimap_lines) == list(follow.SEARCH_LINES)  # in order, none of the others


def test_the_tracker_through_capture_say_queues_each_search_line_once(capsys):
    shared = main_module.SharedInfo()
    tracker = follow.LostTracker(shared, main_module.capture_say(shared))
    tracker.search_failed()  # not found yet
    tracker.search_failed()
    tracker.publish(np.zeros((2, 2, 3), np.uint8), 1)  # found
    tracker.search_failed()  # lost
    tracker.search_failed()
    tracker.publish(np.zeros((2, 2, 3), np.uint8), 2)  # found again
    assert drained(shared.minimap_lines) == [follow.NOT_FOUND_LINE, follow.FOUND_LINE, follow.LOST_LINE,
                                             follow.FOUND_AGAIN_LINE]
    assert capsys.readouterr().out.splitlines().count(follow.LOST_LINE) == 1  # still printed as before


def test_an_unread_queue_never_blocks_the_capture(capsys):
    shared = main_module.SharedInfo()
    say = main_module.capture_say(shared)
    done = threading.Event()

    def spam():
        for _ in range(2000):  # nobody reads the queue
            say(follow.LOST_LINE)
        done.set()

    worker = threading.Thread(target=spam, daemon=True)
    started = time.monotonic()
    worker.start()
    assert done.wait(10) and time.monotonic() - started < 10
    capsys.readouterr()


def test_the_app_hands_the_thread_its_say():
    text = (REPO / "src" / "main.py").read_text(encoding="utf-8")
    assert "args= (sharedInfo, capture_say(sharedInfo))" in text
