"""Tests of the route view's pure model (route view plan task RV-6, tests 1-11; contract V5).

The hand-written run `G` and the folder helpers are in `view_runs.py`. Test 1 holds the plan's golden text: every line
that comes from the model's own rules is written by hand from V5; the lines that come from `rg.path` and `rg.cost_to`
(the planned line's `start ... route ...`) were written in after one run, checked against `preview()` (the test also
asserts them against labels computed from `preview(...)` directly) and are not regenerated.
"""

import dataclasses
import time
from datetime import datetime
from types import SimpleNamespace

import pytest
from returns.pipeline import is_successful
from returns.result import Failure
from view_runs import (
    FF2, G, G_PARAMS, GIT_HEAD, REPO_ROOT, default_header, event_lines, make_folder, make_legs_folder,
    make_outline_run, ns,
)

from src.classes.classes import Kanna
from src.input.protocol import Key
from src.route.params import MovementParams
from src.route.planner import Move, MoveKind
from src.route.route_preview import preview
from src.route.session import _load_route
from src.route.step_log import STEPS_FILE, StepEvent, header_line, read_run
from src.route_view import model as model_words
from src.route_view.model import (
    FRAME_INDEX, FRAMES_DIR, WARN_CODE, WARN_MAP, RunModel, hop_route, load_folder, read_frame_index, render_text,
    route_changed,
)


def _load(folder, git_head=GIT_HEAD):
    result = load_folder(folder, repo_root=REPO_ROOT, current_git_head=git_head)
    assert is_successful(result), result
    return result.unwrap()


@pytest.fixture
def model(tmp_path):
    return _load(make_folder(tmp_path))


def _node(model, pos):
    return next(n for n in model.rg.graph.nodes if n.minimap_position == pos)


def _lines(model, k):
    """`render_text` of step k as a list of lines, without the `nodes:` line (test 3 checks it once)."""
    return [line for line in render_text(model, model.step(k)).split("\n") if not line.startswith("nodes: ")]


T1_PANEL = [
    "Target  #6 (101, 24)",
    "Position (49, 28), on #5",
    "Route   you -> o7 -> o8 -> #6   5.2 s",
    "Hops",
    "  1 teleport right   Right+E   SENT",
    "  2 walk right 1.4 s   hold Right",
    "  3 teleport right   Right+E",
    "  4 walk right 0.4 s   hold Right",
]

GOLDEN = {
    1: ["title: planned lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 49,28", "aim: 68,27",
        "route: 49,28 68,27 79,24 98,24 101,24", "recent: none", *T1_PANEL,
        "why: 00:00.100 plan: teleport right toward o7 (aim x 68)", "frame: none"],
    3: ["title: settled lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 68,27", "aim: 68,27",
        "route: 49,28 68,27 79,24 98,24 101,24", "recent: none",
        "Target  #6 (101, 24)", "Position (68, 27), on o7", *T1_PANEL[2:],
        "why: 00:00.900 settled (68, 27): on the aim; plan again from there", "frame: none"],
    6: ["title: settled lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 80,24", "aim: 79,24",
        "route: 68,27 79,24 98,24 101,24", "recent: 49,28>68,27",
        "Target  #6 (101, 24)", "Position (80, 24), on o8", "Route   you -> o8 -> #6   4.4 s", "Hops",
        "  1 walk right 1.4 s   hold Right   SENT", "  2 teleport right   Right+E", "  3 walk right 0.4 s   hold Right",
        "why: 00:02.600 settled (80, 24): 1 px past the aim; plan again from there", "frame: none"],
    7: ["title: planned lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 80,24", "aim: 99,24",
        "route: 80,24 99,24", "recent: 49,28>68,27 68,27>80,24",
        "Target  #6 (101, 24)", "Position (80, 24), on o8", "Route   you -> #6   3.4 s", "Hops",
        "  1 walk right 2.6 s   hold Right   SENT",
        "why: 00:02.650 plan: walk right 2.6 s toward #6 (aim x 99)", "frame: none"],
    12: ["title: no character lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 80,24", "aim: 99,24",
         "route: 80,24 99,24", "recent: 49,28>68,27 68,27>80,24",
         "Target  #6 (101, 24)", "Position (80, 24), on o8", "Route   you -> #6   3.4 s", "Hops",
         "  1 walk right 2.6 s   hold Right   SENT",
         "why: 00:05.100 no character on the minimap (miss) x3", "frame: none"],
    14: ["title: cannot plan lap 0 leg 5 -> #6", "warnings: none", "target: #6", "character: 86,37", "aim: none",
         "route: none", "recent: 49,28>68,27 68,27>80,24",
         "Target  #6 (101, 24)", "Position (86, 37), off the graph",
         "why: 00:05.200 cannot plan from (86, 37): off-graph: (86, 37)", "frame: none"],
    17: ["title: planned lap 0 leg 6 -> #7", "warnings: none", "target: #7", "character: 101,24", "aim: 105,24",
         "route: 101,24 105,24 105,42", "recent: 49,28>68,27 68,27>80,24",
         "Target  #7 (105, 42)", "Position (101, 24), on #6", "Route   you -> #7   1.1 s", "Hops",
         "  1 walk right 0.5 s   hold Right   SENT", "  2 teleport down   Down+E",
         "why: 00:06.200 plan: walk right 0.5 s toward #7 (aim x 105)", "frame: none"],
    20: ["title: planned lap 0 leg 6 -> #7", "warnings: none", "target: #7", "character: 105,24", "aim: 105,42",
         "route: 105,24 105,42", "recent: 49,28>68,27 68,27>80,24 101,24>105,24",
         "Target  #7 (105, 42)", "Position (105, 24), on #6-o10", "Route   you -> #7   0.5 s", "Hops",
         "  1 drop   Down+Alt   SENT",
         "why: 00:07.000 plan: drop toward #7 (aim x 105)", "frame: none"],
    25: ["title: ended lap 0 leg 6 -> #7", "warnings: none", "target: #7", "character: 105,42", "aim: none",
         "route: none", "recent: 49,28>68,27 68,27>80,24 101,24>105,24 105,24>105,42",
         "Target  #7 (105, 42)", "Position (105, 42), on #7",
         "why: 00:08.000 run ended: max_laps (exit code 0)", "frame: none"],
}

