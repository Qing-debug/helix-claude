"""The supervised rune run CLI (plan task C20, contract R11): walk the rotation in the game, take every rune that shows.
`RuneRunExtras` is also the rune part of a farm run (`farm_rune_extras`, DES-B5b 2.5): there the farm's engine asks `view`
and calls `visit` and `walk_to_stop`, and `between_legs` is never used.

    python -m src.rune_solver.run --map maps/fossil_foundry_2.csv --supervised [--class kanna] [--laps N] [--minutes M]
                                  [--seed S] [--out data/runes/runs/<UTC stamp>] [--record] [--param NAME=VALUE ...]

Start it from an administrator terminal, with Hong present (it sends keys into the running game).

Exit codes (R11; walk.py's list with the rune run's additions): 0 done · 1 run ended link_down (also a trip's link loss)
· 2 usage (no --supervised, a --laps below 1, a bad --minutes or --seed, a bad --param), an --out that already holds a
run or an attempt log, a trips folder that already exists, or a leg log or attempt log that cannot be opened · 3 no first
frame or no character found · 4 connect failed · 5 map, route graph, character icon, rune icon or either model's
weights failed to load, or a model could not run, or the class has no way for a leg of the map (`stop.json` reason
`no_way`) · 6 run() returned a Failure · 7 run() raised an exception · 9 the stop control failed to start ·
10 the character was lost: a leg timed out with no move, it stood more than 6 px from every platform, or a trip that ended
lost was the last thing a --laps run did · 11 Helix is not running as administrator, so F12 could not stop the walk with
MapleStory in front (H82; the CLI does not relaunch itself, RT-FIX-1b) · 12 the minimap picture was bad for 10 s in a row
(H152; on a rotation leg or in a trip) · 13 the character did not reach a stop in 3 tries in a row (H153; rotation legs
only) · 14 a trip ended with no route to the rune (H157; this CLI only). 8 is the live link check's own code, never
`main`'s.

`main` is `walk.main`'s shape (`src/route/walk.py`): it checks its arguments (exit 2 before anything starts), then that the
process is elevated (11, whatever `HELIX_NO_ELEVATE` says), then runs `session.RunSession` over the seams below, with a
`RuneRunExtras` as the session's `extras` (R11). The seams are module-level functions read when `main` runs, so a test's
`setattr(run, ...)` reaches the run.

The run's order, at the session's points (`RunSession._run`, R11): `prepare` loads the rune icon, the watch's own
character locator, both models and the shipped spinning solver, and runs each model twice on a black picture (`_warm_up`:
the first run of a model is slower than the later ones), before capture (exit 5 on a failure); `start_capture`
takes the run's one camera (`_make_camera`, monitor 2) and starts the minimap thread on it (`_start_capture`), which
makes it; the session waits for the first frame, finds the character and connects the link; `open` opens
`rune_attempts.jsonl` in the run folder, right after the leg log (exit 2); `attach`, right after the walker is built,
makes the trip's frame source on that same camera (`_make_frames`), the rune watch (`_make_watch`, on the session's
clock, with that locator as its `dot`, so a rune her dot covers is not gone), the trip's stop event, the run's one
`RuneTrip` (the session's map, planner generator, walker config with its 20 s leg limit, frame waiter, ropes and
console line; the attempt log through `PrintingRuneSink`; the saved bursts under the trips folder), a `TripLog` over
it and the `RuneRotation`, and sets the rotation into the slot the walker calls between legs; the stop control starts;
`before_countdown` prints the spinning-arrows line and the models' times and starts the watch; the walk; `after_walk` notes the run's end;
`end_reason` gives a trip's end to the exit code (a trip's `NO_ROUTE`, `BAD_MINIMAP` or `LINK_DOWN` first, whatever
the walker's summary says; then a trip that ended lost in the hook after the last leg of a `--laps` run). F12, Ctrl+C,
the timer and a lost rotation leg all run `on_stop`, which sets the trip's stop event before the session stops the
walker (a trip checks the event between its own steps; `stop_now` cuts the play in flight).

Cleanup is the session's one list: timer, `release_all`, `watch.stop` (once the watch started), the record thread,
`stop.json`, the step log, the leg log, the rune log (once open), `link.close`, `extras.ended` (does nothing in a rune
run), `stop.close`. Keys go first, and the watch stops before the link closes, so nothing reads a frame for a dead run.

What the console shows when a trip loses the character (plan C20; RUNE222-U03-D2 = A, `walker.py` is frozen). A trip
`walk_leg` that ends `OFF_MAP` prints the walker's line, `the character is ...; ending the run` (or, on a marked rope
whose order is used up, `the character is on the rope at x ..., and could not get off it; ending the run`), but the run
does not end there: the trip ends `UNREACHED` with `lost`, and the next rotation leg, if the character is still off the
map, prints the line again and ends the run `off_map` (exit 10); on a rope that leg runs the rope order again from its
start (up to `rope_blink_tries` teleports and one Alt+arrow jump-off more, keys the operator sees). A trip `walk_leg`
that times out with no move prints nothing (a trip writes no leg record, hard rule 6); the next rotation leg times out
too and the session's lost-leg sink prints `character lost: ...; ending the run`, exit 10. In both cases the trip's
attempt line, `rune <n> attempt <k>: unreached (walk to (x, y) timed out)` or `(... ended off the map)`
(`PrintingRuneSink`; `(x, y)` is the rune's ground point, the trip graph's node), shows when the trip ends, after the
walker's line in the off-map case. When the lost trip ran in the hook after the last leg of a `--laps` run, no leg
follows and the run ends then, exit 10 (U04-D1 = A): the attempt line shows as above (in the off-map case after the
walker's line from the trip's leg), no `character lost: ...` line shows (the trip's record never reaches the session's
sink), and the one end line is the session's `stopped: no_position` (or `stopped: off_graph`, or `stopped: off_map`).

What goes where (R11). The run folder holds what a walk writes (`legs.jsonl`, `laps.jsonl`, `steps.jsonl`, `map.csv`,
`minimap.png`, `session.json`, `stop.json`, `frames/`) plus `rune_attempts.jsonl` (one per attempt, R3); a trip's saved
bursts go under the trips folder. `session.json` is the walk's keys plus six rune keys (`session_keys`, none a walk
key): `rune_params` (the run's `RuneParams`), `rune_param_overrides` (the `--param` names and values), `spinning_method`,
`accuracy_unverified`, `rune_min_score` (the rune icon's match bar) and `trips_dir`. `stop.json` is the session's
`reason` (and `error`), `trigger_ns` and `trigger_source` plus seven rune keys (`stop_keys`, read when the file is
written, none a key of the session's): `rune_trips` (`TripLog`'s entries, one per trip, in order), `rune_sightings`
(every rune number the watch gave, tripped or not: `rune`, `pos`, `first_seen_ns`, `prev_look_ns`, `last_seen_ns`, the
look that last found it, from which `blind_labels signoff` knows whether a solved rune was seen again), `rune_ended_by`
(the outcome of the trip that ended the run, or null), `rune_watch_fault` (why the watch stopped working, or null; `signoff`
refuses such a run), `watch_started_ns` (null if the watch never started), `watch_period_s` and `run_end_ns` (when `walker.run()` returned or raised; null if it never ran). Every stamp is on the
run's one clock. A run's end, for the sign-off's end-of-run rule (C22 step G, H128), is `trigger_ns` when it is not null
(the timer, F12 or a lost-leg stop), else `run_end_ns` (a `--laps` end, the walker's `off_map` end, a lost last trip).

State of the build (C20 pieces d and e, RUNE251-U28, RUNE251-U28b and RUNE252-U29a): everything above.

Where the plan is silent:
- The wording of every refusal that the plan does not give word for word. The walk's four checks (`--supervised`,
  `--laps`, `--minutes`, `--seed`) say what `walk.py` says, with "the rune run" for "walk" in the first; the `--param`
  refusals each name the argument they refuse and say why (`_parse_params`); the trips folder refusal names the folder.
- The `--param` checks run after `--seed` and before the `--out` checks (they need no file); an item is checked in this
  order: the `NAME=VALUE` form, the name, the two fixed waits, a repeated name, the value, its range. The value is parsed as
  the type of the field's default (`int` or `float`), so `int("2.5")` fails and `float("nan")` and `float("inf")` are
  refused as not finite.
- The trips folder is `_TRIPS_ROOT / <the stamp>`, the stamp `_RUNS_ROOT`'s default `--out` uses, whatever `--out` is.
- `--record` is accepted and does nothing: every run records (H62).
- `before_countdown`'s spinning-arrows line goes to the console with the error flag false (news, as `TripLog`'s).
- The extras' cleanup steps are named `watch.stop` and `rune_log`; a failing one prints `cleanup failed: <name>: ...`
  and the exit code does not change (`runtime.run_cleanup`).
- `attach` before `prepare`, `start_capture` and `open` have run raises `RuntimeError`: the session never calls it so,
  and a wiring bug should stop the run before any key.
- In `stop.json`, a sighting's `pos` is a list, as in `rune_trips` (plain JSON values); `rune_ended_by` is the
  outcome's text (`"no_route"`, `"stopped"`, ...); `watch_started_ns` is null too when `watch.start` raised;
  `watch_period_s` is `_WATCH_PERIOD_S` as `main` read it, handed to `RuneRunExtras`.
- In a farm run's files, `rune_trips[-1].outcome` is the trip's last round; when a stop came in the same moment,
  `rune_ended_by` and the farm's visit line say `stopped`.
"""

