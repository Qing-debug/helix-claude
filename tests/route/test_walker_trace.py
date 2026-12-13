"""Every call the walker makes, in order, on the simulator's legs (cleanup piece W1-7, R20; Hong's H140 and H141).

W1-7 splits `RouteWalker.walk_leg` into private helpers inside walker.py, extract-method only. This test was written
and its digests first pinned on the code before the split (f65ab67), so they showed the split changed no call. They
were re-taken at LEG239-L2b and again at LEG240-L2bF for H153 (the simulator's legs are 20 s and its run stops after 3
failed legs in a row), as the comment above `_PINS` tells. Each scenario runs
`run_sim` with recording fakes around what every walker gets (the run's walker and each recovery replay's, built through
`sim_run.RouteWalker` and `sim_recovery.RouteWalker`): the clock (each `now_ns` and the value it gave, each `sleep` and
its seconds), the position source (each read and its result), the rope zones (each `at` and `mark`), the `SimLink` under
the `InputLayer` (each `play` with its steps and result, each `release_all` on the walker's thread), the observer (each
V2 call and its arguments), `log` (each line), `wait_frame` (each timeout), the leg sink (each record written), each
`walk_leg` record and `run` result with the planner rng's state after it, and the walker module's own calls of
`next_move`, `attach`, `attach_standing`, `rope_move` and `execute` (patched where the walker uses them, tests/CLAUDE.md).
The `SimReport` closes the trace. A trace that differs in any call, argument, result or order changes its digest. On a
mismatch the trace is written to pytest's tmp_path; run this file on the old commit with `HELIX_TRACE_DIR=<folder>` set
to get the old traces, then diff the two.

The scenarios: seed 1 and seed 2 on Fossil Foundry 2 (seed 1 with and without an observer), seed 2 on its real ground
(the root CLAUDE.md smoke, with the rope file's marks), seed 1 with many no-ops and rope grabs (the rope rule) and a
`wait_frame` waiter, seed 2 with faults (an observer that raises once, stale reads, a refused send, a lost link), reads
held still where the map places them through the first 20 s try of one leg (a stall, a leg timeout, the retry at the
same stop and the leg then reached) and, later, just off a platform (the still rule's snap, `attach_standing`), with
three injected "no path" plans (the third in a recovery replay), the same held reads held from read 100 on
(`unreached_seed1`: the leg fails 3 times in a row and the run ends `unreached`, the failed-leg stop), a read far
off the map (`off_map`), and a stop seen at each of the loop's three stop checks.
"""

import hashlib
import itertools
import os
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

import src.route.sim.recovery as sim_recovery
import src.route.sim.run as sim_run
import src.route.walker as walker_module
from src.input.link import InputError, SendReport
from src.input.protocol import Step
from src.route.leg_log import LapRecord, LegRecord, LegSink
from src.route.ports import STALE, Clock, PositionSource
from src.route.ropes import RopeZones
from src.route.sim.link import SimLink
from src.route.sim.run import REAL_GROUND_NOISE, REAL_GROUND_SIM, run_sim
from src.route.sim.world import NoiseConfig, SimParams
from src.route.walker import RouteWalker, RunSummary

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
CSV = FIXTURES / "fossil_foundry_2.csv"          # with fossil_foundry_2.ropes.json beside it
DEFAULT_TERRAIN = FIXTURES / "ff2_terrain.json"
REAL_TERRAIN = FIXTURES / "ff2_real_ground.json"


def _plain(value: object) -> str:
    """A stable text for a traced value: a `Result` as its side and its value, anything else as its repr. Nothing
    traced holds a `Node` (its repr would carry its uuid)."""
    if isinstance(value, Result):
        side = "Success" if is_successful(value) else "Failure"
        inner = value.unwrap() if is_successful(value) else value.failure()
        return f"{side}({_plain(inner)})"
    if isinstance(value, tuple):
        return "(" + ", ".join(_plain(v) for v in value) + ")"
    return repr(value)


class _Trace:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def add(self, who: str, what: str, *args: object) -> None:
        self.lines.append(" ".join((who, what, *(_plain(a) for a in args))))


