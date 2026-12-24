"""Tests for src.rune_solver.harness.blind_labels (B5a U7b; DES-B5a 2.8). Run folders and cases are made up under `tmp_path`;
everything goes through `main`, as on the command line."""

import json
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful
from rune_fakes import judged_as

from src.rune_solver.attempt_log import AttemptOutcome
from src.rune_solver.harness.blind_labels import main
from src.rune_solver.rune_params import RuneParams
from src.rune_solver.saved_frames import save_frames, save_outcome_case, save_panel

S = 1_000_000_000
BOX = (100, 100, 300, 140)
KEYS = ("UP", "LEFT", "RIGHT", "DOWN")
OTHER = ("UP", "LEFT", "RIGHT", "UP")
THIRD = ("DOWN", "LEFT", "RIGHT", "UP")


def picture(value: int) -> np.ndarray:
    return np.full((6, 8, 3), value, np.uint8)


def save_case(trips: Path, name: str, read_as: str, t_keys_s: float = 0.0, pressed: tuple[str, ...] = KEYS,
              burst: int = 0) -> Path:
    """A round's folder as a trip saves it: the panel, `burst` pictures of it, and the case with one picture before the look
    and two of the look. Returns the case's folder."""
    folder, t_ns = trips / name, round(t_keys_s * S)
    assert is_successful(save_panel(folder, picture(9), BOX, t_ns, ("SPINNING", *pressed[1:]), pressed))
    if burst:
        assert is_successful(save_frames(folder / "burst", [(picture(100 + k), k) for k in range(burst)], rgb=False))
    judged = judged_as(AttemptOutcome(read_as), "rune still shown", first_clear=1, dots=((9, 4), None),
                       minimaps=tuple((picture(k), t_ns + k) for k in range(3)))
    saved = save_outcome_case(folder / "outcome", (90, 60), BOX, t_ns, None, None, judged, RuneParams())
    return saved.unwrap()


# ---- export and score ----


def test_export_holds_no_answer(tmp_path, capsys):
    """An answer the labelling agent can see makes its label worthless: pictures only, under names that say nothing."""
    trips, out = tmp_path / "trips", tmp_path / "blind"
    names = [f"rune00{n}_trip01_attempt00{n}" for n in (1, 2, 3)]
    for n, name in enumerate(names):
        save_case(trips, name, "failed", burst=2 if n == 0 else 0)
    (trips / names[2] / "panel.png").unlink()  # its save failed
    assert main(["export", "--trips", str(trips), "--out", str(out)]) == 0
    key = json.loads((tmp_path / "blind_key.json").read_text(encoding="utf-8"))
    assert sorted(key["cases"].values()) == [f"{name}/outcome" for name in names]
    of = {case.split("/")[0]: name for name, case in key["cases"].items()}
    plain = {"minimap_before.png", "look_00.png", "look_01.png"}
    want = {names[0]: plain | {"panel.png", "burst_00.png", "burst_01.png"}, names[1]: plain | {"panel.png"}, names[2]: plain}
    assert {name: {p.name for p in (out / of[name]).iterdir()} for name in names} == want
    exported = [path for path in out.rglob("*") if path.is_file()]
    assert len(exported) == sum(map(len, want.values()))  # so nothing lies beside the cases' folders
    for path in exported:
        data = path.read_bytes()
        assert data[:8] == b"\x89PNG\r\n\x1a\n"
        assert not any(word in data for word in (b"tEXt", b"read_as", b"rune00", b"failed", b"SPINNING", b"LEFT", b"RIGHT"))
    assert all(name[0] == "c" and len(name) == 5 and name[1:].isdigit() for name in of.values())
    assert f"no panel.png for {names[2]}/outcome" in capsys.readouterr().out
    assert main(["export", "--trips", str(trips), "--out", str(out)]) == 2  # a second key would orphan the labels


