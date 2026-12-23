"""Plan task C20 pieces c and d (RUNE250-U27, RUNE251-U28): the rune run CLI's parser, `--param`, refusals and load
failures (piece c), and its wiring, exit codes and cleanup order (piece d).

Plan tests 5 (refusals), 5b (not elevated) and 6 (load failures); 6b and 6c are piece c's own (`prepare` on its own,
and the `--param` values reaching the extras). Piece d1: tests 7, 9, 13, 14 and 16 on the `sim` rig below, the trip
built from the session's objects (9b and the trip walker's 20 s leg limit), and `end_reason` / `between_legs` on their
own. Piece d2 (RUNE251-U28b): tests 11, 12, 13b-13e and amendment (5)'s F12 during a trip's walk, each with a real
`RuneTrip` on the simulator, and test 17 (the imports, in a child interpreter). Piece e (RUNE252-U29a): the rune keys of
`session.json` and `stop.json` (tests 8, 8b and 10, test 15 inside 9b, the stop at the countdown, the keys on their
own) and their assertions in tests 7, 11, 12, 13b-13e and amendment (5) (Ruling [local] RUNE251-U28-D2KEYS).

The rig is slim on purpose: nothing here gets as far as a walk. Every seam that could block or reach hardware
(`_wait_first_frame`, `_make_link`, `_make_clock`, `_make_stop_control`, the extras' `start_capture`) is replaced by one
that records its name and raises `AssertionError`, so a mutant that lets a refused run go on fails at once and cannot
hang; `call_main` also runs `main` on a thread it gives up on after `MAIN_TIMEOUT_S`. The model loaders are replaced too:
no test starts a camera, a link, a model load of real weights or a key.
"""

import contextlib
import dataclasses
import json
import os
import subprocess
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest
from returns.result import Failure, Result, Success
from rune_fakes import (FakeArrowDetector, FakeClock, FakeFrames, FakeLocator, FakePanelDetector, FakeShared,
                        FakeWatch, ScriptedAttempts)

from src.classes.classes import Kanna
from src.input import input_layer
from src.input.input_layer import InputLayer
from src.input.link import InputError
from src.route import runtime, session, walk
from src.route.leg_log import LegOutcome, LegRecord
from src.route.ports import STALE
from src.route.ropes import RopeZones
from src.route.sim.link import SimClock, SimLink, SimPositionSource, read_of
from src.route.sim.world import NoiseConfig, SimParams, SimWorld, load_terrain
from src.route.walker import RouteWalker, RunSummary
from src.rune_solver import attempt_log, run, spawn, spinning
from src.rune_solver import trip as trip_module
from src.rune_solver.attempt_log import AttemptOutcome, JsonlRuneLog
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.harness import blind_labels
from src.rune_solver.policy import VisitLimit
from src.rune_solver.rotation import RuneRotation
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.runtime import PrintingRuneSink
from src.rune_solver.spawn import RuneMatch
from src.rune_solver.trip import RuneTrip, ground_point, in_reach
from src.rune_solver.trip_graph import TripWalker
from src.rune_solver.watch import RuneSighting

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
TERRAIN = REPO / "tests" / "fixtures" / "ff2_terrain.json"
STAMP = "2026-12-14T120000Z"
MAIN_TIMEOUT_S = 30.0
OUT_NAMES = session.OUT_FILES + (attempt_log.ATTEMPTS_FILE,)  # the nine names an --out must not hold
REAL_LOAD_DETECTORS = run._load_detectors  # before any test patches it
REAL_WARM_UP = run._warm_up
MODEL_LINES = (("rune models ready", False), ("warning: slow", True))  # a stand-in for `_warm_up`'s console lines
RUNE_SESSION_KEYS = {"rune_params", "rune_param_overrides", "spinning_method", "accuracy_unverified", "rune_min_score",
                     "trips_dir"}
RUNE_STOP_KEYS = {"rune_trips", "rune_sightings", "rune_ended_by", "watch_started_ns", "watch_period_s", "run_end_ns"}
SESSION_STOP_KEYS = {"reason", "error", "trigger_ns", "trigger_source"}  # what the session itself writes in stop.json


class _FixedNow(datetime):
    """`run.datetime`: `now()` is one fixed moment, so the stamp (and so the trips folder) is known to the test."""

    @classmethod
    def now(cls, tz=None):
        return datetime(2026, 12, 14, 12, 0, 0, tzinfo=tz)


def call_main(argv: list[str], entry: Callable[[list[str]], int] | None = None) -> int:
    """`run.main(argv)` (or `entry(argv)`) on a thread, with a time limit: a hang is a failure, not a stuck test run."""
    box: dict = {}

    def target() -> None:
        try:
            box["code"] = (run.main if entry is None else entry)(argv)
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

    def load_character():
        env.calls.append("load_character")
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
    monkeypatch.setattr(run, "_load_character", load_character)
    monkeypatch.setattr(run, "_load_detectors", load_detectors)
    monkeypatch.setattr(run, "_warm_up", lambda panel, arrow: Success(()))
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
    ("param_int_field_given_a_float", ["--param", "same_platform_px=2.5"], True, "same_platform_px"),
    ("param_nan", ["--param", "panel_wait_s=nan"], True, "panel_wait_s"),
    ("param_inf", ["--param", "burst_s=inf"], True, "burst_s"),
    ("param_zero_where_above_zero", ["--param", "burst_s=0"], True, "burst_s"),
    ("param_zero_walks", ["--param", "approach_walks=0"], True, "approach_walks"),
    ("param_negative_distance", ["--param", "reach_px=-1"], True, "reach_px"),
    ("param_retry_wait_s_is_the_specs", ["--param", "retry_wait_s=2"], True, "retry_wait_s"),
    ("param_retry_wait_s_any_value", ["--param", "retry_wait_s=9"], True, "retry_wait_s"),
    ("param_exact_px_zero", ["--param", "exact_px=0"], True, "exact_px"),
    ("param_clear_px_zero", ["--param", "clear_px=0"], True, "clear_px"),
    ("param_step_px_zero", ["--param", "step_px=0"], True, "step_px"),
    ("param_step_px_not_clear", ["--param", "step_px=8"], True, "step_px must be at least clear_px, got 8 and 9"),
    ("param_clear_px_past_the_step", ["--param", "clear_px=15"], True, "got 14 and 15"),
    ("param_clear_px_under_the_watchs", ["--param", "clear_px=8"], True, "clear_px must be at least 9"),
    ("param_clear_and_step_px_under_it", ["--param", "clear_px=7", "--param", "step_px=7"], True,
     "clear_px must be at least 9"),
    ("param_clear_look_s_zero", ["--param", "clear_look_s=0"], True, "clear_look_s"),
    ("param_look_limit_s_zero", ["--param", "look_limit_s=0"], True, "look_limit_s"),
    ("param_panel_life_s_zero", ["--param", "panel_life_s=0"], True, "panel_life_s"),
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


@pytest.mark.parametrize("value", ["2", "9"])
def test_5_the_retry_wait_refusal_says_the_ruled_words(rig, capsys, value):  # RUNE250-U27-D1
    assert rig.main("--param", f"retry_wait_s={value}") == 2
    assert capsys.readouterr().err == ("error: --param retry_wait_s cannot be changed: "
                                       "the rune design fixes the wait after a failed solve at 2 s\n")


