"""DES-B1a unit U1: the capture loop hands over the whole-monitor picture (`SharedInfo.screen`, a `ScreenFrame`) beside
the minimap, every `screen_period_s` seconds, and none of it costs the minimap a picture, its stamp or its rules.

The camera is the real `camera.CameraWrapper` with `grab_stamped` replaced (`LoopCamera`), so the loop's own
`_grab_stamped` runs and every grab, of a search too, is seen with the region it asked for. The clock is a number that
the test moves. The synthetic screens are the ones of `test_minimap_follow.py`. Windows only, as `vision.py` is."""
import ctypes
import sys
import threading
import weakref
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

if sys.platform != "win32":
    pytest.skip("bettercam and comtypes are Windows only", allow_module_level=True)

import src.vision.camera as camera_mod  # noqa: E402
import src.vision.minimap_follow as follow  # noqa: E402
import src.vision.vision as vision_mod  # noqa: E402
from src.route import runtime  # noqa: E402
from src.screen.types import ScreenFrame  # noqa: E402
from test_minimap_follow import Stop, build_screen, lock_for, new_shared, region_of  # noqa: E402

WHOLE = None  # the region of a whole-monitor grab
PERIOD = 0.2
MATCH_S = 0.11  # what one of a search's four template matches takes, on the fake clock (about 0.1 s on the PC)


class Clock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


class LoopCamera(camera_mod.CameraWrapper):
    """The shared camera; its one grab gives `gray`, whole or cropped, stamped with the number of the call.

    `script(camera)` runs before every grab: it may change `gray`, move the clock, or return `NOTHING_NEW` (a still
    monitor: the grab gives None). What the holder shows is noted before every grab, so everything the loop publishes is
    seen: a grab lies between any two pictures it publishes."""

    NOTHING_NEW = object()

    class _Cam:  # a plain object() takes no weak reference, which `renew` needs
        pass

    def __init__(self, shared, gray, clock, *, script=None, max_grabs=40, grab_s=0.0):
        super().__init__(self._Cam(), self._Cam)
        self.shared, self.gray, self.clock, self.script = shared, gray, clock, script
        self.max_grabs, self.grab_s = max_grabs, grab_s
        self.asked = []  # the region of every grab
        self.matches = 0  # template matches so far (`slow_match` counts)
        self.matches_at = []  # the same, at every grab
        self.minimaps = []  # the stamps of the minimap pictures published
        self.screens = []  # the ScreenFrames published
        self.grabbed_at = []  # the clock at every grab
        self.whole = []  # weak references to the whole pictures handed out
        self.most_alive = 0

    @property
    def n(self):
        return len(self.asked)

    def note(self):
        with self.shared.minimap_frame_lock:
            stamp = getattr(self.shared, "minimap_frame_ns", None)  # `new_shared` has none before the first picture
        if stamp is not None and stamp not in self.minimaps[-1:]:
            self.minimaps.append(stamp)
        screen = getattr(self.shared, "screen", None)
        if screen is not None and (not self.screens or screen is not self.screens[-1]):
            self.screens.append(screen)

    def grab_stamped(self, region_of_interest=None):
        assert not self.shared.minimap_frame_lock.locked(), "a grab was made under minimap_frame_lock"
        self.note()
        self.asked.append(region_of_interest)
        self.matches_at.append(self.matches)
        self.grabbed_at.append(self.clock.now)
        if self.n > self.max_grabs:
            raise Stop
        self.clock.now += self.grab_s
        if self.script is not None and self.script(self) is self.NOTHING_NEW:
            return None
        if region_of_interest is None:
            picture = cv2.cvtColor(self.gray, cv2.COLOR_GRAY2BGR)
            self.whole.append(weakref.ref(picture))
            self.most_alive = max(self.most_alive, sum(ref() is not None for ref in self.whole))
        else:
            x1, y1, x2, y2 = region_of_interest
            picture = cv2.cvtColor(self.gray[y1:y2, x1:x2], cv2.COLOR_GRAY2BGR)
        return picture, self.n


