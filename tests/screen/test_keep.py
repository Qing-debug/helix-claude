"""`python -m src.screen.record keep` (spec b1b 2.10): a finished recording is made small. It deletes pictures, so the
tests say which ones stay, that a crash at any moment loses none of them, and when it does nothing at all.

The pictures are tiny ones, one a second from second 1000 to 1300; the run's log and the needs-a-look note are written by
the code that writes them in a run, so that a change of their form turns these tests red.
"""
from __future__ import annotations

import json
import msvcrt
import os
import shutil
from pathlib import Path

import numpy as np
import pytest

import src.screen.record as record
from src.farm.farm_log import FarmLog
from src.farm.needs_look import complete_needs_look, mark_running
from src.farm.records import HoldRecord, HudRecord, RuneVisitRecord, SafetyRecord
from src.route.session import StopReport
from src.screen.record import ExpectCall, PictureWriter, full_pace_hours, load_expects, load_pictures, main
from src.screen.windows import GameCut

S = 1_000_000_000
EVERY_10_S = {*range(1000, 1301, 10)}
END = {*range(1240, 1301)}


def ns(second: float) -> int:
    return round(second * S)


def make_pictures(folder: Path, first=1000, last=1300, every_s=1.0) -> Path:
    writer = PictureWriter(folder, print)
    writer.open()
    for second in np.arange(first, last + 1, every_s):
        writer.add(GameCut(bgr=np.full((48, 64, 3), int(second) % 251, np.uint8), t_ns=ns(second), origin=(0, 0), game_y=0,
                           minimap_box=None, anchored=True))
    writer.add_expect(ExpectCall(ns(1150), "rune_panel", (1, 2, 3, 4), ns(1162)))
    writer.close()
    return folder


def hud_line(second: float, exp: float | None) -> HudRecord:
    return HudRecord(ns(second), 0, 0, None, 0.9, 0.9, exp, 54, 1000)


def make_run(run: Path) -> Path:
    """A farm run that met everything that names a clip."""
    log = FarmLog()
    log.open(run)
    make_pictures(run / "pictures")
    for line in (SafetyRecord(ns(1015), -1, -1, None, "human_input", "a touch before the start", False),
                 HoldRecord(ns(1100.4), 0, 0, None, "something Helix does not know lies over the game", ns(1102)),
                 hud_line(1200, None), hud_line(1201, None), hud_line(1202, 0.5),
                 hud_line(1220, None), hud_line(1220.5, 0.5),                    # too short for a clip
                 SafetyRecord(ns(1298.5), -1, -1, None, "unknown_window", "a window", True)):
        log.write(line)
    log.close(StopReport(22, "unknown_window", "a window"))
    (run / "stop.json").write_text("{}", encoding="utf-8")
    (run / "end.png").write_bytes(b"the last picture")
    return run


RUN_CLIPS = {*range(1005, 1021), *range(1098, 1105), *range(1145, 1163), *range(1198, 1209)}


@pytest.fixture
def checkout(tmp_path) -> Path:
    (tmp_path / "helix" / ".git").mkdir(parents=True)
    return tmp_path / "helix"


@pytest.fixture
def run(checkout) -> Path:
    return make_run(checkout / "data" / "farm" / "runs" / "r1")


def files(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in folder.rglob("*") if path.is_file()}


