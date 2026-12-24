# DES-B9: farm log, summary with the yardstick, measurement tools (M5, M6, M7, M10, M12, M16)

Design = `2026-12-22-full-bot-system-design.md` (3c6aa6b). Code checked on `p2-bot`. Marks: [ran] = run by this unit, [F] = first value, [I] = inference.

## 1. Scope, inputs, what it gives and takes

### 1.1 Files this unit owns

| File | Content |
|---|---|
| `src/farm/farm_log.py` | `FarmLog` (§4.11) |
| `src/farm/summary.py` | pure reading and judging of a run folder: `read_run`, `summarize_run`, `checks_for`, `exp_curve` |
| `src/farm/measure/report.py` | `python -m src.farm.measure.report <run folder>`: prints the judgement; rebuilds a missing summary |
| `src/farm/measure/compare.py` | M12 and M16: `python -m src.farm.measure.compare` |
| `src/farm/measure/toolkit.py` | `Plan` helpers: `MeasureEnd`, `Tool`, `wait`, `go_to`, `side_step`, spots |
| `src/farm/measure/cli.py` | one command body for all plans |
| `src/farm/measure/moves.py`, `locks.py`, `reach.py`, `lasting.py` | M5, M6, M7, M10 |
| `src/route/harness/measure_moves.py` | one move of code only: `_Session._settle` becomes the module function `settle` (§2.7) |

`src/farm/measure/record_game.py` is DES-B1a's, the false-alarm command (M15) DES-B6a's, `src/farm/run.py` DES-B2b's. What is kept of the pictures is DES-B1a/B1b's rule; nothing here deletes a file.

### 1.2 Takes

Records (`src/farm/records.py`, B2a: ten types, all in B2a §2.10; among them `RuneSeenRecord` and `HoldRecord` of S8, S9, and `ReleaseRecord` of B6b, change 10, and `RuneWatchRecord` of B2b S13, both written by B2b) · `exp_gain`, `ExpReading`, `HudWatch.step/latest`, `load_pictures`, `load_expects` (B1) · `StopReport` (B2b) · `MeasureParts`, `FarmSettings`, `make_farm_session` (B2b) · `phases_for`, `Phase`, `numbers_from`, `MoveSample`, `append_sample` (B10) · `ActiveKit`, `ActiveSkill` (B3; ids of its §2.2) · `FarmPlan.portals`, `load_farm_file` (B8) · `InputLayer.cast` (B4) · run files that exist: `session.json`, `stop.json`, `laps.jsonl`, `legs.jsonl`, `steps.jsonl` (`src/route/session.py`, `leg_log.py`, `step_log.py`).

