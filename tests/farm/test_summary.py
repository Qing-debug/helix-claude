"""The reading and judging of a run folder (DES-B9 2.2 to 2.5). Expected numbers are counted by hand from `good_run`:
10 minutes, 10 EXP a second."""

import json
from dataclasses import replace

import pytest

from src.farm import records, summary
from src.farm.farm_log import FarmLog
from src.route.session import StopReport
from run_folder import (END_S, T0, TIMER, at, cast, good_run, hud, release, seen, visit, write_run)


@pytest.fixture(autouse=True)
def full_pictures(monkeypatch):
    monkeypatch.setattr(summary, "full_pace_hours", lambda folder: END_S / 3600)


def _summary(tmp_path, run, end: StopReport | None = TIMER, lost: int | None = 0, pictures=True):
    out = write_run(tmp_path / "run", run)
    if pictures:
        (out / "pictures").mkdir(exist_ok=True)
        (out / "pictures" / "session.json").write_text("{}")
    return summary.summarize_run(out, end, lost)


def _checks(result: dict) -> dict[str, str]:
    return {check["name"]: check["result"] for check in result["checks"]}


def _value(result: dict, name: str) -> str:
    return next(check["value"] for check in result["checks"] if check["name"] == name)


def _without(run: dict, kind: type) -> None:
    run["lines"] = [line for line in run["lines"] if not isinstance(line, kind)]


def _huds(run: dict, points) -> None:
    _without(run, records.HudRecord)
    run["lines"] += [points(s) for s in range(END_S + 1)]


def test_a_good_run(tmp_path):
    result = _summary(tmp_path, good_run())
    assert {name: res for name, res in _checks(result).items() if res != "ok"} == {}
    assert result["minutes"] == 9.98                             # from the first sent cast, 1.1 s
    assert result["laps"] == 9 and result["laps_cut"] == 0          # lap 0 is the way there
    assert result["lap_s"] == {"median": 50.0, "p90": 50.0}
    assert result["release"] == {"ms": 63.0, "after_ms": 63.0, "source": "timer"}
    assert (result["code"], result["reason"], result["class_key"]) == (0, "stopped", "c")
    # from the reading before the first sent cast (1.1 s) to the end: 600 readings of 10 points, the first at 1 s
    assert result["exp_gained"] == 5990
    assert result["exp_per_hour"] == pytest.approx(5990 * 3600 / 598.9, abs=1)
    assert result["casts"]["sum"]["up"] == 1.0 and result["casts"]["atk"]["gap_s_median"] == 2.0
    assert len(result["timeline"]) < 10 and result["timeline"][-1] == "9:58 end: stopped, all keys up after 63 ms"


def test_exp_over_a_level_up(tmp_path):
    run = good_run()
    # level 50 holds 8000 points (fraction 0.5 of the reading before): 4000 more, then 7 on level 51
    run["lines"] = [cast(0), hud(0, 3000), hud(5, 4000), hud(10, 7, level=51)]
    del run["stop"]
    result = _summary(tmp_path, run)
    assert result["exp_gained"] == 1000 + 4000 + 7
    assert (result["level_start"], result["level_end"]) == (50, 51)


def test_unreadable_points_are_bridged(tmp_path):
    run = good_run()
    _huds(run, lambda s: hud(s, None if 100 <= s < 110 else 1000 + 10 * s))
    result = _summary(tmp_path, run)
    assert result["exp_gained"] == 5990 and result["exp_unreadable"] == pytest.approx(10 / 598.9, abs=1e-4)


@pytest.mark.parametrize(("blind_s", "rate", "check"), [(29, True, "ok"), (31, False, "bad")])
def test_over_5_percent_unreadable_has_no_rate(tmp_path, blind_s, rate, check):
    run = good_run()
    _huds(run, lambda s: hud(s, None if 100 <= s < 100 + blind_s else 1000 + 10 * s))
    result = _summary(tmp_path, run)
    assert result["exp_gained"] == 5990
    assert (result["exp_per_hour"] is not None) == rate
    assert _checks(result)["exp_readable"] == check