@pytest.mark.parametrize("value", ["0.5", "3"])
def test_params_refuse_unreached_wait_s(rig, capsys, value):  # Hong's number too (H193)
    assert rig.main("--param", f"unreached_wait_s={value}") == 2
    assert capsys.readouterr().err == ("error: --param unreached_wait_s cannot be changed: the rune design fixes the "
                                       "wait after a rune that was not reached at 0.5 s\n")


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
                  "--param", "approach_walks=2", "--param", "bad_minimap_stop_s=3", "--param", "exact_px=1"],
                 id="int_and_float_fields"),
    pytest.param(["--param", "reach_px=6.5"], id="reach_px_takes_a_decimal"),
    pytest.param(["--param", "clear_px=9"], id="clear_px_takes_the_watchs_own"),
    pytest.param(["--param", "clear_px=15", "--param", "step_px=15", "--param", "clear_look_s=2", "--param", "look_limit_s=5.5",
                  "--param", "panel_life_s=11"], id="the_judgings_numbers"),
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


def test_6_a_character_icon_for_the_watch_that_cannot_load_exits_5_naming_it(rig, monkeypatch, capsys):
    def load_character():
        rig.calls.append("load_character")
        return Failure("cannot read the icon image chr.png")

    monkeypatch.setattr(run, "_load_character", load_character)
    assert rig.main() == 5
    assert "error: character icon: cannot read the icon image chr.png" in capsys.readouterr().err
    assert rig.calls == ["make_positions", "load_locator", "load_character"]  # before the models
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
    assert rig.calls == ["make_positions", "load_locator", "load_character"]
    assert loads == (["panel"] if panel_fails else ["panel", "arrow"])  # the panel model first, then the arrow model
    assert not _connected(rig)
    assert not rig.out.exists() and not rig.trips.exists()


# ---- this piece's own: `prepare` on its own, and the --param values reaching the extras ---------------------------------

def test_6b_prepare_loads_both_icons_then_both_models_and_the_shipped_solver(rig):
    locator, character, panel, arrow = object(), object(), object(), object()
    loads = []
    extras = run.RuneRunExtras(
        RuneParams(), {}, rig.trips,
        load_locator=lambda: loads.append("icon") or Success(locator),
        load_character=lambda: loads.append("character") or Success(character),
        load_detectors=lambda: loads.append("models") or Success((panel, arrow)),
        **UNUSED_SEAMS | {"warm_up": lambda *models: loads.append(models) or Success(MODEL_LINES)}, watch_period_s=1.0)
    assert extras.prepare() == Success(None)
    assert loads == ["icon", "character", "models", (panel, arrow)]
    assert (extras._locator, extras._character, extras._panel, extras._arrow) == (locator, character, panel, arrow)
    assert extras._spin is spinning.shipped_solver()


class _TimedModels:
    """Both detectors in one: each call takes the next of `took` seconds; the shapes they were given are in `shapes`."""

    def __init__(self, took, answers=()) -> None:
        self.now, self._took, self._answers = 0.0, list(took), list(answers)
        self.shapes: list = []

    def _run(self, name: str, picture: np.ndarray):
        assert not picture.any()
        self.shapes.append((name, picture.shape))
        self.now += self._took.pop(0)
        return self._answers.pop(0) if self._answers else Success(None)

    def find(self, picture):
        return self._run("panel", picture)

    def boxes(self, picture):
        return self._run("arrow", picture)


@pytest.mark.parametrize(("second", "warned"), [((0.29, 0.50), False), ((0.31, 0.10), True)])
def test_warm_up_runs_each_model_twice_and_warns_when_the_panel_model_is_slow(second, warned):
    """The first run of a model is slow and must not be the one that reads a rune's panel; what counts for the farm's
    0.7 s is the panel model's second run, 0.3 s: the farm is told before the arrow model runs (DES-B5a 2.4)."""
    models = _TimedModels((1.5, 0.5, *second))
    lines = REAL_WARM_UP(models, models, now_s=lambda: models.now).unwrap()  # type: ignore[arg-type]
    assert models.shapes == [("panel", (1080, 1920, 3)), ("arrow", (1080, 1920, 3))] * 2
    assert lines[0] == (f"rune models ready: first run 1.50 s (panel) and 0.50 s (arrows), second run {second[0]:.2f} s "
                        f"and {second[1]:.2f} s", False)
    assert [is_error for _, is_error in lines[1:]] == ([True] if warned else [])
    if warned:
        assert lines[1][0] == ("warning: looking for the rune panel takes 0.31 s a picture on this PC (more than 0.3 s), "
                               "so a farm run may take the panel for an unknown window and stop")


@pytest.mark.parametrize(("answers", "text"), [((Failure("no memory"),), "panel model: no memory"),
                                               ((Success(None), Failure("no memory")), "arrow model: no memory")])
def test_6_a_model_that_cannot_run_exits_5_naming_it(rig, monkeypatch, capsys, answers, text):
    models = _TimedModels((0.1,) * 4, answers)
    monkeypatch.setattr(run, "_load_detectors", lambda: Success((models, models)))
    monkeypatch.setattr(run, "_warm_up", REAL_WARM_UP)
    assert rig.main() == 5
    assert f"error: {text}" in capsys.readouterr().err
    assert not _connected(rig) and not rig.out.exists() and not rig.trips.exists()


@pytest.mark.slow
def test_warm_up_on_the_shipped_models():
    lines = REAL_WARM_UP(*REAL_LOAD_DETECTORS().unwrap()).unwrap()
    assert lines[0][0].startswith("rune models ready: first run ")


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
    assert [type(v) for v in overrides.values()] == [float, float, int]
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
    monkeypatch.setattr(run, "_WATCH_PERIOD_S", 2.5)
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
    for name in ("_load_locator", "_load_character", "_load_detectors", "_warm_up", "_make_camera", "_start_capture",
                 "_make_frames", "_make_watch"):
        assert getattr(extras, name) is getattr(run, name)  # the module's seams as main read them (piece d)
    assert extras._watch_period_s == 2.5  # stop.json's watch_period_s: _WATCH_PERIOD_S as main read it (piece e)
    assert extras.stop_keys()["watch_period_s"] == 2.5  # the key the file gets, not the default 1.0 (U29R m1, K14)


# ---- piece d (RUNE251-U28): the wiring, the exit codes and the cleanup order, over the simulator --------------------------

def _must_not_be_called(*args, **kwargs):
    raise AssertionError("this seam must not be reached")


UNUSED_SEAMS = dict(warm_up=_must_not_be_called, make_camera=_must_not_be_called, start_capture=_must_not_be_called,
                    make_frames=_must_not_be_called, make_watch=_must_not_be_called)


