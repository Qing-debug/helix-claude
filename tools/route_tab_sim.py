"""A simulator copy of the app: the main window's timing measurement and Hong's section-9 check (plan RT-12; spec 5.7,
section 9; H75).

    python tools/route_tab_sim.py measure [--laps N]
    python tools/route_tab_sim.py manual
    python tools/route_tab_sim.py farm [--end <script>] [--minutes M] [--speed N] [--pictures <folder>] [--game-picture <png>]

No board, no key, no game, no vision capture thread and no screen grab (H58): the link and the positions are the
simulator's, and every part runs on real time, so the walker's waits, the link's plays and the world's settles take as
long as in a board run. A frame pump stores a fixed minimap-sized picture every 20 ms (the capture loop has no pause since H104, so it
makes pictures faster; the pump is not meant to match it), so the
run writes `minimap.png` and its step log, the recorder saves frames and the live view redraws.

`measure` walks the same settings twice: "cli" (`RunSession.run()` on the main thread, no Tk), then "app" (a real
`MapleGUI` window whose Start the tool presses, 500 ms after the window starts, and which closes once the
run's worker is gone; the finish is read from steps.jsonl). It compares the PC's time from the stimulus to the send
(`reaction_ms - waited_ms`) of the two runs, prints a table and writes `timing.json` into the run root. Exit 0 with a
verdict, whatever it says; exit 2 on a refusal (a run that did not finish all its laps, too few sends) or a setup
failure. An agent may run it on an idle PC (H75): the window it opens takes the keyboard.

`manual` opens the same sim app with the window's own app-focus check and waits for Hong (plan H-2); exit 0 when the window
closes. It stays Hong's (H75). F12 does nothing in the sim app: its stop control installs no keyboard hook.

`farm` plays a whole farm run in the window, from Start to its end and, when the run needs a look, to the click on "I have
looked at the game" (DES-B7, A5). The run is `src.farm.sim`'s (its map, `--end` is one of its scripts, without it the time
limit ends the run) and gets the settings of the window. Its clock is `--speed` times as fast as real time. The note lies
in the run root, never in the PC's own folder, so a click by this tool never counts as a person's. The window is shown
without the keyboard, and the rule that stops a run when the app gets the keyboard is off, because no Alt+Tab would take it
away again (A3 has its tests). `--pictures` saves what the window draws, also behind other windows, and never the screen.
It prints every status text, then what the simulator's judge says. Exit 0 every check passed, 1 one failed or the
panel is cut off, 2 no run to judge (it did not start, or somebody closed the window).

Run folders: `data/route_tab_sim/<stamp>/` (`cli/`, `app/` and `timing.json` in `measure`; one folder per Start in
`manual`; `run/`, `farm/` and `profiles/` in `farm`), never `data/route`, so sim runs stay out of the Saved runs list.
"""
import argparse
import ctypes
import dataclasses
import json
import math
import statistics
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest.mock import patch

import cv2
import numpy as np

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:  # run as a script, sys.path[0] is tools/; imports are rooted at `src.`
    sys.path.insert(0, str(REPO))

from capture_load_window import apply_no_activate  # noqa: E402
from PIL import Image  # noqa: E402
from returns.pipeline import is_successful  # noqa: E402
from returns.result import Failure, Result, Success  # noqa: E402

from src.classes.classes import Kanna  # noqa: E402
from src.controller.controller import BuildOutcome, Controller  # noqa: E402
from src.farm.plan import farm_path_for, read_farm_file  # noqa: E402
from src.farm.session import FarmSettings, make_farm_session  # noqa: E402
from src.farm.sim import run as farm_sim  # noqa: E402
from src.farm.sim.clock import FarmClock  # noqa: E402
from src.farm.sim.judge import Verdict  # noqa: E402
from src.farm.sim.script import SCRIPTS  # noqa: E402
from src.gui import setup_rows  # noqa: E402
from src.gui.gui import MapleGUI  # noqa: E402
from src.gui.route_tab import FarmFactory, RouteTab, SessionFactory  # noqa: E402
from src.input.protocol import Key  # noqa: E402
from src.profile.profile import load_profile, new_profile, save_profile  # noqa: E402
from src.route import runtime, session  # noqa: E402
from src.route.session import FrameHolder, RunEvent, RunSession, RunSettings  # noqa: E402
from src.route.sim.link import SimClock, SimLink, SimPositionSource  # noqa: E402
from src.route.sim.world import NoiseConfig, SimParams, SimTerrain, SimWorld, load_terrain  # noqa: E402
from src.route.step_log import STEPS_FILE  # noqa: E402
from src.route.walker import RealClock  # noqa: E402

