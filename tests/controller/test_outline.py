"""`src/controller/outline.py`: what is filled into an outlined map. The T numbers are the rows of the OUTLINE spec's
test table (H213). Where a test asks what the walker makes of the filled map it uses the walker's own `infer_terrain`."""
import json
import random
from collections import Counter
from dataclasses import replace
from itertools import pairwise
from pathlib import Path

import pytest

from src.classes.classes import Kanna
from src.controller import outline
from src.controller.controller import MapleAgent
from src.controller.map_format import WALK_LINK_PX, load_rows
from src.controller.node import Node
from src.controller.outline import OutlineNode, Reach, RowRule, complete, mark_gap
from src.controller.rope_file import RopeMark, near_rope_end, read_ropes, rope_file_for
from src.farm.plan import PORTAL_KEEP_X_PX
from src.route.params import MovementParams
from src.route.terrain import LinkKind, infer_terrain

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures"
KANNA = Reach(23, 23)


def load(name):
    path = FIXTURES / name
    rows = load_rows(path, None, None).unwrap()
    nodes = [OutlineNode(r.pos, r.can_fall, r.is_left_platform_edge, r.is_right_platform_edge, r.nodetype == "blue_node")
             for r in rows]
    return nodes, read_ropes(rope_file_for(path)).unwrap().ropes


def row(*points, y=50, can_fall=False):
    """Nodes on one height: 40 is a plain point, "40R" a right end, "40L" a left end, "40LR" both; (100, 60) has its own
    height, (100, 60, "R") its own height and a mark."""
    out = []
    for point in points:
        x, height, marks = (*point, "")[:3] if isinstance(point, tuple) else (point, y, "")
        if isinstance(point, str):
            marks = point.lstrip("0123456789")
            x = int(point[:len(point) - len(marks)])
        out.append(OutlineNode((x, height), can_fall, "L" in marks, "R" in marks, False))
    return out


def flat(*pairs, y=50):
    return [((a, y), (b, y)) for a, b in pairs]


def added(done):
    return [a.pos for a in done.added]


def ways(done, top, bottom):
    """The x's where points stand on both heights after filling (level floors only)."""
    xs = {y: {x for x, height in added(done) if height == y} for y in (top, bottom)}
    return sorted(xs[top] | xs[bottom])


def kinds(done):
    return [n.kind for n in done.notes]


def walker_terrain(nodes, done, reach=KANNA):
    every = [Node("orange_node", n.pos, can_fall=n.can_fall, is_left_platform_edge=n.left_end,
                  is_right_platform_edge=n.right_end) for n in nodes]
    every += [Node("orange_node", a.pos, can_fall=a.can_fall) for a in done.added]
    terrain = infer_terrain(every, RowRule().level_px, WALK_LINK_PX, reach.up_px, MovementParams(), reach.down_px).unwrap()
    index = {id(n): i for i, n in enumerate(every)}
    links = [(index[id(link.src)], index[id(link.dst)], link.kind) for link in terrain.links]
    return links, [[index[id(n)] for n in platform] for platform in terrain.platforms]


def leads(links, platform_of):
    """Pairs of platforms the walker gets between by ways up and down alone, over others too."""
    direct = {}
    for a, b, kind in links:
        if kind in (LinkKind.UP, LinkKind.DOWN):
            direct.setdefault(platform_of[a], set()).add(platform_of[b])
    out = set()
    for start in set(platform_of.values()):
        seen, todo = {start}, [start]
        while todo:
            new = direct.get(todo.pop(), set()) - seen
            seen |= new
            todo += new
        out |= {(start, end) for end in seen}
    return out


def platform_of(done):
    out = {i: k for k, members in enumerate(done.platforms) for i in members}
    start = len(out)
    return out | {start + j: a.platform for j, a in enumerate(done.added)}


def test_the_numbers_are_the_walkers():
    params, agent, rule = MovementParams(), MapleAgent(characterClass=Kanna()), RowRule()
    assert (rule.level_px, rule.slope_px, rule.slope_grade) == (
        agent.edge_y_tolerance_level, params.slope_max_dy_px, params.slope_max_grade)
    assert outline.WAY_NEAR_X_PX == params.near_x_px
    assert outline.END_MARGIN_PX == params.arrive_px + 1
    assert outline.PORTAL_PX == PORTAL_KEEP_X_PX


# --- the two real maps ----------------------------------------------------------------------------------------------


def test_t1_fossil_foundry_2_needs_nothing():
    nodes, ropes = load("ff2_marked.csv")
    done = complete(nodes, ropes, KANNA)
    assert (done.added, done.open_pairs, done.notes) == ((), (), ())
    assert len(done.platforms) == 4


def test_t1_a_ledge_nothing_reaches_adds_nothing():
    nodes, ropes = load("ff2_marked.csv")
    done = complete([*nodes, *row((140, 30), (155, 30))], ropes, KANNA)
    assert (done.added, done.notes) == ((), ())
    assert done.open_pairs == ()  # (112,24)-(140,30) is not asked: the floor goes on flat from 112 (T17)
    assert done.platforms[-1] == (28, 29)


def test_t1_a_doubled_row_counts_once():
    nodes, ropes = load("ff2_marked.csv")
    done = complete([*nodes, nodes[3]], ropes, KANNA)
    assert (done.added, done.open_pairs, done.notes) == ((), (), ())
    assert [k for k, members in enumerate(done.platforms) if 28 in members] == \
        [k for k, members in enumerate(done.platforms) if 3 in members]


FF2_OPEN = (((32, 46), (59, 46)), ((48, 61), (82, 60)), ((51, 28), (112, 24)), ((82, 60), (113, 60)),
            ((100, 42), (129, 43)))


def ff2_outline(marks):
    """Only the stops and the platforms' ends: 15 of the 28 nodes."""
    nodes, ropes = load("ff2_marked.csv")
    lowest = {(34, 60), (129, 60)}
    kept = [n for n in nodes if n.stop or n.left_end or n.right_end or n.pos in lowest]
    assert len(kept) == 15
    return [n if marks else replace(n, left_end=False, right_end=False) for n in kept], ropes