class LinkWrap:
    """B10's SimLink plus `connect` and `close`, recording calls into the shared `log` (copied from
    tests/route/test_walk_cli.py: test directories are not packages)."""

    def __init__(self, inner: SimLink, log: list[str]) -> None:
        self.inner = inner
        self.log = log
        self.connect_result: Result[None, str] = Success(None)
        self.plays = 0
        self.after_play: Callable[[], None] | None = None  # runs after each play returns (piece d2: F12 mid-walk)

    def connect(self):
        return self.connect_result

    def play(self, steps):
        self.plays += 1
        result = self.inner.play(steps)
        if self.after_play is not None:
            self.after_play()
        return result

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

    def now_ns(self) -> int:  # `FakeFrames` stamps its frames with it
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
    `FakeLocator`, `_load_character` -> the sentinel `character`, `_load_detectors` -> (`FakePanelDetector`,
    `FakeArrowDetector`), `_make_watch` -> a `FakeWatch` on the SimClock showing `script` (kept in `watches`, its start
    and stop in `log`; the character it got in `characters`), `_RUNS_ROOT` and `_TRIPS_ROOT` under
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
                          character=object(), characters=[],
                          watch_stop_raises=None, trips_root=tmp_path / "trips")
    env.trips = env.trips_root / STAMP
    env.link = LinkWrap(SimLink(world, clock, params), env.log)
    env.positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))
    env.frames = FakeFrames([np.zeros((8, 8, 3), np.uint8)])

    def make_camera():
        env.cameras.append(object())
        return env.cameras[-1]

    def make_watch(shared, locator, clk, character):
        env.characters.append(character)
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
    monkeypatch.setattr(run, "_load_character", lambda: Success(env.character))
    monkeypatch.setattr(run, "_load_detectors",
                        lambda: Success((FakePanelDetector([None]), FakeArrowDetector([()]))))
    monkeypatch.setattr(run, "_warm_up", lambda panel, arrow: Success(MODEL_LINES))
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
    if watched:  # the walk ran and failed: stop.json still has the rune keys (stop_keys never raises; U25R)
        stop_json = _json(sim.out / "stop.json")
        assert stop_json["reason"] == "error" and RUNE_STOP_KEYS <= set(stop_json)
        assert (stop_json["rune_trips"], stop_json["rune_sightings"], stop_json["rune_ended_by"]) == ([], [], None)
        started, ended = stop_json["watch_started_ns"], stop_json["run_end_ns"]
        assert isinstance(started, int) and isinstance(ended, int) and started <= ended  # after_walk also on a raise


def _frame_capture(frame: np.ndarray) -> Callable[..., None]:
    """A capture seam (`walk`'s or `run`'s) that puts `frame` into the shared frame: the first frame, so the session
    writes the step log, `map.csv` and `minimap.png` (test_walk_cli.py's `start_capture` with a frame)."""
    def start_capture(shared, *camera) -> None:
        with shared.minimap_frame_lock:
            shared.minimap_frame = frame
    return start_capture


