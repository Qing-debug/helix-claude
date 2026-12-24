"""`validate_farm` and `farm_notes` (DES-B8 §2.2, unit U2): every reason not to start a run with a farm plan, and the
lines that block nothing.

The map is Fossil Foundry 2 (`tests/fixtures`), here and there with a few nodes more; the kit is the real `ActiveKit`."""
import dataclasses
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import pytest
from returns.pipeline import is_successful

from src.classes.classes import CharacterClass, Kanna
from src.classes.kanna_kit import KANNA_KIT
from src.classes.kanna_moves import KANNA_MOVES
from src.classes.kit import KitSkill, Reach, Role, SkillKind
from src.classes.table import CLASS_TABLE, ClassData
from src.controller.controller import MapleAgent
from src.controller.rope_file import RopeMark, free_x, near_rope_end, read_ropes
from src.farm.plan import FarmPlan, Problem, default_plan, farm_notes, validate_farm
from src.input.protocol import Key
from src.profile.active_kit import ActiveKit, ActiveSkill
from src.route.leg_check import check_legs
from src.route.moves import MoveKind
from src.route.params import params_for, vertical_reach_px
from src.route.planner import next_move
from src.route.ropes import RopeZones
from src.route.route_graph import RouteGraph

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
FF2 = FIXTURES / "fossil_foundry_2.csv"
SIZE = (162, 82)
# the blue nodes of the map, in the order of the CSV
STOPS = ((113, 60), (82, 60), (48, 61), (58, 46), (49, 28), (101, 24), (105, 42))
NOT_REACHED = "reach not measured, spawn points not checked"
REMAKE = "python tools/map_setup.py farm --map maps/fossil_foundry_2.csv --class kanna"
SAVE_MAP = "in the map editor and save the map. If the farm points have to change too, the next start says how."


def _row(x: int, y: int, nodetype: str = "orange_node", can_fall: bool = False) -> str:
    return f'{nodetype},"({x}, {y})",{"TRUE" if can_fall else "FALSE"},FALSE,FALSE,FALSE'


def _map(tmp_path: Path, *rows: str, blue: Sequence[tuple[int, int]] | None = None) -> Path:
    """Fossil Foundry 2 with `rows` added; with `blue`, only those of its blue nodes stay blue."""
    lines = FF2.read_text(encoding="utf-8").splitlines()
    if blue is not None:
        kept = {f'"({x}, {y})"' for x, y in blue}
        lines = [line.replace("blue_node", "orange_node") if not any(k in line for k in kept) else line
                 for line in lines]
    path = tmp_path / "made_up.csv"
    path.write_text("\n".join([*lines, *rows]) + "\n", encoding="utf-8")
    return path


def _graph(csv: Path = FF2, moves=KANNA_MOVES[0], character: CharacterClass | None = None) -> RouteGraph:
    """Built as `session._load_route` builds it."""
    params = params_for(moves).unwrap()
    agent = MapleAgent(characterClass=character or Kanna(), vertical_reach_px=vertical_reach_px(params))
    assert is_successful(agent.loadMap(csv))
    return RouteGraph.build(agent.pathGraph, params).unwrap()


def _plan(stops: Sequence[tuple[int, int]] = STOPS, class_key: str = "kanna", **changes) -> FarmPlan:
    plan = default_plan("fossil_foundry_2.csv", "0" * 64, SIZE, class_key, stops)
    return dataclasses.replace(plan, **changes)


def _stop_changed(plan: FarmPlan, number: int, **changes) -> FarmPlan:
    """`plan` with stop `number` (from 1) changed."""
    stops = list(plan.stops)
    stops[number - 1] = dataclasses.replace(stops[number - 1], **changes)
    return dataclasses.replace(plan, stops=tuple(stops))


def _kit(*ids: str, skills: Sequence[KitSkill] = KANNA_KIT, reach: Reach | None = None) -> ActiveKit:
    by_id = {skill.id: skill for skill in skills}
    return ActiveKit(200, tuple(
        ActiveSkill(dataclasses.replace(by_id[i], reach=reach), Key.A, 900, by_id[i].order, by_id[i].cooldown_s,
                    by_id[i].duration_s) for i in ids), ())


ATTACKER = _kit("soul_shatter_dance", "summon_oni")


def _check(plan: FarmPlan, rg: RouteGraph | None = None, ropes: RopeZones = RopeZones.EMPTY,
           kit: ActiveKit = ATTACKER) -> list[Problem]:
    return validate_farm(plan, rg or _graph(), ropes, kit)


