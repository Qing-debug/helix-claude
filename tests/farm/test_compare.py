"""Comparing runs (DES-B9 2.12, 2.13). The two tables of the spec are typed in; the other numbers are worked out by
hand."""

import json
import math
import random
from pathlib import Path

import pytest
from run_folder import at, cast, good_run, hud, visit, write_run
from scipy.stats import nct, t

from src.farm import records, summary
from src.farm.measure import compare
from src.farm.measure.compare import main


@pytest.fixture(scope="module")
def base(tmp_path_factory) -> dict:
    """The summary that a real close writes, so that the keys read here are the ones that are written."""
    out = write_run(tmp_path_factory.mktemp("base") / "run", good_run(), close=True)
    return json.loads((out / summary.SUMMARY).read_text(encoding="utf-8"))


def _a_run(folder: Path, base: dict, **fields) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / summary.SUMMARY).write_text(json.dumps(base | {"minutes": 30.0} | fields), encoding="utf-8")
    return folder


def _arms(tmp_path, base, a: list[int], b: list[int], last: dict | None = None, first: dict | None = None):
    """The command's arguments; `first` changes the first run of A, `last` the last run of B."""
    arms = []
    for name, values in (("a", a), ("b", b)):
        arms.append([_a_run(tmp_path / f"{name}{i}", base, exp_per_hour=value, exp_per_hour_plain=value)
                     for i, value in enumerate(values)])
    for folder, change in ((arms[0][0], first), (arms[1][-1], last)):
        if change:
            made = json.loads((folder / summary.SUMMARY).read_text())
            _a_run(folder, made | change, minutes=change.get("minutes", made["minutes"]))
    return ["--a", *map(str, arms[0]), "--b", *map(str, arms[1])]


@pytest.mark.parametrize(("a", "b", "shown", "verdict"), [
    # means 20800 and 23200, variance 640000 each: 2400 +- 2.776 * 653.2
    ([20000, 20800, 21600], [22400, 23200, 24000], "+11.5% of A (95 %: +2.8% to +20.3%)", "B is higher"),
    ([22400, 23200, 24000], [20000, 20800, 21600], "-10.3% of A (95 %: -18.2% to -2.5%)", "B is lower"),
    # unequal spreads: 1.47 degrees of freedom, so t = 12.706 (two equal arms' 4.303 would say "higher")
    ([20000, 22000], [33000, 37000], "+66.7% of A (95 %: -68.6% to +202.0%)",
     "no difference seen; these runs could only have shown one of about 60%"),
    # 3 % spread, two runs each: the spec's table says 17 %
    ([19576, 20424], [19576, 20424], "+0.0% of A",
     "no difference seen; these runs could only have shown one of about 17%"),
])
def test_two_versions(tmp_path, capsys, base, a, b, shown, verdict):
    assert main(_arms(tmp_path, base, a, b)) == 0
    out = capsys.readouterr().out
    assert f"B - A {shown}" in out and f"  {verdict}\n" in out and "without runes: " in out
    assert "warning" not in out


@pytest.mark.parametrize(("change", "said"), [
    ({"minutes": 29.0, "level_end": 51}, None),                     # both at the limit
    ({"minutes": 28.9}, "28.9 minutes"),
    ({"exp_per_hour": None}, "no yardstick"),
    ({"checks": [{"name": "ended_as_planned", "result": "bad", "value": "died (None)", "limit": ""}]},
     "did not end as planned: died"),
    ({"map_sha256": "other"}, "of one map"),
    ({"class_key": "d"}, "of one class"),
    ({"level_end": 52}, "from 50 to 52: more than one apart"),
])
def test_runs_that_may_not_be_compared(tmp_path, capsys, base, change, said):
    code = main(_arms(tmp_path, base, [20000, 20100], [21000, 21100], last=change))
    assert code == (0 if said is None else 2)
    assert said is None or said in capsys.readouterr().err


def test_one_run_or_one_run_twice_shows_no_spread(tmp_path, capsys, base):
    assert main(_arms(tmp_path, base, [20000, 20100], [21000])) == 2
    assert "at least 2 runs" in capsys.readouterr().err
    one, two = str(tmp_path / "a0"), str(tmp_path / "a1")
    assert main(["--a", one, one, "--b", two, str(tmp_path / "b0")]) == 2
    assert "named twice" in capsys.readouterr().err