# what the solver judged and pressed; the first label, the second (None: not asked): arrows and solved; what the case gets
# in expected.txt and arrows.txt (None: no file); whether score still waits for a second label
@pytest.mark.parametrize("read_as, first, second, expected, arrows, waits", [
    ("solved", (KEYS, True), None, "solved", KEYS, False),
    ("failed", (OTHER, True), None, None, None, True),
    ("failed", (KEYS, True), None, None, None, True),
    ("failed", (OTHER, True), (OTHER, False), "failed", OTHER, False),
    ("solved", (OTHER, False), (KEYS, False), "failed", KEYS, False),
    ("solved", (OTHER, False), (THIRD, None), None, None, False),
    ("solved", (None, None), (None, True), "solved", None, False),
    ("unknown", (KEYS, True), None, None, KEYS, False),
    ("stopped", (KEYS, False), None, None, KEYS, False),
], ids=["agree", "differ", "differ_in_one", "solver_wins_solved", "label_wins_solved", "all_three_differ", "not_to_be_seen",
        "no_judgement", "stopped"])
def test_score_writes_expected_and_lists_differences(tmp_path, capsys, read_as, first, second, expected, arrows, waits):
    case = save_case(tmp_path / "trips", "rune001_trip01_attempt001", read_as)
    assert main(["export", "--trips", str(tmp_path / "trips"), "--out", str(tmp_path / "blind")]) == 0
    key = tmp_path / "blind_key.json"
    [name] = json.loads(key.read_text(encoding="utf-8"))["cases"]
    command = ["score", "--key", str(key)]
    for option, label in (("--labels", first), ("--second", second)):
        if label is not None:
            path = tmp_path / f"{option[2:]}.json"
            path.write_text(json.dumps({name: {"arrows": label[0], "solved": label[1], "note": ""}}), encoding="utf-8")
            command += [option, str(path)]
    capsys.readouterr()
    assert main(command) == (1 if waits else 0)
    files = {path.name: path.read_text(encoding="utf-8") for path in case.glob("*.txt")}
    assert files == ({} if expected is None else {"expected.txt": f"{expected}\n"}) | (
        {} if arrows is None else {"arrows.txt": " ".join(arrows) + "\n"})
    assert (f"a second agent has to label: {name}" in capsys.readouterr().out) is waits


def test_differing_case_without_a_second_label_is_open(tmp_path, capsys):
    """Two cases, one of them open: nothing is written, or a sign-off run too early would pass on the one that agrees."""
    trips = tmp_path / "trips"
    cases = [save_case(trips, f"rune00{n}_trip01_attempt001", "solved") for n in (1, 2)]
    assert main(["export", "--trips", str(trips), "--out", str(tmp_path / "blind")]) == 0
    of = {case: name for name, case in json.loads((tmp_path / "blind_key.json").read_text(encoding="utf-8"))["cases"].items()}
    good, bad = of["rune001_trip01_attempt001/outcome"], of["rune002_trip01_attempt001/outcome"]
    labels, second = tmp_path / "labels.json", tmp_path / "second.json"
    command = ["score", "--labels", str(labels), "--key", str(tmp_path / "blind_key.json")]
    entries = {good: {"arrows": KEYS, "solved": True, "note": ""}, bad: {"arrows": OTHER, "solved": True, "note": "blur"}}
    labels.write_text(json.dumps(entries), encoding="utf-8")
    capsys.readouterr()
    assert main(command) == 1
    out = capsys.readouterr().out
    assert (f"{bad} (rune002_trip01_attempt001/outcome), arrows: the label says UP LEFT RIGHT UP, the solver UP LEFT RIGHT "
            "DOWN; a second label is needed") in out
    assert "arrows: 4 of 4 read right; solves: 2 of 2 judged right; 2 cases" in out
    assert [sorted(p.name for p in case.glob("*.txt")) for case in cases] == [[], []]
    second.write_text(json.dumps({bad: entries[bad]}), encoding="utf-8")
    assert main([*command, "--second", str(second)]) == 0
    assert [sorted(p.name for p in case.glob("*.txt")) for case in cases] == [["arrows.txt", "expected.txt"]] * 2
    assert "arrows: 7 of 8 read right" in capsys.readouterr().out


