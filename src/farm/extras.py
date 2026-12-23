"""What a farm run adds to a `RunSession` (DES-B2b 2.3). So far only `ReleaseGuard`; `FarmExtras` comes with unit F3."""

import contextlib
import threading
from collections.abc import Callable

_JOIN_S = 1.0  # a release waits up to 0.8 s for the board; the session's cleanup sends another one in any case


class ReleaseGuard:
    """After a stop, lets go of all keys again and again until the phase is over. A phase is `with guard:`, around
    `ready()` and around `body()`: there `run()`'s thread sends keys and no walker has been handed over. `stop()` belongs
    in `on_stop`. A stop stays: a phase that begins after it has its releases from the start.

    Once is not enough: a key that was past the gate of `InputLayer` when the stop came goes down after the first
    release. And every release runs on a thread of the guard's own, because `stop()` must return at once: the session
    calls `walker.stop_now` after it, maybe under its own lock. So the guard calls nothing of the session, and holds
    `_lock` neither while it releases nor while it logs."""

    def __init__(self, release: Callable[[], object], log: Callable[[str], None], period_s: float = 0.05) -> None:
        self._release = release
        self._log = log
        self._period_s = period_s
        self._lock = threading.Lock()
        self._stopped = False
        self._done: threading.Event | None = None     # there is one while a phase is open; set = that phase is over
        self._thread: threading.Thread | None = None  # this phase's, once it has one

    def __enter__(self) -> None:
        with self._lock:
            done = threading.Event()  # a new one: clearing the old one could keep the last phase's thread going
            if self._stopped:
                self._begin(done)
            self._done = done  # only once the phase is really open: a start that raised leaves none behind

    def stop(self) -> None:
        """From any thread, any number of times."""
        with self._lock:
            self._stopped = True
            if self._done is not None:
                self._begin(self._done)

    def __exit__(self, *exc: object) -> None:
        with self._lock:
            done, thread = self._done, self._thread
            self._done = self._thread = None
        if done is not None:
            done.set()
        if thread is not None:
            thread.join(_JOIN_S)

    def _begin(self, done: threading.Event) -> None:
        """Under the lock."""
        if self._thread is None:
            thread = threading.Thread(target=self._loop, args=(done,), name="farm-release", daemon=True)
            thread.start()
            self._thread = thread  # only a thread that runs: a start that raised is tried again at the next stop

    def _loop(self, done: threading.Event) -> None:
        said = ""
        while True:
            try:
                self._release()
            except Exception as exc:
                text = f"releasing the keys failed: {type(exc).__name__}: {exc}"
                if text != said:  # not 20 equal lines a second
                    said = text
                    with contextlib.suppress(Exception):  # a console that is gone must not end the releases
                        self._log(text)
            if done.wait(self._period_s):
                return
