"""Reading and judging a farm run's folder (DES-B9 2.2 to 2.5): the yardstick, where the time went, the checks and the
timeline of `farm_summary.json`. It only reads the run's files; `write_summary` is the one file it writes.

All `t_ns` are `perf_counter_ns` of the run's one process: they are never compared across runs. A field that cannot be
known is None, never 0. A check is `ok`, `bad` or `unknown`, and only `ok` is a proof.
"""

import json
import math
import os
from bisect import bisect_right
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import asdict, dataclass
from functools import cached_property
from pathlib import Path
from statistics import median
from typing import Any, Literal

from returns.result import Failure, Result, Success

from src.route.session import StopReport
from src.screen.exp import exp_gain
from src.screen.record import full_pace_hours
from src.screen.types import ExpReading

SUMMARY = "farm_summary.json"
RELEASE_LIMIT_MS = 200.0
NS = 1_000_000_000
TIMELINE_MAX = 200
UNREADABLE_MAX = 0.05            # above this share of the time there is no EXP per hour
SILENCE_NS = 15 * NS             # also the longest hole between two `hud` lines that counts as read
DOUBLE_EXP_NS = 180 * NS         # after a solved rune visit
_ENDED_BY_ITSELF = ("max_laps", "plan_done", "unreached", "bad_minimap", "capture_broken", "off_map", "no_route",
                    "error")

Line = dict[str, Any]
Span = tuple[int, int]
Verdict = Literal["ok", "bad", "unknown"]


@dataclass(frozen=True)
class ExpPoint:
    t_ns: int
    reading: ExpReading


@dataclass(frozen=True)
class Check:
    name: str
    result: Verdict
    value: str
    limit: str


@dataclass(frozen=True)
class RunFiles:
    """What a run folder holds. A list is None and a dict empty when its file is missing or cannot be read."""

    folder: Path
    lines: list[Line]            # `farm.jsonl` without the head, in the order of `t_ns`
    head: bool
    bad_lines: int
    session: Line
    stop: Line
    laps: list[Line] | None
    legs: list[Line] | None
    steps: list[Line] | None
    missing: tuple[str, ...]
    end: StopReport | None
    lost_lines: int | None       # None: nobody counted (a summary built after the run)

    def of(self, kind: str) -> list[Line]:
        return [line for line in self.lines if line["kind"] == kind]

    @property
    def farm(self) -> Line:
        return self.session.get("farm") or {}

    @cached_property
    def start_ns(self) -> int | None:
        """The first skill that was sent: where the yardstick starts."""
        return next((c["done_ns"] for c in self.of("cast") if c["error"] is None and c["why"]), None)

    @cached_property
    def span(self) -> Span | None:
        """The run's time: from the first sent cast (without one: the first line) to the stop."""
        if not self.lines:
            return None
        first, last = self.lines[0]["t_ns"], self.lines[-1]["t_ns"]
        start = first if self.start_ns is None else self.start_ns
        if self.start_ns is None:
            return start, last
        trigger = self.stop.get("trigger_ns")
        if trigger is not None and start <= trigger <= last + 5 * NS:  # else a stamp of another clock
            return start, trigger
        ends = [leg["end_ns"] for leg in self.legs or () if leg.get("end_ns") is not None]
        end = ends[-1] if ends and ends[-1] >= start else last
        return start, max(start, end)


def _text(path: Path, missing: list[str]) -> str | None:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        missing.append(path.name)
        return None


def _jsonl(path: Path, missing: list[str]) -> tuple[list[Line] | None, int]:
    text = _text(path, missing)
    if text is None:
        return None, 0
    lines, bad = [], 0
    for raw in text.split("\n"):
        if not raw.strip():
            continue
        try:
            line = json.loads(raw)
        except ValueError:
            line = None
        if isinstance(line, dict):
            lines.append(line)
        else:
            bad += 1
    return lines, bad


def _json(path: Path, missing: list[str]) -> Line:
    text = _text(path, missing)
    try:
        value = json.loads(text or "{}")
    except ValueError:
        missing.append(path.name)
        return {}
    return value if isinstance(value, dict) else {}


