"""The needs-a-look file (src/farm/needs_look.py, B6a unit 1): what it says must never be lost, and doubt blocks."""

import json
import os
import subprocess
import sys
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from returns.pipeline import is_successful
from returns.result import Result, Success

from src.farm import needs_look
from src.farm.needs_look import (
    OTHER_RUN, STATE_DIR, NeedsLook, clear_after_agent_look, clear_after_person_looked, complete_needs_look, main,
    mark_running, read_needs_look, remove_needs_look, remove_stop_file, stop_asked)

NOTE = "needs_look.json"
CLEARED = "needs_look_cleared.json"
DAMAGED = {
    "empty": b"",
    "zeros": b"\0" * 64,  # what a power cut can leave
    "half": b'{"state": "ended", "run_fol',
    "not_an_object": b"[1, 2]",
    "too_deep": b"[" * 200_000,
    "not_utf8": b'{"state": "\xff"}',
}


@pytest.fixture
def state(tmp_path: Path) -> Path:
    return tmp_path / "state"


@pytest.fixture
def run(tmp_path: Path) -> Path:
    folder = tmp_path / "runs" / "A"
    folder.mkdir(parents=True)
    return folder


def ago(seconds: float) -> str:
    return (datetime.now(UTC) - timedelta(seconds=seconds)).isoformat()


def fields(run: Path | str, **changed: object) -> dict[str, object]:
    """An ended note of `run`, 10 minutes old, about which nothing is in doubt."""
    return {"state": "ended", "run_folder": str(run), "written_at": ago(600), "code": 28, "reason": "hud_unreadable",
            "detail": "The HP could not be read for 10 s.", "look": "clear", "picture": None, **changed}


def put(state: Path, content: dict[str, object] | bytes, age_s: float = 0.0) -> bytes:
    """Writes the note as given, last changed `age_s` ago; returns its bytes."""
    raw = content if isinstance(content, bytes) else json.dumps(content).encode()
    state.mkdir(parents=True, exist_ok=True)
    (state / NOTE).write_bytes(raw)
    os.utime(state / NOTE, (time.time() - age_s,) * 2)
    return raw


def saved(path: Path) -> dict[str, object]:
    return json.loads(path.read_bytes())


def text_of(answer: Result[None, str]) -> str:
    assert not is_successful(answer), "expected a Failure"
    return answer.failure()


@contextmanager
def held_open(path: Path, release: Callable[[threading.Event], None]) -> Iterator[None]:
    """Another thread has `path` open for reading until `release(event)` returns."""
    is_open, done = threading.Event(), threading.Event()

    def hold() -> None:
        with open(path, "rb"):
            is_open.set()
            release(done)

    reader = threading.Thread(target=hold)
    reader.start()
    assert is_open.wait(5)
    try:
        yield
    finally:
        done.set()
        reader.join(5)


@pytest.fixture
def meanwhile(monkeypatch) -> Iterator[Callable[[str, Callable[[], object]], None]]:
    """`meanwhile("fsync", act)`: the first call of os.fsync has to wait 0.1 s, and in that time another thread runs
    `act`, as another process could. `act` has as many tries as it needs."""
    monkeypatch.setattr(needs_look, "_TRIES", 200)
    others: list[threading.Thread] = []

    def set_up(function: str, act: Callable[[], object]) -> None:
        real, other = getattr(os, function), threading.Thread(target=act)

        def slow(*args: object, **more: object) -> object:
            if not others:
                others.append(other)
                other.start()
                other.join(0.1)
            return real(*args, **more)

        monkeypatch.setattr(os, function, slow)

    yield set_up
    assert others, "nothing called the function"


def wait_for_the_other() -> None:
    for thread in threading.enumerate():
        if thread is not threading.main_thread() and not thread.daemon:
            thread.join(15)