def holder(period=PERIOD):
    shared = runtime.SharedFrame()
    shared.screen_period_s = period
    return shared


@pytest.fixture
def loop(monkeypatch):
    """`run(shared, gray, ...)`: the capture loop over a `LoopCamera` until its last grab; gives the camera back."""
    def run(shared, gray, *, script=None, max_grabs=40, grab_s=0.0, match_s=0.0, keep_screens=True):
        clock = Clock()
        camera = LoopCamera(shared, gray.copy(), clock, script=script, max_grabs=max_grabs, grab_s=grab_s)
        if not keep_screens:
            camera.note = lambda: None  # hold no picture, for the count of those alive
        match = cv2.matchTemplate

        def slow_match(*args, **kwargs):
            clock.now += match_s
            camera.matches += 1
            return match(*args, **kwargs)

        camera.sleeps, camera.shown_at_sleep = [], []  # every pause, and the stamp of the screen picture out by then

        def sleep(seconds):
            camera.sleeps.append(seconds)
            camera.shown_at_sleep.append(getattr(getattr(shared, "screen", None), "t_ns", None))

        with monkeypatch.context() as patch:
            patch.setattr(vision_mod, "_monotonic", clock)
            patch.setattr(vision_mod.time, "sleep", sleep)
            patch.setattr(cv2, "matchTemplate", slow_match)
            with pytest.raises(Stop):
                vision_mod.capture_and_process_minimap(shared, camera=camera)
        return camera
    return run


def covered():
    """The same screen without its minimap. Not a flat window: a search takes flat gray without noise for a minimap."""
    return build_screen(minimap=False)[0]


# ---- off: today's loop --------------------------------------------------------------------------------------------

@pytest.mark.parametrize("make_holder", [new_shared, lambda: holder(None)], ids=["a holder without the fields", "period None"])
def test_period_none_loop_is_unchanged(loop, make_holder):
    """Written against the loop as it was before this unit, and green there: with the period off the camera gets the same
    grabs, in the same order. A search waits for a picture (grab 1 gives none), the minimap is followed and a grab that
    gives none is asked for again (grab 5), it is covered at grab 10 and back at 14, and it is searched for again after
    22 s (one second per grab)."""
    gray, spots = build_screen()
    box = lock_for(gray, spots).box
    shared = make_holder()

    def script(camera):
        if camera.n in (1, 5):
            return camera.NOTHING_NEW
        if camera.n == 10:
            camera.gray = covered()
        if camera.n == 14:
            camera.gray = gray

    camera = loop(shared, gray, script=script, grab_s=1.0)
    assert camera.asked == [WHOLE] * 2 + [box] * 8 + [WHOLE] * 4 + [box] * 22 + [WHOLE] + [box] * 4
    assert camera.minimaps == [3, 4, 6, 7, 8, 9, *range(15, 37), 38, 39, 40]
    assert camera.sleeps == [0.0] * len(camera.minimaps)
    assert getattr(shared, "screen", None) is None


# ---- point 1: the minimap loop ------------------------------------------------------------------------------------

def test_due_turn_publishes_minimap_and_screen_from_one_grab(loop):
    """The clock moves 20.1 ms per grab, so a turn is due 11 grabs after the last picture. It grabs the whole monitor in
    place of the minimap's box, and that one grab gives both pictures: no grab is added and no minimap picture is lost.
    (Grab 2 lies between the corners of the first search, which has nothing to go by yet.)"""
    gray, spots = build_screen()
    camera = loop(holder(), gray, grab_s=0.0201)
    whole = [n for n, region in enumerate(camera.asked, 1) if region is WHOLE]
    assert whole == [1, 2, 13, 24, 35]
    assert set(camera.asked) == {WHOLE, lock_for(gray, spots).box}
    assert camera.minimaps == list(range(3, 41))  # every grab after the search is a minimap picture
    assert [frame.t_ns for frame in camera.screens] == whole[1:]


