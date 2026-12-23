"""tools/map_setup.py (DES-B8 §2.5, §2.6 A). The wild_boar_land fixtures are the map's present draft and what `build`
makes of it; `drafts/two_gaps` and `drafts/weak` are test data: a draft with surfaces that have no node, and the first
draft, which hangs on single pixels."""
import json
import re
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import cv2
import numpy as np
import pytest

from src.screen.types import ScreenFrame
from tools import map_setup as m

REPO = Path(__file__).resolve().parents[2]
FIXTURES = REPO / "tests" / "fixtures"
CLASS = ["--class", "kanna"]
Change = Callable[[dict[str, Any]], None] | None   # what a test alters in a draft fixture


def draft_in(folder: Path, name: str = "wild_boar_land.draft.json", change: Change = None) -> Path:
    data = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    if change is not None:
        change(data)
    path = folder / "draft.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def surface(data: dict[str, Any], name: str) -> dict[str, Any]:
    return next(entry for entry in data["surfaces"] if entry["name"] == name)


def walks_pass(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every simulator run finishes: for the tests of what is done with a proof, not of the walks."""
    monkeypatch.setattr(m, "_walks", lambda walks, jobs: [m.Walked(walk.laps, 0, 0, ()) for walk in walks])


def built(folder: Path, name: str = "wild_boar_land.draft.json", change: Change = None) -> tuple[m.MapDraft, m.Walk]:
    """The draft built in `folder`, and the simulator run its proof starts from."""
    path = draft_in(folder, name, change)
    assert m.build(path, "kanna", None) == 0
    draft = m.load_draft(path).unwrap()
    ground = folder / f"{draft.stem}.ground.json"
    return draft, m.Walk(folder / f"{draft.stem}.csv", ground, "kanna", None, 125, 0)


def test_build_gives_the_csv_of_the_fixture(tmp_path: Path) -> None:
    built(tmp_path)
    for name in ("wild_boar_land.csv", "wild_boar_land.ropes.json", "wild_boar_land.ground.json"):
        assert (tmp_path / name).read_text().splitlines() == (FIXTURES / name).read_text().splitlines(), name
    farm = json.loads((tmp_path / "wild_boar_land.kanna.farm.json").read_text())
    kept = json.loads((FIXTURES / "wild_boar_land.kanna.farm.json").read_text())
    assert [stop["spawn_points"] for stop in farm["stops"]] == [stop["spawn_points"] for stop in kept["stops"]]


def test_install_takes_only_the_bytes_that_passed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    maps = tmp_path / "maps"
    monkeypatch.setattr(m, "MAPS_DIR", maps)
    walks_pass(monkeypatch)
    folder = str(tmp_path)
    draft_in(tmp_path)
    # build proves at once, here with the skills of a level, and finds nothing wrong with the map or the farm file
    assert m.main(["build", folder, *CLASS, "--level", "200"]) == 0
    assert m.main(["prove", folder, "--seeds", "2", "--jobs", "1"]) == 0
    assert m.main(["install", folder]) == 1 and not maps.exists()   # too small a proof to count

    assert m.main(["prove", folder, "--jobs", "1"]) == 0
    assert m.main(["install", folder]) == 0
    assert sorted(path.name for path in maps.iterdir()) == [
        "wild_boar_land.csv", "wild_boar_land.kanna.farm.json", "wild_boar_land.ropes.json"]

    farm = tmp_path / "wild_boar_land.kanna.farm.json"
    installed = (maps / farm.name).read_bytes()
    farm.write_text(farm.read_text().replace('"attacks": 2', '"attacks": 3'))
    assert m.main(["install", folder, "--replace"]) == 1   # changed since the proof
    assert m.main(["prove", folder, "--jobs", "1"]) == 0
    assert m.main(["install", folder]) == 1 and (maps / farm.name).read_bytes() == installed   # not overwritten
    assert m.main(["install", folder, "--replace"]) == 0 and (maps / farm.name).read_bytes() == farm.read_bytes()
    assert (maps / f"{farm.name}.old1").read_bytes() == installed
    draft_in(tmp_path, change=lambda data: data["portals"].append([116, 50]))
    assert m.main(["install", folder]) == 1   # the draft changed since the proof, the files did not

    # a draft that lies among the maps would be built over them
    before = {path.name: path.read_bytes() for path in maps.iterdir()}
    draft_in(maps, change=lambda data: data["stops"].reverse())
    assert m.main(["build", str(maps), *CLASS]) == 1
    assert {path.name: path.read_bytes() for path in maps.iterdir() if path.name != "draft.json"} == before


def test_what_was_written_into_the_farm_file_by_hand_is_not_lost(tmp_path: Path) -> None:
    draft, run = built(tmp_path)
    farm = tmp_path / "wild_boar_land.kanna.farm.json"
    farm.write_text(farm.read_text().replace('"face": null', '"face": "left"', 1))
    assert m.build(tmp_path / "draft.json", "kanna", None) == 0   # the same stops: it stays
    assert json.loads(farm.read_text())["stops"][0]["face"] == "left"
    by_hand = farm.read_bytes()
    assert m.main(["farm", "--map", str(run.csv), *CLASS]) == 0   # a new default file, the old one beside it
    assert json.loads(farm.read_text())["stops"][0]["face"] is None
    assert (tmp_path / f"{farm.name}.old1").read_bytes() == by_hand


def test_restamp_refuses_a_changed_minimap_size(tmp_path: Path) -> None:
    _, run = built(tmp_path)
    farm = tmp_path / "wild_boar_land.kanna.farm.json"
    before = farm.read_bytes()
    run.csv.write_text(run.csv.read_text().replace("minimap_size=162,61", "minimap_size=162,62"))
    assert m.main(["restamp", "--map", str(run.csv), *CLASS]) == 1
    assert farm.read_bytes() == before


def test_prove_refuses_files_that_are_not_the_drafts(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    walks_pass(monkeypatch)
    built(tmp_path)
    ropes = tmp_path / "wild_boar_land.ropes.json"
    ropes.rename(tmp_path / "aside")   # the simulator would walk without ropes and say nothing
    assert m.main(["prove", str(tmp_path)]) == 1
    assert "wild_boar_land.ropes.json is missing" in capsys.readouterr().out
    (tmp_path / "aside").rename(ropes)
    changes: list[Change] = [   # the draft changed, `build` was not run again
        lambda data: surface(data, "right floor").update(node_xs=[]),
        lambda data: data["stops"].reverse(), lambda data: data.update(minimap_size=[170, 82]),
        lambda data: data["portals"].append([116, 50]),   # she would press Up right beside it
        lambda data: surface(data, "floor").update(spawns=1)]   # the score would rank plans by the old count
    for change in changes:
        draft_in(tmp_path, change=change)
        assert m.main(["prove", str(tmp_path)]) == 1
        assert "run `build` again" in capsys.readouterr().out


def test_prove_names_surfaces_without_a_node_and_still_walks(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(m, "surface_runs", lambda *args: [])
    monkeypatch.setattr(m, "node_runs", lambda *args: [])
    built(tmp_path, "drafts/two_gaps.draft.json")
    assert m.main(["prove", str(tmp_path), "--seeds", "1", "--laps", "5", "--jobs", "1"]) == 1
    out = capsys.readouterr().out
    assert 'surface "right floor" has no node: she is off the map' in out and 'surface "ledge" has no node' in out
    assert 'surface "step y20" has no node: all of it is in a rope\'s keep-out' in out
    assert "long run, 1 seeds of 5 laps: PASS" in out

    built(tmp_path, "drafts/two_gaps.draft.json", lambda data: surface(data, "rock").update(node_xs=[]))
    assert m.main(["prove", str(tmp_path), "--seeds", "4", "--laps", "5", "--jobs", "1"]) == 1
    out = capsys.readouterr().out
    assert 'surface "rock" has no node' in out and "seed 3: the run ended after 1 of 5 laps" in out


def test_a_place_that_must_be_exact_to_1_px_is_found(tmp_path: Path) -> None:
    draft, run = built(tmp_path, "drafts/weak.draft.json")

    def higher(of: m.MapDraft) -> list[tuple[bool, str]]:
        return m.surface_runs(of, run, tmp_path, 1, names=["middle left"], shifts=[-1], seeds=[0])

    [(fails, line)] = higher(draft)
    assert not fails and "from stop 6 to stop 7" in line and "middle left is exactly at y 31" in line
    from_a_picture = tuple(replace(s, seen="picture") if s.name == "middle left" else s for s in draft.surfaces)
    assert higher(replace(draft, surfaces=from_a_picture))[0][0]   # nothing else says that the row is right
    assert m.node_runs(draft, run, tmp_path, 1, at=[(88, 24)], shifts=[(0, -1)], seeds=[0]) == [
        "With the node (88, 24) moved 1 px up the run ends on the leg to stop 7."]


def test_a_long_run_takes_one_timed_out_leg_and_not_two() -> None:
    draft = m.load_draft(FIXTURES / "wild_boar_land.draft.json").unwrap()
    walk = m.Walk(Path("map.csv"), Path("ground.json"), "kanna", None, 125, 0)
    assert m.long_run_problems(draft, [walk], [m.Walked(125, 0, 1, ())]) == []
    for walked in (m.Walked(125, 0, 2, ()), m.Walked(124, 0, 0, ()), m.Walked(125, 1, 0, ())):
        assert len(m.long_run_problems(draft, [walk], [walked])) == 1, walked


@pytest.mark.slow
def test_wild_boar_land_walks_125_laps(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setattr(m, "surface_runs", lambda *args: [])
    monkeypatch.setattr(m, "node_runs", lambda *args: [])
    built(tmp_path)
    m.main(["prove", str(tmp_path), "--seeds", "1", "--jobs", "1"])
    assert "long run, 1 seeds of 125 laps: PASS" in capsys.readouterr().out


# --- the draft against a recording and the picture -------------------------------------------------------------------

def one_floor(tmp_path: Path) -> m.MapDraft:
    """One surface at y 30 with a step down to y 31 at x 41, and a rope drawn at x 50."""
    path = tmp_path / "floor.json"
    path.write_text(json.dumps({
        "stem": "floor", "minimap_size": [100, 60], "ropes": [[50, 10, 50]], "portals": [], "stops": [[20, 30]],
        "surfaces": [{"name": "floor", "points": [[10, 30], [40, 30], [41, 31], [60, 31]], "droppable": False,
                      "spawns": None, "seen": "both"}]}))
    return m.load_draft(path).unwrap()


def test_the_trace_contradicts_a_row_with_two_stays_1_px_off(tmp_path: Path) -> None:
    wrong, once = m.trace_rows(one_floor(tmp_path), [[29, 15, 18, 7], [29, 20, 22, 9]])
    assert len(wrong) == 1 and 'surface "floor" at y 30: she stood on y 29' in wrong[0] and not once


def test_rope_reads_single_stays_and_a_step_contradict_nothing(tmp_path: Path) -> None:
    stays = [[31, 40, 40, 8], [31, 40, 40, 8],          # the step: the surface has y 31 one px to the right
             [28, 49, 49, 30], [28, 50, 50, 30],        # on the rope, which reads 1 px left of its column
             [29, 20, 22, 9], [29, 55, 57, 9]]          # two places far apart, once each
    wrong, once = m.trace_rows(one_floor(tmp_path), stays)
    assert wrong == [] and len(once) == 2
    assert m.lost_stays(one_floor(tmp_path), [*stays, [20, 70, 72, 9]]) == [
        "she stood on y 20 at x 70 to 72, where the draft has no surface"]


def test_the_picture_contradicts_a_row_only_when_it_is_more_than_1_px_off(tmp_path: Path) -> None:
    draft = one_floor(tmp_path)
    for down, listed in ((0, (0, 0)), (1, (0, 0)), (2, (1, 0)), (6, (0, 1))):   # 6: too far off to say where it is
        picture = np.full((60, 100, 3), 85, np.uint8)
        picture[33 + down:37 + down, 10:41] = picture[34 + down:38 + down, 41:61] = 160   # ground = node row + 3
        wrong, unseen = m.picture_rows(draft, picture)
        assert (len(wrong), len(unseen)) == listed, down


def test_look_gives_the_median_and_the_rows_stood_on(tmp_path: Path) -> None:
    icon = cv2.imread(str(REPO / "assets" / "chr" / "chr.png"), cv2.IMREAD_COLOR)
    mask = cv2.imread(str(REPO / "assets" / "chr" / "chr_mask.png"), cv2.IMREAD_GRAYSCALE)
    assert icon is not None and mask is not None
    background = np.full((60, 100, 3), 85, np.uint8)
    pictures = tmp_path / "pictures"
    pictures.mkdir()
    height, width = mask.shape
    # 6 pictures walking to the right, then she is gone, then 5 standing: the last are too few for a stay
    for number, x in enumerate([20, 22, 24, 26, 28, 30, None, 60, 60, 60, 60, 60]):
        picture = background.copy()
        if x is not None:
            top, left = 20 - height // 2, x - width // 2
            picture[top:top + height, left:left + width][mask > 0] = icon[mask > 0]
        cv2.imwrite(str(pictures / f"{number:03}.png"), picture)
    out = tmp_path / "out"
    assert m.main(["look", "--pictures", str(pictures), "--trace", str(pictures), "--out", str(out)]) == 0
    assert json.loads((out / "trace.json").read_text())["stays"] == [[23, 20, 30, 6]]   # the dot's centre + 3
    median = cv2.imread(str(out / "minimap.png"))
    assert median is not None and (median[2, 2] == 85).all() and median.shape == (60, 100, 3)


def test_look_reads_the_recording_of_a_run_folder_and_not_its_one_picture(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    run = tmp_path / "run"
    (run / "pictures").mkdir(parents=True)
    cv2.imwrite(str(run / "minimap.png"), np.zeros((60, 100, 3), np.uint8))   # the walk writes one into every run
    game = np.full((200, 300, 3), 85, np.uint8)
    boxes = [(10, 20, 110, 80), None, (10, 20, 110, 80), (10, 20, 60, 70)]
    monkeypatch.setattr(m, "load_pictures", lambda folder: [ScreenFrame(game, n, box) for n, box in enumerate(boxes)])
    assert m.main(["look", "--pictures", str(run), "--out", str(tmp_path / "out")]) == 0
    assert "made from 2 pictures; 1 of another size left out" in capsys.readouterr().out


def test_the_tool_names_no_class_and_no_move() -> None:
    assert not re.search("kanna|teleport", (REPO / "tools" / "map_setup.py").read_text(encoding="utf-8"), re.IGNORECASE)


@pytest.mark.parametrize("floor, by, safe, said", [
    (50, 3, [93, 50], ["stop 4 moved from (114, 50) to (114, 53) with the floor",
                       "stop 5 moved from (64, 50) to (64, 53) with the floor",
                       "the safe spot moved from (93, 50) to (93, 53) with the floor"]),
    (13, -7, [82, 13], ["the safe spot (82, 13) is no node of the map any more: no run starts until it is set anew"]),
])
def test_restamp_says_what_moved_and_what_it_cannot_follow(tmp_path, capsys, floor, by, safe, said):
    fixtures = Path(__file__).parents[1] / "fixtures"
    csv = tmp_path / "wild_boar_land.csv"
    csv.write_text((fixtures / csv.name).read_text(encoding="utf-8").replace(f", {floor})", f", {floor + by})"), encoding="utf-8")
    farm = tmp_path / "wild_boar_land.kanna.farm.json"
    farm.write_text(json.dumps({**json.loads((fixtures / farm.name).read_text(encoding="utf-8")), "safe_spot": safe}),
                    encoding="utf-8")

    assert m.restamp_file(csv, "kanna") == 0

    assert capsys.readouterr().out.splitlines()[1:] == [*said, (
        "the portals stay at (5, 19), (157, 46): check that each lies on the row of its floor (about 4 px below the "
        "middle of its green rings), else Helix may press Up next to it")]