# H87 (ROPE T1): G is a run saved before the change, and its step 20 logged a drop at (105, 24). The planner now always
# teleports down there (one option, where it had a coin flip of drop and teleport down), so the viewer, which plans again
# with the current planner, shows the logged drop as a changed route (the `route changed` line at index 23). Before H87
# that line was not there and the last six entries of LAST_LINE were one lower. (ROPE146R m-5: Task 7 decides what a
# replay of an old run should say.)
WHY_G = [
    "00:00.000 lap 0 leg 5: target #6 (101, 24)",
    "00:00.100 at (49, 28) on #5; start #5 (5.17 s); route #5 o7 o8 o9 #6",
    "00:00.100 plan: teleport right toward o7 (aim x 68)",
    "00:00.331 sent: Right down, E down +31 ms, E up +112 ms, Right up +140 ms (waited 228 ms)",
    "00:00.900 settled (68, 27): on the aim; plan again from there",
    "00:00.950 at (68, 27) on o7; start o7 (4.38 s); route o7 o8 o9 #6",
    "00:00.950 plan: walk right 1.4 s toward o8 (aim x 79)",
    "00:01.160 sent: Right down, Right up +1375 ms (waited 205 ms)",
    "00:02.600 settled (80, 24): 1 px past the aim; plan again from there",
    ("00:02.650 route changed: expected next teleport right toward #6, now walk right 2.6 s toward #6 "
     "(landed 1 px past)"),
    "00:02.650 at (80, 24) on o8; start o8 (2.75 s); route o8 o9 #6",
    "00:02.650 plan: walk right 2.6 s toward #6 (aim x 99)",
    "00:02.850 sent: Right down, Right up +2625 ms (waited 190 ms)",
    "00:04.900 did not settle within 2 s",
    "00:05.100 no character on the minimap (miss) x3",
    "00:05.150 no new frame yet",
    "00:05.200 cannot plan from (86, 37): off-graph: (86, 37)",
    "00:06.000 leg ended: timed_out (3 misses, 1 off-graph, 0 stalls)",
    "00:06.100 lap 0 leg 6: target #7 (105, 42)",
    "00:06.200 at (101, 24) on #6; start #6 (1.05 s); route #6 #7",
    "00:06.200 plan: walk right 0.5 s toward #7 (aim x 105)",
    "00:06.400 sent: Right down, Right up +500 ms (waited 196 ms)",
    "00:06.950 settled (105, 24): on the aim; plan again from there",
    "00:07.000 route changed: expected next teleport down toward #7, now drop toward #7 (on the aim)",
    "00:07.000 at (105, 24) on #6-o10; start #6 (1.55 s; via o10 1.55 s); route #6 #7",
    "00:07.000 plan: drop toward #7 (aim x 105)",
    "00:07.100 sent: Down down, Alt down +30 ms, Alt up +110 ms, Down up +135 ms (waited 148 ms)",
    "00:07.600 settled (105, 42): on the aim; plan again from there",
    "00:07.650 reached #7",
    "00:07.650 leg ended: reached (0 misses, 0 off-graph, 0 stalls)",
    "00:08.000 run ended: max_laps (exit code 0)",
]

# the index into WHY_G of each step's last line
LAST_LINE = [0, 2, 3, 4, 6, 7, 8, 11, 12, 13, 14, 14, 14, 15, 16, 17, 18, 20, 21, 22, 25, 26, 27, 28, 29, 30]


# 1 ---------------------------------------------------------------------------------------------------------------


@pytest.mark.parametrize("k", sorted(GOLDEN))
def test_1_golden_text(model, k):
    assert _lines(model, k) == GOLDEN[k]


def test_1_the_route_changed_line_opens_step_7(model):
    assert model.why[model.step(7).why_line - 2] == WHY_G[9]
    assert WHY_G[9].startswith("00:02.650 route changed: expected next teleport right toward #6, now walk right 2.6 s "
                               "toward #6 (landed 1 px past)")


@pytest.mark.parametrize("k, pos, target", [(1, (49, 28), (101, 24)), (4, (68, 27), (101, 24)),
                                            (7, (80, 24), (101, 24)), (17, (101, 24), (105, 42)),
                                            (20, (105, 24), (105, 42))])
def test_1_the_start_and_route_parts_agree_with_preview(model, k, pos, target):
    pv = preview(model.rg, pos, _node(model, target)).unwrap()
    costs = {s.node.minimap_position: s.cost_s for s in pv.starts}
    start = pv.start.minimap_position
    via = "".join(f"; via {model.label(p)} {c:.2f} s" for p, c in costs.items() if p != start)
    route = " ".join(model.label(n.minimap_position) for n in pv.path)
    suffix = f"; start {model.label(start)} ({costs[start]:.2f} s{via}); route {route}"
    assert model.why[model.step(k).why_line - 1].endswith(suffix)


# 2 ---------------------------------------------------------------------------------------------------------------


def test_2_the_why_lines_of_g_in_full(model):
    assert model.why == WHY_G
    assert [model.step(k).why_line for k in range(len(G))] == LAST_LINE


def test_2_a_repeated_read_failed_line_is_one_line_for_all_its_steps(model):
    assert model.step(10).why_line == model.step(11).why_line == model.step(12).why_line
    assert model.step(13).why_line == model.step(12).why_line + 1


def test_2_stall_send_failed_and_stop_lines(tmp_path):
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("stall", 2.0, None), ("stall", 3.0, 1.2345),
              ("sent", 4.0, "LINK_LOST", None, None, ()), ("sent", 4.5, "ok", None, None, ()),
              ("settled", 5.0, (49, 28), True), ("settled", 6.0, None, True), ("no_plan", 7.0, (1, 2), "boom")]
    model = _load(make_folder(tmp_path, events))
    assert model.why[1:] == [
        "00:01.000 no progress for 10 s (no plan yet): stall counted",
        "00:02.000 no progress for 10 s (best cost to go 1.23 s): stall counted",
        "00:03.000 send failed: LINK_LOST",
        "00:03.500 sent: no key changes",
        "00:04.000 settled (49, 28); plan again from there (stop requested)",
        "00:05.000 did not settle within 2 s (stop requested)",
        "00:06.000 cannot plan from (1, 2): boom",
    ]


def test_2_a_leg_that_ends_on_bad_pictures_says_so(tmp_path):
    """BADPIC240-U3: `leg_end bad_minimap` (the walker's end of the leg that stops the run, H152) has its own line, with
    the leg's counts as the other leg-end lines; the run's `end` line after it keeps the reason's own name."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("read_failed", 2.0, "stale"),
              ("leg_end", 11.0, "bad_minimap", 0, 0, 0), ("end", 11.0, "bad_minimap", 12)]
    model = _load(make_folder(tmp_path, events))
    assert model.why[-2:] == [
        "00:10.000 leg ended: the minimap picture was bad for 10 s in a row; the run stops (0 misses, 0 off-graph, "
        "0 stalls)",
        "00:10.000 run ended: bad_minimap (exit code 12)",
    ]
    assert model.ended and model.end_reason == "bad_minimap"


def test_2_a_run_that_ends_with_the_capture_down_says_so(tmp_path):
    """H156: the leg ends `bad_minimap` as before (the walker's own words), and the run's end line names the capture's
    reason in plain words, with the exit code."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("read_failed", 2.0, "stale"),
              ("leg_end", 11.0, "bad_minimap", 0, 0, 0), ("end", 11.0, "capture_broken", 12)]
    model = _load(make_folder(tmp_path, events))
    assert model.why[-2:] == [
        "00:10.000 leg ended: the minimap picture was bad for 10 s in a row; the run stops (0 misses, 0 off-graph, "
        "0 stalls)",
        "00:10.000 run ended: capture_broken (exit code 12): Helix's screen capture stopped working and starting it "
        "again kept failing, so the run stopped",
    ]
    assert model.ended and model.end_reason == "capture_broken"


