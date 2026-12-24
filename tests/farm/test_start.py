"""No key before every check has passed, and no end of a run gets lost (`src/farm/start.py`, DES-B6b unit 3)."""

import dataclasses
import json
import random
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import numpy as np
import pytest
from fakes import S, kit, seen
from returns.pipeline import is_successful
from returns.result import Failure, Result, Success

from src.classes.kanna_moves import KANNA_MOVES
from src.farm import start
from src.farm.focus import DEAF
from src.farm.needs_look import OTHER_RUN, complete_needs_look, mark_running, read_needs_look, stop_asked
from src.farm.plan import Problem, default_plan, farm_path_for
from src.farm.run_end import FinalLook
from src.farm.safety import SafetyMonitor, StopCause, WatchName
from src.farm.start import (
    StartParts,
    close_run,
    forget_proof,
    proof_sum,
    proofs_done,
    refuse_start,
    run_start_checks,
    write_proof,
)
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.types import Overlay

TICK_S = 0.05
PLAN = dataclasses.replace(default_plan("m.csv", "0" * 64, (100, 60), "kanna", [(1, 2), (3, 4)]),
                           game_px_per_minimap_px=12.0)
ALL_PARTS: tuple[tuple[Any, Any], ...] = (("m1", "windows"), ("m1", "person"), ("m2", "pass"), ("m2", "title"),
                                          ("link_loss", "link_loss"))


class Room:
    """The PC while a run starts, on a made-up clock: a picture every 0.2 s, three watches that beat, the focus pass."""

    def __init__(self, state_dir: Path) -> None:
        self.ticks = 0
        self.farm_file = state_dir / "m.kanna.farm.json"
        self.farm_file.touch()
        self.fields: Callable[[float], dict[str, Any] | None] = lambda _s: {}  # of the picture at that second
        self.beats_from: dict[WatchName, float] = {"hud-watch": 0.0, "watch": 0.0, "human-input": 0.0}
        self.at: list[tuple[float, Callable[[], None]]] = []
        self.idle: float | None = 700.0
        self.front: Result[None, str] = Success(None)
        self.journal: list[str] = []
        self.front_s: float | None = None
        self.log: list[str] = []
        self.stops: list[str] = []
        self.state: Any = None
        records: Any = SimpleNamespace(write=lambda _record: Success(None))
        self.safety = SafetyMonitor(records, state_dir)
        self.safety.use_clock(self.now_ns)
        self.safety.bind(self.stops.append)

    def now_ns(self) -> int:
        return 100 * S + round(self.ticks * TICK_S * S)

    def now_s(self) -> float:
        return self.ticks * TICK_S

    def _tick(self) -> None:
        now = self.now_s()
        for watch, from_s in self.beats_from.items():
            if now >= from_s:
                self.safety.beat(watch)
        for due in [do for at_s, do in self.at if at_s <= now]:
            due()
        self.at = [(at_s, do) for at_s, do in self.at if at_s > now]
        fields = self.fields(now) if self.ticks % 4 == 0 else None
        if fields is not None:
            self.state = seen(t_ns=self.now_ns(), **fields)

    def sleep(self, seconds: float) -> None:
        for _ in range(max(1, round(seconds / TICK_S))):
            self.ticks += 1
            assert self.now_s() < 60, "it never ends"
            self._tick()

    def wait_newer(self, after_ns: int, timeout_s: float) -> Any:
        if self.state is None or self.state.t_ns <= after_ns:
            self.sleep(timeout_s)
        return self.state if self.state is not None and self.state.t_ns > after_ns else None

    def stopped(self) -> bool:
        return bool(self.stops)

    def idle_seconds(self) -> float | None:
        self.journal.append("idle")
        return self.idle

    def bring_to_front(self, _mode: str) -> Result[None, str]:
        self.journal.append("front")
        self.front_s = self.now_s()
        return self.front

    def check(self, **more: Any) -> Any:
        shared = SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=np.zeros((60, 100, 3), np.uint8))
        run: Any = SimpleNamespace(clock=self, shared=shared, node_map={}, rg=SimpleNamespace(graph=[]), ropes=None,
                                   log=lambda text, _error: self.log.append(text))
        me: Any = self
        self._tick()
        fields: dict[str, Any] = {"focus_mode": "auto", "class_key": "kanna", "moves": KANNA_MOVES[0], "measuring": False,
                                  "unattended": True, "kit": kit(), "idle_seconds": self.idle_seconds, **more}
        return run_start_checks(StartParts(run=run, farm_file=self.farm_file, hud=me, safety=self.safety,
                                           focus=me, stopped=self.stopped, **fields))


