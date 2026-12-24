import queue
import sys
import threading
from src.vision.vision import capture_with_restarts #using to V2; the capture loop, started again when it breaks (CAPRST241)
from src.gui.gui import MapleGUI
from src.controller.controller import Controller
from src.route import runtime
from src.screen.types import SCREEN_PERIOD_S, ScreenFrame
from src.vision.minimap_follow import SEARCH_LINES


class SharedInfo:
    def __init__(self):
        self.minimap_frame_lock = threading.Lock()
        self.minimap_frame = None #note: numpy array storing data in RGB format (vision converts BGR to RGB before storing it, `LostTracker.publish`, src/vision/minimap_follow.py).
        self.minimap_frame_ns = None #note: stamp of minimap_frame, time.perf_counter_ns() when Windows handed the picture over (QB283 2d). Written with minimap_frame under minimap_frame_lock, by LostTracker.publish only; None until the first picture.
        self.minimap_frame_new = threading.Condition(self.minimap_frame_lock) #note: notified by LostTracker.publish after every new minimap_frame, with minimap_frame_lock held (QB283 2a); the position source waits on it for the next picture. It shares minimap_frame_lock, so every `with minimap_frame_lock:` reader is unchanged.
        self.screen_lock = threading.Lock() #note: guards screen alone. Never take it while holding minimap_frame_lock, nor the other way round, and hold it only to read the reference (DES-B1a 2.1).
        self.screen: ScreenFrame | None = None #note: the newest picture of the whole monitor (BGR), its stamp and the minimap's place in it. Written by LostTracker.publish_screen only (the capture thread); nobody writes into its array. None before the first one and while screen_period_s is None. In memory only: it can show other windows.
        self.screen_new = threading.Condition(self.screen_lock) #note: notified after every new screen.
        self.screen_period_s = SCREEN_PERIOD_S #note: seconds between two of them, None = off. The app starts with SCREEN_PERIOD_S, so it takes them from its start, farm run or not (in memory only); the capture reads it every turn.
        self.minimap_lost = False #note: True while the capture has lost a minimap it had found (VIS162-FIX). Written with minimap_frame under minimap_frame_lock, by the vision thread only; minimap_frame keeps its last picture meanwhile, so the walker reads "no new frame".
        self.capture_down = None #note: None while the screen capture works; else the error text ("<ErrorType>: <message>") of the break that stopped it, until it delivers a picture again (CAPRST241, H156). Written under minimap_frame_lock by LostTracker only (src/vision/minimap_follow.py); readers use getattr(..., None).
        self.capture_gave_up = False #note: True once the capture's restarts ran out (4 tries, src/vision/capture_restart.py); never cleared, the capture thread has ended. Same writer and lock; readers use getattr(..., False).
        self.capture_restarts = 0 #note: how many restarts of the capture delivered a picture since Helix started. Same writer and lock; readers use getattr(..., 0).
        self.minimap_lines = queue.SimpleQueue() #note: the four minimap-search lines (minimap_follow.SEARCH_LINES), put by the capture thread through capture_say, taken by the window (STATUS261-T3a, H161). Unbounded but tiny (one line per found/lost change) and its put never blocks, so the capture loop never waits on the window; readers use getattr(..., None).

def capture_say(shared):
    """The `say` the capture thread gets: prints every line as before and also queues the four minimap-search lines on
    `shared.minimap_lines` for the window (STATUS261-T3a). The three capture-state lines are only printed."""
    def say(line):
        print(line)
        if line in SEARCH_LINES:
            shared.minimap_lines.put(line)  # SimpleQueue.put runs in C, holds no lock the Tk thread waits on, never blocks
    return say

def main():
    # MapleStory runs as administrator, so F12 only stops a walk if Helix does too (RT-FIX-1, H82): an unelevated start
    # runs this command again elevated, one Windows prompt, and this copy ends.
    elevation = runtime.ensure_elevated()
    if elevation is runtime.Elevation.RELAUNCHED:
        print("Helix is starting again as administrator in a new window; this one has nothing more to do.")
        return
    notice = None if elevation is runtime.Elevation.ELEVATED else runtime.NOT_ELEVATED_TEXT  # declined, or opted out
    if notice is not None:
        print(f"warning: {notice}", file=sys.stderr)

    sharedInfo = SharedInfo()

    # the capture thread: the main window does not wait for it, it shows the minimap once the first frame arrives
    minimap_capture_worker = threading.Thread(target=capture_with_restarts,args= (sharedInfo, capture_say(sharedInfo)) ,daemon=True)
    minimap_capture_worker.start()

    controller = Controller(sharedInfo = sharedInfo, CSV = None, characterClass = None)
    gui = MapleGUI(controller = controller , sharedInfo=sharedInfo)
    gui.start(startup_notice = notice) #this starts another thread for the GUI, nothing after this line will run.


if __name__ == "__main__":
    main()