FIXTURE = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
TERRAIN = REPO / "tests" / "fixtures" / "ff2_terrain.json"
DATA_ROOT = REPO / "data" / "route_tab_sim"
START = (113.0, 60.0)  # the walk tests' start on FF2 (tests/route/test_walk_cli.py, `sim` fixture)
SEED = 1               # both modes draw the same timing and planner numbers (the tab's own runs carry seed=None)
CHARACTER = "kanna"

MEASURE_LAPS = 14      # ceil(240 / 18): one headless lap sent 18 times in 18.1 s (plan RT-12 Step 3, 2026-11-01)
MIN_SENDS = 200        # the verdict's thresholds are provisional (plan review RA4 I1; the spec sets none)
MEDIAN_GAP_MS = 20
P95_MAX_MS = 100
NO_WAIT_GAP = 0.05
RULES = {"MIN_SENDS": MIN_SENDS, "MEDIAN_GAP_MS": MEDIAN_GAP_MS, "P95_MAX_MS": P95_MAX_MS, "NO_WAIT_GAP": NO_WAIT_GAP}
NOT_COVERED = (
    "the F12 hook's own latency (the sim app's stop control installs no keyboard hook)",
    "the real capture thread's load (the frame pump only stores a copy of one picture)",
    "finding the character on a real frame (the sim's position source never looks at a real frame, so the cost of "
    "that and its contention with the Tk thread are not in the figures)",
)
MODES = ("cli", "app")

FRAME_SHAPE = (82, 162, 3)   # FF2's minimap, `# minimap_size=162,82` (tests/fixtures/fossil_foundry_2.csv:1)
PUMP_PERIOD_S = 0.020        # the sim's own display pump, 20 ms. The real capture loop's pace was a 10 ms key wait plus
                             # its 10 ms sleep before RT-11, then the wait in Windows for the game's next frame plus a
                             # 20 ms floor (H77, H80; measured gap 21.7 ms); H104 lifted the floor (no fixed pause,
                             # THREAD_SLEEP_DURATION_S in src/vision/vision.py), and 20 ms stays as the sim's choice
START_AFTER_MS = 500         # measure: Start is pressed this long after the window starts
APP_COUNTDOWN_S = 1
WATCH_MS = 200               # measure: how often the tool looks for the tab's end

FARM_MAP = REPO / "tests" / "fixtures" / "wild_boar_land.csv"  # with its farm points for Kanna
FARM_KEYS = {"summon_oni": Key.A, "peacocks_plumage": Key.B, "order_spinning_strike": Key.C, "evils_end": Key.D,
             "soul_shatter_icon": Key.F}
FARM_MINUTES = 3.0
FARM_SPEED = 10.0
FARM_TURN_MS = 50            # farm: how often the tool looks at the window
FARM_PICTURE_S = (50.0, 100.0)  # the picture of the running farm: before a script strikes at 60 s; with an EXP per hour
FARM_HEIGHTS = (1000, 800)   # of the window in the pictures of the panel
_SLICE_NS = 50_000_000       # of real time: a stop pressed in the window waits no longer than this


class RealTimeSimClock(SimClock):
    """A `SimClock` on `time.perf_counter_ns`, the time base of `RealClock` and of `InputLayer`'s stimulus clock:
    `advance` sleeps until at least `ns` have passed, so a play and a settle take real time."""

    def __init__(self) -> None:
        super().__init__(time.perf_counter_ns())

    def now_ns(self) -> int:
        return time.perf_counter_ns()

    def advance(self, ns: int) -> None:
        if ns < 0:
            raise ValueError(f"time cannot go backwards, got {ns} ns")
        end = time.perf_counter_ns() + int(ns)
        while (left := end - time.perf_counter_ns()) > 0:
            time.sleep(left / 1e9)


class SimRunLink:
    """The `SimLink` with `connect` and `close` (what `RunSession` needs of a link); the simulator link is `.sim`."""

    def __init__(self, sim: SimLink) -> None:
        self.sim = sim

    def connect(self, timeout_s: float = 30.0) -> Result[object, str]:
        return Success(None)

    def play(self, steps):
        return self.sim.play(steps)

    def release_all(self):
        return self.sim.release_all()

    def close(self) -> None:
        return None


def _no_hook() -> None:
    return None


class NoHookStopControl(runtime.StopControl):
    """The real stop control (Stop, the app-focus stop, the timer) with no Windows keyboard hook: F12 does nothing."""

    def _install_hook(self) -> Callable[[], None]:
        return _no_hook