@pytest.mark.parametrize("spoil, says", [
    (lambda entries, name, case: entries.pop(name), "no label for c"),
    (lambda entries, name, case: entries.update(c99999=entries[name]), "no case of the key has this name"),
    (lambda entries, name, case: entries[name].update(arrows=["UP", "LEFT", "RIGHT"]), "arrows must be null or four of"),
    (lambda entries, name, case: entries[name].update(solved="yes"), "'solved' is missing or holds a wrong value"),
    (lambda entries, name, case: (case / "expected.txt").write_text("failed\n"), "nothing was written"),
], ids=["case_left_out", "unknown_case", "three_arrows", "solved_in_words", "another_label_there"])
def test_score_refuses_labels_it_cannot_use(tmp_path, capsys, spoil, says):
    case = save_case(tmp_path / "trips", "rune001_trip01_attempt001", "solved")
    assert main(["export", "--trips", str(tmp_path / "trips"), "--out", str(tmp_path / "blind")]) == 0
    [name] = json.loads((tmp_path / "blind_key.json").read_text(encoding="utf-8"))["cases"]
    entries = {name: {"arrows": list(KEYS), "solved": True, "note": ""}}
    spoil(entries, name, case)
    (tmp_path / "labels.json").write_text(json.dumps(entries), encoding="utf-8")
    assert main(["score", "--labels", str(tmp_path / "labels.json"), "--key", str(tmp_path / "blind_key.json")]) == 2
    assert says in capsys.readouterr().err
    assert not (case / "arrows.txt").exists()


# ---- signoff ----


class Play:
    """A run on paper, in seconds. Rune k (from 1) comes at 1200 k, each at its own place, is first seen a second later and
    last at + 50, and is solved by its one round, + 30 to + 60. Only the first rune's case is labelled, and rightly."""

    def __init__(self, runes: int = 10) -> None:
        self.sights: list[dict] = [
            {"rune": k, "pos": [10 * k, 60], "first": 1200 * k + 1, "prev": 1200 * k, "last": 1200 * k + 50}
            for k in range(1, runes + 1)]
        self.rounds: list[dict] = [{"rune": k, "start": 1200 * k + 30, "end": 1200 * k + 60, "outcome": "solved",
                                    "case": f"rune{k:03d}_trip01_attempt001"} for k in range(1, runes + 1)]
        self.labels: dict[str, str] = {"rune001_trip01_attempt001": "solved"}
        self.trigger: float | None = None
        self.run_end: float | None = 1200 * (runes + 1)
        self.ruled_out: list[dict] | None = None

    def at(self, k: int) -> dict:
        """Rune k's round."""
        return self.rounds[k - 1]

    def write(self, folder: Path) -> Path:
        folder.mkdir()
        trips = folder / "trips"

        def ns(t):
            return None if t is None else round(t * S)

        (folder / "session.json").write_text(json.dumps({"trips_dir": str(trips)}))
        (folder / "stop.json").write_text(json.dumps({
            "trigger_ns": ns(self.trigger), "run_end_ns": ns(self.run_end),
            "rune_sightings": [{"rune": s["rune"], "pos": s["pos"], "first_seen_ns": ns(s["first"]), "prev_look_ns": ns(s["prev"]),
                                "last_seen_ns": ns(s["last"])} for s in self.sights]}))
        lines = []
        for r in self.rounds:
            tried = r["outcome"] in ("solved", "failed", "unknown")
            lines.append(json.dumps({"rune": r["rune"], "start_ns": ns(r["start"]), "end_ns": ns(r["end"]),
                                     "outcome": r["outcome"], "pressed": KEYS if tried else None}))
            if r.get("case") and tried:
                case = save_case(trips, r["case"], r["outcome"], r["end"] - 5)
                if r["case"] in self.labels:
                    (case / "expected.txt").write_text(self.labels[r["case"]])
        (folder / "rune_attempts.jsonl").write_text("".join(line + "\n" for line in lines))
        if self.ruled_out is not None:
            (folder / "ruled_out.json").write_text(json.dumps(self.ruled_out))
        return folder


def signoff(*folders: Path) -> int:
    return main(["signoff", "--runs", *map(str, folders)])


def _late(play):
    play.at(4)["end"] = 1200 * 4 + 121


def _just_in_time(play):
    play.at(4)["end"] = 1200 * 4 + 120


def _at_start(play):
    play.sights[0]["prev"] = None


def _at_start_unsolved(play):
    _at_start(play)
    play.at(1)["outcome"] = "failed"
    play.labels = {"rune002_trip01_attempt001": "solved"}