def read_run(folder: Path, end: StopReport | None = None, lost_lines: int | None = None) -> Result[RunFiles, str]:
    folder = Path(folder)
    if not folder.is_dir():
        return Failure(f"{folder} is not a folder")
    missing: list[str] = []
    raw, bad = _jsonl(folder / "farm.jsonl", missing)
    head = bool(raw) and raw is not None and raw[0].get("kind") == "head"
    lines = [x for x in raw or () if x.get("kind") != "head" and "kind" in x and isinstance(x.get("t_ns"), int)]
    bad += len(raw or ()) - len(lines) - int(head)
    lines.sort(key=lambda x: x["t_ns"])  # stable: two threads may write out of order
    laps = _jsonl(folder / "laps.jsonl", missing)[0]
    legs = _jsonl(folder / "legs.jsonl", missing)[0]
    return Success(RunFiles(
        folder, lines, head, bad, _json(folder / "session.json", missing), _json(folder / "stop.json", missing),
        None if laps is None else [x for x in laps if x.get("type") == "lap"],
        None if legs is None else [x for x in legs if x.get("type") == "leg"],
        _jsonl(folder / "steps.jsonl", missing)[0], tuple(missing), end, lost_lines))


# --- spans of time --------------------------------------------------------------------------------------------------

def _merge(spans: Iterable[Span]) -> list[Span]:
    merged: list[Span] = []
    for a, b in sorted(spans):
        if merged and a <= merged[-1][1]:
            merged[-1] = merged[-1][0], max(merged[-1][1], b)
        elif b > a:
            merged.append((a, b))
    return merged


def _overlap(a: int, b: int, merged: Sequence[Span]) -> int:
    total = 0
    for x, y in merged[max(0, bisect_right(merged, (a, a)) - 1):]:
        if x >= b:
            break
        total += max(0, min(b, y) - max(a, x))
    return total


def _rune_spans(run: RunFiles) -> list[Span]:
    """Visits; a solved one lasts until the next leg starts (the way back and the wait after a rune are in it)."""
    starts = sorted(leg["start_ns"] for leg in run.legs or ())
    spans = []
    for visit in run.of("runevisit"):
        end = visit["end_ns"]
        if visit["outcome"] == "solved":
            end = next((s for s in starts if s >= end), end)
        spans.append((visit["t_ns"], end))
    return _merge(spans)


# --- the yardstick --------------------------------------------------------------------------------------------------

def _points(run: RunFiles) -> list[ExpPoint]:
    """The readable EXP readings; the others are left out before pairing, so a short gap loses nothing."""
    return [ExpPoint(h["t_ns"], ExpReading(h["level"], h["exp_points"], h["exp"])) for h in run.of("hud")
            if h["level"] is not None and h["exp_points"] is not None]


def gained(points: Sequence[ExpPoint]) -> int | None:
    if len(points) < 2:
        return None
    total = 0
    for before, after in zip(points, points[1:]):
        gain = exp_gain(before.reading, after.reading)
        if gain is None:
            return None
        total += gain
    return total


def exp_curve(run: RunFiles) -> list[tuple[int, int]]:
    """`(t_ns, points gained so far)` at every readable point; it ends where a gain cannot be counted."""
    points = _points(run)
    curve = [(points[0].t_ns, 0)] if points else []
    for before, after in zip(points, points[1:]):
        gain = exp_gain(before.reading, after.reading)
        if gain is None:
            break
        curve.append((after.t_ns, curve[-1][1] + gain))
    return curve


def _window(run: RunFiles) -> list[ExpPoint]:
    """From the last point at or before the start (else the first after it) to the last one at or before the end."""
    points = _points(run)
    if run.span is None:
        return points
    start, end = run.span
    stamps = [p.t_ns for p in points]
    return points[max(0, bisect_right(stamps, start) - 1):bisect_right(stamps, end)]


