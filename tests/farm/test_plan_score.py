"""The score of a farm plan (DES-B8 §2.6 B, unit U3): arithmetic on a plan and its draft. Every map here is made up."""
import dataclasses

import pytest

from src.farm.map_draft import MapDraft, Surface
from src.farm.plan import FarmPlan, StopPlan
from src.farm.plan_score import RESPAWN_S, PlanScore, score_plan


def draft(*spawns: int) -> MapDraft:
    """One surface per number of spawns."""
    surfaces = tuple(Surface(f"surface {i}", ((0, i), (60, i)), True, n, "both") for i, n in enumerate(spawns))
    return MapDraft("made_up", (100, 60), surfaces, (), (), ())


def plan(*stops: tuple[int, int], move_attack: float = 0.0) -> FarmPlan:
    """One stop per (attacks, spawn_points)."""
    return FarmPlan(
        map_csv="made_up.csv", map_sha256="0" * 64, minimap_size=(100, 60), class_key="made_up",
        stops=tuple(StopPlan(i, (i, 0), attacks, None, (), points, move_attack)
                    for i, (attacks, points) in enumerate(stops)),
        safe_spot=None, portals=(), game_px_per_minimap_px=None)


def test_the_arithmetic() -> None:
    """The worked numbers of DES-B8 §2.8: 7 stops of 2 attacks each, 43 spawns, 6 targets, 2 casts to kill."""
    made = plan((2, 3), (2, 3), (2, 3), (2, 2), (2, 4), (2, 3), (2, 3))

    score = score_plan(made, draft(35, 8), walk_s=13.9, lock_s=0.7, targets=6, hits_to_kill=2)

    assert score.lap_s == pytest.approx(13.9 + 14 * 0.7)
    assert score.kills_per_lap == pytest.approx(21)
    assert score.kills_per_hour == pytest.approx(3600 / 23.7 * 21)
    assert score.ceiling == pytest.approx(3600 / 7.56 * 43)
    assert score.score == pytest.approx(score.kills_per_hour / score.ceiling)
    assert round(score.score, 2) == 0.16
    assert score.coverage == pytest.approx(21 / 43)


def test_attacks_limit_the_kills_of_a_stop() -> None:
    # one attack that needs 3 hits kills 6 / 3 = 2 of the 4 monsters in reach
    score = score_plan(plan((1, 4), (0, 3)), draft(7), walk_s=20, lock_s=1, targets=6, hits_to_kill=3)

    assert score.kills_per_lap == pytest.approx(2)
    assert score.coverage == pytest.approx(4 / 7)


def test_move_attacks_add_to_the_lap() -> None:
    made = plan((1, 2), (1, 2), move_attack=0.5)

    one_move_each = score_plan(made, draft(4), walk_s=20, lock_s=1, targets=6, hits_to_kill=1)
    measured = score_plan(made, draft(4), walk_s=20, lock_s=1, targets=6, hits_to_kill=1, moves_to=(4.0, 2.0))

    assert one_move_each.lap_s == pytest.approx(20 + 2 + 0.5 + 0.5)
    assert measured.lap_s == pytest.approx(20 + 2 + 2 + 1)
    assert measured.kills_per_lap == one_move_each.kills_per_lap


def test_score_never_above_one_monster_per_point() -> None:
    """A spawn point holds one monster: more attacks, more targets and a lap under one wave gain nothing."""
    spawns = draft(3, 2)
    fast = score_plan(plan((20, 3), (20, 2)), spawns, walk_s=0.5, lock_s=0.01, targets=100, hits_to_kill=1)
    too_many_points = score_plan(plan((20, 30), (20, 20)), spawns, walk_s=30, lock_s=0.1, targets=100, hits_to_kill=1)

    assert fast.lap_s < RESPAWN_S
    assert fast.kills_per_lap == pytest.approx(5 * fast.lap_s / RESPAWN_S)
    assert fast.kills_per_hour == pytest.approx(fast.ceiling)
    assert fast.score == pytest.approx(1.0)
    assert too_many_points.kills_per_lap == pytest.approx(5)
    assert too_many_points.coverage == 1.0
    assert too_many_points.score < 1.0


def test_extra_stop_that_costs_more_lowers_score() -> None:
    spawns = draft(20)
    base = score_plan(plan((2, 5), (2, 5)), spawns, walk_s=10, lock_s=1, targets=6, hits_to_kill=2)
    # a third stop with one monster, which costs 8 s of walking and 2 s of attacks
    longer = score_plan(plan((2, 5), (2, 5), (2, 1)), spawns, walk_s=18, lock_s=1, targets=6, hits_to_kill=2)
    # a third stop with five monsters on the way, at 1 s of walking and 2 s of attacks
    cheaper = score_plan(plan((2, 5), (2, 5), (2, 5)), spawns, walk_s=11, lock_s=1, targets=6, hits_to_kill=2)

    assert longer.score < base.score < cheaper.score


def test_a_map_without_spawns_scores_zero() -> None:
    score = score_plan(plan((2, 0), (2, 0)), draft(0), walk_s=10, lock_s=1, targets=6, hits_to_kill=2)

    assert dataclasses.astuple(score) == dataclasses.astuple(PlanScore(14, 0.0, 0.0, 0.0, 0.0, 0.0))
