"""Heights of outlined platforms (unit O3, spec outline.md section 3; tests T4 without the editor, T8, T11). Pure: no
window, no OpenCV. The pictures and reads are fixtures of two real maps; everything else is made here."""
import json
import random
from collections import Counter
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from src.controller import outline_heights
from src.controller.map_csv import read_editor_nodes
from src.controller.outline_heights import Action, HeightPoint, check_heights, find_stays
from src.controller.rope_file import RopeMark, read_ropes

FIXTURES = Path(__file__).parent.parent / "fixtures"
MAPS = {   # outline, ropes, picture, ground
    "ff2": ("ff2_marked.csv", "ff2_marked.ropes.json", "ff2_minimap.png", "ff2_real_ground.json"),
    "wpl": ("wild_pig_land_outline.csv", "wild_pig_land_outline.ropes.json", "wpl_minimap.png",
            "wild_pig_land_ground.json"),
}
Line = list[tuple[float, float]]


# ---- fixtures and invented maps ----

def picture_of(name: str) -> np.ndarray:
    return np.asarray(Image.open(FIXTURES / MAPS[name][2]).convert("RGB"))


def ropes_of(name: str) -> tuple[RopeMark, ...]:
    return read_ropes(FIXTURES / MAPS[name][1]).unwrap().ropes


def outline_of(name: str) -> list[list[tuple[int, int]]]:
    """The map's platforms, by the table of F1 as far as these two maps need it (outline.py makes them for the app)."""
    nodes = sorted(read_editor_nodes(str(FIXTURES / MAPS[name][0])).unwrap()[0], key=lambda node: node.pos)
    follower = {}
    for a in nodes:
        level = [b for b in nodes if (dx := b.pos[0] - a.pos[0]) > 0
                 and ((dy := abs(b.pos[1] - a.pos[1])) <= 2 or (dy <= 6 and dy <= dx / 2))]
        if not level or a.is_right_platform_edge or (b := level[0]).is_left_platform_edge:
            continue
        if b.pos[0] - a.pos[0] <= 19 or (a.is_left_platform_edge and b.is_right_platform_edge):
            follower[a.pos] = b.pos
    platforms = []
    for node in nodes:
        if node.pos not in follower.values():
            platforms.append([node.pos])
            while platforms[-1][-1] in follower:
                platforms[-1].append(follower[platforms[-1][-1]])
    return platforms


def points(line, moved: int = 0) -> list[HeightPoint]:
    """Points as he put them; `moved`: Helix has moved them by that much since."""
    return [HeightPoint(x, y + moved, y) for x, y in line]


def height(line, x: float) -> float:
    return float(np.interp(x, [p[0] for p in line], [p[1] for p in line]))


def drawn(*floors: tuple[int, int, int], size=(120, 80)) -> np.ndarray:
    """A dark picture with bright floors (first x, last x, y): y is the place of a node, 3 rows above the ground row."""
    picture = np.full((size[1], size[0], 3), 40, np.uint8)
    for first, last, y in floors:
        picture[y + 3:y + 6, first:last + 1] = 220
    return picture


BLANK = drawn()


def check_one(line, picture=BLANK, stays=(), ropes=(), kept=(), moved=0):
    """One platform alone on a map being drawn: not judged as "is it this map", no neighbour."""
    return check_heights([points(line, moved)], picture, stays, ropes, kept, loaded=False).platforms[0]


# ---- T4: the two real maps as saved ----

def test_wild_pig_land_as_saved_gets_two_platforms_corrected():
    outline = outline_of("wpl")
    check = check_heights([points(p) for p in outline], picture_of("wpl"), (), ropes_of("wpl"))
    assert check.recognised is True
    moves = {p[0]: (r.row, r.source, r.new_ys) for p, r in zip(outline, check.platforms) if r.action is Action.MOVE}
    assert moves == {(18, 46): (7, "picture", (49,) * 5), (13, 2): (7, "picture", (4,) * 3)}
    changed = [(x, y, new) for p, r in zip(outline, check.platforms) for (x, y), new in zip(p, r.new_ys) if y != new]
    assert len(changed) == 7                       # (29, 4) already stood on its floor
    assert not [r for r in check.platforms if r.action is Action.ASK]