def _walk_run(monkeypatch, sim, tmp_path, frame: np.ndarray, *extra: str) -> Path:
    """`walk.main` on a fresh copy of the `sim` rig (the same terrain, start, seeds and SimClock start) with `frame` as
    its first frame, into its own folder: what a walk writes for the same command (plan test 8). The input layer is on
    the rune run's clock again after it."""
    rg = session._load_route(FIXTURE, Kanna()).unwrap()[0]
    clock, params = SimClock(), SimParams()
    world = SimWorld(load_terrain(TERRAIN).unwrap(), rg.reach_h, rg.reach_v, params, NoiseConfig.off(),
                     np.random.default_rng(0), (113.0, 60.0))
    link = LinkWrap(SimLink(world, clock, params), [])
    positions = SimPositionSource(world, clock, 0.0, np.random.default_rng(1))
    seams = {"_start_capture": _frame_capture(frame), "_wait_first_frame": lambda shared, timeout_s: Success(None),
             "_make_positions": lambda shared: positions, "_make_link": lambda: link, "_make_clock": lambda: clock,
             "_make_stop_control": lambda on_stop, *, log: FakeStop(on_stop, [], Success(None), False),
             "_is_elevated": lambda: True, "_countdown_s": 0}
    for name, value in seams.items():
        monkeypatch.setattr(walk, name, value)
    monkeypatch.setattr(input_layer, "_clock", clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", clock.sleep)
    out = tmp_path / "walk"
    assert call_main(["--map", str(FIXTURE), "--supervised", "--out", str(out), *extra], walk.main) == 0
    monkeypatch.setattr(input_layer, "_clock", sim.clock.now_ns)
    monkeypatch.setattr(input_layer, "_sleep", sim.clock.sleep)
    return out


def test_attach_gives_the_watch_the_character_locator_that_prepare_loaded(sim):
    assert sim.main("--laps", "1") == 0
    assert sim.characters == [sim.character]


def test_the_watch_the_seam_makes_finds_the_dot_with_the_character_locator():
    """DES-B5a 2.6 through the real seams and the real character icon: a look without a match counts only when the
    locator finds her dot at least 9 px from the rune."""
    character = run._load_character().unwrap()
    icon = cv2.cvtColor(cv2.imread(str(REPO / "assets" / "chr" / "chr.png")), cv2.COLOR_BGR2RGB)
    mask = cv2.imread(str(REPO / "assets" / "chr" / "chr_mask.png"), cv2.IMREAD_GRAYSCALE) > 0
    height, width = mask.shape

    def frame(dot: tuple[int, int] | None) -> np.ndarray:
        grey = np.random.default_rng(0).integers(20, 60, size=(60, 160, 1), dtype=np.uint8)
        picture = np.repeat(grey, 3, axis=2)
        if dot is not None:
            left, top = dot[0] - width // 2, dot[1] - height // 2
            picture[top:top + height, left:left + width][mask] = icon[mask]
        return picture

    shared = FakeShared()
    locator = FakeLocator(shared, [Success((RuneMatch((80, 30), 0.9),)), Success(())])
    watch = run._make_watch(shared, locator, FakeClock(), character)

    def look(dot: tuple[int, int] | None):
        shared.minimap_frame = frame(dot)
        return watch.look()

    first = look(None)
    assert first is not None and first.present
    assert look((86, 30)) == first  # her dot covers the rune's place
    assert look(None) == first  # the dot not found
    absent = look((120, 30))
    assert absent is not None and (absent.present, absent.looks_absent) == (False, 1)


def test_8_no_rune_one_lap_writes_what_a_walk_writes_plus_the_rune_keys(sim, monkeypatch, capsys, tmp_path):
    """Plan test 8: no rune (`FakeWatch` always None), `--laps 1` -> 0. `legs.jsonl`, `laps.jsonl`, the step log's steps,
    `map.csv` and `minimap.png` are what `walk.main` writes for the same command and seed; `rune_attempts.jsonl` is
    empty; `session.json` is the walk's keys (the same values, but the start time) plus the six rune keys, none a walk
    key; `stop.json` is the walk's (`max_laps`, no trigger) plus the six rune keys, none the session's: no trip, no
    sighting, `rune_ended_by` null, `watch_started_ns` set before the first leg and `run_end_ns` after the last (U28C's
    M24, U28R f1); no trips folder."""
    frame = np.full((12, 16, 3), 40, np.uint8)
    walked = _walk_run(monkeypatch, sim, tmp_path, frame, "--laps", "1", "--seed", "5")
    monkeypatch.setattr(run, "_start_capture", _frame_capture(frame))
    assert sim.main("--laps", "1", "--seed", "5") == 0
    for name in ("legs.jsonl", "laps.jsonl"):
        assert _lines(sim.out / name) == _lines(walked / name)
    assert _lines(sim.out / "steps.jsonl")[1:] == _lines(walked / "steps.jsonl")[1:]  # the header holds the wall clock
    for name in ("map.csv", "minimap.png"):
        assert (sim.out / name).read_bytes() == (walked / name).read_bytes()
    assert (sim.out / attempt_log.ATTEMPTS_FILE).read_text(encoding="utf-8") == ""
    session_json, walk_session = _json(sim.out / "session.json"), _json(walked / "session.json")
    assert RUNE_SESSION_KEYS.isdisjoint(walk_session) and set(session_json) == set(walk_session) | RUNE_SESSION_KEYS
    assert ({k: session_json[k] for k in walk_session if k != "start_utc"}
            == {k: v for k, v in walk_session.items() if k != "start_utc"})
    assert {k: session_json[k] for k in RUNE_SESSION_KEYS} == {
        "rune_params": dataclasses.asdict(RuneParams()), "rune_param_overrides": {},
        "spinning_method": spinning.METHOD_NAME, "accuracy_unverified": spinning.ACCURACY_UNVERIFIED,
        "rune_min_score": spawn.MIN_SCORE, "trips_dir": str(sim.trips)}
    stop_json, walk_stop = _json(sim.out / "stop.json"), _json(walked / "stop.json")
    assert walk_stop == {"reason": "max_laps", "trigger_ns": None, "trigger_source": None}
    assert set(stop_json) == set(walk_stop) | RUNE_STOP_KEYS and {k: stop_json[k] for k in walk_stop} == walk_stop
    assert {k: stop_json[k] for k in ("rune_trips", "rune_sightings", "rune_ended_by", "watch_period_s")} == {
        "rune_trips": [], "rune_sightings": [], "rune_ended_by": None, "watch_period_s": run._WATCH_PERIOD_S}
    legs = _lines(sim.out / "legs.jsonl")
    started, ended = stop_json["watch_started_ns"], stop_json["run_end_ns"]
    assert isinstance(started, int) and isinstance(ended, int)
    assert started <= legs[0]["start_ns"] < legs[-1]["end_ns"] == ended  # nothing moves the clock after the last hook
    assert not sim.trips.exists()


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
    assert "rune models ready" in out
    assert out.index("spinning arrows:") < out.index("Focus the game window.")
    assert _json(sim.out / "stop.json")["reason"] == "max_laps"
    assert (sim.out / attempt_log.ATTEMPTS_FILE).read_text(encoding="utf-8") == ""
    assert not sim.trips.exists()  # no trip, so nothing saved


def test_9b_and_15_the_runs_one_trip_is_built_from_the_sessions_objects(sim, monkeypatch, capsys):
    """One `RuneTrip` per run, built in `attach` from the session's own objects: the map, generator, walker config
    (H153's 20 s leg limit: the trip walker's leg limit), frame waiter, ropes (not `RopeZones.EMPTY`: the fixture map
    has a rope file, RUNE223-C3), layer, position source, clock and console line; the frames on the one camera; the
    attempt log through `PrintingRuneSink`; the run's params; the saved bursts under the stamped trips folder. Plan test
    15 too: `--param reach_px=5` is the trip's `reach_px` and `session.json`'s `rune_param_overrides` (piece e)."""
    built = []
    real = run.RuneTrip

    def recording(*args, **kwargs):
        built.append((args, kwargs))
        return real(*args, **kwargs)

    monkeypatch.setattr(run, "RuneTrip", recording)
    sim.character = SimpleNamespace(locate=lambda frame: Success((frame, 1)) if frame else Failure("miss"))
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
    session_json = _json(sim.out / "session.json")
    assert session_json["rune_param_overrides"] == {"reach_px": 5}
    assert session_json["rune_params"] == dataclasses.asdict(RuneParams(reach_px=5))
    assert kwargs["ropes"] is parts.ropes and parts.ropes is not RopeZones.EMPTY
    assert kwargs["save_dir"] == sim.trips and kwargs["use_stimulus"] is True
    assert (kwargs["dot"](7), kwargs["dot"](0)) == ((7, 1), None)  # her dot for the judging: the character locator's
    assert extras._rotation._stop_walker == parts.walker.stop_now
    assert extras._rotation._watch is watch and extras._trip_log._trip is not None
    capsys.readouterr()
    kwargs["log"]("a rope notice")  # the trip's console line is the session's, with the error flag (RUNE235-U22R1-D1)
    assert capsys.readouterr() == ("", "a rope notice\n")


@pytest.mark.slow  # a subprocess (tests/CLAUDE.md, Speed)
def test_the_command_reaches_main():
    """`python -m src.rune_solver.run` ends with `main`'s own code and text (here its first refusal, before anything
    starts); it was switched off from B5a U6b to U7a."""
    done = subprocess.run([sys.executable, "-m", "src.rune_solver.run", "--map", str(FIXTURE)], cwd=REPO,
                          capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL,
                          env={**os.environ, "HELIX_NO_ELEVATE": "1"})
    assert (done.returncode, done.stdout) == (2, "")
    assert done.stderr == ("error: the rune run sends keys to the game; run it only while you watch, with "
                           "--supervised\n")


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


@pytest.mark.slow
def test_17_importing_run_and_runtime_loads_no_capture_model_or_vision_module():
    """Under `python -I` (the repo root put on `sys.path` by hand, as `-I` drops the current folder), importing the run
    and the runtime loads no `bettercam`, `src.vision`, `ultralytics`, `torch` or `torchvision` module: the camera and
    the models are loaded only when a run starts (`_make_camera`'s function-level import, `prepare`)."""
    code = ("import sys; sys.path.insert(0, '.'); import src.rune_solver.run, src.rune_solver.runtime; "
            "print(sorted(m for m in sys.modules if m.split('.')[0] in "
            "('bettercam', 'ultralytics', 'torch', 'torchvision') or m == 'src.vision' or m.startswith('src.vision.')))")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "[]"


# ---- piece d2 (RUNE251-U28b): real trips on the simulator ---------------------------------------------------------------
# Each test runs `run.main` on the `sim` rig with a real `RuneTrip`: rune 1 shows at one hook (`_show_rune`). Their
# `stop.json` rune keys (`rune_trips`, `rune_ended_by`, `run_end_ns`) are piece e's (RUNE252-U29a; Ruling [local]
# RUNE251-U28-D2KEYS).

FAR_RUNES = ((90, 56), (120, 56), (70, 56))  # floor icons (test_trip.py's FLOOR_RUNE first): ground 4 px below each
UNLINKED_RUNE = (150, 9)  # test_trip.py's T1 rune: ground (150, 13), a point no link of the FF2 map reaches


def _xy(pos) -> str:
    return f"({pos[0]}, {pos[1]})"


def _show_rune(monkeypatch, sim, where: tuple[int, int], place=None, then=None) -> list:
    """Rune 1 shows (present, first seen now) at the hook after leg `where` = (lap, leg), just before the rotation looks:
    at `place(read)`, `read` being where the walker would read the character then, or 1 px above `read` (in reach: |dy|
    3 from its ground point, the `same_platform_px` edge, as test_trip.py's IN). `then()` runs after it is added.
    Returns `[(pos, read, plays)]`: the rune's position, that read and the link's play count at that moment."""
    original = RuneRotation.__call__
    shown: list = []

    def call(self, ev) -> None:
        if (ev.lap, ev.leg) == where and not shown:
            now = sim.clock.now_ns()
            read = read_of(sim.world.position_at(now), sim.world.params)  # no rng draw, unlike the source's read
            pos = (read[0], read[1] - 1) if place is None else place(read)  # ground 4 px below: |dy| 3
            shown.append((pos, read, sim.link.plays))
            sim.watches[0].add(now, RuneSighting(1, pos, now, now, True, 0, None))
            if then is not None:
                then()
        original(self, ev)

    monkeypatch.setattr(RuneRotation, "__call__", call)
    return shown


def _far(read) -> tuple[int, int]:
    """A floor rune out of reach of `read`, so the trip's approach walks (`walk_leg`) before any attempt."""
    return next(pos for pos in FAR_RUNES if not in_reach(read, pos, RuneParams()))


def _no_move(lap: int, leg: int, outcome: LegOutcome, off_graph: int = 0) -> LegRecord:
    return LegRecord(lap, leg, (0, 0), (1, 1), 0, 1, outcome, (), 0, off_graph, 0)


def _in_order(text: str, lines: list[str]) -> None:
    """Each of `lines` is a whole line of `text`, in this order."""
    got = text.splitlines()
    at = [got.index(line) for line in lines]
    assert at == sorted(at), (lines, got)


class _ErrMarked:
    """`sys.stderr` for one run: each error line goes to `out`, marked `[err] `, so the two streams keep one order
    (`session._print_line` reads `sys.stderr` at each call)."""

    def __init__(self, out) -> None:
        self._out = out

    def write(self, text: str) -> int:
        return self._out.write(text if text == "\n" else "[err] " + text)

    def flush(self) -> None:
        self._out.flush()


def _stopped_after(legs: list[dict], where: tuple[int, int]) -> None:
    """The leg after `where` is `STOPPED` with no moves and nothing follows it (B's walker writes it, N4 B5)."""
    assert [(leg["lap"], leg["leg"]) for leg in legs[-2:]] == [where, (where[0], where[1] + 1)]
    assert legs[-1]["outcome"] == "stopped" and legs[-1]["moves"] == []


def test_8b_a_rune_the_walker_never_trips_is_in_rune_sightings_only(sim, monkeypatch, capsys):
    """Plan test 8b (PC201-FIX I1, PC202-FIX I-A): rune 1 shows in reach where the last leg of `--laps 1` ends (T, the
    last hook) and rune 2, at another place, from T + 1 s, inside the trip's 2 s retry wait after attempt 1 failed;
    the wait finds rune 2, a new rune number, so rune 1 is gone (R9) and the script's SOLVED is never asked for. No
    hook follows, so rune 2 is never tripped: `rune_trips` holds rune 1 only, `rune_sightings` both, rune 2 first seen
    no later than `run_end_ns`; exit 0, `rune_ended_by` and `trigger_ns` null."""
    last = len(sim.rotation) - 1
    added = []

    def rune_2() -> None:
        [(pos, read, plays)] = shown
        t_ns = sim.clock.now_ns() + 1_000_000_000
        added.append((next(p for p in FAR_RUNES if p != tuple(pos)), t_ns))
        sim.watches[0].add(t_ns, RuneSighting(2, added[0][0], t_ns, t_ns, True, 0, t_ns - 1_000_000_000))

    shown = _show_rune(monkeypatch, sim, (1, last), then=rune_2)
    scripted = ScriptedAttempts([AttemptOutcome.FAILED, AttemptOutcome.SOLVED]).install(monkeypatch, trip_module)
    assert sim.main("--laps", "1") == 0
    [(pos, read, plays)] = shown
    [(other, t2)] = added
    assert len(scripted.attempts) == 1  # the SOLVED is never asked for
    assert [rec["outcome"] for rec in _lines(sim.out / attempt_log.ATTEMPTS_FILE)] == ["failed", "rune_gone"]
    legs = _lines(sim.out / "legs.jsonl")
    assert (legs[-1]["lap"], legs[-1]["leg"]) == (1, last)
    stop_json = _json(sim.out / "stop.json")
    [trip] = stop_json["rune_trips"]
    t1 = trip["first_seen_ns"]
    assert t1 == legs[-1]["end_ns"]  # T: the hook after the last leg
    assert (trip["rune"], trip["lap"], trip["leg"], trip["outcome"], trip["attempts"], trip["lost"]) == (
        1, 1, last, "rune_gone", 2, None)
    assert stop_json["rune_sightings"] == [
        {"rune": 1, "pos": list(pos), "first_seen_ns": t1, "prev_look_ns": None, "last_seen_ns": t1},
        {"rune": 2, "pos": list(other), "first_seen_ns": t2, "prev_look_ns": t2 - 1_000_000_000, "last_seen_ns": t2}]
    assert t1 < t2 <= stop_json["run_end_ns"]
    assert (stop_json["reason"], stop_json["rune_ended_by"], stop_json["trigger_ns"]) == ("max_laps", None, None)


def test_10_one_trip_solved_mid_run_is_in_rune_trips_and_rune_sightings(sim, monkeypatch, capsys):
    """Plan test 10: rune 1 shows in reach where leg (1, 2) ends and is absent after the trip (RR71b N2, as C19 test 12);
    `ScriptedAttempts` SOLVED -> exit 0, one attempt record (`solved`), its console line, the next leg record is (1, 3);
    `stop.json` `rune_trips` holds the one trip (rune 1, its first_seen_ns, lap 1, leg 2, `solved`, 1 attempt, not
    lost, ended after the attempt's 2 s) and `rune_sightings` that one rune."""
    shown = _show_rune(monkeypatch, sim, (1, 2))

    def takes_2_s(k: int) -> None:
        sim.clock.sleep(2.0)
        result, judged = scripted._current
        scripted._current = dataclasses.replace(result, t_keys_done_ns=sim.clock.now_ns()), judged

    scripted = ScriptedAttempts([AttemptOutcome.SOLVED], on_attempt=takes_2_s).install(monkeypatch, trip_module)
    real_run = RuneTrip.run

    def trip_run(self, sighting, lap, leg):
        result = real_run(self, sighting, lap, leg)
        sim.watches[0].add(sim.clock.now_ns(), dataclasses.replace(sighting, present=False, looks_absent=1))
        return result

    monkeypatch.setattr(RuneTrip, "run", trip_run)
    assert sim.main("--laps", "1") == 0
    [(pos, read, plays)] = shown
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "solved"
    assert "rune 1 attempt 1: solved" in capsys.readouterr().out.splitlines()  # no "save: ...": the case was saved
    pairs = [(leg["lap"], leg["leg"]) for leg in _lines(sim.out / "legs.jsonl")]
    assert pairs[pairs.index((1, 2)) + 1] == (1, 3)
    stop_json = _json(sim.out / "stop.json")
    [trip] = stop_json["rune_trips"]
    first, end = trip["first_seen_ns"], trip["end_ns"]
    assert trip == {"rune": 1, "pos": list(pos), "first_seen_ns": first, "prev_look_ns": None, "lap": 1, "leg": 2,
                    "outcome": "solved", "attempts": 1, "lost": None, "end_ns": end}
    assert first + 2_000_000_000 <= end <= stop_json["run_end_ns"]
    assert stop_json["rune_sightings"] == [
        {"rune": 1, "pos": list(pos), "first_seen_ns": first, "prev_look_ns": None, "last_seen_ns": first}]
    assert (stop_json["reason"], stop_json["rune_ended_by"]) == ("max_laps", None)
    # The sign-off can read what a run writes, and finds the round of its case; one rune is not ten.
    assert blind_labels.main(["signoff", "--runs", str(sim.out)]) == 1
    text = capsys.readouterr().out
    assert "; solved; 1 try\n" in text and "without one: 1\n" in text


def test_a_stop_at_the_countdown_writes_the_watch_start_and_no_run_end(sim, monkeypatch, capsys):
    """F12 right after the watch started, before the walk: `stop.json` reason `cancelled`, exit 0, no key;
    `watch_started_ns` set, `run_end_ns` null (the walker never ran), no trip and no sighting (plan C20 `stop_keys`)."""
    original = run.RuneRunExtras.before_countdown

    def before_countdown(self) -> None:
        original(self)
        sim.stops[0].trigger("hotkey")

    monkeypatch.setattr(run.RuneRunExtras, "before_countdown", before_countdown)
    assert sim.main("--laps", "1") == 0
    assert sim.link.plays == 0
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("cancelled", "hotkey")
    assert isinstance(stop_json["watch_started_ns"], int)
    assert {k: stop_json[k] for k in RUNE_STOP_KEYS - {"watch_started_ns"}} == {
        "rune_trips": [], "rune_sightings": [], "rune_ended_by": None, "watch_period_s": run._WATCH_PERIOD_S,
        "run_end_ns": None}


def test_11_f12_in_the_middle_of_an_attempt_releases_the_keys_and_ends_the_run_stopped(sim, monkeypatch, capsys):
    """Review Focus 5, with the real `attempt` (C16): the rune shows in reach where leg (1, 2) ends; `FakeFrames` shows
    no panel and its third `full_frame` call presses F12 (the fake stop control runs `on_stop`, as the real worker
    would). The trip's stop event is set and the link saw `release_all` before `attempt` returned; no `sequence` was
    played, and no key at all after F12 (`link.plays` is what it was when F12 was pressed; U28R m2); the attempt
    record is `stopped`; the leg after the trip's leg is `STOPPED` with no moves and nothing follows
    it; exit 0, `stop.json` reason `stopped` from the hotkey."""
    sim.stop_calls_on_stop = True
    at_f12: list[int] = []

    def on_call(k: int) -> None:
        if k == 3:
            sim.log.append("F12")
            at_f12.append(sim.link.plays)
            sim.stops[0].trigger("hotkey")

    sim.frames = FakeFrames([np.zeros((8, 8, 3), np.uint8)], clock=_ClockNow(sim.clock), on_call=on_call)
    shown = _show_rune(monkeypatch, sim, (1, 2))
    real_attempt, real_sequence = trip_module.attempt, InputLayer.sequence
    sequences = []

    def attempt(*args, **kwargs):
        res = real_attempt(*args, **kwargs)
        sim.log.append("attempt returned")
        return res

    def sequence(self, keys, stimulus_ns=None):
        sequences.append(keys)
        return real_sequence(self, keys, stimulus_ns)

    monkeypatch.setattr(trip_module, "attempt", attempt)
    monkeypatch.setattr(InputLayer, "sequence", sequence)
    assert sim.main("--laps", "1") == 0
    [(pos, read, plays)] = shown
    assert sim.link.plays > plays  # the attempt's Space tap
    [extras] = sim.extras
    assert extras._trip_stop is not None and extras._trip_stop.is_set()
    f12, returned = sim.log.index("F12"), sim.log.index("attempt returned")
    assert "release_all" in sim.log[f12:returned]
    assert sequences == []
    [plays_at_f12] = at_f12
    assert sim.link.plays == plays_at_f12  # no key of any kind after F12 (a retried Space tap would count)
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "stopped"
    _stopped_after(_lines(sim.out / "legs.jsonl"), (1, 2))
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("stopped", "hotkey")
    assert stop_json["rune_ended_by"] == "stopped"


def test_amendment_5_f12_during_a_trips_walk_ends_the_trip_stopped_with_no_key_after_it(sim, monkeypatch, capsys):
    """Plan C20 amendment (5) (H157, R9b): the trip's stop event is the trip walker's stop flag, so F12 while the trip's
    approach walks (here right after the trip's first key) ends that walk and the trip `STOPPED`, and no key is sent
    after it; the leg after the trip's leg is `STOPPED` with no moves; exit 0."""
    sim.stop_calls_on_stop = True
    shown = _show_rune(monkeypatch, sim, (1, 2), place=_far)
    in_trip: list[bool] = []
    at_f12: list[int] = []
    real_run = RuneTrip.run

    def trip_run(self, sighting, lap, leg):
        in_trip.append(True)
        return real_run(self, sighting, lap, leg)

    def after_play() -> None:
        if in_trip and not at_f12:
            at_f12.append(sim.link.plays)
            sim.stops[0].trigger("hotkey")

    monkeypatch.setattr(RuneTrip, "run", trip_run)
    sim.link.after_play = after_play
    assert sim.main("--laps", "1") == 0
    [(pos, read, plays)] = shown
    assert at_f12 == [plays + 1]  # F12 right after the trip's first key, a walk_leg move (out of reach: no Space)
    assert sim.link.plays == at_f12[0]  # no key after it
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "stopped"
    _stopped_after(_lines(sim.out / "legs.jsonl"), (1, 2))
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("stopped", "hotkey")
    assert stop_json["rune_ended_by"] == "stopped"


@pytest.mark.parametrize("last", [False, True], ids=["mid_run", "last_leg_of_laps_1"])
def test_12_link_loss_in_a_trip_exits_1_with_reason_link_down(sim, monkeypatch, capsys, last):
    """With the real `attempt`: the rune shows in reach where the leg ends, so the trip's first play is the `Space` tap,
    and a `RuneTrip.run` wrapper arms `SimLink.fail_next` `LINK_LOST` first: the record is `link_down` and the run
    exits 1 with `stop.json` reason `link_down`. Mid-run the walker's summary says `stopped` and the leg after the
    trip's leg is `STOPPED` with no moves (N4 B5); after the last leg of `--laps 1` the lap record is written and no leg
    record follows the trip's leg, whatever the summary says (N4 B31, RR71b N3)."""
    where = (1, len(sim.rotation) - 1) if last else (1, 2)
    shown = _show_rune(monkeypatch, sim, where)
    real_run, real_walk = RuneTrip.run, RouteWalker.run
    summaries = []

    def trip_run(self, sighting, lap, leg):
        sim.link.inner.fail_next.append(InputError.LINK_LOST)
        return real_run(self, sighting, lap, leg)

    def walker_run(self):
        summaries.append(real_walk(self))
        return summaries[-1]

    monkeypatch.setattr(RuneTrip, "run", trip_run)
    monkeypatch.setattr(RouteWalker, "run", walker_run)
    assert sim.main("--laps", "1") == 1
    [(pos, read, plays)] = shown
    assert sim.link.plays == plays + 1  # the Space tap, which failed; no key after it
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "link_down"
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["rune_ended_by"]) == ("link_down", "link_down")
    [trip] = stop_json["rune_trips"]
    assert (trip["outcome"], trip["attempts"]) == ("link_down", 1)
    legs = _lines(sim.out / "legs.jsonl")
    if last:
        assert (legs[-1]["lap"], legs[-1]["leg"]) == where
        assert len(_lines(sim.out / "laps.jsonl")) == 1
    else:
        [summary] = summaries
        assert summary.unwrap().reason == "stopped"
        _stopped_after(legs, where)