def test_a_size_read_says_the_picture_changed_size(tmp_path):
    """STATUS262-T1, m-b: a read that failed because the picture is another size than at the start has its own words, not
    "no character on the minimap (size)"; a repeat collapses into the one line with "x2", as the other reasons do."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("read_failed", 2.0, "size"), ("read_failed", 3.0, "size")]
    model = _load(make_folder(tmp_path, events))
    assert model.why[-1] == "00:02.000 the minimap picture is not the size it was at the start x2"
    assert not any("no character on the minimap (size)" in line for line in model.why)


def test_the_models_size_word_is_the_position_sources():
    """The model may not import `src.route.position` (5.8), so it keeps its own copy of the word; this test may."""
    from src.route import position
    from src.route_view import model as model_module
    assert model_module._SIZE_WHY == position.SIZE_CHANGED


def test_2_times_from_one_hour_have_hours(tmp_path):
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("reached", 3601.5, (101, 24)), ("end", 3725.25, None, None)]
    model = _load(make_folder(tmp_path, events))
    assert model.why[1:] == ["1:00:00.500 reached #6", "1:02:04.250 run ended: no reason"]


def test_2_the_headers_settle_and_stall_values_are_the_ones_in_the_lines(tmp_path):
    params = {**dataclasses.asdict(MovementParams()), "settle_timeout_s": 3.5, "stall_s": 7.25}
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("stall", 2.0, None), ("settled", 3.0, None, False)]
    folder = make_folder(tmp_path, events, default_header(params=params))
    assert _load(folder).why[1:] == ["00:01.000 no progress for 7.25 s (no plan yet): stall counted",
                                     "00:02.000 did not settle within 3.5 s"]


def test_why_time_of_day_from_wall_ns(tmp_path):
    # The header's wall_ns is the wall clock at perf_ns, so an event at t_ns is at wall_ns + (t_ns - perf_ns) (spec 5.10).
    wall, perf = 1_761_900_000_000_000_000, 5_000_000_000
    events = [("leg", 5.0, 0, 5, (49, 28), (101, 24)), ("reached", 66.234, (101, 24))]
    model = _load(make_folder(tmp_path, events, default_header(wall_ns=wall, perf_ns=perf)))
    at = wall + 61_234_000_000  # the reached event: t_ns = perf_ns + 61.234 s
    stamp = datetime.fromtimestamp(at // 1_000_000_000).strftime("%H:%M:%S") + f".{at // 1_000_000 % 1000:03d}"
    assert model.why[1] == f"{stamp} reached #6"


def test_why_elapsed_without_wall_ns(tmp_path):
    # A sim header has no wall_ns: its why lines keep the elapsed form from the first event.
    events = [("leg", 5.0, 0, 5, (49, 28), (101, 24)), ("reached", 66.234, (101, 24))]
    model = _load(make_folder(tmp_path, events, default_header(source="sim", wall_ns=None, perf_ns=None)))
    assert model.why[1] == "01:01.234 reached #6"


# 3 ---------------------------------------------------------------------------------------------------------------


def test_3_nodes_and_targets(model):
    blue = [("#1", (113, 60)), ("#2", (82, 60)), ("#3", (48, 61)), ("#4", (58, 46)), ("#5", (49, 28)),
            ("#6", (101, 24)), ("#7", (105, 42))]
    assert [(m.label, m.pos) for m in model.nodes[:7]] == blue and all(m.blue for m in model.nodes[:7])
    assert [m.label for m in model.nodes[7:]] == [f"o{i}" for i in range(1, 15)]
    assert not any(m.blue for m in model.nodes[7:])
    positions = {m.label: m.pos for m in model.nodes}
    assert positions["o1"] == (65, 60) and positions["o7"] == (66, 28) and positions["o14"] == (105, 60)
    assert model.minimap_size == (162, 82) and model.warnings == ()
    assert [model.step(k).target.label for k in range(26)] == ["#6"] * 16 + ["#7"] * 10
    nodes_line = render_text(model, model.step(1)).split("\n")[2]
    assert nodes_line.startswith("nodes: #1@113,60 #2@82,60 #3@48,61 #4@58,46 #5@49,28 #6@101,24 #7@105,42 o1@65,60")


def test_3_a_target_with_no_node_is_named_by_its_position(tmp_path):
    events = [("leg", 1.0, 0, 5, (49, 28), (7, 7)), ("planned", 1.1, (49, 28), "walk", "RIGHT", 500.0, 1.0, None)]
    model = _load(make_folder(tmp_path, events))
    assert model.step(0).target.label == "(7, 7)" and model.step(0).target.blue is False
    assert model.why[0] == "00:00.000 lap 0 leg 5: target (7, 7)"
    assert model.why[1] == "00:00.100 at (49, 28): target (7, 7) is not on this map"
    assert model.why[2] == "00:00.100 plan: walk right 0.5 s"
    assert model.step(1).panel[0] == "Target  (7, 7)"


def test_3_a_position_beyond_a_platform_end_is_left_of_the_right_end_and_right_of_the_left_end(tmp_path):
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("settled", 2.0, (38, 28), False),
              ("settled", 3.0, (140, 60), False)]
    model = _load(make_folder(tmp_path, events))
    assert model.step(1).panel[1] == "Position (38, 28), left of o6"
    assert model.step(2).panel[1] == "Position (140, 60), right of o3"


def test_3_recent_keeps_the_last_five_finished_moves(tmp_path):
    xs = [50, 52, 54, 56, 58, 60, 62]  # seven moves on one platform: the pair is (planned pos, settled pos)
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24))]
    for n, x in enumerate(xs):
        events += [("planned", 2.0 + n, (x, 28), "walk", "RIGHT", 100.0, 4.0, (x + 1, 28)),
                   ("settled", 2.5 + n, (x + 1, 28), False)]
    events.append(("planned", 10.0, (63, 28), "walk", "RIGHT", 100.0, 4.0, (64, 28)))
    model = _load(make_folder(tmp_path, events))
    assert model.step(len(events) - 1).recent == tuple(((x, 28), (x + 1, 28)) for x in xs[2:])
    assert len(model.step(len(events) - 2).recent) == 5


# 4 ---------------------------------------------------------------------------------------------------------------


def _open_live(folder):
    run = read_run(folder).unwrap()
    live = RunModel.open(folder, run.header, run.origin, repo_root=REPO_ROOT, current_git_head=GIT_HEAD)
    return live, run.events


def test_4_incremental_equals_whole(tmp_path):
    folder = make_folder(tmp_path)
    whole = _load(folder)
    live, events = _open_live(folder)
    live.extend(events[0:10])
    live.extend(events[10:12])
    live.extend(events[12:26])
    assert live.why == whole.why and live.ended and live.end_reason == "max_laps"
    for k in range(len(G)):
        assert render_text(live, live.step(k)) == render_text(whole, whole.step(k)), k


def test_4_extending_with_the_third_repeat_replaces_the_line_in_place(tmp_path):
    live, events = _open_live(make_folder(tmp_path))
    live.extend(events[0:12])
    count = len(live.why)
    assert live.why[-1] == "00:05.050 no character on the minimap (miss) x2"
    live.extend(events[12:13])
    assert len(live.why) == count and live.why[-1] == "00:05.100 no character on the minimap (miss) x3"
    assert not live.ended


def test_4_an_event_the_model_cannot_read_leaves_it_as_it_was(tmp_path):
    """RT-ADJ-2 [review]: `extend` appended the event before its handler ran, so one handler error left `events` one
    longer than the slots; the live follower keeps the model and retries, and every later `step` raised IndexError."""
    folder = make_folder(tmp_path)
    live, events = _open_live(folder)
    unreadable = [StepEvent("stall", ns(50.0), {"best_cost_s": "x"}), StepEvent("stall", ns(60.0), {"best_cost_s": "x"})]
    with pytest.raises(ValueError):
        live.extend(unreadable[:1])  # first of the run: it must not become the run's time zero either
    live.extend(events[:3])
    last = render_text(live, live.step(2))
    why = list(live.why)
    for _ in range(2):  # the follower's retry hits the same error again
        with pytest.raises(ValueError):
            live.extend(unreadable[1:])
        assert render_text(live, live.step(len(live.events) - 1)) == last  # IndexError before the fix
        assert len(live.events) == 3 and live.why == why
    live.extend(events[3:])
    whole = _load(folder)
    assert live.why == whole.why and live.ended
    for k in range(len(G)):
        assert render_text(live, live.step(k)) == render_text(whole, whole.step(k)), k


def _handler_state(live):
    """Every field the `leg` and `no_plan` handlers write, plus the bookkeeping `extend` restores on a rejection."""
    return (len(live.events), list(live.why), dict(live._legs), list(live._leg_idx), live._lap, live._leg, live._target,
            live._character, live._plan, list(live._since), live._t0, live._last_t, len(live._slots))


def test_4_a_rejected_leg_or_no_plan_changes_no_handler_state(tmp_path):
    """RT-ADJ-F3 (RT-ADJ-R m1): `_on_leg` and `_on_no_plan` wrote the state before a statement that can raise, so a
    rejected event reset the plan in force, and a `leg` with `to: null` also indexed itself in `_legs` and `_leg_idx`
    though it was never added. Each handler now builds what can raise before its first write."""
    folder = make_folder(tmp_path)
    live, events = _open_live(folder)
    live.extend(events[:8])  # ends on a planned event: a plan is in force and one leg is known
    assert live._plan == 7 and live._leg_idx == [0]
    before = _handler_state(live)
    rejected = [
        StepEvent("leg", ns(9.0), {"lap": 0, "leg": 9, "to": None}),  # TypeError at the label
        StepEvent("leg", ns(9.0), {"lap": [1], "leg": 2, "to": (105, 42)}),  # TypeError at the unhashable lap
        StepEvent("no_plan", ns(9.0), {"pos": None, "why": "off-graph"}),  # TypeError in the why line
    ]
    for event in rejected:
        with pytest.raises(TypeError):
            live.extend([event])
        assert _handler_state(live) == before
    assert live.find_leg(0, 9) is None
    live.extend(events[8:])  # the next good event takes the index it would have had
    whole = _load(folder)
    assert live.why == whole.why and live._leg_idx == whole._leg_idx and live._legs == whole._legs


# 5 ---------------------------------------------------------------------------------------------------------------


def test_5_a_changed_map_warns_and_still_draws(tmp_path):
    folder = make_folder(tmp_path)
    data = (folder / "map.csv").read_bytes()
    (folder / "map.csv").write_bytes(data.replace(b"minimap_size=162,82", b"minimap_size=162,83"))
    model = _load(folder)
    assert model.warnings == (WARN_MAP,)
    assert len(model.nodes) == 21 and model.rg is not None


def test_5_a_changed_code_warns_unless_a_head_is_missing(tmp_path):
    folder = make_folder(tmp_path)
    assert _load(folder, git_head="b" * 40).warnings == (WARN_CODE,)
    assert _load(folder, git_head=None).warnings == ()
    (folder / STEPS_FILE).write_bytes(header_line(default_header(git_head=None)).unwrap() + b"".join(event_lines(G)))
    assert _load(folder, git_head="b" * 40).warnings == ()


def test_5_both_warnings_come_in_order(tmp_path):
    folder = make_folder(tmp_path)
    (folder / "map.csv").write_bytes(b"# minimap_size=1,1\n" + (folder / "map.csv").read_bytes())
    assert _load(folder, git_head="b" * 40).warnings == (WARN_MAP, WARN_CODE)


def test_5_a_deleted_map_gives_one_warning_and_no_route(tmp_path):
    folder = make_folder(tmp_path)
    (folder / "map.csv").unlink()
    model = _load(folder)
    assert len(model.warnings) == 1 and model.warnings[0].startswith("route not shown:")
    assert "map.csv" in model.warnings[0]
    assert model.nodes == () and model.rg is None and model.minimap_size is None
    for k in range(len(G)):
        assert render_text(model, model.step(k))
    assert "00:00.100 at (49, 28): route not shown" in model.why
    view = model.step(1)
    assert view.hops[0].sent and view.aim is None and view.route == ()


def test_5_an_unknown_class_and_a_bad_params_key_give_a_warning_not_a_traceback(tmp_path):
    folder = make_folder(tmp_path)
    (folder / STEPS_FILE).write_bytes(
        header_line(default_header(character="nobody")).unwrap() + b"".join(event_lines(G)))
    model = _load(folder)
    assert model.warnings == ("route not shown: unknown class nobody",) and model.nodes == ()
    assert model.minimap_size == (162, 82)
    params = {**dataclasses.asdict(MovementParams()), "bogus": 1}
    (folder / STEPS_FILE).write_bytes(header_line(default_header(params=params)).unwrap() + b"".join(event_lines(G)))
    model = _load(folder)
    assert len(model.warnings) == 1 and model.warnings[0].startswith("route not shown:")
    assert "bogus" in model.warnings[0] and "unexpected keyword argument" in model.warnings[0]
    for k in range(len(G)):
        render_text(model, model.step(k))


def test_5_a_header_from_before_the_standing_params_still_shows_its_route(tmp_path):
    # OFFP141 T5, Review Focus 1: a saved run's params lack standing_s and standing_band_px; the route still shows
    folder = make_folder(tmp_path)
    old = {k: v for k, v in dataclasses.asdict(MovementParams()).items() if k not in ("standing_s", "standing_band_px")}
    (folder / STEPS_FILE).write_bytes(header_line(default_header(params=old)).unwrap() + b"".join(event_lines(G)))
    model = _load(folder)
    assert model.warnings == () and model.rg is not None and model.nodes
    assert model.rg.params == MovementParams()


def test_5_junk_in_the_params_the_why_lines_read_falls_back_to_the_defaults(tmp_path):
    folder = make_folder(tmp_path)
    params = {**dataclasses.asdict(MovementParams()), "settle_timeout_s": None, "stall_s": "ten"}
    (folder / STEPS_FILE).write_bytes(header_line(default_header(params=params)).unwrap() + b"".join(event_lines(G)))
    model = _load(folder)
    assert "00:04.900 did not settle within 2 s" in model.why


def test_5_a_map_that_cannot_be_parsed_is_a_warning_too(tmp_path):
    folder = make_folder(tmp_path)
    (folder / "map.csv").write_bytes(b"not a map\n")
    model = _load(folder)
    assert model.warnings[0] == WARN_MAP
    assert model.warnings[-1].startswith("route not shown: cannot load map") and model.nodes == ()


def test_5_a_relative_map_path_is_joined_to_the_repo_root(tmp_path):
    repo = tmp_path / "repo"
    (repo / "maps").mkdir(parents=True)
    (tmp_path / "run").mkdir()
    (repo / "maps" / "x.csv").write_bytes(FF2.read_bytes())
    folder = make_folder(tmp_path / "run", None, default_header(map="maps/x.csv"))
    (folder / "map.csv").unlink()  # the folder holds no copy: only the repo's relative path can give the map
    result = load_folder(folder, repo_root=repo, current_git_head=GIT_HEAD)
    assert is_successful(result), result
    model = result.unwrap()
    assert model.warnings == () and len(model.nodes) == 21 and model.rg is not None


def test_5_a_header_with_no_map_hash_gives_no_changed_map_warning(tmp_path):
    folder = make_folder(tmp_path, None, default_header(map_sha256=None))
    (folder / "map.csv").write_bytes(FF2.read_bytes() + b"# edited\n")
    model = _load(folder)
    assert model.warnings == () and model.rg is not None


# 6 ---------------------------------------------------------------------------------------------------------------


def test_6_a_folder_of_legs_only(tmp_path):
    model = _load(make_legs_folder(tmp_path))
    assert model.origin == "legs" and model.header.rotation is None and model.minimap_size == (162, 82)
    assert model.warnings == () and len(model.nodes) == 21 and model.ended
    events = [e.ev for e in model.events]
    assert events == ["leg", "planned", "settled", "planned", "settled", "leg_end",
                      "leg", "planned", "settled", "planned", "leg_end"]
    assert all(e.data["toward"] is None for e in model.events if e.ev == "planned")
    planned = [model.why[model.step(k).why_line] for k, ev in enumerate(events) if ev == "planned"]
    assert all(" toward " in line and "(aim x " in line for line in planned), planned
    assert not any("sent" in line for line in model.why)
    for k in (k for k, ev in enumerate(events) if ev == "settled"):  # t_ns None: the previous event's time
        assert model.why[model.step(k).why_line][:9] == model.why[model.step(k - 1).why_line][:9]
    assert model.step(0).target.label == "#1" and model.step(6).target.label == "#2"
    assert model.step(1).hops[0].sent and model.step(1).hops[0].text == "teleport right"
    assert model.step(1).panel[2].startswith("Route   you -> ")


# 7 ---------------------------------------------------------------------------------------------------------------


def test_7_read_frame_index():
    two = (b'{"i": 0, "t_ns": 5, "file": "frame_000000.png", "w": 162, "h": 82}\r\n'
           b'{"i": 1, "t_ns": 9, "file": "frame_000001.png", "w": 162, "h": 82}\r\n{"i": 2, "t_')
    assert read_frame_index(two) == ([(5, "frame_000000.png"), (9, "frame_000001.png")], 0)
    assert read_frame_index(b'not json\n{"t_ns": 5, "file": "a.png"}\n') == ([(5, "a.png")], 1)
    assert read_frame_index(b'\n[1]\n{"t_ns": "5", "file": "a.png"}\n{"t_ns": 1, "file": 2}\n') == ([], 4)
    assert read_frame_index(b"") == ([], 0) and read_frame_index(b'{"t_ns": 5, "file": "a.png"}') == ([], 0)


def test_7_frames_follow_the_step_time(model):
    model.add_frames([(ns(1.05), "f1.png"), (ns(1.5), "f2.png"), (ns(3.0), "f3.png")])
    assert model.step(0).frame is None  # 1.000 s: before the first frame (PF81 m2: the first frame is at 1.05 s)
    assert model.step(1).frame == "f1.png"  # 1.100 s
    assert model.step(4).frame == "f2.png"  # 1.950 s
    assert model.step(6).frame == "f3.png"  # 3.600 s
    assert model.frames == [(ns(1.05), "f1.png"), (ns(1.5), "f2.png"), (ns(3.0), "f3.png")]


def test_7_a_frame_at_exactly_the_step_time_counts(model):
    model.add_frames([(ns(1.1), "same.png")])  # step 1 is at 1.100 s: "the newest frame with t_ns <= the step's time"
    assert model.step(1).frame == "same.png" and model.step(0).frame is None


def test_7_a_frame_that_arrives_out_of_order_is_kept_in_time_order(model):
    model.add_frames([(ns(3.0), "f3.png"), (ns(1.05), "f1.png")])
    assert model.step(1).frame == "f1.png" and model.step(6).frame == "f3.png"
    assert [t for t, _ in model.frames] == [ns(1.05), ns(3.0)]


def test_7_load_folder_reads_the_frame_index_with_crlf(tmp_path):
    folder = make_folder(tmp_path)
    (folder / FRAMES_DIR).mkdir()
    (folder / FRAMES_DIR / FRAME_INDEX).write_bytes(
        f'{{"i": 0, "t_ns": {ns(1.05)}, "file": "frame_000000.png", "w": 162, "h": 82}}\r\n'.encode())
    model = _load(folder)
    assert model.frames == [(ns(1.05), "frame_000000.png")] and model.step(1).frame == "frame_000000.png"


def test_7_an_event_without_a_time_uses_the_previous_events_time_for_its_frame(tmp_path):
    model = _load(make_legs_folder(tmp_path))
    first = model.events[0].t_ns  # the move at +1 s, its settled (no time) after it, the next move at +4 s
    model.add_frames([(first + 1_500_000_000, "late.png")])
    assert model.step(1).frame is None and model.step(2).frame is None and model.step(3).frame == "late.png"


# 8 ---------------------------------------------------------------------------------------------------------------


def test_8_navigation(model):
    assert model.seek(0, "move", 1) == 1
    assert model.seek(1, "move", 1) == 4
    assert model.seek(4, "leg", 1) == 16
    assert model.seek(16, "leg", -1) == 0
    assert model.seek(25, "event", 1) == 25 and model.seek(0, "event", -1) == 0 and model.seek(3, "event", 1) == 4
    assert model.seek(1, "move", -1) == 1 and model.seek(20, "move", 1) == 20 and model.seek(25, "leg", 1) == 25
    assert model.seek(7, "move", -1) == 4 and model.seek(25, "leg", -1) == 16
    assert model.find_leg(0, 6) == 16 and model.find_leg(0, 5) == 0 and model.find_leg(3, 0) is None
    assert model.play_delay_ms(1, 1.0) == 231 and model.play_delay_ms(1, 4.0) == 58
    assert model.play_delay_ms(25, 1.0) == 100
    with pytest.raises(ValueError):
        model.seek(0, "lap", 1)
    with pytest.raises(IndexError):
        model.step(26)
    with pytest.raises(IndexError):
        model.step(-1)


def test_8_a_step_without_a_time_plays_for_100_ms(tmp_path):
    model = _load(make_legs_folder(tmp_path))
    assert model.play_delay_ms(1, 1.0) == 100 and model.play_delay_ms(2, 1.0) == 100


# 9 ---------------------------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_9_a_sim_folder(tmp_path):
    from src.route.sim.run import run_sim

    out = tmp_path / "run"
    result = run_sim(FF2, REPO_ROOT / "tests" / "fixtures" / "ff2_terrain.json", 1, 1, out_dir=out)
    assert is_successful(result), result
    model = _load(out, git_head=None)
    assert model.warnings == () and model.origin == "steps" and model.ended
    rotation = model.header.rotation
    index = None  # the position of the leg's target in the rotation
    planned = 0
    for k, event in enumerate(model.events):
        assert render_text(model, model.step(k))
        if event.ev == "leg":
            index = rotation.index(event.data["to"])
        if index is not None:
            assert model.step(k).target.label == f"#{index + 1}"
        if event.ev == "planned":
            planned += 1
            d = event.data
            logged = Move(MoveKind(d["kind"]), None if d["dir"] is None else Key[d["dir"]], d["walk_ms"])
            if d["toward"] is None:
                # not the planner's move: the walker's rope rule logs its own moves as `planned` with no `toward`
                # (`RouteWalker._rope_rule` in walker.py, C10 option B, H93), and the preview offers only the
                # planner's. A seeded no-op inside a rope's zone makes one (WALKFIX DBG9).
                assert logged.kind in (MoveKind.TELEPORT, MoveKind.JUMP_OFF)
            else:
                pv = preview(model.rg, d["pos"], _node(model, rotation[index])).unwrap()
                assert logged in pv.hops[0].options
            view = model.step(k)
            assert view.hops[0].sent and view.hops[0].from_pos == d["pos"]
    assert planned > 0


# 10 --------------------------------------------------------------------------------------------------------------


def test_10_route_changed_unit_cases(model):
    rg = model.rg
    to6, to97 = _node(model, (101, 24)), _node(model, (97, 43))
    t1 = preview(rg, (49, 28), to6).unwrap()
    at68 = preview(rg, (68, 27), to6).unwrap()
    walk_right = Move(MoveKind.WALK, Key.RIGHT, 1375.0)
    assert route_changed(t1, walk_right, (79, 24), at68) is False
    assert route_changed(t1, Move(MoveKind.TELEPORT, Key.RIGHT, None), (79, 24), at68) is True
    assert route_changed(t1, walk_right, (66, 28), at68) is True
    assert hop_route(t1.hops) == ((66, 28), (79, 24), (101, 24))

    d1 = preview(rg, (129, 60), to97).unwrap()
    assert hop_route(d1.hops) == ((97, 43), (105, 42), (97, 43))
    logged = d1.hops[1].options[0]
    assert (logged.kind, logged.direction, logged.walk_ms) == (MoveKind.WALK, Key.LEFT, 625.0)
    assert d1.hops[0].landing == (110, 60)
    assert route_changed(d1, logged, (105, 42), preview(rg, (110, 60), to97).unwrap()) is False
    assert route_changed(d1, logged, (105, 42), preview(rg, (129, 60), to97).unwrap()) is True

    hop2 = t1.hops[1].options[0]  # the walk length is not compared (RV3-D8 B)
    assert route_changed(t1, Move(MoveKind.WALK, Key.RIGHT, hop2.walk_ms - 100), (79, 24), None) is False
    assert route_changed(t1, Move(MoveKind.WALK, Key.LEFT, hop2.walk_ms), (79, 24), None) is True
    assert route_changed(t1, walk_right, None, None) is False


def test_10_a_preview_with_one_hop_always_changes(model):
    one = preview(model.rg, (80, 24), _node(model, (101, 24))).unwrap()
    assert len(one.hops) == 1
    assert route_changed(one, Move(MoveKind.WALK, Key.RIGHT, 500.0), None, None) is True


def test_10_only_the_two_changed_plans_of_g_get_a_route_changed_line(model):
    # step 7's landing 1 px past, and (H87) step 20's logged drop where the planner now teleports down
    assert [line for line in model.why if "route changed" in line] == [WHY_G[9], WHY_G[23]]


def _two_plans(tmp_path, settle, second):
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)),
              ("planned", 1.1, (49, 28), "teleport", "RIGHT", None, 5.175, (66, 28)), settle, second]
    return _load(make_folder(tmp_path, events))


def test_10_a_settle_with_no_position_counts_and_leaves_the_bracket_out(tmp_path):
    model = _two_plans(tmp_path, ("settled", 2.0, None, False),
                       ("planned", 2.1, (68, 27), "walk", "LEFT", 800.0, 4.0, (66, 28)))
    assert model.why[4] == ("00:01.100 route changed: expected next walk right 1.4 s toward o8, "
                            "now walk left 0.8 s toward o7")


def test_10_the_bracket_says_short_and_on_the_aim(tmp_path):
    (tmp_path / "a").mkdir()
    (tmp_path / "b").mkdir()
    walk_left = ("planned", 2.1, (65, 28), "walk", "LEFT", 100.0, 4.0, (66, 28))
    short = _two_plans(tmp_path / "a", ("settled", 2.0, (65, 28), False), walk_left)
    assert short.why[4].endswith("(landed 3 px short)")
    exact = _two_plans(tmp_path / "b", ("settled", 2.0, (68, 27), False), walk_left)
    assert exact.why[4].endswith("(on the aim)")


@pytest.mark.parametrize(("kind", "direction", "settle", "miss"), [
    ("walk", "LEFT", (65, 28), 3), ("teleport", "UP", (68, 25), 2), ("teleport", "DOWN", (68, 29), 2),
])
def test_10_past_is_along_the_moves_direction_for_left_up_and_down(tmp_path, kind, direction, settle, miss):
    # the first hop of the plan lands at (68, 27); all three settle `miss` px beyond it in the move's direction
    first = ("planned", 1.1, (49, 28), kind, direction, 500.0 if kind == "walk" else None, 5.175, (66, 28))
    second = ("planned", 2.1, settle, "walk", "LEFT", 100.0, 4.0, (66, 28))
    model = _load(make_folder(tmp_path, [("leg", 1.0, 0, 5, (49, 28), (101, 24)), first,
                                         ("settled", 2.0, settle, False), second]))
    assert model.why[3] == f"00:01.000 settled {settle}: {miss} px past the aim; plan again from there"
    assert model.why[4].endswith(f"(landed {miss} px past)")


def test_10_no_line_when_the_plan_follows_a_reached_or_a_missed_plan(tmp_path):
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)),
              ("planned", 1.1, (49, 28), "teleport", "RIGHT", None, 5.175, (66, 28)),
              ("no_plan", 1.5, (49, 28), "boom"), ("settled", 1.6, (68, 27), False),
              ("planned", 2.0, (68, 27), "walk", "LEFT", 800.0, 4.0, (66, 28))]
    assert not any("route changed" in line for line in _load(make_folder(tmp_path, events)).why)


# the rope move (rope fix Task 7, H88, H93) ----------------------------------------------------------------------
#
# The pre-H87 run whose logged DROP the replay flags `route_changed` (ROPE146R m-5, known and left as it is) is pinned by
# `test_10_only_the_two_changed_plans_of_g_get_a_route_changed_line` (G's step 20, a `drop`): Task 1 renamed that test.


def test_a_jump_off_step_replays_as_jump_off_with_alt(tmp_path):
    """A `planned` jump off logged from a read on the rope (off the graph, `toward` None) loads: its hop reads `jump off
    left`, `Left+Alt`, the preview for that read is empty, and the plan after it opens too."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)),
              ("planned", 1.1, (106, 49), "jump_off", "LEFT", None, 0.0, None),
              ("settled", 2.0, (100, 46), False),
              ("planned", 2.1, (100, 46), "walk", "LEFT", 800.0, 4.0, (66, 28))]
    model = _load(make_folder(tmp_path, events))

    view = model.step(1)

    hop = view.hops[0]
    assert (hop.text, hop.keys, hop.sent) == ("jump off left", "Left+Alt", True)
    assert view.aim is None and view.route == ()
    lines = render_text(model, view).splitlines()
    assert "  1 jump off left   Left+Alt   SENT" in lines
    assert "why: 00:00.100 plan: jump off left to leave the rope" in lines  # FLUID176-ROPELABEL
    assert [line for line in model.why if "route changed" in line] == []
    assert all(render_text(model, model.step(k)) for k in range(len(model.events)))
    (tmp_path / "r").mkdir()
    right = _load(make_folder(tmp_path / "r", [events[0], ("planned", 1.1, (106, 49), "jump_off", "RIGHT", None, 0.0, None)]))
    assert (right.step(1).hops[0].text, right.step(1).hops[0].keys) == ("jump off right", "Right+Alt")


