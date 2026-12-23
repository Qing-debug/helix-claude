# DES-B5b: rune visits during a farm run

Status: design for builders (fix round 2 after DES-B5R2 is in the text), 2026-12-22, code read at `p2-bot`, design at 3c6aa6b (`p2-design`). Starts from DES-B5a (`...-b5a-rune-try.md`, §1.3, §2.1, §6; S1 to S4 accepted). DES-B2a P5 and P9 and DES-B2b S1 and S4 are accepted and built in. Fix round 1 after review DES-B5R is in the text.
Words: *round* and *try* as in B5a. A *visit* is one stay at the rune with a limit. *Watch number* = `RuneSighting.rune`. **[run]** = run by this unit, `scripts/des-b5b/{proto,book}.py` (gitignored). **[first value]** = to be checked by M8.

## 1. Scope

### 1.1 In
`RunePolicy`, `VisitLimit`, `RuneView`, `FarmFacts`, `RuneStep`; the bounded loop around B5a's `_round`; which rune is which across visits, and its failed answers; `RuneHooks.idle(False)` in the trip's waits; `RuneRunExtras.farm_hooks`, `.use_running_capture`, `.view`, `.visit`, `.walk_to_stop`, `.watch_fault`, `RuneWatch.fault`, `farm_rune_extras`; the run end after a visit.
Out: everything inside one round (B5a, also "hidden is not gone"); when the engine asks, `before_rune` casts, the wait at stop 1, `RuneVisitRecord` (B2a); the seven new `RunExtras` members (B2b); casts and potions themselves.

