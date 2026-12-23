"""Simulator evaluation (plan task B14, contract C11): walk the route in the simulated world and judge the run against
spec B's targets.

`run_sim` loads a map, builds the route graph and walks `laps` laps of the rotation with a real `RouteWalker` and a
real `InputLayer` on a `SimLink` into a `SimWorld`, all under one virtual `SimClock`. Its `SimReport` counts the leg
outcomes, the stalls, the named known-case legs, the recovery from injected errors and the moves. `judge` turns a
report into six pass/fail checks, and `main` is the CLI:

    python -m src.route.sim.run --laps N --seed S [--map CSV] [--terrain JSON | --real-ground] [--out DIR]
        [--known-case X1,Y1:X2,Y2]... [--min-single-error-legs K] [--class kanna]

`--real-ground` runs Fossil Foundry 2 on the ground the live runs showed (`REAL_GROUND_TERRAIN`), with the dot 3 px
above the foot, the live teleport length, mob knockback and rope grabs (`REAL_GROUND_SIM`, `REAL_GROUND_NOISE`). It is
for the FF2 map only: `--terrain` or another `--map` with it is a usage error (exit 2).

With `out_dir` (`--out`) the run writes `legs.jsonl` and `laps.jsonl` (the leg log), `map.csv`, `map_used.csv` (the
nodes of the run's graph) and `steps.jsonl` (the
step log of the route view, plan task RV-3): `steps.jsonl` is the run header, the walker's events and a last `end`
event. `observer` gives the same events to a caller that wants them without a folder.

The code is in three modules (CLEAN222-W1-2): this one keeps the map loading, the node-offset copy, the out folder,
`run_sim` and the CLI; `sim/recovery.py` holds the recovery metric (the noise-off replays, `_recovery`) and the seeding
`_rngs`; `sim/report.py` holds `SimReport`, `Check` and `judge`. `SimReport` and `judge` are imported here, so
`src.route.sim.run.SimReport` and `.judge` still work.

Where the plan is silent (the recovery and report rules are in those modules' docstrings):
- The marks of the map's rope file (`read_ropes(rope_file_for(map_csv))`, none when there is no file; a bad file is the
  run's `Failure`) go to the world and to the recovery replays' worlds, read from the `--map` file itself: the node-offset
  copy shifts nodes only, so the marks stay where they were measured. `rope_grabs` counts the world's grabs. The run's
  walker and the replays' walkers also get them, as `RopeZones.build(ropes, params)`, so each gets off a rope it grabbed
  (H88, H93): a drop in a noise-off world grabs one too, the live mechanic and not noise (ROPE156-FR M6).
- With node offsets the original CSV is loaded first (it gives the unshifted rotation positions), then one offset is
  drawn per CSV data row, in file order, before the world's first draw.
- The CSV parser's progress prints during `loadMap` are swallowed, so the CLI prints only the report and the checks.
- The CLI's `--map` and `--terrain` defaults are anchored at the repo root, so it runs from any directory; a
  `run_sim` Failure is printed to stderr and exits 2.
- With `--out` the run also writes `steps.jsonl` and `map.csv`; `--out` into a folder that already has `steps.jsonl`
  fails, before any file in the folder is touched (RV3-D3 A).
- `observer` and `out_dir` together are a `Failure` before anything runs: one source of events per run (plan choice 6).
- `map.csv` is the CSV the route graph was built from: the `--map` file's bytes, or with node offsets the shifted copy's
  bytes, read inside `_load_shifted_agent`'s temporary folder (a second write would draw from the world's generator
  again). Only the run's own walker gets the observer, not the recovery replays.
- The run header has source `sim`, clock `sim_ns`, no `git_head`, `wall_ns` or `perf_ns` (virtual time has no wall-clock
  anchor), the `CLASS_TABLE` key of the character's type as `class` (a type with no key is a `Failure`, before any file is
  made), `dataclasses.asdict(params)` and the positions of the rotation as the run uses it (shifted with node offsets).
- The `end` event has the run summary's reason, or null when `run` raised or returned a `Failure`, and a null code. It
  and `close` go to the step log that `out_dir` created, never to a passed `observer`, on the calling thread right after
  `run` returns (an event racing `close` would be dropped); a `close` `Failure` is printed to stderr, not returned.
"""