def ends_on_disk(state: Path, run: Path) -> int:
    """How often the end that `end(run, ...)` writes can be found: in the note or in a copy."""
    places = [*state.glob(NOTE), *state.glob("needs_look_cleared*"), *run.glob("needs_look_cleared*")]
    notes = [saved(place) for place in places if place.stat().st_size]
    return sum(note["code"] == 20 and note["run_folder"] == str(run.resolve()) for note in notes)


# --- the start of a run ---------------------------------------------------------------------------------------------

def test_mark_running_writes_the_note(state, run):
    assert mark_running(str(run), state) == Success(None)
    note = read_needs_look(state)
    assert note is not None
    assert (note.state, note.run_folder, note.code, note.reason, note.detail, note.look, note.picture) == (
        "running", str(run.resolve()), None, None, "", "", None)
    age = datetime.now(UTC) - datetime.fromisoformat(note.written_at)
    assert timedelta(0) <= age < timedelta(seconds=10)


@pytest.mark.parametrize("content", [fields("C:/runs/earlier"), b""], ids=["ended", "damaged"])
def test_mark_running_never_overwrites(state, run, content):
    raw = put(state, content)
    assert text_of(mark_running(str(run), state)) == "an earlier run's end has not been looked at"
    assert (state / NOTE).read_bytes() == raw


def test_mark_running_loses_the_race_for_a_new_note(state, run, monkeypatch):
    """The note of another run appears after the first question whether there is one."""
    real = needs_look.remove_stop_file

    def other_run_starts(state_dir: Path) -> Result[None, str]:
        put(state, fields("C:/runs/other"))
        return real(state_dir)

    monkeypatch.setattr(needs_look, "remove_stop_file", other_run_starts)
    assert text_of(mark_running(str(run), state)) == "an earlier run's end has not been looked at"
    assert saved(state / NOTE)["run_folder"] == "C:/runs/other"


def test_mark_running_removes_an_old_stop_file(state, run):
    state.mkdir()
    (state / "stop_now").write_text("")
    assert mark_running(str(run), state) == Success(None)
    assert not stop_asked(state)


def test_mark_running_leaves_the_stop_file_of_a_run_that_is_going_on(state, run):
    assert mark_running(str(run), state) == Success(None)
    (state / "stop_now").write_text("")
    assert not is_successful(mark_running(str(run.parent / "B"), state))
    assert stop_asked(state)


def test_a_stop_file_that_cannot_be_removed_refuses_the_start(state, run):
    (state / "stop_now").mkdir(parents=True)
    assert "stop_now" in text_of(mark_running(str(run), state))
    assert read_needs_look(state) is None


def test_two_starts_at_once_leave_one_run_and_its_stop_file(state, run, meanwhile):
    """Run B starts, and an agent stops it, while run A is between its look for a note and its own note."""
    started = []

    def b_starts_and_is_stopped() -> None:
        b_started = is_successful(mark_running(str(run.parent / "B"), state))
        if b_started:
            (state / "stop_now").write_text("")
        started.append(b_started)

    meanwhile("unlink", b_starts_and_is_stopped)
    started.append(is_successful(mark_running(str(run), state)))
    wait_for_the_other()
    assert sorted(started) == [False, True]
    assert stop_asked(state) == (saved(state / NOTE)["run_folder"] == str(run.parent / "B"))


def test_the_folder_that_cannot_be_made_refuses_the_start(state, run):
    state.write_text("a file where the folder should be")
    assert "could not be written" in text_of(mark_running(str(run), state))