def test_a_rope_move_after_an_on_graph_plan_replays_as_a_changed_route(tmp_path):
    """ROPE155-R7 m2: a plan from the graph has a preview; the teleport lands on the rope, off the graph, and the rope
    move planned from that read is not the preview's next move, so its why line is `route changed: ... now teleport up
    to leave the rope`, then the off-graph lines. Since FLUID176-ROPELABEL (as-Hong ruling, option B) the plan and the
    route-changed lines end " to leave the rope" where the target words would go."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)),
              ("planned", 1.1, (49, 28), "teleport", "RIGHT", None, 5.175, (66, 28)),
              ("settled", 1.6, (106, 49), False),
              ("planned", 2.0, (106, 49), "teleport", "UP", None, 0.0, None),
              ("settled", 2.5, (106, 49), False)]
    model = _load(make_folder(tmp_path, events))

    assert model.why[0].endswith("lap 0 leg 5: target #6 (101, 24)")
    assert list(model.why[2:8]) == [
        "00:00.100 plan: teleport right toward o7 (aim x 68)",
        "00:00.600 settled (106, 49): 38 px past the aim; plan again from there",
        ("00:01.000 route changed: expected next walk right 1.4 s toward o8, now teleport up to leave the rope "
         "(landed 38 px past)"),
        "00:01.000 at (106, 49) off the graph; off-graph: (106, 49)",
        "00:01.000 plan: teleport up to leave the rope",
        "00:01.500 settled (106, 49); plan again from there"]
    assert all(render_text(model, model.step(k)) for k in range(len(model.events)))


# FLUID176-ROPELABEL: a `planned` event with `toward` None in a steps run is the walker's rope move (a planner move
# always has a target node). The view shows it with no borrowed target, aim or route ---------------------------------


def _rope_run(tmp_path, kind, direction, pos=(49, 28), settle=(50, 28)):
    """Leg to #6; a walk that does nothing at `pos`; the rope move from the same placed read; a planner move after it."""
    events = [("leg", 1.0, 0, 5, (49, 28), (101, 24)),
              ("planned", 1.1, pos, "walk", "RIGHT", 500.0, 5.175, (66, 28)),
              ("settled", 2.0, pos, False),
              ("planned", 2.1, pos, kind, direction, None, 0.0, None),
              ("settled", 3.0, settle, False),
              ("planned", 3.1, settle, "walk", "RIGHT", 500.0, 5.0, (66, 28))]
    return _load(make_folder(tmp_path, events))