@dataclasses.dataclass(frozen=True)
class SimSetup:
    reach_h: int
    reach_v: int
    reach_down: int
    terrain: SimTerrain


def load_sim() -> Result[SimSetup, str]:
    """The route's reach and the FF2 terrain, read once on the main thread before the window or any run starts. Its
    `redirect_stdout` (in `session._load_route`) runs before any thread exists. Each run's own route load ends before
    that run's first event and the live view's model load starts only after `running`, so no two swaps overlap
    (DBG115)."""
    route = session._load_route(FIXTURE, Kanna())
    if not is_successful(route):
        return Failure(route.failure())
    terrain = load_terrain(TERRAIN)
    if not is_successful(terrain):
        return Failure(f"terrain {TERRAIN}: {terrain.failure()}")
    rg, _rotation, _ropes = route.unwrap()
    return Success(SimSetup(rg.reach_h, rg.reach_v, rg.down_px, terrain.unwrap()))


def sim_factory(setup: SimSetup, *, app_focus: bool) -> SessionFactory:
    """The Route tab's `make_session` (and the "cli" run's): every call builds one `RealTimeSimClock`, a fresh world on
    it (noise off, the walk tests' start), its link and its positions. `app_focus` passes the tab's `may_walk` on
    (manual); without it the session gets none (measure: the window the tool opened has the keyboard)."""

    def make(settings: RunSettings, shared: FrameHolder, on_event: Callable[[RunEvent], None],
             may_walk: Callable[[], bool], log: Callable[[str, bool], None]) -> RunSession:
        clock = RealTimeSimClock()
        params = SimParams()
        world = SimWorld(setup.terrain, setup.reach_h, setup.reach_v, params, NoiseConfig.off(),
                         np.random.default_rng(0), START, reach_down=setup.reach_down)
        link = SimRunLink(SimLink(world, clock, params))
        positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))
        return RunSession(dataclasses.replace(settings, seed=SEED), shared, on_event=on_event,
                          make_positions=lambda _shared: positions, make_link=lambda: link, make_clock=RealClock,
                          make_stop=NoHookStopControl, may_walk=may_walk if app_focus else None, sigint=False,
                          log=log)

    return make


