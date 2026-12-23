"""`python -m src.farm.measure.compare`: whether two sets of farm runs differ (DES-B9 2.12, 2.13).

    compare --a RUN RUN ... --b RUN RUN ...     M12: EXP per hour of two versions of the bot
    compare --rune-wait RUN ... [--peek]        M16: two values of `after_rune_wait_s`, by the minute after each solve

It reads each run's `farm_summary.json` (`--rune-wait` the run's other files too) and writes nothing. Exit 0 compared,
2 refused, with the reason, or wrong usage. Student's t is a table here: scipy is a development tool only.
"""

import argparse
import json
import math
import sys
from bisect import bisect_right
from collections.abc import Sequence
from pathlib import Path
from statistics import mean, variance

from returns.result import Failure, Result, Success

from src.farm.summary import NS, SUMMARY, ExpPoint, Line, RunFiles, gained, read_run
from src.screen.types import ExpReading

# A run with a 30-minute limit records a little less: the limit counts from the start of the walk, the run's `minutes`
# from the first cast.
MIN_MINUTES = 29.0
ROUND_S = 930 + 180     # one rune round as seconds of plain farming: 15.5 minutes between solves, 180 s of double EXP
AFTER_S = 60            # what is compared: the EXP of the minute after a solved visit
BORDER_S = 5            # an EXP reading further away than this says nothing about a border of that minute
RUNES = 26              # of each setting; no difference is printed before (the stop rule, fixed before the first run)
GIVE_UP = 50
_Z975, _Z80 = 1.959964, 0.841621

# Student's t for 1 to 30 degrees of freedom, two-sided 5 % ...
T975 = (12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160, 2.145, 2.131,
        2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056, 2.052, 2.048, 2.045, 2.042)
# ... and the difference, in standard errors, that this test sees in 80 % of the cases (noncentral t)
SEEN = (16.334, 5.653, 4.256, 3.761, 3.514, 3.367, 3.270, 3.201, 3.150, 3.110, 3.078, 3.053, 3.031, 3.013, 2.998,
        2.985, 2.973, 2.963, 2.954, 2.945, 2.938, 2.932, 2.926, 2.920, 2.915, 2.911, 2.906, 2.902, 2.899, 2.895)


# --- the statistics -------------------------------------------------------------------------------------------------

def _beyond(z: float, df: int) -> float:
    """Student's t for the normal quantile `z` where the tables end (within 0.001 from 30 degrees of freedom on)."""
    return z + (z**3 + z) / (4 * df) + (5 * z**5 + 16 * z**3 + 3 * z) / (96 * df * df)


def t975(df: int) -> float:
    return T975[df - 1] if df <= len(T975) else _beyond(_Z975, df)


def seen(df: int) -> float:
    return SEEN[df - 1] if df <= len(SEEN) else _beyond(_Z975, df) + _beyond(_Z80, df)


def interval(a: Sequence[float], b: Sequence[float]) -> tuple[float, float, float]:
    """`mean(b) - mean(a)` and its 95 % interval (Welch; the degrees of freedom are rounded down)."""
    va, vb = variance(a) / len(a), variance(b) / len(b)
    diff = mean(b) - mean(a)
    if va + vb == 0:
        return diff, diff, diff
    df = (va + vb) ** 2 / (va * va / (len(a) - 1) + vb * vb / (len(b) - 1))
    half = t975(int(df + 1e-9)) * math.sqrt(va + vb)  # 1e-9: 4 must not become 3.9999999
    return diff, diff - half, diff + half


def pooled_sd(groups: Sequence[Sequence[float]]) -> float:
    """The spread between equal things: each group around its own mean."""
    squares = sum((x - mean(group)) ** 2 for group in groups for x in group)
    return math.sqrt(squares / sum(len(group) - 1 for group in groups))


def detectable(sd: float, n_a: int, n_b: int) -> float:
    """The difference that so many values with this spread would show in 80 % of the cases."""
    return seen(n_a + n_b - 2) * sd * math.sqrt(1 / n_a + 1 / n_b)


def runes_needed(sd: float) -> int:
    """Of each setting, to see 1 % of a rune round. `sd` is in rounds."""
    n = 2
    while detectable(sd, n, n) > 0.01 and n < 100 * GIVE_UP:  # bounded: a spoiled reading gives any spread
        n += 1
    return n


