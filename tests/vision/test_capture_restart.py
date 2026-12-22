"""CAPRST241-C1: the capture thread's supervisor (`src/vision/capture_restart.py`; H156, Hong's orch230-1 = B). A fake
capture loop raises, returns, publishes or fails a search on cue; `sleep` and `say` record. No camera is ever made: the
one test that needs `src.vision.vision` (bettercam) patches what it starts."""

import itertools
import threading
import weakref
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

import src.vision.capture_restart as capture_restart
import src.vision.minimap_follow as follow

REPO = Path(__file__).resolve().parents[2]


class Stop(BaseException):
    """Ends a fake loop's script, as the loop tests' `Stop` ends the real loop."""


def new_shared():
    lock = threading.Lock()
    return SimpleNamespace(minimap_frame_lock=lock, minimap_frame_new=threading.Condition(lock), minimap_frame=None,
                           minimap_lost=False)


def broke(n):
    return f"Screen capture stopped working (ValueError: Invalid Region {n}). Starting it again."


def back(n):
    return f"Screen capture is working again (try {n})."


def gave_up(n):
    return (f"Screen capture could not be started again after 4 tries (ValueError: Invalid Region {n}). Helix no longer "
            "sees the screen: close Helix and start it again.")


class Script:
    """A fake capture loop. Call n plays `steps[n]` move by move: "p" publishes a picture, "s" is a failed search, "r"
    raises ValueError("Invalid Region <n>"), "e" returns. A step that neither raises nor returns, and any call past the
    last step, raises `Stop`. `seen` holds (capture_down, capture_restarts) at the start of each call, under the lock."""

    def __init__(self, *steps):
        self.steps, self.calls, self.trackers, self.seen = steps, 0, [], []

    def __call__(self, shared, tracker):
        self.trackers.append(tracker)
        with shared.minimap_frame_lock:
            self.seen.append((getattr(shared, "capture_down", None), getattr(shared, "capture_restarts", 0)))
        if self.calls >= len(self.steps):
            raise Stop
        self.calls += 1
        for move in self.steps[self.calls - 1]:
            if move == "p":
                tracker.publish(np.zeros((2, 2, 3), np.uint8), self.calls)
            elif move == "s":
                tracker.search_failed()
            elif move == "r":
                raise ValueError(f"Invalid Region {self.calls}")
            elif move == "e":
                return
        raise Stop


def run(script, shared=None):
    """`capture_restart.run` over `script`; `returned` is True when it gave up and returned, False when `Stop` ended it."""
    shared = new_shared() if shared is None else shared
    sleeps, said = [], []
    try:
        capture_restart.run(shared, script, sleep=sleeps.append, say=said.append)
        returned = True
    except Stop:
        returned = False
    return SimpleNamespace(shared=shared, sleeps=sleeps, said=said, returned=returned)


def fields(shared):
    return (getattr(shared, "capture_down", None), getattr(shared, "capture_gave_up", False),
            getattr(shared, "capture_restarts", 0))


def test_an_error_restarts_the_capture_and_says_so_once():
    script = Script("r", "p")
    got = run(script)
    assert script.calls == 2 and not got.returned
    assert got.sleeps == [0.0]  # try 1 at once
    assert got.said == ["Screen capture stopped working (ValueError: Invalid Region 1). Starting it again.",
                        "Screen capture is working again (try 1)."]
    assert script.seen[1] == ("ValueError: Invalid Region 1", 0)  # down while try 1 starts
    assert fields(got.shared) == (None, False, 1)
    assert script.trackers[0] is script.trackers[1]


def test_the_old_camera_is_gone_before_the_next_create():
    """bettercam's `create` hands back the live camera for the same device and output (`_camera_instances`, a
    `WeakValueDictionary`) and its `__del__` releases it. The loop's camera is a local of its frame: a supervisor that
    kept the exception (and so its traceback and that frame) would get the broken camera back on every try."""
    live = weakref.WeakValueDictionary()
    numbers = itertools.count(1)
    made, released = [], []

    class Camera:
        def __init__(self):
            self.n = next(numbers)

        def __del__(self):
            released.append(self.n)

    def create():
        camera = live.get((0, 1))
        if camera is None:
            camera = live[(0, 1)] = Camera()
        return camera

    def capture(shared, tracker):
        camera = create()
        made.append((camera.n, list(released)))  # the camera this try got, and those released before it was made
        if len(made) == 1:
            raise ValueError("Invalid Region")
        tracker.publish(np.zeros((2, 2, 3), np.uint8), 1)
        raise Stop

    with pytest.raises(Stop):
        capture_restart.run(new_shared(), capture, sleep=lambda _s: None, say=lambda _line: None)
    assert made == [(1, []), (2, [1])]