@pytest.mark.parametrize("marks", [True, False])
def test_t2_t3_an_outline_of_ff2_has_five_questions_and_no_point_in_a_gap(marks):
    nodes, ropes = ff2_outline(marks)
    done = complete(nodes, ropes, KANNA)
    assert done.open_pairs == FF2_OPEN
    assert not any(left[0] < x < right[0] and abs(y - left[1]) <= 4 for x, y in added(done) for left, right in FF2_OPEN)
    joined = any({(78, 45), (88, 43)} <= {nodes[i].pos for i in members} for members in done.platforms)
    assert joined is not marks  # the 10 px gap nobody marked is floor by row 2 (known)


def test_t2_with_every_question_answered_floor_all_four_platforms_are_joined():
    nodes, ropes = ff2_outline(True)
    for (ax, ay), (bx, by) in FF2_OPEN:
        parts = -(-(bx - ax) // 18)
        nodes += [OutlineNode((ax + (bx - ax) * k // parts, round(ay + (by - ay) * k / parts)), True, False, False, False)
                  for k in range(1, parts)]
    done = complete(nodes, ropes, KANNA)
    assert (done.open_pairs, len(done.platforms)) == ((), 4)
    links, _ = walker_terrain(nodes, done)
    assert len(leads(links, platform_of(done))) == 16


def wild_pig_land():
    """T4's result: Wild Pig Land as saved with 7 points put on the floor lines y 49 and y 4."""
    nodes, ropes = load("wild_pig_land_outline.csv")
    lines = {(x, y): 49 for x, y in ((61, 46), (67, 45), (43, 46), (34, 46), (18, 46))} | {(13, 2): 4, (46, 3): 4}
    assert set(lines) <= {n.pos for n in nodes}
    return [replace(n, pos=(n.pos[0], lines.get(n.pos, n.pos[1]))) for n in nodes], ropes


def test_t5_wild_pig_land_has_one_question():
    nodes, ropes = wild_pig_land()
    done = complete(nodes, ropes, KANNA)
    assert done.open_pairs == (((60, 16), (86, 12)),)
    where = {nodes[i].pos: k for k, members in enumerate(done.platforms) for i in members}
    assert where[67, 49] != where[82, 41]  # the step between them is not outlined
    links, platforms = walker_terrain(nodes, done)
    assert sorted(map(sorted, platforms)) == sorted(
        sorted([*members, *(len(nodes) + j for j, a in enumerate(done.added) if a.platform == k)])
        for k, members in enumerate(done.platforms))
    assert (where[82, 41], where[67, 49]) not in leads(links, platform_of(done))  # stop 2 to stop 3, which F5 names


def test_t6_answering_gap_on_wild_pig_land_marks_nothing_and_loses_no_way():
    nodes, ropes = wild_pig_land()
    before = leads(walker_terrain(nodes, done := complete(nodes, ropes, KANNA))[0], platform_of(done))
    pair = ((60, 16), (86, 12))
    answer = mark_gap(nodes, pair, ())
    assert (answer.right_end, answer.left_end, answer.gaps, answer.still_open) == (None, None, (pair,), ())
    nodes += row("79LR", y=45)
    done = complete(nodes, ropes, KANNA, gaps=answer.gaps)
    assert done.open_pairs == ()
    after = leads(walker_terrain(nodes, done)[0], platform_of(done))
    assert before <= after  # the step is the last platform, so the others keep their numbers


def test_every_added_point_of_wild_pig_land_stands_on_measured_ground():
    ground = json.loads((FIXTURES / "wild_pig_land_ground.json").read_text())["platforms"]
    nodes, ropes = wild_pig_land()
    for a in complete(nodes, ropes, KANNA).added:
        assert any(abs(p[1] + (q[1] - p[1]) * (a.pos[0] - p[0]) / (q[0] - p[0]) - a.pos[1]) <= 1
                   for g in ground for p, q in pairwise(g["points"]) if p[0] <= a.pos[0] <= q[0]), a


# --- F1 and the answers ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("points, gaps, still_open, expected", [
    (("10R", 25), (), (), "gap"), ((10, "25L"), (), (), "gap"), ((10, 40), flat((10, 40)), (), "gap"),
    (("10L", "40R"), flat((10, 40)), (), "gap"),                                     # row 1 before row 3 (T15 D)
    ((10, 29), (), (), "floor"), ((10, 30), (), (), "open"),
    (("10L", "40R"), (), (), "floor"), (("10L", "40R"), None, (), "open"),
    (("10L", "40R"), (), flat((10, 40)), "open"),
    (("10L", 40), (), (), "open"), ((10, "40R"), (), (), "open"),
    (((10, 50), (40, 52)), (), (), "open"), (((10, 50), (21, 56)), (), (), "gap"),   # 6 px over 11: too steep
    (((10, 50), (22, 56)), (), (), "floor"),
    (((10, 50), (40, 60)), (), (), "open"), (((10, 50), (30, 61)), (), (), "gap"),   # row 5, and too steep for it
    (((10, 50), (40, 60)), [((10, 50), (40, 60))], (), "gap"),
])
def test_f1_two_neighbours(points, gaps, still_open, expected):
    done = complete(row(*points), (), KANNA, gaps=gaps, still_open=still_open)
    assert ("floor" if len(done.platforms) == 1 else "open" if done.open_pairs else "gap") == expected


def test_f1_a_long_slope_is_only_asked_between_ends_that_face_each_other():
    nodes = row((10, 50), (25, 50), (60, 62), (75, 62), (90, 50))
    assert complete(nodes, (), KANNA).open_pairs == (((25, 50), (60, 62)), ((25, 50), (90, 50)))
    assert complete([*nodes, *row((40, 56))], (), KANNA).open_pairs == (((40, 56), (60, 62)), ((40, 56), (90, 50)))
    marked = [replace(n, right_end=n.pos == (25, 50)) for n in nodes]
    assert complete(marked, (), KANNA).open_pairs == ()


def answer_no(nodes, pair, gaps, still_open):
    """A "No, a gap" as the editor writes it: the nodes with their new marks, `gaps` and `still_open`."""
    answer = mark_gap(nodes, pair, gaps, still_open=still_open)
    nodes = [replace(n, right_end=n.right_end or i == answer.right_end, left_end=n.left_end or i == answer.left_end)
             for i, n in enumerate(nodes)]
    return nodes, answer.gaps, answer.still_open


def after_no(nodes, *pairs, gaps=(), still_open=()):
    for pair in pairs:
        nodes, gaps, still_open = answer_no(nodes, pair, gaps, still_open)
    return nodes, gaps, still_open, complete(nodes, (), KANNA, gaps=gaps, still_open=still_open)


def marks(nodes):
    return {(n.pos[0], "L" * n.left_end + "R" * n.right_end) for n in nodes if n.left_end or n.right_end}


def test_t15_a_an_unmarked_stretch_between_two_marked_ends_is_asked():
    done = complete(row(10, "40R", "70L", 110, 140), (), KANNA)
    assert done.open_pairs == tuple(flat((10, 40), (70, 110), (110, 140)))


def test_t15_b_answers_out_of_order_close_only_their_own_pair():
    nodes = row(10, 25, 40, 70, 85, 100, 130, 145, 160, 190, 205, 220)
    assert complete(nodes, (), KANNA).open_pairs == tuple(flat((40, 70), (100, 130), (160, 190)))
    nodes, gaps, still_open, done = after_no(nodes, *flat((40, 70), (160, 190)))
    assert (marks(nodes), gaps, still_open) == (set(), tuple(flat((40, 70), (160, 190))), ())
    assert done.open_pairs == tuple(flat((100, 130)))


def test_t15_c_one_point_ledges():
    nodes = row(10, 25, 40, 70, 110, 140, 155, 170)
    nodes, _, _, done = after_no(nodes, *flat((40, 70), (110, 140)))
    assert (marks(nodes), done.open_pairs) == (set(), tuple(flat((70, 110))))


def test_t15_d_a_gap_between_a_left_and_a_right_end():
    nodes, gaps, still_open, done = after_no(row("70L", "110R"), *flat((70, 110)))
    assert (gaps, still_open, added(done), done.open_pairs) == (tuple(flat((70, 110))), (), [], ())
    assert added(complete(nodes, (), KANNA)) == [(83, 50), (96, 50)]


def test_t15_e_a_no_on_a_short_pair_leaves_the_question_beside_it():
    nodes = row(25, 40, 55, "100R")
    assert complete(nodes, (), KANNA).open_pairs == tuple(flat((55, 100)))
    nodes, gaps, still_open, done = after_no(nodes, *flat((40, 55)))
    assert marks(nodes) == {(40, "R"), (55, "L"), (100, "R")}
    assert (gaps, still_open) == ((), tuple(flat((55, 100))))
    assert (done.open_pairs, added(done)) == (tuple(flat((55, 100))), [])
    assert added(complete(nodes, (), KANNA)) == [(70, 50), (85, 50)]  # "Yes": the entry goes, the marks say floor
    _, gaps, still_open, done = after_no(nodes, *flat((55, 100)), still_open=still_open)
    assert (gaps, still_open, done.open_pairs, added(done)) == (tuple(flat((55, 100))), (), (), [])


def test_t15_f_the_marks_written_at_save_do_the_same():
    nodes, gaps, still_open, _ = after_no(row(10, 25, 40, 62, "110R"), *flat((40, 62)))
    assert (marks(nodes), gaps, still_open) == ({(110, "R")}, tuple(flat((40, 62))), ())
    nodes = row(10, 25, 40, 58, "110R")
    nodes, gaps, still_open, done = after_no(nodes, *flat((40, 58)), gaps=flat((40, 58)))
    assert marks(nodes) == {(40, "R"), (58, "L"), (110, "R")}
    assert (gaps, still_open) == ((), tuple(flat((58, 110))))
    assert (done.open_pairs, added(done)) == (tuple(flat((58, 110))), [])


def test_t15_g_two_short_gaps_around_one_question():
    nodes = row(10, 40, 55, 100, 115, 150)
    assert complete(nodes, (), KANNA).open_pairs == tuple(flat((10, 40), (55, 100), (115, 150)))
    _, gaps, still_open, done = after_no(nodes, *flat((40, 55), (100, 115)))
    assert (gaps, still_open) == ((), tuple(flat((55, 100))))
    assert done.open_pairs == tuple(flat((10, 40), (55, 100), (115, 150)))


def test_t15_h_both_sides_of_the_short_pair():
    _, gaps, still_open, done = after_no(row("10L", 40, 55, "100R"), *flat((40, 55)))
    assert (gaps, still_open) == ((), tuple(flat((10, 40), (55, 100))))
    assert (done.open_pairs, added(done)) == (tuple(flat((10, 40), (55, 100))), [])


def test_t15_i_a_long_slope_beside_the_short_pair():
    slope = ((55, 50), (100, 60))
    nodes = row(25, 40, 55, (100, 60))
    assert complete(nodes, (), KANNA).open_pairs == (slope,)
    _, gaps, still_open, done = after_no(nodes, *flat((40, 55)))
    assert (gaps, still_open, done.open_pairs) == ((), (), (slope,))


def xs_of(nodes, done):
    return [[nodes[i].pos[0] for i in members] for members in done.platforms]


@pytest.mark.parametrize("points, still_open, asked, filled, platforms", [
    pytest.param((10, 28, (40, 49, "R"), (56, 56)), (), [], [], [[10, 28, 40], [56]], id="A"),
    pytest.param((10, 28, (40, 49), (56, 56)), (), [((40, 49), (56, 56))], [], [[10, 28, 40], [56]], id="B"),
    pytest.param(((10, 56), (26, 49, "L"), 38, 56), (), [], [], [[10], [26, 38, 56]], id="C"),
    pytest.param((10, 28, 46, (50, 54), (68, 54)), (), [], [], [[10, 28, 46], [50, 68]], id="D"),
    pytest.param(("10L", "80R", (84, 54), (102, 54)), (), [], [(27, 50), (44, 50), (62, 50)], [[10, 80], [84, 102]], id="E"),
    pytest.param((10, 28, (40, 46), (55, 46), (100, 53)), (), [((28, 50), (100, 53)), ((55, 46), (100, 53))], [],
                 [[10, 28, 40, 55], [100]], id="F"),
    pytest.param((33, (52, 42, "L"), (62, 46), (64, 42, "R"), (80, 46)), (), [((33, 50), (62, 46))], [],
                 [[33], [52, 62, 64, 80]], id="G"),
    pytest.param(("28L", (40, 49, "R"), (56, 56, "R"), (70, 56, "L")), [((28, 50), (56, 56))], [((28, 50), (56, 56))], [],
                 [[28, 40], [56], [70]], id="H"),
])
def test_t17_where_a_question_may_begin(points, still_open, asked, filled, platforms):
    nodes = row(*points)
    done = complete(nodes, (), KANNA, still_open=still_open)
    assert (list(done.open_pairs), added(done), xs_of(nodes, done)) == (asked, filled, platforms)


def test_t17_k_wild_pig_land_without_its_marks_has_one_question():
    nodes = [replace(n, left_end=False, right_end=False) for n in load("wild_pig_land_outline.csv")[0]]
    assert complete(nodes, (), KANNA).open_pairs == (((60, 16), (86, 12)),)


@pytest.mark.parametrize("points, no, ticked, kept, filled", [
    pytest.param(("28L", (40, 49, "R"), (56, 56), (70, 56)), ((56, 56), (70, 56)),
                 {(28, "L"), (40, "R"), (56, "R"), (70, "L")}, ((28, 50), (56, 56)), [], id="I"),
    pytest.param(("10L", "80R", (84, 54), (98, 54)), ((84, 54), (98, 54)),
                 {(10, "L"), (80, "R"), (84, "R"), (98, "L")}, ((10, 50), (84, 54)), [(27, 50), (44, 50), (62, 50)], id="J"),
])
def test_t17_a_no_never_makes_floor_of_a_pair_that_was_not_asked(points, no, ticked, kept, filled):
    nodes = row(*points)
    assert complete(nodes, (), KANNA).open_pairs == ()
    nodes, gaps, still_open, done = after_no(nodes, no)
    assert (marks(nodes), gaps, still_open, done.open_pairs, added(done)) == (ticked, (), (kept,), (kept,), filled)


def test_a_short_pair_the_walker_does_not_link_gets_an_entry_and_no_marks():
    pair = ((40, 50), (55, 57))
    nodes, gaps, still_open, done = after_no(row((25, 50), *pair, (70, 57)), pair)
    assert (marks(nodes), gaps, still_open, done.open_pairs) == (set(), (pair,), (), ())


def test_an_open_pair_under_20_px_is_floor_without_a_question():
    """Known (F1 row 2): the walker links the two whatever `still_open` says."""
    assert complete(row("40L", "59R"), (), KANNA, still_open=flat((40, 59))).open_pairs == ()


# --- F2: points on a floor ------------------------------------------------------------------------------------------


@pytest.mark.parametrize("width, expected", [
    (19, []), (20, [10]), (36, [18]), (37, [12, 24]), (54, [18, 36]), (55, [13, 27, 41]), (90, [18, 36, 54, 72])])
def test_f2_the_fewest_and_most_even_points(width, expected):
    done = complete(row("100L", f"{100 + width}R"), (), KANNA)
    assert added(done) == [(100 + x, 50) for x in expected]


def test_f2_heights_are_the_straight_line_rounded_half_up():
    nodes = [OutlineNode((10, 50), True, True, False, False), OutlineNode((50, 53), True, False, True, False)]
    assert added(complete(nodes, (), KANNA)) == [(23, 51), (36, 52)]
    nodes = [OutlineNode((10, 50), True, True, False, False), OutlineNode((40, 51), True, False, True, False)]
    assert added(complete(nodes, (), KANNA)) == [(25, 51)]


@pytest.mark.parametrize("left, right", [(True, True), (True, False), (False, True)])
def test_f2_a_point_can_fall_when_both_neighbours_can(left, right):
    nodes = [OutlineNode((10, 50), left, True, False, False), OutlineNode((40, 50), right, False, True, False)]
    assert [a.can_fall for a in complete(nodes, (), KANNA).added] == [left and right]


def test_f2_no_point_stands_in_a_ropes_keep_out():
    ropes = [RopeMark(26, 30, 50)]  # keep-out x 20 to 30
    done = complete(row("10L", "40R"), ropes, KANNA)
    assert (added(done), kinds(done)) == ([(19, 50), (31, 50)], [])  # one point, at 22 to 28, would do without the rope


def test_f2_19_px_where_18_does_not_work_out():
    ropes = [RopeMark(25, 30, 50), RopeMark(32, 30, 50)]  # keep-outs x 19 to 29 and 26 to 36: 18 to 37 is 19 px
    done = complete(row("10L", "50R"), ropes, KANNA)
    assert (added(done), kinds(done)) == ([(18, 50), (37, 50)], [])


def test_f2_a_hole_is_noted_and_nothing_is_added():
    ropes = [RopeMark(25, 30, 50), RopeMark(33, 30, 50)]  # 18 to 38 is 20 px
    done = complete(row("10L", "50R"), ropes, KANNA)
    assert (done.added, len(done.platforms), done.open_pairs) == ((), 1, ())
    assert [(n.kind, n.place, n.args) for n in done.notes] == [("hole", (30, 50), ((10, 50), (50, 50)))]


def test_f4_a_point_never_joins_two_floors():
    """The even places 23 and 36 would make the walker cross from 36 to the ledge at (46, 54)."""
    nodes = [*row("10L", "50R"), *row(46, y=54)]
    done = complete(nodes, (), Reach(0, 0))
    assert added(done) == [(24, 50), (39, 50)]
    _, platforms = walker_terrain(nodes, done)
    assert sorted(map(sorted, platforms)) == [[0, 1, 3, 4], [2]]


# --- F0 and F3: ways ------------------------------------------------------------------------------------------------


def test_t9_a_ledge_of_17_px_between_two_floors():
    nodes = [*row("10L", 28, 46, "64R", y=40, can_fall=True), *row("20L", "37R", y=55, can_fall=True),
             *row("10L", 28, 46, "64R", y=70)]
    done = complete(nodes, (), KANNA)
    assert kinds(done) == []
    xs = {x for x, y in added(done) if y == 55}
    assert xs and all(20 + 17 / 3 <= x <= 37 - 17 / 3 for x in xs)
    assert len(leads(walker_terrain(nodes, done)[0], platform_of(done))) == 9


def test_t9_an_end_drawn_2_px_too_far_still_leaves_the_way_on_the_floor():
    nodes = [*row("30L", 47, "64R", y=40), *row(10, 25, 40, y=55)]  # the lower floor really ends at 38
    done = complete(nodes, (), KANNA)
    assert (added(done), kinds(done)) == ([(35, 40), (35, 55)], [])
    nodes = [*row("33L", 47, "64R", y=40), *row(10, 25, 40, y=55)]
    done = complete(nodes, (), KANNA)
    assert added(done) == [(36, 40), (36, 55)]  # 3 px inside both floors as drawn, 2 px inside the real one


def test_t9_steps_side_by_side():
    assert len(complete(row((10, 50), (14, 51), (18, 53)), (), KANNA).platforms) == 1
    assert len(complete(row((10, 50), (14, 53)), (), KANNA).platforms) == 2


def test_t9_a_floor_nothing_reaches_is_not_refused():
    nodes = [*row("10L", 28, "46R", y=60), *row("80L", 98, "116R", y=20)]
    done = complete(nodes, (), KANNA)
    assert (done.added, len(done.platforms)) == ((), 2)


LOWER = (0, 19, 37, 55)  # 9 px beside the points 10, 28 and 46 of the upper floor, so no way of his stands
WIDE = ("0L", "60R")  # a floor with none of his points under the ledges at 20 to 40


def two_floors(upper=("10L", 28, "46R"), lower=LOWER, top=40, bottom=55, can_fall=False):
    return [*row(*upper, y=top, can_fall=can_fall), *row(*lower, y=bottom)]


def test_a_way_stands_at_his_point_on_the_upper_floor_first():
    done = complete(two_floors(), (), KANNA)
    assert added(done) == [(28, 55)]
    done = complete(two_floors(upper=("9L", "28R"), lower=(0, 16, 32, 48)), (), KANNA)
    assert added(done) == [(16, 40)]  # none of the upper ones is 3 px inside, so his point on the lower floor
    links, _ = walker_terrain(nodes := two_floors(), complete(nodes, (), KANNA))
    assert (1, 7, LinkKind.DOWN) in links and (7, 1, LinkKind.UP) in links


def test_a_way_with_no_point_of_his_stands_in_the_middle():
    done = complete(two_floors(upper=("20L", "36R"), lower=(0, 14, 42, 56)), (), KANNA, gaps=())
    assert done.open_pairs == tuple(flat((14, 42), y=55)) and done.added == ()
    done = complete(two_floors(upper=("20L", "37R"), lower=("0L", "56R")), (), KANNA)
    assert {(28, 40), (28, 55)} <= set(added(done))


def test_f0_a_way_that_stands_is_enough():
    assert complete([*row("10L", 28, "46R", y=40), *row("5L", 23, "41R", y=55)], (), KANNA).added == ()
    far = [*row("10L", 28, "46R", y=40), *row("4L", 22, "40R", y=55)]  # 6 px beside each other: no way stands
    assert len(complete(far, (), KANNA).added) == 1


def test_f0_a_way_over_another_platform_is_enough():
    """The two floors lie over each other at x 60 to 80 and are joined over the ledge at the left."""
    nodes = [*row("10L", 28, 46, 64, "80R", y=20, can_fall=True), *row("5L", 23, "40R", y=35, can_fall=True),
             *row("0L", 18, 36, 54, 72, "90R", y=42)]
    done = complete(nodes, (), KANNA)
    assert done.added == ()
    nodes = [n for n in nodes if n.pos[1] != 35]
    assert complete(nodes, (), KANNA).added != ()


def test_f0_looks_at_his_ways_only_so_every_pair_gets_its_own():
    """Three floors that lie over each other in pairs: A over B, B over C and A over C each miss their way."""
    nodes = [*row("10L", "78R", y=20), *row("35L", "60R", y=30), *row("0L", "70R", y=40)]
    done = complete(nodes, (), KANNA)
    where = {}
    for a in done.added:
        where.setdefault(a.pos[0], set()).add(a.pos[1])
    every = {x: ys | {n.pos[1] for n in nodes if n.pos[0] == x} for x, ys in where.items()}
    assert any({20, 30} <= ys for ys in every.values())
    assert any({30, 40} <= ys for ys in every.values())
    assert any({20, 40} <= ys and 30 not in ys for ys in every.values())


def test_a_way_every_38_px():
    def count(last):
        """His points stand every 12 px on both floors, 6 px beside each other, so a way adds one point."""
        upper = row("94L", *range(106, last, 12), f"{last}R", y=40)
        return len(complete([*upper, *row(*range(88, last + 24, 12), y=55)], (), KANNA).added)
    assert [count(last) for last in (106, 130, 142, 166, 178, 202, 214)] == [1, 1, 2, 2, 3, 3, 4]


@pytest.mark.parametrize("height, reach, can_fall, expected", [
    (15, KANNA, False, {"up", "down"}), (23, KANNA, False, {"up", "down"}), (24, KANNA, False, set()),
    (24, KANNA, True, {"down"}), (15, Reach(15, 0), False, {"up"}), (15, Reach(15, 0), True, {"up", "down"}),
    (16, Reach(15, 0), True, {"down"}), (15, Reach(0, 0), False, set()), (15, Reach(0, 0), True, {"down"}),
    (15, Reach(0, 20), False, {"down"})])
def test_f3_the_directions_of_a_height(height, reach, can_fall, expected):
    nodes = two_floors(bottom=40 + height, can_fall=can_fall)
    done = complete(nodes, (), reach)
    assert bool(done.added) is bool(expected)
    got = leads(walker_terrain(nodes, done, reach)[0], platform_of(done))
    assert {name for name, pair in (("down", (0, 1)), ("up", (1, 0))) if pair in got} == expected


def test_t10_another_class_gets_other_ways_on_the_same_outline():
    nodes = [*two_floors(can_fall=True), *row("10L", 28, "46R", y=75, can_fall=True)]
    kanna, jumper, nobody = (complete(nodes, (), reach) for reach in (KANNA, Reach(10, 0), Reach(0, 0)))
    assert jumper == nobody  # 15 and 20 px are out of a 10 px jump's reach: drops only
    assert kanna.platforms == jumper.platforms and kanna == complete(nodes, (), KANNA)
    low = [*row("10L", 28, "46R", y=40), *row(*LOWER, y=49)]
    assert (len(complete(low, (), Reach(10, 0)).added), complete(low, (), Reach(0, 0)).added) == (1, ())


def test_t9_no_way_at_a_portal():
    nodes = two_floors()
    done = complete(nodes, (), KANNA, portals=[(28, 55)])
    assert added(done) and all(abs(x - 28) > 10 for x, _ in added(done))
    assert added(complete(nodes, (), KANNA, portals=[(39, 55)])) == [(28, 55)]  # 11 px beside the way
    assert (28, 55) not in added(complete(nodes, (), KANNA, portals=[(38, 55)]))  # 10 px is too near (H234)
    assert added(complete(nodes, (), KANNA, portals=[(28, 40)])) == [(28, 55)]  # a portal on the upper floor
    done = complete([*row("20L", "36R", y=40), *row(*WIDE, y=55)], (), KANNA, portals=[(28, 55)])
    assert [(n.kind, n.args[2]) for n in done.notes] == [("no_way", "up or down")]
    assert {y for _, y in added(done)} == {55}


@pytest.mark.parametrize("upper, lower, portal", [
    pytest.param(("10L", 28, "46R"), ("0L", "60R"), 20, id="an added point under his"),
    pytest.param(("8L", "46R"), ("0L", 19, 37, "55R"), 28, id="his point under an added one"),
])
def test_no_added_point_starts_a_way_up_beside_a_portal(upper, lower, portal):
    """O1-D2: the farm check refuses a map with such a way, and he could not move the point: it is not his."""
    nodes = two_floors(upper, lower)
    done = complete(nodes, (), KANNA, portals=[(portal, 55)])
    links, walked = walker_terrain(nodes, done)
    every = [n.pos for n in nodes] + added(done)
    assert [every[a] for a, _, kind in links if kind == LinkKind.UP and abs(every[a][0] - portal) <= 10] == []
    assert len(walked) == 2  # both floors can still be walked from end to end


def test_a_floor_with_no_place_away_from_the_portal_gets_a_note():
    done = complete(two_floors(("10L", 20, 30, 40, "50R"), ("0L", "60R")), (), KANNA, portals=[(30, 55)])
    assert [(n.kind, n.args) for n in done.notes if n.kind == "hole"] == [("hole", ((0, 55), (60, 55)))]


def test_t9_no_way_beside_a_rope():
    done = complete([*row("20L", "30R", y=36), *row(*WIDE, y=55)], [RopeMark(26, 36, 55)], KANNA)
    assert [(n.kind, n.place, n.args) for n in done.notes] == [("no_way", (25, 45), ((25, 36), (25, 55), "up or down"))]
    assert {y for _, y in added(done)} == {55}


def test_a_way_keeps_away_from_a_rope_that_passes_between_the_floors():
    """The rope's ends are far above and below, so only the column rule keeps the way away."""
    done = complete(two_floors(), [RopeMark(29, 10, 90)], KANNA)
    assert added(done) and all(abs(x - 28) > 5 for x, _ in added(done))


def test_no_way_through_an_open_question_but_through_an_answered_one():
    nodes = [*row("20L", "36R", y=40), *row(5, 48, y=50), *row("0L", 12, 30, 44, "56R", y=60)]
    pair = ((5, 50), (48, 50))
    done = complete(nodes, (), KANNA)
    assert pair in done.open_pairs and not any(y == 40 for _, y in added(done)) and "no_way" in kinds(done)
    done = complete(nodes, (), KANNA, gaps=[pair])
    assert done.open_pairs == () and (30, 40) in added(done)


def test_a_narrow_overlap_gets_its_way_in_the_middle_and_a_note():
    done = complete([*row("20L", "24R", y=40), *row(*WIDE, y=55)], (), KANNA)
    assert (22, 40) in added(done) and (22, 55) in added(done)
    assert [(n.kind, n.place, n.args) for n in done.notes] == [("tight", (22, 47), ((22, 40), (22, 55)))]


def test_a_single_point_is_used_and_named():
    nodes = [*row(28, y=40), *row(*LOWER, y=55)]
    done = complete(nodes, (), KANNA)
    assert added(done) == [(28, 55)]
    assert [(n.kind, n.place) for n in done.notes] == [("single", (28, 40)), ("tight", (28, 47))]
    assert done.notes[0].text == "This platform has only one point. Put one on each end."


def test_a_way_never_stands_where_the_walker_would_see_another_platform_first():
    """The ledge that ends at x 31 is nearer to a point at 28 than the lower floor is, but its marked end is refused."""
    nodes = [*two_floors(), *row("31L", "36R", y=47)]
    done = complete(nodes, (), KANNA)
    links, _ = walker_terrain(nodes, done)
    assert {(0, 1), (1, 0)} <= leads(links, platform_of(done))
    assert not any(y == 55 and 26 <= x < 31 for x, y in added(done))


def test_a_point_never_hides_a_way_he_made():
    """The ledge at 32 to 38 has room with the full margin at x 35 only. A point at (35, 51) would be the nearest node
    above his (30, 52), on its own floor, and the walker would lose his way up to (30, 40)."""
    nodes = [*row("14L", "30R", y=40), *row("32L", "38R", y=36), OutlineNode((12, 55), False, True, False, False),
             OutlineNode((30, 52), False, False, False, False), OutlineNode((49, 48), False, False, True, False)]
    done = complete(nodes, (), KANNA)
    his = ways_of_his(nodes, done, KANNA)
    assert (5, 0, LinkKind.UP) in his and his <= {(a, platform_of(done)[b], kind) for a, b, kind in walker_terrain(nodes, done)[0]}
    assert [n.kind for n in done.notes] == ["tight"] and {(37, 36), (37, 51)} <= set(added(done))


def test_the_added_points_stand_in_the_order_of_his_platforms_then_by_x():
    nodes = [*row("0L", "60R", y=55), *row("10L", "50R", y=40)]
    done = complete(nodes, (), KANNA)
    keys = [(a.platform, a.pos[0]) for a in done.added]
    assert keys == sorted(keys) and {0, 1} == {k for k, _ in keys}
    assert complete(nodes[::-1], (), KANNA).platforms == ((1, 0), (3, 2))


def test_an_empty_map():
    assert complete([], (), KANNA) == outline.Completion((), (), (), ())


# --- T7: random maps with known ground ------------------------------------------------------------------------------


class Ground:
    """One floor as it really is: from x `a` to `b`, `rise` px lower at `b` than at `a`."""
    def __init__(self, a, b, y, rise=0):
        self.a, self.b, self.y0, self.rise = a, b, y, rise

    def y(self, x):
        return round(self.y0 + self.rise * (x - self.a) / (self.b - self.a))


def random_ground(rng):
    floors, y = [], 110
    floors += [Ground(8, 90, y), Ground(rng.randint(94, 112), 190, y)] if rng.random() < 0.3 else [Ground(8, 190, y)]
    for _ in range(rng.randint(1, 4)):
        y -= rng.randint(14, 26)
        x = rng.randint(5, 40)
        while x < 170 and rng.random() < 0.85:
            end = min(x + rng.randint(4, 110), 195)
            rise = rng.randint(-5, 5) if end - x > 30 and rng.random() < 0.3 else 0
            floors.append(Ground(x, end, y + rng.choice((0, 0, 1)), rise))
            x = end + rng.randint(3, 50)
    ropes = []
    for floor in floors:
        if rng.random() < 0.3 and floor.b - floor.a > 30:
            x = rng.randint(floor.a + 5, floor.b - 5)
            below = [f.y(x) for f in floors if f.a <= x <= f.b and f.y(x) > floor.y(x) + 8]
            if below:
                ropes.append(RopeMark(x, floor.y(x), min(below)))
    return floors, ropes


def outlined(floors, ropes, style, rng):
    """The map as a person outlines it, and the floor each node belongs to."""
    nodes, owner = [], []
    for k, floor in enumerate(floors):
        inset = 1 if floor.b - floor.a >= 6 else 0
        inside = [x for x in range(floor.a + inset, floor.b - inset + 1) if near_rope_end((x, floor.y(x)), ropes) is None]
        if not inside:
            continue
        if floor.b - floor.a < 20 and rng.random() < 0.3:
            xs = [min(inside, key=lambda x: abs(x - (floor.a + floor.b) / 2))]
        else:
            xs = sorted({inside[0], inside[-1], *(rng.choice(inside) for _ in range(rng.choice((0, 0, 1, 2))))})
        for x in xs:
            def ticked(end):
                return end and (style == "all" or style == "half" and rng.random() < 0.5)
            nodes.append(OutlineNode((x, floor.y(x)), k > 0 and rng.random() < 0.8, ticked(x == xs[0]), ticked(x == xs[-1]),
                                     rng.random() < 0.5))
            owner.append(k)
    return nodes, owner


def answer_everything(nodes, owner, floors, rng, seen):
    """A person who knows the ground answers every question, and says "No" on short gaps of which he notices some, in
    random order. After every "No" the other questions are still there."""
    gaps, still_open, ticked_by_hand = (), (), marks_of(nodes)
    short = [pair for pair in level_pairs(nodes, owner) if rng.random() < 0.5]
    while True:
        rows = outline._find_rows(nodes, RowRule(), gaps, still_open)
        at = {n.pos: i for i, n in enumerate(nodes)}
        for a, b in rows.floors:
            if owner[a] != owner[b] and nodes[b].pos[0] - nodes[a].pos[0] > WALK_LINK_PX:
                alone = owner.count(owner[a]) == owner.count(owner[b]) == 1
                assert alone and {(a, "L"), (b, "R")} <= ticked_by_hand, (nodes[a], nodes[b])
                seen["row 3 on two marks of the drawing"] += 1
        todo = [(p, "open") for p in rows.open_pairs]
        todo += [(p, "short") for p in short if (at[p[0]], at[p[1]]) in rows.floors]
        if not todo:
            return nodes, gaps, still_open, rows
        pair, kind = rng.choice(todo)
        a, b = at[pair[0]], at[pair[1]]
        if owner[a] != owner[b]:
            before = rows.open_pairs
            nodes, gaps, still_open = answer_no(nodes, pair, gaps, still_open)
            after = set(outline._find_rows(nodes, RowRule(), gaps, still_open).open_pairs)
            lost = {p for p in before if p != pair and (nodes[at[p[0]]].right_end or nodes[at[p[1]]].left_end)}
            fresh = after - set(before)  # pairs not asked before that the new marks would make floor
            assert after - fresh == set(before) - {pair} - lost and fresh <= set(still_open)
            assert not lost or kind == "short"
        else:
            still_open = tuple(p for p in still_open if p != pair)
            floor = floors[owner[a]]
            (ax, _), (bx, _) = pair
            parts = -(-(bx - ax) // 18)
            xs = [ax + (bx - ax) * j // parts for j in range(1, parts)]
            nodes = [*nodes, *(OutlineNode((x, floor.y(x)), nodes[a].can_fall and nodes[b].can_fall, False, False, False)
                               for x in xs)]
            owner += [owner[a]] * len(xs)


def marks_of(nodes):
    return {(i, side) for i, n in enumerate(nodes) for side, on in (("L", n.left_end), ("R", n.right_end)) if on}


def level_pairs(nodes, owner):
    """The short gaps: neighbours on two floors that the walker would link."""
    floors = outline._find_rows(nodes, RowRule(), (), ()).floors
    return [(nodes[a].pos, nodes[b].pos) for a, b in floors if owner[a] != owner[b]
            and nodes[b].pos[0] - nodes[a].pos[0] <= WALK_LINK_PX]


def check_a_random_map(seed, style, seen):
    rng = random.Random(seed)
    floors, ropes = random_ground(rng)
    nodes, owner = outlined(floors, ropes, style, rng)
    if not nodes:
        return
    reach = rng.choice((KANNA, KANNA, Reach(12, 0)))
    if rng.random() < 0.8:
        nodes, gaps, still_open, rows = answer_everything(nodes, owner, floors, rng, seen)
    else:
        gaps, still_open, rows = (), (), outline._find_rows(nodes, RowRule(), (), ())
    seen["maps"] += 1
    done = complete(nodes, ropes, reach, gaps=gaps, still_open=still_open)
    if seed % 5 == 0:
        assert done == complete(nodes, ropes, reach, gaps=gaps, still_open=still_open)
    assert sorted(i for members in done.platforms for i in members) == list(range(len(nodes)))

    mixed = [(nodes[a].pos[0], nodes[b].pos[0], done_platform) for a, b in rows.floors if owner[a] != owner[b]
             for done_platform, members in enumerate(done.platforms) if a in members]
    for left, right, _ in mixed:
        seen["short gap nobody marked"] += right - left <= WALK_LINK_PX
    for a in done.added:
        seen["added"] += 1
        assert near_rope_end(a.pos, ropes) is None
        own = {owner[i] for i in done.platforms[a.platform]}
        if not any(floors[k].a <= a.pos[0] <= floors[k].b and abs(floors[k].y(a.pos[0]) - a.pos[1]) <= 1 for k in own):
            assert any(left < a.pos[0] < right and k == a.platform for left, right, k in mixed), (seed, style, a)
            seen["in the air inside a known case"] += 1
    joined = {done_platform for _, _, done_platform in mixed}
    for k, members in enumerate(done.platforms):
        assert len({owner[i] for i in members}) == 1 or k in joined, (seed, style)

    links, walked = walker_terrain(nodes, done, reach)
    where = platform_of(done)
    assert all(len({where[i] for i in platform}) == 1 for platform in walked), (seed, style, "joined")
    holes = {n.args for n in done.notes if n.kind == "hole"}
    seen["holes"] += len(holes)
    assert len(walked) == len(done.platforms) or holes, (seed, style, "a floor is not whole")
    assert ways_of_his(nodes, done, reach) <= {(a, where[b], kind) for a, b, kind in links}, (seed, style, "a way went away")
    after = leads(links, where)
    refused = {(where_at(done, nodes, n.args[0]), where_at(done, nodes, n.args[1])) for n in done.notes if n.kind == "no_way"}
    seen["no_way"] += len(refused)
    if not holes:
        for upper, lower, up in overlaps_inside(nodes, done, reach):
            if (upper, lower) not in refused:
                assert ((lower, upper) if up else (upper, lower)) in after, (seed, style, upper, lower, up)


def heights(nodes, done, platform):
    """x -> height of a platform, along the filled points."""
    points = sorted({nodes[i].pos for i in done.platforms[platform]} | {a.pos for a in done.added if a.platform == platform})
    out = dict(points)
    for (ax, ay), (bx, by) in pairwise(points):
        for x in range(ax + 1, bx):
            out[x] = ay + (by - ay) * (x - ax) / (bx - ax)
    return out


def ways_of_his(nodes, done, reach):
    """(node, platform it leads to, up or down) without the added points; a drop through a floor that is only not filled
    yet is no way."""
    where, rows = platform_of(done), {k: heights(nodes, done, k) for k in range(len(done.platforms))}
    out = set()
    for a, b, kind in walker_terrain(nodes, replace(done, added=()), reach)[0]:
        if kind in (LinkKind.UP, LinkKind.DOWN):
            x, y = nodes[a].pos
            low, high = sorted((y, nodes[b].pos[1]))
            if not any(low < row_.get(x, low) < high for k, row_ in rows.items() if k not in (where[a], where[b])):
                out.add((a, where[b], kind))
    return out


def where_at(done, nodes, pos):
    found = [k for k in range(len(done.platforms)) if abs(heights(nodes, done, k).get(pos[0], -99) - pos[1]) <= 1]
    assert len(found) == 1
    return found[0]


def overlaps_inside(nodes, done, reach):
    """Pairs of platforms with nothing between them that the class can cross up (or down by teleport)."""
    rows = {k: heights(nodes, done, k) for k in range(len(done.platforms))}
    out = set()
    for x in {x for row_ in rows.values() for x in row_}:
        stack = sorted((row_[x], k) for k, row_ in rows.items() if x in row_)
        for (top, upper), (bottom, lower) in pairwise(stack):
            if 1 < bottom - top <= reach.up_px - 1:
                out.add((upper, lower, True))
            if 1 < bottom - top <= reach.down_px - 1:
                out.add((upper, lower, False))
    return out


SEEDS = {"all": range(300), "half": range(300, 900), "none": range(900, 1500)}  # end marks ticked: all, half of them, none


@pytest.mark.slow
@pytest.mark.parametrize("style", SEEDS)
def test_t7_random_maps(style):
    seen = Counter()
    for seed in SEEDS[style]:
        check_a_random_map(seed, style, seen)
    print(style, dict(seen))
    assert seen["maps"] >= 0.98 * len(SEEDS[style]) and seen["added"] > 100