def test_fossil_foundry_2_as_saved_stays_as_it_is():
    outline = outline_of("ff2")
    check = check_heights([points(p) for p in outline], picture_of("ff2"), (), ropes_of("ff2"))
    assert check.recognised is True
    assert len(outline) > 3 and {r.action for r in check.platforms} <= {Action.NOTHING, Action.HINT}


@pytest.mark.parametrize("outline_name, picture_name", [("wpl", "ff2"), ("ff2", "wpl")])
def test_on_the_picture_of_another_map_nothing_moves(outline_name, picture_name):
    outline = outline_of(outline_name)
    check = check_heights([points(p) for p in outline], picture_of(picture_name), (), ropes_of(outline_name))
    assert check.recognised is False
    assert all((r.row, r.action) == (2, Action.NOTHING) for r in check.platforms)
    assert [r.new_ys for r in check.platforms] == [tuple(y for _, y in p) for p in outline]


def test_her_reads_agree_with_the_picture_on_wild_pig_land():
    """The lower floor, from her saved reads alone (a blank picture): 3 px lower, as the picture says."""
    reads = json.loads((FIXTURES / "wild_pig_land_reads.json").read_text())["reads"]
    stays = [(a[0], a[1]) for a, b in pairwise(reads) if a is not None and a == b]
    floor = next(p for p in outline_of("wpl") if p[0] == (18, 46))
    alone = check_one(floor, stays=[s for s in stays if s[1] > 43], ropes=ropes_of("wpl"))
    assert alone.row == 9                          # she stood only right of x 41 there: nothing in the first third
    west = check_one(floor, stays=[*stays, (20, 49)], ropes=ropes_of("wpl"))
    assert (west.action, west.source, west.change) == (Action.MOVE, "dot", 3)


# ---- is it this map ----

FLOORS = [[(10, 10), (40, 10)], [(10, 25), (40, 25)], [(10, 40), (40, 40)], [(10, 55), (40, 55)]]


def on_picture(outline, seen: int, loaded: bool, down: int = 3, stays=()):
    picture = drawn(*[(p[0][0], p[-1][0], p[0][1] + down) for p in outline[:seen]])
    return check_heights([points(p) for p in outline], picture, stays, (), loaded=loaded)


def test_half_of_the_platforms_is_not_enough_to_know_the_map():
    assert on_picture(FLOORS, 2, loaded=True).recognised is False
    assert {r.action for r in on_picture(FLOORS, 2, loaded=True).platforms} == {Action.NOTHING}
    more = on_picture(FLOORS, 3, loaded=True)
    assert more.recognised is True
    assert [r.action for r in more.platforms] == [Action.MOVE] * 3 + [Action.HINT]


def test_a_floor_7_px_off_still_counts_for_knowing_the_map():
    assert on_picture(FLOORS, 3, loaded=True, down=7).recognised is True


def test_a_map_being_drawn_is_judged_from_its_third_wide_platform_on():
    assert on_picture(FLOORS[:2], 1, loaded=False).recognised is None
    assert on_picture(FLOORS[:2], 1, loaded=False).platforms[0].action is Action.MOVE
    assert on_picture(FLOORS[:3], 1, loaded=False).recognised is False
    small = [[(60, 10), (68, 10)], [(60, 40)]]
    assert on_picture(FLOORS[:2] + small, 1, loaded=False).recognised is None   # under 12 columns does not count


def test_a_map_without_a_wide_platform_is_not_judged():
    check = check_heights([points([(10, 10), (18, 10)])], BLANK, [(14, 13)], ())
    assert check.recognised is None
    assert check.platforms[0].row == 5


def test_on_an_unknown_map_her_dot_asks_and_never_moves():
    stays = [(12, 13), (38, 13), (12, 26), (38, 26)]    # 3 px under the first floor, 1 px under the second
    check = on_picture(FLOORS, 0, loaded=True, stays=stays)
    assert check.recognised is False
    first, second = check.platforms[:2]
    assert (first.row, first.action, first.source, first.new_ys) == (2, Action.ASK, "dot", (13, 13))
    assert (second.row, second.action) == (2, Action.NOTHING)