@pytest.fixture
def room(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Room:
    room = Room(tmp_path)

    def answers(name: str, answer: Any) -> None:
        def called(*_args: Any) -> Any:
            room.journal.append(name)
            return answer
        monkeypatch.setattr(start, name, called)

    room.answers = answers  # type: ignore[attr-defined]
    answers("load_farm_file", Success(PLAN))
    answers("validate_farm", [])
    monkeypatch.setattr(start, "unsourced", lambda _moves: ())
    monkeypatch.setattr(start, "numbers_used", lambda _rg, _stops: frozenset({"side.usual_px"}))
    return room


def lies_over(from_s: float, until_s: float = 99.0) -> Callable[[float], dict[str, Any]]:
    over = Overlay((100, 200, 500, 450), round((100 + from_s) * S), "unknown", "")
    return lambda s: {"overlays": (over,)} if from_s <= s < until_s else {}


FILES = ["load_farm_file", "validate_farm"]
ALL = [*FILES, "idle", "front"]


def test_a_start_with_nothing_wrong(room: Room):
    assert room.check() == Success(PLAN)
    assert room.journal == ALL and room.log == []
    assert room.front_s is not None and room.front_s >= 2.0  # so long the player watch has looked


def _farm(**changes: Any) -> Callable[[Any], None]:
    return lambda room: room.answers("load_farm_file", Success(dataclasses.replace(PLAN, **changes)))


def _shows(**fields: Any) -> Callable[[Any], None]:
    return lambda room: setattr(room, "fields", lambda _s: fields)


def _silent(watch: WatchName) -> Callable[[Any], None]:
    return lambda room: room.beats_from.pop(watch) and None


def _open(from_s: float) -> Callable[[Any], None]:
    return lambda room: setattr(room, "fields", lies_over(from_s))


def _player(room: Room) -> None:
    room.at.append((1.9, lambda: room.safety.hold(StopCause.OTHER_PLAYER, "Another player is on the map.")))


@pytest.mark.parametrize(("fault", "code", "reason", "words", "called"), [
    (lambda room: room.answers("load_farm_file", Failure("no file")), 5, "farm_file", "no file", FILES[:1]),
    (_farm(minimap_size=(162, 82)), 5, "farm_file", "for a 162x82 minimap, the game shows 100x60", FILES[:1]),
    (lambda room: room.answers("validate_farm", [Problem("stop 1", "One."), Problem("stop 2", "Two.")]), 5, "farm_file",
     "stop 1: One.\nstop 2: Two.", FILES),
    (_farm(game_px_per_minimap_px=None), 5, "camera_scrolls", "write it into m.kanna.farm.json", FILES),  # H240
    (_farm(game_px_per_minimap_px=None, after_move_skill=True), 5, "camera_scrolls", "Without farm points", FILES),
    (_farm(game_px_per_minimap_px=13.7), 5, "camera_scrolls", "1370x822", FILES),
    (_farm(minimap_size=(100, 60), game_px_per_minimap_px=12.9), 5, "camera_scrolls", "1290x774", FILES),
    (_shows(dead=True), 20, "died", "dead", FILES),
    (_open(0.2), 21, "unknown_window", "400x250 pixels at (100, 200)", FILES),
    (_shows(minimap_seen=False), 21, "unknown_window", "covered", FILES),
    (_shows(exp=None, mp=None), 28, "hud_unreadable", "the EXP number and the MP bar", FILES),
    (_shows(hp=None), 28, "hud_unreadable", "the HP bar", FILES),
    (_shows(dead=None), 28, "hud_unreadable", "alive", FILES),
    (lambda room: setattr(room, "fields", lambda _s: None), 28, "hud_unreadable", "No new picture", FILES),
    (_silent("hud-watch"), 29, "watch_dead", "windows and HP", FILES),
    (_silent("watch"), 29, "watch_dead", "other players", FILES),
    (_silent("human-input"), 29, "watch_dead", "a person at the PC", FILES),
    (_player, 15, "other_player", "Another player", FILES),
    (lambda room: setattr(room, "idle", 599.9), 23, "human_input", "10 minutes", ALL[:3]),
    (lambda room: setattr(room, "idle", None), 23, "human_input", "Try again", ALL[:3]),
    (lambda room: setattr(room, "front", Failure("The game did not come.")), 24, "no_focus", "did not come", ALL),
    (lambda room: setattr(room, "front", Failure(DEAF)), 29, "watch_dead", "did not hear", ALL),
])
def test_each_fault_ends_the_start_before_the_next_step(room: Room, fault, code, reason, words, called):
    fault(room)
    end = room.check().failure()
    assert (end.code, end.reason) == (code, reason) and words in end.detail
    assert room.journal == called


def test_a_watch_for_the_picture_that_did_not_start_says_why(room: Room):
    """Without it Hong reads "no new picture" and looks for a covered game."""
    room.fields = lambda _s: None
    room.beats_from.pop("hud-watch")
    room.safety.hold(StopCause.WATCH_DEAD, "The whole-monitor picture is switched off.")
    end = room.check().failure()
    assert (end.code, end.detail) == (29, "The whole-monitor picture is switched off.") and room.journal == FILES
    assert room.stops == []


def test_without_a_farm_file_the_minimap_size_still_counts(room: Room):
    room.farm_file.unlink()
    csv = room.farm_file.with_name("m.csv")
    assert farm_path_for(csv, "kanna") == room.farm_file
    csv.write_text("# minimap_size=162,62\nheader\nblue_node,\"(1, 2)\"\nblue_node,\"(30, 2)\"\n", encoding="utf-8")
    ended = room.check(unattended=False).failure()
    assert (ended.code, ended.reason) == (5, "farm_file") and "162x62 minimap, the game shows 100x60" in ended.detail


def test_without_a_minimap_picture_there_is_no_start():
    shared: Any = SimpleNamespace(minimap_frame_lock=threading.Lock(), minimap_frame=None)
    run: Any = SimpleNamespace(shared=shared)
    assert "no picture of the minimap" in (start._other_minimap(PLAN, run) or "")


def test_a_number_nobody_has_measured(room: Room, monkeypatch: pytest.MonkeyPatch):
    """Only one that the route uses counts, and a measurement may use start values: it is there to replace them."""
    monkeypatch.setattr(start, "unsourced", lambda _moves: ("side.usual_px", "up.time_s"))
    end = room.check().failure()
    assert (end.code, end.reason) == (5, "not_measured") and room.journal == FILES
    assert end.detail == (
        "side.usual_px of Kanna has not been measured. Write its value and where it comes from into the profile; python -m "
        "src.route.harness.measure_moves --supervised --class kanna measures most of them.")
    assert is_successful(room.check(measuring=True))
    monkeypatch.setattr(start, "numbers_used", lambda _rg, _stops: frozenset({"walk_px_per_s"}))
    assert is_successful(room.check())


def test_a_measurement_is_no_excuse_on_a_scrolling_map(room: Room):
    _farm(game_px_per_minimap_px=16.0)(room)
    assert room.check(measuring=True).failure().reason == "camera_scrolls"


def test_with_somebody_at_the_pc(room: Room, monkeypatch: pytest.MonkeyPatch):
    """The questions about an empty room are not asked; a deaf watch for a person refuses all the same (H184)."""
    monkeypatch.setattr(start, "unsourced", lambda _moves: ("side.usual_px",))
    _farm(game_px_per_minimap_px=None)(room)
    room.idle = 1.0
    room.front = Failure(DEAF)
    assert room.check(unattended=False).failure().reason == "watch_dead"
    assert room.journal == [*FILES, "front"]


def test_what_goes_away_in_time_or_does_not_matter_is_no_fault(room: Room):
    window, once = lies_over(0.2, 3.0), {1.0: {"dead": True}}
    room.fields = lambda s: {"mp": None, "level": 61, **window(s), **once.get(round(s, 2), {})}
    assert is_successful(room.check(needs_mp=False))
    assert room.front_s is not None and room.front_s >= 3.0
    assert room.log == ["The game shows level 61, the profile says 50."]


def test_a_player_watch_that_answers_late_still_looks_for_two_seconds(room: Room):
    room.beats_from["watch"] = 5.5
    assert is_successful(room.check())
    assert room.front_s is not None and room.front_s >= 7.5


def test_a_touch_after_the_watch_is_armed_ends_the_start(room: Room):
    room.at.append((0.5, lambda: room.safety.report(StopCause.HUMAN_INPUT, "the click on Start")))
    real = room.idle_seconds
    room.idle_seconds = lambda: room.safety.report(StopCause.HUMAN_INPUT, "The mouse was moved.") or real()  # type: ignore
    assert room.check().failure().reason == "cancelled"  # the session goes by the stop
    assert room.stops == ["human_input"] and "front" not in room.journal


def test_no_key_after_a_stop_or_beside_any_fault(tmp_path: Path, room: Room):
    """Made-up starts with faults that come and go: the first key goes out only when nothing speaks against it then."""
    chance = random.Random(3)
    fronts = 0
    for number in range(250):
        this = Room(tmp_path)
        faults: list[dict[str, Any]] = [{"dead": True}, {"hud_seen": False}, {"exp": None}, {"hp": None}, {"dead": None}]
        bad = [(at := chance.uniform(0, 4), at + chance.uniform(0.1, 3), chance.choice(faults))
               for _ in range(chance.randrange(3))]
        this.fields = lambda s, bad=bad: {k: v for a, b, what in bad if a <= s < b for k, v in what.items()}
        for watch in ("hud-watch", "watch", "human-input"):
            this.beats_from[watch] = chance.choice([0.0, 0.0, chance.uniform(0, 9)])
        stop_s = chance.choice([99.0, 99.0, chance.uniform(0, 4)])
        this.at.append((stop_s, lambda this=this: this.stops.append("hotkey")))
        this.idle = chance.choice([700.0, 700.0, 700.0, 20.0])
        answer = this.check()
        room.journal.clear()
        if this.front_s is None:
            assert not is_successful(answer), number
            continue
        fronts += 1
        assert is_successful(answer) and not this.stops and this.idle > 600, number
        assert max(this.beats_from.values()) <= this.front_s and this.beats_from["watch"] + 2 <= this.front_s + 1e-6, number
        assert this.safety.arm() is None, number  # armed, and nothing has come since
    assert 60 < fronts < 200


def test_the_games_picture_has_the_size_of_the_layout():
    assert load_layout(DEFAULT_LAYOUT).unwrap().size == start.GAME_PICTURE


# --- refuse_start and the proofs --------------------------------------------------------------------------------------

@pytest.fixture
def proven(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(start, "BOT_TEST_SEEN", True)
    for name, part in ALL_PARTS:
        assert is_successful(write_proof(name, part, {}, tmp_path, made_with=proof_sum(part)))
    return tmp_path


def refused(state_dir: Path, *, unattended: bool = True, looked: float | None = 10.0, idle: float | None = 600.0) -> str:
    looked_at = None if looked is None else time.time() - looked
    answer = refuse_start(unattended=unattended, looked_at=looked_at, state_dir=state_dir, idle=lambda: idle)
    return "" if is_successful(answer) else answer.failure()


def test_a_start_with_nobody_at_the_pc(proven: Path):
    assert refused(proven) == refused(proven, looked=299) == refused(proven, looked=-4) == ""
    assert "used 599 s ago" in refused(proven, idle=599.9, looked=None)  # the idle time is asked before the look
    assert "does not say" in refused(proven, idle=None)
    assert refused(proven, looked=None).endswith("(--looked-at).")
    assert refused(proven, looked=302).endswith("The last one is 302 s old.")
    assert refused(proven, looked=-60).endswith("in the future.")


def test_nobody_at_the_pc_waits_for_the_bot_test(proven: Path, room: Room, monkeypatch: pytest.MonkeyPatch):
    """H261: on every map, and one switch lifts the rule for scrolling maps with it."""
    _farm(game_px_per_minimap_px=16.0)(room)
    assert is_successful(room.check())
    monkeypatch.undo()  # as the code stands
    assert "(H261)" in refused(proven) and refused(proven, unattended=False) == ""


def test_the_last_end_blocks_every_start(tmp_path: Path):
    """Also one with somebody at the PC, and before anything else is asked."""
    run = tmp_path / "run"
    mark_running(run, tmp_path)
    for unattended in (True, False):
        assert "was cut off" in refused(tmp_path, unattended=unattended)
    complete_needs_look(run, 21, "unknown_window", "A window lay over the game.", "", run / "end.png", tmp_path)
    text = refused(tmp_path, unattended=False)
    assert "looked at: A window lay over the game. Picture: " in text and "end.png" in text and "needs_look show" in text
    (tmp_path / "needs_look.json").write_text("{", encoding="utf-8")
    assert "damaged" in refused(tmp_path, unattended=False)


COMMANDS = {"windows": "focus_check windows", "person": "focus_check windows --person", "pass": "focus_check pass",
            "title": "focus_check title", "link_loss": "focus_check link-loss, started before the probe link_loss_hold"}


@pytest.mark.parametrize(("name", "part"), ALL_PARTS)
def test_each_missing_proof_refuses_a_start_with_nobody_there(proven: Path, name: str, part: Any):
    assert is_successful(forget_proof(part, proven))
    text = refused(proven, idle=0.0)
    assert f"{COMMANDS[part]}. See" in text and text.count("focus_check") == 1 and "since you tested it" not in text
    assert refused(proven, unattended=False, idle=0.0) == ""
    (proven / f"{name}.json").write_text('{"passed": ', encoding="utf-8")  # damaged: like missing
    assert COMMANDS[part] in refused(proven)
    assert is_successful(write_proof(name, part, {}, proven, made_with=proof_sum(part)))  # type: ignore[arg-type]


def test_a_proof_that_did_not_pass_or_has_no_sum_is_none(proven: Path):
    for name, part, change in (("m1", "windows", {"passed": 1}), ("m2", "title", {"sum": None}), ("m1", "person", {"sum": None})):
        path = proven / f"{name}.json"
        good = path.read_bytes()
        proofs = json.loads(good)
        proofs[part].update(change)
        path.write_text(json.dumps(proofs), encoding="utf-8")
        assert not is_successful(proofs_done(proven)), part
        path.write_bytes(good)
    assert proofs_done(proven) == Success(None)


def test_a_proof_goes_only_into_its_own_file_and_with_its_sum(tmp_path: Path):
    assert not is_successful(write_proof("m1", "title", {}, tmp_path, made_with="x"))
    assert not is_successful(write_proof("m2", "title", {}, tmp_path, made_with=None))
    assert not (tmp_path / "m1.json").exists() and not (tmp_path / "m2.json").exists()
    assert forget_proof("pass", tmp_path) == Success(None)


CODE = {"src/screen/title.py": b"a\r\nb\r\n", "src/screen/CLAUDE.md": b"note", "assets/hud/gms_hud.json": b"{}",
        "src/screen/__pycache__/title.pyc": b"1", "src/farm/human_input.py": b"watch\r\n",
        "src/input/link_repair.py": b"tap\r\n"}


@pytest.mark.parametrize(("file", "content", "voids"), [
    ("src/screen/title.py", b"a\nc\n", "title"), ("assets/hud/gms_hud.json", b"[]", "title"),
    ("assets/hud/new.png", b"x", "title"), ("src/farm/human_input.py", b"watch # more\n", "person"),
    ("src/input/link_repair.py", b"tap twice\n", "link_loss"),
    ("src/screen/title.py", b"a\nb\n", None), ("src/screen/__pycache__/title.pyc", b"2", None),
    ("src/screen/CLAUDE.md", b"other", None), ("src/farm/focus.py", b"x", None),
])
def test_a_proof_counts_only_for_the_code_it_was_made_with(tmp_path: Path, monkeypatch, file, content, voids):
    monkeypatch.setattr(start, "BOT_TEST_SEEN", True)
    code, state = tmp_path / "checkout", tmp_path / "state"
    monkeypatch.setattr(start, "CODE_ROOT", code)
    for name, raw in {**CODE, file: CODE.get(file, b"")}.items():
        if raw or name in CODE:
            (code / name).parent.mkdir(parents=True, exist_ok=True)
            (code / name).write_bytes(raw)
    for name, part in ALL_PARTS:
        write_proof(name, part, {}, state, made_with=proof_sum(part))
    assert refused(state) == ""
    (code / file).write_bytes(content)
    text = refused(state)
    assert ("changed since)" in text) == (voids is not None) and text.count("focus_check") <= (2 if voids == "person" else 1)
    if voids == "person":  # only Hong can repeat that test, so the text tells him how
        for word in ("mouse", "letter", "volume key", "F12", "half a minute", "close the game", "windows --person"):
            assert word in text.partition("\n")[2]


def test_two_commands_at_once_lose_nothing(tmp_path: Path):
    def fill(part: Any) -> None:
        for number in range(60):
            faults.append(write_proof("m2", part, {"n": number}, tmp_path, made_with="x"))
            if part == "pass":
                faults.append(forget_proof("pass", tmp_path))

    faults: list[Result[None, str]] = []
    threads = [threading.Thread(target=fill, args=(part,)) for part in ("pass", "title")]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert all(map(is_successful, faults))
    proofs = json.loads((tmp_path / "m2.json").read_text(encoding="utf-8"))
    assert list(proofs) == ["title"] and proofs["title"]["facts"] == {"n": 59}


def test_a_held_lock_is_a_failure(proven: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr(start, "_LOCK_S", 0.05)
    with start._proofs_locked(proven):
        assert not is_successful(forget_proof("pass", proven))
    assert refused(proven) == ""


def test_only_two_files_write_proofs():
    """The simulator or a tool that wrote one would let a start through that nobody has tried."""
    root = Path(start.__file__).parents[2]
    writers = {file.relative_to(root).as_posix() for folder in ("src", "tools") for file in (root / folder).rglob("*.py")
               if "write_proof(" in file.read_text(encoding="utf-8")}
    assert writers <= {"src/farm/start.py", "src/farm/measure/focus_check.py"}


# --- close_run --------------------------------------------------------------------------------------------------------

CLEAR = FinalLook(True, 10, "clear", None)
BLOCKED = FinalLook(False, 10, "not clear: window 400x250 at (100, 200)", Path("end.png"))


class End:
    """One run that is over: its note says "running"."""

    def __init__(self, state_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.state_dir, self.run = state_dir, state_dir / "run"
        self.look, self.looks, self.sounds = CLEAR, 0, 0
        assert is_successful(mark_running(self.run, state_dir))
        monkeypatch.setattr(start, "take_final_look", self._take)
        monkeypatch.setattr(start, "play_end_sound", self._play)

    def _take(self, *_args: Any, **_more: Any) -> FinalLook:
        self.looks += 1
        return self.look

    def _play(self) -> None:
        self.sounds += 1

    def ask_to_stop(self) -> None:
        (self.state_dir / "stop_now").touch()

    def close(self, code: int, reason: str | None, source: str | None = None, *, detail: str = "", ready: bool = True,
              hud: Any = object()) -> FinalLook | None:
        return close_run(code, reason, source, detail=detail, reached_ready=ready, hud=hud, run_folder=self.run,
                         state_dir=self.state_dir)

    def note(self) -> Any:
        return read_needs_look(self.state_dir)


@pytest.fixture
def end(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> End:
    return End(tmp_path, monkeypatch)


def test_a_harmless_end_lets_the_next_run_start(end: End):
    assert end.close(0, "stopped", "timer") == CLEAR
    assert end.note() is None and end.sounds == 0


def test_an_end_before_the_start_checks_gets_no_look(end: End):
    assert end.close(4, None, ready=False, hud=None) is None
    assert end.note() is None and (end.looks, end.sounds) == (0, 0)


@pytest.mark.parametrize(("code", "reason", "detail", "look", "words"), [
    (21, "unknown_window", "A window lay over the game.", CLEAR, "A window lay over the game."),
    (0, "max_laps", "", BLOCKED, "The run ended with max_laps (exit 0)."),
    (7, None, "", CLEAR, "The run crashed or ended without a reason (exit 7)."),
])
def test_an_end_that_somebody_must_see(end: End, code, reason, detail, look, words):
    end.look = look
    assert end.close(code, reason, detail=detail) == look
    note = end.note()
    assert (note.state, note.code, note.reason, note.detail, note.look) == ("ended", code, reason, words, look.text)
    assert (note.picture or "").endswith("end.png" if look is BLOCKED else "") and end.sounds == 1


def test_a_run_whose_game_nobody_could_look_at_needs_a_look(end: End):
    end.close(0, "max_laps", hud=None)
    assert end.note().look == "not clear: no fresh picture"


@pytest.mark.parametrize(("code", "reason", "source", "detail", "words"), [
    (0, "max_laps", None, "", "An agent asked for the stop."), (0, "stopped", "timer", "", "An agent asked for the stop."),
    (4, None, None, "", "An agent asked for the stop."), (23, "human_input", None, "The mouse was moved.", "The mouse was moved."),
])
def test_an_agents_stop_that_came_second_still_blocks(end: End, code, reason, source, detail, words):
    end.ask_to_stop()
    end.close(code, reason, source, detail=detail)
    assert (end.note().state, end.note().detail) == ("ended", words)
    assert not stop_asked(end.state_dir)  # it would stop the next run


def test_another_runs_note_and_stop_file_stay(end: End, tmp_path: Path):
    end.run = tmp_path / "older"
    for code, reason in ((0, "max_laps"), (21, "unknown_window")):
        end.ask_to_stop()
        end.close(code, reason)
        assert end.note().state == "running" and end.note().run_folder.endswith("run") and stop_asked(tmp_path)


@pytest.mark.parametrize("broken", ["take_final_look", "stop_asked", "restart_rule", "remove_needs_look", "complete_needs_look"])
def test_an_error_while_closing_leaves_the_block(end: End, monkeypatch, broken: str):
    def fail(*_args: Any, **_more: Any) -> None:
        raise KeyError(broken)

    monkeypatch.setattr(start, broken, fail)
    if broken in ("stop_asked", "complete_needs_look"):
        end.ask_to_stop()
    end.close(0, "max_laps")
    assert end.note().state == "running" and not stop_asked(end.state_dir)


def test_a_note_that_cannot_be_changed_is_in_the_log(end: End, monkeypatch, caplog):
    monkeypatch.setattr(start, "complete_needs_look", lambda *_args: Failure("somebody reads it"))
    end.close(21, "unknown_window")
    assert "exit 21, unknown_window" in caplog.text and "somebody reads it" in caplog.text
    assert end.note().state == "running" and end.sounds == 1 and OTHER_RUN not in caplog.text
