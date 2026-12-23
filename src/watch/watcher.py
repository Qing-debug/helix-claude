"""The watcher thread (Feature D plan Task 5): reports another player joining or leaving the map while a walk runs.

A daemon thread `watch` polls the shared minimap frame `fps` times a second (`WATCH_FPS`, as the recorder polls,
`RECORD_FPS`), the polls scheduled from its start as `record_minimap.record` schedules them. Under `minimap_frame_lock` a
poll takes only the reference to `minimap_frame`, never a copy. A frame that `is` the last one seen is not new and is not
fed (the capture thread assigns a new array to every frame it publishes, `LostTracker` in `src/vision/minimap_follow.py`,
so the same object means no new frame: the minimap lost, a map change; a copy would make every poll new). A new frame is
timed with `clock()` after the lock is released, and the finder, `counted` and the presence tracker run outside the lock.
On "joined" or "left" the watcher calls `on_event` on its own thread. It never stops the run and never presses a key.

Anti-cheat (H56): the watcher reads only `minimap_frame`, under `minimap_frame_lock`; it touches nothing of the game's.

Which dots count (H124): `counted(found, counted_classes(count_party))`, so `dots.COUNTED` is read at each poll (a patched
`COUNTED` reaches the watcher). Strangers always count; `count_party` (default True: avoid anyone) says whether party
members' dots count too, and `RunSession` passes the user's choice. The default `find` is `find_dots` with its default
classes.

Errors go to `on_error(reason, stopped)` and are never raised; `stopped` is True when watching has ended, False when it
goes on, so the caller can tell the user the truth (PD195-RR RR-m2):
- a holder without `minimap_frame_lock` or `minimap_frame`: "no minimap picture", True, once; `start` starts no thread;
- the finder raising: "<ExceptionName>: <text>", True, once; the thread ends, with no further poll;
- `on_event` raising: "<ExceptionName>: <text>", False, for the first failure only; watching goes on.
`on_error` itself must not raise.

`beat` (a farm run's, DES-B6a 2.8) is called on the watcher's thread once per poll, also when the poll found no new frame,
and never after watching has ended, so whoever listens knows that somebody is still looking. One that raises ends watching
as the finder does. `step` does not call it.

Where the plan is silent:
- Anything else that raises in a poll, from reading the frame to the tracker, or in the clock reads that schedule the
  polls, ends watching as the finder does.
- `step` on a holder without the two names reports as `start` does and ends watching.
- After `close`, or after watching ended on an error, `start` starts nothing and `step` polls nothing; a second `start`
  while the thread runs starts no second thread. An error found after `close` is not reported.
- `close` called on the watcher's own thread (from `on_event`) ends watching without waiting for itself.
- `step` is for a watcher whose thread is not running (the tests drive it): the thread is the only caller otherwise.
"""

import threading
import time
from collections.abc import Callable
from typing import cast

import numpy as np

from src.watch.dots import Dot, counted, counted_classes, find_dots
from src.watch.presence import Presence, PresenceEvent

WATCH_FPS = 10.0  # polls a second, as the recorder (`RECORD_FPS`); "joined" needs 2 s of frames
NO_PICTURE = "no minimap picture"

_NO_HOLDER = object()  # what `_read` returns when the holder lacks the lock or the frame name


def _describe(error: Exception) -> str:
    return f"{type(error).__name__}: {error}"


class Watcher:
    """Watches the shared minimap frame for another player's dot (module docstring)."""

    def __init__(self, shared: object, *, on_event: Callable[[PresenceEvent], None],
                 on_error: Callable[[str, bool], None], find: Callable[[np.ndarray], list[Dot]] = find_dots,
                 presence: Presence | None = None, clock: Callable[[], int] = time.perf_counter_ns,
                 fps: float = WATCH_FPS, count_party: bool = True, beat: Callable[[], None] | None = None) -> None:
        self._shared = shared
        self._on_event = on_event
        self._on_error = on_error
        self._find = find
        self._presence = presence if presence is not None else Presence()
        self._clock = clock
        self._count_party = count_party
        self._beat = beat
        self._interval_ns = round(1e9 / fps)
        self._ended = threading.Event()  # watching has ended: closed, or stopped on an error
        self._end_lock = threading.Lock()  # one of `close` and an error ends watching; only an error then reports
        self._thread: threading.Thread | None = None
        self._last: object = None  # a reference, not an id(): once a frame is freed, a new frame can be given its id
        self._event_failed = False  # an `on_event` failure has been reported

    def start(self) -> None:
        """Start the daemon thread `watch`; with a holder lacking the two names, report it once and start nothing."""
        if self._thread is not None or self._ended.is_set():
            return
        if self._read() is _NO_HOLDER:
            self._stop_watching(NO_PICTURE)
            return
        self._thread = threading.Thread(target=self._run, name="watch", daemon=True)
        self._thread.start()

    def step(self) -> PresenceEvent | None:
        """One poll: the event it fired and passed to `on_event`, if any."""
        if self._ended.is_set():
            return None
        event: PresenceEvent | None = None
        failure: str | None = None
        try:
            frame = self._read()
            if frame is _NO_HOLDER:
                failure = NO_PICTURE
            elif frame is None or frame is self._last:
                return None
            else:
                self._last = frame
                t_ns = self._clock()  # after the lock is released
                found = self._find(cast(np.ndarray, frame))
                event = self._presence.feed(t_ns, counted(found, counted_classes(self._count_party)))
        except Exception as e:
            failure = _describe(e)
        if failure is not None:
            self._stop_watching(failure)
            return None
        if event is not None:
            self._deliver(event)
        return event

    def close(self, join_s: float = 2.0) -> None:
        """End watching and wait up to `join_s` for the thread to end. Idempotent; never raises."""
        self._end()
        thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(join_s)

    def _read(self) -> object:
        """The frame reference, taken under the holder's lock (None before the first frame), or `_NO_HOLDER`."""
        lock = getattr(self._shared, "minimap_frame_lock", None)
        if lock is None:
            return _NO_HOLDER
        with lock:
            return getattr(self._shared, "minimap_frame", _NO_HOLDER)

    def _run(self) -> None:
        due = self._schedule_clock()
        while due is not None and not self._ended.is_set():
            self.step()
            self._say_alive()
            now = self._schedule_clock()
            if now is None:
                break
            due += self._interval_ns
            wait_ns = due - now
            if wait_ns > 0:
                self._ended.wait(wait_ns / 1e9)  # `close` wakes it at once
            else:
                # Running late: the next poll runs at once and the one after it an interval later, not a burst of
                # polls to catch up.
                due = self._schedule_clock()

    def _schedule_clock(self) -> int | None:
        """The clock, read to schedule the polls, or None if it raised: watching then ends as on an error in a poll."""
        try:
            return self._clock()
        except Exception as e:
            self._stop_watching(_describe(e))
            return None

    def _say_alive(self) -> None:
        if self._beat is None or self._ended.is_set():
            return
        try:
            self._beat()
        except Exception as e:
            self._stop_watching(_describe(e))

    def _deliver(self, event: PresenceEvent) -> None:
        try:
            self._on_event(event)
        except Exception as e:
            if not self._event_failed:
                self._event_failed = True
                self._on_error(_describe(e), False)

    def _end(self) -> bool:
        """End watching; True if this call ended it."""
        with self._end_lock:
            if self._ended.is_set():
                return False
            self._ended.set()
            return True

    def _stop_watching(self, reason: str) -> None:
        if self._end():
            self._on_error(reason, True)