def test_a_version_that_is_not_the_same_inside_is_named(tmp_path, capsys, base):
    other = {"git_head": "z", "profile": {"rune": {"after_rune_wait_s": 0}}}
    assert main(_arms(tmp_path, base, [20000, 20100], [21000, 21100], first=other)) == 0
    out = capsys.readouterr().out
    assert 'warning: the runs of A differ in git_head: "z", "y"' in out
    assert "warning: the runs of A differ in profile.rune.after_rune_wait_s: 0, missing" in out
    assert "the runs of B differ" not in out


def _rune_sd(lap_s: float, lap_spread: float) -> float:
    """The spread of one rune's minute (at double EXP) in rounds, when the EXP of a lap spreads by `lap_spread`."""
    return lap_spread * math.sqrt(lap_s / 60) * 120 / 1110


def test_the_two_tables_of_the_spec():
    for spread, row in {0.02: [11, 6, 5, 4], 0.03: [17, 9, 7, 5], 0.05: [28, 15, 12, 9]}.items():  # 2.12, % by n
        assert [round(100 * compare.detectable(spread, n, n)) for n in (2, 3, 4, 6)] == row
    for lap_s, row in {7.5: [7, 16, 30], 12.9: [10, 26, 50], 18.5: [14, 37, 71]}.items():  # 2.13, runes by spread
        assert [compare.runes_needed(_rune_sd(lap_s, spread)) for spread in (0.15, 0.25, 0.35)] == row


def test_the_t_tables_against_scipy():
    for df in [*range(1, 31), 31, 200]:
        limit = t.ppf(0.975, df)
        assert compare.t975(df) == pytest.approx(limit, abs=1e-3)
        below = nct.cdf(-limit, df, compare.seen(df))  # nan where it is nothing
        power = nct.sf(limit, df, compare.seen(df)) + (0 if math.isnan(below) else below)
        assert power == pytest.approx(0.8, abs=1e-3)


def test_a_1_percent_loss_is_found_and_none_is_rarely(tmp_path):
    rng, sd, minute = random.Random(1), _rune_sd(12.9, 0.25), 120 / 1110

    def found(loss: float) -> int:
        hits = 0
        for _ in range(200):
            zero = [rng.gauss(minute, sd) for _ in range(26)]
            seven = [rng.gauss(minute - loss, sd) for _ in range(26)]
            _, low, high = compare.interval(zero, seven)
            hits += low > 0 or high < 0
        return hits

    assert 140 <= found(11 / 1110) <= 180  # 5.5 s of double EXP lost: 70 to 90 % of 200 sets
    assert found(0) <= 20


# --- the minute after a solve ---------------------------------------------------------------------------------------

def _rune_run(end: int = 100, next_leg: tuple[int, int] = (15, 0), unread: range = range(0), extra=(),
              outcome: str = "solved") -> dict:
    """600 s at 10 EXP a second, none during a visit of 20 s that ends at `end`, 25 a second for the minute after it.
    `next_leg`: seconds after the visit and index of the next leg."""
    def points(s):
        return 1000 + 10 * (min(s, end - 20) + max(s - end - 60, 0)) + 25 * min(max(s - end, 0), 60)

    run = good_run()
    run["lines"] = [hud(s, points(s)) for s in range(601) if s not in unread]
    run["lines"] += [cast(s) for s in range(1, 600, 2)] + [visit(end - 20, end, outcome=outcome), *extra]
    run["legs"] = [{"type": "leg", "lap": 1, "leg": leg, "outcome": "reached", "start_ns": at(s), "end_ns": at(s + 5)}
                   for s, leg in ((end - 30, 2), (end + next_leg[0], next_leg[1]))]
    return run


def _record(kind, s: float, *rest):
    return kind(at(s), 1, 1, None, *rest)


DIED = _record(records.SafetyRecord, 130, "died", "", True)
VALUE = 1500 / (10 * 1110)