`CastRecord` also holds `facing` ("left", "right" or null: the way she faces as the skill goes out) and `down_ns` (when the skill's key went down, null when the send failed): B2b-F7, `judge_farm.py` reads both.

### 1.3 Gives

| Name | To | Thread | Failure |
|---|---|---|---|
| `FarmLog.open/write/close` | B2, B6 | open and close route-run; write any | `Failure[str]`; the run goes on |
| `farm.jsonl`, `farm_summary.json` | B7 (keys `exp_gained, exp_per_hour, minutes, laps, runes_solved, code, reason`), agents | files | a missing summary is rebuilt by `report` |
| `python -m src.farm.measure.{moves,locks,reach,lasting,report,compare}` | agents | main | exit codes §2.6 |

All stamps are `perf_counter_ns` of one process, so records, legs, steps and pictures of one run share one clock and never compare across runs.

## 2. The design

### 2.1 `FarmLog`

```python
class FarmLog:
    def open(self, out: Path) -> Result[None, str]
    def write(self, record: FarmRecord) -> Result[None, str]
    def close(self, end: StopReport | None) -> Result[None, str]
```

- **File.** `<out>/farm.jsonl`, opened `"ab"`, `buffering=0`, one `write` call per line, UTF-8, `json.dumps(..., allow_nan=False)`. No `fsync` per line (P8 of B2a); one `os.fsync` in `close`. A killed process loses nothing that was written, because Windows holds it; only a power cut can.
- **Speed** [ran]: 20,000 lines of 150 bytes with a lock: median 0.018 ms, 99.9 % under 1.42 ms, one outlier of 24 ms, which is Windows and not the code. The limit of 5 ms is therefore tested as a median and a 99 % value, never as a maximum.
- **Line.** `{"kind": ..., <fields of the record in their order>}`. `kind` = class name without "Record", lower case: `cast`, `drink`, `runeseen`, `runevisit`, `hold`, `hud`, `safety`, `measure`, `release`, `runewatch` (`RuneSeenRecord` and `HoldRecord`: S8, S9; `ReleaseRecord`: B6b, change 10; `RuneWatchRecord`: B2b S13). Tuples become lists. First line, written by `open`: `{"kind": "head", "version": 1}`. A reader skips kinds and fields it does not know; a changed meaning raises `version`.
- **Lock.** One `threading.Lock` around the file handle. `json.dumps` runs outside it. Lines of two threads may be out of order in time; readers sort by `t_ns` (stable).
- **Errors.** `write` before `open` or after `close`: `Failure("the farm log is not open")`. An `OSError`: `Failure` with its text; the handle stays open and the next write tries again; `lost_lines` counts. The callers print one line per run (B2a does; `SafetyMonitor` ignores the result). A `ValueError` of `json.dumps` (a NaN) is a `Failure` too, never an exception.
- **`open`** makes the folder when it is missing and fails when `farm.jsonl` exists already: two runs never share a file.
- **`close(end)`**: under the lock: flush, `fsync`, close. Then `summarize_run(out, end, lost_lines)` and `farm_summary.json` by a temporary file and `os.replace`. It is called by `FarmExtras.ended()` after `stop.json` was written and the leg log closed (§4.10), so all files are complete. A second call gives `Success` and does nothing. Any exception in the summary becomes a `Failure` with its text: `ended()` must go on to the needs-a-look file.
  Order inside `ended()` (B2b): `close_run` first, then `FarmLog.close`, because the needs-a-look file is the safety part.

### 2.2 The yardstick from the file

```python
@dataclass(frozen=True)
class ExpPoint: t_ns: int; reading: ExpReading
def gained(points: Sequence[ExpPoint]) -> int | None        # sum of exp_gain over neighbouring readable points; None when fewer than two
def exp_curve(run: RunFiles) -> list[tuple[int, int]]       # (t_ns, points gained so far), readable points only
```

- **Unreadable points are left out before pairing.** So a gap of a few seconds loses nothing: the next readable point is compared with the last one. A pair whose `exp_gain` is `None` (two levels at once) makes the whole yardstick `None`, with the reason in words.
- **Start** = `done_ns` of the first `cast` line without `error` and with a `why`. No such line (a walk without skills) = no yardstick.
- **End** = `trigger_ns` of `stop.json` when it lies between the start and 5 s after the last line; else `end_ns` of the last leg; else the last line's `t_ns`. The final look (2 s) is never inside.
- First point = the last readable one at or before the start, else the first after it; last point = the last readable one at or before the end.
- **Unreadable share** = time between two neighbouring `hud` lines of which the first has `exp_points` or `level` `None`, plus every gap of more than 15 s between two `hud` lines, over the whole time. Above 5 % (§4.9): `exp_per_hour = None`. The gained points are still written.
- **Two numbers.** `exp_per_hour` is the yardstick of §4.9 and the only one a gate uses. Beside it `exp_per_hour_plain` = the same over the time that is neither a rune visit nor within 180 s after a solved visit. One rune more or less moves a 30-minute run by about 9 % (180 s of double EXP in 1,800 s plus 180), which hides every other change; the second number shows farming alone. `None` when less than 10 minutes remain.
- `FarmStatus.exp_per_hour` (B2a, live) and the summary may differ by the last seconds. The summary counts.

### 2.3 Where the time went

`seconds` splits the time from start to end into five parts that add up to the whole. Intervals:

| Part | From, to | Wins over |
|---|---|---|
| `rune` | `runevisit.t_ns` to `end_ns`; after `outcome = "solved"` on to the `start_ns` of the first leg in `legs.jsonl` at or after `end_ns` (so the way to stop 1 and `after_rune_wait_s` are in it) | all |
| `cast` | `cast.t_ns` or `drink.t_ns` to `done_ns`, for a cast plus the skill's `lock_ms` | move, settle |
| `move` | `planned.t_ns` to the next `sent.t_ns` of `steps.jsonl` (reaction wait and keys) | settle |
| `settle` | `sent.t_ns` to the next `settled.t_ns` | other |
| `other` | the rest: holds of row 1, bad pictures, waits | |

Holds get no part of their own; `holds` of §2.4 says how much of the run they were, whichever part they fell into.

One sweep over the sorted borders gives each piece to the strongest interval that covers it. `lock_ms` comes from `session.json`, key `farm.kit` (proposed change S2); without it 0 is used and `seconds_note` says so.

### 2.4 `farm_summary.json`

```python
{"version": 1, "code": 0, "reason": "stopped", "trigger_source": "timer", "detail": "", "measurement": null,
 "release": {"ms": 63.0, "after_ms": 63.0, "source": "timer"},
 "class_key": "kanna", "profile": "...", "map": "...", "map_sha256": "...", "git_head": "...", "solve_runes": true, "after_rune_wait_s": 7.0,
 "minutes": 30.1, "laps": 121, "laps_cut": 1, "lap_s": {"median": 12.9, "p90": 15.2}, "legs": 700, "legs_failed": 2,
 "level_start": 53, "level_end": 53, "exp_start": 87259, "exp_end": 98602, "exp_gained": 11343, "exp_per_hour": 22611, "exp_per_hour_plain": 21840, "exp_note": "", "exp_unreadable": 0.004,
 "seconds": {"move": 0, "settle": 0, "cast": 0, "rune": 0, "other": 0}, "seconds_note": "",
 "casts": {"soul_shatter_icon": {"ok": 612, "failed": 1, "gap_s_median": 1.9}, "summon_oni": {"ok": 30, "failed": 0, "up": 0.91, "up_best": 0.917}},
 "drinks": {"hp": 4, "mp": 11, "failed": 0}, "hp_lowest": 0.41,
 "holds": {"count": 3, "seconds": 11.4, "reasons": {"...": 3}},
 "runes_seen": 2, "runes_solved": 2, "runes": [{"rune": 1, "first_seen_ns": 0, "visits": 1, "rounds": 1, "tries": 1, "outcome": "solved", "to_visit_s": 9.1, "to_solve_s": 24.0}],
 "safety": [{"t_s": 1801.0, "cause": "...", "detail": "...", "first": true}], "lost_lines": 0,
 "checks": [{"name": "...", "result": "ok", "value": "...", "limit": "..."}], "timeline": ["..."]}
```

- `minutes` = start to end of §2.2; without a cast: first to last line. `laps` counts lines of `laps.jsonl` with `lap >= 1` and without `cut`; `laps_cut` those with it (P4 of B2a). Lap times use only laps that are not cut, have `all_reached` and overlap no rune visit.
- `up` = share of the time after the skill's first cast in which it was out, by `done_ns` + `duration_s`, capped at the next cast; `up_best` = `duration / max(cooldown, duration)`. Only KEEP_UP rows. Both numbers come from `session.json`.
- `runes[]` groups the `runeseen` and `runevisit` lines by `rune`; `runes_seen` is its length. A rune without a visit has `visits: 0`, `outcome: null`, and `null` for `to_visit_s` and `to_solve_s`; so a rune that nobody went to is in the file. `first_seen_ns` comes from the `runeseen` line, without one from the visit.
  `to_solve_s` = `end_ns` of the solved visit less `first_seen_ns`. A rune whose `first_seen_ns` is before the start has `"at_start": true`, one whose 120 s (counted as in §2.5) were not over at the end `"too_late": true` (gate of phase 2).
- `holds`: from the `hold` lines, `end_ns - t_ns` summed, `reasons` counts them by text. `measurement` = `farm.measurement` of `session.json`, `null` in a farm run.
- `release`: how long the keys took to come up after the stop, §2.5; `null` without a `release` line.
- A field that cannot be known is `null`, never 0. A missing file (`steps.jsonl`, `laps.jsonl`) makes its fields `null` and one entry of the timeline.
- `end` `None` → `code` and `reason` `null` and the check `ended_as_planned` is `bad`.

### 2.5 A run judged without watching it: `checks` and `timeline`

`checks_for(run) -> list[Check]`; `Check(name, result: Literal["ok", "bad", "unknown"], value: str, limit: str)`. `unknown` is never shown as good. Limits are the gates of §7 or [F].

| Name | Bad when |
|---|---|
| `ended_as_planned` | the reason is none of `stopped` with source `timer`, `max_laps`, `plan_done` |
| `exp_readable` | unreadable share above 5 % |
| `exp_every_2_min` | a window of 120 s, moved in steps of 10 s and without rune time, has no gain (gate 1). A window with no readable point is `unknown` |
| `no_death` | a `safety` line with cause `died` |
| `casts_sent` | more than 2 % of the casts carry an `error` [F] |
| `keep_ups` | a KEEP_UP with `up` below 0.95 x `up_best` (B2a, simulator bar b) |
| `skills_used` | a skill of the active kit never cast in a run of 5 minutes or more |
| `keys_released` | the keys came up more than 200 ms after the stop, or no `release` line says that they did (gate 1; below) |
| `rune_visited` | over all of `runes[]`: a rune that is not `too_late` got no visit within 30 s of `first_seen_ns` (gate 1), so also one with `visits: 0` |
| `runes_solved` | over all of `runes[]`: a rune that is not `too_late` was not solved within 120 s (gate 2; in phase 1 this check only informs) |
| `legs` | more than 2 % of the legs did not reach their stop [F] |
| `no_silence` | more than 15 s [F] without a `sent`, `cast` or `drink`, outside rune time |
| `potions` | three `drink` lines of one kind in 5 s, or a `supplies` line |
| `log_whole` | `lost_lines` above 0, a line that cannot be read, or no `head` line |
| `pictures` | no `pictures/session.json`, or its full-pace time is below 95 % of the run |

**The two rune checks without a rune.** No `runeseen` and no `runevisit` line: `ok` with the value "no rune seen" when `solve_runes` is True and `watch_started_ns` of `stop.json` is not `null` (the rune watch did run); else `unknown`. A `runewatch` line in the file: a rune check that would be `ok` is `unknown`, whatever was seen before, with the value "the rune watch stopped working at 12:41: <reason>", because later runes were seen by nobody. A check that is `bad` stays `bad`: a rune that was seen and left is a fault with or without the watch.

**From when the 30 s and the 120 s count** (`rune_visited`, `runes_solved`): from the later of `first_seen_ns` and the start of §2.2. The rune watch starts before the countdown, and focus and proof take about 10 s, up to a minute, so the 30 s of a rune that was on the map before the start could be over before she may go. In a run without a cast there is no start, and they count from `first_seen_ns`. `to_visit_s` and `to_solve_s` of `runes[]` stay counted from `first_seen_ns`.

**`keys_released`: from the stop to all keys up.** It reads the `release` line (`ReleaseRecord` of B6b, change 10: `source`, `trigger_ns`, `done_ns`, `after_ms`), written once per run after a stop. `trigger_ns` is the moment the stop control was triggered, `done_ns` the moment the PC got the board's answer "all keys up" to the first `release_all` that worked; after a lost link it is the last tap of the repair (B4 2.7a), so a run that `link_down` ended can be `bad` with some seconds instead of `unknown`. Both are `perf_counter_ns` of the same process, so they may be subtracted.
- `ms` = `done_ns` less the earlier of `trigger_ns` and `t_ns` of the `safety` line that has `first: true` and `cause` = `source`. For a person's touch that line is the moment the watch heard it; so a wait between hearing it and the trigger is counted too. Without such a line (time limit, F12, an agent's stop) `ms` = `after_ms`.
- **Too slow = `ms` above 200** (`RELEASE_LIMIT_MS`, §7, phase 1 gate). 200.0 itself is not.

