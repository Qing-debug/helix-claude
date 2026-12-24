"""Rune watch (contract R8, task C14): a daemon thread that looks for the rune icon on the shared minimap frame about
once a second, numbers the runes it sees and keeps the latest sighting for the trip (C18) and the run (C20).

One look (`look`, the thread's loop body), after `src/route/position.py`'s `MinimapPositionSource.read`:
  1. Under `shared.minimap_frame_lock` take `shared.minimap_frame`. None, or the same object as the frame the last
     look took, is not a look: nothing changes. A frozen frame (the camera lock holds the minimap thread for a whole
     burst; a lost minimap keeps its last frame) says nothing about the rune, so it must not count as absent. Else copy
     it, keep the reference (not an `id()`: a freed frame's id can be given to a new one) and stamp the look with
     `clock.now_ns()`, the moment the watch looked; the frame's own stamp is not read.
  2. `locator.locate_all` on the copy, after the lock is released, so the capture thread never waits on matching.
     A `Failure` (a bad frame) is not a look either; it is logged once per distinct text.
  3. No match is an absent look: the current sighting, if any, becomes `present=False`, `looks_absent + 1`. But with a
     `dot` (the character's dot centre on the same copy; None: not found) a rune that is present or recent
     (`looks_absent < absent_looks`) is "hidden, not gone" (DES-B5a 2.6): her dot covers the icon while she stands on
     it, so the look counts only when the dot is found at least `clear_px` from the rune on x or on y. Otherwise it is
     not a look. `dot=None` turns the rule off.
  4. A match is a present look at the strongest match. It starts a new rune (the next number, from 1) when there is
     no current sighting, or the current one has `looks_absent >= absent_looks`, or the match is more than `moved_px`
     from the current position on either axis (a rune does not move: a new place is a new rune, DC2); otherwise it
     updates the current rune's `pos` and `last_seen_ns` and sets it present again.
  5. Two or more matches log one line on the first look of each run of such looks; a look with at most one match
     ends the run.
The position is the icon's own centre: the 3 px to the foot point (`position.foot_from_dot`) is added only where the
trip compares the icon with the character's read (R9).

`shared` is duck-typed (`minimap_frame` and `minimap_frame_lock`), so this module imports neither src.main nor
src.vision; `Clock` is the walker's protocol, imported for the annotation only.

Where the plan is silent:
- `look` is called by one thread at a time: the watch's own thread, or a test that has not started it. Only the
  current sighting and the `sightings()` list are read from other threads, under the watch's own lock.
- A look that is not a look (no frame, a frozen frame, a locator `Failure`, a hidden rune) neither ends a run of
  multi-match looks nor counts as the previous look for `prev_look_ns`.
- `dot` is called only for a look without a match while a rune is present or recent, outside both locks.
- `start()` after a `stop()` that came first starts a thread that ends at once: the stop event stays set.
- `stop()` joins for at most 5 s; a thread still inside the locator after that is left to end on its own (a daemon).

A watch that has stopped working says so by itself (`fault`, DES-B5b 2.8), because `latest()` then keeps its last
sighting with `present=True` for ever: a farm run would go back to that place after every round.
"""

import numbers
import sys
import threading
from collections.abc import Callable
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING

import numpy as np
from returns.pipeline import is_successful

from src.rune_solver.spawn import RuneLocator, RuneMatch

if TYPE_CHECKING:
    from src.route.walker import Clock

THREAD_NAME = "rune-watch"
BROKEN_LOOKS = 5  # failed looks in a row, about one a second, after which the watch counts as broken [first value]
_JOIN_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class RuneSighting:
    rune: int  # numbered from 1 per watch
    pos: tuple[int, int]  # the icon's centre at the latest present look, minimap pixels
    first_seen_ns: int  # the look that started this rune number
    last_seen_ns: int  # the latest present look
    present: bool  # the latest look that counted found it (a hidden rune keeps its value: step 3)
    looks_absent: int  # consecutive absent looks since last_seen_ns, hidden looks not counted
    prev_look_ns: int | None  # the watch's look before first_seen_ns; None: first_seen_ns was its first look


