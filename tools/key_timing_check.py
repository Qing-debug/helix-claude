"""The key-timing check (WALKFIX Task 10A, QB283 2b; Hong, QB283: "check that this does not make the keys late").

    python tools/key_timing_check.py [--out data/keytiming/<name>] [--commands 2000] [--seed 1] [--at X,Y]
                                     [--screen [--period 0.2]]

In a real walk the capture thread, the walker and the key timing share one Python process, and a capture that runs flat
out (`vision.THREAD_SLEEP_DURATION_S` = 0) could delay the thread that sends the keys. The long input test (the soak,
`src/input/harness/soak.py`) measures the figure that would show it: the reaction residual, "first key-down - stimulus - R,
the send -> key-down latency" (realism.py:224-238). This tool runs short soaks, one per capture pause, with the capture
running flat out on a test window (`tools/capture_load_window.py`, started here as a process of its own) and a stand-in
for the walker reading every picture as the walker does, and compares that figure between the pauses.

It needs the board, a real Bluetooth link and the "Helix input test sink" window, as the soak does, and MapleStory must
be closed and stay closed until it ends (root CLAUDE.md, Safety rules). It asks "Is MapleStory closed? y/n" once, in
`run_check`, before any listener, link or key, and no arm asks again (just before it, it asks for one click on the console,
since the test window can take the keyboard as it starts: Tk activates a process's first window when it makes its wrapper,
review m1): each soak gets the text of that one answer
(`soak.run_soak(answered=...)`). Each arm starts a new sink, which must be in front before the soak connects: the console
beeps and prints `>>> Arm k of up to 6 ...`; click the sink if it is not in front by itself (mouse only, no keys).

Order and decision rule (the numbers are the constants below). Arms: B1 = pause 20 ms (H80, what every walk so far ran
with), N = pause 0, B2 = pause 20 ms; every arm is a soak of the same commands with the same seed, so the arms differ in
the capture pause only. Valid only if all three pass Delivery (with the listener alive and a residual to measure), N's
capture rate is at least FAST_FACTOR times B1's, and the baselines agree (p50 within BASELINE_P50_TOLERANCE_MS, p99
within BASELINE_P99_TOLERANCE_MS); otherwise the result is "inconclusive" and nothing is searched. An arm is "later" if its
p50 is above max(p50 of B1, B2) + LATER_P50_MS or its p99 is above max(p99 of B1, B2) + LATER_P99_MS. N not later: the
result is 0 ms. N later: run 5 ms; if 5 is not later run 2, and if 2 is not later run 1; if 5 is later run 10; the
smallest arm that was not later is the result, and if 10 is later too the result is 20 ms. At most MAX_ARMS arms. A search
arm that fails Delivery, loses the listener or has no residual makes the result "inconclusive" (its figures cannot say
"later" or "not later"). Every arm, the first three and the search arms, must also have had its load all through: an
arm at whose end the test window's process had ended, or during which the capture lost the test window's minimap at any
point (`minimap_lost` raised, `minimap_follow.py`) or broke (`capture_down` set, CAPRST241), measured some other load, and makes the result "inconclusive" too
(review I1). A search arm also lost its load if its capture rate fell under B1's (every search pause is shorter than B1's,
so a live load is at least as fast; the test window stopped redrawing): "inconclusive" as well. The search arms' rates are
written to `arm.json` too.

Files, under `--out` (a new or empty folder inside the repo's `data/`, never a file of a run before): one soak run folder
per arm, `<k>-pause<P>ms/`, with `arm.json` (the pause, pictures per second, walker reads, whether the test window was
still running at the arm's end and whether the minimap was lost during it, the Delivery verdict, the listener's state, and
the residual's n, p50 and p99), and `result.json` (the rules, every finished arm with `later`
(null for a baseline), and `result`: the pause in ms or "inconclusive", with `reason`). A soak that does not end normally
(a missed click is `EXIT_ABORT`) stops the check cleanly: exit 1, the finished arms kept, and `result.json` has
`"stopped": "arm <k>: <the soak's exit code>"` and no `result`; a Ctrl+C in an arm's analysis does the same, as
`"arm <k>: 130"` (the soak's own Ctrl+C code), and one between arms as `"between arms, after arm <k>: 130"` (`"before
arm 1: 130"` before the first arm). A Ctrl+C at the question writes nothing, so the same `--out` can
be used again. Exit 0 means a result was reached, "inconclusive"
included (but for `--screen`'s HUD arm without its load, below); 1 a check that stopped, as above; 2 a refusal (usage,
`--out`, the MapleStory answer); 3 the capture did not find the test window.

`--screen` (M4 part b, B1a spec 2.10) asks the same of the whole-monitor picture (`SharedInfo.screen`). Everything above
about the board, the question and the sink holds. Every arm runs with no pause (today's). Arms: picture off, then one
every `--period` seconds with `HudWatch` and the recorder at work, then off again; only if the middle arm is "later", a
fourth with the picture and neither of the two, to tell which part costs the time. The test window shows no game, so the
watch reads made game pictures in place of each captured one (`MadeHudWatch`, `made_pictures`), and the recorder saves
those into the arm's `pictures/` (about 2 GB in a default arm at 0.2 s; they show nothing of this PC). "Later" and the
two off arms' agreement are the rule above; each off arm must also run flat out (more than FLAT_OUT_PER_S pictures a
second). The result is "pass" (the middle arm is not later), "fail" (it is; the reason says which part, when the fourth
arm could tell) or "inconclusive". After a "fail" at 0.2 s, run it again with `--period 0.5` (spec 2.10). An arm with
the picture on carried its load only when it had at least LOAD_PART of the pictures its period gives (in the HUD arm:
read as anchored, and saved), the recording did not fail, and the capture made at least LOAD_PART of arm 1's minimap
pictures a second and still ran flat out. A HUD arm without its load ends the check at once, "inconclusive", exit 1. Run folders are
`<k>-screen-<off|hud|picture>/`, and `result.json` also has `"mode": "screen"` and `"period_s"`.

`keys.jsonl` of each arm is a keylog and stays under `data/` (gitignored); this tool never opens it, the analysis code
does (`analyze.load_run`).
"""
import argparse
import datetime
import json
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script, sys.path[0] is tools/; imports are rooted at `src.` and `tools.`
    sys.path.insert(0, str(REPO))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from returns.pipeline import is_successful  # noqa: E402