def _unreadable(run: RunFiles) -> list[Span]:
    """The stretches of the run in which the EXP was not read."""
    assert run.span is not None
    start, end = run.span
    huds = run.of("hud")
    if not huds:
        return _merge([(start, end)])
    spans = []
    if huds[0]["t_ns"] - start > SILENCE_NS:
        spans.append((start, huds[0]["t_ns"]))
    for a, b in zip(huds, huds[1:]):
        if a["level"] is None or a["exp_points"] is None or b["t_ns"] - a["t_ns"] > SILENCE_NS:
            spans.append((a["t_ns"], b["t_ns"]))
    if end - huds[-1]["t_ns"] > SILENCE_NS:
        spans.append((huds[-1]["t_ns"], end))
    return _merge((max(a, start), min(b, end)) for a, b in spans)


def _yardstick(run: RunFiles) -> Line:
    window = _window(run)
    out: Line = {"level_start": window[0].reading.level if window else None,
                 "level_end": window[-1].reading.level if window else None,
                 "exp_start": window[0].reading.points if window else None,
                 "exp_end": window[-1].reading.points if window else None,
                 "exp_gained": None, "exp_per_hour": None, "exp_per_hour_plain": None, "exp_note": "",
                 "exp_unreadable": None}
    if run.start_ns is None or run.span is None:
        return out | {"exp_note": "no skill was sent, so there is no yardstick"}
    start, end = run.span
    if end <= start:
        return out | {"exp_note": "the run has no length"}
    share = sum(b - a for a, b in _unreadable(run)) / (end - start)
    out["exp_unreadable"] = round(share, 4)
    total = gained(window)
    if total is None:
        levels = sorted({p.reading.level for p in window if p.reading.level is not None})
        return out | {"exp_note": f"the gain cannot be counted (levels read: {levels})"}
    out["exp_gained"] = total
    if share > UNREADABLE_MAX:
        return out | {"exp_note": f"EXP unreadable for {share:.0%} of the time, so no rate"}
    out["exp_per_hour"] = round(total * 3600 * NS / (end - start))
    solved = [(v["t_ns"], v["end_ns"] + DOUBLE_EXP_NS) for v in run.of("runevisit") if v["outcome"] == "solved"]
    left_out = _merge([*_rune_spans(run), *solved])
    plain_ns = end - start - _overlap(start, end, left_out)
    if plain_ns >= 600 * NS:
        plain = sum(exp_gain(a.reading, b.reading) or 0 for a, b in zip(window, window[1:])
                    if not _overlap((a.t_ns + b.t_ns) // 2, (a.t_ns + b.t_ns) // 2 + 1, left_out))
        out["exp_per_hour_plain"] = round(plain * 3600 * NS / plain_ns)
    return out


# --- what the run did -----------------------------------------------------------------------------------------------

def _seconds(run: RunFiles) -> tuple[dict[str, float | None], str]:
    """The run's time in five parts; where two cover the same time the first of rune, cast, move, settle wins."""
    parts: dict[str, float | None] = dict.fromkeys(("move", "settle", "cast", "rune", "other"))
    if run.span is None:
        return parts, "no farm log, so the run's time is not known"
    start, end = run.span
    kit = run.farm.get("kit") or {}
    notes = [] if kit else ["no kit in session.json, so casts count without their lock"]
    casts = [(c["t_ns"], c["done_ns"] + int((kit.get(c["skill"]) or {}).get("lock_ms") or 0) * 1_000_000)
             for c in run.of("cast") if c["done_ns"] is not None]
    casts += [(d["t_ns"], d["done_ns"]) for d in run.of("drink") if d["done_ns"] is not None]
    move: list[Span] = []
    settle: list[Span] = []
    planned = sent = None
    for step in run.steps or ():
        event, t = step.get("ev"), step.get("t_ns")
        if event == "planned":
            planned = t
        elif event == "sent":
            if planned is not None and t is not None:
                move.append((planned, t))
            planned, sent = None, t
        elif event == "settled":
            if sent is not None and t is not None:
                settle.append((sent, t))
            sent = None
    covered: list[Span] = []
    done = 0
    for name, spans in (("rune", _rune_spans(run)), ("cast", casts), ("move", move), ("settle", settle)):
        covered = _merge([*covered, *spans])
        now = _overlap(start, end, covered)
        parts[name], done = (now - done) / NS, now
    parts["other"] = (end - start - done) / NS
    if run.steps is None:
        parts["move"] = parts["settle"] = None
        notes.append("no steps.jsonl: move and settle are in other")
    return parts, "; ".join(notes)


def _laps(run: RunFiles) -> Line:
    if run.laps is None:
        return {"laps": None, "laps_cut": None, "lap_s": None}
    counted = [lap for lap in run.laps if lap.get("lap", 0) >= 1]
    visits = _merge((v["t_ns"], v["end_ns"]) for v in run.of("runevisit"))
    times = sorted((x["end_ns"] - x["start_ns"]) / NS for x in counted
                   if not x.get("cut") and x.get("all_reached") and not _overlap(x["start_ns"], x["end_ns"], visits))
    lap_s = {"median": round(median(times), 2), "p90": round(times[math.ceil(0.9 * len(times)) - 1], 2)} if times else None
    cut = sum(bool(x.get("cut")) for x in counted)
    return {"laps": len(counted) - cut, "laps_cut": cut, "lap_s": lap_s}


def _legs(run: RunFiles) -> tuple[int, int] | None:
    """(legs, legs that did not reach their stop). A leg that the run's stop cut short is neither."""
    if run.legs is None:
        return None
    judged = [leg for leg in run.legs if leg.get("outcome") != "stopped"]
    return len(judged), sum(leg.get("outcome") != "reached" for leg in judged)


def _casts(run: RunFiles) -> dict[str, Line]:
    kit = run.farm.get("kit") or {}
    end = run.span[1] if run.span else 0
    out: dict[str, Line] = {}
    for skill in dict.fromkeys(c["skill"] for c in run.of("cast")):
        all_of = [c for c in run.of("cast") if c["skill"] == skill]
        done = sorted(c["done_ns"] for c in all_of if c["error"] is None)
        gaps = [(b - a) / NS for a, b in zip(done, done[1:])]
        row: Line = {"ok": len(done), "failed": len(all_of) - len(done),
                     "gap_s_median": round(median(gaps), 2) if gaps else None}
        entry = kit.get(skill) or {}
        duration = entry.get("duration_s")
        if str(entry.get("kind", "")).upper().endswith("KEEP_UP") and duration:
            out_ns = sum(max(0, min(t + int(duration * NS), nxt, end) - t) for t, nxt in zip(done, [*done[1:], end]))
            row["up"] = round(out_ns / (end - done[0]), 3) if done and end > done[0] else None
            row["up_best"] = round(duration / max(entry.get("cooldown_s") or 0, duration), 3)
        out[skill] = row
    return out


def _visits_to(run: RunFiles, rune: int) -> list[Line]:
    """The visits in which something was done for the rune. One of 0 rounds began nothing: the rune was gone before it."""
    return [v for v in run.of("runevisit") if v["rune"] == rune and v["rounds"] > 0]


def _solve_of(visits: list[Line]) -> Line | None:
    """The visit that solved the rune of `visits`. A `solved` one before another try was judged wrongly: the rune came back."""
    last = next((v for v in reversed(visits) if v["outcome"] != "rune_gone"), None)
    return last if last is not None and last["outcome"] == "solved" else None


def _runes(run: RunFiles) -> list[Line]:
    seen, visits = run.of("runeseen"), run.of("runevisit")
    start = run.start_ns
    runes = []
    for number in sorted({x["rune"] for x in [*seen, *visits]}):
        mine = _visits_to(run, number)
        first = next(x["first_seen_ns"] for x in [*seen, *visits] if x["rune"] == number)
        solved = _solve_of(mine)
        since = first if start is None else max(first, start)
        row: Line = {"rune": number, "first_seen_ns": first, "visits": len(mine),
                     "rounds": sum(v["rounds"] for v in mine), "tries": sum(v["tries"] for v in mine),
                     "outcome": "solved" if solved else mine[-1]["outcome"] if mine else None,
                     "to_visit_s": round((mine[0]["t_ns"] - first) / NS, 1) if mine else None,
                     "to_solve_s": round((solved["end_ns"] - first) / NS, 1) if solved else None}
        if start is not None and first < start:
            row["at_start"] = True
        if run.span is not None and since + 120 * NS > run.span[1]:
            row["too_late"] = True
        runes.append(row)
    return runes


def _release(run: RunFiles) -> Line | None:
    """How long the keys took to come up: from the stop, or from when the watch heard its cause, to the board's "up"."""
    lines = run.of("release")
    if not lines:
        return None
    line = lines[0]
    heard = [s["t_ns"] for s in run.of("safety") if s["first"] and s["cause"] == line["source"]]
    ms = (line["done_ns"] - min(line["trigger_ns"], heard[0])) / 1e6 if heard else line["after_ms"]
    return {"ms": ms, "after_ms": line["after_ms"], "source": line["source"]}


def _silences(run: RunFiles) -> list[Span]:
    """Stretches of more than 15 s, rune time not counted, without a sent move, a cast or a drink."""
    assert run.span is not None
    start, end = run.span
    stamps = [s["t_ns"] for s in run.steps or () if s.get("ev") == "sent"]
    stamps += [x["t_ns"] for x in run.lines if x["kind"] in ("cast", "drink")]
    stamps = [start, *sorted(t for t in stamps if start < t < end), end]
    rune = _rune_spans(run)
    return [(a, b) for a, b in zip(stamps, stamps[1:]) if b - a - _overlap(a, b, rune) > SILENCE_NS]


# --- the checks -----------------------------------------------------------------------------------------------------

def _clock(run: RunFiles, t_ns: int) -> str:
    """Minutes and seconds since the run's start."""
    s = (t_ns - (run.span[0] if run.span else t_ns)) // NS
    return f"{'-' if s < 0 else ''}{abs(s) // 60}:{abs(s) % 60:02d}"


def _run_s(run: RunFiles) -> float | None:
    return None if run.span is None else (run.span[1] - run.span[0]) / NS


def _exp_checks(run: RunFiles) -> list[Check]:
    limit_u, limit_w = "at most 5 % of the time", "a gain in every 2 minutes without a rune"
    if run.start_ns is None or run.span is None or run.span[1] <= run.span[0]:
        return [Check("exp_readable", "unknown", "no skill was sent", limit_u),
                Check("exp_every_2_min", "unknown", "no skill was sent", limit_w)]
    start, end = run.span
    share = sum(b - a for a, b in _unreadable(run)) / (end - start)
    readable = Check("exp_readable", "bad" if share > UNREADABLE_MAX else "ok", f"unreadable {share:.1%}", limit_u)
    points, rune = _points(run), _rune_spans(run)
    stamps = [p.t_ns for p in points]
    windows = blind = 0
    flat: list[int] = []
    for a in range(start, end - 120 * NS + 1, 10 * NS):
        if _overlap(a, a + 120 * NS, rune):
            continue
        windows += 1
        gain = gained(points[bisect_right(stamps, a - 1):bisect_right(stamps, a + 120 * NS)])
        if gain is None:
            blind += 1
        elif gain == 0:
            flat.append(a)
    if flat:
        every = Check("exp_every_2_min", "bad", f"{len(flat)} of {windows} windows without a gain, the first at "
                      f"{_clock(run, flat[0])}", limit_w)
    elif blind or not windows:
        every = Check("exp_every_2_min", "unknown", f"{blind} of {windows} windows unreadable"
                      if windows else "no 2 minutes without a rune", limit_w)
    else:
        every = Check("exp_every_2_min", "ok", f"{windows} windows", limit_w)
    return [readable, every]


def _keys_check(run: RunFiles) -> Check:
    """DES-B9 2.5: where several rows of its table fit, the lowest counts, so they are asked from the bottom up."""
    def check(result: Verdict, value: str) -> Check:
        return Check("keys_released", result, value, f"at most {RELEASE_LIMIT_MS:g} ms")

    release = _release(run)
    reason = run.stop.get("reason") or (run.end.reason if run.end else None)
    trigger = run.stop.get("trigger_ns")
    idle = "nothing stopped the run from outside, nothing to time"
    if release is None:
        if trigger is None or reason in _ENDED_BY_ITSELF:
            return check("unknown", idle)
        if run.lost_lines:
            return check("unknown", "the line may be lost")
        if reason == "cancelled":
            return check("unknown", "stopped before the farming began")
        if "link_down" in (reason, run.stop.get("trigger_source")):
            return check("unknown", "the link was down, so the board could not answer")
        return check("bad", "the board never confirmed that the keys were up")
    line = run.of("release")[0]
    if line["done_ns"] < line["trigger_ns"]:
        return check("unknown", "two clocks")
    if release["ms"] > RELEASE_LIMIT_MS and run.stop.get("link_repair"):  # B4 2.7a: the last tap of the repair
        return check("bad", f"stopped by {release['source']}, but the Bluetooth link had broken: all keys up only after "
                            f"{release['ms']:.0f} ms, when Helix had connected again and lifted them")
    if release["ms"] > RELEASE_LIMIT_MS:
        return check("bad", f"TOO SLOW: stopped by {release['source']}, all keys up only after {release['ms']:.0f} ms")
    return check("ok", f"stopped by {release['source']}: all keys up after {release['ms']:.0f} ms")


def _rune_checks(run: RunFiles) -> list[Check]:
    runes = _runes(run)
    stopped = run.of("runewatch")
    checks = []
    for name, limit, seconds, field in (("rune_visited", "a visit within 30 s", 30, "t_ns"),
                                        ("runes_solved", "solved within 120 s", 120, "end_ns")):
        late = []
        for rune in runes:
            since = rune["first_seen_ns"] if run.start_ns is None else max(rune["first_seen_ns"], run.start_ns)
            visits = _visits_to(run, rune["rune"])
            done = _solve_of(visits) if name == "runes_solved" else next(iter(visits), None)
            if not rune.get("too_late") and not (done is not None and done[field] - since <= seconds * NS):
                late.append(rune["rune"])
        if late:
            check = Check(name, "bad", f"rune {', '.join(map(str, late))} of {len(runes)}", limit)
        elif runes:
            check = Check(name, "ok", f"{len(runes)} runes", limit)
        elif run.farm.get("solve_runes") is True and run.stop.get("watch_started_ns") is not None:
            check = Check(name, "ok", "no rune seen", limit)
        else:
            check = Check(name, "unknown", "no rune seen, and nothing says that one would have been", limit)
        if stopped and check.result == "ok":  # later runes were seen by nobody
            check = Check(name, "unknown", f"the rune watch stopped working at {_clock(run, stopped[0]['t_ns'])}: "
                          f"{stopped[0]['reason']}", limit)
        checks.append(check)
    return checks


def _judge(name: str, limit: str, known: bool, bad: bool, value: str) -> Check:
    if not known:
        return Check(name, "unknown", "not known", limit)
    return Check(name, "bad" if bad else "ok", value, limit)


def _ended_check(run: RunFiles) -> Check:
    source = run.stop.get("trigger_source")
    reason = run.end.reason if run.end else None
    fine = reason in ("max_laps", "plan_done") or (reason == "stopped" and source == "timer")
    value = "no end report" if run.end is None else f"{reason} ({source})"
    return Check("ended_as_planned", "ok" if fine else "bad", value, "the time limit, all laps or a finished plan")


def _pictures_check(run: RunFiles) -> Check:
    limit, folder, run_s = "full pace for 95 % of the run", run.folder / "pictures", _run_s(run)
    if not (folder / "session.json").is_file():
        return Check("pictures", "bad", "no pictures were saved", limit)
    try:
        full_s = full_pace_hours(folder) * 3600
    except (OSError, ValueError, KeyError) as error:
        return Check("pictures", "unknown", f"cannot read the pictures: {error}", limit)
    return _judge("pictures", limit, bool(run_s), full_s < 0.95 * (run_s or 0), f"{full_s:.0f} s at full pace")


def checks_for(run: RunFiles) -> list[Check]:
    logged = bool(run.lines)
    casts, kit, run_s = run.of("cast"), run.farm.get("kit") or {}, _run_s(run)
    failed = sum(c["error"] is not None for c in casts)
    rows = _casts(run)
    ups = {skill: (row["up"], row["up_best"]) for skill, row in rows.items() if row.get("up") is not None}
    low = [skill for skill, (up, best) in ups.items() if up < 0.95 * best]
    unused = [skill for skill in kit if not rows.get(skill, {}).get("ok")]
    legs = _legs(run)
    drinks = run.of("drink")
    bursts = 0
    for what in ("hp", "mp"):
        times = [d["t_ns"] for d in drinks if d["what"] == what]
        bursts += sum(third - first <= 5 * NS for first, third in zip(times, times[2:]))
    supplies = any(s["cause"] == "supplies" for s in run.of("safety"))
    died = any(s["cause"] == "died" for s in run.of("safety"))
    silent = _silences(run) if run.span else []
    spoiled = (run.lost_lines or 0) > 0 or run.bad_lines > 0 or not run.head
    return [
        _ended_check(run),
        *_exp_checks(run),
        _judge("no_death", "no death", logged, died, "died" if died else "no death"),
        _judge("casts_sent", "at most 2 % fail", bool(casts), failed > 0.02 * len(casts),
               f"{failed} of {len(casts)} failed"),
        _judge("keep_ups", "up at least 95 % of the best", bool(ups), bool(low),
               ", ".join(f"{s} {up:.0%} of {best:.0%}" for s, (up, best) in ups.items())),
        _judge("skills_used", "every active skill in 5 minutes", bool(kit) and (run_s or 0) >= 300, bool(unused),
               f"never cast: {', '.join(unused)}" if unused else "all cast"),
        _keys_check(run),
        *_rune_checks(run),
        _judge("legs", "at most 2 % not reached", bool(legs and legs[0]), bool(legs) and legs[1] > 0.02 * legs[0],
               f"{legs[1]} of {legs[0]} not reached" if legs else ""),
        _judge("no_silence", "no 15 s without a key", run.span is not None and run.steps is not None, bool(silent),
               f"{len(silent)} silences, the first at {_clock(run, silent[0][0])}" if silent else "none"),
        _judge("potions", "no three of a kind in 5 s", logged, bool(bursts) or supplies,
               "supplies ran out" if supplies else f"{bursts} bursts of three" if bursts else f"{len(drinks)} drinks"),
        Check("log_whole", "bad" if spoiled else "unknown" if run.lost_lines is None else "ok",
              f"{'not counted' if run.lost_lines is None else run.lost_lines} lost, {run.bad_lines} unreadable, head line {'there' if run.head else 'missing'}",
              "nothing lost"),
        _pictures_check(run),
    ]


# --- the timeline and the summary -----------------------------------------------------------------------------------

def _timeline(run: RunFiles) -> list[str]:
    always: list[tuple[int, str]] = []  # never cut out of the middle
    events: list[tuple[int, str]] = []
    last = run.span[1] if run.span else 0
    casts = run.of("cast")
    if run.start_ns is not None:
        events.append((run.start_ns, "first cast"))
    levels = _points(run)
    events += [(b.t_ns, f"level {a.reading.level} to {b.reading.level}") for a, b in zip(levels, levels[1:])
               if a.reading.level != b.reading.level]
    for rune in _runes(run):
        visit = f"visit after {rune['to_visit_s']:.0f} s" if rune["visits"] else "not visited"
        outcome = f", {rune['outcome']}, {rune['tries']} tries" if rune["visits"] else ""
        events.append((rune["first_seen_ns"], f"rune {rune['rune']} seen, {visit}{outcome}"))
    for hold in {h["reason"]: h for h in reversed(run.of("hold"))}.values():
        events.append((hold["t_ns"], f"hold of {(hold['end_ns'] - hold['t_ns']) / NS:.1f} s: {hold['reason']}"))
    failures = [c for c in casts if c["error"] is not None]
    for first in {c["error"]: c for c in reversed(failures)}.values():
        count = sum(c["error"] == first["error"] for c in failures)
        events.append((first["t_ns"], f"cast failed ({count} times in all): {first['skill']}: {first['error']}"))
    low = False
    for hud in run.of("hud"):
        if hud["hp"] is not None:
            if hud["hp"] < 0.3 and not low:
                events.append((hud["t_ns"], f"HP at {hud['hp']:.0%}"))
            low = hud["hp"] < 0.3
    events += [(s["t_ns"], f"safety: {s['cause']}: {s['detail']}") for s in run.of("safety")]
    always += [(w["t_ns"], f"the rune watch stopped working: {w['reason']}") for w in run.of("runewatch")]
    if run.span:
        events += [(a, f"no key for {(b - a) / NS:.0f} s") for a, b in _silences(run) if run.steps is not None]
        events += [(a, f"EXP unreadable for {(b - a) / NS:.0f} s") for a, b in _unreadable(run)
                   if run.of("hud") and b - a > 5 * NS]
    release = _release(run)
    end = f"end: {run.stop.get('reason') or (run.end.reason if run.end else 'not known')}"
    always.append((last, end + (f", all keys up after {release['ms']:.0f} ms" if release else "")))
    events.sort()
    room = TIMELINE_MAX - len(always) - len(run.missing) - 1
    if len(events) > room:
        head, tail = room // 2, room - room // 2
        cut = len(events) - room
        events = [*events[:head], (events[head][0], f"({cut} entries left out)"), *events[-tail:]]
    entries = sorted([*events, *always], key=lambda e: e[0])
    return [f"no {name}" for name in run.missing] + [f"{_clock(run, t)} {text}" for t, text in entries]


def summarize(run: RunFiles) -> Line:
    end, farm, session = run.end, run.farm, run.session
    seconds, note = _seconds(run)
    holds = run.of("hold")
    drinks = run.of("drink")
    hp = [h["hp"] for h in run.of("hud") if h["hp"] is not None]
    legs, run_s, runes, logged = _legs(run), _run_s(run), _runes(run), bool(run.lines)
    origin = run.span[0] if run.span else 0
    return {
        "version": 1, "code": end.code if end else None, "reason": end.reason if end else None,
        "trigger_source": run.stop.get("trigger_source"), "detail": end.detail if end else None,
        "measurement": farm.get("measurement"), "release": _release(run),
        "class_key": farm.get("class_key"), "profile": farm.get("profile"), "map": session.get("map"),
        "map_sha256": session.get("map_sha256"), "git_head": session.get("git_head"),
        "solve_runes": farm.get("solve_runes"), "after_rune_wait_s": farm.get("after_rune_wait_s"),
        "minutes": None if run_s is None else round(run_s / 60, 2), **_laps(run),
        "legs": legs[0] if legs else None, "legs_failed": legs[1] if legs else None,
        **_yardstick(run), "seconds": seconds, "seconds_note": note,
        "casts": _casts(run) if logged else None,
        "drinks": {"hp": sum(d["what"] == "hp" and d["error"] is None for d in drinks),
                   "mp": sum(d["what"] == "mp" and d["error"] is None for d in drinks),
                   "failed": sum(d["error"] is not None for d in drinks)} if logged else None,
        "hp_lowest": min(hp, default=None),
        "holds": {"count": len(holds), "seconds": round(sum(h["end_ns"] - h["t_ns"] for h in holds) / NS, 1),
                  "reasons": dict(Counter(h["reason"] for h in holds))} if logged else None,
        "runes_seen": len(runes) if logged else None,
        "runes_solved": sum(r["outcome"] == "solved" for r in runes) if logged else None,
        "runes": runes if logged else None,
        "safety": [{"t_s": round((s["t_ns"] - origin) / NS, 1), "cause": s["cause"], "detail": s["detail"],
                    "first": s["first"]} for s in run.of("safety")] if logged else None,
        "lost_lines": run.lost_lines,
        "checks": [asdict(check) for check in checks_for(run)], "timeline": _timeline(run),
    }


def summarize_run(out: Path, end: StopReport | None, lost_lines: int | None) -> Line:
    """The content of `farm_summary.json`. Raises OSError when `out` is no folder."""
    match read_run(out, end, lost_lines):
        case Success(run):
            return summarize(run)
        case failure:
            raise OSError(failure.failure())


def write_summary(out: Path, summary: Line) -> None:
    """Never half a file. Raises OSError."""
    part = Path(out) / f"{SUMMARY}.tmp"
    part.write_text(json.dumps(summary, indent=1, ensure_ascii=False, allow_nan=False) + "\n", encoding="utf-8")
    os.replace(part, Path(out) / SUMMARY)