import argparse
import dataclasses
import math
import secrets
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Literal

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.input.link import BleLink
from src.input.protocol import MoveKeys
from src.route import runtime, session
from src.route.character import CharacterLocator
from src.route.walker import BetweenLegs, Clock, PositionSource, RealClock, RunSummary
from src.rune_solver import attempt_log, spawn, spinning
from src.rune_solver.attempt_log import AttemptOutcome, JsonlRuneLog
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.hooks import RuneHooks as RuneHooks  # re-exported: the farm takes it from here (DES-B5a S1)
from src.rune_solver.policy import RuneView as RuneView, VisitLimit as VisitLimit  # re-exported for the farm too
from src.rune_solver.rotation import RuneRotation
from src.rune_solver.rune_book import RuneEntry
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.runtime import CameraFrameSource, FrameSource, HookSlot, PrintingRuneSink, TripLog
from src.rune_solver.spawn import RUNE_ICON, RUNE_MASK, RuneLocator
from src.rune_solver.spinning import SpinSolver, shipped_solver
from src.rune_solver.trip import ENDS_THE_RUN, RuneTrip, TripResult
from src.rune_solver.trip_graph import TripMap
from src.rune_solver.watch import RuneSighting, RuneWatch

_REPO = Path(__file__).resolve().parent.parent.parent
_RUNS_ROOT = _REPO / "data" / "runes" / "runs"
_TRIPS_ROOT = _REPO / "data" / "runes" / "trips"
_CHARACTER = _REPO / "assets" / "chr"  # the watch's dot: the same icon and mask the walker's locator loads
_countdown_s = 5.0
_WATCH_PERIOD_S = 1.0  # wall time between the rune watch's looks
_WARM_SHAPE = (1080, 1920, 3)  # the black picture both models run on before the run: a whole monitor
_SLOW_PANEL_S = 0.3  # the panel model's second run. A farm must hear of the panel within 0.7 s of its first picture, and at
#   worst that takes two runs of this model (one picture just before the panel, one with it) and `panel_poll_s`, 0.05 s;
#   the arrow model runs after the farm was told