def test_the_plan_of_the_map_has_no_problem():
    rg = _graph()
    ropes = RopeZones.build(read_ropes(FIXTURES / "fossil_foundry_2.ropes.json").unwrap().ropes, rg.params)

    assert _check(_plan(), rg, ropes) == []


# --- the stops are the map's blue nodes ------------------------------------------------------------------------------

OTHER_STOP = f"This stop is not the same as in the map file. Make the farm points again with {REMAKE}."


def test_a_moved_stop_is_a_problem():
    plan = _stop_changed(_plan(), 3, pos=(49, 61))

    assert _check(plan) == [Problem("stop 3 at (49, 61)", OTHER_STOP)]


def test_a_stop_with_another_index_is_a_problem():
    plan = _stop_changed(_plan(), 2, index=5)

    assert _check(plan) == [Problem("stop 2 at (82, 60)", OTHER_STOP)]


def test_a_stop_only_in_the_map_or_only_in_the_plan_is_a_problem():
    fewer = _check(_plan(STOPS[:-1]))
    more = _check(_plan((*STOPS, (65, 60))))

    assert fewer == [Problem("stop 7 at (105, 42)", OTHER_STOP)]
    assert more == [Problem("stop 8 at (65, 60)", OTHER_STOP)]


# --- at least two stops ----------------------------------------------------------------------------------------------

def _too_few(n: int) -> Problem:
    return Problem("the route", (
        f"The map has only {n} stop(s). Helix needs at least two, because it casts nothing until a move has shown that "
        "its keys reach the game, and with one stop she never moves. Add a second stop (a blue node) in the map editor "
        f"and save the map. Then make the farm points again with {REMAKE}."))


@pytest.mark.parametrize("count", [0, 1])
def test_fewer_than_two_stops_is_a_problem(tmp_path, count):
    stops = STOPS[:count]
    plan = _plan(stops, portals=((500, 0),), safe_spot=(1, 1))   # nothing else is said of such a plan

    problems = _check(plan, _graph(_map(tmp_path, blue=stops)))

    assert problems == [_too_few(count)]
    assert "at least two" in problems[0].text


def test_two_stops_are_enough(tmp_path):
    stops = STOPS[:2]

    assert _check(_plan(stops), _graph(_map(tmp_path, blue=stops))) == []


# --- every leg has a way ---------------------------------------------------------------------------------------------

def test_a_leg_without_a_way_is_a_problem(tmp_path):
    csv = _map(tmp_path, _row(140, 10, "blue_node"))   # a place in the air that no move reaches
    rg = _graph(csv)

    problems = _check(_plan((*STOPS, (140, 10))), rg)

    stops = [node for node in rg.graph if node.nodetype == "blue_node"]
    assert problems == [
        Problem("the route", f"{leg.text}. Move one of the two stops, or add a node on the way, {SAVE_MAP}")
        for leg in check_legs(rg, stops, "Kanna")]
    assert [p.text.split(" on this map")[0] for p in problems] == [
        "Kanna cannot get from stop 7 at (105, 42) to stop 8 at (140, 10)",
        "Kanna cannot get from stop 8 at (140, 10) to stop 1 at (113, 60)"]


# --- no stop on a rope -----------------------------------------------------------------------------------------------

def _rope(rg: RouteGraph, column: int) -> RopeZones:
    return RopeZones.build([RopeMark(column, 40, 61)], rg.params)


def test_a_stop_on_a_rope_is_a_problem():
    rg = _graph()

    problems = _check(_plan(), rg, _rope(rg, 83))   # a character on it reads one px left of the drawn column: x 82

    assert problems == [Problem("stop 2 at (82, 60)", (
        "This stop lies on the rope at x 83, so she would hang on the rope there. Move the stop to x 76 or less, or to "
        f"x 88 or more, {SAVE_MAP}"))]
    # the map editor saves a node at these places and at none nearer, where a rope meets the platform
    mark = RopeMark(83, 40, 61)
    assert free_x(mark) == (76, 88)
    assert [near_rope_end((x, 60), [mark]) is None for x in (76, 77, 87, 88)] == [True, False, False, True]


@pytest.mark.parametrize("column, on_it", [(81, True), (85, True), (80, False), (86, False)])
def test_the_rope_rule_is_the_walkers_zone_round_the_read_column(column, on_it):
    rg = _graph()

    problems = _check(_plan(), rg, _rope(rg, column))

    assert [p.where for p in problems] == (["stop 2 at (82, 60)"] if on_it else [])


# --- no upward move at a portal --------------------------------------------------------------------------------------