_ROPE_MOVES = [("teleport", "DOWN", "teleport down", "Down+E"), ("teleport", "UP", "teleport up", "Up+E"),
               ("jump_off", "LEFT", "jump off left", "Left+Alt"), ("jump_off", "RIGHT", "jump off right", "Right+Alt")]


@pytest.mark.parametrize(("kind", "direction", "words", "keys"), _ROPE_MOVES)
def test_a_rope_move_from_a_placed_read_borrows_no_target_aim_or_route(tmp_path, kind, direction, words, keys):
    model = _rope_run(tmp_path, kind, direction)
    why = list(model.why)

    assert f"00:01.100 plan: {words} to leave the rope" in why  # no " toward #4", no "(aim x ...)"
    changed = [line for line in why if "route changed" in line]
    assert len(changed) == 1 and changed[0].startswith("00:01.100 route changed: expected next ")
    assert changed[0].split(", now ")[1].startswith(f"{words} to leave the rope")
    assert " toward " not in changed[0].split(", now ")[1]
    assert "00:02.000 settled (50, 28); plan again from there" in why  # no "px past the aim"
    plan_at = why.index(f"00:01.100 plan: {words} to leave the rope")
    settled_at = why.index("00:02.000 settled (50, 28); plan again from there")
    assert not any("aim x" in line for line in why[plan_at:settled_at + 1])
    assert any(line.startswith("00:01.100 at (49, 28) on #5; start") for line in why)  # the "at" line stays
    assert not any("route changed" in line for line in why[settled_at:])  # the rope move predicted nothing
    assert why[-1] == "00:02.100 plan: walk right 0.5 s toward o7 (aim x 66)"  # the planner move after it keeps both

    view = model.step(3)  # the rope move's own `planned`
    assert view.aim is None and view.route == ()
    assert [(h.n, h.from_pos, h.landing, h.text, h.keys, h.sent) for h in view.hops] == [
        (1, (49, 28), (49, 28), words, keys, True)]
    assert not any(line.startswith("Route") for line in view.panel)
    assert view.panel[-2:] == ("Hops", f"  1 {words}   {keys}   SENT")
    after = model.step(4)  # the settled line after it: no aim either
    assert after.aim is None and after.route == ()
    assert all(render_text(model, model.step(k)) for k in range(len(model.events)))