def raw(folder: Path, names: str) -> dict[int, bytes]:
    """Second -> the bytes of its record, cut at the mark each one begins with."""
    parts = [b"HXP1" + part for path in sorted(folder.glob(names)) for part in path.read_bytes().split(b"HXP1")[1:]]
    return {json.loads(part[8:8 + int.from_bytes(part[4:8], "little")])["t_ns"] // S: part for part in parts}


def seconds(folder: Path) -> set[int]:
    return {picture.t_ns // S for picture in load_pictures(folder)}


def others(folder: Path) -> dict[str, bytes]:
    """Everything that is no picture of the recording, and not the file that says that it was thinned."""
    return {name: data for name, data in files(folder).items() if not name.endswith((".hxp", "pictures/session.json"))}


def segments(folder: Path) -> list[str]:
    return [path.name for path in folder.glob("seg-*.hxp")]


def thinned(folder: Path) -> dict:
    return json.loads((folder / "session.json").read_text(encoding="utf-8"))["thinned"]


def test_a_run_keeps_its_clips_and_a_picture_for_each_10_s(run):
    pictures = run / "pictures"
    old, beside, session = raw(pictures, "seg-*.hxp"), others(run), files(pictures)["session.json"]
    assert main(["keep", str(run)]) == 0
    stay = EVERY_10_S | END | RUN_CLIPS
    assert raw(pictures, "*.hxp") == {second: old[second] for second in stay}        # bit for bit, and no old file left
    assert seconds(run) == stay and others(run) == beside and len(load_expects(run)) == 1
    now = json.loads(files(pictures)["session.json"])
    entry = now.pop("thinned")
    assert now == json.loads(session)
    assert {clip["why"] for clip in entry["clips"]} == {"alarm", "overlay", "rune", "unread", "stop"}
    assert (entry["sha256"], entry["hours"]) == (None, 0)          # nobody judged it: no hours for the false-alarm budget
    small = files(run)
    assert main(["keep", str(run)]) == 0 and files(run) == small


def test_a_recording_keeps_the_windows_of_the_list(checkout, tmp_path):
    folder = make_pictures(checkout / "data" / "farm" / "pictures" / "play" / "pictures").parent

    def keep_with(from_s: int, to_s: int, sha256="abc", name="keep-play.json") -> int:
        listed = tmp_path / name
        windows = [{"from_ns": ns(from_s), "to_ns": ns(to_s), "why": "event"}]
        listed.write_text(json.dumps({"sha256": sha256, "hours": 0.08, "windows": windows}), encoding="utf-8")
        return main(["keep", str(folder), "--windows", str(listed)])

    before = files(folder)
    assert main(["keep", str(folder)]) == 2                         # no farm run's records and no list
    assert keep_with(5000, 5010) == 2                               # the list of another recording, by its times
    assert keep_with(1033, 1036, name="keep-other.json") == 2       # and by its name
    listed = tmp_path / "keep-play.json"
    listed.write_text('{"windows": []}', encoding="utf-8")                  # nobody judged it
    assert main(["keep", str(folder), "--windows", str(listed)]) == 2
    assert files(folder) == before
    assert keep_with(1033, 1036) == 0
    assert seconds(folder) == EVERY_10_S | END | {1033, 1034, 1035, 1036}
    entry = thinned(folder / "pictures")
    assert (entry["sha256"], entry["hours"]) == ("abc", 0.08)
    small = files(folder)
    assert keep_with(1033, 1036) == 0
    assert keep_with(1033, 1037) == 2 and keep_with(1033, 1036, sha256="def") == 2        # thinned with another list
    assert files(folder) == small


def test_a_thinned_recording_still_says_the_hours_it_had_whole(checkout, tmp_path):
    folder, listed = make_pictures(checkout / "data" / "a", last=1100, every_s=0.5), tmp_path / "keep-a.json"
    listed.write_text('{"sha256": "abc", "hours": 0, "windows": []}', encoding="utf-8")
    hours = full_pace_hours(folder)
    assert main(["keep", str(folder), "--windows", str(listed)]) == 0
    assert len(seconds(folder)) < 101 and full_pace_hours(folder) == hours > 0


def test_the_last_copy_of_a_picture_is_never_deleted(checkout, tmp_path):
    folder, listed = make_pictures(checkout / "data" / "a", last=1030), tmp_path / "keep-a.json"
    old = {path: path.read_bytes() for path in folder.glob("seg-*.hxp")}
    listed.write_text('{"sha256": "abc", "hours": 0, "windows": []}', encoding="utf-8")
    command = ["keep", str(folder), "--windows", str(listed)]
    assert main(command) == 0
    for path, data in old.items():                          # as a kill before the deletes leaves them; all of them stay
        path.write_bytes(data)
    (folder / record.KEPT_FILE).unlink()                    # and somebody took the copy away
    assert main(command) == 2 and raw(folder, "seg-*.hxp")


@pytest.mark.parametrize("with_list", [False, True])
def test_a_rune_visit_stays_whole_whatever_came_of_it(run, tmp_path, with_list):
    """No panel was seen in these two, so `expects.jsonl` names neither."""
    log = FarmLog()
    log.open(tmp_path / "visits")
    for start, end, outcome in ((1041.5, 1062, "unreached"), (1121, 1128, "no_panel")):
        log.write(RuneVisitRecord(ns(start), 0, 0, None, 1, ns(start), ns(end), 1, 0, outcome))
    log.close(None)
    lines = (tmp_path / "visits" / "farm.jsonl").read_bytes().splitlines()[1:]
    listed, damage = tmp_path / "keep-r1.json", b'{"kind": "runevisit", "t_' if with_list else b""
    listed.write_text('{"sha256": "abc", "hours": 0, "windows": []}', encoding="utf-8")
    with open(run / "farm.jsonl", "ab") as file:
        file.write(b"\n".join([*lines, damage]))                  # a list is the way out for a damaged log
    assert main(["keep", str(run), *(["--windows", str(listed)] if with_list else [])]) == 0
    visits = {*range(1037, 1063), *range(1116, 1129)}
    assert seconds(run) == EVERY_10_S | END | visits | (set() if with_list else RUN_CLIPS)


class Killed(BaseException):
    """Nothing in the command catches it, as nothing in it runs on when its process is killed."""


@pytest.mark.parametrize("fault", [Killed, OSError])
def test_a_crash_at_any_moment_loses_no_picture_that_stays(checkout, tmp_path, monkeypatch, fault):
    """A fault at the first, the second, ... call that changes the disk; after each the pictures are there, and the same
    command finishes the work. Exit 0 only when no old file is left."""
    folder, whole, listed = make_pictures(checkout / "data" / "a", last=1130), tmp_path / "whole", tmp_path / "keep-a.json"
    shutil.copytree(folder, whole)
    listed.write_text(json.dumps({"sha256": "abc", "hours": 0, "windows": [
        {"from_ns": ns(1033), "to_ns": ns(1036), "why": "alarm"}]}), encoding="utf-8")
    command = ["keep", str(folder), "--windows", str(listed)]
    stay, old = {*range(1000, 1070, 10), *range(1033, 1037), *range(1070, 1131)}, raw(folder, "seg-*.hxp")
    real = {(os, "fsync"): lambda _: None, (os, "replace"): os.replace, (Path, "unlink"): Path.unlink}    # no real wait
    at = 0
    while True:
        left = [at]

        def faulty(call):
            def do(*args, **kwargs):
                left[0] -= 1
                if left[0] == -1:
                    raise fault("the plug")
                return call(*args, **kwargs)
            return do

        for (place, name), call in real.items():
            monkeypatch.setattr(place, name, faulty(call))
        try:
            code = main(command)
        except Killed:
            code = None
        for (place, name), call in real.items():
            monkeypatch.setattr(place, name, call)
        assert seconds(folder) >= stay, at
        assert code != 0 or segments(folder) == [], at
        assert main(command) == 0
        assert raw(folder, "*.hxp") == {second: old[second] for second in stay}, at
        if left[0] >= 0:
            break
        shutil.rmtree(folder)
        shutil.copytree(whole, folder)
        at += 1
    assert at >= 6                      # the kept file, session.json twice, three old files; the lock file comes on top


def test_a_copy_that_reads_back_wrong_deletes_nothing(run, monkeypatch, capsys):
    before, real = files(run), os.fsync

    def damaging(number):
        real(number)
        path = run / "pictures" / record.KEPT_FILE
        data = bytearray(path.read_bytes())
        data[-20] ^= 1
        path.write_bytes(data)

    monkeypatch.setattr(os, "fsync", damaging)
    assert main(["keep", str(run)]) == 1
    assert files(run) == before
    assert "no picture is lost" in capsys.readouterr().err


def spoil(name: str, run: Path) -> None:
    state = run.parents[1]
    session = run / "pictures" / "session.json"
    match name:
        case "is not in the data folder":
            (run.parents[3] / ".git").rmdir()
        case "is not a recording":
            session.write_text('{"seed": 1, "ended": "yes"}', encoding="utf-8")
        case "still being written":
            entry = json.loads(session.read_text(encoding="utf-8"))
            del entry["ended"]
            session.write_text(json.dumps(entry), encoding="utf-8")
        case "has not ended":
            (run / "stop.json").unlink()
        case "still has to look, running":
            mark_running(run, state)
        case "still has to look, ended":
            complete_needs_look(run, 22, "unknown_window", "a window", "", None, state)
        case "still has to look, damaged":
            (state / "needs_look.json").write_bytes(b"")
        case "cannot be read":
            with open(run / "farm.jsonl", "a", encoding="utf-8") as file:
                file.write('{"kind": "hold", "t_')
        case "too full":
            pass
        case _:
            raise AssertionError(name)


@pytest.mark.parametrize("why", ["is not in the data folder", "is not a recording", "still being written", "has not ended",
                                 "still has to look, running", "still has to look, ended", "still has to look, damaged",
                                 "cannot be read", "too full"])
def test_refuses_and_changes_nothing(run, monkeypatch, capsys, why):
    spoil(why, run)
    if why == "too full":
        monkeypatch.setattr(record, "_free_bytes", lambda _: 2**30)
    before = files(run.parents[3])
    assert main(["keep", str(run)]) == 2
    assert why.split(",")[0] in capsys.readouterr().err
    assert files(run.parents[3]) == before


def test_a_run_of_a_worktree_has_its_note_in_the_main_checkout(checkout):
    worktree = checkout / ".worktrees" / "app"
    run = make_run(worktree / "data" / "route" / "r1")
    (worktree / ".git").write_text("gitdir: elsewhere", encoding="utf-8")
    state = checkout / "data" / "farm"
    mark_running(run, state)
    assert main(["keep", str(run)]) == 2
    (state / "needs_look.json").unlink()
    mark_running(state / "runs" / "another", state)
    assert main(["keep", str(run)]) == 0


def test_two_at_once_are_refused(run):
    with open(run / "pictures" / "keep.lock", "ab") as file:
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        assert main(["keep", str(run)]) == 2
    assert len(seconds(run)) == 301