def _last_unsolved(play):
    play.at(11)["outcome"] = "no_panel"


def _last_119_s_trigger(play):
    _last_unsolved(play)
    play.trigger = play.sights[-1]["first"] + 119


def _last_119_s_run_end(play):
    _last_unsolved(play)
    play.run_end = play.sights[-1]["first"] + 119


def _last_120_s(play):
    _last_unsolved(play)
    play.run_end = play.sights[-1]["first"] + 120


def _ruled_out(play):
    _last_unsolved(play)
    play.ruled_out = [{"rune": 11, "words": "the map was full of people, leave it out"}]


def _ruled_out_no_words(play):
    _ruled_out(play)
    play.ruled_out[0]["words"] = " "


def _ruled_out_other_rune(play):
    _ruled_out(play)
    play.ruled_out[0]["rune"] = 12


def _no_label(play):
    play.labels = {}


def _label_says_solved(play):
    """The round before the solve failed for the solver; the label says that it had solved the rune."""
    play.rounds.insert(0, {"rune": 1, "start": 1210, "end": 1220, "outcome": "failed", "case": "rune001_trip01_attempt009"})
    play.labels = {"rune001_trip01_attempt009": "solved"}


def _label_on_unknown(play):
    """UNKNOWN is no judgement: a label neither agrees nor disagrees with it, so it is not the one label that is needed."""
    play.rounds.insert(0, {"rune": 1, "start": 1210, "end": 1220, "outcome": "unknown", "case": "rune001_trip01_attempt009"})
    play.labels = {"rune001_trip01_attempt009": "failed"}


def _wrong_solve(play):
    play.labels["rune002_trip01_attempt001"] = "failed"


def _comes_back(play):
    """A new number at the same place after the solve, never tried again."""
    play.sights.insert(1, {"rune": 21, "pos": [13, 57], "first": 1260 + 500, "prev": 1260 + 499, "last": 1260 + 500})


def _case_not_saved(play):
    del play.at(2)["case"]


def _another_round(play):
    play.rounds.insert(1, {"rune": 1, "start": 1262, "end": 1270, "outcome": "no_panel"})


def _gone_round(play):
    play.rounds.insert(1, {"rune": 1, "start": 1262, "end": 1270, "outcome": "rune_gone"})


def _still_seen(play):
    play.sights[2]["last"] = play.at(3)["end"] + 1


def _two_numbers(play, second_solved_s: float):
    """Rune 1 was hidden for a while and came back as number 21, 4 px off, whose round solved it."""
    play.sights.insert(1, {"rune": 21, "pos": [14, 64], "first": 1290, "prev": 1289, "last": 1300})
    play.at(1).update(rune=21, start=1301, end=1200 + second_solved_s, case="rune021_trip01_attempt001")
    play.labels = {"rune021_trip01_attempt001": "solved"}


def _two_numbers_in_time(play):
    _two_numbers(play, 119)


def _two_numbers_late(play):
    _two_numbers(play, 130)  # 41 s after number 21 came, 130 s after the rune did


def _second_visit(play):
    """Two visits, both with an attempt 1: the case of the second says that its solve was wrong."""
    play.rounds.insert(0, {"rune": 1, "start": 1210, "end": 1220, "outcome": "failed", "case": "rune001_trip01_attempt001"})
    play.rounds[1]["case"] = "rune001_trip02_attempt001"
    play.labels = {"rune001_trip02_attempt001": "failed"}


def _side_numbers(play):
    play.rounds[:0] = [{"rune": 1, "start": 1202 + k, "end": 1203 + k, "outcome": outcome}
                       for k, outcome in enumerate(["failed"] * 6 + ["arrow_input_ignored"] * 2)]


