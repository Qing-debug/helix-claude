"""Plan task C20 piece c (RUNE250-U27): the rune run CLI's parser, `--param`, refusals and load failures.

Plan tests 5 (refusals), 5b (not elevated) and 6 (load failures); 6b and 6c are this piece's own (`prepare` on its own,
and the `--param` values reaching the extras). Pieces d and e add the tests that run the walk (7 to 17).

The rig is slim on purpose: nothing here gets as far as a walk. Every seam that could block or reach hardware
(`_wait_first_frame`, `_make_link`, `_make_clock`, `_make_stop_control`, the extras' `start_capture`) is replaced by one
that records its name and raises `AssertionError`, so a mutant that lets a refused run go on fails at once and cannot
hang; `call_main` also runs `main` on a thread it gives up on after `MAIN_TIMEOUT_S`. The model loaders are replaced too:
no test starts a camera, a link, a model load of real weights or a key.
"""

import threading
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace

import pytest
from returns.result import Failure, Success

from src.route import runtime, session
from src.rune_solver import attempt_log, run, spinning
from src.rune_solver.detector import ArrowDetector, PanelDetector
from src.rune_solver.rune_params import RuneParams

REPO = Path(__file__).resolve().parents[2]
FIXTURE = REPO / "tests" / "fixtures" / "fossil_foundry_2.csv"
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
        load_detectors=lambda: loads.append("models") or Success((panel, arrow)))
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