from returns.result import Failure, Result, Success  # noqa: E402

from src.farm.measure.record_game import HudRecording, saved_pictures  # noqa: E402
from src.input.harness import analyze, listener, soak  # noqa: E402
from src.route import runtime  # noqa: E402
from src.screen.glyphs import Font  # noqa: E402
from src.screen.layout import HudLayout  # noqa: E402
from src.screen.types import HudState, ScreenFrame  # noqa: E402
from src.screen.watch import HudWatch  # noqa: E402
from tools import capture_load_window as window_tool  # noqa: E402

DATA = REPO / "data"
WINDOW_SCRIPT = REPO / "tools" / "capture_load_window.py"
ARM_FILE = "arm.json"
RESULT_FILE = "result.json"
INCONCLUSIVE = "inconclusive"

FIRST_PICTURE_WAIT_S = 30.0
WALKER_WAIT_S = 0.05            # the stand-in's wait for a new picture, the walker's `wait_new` timeout
WINDOW_CLOSE_WAIT_S = 5.0
EXIT_NO_PICTURE = 3

BASELINE_PAUSE_MS = 20          # H80: the pause every walk so far ran with
NO_PAUSE_MS = 0
SEARCH_PAUSES_MS = (1, 2, 5, 10)
MAX_ARMS = 6                    # B1, N, B2, and at most three search arms
FAST_FACTOR = 2.0               # N's capture rate over B1's, at least (B is about 45 pictures a second, H80)
BASELINE_P50_TOLERANCE_MS = 2.0
BASELINE_P99_TOLERANCE_MS = 10.0
LATER_P50_MS = 2.0
LATER_P99_MS = 10.0
RULES = {"BASELINE_PAUSE_MS": BASELINE_PAUSE_MS, "NO_PAUSE_MS": NO_PAUSE_MS, "SEARCH_PAUSES_MS": list(SEARCH_PAUSES_MS),
         "MAX_ARMS": MAX_ARMS, "FAST_FACTOR": FAST_FACTOR, "BASELINE_P50_TOLERANCE_MS": BASELINE_P50_TOLERANCE_MS,
         "BASELINE_P99_TOLERANCE_MS": BASELINE_P99_TOLERANCE_MS, "LATER_P50_MS": LATER_P50_MS,
         "LATER_P99_MS": LATER_P99_MS}

PERIOD_S = 0.2                  # --screen: seconds between two whole-monitor pictures (spec 2.10; 0.5 after a "fail")
SCREEN_OFF, SCREEN_HUD, SCREEN_PICTURE = "off", "hud", "picture"    # --screen's arms
PASS, FAIL = "pass", "fail"
MAX_SCREEN_ARMS = 4
LOAD_PART = 0.5                 # an arm with the picture on had its load with at least this part of what it should
FLAT_OUT_PER_S = 1000 / BASELINE_PAUSE_MS    # more minimap pictures a second than the 20 ms pause can give
SCREEN_RULES = {**{name: RULES[name] for name in ("BASELINE_P50_TOLERANCE_MS", "BASELINE_P99_TOLERANCE_MS",
                                                  "LATER_P50_MS", "LATER_P99_MS")},
                "MAX_ARMS": MAX_SCREEN_ARMS, "LOAD_PART": LOAD_PART, "FLAT_OUT_PER_S": FLAT_OUT_PER_S}

# The HUD of the two made pictures: HP and MP as printed, EXP's points and percent (one level size in both)
MADE_HUDS = (((2294, 2294), (1074, 2268), ("87,259", "62.48")), ((1501, 2268), (846, 2268), ("98,602", "70.60")))
MADE_LEVEL = "25"
MADE_MINIMAP = (190, 120)       # the minimap box's size, px; HudWatch reads only where its top left is

CLICK_CONSOLE_TEXT = ("Before you answer: click this console window once with the mouse (the test window may have taken "
                      "the keyboard when it started), then type the answer here.")
NO_PICTURE_TEXT = ("the capture did not find the test window's minimap: put the window on the second screen "
                   "(python tools/capture_load_window.py --at X,Y) and start again")

_clock = time.monotonic  # a seam: the tests give each arm a fake length


# ---- the capture and the walker stand-in ---------------------------------------------------------------------------