def test_13b_character_lost_inside_a_trip_then_on_the_next_rotation_leg_exits_10(sim, monkeypatch, capsys):
    """N4 B6: the rune shows out of reach where leg (1, 2) ends; the trip's approach `walk_leg` times out with no move,
    so the trip ends `unreached` after one record (lost); the next rotation leg also times out with no move, so the
    session's lost-leg sink ends the run: exit 10, `stop.json` reason `no_position`."""
    sim.stop_calls_on_stop = True
    shown = _show_rune(monkeypatch, sim, (1, 2), place=_far)
    original = RouteWalker.walk_leg
    scripted = []

    def walk_leg(self, lap, leg, src, dst):
        trip = isinstance(self, TripWalker)
        if len(scripted) < 2 and trip == (not scripted):  # the trip's call first, then the next rotation leg's
            scripted.append((trip, lap, leg))
            return _no_move(lap, leg, LegOutcome.TIMED_OUT)
        return original(self, lap, leg, src, dst)

    monkeypatch.setattr(RouteWalker, "walk_leg", walk_leg)
    assert sim.main("--laps", "1") == 10
    assert shown and scripted == [(True, 1, 2), (False, 1, 3)]
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "unreached"
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_source"]) == ("no_position", "no_position")
    [trip] = stop_json["rune_trips"]
    assert (trip["outcome"], trip["attempts"], trip["lost"]) == ("unreached", 1, "no_position")
    legs = _lines(sim.out / "legs.jsonl")
    assert (legs[-2]["leg"], legs[-2]["outcome"], legs[-2]["moves"]) == (3, "timed_out", [])
    captured = capsys.readouterr()
    assert "character lost: " in captured.out + captured.err


