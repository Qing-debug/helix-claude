"""Plan task C20 pieces c and d (RUNE250-U27, RUNE251-U28): the rune run CLI's parser, `--param`, refusals and load
failures (piece c), and its wiring, exit codes and cleanup order (piece d).

Plan tests 5 (refusals), 5b (not elevated) and 6 (load failures); 6b and 6c are piece c's own (`prepare` on its own,
and the `--param` values reaching the extras). Piece d: tests 7, 9, 13, 14 and 16 on the `sim` rig below, the trip built
from the session's objects (9b and the trip walker's 20 s leg limit), and `end_reason` / `between_legs` on their own.

The rig is slim on purpose: nothing here gets as far as a walk. Every seam that could block or reach hardware
(`_wait_first_frame`, `_make_link`, `_make_clock`, `_make_stop_control`, the extras' `start_capture`) is replaced by one
that records its name and raises `AssertionError`, so a mutant that lets a refused run go on fails at once and cannot
hang; `call_main` also runs `main` on a thread it gives up on after `MAIN_TIMEOUT_S`. The model loaders are replaced too:
no test starts a camera, a link, a model load of real weights or a key.
"""

import json
import subprocess
import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from returns.result import Failure, Result, Success
from rune_fakes import FakeArrowDetector, FakeFrames, FakeLocator, FakePanelDetector, FakeShared, FakeWatch

from src.classes.classes import Kanna
from src.input import input_layer
from src.route import runtime, session
from src.route.leg_log import LegOutcome, LegRecord
from src.route.ropes import RopeZones
from src.route.sim.link import SimClock, SimLink, SimPositionSource
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import RouteWalker, RunSummary
from src.rune_solver import attempt_log, run, spinning
from src.rune_solver.attempt_log import AttemptOutcome, JsonlRuneLog
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.runtime import PrintingRuneSink

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
TERRAIN = REPO / "tests" / "fixtures" / "ff2_terrain.json"
STAMP = "2026-12-14T120000Z"
MAIN_TIMEOUT_S = 30.0
OUT_NAMES = session.OUT_FILES + (attempt_log.ATTEMPTS_FILE,)  # the nine names an --out must not hold
REAL_LOAD_DETECTORS = run._load_detectors  # before any test patches it