def test_a_planner_move_keeps_its_target_and_aim(tmp_path):
    model = _rope_run(tmp_path, "teleport", "DOWN")
    for k, aim_x in ((1, 68), (5, 66)):  # the planner moves before and after the rope move
        assert model.why[model.step(k).why_line].endswith(f"plan: walk right 0.5 s toward o7 (aim x {aim_x})")
        view = model.step(k)
        assert view.aim is not None and view.aim[0] == aim_x and view.route
        assert "Route   you -> o7 -> o8 -> #6   5.2 s" in view.panel or "Route   you -> o7 -> o8 -> #6   5.0 s" in view.panel


def test_live_extend_and_replay_agree_on_a_rope_move(tmp_path):
    folder = make_folder(tmp_path, [
        ("leg", 1.0, 0, 5, (49, 28), (101, 24)), ("planned", 1.1, (49, 28), "walk", "RIGHT", 500.0, 5.175, (66, 28)),
        ("settled", 2.0, (49, 28), False), ("planned", 2.1, (49, 28), "teleport", "DOWN", None, 0.0, None),
        ("settled", 3.0, (49, 40), False)])
    replay = _load(folder)
    run = read_run(folder).unwrap()
    live = RunModel.open(folder, run.header, "steps", repo_root=REPO_ROOT, current_git_head=GIT_HEAD)
    for event in run.events:  # as `follow.py` feeds it: one event at a time
        live.extend([event])
    assert list(live.why) == list(replay.why)
    assert [render_text(live, live.step(k)) for k in range(len(live.events))] == [
        render_text(replay, replay.step(k)) for k in range(len(replay.events))]
    assert "00:01.100 plan: teleport down to leave the rope" in live.why


