"""A whole farm run on virtual time: `make_farm_session` with the simulator's parts (DES-B2b 2.8). No board, no key, no
window, no game.

    python -m src.farm.sim.run --map <csv> --profile <file> [--minutes 30] [--seed 1] [--script <name>] [--terrain <json>]
                               [--out <new folder>]

The farm file lies beside the CSV, as for a real run. Without `--script` it judges the ordinary run (checks 0 and a to d);
with one it judges how the run ended (`SCRIPTS` in `script.py`). Exit: 0 every check passed or was not asked, 1 one failed,
2 usage or a run that could not be built. The ground is the one the walker itself reads from the map's nodes unless
`--terrain` names a file, so with the default a wrong guess of the walker about the ground does not show here.
"""

import argparse
import dataclasses
import json
import sys
import tempfile
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.table import CLASS_TABLE
from src.classes.moves import moves_for
from src.farm import run_end
from src.farm.needs_look import read_needs_look
from src.farm.plan import farm_path_for, read_farm_file
from src.farm.session import FarmParts, FarmSettings, make_farm_session
from src.farm.sim.clock import FarmClock
from src.farm.sim.judge import Facts, Verdict, judge_end, judge_ordinary, read_lines
from src.farm.sim.link import FarmLink
from src.farm.sim.rune import SimRune
from src.farm.sim.script import SCRIPTS, Script
from src.farm.sim.watches import SimHud, SimHuman, SimPlayers, SyncStop
from src.farm.sim.world import FarmParams, FarmWorld
from src.profile.active_kit import kit_for
from src.profile.profile import load_profile, save_profile
from src.route import runtime, session
from src.route.route_graph import RouteGraph
from src.route.session import RunEvent, RunSession
from src.route.sim.link import SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimPlatform, SimTerrain, SimWorld, load_terrain

SCREEN_PERIOD_S = 0.2
EDGE_PX = 4.0  # the ground goes on this far beyond the outermost node of a platform [simulator only]


def inferred_ground(rg: RouteGraph, size: tuple[int, int]) -> SimTerrain:
    """The platforms as the walker reads them from the map's nodes."""
    platforms: list[SimPlatform] = []
    for i, nodes in enumerate(rg.terrain.platforms):
        points = sorted({node.minimap_position[0]: node.minimap_position for node in nodes}.values())
        (x0, y0), (x1, y1) = points[0], points[-1]
        ends = [(max(0.0, x0 - EDGE_PX), float(y0)), *((float(x), float(y)) for x, y in points),
                (min(size[0] - 1.0, x1 + EDGE_PX), float(y1))]
        platforms.append(SimPlatform(f"p{i}", True, tuple(dict(ends).items())))
    return SimTerrain(size, tuple(platforms))