| Case | Result | Value shown |
|---|---|---|
| `ms` from 0 to 200 | `ok` | "stopped by human_input: all keys up after 63 ms" |
| `ms` above 200 | `bad` | "TOO SLOW: stopped by human_input, all keys up only after 312 ms" |
| `ms` above 200 and `stop.json` has `link_repair` | `bad` | "stopped by human_input, but the Bluetooth link had broken: all keys up only after 4210 ms, when Helix had connected again and lifted them" |
| no `release` line although `stop.json` has a `trigger_ns` | `bad` | "the board never confirmed that the keys were up" |
| the same with source or reason `link_down` | `unknown` | "the link was down, so the board could not answer" |
| the same with reason `cancelled` | `unknown` | "stopped before the farming began" |
| the same with `lost_lines` above 0 | `unknown` | "the line may be lost" |
| no `trigger_ns` (all laps, a finished plan, a crash), or no `release` line and a reason that shows the run had ended by itself before the trigger (`max_laps`, `plan_done`, `unreached`, `bad_minimap`, `capture_broken`, `off_map`, `no_route`, `error`) | `unknown` | "nothing stopped the run from outside, nothing to time" |
| `done_ns` before `trigger_ns` | `unknown` | "two clocks" (a simulator with the real stop control) |


When several rows fit, the lowest one counts. Only `ok` is a proof for the gate; `unknown` is none.
- `report` prints this line directly under the end of the run, whatever its result, also when nothing is bad. With source `human_input` it adds: "A device that is not the board was used. When it was Hong, this line is the check of his touch that the phase 1 gate asks for."
- **What it does not show:** the time from the hand to the moment the watch hears it (Windows and one thread switch, under 20 ms expected, B6b 2.1). M1 measures the whole way with the game closed. A touch that the watch did not hear leaves no line at all; only the person can say that.

`timeline`: at most 200 sentences in the order of time, `"12:41 rune 2 seen, visit after 9 s, solved in 1 try"`: first cast, level-ups, runes seen and visited, the first hold of each reason with its length, failed casts (first of each kind, then a count), HP below 30 %, every `safety` line, the `runewatch` line (always in it: the cut of the middle never takes it), silences, unreadable stretches over 5 s, the end with the time to all keys up. Over 200: the middle is left out and one line says how many.

`report <folder>` reads `farm_summary.json` or, when it is missing (crash, killed process), builds it from the other files with `end=None` and says so. It prints the end, the `keys_released` line, the yardstick, `seconds` as percentages, all checks with the bad ones first, and the timeline: 60 lines at most, `--all` for everything. Exit 0 no bad check, 1 at least one, 2 the folder cannot be read. A judgement needs only this output and, for a bad check, the pictures of its time (`python -m src.screen.record export`).

### 2.6 One command body for all plans (`cli.py`)

Arguments: `--profile`, `--map`, `--minutes` (default 3, the first step of §6), `--looked-at` (`time.time()` of the look, §3.1), `--out` (default `data/farm/measure/<UTC time>-<M>`), and the tool's own. Steps: refuse arguments (2), not administrator (11, the same check as `walk.py`), `shared = runtime.SharedFrame()` with `screen_period_s` as B1a P1, `FarmSettings(..., laps=None, countdown_s=0, unattended=True, seed=None)`, `make_farm_session(settings, shared, capture_running=False, on_event=print, log=print, plan=tool.plan, measurement="M6")` (the tool's own id; B2b S8, without it `farm.measurement` is `null`), `session.run()`, return its code.
So everything of a farm run holds: idle 10 minutes, needs-a-look file, watches, time limit, final look, pictures (§4.9). No tool has a way around `make_farm_session`, and none asks a question or reads the console. `measure_moves.py` itself is never started by an agent with nobody at the PC (H187).

**Results.** Each plan writes `<out>/measure_<M>.json`: `{"measurement", "complete": bool, "class_key", "level", "map", "results": {...}, "lines": [...]}`, rewritten after every finished skill or phase, so a run that the time limit cut keeps what it has. `lines` are texts ready for the data file, for example `lock_ms=640  # M6 2026-12-28`. No tool edits a source file, profile or farm file: an agent does, with the measurement id as source.

### 2.7 Toolkit for plans (`toolkit.py`, everything on route-run)

```python
class MeasureEnd(Exception): ...                       # before_key() said False: the run is ending
class Tool:
    def __init__(self, parts: MeasureParts, measurement: str, farm: FarmPlan) -> None
    def key(self, action: str, send: Callable[[], Result[ActionRecord, InputError]], **data) -> ActionRecord | None
    def wait(self, seconds: float, action: str = "wait") -> None
    def go_to(self, node: Node) -> None
    def still(self, track_peak: bool = False) -> _Settle
    def side_step(self) -> tuple[Move, tuple[int, int]] | None
```

- **`key`**: `if not parts.before_key(): raise MeasureEnd`; send; one `MeasureRecord` (`step` counts up, `lap = leg = 0`, `pos` = last read). A `Failure` is a record with `error` and gives `None`; three in a row, or `LINK_LOST`/`NOT_CONNECTED`: `parts.link_failed(text)`, then `MeasureEnd` (S10). So a lost board ends with 1, `link_down`, as in a farm run, and nobody looks for a fault in the code. `ABORTED`: `before_key` is asked again, which raises `MeasureEnd` when the run is ending.
- The plan function is `try: tool.run() except MeasureEnd: pass`; `Lost` goes through. It returns at once, as §4.9 asks. `FarmExtras` releases the keys.
- **`wait`**: slices of 0.25 s with `before_key()` before each, so potions are drunk and row 1 holds during a wait of minutes. The time that `before_key` took beyond 20 ms is written as `held_s` in the record.
- **A timed wait keeps the rule too.** M6 times a key against another one. `before_key()` is asked before the second key like before every other, 10 ms before its moment; with nothing to do it returns in under 1 ms. When it took more than 20 ms (a drink, a hold), the trial is void and repeated. So no key of any plan goes out without its own check.
- **`go_to(node)`**: `RouteWalker.walk_leg(0, 0, None, node)` of a walker of its own, built with `parts.run`'s `rg`, `layer`, `positions`, `clock`, `rng`, a `MemorySink` and `dataclasses.replace(parts.run.config, between_legs=None, next_rotation=None, between_moves=hook)`. `hook`: `t0 = clock.now_ns()`; `before_key()` False → raise `MeasureEnd`; else `ACTED` when it took more than 20 ms (a drink or a hold), otherwise `NOTHING`. Answering `ACTED` always would never let a move out.
  The run's own walker cannot be used: its `between_moves` leads to the engine, which would cast (B2a §2.6). Result: outcome `REACHED`; `LINK_DOWN` → `parts.link_failed(text)`, then `MeasureEnd`; `TIMED_OUT` is one more try, three in all. Where a farm run would end, `go_to` raises `Lost`, and the plan lets it through: `OFF_MAP`, `BAD_MINIMAP`, a try without a single move, and the third failed try (H153). A skill or phase is never skipped for it: with one skill, or in the last one, that would end as a finished plan. `before_key` is not asked before the raise, because it could drink a potion. The run then ends with 7, `error` in `stop.json`, and the needs-a-look note stays. As `plan_done` it would let the next run start by itself with a lost character.