def test_a_note_that_cannot_be_written_refuses_the_start(state, run, monkeypatch):
    def full_disk(_fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(os, "fsync", full_disk)
    assert "could not be written" in text_of(mark_running(str(run), state))


# --- reading --------------------------------------------------------------------------------------------------------

def test_no_file_is_none(state):
    assert read_needs_look(state) is None
    state.mkdir()
    assert read_needs_look(state) is None


def test_an_ended_note_is_read_as_written(state, run):
    put(state, fields(run, picture=str(run / "end.png"), detail="a → ü"))
    note = read_needs_look(state)
    assert note is not None
    assert (note.state, note.code, note.detail, note.picture) == ("ended", 28, "a → ü", str(run / "end.png"))


def assert_counts_as_present(state: Path) -> None:
    note = read_needs_look(state)
    assert note is not None
    assert note.detail.startswith("the file cannot be read: ")
    assert note == NeedsLook("running", "", "", None, None, note.detail, "", None)


@pytest.mark.parametrize("raw", DAMAGED.values(), ids=DAMAGED.keys())
def test_damaged_files_count_as_present(state, raw):
    put(state, raw)
    assert_counts_as_present(state)


@pytest.mark.parametrize("changed", [
    {"state": "done"}, {"state": None}, {"run_folder": ""}, {"run_folder": None}, {"run_folder": "C:/a\0b"},
    {"written_at": 5}, {"code": "28"}, {"code": True}, {"code": 2.5}, {"reason": 7}, {"detail": None}, {"look": []},
    {"picture": 1}], ids=str)
def test_wrong_fields_count_as_present(state, run, changed):
    put(state, fields(run, **changed))
    assert_counts_as_present(state)


@pytest.mark.parametrize("name", list(fields("x")))
def test_a_missing_field_counts_as_present(state, run, name):
    put(state, {key: value for key, value in fields(run).items() if key != name})
    assert_counts_as_present(state)


def test_a_file_that_cannot_be_opened_counts_as_present(state):
    (state / NOTE).mkdir(parents=True)  # opening a folder gives PermissionError
    assert_counts_as_present(state)


# --- the end of a run -----------------------------------------------------------------------------------------------

def end(run: Path, state: Path, picture: Path | None = None) -> Result[None, str]:
    return complete_needs_look(run, 20, "unknown_window", "A window lay over the game.", "not clear: window 300x200 at "
                               "(5, 6)", picture, state)


def assert_ended(state: Path, run: Path) -> NeedsLook:
    note = read_needs_look(state)
    assert note is not None
    assert (note.state, note.run_folder, note.code, note.reason, note.detail, note.look) == (
        "ended", str(run.resolve()), 20, "unknown_window", "A window lay over the game.",
        "not clear: window 300x200 at (5, 6)")
    return note


def test_complete_keeps_folder_and_time(state, run):
    put(state, fields(run, state="running", written_at="2026-12-22T10:00:00+00:00"))
    assert end(run, state, run / "end.png") == Success(None)
    note = assert_ended(state, run)
    assert (note.written_at, note.picture) == ("2026-12-22T10:00:00+00:00", str((run / "end.png").resolve()))
    assert not list(state.glob("*.tmp"))


def test_replace_waits_for_a_reader(state, run):
    mark_running(str(run), state)
    with held_open(state / NOTE, lambda done: time.sleep(0.2)):
        assert end(run, state) == Success(None)
    assert_ended(state, run)


def test_replace_gives_up_and_leaves_running(state, run):
    mark_running(str(run), state)
    before = (state / NOTE).read_bytes()
    with held_open(state / NOTE, lambda done: done.wait(5)):
        assert "needs_look.json" in text_of(end(run, state))
    assert (state / NOTE).read_bytes() == before


def test_an_end_outlasts_a_clear_on_a_slow_disk(state, run, monkeypatch):
    """The clear has the lock and will remove the "running" note: an end that gave up now would be lost, and the next
    start allowed."""
    mark_running(str(run), state)
    real, copying = os.fsync, threading.Event()
    other = threading.Thread(target=clear_after_person_looked, args=(state,))

    def slow(fd: int) -> None:
        if threading.current_thread() is other:
            copying.set()
            time.sleep(0.8)
        real(fd)

    monkeypatch.setattr(os, "fsync", slow)
    other.start()
    assert copying.wait(5)
    answer = end(run, state)
    other.join(5)
    assert answer == Success(None)
    assert_ended(state, run)


def test_remove_waits_for_a_reader(state, run):
    mark_running(str(run), state)
    with held_open(state / NOTE, lambda done: time.sleep(0.2)):
        assert remove_needs_look(run, state) == Success(None)
    assert read_needs_look(state) is None


def test_remove_gives_up_and_the_file_stays(state, run):
    mark_running(str(run), state)
    with held_open(state / NOTE, lambda done: done.wait(5)):
        assert "needs_look.json" in text_of(remove_needs_look(run, state))
    assert read_needs_look(state) is not None


@pytest.mark.parametrize("function", [end, remove_needs_look])
def test_another_runs_file_is_never_touched(state, run, function):
    raw = put(state, fields(run.parent / "B", state="running"))
    assert text_of(function(run, state)) == OTHER_RUN
    assert (state / NOTE).read_bytes() == raw
    assert not list(state.glob("*.tmp"))


@pytest.mark.parametrize("gap", ["fsync", "replace"])
@pytest.mark.parametrize("before", ["no_file", "damaged", "own"])
def test_a_run_that_starts_while_this_one_ends_keeps_its_note(state, run, meanwhile, before, gap):
    """Between this run's look at the note and its writing, a person clears it and starts run B."""
    if before == "own":
        mark_running(str(run), state)
    elif before == "damaged":
        put(state, b"")
    b_started = []

    def b_starts() -> None:
        clear_after_person_looked(state)
        b_started.append(is_successful(mark_running(str(run.parent / "B"), state)))

    meanwhile(gap, b_starts)
    answer = end(run, state)
    wait_for_the_other()
    owner = saved(state / NOTE)["run_folder"]
    assert owner == str(run.parent / "B" if b_started == [True] else run)
    assert ends_on_disk(state, run) == 1 if is_successful(answer) else text_of(answer) == OTHER_RUN


@pytest.mark.parametrize("gap", ["fsync", "replace"])
def test_two_runs_that_end_at_once(state, run, meanwhile, gap):
    """Neither finds a note. One end is written; the other run is told that it was not its own."""
    b = run.parent / "B"
    answers = {}
    meanwhile(gap, lambda: answers.update({b: end(b, state)}))
    answers[run] = end(run, state)
    wait_for_the_other()
    owner = Path(str(saved(state / NOTE)["run_folder"]))
    assert is_successful(answers.pop(owner))
    (loser,) = answers.values()
    assert text_of(loser) == OTHER_RUN


def test_a_run_that_starts_while_this_one_is_removed_keeps_its_note(state, run, meanwhile):
    mark_running(str(run), state)
    b_started = []

    def b_starts() -> None:
        clear_after_person_looked(state)
        b_started.append(is_successful(mark_running(str(run.parent / "B"), state)))

    meanwhile("unlink", b_starts)
    assert remove_needs_look(run, state) == Success(None)
    wait_for_the_other()
    assert b_started == [True]
    assert saved(state / NOTE)["run_folder"] == str(run.parent / "B")


def test_another_process_has_the_lock(state, run):
    """Nothing is changed while it does; when it dies, however it dies, the lock is free."""
    mark_running(str(run), state)
    before = (state / NOTE).read_bytes()
    code = ("import sys\nfrom pathlib import Path\nfrom src.farm.needs_look import _locked\n"
            "with _locked(Path(sys.argv[1])):\n    print('locked', flush=True)\n    sys.stdin.read()")
    with subprocess.Popen([sys.executable, "-c", code, str(state)], cwd=Path(needs_look.__file__).parents[2],
                          stdin=subprocess.PIPE, stdout=subprocess.PIPE) as other:
        assert other.stdout is not None
        assert other.stdout.readline().strip() == b"locked"
        for change in (lambda: end(run, state), lambda: remove_needs_look(run, state),
                       lambda: clear_after_person_looked(state)):
            assert "needs_look.json" in text_of(change())
        (state / NOTE).rename(state / "aside")
        assert not is_successful(mark_running(str(run), state))
        (state / "aside").rename(state / NOTE)
        other.kill()
    assert (state / NOTE).read_bytes() == before
    assert end(run, state) == Success(None)


def test_complete_on_a_damaged_file(state, run):
    put(state, b'{"state": "runn')
    assert end(run, state) == Success(None)
    note = assert_ended(state, run)
    assert datetime.now(UTC) - datetime.fromisoformat(note.written_at) < timedelta(seconds=10)


def test_complete_without_a_file_writes_a_new_one(state, run):
    assert end(run, state) == Success(None)  # not even the folder is there
    note = assert_ended(state, run)
    assert datetime.now(UTC) - datetime.fromisoformat(note.written_at) < timedelta(seconds=10)


def test_complete_never_overwrites_what_it_cannot_open(state, run):
    (state / NOTE).mkdir(parents=True)
    assert not is_successful(end(run, state))
    assert (state / NOTE).is_dir()


def test_remove_on_a_damaged_file_fails(state, run):
    raw = put(state, b"")
    assert "the file cannot be read" in text_of(remove_needs_look(run, state))  # and not OTHER_RUN
    assert (state / NOTE).read_bytes() == raw


def test_remove_without_a_file_succeeds(state, run):
    assert remove_needs_look(run, state) == Success(None)


def test_relative_and_absolute_are_one_folder(state, run, monkeypatch):
    monkeypatch.chdir(run.parent)
    assert mark_running("A", state) == Success(None)
    assert saved(state / NOTE)["run_folder"] == str(run.resolve())
    assert end(Path("A"), state) == Success(None)
    assert remove_needs_look(run, state) == Success(None)
    assert read_needs_look(state) is None


# --- the stop file --------------------------------------------------------------------------------------------------

def test_the_stop_file(state):
    assert not stop_asked(state)
    assert remove_stop_file(state) == Success(None)
    state.mkdir()
    (state / "stop_now").write_text("whatever")
    assert stop_asked(state)
    assert remove_stop_file(state) == Success(None)
    assert not stop_asked(state)


# --- an agent clears ------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("content", "age_s", "cause", "says"), [
    (fields("RUN"), 600, " ", "cause"),
    (fields("RUN", state="running", written_at=60), 600, "x", "going on"),
    (fields("RUN", state="running", written_at="yesterday"), 60, "x", "going on"),
    (fields("RUN", reason="unknown_window"), 600, "x", "--second"),
    (fields("RUN", look="not clear: window 300x200 at (5, 6)"), 600, "x", "--second"),
    (fields("RUN", look="not clear: covered: the minimap"), 600, "x", "--second"),
    (fields("RUN", look="not clear: the character is dead; something lay over the game"), 600, "x", "--second"),
    (b"", 60, "x", "going on"),
], ids=["empty_cause", "running_60_s", "running_no_time", "unknown_window", "window", "covered", "dead_and_covered",
        "damaged_60_s"])
