"""The false-alarm budget (`src/farm/measure/false_alarms.py`, DES-B6a unit 5a).

Most tests give the command recordings of made-up `HudState`s: `load_pictures` and `make_watch` are replaced, the rules,
the monitor and the counting are the real ones. One slow test goes through a real recording and the real `HudWatch`."""

import dataclasses
import json
from collections.abc import Iterator, Sequence
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
import numpy as np
import pytest

import src.farm.measure.covered_window as covered_window
import src.farm.measure.false_alarms as false_alarms
from src.farm.measure.false_alarms import Entry, Played, keep_windows, load_old, main, reader_sum
from src.farm.needs_look import mark_running
from src.screen.layout import DEFAULT_LAYOUT, load_layout
from src.screen.record import PictureWriter
from src.screen.types import HudState, Overlay, ScreenFrame
from src.screen.watch import ExpectCall, HudWatch
from src.screen.windows import GameCut, WindowLook

S = 1_000_000_000
T0 = 500 * S  # the stamp of second 0
HOUR = 3600 * S
FINE = HudState(t_ns=T0, minimap_seen=True, hud_seen=True, game_box=(0, 31, 1366, 799), title_active=True, hp=0.9, mp=0.8,
                exp=0.5, level=200, exp_points=1000, dead=False, overlays=(), summons={})
NO_EXP = {"exp": None, "exp_points": None}
UNKNOWN_DEAD = {"dead": None}
Change = tuple[float, float, dict[str, Any]]


def window(first_s: float) -> dict[str, Any]:
    return {"overlays": (Overlay((100, 200, 500, 450), T0 + round(first_s * S), "unknown", ""),)}


def states(length_s: float, *changes: Change, pace_s: float = 0.2) -> list[HudState]:
    """A picture every 0.2 s, fine but for the changes (from, to, fields); both ends included."""
    made = []
    for i in range(round(length_s / pace_s) + 1):
        at = i * pace_s
        fields: dict[str, Any] = {}
        for start, end, change in changes:
            if start - 0.01 <= at <= end + 0.01:
                fields |= change
        made.append(dataclasses.replace(FINE, t_ns=T0 + round(at * S), **fields))
    return made


