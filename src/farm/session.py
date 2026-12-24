"""`make_farm_session`: a whole farm run as one `RunSession` (DES-B2b 2.5), for the app, the command line
(`src.farm.run`), the measurements and the simulator.

It reads the files, builds the objects and binds the stop. It starts nothing, writes no file and sends no key: all of that
is `RunSession.run()`. Everybody outside `src.farm` takes the types of a farm run from here.
"""

import dataclasses
import secrets
import threading
from collections.abc import Callable
from typing import Any, Protocol

from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kit import SkillKind
from src.classes.moves import moves_for
from src.classes.table import CLASS_TABLE
from src.farm.extras import FarmConfig, FarmExtras
from src.farm.extras import FarmParts as FarmParts
from src.farm.extras import FarmSettings as FarmSettings
from src.farm.extras import MeasureParts as MeasureParts
from src.farm.farm_log import FARM_LOG, FarmLog
from src.farm.needs_look import STATE_DIR
from src.farm.plan import farm_path_for, plan_of_map, read_farm_file
from src.farm.safety import SafetyMonitor
from src.farm.status import FarmStatus as FarmStatus
from src.farm.status import Mode as Mode
from src.farm.summary import SUMMARY
from src.profile.active_kit import kit_for
from src.profile.profile import load_profile
from src.route import runtime, session
from src.route.session import FrameHolder, RunEvent, RunSession, RunSettings
from src.rune_solver.attempt_log import ATTEMPTS_FILE
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.types import SCREEN_PERIOD_S

MOST_MINUTES = threading.TIMEOUT_MAX / 60  # above it the time limit's `Timer` dies in its thread: no limit at all


class FarmFrameHolder(FrameHolder, Protocol):
    """The holder a farm run needs: `runtime.SharedFrame`, the app's `SharedInfo`."""

    screen_period_s: float | None  # seconds between two pictures of the whole game, None = off

def make_farm_session(settings: FarmSettings, shared: FarmFrameHolder, *, capture_running: bool,
                      on_event: Callable[[RunEvent], None], log: Callable[[str, bool], None],
                      plan: Callable[[MeasureParts], None] | None = None, measurement: str | None = None,
                      parts: FarmParts = FarmParts(), **session_args: Any) -> Result[RunSession, str]:
    """The run, ready for `run()`, or the sentence that says what is wrong. `capture_running`: somebody else fills
    `shared` (the app, the simulator); else the run starts the capture itself. `plan` is a measurement in place of the
    walk and `measurement` its name; it looks for no runes. `session_args` go to `RunSession` as they are."""
    loaded = load_profile(settings.profile)
    if not is_successful(loaded):
        return Failure(loaded.failure())
    profile = loaded.unwrap()
    if settings.focus is not None:
        profile = dataclasses.replace(profile, focus=settings.focus)
    data = CLASS_TABLE[profile.class_key]
    moves = moves_for(data, profile.level, profile.move_numbers)
    if not is_successful(moves):
        return Failure(moves.failure())
    kit = kit_for(data.kit, profile)
    if not is_successful(kit):
        return Failure(kit.failure())
    minutes = profile.minutes if settings.minutes is None else settings.minutes
    if minutes is not None and not 0 < minutes <= MOST_MINUTES:  # false for nan too, which a profile may hold
        return Failure(f"minutes must be above 0 and at most {MOST_MINUTES:g}, not {minutes}")
    has_attack = any(active.skill.kind is SkillKind.ATTACK for active in kit.unwrap().skills)
    if settings.unattended and plan is None and settings.laps is None and minutes is None and not has_attack:
        # without an attack the engine's NO_EXP end is off, so nothing would ever end this run
        return Failure("the profile has no attack with a key, so with nobody at the PC the run needs an end: give --laps or "
                       "--minutes, or give an attack its key in the profile")

    # its CSV is looked for beside the farm file, so one from elsewhere would check another map than the one she walks
    farm_file = farm_path_for(settings.map_csv, profile.class_key)
    if settings.farm_file.resolve() != farm_file.resolve():
        return Failure(f"the farm file of this map and class is {farm_file}")
    # only for the portals: the route is built round them
    farm_plan = (read_farm_file if farm_file.exists() else plan_of_map)(farm_file, profile.class_key)
    if not is_successful(farm_plan):
        return Failure(farm_plan.failure())
    if plan is None and farm_plan.unwrap().after_move_skill and not has_attack:
        return Failure("the profile has no attack that can be used, and on a map without farm points the bot attacks once "
                       f"after every {data.movement_skill}. Give the main attack its key in the profile and switch it on, "
                       "then start again")
    free = runtime.check_out(settings.out, (*session.OUT_FILES, ATTEMPTS_FILE, FARM_LOG, SUMMARY))
    if not is_successful(free):
        return Failure(free.failure())

    layout = load_layout(DEFAULT_LAYOUT)
    if not is_successful(layout):
        return Failure(layout.failure())
    if not capture_running:
        shared.screen_period_s = SCREEN_PERIOD_S
    if shared.screen_period_s is None:
        return Failure("the picture of the whole game is switched off, so a farm run cannot start")

    rune: Any = None
    if profile.solve_runes and plan is None:
        trips = settings.out / "runes"
        if parts.rune is not None:
            rune = parts.rune(trips)
        else:
            from src.rune_solver.run import farm_rune_extras  # here only: the import loads the solver
            rune = farm_rune_extras(trips)
        if capture_running:
            rune.use_running_capture()
    if capture_running:
        start_capture = None
    else:
        start_capture = runtime.start_capture if rune is None else rune.start_capture

    farm_log = FarmLog()
    safety = SafetyMonitor(farm_log, STATE_DIR if parts.state_dir is None else parts.state_dir)
    seed = secrets.randbits(64) if settings.seed is None else settings.seed
    extras = FarmExtras(FarmConfig(
        settings=settings, profile=profile, kit=kit.unwrap(), data=data, moves=moves.unwrap(), shared=shared,
        layout=layout.unwrap().for_class(profile.class_key), rune=rune, safety=safety, log=farm_log, plan=plan,
        measurement=measurement, parts=parts, on_event=on_event, say=log, seed=seed))
    run = RunSession(
        RunSettings(map_csv=settings.map_csv, character=profile.class_key, laps=settings.laps, minutes=minutes,
                    countdown_s=0.0 if profile.focus == "auto" else settings.countdown_s,  # "auto" waits for no click
                    seed=seed, out=settings.out, count_party=settings.count_party),
        shared, on_event=on_event, log=log, extras=extras, moves=moves.unwrap(), gate_sends=True,
        start_capture=start_capture, portals=farm_plan.unwrap().portals, make_watcher=None, **session_args)
    safety.bind(run.stop)
    extras.bind(run.stop)
    return Success(run)