@dataclass(frozen=True)
class _Case:
    terrain: Path = DEFAULT_TERRAIN
    laps: int = 20
    seed: int = 1
    noise: NoiseConfig = NoiseConfig()
    sim_params: SimParams = SimParams()
    observer: bool = True
    observer_fails_at: int = 0          # the observer's Nth call raises (after it is recorded)
    stop_on: tuple[str, int] = ("", 0)  # ("sent", N): the run walker's `stop_now` in the observer's Nth `sent` call;
    #                                     ("next_move", N): in the Nth `next_move` that returns a move
    waiter: bool = False                # every walker gets a `wait_frame` that sleeps the timeout on the sim clock
    stale_every: int = 0                # every Nth read of the run walker is STALE and the source is not asked
    held_reads: tuple[tuple[int, int, tuple[int, int]], ...] = ()  # (first, last, pos): those reads of the run walker
    #                                     (counting from 1) give pos and the source is not asked
    no_path_at: tuple[int, ...] = ()    # those `next_move` calls (counting from 1) return Failure("no path (test)")
    link_faults: tuple[tuple[int, InputError], ...] = ()  # (N, error): the run's link fails its Nth play


_SCENARIOS = {
    "ff2_seed1": _Case(),
    "ff2_seed1_no_observer": _Case(observer=False),
    "real_ground_seed2": _Case(REAL_TERRAIN, seed=2, noise=REAL_GROUND_NOISE, sim_params=REAL_GROUND_SIM),
    "ropes_seed1_waiter": _Case(laps=10, noise=NoiseConfig(no_op_p=0.5, rope_grab_p=0.5), waiter=True),
    "faults_seed2": _Case(seed=2, observer_fails_at=300, stale_every=23,
                          link_faults=((40, InputError.REJECTED), (41, InputError.ACK_TIMEOUT),
                                       (120, InputError.LINK_LOST))),
    "held_seed1": _Case(laps=10, waiter=True, held_reads=((100, 143, (90, 60)), (500, 560, (95, 55))),
                        no_path_at=(60, 61, 405)),
    "off_map_seed2": _Case(seed=2, held_reads=((300, 10**9, (5, 5)),)),
    "unreached_seed1": _Case(laps=10, waiter=True, held_reads=((100, 800, (90, 60)),), no_path_at=(60, 61)),
    "stop_at_top_seed1": _Case(stop_on=("settled", 30)),
    "stop_in_settle_seed1": _Case(stop_on=("sent", 40)),
    "stop_before_send_seed2": _Case(seed=2, stop_on=("next_move", 60)),
}

# name: (trace lines, sha-256 of the lines joined by "\n"), first taken on f65ab67, before the split. Re-taken at
# LEG239-L2b (d5dae66) for H153's simulator knobs: the simulator's walker has `_LEG_TIMEOUT_S` 20.0 (the `built`
# line's `leg_timeout_s`; nine traces differ from 90d8c78's in those lines only) and `failed_legs_stop=3` (the old
# `held_seed1`, its reads held from read 100 on, retried the leg and ended `unreached` after 3 tries: 1661 lines, not
# 10443). Re-taken again at LEG240-L2bF: that run, kept as `unreached_seed1` (the same lines and digest, so the
# 3-failed-legs stop stays pinned), no longer reached the 2nd held window, the still rule's snap or the 405th plan,
# so `held_seed1` now holds its first window only through the first 20 s try of leg 5 (that leg fails once, is
# retried and reached) and its 2nd window sits at reads 500-560 (4 `attach_standing` calls, all `Success`; 6551
# lines).
_PINS: dict[str, tuple[int, str]] = {
    "faults_seed2": (3417, "64d124dcf25c1b05ae75fa4e141f0b97956d4dff2ff6129093bda36a9eadf462"),
    "ff2_seed1": (10751, "9e799eab70062b58b3f1166f6141c87d500f83192438f05089efe3d2509d675f"),
    "ff2_seed1_no_observer": (8582, "57f176992dfacc69658526ae8fc1bb18fb234bc0469aafc0f336b640bdcfff07"),
    "held_seed1": (6551, "67b57dd3cc44a44a7f3214a06e4b6fac9ab3291dcd9cf0d1ebb1be228b014ef7"),
    "off_map_seed2": (2196, "aaf5c96f54a283eda4bab42d96323b8156fd42edf39948caef380eeed195ba15"),
    "real_ground_seed2": (11277, "67375b94f00610038334c9e3061d41d1666c9a11489d4ec104f7f70f53c62a3f"),
    "ropes_seed1_waiter": (9183, "5aeb0aa810a150d5c1049054b6a23ebc0a6077b1515b602d2eca20bd3649b80d"),
    "stop_at_top_seed1": (985, "525ce46feeb9e385c22d35bc2c92cc6797aba05ee1f1ef1e39a12a37611746fe"),
    "stop_before_send_seed2": (1671, "5cdb1a3463f112817e3e92f6c064cdc21f7609cad83e262df8ee25b9eb3f00e7"),
    "stop_in_settle_seed1": (1335, "4ec1740825faebd426e59ea22d169ffadde38e8321bd523d3d1e3da5be202d33"),
    "unreached_seed1": (1661, "cb9e46f659d4663758739d7b2721cdd815dd6c44d32fb7f9d80b5e64be389a5a"),
}