# ---- H2: the picture ----

@pytest.mark.parametrize("down", range(-7, 8))
def test_the_size_of_the_change_decides(down):
    line = [(10, 30), (40, 30)]
    result = check_one(line, drawn((10, 40, 30 + down)))
    size = abs(down)
    expected = (6, Action.NOTHING) if size <= 1 else (7, Action.MOVE) if size <= 4 else \
        (8, Action.ASK) if size <= 6 else (9, Action.HINT)
    assert (result.row, result.action) == expected
    assert result.new_ys == ((30 + down,) * 2 if 2 <= size <= 6 else (30, 30))
    if 2 <= size <= 6:
        assert (result.source, result.change) == ("picture", down)


def test_no_correction_at_once_when_the_limit_is_0(monkeypatch):
    monkeypatch.setattr(outline_heights, "AT_ONCE_PX", 0)
    result = check_one([(10, 30), (40, 30)], drawn((10, 40, 32)))
    assert (result.row, result.action, result.new_ys) == (8, Action.ASK, (32, 32))


def test_uneven_points_on_a_flat_floor_become_flat():
    result = check_one([(10, 28), (20, 31), (30, 30), (40, 30)], drawn((10, 40, 32)))
    assert (result.action, result.new_ys, result.change) == (Action.MOVE, (32,) * 4, 4)


def test_a_slope_keeps_its_shape():
    line = [(10, 30), (50, 46)]
    picture = np.full((80, 120, 3), 40, np.uint8)
    for x in range(8, 53):
        y = int(np.floor(30 + 0.4 * (x - 10) + 0.5)) + 3 + 3
        picture[y:y + 3, x] = 220
    assert check_one(line, picture).new_ys == (33, 49)


def test_a_platform_needs_12_columns_beside_the_ropes():
    floor = drawn((5, 60, 33))
    assert check_one([(10, 30), (21, 30)], floor).action is Action.MOVE               # 12 columns
    assert check_one([(10, 30), (20, 30)], floor).row == 9                             # 11
    rope = [RopeMark(15, 10, 30)]
    assert check_one([(10, 30), (24, 30)], floor, ropes=rope).action is Action.MOVE    # 15 without the rope's 3
    assert check_one([(10, 30), (23, 30)], floor, ropes=rope).row == 9


def test_a_floor_that_is_missing_in_one_third_is_not_judged():
    line = [(10, 30), (69, 30)]                     # 60 columns, thirds of 20
    assert check_one(line, drawn((10, 69, 33))).action is Action.MOVE
    assert check_one(line, drawn((10, 60, 33))).action is Action.MOVE       # 11 of the last 20 and the 3-column mean: 12
    assert check_one(line, drawn((10, 55, 33))).row == 9                    # shows in 46 of 60, 6 of the last 20
    assert check_one(line, drawn((24, 69, 33))).row == 9


def test_two_floors_that_show_equally_well_are_not_judged():
    line = [(10, 30), (40, 30)]
    assert check_one(line, drawn((10, 40, 27), (10, 40, 34))).row == 9


def test_points_outside_the_picture_count_as_no_floor():
    line = [(100, 30), (160, 30)]
    assert check_one(line, drawn((100, 119, 33))).row == 9
    assert check_one([(10, 78), (40, 78)], BLANK).row == 9


def test_no_point_goes_above_the_picture():
    picture = drawn((10, 60, 0))
    result = check_one([(10, 2), (30, 3), (60, 3)], picture)
    assert result.new_ys == (0, 0, 0)
    sloped = check_one([(10, 0), (30, 2), (60, 2)], picture)
    assert min(sloped.new_ys) == 0


# ---- H3: the order of its rows ----

def test_a_kept_point_leaves_its_whole_platform_alone():
    floor, line = drawn((10, 40, 33)), [(10, 30), (25, 30), (40, 30)]
    stays = [(12, 33), (38, 33)]
    assert check_one(line, floor, stays, kept={(24, 30)}).action is Action.MOVE
    result = check_one(line, floor, stays, kept={(25, 30)})
    assert (result.row, result.action, result.new_ys) == (1, Action.NOTHING, (30, 30, 30))