# --- the runs -------------------------------------------------------------------------------------------------------

def _load(folders: Sequence[Path]) -> Result[list[tuple[Path, Line]], str]:
    """Each run's summary; runs that no comparison may mix are refused."""
    if len({folder.resolve() for folder in folders}) < len(folders):
        return Failure("a run is named twice")
    runs = []
    for folder in folders:
        try:
            summary = json.loads((folder / SUMMARY).read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            return Failure(f"{folder} has no readable {SUMMARY}, which `report` builds: {error}")
        minutes = summary["minutes"]
        if minutes is None or minutes < MIN_MINUTES:
            return Failure(f"{folder} lasted {_shown(minutes)} minutes from its first cast; it takes a 30-minute run")
        runs.append((folder, summary))
    for key, what in (("map_sha256", "map"), ("class_key", "class")):
        values = {summary[key] for _, summary in runs}
        if len(values) > 1 or None in values:
            named = ", ".join(f"{folder.name}: {summary[key]}" for folder, summary in runs)
            return Failure(f"the runs are not known to be of one {what} ({named})")
    return Success(runs)


def _shown(value: object) -> str:
    return "not known" if value is None else str(value)


def _flat(prefix: str, value: object) -> dict[str, str]:
    if isinstance(value, dict):
        return {k: v for key, item in value.items() for k, v in _flat(f"{prefix}.{key}", item).items()}
    return {prefix: json.dumps(value)}


def _differences(who: str, summaries: Sequence[Line], but: str = "") -> list[str]:
    """One warning for each thing about the bot that is not the same in all of these runs."""
    rows = [_flat("git_head", s["git_head"]) | _flat("profile", s["profile"]) for s in summaries]
    lines = []
    for key in sorted(set().union(*rows) - {but}):
        values = dict.fromkeys(row.get(key, "missing") for row in rows)
        if len(values) > 1:
            lines.append(f"warning: {who} differ in {key}: {', '.join(values)}")
    return lines


# --- M12: two versions ----------------------------------------------------------------------------------------------

def compare_versions(a: Sequence[Path], b: Sequence[Path]) -> Result[list[str], str]:
    if min(len(a), len(b)) < 2:
        return Failure("each version needs at least 2 runs: one run shows no spread")
    loaded = _load([*a, *b])
    if isinstance(loaded, Failure):
        return Failure(loaded.failure())
    runs = loaded.unwrap()
    for folder, summary in runs:
        if not summary["exp_per_hour"]:
            return Failure(f"{folder} has no yardstick, or gained no EXP: {summary['exp_note']}")
        ended = next((c for c in summary["checks"] if c["name"] == "ended_as_planned"), None)
        if ended is None or ended["result"] != "ok":
            return Failure(f"{folder} did not end as planned: {ended['value'] if ended else 'no such check'}")
    levels = [summary[key] for _, summary in runs for key in ("level_start", "level_end")]
    if max(levels) - min(levels) > 1:
        return Failure(f"the levels go from {min(levels)} to {max(levels)}: more than one apart")
    arms = {"A": runs[:len(a)], "B": runs[len(a):]}
    lines = []
    for name, arm in arms.items():
        lines.append(f"{name}: {len(arm)} runs")
        lines += [f"  {folder}: {s['exp_per_hour']} EXP an hour ({_shown(s['exp_per_hour_plain'])} without runes), "
                  f"{s['minutes']} min, level {s['level_start']} to {s['level_end']}" for folder, s in arm]
    for label, key in (("EXP an hour", "exp_per_hour"), ("without runes", "exp_per_hour_plain")):
        first, second = ([s[key] for _, s in arm] for arm in arms.values())
        if not all(first) or not all(second):
            lines.append(f"{label}: not known for every run")
            continue
        diff, low, high = interval(first, second)
        base, sd = mean(first), pooled_sd([first, second])
        verdict = ("B is higher" if low > 0 else "B is lower" if high < 0 else "no difference seen; these runs could "
                   f"only have shown one of about {detectable(sd, len(first), len(second)) / base:.0%}")
        lines += [f"{label}: A {base:.0f}, B {mean(second):.0f}: B - A {diff / base:+.1%} of A "
                  f"(95 %: {low / base:+.1%} to {high / base:+.1%}), spread between equal runs "
                  f"{sd / mean([*first, *second]):.1%}", f"  {verdict}"]
    for name, arm in arms.items():
        lines += _differences(f"the runs of {name}", [s for _, s in arm])
    return Success(lines)


# --- M16: the wait after a rune -------------------------------------------------------------------------------------

def _spoiled(run: RunFiles, visit: Line, legs: Sequence[Line], wait_s: float) -> str | None:
    """Why the minute after this solved visit says nothing about the wait; None = it does."""
    start, end = visit["end_ns"], visit["end_ns"] + AFTER_S * NS
    if any(s["cause"] == "died" and start <= s["t_ns"] < end for s in run.of("safety")):
        return "she died"
    if run.span is None or end > run.span[1]:
        return "the run ended less than 60 s after it"
    later = [other for other in run.of("runevisit") if other is not visit and other["t_ns"] >= start]
    if any(other["t_ns"] < end for other in later):
        return "another rune visit in the 60 s"
    if any(other["rune"] == visit["rune"] for other in later):  # wrongly judged solved (DES-B5b 2.6): no double EXP
        return "the rune was still there afterwards"
    if any(hold["t_ns"] < end and hold["end_ns"] > start for hold in run.of("hold")):
        return "a hold in the 60 s"
    if wait_s > 0:
        # a solve starts the lap again (leg 0) after the wait; without that the next leg follows at once (H194). The
        # leg log says it for every visit; a `cut` lap does not, after a lap's last leg or lap 0 there is none.
        leg = next((x for x in legs if x["start_ns"] >= start), None)
        if leg is None or leg["leg"] != 0 or leg["start_ns"] - start < wait_s * NS:
            return "stop 1 was not reached, so she did not wait"
    return None


def _nearest(stamps: Sequence[int], t_ns: int) -> int | None:
    """The index of the reading nearest to a border, at most `BORDER_S` from it. On either side: nobody looks at the
    bars from the interact key to the end of a visit, about 8 s, so the last reading before it is always old."""
    i = bisect_right(stamps, t_ns)
    near = min((j for j in (i - 1, i) if 0 <= j < len(stamps)), key=lambda j: abs(stamps[j] - t_ns), default=None)
    return near if near is not None and abs(stamps[near] - t_ns) <= BORDER_S * NS else None


def rune_values(run: RunFiles, rate: float, wait_s: float) -> tuple[list[float], list[str]]:
    """Per solved visit the EXP of the minute after it, in rune rounds at `rate` EXP a second; and why the other solved
    visits are left out."""
    points = [ExpPoint(h["t_ns"], ExpReading(h["level"], h["exp_points"], h["exp"])) for h in run.of("hud")
              if h["level"] is not None and h["exp_points"] is not None]
    stamps = [p.t_ns for p in points]
    legs = sorted(run.legs or (), key=lambda leg: leg["start_ns"])
    values, left_out = [], []
    for visit in run.of("runevisit"):
        if visit["outcome"] != "solved":
            continue
        start, end = visit["end_ns"], visit["end_ns"] + AFTER_S * NS
        why = _spoiled(run, visit, legs, wait_s)
        first, last = _nearest(stamps, start), _nearest(stamps, end)
        total = None if first is None or last is None else gained(points[first:last + 1])
        if why is None and (first is None or last is None):
            why = "no EXP reading at a border of the 60 s"
        if why is None and total is None:
            why = "the gain cannot be counted"
        if why is None and total is not None:
            values.append(total / (rate * ROUND_S))
        else:
            left_out.append(str(why))
    return values, left_out


def compare_rune_wait(folders: Sequence[Path], peek: bool) -> Result[list[str], str]:
    loaded = _load(folders)
    if isinstance(loaded, Failure):
        return Failure(loaded.failure())
    by_wait: dict[float, list[float]] = {}
    lines: list[str] = []
    for folder, summary in loaded.unwrap():
        wait, plain = summary["after_rune_wait_s"], summary["exp_per_hour_plain"]
        if wait is None or not plain:
            return Failure(f"{folder} has no after_rune_wait_s or no EXP an hour without runes: {summary['exp_note']}")
        read = read_run(folder)
        if isinstance(read, Failure):
            return Failure(read.failure())
        values, left_out = rune_values(read.unwrap(), plain / 3600, wait)
        by_wait.setdefault(float(wait), []).extend(values)
        reasons = f"; left out: {', '.join(left_out)}" if left_out else ""
        lines.append(f"{folder}: wait {wait:g} s, runes used: {len(values)}{reasons}")
    if len(by_wait) > 2:
        named = ", ".join(f"{wait:g}" for wait in sorted(by_wait))
        return Failure(f"more than two values of after_rune_wait_s: {named}")
    waits = sorted(by_wait)
    enough = min(map(len, by_wait.values())) >= RUNES
    for wait in waits:
        values = by_wait[wait]
        # two averages are the difference, so they wait for the stop rule as it does
        value = (f", on average {mean(values):.2%} of a rune round in the minute after"
                 if values and (len(waits) < 2 or enough or peek) else "")
        lines.append(f"all runs, wait {wait:g} s: runes used: {len(values)}{value}")
    spread_of = [values for values in by_wait.values() if len(values) >= 2]
    sd = pooled_sd(spread_of) if spread_of else None
    if sd is not None and sum(map(len, by_wait.values())) >= 10:
        needed = runes_needed(sd)
        lines.append(f"spread {sd:.2%} of a round: " + (
            f"{needed} runes of each setting would show a difference of 1 %" if needed <= GIVE_UP else
            f"more than {GIVE_UP} runes of each setting would be needed: give M16 up, the effect is too small to "
            "matter"))
    summaries = [summary for _, summary in loaded.unwrap()]
    warnings = _differences("the runs", summaries, but="profile.rune.after_rune_wait_s")
    if len(waits) < 2 or not all(by_wait.values()):
        return Success([*lines, "a difference takes solved runes with two values of after_rune_wait_s", *warnings])
    less, more = by_wait[waits[0]], by_wait[waits[1]]
    if not enough:
        lines.append(f"runes so far: {len(less)} and {len(more)}; the difference is printed from {RUNES} of each")
        if sd is not None:
            lines.append(f"they could show now a difference of about {detectable(sd, len(less), len(more)):.1%} of a "
                         "rune round")
    if (enough or peek) and min(len(less), len(more)) >= 2:
        diff, low, high = interval(less, more)
        if not enough:
            lines.append(f"NOT A RESULT (--peek): the rule is to look once, at {RUNES} runes of each")
        lines.append(f"{waits[1]:g} s against {waits[0]:g} s: {100 * diff:+.1f} % of a rune round "
                     f"(95 %: {100 * low:+.1f} to {100 * high:+.1f})")
        if enough:
            lines.append(f"report it to Hong: a rune round brings more with {waits[1] if low > 0 else waits[0]:g} s"
                         if low > 0 or high < 0 else
                         f"no difference of 1 % or more seen (so many runes could show one of about "
                         f"{detectable(pooled_sd([less, more]), len(less), len(more)):.1%}): the {waits[1]:g} s stay")
    return Success([*lines, *warnings])


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.farm.measure.compare", description="Compare farm runs.")
    parser.add_argument("--a", nargs="+", type=Path, metavar="RUN", help="the run folders of one version")
    parser.add_argument("--b", nargs="+", type=Path, metavar="RUN", help="those of the other")
    parser.add_argument("--rune-wait", nargs="+", type=Path, metavar="RUN", help="runs with two after_rune_wait_s")
    parser.add_argument("--peek", action="store_true", help="with --rune-wait: the difference before it is a result")
    args = parser.parse_args(argv)
    two = args.a is not None and args.b is not None
    one_arm = (args.a is None) != (args.b is None)
    if one_arm or two == (args.rune_wait is not None) or (two and args.peek):
        parser.error("give either --a and --b, or --rune-wait")
    try:
        result = (compare_versions(args.a or (), args.b or ()) if two else
                  compare_rune_wait(args.rune_wait or (), args.peek))
    except (OSError, ValueError, KeyError, TypeError) as error:  # a file of a run that is not what it should be
        result = Failure(f"a run's files cannot be read: {error!r}")
    if isinstance(result, Failure):
        print(f"refused: {result.failure()}", file=sys.stderr)
        return 2
    sys.stdout.reconfigure(errors="replace")  # type: ignore[union-attr]  # a console that cannot show a name
    print("\n".join(result.unwrap()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
