"""What the windows show in place of the minimap picture while the capture has no good picture to give (VIS162-FIX,
CAPRST241 C3): the message in place of the frozen picture.

The vision thread raises `SharedInfo.minimap_lost` when a search finds no minimap, after it had published one, and
lowers it with the next picture (`src/vision/minimap_follow.py`). It also writes the capture's own state when the
capture loop breaks (H156): `capture_down` (the error text while it restarts), `capture_gave_up` (the tries ran out) and
`capture_restarts`. All of them are read with `getattr`: the holders the capture also writes into (`runtime.SharedFrame`,
the recorder's, test fakes) have none, and then nothing is lost and the capture works.
"""

LOST_TEXT = "Minimap lost: searching for it"
CAPTURE_DOWN_TEXT = "Screen capture stopped: starting it again"  # G1: the capture broke and Helix is restarting it
CAPTURE_GAVE_UP_TEXT = "Screen capture stopped. Close Helix and start it again."  # G2: the tries ran out
# What the console box says once, outside a run, when the capture gave up: T3's sentence (src/vision/minimap_follow.py)
# with the error of the break and without its try count, which only the capture thread knows.
CAPTURE_GAVE_UP_CONSOLE = ("Screen capture could not be started again ({error}). Helix no longer sees the screen: "
                           "close Helix and start it again.")
LOST_TAG = "minimap_lost"
_TEXT_TAG = "minimap_lost_text"
LOST_REFUSAL_TEXT = f"{LOST_TEXT}. Try again when the minimap is back."  # what a button that reads the frame says (LOST171)


def read_minimap(shared):
    """(frame, message), read together under `minimap_frame_lock`: the reference only, no Tk call while the lock is held.
    `message` is what to show in place of the picture, or None for the picture itself: `CAPTURE_GAVE_UP_TEXT` once the
    capture gave up, else `CAPTURE_DOWN_TEXT` while it is restarting, else `LOST_TEXT` while the minimap is lost (only
    with a frame: nothing is lost before the first picture). The capture's text wins over the lost text, and shows even
    before the first picture, since the windows have no picture to cover then."""
    with shared.minimap_frame_lock:
        frame = shared.minimap_frame
        gave_up = bool(getattr(shared, "capture_gave_up", False))
        down = getattr(shared, "capture_down", None)
        lost = bool(getattr(shared, "minimap_lost", False))
    if gave_up:
        return frame, CAPTURE_GAVE_UP_TEXT
    if down is not None:
        return frame, CAPTURE_DOWN_TEXT
    return frame, (LOST_TEXT if lost and frame is not None else None)


def is_lost(shared):
    """True while the capture has lost the minimap: that flag only, read under `minimap_frame_lock`. A capture that broke
    (H156) with the minimap in sight is not "lost": `read_minimap`'s message says it, and Start refuses after the give-up."""
    with shared.minimap_frame_lock:
        return bool(getattr(shared, "minimap_lost", False))


def capture_gave_up_line(shared):
    """The console box's sentence for a capture that gave up: `CAPTURE_GAVE_UP_CONSOLE` with the error of the break that
    started the stretch (`capture_down`, which the give-up does not clear), read under `minimap_frame_lock`."""
    with shared.minimap_frame_lock:
        error = getattr(shared, "capture_down", None)
    return CAPTURE_GAVE_UP_CONSOLE.format(error=error or "no error text")


def show_lost(canvas, width, height, text=LOST_TEXT):
    """Cover the canvas (a minimap picture with node marks) with `text`; drawn once, raised over what is drawn later,
    and the words change in place when `text` does (the lost text, then the capture's)."""
    if not canvas.find_withtag(LOST_TAG):
        canvas.create_rectangle(0, 0, width, height, fill="#202020", outline="", tags=LOST_TAG)
        canvas.create_text(width // 2, height // 2, text=text, fill="white", width=max(width - 8, 20),
                           justify="center", tags=(LOST_TAG, _TEXT_TAG))
    else:
        canvas.itemconfigure(_TEXT_TAG, text=text)
    canvas.tag_raise(LOST_TAG)


def clear_lost(canvas):
    canvas.delete(LOST_TAG)