def test_a_new_line_near_another_platform_is_a_question():
    line = [(10, 30), (40, 30)]
    for other_y, row in ((36, 7), (35, 4), (29, 4), (28, 7)):         # the new line is at 32
        check = check_heights([points(line), points([(35, other_y), (45, other_y)])], drawn((10, 40, 32)), (), (),
                              loaded=False)
        assert check.platforms[0].row == row, other_y
        assert check.platforms[0].action is (Action.ASK if row == 4 else Action.MOVE)
    beside = check_heights([points(line), points([(41, 33), (45, 33)])], drawn((10, 40, 32)), (), (), loaded=False)
    assert beside.platforms[0].row == 7                                    # no x in common
    dot = check_heights([points(line), points([(20, 38), (24, 38)])], BLANK, [(12, 34), (38, 34)], (), loaded=False)
    assert (dot.platforms[0].row, dot.platforms[0].source) == (7, "dot")
    dot = check_heights([points(line), points([(20, 37), (24, 37)])], BLANK, [(12, 34), (38, 34)], (), loaded=False)
    assert (dot.platforms[0].row, dot.platforms[0].source) == (4, "dot")


def test_a_right_line_near_another_platform_is_no_question():
    """The hole in row 4: the question would read "a floor 0 px lower than your points here"."""
    for floor in (30, 31):
        check = check_heights([points([(10, 30), (40, 30)]), points([(35, 33), (45, 33)])], drawn((10, 40, floor)), (),
                              (), loaded=False)
        assert (check.platforms[0].row, check.platforms[0].action) == (6, Action.NOTHING)


def test_a_floor_7_px_off_is_not_asked_about_near_another_platform_either():
    near = check_heights([points([(10, 30), (40, 30)]), points([(10, 37), (40, 37)])], drawn((10, 40, 37)), (), (),
                         loaded=False)
    assert [(r.row, r.action) for r in near.platforms] == [(9, Action.HINT), (6, Action.NOTHING)]


@pytest.mark.parametrize("other_y, floor", [(39, 34), (38, 32), (40, 36)])
def test_a_floor_that_two_platforms_claim_is_a_question_for_both(other_y, floor):
    """One of them is 4 px or less away, the other one 5 or 6: neither may take the floor at once."""
    check = check_heights([points([(10, 30), (40, 30)]), points([(10, other_y), (40, other_y)])], drawn((10, 40, floor)),
                          (), (), loaded=False)
    assert Action.MOVE not in [r.action for r in check.platforms]
    assert Action.ASK in [r.action for r in check.platforms]


def test_two_platforms_never_move_onto_one_floor():
    """Each new line is 4 px from where the other one stands now, but both are the same floor."""
    check = check_heights([points([(10, 30), (40, 30)]), points([(10, 38), (40, 38)])], drawn((10, 40, 34)), (), (),
                          loaded=False)
    assert [(r.row, r.action, r.new_ys) for r in check.platforms] == [(4, Action.ASK, (34, 34))] * 2


def test_a_change_is_counted_from_where_he_put_the_point():
    line = [(10, 30), (40, 30)]
    result = check_one(line, drawn((10, 40, 36)), moved=4)      # stands at 34, 2 px from the floor, 6 from his place
    assert (result.row, result.action, result.new_ys) == (8, Action.ASK, (36, 36))
    assert result.change == 2                                   # the question speaks of the points where they stand
    back = check_one(line, drawn((10, 40, 30)), moved=3)        # his own place was right after all
    assert (back.row, back.new_ys) == (6, (33, 33))


def test_a_corrected_platform_is_not_corrected_or_asked_about_again():
    line = [(10, 30), (40, 30)]
    for moved in (3, 5):
        for floor in (30 + moved, 31 + moved):
            result = check_one(line, drawn((10, 40, floor)), moved=moved)
            assert (result.row, result.action, result.new_ys) == (6, Action.NOTHING, (30 + moved,) * 2)