class _Clock:
    def __init__(self, inner: Clock, trace: _Trace, tag: str) -> None:
        self._inner, self._trace, self._tag = inner, trace, tag

    def now_ns(self) -> int:
        t = self._inner.now_ns()
        self._trace.add(self._tag, "now_ns", t)
        return t

    def sleep(self, seconds: float) -> None:
        self._trace.add(self._tag, "sleep", seconds)
        self._inner.sleep(seconds)


class _Positions:
    def __init__(self, inner: PositionSource, trace: _Trace, tag: str, case: _Case | None) -> None:
        self._inner, self._trace, self._tag, self._case = inner, trace, tag, case
        self._reads = 0

    def read(self) -> Result[tuple[int, int], str]:
        self._reads += 1
        n, case = self._reads, self._case
        held = None if case is None else next((pos for a, b, pos in case.held_reads if a <= n <= b), None)
        got: Result[tuple[int, int], str]
        if case is not None and case.stale_every and n % case.stale_every == 0:
            got = Failure(STALE)
        elif held is not None:
            got = Success(held)
        else:
            got = self._inner.read()
        self._trace.add(self._tag, "read", got)
        return got


class _Ropes:
    def __init__(self, inner: RopeZones, trace: _Trace, tag: str) -> None:
        self._inner, self._trace, self._tag = inner, trace, tag

    def at(self, pos: tuple[int, int]) -> int | None:
        got = self._inner.at(pos)
        self._trace.add(self._tag, "ropes.at", pos, got)
        return got

    def mark(self, index: int):
        got = self._inner.mark(index)
        self._trace.add(self._tag, "ropes.mark", index, got)
        return got


class _Sink:
    def __init__(self, inner: LegSink, trace: _Trace, tag: str) -> None:
        self._inner, self._trace, self._tag = inner, trace, tag

    def write_leg(self, rec: LegRecord) -> Result[None, str]:
        self._trace.add(self._tag, "write_leg", rec)
        return self._inner.write_leg(rec)

    def write_lap(self, rec: LapRecord) -> Result[None, str]:
        self._trace.add(self._tag, "write_lap", rec)
        return self._inner.write_lap(rec)