# --param: the fields that take 0 (reach_px, same_platform_px and outcome_spot_px are distances, 0 is "dead on"), the one
# that takes any value (a signed offset), and the two that Hong's ruling fixes (H193; N4 B14), each with the words that
# name its wait in the refusal. Every other field is above 0.
_ZERO_OK = frozenset({"reach_px", "same_platform_px", "outcome_spot_px"})
_ANY_VALUE = frozenset({"rune_dy_px"})
_FIXED = {"retry_wait_s": "after a failed solve", "unreached_wait_s": "after a rune that was not reached"}


# ---- seams (tests monkeypatch these) ----------------------------------------------------------------------------------

def _make_camera():
    """The run's one camera on B's monitor (R5, D2): the minimap thread and the trip's frames share it. The minimap thread
    makes it, inside its own tries (H156), so a camera that cannot be made is retried and is no traceback here."""
    from src.vision.camera import get_camera  # here, not at the top: importing this module loads no capture module
    return get_camera(0, 1, make=False)


def _start_capture(shared, camera) -> None:
    runtime.start_capture(shared, camera)


def _make_frames(camera) -> FrameSource:
    return CameraFrameSource(camera)


def _make_watch(shared, locator: RuneLocator, clock: Clock, character: CharacterLocator) -> RuneWatch:
    """`character` is the watch's own locator: the watch's thread runs it (`dot`) while the walker's runs on another."""
    return RuneWatch(shared, locator, clock, period_s=_WATCH_PERIOD_S,
                     dot=lambda frame: character.locate(frame).value_or(None))


def _wait_first_frame(shared, timeout_s: float) -> Result[None, str]:
    return runtime.wait_first_frame(shared, timeout_s)


def _make_positions(shared) -> PositionSource | Failure[str]:
    return runtime.make_positions(shared)


def _make_link():
    return BleLink()


def _make_clock() -> Clock:
    return RealClock()


def _make_stop_control(on_stop: Callable[[], None], *, log: Callable[[str], None]):
    return runtime.StopControl(on_stop, log=log)


def _is_elevated() -> bool:
    return runtime.is_elevated()


def _load_locator() -> Result[RuneLocator, str]:
    return RuneLocator.from_files(RUNE_ICON, RUNE_MASK)


def _load_character() -> Result[CharacterLocator, str]:
    return CharacterLocator.from_files(_CHARACTER / "chr.png", _CHARACTER / "chr_mask.png")


def _load_detectors() -> Result[tuple[PanelDetector, ArrowDetector], str]:
    """The panel detector, then the arrow detector; a `Failure` names the one that failed (`prepare` cannot know)."""
    panel = PanelDetector.load()
    if not is_successful(panel):
        return Failure(f"panel weights: {panel.failure()}")
    arrow = ArrowDetector.load()
    if not is_successful(arrow):
        return Failure(f"arrow weights: {arrow.failure()}")
    return Success((panel.unwrap(), arrow.unwrap()))


