"""A made-up farm run folder for the tests of the summary and the report: ten good minutes of which a test spoils one
thing."""

import json
from pathlib import Path

from src.farm import records
from src.farm.farm_log import FarmLog
from src.route.session import StopReport

NS = 1_000_000_000
T0 = 5000 * NS
END_S = 600
TIMER = StopReport(0, "stopped", "")


def at(seconds: float) -> int:
    return T0 + round(seconds * NS)


def cast(s: float, skill: str = "atk", error: str | None = None) -> records.CastRecord:
    return records.CastRecord(at(s), 1, 1, None, skill, "A", "attack", None if error else at(s + 0.1), error)


def hud(s: float, points: int | None, level: int | None = 50, hp: float = 0.9) -> records.HudRecord:
    return records.HudRecord(at(s), 1, 1, None, hp, 0.9, 0.5, level, points)


def visit(s: float, end_s: float, rune: int = 1, outcome: str = "solved") -> records.RuneVisitRecord:
    return records.RuneVisitRecord(at(s), 1, 1, None, rune, at(s - 9), at(end_s), 1, 1, outcome)


def seen(s: float, rune: int = 1) -> records.RuneSeenRecord:
    return records.RuneSeenRecord(at(s), 1, 1, None, rune, at(s))


def release(ms: float, source: str = "timer") -> records.ReleaseRecord:
    done = at(END_S) + round(ms * 1_000_000)
    return records.ReleaseRecord(done, -1, -1, None, source, at(END_S), done, ms)


def good_run() -> dict:
    """Every check of it is `ok` (the pictures' full-pace time is the test's to give)."""
    lines: list = [hud(s, 1000 + 10 * s) for s in range(END_S + 1)]
    lines += [cast(s) for s in range(1, END_S, 2)]
    lines += [cast(s, "sum") for s in range(2, END_S, 30)]
    lines.append(release(63))
    kit = {"atk": {"kind": "ATTACK", "lock_ms": 600, "cooldown_s": 0.0, "duration_s": None},
           "sum": {"kind": "KEEP_UP", "lock_ms": 500, "cooldown_s": 30.0, "duration_s": 30.0}}
    return {
        "lines": lines,
        "session": {"map": "m.csv", "map_sha256": "x", "git_head": "y", "farm": {
            "class_key": "c", "profile": "p", "solve_runes": True, "after_rune_wait_s": 7.0, "measurement": None,
            "kit": kit}},
        "stop": {"reason": "stopped", "trigger_ns": at(END_S), "trigger_source": "timer", "watch_started_ns": T0},
        "laps": [{"type": "lap", "lap": n, "start_ns": at(60 * n), "end_ns": at(60 * n + 50), "all_reached": True}
                 for n in range(10)],
        "legs": [{"type": "leg", "lap": 1, "leg": n, "outcome": "reached", "start_ns": at(6 * n), "end_ns": at(6 * n + 5)}
                 for n in range(100)],
        "steps": [{"ev": ev, "t_ns": at(5 * n + dt)} for n in range(120) for ev, dt in
                  (("planned", 0.2), ("sent", 0.5), ("settled", 1.5))],
    }


def write_run(out: Path, run: dict, close: bool = False) -> Path:
    """Writes the parts that `run` has; `lines` go through the real `FarmLog`."""
    out.mkdir(parents=True, exist_ok=True)
    for name in ("session", "stop"):
        if name in run:
            (out / f"{name}.json").write_text(json.dumps(run[name]), encoding="utf-8")
    for name in ("laps", "legs", "steps"):
        if name in run:
            text = "".join(json.dumps(line) + "\n" for line in run[name])
            (out / f"{name}.jsonl").write_text(text, encoding="utf-8")
    if "lines" in run:
        log = FarmLog()
        log.open(out)
        for record in run["lines"]:
            log.write(record)
        if close:
            log.close(TIMER)
    return out