def _at_portal(node: str, portal: str) -> Problem:
    return Problem("the farm points", (
        f"She would press Up at the node {node}, right next to the portal at {portal}, and could leave the map. Move "
        f"this node more than 10 minimap pixels away from the portal, or delete it, {SAVE_MAP}"))


def test_up_from_portal():
    # the map has one upward link on the floor left of x 90: (48, 61) -> (48, 45)
    assert _check(_plan(portals=((38, 61),))) == [_at_portal("(48, 61)", "(38, 61)")]
    assert _check(_plan(portals=((58, 61),))) == [_at_portal("(48, 61)", "(58, 61)")]
    assert _check(_plan(portals=((37, 61),))) == []
    assert _check(_plan(portals=((59, 61),))) == []


def test_the_portal_rule_covers_every_place_an_up_move_starts_from():
    # the link (113, 60) -> (118, 43) starts at x 118, and she makes it from up to 2 px beside that: 7 px from its node
    rg = _graph()
    above = next(node for node in rg.graph if node.minimap_position == (118, 43))
    move = next_move(rg, (120, 60), above, np.random.default_rng(0)).unwrap().move
    assert move is not None and (move.kind, move.direction) == (MoveKind.TELEPORT, Key.UP)

    # with 3 px for half a portal, the farthest one that reaches x 120 is at 123
    assert _check(_plan(portals=((123, 60),)), rg) == [_at_portal("(113, 60)", "(123, 60)")]
    assert _check(_plan(portals=((124, 60),)), rg) == []


def test_up_from_portal_on_the_same_platform_line_only():
    assert _check(_plan(portals=((40, 55),))) == [_at_portal("(48, 61)", "(40, 55)")]   # 6 rows above the node
    assert _check(_plan(portals=((40, 67),))) == [_at_portal("(48, 61)", "(40, 67)")]
    assert _check(_plan(portals=((40, 54),))) == []
    assert _check(_plan(portals=((40, 68),))) == []


def test_one_problem_per_node_not_per_portal():
    assert _check(_plan(portals=((44, 61), (52, 61)))) == [_at_portal("(48, 61)", "(44, 61)")]


def test_every_node_at_a_portal_is_named():
    problems = _check(_plan(portals=((102, 60),)))   # between the upward links from (99, 60) and (105, 60)

    assert sorted(p.text for p in problems) == sorted(
        [_at_portal("(99, 60)", "(102, 60)").text, _at_portal("(105, 60)", "(102, 60)").text])


@pytest.mark.parametrize("portal", [(42, 28), (109, 23)])
def test_down_link_at_portal_is_fine(portal):
    rg = _graph()
    kinds = {kind for u, _v, kind in rg.graph.edges(data="kind") if u.minimap_position == portal}
    assert "down" in kinds and "up" not in kinds

    assert _check(_plan(portals=(portal,)), rg) == []


# --- portals and the safe spot are on the map ------------------------------------------------------------------------

@pytest.mark.parametrize("portal", [(162, 10), (10, 82), (-1, 10), (10, -1)])
def test_a_portal_outside_the_minimap_is_a_problem(portal):
    assert _check(_plan(portals=(portal,))) == [Problem("the farm points", (
        f"The portal at {portal} is outside the minimap (162 x 82). Correct it in fossil_foundry_2.kanna.farm.json."))]


def test_a_portal_on_the_last_pixel_is_on_the_map():
    assert _check(_plan(portals=((161, 81), (0, 0)))) == []


def test_a_safe_spot_that_is_no_node_is_a_problem():
    def no_node(x: int, y: int) -> list[Problem]:
        return [Problem("the farm points", (
            f"The safe spot ({x}, {y}) is not a point of the map file. Use the position of a point that is in the file, or leave it out."))]

    assert _check(_plan(safe_spot=(49, 61))) == no_node(49, 61)
    assert _check(_plan(safe_spot=(48, 61))) == []
    rg = _graph()
    assert _check(_plan(safe_spot=(65, 60)), rg) == []
    # a point Helix put into an outlined map can be gone with another class or version
    next(node for node in rg.graph if node.minimap_position == (65, 60)).added = True
    assert _check(_plan(safe_spot=(65, 60)), rg) == no_node(65, 60)


# --- place -----------------------------------------------------------------------------------------------------------

def test_an_unknown_skill_in_place_is_a_problem():
    plan = _stop_changed(_plan(), 2, place=("warp",))

    assert _check(plan) == [Problem("stop 2 at (82, 60)", (
        "The skill 'warp' is not a skill of Kanna. Correct the name in fossil_foundry_2.kanna.farm.json, or remove it."))]


