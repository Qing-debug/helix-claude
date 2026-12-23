"""The measuring tool for every class (DES-B10 2.7, unit c2): the phases `phases_for` builds from a class's moves, the
profile lines `numbers_from` reads off the samples, and the `--class` and `--level` flags. All synthetic: no board, no
game, no screen capture, no keyboard hook (the procedure runs over the fakes of `test_measure_moves`)."""

import dataclasses
import json

import pytest
from returns.pipeline import is_successful
from returns.result import Failure

import test_measure_moves as measure_tests
from made_classes import TELEPORT15, WALKER, WALKER_MOVES, number
from src.classes.moves import MoveNumber, SideKind, moves_for
from src.classes.table import CLASS_TABLE, ClassData
from src.input.link import InputError
from src.input.protocol import Key
from src.route.harness import measure_moves
from src.route.harness.measure_moves import Phase, main, numbers_from, phases_for, summarize
from src.route.params import params_for
from src.route.planner import Move, MoveKind
from test_measure_moves import drop, teleport, walk

rig = measure_tests.rig  # the fixture, shared: the procedure's seams over a fake clock

KANNA = CLASS_TABLE["kanna"]
ID = "M5 2026-12-23"

_FLOOR = ("Put Kanna on the floor near x 80, with open floor on both sides. Measuring horizontal teleports, then "
          "walks.")
_OPEN = "Put Kanna on the floor under open space (nothing above her). Measuring teleports UP."
_PLATFORM = "Put Kanna on a platform she can drop through, with floor below."


def _tp(key):
    return Move(MoveKind.TELEPORT, key, None)


def _walk(key):
    return Move(MoveKind.WALK, key, 2000.0)


def test_kanna_s_phases_are_today_s():
    right, left = Key.RIGHT, Key.LEFT
    assert phases_for(KANNA.moves[0], "Kanna", 4) == [
        Phase(_FLOOR, (_tp(right), _tp(left), _tp(right), _tp(left),
                       _walk(right), _walk(left), _walk(right), _walk(left))),
        Phase(_OPEN, (_tp(Key.UP),) * 4),
        Phase(f"{_PLATFORM} Teleport DOWN 1 of 2.", (_tp(Key.DOWN),)),
        Phase(f"{_PLATFORM} Teleport DOWN 2 of 2.", (_tp(Key.DOWN),)),
        Phase(f"{_PLATFORM} Drop 1 of 2.", (Move(MoveKind.DROP, None, None),)),
        Phase(f"{_PLATFORM} Drop 2 of 2.", (Move(MoveKind.DROP, None, None),)),
    ]


def test_a_walker_measures_walks_and_drops_only():
    assert phases_for(WALKER_MOVES, "Walker", 4) == [
        Phase("Put Walker on the floor near x 80, with open floor on both sides. Measuring walks.",
              (_walk(Key.RIGHT), _walk(Key.LEFT), _walk(Key.RIGHT), _walk(Key.LEFT))),
        Phase("Put Walker on a platform she can drop through, with floor below. Drop 1 of 2.",
              (Move(MoveKind.DROP, None, None),)),
        Phase("Put Walker on a platform she can drop through, with floor below. Drop 2 of 2.",
              (Move(MoveKind.DROP, None, None),)),
    ]


def test_a_teleporter_without_a_teleport_down_has_no_such_phase():
    moves = dataclasses.replace(TELEPORT15.moves[0], down_teleport_px=number(0))
    prompts = [phase.prompt for phase in phases_for(moves, "Teleport15", 2)]
    assert len(prompts) == 3 and not any("Teleport DOWN" in prompt for prompt in prompts)


# -- numbers_from ----------------------------------------------------------------------------------------------------

def _samples():
    """Three level side teleports (19, 18, 20 px), a fallen one, a no-op; two walks; three teleports up that came back,
    one that landed on a platform; two teleports down; a drop."""
    return [
        (teleport("RIGHT", 19), 0.50), (teleport("LEFT", -18), 0.60), (teleport("RIGHT", 20), 0.90),
        (teleport("LEFT", -30, dy=9), 2.0),   # fell: not level
        (teleport("RIGHT", 1), 3.0),           # no-op
        (walk("RIGHT", 25), 2.2), (walk("LEFT", -25), 2.2), (walk("RIGHT", 0), 2.2),
        (teleport("UP", 0, peak_y=100 - 24), 0.9), (teleport("UP", 0, peak_y=100 - 22), 0.9),
        (teleport("UP", 0, dy=1, peak_y=100 - 23), 0.9),
        (teleport("UP", 0, dy=-10, peak_y=100 - 12), 0.8),  # landed on a platform: its height, not the reach
        (teleport("DOWN", 0, dy=17), 0.7), (teleport("DOWN", 0, dy=21), 0.7), (teleport("DOWN", 0, dy=1), 0.7),
        (drop(15, 0.6), 0.9),
    ]