def test_box_is_the_crop_in_screen_px(loop):
    """The minimap picture is exactly what lies at `minimap_box` in the whole picture of the same stamp."""
    gray, spots = build_screen()
    shared = holder()
    loop(shared, gray, max_grabs=13, grab_s=0.0201)
    screen = shared.screen
    assert screen.t_ns == shared.minimap_frame_ns == 13
    assert screen.minimap_box == region_of(spots) and all(type(edge) is int for edge in screen.minimap_box)
    x1, y1, x2, y2 = screen.minimap_box
    assert screen.bgr.shape == (*gray.shape, 3)
    assert np.array_equal(cv2.cvtColor(screen.bgr[y1:y2, x1:x2], cv2.COLOR_BGR2RGB), shared.minimap_frame)


def test_cover_is_published_before_the_search(loop):
    """The first picture that shows a cover, on a due turn, is not thrown away: it is out before the search's first grab,
    without a box, and the minimap picture and the lost flag stay with the old rules."""
    gray, _ = build_screen()
    shared = holder()
    before_the_search = []

    def script(camera):
        if camera.n == 13:
            camera.gray = covered()
        if camera.n == 14:
            before_the_search.append((shared.screen, shared.minimap_frame_ns, getattr(shared, "minimap_lost", False)))

    camera = loop(shared, gray, script=script, max_grabs=14, grab_s=0.0201)
    assert camera.asked[12:14] == [WHOLE, WHOLE]
    ((screen, minimap_ns, lost),) = before_the_search
    assert (screen.t_ns, screen.minimap_box, minimap_ns, lost) == (13, None, 12, False)
    assert np.array_equal(screen.bgr[:, :, 0], covered())


def test_black_minimap_is_published_before_the_pause(loop):
    """The minimap's inside goes black with its corners intact: the loop pauses 1 s, so the picture goes out first."""
    gray, spots = build_screen()
    x1, y1, x2, y2 = region_of(spots)
    shared = holder()

    def script(camera):
        if camera.n == 13:
            camera.gray = gray.copy()
            camera.gray[y1:y2, x1:x2] = 0

    camera = loop(shared, gray, script=script, max_grabs=13, grab_s=0.0201)
    assert (camera.sleeps[-1], camera.shown_at_sleep[-1]) == (vision_mod.MINIMAP_DETECTION_RETRY_DELAY_S, 13)
    assert (shared.screen.t_ns, shared.screen.minimap_box, shared.minimap_frame_ns) == (13, None, 12)


def test_the_minimap_goes_out_first_and_never_under_both_locks(loop, monkeypatch):
    """On a due turn the walker's picture is out before the readers' one, and neither is stored while the other lock is
    held."""
    gray, _ = build_screen()
    shared, order = holder(), []

    class Watched:  # minimap_frame_lock, refusing to be taken under screen_lock
        def __init__(self, lock):
            self.lock, self.locked = lock, lock.locked

        def __enter__(self):
            assert not shared.screen_lock.locked(), "both locks at once"
            return self.lock.__enter__()

        def __exit__(self, *error):
            return self.lock.__exit__(*error)

    shared.minimap_frame_lock = Watched(shared.minimap_frame_lock)
    publish, publish_screen = follow.LostTracker.publish, follow.LostTracker.publish_screen

    def minimap(self, frame_rgb, frame_ns):
        order.append(("minimap", frame_ns))
        publish(self, frame_rgb, frame_ns)

    def screen(self, frame):
        assert not shared.minimap_frame_lock.locked(), "both locks at once"
        order.append(("screen", frame.t_ns))
        publish_screen(self, frame)

    monkeypatch.setattr(follow.LostTracker, "publish", minimap)
    monkeypatch.setattr(follow.LostTracker, "publish_screen", screen)
    loop(shared, gray, max_grabs=14, grab_s=0.0201)
    assert order[-3:] == [("minimap", 13), ("screen", 13), ("minimap", 14)]