def test_agent_clear_refuses(state, run, content, age_s, cause, says):
    if isinstance(content, dict):
        content = {**content, "run_folder": str(run)}
        if content["written_at"] == 60:  # seconds ago; worked out here, because the values above are minutes old in a full run
            content["written_at"] = ago(60)
    raw = put(state, content, age_s)
    assert says in text_of(clear_after_agent_look(cause, " ", state))
    assert (state / NOTE).read_bytes() == raw
    assert not list(run.iterdir())


def test_agent_clear_refuses_without_a_file(state):
    assert "no" in text_of(clear_after_agent_look("x", None, state))


def test_agent_clear_refuses_while_the_run_folder_is_written(state, run):
    put(state, fields(run, state="running"), 600)
    (run / "frames").mkdir()
    log = run / "frames" / "farm.jsonl"
    log.write_text("{}")
    os.utime(log, (time.time() - 5,) * 2)
    assert "going on" in text_of(clear_after_agent_look("x", None, state))
    assert read_needs_look(state) is not None


@pytest.mark.slow
def test_agent_clear_sees_a_log_that_is_kept_open(state, run, monkeypatch):
    """Windows writes the time of an open file into its folder's list late: the file itself has to be asked."""
    monkeypatch.setattr(needs_look, "QUIET_S", 1.5)
    put(state, fields(run, state="running"), 600)
    with open(run / "farm.jsonl", "ab") as log:
        log.write(b"{}\n")
        log.flush()
        time.sleep(2.0)
        log.write(b"{}\n")
        log.flush()
        assert "going on" in text_of(clear_after_agent_look("x", None, state))