@pytest.mark.parametrize("picture", [BLANK, drawn((10, 50, 34))])
@pytest.mark.parametrize("y, change", [(29, -5), (30, -4), (31, -3), (32, -2)])
def test_her_dot_speaks_up_against_a_wrong_correction(picture, y, change):
    """Placed at 30, moved by Helix to 34; then she stands at both ends, where his own place was or near it."""
    if picture is BLANK and y == 32:
        return                                                  # 2 px from his place: row 7 moves it back by itself
    result = check_one([(10, 30), (50, 30)], picture, [(12, y), (48, y)], moved=4)
    assert (result.action, result.source, result.new_ys, result.change) == (Action.ASK, "dot", (y, y), change)


@pytest.mark.parametrize("floor", [30, 31])
@pytest.mark.parametrize("y", [30, 31])
def test_her_dot_and_the_picture_together_speak_up_against_a_wrong_correction(floor, y):
    """Moved by Helix to 34, and now both say that his own place was right; the picture alone says nothing (row 6)."""
    line, picture = [(10, 30), (50, 30)], drawn((10, 50, floor))
    result = check_one(line, picture, [(12, y), (48, y)], moved=4)
    assert (result.action, result.source, result.new_ys) == (Action.ASK, "picture", (floor, floor))
    assert result.change == floor - 34
    assert check_one(line, picture, moved=4).action is Action.NOTHING


def test_1_px_is_no_question_when_her_dot_says_2():
    result = check_one([(10, 30), (50, 30)], drawn((10, 50, 31)), [(12, 32), (48, 32)])
    assert (result.row, result.action) == (6, Action.NOTHING)


# ---- T11: her dot ----

WIDE = [(10, 30), (50, 30)]


@pytest.mark.parametrize("stays, row, action", [
    ([(12, 33), (48, 33)], 7, Action.MOVE),
    ([(12, 33), (48, 34)], 7, Action.MOVE),       # 1 px apart is agreement
    ([(12, 33), (48, 35)], 9, Action.HINT),       # two that disagree
    ([(12, 33), (20, 33)], 9, Action.HINT),       # both in the first third
    ([(12, 33), (30, 33)], 9, Action.HINT),       # the second in the middle
    ([(12, 33)], 9, Action.HINT),                 # one on 40 px
    ([(7, 33), (53, 33)], 7, Action.MOVE),        # 3 px past the ends still counts
    ([(6, 33), (48, 33)], 9, Action.HINT),
    ([(12, 35), (48, 35)], 8, Action.ASK),
    ([(12, 36), (48, 36)], 8, Action.ASK),
    ([(12, 37), (48, 37)], 9, Action.HINT),       # over 6 px: not a stay on this platform
    ([(12, 31), (48, 31)], 6, Action.NOTHING),
    ([(12, 31), (48, 32)], 6, Action.NOTHING),    # median 1.5: the smaller change
    ([(12, 27), (48, 27)], 7, Action.MOVE),
])
def test_stays_on_a_wide_platform(stays, row, action):
    result = check_one(WIDE, stays=stays)
    assert (result.row, result.action) == (row, action)
    if action in (Action.MOVE, Action.ASK):
        assert result.source == "dot" and result.new_ys == (stays[0][1],) * 2


@pytest.mark.parametrize("y, row, action", [(31, 6, Action.NOTHING), (32, 5, Action.ASK), (36, 5, Action.ASK),
                                            (37, 9, Action.HINT)])
def test_one_stay_on_a_narrow_platform_is_only_a_question(y, row, action):
    narrow = check_one([(10, 30), (18, 30)], stays=[(14, y)])
    assert (narrow.row, narrow.action, narrow.narrow) == (row, action, True)
    single = check_one([(10, 30)], stays=[(13, y)])
    assert (single.row, single.action) == (row, action)
    assert not check_one([(10, 30), (21, 30)], stays=[(14, y)]).narrow      # 12 px: one stay says nothing


@pytest.mark.parametrize("middle, action", [(29, Action.NOTHING), (31, Action.NOTHING), (26, Action.HINT),
                                            (33, Action.HINT)])
def test_stays_in_the_middle_must_agree_with_both_ends(middle, action):
    """Three stays on a step in the middle outnumber the two at the ends, which say that his line is right."""
    result = check_one([(10, 30), (70, 30)], stays=[(12, 30), (68, 30), (35, middle), (40, middle), (45, middle)])
    assert (result.action, result.new_ys) == (action, (30, 30))