def _warm_up(panel: PanelDetector, arrow: ArrowDetector, now_s: Callable[[], float] = time.perf_counter
             ) -> Result[tuple[tuple[str, bool], ...], str]:
    """Runs both models twice on a black picture (DES-B5a 2.4), so the slow first run of each is not the one that reads
    a rune's panel. The console lines to print, each with its error flag: the times, and a warning when the panel model's
    second run is slow. A `Failure` names the model that cannot run at all."""
    black = np.zeros(_WARM_SHAPE, np.uint8)
    took: list[float] = []
    for name, model in ((("panel", panel.find), ("arrow", arrow.boxes)) * 2):
        start = now_s()
        ran = model(black)
        took.append(now_s() - start)
        if not is_successful(ran):
            return Failure(f"{name} model: {ran.failure()}")
    lines = [(f"rune models ready: first run {took[0]:.2f} s (panel) and {took[1]:.2f} s (arrows), "
              f"second run {took[2]:.2f} s and {took[3]:.2f} s", False)]
    if took[2] > _SLOW_PANEL_S:
        lines.append((f"warning: looking for the rune panel takes {took[2]:.2f} s a picture on this PC (more than "
                      f"{_SLOW_PANEL_S:g} s), so a farm run may take the panel for an unknown window and stop", True))
    return Success(tuple(lines))


# ---- the run's extras (R11) -------------------------------------------------------------------------------------------

_NO_RUNE = RuneView(None, False, None, 0, 0, None, None)