def test_a_smaller_monitor_picture_is_searched_again(loop):
    """A due turn's picture after the display became smaller than the place of the minimap: the loop searches again; it
    does not break."""
    gray, spots = build_screen()
    shared = holder()

    def script(camera):
        if camera.n == 13:
            camera.gray = build_screen(minimap=False)[0][:50, :90]  # nothing of the minimap's box is left

    camera = loop(shared, gray, script=script, max_grabs=13, grab_s=0.0201)
    assert (shared.screen.t_ns, shared.screen.minimap_box) == (13, None)
    assert camera.asked[-1] is WHOLE


# ---- point 2: the search loop -------------------------------------------------------------------------------------

def test_between_corners_a_fresh_picture_every_period(loop):
    """No minimap on the screen. A search takes 0.44 s, so waiting for its end would give a picture every 0.44 s, 0.44 s
    old; with a grab between the corners one comes at the latest one corner after the period."""
    gray = build_screen(minimap=False)[0]
    shared = holder()
    camera = loop(shared, gray, max_grabs=20, match_s=MATCH_S)
    gaps = np.diff([camera.grabbed_at[frame.t_ns - 1] for frame in camera.screens])
    assert len(gaps) >= 10 and gaps.max() <= PERIOD + MATCH_S + 1e-6
    assert all(frame.minimap_box is None for frame in camera.screens)
    published = {frame.t_ns for frame in camera.screens}
    fresh = {n for n, matches in enumerate(camera.matches_at, 1) if matches % 4}  # grabbed between two corners
    assert published == fresh & set(range(21))
    assert shared.minimap_frame is None  # a picture between the corners is not a minimap picture


def test_a_picture_between_corners_leaves_the_search_alone(loop):
    """The minimap comes back while a search of a picture without it runs. The pictures between the corners show it at its
    old place, and the search still ends without it: they are for the readers, not for the search or the minimap."""
    gray, spots = build_screen()
    shared = holder()

    def script(camera):
        if camera.n == 2:
            camera.gray = covered()
        if camera.matches_at[-1] % 4 and camera.n > 5:
            camera.gray = gray

    camera = loop(shared, gray, script=script, max_grabs=20, match_s=MATCH_S)
    back = next(frame for frame in camera.screens if frame.t_ns > 2 and frame.minimap_box is not None)
    assert back.minimap_box == region_of(spots)
    assert camera.matches_at[back.t_ns - 1] % 4  # it was grabbed between two corners
    searched_after = next(n for n in range(back.t_ns + 1, 21) if camera.matches_at[n - 1] % 4 == 0)
    assert camera.asked[searched_after - 1] is WHOLE  # that search failed; the next one, on a new picture, finds it
    assert min(stamp for stamp in camera.minimaps if stamp > 2) > searched_after


def test_still_monitor_does_not_hold_up_the_search(loop):
    """Nothing changes on the monitor after the search's first picture: each look between two corners is one try, and the
    search goes on. Its own picture is then the newest there is, and it goes out with the box it was found at."""
    gray, spots = build_screen()
    shared = holder()

    def script(camera):
        if 0 < camera.matches < 4:
            return camera.NOTHING_NEW

    camera = loop(shared, gray, script=script, max_grabs=8, match_s=MATCH_S)
    assert camera.matches_at[:5] == [0, 1, 2, 3, 4]  # one try before each corner, none repeated
    assert [(frame.t_ns, frame.minimap_box) for frame in camera.screens] == [(1, region_of(spots))]
    assert camera.minimaps == [5, 6, 7, 8]


def test_still_monitor_without_a_minimap_shows_the_searched_picture(loop):
    """The same with no minimap on it: a search that failed hands over its own picture, without a box."""
    shared = holder()

    def script(camera):
        if 0 < camera.matches < 4:
            return camera.NOTHING_NEW

    camera = loop(shared, covered(), script=script, max_grabs=5, match_s=MATCH_S)
    assert camera.matches_at[:5] == [0, 1, 2, 3, 4]
    assert [(frame.t_ns, frame.minimap_box) for frame in camera.screens] == [(1, None)]