class CountingFrame(runtime.SharedFrame):
    """The shared frame the capture writes into, counting the pictures published (each one is a new array) and noting
    whether the capture lost the minimap, or broke (`capture_down`, CAPRST241), since the last `reset` (`was_lost`). The capture raises `minimap_lost` once per
    failed stretch (`minimap_follow.LostTracker.search_failed`) and clears it with the next picture, both under the lock.
    `screens` counts the whole-monitor pictures published (--screen)."""

    def __init__(self) -> None:
        self.pictures = 0
        self.screens = 0
        self._screen = None
        self._frame = None
        self._lost = False
        self.was_lost = False
        self._down = None
        super().__init__()  # sets minimap_frame, capture_down and screen to None, through the properties below

    @property
    def minimap_lost(self) -> bool:
        return self._lost

    @minimap_lost.setter
    def minimap_lost(self, value: bool) -> None:
        self._lost = value
        if value:
            self.was_lost = True

    @property
    def capture_down(self) -> str | None:
        return self._down

    @capture_down.setter
    def capture_down(self, value: str | None) -> None:
        self._down = value
        if value is not None:
            self.was_lost = True  # the capture broke: no picture came for a while, as while the minimap is lost

    @property
    def minimap_frame(self):
        return self._frame

    @minimap_frame.setter
    def minimap_frame(self, value) -> None:
        self._frame = value
        if value is not None:
            self.pictures += 1

    @property
    def screen(self) -> ScreenFrame | None:
        return self._screen

    @screen.setter
    def screen(self, value: ScreenFrame | None) -> None:
        self._screen = value
        if value is not None:
            self.screens += 1

    def reset(self) -> None:
        """Restart the counts and the lost note; the last picture stays. A minimap still lost, or a capture still down, now counts as lost: the arm
        that starts has no load from its start."""
        with self.minimap_frame_lock:
            self.pictures = 0
            self.screens = 0
            self.was_lost = self._lost or self._down is not None


class WalkerStandIn:
    """The walker's per-picture load, with no walker: wait for a new picture, then `read` it (the lock, the copy and the
    template match of `MinimapPositionSource`). `reads` counts the `read` calls."""

    def __init__(self, positions) -> None:
        self._positions = positions
        self.reads = 0
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, name="walker-stand-in", daemon=True)

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():  # never started when the capture could not start
            self._thread.join(WALKER_WAIT_S * 20)

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._positions.wait_new(WALKER_WAIT_S)
            self._positions.read()
            self.reads += 1


def _set_capture_pause(pause_ms: float) -> float:
    """Set the capture loop's pause between pictures (read by the loop on every pass); returns the previous one, in ms."""
    from src.vision import vision  # Windows and bettercam; not at module level

    previous = vision.THREAD_SLEEP_DURATION_S * 1000
    vision.THREAD_SLEEP_DURATION_S = pause_ms / 1000
    return previous


def _start_window(at: str | None) -> subprocess.Popen:
    """The test window, as a process of its own (`--at X,Y` given through)."""
    return subprocess.Popen([sys.executable, str(WINDOW_SCRIPT), *(["--at", at] if at else [])], cwd=REPO)


def _close_window(window) -> None:
    window.terminate()
    try:
        window.wait(timeout=WINDOW_CLOSE_WAIT_S)
    except subprocess.TimeoutExpired:
        window.kill()


# ---- the HUD arm's load (--screen) ---------------------------------------------------------------------------------

def _write_text(game: np.ndarray, x: int, top: int, text: str, font: Font) -> None:
    """Paints `text` in white with the font's own shapes, a column between two characters; a space is 4 columns."""
    shapes = {glyph.char: glyph.rows for glyph in font}
    for char in text:
        if char == " ":
            x += 4
            continue
        rows = shapes[char]
        game[top:top + rows.shape[0], x:x + rows.shape[1]][rows] = 255
        x += rows.shape[1] + 1


def _text_width(text: str, font: Font) -> int:
    shapes = {glyph.char: glyph.rows for glyph in font}
    return sum(4 if char == " " else shapes[char].shape[1] + 1 for char in text) - 1