def age_run(run: Path, seconds: float = 60) -> None:
    """Everything in the run folder was last written `seconds` ago."""
    for path in [*run.rglob("*"), run]:
        os.utime(path, (time.time() - seconds,) * 2)


@pytest.mark.parametrize("changed", [
    {}, {"state": "running", "written_at": ago(200)}, {"look": "not clear: the character is dead"}],
    ids=["ended", "running", "not_clear"])
def test_agent_clear_without_a_second_look(state, run, changed):
    (run / "farm.jsonl").write_text("{}")
    age_run(run)
    put(state, fields(run, **changed), 600)
    assert clear_after_agent_look(" the HP rule misread ", None, state) == Success(None)
    assert read_needs_look(state) is None
    copy = saved(run / CLEARED)
    assert (copy["cleared_by"], copy["cause"], copy["second"]) == ("agent", "the HP rule misread", None)
    assert datetime.now(UTC) - datetime.fromisoformat(str(copy["cleared_at"])) < timedelta(seconds=10)


def test_agent_clears_an_ended_note_at_once(state, run):
    (run / "end.png").write_bytes(b"x")
    put(state, fields(run, written_at=ago(5)))
    assert clear_after_agent_look("x", None, state) == Success(None)


def test_agent_clear_keeps_every_field(state, run):
    old = fields(run, reason="unknown_window", code=20, look="not clear: window 3x2 at (5, 6)", picture="C:/e.png")
    put(state, old, 600)
    assert clear_after_agent_look("a game notice", "a notice about the shop", state) == Success(None)
    copy = saved(run / CLEARED)
    assert {name: copy[name] for name in old} == old
    assert (copy["cause"], copy["second"]) == ("a game notice", "a notice about the shop")