class _Observer:
    def __init__(self, trace: _Trace, case: _Case, walkers: list[RouteWalker]) -> None:
        self._trace, self._case, self._walkers = trace, case, walkers
        self._calls = 0
        self._by_name: dict[str, int] = {}

    def _rec(self, name: str, *args: object) -> None:
        self._calls += 1
        self._by_name[name] = self._by_name.get(name, 0) + 1
        self._trace.add("obs", name, *args)
        if (name, self._by_name[name]) == self._case.stop_on:
            self._walkers[0].stop_now()
        if self._calls == self._case.observer_fails_at:
            raise RuntimeError("observer fault")

    def leg(self, t_ns: int, lap: int, leg: int, src: tuple[int, int] | None, dst: tuple[int, int]) -> None:
        self._rec("leg", t_ns, lap, leg, src, dst)

    def read_failed(self, t_ns: int, why: str) -> None:
        self._rec("read_failed", t_ns, why)

    def no_plan(self, t_ns: int, pos: tuple[int, int], why: str) -> None:
        self._rec("no_plan", t_ns, pos, why)

    def reached(self, t_ns: int, pos: tuple[int, int]) -> None:
        self._rec("reached", t_ns, pos)

    def stall(self, t_ns: int, best_cost_s: float) -> None:
        self._rec("stall", t_ns, best_cost_s)

    def planned(self, t_ns: int, pos: tuple[int, int], kind: str, direction: str | None, walk_ms: float | None,
                cost_to_go_s: float, toward: tuple[int, int] | None) -> None:
        self._rec("planned", t_ns, pos, kind, direction, walk_ms, cost_to_go_s, toward)

    def sent(self, t_ns: int, input_name: str, reaction_ms: float | None, waited_ms: float | None,
             keys: tuple[tuple[int, int], ...]) -> None:
        self._rec("sent", t_ns, input_name, reaction_ms, waited_ms, keys)

    def settled(self, t_ns: int, pos: tuple[int, int] | None, stopped: bool) -> None:
        self._rec("settled", t_ns, pos, stopped)

    def leg_end(self, t_ns: int, outcome: str, misses: int, off_graph: int, stalls: int) -> None:
        self._rec("leg_end", t_ns, outcome, misses, off_graph, stalls)


def _link_class(trace: _Trace, case: _Case) -> type[SimLink]:
    """A `SimLink` that records its calls. The first one built is the run's link and gets the case's faults (through
    `SimLink.fail_next`). A `release_all` is recorded as ok or failed only, and only on the walker's thread: the stop
    guard's (every 50 ms of wall time, from its own thread) comes when the wall clock says, and each one moves the
    link's sequence number."""
    made = itertools.count()

    class _Link(SimLink):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            number = next(made)
            self.tag = f"L{number}"
            self.faults = dict(case.link_faults) if number == 0 else {}

        def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]:
            fault = self.faults.get(self.plays + 1)
            if fault is not None:
                self.fail_next.append(fault)
            got = super().play(steps)
            trace.add(self.tag, "play", tuple((s.delta_100us, int(s.mask)) for s in steps), got)
            return got

        def release_all(self) -> Result[SendReport, InputError]:
            got = super().release_all()
            if threading.current_thread() is threading.main_thread():
                trace.add(self.tag, "release_all", "ok" if is_successful(got) else got.failure())
            return got

    return _Link


def _walker_factory(trace: _Trace, case: _Case, walkers: list[RouteWalker]) -> Callable[..., RouteWalker]:
    """Builds each walker as `run_sim` and the recovery replays ask, with every input wrapped to record its calls."""

    class _Walker(RouteWalker):
        t_tag = ""
        t_rng = None

        def walk_leg(self, lap, leg, src, dst) -> LegRecord:
            record = super().walk_leg(lap, leg, src, dst)
            trace.add(self.t_tag, "walk_leg", lap, leg, record)
            return record

        def run(self) -> Result[RunSummary, str]:
            got = super().run()
            trace.add(self.t_tag, "run", got, self.t_rng.bit_generator.state)
            return got

    def make(rg, rotation, layer, positions, clock, sink, rng, config, *, observer=None,
             ropes=RopeZones.EMPTY) -> RouteWalker:
        tag = f"W{len(walkers)}"
        trace.add(tag, "built", len(rotation), config)

        def wait(timeout_s: float) -> None:
            trace.add(tag, "wait_frame", timeout_s)
            clock.sleep(timeout_s)

        walker = _Walker(rg, rotation, layer, _Positions(positions, trace, tag, case if not walkers else None),
                         _Clock(clock, trace, tag), _Sink(sink, trace, tag), rng, config, observer=observer,
                         log=lambda text: trace.add(tag, "log", text), ropes=_Ropes(ropes, trace, tag),
                         wait_frame=wait if case.waiter else None)
        walker.t_tag, walker.t_rng = tag, rng
        walkers.append(walker)
        return walker

    return make