@pytest.mark.parametrize("runes, change, code, says", [
    (10, None, 0, "p rune 4 at (40, 60): timed; solved after 60.0 s; 1 try\n"),
    (9, None, 1, "against it: 9 timed runes, 10 are needed"),
    (10, _just_in_time, 0, "solved after 120.0 s; 1 try"),
    (10, _late, 1, "against it: p rune 4: solved after 121.0 s, more than 120 s"),
    (11, _at_start, 0, "rune 1 at (10, 60): there at the start; solved; 1 try\n"),
    (10, _at_start, 1, "against it: 9 timed runes"),
    (11, _at_start_unsolved, 1, "against it: p rune 1: not solved"),
    (11, _last_unsolved, 1, "against it: p rune 11: not solved"),
    (11, _last_119_s_trigger, 0, "rune 11 at (110, 60): not counted: first seen 119 s before the end; not solved"),
    (11, _last_119_s_run_end, 0, "rune 11 at (110, 60): not counted"),
    (11, _last_120_s, 1, "rune 11 at (110, 60): timed"),
    (11, _ruled_out, 0, "rune 11 at (110, 60): ruled out by Hong; not solved"),
    (11, _ruled_out_no_words, 2, "rune 11 is ruled out without Hong's words"),
    (11, _ruled_out_other_rune, 2, "the run saw no rune 12"),
    (10, _no_label, 1, "against it: no labelled case in any of the runs"),
    (10, _label_says_solved, 1, "rune001_trip01_attempt009/outcome: the label says solved, the solver failed"),
    (10, _label_on_unknown, 1, "against it: no labelled case in any of the runs"),
    (10, None, 0, "no label: p rune002_trip01_attempt001/outcome (the solver: solved)\n"),
    (10, _case_not_saved, 0, "no label: p rune 2, a round whose pictures were not saved (the solver: solved)\n"),
    (11, _wrong_solve, 1, "against it: p rune 2: not solved"),
    (11, _comes_back, 1, "against it: p rune 1 = 21: not solved"),
    (11, _another_round, 1, "against it: p rune 1: not solved"),
    (10, _gone_round, 0, "rune 1 at (10, 60): timed; solved"),
    (11, _still_seen, 1, "against it: p rune 3: not solved"),
    (10, _two_numbers_in_time, 0, "rune 1 = 21 at (10, 60): timed; solved after 119.0 s"),
    (10, _two_numbers_late, 1, "rune 1 = 21: solved after 130.0 s, more than 120 s"),
    (11, _second_visit, 1, "against it: p rune 1: not solved"),
    (10, _side_numbers, 0, "tries per rune: median 1, most 7 (H126 allows 4); arrows refused by the board: 2;"),
], ids=lambda value: getattr(value, "__name__", None))
def test_the_verdict(tmp_path, capsys, runes, change, code, says):
    play = Play(runes)
    if change is not None:
        change(play)
    assert signoff(play.write(tmp_path / "p")) == code
    done = capsys.readouterr()
    assert says in done.out + done.err
    assert done.out.endswith({0: "\nPASSED\n", 1: "\nNOT PASSED\n", 2: ""}[code])


def test_an_unlabelled_run_is_left_out_of_the_label_check_only(tmp_path, capsys):
    labelled, plain, unsolved = Play(5), Play(5), Play(5)
    plain.labels = unsolved.labels = {}
    unsolved.at(2)["outcome"] = "failed"
    a, b, c = (play.write(tmp_path / name) for play, name in ((labelled, "a"), (plain, "b"), (unsolved, "c")))
    assert signoff(a, b) == 0
    assert signoff(a, b, c) == 1
    assert "against it: c rune 2: not solved" in capsys.readouterr().out
    assert signoff(a, a) == 2  # five runes are not ten


@pytest.mark.parametrize("name", ["stop.json", "rune_attempts.jsonl", "session.json", "trips"])
def test_a_missing_file_is_no_verdict(tmp_path, capsys, name):
    folder = Play().write(tmp_path / "p")
    (folder / name).rename(tmp_path / "away")
    assert signoff(folder) == 2
    done = capsys.readouterr()
    assert name in done.err and "PASSED" not in done.out


def test_a_run_whose_rune_watch_stopped_working_cannot_be_judged(tmp_path: Path, capsys):
    """Nobody would have seen a wrongly solved rune come back, so its ten solves prove nothing."""
    folder = Play().write(tmp_path / "run")
    stop = json.loads((folder / "stop.json").read_text())
    (folder / "stop.json").write_text(json.dumps({**stop, "rune_watch_fault": "its thread has ended"}))
    assert signoff(folder) == 2
    assert "the rune watch stopped working (its thread has ended)" in capsys.readouterr().err