@pytest.mark.parametrize(("changes", "wait", "why"), [
    ({"extra": [_record(records.HoldRecord, 80, "x", at(99))]}, 7, None),
    ({"extra": [_record(records.HoldRecord, 159, "x", at(170))]}, 7, "a hold"),
    ({"extra": [DIED]}, 7, "she died"),
    ({"extra": [visit(150, 155, rune=2, outcome="given_up")]}, 7, "another rune visit"),
    ({"extra": [hud(130.5, 5, level=52)]}, 7, "cannot be counted"),   # two levels at once
    ({"end": 540}, 7, None),
    ({"end": 541}, 7, "the run ended"),
    ({"next_leg": (7, 0)}, 7, None),
    ({"next_leg": (6, 0)}, 7, "stop 1 was not reached"),     # no time for the wait
    ({"next_leg": (15, 3)}, 7, "stop 1 was not reached"),    # the lap went on
    ({"next_leg": (1, 3)}, 0, None),                         # with no wait there is no restart
    ({"extra": [visit(300, 310, outcome="given_up")]}, 7, "still there"),  # the same rune: not solved after all
    ({"unread": range(95, 106)}, 7, "no EXP reading"),
    ({"unread": range(155, 166)}, 7, "no EXP reading"),
])
def test_which_solved_runes_count(tmp_path, changes, wait, why):
    out = write_run(tmp_path / "run", _rune_run(**changes))
    values, left_out = compare.rune_values(summary.read_run(out).unwrap(), 10.0, wait)
    if why is None:
        assert left_out == [] and values == [pytest.approx(VALUE)]
    else:
        assert values == [] and len(left_out) == 1 and why in left_out[0]


def test_no_reading_during_the_visit(tmp_path):
    """Nobody looks at the bars from the interact key to the end of the visit: the first reading after it counts."""
    out = write_run(tmp_path / "run", _rune_run(unread=range(91, 101)))
    assert compare.rune_values(summary.read_run(out).unwrap(), 10.0, 7) == ([pytest.approx(1475 / 11100)], [])


def test_the_value_of_a_made_up_run(tmp_path, capsys, base):
    out = write_run(tmp_path / "run", _rune_run())
    _a_run(out, base, exp_per_hour_plain=36000, after_rune_wait_s=7.0)
    assert main(["--rune-wait", str(out)]) == 0
    assert "all runs, wait 7 s: runes used: 1, on average 13.51% of a rune round" in capsys.readouterr().out
    write_run(tmp_path / "given_up", _rune_run(outcome="given_up"))
    read = summary.read_run(tmp_path / "given_up").unwrap()
    assert compare.rune_values(read, 10.0, 7) == ([], [])


def _settings(tmp_path, base, monkeypatch, values: dict[float, list[float]]) -> list[str]:
    """One run for each setting, with these rune values."""
    monkeypatch.setattr(compare, "rune_values", lambda run, rate, wait: (values[wait], []))
    return ["--rune-wait", *(str(_a_run(tmp_path / f"w{wait:g}", base, after_rune_wait_s=wait, exp_per_hour_plain=36000,
                                        profile={"rune": {"after_rune_wait_s": wait}})) for wait in values)]


def _values(n: int, mean: float, apart: float = 0.01) -> list[float]:
    return [mean + apart * (-1) ** i for i in range(n)]


@pytest.mark.parametrize(("zero", "seven", "peek", "said", "not_said"), [
    (_values(26, 0.11), _values(26, 0.14), False, ["7 s against 0 s: +3.0 %", "more with 7 s"], ["NOT A RESULT"]),
    (_values(26, 0.14), _values(26, 0.11), False, ["-3.0 %", "more with 0 s"], []),
    (_values(26, 0.11), _values(26, 0.11), False,
     ["no difference of 1 % or more seen (so many runes could show one of about 0.8%): the 7 s stay"], ["Hong"]),
    (_values(25, 0.11), _values(30, 0.14), False, ["runes so far: 25 and 30", "could show now"],
     ["against", "average"]),
    (_values(25, 0.11), _values(30, 0.14), True, ["NOT A RESULT", "7 s against 0 s"], ["Hong", "seen"]),
    (_values(12, 0.11, 0.1), _values(12, 0.14, 0.1), False, ["give M16 up"], ["against"]),
])
def test_the_difference_is_printed_once_there_are_26_runes_of_each(tmp_path, capsys, monkeypatch, base, zero, seven,
                                                                    peek, said, not_said):
    args = _settings(tmp_path, base, monkeypatch, {0.0: zero, 7.0: seven})
    assert main(args + ["--peek"] * peek) == 0
    out = capsys.readouterr().out
    assert [text for text in said if text not in out] == []
    assert [text for text in [*not_said, "warning"] if text in out] == []


def test_three_settings_are_refused(tmp_path, capsys, monkeypatch, base):
    args = _settings(tmp_path, base, monkeypatch, {0.0: [0.1], 3.0: [0.1], 7.0: [0.1]})
    assert main(args) == 2
    assert "more than two values of after_rune_wait_s: 0, 3, 7" in capsys.readouterr().err