C13C = [  # (id, what the trip's one walk_leg returns, the lost source, the attempt line's words)
    ("timed_out", (LegOutcome.TIMED_OUT, 0), "no_position", "timed out"),
    ("timed_out_off_graph", (LegOutcome.TIMED_OUT, 1), "off_graph", "timed out"),
    ("off_map", (LegOutcome.OFF_MAP, 0), "off_map", "ended off the map"),
]


@pytest.mark.parametrize(("record", "source", "words"), [row[1:] for row in C13C], ids=[row[0] for row in C13C])
def test_13c_character_lost_in_the_trip_after_the_last_leg_of_laps_1_exits_10(sim, monkeypatch, capsys, record,
                                                                               source, words):
    """U04-D1 (ruled A): the rune shows out of reach where the last leg of `--laps 1` ends, so the last hook's trip
    calls `walk_leg` once (the trip walker's call only is replaced; the rotation legs run on the sim) and ends lost; no
    rotation leg follows, so the run ends then: exit 10, reason the lost source, no trigger. Console, after the walk's
    lines: the trip's start line, its attempt line, `stopped: <source>`; no `character lost: ...` line (the trip's
    record never reaches the session's sink, hard rule 6)."""
    last = len(sim.rotation) - 1
    shown = _show_rune(monkeypatch, sim, (1, last), place=_far)
    original = RouteWalker.walk_leg
    scripted = []

    def walk_leg(self, lap, leg, src, dst):
        if not isinstance(self, TripWalker):
            return original(self, lap, leg, src, dst)
        scripted.append((lap, leg))
        return _no_move(lap, leg, *record)

    monkeypatch.setattr(RouteWalker, "walk_leg", walk_leg)
    assert sim.main("--laps", "1") == 10
    [(pos, read, plays)] = shown
    assert scripted == [(1, last)]
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["trigger_ns"], stop_json["trigger_source"]) == (source, None, None)
    [trip] = stop_json["rune_trips"]
    assert (trip["outcome"], trip["attempts"], trip["lost"]) == ("unreached", 1, source)
    assert isinstance(stop_json["run_end_ns"], int) and stop_json["run_end_ns"] >= trip["end_ns"]  # the run's end (H128)
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "unreached"
    assert len(_lines(sim.out / "laps.jsonl")) == 1
    legs = _lines(sim.out / "legs.jsonl")
    assert (legs[-1]["lap"], legs[-1]["leg"]) == (1, last)  # no leg record follows the last rotation leg
    captured = capsys.readouterr()
    target = ground_point(pos, RuneParams())  # the rune's node on the trip graph (C15 step 2)
    _in_order(captured.out, [f"rune 1 at {_xy(pos)}: trip starts after leg (1, {last})",
                             f"rune 1 attempt 1: unreached (walk to {_xy(target)} {words})", f"stopped: {source}"])
    assert "character lost" not in captured.out + captured.err