class SimFarm:
    """One simulated farm run: `build`, then `go` once. The fields are what a script changes and the judge reads."""

    def __init__(self, map_csv: Path, profile: Path, *, out: Path, state_dir: Path, minutes: float = 30.0, seed: int = 1,
                 script: Script | None = None, terrain: Path | None = None, params: FarmParams = FarmParams(),
                 noise: NoiseConfig = NoiseConfig()) -> None:
        self.map_csv, self.profile_file, self.out, self.state_dir = map_csv, profile, out, state_dir
        self.minutes, self.seed, self.script = minutes, seed, script
        self.terrain, self.params, self.noise = terrain, params, noise
        self.rng = np.random.default_rng([seed, 1])  # the script's
        self.clock = FarmClock()
        self.huds: list[SimHud] = []
        self.lines: list[str] = []
        self.events: list[RunEvent] = []
        self.stops: list[SyncStop] = []
        self.session: RunSession | None = None
        self.code: int | None = None

    def build(self) -> Result["SimFarm", str]:
        loaded = load_profile(self.profile_file)
        if not is_successful(loaded):
            return Failure(loaded.failure())
        profile = loaded.unwrap()
        if self.script is not None:
            if self.script.potions and profile.hp_key is None:
                return Failure("this script needs a profile with an HP key")
            profile = dataclasses.replace(profile, **{
                name: {**profile.rune, **value} if name == "rune" else value for name, value in self.script.profile.items()})
            self.state_dir.mkdir(parents=True, exist_ok=True)
            self.profile_file = self.state_dir / f"{profile.name}.json"
            if not is_successful(saved := save_profile(profile, self.profile_file)):
                return Failure(str(saved.failure()))
        data = CLASS_TABLE[profile.class_key]
        farm_file = farm_path_for(self.map_csv, profile.class_key)
        plan, kit = read_farm_file(farm_file, profile.class_key), kit_for(data.kit, profile)
        moves = moves_for(data, profile.level, profile.move_numbers)
        for part in (plan, kit, moves):
            if not is_successful(part):
                return Failure(str(part.failure()))
        self.plan, self.kit = plan.unwrap(), kit.unwrap()

        route = session._load_route(self.map_csv, data.character(), moves.unwrap(), self.plan.portals)
        if not is_successful(route):
            return Failure(str(route.failure()))
        rg = route.unwrap()[0]
        ground: Result[SimTerrain, str] = (Success(inferred_ground(rg, self.plan.minimap_size)) if self.terrain is None
                                           else load_terrain(self.terrain))
        if not is_successful(ground):
            return Failure(ground.failure())
        x, y = self.plan.stops[0].pos
        if (under := ground.unwrap().surface_below(x, y - 3)) is None:
            return Failure(f"there is no ground under the first stop {(x, y)}")
        rngs = [np.random.default_rng([self.seed, 2 + i]) for i in range(2)]
        sim = SimWorld(ground.unwrap(), rg.reach_h, rg.reach_v, SimParams(), self.noise, rngs[0], (float(x), under[1]),
                       reach_down=rg.down_px)
        self.world = FarmWorld(sim, self.clock, self.plan, self.kit, hp_key=profile.hp_key, mp_key=profile.mp_key,
                               params=self.params)
        self.link = FarmLink(self.world, self.clock, profile.move_keys)
        self.rune = SimRune(self.world)

        shared: Any = runtime.SharedFrame()
        width, height = self.plan.minimap_size
        shared.minimap_frame = np.zeros((height, width, 3), np.uint8)
        shared.screen_period_s = SCREEN_PERIOD_S
        made = make_farm_session(
            FarmSettings(profile=self.profile_file, map_csv=self.map_csv, farm_file=farm_file, out=self.out,
                         laps=None if self.script is None else self.script.laps, minutes=None, countdown_s=0.0,
                         seed=self.seed, unattended=False, looked_at=None),
            shared, capture_running=True, on_event=self.events.append, log=lambda text, error: self.lines.append(text),
            parts=FarmParts(hud=self._hud, players=partial(SimPlayers, self.world, self.clock),
                            human=partial(SimHuman, self.world, self.clock, self.link), rune=lambda trips: self.rune,
                            idle_seconds=lambda: 700.0, state_dir=self.state_dir),
            use_stimulus=False, make_link=lambda: self.link, make_clock=lambda: self.clock, make_stop=self._stop_control,
            sleep=self.clock.sleep, wait_first_frame=lambda shared, timeout_s: Success(None),
            make_positions=lambda shared: SimPositionSource(sim, self.clock, self.noise.miss_p, rngs[1]))
        if not is_successful(made):
            return Failure(made.failure())
        self.session = made.unwrap()
        self.at(self.minutes * 60, lambda: self.stop("timer"))
        if self.script is not None:
            self.script.start(self)
        return Success(self)

    def _hud(self, *args: Any, **kwargs: Any) -> SimHud:
        self.huds.append(SimHud(self.world, self.clock, *args, **kwargs))
        return self.huds[-1]

    def _stop_control(self, *args: Any, **kwargs: Any) -> SyncStop:
        self.stops.append(SyncStop(self.clock, *args, **kwargs))
        return self.stops[-1]

    def at(self, seconds: float, call: Any) -> None:
        self.clock.at(round(seconds * 1e9), call)

    def stop(self, source: str) -> None:
        assert self.session is not None
        self.session.stop(source)

    def go(self) -> int:
        assert self.session is not None
        with patch.object(run_end, "play_end_sound", lambda: None), patch("src.farm.start.play_end_sound", lambda: None):
            self.code = self.session.run()
        return self.code

    def facts(self) -> Facts:
        assert self.code is not None
        stop_file = self.out / "stop.json"
        return Facts(
            code=self.code, stop=json.loads(stop_file.read_text(encoding="utf-8")) if stop_file.exists() else {},
            records=read_lines(self.out / "farm.jsonl"), legs=read_lines(self.out / "legs.jsonl"),
            laps=read_lines(self.out / "laps.jsonl"), note=read_needs_look(self.state_dir) is not None, plan=self.plan,
            kit=self.kit, casts=self.world.casts, lost=self.link.lost, sent=self.link.sent,
            first_move_ns=self.world.first_move_ns, trigger_ns=self.stops[0].trigger_ns if self.stops else None,
            end_ns=self.clock.now_ns(), asked_ns=round(self.minutes * 60e9))

    def verdicts(self) -> list[Verdict]:
        facts = self.facts()
        if self.script is None:
            return judge_ordinary(facts)
        return [judge_end(facts, self.script.end), *(judge(facts) for judge in self.script.also)]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.sim.run", description="A whole farm run on virtual time.")
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--profile", type=Path, required=True)
    parser.add_argument("--minutes", type=float, default=None, help="simulated minutes (30, or the script's own)")
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--script", choices=sorted(SCRIPTS), default=None)
    parser.add_argument("--terrain", type=Path, default=None)
    parser.add_argument("--out", type=Path, default=None, help="a new folder (default: one in the temp folder)")
    args = parser.parse_args(argv)
    if args.minutes is not None and args.minutes <= 0:
        parser.error("--minutes must be more than 0")
    script = None if args.script is None else SCRIPTS[args.script]
    minutes = args.minutes if args.minutes is not None else 30.0 if script is None else script.minutes
    place = Path(tempfile.mkdtemp(prefix="farm-sim-"))  # the note and the changed profile stay out of the real folder
    built = SimFarm(args.map, args.profile, out=place / "run" if args.out is None else args.out, state_dir=place / "state",
                    minutes=minutes, seed=args.seed, script=script, terrain=args.terrain).build()
    if not is_successful(built):
        print(f"error: {built.failure()}", file=sys.stderr)
        return 2
    farm = built.unwrap()
    farm.go()
    verdicts = farm.verdicts()
    for verdict in verdicts:
        print(verdict.line())
    print(f"run folder: {farm.out}")
    return int(any(verdict.result == "FAIL" for verdict in verdicts))


if __name__ == "__main__":
    sys.exit(main())