def test_agent_clear_does_not_take_its_own_copy_for_a_sign_of_life(state, run):
    """The app reads the note at the first try, so there is a second one, with the copy already in the run folder."""
    age_run(run)
    put(state, fields(run, state="running"), 600)
    with held_open(state / NOTE, lambda done: time.sleep(0.2)):
        assert clear_after_agent_look("the PC lost power", None, state) == Success(None)
    assert [p.name for p in run.iterdir()] == [CLEARED]


def test_agent_clears_a_damaged_file_after_a_while(state, run, tmp_path, monkeypatch):
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    put(state, b'{"state": "runn', 200)
    assert clear_after_agent_look("a power cut", None, state) == Success(None)
    assert read_needs_look(state) is None
    (copy,) = state.glob("needs_look_cleared_*.json")
    assert saved(copy)["content"] == '{"state": "runn'
    assert not list(here.iterdir())


def test_agent_clear_writes_the_copy_first(state, run):
    raw = put(state, fields(run), 600)
    run.rmdir()
    run.write_text("a file where the run folder was")
    assert "copy" in text_of(clear_after_agent_look("x", None, state))
    assert (state / NOTE).read_bytes() == raw


def test_a_second_copy_never_overwrites_the_first(state, run):
    """A person clears while the run takes its final look; the run then writes a new note, which is cleared too."""
    mark_running(str(run), state)
    assert clear_after_person_looked(state) == Success(None)
    assert end(run, state) == Success(None)
    assert clear_after_person_looked(state) == Success(None)
    assert saved(run / CLEARED)["state"] == "running"
    (second,) = run.glob("needs_look_cleared_*.json")
    assert saved(second)["state"] == "ended"


