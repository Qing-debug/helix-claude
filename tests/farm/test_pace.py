"""Extra attacks at the richest stop when a lap is shorter than one refill of 7.56 s (`src/farm/pace.py`,
DES-B2a 2.5)."""
from fakes import S
from src.farm.pace import Pace


def lap(pace: Pace, start_s: float, attacks: int = 0, extras: int = 0, took_s: float = 1.0) -> None:
    """A lap with `attacks` of the plan and `extras` on top, and the start of the next at `start_s`."""
    for n in range(attacks + extras):
        pace.attack_took(took_s, extra=n >= attacks)
    pace.lap_starts(round(start_s * S))


def test_none_before_the_first_counted_lap():
    pace = Pace(1.0)
    assert pace.extra() == 0
    lap(pace, 100.0)  # the first lap starts; nothing is measured yet
    assert pace.extra() == 0


def test_the_extras_are_left_out_of_the_lap_so_they_do_not_swing():
    pace = Pace(1.0)
    lap(pace, 100.0)
    lap(pace, 105.0, attacks=3)          # a lap of 5 s: the plan's attacks are part of it
    assert pace.extra() == 2             # 2.56 s are left, rounded down
    lap(pace, 112.0, attacks=3, extras=2)  # 7 s with the extras, 5 s without
    assert pace.extra() == 2


def test_a_spoiled_lap_keeps_the_last_value():
    pace = Pace(1.0)
    lap(pace, 100.0)
    lap(pace, 105.0)
    pace.spoil()
    lap(pace, 200.0)                     # a lap with a rune visit, a hold or a cut says nothing
    assert pace.extra() == 2
    lap(pace, 208.0)                     # a counted lap longer than a refill
    assert pace.extra() == 0


def test_slower_attacks_give_fewer_extras():
    pace = Pace(1.0)
    lap(pace, 100.0)
    lap(pace, 105.0, attacks=2, took_s=3.0)  # the mean moves an eighth each: 1.25, then 1.47 s
    assert pace.extra() == 1