def test_a_covered_minimap_has_no_box_between_corners(loop):
    """The minimap was found and is covered from grab 10 on: a picture between two corners is looked at before it gets
    the old place, so none of them says that the minimap is there."""
    gray, _ = build_screen()

    def script(camera):
        if camera.n == 10:
            camera.gray = covered()

    camera = loop(holder(), gray, script=script, max_grabs=20, match_s=MATCH_S)
    since = [frame for frame in camera.screens if frame.t_ns >= 10]
    assert any(camera.matches_at[frame.t_ns - 1] % 4 for frame in since)  # some lie between two corners
    assert all(frame.minimap_box is None for frame in since)


def test_refind_keeps_the_box(loop):
    """The search again after 22 s, with the minimap where it was: every picture meanwhile says where it is."""
    gray, spots = build_screen()

    def script(camera):
        if camera.n == 10:
            camera.clock.now += 22.0

    camera = loop(holder(), gray, script=script, max_grabs=20, match_s=MATCH_S)
    assert camera.matches == 8  # two searches
    between = [n for n, matches in enumerate(camera.matches_at, 1) if 4 < matches < 8]
    assert between and set(between) <= {frame.t_ns for frame in camera.screens}
    after_the_first = [frame.minimap_box for frame in camera.screens if frame.t_ns >= 10]
    assert after_the_first and set(after_the_first) == {region_of(spots)}


def test_stamps_never_go_back(loop):
    """Cover, search, find and re-find: a searched picture that is older than one published between its corners stays in."""
    gray, _ = build_screen()

    def script(camera):
        if camera.n == 15:
            camera.gray = covered()
        if camera.n == 30:
            camera.gray = gray
        if camera.n == 45:
            camera.clock.now += 22.0

    camera = loop(holder(), gray, script=script, max_grabs=60, grab_s=0.0201, match_s=MATCH_S)
    stamps = [frame.t_ns for frame in camera.screens]
    assert len(stamps) > 10 and stamps == sorted(set(stamps))
    assert camera.minimaps == sorted(set(camera.minimaps))


# ---- the readers: slow, absent, half-written ----------------------------------------------------------------------

def minimap_stamps_when_off(loop, gray, **kwargs):
    return loop(holder(None), gray, **kwargs).minimaps


@pytest.mark.parametrize("reader", ["none", "never finishes"])
def test_a_slow_or_absent_reader_costs_the_minimap_nothing(loop, reader):
    """The same screens with the period off, with no reader and with one that took a picture and never comes back for the
    next: the same minimap pictures of the same grabs. The first is one grab later in both cases: the first search looks
    once between its corners."""
    gray, _ = build_screen()
    shared, let_go, took = holder(), threading.Event(), []

    def read():
        with shared.screen_new:
            while shared.screen is None:
                shared.screen_new.wait(5)
            frame = shared.screen
        took.append((frame, frame.bgr.copy()))
        let_go.wait(30)  # its step, outside the lock

    thread = threading.Thread(target=read, daemon=True)
    if reader != "none":
        thread.start()
    try:
        camera = loop(shared, gray, max_grabs=200, grab_s=0.0201)
    finally:
        let_go.set()
    assert camera.minimaps == minimap_stamps_when_off(loop, gray, max_grabs=200, grab_s=0.0201)[1:] == list(range(3, 201))
    assert [frame.t_ns for frame in camera.screens] == list(range(2, 201, 11))
    if reader != "none":
        thread.join(5)
        ((frame, copy),) = took
        assert np.array_equal(frame.bgr, copy)  # nobody wrote into it while 199 more pictures came


def test_a_reader_that_keeps_the_lock_does_not_stop_the_capture(loop):
    """`publish_screen` never waits: while a reader holds `screen_lock` the minimap goes on, and the picture that could not
    be handed over is made up for by the next turn's, not one period later."""
    gray, _ = build_screen()
    shared = holder()
    shared.screen_lock.acquire()  # by this thread; a plain `with` in the loop would wait here for ever

    def script(camera):
        if camera.n == 25:
            shared.screen_lock.release()

    done = []
    thread = threading.Thread(target=lambda: done.append(loop(shared, gray, script=script, grab_s=0.0201)), daemon=True)
    thread.start()
    thread.join(20)
    assert done, "the capture waited for the reader"
    (camera,) = done
    assert camera.minimaps == list(range(5, 41))  # 2 to 4 lie between the corners of the first search
    assert [frame.t_ns for frame in camera.screens] == [25, 36]


