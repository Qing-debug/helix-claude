"""`outline_notes`: the outline is filled with the run's own reach and level rule, and what a run says about the filled
map (OUTLINE spec 2 F5 and 5; the T numbers are the rows of its test table)."""
from pathlib import Path

import pytest

from src.classes.classes import Kanna
from src.controller.map_format import HEADER
from src.controller.outline import Reach, RowRule
from src.controller.rope_file import rope_file_for
from src.route.leg_check import check_legs
from src.route.outline_notes import fill_numbers, leg_notes, open_line, platform_notes
from src.route.params import MovementParams
from src.route.session import _load_route


@pytest.mark.parametrize("numbers,reach,rule", [
    ({}, Reach(23, 23), RowRule()),  # None: the class's vertical number both ways
    ({"up_reach_px": 30, "down_teleport_px": 12}, Reach(30, 12), RowRule()),
    ({"up_reach_px": 0, "down_teleport_px": 0}, Reach(0, 0), RowRule()),  # 0 is a number, not "the class's"
    ({"slope_max_dy_px": 4, "slope_max_grade": 0.25}, Reach(23, 23), RowRule(slope_px=4, slope_grade=0.25)),
])
def test_the_fill_gets_the_runs_numbers(numbers, reach, rule):
    assert fill_numbers(MovementParams(**numbers), Kanna()) == (reach, rule)


# --- F5: what the class can't reach ----------------------------------------------------------------------------------

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
LEDGE = ('orange_node,"(140, 30)",FALSE,FALSE,FALSE,FALSE', 'orange_node,"(155, 30)",FALSE,FALSE,FALSE,FALSE')


def notes_of(tmp_path, lines, ropes=None):
    """(the leg notes, the platform notes) of a run's route on a map with these rows."""
    path = tmp_path / "map.csv"
    path.write_text("\n".join(lines) + "\n")
    if ropes is not None:
        rope_file_for(path).write_bytes(ropes.read_bytes())
    route = _load_route(path, Kanna()).unwrap()
    rg, stops, _ropes = route
    legs = [(leg.from_stop, leg.to_stop) for leg in check_legs(rg, stops, "Kanna")]
    return (leg_notes(rg, stops, legs, route.platforms, "Kanna"), platform_notes(rg, stops, route.platforms, "Kanna"))


@pytest.mark.parametrize("extra,named", [
    ((), []),  # T1: FF2 as marked needs nothing
    (('orange_node,"(59, 46)",FALSE,FALSE,TRUE,FALSE',), []),  # T1: a doubled row is no platform of its own
    (LEDGE, [("no_way_on", ((129, 43), (140, 30)))]),  # T1: a ledge nothing reaches, one note
])
def test_t1_ff2_names_only_the_platform_nothing_reaches(tmp_path, extra, named):
    lines = (FIXTURES / "ff2_marked.csv").read_text().splitlines()
    legs, platforms = notes_of(tmp_path, [*lines, *extra], FIXTURES / "ff2_marked.ropes.json")
    assert (legs, [(note.kind, note.places) for note in platforms]) == ([], named)


def test_t5_a_leg_without_a_way_names_the_places_nearest_to_the_next_stop(tmp_path):
    """Wild Pig Land with its heights put right (T4): stop 3's floor is one step below stop 2's, not outlined. Two places
    of the upper floors are nearer to each other, but they are no way to stop 3."""
    lines = (FIXTURES / "wild_pig_land_outline.csv").read_text()
    for x, y, line_y in ((61, 46, 49), (67, 45, 49), (43, 46, 49), (34, 46, 49), (18, 46, 49), (13, 2, 4), (46, 3, 4)):
        lines = lines.replace(f"({x}, {y})", f"({x}, {line_y})")
    legs, _ = notes_of(tmp_path, lines.splitlines(), FIXTURES / "wild_pig_land_outline.ropes.json")
    assert legs[0].text == ("No way from stop 2 to stop 3 for Kanna. The nearest places are (67, 49) and (82, 41): "
                            "15 px apart, 8 px different in height. If there is a step or a ledge between them, "
                            "outline it.")


@pytest.mark.parametrize("height,text", [
    (30, "Kanna can't get onto this platform: it is 30 px above the nearest floor she can reach, and she teleports 23 px "
         "up."),
    (90, "Kanna can't get from this platform back to a stop. The nearest places are (10, 60) and (10, 90): 0 px "
         "apart, 30 px different in height. If there is a step or a ledge between them, outline it."),
])
def test_a_platform_out_of_reach_is_named_by_what_she_cannot_do(tmp_path, height, text):
    """A floor with two stops, and a ledge 30 px above it, or a floor 30 px below that she can only drop to."""
    y = 60 - height if height == 30 else height
    lines = [",".join(HEADER),
             'blue_node,"(10, 60)",TRUE,FALSE,TRUE,FALSE', 'blue_node,"(100, 60)",TRUE,FALSE,FALSE,TRUE',
             f'orange_node,"(10, {y})",FALSE,FALSE,TRUE,FALSE', f'orange_node,"(28, {y})",FALSE,FALSE,FALSE,TRUE']
    _, platforms = notes_of(tmp_path, lines)
    assert [note.text for note in platforms] == [text]


A, B, C, D = (10, 40), (40, 40), (70, 40), (100, 40)


@pytest.mark.parametrize("pairs,read,line", [
    ((), True, None),
    ((), False, None),  # nothing is open, so the unreadable line changes nothing
    (((A, B), (C, D)), True,
     "Helix does not know whether there is floor at 2 places: (10, 40) to (40, 40), (70, 40) to (100, 40), so this run "
     "takes them as gaps. Open the map in the map editor to answer."),
    (((A, B),), False,
     'Helix can\'t read the "# outline_gaps=" line of this map, so this run takes every stretch without points as a '
     "gap. Open the map in the map editor: it says what is wrong with the line."),
])
def test_the_line_about_the_places_without_an_answer(pairs, read, line):
    assert open_line(pairs, read) == line