def made_pictures(layout: HudLayout) -> list[ScreenFrame]:
    """Two pictures of a monitor that is just the game under its title rows, as `HudWatch` reads it: the landmark, the
    bars and numbers of MADE_HUDS and the level over a textured background (so that the recorder's record of one is about
    as big as of a real picture, some 240 kB). Their stamp is 0: the watch gives each the captured picture's."""
    width, height = layout.size
    rng = np.random.default_rng(1)
    coarse = rng.integers(20, 150, (height // 8, width // 8, 3), np.uint8)
    smooth = cv2.resize(coarse, (width, height), interpolation=cv2.INTER_CUBIC).astype(np.int16)
    background = np.clip(smooth + rng.integers(-5, 6, smooth.shape), 0, 160).astype(np.uint8)  # nothing near white
    x1, y1, x2, y2 = layout.landmark_box
    background[y1:y2, x1:x2] = layout.landmark
    left, top = layout.minimap_dx, layout.title_h + layout.minimap_dy[0]
    minimap_box = (left, top, left + MADE_MINIMAP[0], top + MADE_MINIMAP[1])
    frames = []
    for hp, mp, (points, percent) in MADE_HUDS:
        game = background.copy()
        for spec, colour, share in ((layout.hp, (90, 60, 230), hp[0] / hp[1]), (layout.mp, (230, 150, 60), mp[0] / mp[1]),
                                    (layout.exp, (60, 200, 200), float(percent) / 100)):
            x0, end = spec.bar_x
            zero, full = spec.scale
            rows = slice(spec.bar_rows[0], spec.bar_rows[1] + 1)
            game[rows, x0:end] = (100, 100, 100)  # empty
            game[rows, x0:max(x0, min(end, zero + round(share * (full - zero))))] = colour
        for spec, printed in ((layout.hp, hp), (layout.mp, mp)):
            _write_text(game, spec.number_box[0] + 40, spec.number_box[1], f"{printed[0]}/{printed[1]}",
                        layout.fonts["hpmp"])
        exp_text = f"{points} [{percent}%]"
        centre = sum(layout.exp.scale) // 2  # the game centres this text, and HudWatch checks it
        _write_text(game, centre - _text_width(exp_text, layout.fonts["exp"]) // 2, layout.exp.number_box[1], exp_text,
                    layout.fonts["exp"])
        _write_text(game, layout.level_box[0], layout.level_box[1], MADE_LEVEL, layout.fonts["level"])
        monitor = np.zeros((layout.title_h + height, width, 3), np.uint8)
        monitor[layout.title_h:] = game
        frames.append(ScreenFrame(monitor, 0, minimap_box))
    return frames


class MadeHudWatch(HudWatch):
    """The HUD arm's watch: for every whole-monitor picture the capture hands over, it reads a made game picture in its
    place. The test window shows no game, and a watch that finds none reads no number and gives the recorder nothing to
    save, so the arm would not carry the load it is there to measure. Two pictures take turns, so every number is read
    anew each time: the heaviest case (about 50 ms a picture on the dev PC, over 40 of them for the search for windows;
    the numbers alone take 8, against 2 for recorded pictures, whose numbers mostly stand still), so a "pass" also
    holds for the game."""

    def __init__(self, shared: object, layout: HudLayout, *, on_state: Callable[[HudState], None],
                 beat: Callable[[], None], on_error: Callable[[str], None]) -> None:
        super().__init__(shared, layout, on_state=on_state, beat=beat, on_error=on_error)
        self._made, self._turns = made_pictures(layout), 0

    def step(self, frame: ScreenFrame) -> HudState:
        made = self._made[self._turns % len(self._made)]
        self._turns += 1
        return super().step(replace(made, t_ns=frame.t_ns))


# ---- the analysis of one arm ---------------------------------------------------------------------------------------

@dataclass(frozen=True)
class ArmFigures:
    delivery: str          # analyze's Delivery verdict, "PASS" or "FAIL"
    listener_alive: bool   # analyze's Listener liveness check passed (a dead listener leaves commands unmeasured)
    p50_ms: float | None   # the reaction residual, None when there was nothing to measure
    p99_ms: float | None
    n: int

    @property
    def usable(self) -> bool:
        """The arm's residual may be compared: Delivery passed, the listener stayed alive, and there is a residual."""
        return self.delivery == "PASS" and self.listener_alive and self.p50_ms is not None and self.p99_ms is not None


def residuals(dm: analyze.DeliveryMatch) -> list[float]:
    """First key-down - stimulus - R per measured command whose wait was not clamped, in ms: a copy of the loop in
    `realism.reaction_residual` (realism.py:224-238), which gives the figure as text. A test pins that the p50 of both agree."""
    vals = []
    for m in dm.commands:
        r = m.row
        if m.alignment is None or r["reaction_ms"] is None:
            continue
        if not r["waited_ms"] > 0:
            continue
        if m.first_down_ns is not None:
            vals.append((m.first_down_ns - r["stimulus_ns"]) / analyze.NS_PER_MS - r["reaction_ms"])
    return vals


def measure_arm(run_dir: Path) -> ArmFigures:
    """Delivery, the listener's state and the reaction residual's p50 and p99 of a finished arm's run folder; the
    analysis code reads the folder (this tool never opens `keys.jsonl`)."""
    run = analyze.load_run(run_dir)
    dm = analyze.match_delivery(run)
    vals = residuals(dm)
    return ArmFigures(analyze.check_delivery(run, dm).verdict, not analyze.check_liveness(dm).failed,
                      analyze.percentile(vals, 50) if vals else None, analyze.percentile(vals, 99) if vals else None,
                      len(vals))


@dataclass
class Arm:
    k: int
    pause_ms: int
    seconds: float
    pictures: int
    walker_reads: int
    figures: ArmFigures
    window_alive: bool = True   # the test window's process was still running when the arm's soak ended
    minimap_lost: bool = False  # the capture lost the test window's minimap at some point during the arm
    later: bool | None = None   # judged against the baselines; None for a baseline
    what: str = ""              # what differs in this arm, in words; "" = the pause
    screen: str = ""            # --screen's arm: SCREEN_OFF, SCREEN_HUD or SCREEN_PICTURE; "" in the pause mode
    screen_pictures: int = 0    # whole-monitor pictures published during the arm
    hud_anchored: int = 0       # SCREEN_HUD: pictures in which the watch read the HUD,
    saved: int | None = None    # pictures the recorder saved (None: unknown),
    hud_failed: str | None = None    # and the line that said a part of the recording had failed

    @property
    def label(self) -> str:
        return self.what or f"pause {self.pause_ms} ms"

    @property
    def pictures_per_s(self) -> float:
        return self.pictures / self.seconds if self.seconds > 0 else 0.0


def arm_record(arm: Arm) -> dict:
    f = arm.figures
    screen: dict[str, Any] = {}
    if arm.screen:
        screen = {"screen": arm.screen, "screen_pictures": arm.screen_pictures}
    if arm.screen == SCREEN_HUD:
        screen |= {"hud_anchored": arm.hud_anchored, "pictures_saved": arm.saved, "hud_failed": arm.hud_failed}
    return {**screen, "k": arm.k, "pause_ms": arm.pause_ms, "seconds": round(arm.seconds, 3), "pictures": arm.pictures,
            "pictures_per_s": round(arm.pictures_per_s, 3), "walker_reads": arm.walker_reads,
            "window_alive": arm.window_alive, "minimap_lost": arm.minimap_lost, "delivery": f.delivery,
            "listener_alive": f.listener_alive, "residual_n": f.n, "residual_p50_ms": f.p50_ms,
            "residual_p99_ms": f.p99_ms}


# ---- the decision rule ---------------------------------------------------------------------------------------------

def keys_later(p50: float, p99: float, base_p50: float, base_p99: float) -> bool:
    """An arm's keys are later than the baselines' (`base_*` is the larger of B1's and B2's)."""
    return p50 > base_p50 + LATER_P50_MS or p99 > base_p99 + LATER_P99_MS


def _unusable_text(arm: Arm) -> str:
    f = arm.figures
    if f.delivery != "PASS":
        return f"did not pass Delivery ({f.delivery})"
    if not f.listener_alive:
        return "lost the listener (commands unmeasured)"
    return "has no reaction residual to measure"


def why_unusable(arm: Arm) -> str | None:
    """Why the arm's residual may not be compared, or None: its figures are not usable, or its load was not there all
    through the arm (review I1)."""
    if not arm.figures.usable:
        return _unusable_text(arm)
    if not arm.window_alive:
        return "lost its load: the test window's process had ended by the arm's end"
    if arm.minimap_lost:
        return "lost its load: the capture lost the test window's minimap during the arm"
    return None


def _residual(arm: Arm) -> tuple[float, float]:
    """The p50 and p99 of an arm that `why_unusable` passed (it checks that both are there)."""
    p50, p99 = arm.figures.p50_ms, arm.figures.p99_ms
    if p50 is None or p99 is None:
        raise ValueError(f"arm {arm.k} has no residual: check why_unusable first")
    return p50, p99


def invalid_reason(b1: Arm, n: Arm, b2: Arm) -> str | None:
    """Why the three first arms cannot be compared (the result is then "inconclusive"), or None."""
    why = _first_unusable(b1, n, b2)
    if why is not None:
        return why
    if n.pictures_per_s < FAST_FACTOR * b1.pictures_per_s:
        return (f"with no pause the capture made {n.pictures_per_s:.1f} pictures a second, under {FAST_FACTOR:g} times "
                f"the {b1.pictures_per_s:.1f} of the first {BASELINE_PAUSE_MS} ms arm: the test window did not change "
                "every frame (is it covered, or off the captured screen?)")
    return _disagreement(b1, b2, f"{BASELINE_PAUSE_MS} ms")


def _first_unusable(*arms: Arm) -> str | None:
    for arm in arms:
        why = why_unusable(arm)
        if why is not None:
            return f"arm {arm.k} ({arm.label}) {why}"
    return None


def _disagreement(b1: Arm, b2: Arm, baselines: str) -> str | None:
    """Why two usable baseline arms are too far apart to judge another arm against, or None."""
    (p50_1, p99_1), (p50_2, p99_2) = _residual(b1), _residual(b2)
    if abs(p50_1 - p50_2) > BASELINE_P50_TOLERANCE_MS:
        return (f"the two {baselines} baselines disagree: p50 {p50_1:.3f} and {p50_2:.3f} ms, more than "
                f"{BASELINE_P50_TOLERANCE_MS:g} ms apart")
    if abs(p99_1 - p99_2) > BASELINE_P99_TOLERANCE_MS:
        return (f"the two {baselines} baselines disagree: p99 {p99_1:.3f} and {p99_2:.3f} ms, more than "
                f"{BASELINE_P99_TOLERANCE_MS:g} ms apart")
    return None


def _later_than(b1: Arm, b2: Arm) -> Callable[[Arm], bool]:
    """The judge of one arm against the larger p50 and p99 of the two baselines; it also notes the arm's `later`."""
    (p50_1, p99_1), (p50_2, p99_2) = _residual(b1), _residual(b2)
    base_p50, base_p99 = max(p50_1, p50_2), max(p99_1, p99_2)

    def is_later(arm: Arm) -> bool:
        arm.later = keys_later(*_residual(arm), base_p50, base_p99)
        return arm.later

    return is_later


class _Inconclusive(Exception):
    pass


def judge(play) -> tuple[int | str, str]:
    """Run the arms through `play(pause_ms) -> Arm` and decide: (the pause in ms or "inconclusive", why)."""
    b1, n, b2 = play(BASELINE_PAUSE_MS), play(NO_PAUSE_MS), play(BASELINE_PAUSE_MS)
    why = invalid_reason(b1, n, b2)
    if why is not None:
        return INCONCLUSIVE, why
    is_later = _later_than(b1, b2)

    def search_later(pause_ms: int) -> bool:
        arm = play(pause_ms)
        why = why_unusable(arm)
        if why is None and arm.pictures_per_s < b1.pictures_per_s:  # every search pause is shorter than B1's: a live load is at least as fast
            why = (f"lost its load: the capture made {arm.pictures_per_s:.1f} pictures a second, under the "
                   f"{b1.pictures_per_s:.1f} of the first {BASELINE_PAUSE_MS} ms arm: the test window stopped redrawing")
        if why is not None:
            raise _Inconclusive(f"search arm {arm.k} (pause {pause_ms} ms) {why}")
        return is_later(arm)

    if not is_later(n):
        return NO_PAUSE_MS, f"with no pause the keys are not later than with {BASELINE_PAUSE_MS} ms"
    try:
        if search_later(5):
            if search_later(10):
                return BASELINE_PAUSE_MS, f"5 ms and 10 ms are both later: {BASELINE_PAUSE_MS} ms stays"
            return 10, "5 ms is later and 10 ms is not"
        if search_later(2):
            return 5, "5 ms is not later and 2 ms is"
        if search_later(1):
            return 2, "2 ms is not later and 1 ms is"
        return 1, "1 ms is not later"
    except _Inconclusive as error:
        return INCONCLUSIVE, str(error)


# ---- the decision rule of --screen ---------------------------------------------------------------------------------

class _NoLoad(Exception):
    """The HUD arm ran without its load: the check ends, "inconclusive", exit 1."""


def load_missing(arm: Arm, b1: Arm, period: float) -> str | None:
    """Why an arm with the picture on ran without the load it is there to measure ("lost its load: ..."), or None."""
    least = LOAD_PART * arm.seconds / period
    gives = f"half of what one every {period:g} s gives in {arm.seconds:.0f} s"
    if arm.screen == SCREEN_HUD:
        if arm.hud_failed is not None:
            return f"lost its load: {arm.hud_failed}"
        if arm.hud_anchored < least or arm.saved is None or arm.saved < least:
            return (f"lost its load: the HUD watch read the HUD in {arm.hud_anchored} pictures and the recorder saved {arm.saved} "
                    f"pictures; each must be at least {least:.0f}, {gives}")
    elif arm.screen_pictures < least:
        return (f"lost its load: only {arm.screen_pictures} whole-monitor pictures were published, under {least:.0f}, "
                f"{gives}")
    if arm.pictures_per_s <= FLAT_OUT_PER_S:
        return (f"lost its load: the capture made {arm.pictures_per_s:.1f} pictures a second, and the {BASELINE_PAUSE_MS} ms "
                f"pause alone allows {FLAT_OUT_PER_S:g}: the test window stopped redrawing, or something held the capture up")
    if arm.pictures_per_s < LOAD_PART * b1.pictures_per_s:
        return (f"lost its load: the capture made {arm.pictures_per_s:.1f} pictures a second, under half the {b1.pictures_per_s:.1f} "
                "of arm 1: the test window stopped redrawing, or something held the capture up")
    return None


def screen_invalid_reason(b1: Arm, hud: Arm, b2: Arm) -> str | None:
    """Why --screen's three first arms cannot be compared, or None."""
    why = _first_unusable(b1, hud, b2)
    if why is not None:
        return why
    for arm in (b1, b2):
        if arm.pictures_per_s <= FLAT_OUT_PER_S:
            return (f"arm {arm.k} did not run flat out: {arm.pictures_per_s:.1f} pictures a second, and the "
                    f"{BASELINE_PAUSE_MS} ms pause alone allows {FLAT_OUT_PER_S:g}: the test window did not change every "
                    "frame (is it covered, or off the captured screen?)")
    return _disagreement(b1, b2, "picture-off")


def judge_screen(play, period: float) -> tuple[str, str]:
    """Run --screen's arms through `play(pause_ms, screen) -> Arm` and decide: (PASS, FAIL or "inconclusive", why).
    Raises `_NoLoad` as soon as the HUD arm turns out to have had no load."""
    b1, hud = play(NO_PAUSE_MS, SCREEN_OFF), play(NO_PAUSE_MS, SCREEN_HUD)
    why = load_missing(hud, b1, period)
    if why is not None:
        raise _NoLoad(f"arm {hud.k} ({hud.label}) {why}")
    b2 = play(NO_PAUSE_MS, SCREEN_OFF)
    why = screen_invalid_reason(b1, hud, b2)
    if why is not None:
        return INCONCLUSIVE, why
    is_later = _later_than(b1, b2)
    every = f"with a whole-monitor picture every {period:g} s"
    if not is_later(hud):
        return PASS, f"{every} and HudWatch and the recorder at work, the keys are not later than with it off"
    picture = play(NO_PAUSE_MS, SCREEN_PICTURE)
    later = f"{every} the keys are later"
    why = why_unusable(picture) or load_missing(picture, b1, period)
    if why is not None:
        return FAIL, f"{later}; which of the two costs the time is not known: arm {picture.k} {why}"
    if is_later(picture):
        return FAIL, f"{later}, already without HudWatch and the recorder"
    return FAIL, f"{later} only with HudWatch and the recorder; the picture alone is not later"


# ---- the run -------------------------------------------------------------------------------------------------------

class _Stopped(Exception):
    """The check stops with the arms so far kept. `where` is "arm k" (its soak ended abnormally, or Ctrl+C came in its
    analysis) or "between arms, after arm n" / "before arm 1" (Ctrl+C outside any soak)."""

    def __init__(self, where: str, code: int, what: str | None = None) -> None:
        super().__init__(f"{where}: {code}")
        self.where, self.code = where, code
        self.what = what if what is not None else f"the soak ended with exit code {code}"

    def report(self) -> str:
        return f"{self.where} stopped" if self.where.startswith("arm ") else f"stopped {self.where}"


def _arm_config(args: argparse.Namespace, k: int, name: str, out: Path) -> soak.SoakConfig:
    """The soak of arm `k`: the same commands and seed in every arm, `--short` (a few thousand commands give fewer than
    the judge's samples per type, and nothing here is judged by it)."""
    argv = ["--commands", str(args.commands), "--seed", str(args.seed), "--out", str(out / f"{k}-{name}"),
            "--short"]
    return soak.config_from_args(soak.parse_args(argv))


def _arm_line(arm: Arm) -> str:
    f = arm.figures
    p50 = "n/a" if f.p50_ms is None else f"{f.p50_ms:.3f}"
    p99 = "n/a" if f.p99_ms is None else f"{f.p99_ms:.3f}"
    later = "baseline" if arm.later is None else ("yes" if arm.later else "no")
    listener_note = "" if f.listener_alive else ", listener lost"
    load_note = ("" if arm.window_alive else ", test window ended") + (", minimap lost" if arm.minimap_lost else "")
    screen_note = f", {arm.screen_pictures} whole-monitor pictures" if arm.screen else ""
    if arm.screen == SCREEN_HUD:
        screen_note += f", HUD read in {arm.hud_anchored}, saved {arm.saved}"
    return (f"arm {arm.k}: {arm.label}, {arm.pictures_per_s:.1f} pictures/s{screen_note}{load_note}, residual p50 {p50} "
            f"ms p99 {p99} ms (n {f.n}), Delivery {f.delivery}{listener_note}, later {later}")


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def run_check(args: argparse.Namespace, out: Path, holder: CountingFrame, stand_in: WalkerStandIn,
              window: subprocess.Popen) -> int:
    """Steps 3 to 6: the one MapleStory question, then the arms and the decision, then `result.json` and the lines.
    The capture is running and has a picture; no listener, link or key has been touched yet. `window` is the test
    window's process, which this tool started: only its own state is read (`poll`), no other process is looked at."""
    print(CLICK_CONSOLE_TEXT, flush=True)
    ok, text = soak.maple_check()  # through the module, so a patch of soak._read_answer reaches it; asked once, here
    if not ok:
        print(text, file=sys.stderr, flush=True)
        return soak.EXIT_REFUSED
    arms: list[Arm] = []
    pause_before: list[float] = []
    soak_running: list[int] = []  # [k] from the arm's soak start until its analysis is kept: a Ctrl+C there is "arm k"

    def play(pause_ms: int, screen: str = "") -> Arm:
        k = len(arms) + 1
        what = _screen_text(screen, args.period) if screen else f"pause {pause_ms} ms"
        cfg = _arm_config(args, k, f"screen-{screen}" if screen else f"pause{pause_ms}ms", out)
        print(f"\a>>> Arm {k} of up to {MAX_SCREEN_ARMS if screen else MAX_ARMS} ({what}) is starting. If the window titled "
              f"'{listener.SINK_TITLE}' does not come to the front by itself, click it now (mouse only, no keys). "
              f"The soak waits up to {soak.START_WAIT_S:g} s for it.", flush=True)
        was = _set_capture_pause(pause_ms)
        if not pause_before:
            pause_before.append(was)
        holder.screen_period_s = args.period if screen in (SCREEN_HUD, SCREEN_PICTURE) else None
        holder.reset()
        reads = stand_in.reads
        started = _clock()
        soak_running[:] = [k]
        recording = None
        if screen == SCREEN_HUD:  # after the question: run_check asked before the first arm
            recording = HudRecording(holder, cfg.out, watch=MadeHudWatch)
            begun = recording.start()
            if not is_successful(begun):
                raise _Stopped(f"arm {k}", soak.EXIT_ABORT, begun.failure())
        try:
            code = soak.run_soak(cfg, soak._new_link(), soak._start_sink, answered=text)
        finally:
            if recording is not None:
                recording.stop()  # before the next arm, which must not have this load
        seconds = _clock() - started
        pictures, lost, screens = holder.pictures, holder.was_lost, holder.screens
        window_alive = window.poll() is None  # None: still running; it cannot come back, so dead now is dead at the end
        if code != soak.EXIT_OK:
            raise _Stopped(f"arm {k}", code)
        arm = Arm(k, pause_ms, seconds, pictures, stand_in.reads - reads, measure_arm(cfg.out), window_alive, lost,
                  what=what, screen=screen, screen_pictures=screens)
        if recording is not None:
            arm = replace(arm, hud_anchored=recording.anchor_ok, saved=saved_pictures(cfg.out),
                          hud_failed=recording.failed)
        _write_json(cfg.out / ARM_FILE, arm_record(arm))
        arms.append(arm)
        soak_running.clear()
        return arm

    result: int | str | None = None
    reason = ""
    stopped: _Stopped | None = None
    code = soak.EXIT_OK
    try:
        result, reason = judge_screen(play, args.period) if args.screen else judge(play)
    except _NoLoad as error:
        result, reason, code = INCONCLUSIVE, str(error), soak.EXIT_ABORT
    except _Stopped as error:
        stopped = error
    except KeyboardInterrupt:  # outside a soak, which catches its own: in an arm's analysis, or between arms (review m5)
        if soak_running:
            stopped = _Stopped(f"arm {soak_running[0]}", soak.EXIT_INTERRUPTED, "Ctrl+C")
        else:
            stopped = _Stopped(f"between arms, after arm {len(arms)}" if arms else "before arm 1",
                               soak.EXIT_INTERRUPTED, "Ctrl+C")
    finally:
        if pause_before:
            _set_capture_pause(pause_before[0])
    summary = {"commands": args.commands, "seed": args.seed, "rules": SCREEN_RULES if args.screen else RULES,
               "arms": [{**arm_record(arm), "later": arm.later} for arm in arms]}
    if args.screen:
        summary |= {"mode": "screen", "period_s": args.period}
    if stopped is not None:
        summary["stopped"] = str(stopped)
    else:
        summary.update(result=result, reason=reason)
    _write_json(out / RESULT_FILE, summary)
    for arm in arms:
        print(_arm_line(arm), flush=True)
    if stopped is not None:
        print(f"{stopped.report()}: {stopped.what}; the arms so far are kept in {out}", flush=True)
        return soak.EXIT_ABORT
    unit = "" if args.screen or result == INCONCLUSIVE else " ms"
    print(f"result: {result}{unit}: {reason}", flush=True)
    return code


def _screen_text(screen: str, period: float) -> str:
    if screen == SCREEN_OFF:
        return "whole-monitor picture off"
    with_or_not = "with" if screen == SCREEN_HUD else "without"
    return f"a whole-monitor picture every {period:g} s, {with_or_not} HudWatch and the recorder"


def _period(text: str) -> float:
    value = float(text)
    if not 0 < value < float("inf"):  # False for nan too
        raise argparse.ArgumentTypeError(f"{text!r} is not a number of seconds above 0")
    return value


def _at_text(text: str) -> str:
    window_tool.parse_at(text)  # raises argparse.ArgumentTypeError on a bad value
    return text.strip()


def _resolve_out(out: Path) -> Result[Path, str]:
    """`out` resolved, if it is a folder inside the repo's `data/` (as `record_minimap._resolve_out`)."""
    resolved = out.resolve()
    data = DATA.resolve()
    if resolved == data or not resolved.is_relative_to(data):
        return Failure(f"--out must be a folder inside {data}, got {resolved}")
    return Success(resolved)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="python tools/key_timing_check.py", description=(
        "Soaks with the capture running flat out on a test window, to see whether the keys get later without a pause "
        "between pictures (with --screen: with the whole-monitor picture). Needs the board and the sink; MapleStory "
        "must be closed."))
    parser.add_argument("--out", type=Path, default=None, help="result folder, new or empty, inside the repo's data/ "
                        "(default data/keytiming/<YYYYmmdd-HHMMSS>)")
    parser.add_argument("--commands", type=int, default=2000, help="commands per arm (default 2000, about 27 minutes)")
    parser.add_argument("--seed", type=int, default=1, help="the seed of every arm (default 1)")
    parser.add_argument("--at", type=_at_text, default=None, metavar="X,Y",
                        help="where the test window goes (default: the right edge of the primary screen, y 0). It must "
                        "lie on the second screen: when that one stands lower, give its top left corner")
    parser.add_argument("--screen", action="store_true",
                        help="judge the whole-monitor picture, with HudWatch and the recorder, in place of the pause")
    parser.add_argument("--period", type=_period, default=None, metavar="S",
                        help=f"with --screen: seconds between two whole-monitor pictures (default {PERIOD_S:g})")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.period is not None and not args.screen:
        parser.error("--period goes with --screen")
    args.period = args.period or PERIOD_S
    out = args.out if args.out is not None else DATA / "keytiming" / datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    resolved = _resolve_out(out)
    if not is_successful(resolved):
        print(f"error: {resolved.failure()}", file=sys.stderr, flush=True)
        return soak.EXIT_REFUSED
    out = resolved.unwrap()
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        print(f"error: {out} already exists and is not empty; choose a new --out", file=sys.stderr, flush=True)
        return soak.EXIT_REFUSED
    refusal = soak.validate(_arm_config(args, 1, "first", out))  # the commands and seed; every arm's are these
    if refusal is not None:
        print(refusal, file=sys.stderr, flush=True)
        return soak.EXIT_REFUSED
    holder = CountingFrame()
    positions = runtime.make_positions(holder)  # a bare source, or a Failure (as src/route/session.py checks it)
    if isinstance(positions, Failure):
        print(f"error: {positions.failure()}", file=sys.stderr, flush=True)
        return soak.EXIT_ABORT
    print(f"key-timing check: {args.commands} commands per arm, seed {args.seed}, "
          f"up to {MAX_SCREEN_ARMS if args.screen else MAX_ARMS} arms -> {out}\n"
          "starting the test window; it must be on the second screen, uncovered", flush=True)
    stand_in = WalkerStandIn(positions)
    window = _start_window(args.at)
    try:
        runtime.start_capture(holder)
        stand_in.start()
        if not is_successful(runtime.wait_first_frame(holder, FIRST_PICTURE_WAIT_S)):
            print(NO_PICTURE_TEXT, file=sys.stderr, flush=True)
            return EXIT_NO_PICTURE
        return run_check(args, out, holder, stand_in, window)
    finally:
        stand_in.stop()
        _close_window(window)


if __name__ == "__main__":
    sys.exit(main())