def test_a_skill_that_is_not_placed_in_place_is_a_problem():
    plan = _stop_changed(_plan(), 4, place=("summon_oni",))

    assert _check(plan) == [Problem("stop 4 at (58, 46)", (
        "Summon Oni does not stay where it is cast, so it cannot belong to one stop. Remove it from this stop; Helix "
        "casts it by itself when it is due."))]
    attack = _check(_stop_changed(_plan(), 4, place=("soul_shatter_dance",)))
    assert [(p.where, p.text.split(",")[0]) for p in attack] == [
        ("stop 4 at (58, 46)", "Soul-Shatter Talisman: Dance does not stay where it is cast")]


# --- attacks without an attack ---------------------------------------------------------------------------------------

NO_ATTACK = Problem("the farm points", (
    "The farm points ask for attacks, but the profile has no attack with a key. Give an attack a key in the profile, "
    "or set attacks and move_attack of every stop to 0 in fossil_foundry_2.kanna.farm.json."))


def test_attacks_without_an_attack_skill_are_a_problem():
    kit = _kit("summon_oni")
    quiet = _plan()
    for number in range(1, len(STOPS) + 1):
        quiet = _stop_changed(quiet, number, attacks=0)

    assert _check(_plan(), kit=kit) == [NO_ATTACK]
    assert _check(_stop_changed(quiet, 5, attacks=1), kit=kit) == [NO_ATTACK]
    assert _check(_stop_changed(quiet, 5, move_attack=0.1), kit=kit) == [NO_ATTACK]
    assert _check(quiet, kit=kit) == []
    assert _check(_plan(), kit=_kit("soul_shatter_dance")) == []


def test_empty_kit_skips_attack_rules():
    plan = _stop_changed(_plan(), 2, place=("warp", "summon_oni"), move_attack=1.0)

    assert _check(plan, kit=_kit()) == []


# --- a made-up class -------------------------------------------------------------------------------------------------

def _made(id: str, kind: SkillKind, role: Role, order: int, **special) -> KitSkill:
    duration = 120.0 if kind is SkillKind.KEEP_UP else None
    return KitSkill(id, id.replace("_", " ").title(), kind, role, order, 1, None, 0.0, duration, None, None,
                    "made up", **special)


HERO_KIT = (_made("soul_blade", SkillKind.KEEP_UP, Role.SETUP, 1, lives="placed"),
            _made("war_banner", SkillKind.KEEP_UP, Role.BUFF, 2, lives="placed"),
            _made("raging_blow", SkillKind.ATTACK, Role.FILLER, 100))


@pytest.fixture
def hero(monkeypatch: pytest.MonkeyPatch) -> ClassData:
    """A made-up class that moves as the table's first one does, so that the map stays walkable."""
    data = ClassData("hero", "Hero", Kanna, KANNA_MOVES, HERO_KIT)
    monkeypatch.setitem(CLASS_TABLE, "hero", data)
    return data


def test_made_up_class(hero, tmp_path):
    plan = _stop_changed(_stop_changed(_plan(class_key="hero"), 1, place=("soul_blade",)), 2, place=("summon_oni",))
    kit = _kit("soul_blade", "raging_blow", skills=HERO_KIT)

    assert _check(plan, kit=kit) == [Problem("stop 2 at (82, 60)", (
        "The skill 'summon_oni' is not a skill of Hero. Correct the name in fossil_foundry_2.hero.farm.json, or remove it."))]
    csv = _map(tmp_path, _row(140, 10, "blue_node"))
    far = _check(_plan((*STOPS, (140, 10)), class_key="hero"), _graph(csv), kit=kit)
    assert far[0].text.startswith("Hero cannot get from stop 7 ")


# --- the notes -------------------------------------------------------------------------------------------------------

def _notes(plan: FarmPlan, rg: RouteGraph | None = None, kit: ActiveKit = ATTACKER) -> list[str]:
    rg = rg or _graph()
    assert _check(plan, rg, kit=kit) == []
    return farm_notes(plan, rg, kit)


def test_a_sound_plan_with_nothing_measured_has_one_note():
    assert _notes(_plan()) == [NOT_REACHED]


def test_without_a_farm_file_the_way_of_attacking_is_said_and_no_text_names_the_file(tmp_path):
    mode, portals, _reach = _notes(_plan(after_move_skill=True))
    assert mode == "No farm points for this map: the bot attacks once after every teleport."
    assert portals.startswith("Helix does not know where this map's portals are.")
    far = _check(_plan((*STOPS, (140, 10)), after_move_skill=True), _graph(_map(tmp_path, _row(140, 10, "blue_node"))))
    other = _check(_plan(STOPS[:-1], after_move_skill=True))
    assert far and other
    assert not [problem.text for problem in (*far, *other) if "farm points" in problem.text]