def _print_error(text: str) -> None:
    """`RuneWatch`'s `log` default: the line on stderr."""
    print(text, file=sys.stderr)


def _is_int(value: object) -> bool:
    return isinstance(value, numbers.Integral) and not isinstance(value, bool)


class RuneWatch:
    def __init__(self, shared, locator: RuneLocator, clock: "Clock", period_s: float = 1.0,
                 absent_looks: int = 3, moved_px: int = 4, log: Callable[[str], None] | None = None,
                 dot: Callable[[np.ndarray], tuple[int, int] | None] | None = None, clear_px: int = 9) -> None:
        """`shared` has `minimap_frame_lock` (a lock) and `minimap_frame` (an RGB uint8 H x W x 3 array, or None).
        `period_s`: wall time between looks. `dot`: the character's dot on a minimap frame (step 3; minimap px), run on
        the watch's thread, so it must not share mutable state with another thread's locator; `clear_px`: how far from
        the rune it must be for a look without a match to count. Raises ValueError for arguments that cannot work
        (programmer error)."""
        if not (isinstance(period_s, numbers.Real) and not isinstance(period_s, bool)
                and 0.0 < float(period_s) < float("inf")):
            raise ValueError("period_s must be a finite number > 0")
        if not (_is_int(absent_looks) and absent_looks >= 1):
            raise ValueError("absent_looks must be an int >= 1")
        if not (_is_int(moved_px) and moved_px >= 0):
            raise ValueError("moved_px must be an int >= 0")
        if not (_is_int(clear_px) and clear_px >= 0):
            raise ValueError("clear_px must be an int >= 0")
        self._shared = shared
        self._locator = locator
        self._clock = clock
        self._period_s = float(period_s)
        self._absent_looks = int(absent_looks)
        self._moved_px = int(moved_px)
        self._log = log if log is not None else _print_error
        self._dot = dot
        self._clear_px = int(clear_px)
        # Guards the two values other threads read: the current sighting, replaced whole, and the first sightings.
        self._lock = threading.Lock()
        self._current: RuneSighting | None = None
        self._sightings: list[RuneSighting] = []
        self._fault: str | None = None  # under the lock too; once set it stays
        # Only `look` uses these (one thread at a time; see the module docstring).
        self._last_frame = None  # a reference, not an id()
        self._prev_look_ns: int | None = None
        self._in_multi_run = False
        self._logged: set[str] = set()
        self._failed_looks = 0  # in a row
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def absent_looks(self) -> int:
        """The constructor's value (C18's gone rule reads it)."""
        return self._absent_looks

    def start(self) -> None:
        """Start the `rune-watch` daemon thread. A second call raises RuntimeError (as `threading.Thread.start`)."""
        if self._thread is not None:
            raise RuntimeError("the rune watch was already started")
        self._thread = threading.Thread(target=self._run, name=THREAD_NAME, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Stop the thread and join it for at most 5 s. Idempotent; works before `start`."""
        self.fault()  # a thread that had ended before now is a fault; afterwards nobody could tell
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(_JOIN_TIMEOUT_S)

    def latest(self) -> RuneSighting | None:
        """The current sighting (None before the first present look). Thread-safe."""
        with self._lock:
            return self._current

    def sightings(self) -> tuple[RuneSighting, ...]:
        """Each rune number's sighting as it was at its first present look, but with the `last_seen_ns` of its latest
        one, oldest first. Thread-safe; still readable after `stop`."""
        with self._lock:
            return tuple(self._sightings)

    def fault(self) -> str | None:
        """Why this watch does not see runes any more, the same sentence from then on; None while it works. A look without
        a new picture is no fault: it neither counts nor ends a row of failed ones. Any thread, but not while another one is
        inside `start`."""
        thread = self._thread
        # in this order: a thread that `stop` ended had the event set before it ended
        ended = thread is not None and not thread.is_alive() and not self._stop_event.is_set()
        with self._lock:
            if self._fault is None and ended:
                self._fault = "its thread has ended"
            return self._fault

    def look(self) -> RuneSighting | None:
        """One look (the module docstring's steps); returns `latest()`."""
        copy = None
        t_ns = 0
        with self._shared.minimap_frame_lock:
            frame = self._shared.minimap_frame
            if frame is not None and frame is not self._last_frame:
                copy = frame.copy()
                self._last_frame = frame
                t_ns = self._clock.now_ns()
        if copy is None:  # no frame, or the frame the last look took: not a look
            return self.latest()
        found = self._locator.locate_all(copy)
        if not is_successful(found):
            self._log_once(f"rune watch: {found.failure()}")
            self._look_failed(str(found.failure()))
            return self.latest()
        matches: tuple[RuneMatch, ...] = found.unwrap()
        if not matches and self._hidden(copy):  # not a look
            self._failed_looks = 0  # but the locators work
            return self.latest()
        self._note_multi(matches)
        with self._lock:
            current = self._current
            if not matches:
                if current is not None:
                    self._current = replace(current, present=False, looks_absent=current.looks_absent + 1)
            else:
                pos = matches[0].pos
                if (current is None or current.looks_absent >= self._absent_looks
                        or abs(pos[0] - current.pos[0]) > self._moved_px
                        or abs(pos[1] - current.pos[1]) > self._moved_px):
                    self._current = RuneSighting(rune=len(self._sightings) + 1, pos=pos, first_seen_ns=t_ns,
                                                 last_seen_ns=t_ns, present=True, looks_absent=0,
                                                 prev_look_ns=self._prev_look_ns)
                    self._sightings.append(self._current)
                else:
                    self._current = replace(current, pos=pos, last_seen_ns=t_ns, present=True, looks_absent=0)
                    self._sightings[-1] = replace(self._sightings[-1], last_seen_ns=t_ns)  # the current rune's entry
            self._prev_look_ns = t_ns
            self._failed_looks = 0
            return self._current

    def _hidden(self, frame: np.ndarray) -> bool:
        """True when a look without a match says nothing about the current rune (step 3): it is present or recent and
        her dot is not found at least `clear_px` from it. Only `look` writes the current sighting, so reading it here
        needs no lock."""
        current = self._current
        if self._dot is None or current is None or current.looks_absent >= self._absent_looks:
            return False
        at = self._dot(frame)
        return at is None or (abs(at[0] - current.pos[0]) < self._clear_px
                              and abs(at[1] - current.pos[1]) < self._clear_px)

    def _note_multi(self, matches: tuple[RuneMatch, ...]) -> None:
        if len(matches) < 2:
            self._in_multi_run = False
            return
        if not self._in_multi_run:
            listed = ", ".join(f"({m.pos[0]}, {m.pos[1]}) s={m.score:.2f}" for m in matches)
            self._log(f"rune watch: {len(matches)} matches {listed}; using the strongest")
        self._in_multi_run = True

    def _look_failed(self, text: str) -> None:
        self._failed_looks += 1
        with self._lock:
            if self._fault is None and self._failed_looks >= BROKEN_LOOKS:
                self._fault = f"every look failed: {text}"

    def _log_once(self, line: str) -> None:
        if line not in self._logged:
            self._logged.add(line)
            self._log(line)

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.look()
            except Exception as error:  # a locator bug: a dead watch would leave the trip on an old sighting forever
                self._log_once(f"rune watch: look failed: {type(error).__name__}: {error}")
                self._look_failed(f"{type(error).__name__}: {error}")
            self._stop_event.wait(self._period_s)
