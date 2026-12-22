"""Tests for src.rune_solver.policy (DES-B5b unit V1): `RunePolicy.decide` says whether a rune is visited now.

`decide` is pure, so every test builds the two facts it reads (`RuneView`, `FarmFacts`) by hand. `_play` runs a whole
hour of farming legs and visits through it (the table of DES-B5b 2.1).
"""
import math
import subprocess
import sys
from pathlib import Path

import pytest

from src.rune_solver.policy import FarmFacts, RunePolicy, RuneStep, RuneView, VisitLimit

REPO = Path(__file__).resolve().parents[2]
NS = 1_000_000_000
MIN = 60 * NS


def _view(rune=1, present=True, first_seen_ns=0, visits=0, tries=0, last_visit_end_ns=None) -> RuneView:
    return RuneView(rune, present, first_seen_ns, visits, tries, last_visit_end_ns, None)


def _facts(now_ns=MIN, laps_since_visit=0, farmed_s=0.0, exp_came=False) -> FarmFacts:
    return FarmFacts(now_ns, laps_since_visit, farmed_s, exp_came)


def test_the_defaults_are_the_profile_numbers():
    p = RunePolicy()
    assert (p.max_tries, p.visit_s, p.laps_between, p.rune_end_min, p.quiet_s, p.late_every_s,
            p.after_rune_wait_s) == (4, 120.0, 1, 20.0, 120.0, 300.0, 7.0)
    assert p.limit() == VisitLimit(4, 120.0) == VisitLimit()


def test_limit_is_the_policys_own_numbers():
    assert RunePolicy(max_tries=2, visit_s=30).limit() == VisitLimit(max_tries=2, max_s=30)


def test_no_rune_farms():
    assert RunePolicy().decide(_view(rune=None, first_seen_ns=None, present=False), _facts()) is RuneStep.FARM
    assert RunePolicy().decide(_view(rune=None), _facts()) is RuneStep.FARM
    assert RunePolicy().decide(_view(first_seen_ns=None), _facts()) is RuneStep.FARM


def test_not_present_farms():
    """Also when everything else would say go, or end the run."""
    p = RunePolicy()
    assert p.decide(_view(present=False), _facts()) is RuneStep.FARM
    old = _view(present=False, visits=3, last_visit_end_ns=0)
    assert p.decide(old, _facts(now_ns=40 * MIN, farmed_s=999.0)) is RuneStep.FARM


def test_a_rune_with_no_visit_is_visited():
    assert RunePolicy().decide(_view(), _facts()) is RuneStep.GO


def test_a_visit_with_no_end_stamp_counts_as_no_visit():
    assert RunePolicy().decide(_view(visits=1), _facts()) is RuneStep.GO


def test_first_visit_even_after_minute_20():
    p = RunePolicy()
    assert p.decide(_view(), _facts(now_ns=30 * MIN, farmed_s=999.0, exp_came=False)) is RuneStep.GO


def test_one_lap_of_farming_between_two_visits():
    p = RunePolicy()
    view = _view(visits=1, last_visit_end_ns=MIN)
    assert p.decide(view, _facts(now_ns=2 * MIN, laps_since_visit=0)) is RuneStep.FARM
    assert p.decide(view, _facts(now_ns=2 * MIN, laps_since_visit=1)) is RuneStep.GO
    assert RunePolicy(laps_between=0).decide(view, _facts(now_ns=2 * MIN, laps_since_visit=0)) is RuneStep.GO
    assert RunePolicy(laps_between=2).decide(view, _facts(now_ns=2 * MIN, laps_since_visit=1)) is RuneStep.FARM


def test_late_starts_at_rune_end_min_after_the_first_sighting():
    p = RunePolicy()
    first = 5 * MIN
    view = _view(first_seen_ns=first, visits=1, last_visit_end_ns=first)
    young = _facts(now_ns=first + 20 * MIN - 1, laps_since_visit=1)
    late = _facts(now_ns=first + 20 * MIN, laps_since_visit=1)
    assert p.decide(view, young) is RuneStep.GO
    assert p.decide(view, late) is RuneStep.FARM
    assert RunePolicy(rune_end_min=10).decide(view, _facts(now_ns=first + 10 * MIN, laps_since_visit=1)) is RuneStep.FARM


def test_late_waits_for_two_quiet_minutes():
    p = RunePolicy()
    view = _view(visits=1, last_visit_end_ns=0)
    for exp_came in (False, True):
        facts = _facts(now_ns=30 * MIN, laps_since_visit=9, farmed_s=119.9, exp_came=exp_came)
        assert p.decide(view, facts) is RuneStep.FARM


def test_late_without_exp_ends_the_run():
    p = RunePolicy()
    view = _view(visits=1, last_visit_end_ns=0)
    assert p.decide(view, _facts(now_ns=30 * MIN, farmed_s=120.0, exp_came=False)) is RuneStep.END