class _FixedNow(datetime):
    """`run.datetime`: `now()` is one fixed moment, so the stamp (and so the trips folder) is known to the test."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 14, 12, 0, 0, tzinfo=tz)


def call_main(argv: list[str]) -> int:
    """`run.main(argv)` on a thread, with a time limit: a hang is a failure, not a stuck test run."""
    box: dict = {}

    def target() -> None:
        try:
            box["code"] = run.main(argv)
        except BaseException as exc:  # the test re-raises it: an AssertionError from a seam must reach pytest
            box["error"] = exc

    thread = threading.Thread(target=target, name="rune-run-main", daemon=True)
    thread.start()
    thread.join(MAIN_TIMEOUT_S)
    assert not thread.is_alive(), f"main did not return within {MAIN_TIMEOUT_S:g} s"
    if "error" in box:
        raise box["error"]
    return box["code"]


@pytest.fixture
def rig(monkeypatch, tmp_path):
    """`run`'s seams on recording stand-ins, `_RUNS_ROOT` and `_TRIPS_ROOT` under `tmp_path`, one fixed stamp.

    `env.calls` is every seam that ran, in order; `env.elevated` is what `_is_elevated` says; `env.tree()` is every path
    under `tmp_path` (to check that a refusal wrote nothing); `env.main(*extra)` runs the CLI on the fixture map with
    `--supervised` and `--out env.out`, unless `supervised=False` or `map_csv` says otherwise."""
    monkeypatch.setenv("HELIX_NO_ELEVATE", "1")  # tests never take the relaunch prompt (root CLAUDE.md, "Running")
    env = SimpleNamespace(calls=[], elevated=True, out=tmp_path / "out", runs=tmp_path / "runs",
                          trips_root=tmp_path / "trips", tmp=tmp_path)
    env.trips = env.trips_root / STAMP
    env.tree = lambda: sorted(path.relative_to(tmp_path) for path in tmp_path.rglob("*"))

    def must_not_run(name: str):
        def seam(*args, **kwargs):
            env.calls.append(name)
            raise AssertionError(f"{name} must not be reached")
        return seam

    def make_positions(shared):
        env.calls.append("make_positions")
        return object()  # never read: `prepare` comes next

    def load_locator():
        env.calls.append("load_locator")
        return Success(object())

    def load_detectors():
        env.calls.append("load_detectors")
        return Success((object(), object()))

    monkeypatch.setattr(run, "_RUNS_ROOT", env.runs)
    monkeypatch.setattr(run, "_TRIPS_ROOT", env.trips_root)
    monkeypatch.setattr(run, "datetime", _FixedNow)
    monkeypatch.setattr(run, "_is_elevated", lambda: env.elevated)
    monkeypatch.setattr(run, "_countdown_s", 0)
    monkeypatch.setattr(run, "_make_positions", make_positions)
    monkeypatch.setattr(run, "_load_locator", load_locator)
    monkeypatch.setattr(run, "_load_detectors", load_detectors)
    for name in ("_wait_first_frame", "_make_link", "_make_clock", "_make_stop_control"):
        monkeypatch.setattr(run, name, must_not_run(name.lstrip("_")))
    monkeypatch.setattr(run.RuneRunExtras, "start_capture", lambda self, shared: must_not_run("start_capture")())

    def main(*extra: str, supervised: bool = True, map_csv: Path = FIXTURE) -> int:
        argv = ["--map", str(map_csv), "--out", str(env.out), *extra]
        return call_main(argv + ["--supervised"] if supervised else argv)

    env.main = main
    return env


# ---- test 5: refusals -> 2, nothing started, nothing written ----------------------------------------------------------

REFUSED = [  # (id, extra arguments, --supervised given, text the error line must hold)
    ("no_supervised", [], False, "--supervised"),
    ("laps_0", ["--laps", "0"], True, "--laps"),
    ("minutes_0", ["--minutes", "0"], True, "--minutes"),
    ("minutes_nan", ["--minutes", "nan"], True, "--minutes"),
    ("minutes_too_big", ["--minutes", "1e12"], True, "--minutes"),
    ("seed_negative", ["--seed", "-1"], True, "--seed"),
    ("param_not_a_number", ["--param", "reach_px=x"], True, "reach_px"),
    ("param_unknown_name", ["--param", "nope=1"], True, "nope"),
    ("param_int_field_given_a_float", ["--param", "reach_px=2.5"], True, "reach_px"),
    ("param_nan", ["--param", "panel_wait_s=nan"], True, "panel_wait_s"),
    ("param_inf", ["--param", "burst_s=inf"], True, "burst_s"),
    ("param_zero_where_above_zero", ["--param", "burst_s=0"], True, "burst_s"),
    ("param_zero_walks", ["--param", "approach_walks=0"], True, "approach_walks"),
    ("param_negative_distance", ["--param", "reach_px=-1"], True, "reach_px"),
    ("param_retry_wait_s_is_the_specs", ["--param", "retry_wait_s=8"], True, "retry_wait_s"),
    ("param_retry_wait_s_any_value", ["--param", "retry_wait_s=9"], True, "retry_wait_s"),
    ("param_name_twice", ["--param", "reach_px=5", "--param", "reach_px=6"], True, "reach_px"),
    ("param_without_equals", ["--param", "reach_px"], True, "must be NAME=VALUE"),
]


@pytest.mark.parametrize("elevated", [True, False], ids=["elevated", "not_elevated"])  # usage is checked first (5b)
@pytest.mark.parametrize(("extra", "supervised", "needle"), [r[1:] for r in REFUSED], ids=[r[0] for r in REFUSED])
def test_5_a_refused_command_exits_2_and_starts_and_writes_nothing(rig, capsys, extra, supervised, needle, elevated):
    rig.elevated = elevated
    before = rig.tree()
    assert rig.main(*extra, supervised=supervised) == 2
    captured = capsys.readouterr()
    assert captured.err.startswith("error: ")
    assert needle in captured.err
    assert captured.out == ""
    assert rig.calls == []  # no position source, no model, no capture, no link, no stop control
    assert rig.tree() == before


@pytest.mark.parametrize("elevated", [True, False], ids=["elevated", "not_elevated"])  # usage is checked first (5b)
@pytest.mark.parametrize("name", OUT_NAMES)
def test_5_an_out_holding_any_of_the_nine_names_is_refused(rig, capsys, name, elevated):
    rig.elevated = elevated
    (rig.out / name).parent.mkdir(parents=True)
    (rig.out / name).write_text("{}", encoding="utf-8")
    before = rig.tree()
    assert rig.main() == 2
    assert str(rig.out / name) in capsys.readouterr().err  # the path, as the OS writes it
    assert rig.calls == []
    assert rig.tree() == before


def test_5_the_nine_names_are_session_out_files_and_the_attempt_log():
    assert len(OUT_NAMES) == 9 and OUT_NAMES[-1] == "rune_attempts.jsonl"


@pytest.mark.parametrize("elevated", [True, False], ids=["elevated", "not_elevated"])  # usage is checked first (5b)
def test_5_an_out_that_is_a_file_is_refused(rig, capsys, elevated):
    rig.elevated = elevated
    rig.out.write_text("not a folder", encoding="utf-8")
    assert rig.main() == 2
    assert "not a folder" in capsys.readouterr().err
    assert rig.calls == []


@pytest.mark.parametrize("elevated", [True, False], ids=["elevated", "not_elevated"])  # usage is checked first (5b)
def test_5_the_default_out_is_runs_root_under_the_stamp_and_is_checked_too(rig, capsys, elevated):
    rig.elevated = elevated
    (rig.runs / STAMP).mkdir(parents=True)
    (rig.runs / STAMP / "stop.json").write_text("{}", encoding="utf-8")
    before = rig.tree()
    assert call_main(["--map", str(FIXTURE), "--supervised"]) == 2
    assert str(rig.runs / STAMP / "stop.json") in capsys.readouterr().err
    assert rig.calls == []
    assert rig.tree() == before


@pytest.mark.parametrize("elevated", [True, False], ids=["elevated", "not_elevated"])  # usage is checked first (5b)
def test_5_an_existing_trips_folder_is_refused(rig, capsys, elevated):
    rig.elevated = elevated
    rig.trips.mkdir(parents=True)
    before = rig.tree()
    assert rig.main() == 2
    err = capsys.readouterr().err
    assert str(rig.trips) in err and "already exists" in err
    assert rig.calls == []
    assert rig.tree() == before


def test_5_the_trips_refusal_says_the_ruled_words(rig, capsys):  # RUNE250-U27-D1: the whole line is the ruling
    rig.trips.mkdir(parents=True)
    assert rig.main() == 2
    assert capsys.readouterr().err == (f"error: {rig.trips} already exists; wait one second and start again "
                                       "(the folder is named after the second the run starts)\n")


@pytest.mark.parametrize("value", ["8", "9"])
def test_5_the_retry_wait_refusal_says_the_ruled_words(rig, capsys, value):  # RUNE250-U27-D1
    assert rig.main("--param", f"retry_wait_s={value}") == 2
    assert capsys.readouterr().err == ("error: --param retry_wait_s cannot be changed: "
                                       "the rune design fixes the wait after a failed solve at 8 s\n")


def test_5_an_argparse_error_returns_2_and_never_raises(rig, capsys):
    assert call_main(["--supervised"]) == 2  # no --map: argparse exits 2; main returns it
    assert "--map" in capsys.readouterr().err
    assert rig.calls == []


# ---- test 5b: not elevated -> 11, after the usage checks, whatever HELIX_NO_ELEVATE says ------------------------------

ACCEPTED = [  # every one of these passes the usage checks, so a run that is not elevated ends 11, not 2
    pytest.param([], id="plain"),
    pytest.param(["--param", "rune_dy_px=-4"], id="rune_dy_px_takes_any_value"),
    pytest.param(["--param", "reach_px=0", "--param", "same_platform_px=0", "--param", "outcome_spot_px=0"],
                 id="distances_take_zero"),
    pytest.param(["--param", "reach_px=5", "--param", "burst_s=2", "--param", "panel_wait_s=1e-3",
                  "--param", "approach_walks=2", "--param", "bad_minimap_stop_s=3"], id="int_and_float_fields"),
    pytest.param(["--param", f"gone_frames={10 ** 400}"], id="a_huge_whole_number_is_not_a_float_overflow"),
    pytest.param(["--laps", "1", "--minutes", "0.5", "--seed", "7", "--class", "kanna", "--record"],
                 id="the_walks_own_options"),
]


@pytest.mark.parametrize("no_elevate", ["1", None], ids=["HELIX_NO_ELEVATE_1", "HELIX_NO_ELEVATE_unset"])
@pytest.mark.parametrize("extra", ACCEPTED)
def test_5b_not_elevated_exits_11_with_the_walks_text_and_starts_nothing(rig, monkeypatch, capsys, extra, no_elevate):
    if no_elevate is None:
        monkeypatch.delenv("HELIX_NO_ELEVATE")
    else:
        monkeypatch.setenv("HELIX_NO_ELEVATE", no_elevate)
    rig.elevated = False
    before = rig.tree()
    assert rig.main(*extra) == 11
    captured = capsys.readouterr()
    assert captured.err == f"error: {runtime.NOT_ELEVATED_CLI_TEXT}\n"
    assert captured.out == ""
    assert rig.calls == []  # no capture, no model loaded, no link made
    assert rig.tree() == before


# ---- test 6: load failures -> 5, nothing connected --------------------------------------------------------------------

def _connected(env) -> bool:
    return any(name in env.calls for name in ("wait_first_frame", "make_link", "make_clock", "make_stop_control",
                                              "start_capture"))


@pytest.mark.parametrize("content", [None, "this is not a map\n"], ids=["missing_file", "not_a_map"])
def test_6_a_map_that_cannot_load_exits_5_naming_it(rig, capsys, tmp_path, content):
    bad = tmp_path / "bad_map.csv"
    if content is not None:
        bad.write_text(content, encoding="utf-8")
    assert rig.main(map_csv=bad) == 5
    err = capsys.readouterr().err
    assert err.startswith("error: ") and "bad_map.csv" in err
    assert rig.calls == []  # the map loads first: no position source, no model, nothing connected
    assert not rig.out.exists() and not rig.trips.exists()


def test_6_a_rune_icon_that_cannot_load_exits_5_naming_it(rig, monkeypatch, capsys):
    def load_locator():
        rig.calls.append("load_locator")
        return Failure("cannot read the icon image rune.png")

    monkeypatch.setattr(run, "_load_locator", load_locator)
    assert rig.main() == 5
    assert "error: rune icon: cannot read the icon image rune.png" in capsys.readouterr().err
    assert rig.calls == ["make_positions", "load_locator"]  # the icon first; the models are not loaded after it fails
    assert not _connected(rig)
    assert not rig.out.exists() and not rig.trips.exists()


@pytest.mark.parametrize(("panel_fails", "text"), [(True, "panel weights: no such file panel.pt"),
                                                    (False, "arrow weights: no such file arrow.pt")],
                         ids=["panel", "arrow"])
def test_6_weights_that_cannot_load_exit_5_naming_the_model(rig, monkeypatch, capsys, panel_fails, text):
    loads = []

    def load_panel(cls, *args, **kwargs):
        loads.append("panel")
        return Failure("no such file panel.pt") if panel_fails else Success(object())

    def load_arrow(cls, *args, **kwargs):
        loads.append("arrow")
        return Failure("no such file arrow.pt")

    monkeypatch.setattr(run, "_load_detectors", REAL_LOAD_DETECTORS)  # the real seam; only the loaders under it are fakes
    monkeypatch.setattr(PanelDetector, "load", classmethod(load_panel))
    monkeypatch.setattr(ArrowDetector, "load", classmethod(load_arrow))
    assert rig.main() == 5
    assert f"error: {text}" in capsys.readouterr().err
    assert rig.calls == ["make_positions", "load_locator"]
    assert loads == (["panel"] if panel_fails else ["panel", "arrow"])  # the panel model first, then the arrow model
    assert not _connected(rig)
    assert not rig.out.exists() and not rig.trips.exists()


# ---- this piece's own: `prepare` on its own, and the --param values reaching the extras ---------------------------------

def test_6b_prepare_loads_the_icon_then_both_models_and_the_shipped_solver(rig):
    locator, panel, arrow = object(), object(), object()
    loads = []
    extras = run.RuneRunExtras(
        RuneParams(), {}, rig.trips,
        load_locator=lambda: loads.append("icon") or Success(locator),
        load_detectors=lambda: loads.append("models") or Success((panel, arrow)), **UNUSED_SEAMS)
    assert extras.prepare() == Success(None)
    assert loads == ["icon", "models"]
    assert (extras._locator, extras._panel, extras._arrow) == (locator, panel, arrow)
    assert extras._spin is spinning.shipped_solver()


def test_6c_the_param_values_are_the_extras_params_and_overrides_with_the_stamped_trips_folder(rig, monkeypatch):
    built = []

    class Recording(run.RuneRunExtras):
        def __init__(self, params, overrides, trips, **seams):
            built.append((params, dict(overrides), trips))
            super().__init__(params, overrides, trips, **seams)

    def no_icon():
        return Failure("stop here")  # prepare fails, so the run ends 5 right after the extras are built

    monkeypatch.setattr(run, "RuneRunExtras", Recording)
    monkeypatch.setattr(run, "_load_locator", no_icon)
    assert rig.main("--param", "reach_px=5", "--param", "panel_wait_s=1.5", "--param", "rune_dy_px=-4") == 5
    [(params, overrides, trips)] = built
    assert overrides == {"reach_px": 5, "panel_wait_s": 1.5, "rune_dy_px": -4}
    assert [type(v) for v in overrides.values()] == [int, float, int]
    assert params == RuneParams(reach_px=5, panel_wait_s=1.5, rune_dy_px=-4)
    assert trips == rig.trips


def test_6c_without_param_the_extras_get_the_defaults_and_no_overrides(rig, monkeypatch):
    built = []

    class Recording(run.RuneRunExtras):
        def __init__(self, params, overrides, trips, **seams):
            built.append((params, dict(overrides)))
            super().__init__(params, overrides, trips, **seams)

    monkeypatch.setattr(run, "RuneRunExtras", Recording)
    monkeypatch.setattr(run, "_load_locator", lambda: Failure("stop here"))
    assert rig.main() == 5
    assert built == [(RuneParams(), {})]


def test_main_hands_the_session_its_extras_the_seams_and_the_settings(rig, monkeypatch):
    made = []

    class FakeSession:
        def __init__(self, settings, shared, **kwargs):
            made.append((settings, shared, kwargs))

        def run(self) -> int:
            return 42

    monkeypatch.setattr(session, "RunSession", FakeSession)
    assert rig.main("--laps", "3", "--minutes", "2", "--seed", "7") == 42
    [(settings, shared, kwargs)] = made
    assert settings == session.RunSettings(map_csv=FIXTURE, character="kanna", laps=3, minutes=2.0, countdown_s=0,
                                           seed=7, out=rig.out)
    assert isinstance(shared, runtime.SharedFrame)
    extras = kwargs["extras"]
    assert isinstance(extras, run.RuneRunExtras)
    assert kwargs["start_capture"] == extras.start_capture  # the session starts capture through the extras (one camera)
    assert kwargs["sigint"] is True
    for keyword, seam in (("make_positions", "_make_positions"), ("wait_first_frame", "_wait_first_frame"),
                          ("make_link", "_make_link"), ("make_clock", "_make_clock"),
                          ("make_stop", "_make_stop_control")):
        assert kwargs[keyword] is getattr(run, seam)
    for name in ("_load_locator", "_load_detectors", "_make_camera", "_start_capture", "_make_frames", "_make_watch"):
        assert getattr(extras, name) is getattr(run, name)  # the module's seams as main read them (piece d)


# ---- piece d (RUNE251-U28): the wiring, the exit codes and the cleanup order, over the simulator --------------------------

def _must_not_be_called(*args, **kwargs):
    raise AssertionError("this seam must not be reached")


UNUSED_SEAMS = dict(make_camera=_must_not_be_called, start_capture=_must_not_be_called,
                    make_frames=_must_not_be_called, make_watch=_must_not_be_called)


class LinkWrap:
    """B10's SimLink plus `connect` and `close`, recording calls into the shared `log` (copied from
    tests/route/test_walk_cli.py: test directories are not packages)."""

    def __init__(self, inner: SimLink, log: list[str]) -> None:
        self.inner = inner
        self.log = log
        self.connect_result: Result[None, str] = Success(None)
        self.plays = 0

    def connect(self):
        return self.connect_result

    def play(self, steps):
        self.plays += 1
        return self.inner.play(steps)

    def release_all(self):
        self.log.append("release_all")
        return self.inner.release_all()

    def close(self) -> None:
        self.log.append("link.close")


class FakeStop:
    """The stop control's surface (test_walk_cli.py's): `trigger` keeps the first source and time; with
    `calls_on_stop` it then calls the `on_stop` it was built with, as the real worker would."""

    def __init__(self, on_stop, log: list[str], start_result, calls_on_stop: bool) -> None:
        self.on_stop = on_stop
        self.log = log
        self.start_result = start_result
        self.calls_on_stop = calls_on_stop
        self.trigger_ns: int | None = None
        self.trigger_source: str | None = None
        self.triggers: list[str] = []

    def start(self, sigint: bool = True):
        return self.start_result

    def trigger(self, source: str = "hotkey") -> None:
        self.triggers.append(source)
        if self.trigger_source is not None:
            return
        self.trigger_ns = threading.get_native_id()  # any int: the stamp is not under test here
        self.trigger_source = source
        if self.calls_on_stop:
            self.on_stop()

    def close(self) -> None:
        self.log.append("stop.close")


class _ClockNow:
    """`FakeWatch` reads `clock.now`; the `SimClock` gives `now_ns()`, which does not move it."""

    def __init__(self, clock: SimClock) -> None:
        self._clock = clock

    @property
    def now(self) -> int:
        return self._clock.now_ns()


class _NoDot:
    """A position source that never finds the character's dot."""

    def read(self):
        return Failure("no dot")


