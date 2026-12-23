"""How good a farm plan is (DES-B8 §2.6 B), as arithmetic on the plan and the map's draft, to rank plans for one map and
class. It is no forecast of EXP. A spawn point holds at most one monster and is refilled once per `RESPAWN_S`, so a lap
of three waves collects one wave, and a lap shorter than a wave gains nothing."""
from collections.abc import Sequence
from dataclasses import dataclass

from src.farm.map_draft import MapDraft, spawn_count
from src.farm.plan import FarmPlan

RESPAWN_S = 7.56   # the game refills monsters this often [community figure, R1b §1b]


@dataclass(frozen=True)
class PlanScore:
    lap_s: float            # walking and attacking
    coverage: float         # spawns in reach of a stop with attacks / all spawns, 0 to 1
    kills_per_lap: float
    kills_per_hour: float
    ceiling: float          # kills per hour when every spawn point is emptied once per wave
    score: float            # kills_per_hour / ceiling, 0 to 1


def score_plan(plan: FarmPlan, draft: MapDraft, walk_s: float, lock_s: float, targets: float, hits_to_kill: float,
               *, moves_to: Sequence[float] | None = None) -> PlanScore:
    """`walk_s` is the mean lap without attacks, `lock_s` the time one attack holds her, `targets` the monsters one
    attack hits and `hits_to_kill` the attacks a monster takes. `moves_to` is the mean number of moves on the way to each
    stop (a stop's `move_attack` is drawn before each of them); None counts one move each. An attack on the way costs its
    time and is not counted as a kill. All spawns come from the draft, those in reach of a stop from the plan."""
    moves = [1.0] * len(plan.stops) if moves_to is None else moves_to
    attacks = sum(stop.attacks + stop.move_attack * count for stop, count in zip(plan.stops, moves, strict=True))
    lap_s = walk_s + attacks * lock_s
    spawns = sum(spawn_count(surface) for surface in draft.surfaces)
    if spawns == 0:
        return PlanScore(lap_s, 0.0, 0.0, 0.0, 0.0, 0.0)
    killed = sum(min(stop.spawn_points, stop.attacks * targets / hits_to_kill) for stop in plan.stops)
    kills_per_lap = min(killed, spawns) * min(1.0, lap_s / RESPAWN_S)   # a plan may count more than the draft
    kills_per_hour = 3600 / lap_s * kills_per_lap
    ceiling = 3600 / RESPAWN_S * spawns
    covered = sum(stop.spawn_points for stop in plan.stops if stop.attacks)
    return PlanScore(lap_s, min(1.0, covered / spawns), kills_per_lap, kills_per_hour, ceiling,
                     kills_per_hour / ceiling)