class RuneRunExtras:
    """`session.RunExtras` for this CLI (R11); the module docstring gives the order the session calls it in.

    The keyword arguments are the module's seams, handed in when `main` runs. `params`, `overrides` and `trips` are the
    run's: `attach`'s trip gets `params` and saves under `trips`; `session_keys` writes them and `overrides`;
    `stop_keys` writes `watch_period_s`.
    Every method runs on `run()`'s thread, `between_legs` too (the walker runs inline in `run()`), except `on_stop` (any
    thread that stops the run) and `use_running_capture` (before `run()`, on the thread that builds the run). `after_walk`, `end_reason`, `stop_keys` and the cleanup list never raise (a raise there
    would lose `stop.json`).
    """

    def __init__(self, params: RuneParams, overrides: Mapping[str, int | float], trips: Path, *,
                 load_locator: Callable[[], Result[RuneLocator, str]],
                 load_character: Callable[[], Result[CharacterLocator, str]],
                 load_detectors: Callable[[], Result[tuple[PanelDetector, ArrowDetector], str]],
                 warm_up: Callable[[PanelDetector, ArrowDetector], Result[tuple[tuple[str, bool], ...], str]],
                 make_camera: Callable[[], object],
                 start_capture: Callable[[object, object], object],
                 make_frames: Callable[[object], FrameSource],
                 make_watch: Callable[[object, RuneLocator, Clock, CharacterLocator], RuneWatch],
                 watch_period_s: float) -> None:
        self._params = params
        self._overrides = dict(overrides)
        self._trips = trips
        self._load_locator = load_locator
        self._load_character = load_character
        self._load_detectors = load_detectors
        self._warm_up = warm_up
        self._make_camera = make_camera
        self._start_capture = start_capture
        self._make_frames = make_frames
        self._make_watch = make_watch
        self._watch_period_s = watch_period_s
        self._locator: RuneLocator | None = None
        self._character: CharacterLocator | None = None
        self._panel: PanelDetector | None = None
        self._arrow: ArrowDetector | None = None
        self._spin: SpinSolver | None = None
        self._model_lines: tuple[tuple[str, bool], ...] = ()  # `_warm_up`'s, printed once there is a console line
        self._camera: object | None = None
        self._rune_log: JsonlRuneLog | None = None
        self._slot = HookSlot()
        self._watch: RuneWatch | None = None
        self._watch_started = False
        self._trip_stop = threading.Event()  # from the start, so a stop before `attach` counts for the trip too
        self._trip: RuneTrip | None = None
        self._stop_walker: Callable[[], None] | None = None
        self._visit_outcome: AttemptOutcome | None = None  # the last visit's
        self._visit_ended_by: AttemptOutcome | None = None  # of the visit or the walk to stop 1 that ended the farm run
        self._trip_log: TripLog | None = None
        self._rotation: RuneRotation | None = None
        self._clock: Clock | None = None
        self._log: Callable[[str, bool], None] | None = None
        self._last_lost: str | None = None  # the lost source of the last hook's trip, if it ended lost (U04-D1 = A)
        self._watch_started_ns: int | None = None
        self._run_end_ns: int | None = None

    def prepare(self) -> Result[None, str]:
        """The rune icon, the watch's character icon, then both models with their first runs, then the shipped spinning
        solver; a `Failure` names what failed (exit 5)."""
        located = self._load_locator()
        if not is_successful(located):
            return Failure(f"rune icon: {located.failure()}")
        character = self._load_character()
        if not is_successful(character):
            return Failure(f"character icon: {character.failure()}")
        detectors = self._load_detectors()
        if not is_successful(detectors):
            return Failure(detectors.failure())  # the seam names the model (`panel weights:` or `arrow weights:`)
        warmed = self._warm_up(*detectors.unwrap())
        if not is_successful(warmed):
            return Failure(warmed.failure())
        self._model_lines = warmed.unwrap()
        self._locator = located.unwrap()
        self._character = character.unwrap()
        self._panel, self._arrow = detectors.unwrap()
        self._spin = shipped_solver()  # R6: returns a SpinSolver and cannot fail
        return Success(None)

    def start_capture(self, shared) -> None:
        """The session's capture seam (called once): one camera, kept for `attach`'s frames, and the minimap thread on it."""
        self._camera = self._make_camera()
        self._start_capture(shared, self._camera)

    def open(self, out: Path) -> Result[None, str]:
        """The attempt log in the run folder; a `Failure` is the session's exit 2."""
        opened = JsonlRuneLog.open(out)
        if not is_successful(opened):
            return Failure(opened.failure())
        self._rune_log = opened.unwrap()
        return Success(None)

    def attach(self, parts: session.RunParts) -> None:
        """Build the watch, the run's one trip and the rotation from the session's objects; set the rotation into the
        slot (R11). One clock for walker, watch and trip: the session's."""
        locator, panel, arrow, spin, rune_log = self._locator, self._panel, self._arrow, self._spin, self._rune_log
        character = self._character
        if (locator is None or character is None or panel is None or arrow is None or spin is None or rune_log is None
                or self._camera is None):
            raise RuntimeError("attach before prepare, start_capture and open")
        frames = self._make_frames(self._camera)  # the camera the minimap thread runs on (one camera per monitor, R5)
        watch = self._make_watch(parts.shared, locator, parts.clock, character)
        trip_map = TripMap(parts.rg, parts.node_map, parts.build_path_graph, parts.rng, parts.config, parts.wait_frame)
        trip = RuneTrip(trip_map, parts.layer, parts.positions, frames, watch, parts.shared, locator, panel, arrow, spin,
                        parts.clock, PrintingRuneSink(rune_log, parts.log),
                        self._trip_stop,  # also the trip walker's stop flag (H157, R9b)
                        self._params,
                        use_stimulus=True, save_dir=self._trips, ropes=parts.ropes,
                        log=lambda text: parts.log(text, True),
                        dot=lambda frame: character.locate(frame).value_or(None))
        trip_log = TripLog(trip, parts.clock, parts.log)
        rotation = RuneRotation(watch, trip_log, parts.walker.stop_now)
        self._watch, self._trip, self._trip_log, self._rotation = watch, trip, trip_log, rotation
        self._stop_walker = parts.walker.stop_now
        self._clock, self._log = parts.clock, parts.log
        self._slot.set(rotation)

    def between_legs(self, ev: BetweenLegs) -> None:
        """The walker's hook (U04-D1 = A): the slot's call, keeping the lost source of a trip it ran that ended lost, so
        only the last hook's trip counts for `end_reason`."""
        self._last_lost = None
        trip_log = self._trip_log
        before = 0 if trip_log is None else len(trip_log.entries)
        self._slot(ev)  # before `attach`, the slot raises: a wiring bug
        if trip_log is not None:
            entries = trip_log.entries
            if len(entries) > before and entries[-1]["lost"] is not None:
                self._last_lost = entries[-1]["lost"]

    def on_stop(self) -> None:
        """Set the trip's stop event; idempotent, returns at once."""
        self._trip_stop.set()

    def session_keys(self) -> dict:
        """`session.json`'s six rune keys (R11; none is a walk key, `session.py`'s `walk_keys`); never raises."""
        return {
            "rune_params": dataclasses.asdict(self._params),
            "rune_param_overrides": dict(self._overrides),
            "spinning_method": spinning.METHOD_NAME,
            "accuracy_unverified": spinning.ACCURACY_UNVERIFIED,
            "rune_min_score": spawn.MIN_SCORE,
            "trips_dir": str(self._trips),
        }

    def before_countdown(self) -> None:
        """The spinning-arrows line when its accuracy is unverified, the models' times, then the watch starts (after the capture thread and
        the stop control, before the countdown, so a rune already on the map is seen at the first hook)."""
        if spinning.ACCURACY_UNVERIFIED and self._log is not None:
            self._log(f"spinning arrows: {spinning.METHOD_NAME}, accuracy unverified", False)
        if self._log is not None:
            for text, is_error in self._model_lines:
                self._log(text, is_error)
        if self._watch is not None and self._clock is not None:
            self._watch_started_ns = self._clock.now_ns()
            self._watch.start()
            self._watch_started = True

    def after_walk(self) -> None:
        if self._clock is not None:
            self._run_end_ns = self._clock.now_ns()

    def end_reason(self, summary: RunSummary) -> str | None:
        """A trip's end for the exit code: that of a farm's visit or of the rotation's `ended_by` first (RUNE249-C19R f1:
        whatever the summary says, because the trip stopped the walker and the summary only says "stopped"), then a lost
        last trip of a `--laps` run, else None (the session's own mapping; after `STOPPED` the stop names the cause)."""
        ended_by = self._ended_by()
        if ended_by is AttemptOutcome.NO_ROUTE:
            return "no_route"
        if ended_by is AttemptOutcome.BAD_MINIMAP:
            return "bad_minimap"
        if ended_by is AttemptOutcome.LINK_DOWN:
            return "link_down"
        if summary.reason == "max_laps":
            return self._last_lost
        return None

    def _ended_by(self) -> AttemptOutcome | None:
        """The outcome of the trip that stopped the walker: a farm run's visits, or the rotation's trips."""
        if self._visit_ended_by is not None or self._rotation is None:
            return self._visit_ended_by
        return self._rotation.ended_by

    def stop_keys(self) -> dict:
        """`stop.json`'s seven rune keys (R11), read when the file is written: empty lists and nulls for what never ran.
        None is a key of the session's own (`reason`, `error`, `trigger_ns`, `trigger_source`); never raises (a raise
        would lose `stop.json`)."""
        trip_log, watch = self._trip_log, self._watch
        started = watch is not None and self._watch_started
        ended_by = self._ended_by()
        return {
            "rune_trips": [] if trip_log is None else list(trip_log.entries),
            "rune_sightings": [] if watch is None or not started else [
                {"rune": s.rune, "pos": list(s.pos), "first_seen_ns": s.first_seen_ns, "prev_look_ns": s.prev_look_ns,
                 "last_seen_ns": s.last_seen_ns}
                for s in watch.sightings()],
            "rune_ended_by": None if ended_by is None else ended_by.value,
            "rune_watch_fault": self.watch_fault(),
            "watch_started_ns": self._watch_started_ns if started else None,
            "watch_period_s": self._watch_period_s,
            "run_end_ns": self._run_end_ns,
        }

    def cleanup(self, phase: Literal["after_keys", "after_logs"]) -> list[tuple[str, Callable[[], object]]]:
        """`watch.stop` right after `release_all` (once started); the rune log's close right after the leg log's."""
        if phase == "after_keys":
            watch = self._watch
            return [("watch.stop", watch.stop)] if watch is not None and self._watch_started else []
        rune_log = self._rune_log
        return [("rune_log", rune_log.close)] if rune_log is not None else []

    # The farm run's seven members of `session.RunExtras` (DES-B2b 2.1). This run farms nothing: each changes nothing.
    between_moves = None
    next_rotation = None

    def move_keys(self) -> MoveKeys:
        return MoveKeys()

    def ready(self) -> Result[None, session.StopReport]:
        return Success(None)

    def body(self) -> Callable[[], None] | None:
        return None

    def stop_report(self, trigger_source: str | None) -> session.StopReport | None:
        return None

    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None:
        pass

    # What a farm run calls (DES-B5b 2.5); the supervised rune run calls none of them.
    def use_running_capture(self) -> None:
        """In place of `start_capture`, when somebody else (the app) fills the shared picture: the same one camera, and
        nothing is started."""
        self._camera = self._make_camera()

    def farm_hooks(self, hooks: RuneHooks) -> None:
        """The farm's wishes for every visit; once, before the walk."""
        if self._trip is None:
            raise RuntimeError("farm_hooks before attach")
        self._trip.set_hooks(hooks)

    def watch_fault(self) -> str | None:
        """Why the rune watch has stopped working, the same sentence for the rest of the run, else None."""
        return None if self._watch is None else self._watch.fault()

    def view(self) -> RuneView:
        """The newest rune as `RunePolicy` wants it. No rune before `attach`, without a sighting, and from the watch's fault
        on, because its last sighting then stays `present` for ever."""
        watch, trip = self._watch, self._trip
        if watch is None or trip is None or watch.fault() is not None:
            return _NO_RUNE
        seen = watch.latest()
        if seen is None:
            return _NO_RUNE
        entry = trip.see(seen)
        return RuneView(entry.rune, seen.present and _seen_twice(seen, entry), entry.first_seen_ns, entry.visits, entry.tries,
                        entry.last_visit_end_ns, entry.last_outcome)

    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult:
        """One stay at the rune the watch sees now (the skills before a visit take seconds, so not the one `view` showed). An
        outcome of `ENDS_THE_RUN` has stopped the walker when this returns; after every other one farming goes on, with no
        rune panel open (`RuneTrip._finish`)."""
        watch, trip, trip_log, clock = self._watch, self._trip, self._trip_log, self._clock
        if watch is None or trip is None or trip_log is None or clock is None:
            raise RuntimeError("visit before attach")
        seen = watch.latest()
        if seen is None:
            raise RuntimeError("visit without a rune")
        self._visit_outcome = None  # "the last visit" for `walk_to_stop` is this one, also when it starts no trip
        entry = trip.see(seen)
        if not _seen_twice(seen, entry):  # the rune of `view` is gone, and one look at another place is no rune yet: without a
            #   route to that place the trip would end the run. No visit is counted; `view` shows it once it is seen again
            return TripResult(entry.rune, 0, AttemptOutcome.RUNE_GONE, None)
        result = trip_log.run(seen, ev.lap, ev.leg, limit)
        outcome = self._note_end(result.outcome)
        assert outcome is not None
        entry.visits += 1
        entry.tries += result.tries
        entry.last_visit_end_ns, entry.last_outcome = clock.now_ns(), outcome
        self._visit_outcome = outcome
        return dataclasses.replace(result, rune=entry.rune, outcome=outcome)

    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> AttemptOutcome | None:
        """To stop 1, whose node lies at `pos`, after a solved rune (`RuneTrip.walk_to`). None: she is there; an outcome of
        `ENDS_THE_RUN` has stopped the walker; else farming goes on from where she stands."""
        if self._trip is None or self._visit_outcome is not AttemptOutcome.SOLVED:
            # only a solved visit is known to leave no panel open, and this walk's arrow keys would be typed into one
            raise RuntimeError("walk_to_stop without a solved rune")
        return self._note_end(self._trip.walk_to(pos, ev.lap, ev.leg))

    def _note_end(self, outcome: AttemptOutcome | None) -> AttemptOutcome | None:
        """`RuneRotation`'s rule for the farm's visits and walks: an outcome that ends the run is kept for `end_reason` and
        stops the walker. The trip may give its last round's outcome, and the walk "arrived", although a stop has just come,
        so the stop is asked here: `STOPPED` then, except after a solve, which stays one, and an end that has its own name."""
        if self._trip_stop.is_set() and outcome is not AttemptOutcome.SOLVED and outcome not in ENDS_THE_RUN:
            outcome = AttemptOutcome.STOPPED
        if outcome in ENDS_THE_RUN:
            self._visit_ended_by = outcome
            assert self._stop_walker is not None
            self._stop_walker()
        return outcome