class FramePump:
    """Stores a copy of one fixed RGB picture in `holder` every 20 ms on the daemon thread `sim-capture`; the first is
    stored by `start` itself."""

    def __init__(self, holder: FrameHolder, shape: tuple[int, int, int] = FRAME_SHAPE) -> None:
        self._holder = holder
        self._frame = np.broadcast_to(np.arange(shape[1], dtype=np.uint8)[None, :, None], shape).copy()
        self._stop = threading.Event()
        self.thread: threading.Thread | None = None

    def _store(self) -> None:
        frame = self._frame.copy()
        with self._holder.minimap_frame_lock:
            self._holder.minimap_frame = frame  # pyright: ignore[reportAttributeAccessIssue]

    def _pump(self) -> None:
        while not self._stop.wait(PUMP_PERIOD_S):
            self._store()

    def start(self) -> None:
        self._store()
        self.thread = threading.Thread(target=self._pump, name="sim-capture", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self.thread is not None:
            self.thread.join()


def _ignore(event: RunEvent) -> None:
    return None


def run_cli(holder: FrameHolder, out: Path, setup: SimSetup, *, laps: int | None, minutes: float | None,
            countdown_s: float) -> int:
    """The "cli" mode: one sim session's `run()` on this thread, no Tk; its lines print as the walk's do."""
    settings = RunSettings(map_csv=FIXTURE, character=CHARACTER, laps=laps, minutes=minutes, countdown_s=countdown_s,
                           seed=None, out=out)
    return sim_factory(setup, app_focus=False)(settings, holder, _ignore, lambda: True, session._print_line).run()


def no_farm(*_args: Any, **_kwargs: Any) -> Result[RunSession, str]:
    """`make_farm` of the modes that walk: the real one would build a run on the board."""
    return Failure("this mode of the simulator only walks the route")


def build_app(holder: FrameHolder, setup: SimSetup, *, run_root: Path, new_out: Callable[[], Path],
              app_focus: bool) -> Result[MapleGUI, str]:
    """The app as `src/main.py` builds it, with the class and the FF2 map set, a Route tab on the sim factory and no
    frame checks (spec 5.4 checks 3-5: the pumped picture has no character), its runs under `run_root`."""
    controller = Controller(sharedInfo=holder, CSV=None, characterClass=None)
    controller.setCharacterClass(Kanna())
    loaded = controller.loadMap(FIXTURE)
    if not is_successful(loaded) or loaded.unwrap() is not BuildOutcome.BUILT:
        return Failure(f"the sim app could not load {FIXTURE}: {loaded}")

    def make_tab(parent, gui) -> RouteTab:
        gui.rows.choose_kind("walk")
        return RouteTab(parent, gui, make_session=sim_factory(setup, app_focus=app_focus), make_farm=no_farm, run_root=run_root,
                        new_out=new_out, frame_checks=False, sends_keys=False,
                        state_dir=run_root / "farm")  # never the PC's own note: a click here counts as a person's

    return Success(MapleGUI(controller, holder, route_tab_factory=make_tab))


def run_app(holder: FrameHolder, setup: SimSetup, run_root: Path, laps: int) -> str | None:
    """The "app" mode: the window, Start pressed by the tool, the window closed once the tab's worker is gone. None
    when the run went through the tab, else why it did not start.

    The watch waits for the worker, not for the Ended state: the drain step that clears a dead worker has shown the
    run's end (`ended`, or the watchdog's) and then refreshes readiness in the same step, which turns Ended into Ready
    when the fields changed since its last look, as they do here (set in the same call as Start). Whether the run
    finished is read from its `steps.jsonl` afterwards (`read_sends`)."""
    built = build_app(holder, setup, run_root=run_root, new_out=lambda: run_root / "app", app_focus=False)
    if not is_successful(built):
        return built.failure()
    gui = built.unwrap()
    problem: list[str] = []

    def watch() -> None:
        tab = gui.route_tab
        if tab is not None and tab.worker is None:  # armed only once Start started a worker
            gui.gui.destroy()
        else:
            gui.gui.after(WATCH_MS, watch)

    def press_start() -> None:
        try:
            tab = gui.route_tab  # looked up now: `start()` builds the tab (RTB-PF f3)
            assert tab is not None
            gui.rows.laps_var.set(str(laps))
            gui.rows.minutes_var.set("")
            gui.rows.countdown_var.set(str(APP_COUNTDOWN_S))
            tab.startRun()
            if tab.worker is None:
                problem.append(f"app run not started: {tab.status_var.get()}")
                gui.gui.destroy()
                return
        except Exception as exc:
            problem.append(f"app run not started: {type(exc).__name__}: {exc}")
            gui.gui.destroy()
            return
        gui.gui.after(WATCH_MS, watch)

    gui.gui.after(START_AFTER_MS, press_start)
    gui.start()
    return problem[0] if problem else None


def read_sends(folder: Path, mode: str, laps: int) -> Result[list[tuple[float, float]], str]:
    """(reaction_ms, waited_ms) of every `sent` event that carries both, from a run that finished all its laps (its last
    event `end` with reason `max_laps` and code 0; `stop.json` is written on every end, so it proves nothing), or the
    refusal's text."""
    path = folder / STEPS_FILE
    if not path.is_file():
        return Failure(f"{mode} run: no {STEPS_FILE} in {folder}")
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and "t_ns" in event:
            events.append(event)
    if not events or events[-1].get("ev") != "end":
        return Failure(f"{mode} run: its step log has no end event; the run did not finish")
    end = events[-1]
    if end.get("reason") != "max_laps" or end.get("code") != 0:
        return Failure(f"{mode} run ended with reason {end.get('reason')}, code {end.get('code')}: not all {laps} "
                       "laps done")
    return Success([(float(e["reaction_ms"]), float(e["waited_ms"])) for e in events
                    if e.get("ev") == "sent" and isinstance(e.get("reaction_ms"), (int, float))
                    and isinstance(e.get("waited_ms"), (int, float))])


def checked_sends(folder: Path, mode: str, laps: int) -> Result[list[tuple[float, float]], str]:
    """`read_sends`, refused also below `MIN_SENDS`, with the `--laps` that would reach it at this run's sends per lap."""
    def enough(sends: list[tuple[float, float]]) -> Result[list[tuple[float, float]], str]:
        if len(sends) >= MIN_SENDS:
            return Success(sends)
        hint = (f"run again with --laps {math.ceil(MIN_SENDS * laps / len(sends))}" if sends
                else "no send to scale from")
        return Failure(f"{mode} run: {len(sends)} sends, fewer than {MIN_SENDS}; {hint}")

    return read_sends(folder, mode, laps).bind(enough)


@dataclasses.dataclass(frozen=True)
class ModeSummary:
    sends: int
    processing_median_ms: float
    processing_p95_ms: float
    no_wait_share: float
    reaction_median_ms: float


def summarize(sends: list[tuple[float, float]]) -> ModeSummary:
    """`processing_ms = reaction_ms - waited_ms` (a no-wait send counts at its `reaction_ms`, a lower bound): its median
    and its p95 by nearest rank (the value at rank ceil(0.95 n) of the sorted list); the share of sends with no wait;
    the median `reaction_ms`."""
    processing = sorted(r - w for r, w in sends)
    rank = (95 * len(processing) + 99) // 100
    return ModeSummary(sends=len(sends), processing_median_ms=statistics.median(processing),
                       processing_p95_ms=processing[rank - 1],
                       no_wait_share=sum(1 for _r, w in sends if w == 0) / len(sends),
                       reaction_median_ms=statistics.median(r for r, _w in sends))


def verdict(cli: ModeSummary, app: ModeSummary) -> tuple[bool, list[str]]:
    """Over the threshold when any rule fires; the names of those that do."""
    fired = []
    if app.processing_median_ms - cli.processing_median_ms > MEDIAN_GAP_MS:
        fired.append("median_gap")
    if app.processing_p95_ms > P95_MAX_MS:
        fired.append("p95")
    if app.no_wait_share - cli.no_wait_share > NO_WAIT_GAP:
        fired.append("no_wait_share")
    return bool(fired), fired


def _write_timing(run_root: Path, payload: dict) -> None:
    run_root.mkdir(parents=True, exist_ok=True)
    (run_root / "timing.json").write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")


def refuse(run_root: Path, reason: str) -> int:
    print(f"No verdict: {reason}")
    _write_timing(run_root, {"over_threshold": None, "refused": reason})
    return 2


def report(run_root: Path, laps: int) -> int:
    """Read `run_root/cli` and `run_root/app`, print the table and write `timing.json`: 0 with a verdict, 2 refused."""
    summaries: dict[str, ModeSummary] = {}
    for mode in MODES:
        sends = checked_sends(run_root / mode, mode, laps)
        if not is_successful(sends):
            return refuse(run_root, sends.failure())
        summaries[mode] = summarize(sends.unwrap())
    over, fired = verdict(summaries["cli"], summaries["app"])
    print(f"{'mode':<5}{'sends':>7}{'processing_ms median':>22}{'processing_ms p95':>19}{'no-wait share':>15}"
          f"{'reaction_ms median':>20}")
    for mode, s in summaries.items():
        print(f"{mode:<5}{s.sends:>7}{s.processing_median_ms:>22.1f}{s.processing_p95_ms:>19.1f}"
              f"{s.no_wait_share:>15.1%}{s.reaction_median_ms:>20.1f}")
    print(f"over_threshold: {'true' if over else 'false'}" + (f" (fired: {', '.join(fired)})" if fired else ""))
    print("Not covered: " + "; ".join(NOT_COVERED) + ".")
    _write_timing(run_root, {"laps": laps, "modes": {m: dataclasses.asdict(s) for m, s in summaries.items()},
                             "rules": RULES, "over_threshold": over, "fired": fired, "not_covered": list(NOT_COVERED)})
    print(f"Wrote {run_root / 'timing.json'}")
    return 0


def measure(holder: FrameHolder, setup: SimSetup, run_root: Path, laps: int) -> int:
    """"cli" first; its finish and send count are checked before the window opens, so a refusal there costs no app
    run. Then "app", then the report."""
    print(f"cli run: {laps} laps in {run_root / 'cli'}")
    run_cli(holder, run_root / "cli", setup, laps=laps, minutes=None, countdown_s=APP_COUNTDOWN_S)
    cli = checked_sends(run_root / "cli", "cli", laps)
    if not is_successful(cli):
        return refuse(run_root, cli.failure())
    print(f"app run: {laps} laps in {run_root / 'app'} (a window opens and takes the keyboard)")
    problem = run_app(holder, setup, run_root, laps)
    if problem is not None:
        return refuse(run_root, problem)
    return report(run_root, laps)


def run_manual(holder: FrameHolder, setup: SimSetup, run_root: Path) -> int:
    """The sim app for Hong's section-9 check (plan H-2): the tab's own `may_walk`, a new folder per Start."""
    built = build_app(holder, setup, run_root=run_root, new_out=lambda: run_root / session.new_out().name,
                      app_focus=True)
    if not is_successful(built):
        print(built.failure())
        return 2
    gui = built.unwrap()
    print(f"Sim app open (no board, no game, no key sent); runs go to {run_root}. Close the window to end.")
    gui.start()
    return 0


class PacedFarmClock(FarmClock):
    """The farm simulator's clock at `speed` times real time."""

    def __init__(self, speed: float) -> None:
        super().__init__()  # not at `perf_counter_ns`: the simulator sets its events by the time since 0
        self._began_ns, self._began_real_ns, self._speed = self.now_ns(), time.perf_counter_ns(), speed

    def advance(self, ns: int) -> None:
        slice_ns, left = round(_SLICE_NS * self._speed), int(ns)
        while True:
            super().advance(min(left, slice_ns))
            early_ns = (self.now_ns() - self._began_ns) / self._speed - (time.perf_counter_ns() - self._began_real_ns)
            if early_ns > 0:
                time.sleep(early_ns / 1e9)
            left -= slice_ns
            if left <= 0:
                return


def farm_factory(farms: list[farm_sim.SimFarm], *, end: str | None, speed: float,
                 game_picture: np.ndarray | None) -> FarmFactory:
    """The tab's `make_farm`: `SimFarm` builds the simulated parts, and the run is the real `make_farm_session`'s, with the
    window's settings, holder, events and lines. The `may_walk` of the tab is left out (the docstring above)."""

    def make(settings: FarmSettings, shared: Any, *, on_event: Callable[[RunEvent], None],
             log: Callable[[str, bool], None], **_tab: Any) -> Result[RunSession, str]:
        def with_the_windows(sim: FarmSettings, sim_shared: Any, *, parts: Any, **sim_args: Any) -> Result[RunSession, str]:
            def hud(*args: Any, **kwargs: Any) -> Any:
                made = parts.hud(*args, **kwargs)
                made.picture = lambda: game_picture
                return made

            def tell(event: RunEvent) -> None:
                if event.kind == "ended":
                    farm.code = event.code  # what `SimFarm.go` would keep; the judge asks it
                on_event(event)

            shared.screen_period_s = sim_shared.screen_period_s
            return make_farm_session(
                dataclasses.replace(settings, profile=sim.profile, seed=sim.seed, laps=sim.laps or settings.laps), shared,
                parts=dataclasses.replace(parts, hud=hud), sigint=False, **{**sim_args, "on_event": tell, "log": log})

        minutes = settings.minutes or load_profile(settings.profile).unwrap().minutes or FARM_MINUTES
        farm = farm_sim.SimFarm(settings.map_csv, settings.profile, out=settings.out, state_dir=settings.out.parent / "farm",
                                minutes=minutes, seed=SEED, script=None if end is None else SCRIPTS[end])
        farm.clock = PacedFarmClock(speed)
        with patch.object(farm_sim, "make_farm_session", with_the_windows):  # it takes no other session as an argument
            built = farm.build()
        if not is_successful(built):
            return Failure(built.failure())
        assert farm.session is not None
        farms.append(farm)
        return Success(farm.session)

    return make


def save_window(window: Any, path: Path) -> None:
    """What the tool's own window has drawn, as a PNG: Windows draws it into a bitmap of ours, wherever the window stands
    and whatever lies over it. No pixel of the screen is read."""
    window.update()
    user32, gdi32 = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
    handle = ctypes.c_void_p
    for call in (user32.GetParent, user32.GetDC, gdi32.CreateCompatibleDC, gdi32.CreateCompatibleBitmap, gdi32.SelectObject):
        call.restype = handle
    width, height = window.winfo_width(), window.winfo_height()
    hwnd = handle(user32.GetParent(handle(window.winfo_id())))
    screen = handle(user32.GetDC(None))
    memory = handle(gdi32.CreateCompatibleDC(screen))
    bitmap = handle(gdi32.CreateCompatibleBitmap(screen, width, height))
    before = handle(gdi32.SelectObject(memory, bitmap))
    header = np.array([40, width, -height, 1 | 32 << 16, 0, 0, 0, 0, 0, 0], np.int32)  # BITMAPINFOHEADER, top row first
    pixels = np.zeros((height, width, 4), np.uint8)
    try:
        drawn = user32.PrintWindow(hwnd, memory, 3)  # the client area, as the desktop's compositor has it
        gdi32.SelectObject(memory, before)
        read = gdi32.GetDIBits(memory, bitmap, 0, height, pixels.ctypes.data_as(handle), header.ctypes.data_as(handle), 0)
    finally:
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(memory)
        user32.ReleaseDC(None, screen)
    if not drawn or read != height:
        raise OSError(f"Windows did not draw the window for {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(pixels[:, :, 2::-1]).save(path)


@dataclasses.dataclass
class FarmPlay:
    """What the window showed: each new text with its state; the numbers and the panel at the end; the state after the
    click on "I have looked at the game" ("" when there was no panel)."""
    texts: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    running_numbers: str = ""
    numbers: str = ""
    panel: str = ""
    start_with_panel: str = ""
    cut: list[int] = dataclasses.field(default_factory=list)  # the window heights at which the panel is cut off (a hidden window has no height)
    after_look: str = ""
    had_keyboard: bool = False  # by Tk's own record, which also says so while Windows gives the keys to another program
    verdicts: list[Verdict] = dataclasses.field(default_factory=list)


def play_farm(holder: Any, run_root: Path, *, end: str | None = None, minutes: float = FARM_MINUTES,
              speed: float = FARM_SPEED, pictures: Path | None = None, game_picture: np.ndarray | None = None,
              show: bool = True) -> Result[FarmPlay, str]:
    """One farm run in the window, played by the tool as Hong would: Start, hands off, and the look at the end."""
    controller = Controller(sharedInfo=holder, CSV=None, characterClass=None)
    controller.setCharacterClass(Kanna())
    loaded = controller.loadMap(FARM_MAP)
    if not is_successful(loaded):
        return Failure(f"the sim app could not load {FARM_MAP}: {loaded.failure()}")
    profile = dataclasses.replace(new_profile(CHARACTER, "simulator", 53).unwrap(), keys=FARM_KEYS, hp_key=Key.H,
                                  mp_key=Key.G)
    profiles = run_root / "profiles"
    profiles.mkdir(parents=True)
    saved = save_profile(profile, profiles / "simulator.json")
    if not is_successful(saved):
        return Failure(str(saved.failure()))
    farms: list[farm_sim.SimFarm] = []
    make_farm = farm_factory(farms, end=end, speed=speed, game_picture=game_picture)
    gui = MapleGUI(controller, holder, route_tab_factory=lambda parent, owner: RouteTab(  # pyright: ignore[reportArgumentType]
        parent, owner, make_farm=make_farm, run_root=run_root, new_out=lambda: run_root / "run", frame_checks=False,
        sends_keys=False, state_dir=run_root / "farm"))
    window = gui.gui
    window.withdraw()  # before Tk shows it for the first time, which would take the keyboard
    play, problem = FarmPlay(), []

    def shot(name: str) -> None:
        if pictures is not None:
            save_window(window, pictures / f"{name}.png")

    def story() -> Iterator[None]:
        tab = gui.route_tab
        assert tab is not None
        if show:
            for hidden_change in (True, False):  # Tk builds the frame now, hidden: with its first one it asks Windows to
                window.attributes("-toolwindow", hidden_change)  # make it the active window (tkWinWm.c 8.6.15:2317)
            window.update_idletasks()
            apply_no_activate(ctypes.WinDLL("user32"), window.winfo_id())
            window.state("normal")  # `deiconify` would ask for the keyboard
            if pictures is not None:
                window.lower()
        gui.rows.minutes_var.set(f"{minutes:g}")
        for _ in range(START_AFTER_MS // FARM_TURN_MS):
            yield
        shot("1-idle")
        window.update_idletasks()
        tab.rereadFocus = lambda files=True: None  # DES-B7, A5: this window keeps the keyboard if it has it
        tab.app_has_keyboard.clear()
        tab.startRun()
        if tab.worker is None:
            raise RuntimeError(tab.status_var.get())
        farm, taken = farms[-1], False
        tab.numbers.now_ns = farm.clock.now_ns  # the time of its news

        def look() -> None:
            now = (tab.state, tab.status_var.get())
            if not play.texts or play.texts[-1] != now:
                play.texts.append(now)
            play.had_keyboard = play.had_keyboard or window.focus_get() is not None

        while tab.worker is not None:
            look()
            if tab.state == "running" and tab.numbers.label.winfo_manager():
                play.running_numbers = tab.numbers.label.cget("text")
                if not taken and farm.clock.now_ns() > FARM_PICTURE_S[end is None] * 1e9:
                    taken = True
                    shot("2-running")
            yield
        look()
        play.numbers = tab.numbers.label.cget("text")
        play.verdicts = farm.verdicts()  # before the click, which takes the note away
        if not tab.look_panel.frame.winfo_manager():
            shot("3-ended")
            return
        play.panel = f"{tab.look_panel.frame.cget('text')}\n{tab.look_panel.text_label.cget('text')}"
        play.start_with_panel = tab.start_button.cget("state")
        for height in FARM_HEIGHTS:
            window.geometry(f"1120x{height}")
            yield
            window.update()
            if tab.look_panel.frame.winfo_height() < tab.look_panel.frame.winfo_reqheight():
                play.cut.append(height)
            shot(f"3-panel-{height}")
        window.geometry(f"1120x{FARM_HEIGHTS[0]}")
        yield
        tab.look_panel.button.invoke()
        yield
        look()
        play.after_look = tab.state
        shot("4-looked")

    def turn() -> None:
        try:
            next(told)
        except StopIteration:
            window.destroy()
        except Exception as exc:
            problem.append(f"{type(exc).__name__}: {exc}")
            window.destroy()
        else:
            window.after(FARM_TURN_MS, turn)

    told = story()
    window.after(0, turn)
    with patch.object(setup_rows, "PROFILES_DIR", profiles):  # the window reads the tool's profile, not Hong's
        gui.start()
    if not problem and not play.verdicts:
        problem.append("the window was closed before the run could be judged")
    return Failure(problem[0]) if problem else Success(play)


def run_farm(holder: Any, run_root: Path, args: argparse.Namespace) -> int:
    """`farm`: play it, then print what the window showed and what the judge says."""
    picture = None
    if args.game_picture is not None:
        picture = cv2.imdecode(np.frombuffer(args.game_picture.read_bytes(), np.uint8), cv2.IMREAD_COLOR)
    played = play_farm(holder, run_root, end=args.end, minutes=args.minutes, speed=args.speed, pictures=args.pictures,
                       game_picture=picture)
    if not is_successful(played):
        print(f"error: {played.failure()}")
        return 2
    play = played.unwrap()
    for state, text in play.texts:
        print(f"[{state}] {text}")
    print(f"numbers while it ran: {play.running_numbers}\nnumbers at the end: {play.numbers}")
    if play.panel:
        print(f"panel (Start is {play.start_with_panel}):\n{play.panel}\nstate after the click: {play.after_look}")
        if play.cut:
            print(f"the panel is cut off in a window of these heights: {play.cut}")
    print(f"Tk counted the keyboard as this window's: {'yes' if play.had_keyboard else 'no'}\nrun folder: {run_root / 'run'}")
    for verdict in play.verdicts:
        print(verdict.line())
    return int(bool(play.cut) or any(verdict.result == "FAIL" for verdict in play.verdicts))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="route_tab_sim", description="A simulator copy of the app (no board, no key, "
                                     "no game): the Route tab's timing measurement and the section-9 check.")
    modes = parser.add_subparsers(dest="mode", required=True)
    measure_parser = modes.add_parser("measure", help="the in-app timing measurement (an agent may run it, H75)")
    measure_parser.add_argument("--laps", type=int, default=MEASURE_LAPS)
    modes.add_parser("manual", help="the sim app for Hong's section-9 check")
    farm_parser = modes.add_parser("farm", help="a whole farm run in the window, played by the tool")
    farm_parser.add_argument("--end", choices=sorted(SCRIPTS), default=None, help="how it ends (default: the time limit)")
    farm_parser.add_argument("--minutes", type=float, default=FARM_MINUTES, help="simulated minutes")
    farm_parser.add_argument("--speed", type=float, default=FARM_SPEED, help="times real time")
    farm_parser.add_argument("--pictures", type=Path, default=None, help="folder for pictures of the window")
    farm_parser.add_argument("--game-picture", type=Path, default=None, help="a PNG that stands for the game's last picture")
    args = parser.parse_args(argv)
    if args.mode == "measure" and args.laps < 1:
        parser.error("--laps must be at least 1")
    if args.mode == "farm":
        if args.minutes <= 0 or args.speed <= 0:
            parser.error("--minutes and --speed must be above 0")
        plan = read_farm_file(farm_path_for(FARM_MAP, CHARACTER), CHARACTER)
        if not is_successful(plan):
            print(f"error: {plan.failure()}")
            return 2
        width, height = plan.unwrap().minimap_size
        holder = runtime.SharedFrame()
        pump = FramePump(holder, (height, width, 3))
        pump.start()
        try:
            return run_farm(holder, DATA_ROOT / session.new_out().name, args)
        finally:
            pump.stop()
    setup = load_sim()
    if not is_successful(setup):
        print(f"error: {setup.failure()}")
        return 2
    run_root = DATA_ROOT / session.new_out().name
    holder = runtime.SharedFrame()
    pump = FramePump(holder)
    pump.start()
    try:
        if args.mode == "manual":
            return run_manual(holder, setup.unwrap(), run_root)
        return measure(holder, setup.unwrap(), run_root, args.laps)
    finally:
        pump.stop()


if __name__ == "__main__":
    sys.exit(main())