- **`still`** = `measure_moves.settle(positions, clock, stopped, track_peak)`, today `_Session._settle`: 0.5 s without a change, at most 5 s. `MeasureParts` has no stop flag, so `stopped` is an event nobody sets: an ending run is noticed by the next `before_key`, at most 5 s later, and no key goes out in between. Moving it out of the class changes no behaviour; the tests of the tool stay.
- **`side_step`**: the class's side move if `moves.side.kind` is not `none`, else a walk of 400 ms (5 px at 12.5 px/s [F]). Direction: the one with the longer free way on this platform, left and right in turn when both are safe. Safe = `SIDE_RULES[kind].landing(rg, platform, px, sign)` is not `None`, for a walk 10 px of platform left. `None` = no safe step here → `go_to` the spot again.
- **Spots** are always nodes of the map, because only those are proven reachable (`check_legs`). A spot is refused when a portal of the farm file lies within the validator's distance (`plan.py`) and the phase presses Up (O12).

### 2.8 M5, the class's movement numbers (`moves.py`)

`phases = phases_for(moves, name, reps)`, reps 10. The person of `measure_moves.py` puts the character in place; here the plan picks the spot by the kind and direction of the phase's moves:

| Moves of the phase | Spot |
|---|---|
| side moves and walks | the node on the platform with the most free px to its nearer end; before each move `side_step`'s safety test, else back to the spot |
| the way up | (a) the lower node of the highest UP link of `rg`: does it land? (b) a node with no platform within 40 px above: `peak_y` = the pure height |
| teleport down, drop | the upper node of a DOWN link that has that choice in `down_options`; after it `go_to` the spot |