def _seen_twice(seen: RuneSighting, entry: RuneEntry) -> bool:
    """Seen in two looks at this place at least, under whatever number: one look alone may be wrong (DES-B5b 2.2)."""
    return seen.last_seen_ns > entry.first_seen_ns


def _over_the_seams(params: RuneParams, overrides: Mapping[str, int | float], trips: Path) -> RuneRunExtras:
    """The extras over this module's seams, which are read now, so a test's `setattr(run, ...)` reaches the run."""
    return RuneRunExtras(params, overrides, trips, load_locator=_load_locator, load_character=_load_character,
                         load_detectors=_load_detectors, warm_up=_warm_up,
                         make_camera=_make_camera, start_capture=_start_capture, make_frames=_make_frames,
                         make_watch=_make_watch, watch_period_s=_WATCH_PERIOD_S)


def farm_rune_extras(trips: Path, params: RuneParams = RuneParams()) -> RuneRunExtras:
    """The rune part of a farm run, whose bursts go under `trips`. Loads and starts nothing: `prepare` loads the models."""
    return _over_the_seams(params, {}, trips)


# ---- main -------------------------------------------------------------------------------------------------------------

def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m src.rune_solver.run",
        description="Walk the map's rotation in the game through the board and take every rune that shows. F12 stops.")
    parser.add_argument("--map", type=Path, required=True, help="map CSV (for example maps/fossil_foundry_2.csv)")
    parser.add_argument("--supervised", action="store_true", help="required: someone watches the run")
    parser.add_argument("--class", dest="character", choices=sorted(session.CLASSES), default="kanna")
    parser.add_argument("--laps", type=int, default=None, help="stop after N laps, at least 1 (default: until stopped)")
    parser.add_argument("--minutes", type=float, default=None, help="stop after M minutes of walking")
    parser.add_argument("--seed", type=int, default=None)
    parser.add_argument("--out", type=Path, default=None, help="run folder (default data/runes/runs/<UTC stamp>)")
    parser.add_argument("--record", action="store_true", help="accepted for older commands; every run records")
    parser.add_argument("--param", action="append", default=[], metavar="NAME=VALUE",
                        help="set a RuneParams field for this run (repeatable; retry_wait_s and "
                             "unreached_wait_s cannot be set)")
    return parser