def test_four_failed_tries_give_up_and_the_thread_ends():
    script = Script("r", "r", "r", "r", "r")  # a sixth call would raise Stop: run must return after the fifth
    got = run(script)
    assert got.returned and script.calls == 5
    assert capture_restart.RESTART_WAITS_S == (0.0, 0.5, 1.0, 2.0)
    assert got.sleeps == [0.0, 0.5, 1.0, 2.0]
    assert got.said == [broke(1), "Screen capture could not be started again after 4 tries (ValueError: Invalid Region "
                                  "5). Helix no longer sees the screen: close Helix and start it again."]
    assert fields(got.shared) == ("ValueError: Invalid Region 1", True, 0)  # down from the first break, never back


def test_the_count_starts_again_after_a_picture():
    script = Script("r", "r", "pr", "r", "r", "r", "r")
    got = run(script)
    assert got.returned and script.calls == 7
    assert got.sleeps == [0.0, 0.5, 0.0, 0.5, 1.0, 2.0]
    assert got.said == [broke(1), back(2), broke(3), gave_up(7)]
    assert fields(got.shared) == ("ValueError: Invalid Region 3", True, 1)


def test_a_failed_search_counts_as_a_working_capture():
    """After a restart the loop's first search finds no minimap: the capture works (a whole screen came), and a picture
    having been published before the break, the minimap is lost, not "not found yet"."""
    got = run(Script("pr", "s"))
    assert got.said == [broke(1), back(1), follow.LOST_LINE]
    assert fields(got.shared) == (None, False, 1) and got.shared.minimap_lost
    got = run(Script("psr", "s"))  # already searching when it broke: the clear comes before search_failed's early return
    assert got.said == [follow.LOST_LINE, broke(1), back(1)]
    assert fields(got.shared) == (None, False, 1) and got.shared.minimap_lost


def test_lost_and_found_again_survive_a_restart():
    script = Script("psr", "p")
    got = run(script)
    assert got.said == [follow.LOST_LINE, broke(1), back(1), follow.FOUND_AGAIN_LINE] and not got.shared.minimap_lost
    assert script.trackers[0] is script.trackers[1]
    got = run(Script("sr", "p"))  # no picture before the break: still "found", not "found again"
    assert got.said == [follow.NOT_FOUND_LINE, broke(1), back(1), follow.FOUND_LINE]


def test_a_loop_that_returns_is_restarted_too():
    got = run(Script("e", "p"))
    assert got.said == ["Screen capture stopped working (the capture loop ended). Starting it again.", back(1)]
    assert got.sleeps == [0.0] and fields(got.shared) == (None, False, 1)


@pytest.mark.parametrize("error", [Stop, KeyboardInterrupt, SystemExit])
def test_base_exceptions_pass_through(error):
    said, sleeps = [], []
    shared = new_shared()

    def capture(shared, tracker):
        raise error

    with pytest.raises(error):
        capture_restart.run(shared, capture, sleep=sleeps.append, say=said.append)
    assert said == [] and sleeps == [] and fields(shared) == (None, False, 0)


def test_the_capture_fields_are_written_under_the_lock():
    class Holder:
        """Notes every write of a `capture_` field with whether `minimap_frame_lock` was held."""

        def __init__(self):
            lock = threading.Lock()
            self.minimap_frame_lock, self.minimap_frame_new = lock, threading.Condition(lock)
            self.minimap_frame, self.minimap_lost, self.writes = None, False, []

        def __setattr__(self, name, value):
            if name.startswith("capture_"):
                self.writes.append((name, value, self.minimap_frame_lock.locked()))
            super().__setattr__(name, value)

    holder = Holder()
    got = run(Script("r", "pr", "sr", "r", "r", "r", "r"), holder)
    assert got.returned
    assert holder.writes == [
        ("capture_down", "ValueError: Invalid Region 1", True),
        ("capture_down", None, True), ("capture_restarts", 1, True),  # the publish of try 1
        ("capture_down", "ValueError: Invalid Region 2", True),
        ("capture_down", None, True), ("capture_restarts", 2, True),  # the failed search of try 1
        ("capture_down", "ValueError: Invalid Region 3", True),
        ("capture_gave_up", True, True),
    ]