import argparse
import contextlib
import csv
import hashlib
import io
import sys
import tempfile
from collections.abc import Iterable, Sequence
from dataclasses import asdict, fields
from pathlib import Path

import numpy as np
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.classes import CharacterClass, Kanna
from src.classes.table import CLASS_TABLE, class_data_of
from src.controller.controller import BuildOutcome, MapleAgent
from src.controller.map_format import HEADER, MAP_USED, is_comment, pos_from_cell, write_used_map
from src.controller.node import Node
from src.controller.rope_file import read_ropes, rope_file_for
from src.input.input_layer import InputLayer
from src.input.protocol import Key
from src.input.timing import TimingModel
from src.route.leg_check import check_legs
from src.route.leg_log import JsonlLegLog, LegOutcome, MemorySink
from src.route.outline_notes import drawn_platforms, fill_numbers, leg_notes, platform_notes
from src.route.params import MovementParams, params_of, validate, vertical_reach_px
from src.route.planner import MoveKind
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.recovery import _LEG_TIMEOUT_S, _MarkingSink, _recovery, _rngs
from src.route.sim.report import (
    SimReport,
    _drop_only_edges_used,
    _known_cases,
    _moves_missing,
    _teleport_down_needed,
    judge,
)
from src.route.sim.world import InjectedError, NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.step_log import MAP_COPY, STEPS_FILE, RunHeader, StepLog
from src.route.walker import RouteWalker, RunSummary, StepObserver, WalkerConfig

_START_RISE_PX = 3            # the world starts on the surface at or below the first node's y minus this
_REPO = Path(__file__).resolve().parents[3]

# The `--real-ground` preset (off-graph fix plan, Task 3, OFFP141): Fossil Foundry 2 as the live runs showed it.
REAL_GROUND_TERRAIN = _REPO / "tests" / "fixtures" / "ff2_real_ground.json"
# The dot's centre is 6 px above the ground and the map's nodes sit 3 px above it (Hong's QB213), so the dot reads 3 px
# above the node line. Live sideways teleports went exactly the character's reach, so no extra: the recorded frames show
# 64 flat sideways jumps, median 19.0 (workspace `notes/q-20261113-153031-26c9-qa-answer.md`, Q1). The median of
# `ff2_live_reads.json` is higher only because those are the walker's planned-to-planned reads, which the picture delay
# inflates. `test_preset_teleport_matches_the_recordings` pins the 0.0. (No bare reach number here:
# `test_run_module_writes_no_teleport_reach_and_no_map_position`.)
REAL_GROUND_SIM = SimParams(dot_above_foot_px=3, side_teleport_extra_px=0.0)
# Mob knockback and rope grabs are on: a teleport down over a rope's column grabs it 1 time in 5 (the marks of the map's
# rope file, H88; the walker gets off it, H93). The other noise stays at its defaults.
REAL_GROUND_NOISE = NoiseConfig(knockback_p=0.02, rope_grab_p=0.2)


def _load_agent(csv_path: Path, character: CharacterClass, params: MovementParams,
                complete_outline: bool = True) -> Result[MapleAgent, str]:
    reach, row_rule = fill_numbers(params, character)
    agent = MapleAgent(characterClass=character, vertical_reach_px=vertical_reach_px(params), reach=reach,
                       row_rule=row_rule, complete_outline=complete_outline)
    with contextlib.redirect_stdout(io.StringIO()):
        loaded = agent.loadMap(csv_path)
    if not is_successful(loaded):
        return Failure(f"cannot load map {csv_path}: {loaded.failure()}")
    if loaded.unwrap() is not BuildOutcome.BUILT:
        return Failure(f"map {csv_path} loaded but no graph was built: {loaded.unwrap().name}")
    return Success(agent)