def _parse_params(items: Sequence[str]) -> tuple[dict[str, int | float], str | None]:
    """The `--param` overrides, or (`{}`, the text of the first refusal). Each value is parsed as the type of the field's
    default, and must be finite; `rune_dy_px` takes any value, `_ZERO_OK` fields at least 0, the others above 0,
    and she has to step at least as far from the rune (`step_px`) as counts as clear of it (`clear_px`), and that is at
    least the watch's own distance."""
    defaults = RuneParams()
    names = [field.name for field in dataclasses.fields(RuneParams)]
    overrides: dict[str, int | float] = {}
    for item in items:
        name, equals, text = item.partition("=")
        if not equals:
            return {}, f"--param {item!r} must be NAME=VALUE"
        if name not in names:
            return {}, f"--param {name}: not a rune parameter (the names are {', '.join(names)})"
        if name in _FIXED:
            return {}, (f"--param {name} cannot be changed: the rune design fixes the wait {_FIXED[name]} at "
                        f"{getattr(defaults, name):g} s")
        if name in overrides:
            return {}, f"--param {name} given more than once"
        kind = type(getattr(defaults, name))
        try:
            value = kind(text)
        except ValueError:
            return {}, f"--param {name}={text}: must be {'a whole number' if kind is int else 'a number'}"
        if isinstance(value, float) and not math.isfinite(value):  # an int is finite; math.isfinite would overflow on a huge one
            return {}, f"--param {name}={text}: must be finite"
        if name not in _ANY_VALUE:
            if name in _ZERO_OK and value < 0:
                return {}, f"--param {name}={text}: must be at least 0"
            if name not in _ZERO_OK and value <= 0:
                return {}, f"--param {name}={text}: must be above 0"
        overrides[name] = value
    params = dataclasses.replace(defaults, **overrides)  # pyright: ignore[reportArgumentType]
    if params.step_px < params.clear_px:
        return {}, f"--param step_px must be at least clear_px, got {params.step_px} and {params.clear_px}"
    if params.clear_px < defaults.clear_px:
        return {}, (f"--param clear_px must be at least {defaults.clear_px}, the rune watch's own distance, "
                    f"got {params.clear_px}")
    return overrides, None