def _numbers(pairs):
    return numbers_from([s for s, _ in pairs], [t for _, t in pairs], ID)


def test_the_side_move_gives_the_shortest_usual_longest_and_time():
    lines, _ = _numbers(_samples())
    assert lines["side.shortest_px"] == {"value": 18, "source": ID}
    assert lines["side.usual_px"] == {"value": 19, "source": ID}
    assert lines["side.longest_px"] == {"value": 20, "source": ID}
    assert lines["side.time_s"] == {"value": 0.6, "source": ID}
    assert lines["walk_px_per_s"] == {"value": 12.5, "source": ID}
    assert lines["up.reach_px"] == {"value": 22, "source": ID}  # the shortest of the three that came back
    assert set(lines) == {"side.shortest_px", "side.usual_px", "side.longest_px", "side.time_s", "walk_px_per_s",
                          "up.reach_px"}


def test_a_usual_length_between_two_samples_is_kept_as_it_is():
    lines, _ = _numbers([(teleport("RIGHT", 19), 0.5), (teleport("LEFT", -20), 0.5)])
    assert lines["side.usual_px"]["value"] == 19.5  # `params_for` rounds it


def test_number_lines_load_as_move_numbers():
    lines, _ = _numbers(_samples())
    measured = {name: MoveNumber(**line) for name, line in json.loads(json.dumps(lines)).items()}
    assert len(measured) == 6  # side x4, walk, way up: nothing loads as nothing
    moves = moves_for(KANNA, None, measured)
    assert is_successful(moves)
    assert is_successful(params_for(moves.unwrap()))


def test_the_way_up_is_read_from_the_peak():
    landed = (teleport("UP", 0, dy=-10, peak_y=100 - 12), 0.8)
    lines, _ = _numbers([(teleport("UP", 0, peak_y=100 - 23), 0.9), landed])
    assert lines == {"up.reach_px": {"value": 23, "source": ID}}
    assert _numbers([landed]) == ({}, [])
    assert _numbers([(teleport("UP", 0, peak_y=100 - 2), 0.9)]) == ({}, [])  # a rise of 2 px is a no-op


def test_a_teleport_down_gives_no_profile_line():
    pairs = [(teleport("DOWN", 0, dy=17), 0.7), (teleport("DOWN", 0, dy=21), 0.7)]
    lines, sentences = _numbers(pairs)
    assert lines == {}
    assert sentences == ["Teleports down of 21 px worked, so down_teleport_px is at least 21"]


def test_a_phase_with_no_sample_left_gives_no_line():
    assert numbers_from([], [], ID) == ({}, [])
    assert _numbers([(teleport("RIGHT", 0), 0.5), (teleport("LEFT", -30, dy=9), 0.5), (walk("RIGHT", 1), 2.0),
                     (drop(15, 0.6), 0.9)]) == ({}, [])


def test_the_times_must_be_those_of_the_samples():
    with pytest.raises(ValueError):
        numbers_from([teleport("RIGHT", 19)], [], ID)


def test_the_summary_is_as_before():
    samples = [s for s, _ in _samples()]
    assert set(summarize(samples)) == measure_tests.SUMMARY_KEYS


# -- the class and level flags -----------------------------------------------------------------------------------------