def _write_offset_csv(src: Path, dst: Path, k: int, rng: np.random.Generator) -> None:
    """Copy `src` to `dst` with each node's y shifted by `rng.integers(-k, k + 1)`, in file order. The `#` lines
    (metadata such as `# minimap_size=...`) are copied unchanged, ahead of the header. `src` has already passed
    `loadMap`, so every position parses."""
    pos_field = HEADER[1]   # "pos_in_minimap"
    with open(src, newline="") as f:
        lines = f.read().splitlines()
    comments = [line for line in lines if is_comment(line)]
    reader = csv.DictReader(line for line in lines if not is_comment(line))
    fieldnames = reader.fieldnames
    rows = list(reader)
    with open(dst, "w", newline="") as f:
        for line in comments:
            f.write(line + "\n")
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        for row in rows:
            x, y = pos_from_cell(row[pos_field])
            row[pos_field] = str((x, y + int(rng.integers(-k, k + 1))))
            writer.writerow(row)


def _load_shifted_agent(map_csv: Path, character: CharacterClass, params: MovementParams, k: int,
                        rng: np.random.Generator) -> Result[tuple[MapleAgent, bytes], str]:
    """`_load_agent` on a temporary copy of the CSV with each node's y shifted by up to `k`, and the copy's bytes (read
    before the temporary folder goes). A temp-dir or file I/O error is a `Failure`."""
    try:
        with tempfile.TemporaryDirectory() as tmp:
            shifted = Path(tmp) / map_csv.name
            _write_offset_csv(map_csv, shifted, k, rng)
            # not filled: each node has its own offset and the copy has no rope file (OUTLINE spec 1)
            loaded = _load_agent(shifted, character, params, complete_outline=False)
            csv_bytes = shifted.read_bytes()
    except OSError as err:
        return Failure(f"cannot read or write the node-offset copy of {map_csv}: {err}")
    if not is_successful(loaded):
        return Failure(f"with node offsets: {loaded.failure()}")
    return Success((loaded.unwrap(), csv_bytes))


def _run_header(character: CharacterClass, params: MovementParams, rotation: Sequence[Node],
                map_bytes: bytes) -> Result[RunHeader, str]:
    """The `steps.jsonl` header of a simulator run (plan choice 5)."""
    data = class_data_of(character)
    if data is None:
        return Failure(f"the run header needs a character class key, and {type(character).__name__} has none")
    return Success(RunHeader(
        source="sim", clock="sim_ns", map=MAP_COPY, map_sha256=hashlib.sha256(map_bytes).hexdigest(),
        character=data.key, params=asdict(params), rotation=tuple(node.minimap_position for node in rotation),
        git_head=None, wall_ns=None, perf_ns=None,
    ))


def _open_out_dir(out_dir: Path, map_csv: Path, shifted_bytes: bytes | None, character: CharacterClass,
                  params: MovementParams, rotation: Sequence[Node],
                  nodes: Iterable[Node]) -> Result[tuple[JsonlLegLog, StepLog], str]:
    """Open the `--out` folder: a folder that already has `steps.jsonl` is refused before any file in it is touched,
    then the leg log is opened, `map.csv` and `map_used.csv` (`nodes`) are written and the step log is started (its exclusive open of `steps.jsonl`
    is the backstop of the check). On a `Failure` nothing stays open."""
    try:
        map_bytes = map_csv.read_bytes() if shifted_bytes is None else shifted_bytes
    except OSError as err:
        return Failure(f"cannot read map {map_csv}: {err}")
    header = _run_header(character, params, rotation, map_bytes)
    if not is_successful(header):
        return Failure(header.failure())
    steps = out_dir / STEPS_FILE
    if steps.exists():
        return Failure(f"{steps} already exists: use a new --out")
    opened = JsonlLegLog.open(out_dir, fsync=False)
    if not is_successful(opened):
        return Failure(opened.failure())
    log = opened.unwrap()
    try:
        (out_dir / MAP_COPY).write_bytes(map_bytes)
    except OSError as err:
        log.close()
        return Failure(f"cannot write {out_dir / MAP_COPY}: {err}")
    try:
        write_used_map(out_dir / MAP_USED, nodes)
    except OSError as err:
        log.close()
        return Failure(f"cannot write {out_dir / MAP_USED}: {err}")
    step_log = StepLog()
    started = step_log.start(out_dir, header.unwrap())
    if not is_successful(started):
        log.close()
        return Failure(started.failure())
    return Success((log, step_log))


