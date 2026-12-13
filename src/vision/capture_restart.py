"""The capture thread's supervisor (CAPRST241-C1; H156, Hong's orch230-1 = B: "Restart the capture by itself and carry
on, as you suggested; say it and stop only if restarting keeps failing").

`run` calls the capture loop (`vision.capture_and_process_minimap`, unchanged) and calls it again when it breaks: try 1
at once, then after 0.5, 1 and 2 s (`RESTART_WAITS_S`, CAPRST241-D5 = A). A try has worked once the loop hands the
tracker a picture again (`LostTracker.publish`, or `search_failed`: a failed search still means a whole screen came), and
the count starts again at the next break. When try 4 breaks before any picture, the tries ran out: the tracker raises
`capture_gave_up` and says to restart Helix, and `run` returns, so the thread ends. The capture never stops a run: a run
sees no new picture while it is down, and the walker's 10 s rule (H152) is its only stop.

Only an error starts a restart. A capture that delivers nothing new with no error (a screen that does not change) is left
to the 10 s rule, because a restart would hand the walker the same old pixels as a new picture.

The old camera must be gone before the loop makes a new one: `bettercam.create` hands back a live camera for the same
output, and Windows allows one duplication per output per process. The camera is a local of the loop's frame, which the
exception's traceback holds, so nothing of the exception is kept past the `except` block (only its text): the camera
dies there and its `__del__` releases it. Stdlib and `minimap_follow` only, no bettercam: the tests use a fake loop.
"""

import time
import traceback
from collections.abc import Callable
from typing import Any

import src.vision.minimap_follow as follow

RESTART_WAITS_S = (0.0, 0.5, 1.0, 2.0)  # the wait before try 1, 2, 3 and 4 (CAPRST241-D5 = A); then the thread ends
ENDED_TEXT = "the capture loop ended"  # the error text of a loop that returned instead of raising


def run(shared, capture: Callable[[Any, follow.LostTracker], object], *, tracker: follow.LostTracker | None = None,
        sleep: Callable[[float], object] = time.sleep, say: Callable[[str], object] = print) -> None:
    """Run `capture(shared, tracker)` again each time it breaks, until the tries run out. An `Exception` out of it, or a
    plain return, is a break; a `BaseException` (Ctrl+C, the tests' `Stop`) passes. `tracker` (by default a new
    `LostTracker(shared, say)`) lives across the restarts, so the lost flag and its lines stay right after one, and it
    writes the capture's three shared fields."""
    tracker = tracker if tracker is not None else follow.LostTracker(shared, say)
    while True:
        try:
            capture(shared, tracker)
            error = ENDED_TEXT
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()  # the detail on the terminal, as the dying thread printed it; it keeps nothing
        # `exc` is gone here (Python deletes it when the block ends), and with it the traceback and the old camera
        tries = tracker.capture_broke(error)  # the try that starts next: 1 after the first break of a stretch
        if tries > len(RESTART_WAITS_S):
            tracker.capture_gave_up(error)
            return
        sleep(RESTART_WAITS_S[tries - 1])