def _patch_walker_calls(monkeypatch: pytest.MonkeyPatch, trace: _Trace, case: _Case,
                        walkers: list[RouteWalker]) -> None:
    """Record the walker module's calls of the planner, `locate` and `moves`, where walker.py looks them up."""
    real_next, real_attach = walker_module.next_move, walker_module.attach
    real_standing, real_rope, real_execute = walker_module.attach_standing, walker_module.rope_move, walker_module.execute
    calls = {"next_move": 0, "moves": 0}

    def next_move(rg, pos, target, rng):
        calls["next_move"] += 1
        got = real_next(rg, pos, target, rng)
        if calls["next_move"] in case.no_path_at:
            got = Failure("no path (test)")
        if is_successful(got):
            d = got.unwrap()
            shown = (d.move, d.cost_to_go_s, None if d.toward is None else d.toward.minimap_position)
            trace.add("planner", "next_move", pos, target.minimap_position, "Success", shown)
            if d.move is not None:
                calls["moves"] += 1
                if case.stop_on == ("next_move", calls["moves"]):
                    walkers[0].stop_now()
        else:
            trace.add("planner", "next_move", pos, target.minimap_position, got)
        return got

    def attach(rg, pos):
        got = real_attach(rg, pos)
        trace.add("locate", "attach", pos, is_successful(got), None if is_successful(got) else got.failure())
        return got

    def attach_standing(rg, pos):
        got = real_standing(rg, pos)
        trace.add("locate", "attach_standing", pos, got)
        return got

    def rope_move(mark, pos, target, tries, reach_v, blink_tries):
        got = real_rope(mark, pos, target, tries, reach_v, blink_tries)
        trace.add("planner", "rope_move", mark, pos, target.minimap_position, tries, reach_v, blink_tries, got)
        return got

    def execute(layer, move, stimulus_ns):
        got = real_execute(layer, move, stimulus_ns)
        trace.add("moves", "execute", move, stimulus_ns, "ok" if is_successful(got) else got.failure())
        return got

    for name, fake in (("next_move", next_move), ("attach", attach), ("attach_standing", attach_standing),
                       ("rope_move", rope_move), ("execute", execute)):
        monkeypatch.setattr(walker_module, name, fake)


def _trace_of(name: str, monkeypatch: pytest.MonkeyPatch) -> list[str]:
    case = _SCENARIOS[name]
    trace = _Trace()
    walkers: list[RouteWalker] = []
    factory = _walker_factory(trace, case, walkers)
    monkeypatch.setattr(sim_run, "RouteWalker", factory)        # the run's walker
    monkeypatch.setattr(sim_recovery, "RouteWalker", factory)   # the replays' walkers (`_replay_moves`)
    link = _link_class(trace, case)
    monkeypatch.setattr(sim_run, "SimLink", link)
    monkeypatch.setattr(sim_recovery, "SimLink", link)
    _patch_walker_calls(monkeypatch, trace, case, walkers)
    observer = _Observer(trace, case, walkers) if case.observer else None
    report = run_sim(CSV, case.terrain, case.laps, case.seed, noise=case.noise, sim_params=case.sim_params,
                     observer=observer)
    assert is_successful(report), report
    trace.add("sim", "report", report.unwrap())
    return trace.lines


@pytest.mark.parametrize("name", sorted(_SCENARIOS))
def test_the_walker_makes_the_same_calls_in_the_same_order(name, monkeypatch, tmp_path):
    lines = _trace_of(name, monkeypatch)
    text = "\n".join(lines)
    out = os.environ.get("HELIX_TRACE_DIR")
    folder = Path(out) if out else tmp_path
    got = (len(lines), hashlib.sha256(text.encode()).hexdigest())
    if out or got != _PINS.get(name):
        folder.mkdir(parents=True, exist_ok=True)
        (folder / f"{name}.trace.txt").write_text(text + "\n", encoding="utf-8")
    assert got == _PINS.get(name), f"the walker's calls changed: trace in {folder / f'{name}.trace.txt'}"