def clear(by: str, state: Path) -> Result[None, str]:
    return clear_after_person_looked(state) if by == "person" else clear_after_agent_look("x", None, state)


@pytest.mark.parametrize("gap", ["fsync", "unlink"])
@pytest.mark.parametrize("by", ["agent", "person"])
def test_an_end_that_is_written_while_the_note_is_cleared_is_not_lost(state, run, meanwhile, by, gap):
    put(state, fields(run, state="running"), 600)
    age_run(run)
    meanwhile(gap, lambda: end(run, state))
    assert clear(by, state) == Success(None)
    wait_for_the_other()
    assert ends_on_disk(state, run) == 1


@pytest.mark.parametrize("by", ["agent", "person"])
def test_a_note_that_changes_between_two_tries_is_looked_at_anew(state, run, monkeypatch, by):
    """The app reads the note, so the first try cannot remove it; before the second one the run writes its end."""
    put(state, fields(run, state="running"), 600)
    age_run(run)
    reader = open(state / NOTE, "rb")

    def run_ends(_seconds: float) -> None:
        reader.close()
        assert end(run, state) == Success(None)

    monkeypatch.setattr(needs_look.time, "sleep", run_ends)
    answer = clear(by, state)
    if by == "agent":
        assert "--second" in text_of(answer)
        assert_ended(state, run)
    else:
        assert answer == Success(None)
        assert read_needs_look(state) is None
        assert ends_on_disk(state, run) == 1


# --- a person clears ------------------------------------------------------------------------------------------------

def test_person_clears_at_once_and_a_copy_stays(state, run):
    mark_running(str(run), state)
    assert clear_after_person_looked(state) == Success(None)
    assert read_needs_look(state) is None
    copy = saved(run / CLEARED)
    assert (copy["state"], copy["cleared_by"], "cleared_at" in copy) == ("running", "person", True)


def test_person_can_always_clear(state, run):
    put(state, fields(run))
    run.rmdir()
    assert clear_after_person_looked(state) == Success(None)
    assert read_needs_look(state) is None


def test_person_can_clear_when_no_copy_can_be_written(state, run):
    put(state, fields(run))
    run.rmdir()
    run.write_text("a file where the run folder was")
    assert clear_after_person_looked(state) == Success(None)
    assert read_needs_look(state) is None


@pytest.mark.parametrize("raw", DAMAGED.values(), ids=DAMAGED.keys())
def test_person_can_clear_a_damaged_file(state, tmp_path, monkeypatch, raw):
    here = tmp_path / "here"
    here.mkdir()
    monkeypatch.chdir(here)
    put(state, raw)
    assert clear_after_person_looked(state) == Success(None)
    (copy,) = state.glob("needs_look_cleared_*.json")
    assert not list(here.iterdir())


def test_person_clear_without_a_file_is_done(state):
    assert clear_after_person_looked(state) == Success(None)


def test_person_clear_says_when_the_file_stays(state, run):
    mark_running(str(run), state)
    with held_open(state / NOTE, lambda done: done.wait(5)):
        assert "needs_look.json" in text_of(clear_after_person_looked(state))
    assert read_needs_look(state) is not None
    assert len(list(run.iterdir())) == 1  # one copy, not one per try


# --- where the file lies --------------------------------------------------------------------------------------------