def test_a_legs_only_folder_keeps_the_borrowed_target_for_every_move(tmp_path):
    """The fallback is load-bearing there (every move has `toward` None); `test_6_a_folder_of_legs_only` pins the
    whole folder, this pins that no line says "to leave the rope"."""
    model = _load(make_legs_folder(tmp_path))
    assert model.origin == "legs"
    assert not any("to leave the rope" in line for line in model.why)


def test_a_header_without_the_rope_params_still_opens(tmp_path):
    """Review Focus 6: a run saved before the three rope fields (`rope_still_s`, `rope_zone_half_px`,
    `rope_blink_tries`) has a header `params` without them; `MovementParams(**params)` fills the defaults."""
    new = ("rope_still_s", "rope_zone_half_px", "rope_blink_tries")
    old = {k: v for k, v in G_PARAMS.items() if k not in new}
    assert len(old) == len(G_PARAMS) - 3

    model = _load(make_folder(tmp_path, header=default_header(params=old)))

    assert model.rg is not None and model.warnings == ()
    assert (model.rg.params.rope_still_s, model.rg.params.rope_zone_half_px, model.rg.params.rope_blink_tries) == (
        MovementParams().rope_still_s, MovementParams().rope_zone_half_px, MovementParams().rope_blink_tries)
    assert render_text(model, model.step(1))