class Bench:
    """A folder with recordings and the command on them."""

    def __init__(self, folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        self.folder = folder
        self.state_dir = folder / "state"
        self.entries: list[dict[str, Any]] = []
        self.plays: list[str] = []  # the recordings that were played, one per stretch of pictures
        self.expects: list[ExpectCall] = []
        self._states: dict[str, Sequence[HudState]] = {}
        monkeypatch.setattr(false_alarms, "load_pictures", self._load)
        monkeypatch.setattr(false_alarms, "make_watch", lambda _: self._watch)
        monkeypatch.setattr(covered_window, "run_cases", lambda *_, **__: (False, []))  # test_covered_window.py

    @property
    def _watch(self) -> Any:
        def step(frame: ScreenFrame) -> HudState:
            return next(state for state in self._states[self.plays[-1]] if state.t_ns == frame.t_ns)
        return SimpleNamespace(step=step, expect=lambda kind, box, until: self.expects.append(ExpectCall(0, kind, box, until)))

    def _load(self, folder: Path) -> Iterator[ScreenFrame]:
        self.plays.append(folder.name)
        for state in self._states[folder.name]:
            yield ScreenFrame(np.zeros((1, 1, 3), np.uint8), state.t_ns, None)

    def add(self, name: str, made: Sequence[HudState], **entry: Any) -> Path:
        folder = self.folder / name
        folder.mkdir(exist_ok=True)
        (folder / "session.json").write_text("{}", encoding="utf-8")
        self._states[name] = made
        self.entries.append({"folder": name, "form": "recorder", "kind": "idle", "class_key": "kanna", "front": True, **entry})
        return folder

    def code(self, *more: str) -> int:
        (self.folder / "set.json").write_text(json.dumps(self.entries), encoding="utf-8")
        return main(["--set", str(self.folder / "set.json"), "--class-key", "kanna", "--hours", "0", *more], self.state_dir)

    def result(self, *more: str) -> dict[str, Any]:
        assert self.code(*more) == 1
        return json.loads((self.folder / "result.json").read_text(encoding="utf-8"))

    def alarms(self) -> list[tuple[str, float]]:
        return [(alarm["cause"], alarm["second"]) for alarm in self.result()["alarms"]]

    def keep(self, name: str) -> dict[str, Any]:
        return json.loads((self.folder / f"keep-{name}.json").read_text(encoding="utf-8"))


@pytest.fixture
def bench(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Bench:
    return Bench(tmp_path, monkeypatch)


# --- what is an alarm --------------------------------------------------------------------------------------------------

def test_one_window_is_one_alarm_and_the_next_one_another(bench: Bench) -> None:
    bench.add("a", states(30, (4, 9, window(4)), (15, 17, window(15))))
    assert bench.alarms() == [("unknown_window", 5.0), ("unknown_window", 16.0)]


def test_a_final_look_that_passes_over_one_bad_picture_is_no_alarm(bench: Bench) -> None:
    bench.add("a", states(10, (5, 5, UNKNOWN_DEAD)))
    result = bench.result()
    assert result["alarms"] == [] and result["passed_over"] == 1


def test_two_bad_pictures_in_a_row_are_one_alarm(bench: Bench) -> None:
    bench.add("a", states(10, (5, 5.2, UNKNOWN_DEAD)))
    result = bench.result()
    assert [alarm["cause"] for alarm in result["alarms"]] == ["final_look"] and result["passed_over"] == 0


def test_nor_when_a_look_ends_between_them(bench: Bench) -> None:
    bench.add("a", states(10, (6, 6.2, UNKNOWN_DEAD)))
    result = bench.result()
    assert len(result["alarms"]) == 1 and result["passed_over"] == 0


def test_a_final_look_goes_on_after_its_2_s_for_a_bad_picture_at_the_end(bench: Bench) -> None:
    """Picture 6.0 is the last of the look from 4.0 on: the two after it excuse it, or the next one confirms it."""
    bench.add("excused", states(10, (6, 6, UNKNOWN_DEAD)))
    bench.add("confirmed", states(10, (6, 6.2, UNKNOWN_DEAD)))
    assert [alarm["recording"] for alarm in bench.result()["alarms"]] == ["confirmed"]


@pytest.mark.parametrize("length_s", [5.8, 6.2], ids=["within its 2 s", "while it is still open"])
def test_a_look_that_the_recording_cuts_off_is_not_judged(bench: Bench, length_s: float) -> None:
    bench.add("a", states(length_s, (min(6.0, length_s - 0.2), 6.0, UNKNOWN_DEAD)))
    assert bench.alarms() == []


def test_a_start_refused_for_5_s_is_one_alarm(bench: Bench) -> None:
    """The start checks use no picture of their first second, so 4.8 s are enough."""
    bench.add("long", states(20, (7, 11.8, NO_EXP)))
    bench.add("short", states(20, (7, 10, NO_EXP)))
    alarms = bench.result()["alarms"]
    assert [(alarm["recording"], alarm["cause"], alarm["detail"]) for alarm in alarms] \
        == [("long", "start_refused", "No start for 5 s: the EXP number.")]


def test_the_mp_bar_counts_only_where_it_is_needed(bench: Bench) -> None:
    bench.add("with", states(10, (0, 10, {"mp": None})))
    bench.add("without", states(10, (0, 10, {"mp": None})), needs_mp=False)
    assert [alarm["recording"] for alarm in bench.result()["alarms"]] == ["with"]


def test_a_hole_begins_anew(bench: Bench) -> None:
    """One bad picture on each side of the hole: 3 s of cover to rules that went on over it."""
    made = states(10, (4, 4, {"minimap_seen": False}), (7, 7, {"minimap_seen": False}))
    bench.add("a", [state for state in made if not 4.1 * S < state.t_ns - T0 < 6.9 * S])
    assert bench.alarms() == []


def test_the_title_bar_decides_only_where_the_game_was_in_front(bench: Bench) -> None:
    other_window = (4, 6, {"title_active": False})
    bench.add("front", states(10, other_window))
    bench.add("nobody-knows", states(10, other_window), front=None)
    result = bench.result()
    assert [(alarm["recording"], alarm["cause"]) for alarm in result["alarms"]] == [("front", "focus_lost")]
    assert result["misreads"] == 0


def test_an_active_title_bar_behind_another_window_is_a_misread(bench: Bench) -> None:
    changes = ((0, 10, {"title_active": False}), (4, 4.6, {"title_active": True}), (7, 7.4, {"title_active": True}))
    bench.add("behind", states(10, *changes), front=False)
    bench.add("nobody-knows", states(10, *changes), front=None)
    result = bench.result()
    assert result["alarms"] == [] and result["misreads"] == 1  # 0.6 s is one, 0.4 s is none


def test_a_title_bar_that_cannot_be_read_for_10_s_refuses_the_start(bench: Bench) -> None:
    bench.add("a", states(15, (2, 15, {"title_active": None})), front=None)
    assert [cause for cause, _ in bench.alarms()] == ["hud_unreadable"]


# --- true events, hours ------------------------------------------------------------------------------------------------

def test_a_true_event_takes_its_alarms_and_its_time(bench: Bench) -> None:
    bench.add("a", states(30, (4, 9, window(4)), (15, 17, window(15))),
              true_events=[{"from_s": 4, "to_s": 9, "what": "his own menu"}])
    result = bench.result()
    assert [alarm["second"] for alarm in result["alarms"]] == [16.0]
    # 30 s less the event, and less the time from each alarm to the first good picture: 9.0 to 9.2 and 16.0 to 17.2
    assert result["hours"] * 3600 == pytest.approx(30 - 5 - 0.2 - 1.2)


def test_what_goes_on_after_the_true_event_is_an_alarm(bench: Bench) -> None:
    """The window closes at 6; the reader still lists it at 14."""
    bench.add("a", states(20, (4, 14, window(4))), true_events=[{"from_s": 4, "to_s": 6, "what": "his own menu"}])
    assert "final_look" in [cause for cause, _ in bench.alarms()]


def test_whose_hours_count(bench: Bench) -> None:
    for name, entry in {"idle": {}, "play": {"kind": "play"}, "run": {"kind": "run", "front": None},
                        "other-class": {"kind": "play", "class_key": "night_lord"},
                        "found-here": {"kind": "play", "found_here": True}}.items():
        bench.add(name, states(36), **entry)
    bench.add("slow", states(36, pace_s=0.6), kind="play")  # not the pace of a run
    result = bench.result()
    assert result["hours"] == pytest.approx(0.04)
    assert result["moving_hours"] == pytest.approx(0.02)
    assert result["front_hours"] == pytest.approx(0.03)


def test_a_thinned_recording_keeps_its_hours_only_with_the_same_readers(bench: Bench) -> None:
    folder = bench.add("a", states(10))
    sum_ = bench.result()["sha256"]
    for made_with, hours in ((sum_, 1.5), ("another", 0.0)):
        (folder / "session.json").write_text(json.dumps({"thinned": {"sha256": made_with, "hours": 1.5}}), encoding="utf-8")
        assert bench.result()["hours"] == hours


def test_true_events_stay_in_place_when_a_recording_is_thinned(bench: Bench) -> None:
    event = [{"from_s": 14, "to_s": 18, "what": "a real window"}]
    folder = bench.add("a", states(30, (14, 17, window(14))), true_events=event)
    assert bench.alarms() == []
    (folder / "session.json").write_text(json.dumps({"thinned": {"sha256": "x", "hours": 1}}), encoding="utf-8")
    (folder / "kept-000001.hxp").write_bytes(b"x")
    bench.entries.clear()
    bench.add("a", [state for state in states(30, (14, 17, window(14))) if state.t_ns >= T0 + 4 * S], true_events=event)
    (folder / "session.json").write_text(json.dumps({"thinned": {"sha256": "x", "hours": 1}}), encoding="utf-8")
    assert bench.alarms() == []
    assert bench.plays == ["a", "a"]
    (bench.folder / "played.json").write_text("{", encoding="utf-8")  # now nobody knows when it began
    assert bench.code() == 2


def test_seconds_count_from_the_recording_that_is_in_the_folder_now(bench: Bench) -> None:
    bench.add("a", states(10))
    bench.result()
    bench.entries.clear()
    folder = bench.add("a", [dataclasses.replace(state, t_ns=state.t_ns + 50 * S) for state in states(10, (4, 6, window(54)))],
                       true_events=[{"from_s": 4, "to_s": 6, "what": "his own menu"}])
    (folder / "seg-000002.hxp").write_bytes(b"another recording")
    assert bench.alarms() == []


# --- the verdict and the files -----------------------------------------------------------------------------------------

def test_result_and_verdict(bench: Bench) -> None:
    bench.add("a", states(10))
    result = bench.result()
    assert result == {"alarms": [], "covered_passed": False, "covered": [], "see_through": [],
                      "hours": pytest.approx(10 / 3600), "moving_hours": 0, "front_hours": pytest.approx(10 / 3600),
                      "passed_over": 0, "misreads": 0, "sha256": reader_sum(false_alarms.ROOT),
                      "verdict": "not passed"}  # nothing else is wrong: the covered-window test has not passed


def test_only_a_change_of_the_code_or_of_the_recording_plays_again(bench: Bench, tmp_path: Path,
                                                                   monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "checkout"
    for name in ("src/screen/watch.py", "src/screen/CLAUDE.md", "assets/hud/title.png", "src/farm/safety.py",
                 "src/farm/run_end.py"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(b"one\ntwo\n")
    monkeypatch.setattr(false_alarms, "ROOT", root)
    folder = bench.add("a", states(10, (4, 6, window(4))))

    def plays() -> int:
        before = len(bench.plays)
        bench.result()
        return len(bench.plays) - before

    assert plays() == 1
    (root / "src/screen/watch.py").write_bytes(b"one\r\ntwo\r\n")
    (root / "src/screen/CLAUDE.md").write_bytes(b"another note")
    bench.entries[0]["true_events"] = [{"from_s": 4, "to_s": 6, "what": "his own menu"}]
    assert plays() == 0 and bench.alarms() == []
    for name in ("src/screen/watch.py", "assets/hud/title.png", "src/farm/safety.py", "src/farm/run_end.py"):
        (root / name).write_bytes(b"changed")
        assert plays() == 1, name
    (folder / "seg-000002.hxp").write_bytes(b"more pictures")
    assert plays() == 1
    bench.entries[0]["front"] = None
    assert plays() == 1


def test_the_rune_panels_calls_are_repeated(bench: Bench) -> None:
    folder = bench.add("a", states(10))
    lines = [{"t_ns": T0 + 3 * S, "kind": "rune_panel", "box": [1, 2, 3, 4], "until_ns": T0 + 8 * S},
             {"t_ns": T0 + 99 * S, "kind": "rune_panel", "box": [1, 2, 3, 4], "until_ns": T0 + 100 * S}]
    (folder / "expects.jsonl").write_text("\n".join(map(json.dumps, lines)), encoding="utf-8")
    bench.result()
    assert [(call.box, call.until_ns) for call in bench.expects] == [((1, 2, 3, 4), T0 + 8 * S)]


def test_the_keep_file_has_the_sum_the_hours_and_six_reasons(bench: Bench) -> None:
    folder = bench.add("a", states(100, (20, 23, window(20)), (40, 40.6, window(40)), (60, 63, NO_EXP), (80, 80.2, UNKNOWN_DEAD)),
                       kind="run", true_events=[{"from_s": 19, "to_s": 23.2, "what": "a real window"}])
    (folder / "expects.jsonl").write_text(json.dumps(
        {"t_ns": T0 + 50 * S, "kind": "rune_panel", "box": [1, 2, 3, 4], "until_ns": T0 + 53 * S}), encoding="utf-8")
    result = bench.result()
    kept = bench.keep("a")
    assert kept["sha256"] == result["sha256"] and kept["hours"] == pytest.approx(result["hours"])
    clips = {(clip["why"], (clip["from_ns"] - T0) / S, (clip["to_ns"] - T0) / S) for clip in kept["windows"]}
    assert clips == {("alarm", 11.0, 26.0),  # the window at 21.0, although it is a true event
                     ("alarm", 68.0, 85.2),  # the look from 78 that went on to 80.2
                     ("event", 9.0, 28.2), ("stop", 40.0, 100.0), ("overlay", 18.0, 25.0), ("overlay", 38.0, 42.6),
                     ("rune", 45.0, 53.0), ("unread", 58.0, 68.0)}


def test_only_overlay_and_unread_are_limited() -> None:
    entry = Entry(Path("x"), "recorder", "idle", "kanna", True, None, None, True, (), False)
    alarms = [false_alarms.Found(i * S, i * S, i * S, "died", "") for i in range(41)]
    starts = [i * 80 * S for i in range(41)]
    played = Played(first_ns=0, last_ns=HOUR, rules=alarms, unread=starts, overlays=[(t, t + S) for t in starts])
    clips = keep_windows(entry, played)
    assert {why: sum(clip["why"] == why for clip in clips) for why in ("alarm", "overlay", "unread")} \
        == {"alarm": 41, "overlay": 40, "unread": 40}
    unread = [clip["from_ns"] + 2 * S for clip in clips if clip["why"] == "unread"]
    assert unread[0] == starts[0] and unread[-1] == starts[-1]


def test_no_keep_file_for_a_run_that_needs_a_look(bench: Bench) -> None:
    run_folder = bench.folder / "run"
    run_folder.mkdir()
    bench.add("run/pictures-of-the-run", states(5))
    bench._states["pictures-of-the-run"] = states(5)
    bench.add("other", states(5))
    mark_running(run_folder, bench.state_dir).unwrap()
    bench.result()
    assert [path.name for path in bench.folder.glob("keep-*")] == ["keep-other.json"]


def test_no_keep_file_while_the_needs_a_look_file_cannot_be_read(bench: Bench) -> None:
    bench.add("a", states(5))
    bench.state_dir.mkdir()
    (bench.state_dir / "needs_look.json").write_text("{", encoding="utf-8")
    bench.result()
    assert list(bench.folder.glob("keep-*")) == []


# --- wrong use ---------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize("change", [{"true_event": []}, {"kind": "playing"}, {"front": "yes"}, {"folder": "not-there"},
                                    {"pictures": "00000-00001"}, {"true_events": [{"from_s": 5, "to_s": 4}]}],
                         ids=lambda change: next(iter(change)))
def test_a_wrong_entry_is_refused(bench: Bench, change: dict[str, Any]) -> None:
    bench.add("a", states(5))
    bench.entries[0] |= change
    assert bench.code() == 2
    assert not (bench.folder / "result.json").exists()


def test_two_recordings_with_one_folder_name_are_refused(bench: Bench) -> None:
    """Their keep files would have one name."""
    bench.add("a", states(5))
    (bench.folder / "b" / "a").mkdir(parents=True)
    bench.entries.append({**bench.entries[0], "folder": "b/a"})
    assert bench.code() == 2


# --- the old form ------------------------------------------------------------------------------------------------------

@pytest.fixture
def old_folder(tmp_path: Path) -> Path:
    """Six pictures, one a second, each of its own shade; one of them is no picture."""
    folder = tmp_path / "old"
    folder.mkdir()
    lines = ["index,t_ns"]
    for i in range(6):
        cv2.imwrite(str(folder / f"{i:05d}.png"), np.full((4, 4, 3), i, np.uint8))
        lines.append(f"{i},{T0 + i * S}")
    (folder / "00003.png").write_bytes(b"cut off")
    (folder / "stamps.csv").write_text("\n".join(lines), encoding="utf-8")
    (folder / "Screenshot.png").write_bytes(b"")
    return folder


def test_a_stretch_of_an_old_folder_takes_both_ends(old_folder: Path) -> None:
    frames = list(load_old(old_folder, (1, 2, 3, 4), "00001-00004"))
    assert [(int(frame.bgr[0, 0, 0]), (frame.t_ns - T0) / S, frame.minimap_box) for frame in frames] \
        == [(1, 1.0, (1, 2, 3, 4)), (2, 2.0, (1, 2, 3, 4)), (4, 4.0, (1, 2, 3, 4))]


def test_an_old_folder_without_stamps_has_the_time_in_the_names(tmp_path: Path) -> None:
    for name in ("0000.304", "0011.900", "0002.500"):
        cv2.imwrite(str(tmp_path / f"{name}.png"), np.zeros((4, 4, 3), np.uint8))
    assert [frame.t_ns for frame in load_old(tmp_path, (1, 2, 3, 4))] == [304_000_000, 2_500_000_000, 11_900_000_000]


def test_a_bad_picture_counts_where_an_old_recording_has_few(bench: Bench, old_folder: Path) -> None:
    """The look from 0 to 2 s has one picture, 1.2 s before its end. A run's capture would have stopped; here it is the pace."""
    made = [dataclasses.replace(FINE, t_ns=T0 + round(at * S), dead=at == 0.8) for at in (0, 0.8, 2.1, 3.1, 4.1, 5.1)]
    (old_folder / "stamps.csv").write_text("index,t_ns\n" + "\n".join(f"{i},{s.t_ns}" for i, s in enumerate(made)), encoding="utf-8")
    cv2.imwrite(str(old_folder / "00003.png"), np.zeros((4, 4, 3), np.uint8))
    bench._states[""] = made
    bench.plays.append("")
    bench.entries = [{"folder": "old", "form": "old", "kind": "play", "class_key": "kanna", "minimap_box": [1, 2, 3, 4], "front": True}]
    assert bench.alarms() == [("final_look", 0.0)]


def test_an_old_folder_may_stand_twice(bench: Bench, old_folder: Path) -> None:
    bench._states[""] = states(5, (0, 5, {"title_active": False}), pace_s=1)
    bench.plays.append("")  # `load_old` is the real one and does not say which recording it plays
    old = {"folder": "old", "form": "old", "kind": "play", "class_key": "kanna", "minimap_box": [1, 2, 3, 4]}
    bench.entries = [{**old, "front": True, "pictures": "00000-00002"}, {**old, "front": None, "pictures": "00003-00005"}]
    result = bench.result()
    assert [(alarm["recording"], alarm["cause"]) for alarm in result["alarms"]] == [("old 00000-00002", "focus_lost")]
    assert result["hours"] == 0  # one picture a second is not the pace of a run
    assert list(bench.folder.glob("keep-*")) == []  # `record keep` cannot read it
    for wrong in ("00003-00009", "00002-00005"):  # an unknown name; a picture of the first entry
        bench.entries[1]["pictures"] = wrong
        assert bench.code() == 2, wrong


# --- through the real readers ------------------------------------------------------------------------------------------

class ChangedRectangle:
    """Stands in for the window finder: whatever differs from its first picture is one window."""

    def __init__(self) -> None:
        self._first: np.ndarray | None = None
        self._since = 0

    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook:
        assert cut is not None
        if self._first is None:
            self._first = cut.bgr
        rows, columns = np.nonzero((np.abs(cut.bgr.astype(int) - self._first) > 40).any(axis=2))
        if len(rows) == 0:
            self._since = 0
            return WindowLook((), True, False)
        self._since = self._since or cut.t_ns
        box = (int(columns.min()), int(rows.min()), int(columns.max()) + 1, int(rows.max()) + 1)
        return WindowLook((Overlay(box, self._since, "unknown", ""),), True, False)

    def expect(self, kind: Any, box: Any, until_ns: int) -> None:
        pass


@pytest.mark.slow
def test_60_pictures_with_one_pasted_window(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """The recorder's files, `load_pictures`, the real `HudWatch` and the command together."""
    layout = load_layout(DEFAULT_LAYOUT).unwrap()
    monkeypatch.setattr(false_alarms, "make_watch", lambda _: HudWatch(
        None, layout, on_state=lambda _: None, beat=lambda: None, on_error=lambda _: None, windows=ChangedRectangle()))
    monkeypatch.setattr("src.screen.record._free_bytes", lambda _: 2**40)
    game = cv2.imread(str(Path(__file__).parents[1] / "screen/data/wb-00000.png"))
    writer = PictureWriter(tmp_path / "standing/pictures", lambda _: None)
    writer.open().unwrap()
    for i in range(60):
        cut = np.zeros((799, 1366, 3), np.uint8)
        cut[31:] = game
        if 20 <= i < 40:
            cut[231:381, 700:900] = 200
        writer.add(GameCut(cut, T0 + i * S // 5, (0, 0), 31, (12, 64, 202, 184), True))
    writer.close()
    (tmp_path / "set.json").write_text(json.dumps([{"folder": "standing", "form": "recorder", "kind": "idle",
                                                    "class_key": "kanna", "front": True}]), encoding="utf-8")
    assert main(["--set", str(tmp_path / "set.json"), "--class-key", "kanna", "--hours", "0"], tmp_path / "state") == 1
    result = json.loads((tmp_path / "result.json").read_text(encoding="utf-8"))
    assert result["alarms"] == [{"recording": "standing", "second": 5.0, "cause": "unknown_window", "detail":
                                 "Something Helix does not know lay over the game for 1.0 s, 200x150 pixels at (700, 231). "
                                 "It may be the game's bot test."}]
    assert result["hours"] == pytest.approx((11.8 - 3.0) / 3600)
    assert (tmp_path / "keep-standing.json").is_file()