@pytest.mark.parametrize(("trigger", "minutes"), [
    (at(330), 5.48),            # the stop, from the first sent cast at 1.1 s
    (T0 * 1000, 9.96),          # a stamp of another clock: the end of the last leg, 599 s
    (None, 9.96),
])
def test_the_time_runs_from_the_first_sent_cast_to_the_stop(tmp_path, trigger, minutes):
    run = good_run()
    run["lines"] += [cast(0, error="refused"), records.HoldRecord(at(-30), 1, 1, None, "before", at(-29))]
    run["stop"]["trigger_ns"] = trigger
    assert _summary(tmp_path, run)["minutes"] == minutes


def test_the_plain_rate_leaves_out_visit_and_double_exp(tmp_path):
    run = good_run()
    # 20 minutes, 10 points a second, 30 while the double EXP of the rune solved at 420 s runs (180 s)
    total = [1000]
    for s in range(1, 1201):
        total.append(total[-1] + (30 if 420 < s <= 600 else 10))
    run["lines"] = [cast(0), seen(400), visit(400, 420)] + [hud(s, total[s]) for s in range(1201)]
    run["stop"]["trigger_ns"] = at(1200)
    run["legs"] = [{"type": "leg", "outcome": "reached", "start_ns": at(430), "end_ns": at(435)}]
    result = _summary(tmp_path, run)
    assert result["exp_per_hour"] == pytest.approx((12000 + 3600) * 3600 / 1199.9, abs=1)
    assert result["exp_per_hour_plain"] == 36004  # 10,000 points in 999.9 s without 400 to 600 s


def test_the_seconds_add_up_and_the_stronger_part_wins(tmp_path):
    run = good_run()
    run["lines"] = [cast(0), visit(50, 70), cast(20), hud(100, 1)]
    run["stop"]["trigger_ns"] = None
    run["legs"] = [{"type": "leg", "outcome": "reached", "start_ns": at(80), "end_ns": at(100)}]
    run["steps"] = [{"ev": "planned", "t_ns": at(19)}, {"ev": "sent", "t_ns": at(22)},
                    {"ev": "settled", "t_ns": at(25)}]
    seconds = _summary(tmp_path, run)["seconds"]
    # from 0.1 s to 100 s. Each cast is 0.1 s plus 0.6 s of lock, the first from 0 (0.6 s of it inside the run);
    # the rune lasts to the next leg; the cast at 20 s cuts 0.7 s out of the move of 19 to 22 s
    assert seconds == {"rune": 30.0, "cast": pytest.approx(1.3), "move": pytest.approx(2.3), "settle": 3.0,
                       "other": pytest.approx(99.9 - 30 - 1.3 - 2.3 - 3)}


def test_cut_laps_do_not_count(tmp_path):
    run = good_run()
    run["laps"][3]["cut"] = True
    run["laps"][4]["all_reached"] = False
    run["laps"][4]["end_ns"] = at(299)  # not a time of a whole lap
    result = _summary(tmp_path, run)
    assert (result["laps"], result["laps_cut"], result["lap_s"]["p90"]) == (8, 1, 50.0)


def test_a_walk_without_a_farm_log_is_null_not_zero(tmp_path):
    run = good_run()
    result = _summary(tmp_path, {"laps": run["laps"], "legs": run["legs"]}, end=None, lost=None, pictures=False)
    assert (result["laps"], result["legs"], result["legs_failed"]) == (9, 100, 0)
    for field in ("code", "reason", "minutes", "exp_gained", "exp_per_hour", "casts", "drinks", "holds", "runes_seen",
                  "hp_lowest", "release", "lost_lines"):
        assert result[field] is None, field
    assert set(result["seconds"].values()) == {None}
    assert {name for name, res in _checks(result).items() if res == "ok"} == {"legs"}
    assert {name for name, res in _checks(result).items() if res == "bad"} == {
        "ended_as_planned", "log_whole", "pictures"}
    assert "no farm.jsonl" in result["timeline"]