def test_no_reader_sees_a_half_written_picture(loop):
    """Two readers take pictures as fast as they can while the loop publishes. Every picture is of one grab (its number is
    painted into all of it but the minimap, and is its stamp), and it is still the same when the loop has ended."""
    gray, spots = build_screen()
    x1, y1, x2, y2 = lock_for(gray, spots).box
    outside = np.ones(gray.shape, bool)
    outside[y1:y2, x1:x2] = False
    shared, ended, wrong, kept = holder(0.0), threading.Event(), [], [[], []]

    def script(camera):
        camera.gray = np.where(outside, np.uint8(camera.n % 100 + 10), gray)

    def is_whole(frame):
        box = region_of(spots) if frame.t_ns > 4 else None  # 2 to 4 lie between the corners of the first search
        return (frame.bgr[outside] == frame.t_ns % 100 + 10).all() and frame.minimap_box == box

    def read(mine):
        last = 0
        while not ended.is_set():
            with shared.screen_new:
                frame = shared.screen
                if frame is None or frame.t_ns == last:
                    shared.screen_new.wait(0.01)
                    continue
            if frame.t_ns < last or not is_whole(frame):
                wrong.append(frame.t_ns)
            last = frame.t_ns
            mine.append(frame)

    threads = [threading.Thread(target=read, args=(mine,), daemon=True) for mine in kept]
    for thread in threads:
        thread.start()
    try:
        loop(shared, gray, script=script, max_grabs=300)
    finally:
        ended.set()
    for thread in threads:
        thread.join(5)
    assert not wrong and all(len(mine) > 20 for mine in kept)
    assert all(is_whole(frame) for mine in kept for frame in mine)


def test_a_whole_picture_is_an_array_of_its_own():
    """The next picture is mapped into the same memory of bettercam's: a picture handed over must not lie in it, or a
    reader would see it change. Runs bettercam's own conversion, with and without padding at the end of a row."""
    from bettercam.processor.numpy_processor import NumpyProcessor
    for padding in (0, 16):
        height, width = 40, 64
        surface = np.full((height, width + padding, 4), 10, np.uint8)
        rect = SimpleNamespace(Pitch=(width + padding) * 4,
                               pBits=surface.ctypes.data_as(ctypes.POINTER(ctypes.c_ubyte)))
        processor = NumpyProcessor("BGR")
        first = processor.process(rect, width, height, (0, 0, width, height), 0)
        surface[:] = 20
        second = processor.process(rect, width, height, (0, 0, width, height), 0)
        assert first.shape == second.shape == (height, width, 3)
        assert (first == 10).all() and (second == 20).all()
        assert not np.shares_memory(first, surface) and not np.shares_memory(first, second)


def test_memory_is_a_fixed_number_of_whole_pictures(loop):
    """How many whole pictures are alive at once, however long it runs: 2 with the period off (the searched one stays until
    the next search has its own), 3 with it on, and one more for a reader that holds one."""
    gray, _ = build_screen()

    def script(camera):
        if camera.n in (40, 100):
            camera.gray = covered()
        if camera.n in (60, 120):
            camera.gray = gray

    def most(shared):
        return loop(shared, gray, script=script, max_grabs=200, grab_s=0.0201, match_s=MATCH_S,
                    keep_screens=False).most_alive

    assert most(holder(None)) == 2
    assert most(holder()) == 3

    shared, held, rest = holder(), [], script

    def script(camera):  # noqa: F811 (with a slow reader: it holds the picture it took until it takes the next one)
        rest(camera)
        if camera.n % 25 == 0:
            held[:] = [shared.screen]

    assert most(shared) == 4


# ---- the holder and `publish_screen` ------------------------------------------------------------------------------