def test_a_measured_plan_has_no_note():
    reach = Reach(300, 100, 100, 100)
    scale = _plan(game_px_per_minimap_px=16.0)

    assert _notes(scale, kit=_kit("soul_shatter_dance", reach=reach)) == []
    assert _notes(scale) == [NOT_REACHED]   # the attack's reach is not known
    assert _notes(_plan(), kit=_kit("soul_shatter_dance", reach=reach)) == [NOT_REACHED]   # nor the map's scale


def test_a_skill_that_is_no_attack_needs_no_reach():
    kit = _kit("soul_shatter_dance", reach=Reach(300, 100, 100, 100))
    kit = dataclasses.replace(kit, skills=(*kit.skills, *_kit("summon_oni").skills))

    assert _notes(_plan(game_px_per_minimap_px=16.0), kit=kit) == []


def test_an_empty_kit_is_a_note():
    plan = _stop_changed(_plan(game_px_per_minimap_px=16.0), 2, place=("warp",))

    assert _notes(plan, kit=_kit()) == ["The profile has no skills: the attacks and casts of the farm points are left out."]


def test_island_is_a_note(tmp_path):
    # (140, 10) has no link at all; (129, 25) falls down onto the floor, and nothing goes back up
    rg = _graph(_map(tmp_path, _row(140, 10), _row(129, 25, can_fall=True)))

    notes = _notes(_plan(), rg)

    assert notes == ["A rune there cannot be solved, because she cannot get from stop 1 to these nodes and back: "
                     "(140, 10), (129, 25).", NOT_REACHED]


def test_a_node_without_a_way_back_is_a_note(tmp_path):
    # she falls from (90, 60) onto (90, 110), and nothing goes back up
    rg = _graph(_map(tmp_path, _row(90, 60, can_fall=True), _row(90, 110)))
    top, pit = (next(n for n in rg.graph if n.minimap_position == p) for p in ((90, 60), (90, 110)))
    assert is_successful(rg.path(top, pit)) and not is_successful(rg.path(pit, top))

    assert _notes(_plan(), rg)[0].endswith("these nodes and back: (90, 110).")


def test_a_node_the_planner_has_no_place_to_move_from_is_an_island(tmp_path):
    # a ledge 4 px past the floor's end and 10 px down: the graph links the two ends both ways, but no platform lies
    # straight above or below the other's end, so no move is ever made. No other node is near enough to walk from
    rg = _graph(_map(tmp_path, _row(133, 70), _row(145, 70)))
    floor_end, ledge = (next(n for n in rg.graph if n.minimap_position == p) for p in ((129, 60), (133, 70)))
    assert is_successful(rg.path(floor_end, ledge)) and is_successful(rg.path(ledge, floor_end))

    notes = _notes(_plan(), rg)

    assert notes[0].endswith("these nodes and back: (133, 70), (145, 70).")


def test_twenty_cut_off_nodes_are_all_named(tmp_path):
    notes = _notes(_plan(), _graph(_map(tmp_path, *(_row(200 + 30 * i, 10) for i in range(20)))))

    assert notes[0].count("(") == 20 and notes[0].endswith(", (770, 10).")


def test_many_cut_off_nodes_are_one_short_line(tmp_path):
    rows = [_row(200 + 30 * i, 10) for i in range(23)]

    notes = _notes(_plan(), _graph(_map(tmp_path, *rows)))

    assert len(notes) == 2
    assert notes[0].count("(") == 20 and notes[0].endswith(", (770, 10) and 3 more.")


def test_a_placed_skill_that_no_stop_places_is_a_note(hero):
    plan = _stop_changed(_plan(class_key="hero", game_px_per_minimap_px=16.0), 3, place=("war_banner",))
    kit = _kit("soul_blade", "war_banner", "raging_blow", skills=HERO_KIT, reach=Reach(1, 1, 1, 1))

    assert _notes(plan, kit=kit) == ["Soul Blade stays where it is cast and no stop places it: it is never cast."]


def test_placed_skill_not_active_is_a_note(hero):
    plan = _plan(class_key="hero", game_px_per_minimap_px=16.0)
    plan = _stop_changed(_stop_changed(plan, 2, place=("war_banner",)), 6, place=("war_banner",))
    kit = _kit("raging_blow", skills=HERO_KIT, reach=Reach(1, 1, 1, 1))

    assert _notes(plan, kit=kit) == ["War Banner is placed at stop 2 and 6 but is not active (level, switched off or "
                                     "no key): it is left out."]
