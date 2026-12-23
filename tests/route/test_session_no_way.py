"""DES-B10 unit c1: `RunSession` refuses a map with a leg that the class has no way for (`no_way`, exit 5) before it
touches anything, and takes the moves of the run (`moves=`)."""
import dataclasses
from pathlib import Path

import pytest
import test_session
from made_classes import TELEPORT15_MOVES, WALKER, Teleport15, number
from returns.result import Failure
from test_walk_cli import FIXTURE, _json

from src.classes.kanna_moves import KANNA_MOVES
from src.classes.moves import MoveSet, SideKind, UpKind
from src.classes.table import CLASS_TABLE
from src.route import session
from src.route.session import RunEvent, RunSession
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.run import RuneRunExtras

env = test_session.env  # the fixture, shared
_no_real_blelink = test_session._no_real_blelink  # autouse here too: no test may build a real BleLink
KANNA = KANNA_MOVES[0]
THIRD = "Walker cannot get from stop 3 at (48, 61) to stop 4 at (58, 46) on this map"


@pytest.fixture
def as_class(env, monkeypatch):
    """`env.run()` as class `key`, with `more` keywords for `RunSession` (`test_session.env` builds every run as Kanna)."""
    env.lines = []

    def use(key: str, **more) -> None:
        monkeypatch.setattr(test_session, "RunSession", lambda settings, shared, **kwargs: RunSession(
            dataclasses.replace(settings, character=key), shared, **{**kwargs, **more}))

    monkeypatch.setitem(CLASS_TABLE, "walker", WALKER)
    return use


def _errors(env) -> list[str]:
    return [text for text, error in env.lines if error]


MORE = ("error: No way from stop ", "error: Helix does not know ")  # what a refusal says after the legs


def _never(*args, **kwargs):
    pytest.fail("the refused run went on")


def _no_walk(env) -> None:
    """The run goes as far as its files and the countdown, then stops as if the app still had the keyboard."""
    env.may_walk = lambda: False


# ---- the refusal -----------------------------------------------------------------------------------------------------

def test_a_map_with_no_way_is_refused_before_capture_and_link(env, as_class):
    as_class("walker", make_link=_never, start_capture=_never, make_positions=_never, wait_first_frame=_never,
             make_stop=_never)
    assert env.run() == 5
    assert env.events == [RunEvent("ended", "no_way/", code=5)]  # no "status", no countdown
    assert _json(env.out / "stop.json") == {"reason": "no_way", "error": THIRD, "trigger_ns": None,
                                            "trigger_source": None}
    assert [path.name for path in env.out.iterdir()] == ["stop.json"]
    assert _errors(env)[:2] == [f"error: {THIRD}",
                                "error: Walker cannot get from stop 4 at (58, 46) to stop 5 at (49, 28) on this map"]
    assert all(line.startswith(MORE) for line in _errors(env)[2:])  # OUTLINE spec 5: where, and what is still open
    assert env.lines[-1] == ("stopped: no_way", False)
    assert env.log == [] and env.walks == 0


def test_a_stop_pressed_before_does_not_hide_the_refusal(env, as_class):
    as_class("walker")
    run = env.build()
    run.stop("button")
    assert run.run() == 5
    assert env.events == [RunEvent("ended", "no_way/button", code=5)]
    assert _json(env.out / "stop.json")["reason"] == "no_way"


def test_extras_are_not_prepared(env, as_class):
    """Loading the rune models takes seconds; the refusal comes first. `stop_keys` still goes into stop.json."""
    env.extras = test_session.FakeExtras(env.log)
    as_class("walker")
    assert env.run() == 5
    assert env.log == ["cleanup:after_keys", "cleanup:after_logs", "step:after_keys", "stop_keys", "step:after_logs"]
    assert _json(env.out / "stop.json")["rune_trips"] == 0


def test_a_rune_run_is_refused_the_same_way(env, as_class, tmp_path):
    """The real extras of a rune run, of which nothing has started: every seam would fail the test."""
    seams = ("load_locator", "load_character", "load_detectors", "warm_up", "make_camera", "start_capture",
             "make_frames", "make_watch")
    env.extras = RuneRunExtras(RuneParams(), {}, tmp_path / "trips", **dict.fromkeys(seams, _never), watch_period_s=2.0)
    as_class("walker")
    assert env.run() == 5
    written = _json(env.out / "stop.json")
    assert (written["reason"], written["error"]) == ("no_way", THIRD)
    assert written["rune_trips"] == [] and written["rune_ended_by"] is None
    assert not [line for line in _errors(env) if not line.startswith(("error: Walker cannot get", *MORE))]