def _spoil_exp_readable(run):
    _huds(run, lambda s: hud(s, None if s < 100 else 1000 + 10 * s))


def _spoil_no_gain(run):
    _huds(run, lambda s: hud(s, 1000 + 10 * min(s, 300)))


def _spoil_death(run):
    run["lines"].append(records.SafetyRecord(at(500), -1, -1, None, "died", "She died.", True))


def _spoil_casts(run):
    run["lines"] += [cast(s, error="refused") for s in range(10, 80, 10)]        # 7 of 327


def _spoil_keep_up(run):
    run["lines"] = [x for x in run["lines"] if not (isinstance(x, records.CastRecord) and x.skill == "sum"
                                                    and x.t_ns > at(400))]


def _spoil_unused(run):
    run["session"]["farm"]["kit"]["never"] = {"kind": "ATTACK"}


def _spoil_keys(run):
    _without(run, records.ReleaseRecord)
    run["lines"].append(release(312))


def _spoil_legs(run):
    for leg in run["legs"][:3]:
        leg["outcome"] = "timed_out"


def _spoil_silence(run):
    run["steps"] = []
    run["lines"] = [x for x in run["lines"] if not (isinstance(x, records.CastRecord) and at(200) < x.t_ns < at(217))]
    run["steps"] = [{"ev": "sent", "t_ns": at(s)} for s in range(0, END_S, 10) if s != 210]


def _spoil_potions(run):
    run["lines"] += [records.DrinkRecord(at(s), 1, 1, None, "hp", 0.3, at(s), None) for s in (100, 102, 105)]


def _spoil_supplies(run):
    run["lines"].append(records.SafetyRecord(at(500), -1, -1, None, "supplies", "No potions.", True))


@pytest.mark.parametrize(("spoil", "name"), [
    (_spoil_exp_readable, "exp_readable"), (_spoil_no_gain, "exp_every_2_min"), (_spoil_death, "no_death"),
    (_spoil_casts, "casts_sent"), (_spoil_keep_up, "keep_ups"), (_spoil_unused, "skills_used"),
    (_spoil_keys, "keys_released"), (_spoil_legs, "legs"), (_spoil_silence, "no_silence"),
    (_spoil_potions, "potions"), (_spoil_supplies, "potions"),
])
def test_each_check_turns_bad(tmp_path, spoil, name):
    run = good_run()
    spoil(run)
    assert _checks(_summary(tmp_path, run))[name] == "bad"


@pytest.mark.parametrize(("end", "source", "result"), [
    (TIMER, "timer", "ok"), (TIMER, "f12", "bad"), (replace(TIMER, reason="max_laps"), None, "ok"),
    (replace(TIMER, reason="plan_done"), None, "ok"), (replace(TIMER, code=20, reason="died"), "died", "bad"),
    (None, "timer", "bad"),
])
def test_ended_as_planned(tmp_path, end, source, result):
    run = good_run()
    run["stop"]["trigger_source"] = source
    assert _checks(_summary(tmp_path, run, end=end))["ended_as_planned"] == result


def test_a_spoiled_log_and_short_pictures(tmp_path, monkeypatch):
    monkeypatch.setattr(summary, "full_pace_hours", lambda folder: 0.9 * END_S / 3600)
    run = good_run()
    out = write_run(tmp_path / "run", run)
    with (out / "farm.jsonl").open("ab") as file:
        file.write(b'{"kind": "cast", "t_ns": 1')  # cut off by a crash
    checks = _checks(_summary(tmp_path, {}))
    assert (checks["log_whole"], checks["pictures"]) == ("bad", "bad")
    assert _checks(_summary(tmp_path, {}, lost=1))["log_whole"] == "bad"