@pytest.mark.parametrize("floor", [27, 30, 33, 37])
def test_when_she_stood_on_two_floors_the_picture_of_one_moves_nothing(floor):
    """One line over two floors, 33 on the left and 28 on the right: whichever the picture shows, or none."""
    both = [(12, 33), (48, 28)]
    for picture in (drawn((10, 50, floor)), BLANK):
        result = check_one(WIDE, picture, both)
        assert (result.row, result.action, result.new_ys, result.uneven) == (9, Action.HINT, (30, 30), True)
    for stays in ([], both[:1], both[1:]):                      # one end is not enough: it may have been a ledge
        result = check_one(WIDE, drawn((10, 50, 33)), stays)
        assert (result.action, result.new_ys, result.uneven) == (Action.MOVE, (33, 33), False)
    assert not check_one(WIDE, BLANK, both[:1]).uneven


def test_uneven_points_on_a_flat_floor_she_stood_on_become_flat():
    """Her stays are 4 and 1 px under his line, so they give no height, but the picture's line is where she stood."""
    result = check_one([(10, 28), (50, 31)], drawn((10, 50, 32)), [(10, 32), (50, 32)])
    assert (result.action, result.source, result.new_ys, result.uneven) == (Action.MOVE, "picture", (32, 32), True)
    beside = check_one([(10, 28), (50, 31)], drawn((10, 50, 32)), [(10, 33), (50, 31)])     # each 1 px beside it
    assert (beside.action, beside.new_ys) == (Action.MOVE, (32, 32))


def test_a_stay_on_a_rope_does_not_count():
    # the dot on a rope reads 1 px left of the rope's column: 47, so 45 to 49 is out
    ropes = [RopeMark(48, 10, 30)]
    for x, action in ((44, Action.MOVE), (45, Action.HINT), (49, Action.HINT), (50, Action.MOVE)):
        assert check_one(WIDE, stays=[(12, 33), (x, 33)], ropes=ropes).action is action, x


def test_a_stay_between_two_floors_does_not_count():
    stays = [(12, 32), (48, 32)]
    both = check_heights([points(WIDE), points([(10, 35), (50, 35)])], BLANK, stays, (), loaded=False)
    assert [(r.row, r.action) for r in both.platforms] == [(9, Action.HINT)] * 2
    far = check_heights([points(WIDE), points([(10, 39), (50, 39)])], BLANK, stays, (), loaded=False)
    assert far.platforms[0].action is Action.MOVE


def test_dot_and_picture_2_px_apart_are_a_question():
    apart = check_one(WIDE, drawn((10, 50, 34)), [(12, 32), (48, 32)])
    assert (apart.row, apart.action, apart.source, apart.new_ys) == (3, Action.ASK, "dot", (32, 32))
    agree = check_one(WIDE, drawn((10, 50, 33)), [(12, 32), (48, 32)])
    assert (agree.row, agree.action, agree.source, agree.new_ys) == (7, Action.MOVE, "picture", (33, 33))


def test_when_she_says_his_line_is_right_the_picture_moves_nothing():
    """The hole in row 3: the question would read "She stands 0 px lower than your points here"."""
    for y in (30, 31):
        result = check_one(WIDE, drawn((10, 50, 34)), [(12, y), (48, y)])
        assert (result.row, result.action, result.new_ys) == (3, Action.NOTHING, (30, 30))


def test_her_dot_decides_where_the_picture_says_more_than_6():
    result = check_one(WIDE, drawn((10, 50, 37)), [(12, 36), (48, 36)])
    assert (result.row, result.action, result.source, result.new_ys) == (8, Action.ASK, "dot", (36, 36))


def test_a_stay_is_half_a_second_without_moving():
    def stays(*reads):
        return find_stays([(t, pos) for t, pos in reads])
    a, b = (10, 30), (11, 30)
    assert stays((0.0, a), (0.25, a), (0.49, a)) == []
    assert stays((0.0, a), (0.25, a), (0.5, a), (0.9, a), (2.0, a)) == [a]      # one stand, one stay
    assert stays((0.0, a), (0.3, b), (0.6, a), (0.9, a)) == []
    assert stays((0.0, a), (0.3, None), (0.6, a), (1.0, a)) == []               # unseen in between
    assert stays((0.0, a), (0.5, a), (0.6, b), (1.1, b), (1.2, a), (1.7, a)) == [a, b, a]