### 1.2 Files
| File | Content |
|---|---|
| `src/rune_solver/policy.py` (new) | `RunePolicy`, `RuneStep`, `FarmFacts`, `RuneView`, `VisitLimit`; imports only `attempt_log` and the standard library |
| `src/rune_solver/rune_book.py` (new) | `RuneEntry`, `RuneBook`; imports only `attempt_log`; `RuneSighting` for typing only; writes the answer's type out itself (`_Answer = tuple[tuple[str, ...], tuple[str, ...]]`, the same shape as `trip.Answer`) |
| `src/rune_solver/trip.py` | `RuneTrip.run(..., limit)`, `_finish`, `walk_to`, idle calls, `ENDS_THE_RUN` |
| `src/rune_solver/runtime.py` | `TripLog.run(..., limit)` |
| `src/rune_solver/rotation.py` | imports `ENDS_THE_RUN` from `trip.py` in place of its own `_ENDS_THE_RUN` |
| `src/rune_solver/run.py` | the methods of 2.5 and `farm_rune_extras`, in place of the stubs that B2b's F1 put there; re-exports `RuneView`, `VisitLimit`, `RuneHooks` |
| `src/rune_solver/watch.py` | `RuneWatch.fault()` (2.8); B5a's U3 has changed this file before |
| `src/farm/session.py` (B2b's file) | only V4: the catch of `NotImplementedError` in `make_farm_session` goes (B2b, S17) |

### 1.3 Takes
| Name | From |
|---|---|
| `RuneTrip._round`, `_wait_s`, `_wait_panel_closed`, `RoundResult`, `TripResult.tries`, `trip.panel`, `set_hooks`, `Answer` | B5a U1, U4a, U4b, U5, U6a, U6b |
| `RuneHooks` with `idle = engine.idle` | B2a, filled by B2b in `ready()` |
| `FarmFacts` | the engine, per question |
| `RunParts` (`walker.stop_now`, `clock`, `log`), `get_camera(0, 1, make=False)`, `build_trip_graph` | exist |
| the stubs in `run.py`: six methods of `RuneRunExtras` (`view`, `visit`, `walk_to_stop`, `farm_hooks`, `use_running_capture`, `watch_fault`) and `farm_rune_extras`, with their final signatures, each raising `NotImplementedError` | B2b F1 (S17) |

### 1.4 Gives (all on `route-run`, stamps from the run's `Clock.now_ns()`; names exactly as §4.11)
| Call | Caller | Result, errors |
|---|---|---|
| `RunePolicy.decide(view, farm)` | engine, every `between_legs` turn | pure, never raises |
| `RunePolicy(**numbers)` | `FarmExtras.prepare` | wrong name = `TypeError`; wrong value = `ValueError` naming the field (W2) |
| `view()` | engine | a frozen `RuneView`; before `attach` or without a sighting `RuneView(None, False, None, 0, 0, None, None)` |
| `visit(ev, limit)` | engine, when `decide` said `GO` | `TripResult` with `rune` = the number `view()` shows, `attempts` = rounds, `tries`. Never raises for anything the game does; `RuntimeError` before `attach` |
| `walk_to_stop(ev, pos)` | engine, after `SOLVED` | `None`, `UNREACHED`, or an outcome of `ENDS_THE_RUN` |
| `farm_hooks(hooks)` | `FarmExtras.ready`, once | `RuntimeError` before `attach` |
| `use_running_capture()` | `make_farm_session`, before `run()` | |
| `watch_fault()` | `FarmExtras`, in `between_moves`, `between_legs` and `after_walk` | `None`, or a sentence once the watch has stopped working, the same one for the rest of the run (2.8) |
| `farm_rune_extras(trips, params=RuneParams())` | `make_farm_session` | an unstarted `RuneRunExtras` |

P9 (a visit waits for the first proven move) is the engine's: it does not ask `decide` before. Nothing here repeats the test.

## 2. Design

### 2.1 `RunePolicy` **[run]**
```python
_LEAST = {"max_tries": 1, "visit_s": 1.0, "laps_between": 0, "rune_end_min": 1.0, "quiet_s": 1.0, "late_every_s": 0.0, "after_rune_wait_s": 0.0}
class RunePolicy:                                   # fields and defaults: §4.11
    def __post_init__(self) -> None:                # frozen, so checked once
        for f in fields(self):
            v = getattr(self, f.name); whole = isinstance(f.default, int)
            if isinstance(v, bool) or not isinstance(v, int if whole else (int, float)) or not math.isfinite(v) or v < _LEAST[f.name]:
                raise ValueError(f"rune.{f.name} must be {'a whole number' if whole else 'a number'} of at least {_LEAST[f.name]:g}, got {v!r}")
    def decide(self, view, farm):
        if view.rune is None or view.first_seen_ns is None or not view.present: return RuneStep.FARM
        if view.visits == 0 or view.last_visit_end_ns is None: return RuneStep.GO
        if farm.now_ns - view.first_seen_ns < self.rune_end_min * 60 * NS:
            return RuneStep.GO if farm.laps_since_visit >= self.laps_between else RuneStep.FARM
        if farm.farmed_s < self.quiet_s: return RuneStep.FARM          # 2 minutes without a visit
        if not farm.exp_came: return RuneStep.END
        return RuneStep.GO if farm.now_ns - view.last_visit_end_ns >= self.late_every_s * NS else RuneStep.FARM
    def limit(self): return VisitLimit(self.max_tries, self.visit_s)
```
Numbers: all from §3.3 (H180, H182, H194, ADJ267 C1). An `int` is accepted where a float is meant (JSON has `7`).
Decided: a rune first asked about after minute 20 without a visit so far gets its visit first. Reason: ending a run over a rune that was never tried would be wrong, and it costs 2 minutes.

| Case, played with a leg of 2.6 s, 5 stops **[run]** | Result |
|---|---|
| real rune, never solved, visits of 66 s / 120 s | `END` at minute 22.9 / 24.0, after 16 / 10 visits |
| real rune, a leg of 30 s (lap 150 s) | `END` at minute 21.6 |
| false sighting (EXP keeps coming), visits of 66 s / 120 s | no end; 22 / 15 visits in the first hour, 40 % / 50 % of that hour spent in visits |

Most of that falls at the start: 82 % (visits of 66 s) or 90 % (120 s) of the **first 20 minutes** go into visits, and after them it is one visit every 5 minutes.

Latest end: the last visit ends just before minute 20, so a little EXP still comes in the quiet time; then the next visit starts 5 minutes later, takes at most 2 minutes and one round, and 2 quiet minutes follow: about minute 29 to 31. Accepted: only a run that earns nothing for 9 minutes is lost by it, and any shorter rule would end runs with doubtful sightings.

### 2.2 Which rune is it: `RuneBook` **[run]**
The watch gives a new number after 3 absent looks or for a new place. A rune that was wrongly judged solved and comes back, or one that another player's dot hid for 3 s, is the same rune: with a new number its age, its visits and its failed answers would start again, and minute 20 would never come.
```python
SAME_RUNE_PX = 4            # RuneWatch's moved_px, RuneParams.outcome_spot_px
SAME_RUNE_S = 600.0         # below the 15 minutes the game needs for the next rune after a solve (R1b §2.3)
@dataclass
class RuneEntry:
    rune: int                                   # the first watch number of this rune; RuneView.rune
    pos: tuple[int, int]; first_seen_ns: int; last_seen_ns: int
    failed: frozenset[_Answer] = frozenset()
    solved: tuple[_Answer | None, int] | None = None     # answer and end_ns of the newest round judged SOLVED
    visits: int = 0; tries: int = 0; last_visit_end_ns: int | None = None; last_outcome: AttemptOutcome | None = None
class RuneBook:                                 # route-run only, no lock
    def see(self, s: RuneSighting) -> RuneEntry
```
`see`: 1. known watch number → its entry. 2. Else the newest entry within `SAME_RUNE_PX` on both axes whose `last_seen_ns` is less than `SAME_RUNE_S` before `s.first_seen_ns` → the same rune; the number is noted for it. 3. Else a new entry. 4. `pos` and `last_seen_ns` follow the sighting. 5. `solved` is set and `s.last_seen_ns > solved end` → that answer was wrong: it goes into `failed` (nothing to add when it is `None`, B5a §2.2), `solved = None`.
Step 5 is safe on one look: after a real solve no place on the minimap scored above 0.563 against a bar of 0.75, and a match must have the icon's purple too (B5a §2.3).
Memory: one entry per rune, about 4 an hour.

- One `RuneBook` per run, made in `attach`, given to `RuneTrip(..., book=book)` (default: its own new one) and read by `view()`.
- `RuneTrip` alone reads and writes `failed` and `solved`; `RuneRunExtras.visit` alone writes `visits`, `tries`, `last_visit_end_ns`, `last_outcome`.
- `RuneAttempt.rune`, the folders `rune<NNN>_...` and `stop.json` keep the watch number (raw facts). `RuneView.rune`, `TripResult.rune` out of `visit` and so `RuneVisitRecord.rune` carry `RuneEntry.rune` (W1). When they differ, `see`'s caller prints once: `rune 4 is rune 2 again (same place)`.
- What `failed` does: a read **with a spinning arrow** that would press a failed answer again takes the next method of `spinning.RETRY_ORDER`; when no method gives a new answer, the shipped one is pressed again (`solve.attempt`). So a long list never stops the tries, and a read without spinning arrows ignores the list, as today.

**`view()`**: `s = watch.latest()`; `None` → the empty view; else `e = book.see(s)` and `RuneView(e.rune, present, e.first_seen_ns, e.visits, e.tries, e.last_visit_end_ns, e.last_outcome)` with `present = s.present and s.last_seen_ns > e.first_seen_ns`: **a rune counts from its second look at the same place.** Reason: one single wrong look would start a visit, and with no route to that place it would end the run (exit 14). The watch looks once a second and a real rune stays until it is solved, so this costs at most 1 s. A rune that comes back under a new number is present at once, because `e.first_seen_ns` is old. `s.present` holds B5a's rule (hidden is not gone) already. From the first fault of the watch on, `view()` is the empty view (2.8). Asking often costs nothing and changes nothing else.
Between two questions the watch may have gone through several numbers; only the newest counts, and step 2 looks at all entries, so a short false sighting elsewhere does not cut a rune in two.

### 2.3 The bounded loop: `RuneTrip.run(sighting, lap, leg, limit: VisitLimit | None = None) -> TripResult`
One loop for both kinds of run; `limit=None` is the supervised run, with no limit (§3.3, point 8).
```python
ENDS_THE_RUN = frozenset({STOPPED, LINK_DOWN, BAD_MINIMAP, NO_ROUTE})      # of AttemptOutcome
entry = self._book.see(sighting); trip = <as today: trip_no, no_key_yet>, failed=entry.failed
until_ns = None if limit is None else clock.now_ns() + round(limit.max_s * NS)      # the walk to the rune is inside
tries = panels = sent = 0; last = None
while True:
    trip.n += 1
    if last is not None:
        ended = self._retry_wait(trip, last.end_ns, self._wait_s(last))              # writes its own record, as today
        if ended is not None: return finish(ended.outcome)                           # STOPPED, RUNE_GONE
        if until_ns is not None and clock.now_ns() >= until_ns: trip.n -= 1; return finish(last.outcome)    # a potion or hold took the rest
    last = self._round(trip, lap, leg)
    tries += last.is_try; panels += last.panel_opened; sent += last.interact_sent
    if last.outcome is SOLVED: entry.solved = (last.answer, last.end_ns)
    elif last.answer is not None: entry.failed |= {last.answer}; trip.failed = entry.failed
    if last.lost is not None or last.outcome in ENDS_THE_RUN | {SOLVED, RUNE_GONE}: return finish(last.outcome, last.lost)
    if limit is not None and (tries >= limit.max_tries or last.end_ns + round(self._wait_s(last) * NS) >= until_ns): return finish(last.outcome)
```
- The last line does not wait 2 s for a round that may not start any more.
- A round that has begun is finished (§3.3, point 2). Usual length of a round: 3 to 10 s. Worst sum of its own limits: about 120 s (2 walks of 20 s, 5 short walks of up to 6 s, panel 2 s, guards 2 s, burst and keys 3 s, window 3 s, a step away over a node 20 s, look 4 s, closing panel 10.5 s, plus holds of up to 10 s, which end the run). So a visit lasts at most about 4 minutes in theory; a stop cuts it at any time (B5a §2.9).
- `attempts` = `trip.n` = records written. `tries` = sum of `is_try`.

**`_finish(trip, outcome, lost)`**, in this order:
1. `outcome in ENDS_THE_RUN` or `lost` → result at once, no more key.
2. **A panel may still be open** (`trip.panel` set: last round `BAD_READ`, `GUARDED` before the arrows, `ARROWS_IGNORED`; also when `RUNE_GONE` came in the retry wait, before the next round's own panel wait) → `_wait_panel_closed(trip)`, until two pictures in a row show no panel, at most 10.5 s after it was first seen (B5a §2.5); `STOPPED` from it → result at once with `STOPPED`. Also when the last round pressed the interact key and saw no panel (`NO_PANEL`, or `BAD_READ` because the panel model failed): one can open late, or the camera gave no picture. Two pictures without a panel are then enough, about 0.2 s and two looks of the model. **Reason: the next thing after the visit is farming, and its Left, Right, Up and Down would be typed into the open panel as answers.** Without a limit this could not happen; with one it does.
3. `_back_onto_the_map`, now for every outcome that comes this far, in place of `_WALK_BACK = {SOLVED, RUNE_GONE}`. **Reason: a visit can now end `FAILED`, `NO_PANEL`, `UNREACHED` and so on, and farming goes on. When the rune lies on ground that only the trip graph has, the rotation walker cannot place her and would end the run `off_map` after a plain failed visit.** The conditions inside (own node added, map does not place the last read, `back_node` exists) stay.
4. With a limit and not `SOLVED`: one line through `log`:

| Counted | Line |
|---|---|
| `panels > 0` | `rune 2: not solved in this visit (4 tries in 5 rounds, 64 s)` |
| `panels == 0`, `sent > 0` | `rune 2: no rune window was seen in this visit (9 rounds, 121 s): wrong place, wrong interact key, or no usable picture of the game; the reader was never asked` |
| `sent == 0`, in a round she stood at the rune (`GUARDED`, or the key refused) | `rune 2: the character stood at the rune, but the interact key was not pressed in this visit (9 rounds, 121 s): the safety check before the key said no, or the board refused the key; the attempt lines of this rune say which` |
| `sent == 0`, all other | `rune 2: not reached in this visit (3 rounds, 121 s)` |

`RUNE_GONE`: `rune 2 is gone`.

`trip.exact` (B5a §2.6) starts False in every visit: one more missed press at most.

### 2.4 `idle`: potions while the trip waits
The engine's `idle(False)` drinks or holds (rows 1 and 2), sends no movement, and returns early when the run ends. B5a calls `idle(True)` before the interact key. Here:
```python
def _idle_in_wait(self) -> None:                # RuneTrip; handed to Approach as idle: Callable[[], None] (default: does nothing)
    if self._hooks is not None and not self._stop.is_set(): self._hooks.idle(False)        # `_idle` is B5a's pause before the interact key
```
| Place | Rule |
|---|---|
| `_retry_wait`, once per slice of `poll_s` (0.05 s), after the stop and gone checks | not while `trip.panel` is set |
| `Approach.run`, before every read of step 3 (so before each short walk and after each `walk_leg`) | when the call took longer than `poll_s`, `restart_wait()` afterwards: a hold of several seconds is no time with bad pictures |
| `Approach._read`, after a bad read, before its `sleep` | no `restart_wait`, or the 10 s of H152 would never be reached |
| inside `walk_leg` | nothing to do: `TripWalker` keeps `between_moves`, so the engine acts there |

Never called: while `trip.panel` is set (so not in `_wait_panel_closed`), in the step away and the look after an answer, in `leave_rope`, in `_settle`, `_rope_hold` and the polls of `_hold` (2 s at most each while the minimap is good; the read that ends a hold after a missed dot is `_read`, with its pause). After an interact key that showed no panel it is called at once, in the retry wait: that panel is not known to be open (part 5; ruling B5b-V3-D1, H244).
The read that follows is always newer than the call, so nothing is planned from a position before it. A drink takes about 0.3 s, a hold up to 10 s, then the run ends; both use the visit's 120 s.
Longest time from the end of `idle(True)` to the step away or the end of the round, with no look at HP, in a visit: guard 1.0 + reaction 0.4 + panel wait 2.0 + 10.5 = **about 14 s** when the panel could not be read. A usual failed try takes about 8.5 to 9 s until she has looked; one in which every part takes its limit (the look its 4.0 s; the panel closes after the arrows as usual) about 16 s; if the wait for the closed panel also runs to its 10.5 s, about 19 s. The 80 % HP that `idle(True)` waits for before the interact key carries this. A potion key is not sent while the trip knows of an open panel, because nobody knows what the game does with it; into a panel the model never saw it can go, as the next round's interact key can.

### 2.5 `RuneRunExtras`
New state: `_book`, `_trip` (`attach` keeps the `RuneTrip`), `_stop_walker` (= `parts.walker.stop_now`), `_visit_ended_by: AttemptOutcome | None`.
```python
def visit(self, ev, limit):
    ...                                                 # RuntimeError before attach, or when latest() is None
    sighting = self._watch.latest(); entry = self._book.see(sighting)
    result = self._trip_log.run(sighting, ev.lap, ev.leg, limit)
    entry.visits += 1; entry.tries += result.tries
    entry.last_visit_end_ns = self._clock.now_ns(); entry.last_outcome = result.outcome
    self._note_end(result.outcome)
    return replace(result, rune=entry.rune)
def _note_end(self, outcome):                           # RuneRotation's rule, for the farm's two entries (B2b S4)
    if outcome in ENDS_THE_RUN: self._visit_ended_by = outcome; self._stop_walker()
```
- The rune may go or get another number between `view()` and `visit()`, because the engine casts `before_rune` skills in between: `visit` reads `latest()` anew, and `_round` begins with the gone check.
- `end_reason` and `stop_keys["rune_ended_by"]` read `_visit_ended_by`, and `_rotation.ended_by` when that is `None`. The words and their order stay. So `NO_ROUTE` → `no_route` (14), `BAD_MINIMAP` → 12, `LINK_DOWN` → 1. `STOPPED` → `None`: the trigger names the end.
- `lost` in a visit: the visit ends, farming goes on, and the next leg ends the run by its own rule (exit 10), as in the rune run. `_last_lost` is not set by `visit`: after a lost visit that was the last thing of a `--laps` farm run, `stop.json` shows it in `rune_trips`, and the run's final look follows anyway.
- `TripLog.run(sighting, lap, leg, limit=None)` calls `trip.run(sighting, lap, leg)` when `limit` is `None`, else with it; so the fakes of today's tests stay. One entry per visit in `rune_trips`.
- `RuneRotation` is still built by `attach` and is never called in a farm run (`between_legs` is not used there). Nothing switches it off.
- `farm_hooks(hooks)` = `trip.set_hooks(hooks)`.
- `use_running_capture()` = `self._camera = self._make_camera()`. The seam already gives `get_camera(0, 1, make=False)`: the app's own wrapper, which has a camera or gets one from the capture thread; nothing is started. A camera that is busy or being remade gives no picture, which is `NO_PANEL` for that round (B5a §2.9).
- `farm_rune_extras(trips, params=RuneParams())`: `main` and it share one private function that fills in the module's seams, read when called so a test's `setattr` works; `overrides={}`. It loads and starts nothing (`prepare` does).

As built (V4), beyond the lines above:
- `_note_end` asks the trip's stop event: with a stop set, an outcome that is neither a solve nor an end of the run becomes `STOPPED` (`_finish` and `walk_to` can return just before they would have seen it).
- `visit` starts no trip for a sighting that was seen in one look only (2.2's rule; the watch may have taken a new number during the `before_rune` skills): `RUNE_GONE`, 0 attempts, no visit counted.
- `walk_to_stop` raises `RuntimeError` unless the last visit was `SOLVED`.
- The trip's stop event exists from the start, so a stop before `attach` counts.
- `stop_keys` has a seventh key, `rune_watch_fault`; `blind_labels signoff` refuses a run in which it is set.

**`walk_to_stop(ev, pos)`** → `self._trip.walk_to(pos, ev.lap, ev.leg)`, then `_note_end`.
`walk_to`: `_build(pos)` (a map node lies exactly at a stop, so the trip graph is the map's own graph). Then up to `approach_legs` = 2 times: `restart_wait`; one read through `_read`; `walker.no_route(read)` gives a text → log `cannot walk to stop 1 from here: <text>; farming on` and `UNREACHED` (also before the second walk: she may have been knocked to where there is no route, and a walk without one stands still for its 20 s without a potion); `walk_leg(lap, leg, None, node)`:

| Leg ends | Result |
|---|---|
| `REACHED` (also at once, when she stands there) | `None` |
| `TIMED_OUT` with moves | the second leg, then `UNREACHED` |
| `TIMED_OUT` without a move, `OFF_MAP` | `UNREACHED`; the next leg of the rotation ends the run if she is really lost |
| `STOPPED`, `LINK_DOWN`, `BAD_MINIMAP`; the read ended with one of them | that outcome |

- **No route to stop 1 is not `NO_ROUTE`.** That outcome ends the run (H157) because a rune cannot be reached; here the walk is only for the wait at stop 1, and the design's rule is to carry on without it.
- Two legs, because the engine casts between the moves of this walk (rows 1, 2, 4) and four casts can use up a part of the 20 s.
- She may stand 14 px from the rune after the look, or on a map node after the way back; both are placed by the map's graph.

### 2.6 Every end and missing input
| Event | Effect |
|---|---|
| F12, a cause of `SafetyMonitor`, timer | `on_stop` sets the trip's stop event; round, retry wait and `idle` see it; `STOPPED`, no key after it |
| `RUNE_GONE` | visit over, farming goes on; the next `view()` says `present=False` |
| the rune watch stops working (2.8) | `view()` is empty, so no new visit; a visit that is under way ends by its own limits; farming goes on; `FarmExtras` writes one `runewatch` line and one warning (B2b §2.3) |
| wrongly `SOLVED` | she goes to stop 1 and waits (7 s lost), the watch sees the rune again, `see` moves the answer to `failed`, the next visit comes after one lap. `RuneVisitRecord` then has two `solved` lines for one rune number: a sign for B9's reader |
| guard says no for every round | no try; the 120 s end the visit; the engine's row 1 or the monitor deals with the reason |
| the rune is on ground without a route | exit 14 at the first visit (H157) |
| no HP known | the guard says no (B6a); visits press nothing |
| minimap frozen | no look counts; the trip's or the walker's 10 s rule ends the run |
| `rune_attempts.jsonl` cannot be written | one line, the visit goes on, as today |
| `solve_runes` False or a measurement plan | no object: none of this is imported (`run.py` is imported inside `make_farm_session`, only when wanted) |

### 2.7 Every class (H198)
No line here names a class, a skill or a way of moving. The walks use the class's `MoveSet` through `trip_map.rg.params`; `before_rune` is a mark in the kit's data. A flash-jump class, for example Night Lord: its row in `CLASS_TABLE` and a profile, for example `{"interact_key": "y", "rune": {"after_rune_wait_s": 5}}`, change the walks, the key and the wait; policy, book and loop are the same objects. V2 has a test with a class that only walks.

### 2.8 When the watch stops working (B2b, S14)
Today's watch can stop working without a word in any file: its thread ends, or it lives and every look fails. `latest()` then keeps its last sighting with `present=True`.
- `RuneWatch.fault() -> str | None`, any thread: a sentence once the watch has stopped working, and the same one for the rest of the run.
  - (a) `BROKEN_LOOKS = 5` [first value] looks in a row have failed, by an exception or by a `Failure` of `locate_all`: `every look failed: <last text>`. A look without a new picture neither counts nor resets; one that worked resets. With about one look a second the fault is known after 5 s.
  - (b) `start()` was called, `stop()` was not, and the thread is not alive: `its thread has ended`.
- `RuneRunExtras.watch_fault() -> str | None` gives it, `None` before the watch started.
- `view()` gives the empty view from the first fault on. Without this the engine would go to the same place after every round.

## 3. Traps in the code
| Where | Trap |
|---|---|
| `trip.RuneTrip._back_onto_the_map`, `_WALK_BACK` | lists only `SOLVED` and `RUNE_GONE`; every other end of a limited visit would leave her off the map (2.3) |
| `trip._retry_wait` | raises the record number before the wait: a visit that ends by time after the wait must take it back, or `attempts` is one too many |
| B5a `_round` step 2 | waits for an open panel before its own gone check, but `_retry_wait` has a gone check too and does not wait: `RUNE_GONE` from there can come with a panel open, so `_finish` waits |
| `test_trip.test_a_new_trip_starts_with_no_failed_answers` | pins the opposite of §3.3, point 6, for a second trip of the same rune number. It is rewritten: same rune → the pairs stay; other place → empty. The supervised run changes with it, only for a rune that was wrongly solved |
| `rotation._ENDS_THE_RUN` | `trip.py` cannot import it (a circle): the set moves to `trip.py` |
| `RuneRunExtras.end_reason` | today only `_rotation.ended_by`; the tests put a `SimpleNamespace` there, so ask `_visit_ended_by` first and leave the rest |
| `RuneRunExtras.attach` | raises without `_camera`: `use_running_capture()` must come before `run()` |
| `policy.py` | must not import `run.py` (session, capture, a circle): `RuneView` and `VisitLimit` live in `policy.py` (W1) |
| `BadStretch.bad` | adds the time since the last read, so a long `idle` before a bad read counts as bad time: `restart_wait` rule in 2.4 |
| `TripWalker` | copies the config with only `between_legs=None`; the new hooks stay, which 2.4 needs |
| `RuneRotation` and `visit` | both would run trips; `FarmExtras.between_legs` must never call `RuneRunExtras.between_legs` |
| `runtime.TripLog` | prints the watch number |
| `run.py`, the stubs of B2b's F1 | `RuneRunExtras` already has the six methods and the module has `farm_rune_extras`: V4 replaces the bodies and adds no second method of the same name |
| `RuneWatch.latest()` | keeps the last sighting with `present=True` after the watch has stopped working: `view()` asks `fault()` first |

## 4. Build plan
Order: V1 any time; V2 after V1 and B5a **U7a**; V3 after V2; V4 after V3 and after B2b's F4, whose catch it takes out (it also replaces F1's stubs; it may come after B2b's F6, B2b §4); V5 last, after B5a U7b. **V1 is built early:** B2b's F1 (the types of its stubs) and B2a's E2 (`RuneStep` in `choose.py`, `RuneView` in `status.py`) wait for it, and it waits for nothing (B2a §4, B2b §4). B5a's U7b waits for V1 and is not built beside V2, V3 or V4 (`trip.py`, `run.py`). All tests in `tests/rune_solver/`. Every unit ends with `python tools/check.py --full` green and `src/rune_solver/CLAUDE.md` corrected for what it changed. B2a and B2b use their own stand-ins (`FakeRune`, `SimRune`) until V4; only V1's `policy.py` is needed by them early. In every unit read the test files by test name, not whole, `test_trip.py` above all (28k tokens), and `trip.py` and `run.py` by function.

**V1. `policy.py`, `rune_book.py`. ~45k. Not subtle.** Pure; start from `scripts/des-b5b/`. `rune_book.py` does not import `trip.py`, which will import it: it writes `_Answer` out itself (1.2).
Tests first (all fail: no module). `test_policy.py`: one per line of `decide`; `test_first_visit_even_after_minute_20`; `test_late_waits_for_two_quiet_minutes`; `test_late_with_exp_goes_every_5_minutes`; `test_not_present_farms`; `test_a_played_hour` (the table of 2.1); `test_bad_numbers_name_the_field` (0 tries, 2.5 tries, nan, True, -1); `test_import_loads_no_capture_model_or_session_module`.
`test_rune_book.py`: `test_same_place_new_number_is_the_same_rune`; `test_same_place_after_15_minutes_is_new`; `test_a_false_sighting_between_does_not_split_it`; `test_seen_after_solved_makes_the_answer_failed`; `test_seen_after_solved_without_an_answer_adds_nothing`; `test_an_old_look_after_solved_changes_nothing`; `test_5_px_away_is_another_rune`.

**V2. The bounded loop. ~90k. Subtle: timing, and keys into an open panel.** `trip.py`, `rotation.py` (import). Scripted `_round` results for the loop; the fakes of `test_trip.py` for `_finish`.
Tests first: `test_four_tries_end_the_visit`; `test_rounds_that_are_no_tries_do_not_count`; `test_120_s_start_with_the_walk`; `test_a_begun_round_is_finished`; `test_no_wait_when_no_round_can_follow`; `test_time_used_up_by_idle_ends_without_a_record`; `test_failed_answers_reach_the_next_visit`; `test_visit_waits_for_an_open_panel_before_it_returns` (one case each for `BAD_READ`, `GUARDED`, `ARROWS_IGNORED`, and `RUNE_GONE` in the retry wait; checks that no walk or key comes before the panel is gone); `test_failed_visit_on_ground_the_map_lacks_walks_back` (fails with today's set: no walk); `test_ends_of_the_run_send_nothing_more`; `test_no_limit_as_before` (record list of an old test, with 6 failed tries); `test_line_for_a_visit_without_a_panel`, `..._not_reached`; `test_class_that_only_walks`.
Done: all of `test_trip.py` green, only the one test of part 3 changed.

**V3. `idle` in the waits, `walk_to`. ~70k. Subtle: timing.** `trip.py`.
Tests first: `test_idle_in_every_slice_of_the_retry_wait`; `test_no_idle_while_the_panel_is_open`; `test_idle_before_each_short_walk_and_the_read_is_newer`; `test_long_idle_is_no_bad_picture_time`; `test_idle_during_bad_pictures_still_ends_after_10_s`; `test_stop_inside_idle_sends_nothing`; `test_without_hooks_same_calls`; for `walk_to` one test per row of its table and `test_no_route_to_stop_1_farms_on`.

**V4. `RuneRunExtras`. ~95k. Subtle: the run's end.** `run.py`, `runtime.py`, `watch.py`, and `src/farm/session.py` for the stubs (B2b, S17). The six methods and `farm_rune_extras` replace B2b F1's stubs. `make_farm_session` loses its catch of `NotImplementedError`, and the two tests that pin the stubs go: `test_rune_stubs_say_that_they_are_not_built` (B2b F1) and `test_runes_on_before_v4_are_refused_with_a_sentence` (B2b F4). The watch's fault (2.8) is built here.
Tests first, in `test_rune_visits.py`: `test_view_before_attach_is_empty`; `test_one_look_is_no_rune_yet` (one look: `present` False, the engine farms on; the second look at the same place: True); `test_a_rune_that_comes_back_is_present_at_once`; `test_view_counts_visits_and_tries_over_two_visits`; `test_visit_reads_the_newest_sighting`; `test_visit_result_carries_the_views_number`; `test_visit_no_route_stops_the_walker_and_ends_14`, the same for link (1) and minimap (12), and for `walk_to_stop`; `test_stopped_visit_leaves_the_reason_to_the_trigger`; `test_failed_visit_does_not_stop_the_walker`; `test_wrongly_solved_rune_is_visited_again_with_its_answer_failed`; `test_use_running_capture_starts_nothing_and_attach_works` (today `RuntimeError`); `test_one_camera_with_the_app` (the wrapper is the one `get_camera` holds); `test_farm_rune_extras_fills_the_seams`; `test_rune_ended_by_in_stop_json`; `test_view_is_empty_after_a_fault`. In `test_watch.py` (2.8): `test_five_failed_looks_are_a_fault_and_a_good_one_resets`; `test_a_thread_that_ended_is_a_fault_and_a_stopped_one_is_not`; `test_a_frozen_picture_is_no_fault`. The whole of `test_rune_run.py` stays green unedited.

**V5. Joined run in the farm simulator. ~80k. Subtle: threads, run end.** After V4, B2a E4, B2b F6, B5a U7b. A test helper replaces `SimRune` by the real `RuneRunExtras` with a simulated watch, a made-up panel source and scripted readers (`test_rotation.Sim12` shows a trip on the simulated walker).
Runs: solved in the first visit → stop 1, 7 s, a new lap; four wrong answers → one whole round of stops → second visit with four pairs in `avoid`; never solved, EXP falling by the penalty table → exit 26 between minute 20 and 31; HP falls below the limit in the retry wait → a drink there; F12 in every part of a visit → no key after it; a panel left open → no arrow before it is closed; no route → 14.
Done: these pass, then M8b (B5a) may start. Sizes together ~380k over 5 units.

### In the game (with M8b, H169 rules)
| Fact | Read from | Good when | If not |
|---|---|---|---|
| length of a visit | `RuneVisitRecord` `t_ns` to `end_ns` | first try finished 30 s after the sighting, a visit under 70 s | the step that is too long |
| potions during a visit | `DrinkRecord` between the visit's stamps; HP in the recording | HP never under 30 % | V3's places |
| walk to stop 1 | legs and pictures | reached in one leg | `UNREACHED` farms on; look at the route |
| the same place gets one number | `rune_sightings` in `stop.json` | one per real rune | 2.2's two numbers |

Before each: the simulated check of V5.

## 5. Open facts
| Fact | Until then | Settled by | Blocks |
|---|---|---|---|
| a false sighting costs up to half of the first hour (2.1) | none was found in 322 minimap crops of other maps (B5a §2.3) | a look at `rune_sightings` in the first run on each new map: any sighting without an icon in the picture | nothing |
| a purple dot that moves gives a new rune at each place | settled: each new place needs two looks (2.2), and the dot's shape scores under the bar (B5a §2.3) | M8 on a map with other players | nothing |
| a potion key while the rune panel is known to be open | not sent (2.4) | not needed unless HP falls under 30 % in such a time | nothing |
| next rune sooner than 10 minutes at the same place, for example after another player used one | it takes over the age and the failed answers of the old one; the visits go on | `rune_sightings` over the long runs | nothing |
| whether 120 s are enough on large maps | `visit_s` is a profile number | `RuneVisitRecord` with 0 tries | nothing |

## 6. Proposed shared changes
| Id | Name | Change | Why |
|---|---|---|---|
| W1 | `RuneView`, `VisitLimit` (§4.11 table and code) | defined in `src/rune_solver/policy.py`, re-exported by `run.py`. `RuneView.rune` = "the number under which this rune was first seen (`RuneEntry.rune`); a later watch number at the same place within 10 minutes is the same rune", in place of `RuneSighting.rune`. `TripResult.rune` out of `visit` is the same number. `RuneView.present` = "seen now, and at least twice at this place" (2.2) | `policy.py` needs both types and may not import `run.py`; and else minute 20 is never reached for a rune that is wrongly judged solved |
| W2 | B2b, `FarmExtras.prepare` step 2 | catch `ValueError` as well as `TypeError` → `Failure` with the text | a wrong number in the profile would be a crash (7) in place of exit 5 |
| W3 | B2b, `make_farm_session` step 6 | import `src.rune_solver.run` inside the function and only when runes are on; `trips = settings.out / "runes"` | the import loads the solver; the pictures of a run lie with the run, and `check_out` has already refused a folder that holds an earlier run |

DES-B2b's S1 (`farm_rune_extras`), S4 (`end_reason` after `visit` and `walk_to_stop`), S14 (the watch's fault, 2.8) and S17 (F1's stubs) fit as written and are built in V4. No clash with B5a: `_round`, `RoundResult`, `_wait_s` and `_wait_panel_closed` are used as it gives them.