def _end_step_log(step_log: StepLog, t_ns: int, ran: Result[RunSummary, str]) -> None:
    """Put the `end` event (the run summary's reason; None when `run` raised or returned a `Failure`) and close the
    step log. A close `Failure` is printed, not returned: the report is still good."""
    reason = ran.unwrap().reason if is_successful(ran) else None
    step_log.end(t_ns, reason, None)
    closed = step_log.close()
    if not is_successful(closed):
        print(f"step log close failed: {closed.failure()}", file=sys.stderr)


def run_sim(map_csv: Path, terrain: Path, laps: int, seed: int, noise: NoiseConfig = NoiseConfig(),
            sim_params: SimParams = SimParams(), params: MovementParams | None = None,
            out_dir: Path | None = None,
            known_cases: Sequence[tuple[tuple[int, int], tuple[int, int]]] = (),
            character: CharacterClass | None = None, observer: StepObserver | None = None) -> Result[SimReport, str]:
    """Walk `laps` laps of the map's rotation in the simulated world and report on them (`character` None ->
    `Kanna()`, `params` None -> its class's). `Failure` when the params, terrain or map do not load, the map has no
    rotation, `out_dir` already has a `steps.jsonl`, or both `observer` and `out_dir` are given."""
    if observer is not None and out_dir is not None:
        return Failure("give observer or out_dir, not both")
    character = Kanna() if character is None else character
    checked = params_of(character) if params is None else validate(params)
    if not is_successful(checked):
        return Failure(f"bad movement params: {checked.failure()}")
    params = checked.unwrap()
    rng_timing, rng_planner, rng_world, rng_positions = _rngs(seed)

    terrain_loaded = load_terrain(terrain)
    if not is_successful(terrain_loaded):
        return Failure(terrain_loaded.failure())
    sim_terrain = terrain_loaded.unwrap()
    ropes_read = read_ropes(rope_file_for(Path(map_csv)))
    if not is_successful(ropes_read):
        return Failure(ropes_read.failure())
    ropes = ropes_read.unwrap().ropes

    loaded = _load_agent(Path(map_csv), character, params)
    if not is_successful(loaded):
        return Failure(loaded.failure())
    agent = loaded.unwrap()
    csv_rotation = tuple(node.minimap_position for node in agent.map_rotation_order)
    if not csv_rotation:
        return Failure(f"map {map_csv} has no blue node: the rotation is empty")
    shifted_bytes: bytes | None = None
    if noise.node_offset_px > 0:
        shifted_loaded = _load_shifted_agent(Path(map_csv), character, params, noise.node_offset_px, rng_world)
        if not is_successful(shifted_loaded):
            return Failure(shifted_loaded.failure())
        agent, shifted_bytes = shifted_loaded.unwrap()

    built = RouteGraph.build(agent.pathGraph, params)
    if not is_successful(built):
        return Failure(built.failure())
    rg = built.unwrap()
    rotation = tuple(agent.map_rotation_order)
    legs_without_way = [(leg.from_stop, leg.to_stop) for leg in check_legs(rg, rotation, type(character).__name__)]
    platforms = drawn_platforms(agent.completion, list(agent.outlined_nodes.values()))
    name = type(character).__name__
    for note in (*leg_notes(rg, rotation, legs_without_way, platforms, name),
                 *platform_notes(rg, rotation, platforms, name)):
        print(f"note: {note.text}", file=sys.stderr)  # spec 2 F5; a map the class can walk all of has none

    x0, y0 = csv_rotation[0]
    surface = sim_terrain.surface_below(x0, y0 - _START_RISE_PX)
    if surface is None:
        return Failure(f"no terrain surface at or below the first rotation node {csv_rotation[0]}")
    start = (float(x0), surface[1])

    world = SimWorld(sim_terrain, rg.reach_h, rg.reach_v, sim_params, noise, rng_world, start, ropes,
                     reach_down=rg.down_px)
    clock = SimClock()
    layer = InputLayer(SimLink(world, clock, sim_params), TimingModel(rng_timing))
    positions = SimPositionSource(world, clock, noise.miss_p, rng_positions)
    log: JsonlLegLog | None = None
    step_log: StepLog | None = None
    if out_dir is not None:
        opened = _open_out_dir(Path(out_dir), Path(map_csv), shifted_bytes, character, params, rotation,
                               agent.node_map.values())
        if not is_successful(opened):
            return Failure(opened.failure())
        log, step_log = opened.unwrap()
    sink = _MarkingSink(MemorySink() if log is None else log, world)
    config = WalkerConfig(use_stimulus=False, leg_timeout_s=_LEG_TIMEOUT_S, max_laps=laps,
                          failed_legs_stop=3)  # H153: as session.FAILED_LEGS_STOP
    walker = RouteWalker(rg, rotation, layer, positions, clock, sink, rng_planner, config,
                         observer=observer if step_log is None else step_log,
                         ropes=RopeZones.build(ropes, params))
    began_ns = clock.now_ns()
    ran: Result[RunSummary, str] = Failure("the run raised")  # what the finally sees if `run` raises
    try:
        ran = walker.run()
    finally:
        try:
            if step_log is not None:
                _end_step_log(step_log, clock.now_ns(), ran)
        finally:
            if log is not None:
                log.close()
    if not is_successful(ran):
        return Failure(ran.failure())
    summary = ran.unwrap()
    sim_seconds = (clock.now_ns() - began_ns) / 1e9

    recovery = _recovery(rg, rotation, sim_terrain, sim_params, sink, world.effects, start, ropes)
    legs = sink.legs
    entries = [m for rec in legs for m in rec.moves]
    lap_seconds = [(lap.end_ns - lap.start_ns) / 1e9 for lap in sink.laps]
    return Success(SimReport(
        laps_requested=laps,
        laps_completed=summary.laps_completed,
        legs=summary.legs,
        legs_reached=sum(rec.outcome == LegOutcome.REACHED for rec in legs),
        stalls=sum(rec.stalls for rec in legs),
        timeouts=sum(rec.outcome == LegOutcome.TIMED_OUT for rec in legs),
        link_down=sum(rec.outcome == LegOutcome.LINK_DOWN for rec in legs),
        known_cases=_known_cases(legs, csv_rotation, known_cases),
        single_error_legs=recovery.single,
        single_error_within_bound=recovery.single_within,
        multi_error_legs=recovery.multi,
        multi_error_within_bound=recovery.multi_within,
        moves=len(entries),
        no_ops=sum(InjectedError.NO_OP in e.injected for e in world.effects),
        drops=sum(m.kind == MoveKind.DROP for m in entries),
        teleport_downs=sum(m.kind == MoveKind.TELEPORT and m.direction == Key.DOWN.name for m in entries),
        sim_seconds=sim_seconds,
        mean_lap_s=sum(lap_seconds) / len(lap_seconds) if lap_seconds else 0.0,
        knockbacks=sum(InjectedError.KNOCKBACK in e.injected for e in world.effects),
        off_map=sum(rec.outcome == LegOutcome.OFF_MAP for rec in legs),
        drop_only_edges=_drop_only_edges_used(rg, rotation),
        rope_grabs=world.rope_grabs,
        jump_offs=sum(m.kind == MoveKind.JUMP_OFF for m in entries),
        teleport_down_needed=_teleport_down_needed(rg, rotation),
        moves_missing=_moves_missing(rg, rotation, entries),
    ))