@pytest.fixture
def sim(monkeypatch, tmp_path):
    """The `sim` fixture of tests/route/test_walk_cli.py:539-585 on `run`'s seams (FF2 terrain, noise off, start at
    (113, 60), one SimClock everywhere, `SimLink`, `SimPositionSource`, the `FakeStop`, `_is_elevated` -> True,
    `_countdown_s` -> 0), plus the rune seams: `_make_camera` gives a new sentinel object each call (kept in `cameras`),
    `_start_capture` and `_make_frames` record the camera they get (`captured`, `framed`), `_load_locator` ->
    `FakeLocator`, `_load_detectors` -> (`FakePanelDetector`, `FakeArrowDetector`), `_make_watch` -> a `FakeWatch` on
    the SimClock showing `script` (kept in `watches`, its start and stop in `log`), `_RUNS_ROOT` and `_TRIPS_ROOT` under
    `tmp_path`, one fixed stamp. `extras` and `parts` keep each `RuneRunExtras` built and the `RunParts` it got."""
    monkeypatch.setenv("HELIX_NO_ELEVATE", "1")
    rg, rotation, _ropes = session._load_route(FIXTURE, Kanna()).unwrap()
    clock = SimClock()
    params = SimParams()
    world = SimWorld(load_terrain(TERRAIN).unwrap(), rg.reach_h, rg.reach_v, params, NoiseConfig.off(),
                     np.random.default_rng(0), (113.0, 60.0))
    env = SimpleNamespace(log=[], stops=[], out=tmp_path / "run", clock=clock, world=world, rotation=rotation,
                          stop_start=Success(None), stop_calls_on_stop=False, first_frame=Success(None),
                          cameras=[], captured=[], framed=[], watches=[], extras=[], parts=[], script=[],
                          watch_stop_raises=None, trips_root=tmp_path / "trips")
    env.trips = env.trips_root / STAMP
    env.link = LinkWrap(SimLink(world, clock, params), env.log)
    env.positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))
    env.frames = FakeFrames([np.zeros((8, 8, 3), np.uint8)])

    def make_camera():
        env.cameras.append(object())
        return env.cameras[-1]

    def make_watch(shared, locator, clk):
        watch = FakeWatch(_ClockNow(clk), env.script)
        watch.events = env.log
        watch.stop_raises = env.watch_stop_raises
        env.watches.append(watch)
        return watch

    def make_stop(on_stop, *, log):
        env.stops.append(FakeStop(on_stop, env.log, env.stop_start, env.stop_calls_on_stop))
        return env.stops[-1]

    class Recording(run.RuneRunExtras):
        def __init__(self, *args, **kwargs) -> None:
            super().__init__(*args, **kwargs)
            env.extras.append(self)

        def attach(self, parts) -> None:
            env.parts.append(parts)
            super().attach(parts)

    monkeypatch.setattr(run, "RuneRunExtras", Recording)
    monkeypatch.setattr(run, "_RUNS_ROOT", tmp_path / "runs")
    monkeypatch.setattr(run, "_TRIPS_ROOT", env.trips_root)
    monkeypatch.setattr(run, "datetime", _FixedNow)
    monkeypatch.setattr(run, "_make_camera", make_camera)
    monkeypatch.setattr(run, "_start_capture", lambda shared, camera: env.captured.append(camera))
    monkeypatch.setattr(run, "_make_frames", lambda camera: env.framed.append(camera) or env.frames)
    monkeypatch.setattr(run, "_make_watch", make_watch)
    monkeypatch.setattr(run, "_load_locator", lambda: Success(FakeLocator(FakeShared())))
    monkeypatch.setattr(run, "_load_detectors",
                        lambda: Success((FakePanelDetector([None]), FakeArrowDetector([()]))))
    monkeypatch.setattr(run, "_wait_first_frame", lambda shared, timeout_s: env.first_frame)
    monkeypatch.setattr(run, "_make_positions", lambda shared: env.positions)
    monkeypatch.setattr(run, "_make_link", lambda: env.link)
    monkeypatch.setattr(run, "_make_clock", lambda: clock)
    monkeypatch.setattr(run, "_make_stop_control", make_stop)
    monkeypatch.setattr(run, "_is_elevated", lambda: True)
    monkeypatch.setattr(run, "_countdown_s", 0)
    monkeypatch.setattr(input_layer, "_clock", clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", clock.sleep)
    env.main = lambda *extra: call_main(["--map", str(FIXTURE), "--supervised", "--out", str(env.out), *extra])
    return env


def _json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _lines(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _log_closes(monkeypatch, sim) -> None:
    """The leg log's and the rune log's `close` also append `leg_log.close` / `rune_log.close` to the rig's log."""
    for cls, name in ((session.JsonlLegLog, "leg_log.close"), (JsonlRuneLog, "rune_log.close")):
        def close(self, _original=cls.close, _name=name) -> None:
            sim.log.append(_name)
            _original(self)
        monkeypatch.setattr(cls, "close", close)


def _crash(self):
    raise RuntimeError("kaboom")


# test 7: walk's other codes. The watch is built only by `attach` (after the link and both logs) and started only by
# `before_countdown` (after the stop control), so it never starts in the cases before that.
SEVEN = [  # (id, exit code, text on stderr, the watch started)
    ("no_first_frame", 3, "error: no first frame: none came", False),
    ("character_not_found", 3, "error: character not found on the minimap: no dot", False),
    ("connect_fails", 4, "error: connect failed: no board", False),
    ("leg_log_cannot_open", 2, "error: legs: disk full", False),
    ("attempt_log_cannot_open", 2, "error: rune_attempts: disk full", False),
    ("stop_start_fails", 9, "stop control failed: no hook", False),
    ("run_returns_a_failure", 6, "walk failed: boom", True),
    ("run_raises", 7, "walk crashed: RuntimeError: kaboom", True),
]


@pytest.mark.parametrize(("case", "code", "text", "watched"), SEVEN, ids=[row[0] for row in SEVEN])
def test_7_walks_other_codes(sim, monkeypatch, capsys, case, code, text, watched):
    if case == "no_first_frame":
        sim.first_frame = Failure("none came")
    elif case == "character_not_found":
        sim.positions = _NoDot()
    elif case == "connect_fails":
        sim.link.connect_result = Failure("no board")
    elif case == "leg_log_cannot_open":
        monkeypatch.setattr(session.JsonlLegLog, "open", classmethod(lambda cls, *a, **k: Failure("legs: disk full")))
    elif case == "attempt_log_cannot_open":
        monkeypatch.setattr(JsonlRuneLog, "open", classmethod(lambda cls, *a, **k: Failure("rune_attempts: disk full")))
    elif case == "stop_start_fails":
        sim.stop_start = Failure("no hook")
    elif case == "run_returns_a_failure":
        monkeypatch.setattr(RouteWalker, "run", lambda self: Failure("boom"))
    else:
        monkeypatch.setattr(RouteWalker, "run", _crash)
    assert sim.main("--laps", "1") == code
    assert text in capsys.readouterr().err
    [camera] = sim.cameras  # the capture started once, on the one camera, in every case here
    assert sim.captured == [camera]
    assert [w.starts for w in sim.watches] == ([1] if watched else [0] * len(sim.watches))
    assert [w.stops for w in sim.watches] == ([1] if watched else [0] * len(sim.watches))
    assert sim.link.plays == 0 or watched  # no key before the walk


def test_9_one_camera_for_the_capture_and_the_trips_frames(sim, capsys):
    """No rune shows (`FakeWatch` always None): the run ends 0 after its lap, and the one camera the capture started on
    is the one the trip's frame source got."""
    assert sim.main("--laps", "1") == 0
    [camera] = sim.cameras
    assert sim.captured == [camera] and sim.framed == [camera]
    [watch] = sim.watches
    assert (watch.starts, watch.stops) == (1, 1)
    assert sim.log.index("watch.start") < sim.log.index("watch.stop")
    out = capsys.readouterr().out
    assert f"spinning arrows: {spinning.METHOD_NAME}, accuracy unverified" in out
    assert out.index("spinning arrows:") < out.index("Focus the game window.")
    assert _json(sim.out / "stop.json")["reason"] == "max_laps"
    assert (sim.out / attempt_log.ATTEMPTS_FILE).read_text(encoding="utf-8") == ""
    assert not sim.trips.exists()  # no trip, so nothing saved


def test_9b_the_runs_one_trip_is_built_from_the_sessions_objects(sim, monkeypatch, capsys):
    """One `RuneTrip` per run, built in `attach` from the session's own objects: the map, generator, walker config
    (H153's 20 s leg limit: the trip walker's leg limit), frame waiter, ropes (not `RopeZones.EMPTY`: the fixture map
    has a rope file, RUNE223-C3), layer, position source, clock and console line; the frames on the one camera; the
    attempt log through `PrintingRuneSink`; the run's params; the saved bursts under the stamped trips folder."""
    built = []
    real = run.RuneTrip

    def recording(*args, **kwargs):
        built.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(run, "RuneTrip", recording)
    assert sim.main("--laps", "1", "--param", "reach_px=5") == 0
    [(args, kwargs)] = built
    [parts] = sim.parts
    [extras] = sim.extras
    [watch] = sim.watches
    trip_map, layer, positions, frames, trip_watch, shared, locator, a, b, spin, clock, sink, stop, params = args
    assert (trip_map.rg, trip_map.node_map, trip_map.rng, trip_map.config, trip_map.wait_frame) == (
        parts.rg, parts.node_map, parts.rng, parts.config, parts.wait_frame)
    assert trip_map.build_path_graph == parts.build_path_graph
    assert trip_map.config.leg_timeout_s == session.LEG_TIMEOUT_S == 20
    assert (layer, positions, clock, shared) == (parts.layer, parts.positions, parts.clock, parts.shared)
    assert positions is sim.positions and frames is sim.frames and trip_watch is watch
    assert (locator, a, b, spin) == (extras._locator, extras._panel, extras._arrow, extras._spin)
    assert isinstance(sink, PrintingRuneSink) and sink._inner is extras._rune_log
    assert stop is extras._trip_stop and params == RuneParams(reach_px=5)
    assert kwargs["ropes"] is parts.ropes and parts.ropes is not RopeZones.EMPTY
    assert kwargs["save_dir"] == sim.trips and kwargs["use_stimulus"] is True
    assert extras._rotation._stop_walker == parts.walker.stop_now
    assert extras._rotation._watch is watch and extras._trip_log._trip is not None
    capsys.readouterr()
    kwargs["log"]("a rope notice")  # the trip's console line is the session's, with the error flag (RUNE235-U22R1-D1)
    assert capsys.readouterr() == ("", "a rope notice\n")


def _timed_out(lap: int, leg: int, off_graph: int) -> LegRecord:
    """A rotation leg that timed out with no move (the session's lost-leg sink reads it as the character lost)."""
    return LegRecord(lap, leg, (0, 0), (1, 1), 0, 1, LegOutcome.TIMED_OUT, (), 0, off_graph, 0)


@pytest.mark.parametrize(("off_graph", "source"), [(0, "no_position"), (1, "off_graph")])
def test_13_character_lost_on_a_rotation_leg_exits_10_and_sets_the_trips_stop(sim, monkeypatch, capsys, off_graph,
                                                                                  source):
    """Leg (1, 2) times out with no move (the first call only; the walker's stop flag ends the retry at once): the
    session's lost-leg sink triggers the stop control, whose `on_stop` (the session's `_on_stop`) calls the extras'
    `on_stop` first, so the trip's stop event is set by the time `main` returns."""
    sim.stop_calls_on_stop = True
    original = RouteWalker.walk_leg
    scripted = []

    def walk_leg(self, lap, leg, src, dst):
        if (lap, leg) == (1, 2) and not scripted:
            scripted.append((lap, leg))
            return _timed_out(lap, leg, off_graph)
        return original(self, lap, leg, src, dst)

    monkeypatch.setattr(RouteWalker, "walk_leg", walk_leg)
    assert sim.main("--laps", "1") == 10
    assert scripted == [(1, 2)]
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == (source, source)
    [extras] = sim.extras
    assert extras._trip_stop is not None and extras._trip_stop.is_set()
    legs = _lines(sim.out / "legs.jsonl")
    assert legs[-2]["outcome"] == "timed_out" and legs[-1]["outcome"] == "stopped" and legs[-1]["moves"] == []
    assert f"stopped: {source} ({source})" in capsys.readouterr().out


CLEANUP = ["release_all", "watch.stop", "leg_log.close", "rune_log.close", "link.close", "stop.close"]


@pytest.mark.parametrize(("case", "code"), [("done", 0), ("run_raises", 7), ("watch_stop_fails", 0)])
def test_14_cleanup_order_keys_then_the_watch_then_the_logs_then_the_link(sim, monkeypatch, capsys, case, code):
    """`release_all` before `watch.stop` before `link.close`, with both logs closed in between; `watch.stop` also runs
    when `run` raises (exit 7); a failing step prints `cleanup failed: <step>: ...` and the exit code is unchanged."""
    _log_closes(monkeypatch, sim)
    if case == "run_raises":
        monkeypatch.setattr(RouteWalker, "run", _crash)
    elif case == "watch_stop_fails":
        sim.watch_stop_raises = RuntimeError("boom")
    assert sim.main("--laps", "1") == code
    assert sim.log[sim.log.index("watch.stop") - 1:] == CLEANUP
    assert sim.log.count("watch.stop") == 1 and sim.log.count("rune_log.close") == 1
    err = capsys.readouterr().err
    assert ("cleanup failed: watch.stop: RuntimeError: boom" in err) is (case == "watch_stop_fails")


def test_16_starts_no_process_but_git_rev_parse(sim, monkeypatch):
    calls = []

    def fake_run(args, *rest, **kwargs):
        calls.append(list(args))
        return subprocess.CompletedProcess(args, 0, stdout="0123abc\n", stderr="")

    def fake_popen(args, *rest, **kwargs):
        calls.append(list(args))
        raise AssertionError("Popen must not be called")

    monkeypatch.setattr(subprocess, "run", fake_run)
    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    assert sim.main("--laps", "1") == 0
    assert calls == [["git", "rev-parse", "HEAD"]]
    assert _json(sim.out / "session.json")["git_head"] == "0123abc"


# ---- end_reason and between_legs on their own (U04-D1 = A; RUNE249-C19R f1) ---------------------------------------------

def _bare_extras() -> run.RuneRunExtras:
    return run.RuneRunExtras(RuneParams(), {}, Path("unused"), load_locator=_must_not_be_called,
                             load_detectors=_must_not_be_called, **UNUSED_SEAMS)


@pytest.mark.parametrize(("ended_by", "reason", "last_lost", "expected"), [
    (AttemptOutcome.NO_ROUTE, "max_laps", None, "no_route"),  # 13d's mutant: max_laps asked first would end 0
    (AttemptOutcome.NO_ROUTE, "max_laps", "off_map", "no_route"),
    (AttemptOutcome.NO_ROUTE, "stopped", None, "no_route"),
    (AttemptOutcome.BAD_MINIMAP, "max_laps", "no_position", "bad_minimap"),
    (AttemptOutcome.BAD_MINIMAP, "stopped", None, "bad_minimap"),
    (AttemptOutcome.LINK_DOWN, "max_laps", "off_graph", "link_down"),
    (AttemptOutcome.LINK_DOWN, "stopped", None, "link_down"),
    (AttemptOutcome.STOPPED, "stopped", None, None),
    (None, "max_laps", "off_map", "off_map"),
    (None, "max_laps", None, None),
    (None, "stopped", "off_map", None),
    (None, "off_map", "no_position", None),
])
def test_end_reason_asks_the_rotation_first_then_a_lost_last_trip(ended_by, reason, last_lost, expected):
    extras = _bare_extras()
    extras._rotation = SimpleNamespace(ended_by=ended_by)  # pyright: ignore[reportAttributeAccessIssue]
    extras._last_lost = last_lost
    assert extras.end_reason(RunSummary(1, 5, reason)) == expected


def test_end_reason_before_attach_is_the_sessions_own():
    assert _bare_extras().end_reason(RunSummary(1, 5, "max_laps")) is None


def test_between_legs_keeps_the_lost_source_of_the_last_hooks_trip_only():
    extras = _bare_extras()
    trip_log = SimpleNamespace(entries=())
    extras._trip_log = trip_log  # pyright: ignore[reportAttributeAccessIssue]
    trips = iter([{"lost": "off_graph"}, None, {"lost": None}, {"lost": "off_map"}, None])

    def hook(ev) -> None:
        entry = next(trips)
        if entry is not None:
            trip_log.entries = (*trip_log.entries, entry)

    extras._slot.set(hook)
    seen = []
    for leg in range(1, 6):
        extras.between_legs(SimpleNamespace(lap=1, leg=leg))  # pyright: ignore[reportArgumentType]
        seen.append(extras.end_reason(RunSummary(1, leg, "max_laps")))
    assert seen == ["off_graph", None, None, "off_map", None]


def test_between_legs_before_attach_raises_the_slots_error():
    with pytest.raises(RuntimeError, match="between_legs hook not set"):
        _bare_extras().between_legs(SimpleNamespace(lap=1, leg=1))  # pyright: ignore[reportArgumentType]


def test_on_stop_before_attach_does_nothing_and_after_it_sets_the_trips_event_every_time():
    extras = _bare_extras()
    extras.on_stop()
    extras._trip_stop = threading.Event()
    extras.on_stop()
    extras.on_stop()
    assert extras._trip_stop.is_set()


def test_the_extras_add_no_session_or_stop_key_yet_and_no_cleanup_step_before_they_start():
    extras = _bare_extras()  # piece e (RUNE251-U29) adds the rune keys
    assert (extras.session_keys(), extras.stop_keys()) == ({}, {})
    assert (extras.cleanup("after_keys"), extras.cleanup("after_logs")) == ([], [])
    extras.after_walk()  # before attach: no clock, no raise