def test_holder_without_screen_fields():
    """`record_minimap._Shared` and the holders of older tests have none of the fields: nothing happens, nothing raises."""
    shared = new_shared()
    follow.LostTracker(shared, lambda _line: None).publish_screen(ScreenFrame(np.zeros((2, 2, 3), np.uint8), 1, None))
    assert not hasattr(shared, "screen")


def test_publish_screen_wakes_a_waiter():
    shared, got, waiting = holder(), [], threading.Event()

    def wait():
        with shared.screen_new:
            waiting.set()
            if shared.screen_new.wait(10):
                got.append(shared.screen)

    thread = threading.Thread(target=wait, daemon=True)
    thread.start()
    assert waiting.wait(5)
    with shared.screen_lock:  # the waiter let go of the lock, so it is waiting
        pass
    frame = ScreenFrame(np.zeros((2, 2, 3), np.uint8), 7, (0, 0, 1, 1))
    follow.LostTracker(shared, lambda _line: None).publish_screen(frame)
    thread.join(5)
    assert got == [frame] and not shared.screen_lock.locked()
    assert not hasattr(shared, "minimap_lost") and shared.minimap_frame is None  # the other fields are not touched


def test_both_holders_start_with_the_period_of_their_side():
    from src.main import SharedInfo
    from src.screen.types import SCREEN_PERIOD_S
    app, command_line = SharedInfo(), runtime.SharedFrame()
    assert SCREEN_PERIOD_S == 0.2  # M4 passed at this period (run m4-d), so the app has the picture on (C4)
    assert app.screen_period_s is SCREEN_PERIOD_S and command_line.screen_period_s is None
    for shared in (app, command_line):
        assert shared.screen is None
        assert shared.screen_lock is not shared.minimap_frame_lock
        with shared.screen_lock:
            shared.screen_new.notify_all()  # raises unless the condition is on this lock


def test_the_period_is_switched_while_the_capture_runs(loop):
    """On at grab 10, off at grab 30: whole pictures come at once and stop at once, and `screen` is None again (system
    design 4.11: None when the period is off), so the last one is not kept in memory. The minimap goes on throughout."""
    gray, spots = build_screen()
    box = lock_for(gray, spots).box
    shared = holder(None)

    def script(camera):
        if camera.n == 10:
            shared.screen_period_s = PERIOD
        if camera.n == 30:
            shared.screen_period_s = None

    camera = loop(shared, gray, script=script, grab_s=0.0201)
    assert [n for n, region in enumerate(camera.asked, 1) if region is WHOLE] == [1, 11, 22]
    assert [frame.t_ns for frame in camera.screens] == [11, 22]
    assert camera.asked[30:] == [box] * 11 and shared.screen is None
    assert camera.minimaps == list(range(2, 41))


def test_an_error_between_corners_is_a_break_like_any_other(loop, monkeypatch):
    """The restart rules (H156) hold for the new grab too: the capture says it broke, starts again and says it is back."""
    gray, _ = build_screen()
    shared, said, clock = holder(), [], Clock()

    def script(camera):
        if camera.matches == 1:
            camera.matches = 2  # once
            raise OSError("the output is gone")

    camera = LoopCamera(shared, gray, clock, script=script, max_grabs=20, grab_s=0.0201)
    match = cv2.matchTemplate

    def slow_match(*args, **kwargs):
        clock.now += MATCH_S
        camera.matches += 1
        return match(*args, **kwargs)

    monkeypatch.setattr(vision_mod, "_monotonic", clock)
    monkeypatch.setattr(cv2, "matchTemplate", slow_match)
    with pytest.raises(Stop):
        vision_mod.capture_with_restarts(shared, said.append, camera)
    assert said == [follow.CAPTURE_BROKE_LINE.format(error="OSError: the output is gone"),
                    follow.CAPTURE_BACK_LINE.format(n=1)]
    assert shared.capture_down is None and shared.capture_restarts == 1
    assert shared.minimap_frame is not None and shared.screen.minimap_box is not None