def test_late_with_exp_goes_every_5_minutes():
    p = RunePolicy()
    end = 25 * MIN
    view = _view(visits=4, last_visit_end_ns=end)
    due = 300 * NS
    facts = _facts(now_ns=end + due - 1, laps_since_visit=9, farmed_s=299.0, exp_came=True)
    assert p.decide(view, facts) is RuneStep.FARM
    facts = _facts(now_ns=end + due, laps_since_visit=0, farmed_s=300.0, exp_came=True)
    assert p.decide(view, facts) is RuneStep.GO


def _exp_factor(age_s: float) -> float:
    """What an unsolved rune of that age leaves of the EXP (DES-B5b 2.1, R1b 2.4)."""
    minutes = age_s / 60
    return 1 if minutes < 5 else 0.5 if minutes < 10 else 0.35 if minutes < 15 else 0.2 if minutes < 20 else 0


def _play(real: bool, visit_s: float, leg_s: float = 2.6, stops: int = 5, limit_min: float = 60):
    """A run with the rune seen at time 0 and never solved: legs of `leg_s`, `stops` of them a lap, visits of
    `visit_s`. A real rune's EXP falls with its age; a false sighting's does not. Returns (the minute the run ended or
    None, visits, the share of the time spent in visits)."""
    p = RunePolicy()
    t = 0.0
    in_visits = 0.0
    legs = visits = 0
    last_end = None
    farmed = 0.0
    came = False
    while t < limit_min * 60:
        t += leg_s
        legs += 1
        farmed += leg_s
        if not real or _exp_factor(t) > 0:
            came = True
        step = p.decide(_view(visits=visits, last_visit_end_ns=last_end),
                        FarmFacts(round(t * NS), legs // stops, farmed, came))
        if step is RuneStep.END:
            return round(t / 60, 1), visits, round(in_visits / t, 2)
        if step is RuneStep.GO:
            t += visit_s
            in_visits += visit_s
            visits += 1
            last_end = round(t * NS)
            legs = 0
            farmed = 0.0
            came = False
    return None, visits, round(in_visits / t, 2)


def test_a_played_hour():
    assert _play(real=True, visit_s=66)[:2] == (22.9, 16)
    assert _play(real=True, visit_s=120)[:2] == (24.0, 10)
    assert _play(real=True, visit_s=66, leg_s=30)[0] == 21.6
    assert _play(real=False, visit_s=66) == (None, 22, 0.4)
    assert _play(real=False, visit_s=120) == (None, 15, 0.5)


@pytest.mark.parametrize(("field", "value", "text"), [
    ("max_tries", 0, "rune.max_tries must be a whole number of at least 1, got 0"),
    ("max_tries", 2.5, "rune.max_tries must be a whole number of at least 1, got 2.5"),
    ("max_tries", True, "rune.max_tries must be a whole number of at least 1, got True"),
    ("laps_between", -1, "rune.laps_between must be a whole number of at least 0, got -1"),
    ("visit_s", math.nan, "rune.visit_s must be a number of at least 1, got nan"),
    ("visit_s", math.inf, "rune.visit_s must be a number of at least 1, got inf"),
    ("rune_end_min", 0.5, "rune.rune_end_min must be a number of at least 1, got 0.5"),
    ("quiet_s", True, "rune.quiet_s must be a number of at least 1, got True"),
    ("late_every_s", "7", "rune.late_every_s must be a number of at least 0, got '7'"),
    ("after_rune_wait_s", -1, "rune.after_rune_wait_s must be a number of at least 0, got -1"),
    ("after_rune_wait_s", None, "rune.after_rune_wait_s must be a number of at least 0, got None"),
])
def test_bad_numbers_name_the_field(field, value, text):
    with pytest.raises(ValueError) as error:
        RunePolicy(**{field: value})
    assert str(error.value) == text


def test_the_least_values_and_whole_numbers_for_floats_are_accepted():
    """A profile is JSON, so `7` is meant where a float is (DES-B5b 2.1)."""
    p = RunePolicy(max_tries=1, visit_s=1, laps_between=0, rune_end_min=1, quiet_s=1, late_every_s=0,
                   after_rune_wait_s=0)
    assert p.limit() == VisitLimit(1, 1)


def test_a_wrong_field_name_is_a_type_error():
    with pytest.raises(TypeError):
        RunePolicy(max_trys=3)


@pytest.mark.parametrize("module", ["src.rune_solver.policy", "src.rune_solver.rune_book"])
def test_import_loads_no_capture_model_or_session_module(module):
    """Each loads `attempt_log` and itself, so no capture, model, session, watch or trip module."""
    code = (
        "import sys; sys.path.insert(0, '.')\n"
        f"import {module}\n"
        "heavy = ('ultralytics', 'torch', 'bettercam', 'cv2', 'numpy')\n"
        "print(sorted(m for m in sys.modules if m.startswith('src') or m in heavy))\n")
    done = subprocess.run([sys.executable, "-I", "-c", code], cwd=REPO, capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == str(sorted(["src", "src.rune_solver", "src.rune_solver.attempt_log", module]))