# ---- T8: how often a correction is wrong ----

def ground_of(name: str) -> list[Line]:
    """The ground lines that at least 5 reads of her dot confirm within 1 px."""
    lines = [[(x, y) for x, y in p["points"]]
             for p in json.loads((FIXTURES / MAPS[name][3]).read_text())["platforms"]]
    if name == "ff2":
        runs = json.loads((FIXTURES / "ff2_live_reads.json").read_text())["runs"]
        reads = [(x, y + 3) for run in runs for _, kind, x, y in run["events"]
                 if kind in ("settled", "reached", "no_plan") and x is not None]
    else:
        reads = [r for r in json.loads((FIXTURES / "wild_pig_land_reads.json").read_text())["reads"] if r is not None]
    return [line for line in lines
            if sum(line[0][0] <= x <= line[-1][0] and abs(height(line, x) - y) <= 1 for x, y in reads) >= 5]


def error(line, ground: Line) -> float:
    return max(abs(y - height(ground, x)) for x, y in line)


def cut_outline(name: str) -> list[tuple[list[int], Line]]:
    """The x's of each platform of the outline that has a confirmed ground line, cut to that line's x range."""
    found = []
    for platform in outline_of(name):
        for ground in ground_of(name):
            inside = [(x, y) for x, y in platform if ground[0][0] <= x <= ground[-1][0]]
            if len(inside) >= 2 and error(inside, ground) <= 6:
                found.append(([x for x, _ in inside], ground))
    return found


@pytest.mark.parametrize("name", MAPS)
def test_no_correction_ends_more_than_3_px_off(name):
    rnd, count, ropes, picture = random.Random(5), Counter(), ropes_of(name), picture_of(name)
    platforms = cut_outline(name)
    for _ in range(300):
        for xs, ground in platforms:
            shift = rnd.randint(-5, 5)
            line = [(x, round(height(ground, x)) + shift + rnd.choice((-1, 0, 0, 1))) for x in xs]
            result = check_one(line, picture, ropes=ropes)
            count[result.action.name] += 1
            if result.action in (Action.MOVE, Action.ASK):
                after = error(list(zip(xs, result.new_ys)), ground)
                count[f"{result.action.name} ends {'over 3' if after > 3 else '2 or 3' if after > 1.5 else 'under 2'} off"] += 1
                count[f"{result.action.name} ends further off than it began"] += after > error(line, ground) + 0.5
            elif result.action is Action.NOTHING:
                count[f"left alone, {'2 or more' if error(line, ground) > 1.5 else 'under 2'} off"] += 1
    print(name, "platforms with a confirmed ground line", len(platforms), dict(sorted(count.items())))
    assert count["MOVE"] > 300
    assert count["MOVE ends over 3 off"] == 0


def test_one_outline_over_two_floors_is_rarely_moved():
    """Reported, not a promise (spec, evidence of H2): with the thirds about 7 in 100 are moved, without them 19."""
    count = Counter()
    for name in MAPS:
        rnd, picture, ropes = random.Random(5), picture_of(name), ropes_of(name)
        lines = [[(x, y) for x, y in p["points"]]
                 for p in json.loads((FIXTURES / MAPS[name][3]).read_text())["platforms"]]
        for a in lines:
            for b in lines:
                if a is b or abs(b[0][0] - a[-1][0]) > 12 or not 3 <= abs(b[0][1] - a[-1][1]) <= 8:
                    continue
                for _ in range(100):
                    first = int(max(a[0][0], a[-1][0] - rnd.randint(8, 60)))
                    last = int(min(b[-1][0], b[0][0] + rnd.randint(6, 40)))
                    y = round((a[-1][1] + b[0][1]) / 2 + rnd.choice((-2, -1, 0, 1, 2)))
                    count[check_one([(first, y), (last, y)], picture, ropes=ropes).action.name] += 1
    print("outlines over two floors", dict(count))
    assert sum(count.values()) > 1000
    assert count["MOVE"] < 0.12 * sum(count.values())