def test_13d_a_trips_no_route_after_the_last_leg_of_laps_1_exits_14_not_0(sim, monkeypatch, capsys):
    """RDEST242-ADJREV (b), 13c's twin: the rune shows where the map has no route to (T1's rune) after the last leg of
    `--laps 1`, and the fresh read is placed, so the last hook's trip ends `no_route` before any key; no rotation leg
    follows. Exit 14, not 0, and `stop.json` reason `no_route`, not `max_laps` (`end_reason` asks the rotation first).
    Console in this order: the trip's start line, the trip's plain line 4a (an error line), the attempt line, `stopped:
    no_route`."""
    last = len(sim.rotation) - 1
    shown = _show_rune(monkeypatch, sim, (1, last), place=lambda read: UNLINKED_RUNE)
    with contextlib.redirect_stderr(_ErrMarked(sys.stdout)):
        code = sim.main("--laps", "1")
    assert code == 14
    [(pos, read, plays)] = shown
    assert sim.link.plays == plays  # no key after the last rotation leg
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["rune_ended_by"]) == ("no_route", "no_route")
    [trip] = stop_json["rune_trips"]
    assert (trip["outcome"], trip["attempts"], trip["lost"]) == ("no_route", 1, None)
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "no_route"
    assert len(_lines(sim.out / "laps.jsonl")) == 1
    legs = _lines(sim.out / "legs.jsonl")
    assert (legs[-1]["lap"], legs[-1]["leg"]) == (1, last)
    out = capsys.readouterr().out
    [plain] = [line for line in out.splitlines() if line.startswith("[err] rune 1 at (150, 9): the map has no route")]
    _in_order(out, [f"rune 1 at (150, 9): trip starts after leg (1, {last})", plain,
                    f"rune 1 attempt 1: no_route (no path from {_xy(read)} to (150, 13))", "stopped: no_route"])


class _BadAfter:
    """The sim's position source; once `go()` has run, every read fails with `text` (`STALE`: no new picture; any other
    text: the dot not found)."""

    def __init__(self, inner, text: str) -> None:
        self.inner, self.text, self.bad = inner, text, False

    def go(self) -> None:
        self.bad = True

    def read(self):
        return Failure(self.text) if self.bad else self.inner.read()


@pytest.mark.parametrize("last", [False, True], ids=["mid_run", "last_leg_of_laps_1"])
@pytest.mark.parametrize("text", [STALE, "miss"], ids=["stale", "missed"])
def test_13e_a_trips_bad_minimap_exits_12(sim, monkeypatch, capsys, text, last):
    """H152 (BADPIC235-REPLAN-D1 = A), 13d's twin for exit 12: the rune shows at a hook and every position read after it
    is bad, so the trip's fresh read ends `bad_minimap` 10 s after it began, with no key; no rotation leg follows
    (mid-run the walker writes its `STOPPED` leg with no moves). Exit 12, `stop.json` reason `bad_minimap`, mid-run and
    after the last leg of `--laps 1` alike. Console in this order: the trip's start line, the approach's end line (an
    error line, H151), the attempt line with that line as its detail, `stopped: bad_minimap`."""
    where = (1, len(sim.rotation) - 1) if last else (1, 2)
    bad = _BadAfter(sim.positions, text)
    sim.positions = bad
    shown = _show_rune(monkeypatch, sim, where, then=bad.go)
    with contextlib.redirect_stderr(_ErrMarked(sys.stdout)):
        code = sim.main("--laps", "1")
    assert code == 12
    [(pos, read, plays)] = shown
    assert sim.link.plays == plays  # no key after the hook
    stop_json = _json(sim.out / "stop.json")
    assert (stop_json["reason"], stop_json["rune_ended_by"]) == ("bad_minimap", "bad_minimap")
    [trip] = stop_json["rune_trips"]
    assert (trip["outcome"], trip["attempts"], trip["lost"]) == ("bad_minimap", 1, None)
    [rec] = _lines(sim.out / attempt_log.ATTEMPTS_FILE)
    assert rec["outcome"] == "bad_minimap"
    legs = _lines(sim.out / "legs.jsonl")
    if last:
        assert (legs[-1]["lap"], legs[-1]["leg"]) == where
    else:
        _stopped_after(legs, where)
    out = capsys.readouterr().out
    [end_line] = [line[len("[err] "):] for line in out.splitlines() if line.startswith("[err] minimap problem:")]
    assert rec["detail"] == end_line
    _in_order(out, [f"rune 1 at {_xy(pos)}: trip starts after leg {_xy(where)}", f"[err] {end_line}",
                    f"rune 1 attempt 1: bad_minimap ({end_line})", "stopped: bad_minimap"])


# ---- end_reason and between_legs on their own (U04-D1 = A; RUNE249-C19R f1) ---------------------------------------------