def test_the_traceback_goes_to_the_terminal(capsys):
    run(Script("r", "p"))
    err = capsys.readouterr().err
    assert "Traceback (most recent call last)" in err and "ValueError: Invalid Region 1" in err


# ---- where the thread starts ----------------------------------------------------------------------------------------

def test_the_app_starts_the_capture_with_restarts():
    text = (REPO / "src" / "main.py").read_text(encoding="utf-8")
    assert "target=capture_with_restarts" in text and "capture_and_process_minimap" not in text
    for line in ("self.capture_down = None", "self.capture_gave_up = False", "self.capture_restarts = 0"):
        assert line in text  # SharedInfo declares the three fields


def test_start_capture_runs_the_capture_with_restarts(monkeypatch):
    vision_mod = pytest.importorskip("src.vision.vision")  # needs Windows and bettercam
    from src.route import runtime

    ran = []
    monkeypatch.setattr(vision_mod, "capture_with_restarts", ran.append)
    shared = runtime.SharedFrame()
    assert fields(shared) == (None, False, 0) and vars(shared).keys() >= {"capture_down", "capture_gave_up",
                                                                          "capture_restarts"}
    thread = runtime.start_capture(shared)
    thread.join(5)
    assert ran == [shared] and thread.name == "minimap-capture" and thread.daemon


def test_capture_with_restarts_hands_the_loop_to_the_supervisor(monkeypatch):
    """Each try runs the loop with the tracker the supervisor hands it and the monitor's shared camera (`get_camera(0, 1,
    make=False)`); the first try makes that wrapper's camera if it has none (`ensure`), and from the second try on the
    camera is made again inside it first (`renew`, H156). With a camera passed in, `get_camera` is never asked (INT1: the
    merged capture restart and the rune solver's shared camera; INT1R M4)."""
    vision_mod = pytest.importorskip("src.vision.vision")

    class Wrapper:
        ensured = renewed = 0

        def ensure(self):
            self.ensured += 1

        def renew(self):
            self.renewed += 1

    def get_camera(*args, **kwargs):
        assert (args, kwargs) == ((0, 1), {"make": False})
        return own

    def loop(shared, tracker, camera):
        assert camera.ensured == 1  # on the first try only
        loops.append((shared, tracker, camera, camera.renewed))

    own, loops, got = Wrapper(), [], []
    monkeypatch.setattr(vision_mod, "get_camera", get_camera)
    monkeypatch.setattr(vision_mod, "capture_and_process_minimap", loop)
    monkeypatch.setattr("src.vision.capture_restart.run", lambda shared, capture, **kw: got.append((shared, capture)))
    vision_mod.capture_with_restarts("shared")
    (shared, capture), = got
    assert shared == "shared"
    capture("shared", "tracker")
    capture("shared", "tracker")
    assert loops == [("shared", "tracker", own, 0), ("shared", "tracker", own, 1)]
    given, loops[:], got[:] = Wrapper(), [], []
    monkeypatch.setattr(vision_mod, "get_camera", lambda *a, **k: pytest.fail("get_camera asked with a camera given"))
    vision_mod.capture_with_restarts("shared", camera=given)
    for _ in range(3):
        got[0][1]("shared", "tracker")
    assert loops == [("shared", "tracker", given, 0), ("shared", "tracker", given, 1), ("shared", "tracker", given, 2)]


def test_capture_with_restarts_hands_its_say_on(monkeypatch):
    vision_mod = pytest.importorskip("src.vision.vision")
    got = []
    monkeypatch.setattr("src.vision.capture_restart.run", lambda shared, capture, **kw: got.append((shared, kw)))
    said = []
    vision_mod.capture_with_restarts("shared", said.append)
    assert got == [("shared", {"say": said.append})]
    got.clear()
    vision_mod.capture_with_restarts("shared")  # no say: the console, as before
    assert got[0][1] == {"say": print}