def test_the_class_defaults_to_kanna_at_her_first_level(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(measure_moves, "_run_supervised", lambda args, out: calls.append(args.phases) or 0)
    monkeypatch.setattr(measure_moves, "_is_elevated", lambda: True)
    assert main(["--supervised", "--out", str(tmp_path / "m"), "--reps", "2"]) == 0
    assert calls == [phases_for(KANNA.moves[0], "Kanna", 2)]


def test_a_class_put_into_the_table_is_measured_with_its_own_moves(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setitem(CLASS_TABLE, TELEPORT15.key, TELEPORT15)
    monkeypatch.setattr(measure_moves, "_run_supervised", lambda args, out: calls.append(args.phases) or 0)
    monkeypatch.setattr(measure_moves, "_is_elevated", lambda: True)
    assert main(["--supervised", "--out", str(tmp_path / "m"), "--reps", "2", "--class", "teleport15",
                 "--level", "10"]) == 0
    assert calls == [phases_for(TELEPORT15.moves[0], "Teleport15", 2)]


def _refused(monkeypatch, capsys, tmp_path, *argv) -> str:
    """`main` refuses `argv` with exit 2 before it asks about elevation or starts anything; its error line."""
    monkeypatch.setattr(measure_moves, "_run_supervised", lambda args, out: pytest.fail("must not start"))
    monkeypatch.setattr(measure_moves, "_is_elevated", lambda: pytest.fail("must not ask"))
    assert main(["--supervised", "--out", str(tmp_path / "m"), *argv]) == 2
    assert not (tmp_path / "m").exists()
    return capsys.readouterr().err


def test_an_unbuilt_kind_exits_2(tmp_path, monkeypatch, capsys):
    kanna = KANNA.moves[0]
    air = dataclasses.replace(kanna, side=dataclasses.replace(kanna.side, kind=SideKind.AIR_JUMP))
    jumper = ClassData("jumper", "Jumper", KANNA.character, (air,), ())
    monkeypatch.setitem(CLASS_TABLE, "jumper", jumper)
    assert _refused(monkeypatch, capsys, tmp_path, "--class", "jumper") == (
        "error: Jumper: Helix cannot do an air jump yet\n")


def test_a_level_below_the_first_row_exits_2(tmp_path, monkeypatch, capsys):
    assert _refused(monkeypatch, capsys, tmp_path, "--level", "9") == "error: Kanna has no moves before level 10\n"


def test_an_unknown_class_exits_2(tmp_path, monkeypatch, capsys):
    assert "invalid choice" in _refused(monkeypatch, capsys, tmp_path, "--class", "nobody")


# -- the procedure -------------------------------------------------------------------------------------------------------

def test_a_walker_s_run_sends_walks_and_drops_and_prints_its_walk_speed(rig, monkeypatch, capsys):
    monkeypatch.setitem(CLASS_TABLE, WALKER.key, WALKER)
    walk_right = [(0.0, (80, 100)), (0.05, (105, 100))]
    walk_left = [(0.0, (105, 100)), (0.05, (80, 100))]
    fall = [(0.0, (80, 100)), (0.05, (80, 115))]
    rig.use_script([walk_right, walk_left, fall])
    assert main(["--supervised", "--out", str(rig.out), "--reps", "2", "--class", "walker"]) == 0
    lines = measure_tests._lines(rig.out / measure_moves.MEASURE_FILE)  # noqa: SLF001
    assert [(d["kind"], d["direction"]) for d in lines] == [("walk", "RIGHT"), ("walk", "LEFT"), ("drop", None)]
    assert len(rig.link.plays) == 3
    out = capsys.readouterr().out
    assert '"walk_px_per_s": {"value": ' in out and "side." not in out


def test_the_profile_lines_are_printed_after_the_summary(rig, capsys):
    rig.use_sim()
    assert rig.run(4) == 0
    out = capsys.readouterr().out
    after = out.split("summary of 16 samples", 1)[1]
    assert '"side.usual_px": {"value": 19, "source": "M5 ' in after
    assert '"walk_px_per_s": {"value": ' in after
    pasted = json.loads("{" + after.split("in the character's profile:\n", 1)[1].split("Teleports down", 1)[0] + "}")
    assert "side.usual_px" in pasted  # the lines go into the profile's empty "move_numbers": {} as they are


def test_the_side_time_runs_from_the_send_to_the_settled_position(rig, capsys):
    right = [(0.0, (80, 100)), (0.05, (99, 100))]
    left = [(0.0, (99, 100)), (0.07, (80, 100))]
    rig.use_script([right, left])
    assert rig.run(2) == 0
    # each play takes 30 ms (`Scripted.play`) and the positions change 50 and 70 ms after it returned
    assert '"side.time_s": {"value": 0.09, "source": "M5 ' in capsys.readouterr().out


def test_no_profile_line_is_printed_when_no_phase_gave_a_sample(rig, capsys):
    rig.use_script([])
    rig.link.play_result = Failure(InputError.REJECTED)
    assert rig.run(2) == 6
    out = capsys.readouterr().out
    assert "profile" not in out and '"walk_px_per_s": {' not in out  # summary.json's key `walk_px_per_s` is another