# 11 --------------------------------------------------------------------------------------------------------------


@pytest.mark.slow
def test_11_fifty_thousand_events_load_and_scrub_fast(tmp_path):
    copies = 2000
    events = []
    for c in range(copies):
        events.extend((ev, seconds + 10 * c, *values) for ev, seconds, *values in G[:25])
    events.append(("end", 10 * copies + 1.0, None, None))
    assert len(events) == 50_001
    (tmp_path / "map.csv").write_bytes(FF2.read_bytes())
    (tmp_path / STEPS_FILE).write_bytes(b"".join([header_line(default_header()).unwrap(), *event_lines(events)]))
    started = time.perf_counter()
    model = _load(tmp_path)
    load_s = time.perf_counter() - started
    started = time.perf_counter()
    for k in range(0, 50_001, 500):
        model.step(k)
    scrub_s = time.perf_counter() - started
    print(f"load_folder of 50,001 events: {load_s:.2f} s; 101 step() calls: {scrub_s:.3f} s; "
          f"{len(model._previews)} cached previews")
    assert len(model.events) == 50_001 and model.ended
    assert len(model._previews) <= 10
    # The plan's bound was 3 s. Measured on the dev PC: 2.76 s and 2.83 s alone, 3.26 s once in a full run under load
    # (ROPE159-C10B-F1), so the limit is 5 s: still far below what a quadratic load of 50,000 events would take.
    assert load_s < 5.0 and scrub_s < 0.5


def test_load_folder_fails_when_the_folder_has_no_run(tmp_path):
    result = load_folder(tmp_path, repo_root=REPO_ROOT, current_git_head=None)
    assert isinstance(result, Failure) and str(tmp_path) in result.failure()


@pytest.mark.parametrize("header_changes, events, error", [
    ({"wall_ns": 10**30}, None, "OverflowError"),  # `datetime.fromtimestamp` past time_t
    ({"wall_ns": -10**18}, None, "OSError"),  # Windows: Errno 22 for a time before 1970 or after year 3000
    ({}, [("leg", 1.0, 0, 0, None, (113, 60)), ("stall", 2.0, "x")], "ValueError"),  # a wrong-typed field
    # RT-ADJ-2-D1 = A: a plan's cost the panel cannot format failed only at `step`, so a run that ends in that plan,
    # or has the whole of G after it, opened. Now it fails to load, as the other values do.
    ({}, [G[0], (*G[1][:6], "x", *G[1][7:]), G[2]], "ValueError"),
    ({}, [G[0], (*G[1][:6], None, *G[1][7:]), G[2]], "TypeError"),
    ({}, [G[0], (*G[1][:6], "x", *G[1][7:]), *G[2:]], "ValueError"),  # the whole of G after it
])
def test_load_folder_fails_on_a_value_it_cannot_show(tmp_path, header_changes, events, error):
    folder = make_folder(tmp_path, events, default_header(perf_ns=5_000_000_000, **header_changes))
    result = load_folder(folder, repo_root=REPO_ROOT, current_git_head=GIT_HEAD)
    assert isinstance(result, Failure), result
    assert str(folder) in result.failure() and "cannot show the run" in result.failure() and error in result.failure()


def test_why_time_of_day_rounds_to_the_millisecond_and_carries_into_the_second(tmp_path):
    # `_stamp` rounds the whole time to ms before it splits it, so a half millisecond goes up and 999.5 ms carries.
    wall, perf = 1_761_900_000_000_000_000, 5_000_000_000  # wall is a whole second
    model = _load(make_folder(tmp_path, [("leg", 5.0, 0, 5, (49, 28), (101, 24))],
                              default_header(wall_ns=wall, perf_ns=perf)))

    def clock(seconds_after: int) -> str:
        return datetime.fromtimestamp(wall // 1_000_000_000 + seconds_after).strftime("%H:%M:%S")

    assert model._stamp(perf + 1_499_999) == clock(0) + ".001"
    assert model._stamp(perf + 1_500_000) == clock(0) + ".002"
    assert model._stamp(perf + 999_499_999) == clock(0) + ".999"
    assert model._stamp(perf + 999_500_000) == clock(1) + ".000"  # not `:60.000`-style: the carry is real


def test_why_time_of_day_needs_an_event_time(tmp_path):
    # An event with no t_ns has no wall time: the elapsed form's 00:00.000, even with wall_ns and perf_ns in the header.
    model = _load(make_folder(tmp_path, [("leg", 5.0, 0, 5, (49, 28), (101, 24))],
                              default_header(wall_ns=1_761_900_000_000_000_000, perf_ns=5_000_000_000)))
    assert model._stamp(None) == "00:00.000"


def test_a_kind_it_does_not_know_keeps_its_name():
    """DES-B10 2.7: a kind added to the planner later is named by its own value and its arrow, never drawn as a drop."""
    jump = Move(SimpleNamespace(value="air_jump"), Key.RIGHT, None)
    assert (model_words._move_text(jump), model_words._move_keys(jump)) == ("air jump right", "Right")
    up = Move(SimpleNamespace(value="up_jump"), Key.UP, None)
    assert (model_words._move_text(up), model_words._move_keys(up)) == ("up jump up", "Up")
    assert model_words._options_words((jump,)) == ("air jump right", "Right")


def test_the_words_of_the_four_moves_are_as_before():
    moves = [Move(MoveKind.WALK, Key.RIGHT, 1400.0), Move(MoveKind.TELEPORT, Key.UP, None),
             Move(MoveKind.JUMP_OFF, Key.LEFT, None), Move(MoveKind.DROP, None, None)]
    assert [(model_words._move_text(m), model_words._move_keys(m)) for m in moves] == [
        ("walk right 1.4 s", "hold Right"), ("teleport up", "Up+E"), ("jump off left", "Left+Alt"),
        ("drop", "Down+Alt")]


def _links(rg) -> set:
    return {(u.minimap_position, v.minimap_position, kind) for u, v, kind in rg.graph.edges(data="kind")}


@pytest.mark.parametrize("copy,shown", [("as written", True), ("from before", False), ("damaged", False)])
def test_t13_a_replay_of_an_outlined_map_uses_the_runs_copy_of_the_nodes(tmp_path, copy, shown):
    path, folder = make_outline_run(tmp_path)
    if copy == "from before":
        (folder / "map_used.csv").unlink()
    elif copy == "damaged":
        (folder / "map_used.csv").write_bytes((folder / "map_used.csv").read_bytes() + b"orange_node,nonsense\r\n")
    model = _load(folder, git_head=None)
    assert model.warnings == ()  # the hash check is on map.csv
    assert [mark.label for mark in model.nodes if not mark.added] == ["#1", "#2", "o1", "o2"]
    added = {mark.pos for mark in model.nodes if mark.added}
    if not shown:
        assert added == set() and len(model.rg.graph) == 4
        return
    rg, _rotation, _ropes = _load_route(path, Kanna()).unwrap()  # the run's own graph
    assert added and _links(model.rg) == _links(rg)
    assert all(model.label(pos) == f"({pos[0]}, {pos[1]})" for pos in added)