# ---- the moves of the run --------------------------------------------------------------------------------------------

def test_moves_reach_the_route_graph(env, as_class):
    """Before, a run always had the first row of its class."""
    env.extras = test_session.FakeExtras(env.log)
    as_class("kanna", moves=TELEPORT15_MOVES)
    _no_walk(env)
    assert env.run() == 0
    rg = env.extras.parts.rg
    assert (rg.reach_h, rg.reach_v, rg.down_px) == (15, 20, 20)
    assert env.extras.parts.build_path_graph is not None
    written = _json(env.out / "session.json")["params"]
    assert (written["side_usual_px"], written["up_reach_px"], written["down_teleport_px"]) == (15, 20, 20)


def test_the_refusal_looks_at_the_moves_of_the_run(env, as_class):
    """Kanna's class with a walker's moves: the class's own first row would walk this map."""
    on_foot = dataclasses.replace(KANNA, side=WALKER.moves[0].side, up=WALKER.moves[0].up, down_teleport_px=number(0))
    as_class("kanna", moves=on_foot, make_link=_never)
    assert env.run() == 5
    assert _json(env.out / "stop.json")["error"] == THIRD.replace("Walker", "Kanna")


def test_a_class_put_into_the_table_reaches_the_run(env, as_class, tmp_path):
    """`session.CLASSES` is a copy made at import and does not know it."""
    assert "walker" not in session.CLASSES
    env.map_csv = tmp_path / "flat.csv"
    env.map_csv.write_text(FIXTURE.read_text(encoding="utf-8").splitlines()[1] + "\n" + "".join(
        f'blue_node,"({x}, 60)",FALSE,FALSE,FALSE,FALSE\n' for x in (90, 105, 120)), encoding="utf-8")
    env.extras = test_session.FakeExtras(env.log)
    as_class("walker")
    _no_walk(env)
    assert env.run() == 0
    params = env.extras.parts.rg.params
    assert (params.side_kind, params.up_kind) == (SideKind.NONE, UpKind.NONE)
    assert _json(env.out / "session.json")["class"] == "walker"


@pytest.mark.parametrize("moves", [None, TELEPORT15_MOVES])
def test_without_moves_load_route_gets_two_arguments(env, as_class, monkeypatch, moves):
    """Tests put two-argument functions in its place."""
    seen: list[tuple] = []
    monkeypatch.setattr(session, "_load_route", lambda *args, **kwargs: seen.append((args, kwargs)) or Failure("bad map"))
    as_class("kanna", moves=moves)
    assert env.run() == 5
    (args, kwargs), = seen
    assert kwargs == {} and args[0] == FIXTURE and args[2:] == (() if moves is None else (moves,))


def _jumping(kind: str) -> MoveSet:
    if kind == "side":
        return dataclasses.replace(KANNA, side=dataclasses.replace(KANNA.side, kind=SideKind.AIR_JUMP))
    return dataclasses.replace(KANNA, up=dataclasses.replace(KANNA.up, kind=UpKind.UP_JUMP))


@pytest.mark.parametrize("kind, words", [("side", "an air jump"), ("up", "an up jump")])
def test_a_kind_not_built_is_refused_with_the_class_name(env, as_class, kind, words):
    """A route that does not load: exit 5 with one line and no stop.json, as before."""
    as_class("kanna", moves=_jumping(kind), make_link=_never)
    assert env.run() == 5
    assert env.lines == [(f"error: Kanna: Helix cannot do {words} yet", True)]
    assert env.events == [RunEvent("ended", "none/", code=5)] and not env.out.exists()


def test_load_route_refuses_a_class_with_no_entry():
    """m3 of review B10aR: the defaults are Kanna's reach, which a class nobody described would get without a word."""
    assert session._load_route(Path(FIXTURE), Teleport15()).failure() == "Teleport15 has no entry in the class table"
    assert session._load_route(Path(FIXTURE), Teleport15(), TELEPORT15_MOVES).unwrap()[0].reach_h == 15