def main(argv: list[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
    except SystemExit as exc:  # argparse error or --help: return its code, do not raise
        return exc.code if isinstance(exc.code, int) else 2

    if not args.supervised:
        print("error: the rune run sends keys to the game; run it only while you watch, with --supervised",
              file=sys.stderr)
        return 2
    if args.laps is not None and args.laps < 1:  # B19-R M3: a typo used to walk one approach leg
        print(f"error: --laps must be at least 1, got {args.laps}", file=sys.stderr)
        return 2
    minutes = args.minutes
    if minutes is not None and not (math.isfinite(minutes) and 0 < minutes <= threading.TIMEOUT_MAX / 60):
        print(f"error: --minutes must be finite, above 0 and at most {threading.TIMEOUT_MAX / 60:g}, got {minutes!r}",
              file=sys.stderr)
        return 2
    seed = args.seed if args.seed is not None else secrets.randbits(64)
    try:
        np.random.SeedSequence(seed)
    except (ValueError, TypeError) as exc:  # numpy rejects a negative seed
        print(f"error: --seed must be a non-negative integer, got {seed!r} ({exc})", file=sys.stderr)
        return 2
    overrides, refused = _parse_params(args.param)
    if refused is not None:
        print(f"error: {refused}", file=sys.stderr)
        return 2
    params = dataclasses.replace(RuneParams(), **overrides)

    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H%M%SZ")  # one stamp: the default --out and the trips folder
    out: Path = args.out if args.out is not None else _RUNS_ROOT / stamp
    trips = _TRIPS_ROOT / stamp
    checked = runtime.check_out(out, session.OUT_FILES + (attempt_log.ATTEMPTS_FILE,))
    if not is_successful(checked):
        print(f"error: {checked.failure()}", file=sys.stderr)
        return 2
    if trips.exists():
        print(f"error: {trips} already exists; wait one second and start again (the folder is named after the second the run starts)", file=sys.stderr)
        return 2

    if not _is_elevated():  # no relaunch here (RT-FIX-1b): the operator starts this from an administrator terminal
        print(f"error: {runtime.NOT_ELEVATED_CLI_TEXT}", file=sys.stderr)
        return 11

    extras = _over_the_seams(params, overrides, trips)
    settings = session.RunSettings(map_csv=args.map, character=args.character, laps=args.laps, minutes=minutes,
                                   countdown_s=_countdown_s, seed=seed, out=out)
    return session.RunSession(
        settings, runtime.SharedFrame(), on_event=lambda event: None, make_positions=_make_positions,
        wait_first_frame=_wait_first_frame, make_link=_make_link, make_clock=_make_clock,
        make_stop=_make_stop_control, start_capture=extras.start_capture, sigint=True, extras=extras).run()


if __name__ == "__main__":
    sys.exit(main())