def _bare_extras() -> run.RuneRunExtras:
    return run.RuneRunExtras(RuneParams(), {}, Path("unused"), load_locator=_must_not_be_called,
                             load_character=_must_not_be_called, load_detectors=_must_not_be_called, **UNUSED_SEAMS,
                             watch_period_s=1.0)


@pytest.mark.parametrize(("name", "args"), [
    ("farm_hooks", (None,)), ("use_running_capture", ()), ("view", ()), ("visit", (None, VisitLimit())),
    ("walk_to_stop", (None, (10, 20))), ("watch_fault", ()), ("farm_rune_extras", (Path("unused"),))])
def test_rune_stubs_say_that_they_are_not_built(name, args):
    """DES-B2b F1: what a farm run calls is there before B5b's V4 fills it in, and says so: an empty answer would make a
    farm run that never visits a rune look like a good one. V4 deletes this test."""
    owner = run if name == "farm_rune_extras" else _bare_extras()
    with pytest.raises(NotImplementedError, match="rune visits are built in B5b V4"):
        getattr(owner, name)(*args)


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


@pytest.mark.parametrize("left_out", ["prepare", "start_capture", "open", "all three"])
def test_attach_before_prepare_start_capture_and_open_raises_before_it_builds_anything(tmp_path, left_out):
    """U28R m1, U28C M27: a wiring bug that reaches `attach` early stops the run before any key (the guard in
    `RuneRunExtras.attach`, which its docstring promises). Each of the three steps the session runs first is left out in
    turn (`start_capture` is the one the session tests never skip: M27 dropped its clause and survived), then all
    three: `attach` raises `RuntimeError` and neither the frame source nor the watch was made."""
    steps = {"prepare": lambda extras: extras.prepare(),
             "start_capture": lambda extras: extras.start_capture(SimpleNamespace()),
             "open": lambda extras: extras.open(tmp_path)}
    extras = run.RuneRunExtras(
        RuneParams(), {}, tmp_path / "trips", load_locator=lambda: Success(object()),
        load_character=lambda: Success(object()),
        load_detectors=lambda: Success((object(), object())), warm_up=lambda panel, arrow: Success(()),
        make_camera=object,
        start_capture=lambda shared, camera: None, make_frames=_must_not_be_called, make_watch=_must_not_be_called,
        watch_period_s=1.0)
    try:
        for name, step in steps.items():
            if left_out not in (name, "all three"):
                step(extras)
        with pytest.raises(RuntimeError, match="attach before prepare, start_capture and open"):
            extras.attach(SimpleNamespace())  # pyright: ignore[reportArgumentType]
    finally:
        if extras._rune_log is not None:
            extras._rune_log.close()


def test_the_extras_add_no_cleanup_step_before_they_start_and_their_stop_keys_are_empty_and_null():
    """Before anything runs (a stop before `attach`, e.g. a countdown cancel): no cleanup step, and `stop_keys` gives
    its six keys with empty lists and nulls, none a key the session writes itself, and does not raise (U25R)."""
    extras = _bare_extras()
    assert (extras.cleanup("after_keys"), extras.cleanup("after_logs")) == ([], [])
    extras.after_walk()  # before attach: no clock, no raise
    keys = extras.stop_keys()
    assert keys == {"rune_trips": [], "rune_sightings": [], "rune_ended_by": None, "watch_started_ns": None,
                    "watch_period_s": 1.0, "run_end_ns": None}
    assert SESSION_STOP_KEYS.isdisjoint(keys) and json.loads(json.dumps(keys)) == keys


def test_stop_keys_read_the_watchs_sightings_only_once_it_started():
    """A watch built but never started (the stop control failed: exit 9) gives no sighting and no start time; once
    started, every rune number it gave (`sightings()`, read when `stop.json` is written), `pos` as a list."""
    extras = _bare_extras()
    watch = FakeWatch(SimpleNamespace(now=10), [(5, RuneSighting(1, (3, 4), 5, 5, True, 0, None)),
                                                (7, RuneSighting(1, (4, 4), 5, 7, True, 0, None)),
                                                (8, RuneSighting(2, (60, 7), 8, 8, True, 0, 6))])
    extras._watch = watch  # pyright: ignore[reportAttributeAccessIssue]
    extras._watch_started_ns = 4  # before_countdown sets it just before watch.start(), which may raise
    assert (extras.stop_keys()["rune_sightings"], extras.stop_keys()["watch_started_ns"]) == ([], None)
    extras._watch_started = True
    assert extras.stop_keys()["rune_sightings"] == [
        {"rune": 1, "pos": [3, 4], "first_seen_ns": 5, "prev_look_ns": None, "last_seen_ns": 7},
        {"rune": 2, "pos": [60, 7], "first_seen_ns": 8, "prev_look_ns": 6, "last_seen_ns": 8}]
    assert extras.stop_keys()["watch_started_ns"] == 4


def test_stop_keys_give_every_trip_in_order_not_the_first_or_the_last_only():
    """U29R m2: `rune_trips` is the trip log's entries, all of them, in order (step G counts every trip and, for a rune
    tripped twice, takes its last trip's `end_ns`): rune 1 twice around rune 2 comes out as it went in."""
    extras = _bare_extras()
    trips = [{"rune": rune, "pos": [10, 20], "first_seen_ns": end_ns - 3, "prev_look_ns": None, "lap": lap, "leg": leg,
              "outcome": "solved", "attempts": 1, "lost": None, "end_ns": end_ns}
             for rune, lap, leg, end_ns in ((1, 1, 2, 5), (2, 1, 4, 9), (1, 2, 1, 14))]
    extras._trip_log = SimpleNamespace(entries=tuple(trips))  # pyright: ignore[reportAttributeAccessIssue]
    assert extras.stop_keys()["rune_trips"] == trips


def test_before_countdown_stamps_the_watch_start_before_it_starts_the_watch():
    """U29R m4 (U29C R2): `watch_started_ns` is the run clock's reading just before `watch.start()`, so no sighting the
    started watch makes is stamped before it. Here the start itself takes 1 s of the clock."""
    now = [100]

    def start() -> None:
        now[0] += 1_000_000_000

    extras = _bare_extras()
    extras._clock = SimpleNamespace(now_ns=lambda: now[0])  # pyright: ignore[reportAttributeAccessIssue]
    extras._watch = SimpleNamespace(start=start, sightings=lambda: ())  # pyright: ignore[reportAttributeAccessIssue]
    extras.before_countdown()
    assert extras.stop_keys()["watch_started_ns"] == 100


def test_session_keys_are_the_six_rune_keys_with_the_runs_values(tmp_path):
    extras = run.RuneRunExtras(RuneParams(reach_px=5, panel_wait_s=1.5), {"reach_px": 5, "panel_wait_s": 1.5},
                               tmp_path / "trips", load_locator=_must_not_be_called, load_character=_must_not_be_called,
                               load_detectors=_must_not_be_called, **UNUSED_SEAMS, watch_period_s=1.0)
    keys = extras.session_keys()  # before prepare too: it reads only the run's own values
    assert keys == {"rune_params": dataclasses.asdict(RuneParams(reach_px=5, panel_wait_s=1.5)),
                    "rune_param_overrides": {"reach_px": 5, "panel_wait_s": 1.5},
                    "spinning_method": spinning.METHOD_NAME, "accuracy_unverified": spinning.ACCURACY_UNVERIFIED,
                    "rune_min_score": spawn.MIN_SCORE, "trips_dir": str(tmp_path / "trips")}
    assert json.loads(json.dumps(keys)) == keys
