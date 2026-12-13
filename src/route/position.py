"""Minimap position source for route walking (plan task B16).

`MinimapPositionSource` is the walker's `PositionSource` over the minimap frame the capture thread shares
(`SharedInfo` in src/main.py: `minimap_frame`, an RGB array or None, guarded by `minimap_frame_lock`). Under the
lock, `read` takes the frame: None is `Failure("no frame")`; the same object as the frame it last copied is
`Failure(STALE)`, no new frame yet; anything else is copied. The locator runs on the copy after the lock is released,
so the capture thread never waits on template matching. The point it reports is the locator's, moved `DOT_TO_FOOT_PX`
down (`foot_from_dot`); a failure is returned unchanged.

`wait_new` is the walker's idle wait (QB283 2a): it returns when a frame newer than the last one `read` copied is there,
or after `timeout_s`. The capture thread's `LostTracker.publish` notifies `minimap_frame_new`, a condition on the same
lock, after every new frame.

Under the same lock `read` also takes `minimap_frame_ns`, the stamp the capture thread published with that frame, and
after the locator succeeds it keeps it in `frame_ns` (QB283 2d; see the attribute's comment).

In the same `with`, on every read, `read` also takes the capture's state, `capture_down` and `capture_restarts`
(CAPRST241-D8, H156; read with `getattr` defaults None and 0), and after the lock is released calls `on_capture` when the
state differs from the one it saw last (`capture_seen`). That is how a run learns that Helix's screen capture broke or
came back, on the walker's thread and with no callback from the capture thread.

The size check (CAPRST241-D2 = A, Hong's orch241-2: "Build the size check: a picture of another size counts as a bad
picture, the 10-second rule stops the run, and the message names both sizes"): the source keeps the size of the first
picture it copied (the run's first read); a later picture of another size is `Failure(SIZE_CHANGED)`, with no locator
run, and `size_changed` holds both sizes until a picture of the first size comes again. The walker counts it as any
bad read (no key; 10 s of bad reads in a row end the run `bad_minimap`), and `RunSession` names both sizes.

The shared object is duck-typed, so this module imports neither src.main nor src.vision.

Where the plan is silent:
- A None read does not forget the last frame copied, so that frame would still be stale if it came back. The capture
  thread (src/vision/vision.py) publishes a new array for every frame and never sets None.
"""

from collections.abc import Callable

from returns.pipeline import is_successful
from returns.result import Failure, Result

from src.route.character import CharacterLocator
from src.route.ports import STALE

# The dot's centre is 6 px above the ground, and the map editor's node circle (radius 3) rests on the ground, so a
# node sits 3 px below the dot's centre. Every position source reports that point, the reference the map's nodes use
# (Hong's QB213, off-graph fix plan OFFP141).
DOT_TO_FOOT_PX: int = 3
# The `Failure` of a read whose picture is not the size of the source's first (CAPRST241-D2): the map's positions are
# pixels of the minimap at its size when the run started, so a picture of another size gives no position.
SIZE_CHANGED = "size"


def foot_from_dot(dot: tuple[int, int]) -> tuple[int, int]:
    """The point `DOT_TO_FOOT_PX` below the dot's centre `dot` (minimap pixels, y grows downward)."""
    x, y = dot
    return x, y + DOT_TO_FOOT_PX


class MinimapPositionSource:  # implements ports.PositionSource
    def __init__(self, shared, locator: CharacterLocator) -> None:
        """`shared` has `minimap_frame_lock` (a lock), `minimap_frame` (an RGB uint8 H x W x 3 array, or None) and
        `minimap_frame_ns` (the stamp of that frame, an int, or None before the first); `wait_new` also needs
        `minimap_frame_new`, a `threading.Condition` on `minimap_frame_lock`."""
        self._shared = shared
        self._locator = locator
        # A reference, not an id(): once a frame is freed, a new frame can be given its id.
        self._last_frame = None
        # The stamp of the picture of the last successful `read` (QB283 2d): `time.perf_counter_ns()` when Windows handed
        # that picture over, the clock of `RealClock.now_ns` and of the keys' stimulus times. None until a read succeeds,
        # and a read that fails (no frame, stale, or the locator's failure) leaves it as it was. The walker's thread sets
        # it in `read` and the step log reads it on that same thread, so it needs no lock.
        self.frame_ns: int | None = None

        # The capture's state as the last `read` saw it (CAPRST241-D8, H156): `(capture_down, capture_restarts)`, the
        # holder's fields that `LostTracker` writes under the lock (src/vision/CLAUDE.md, the restart bullet). A holder
        # without them reads as a working capture with no restart, `(None, 0)`.
        self.capture_seen: tuple[str | None, int] = (None, 0)
        # Called as `on_capture(capture_down, capture_restarts)` when a `read` sees a state other than `capture_seen`,
        # after the lock is released and after `capture_seen` is updated, on the thread that calls `read` (the walker's).
        # None: nobody is told. `RunSession` sets it (session.py `_on_capture`).
        self.on_capture: Callable[[str | None, int], None] | None = None
        # The minimap's size on the first picture this source copied, (width, height) (CAPRST241-D2); `size_changed` is
        # `(first size, size now)` while the last picture copied had another size, else None. The walker's thread only.
        self._first_size: tuple[int, int] | None = None
        self.size_changed: tuple[tuple[int, int], tuple[int, int]] | None = None

    def read(self) -> Result[tuple[int, int], str]:
        with self._shared.minimap_frame_lock:
            # in the same `with` as the frame, on every read (also a missing or stale frame: while the capture is down
            # no new frame comes), so the state and the frame agree
            capture = (getattr(self._shared, "capture_down", None), getattr(self._shared, "capture_restarts", 0))
            frame = self._shared.minimap_frame
            copy = stamp = None
            if frame is not None and frame is not self._last_frame:
                copy = frame.copy()
                stamp = self._shared.minimap_frame_ns  # in the same `with`, so it is the stamp of this frame
                self._last_frame = frame
        if capture != self.capture_seen:
            self.capture_seen = capture
            if self.on_capture is not None:
                self.on_capture(*capture)
        if frame is None:
            return Failure("no frame")
        if copy is None:
            return Failure(STALE)
        size = (int(copy.shape[1]), int(copy.shape[0]))
        if self._first_size is None:
            self._first_size = size
        if size != self._first_size:  # a bad read: no locator, no stamp (CAPRST241-D2)
            self.size_changed = (self._first_size, size)
            return Failure(SIZE_CHANGED)
        self.size_changed = None
        located = self._locator.locate(copy).map(foot_from_dot)
        if is_successful(located):
            self.frame_ns = stamp
        return located

    def wait_new(self, timeout_s: float) -> None:
        """Return when `minimap_frame` is not the frame the last `read` copied, or after `timeout_s`; at once when a
        newer frame is already there. Called on the walker's thread, the one that calls `read`. It takes no copy and
        runs no locator: the next `read` does. The timeout is not reported: the next `read` says STALE if none came."""
        cond = self._shared.minimap_frame_new
        with cond:
            cond.wait_for(lambda: self._shared.minimap_frame is not self._last_frame, timeout_s)