# --- runes ----------------------------------------------------------------------------------------------------------

def _rune(result):
    return _checks(result)["rune_visited"], _checks(result)["runes_solved"]


def test_a_rune_never_visited_is_bad(tmp_path):
    run = good_run()
    run["lines"].append(seen(100))
    result = _summary(tmp_path, run)
    assert result["runes_seen"] == 1 and result["runes_solved"] == 0
    assert result["runes"][0]["visits"] == 0 and result["runes"][0]["outcome"] is None
    assert _rune(result) == ("bad", "bad")


@pytest.mark.parametrize(("solve_runes", "watch", "expected"), [
    (True, T0, "ok"), (False, T0, "unknown"), (True, None, "unknown")])
def test_no_rune_seen_is_ok_only_with_a_running_watch(tmp_path, solve_runes, watch, expected):
    run = good_run()
    run["session"]["farm"]["solve_runes"] = solve_runes
    run["stop"]["watch_started_ns"] = watch
    assert _rune(_summary(tmp_path, run)) == (expected, expected)


def test_a_dead_rune_watch_makes_an_ok_unknown_and_leaves_a_bad_one(tmp_path):
    run = good_run()
    died = records.RuneWatchRecord(at(400), -1, -1, None, "it broke")
    run["lines"] += [seen(100), visit(110, 130), died]
    result = _summary(tmp_path, run)
    assert _rune(result) == ("unknown", "unknown")
    assert _value(result, "runes_solved") == "the rune watch stopped working at 6:38: it broke"
    run["lines"].append(seen(200, rune=2))
    assert _rune(_summary(tmp_path / "b", run)) == ("bad", "bad")


def test_a_rune_from_before_the_start_counts_from_the_start(tmp_path):
    run = good_run()
    run["lines"] += [records.RuneSeenRecord(at(-60), 0, 0, None, 1, at(-60)), visit(25, 100)]
    result = _summary(tmp_path, run)
    assert _rune(result) == ("ok", "ok") and result["runes"][0]["at_start"] is True
    assert result["runes"][0]["to_solve_s"] == 160.0  # counted from the first sighting all the same


def test_a_rune_too_late_to_be_solved_is_not_judged(tmp_path):
    run = good_run()
    run["lines"].append(seen(500))
    result = _summary(tmp_path, run)
    assert _rune(result) == ("ok", "ok") and result["runes"][0]["too_late"] is True


@pytest.mark.parametrize(("visit_at", "expected"), [(120, "ok"), (140, "bad")])
def test_a_rune_in_a_run_without_a_cast_counts_from_first_seen(tmp_path, visit_at, expected):
    run = good_run()
    _without(run, records.CastRecord)
    run["lines"] += [seen(100), records.RuneVisitRecord(at(visit_at), 1, 1, None, 1, at(100), at(150), 1, 1, "solved")]
    assert _checks(_summary(tmp_path, run))["rune_visited"] == expected


def test_holds_are_counted_by_reason(tmp_path):
    run = good_run()
    run["lines"] += [records.HoldRecord(at(s), 1, 1, None, why, at(s + 2)) for s, why in
                     ((100, "menu"), (200, "menu"), (300, "blind"))]
    result = _summary(tmp_path, run)
    assert result["holds"] == {"count": 3, "seconds": 6.0, "reasons": {"menu": 2, "blind": 1}}
    assert sum("hold of 2.0 s: menu" in line for line in result["timeline"]) == 1


def test_a_long_timeline_is_cut_in_the_middle_and_keeps_the_dead_watch(tmp_path):
    run = good_run()
    run["lines"] += [records.SafetyRecord(at(s), -1, -1, None, "x", str(s), False) for s in range(300)]
    run["lines"].append(records.RuneWatchRecord(at(150), -1, -1, None, "it broke"))
    timeline = _summary(tmp_path, run)["timeline"]
    assert len(timeline) <= 200
    assert any("rune watch stopped" in line for line in timeline) and any("entries left out" in x for x in timeline)