- Per move: `still` → `key(moves.execute(layer, move, None))` → `still(track_peak)` → `MoveSample` through `append_sample` into `<out>/measure.jsonl`, the same file as the tool's, so `summarize` and `numbers_from(samples, took_s, "M5 <date>")` read both. `numbers_from` (B10 §2.7) gives profile lines and sentences: the lines go into `lines`, the sentences into `results` and onto the console.
- **What gets a profile line and what does not** (B10's rule, not repeated in code here):
  - Way up: `up.reach_px` = the shortest height of the moves that came back down to the start height. A move that landed on a platform shows that platform's height and not the reach, so it gives **no** line. That is all of (a) that lands; (b) and the tries of (a) that did not land give the line. When every move landed, there is none.
  - Teleport down: **no** line ever, because she lands on the next platform. Only the sentence "Teleports down of <max> px worked, so down_teleport_px is at least <max>". An agent who wants the number in the profile writes it by hand with its source (B10 §5).
  - Drop: none.
- Up and down stay apart. A result where no move happened (2 px or less) is counted per phase as `no_move`; it says that the platform was out of reach, not that the length was 0.
- **Largest height:** (a) is repeated for every UP link of the map from the lowest to the highest, 3 times each. The real reach lies between the highest that lands and the lowest that does not; both go into `results` as `up_lands_px` and `up_fails_px`, never into `lines`. The DOWN links that offer a teleport (`down_options`) are repeated the same way, from the lowest to the highest; the highest that lands is the known reach of the teleport down, and the sentence above names it. They check the line from (b): a line more than 1 px below `up_lands_px`, or more than 1 px above `up_fails_px`, is printed as a contradiction and left out of `lines`. One map may give only one side.
- On a rope: not staged. The walker's rope rule (H88) logs its tries in every run; O13's rope part is read from those.
- Time: about 60 moves at 2 s plus the ways, about 4 minutes: two sessions of 3 minutes, `--phase side|walk|up|down|drop` picks the part.
- 23 stays until a result differs; then it is a change of its own with new pinned results (§6).

### 2.9 M6, the lock of each skill (`locks.py`)

**What is measured:** the shortest wait after the skill's `done_ns` after which a move key works. That is exactly what the engine waits (B2a §2.6), so key hold times and Bluetooth are inside it by nature.
**Live positions and not recorded pictures.** §6 names the pictures; they come every 200 ms, the minimap's dot about every 20 ms, and a tool that knows the answer at once can choose the next delay. The pictures are kept as a check.

One trial at delay `d` ms: at a spot, `still`; `before_key`; `cast(key, hold_with=arrow of the skill)`; `clock.sleep` until 10 ms before `done_ns + d`; `before_key` (void when it took over 20 ms); sleep the rest; the side move; `still`. `moved` = the position changed by more than 2 px in the direction of the key. Real delay = first key-down of the move less `done_ns` of the cast (move's `done_ns` less the length of its schedule [I, 10 ms of link]); it, not `d`, enters the result. A trial without a clean `still` before it, or with a read failure, is repeated.

Per skill, 12 trials (§6 has 10):
1. **Search, 5 trials:** `lo = 0`, `hi = 1500` [F]; start at `d = 750`; moved → `hi = d`, not moved → `lo = d`; next `d` = the middle. After 5 the gap is 47 ms. First a trial at 1500, and a second one if she does not move there: when she does not move twice, the skill is marked `over_1500` and skipped.
2. **Proof, 5 trials** at `c = hi + 50`: all five moved → `lock_ms = c`. One did not → `c += 100` and five again, up to 1500.
3. **Control, 1 trial** at `lo - 50` (at least 0): she must not move there. When she does, `why` says that the lock time is in doubt and `lines` gets no text: the casts stopped working on the way (it is too short), or the game missed a step in the search (it is too long). In both cases all five proof trials move.

Five of five means at least 55 % by the strict statistical bound (0.05 ** (1/5)), so the first long run is the real proof: the summary's `legs` and steps with no movement after a cast. The 50 ms margin costs 50 ms per cast; P4 may trim it.
- Order: the skills by `cooldown_s`, shortest first. Between trials of a skill `wait` until it is due again (B3's rule: `cooldown_s` for ATTACK, the longer of cooldown and duration for KEEP_UP). `needs`: the needed summon is cast first when it is not out. Two skills are never mixed in a trial.
- Cost for the level 53 kit: filler 30 s, `evils_end` 90 s, `order_spinning_strike` 2 to 3 minutes, `summon_oni` 10 to 12 minutes, `peacocks_plumage` 35 to 40 minutes (200 s each). So `--skills <id,...>`; the Plumage gets `--trials 4` (proof at the default of 900 ms, 3 of 3 moved, and the control at 0) and keeps 900 ms: one cast per 200 s makes a better number worthless.
- Class without a side move: the walk of 400 ms; nothing else changes.

### 2.10 M7, reach and scale (`reach.py`)

A number on the screen is read by an agent's eye, not by new code: it is measured once per skill and class. The tool makes the material and does the sums.
1. **Plan:** at a stop with `spawn_points > 0`: turn (`tap` the arrow), `still`, cast; 12 casts per attack [F], 6 facing each way; `MeasureRecord` with `done_ns`, `facing`, `pos`. Between two casts the skill's lock and due time. For the scale: 6 side steps with `still` before and after.
2. **`reach.py export <run>`:** for each cast PNG files of the pictures from 0.2 s before to 1.2 s after `done_ns` (about 7 at 5 per s) and an empty `marks.json` with one entry per cast. For each side step the last picture before and the first still one after.
3. **An agent marks**, in game px: her feet; every monster that shows a damage number in the first pictures after the cast (middle of its feet); for a step her feet and one fixed point of the map in both pictures.
4. **`reach.py result <run>`:** scale = median of `((feet2 - fixed2) - (feet1 - fixed1)) / (pos2 - pos1)` over the steps, in x. Every value within 5 % of the median, else it prints them and gives none. Y is taken from two nodes of different height, when the map has them, and must agree within 5 %; the design has one number for both. B8's first value is 16.0. Reach: `ahead_px`, `behind_px`, `up_px`, `down_px` = the furthest struck monster in each direction by the facing. "Rough" (P1) from 12 casts; "exact" (P2) from 40.
- It is a **lower** bound: no monster stood further out, or the attack ended there. The result names, per direction, the nearest monster that was not struck; a gap above 60 px [F] between the two is printed as "not settled". Damage dealt by a summon (`needs`, or numbers away from her effect) is marked `by_summon` and left out.
- The same pictures answer B2a's question whether the arrow turns her before the attack: `turned: yes/no` per cast in `marks.json`.

### 2.11 M10, how long things last (`lasting.py`)

Per KEEP_UP skill (`--skills`): cast at a spot; `wait` for `max(duration_s, cooldown_s) + 15` s; the next `MeasureRecord` marks the end. 3 minutes for Oni with two rounds. `lasting.py export` writes one PNG per 5 s, and one per 0.4 s within 8 s of the expected end; an agent writes into `marks.json`: last picture with it, first without, whether the summon stood idle or vanished, whether the quickslot shows a cooldown and its number.
`result`: duration = middle of the two pictures less `done_ns`. When `HudState.summons` has the skill (gauge, P2) the tool prints its series beside it. A duration within 1 s of the kit's value changes nothing; else the line for the profile's `duration_s`.

### 2.12 M12, comparing versions (`compare.py`)

`python -m src.farm.measure.compare --a RUN RUN ... --b RUN RUN ...`. It refuses (exit 2, the reason named) when: a run has under 29 minutes (`minutes` counts from the first cast, so a 30-minute run always records a little less than 30), no yardstick or a bad `ended_as_planned`; the maps' `map_sha256` differ; levels are more than one apart over all runs; the class differs. It names what differs inside an arm (`git_head`, profile values) as a warning.
It prints per arm the runs, the mean of `exp_per_hour` and of `exp_per_hour_plain`, the difference in percent with its 95 % interval (Welch; the t values are a table for 1 to 30 degrees of freedom in the file, because scipy is a development tool only) and one of three sentences: "B is higher", "B is lower", "no difference seen; these runs could only have shown one of about X %".

**What two runs per version can show** [ran: t test, 5 % error, 80 % chance to see it]. The spread between equal runs is not known yet; the first four runs measure it.

| Spread between equal 30-minute runs | 2 runs each | 3 each | 4 each | 6 each |
|---|---|---|---|---|
| 2 % | 11 % | 6 % | 5 % | 4 % |
| 3 % | 17 % | 9 % | 7 % | 5 % |
| 5 % | 28 % | 15 % | 12 % | 9 % |

So two runs per version (§6) are enough for a phase 4 gate of 20 % only when the spread is 3 % or less. `exp_per_hour_plain` has the smaller spread, because the chance number of runes is out of it. Order of runs: A B B A, so that a rising level and time of day fall on both.

### 2.13 M16: `after_rune_wait_s` 7 against 0 (H194)

**Answer: comparing whole runs is not feasible for 1 %.** With 30-minute runs and a spread of 3 % it takes 143 runs per setting, about 143 hours in all; with 5 % 394 runs per setting; with a very good 2 % still 64 [ran]. "At least two per setting" (§6) can show only 11 to 28 %. It would say "no difference seen" whatever the truth is.

**What does work: compare the minute after each solve.** The setting acts only there. `rune_value(run, visit)` = EXP gained in the 60 s after the solved visit's `end_ns`, divided by the EXP of one whole rune round at this run's own plain rate: `rate x (930 + 180)` s [15.5 minutes between solves, 180 s of double EXP]. The walk to stop 1 and the wait lie inside the 60 s, all of it inside the double EXP, and after it both settings farm alike.
The fixed end at 60 s cuts the lap at another place for each setting; a simulation (DES-B79R, 20,000 runes per setting) puts that error at 0.05 points of a round or less, so it does not matter for 1 %.
A loss of 5.5 s of farming at double EXP is 1 % of a round. The whole cost of the 7 s is at most (7 + 3 s of walk) x 2 / 1110 = 1.8 % [I]; what comes back through full platforms and Oni, who goes on striking, is what M16 asks.

Runes needed to see 1 % (5 % error, 80 % chance) [ran; checked by a small simulation]:

| Lap | EXP varies from lap to lap by 15 % | 25 % | 35 % |
|---|---|---|---|
| 7.5 s | 2 x 7 | 2 x 16 | 2 x 30 |
| **12.9 s** | 2 x 10 | **2 x 26** | 2 x 50 |
| 18.5 s | 2 x 14 | 2 x 37 | 2 x 71 |

The lap **time** of the two recorded walks varied by 12.5 % and 17.5 % (10 laps each, `data/route`) [ran]; EXP per lap varies more, so 25 % is the planning value [I]. **That is about 52 solved runes, 13.4 hours of farming.** Feasible only beside the long runs of phase 2 and 3, and only by this method. The 26 runes with 7 s come out of those runs for nothing. **The 26 runes with 0 s need about 6.7 hours of runs of their own beside the gates,** because gate runs keep 7 (below).

How it is done:
- Two profiles that differ only in `rune.after_rune_wait_s`; runs in the order 7, 0, 0, 7. Gate runs keep 7, because H194 is Hong's rule. No change to the engine.
- `compare --rune-wait` takes any number of runs of 29 minutes or more (2.12), reads `after_rune_wait_s` from each and pools the solved runes. Left out: a rune solved under 60 s before the end; a second visit, hold, death or level that jumps by two inside the 60 s; a walk to stop 1 that was not reached (setting 7 without the restart, seen by the next leg in `legs.jsonl`: not a leg 0, or one that starts sooner than the wait); a rune that a later visit of the same run meets again under the same number (it was wrongly judged solved).
- **Stop rule, fixed before the first run:** look once at 2 x 26 runes. Interval of the difference wholly above 0 for one setting → report it to Hong with the number. Otherwise "no difference of 1 % or more seen (so many runes could show one of about X %)" and the 7 s stay. No looking in between and stopping when it pleases. The tool prints the runes so far and the difference it could show now, but the difference itself, and with two settings the average of each, only from 2 x 26 on or with `--peek`, which marks the output as not a result.
- After the first 10 solved runes the real spread is known; the tool then prints the number needed from it. Above 2 x 50: give M16 up and say so; the effect is too small to matter.
- Accuracy of the readings: EXP at the two borders of the 60 s must be known to about one wave. Each border takes the nearest reading on either side, at most 5 s away: nobody looks at the bars from the interact key to the end of the visit, so the last reading before `end_ns` is always old. With a `hud` line every 10 s the border may be 10 s off, which adds more spread than the lap does. Hence S1 (a line every second). Without S1 the tool reads the two borders from the recorded pictures through `HudWatch.step` with the replay rule of B1a §2.8, when the pictures still exist.

### 2.14 Missing or late inputs

| Case | What happens |
|---|---|
| `farm.jsonl` cannot be opened | `open` fails, `FarmExtras.open` ends the start with exit 2 (§3.1, step 6): an unattended run nobody can judge must not start |
| a write fails in the run | one line, `lost_lines`, check `log_whole` bad, the run goes on |
| the board is lost in a plan | `link_failed`, exit 1 `link_down` (§2.7); `measure_<M>.json` keeps what was done |
| no `release` line after a stop | `keys_released` is `bad` or `unknown` by the table of §2.5, never `ok` |
| crash, killed process, power cut | no summary; `report` builds it; the needs-a-look file stands anyway |
| last line cut off | skipped, counted in `log_whole` |
| level digits that B1a cannot read yet (0, 7, 8, 9: its F2) | `exp_gain` `None`, so no yardstick, `exp_note` names the level |
| `steps.jsonl` missing | `move` and `settle` `null`, their time is in `other`, `seconds_note` says so |
| no `farm` key in `session.json` | `up`, `keep_ups`, `skills_used`, lock times `null` or `unknown` |
| a plan's time limit comes first | exit 0 with `stopped`/`timer`; `measure_<M>.json` has `"complete": false` and what was done |
| no safe spot for a phase or skill | skipped, named in the results; the plan goes on |
| rune while a plan runs | nothing: no visits in a plan; EXP does not matter there |

### 2.15 Another class: the Hero of §4.12 (jumps in the air)

No file of this unit names a class, a skill or a kind of move; a test greps for it.
- Log and summary: `casts` is keyed by whatever ids the records hold; KEEP_UP and times come from `session.json`. A class without MP simply has no `mp` drinks.
- M5: `phases_for` gives his air jumps, walks, up jump and drops, and no teleport down (`down_teleport_px = 0`); the spots are chosen by direction. `SIDE_RULES` needs the rule for `AIR_JUMP`, which has to be built before he can walk a map at all (B10); without it `make_farm_session` refuses before any plan.
- M6: his air jump is the test move; a class with no side move uses the walk. The walk's key is held for 400 ms and needs about 200 to 240 ms for the 3 px that count, so if the game takes a held arrow once the lock is over, the lock comes out up to about 150 ms too short, the 50 ms margin taken off. No such class exists yet: look at this before the first one is measured. M7 and M10: the same, by id.

## 3. Traps in the code

| Where | Trap |
|---|---|
| `src/route/leg_log.py`, `JsonlLegLog._append` | does `fsync` per line. `FarmLog` must not copy that: it writes between two moves |
| `src/route/leg_log.py`, `_open_for_append` | repairs a file that ends without a line end, because a leg log may be opened again. `FarmLog` refuses an existing file instead |
| `src/route/session.py`, `write_stop` | runs before the step log and the leg log are closed; `ended()` comes last (§4.10). A summary made at any earlier step reads half-written files |
| `stop.json`, `trigger_ns` | `None` when the walker ended by itself (`max_laps`). In the simulator it can come from the real clock while the records carry the virtual one: hence the range test of §2.2 |
| `steps.jsonl` | the event name is under `ev`, `legs.jsonl` and `laps.jsonl` use `type`, `farm.jsonl` uses `kind`. `read_failed` lines are as many as moves (235 beside 211 in a 10-lap run): skip them |
| `laps.jsonl` | lap 0 is the approach leg and never counts; `cut` is written only when it is True |
| `legs.jsonl` | a retried leg has the same lap and leg numbers (H153): never use them as a key |
| `StopControl.trigger` | stamps `trigger_ns` with `time.perf_counter_ns()` itself, `SendReport.done_ns` comes from the link: the same clock with `BleLink`, another one with `SimLink` (S11) |
| `RouteWalker.stop_now` | starts a guard thread that ends only when `run` ends. The walker of `go_to` never calls `run`, so never call `stop_now` on it: it is left by the exception |
| `RouteWalker` and `rng` | `parts.run.rng` is the walker's own; in a plan nothing else draws from it, so `go_to` may use it |
| `measure_moves.py`, `_Session` | asks on the console and has its own stop control and link; import only `phases_for`, `numbers_from`, `MoveSample`, `append_sample`, `settle` |
| `measure_moves.py`, `MoveSample.settle_s` | is the time to settle and not the time of the move; `numbers_from` gets the time from send separately (`took_s`, B10 §2.7) |
| `time.perf_counter_ns` | starts anew with the PC: never compare or sort runs by it; use `start_utc` of `session.json` |
| `src/farm` must not import `src.vision` or `src.main` | the commands get the capture only through `runtime` and `make_farm_session` |
| scipy | is in `requirements-dev.txt` only; nothing under `src/` may import it |

## 4. Build plan

All units: tests first, `python tools/check.py --full` before the commit, notes in `src/farm/CLAUDE.md`. Order: L1, L2, then T1, T2, T3 in any order after T1. L1 waits for B2a's `records.py`, B1a's U2 (`exp_gain`) and B2b's F1 (`StopReport`), so it imports the real ones and writes no stand-in line into their files; T1 to T3 need B2b's `make_farm_session` and simulator (its F4 to F6; F6 needs L1 in turn). T2 also needs B10's unit c2 (`phases_for`), T3 B1a's U4 (the recorder).

**L1. `farm_log.py`, `summary.py`, `measure/report.py`** (~105k; subtle: data loss, two threads). `farm_log.py` may exist already with the lines of §4.11 (B6a's unit 2 makes it when it is built before this unit); L1 replaces them. Stand-ins: none for code (`records.py` has all ten types of B2a §2.10); run folders built by a test helper `write_run(tmp_path, ...)`.
Tests (each fails today: no module): `test_one_line_per_record_with_its_kind`; `test_all_ten_kinds_round_trip`; `test_no_fsync_before_close` (patched `os.fsync` counts); `test_write_is_quick` (2,000 lines: median under 1 ms, 99 % under 5 ms); `test_two_threads_never_mix_lines` (2 x 2,000); `test_write_error_is_a_failure_and_the_next_write_works`; `test_nan_is_a_failure`; `test_open_refuses_an_existing_log`; `test_close_twice`; `test_a_broken_summary_never_raises`;
`test_exp_over_a_level_up`; `test_unreadable_points_are_bridged`; `test_over_5_percent_unreadable_has_no_yardstick`; `test_time_starts_at_the_first_sent_cast`; `test_end_ignores_a_stamp_from_another_clock`; `test_plain_rate_leaves_out_visit_and_double_exp`; `test_seconds_add_up_to_the_run`; `test_a_cast_inside_planned_to_sent_counts_as_cast`; `test_cut_laps_do_not_count`; `test_unknown_is_null_not_zero`; one test per check of §2.5 that it turns bad, one that a missing input gives `unknown`; `test_a_rune_never_visited_is_bad` (a `runeseen` line, no visit: `runes_seen` 1, both rune checks `bad`); `test_no_rune_seen_is_ok_only_with_a_running_watch`; `test_a_rune_watch_that_died_makes_both_rune_checks_unknown` (one solved rune, then the line); `test_a_bad_rune_check_stays_bad_when_the_watch_died`; `test_a_rune_from_before_the_start_counts_from_the_start`; `test_a_rune_in_a_run_without_a_cast_counts_from_first_seen` (no `cast` line; a visit 20 s after the sighting: `ok`, 40 s after it: `bad`); `test_holds_are_counted_by_reason`; `test_keys_released` (one case per row of its table, 200.0 and 200.1 ms); `test_keys_released_counts_from_the_first_safety_line`; `test_a_stop_without_a_release_line_is_bad`; `test_report_always_prints_the_release_line`; `test_report_rebuilds_after_a_crash`; `test_report_is_at_most_60_lines`; `test_no_class_or_skill_name_in_measure`.
Done: all pass; `report` on the copied walk `data/route/2026-11-20T194408Z` (no farm log) gives laps and legs, `null` for the rest and no exception; a summary of a made-up 4-hour log takes under 5 s.

**L2. `measure/compare.py`** (M12, M16; ~70k). Tests: `test_refuses_short_or_other_map_or_levels_apart` (one each); `test_t_table_against_scipy` (tests may use scipy); `test_interval_of_known_numbers`; `test_two_equal_arms_say_what_they_could_have_seen`; `test_rune_value_of_a_made_up_run` (hand-counted); `test_window_leaves_out_hold_death_and_late_rune`; `test_no_difference_is_printed_before_26_runes_without_peek`;
`test_a_1_percent_loss_is_found` (200 made-up sets of 2 x 26 runes at 25 % spread, 5.5 s lost: found in 70 to 90 % of them) and `test_no_loss_is_rarely_found` (at most 10 %). Done: all pass; the two tables of §2.12 and §2.13 come out of a helper in the test folder.

**T1. `toolkit.py`, `cli.py`, `locks.py` (M6)** (~110k; subtle: timing, keys). Uses B2b's simulator with one addition in the test: a link that drops every key for `lock` ms after a cast. Stand-in for B2b until then: a fake `MeasureParts` with `SimLink` and a virtual clock.
Tests: `test_no_key_without_before_key` (a recorder sees `before_key` before each send, for all four plans); `test_before_key_false_ends_at_once_with_no_key`; `test_ending_run_inside_go_to_sends_nothing_more`; `test_three_refused_sends_end_with_link_down`; `test_a_lost_link_ends_with_link_down` (exit 1, in `key` and in `go_to`); `test_go_to_does_not_cast`; `test_side_step_never_leaves_the_platform` (both fixture maps, all nodes, both signs); `test_lock_found_within_100_ms` (true locks 0, 330, 640, 1190); `test_lock_over_1500_is_marked`; `test_void_trial_after_a_drink_is_repeated`; `test_a_needed_summon_is_cast_first`; `test_results_are_kept_when_the_time_ends`;
`test_the_command_uses_make_farm_session` (called with `unattended=True`, `capture_running=False`, a `plan`, `measurement` = the tool's id; nothing else opens a link); `test_finished_plan_is_plan_done`; `test_the_tool_never_reads_the_console`; the Hero kit with a stand-in side rule.
Done: all pass; a whole M6 run in the simulator ends with exit 0 and a complete result file.
As built, `toolkit.py` and `cli.py`: B2b's `FarmLink` already loses every key sent in the lock, so the test needs no link of its own. `side_step` is stricter than "`landing` is not `None`": the rule of the side move also gives places beyond an unmarked end or on the next platform, so the landing must be on this platform, at least 3 px before an end that does not stop her, and at least 5 px away. It goes from where the last `still` found her and gives `None` after any key or way since. `still` has its own copy of the loop of `measure_moves._Session._settle` until T2 makes `settle` of that one. A refused file or setting is exit 5 and a crash 7, as in `src.farm.run`.
As built, `locks.py`, where it differs from §2.9 or adds to it:
- The real delay ends at the step's `sent_ns`, not at its first key-down. §2.9 wants two things that can't both hold: what the engine waits, and a delay up to the key-down. The engine waits up to its next send, so with the key-down the lock would come out longer by the link's time (30 ms in the simulator, and then a lock of 0 is not found within 100 ms).
- At least 2.5 s between two casts, and a skill only 1 s after it is due again: a cast in the lock of the one before, or on cooldown, does nothing, and then she steps at every delay.
- "Stepped" = more than half of the step's own way (of 5 px for the walk, so 3). 2 px or less: not stepped. Anything else, the other way or up and down included, was a push: the trial is done again.
- The order is by the time from one cast to the next, not by `cooldown_s`: a buff without a cooldown that lasts 200 s would come first.
- `--trials N` = N - 1 trials at the lock time in use, when they do not all step 100 ms more, as in the proof, and then the control at 0.
- A hold or a potion right before the cast spoils the trial too, and the step does not go out: she may stand somewhere else by then.
- A skill with no lock ends in doubt too: a wrong key looks the same. Not caught by the control: a step that the game misses in the proof; it adds 100 ms, and `trials` shows it.
- The cast goes out with a reaction time, as the engine's casts; the delay counts from its `done_ns`, so the measurement does not change.
- A skill that holds Up is not measured beside a portal of the farm file.

**T2. `moves.py` (M5)** and `settle` in `measure_moves.py` (~80k). Tests: the tool's existing tests pass unchanged; `test_settle_is_the_old_one` (same calls, same result); `test_every_phase_finds_a_spot` on both fixture maps; `test_no_up_near_a_portal`; `test_up_reach_between_two_links` (simulated reach 23: the bounds contain it); `test_a_landing_gives_no_up_line` (every move lands: no `up.reach_px` in `lines`); `test_a_teleport_down_gives_a_sentence_and_no_line` (two DOWN links: the sentence names the higher one that landed); `test_an_up_line_outside_the_bounds_is_left_out`; `test_no_move_is_counted_and_not_averaged`; `test_samples_file_is_the_tools`; `test_a_class_without_teleport_has_no_such_phase`. Done: M5 in the simulator gives back the simulator's own numbers within 1 px, for every number that gets a profile line (side, walk, up); for a teleport down the sentence names the highest DOWN link that worked, which is no more than the simulator's number.

**T3. `reach.py`, `lasting.py` (M7, M10)** (~90k). Tests: `test_export_picks_the_pictures_around_each_cast`; `test_scale_from_marks`; `test_scale_refuses_a_spread_over_5_percent`; `test_reach_by_facing`; `test_summon_hits_are_left_out`; `test_not_settled_is_said`; `test_waiting_drinks_and_holds`; `test_duration_between_two_pictures`; `test_marks_with_a_missing_entry_name_it`. Recorded pictures: a short made-up recording through `PictureRecorder`'s writer. Done: all pass; the scale from B8's picture pair, if one exists in `data/`, is 16.0 within 5 %.

**Only in the game** (H169; each after its simulated check): T1 to T3's commands with 3 minutes, in this order: M7 scale, M5 up and down, M6 filler, M6 `evils_end`; then **M13**, Oni's icon on the minimap against the dot finder (B1b part 4, U5); only after M13 has passed: M6 `summon_oni` (Oni's lock time), M6 `order_spinning_strike` (it needs Oni), M7 reach, M10. M12 from the first 30-minute run on. After each: `report` first; a bad check comes before any result. The `keys_released` line of every session goes into the phase report (gate 1).
**M13 is recorded as B1b U5 says:** after its five farm sessions of 3 minutes and before any run in which Oni is out, `python -m src.farm.measure.lasting --skills summon_oni --minutes 3` (T3's tool); she casts Oni twice and stands still, and B1b's script counts where the dot finder puts her. Until M13 has passed `summon_oni` is off in the profile that farm runs use, so this one session is given a copy of the profile with it on (`--profile`). The copy lies in the session's folder under `data/`, never in `profiles/`. The same pictures are M10 for Oni, so M10 is not run a second time for her. Not passed: `summon_oni` stays off, and no session with Oni out follows until B1b U5's repair.
L1's check in the game: the summary's EXP against the first and last picture read by eye.

## 5. Open facts

| Id | Fact | Until then | Settled by |
|---|---|---|---|
| G1 | Spread between equal 30-minute runs | the table of §2.12 shows three values | the first four equal runs; `compare` prints it |
| G2 | Spread of EXP in the minute after a solve | 25 % per lap [I] | the first 10 solved runes |
| G3 | Does a move key held at the end of the lock still work, so that the measured lock is shorter than the real one | no matter: the engine sends the same kind of key | M6 is defined by it |
| G4 | Does she move by herself after a cast (knock-back by a monster looks like a move) | a trial counts only when she moved in the direction of the key | M6 pictures |
| G5 | Monsters at the spot during M5 and M6 | knock-back spoils a trial: a sample whose way is against the key is dropped and repeated, at most 5 times per phase | first session; else a spot with `spawn_points = 0` |
| G6 | `legs.jsonl` holds only the rotation's legs, not those of a rune trip | the summary takes the first leg after `end_ns`, right in both cases | L1 with B5's simulator run |
| G7 | Which summon hit is hers and which is Oni's | the agent marks it | M7 |

None holds up another unit: B2 and B6 need only `FarmLog`'s three methods, B7 only the seven keys of the summary.

## Proposed shared changes

| Id | To | Change |
|---|---|---|
| S1 | §4.11 `HudRecord`, B2a §2.2 step 4 | a line at a change of 5 %, at a new level, when a field becomes `None` or readable again, and **1 s** after the last one (not 10 s), when a new `HudState` is there; `t_ns` = the state's `t_ns`. Costs 3,600 lines of 150 bytes an hour and 0.02 ms each [ran]. Without it M16 is not possible from the log and the yardstick's ends are 10 s off |
| S2 | B2b, `FarmExtras.session_keys()` | gives one key `farm`: `{"class_key", "profile": <the profile file as read>, "farm_file", "farm_file_sha256", "solve_runes", "after_rune_wait_s", "unattended", "measurement": "M6" or null, "kit": {id: {"kind", "key", "lock_ms", "lock_measured", "cooldown_s", "duration_s", "needs"}}}` with the final values of `ActiveSkill` |
| S3 | B2b, §4.10 `ended()` | order: `close_run`, `FarmLog.close(StopReport(code, reason or "", detail))`, then the watches stop. `end` is `None` only when no code is known |
| S4 | §4.11, `CastRecord`, `DrinkRecord` | `t_ns` = the moment the engine decided (the `now` of its look), before the reaction wait |
| S5 | §4.9, §6 M6 | M6 is read from the live minimap positions; the recorded pictures are its check |
| S6 | §6 M16 | "at least two runs per setting" → "the 60 s after each solved rune, 2 x 26 runes, pooled over the long runs of phases 2 and 3; whole runs cannot show 1 %" |
| S7 | B2b, `make_farm_session` | with a `plan`, `out` may lie in `data/farm/measure/` and the summary carries `measurement`; `solve_runes` counts as False, so a plan loads no rune models. The commands pass `measurement` (B2b S8) |
| S8 | §4.11 (`records.py`) and B2a §2.2, §2.10, §4 | `RuneSeenRecord`, text below |
| S9 | §4.11 (`records.py`) and B2a §2.6 `_hold`, §4 | `HoldRecord`, text below |
| S10 | §4.11 `MeasureParts` and B2b §2.3 `body()` | `link_failed`, text below |
| S11 | B2b §2.1, §2.3, §2.8, §4 | who writes B6b's `ReleaseRecord` and from what, text below |
| S12 | B6a §2.2 `_event` | "`t_ns` of a `SafetyRecord` = `now_ns()` taken first in `_event`, before `_lock` and before `_stop`", because `log.write` comes after the stop and a stamp taken there would hide the wait. No new field |

**S8, S9. Exact text.** For §4.11, after `RuneVisitRecord`; both begin with the common fields `t_ns: int, lap: int, leg: int, pos: tuple[int, int] | None`, and both join `FarmRecord`:
```python
class RuneSeenRecord:  rune: int; first_seen_ns: int            # once per rune number, when the engine first sees it in the view; t_ns = that look
class HoldRecord:      reason: str; end_ns: int                 # row 1 held; t_ns = its start, written when it ends; reason = the text of unsure() that started it
```
Clock of all four stamps: `RunParts.clock.now_ns()`, in a real run `time.perf_counter_ns`, the clock of every other record; `first_seen_ns` is `RuneView.first_seen_ns` unchanged, so it equals the one in `RuneVisitRecord`.
For B2a §2.2, step 4, at its end: "`view = rune.view()` (without a rune object: nothing). When `view.present`, `view.rune` is not `None` and the number is not in `_runes_written`: add it and write `RuneSeenRecord(now, lap, leg, pos, view.rune, view.first_seen_ns)`. It stands before step 7, so a hold or a drink in the same look does not delay it. A rune that comes up during a visit is written at the first look after it. `_runes_written` is a set of the engine, one per run."
For B2a, `_hold(reason)`: "`t0 = clock.now_ns()` at its first line. When it ends, for whatever reason (`unsure` gives `None`, the stop flag, the backstop), `HoldRecord(t0, lap, leg, pos, reason, end_ns=clock.now_ns())` with the reason it began with. One record per hold, none while it lasts."
Tests for B2a's unit E3: `test_a_rune_is_written_once_when_first_seen` (seen over 50 looks, then a second number: two lines); `test_a_rune_seen_and_never_visited_leaves_a_line`; `test_a_hold_leaves_one_line_with_its_length`; `test_a_hold_cut_by_the_stop_leaves_a_line`.

**S10. Exact text.** Last field of `MeasureParts`: `link_failed: Callable[[str], None]   # the board refused three keys in a row or the link is gone: ends the run with 1, link_down; then return at once`. B2b, `body()`: `plan(MeasureParts(parts, kit, hud, log, engine.before_key, self.link_failed))`. Test for B2b: `test_a_plan_that_calls_link_failed_ends_with_1_link_down`.

**S11. Exact text.** The record is `ReleaseRecord` in B6b, "Proposed shared changes", 10: `source: str; trigger_ns: int; done_ns: int; after_ms: float` behind the common fields. Its fields, clock and "no confirmed release → no record" stand there and are not changed here. What B2b needs beyond it:
- "Common fields: `t_ns = done_ns`, `lap = leg = -1`, `pos = None`. `after_ms = (done_ns - trigger_ns) / 1e6`."
- "**Where `done_ns` comes from.** `RouteWalker.stop_now`, its guard and `ReleaseGuard` all throw the result of `release_all` away, and `RunParts` does not hold the stop control. So with `gate_sends` the session puts a small object between `InputLayer` and the link: `play` hands on; `release_all` asks `_ending()`, calls the link, and when the answer to the question was True and the result is a `Success`, keeps the report with the smallest `done_ns`, under a lock of its own. Every release of the run goes through it, so the first that worked is found, whoever sent it; one that was sent before the trigger does not count. `connect` and `close` stay on the link itself."
- "**How `FarmExtras` gets both.** `RunParts` gets two last fields with defaults: `trigger: Callable[[], tuple[int | None, str | None]]` (= `_stop_stamp` with the stop control as it is at the moment of the call) and `released: Callable[[], SendReport | None]`."
- "**When it is written.** First step of `cleanup("after_keys")`, so directly after the session's own `release_all`, when all keys are up; never in `on_stop`. Not written when there was no trigger, no confirmed release, or `ready()` was never reached (before it no key can be down, and the clean-up's release may come late without any harm)."
- "**Simulator.** `StopControl.trigger` always takes the real clock. So `SyncStop.trigger`, at the first trigger, replaces `trigger_ns` by the simulated clock's time before it calls `on_stop`; else the record mixes two clocks and `test_same_seed_same_log` breaks on it."
- Tests for B2b: `test_release_record_after_a_cause_the_timer_and_f12` (one line each, the right source); `test_first_release_that_fails_is_not_the_one_kept`; `test_a_release_sent_before_the_trigger_does_not_count`; `test_no_release_record_without_a_trigger_or_before_ready`; `test_release_record_is_written_after_the_keys_are_up`; `test_nothing_is_written_when_the_board_never_confirms`.