def _known_case(text: str) -> tuple[tuple[int, int], tuple[int, int]]:
    """argparse type for X1,Y1:X2,Y2."""
    try:
        a, b = text.split(":")
        (x1, y1), (x2, y2) = (tuple(int(v) for v in part.split(",")) for part in (a, b))
    except ValueError:
        raise argparse.ArgumentTypeError(f"expected X1,Y1:X2,Y2, got {text!r}") from None
    return (x1, y1), (x2, y2)


def main(argv: list[str] | None = None) -> int:
    fixtures = _REPO / "tests" / "fixtures"
    parser = argparse.ArgumentParser(prog="python -m src.route.sim.run",
                                     description="Walk the route in the simulated world and judge the run.")
    parser.add_argument("--laps", type=int, required=True)
    parser.add_argument("--seed", type=int, required=True)
    ff2_map = fixtures / "fossil_foundry_2.csv"
    parser.add_argument("--map", type=Path, default=ff2_map)
    parser.add_argument("--terrain", type=Path, default=None,
                        help="terrain JSON (default: tests/fixtures/ff2_terrain.json)")
    parser.add_argument("--real-ground", action="store_true",
                        help="Fossil Foundry 2 on its real ground, with the dot offset, the live teleport length "
                             "and mob knockback (FF2 only: not with --terrain or another --map)")
    parser.add_argument("--out", type=Path, default=None,
                        help="write legs.jsonl, laps.jsonl, steps.jsonl, map.csv and map_used.csv here "
                             "(a folder that has steps.jsonl is refused)")
    parser.add_argument("--known-case", type=_known_case, action="append", metavar="X1,Y1:X2,Y2",
                        help="a rotation leg that must be reached in every lap (repeatable)")
    parser.add_argument("--min-single-error-legs", type=int, default=100)
    parser.add_argument("--class", dest="character", choices=sorted(CLASS_TABLE), default="kanna")
    args = parser.parse_args(argv)

    if args.real_ground:
        if args.terrain is not None:
            parser.error("--real-ground brings its own terrain: do not give --terrain")
        if args.map.resolve() != ff2_map.resolve():
            parser.error(
                "--real-ground is for Fossil Foundry 2 only: drop --map or name tests/fixtures/fossil_foundry_2.csv")
        terrain, noise, sim_params = REAL_GROUND_TERRAIN, REAL_GROUND_NOISE, REAL_GROUND_SIM
    else:
        terrain = fixtures / "ff2_terrain.json" if args.terrain is None else args.terrain
        noise, sim_params = NoiseConfig(), SimParams()
    result = run_sim(args.map, terrain, args.laps, args.seed, noise=noise, sim_params=sim_params, out_dir=args.out,
                     known_cases=args.known_case or (), character=CLASS_TABLE[args.character].character())
    if not is_successful(result):
        print(f"error: {result.failure()}", file=sys.stderr)
        return 2
    report = result.unwrap()
    for f in fields(report):
        if f.repr:  # the two that only the `abilities` line shows stay out, as out of the repr
            print(f"{f.name}: {getattr(report, f.name)}")
    checks = judge(report, args.min_single_error_legs)
    for check in checks:
        print(f"{'PASS' if check.ok else 'FAIL'} {check.name}: {check.detail}")
    return 0 if all(check.ok for check in checks) else 1


if __name__ == "__main__":
    sys.exit(main())