# --- the keys -------------------------------------------------------------------------------------------------------

@pytest.mark.parametrize(("ms", "stop", "lost", "result", "value"), [
    (200.0, {}, 0, "ok", "stopped by timer: all keys up after 200 ms"),
    (200.1, {}, 0, "bad", "TOO SLOW: stopped by timer, all keys up only after 200 ms"),
    (4210.0, {"link_repair": {"tapped": ["RIGHT"], "left": [], "why": None}}, 0, "bad", "stopped by timer, but the Bluetooth "
     "link had broken: all keys up only after 4210 ms, when Helix had connected again and lifted them"),
    (None, {}, 0, "bad", "the board never confirmed that the keys were up"),
    (None, {"trigger_source": "link_down"}, 0, "unknown", "the link was down, so the board could not answer"),
    (None, {"reason": "link_down"}, 0, "unknown", "the link was down, so the board could not answer"),
    (None, {"reason": "cancelled"}, 0, "unknown", "stopped before the farming began"),
    (None, {}, 1, "unknown", "the line may be lost"),
    (None, {"trigger_ns": None}, 1, "unknown", "nothing stopped the run from outside, nothing to time"),
    (None, {"reason": "off_map"}, 0, "unknown", "nothing stopped the run from outside, nothing to time"),
    (-1.0, {}, 0, "unknown", "two clocks"),
])
def test_keys_released(tmp_path, ms, stop, lost, result, value):
    run = good_run()
    _without(run, records.ReleaseRecord)
    if ms is not None:
        run["lines"].append(release(ms))
    run["stop"] |= stop
    judged = _summary(tmp_path, run, lost=lost)
    assert (_checks(judged)["keys_released"], _value(judged, "keys_released")) == (result, value)


def test_the_keys_count_from_the_first_safety_line(tmp_path):
    run = good_run()
    _without(run, records.ReleaseRecord)
    run["lines"] += [release(63, "human_input"),
                     records.SafetyRecord(at(END_S - 0.2), -1, -1, None, "human_input", "", True)]
    result = _summary(tmp_path, run)
    assert result["release"]["ms"] == 263.0 and _checks(result)["keys_released"] == "bad"


# --- close ----------------------------------------------------------------------------------------------------------

def test_close_writes_the_summary(tmp_path):
    write_run(tmp_path, good_run(), close=True)
    result = json.loads((tmp_path / "farm_summary.json").read_text(encoding="utf-8"))
    assert (result["code"], result["lost_lines"], result["exp_gained"]) == (0, 0, 5990)


def test_a_broken_summary_is_a_failure_and_never_raises(tmp_path, monkeypatch):
    def broken(run):
        raise KeyError("t_ns")

    monkeypatch.setattr(summary, "summarize", broken)
    log = FarmLog()
    log.open(tmp_path)
    assert "t_ns" in log.close(TIMER).failure()
    assert not (tmp_path / "farm_summary.json").exists()


@pytest.mark.parametrize("then, outcome, solved, visited", [
    ([visit(60, 70), visit(90, 100, outcome="failed")], "failed", "bad", "ok"),  # the first answer was wrong after all
    ([visit(60, 70), visit(90, 100)], "solved", "ok", "ok"),
    ([visit(60, 70), visit(90, 100, outcome="rune_gone")], "solved", "ok", "ok"),
    ([replace(visit(60, 61, outcome="rune_gone"), rounds=0)], None, "bad", "bad")])  # nobody went there
def test_a_rune_counts_as_solved_and_as_visited_only_when_it_was(tmp_path, then, outcome, solved, visited):
    run = good_run()
    run["lines"] += [seen(55), *then]
    result = _summary(tmp_path, run)
    checks = _checks(result)
    assert (result["runes"][0]["outcome"], checks["runes_solved"], checks["rune_visited"]) == (outcome, solved, visited)