def test_state_dir_is_the_main_checkouts(tmp_path, monkeypatch):
    repo = tmp_path / "repo"
    tree = repo / ".worktrees" / "p2"
    (repo / ".git" / "worktrees" / "p2").mkdir(parents=True)
    tree.mkdir(parents=True)
    git = tree / ".git"
    git.write_text(f"gitdir: {(repo / '.git' / 'worktrees' / 'p2').as_posix()}\n", encoding="utf-8")
    for folder in (tmp_path, tree):
        monkeypatch.chdir(folder)
        assert needs_look._main_checkout(tree) == repo
        assert needs_look._main_checkout(repo) == repo
    git.write_text("gitdir: ../../.git/worktrees/p2\n", encoding="utf-8")  # git's worktree.useRelativePaths
    assert needs_look._main_checkout(tree) == repo
    for other in ("gitdir: C:/x/.git/modules/y", "", "\0"):
        git.write_text(other, encoding="utf-8")
        assert needs_look._main_checkout(tree) == tree
    git.unlink()
    assert needs_look._main_checkout(tree) == tree


def test_a_git_file_that_cannot_be_read_is_no_guess(tmp_path, monkeypatch):
    (tmp_path / ".git").write_text("gitdir: x")

    def refused(*_args: object, **_more: object) -> str:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(Path, "read_text", refused)
    with pytest.raises(PermissionError):
        needs_look._main_checkout(tmp_path)


def test_the_real_state_dir():
    here = Path(needs_look.__file__).resolve().parents[2]
    assert STATE_DIR == needs_look._main_checkout(here) / "data" / "farm"
    assert STATE_DIR.is_absolute()
    assert ".worktrees" not in STATE_DIR.parts


def test_the_guard_sees_a_touch_of_the_real_folder(real_state_dir_touches):
    with pytest.raises(FileNotFoundError):
        open(STATE_DIR / "no such folder" / "x", "rb")
    assert len(real_state_dir_touches) == 1
    real_state_dir_touches.clear()


# --- the command ----------------------------------------------------------------------------------------------------

def test_command_show(state, run, capsys):
    assert main(["show"], state) == 0
    out = capsys.readouterr().out
    assert "nothing to look at" in out and str(state / NOTE) in out
    put(state, fields(run, detail="a → ü"))
    assert main(["show"], state) == 0
    out = capsys.readouterr().out
    for name, value in fields(run, detail="a → ü").items():
        if name != "written_at":
            assert f"{name}: {value}\n" in out


def test_command_clear(state, run, capsys):
    put(state, fields(run, reason="unknown_window"), 600)
    assert main(["clear", "--cause", "a notice"], state) == 1
    out = capsys.readouterr().out
    assert "Refused: " in out and "--second" in out
    assert main(["clear", "--cause", "a notice", "--second", "a shop notice"], state) == 0
    out = capsys.readouterr().out
    assert "Cleared" in out
    for rule in ("last 10 s", "both monitors", "Lie Detector", "disagree", "written down", "Only Hong"):
        assert rule in out
    assert out.index("Lie Detector") < out.index("Cleared")
    assert saved(run / CLEARED)["second"] == "a shop notice"
    assert main(["clear", "--cause", "again"], state) == 1


def test_command_prints_the_rules_before_it_acts(state, capsys, monkeypatch):
    printed = []

    def act(*_args: object) -> Result[None, str]:
        printed.append(capsys.readouterr().out)
        return Success(None)

    monkeypatch.setattr(needs_look, "clear_after_agent_look", act)
    assert main(["clear", "--cause", "x"], state) == 0
    assert "Only Hong" in printed[0]


@pytest.mark.parametrize("argv", [[], ["clear"], ["delete"], ["show", "--cause", "x"]], ids=str)
def test_command_usage(state, argv):
    with pytest.raises(SystemExit) as stop:
        main(argv, state)
    assert stop.value.code == 2


def test_command_prints_what_the_console_cannot_show(state, run, monkeypatch):
    """A console with an old code page must not turn `show` into a crash."""
    import io
    put(state, fields(run, detail="a → ü"))
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr("sys.stdout", out)
    assert main(["show"], state) == 0
    out.flush()
    assert b"detail: a \\u2192 \xfc" in out.buffer.getvalue()  # type: ignore[attr-defined]
