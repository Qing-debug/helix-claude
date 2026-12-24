# DES-B2a: the farming engine (walker hooks, choice of action, cooldowns, pace, records)

Base: design 3c6aa6b (`p2-design`), code `p2-bot`. Sibling: DES-B2b (`FarmExtras`, `session.py`, start order, `make_farm_session`, `src/farm/sim/`, import contracts) starts from §1.3 here.
H260 (2026-12-24) replaces, on a map with no farm file only, the attacks at a stop and the drawn attack before a move (`attacks`, `move_attack`, `face` in 2.6): there one attack goes out after every teleport that moved her. A map with a farm file is as written here.

"Run" = executed by this unit on an export of `p2-bot` (2026-12-22). "[first value]" = nobody measured it. `§` with a number above 2.9 means the design.

## 1. Scope, inputs, what it gives and takes

### 1.1 Files this unit owns

| File | Content |
|---|---|
| `src/route/walker.py`, `src/route/leg_log.py` | the two hooks and `LapRecord.cut` (frozen-file exception C3) |
| `src/farm/status.py` | `Mode`, `FarmStatus` (re-exported by `extras.py` and `session.py`, P2) |
| `src/farm/records.py` | ten record types: the six of §4.11 and four accepted later: `RuneSeenRecord`, `HoldRecord` (B9, S8 and S9), `ReleaseRecord` (B6b, change 10; written by B2b), `RuneWatchRecord` (B2b, S13; written by B2b); whole text in §2.10 |
| `src/farm/choose.py`, `cooldowns.py`, `pace.py` | pure or clock-free parts, code in §2.3 to §2.5 |
| `src/farm/drinks.py`, `exp_clock.py` | `DrinkWatch`, `ExpClock` |
| `src/farm/engine.py` | `EngineParts`, `FarmEngine` |

### 1.2 Takes (all names as in §4.11)

`HudWatch.latest/wait_newer`, `HudState`, `exp_gain` (B1) · `unsure`, `SafetyMonitor.check/report`, `StopCause` (B6) · `FarmPlan`, `StopPlan` (B8) · `ActiveKit`, `ActiveSkill`, `Profile` (B3) · `InputLayer.cast/tap`, `Key`, `key_name` (B4) · `RunePolicy`, `RuneStep`, `FarmFacts`, `RuneView`, `visit`, `walk_to_stop` (B5b) · `FarmLog.write` (B9).

### 1.3 Gives to B2b

```python
@dataclass(frozen=True)
class EngineParts:                                  # made by FarmExtras in ready(), after run_start_checks gave the FarmPlan
    layer: InputLayer; clock: Clock                 # RunParts.layer, RunParts.clock (virtual in the simulator)
    hud: HudWatch; safety: SafetyMonitor
    plan: FarmPlan; kit: ActiveKit; profile: Profile; has_mp: bool      # has_mp = CLASS_TABLE[class_key].mp
    policy: RunePolicy
    rune: RuneSide | None                           # the run's RuneRunExtras; None = profile.solve_runes is False: row 3 is off
    log: FarmLog; say: Callable[[str], None]        # say = one line for the user
    on_status: Callable[[FarmStatus], None]         # called on route-run, at most every STATUS_EVERY_S
    link_failed: Callable[[str], None]              # ends the run with exit 1, link_down (P3)
    stop: threading.Event                           # set by FarmExtras.on_stop BEFORE its release_all
    use_stimulus: bool                              # RunParts.config.use_stimulus; False in the simulator
    rng: np.random.Generator                        # the engine's own; never RunParts.rng, whose draws are pinned
    measuring: bool = False                         # True = a measurement plan: rows 1 and 2 act from the start (§2.6), NO_EXP is off (§2.7)
class RuneSide(Protocol):                           # what the engine asks of RuneRunExtras (§4.11, same signatures); FakeRune and SimRune fit too
    def view(self) -> RuneView: ...
    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult: ...
    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> AttemptOutcome | None: ...
class FarmEngine:                                   # every method on route-run only, no lock
    @staticmethod
    def make(p: EngineParts) -> Result["FarmEngine", str]       # Failure -> exit 5, farm_file (§2.9)
    def between_moves(self, ev: BetweenMoves) -> HookDid
    def between_legs(self, ev: BetweenLegs) -> None
    def next_rotation(self, ev: BetweenLegs) -> LapStep
    def idle(self, before_interact: bool) -> None               # goes into RuneHooks.idle: rows 1 and 2
    def before_key(self) -> bool                                # goes into MeasureParts.before_key: rows 0 to 2; False = the run is ending
    def status(self) -> FarmStatus                              # newest snapshot; also valid after the run
```

`RuneSide` is a protocol for two reasons: `RuneRunExtras` gets these three methods only in B5b's V4, long after this engine, and `engine.py` must not load `src.rune_solver.run`, which loads the solver (B5b W3). So `engine.py` names `TripResult` and `FarmLog` only under `TYPE_CHECKING`.

What B2b must do with it:
1. The walker's config is built (step 7) before the plan exists (step 11a). So `FarmExtras.between_moves` / `next_rotation` return `FarmExtras`'s own methods, which hand over to the engine and answer `NOTHING` / `GO_ON` while there is none.
2. `on_stop`: set `stop`, then `release_all`. The engine reads only this event, never the walker's flag.
3. `RuneHooks(interact_key=profile.interact_key, may_press=lambda a: may_press(hud, a), panel_seen=lambda b, u: hud.expect("rune_panel", b, u), idle=engine.idle)`.
4. `on_status` wraps the snapshot into `RunEvent(kind="farm", data=status)`.
5. Do not call `RuneRunExtras.between_legs` in a farm run (§4.2). `next_rotation` and `between_moves` survive in the rune trip's walker, because `TripWalker` copies the config with only `between_legs=None`; that is wanted for `between_moves`, and `next_rotation` is never asked there (`run` is not called).
6. Simulator stand-ins: `HudWatch.wait_newer(after_ns, timeout_s)` must advance the virtual clock when it has nothing new, else a hold never ends. `latest()` must answer for the clock's time.
7. A measurement run uses only `before_key`: build the engine with `measuring=True`.

## 2. The design

### 2.1 The two hooks in the walker (built and run as a prototype)

Types as in §2.2 of the design, in `walker.py` after `BetweenLegs`; `HOOK_LEG_CAP_S = 10.0` [first value] beside `_GUARD_JOIN_S`. The diff below is the prototype that passed; the build unit adds the docstring paragraphs and full type hints.

Choices the design left open:
- `moves_sent` counts sends that succeeded (`_Leg.sent`), not `len(entries)`: `_send` also appends an entry for a refused send, and then "no move went out since then" would be wrong.
- `settled` lives on the walker (`_steady`), not on `_Leg`, because the first pass of a leg speaks about the last settle of the leg before. It is False before the first move of a walker and after a settle that ran out of time (`_settle` returns the same shape for both endings today, so the value cannot be taken from its result).
- `NOTHING` changes nothing, not even a clock field; its time counts for the leg.
- After `ACTED` or `HELD` `_ask` sets `sent_from = None` (review B2a-E1R, I1). The comparison with the move sent has been made for this read, so nothing is lost. Without it a character on a rope, where the branch sets `rope_tries` back to 0 and asks the hook again, reads the same place as `sent_from`, so the rope rule starts over and the planner's move never goes out; and a character knocked back onto the old read during a long hold would count as "the move did nothing". Leaving `rope_tries` alone instead is no fix: an unplaced read on the same rope would then end the run as `off_map`. The still timer is not touched.
- `max_laps` compares completed laps (`laps < max_laps`) instead of the lap number, because a cut lap has a number but does not count. Without a cut both are the same test.
- A lap whose last leg reached stop 1 and then got `RESTART` is a whole lap: `cut` False, counted.
- A `RESTART` in lap 0 changes no walk (lap 1 begins with leg 0 anyway), but it sets the count of failed legs back to 0, as in every other lap. Run with a walker whose legs all fail: three tries in lap 1, then `unreached`; without the reset two tries and a line that says three.
- `LapRecord.cut` needs `repr=False`: the trace test writes the record's repr into every pinned digest.

| Run | Result |
|---|---|
| `test_walker_trace.py` with `cut: bool = False` | **fails** (`faults_seed2`) |
| the same with `field(default=False, repr=False)`, hooks `None`; plus `test_leg_log`, `test_session`, `test_between_legs` | with `-m "not slow"`: 202 passed, 1 left out as slow, 1 failed as expected (the pinned field list, §3) |
| simulator command, seed 1, hook always `NOTHING` | 348 moves (the root `CLAUDE.md` figure), 141 legs, 6 of 6 PASS; the simulated time was not compared, E1 does that |
| hook `ACTED`, 0.9 s before every move | the same 348 moves, 0 timed out, 0 stalls |
| hook `HELD`, 3 s before every move | the same 348 moves, 0 timed out, 0 stalls |
| `RESTART` after leg 2 of every fifth lap | 20 full laps, 4 cut laps written, 153 of 153 legs reached; the report's no-op bar fails with 4.79 % (needs 5 %), because more legs draw other noise (H81) |

```diff
@@ -89,2 +89,3 @@
 from dataclasses import dataclass, field, replace
+from enum import Enum
 from typing import Protocol
@@ -115,2 +116,4 @@
 _GUARD_PERIOD_S = 0.05  # the stop guard sends release_all this often, in wall time (PB-D4)
+HOOK_LEG_CAP_S = 10.0
+_HOOK_CAP_NS = round(HOOK_LEG_CAP_S * _NS_PER_S)
 _GUARD_JOIN_S = 1.0     # how long run waits for the stop guard to end
@@ -153,2 +156,4 @@
 
+    lap: int
+    leg: int
     dst: Node
@@ -169,2 +174,4 @@
     sent_from: tuple[int, int] | None = None  # the read the last move was sent from; the same read again: no-op
+    sent: int = 0
+    hook_ns: int = 0
     bad: BadStretch | None = None  # the bad-picture rule's stretch (H152); None with the rule off
@@ -185,2 +192,24 @@
 
+class HookDid(Enum):
+    NOTHING = "nothing"
+    ACTED = "acted"
+    HELD = "held"
+
+
+@dataclass(frozen=True)
+class BetweenMoves:
+    lap: int
+    leg: int
+    moves_sent: int
+    pos: tuple[int, int]
+    read_ns: int
+    next_move: Move
+    settled: bool
+
+
+class LapStep(Enum):
+    GO_ON = "go_on"
+    RESTART = "restart"
+
+
 @dataclass(frozen=True)
@@ -197,2 +226,4 @@
     failed_legs_stop: int | None = field(default=None, repr=False)
+    between_moves: Callable[[BetweenMoves], HookDid] | None = field(default=None, repr=False)
+    next_rotation: Callable[[BetweenLegs], LapStep] | None = field(default=None, repr=False)
 
@@ -212,2 +243,3 @@
     failed: int = 0
+    restart: bool = False
 
@@ -240,2 +272,3 @@
         self._stop = threading.Event()  # set by stop_now; walk_leg only reads it
+        self._steady = False
         self._finished = threading.Event()  # "run finished": set once run is about to return
@@ -259,3 +292,3 @@
                        dst.minimap_position)
-        s = _Leg(dst, params, clock, timeout_ns, stall_ns, start_ns, last_progress=start_ns)
+        s = _Leg(lap, leg, dst, params, clock, timeout_ns, stall_ns, start_ns, last_progress=start_ns)
         if self._config.bad_picture is not None:
@@ -314,4 +347,26 @@
             return LegOutcome.STOPPED
+        if self._config.between_moves is not None and not on_rope:
+            did = self._ask(self._config.between_moves, s, move, pos, read_ns)
+            if self._stop.is_set():
+                return LegOutcome.STOPPED
+            if did is not HookDid.NOTHING:
+                return None
         return self._send(s, move, decision, pos, read_pos, read_ns)
 
+    def _ask(self, hook, s: _Leg, move: Move, pos: tuple[int, int], read_ns: int) -> HookDid:
+        t0 = s.clock.now_ns()
+        did = hook(BetweenMoves(s.lap, s.leg, s.sent, pos, read_ns, move, self._steady))
+        if did is HookDid.NOTHING:
+            return did
+        t1 = s.clock.now_ns()
+        spent = t1 - t0
+        if did is HookDid.ACTED:
+            spent = min(spent, _HOOK_CAP_NS - s.hook_ns)
+            s.hook_ns += spent
+        s.start_ns += spent
+        s.last_progress += spent
+        s.sent_from = None   # the move sent was compared for this read; the next one is not "the same read again"
+        if s.bad is not None:
+            s.bad.restart(t1)
+        return did
+
     def _count_stall(self, s: _Leg, now: int) -> None:
@@ -445,2 +500,3 @@
         s.sent_from = read_pos if failure is None else None
+        s.sent += failure is None
         if self._observer is not None:
@@ -515,5 +571,8 @@
 
+        if tally.restart:
+            tally.restart, tally.failed = False, 0
         lap = 1
-        while self._config.max_laps is None or lap <= self._config.max_laps:
+        while self._config.max_laps is None or laps < self._config.max_laps:
             records: list[LegRecord] = []
+            cut = False
             for i in range(n):
@@ -522,6 +581,10 @@
                     return RunSummary(laps, tally.legs, ended)
+                if tally.restart:
+                    tally.restart, tally.failed = False, 0
+                    cut = i < n - 1 or records[-1].outcome != LegOutcome.REACHED
+                    break
             all_reached = all(r.outcome == LegOutcome.REACHED for r in records)
             self._log(self._sink.write_lap(
-                LapRecord(lap, records[0].start_ns, records[-1].end_ns, len(records), all_reached)))
-            laps += 1
+                LapRecord(lap, records[0].start_ns, records[-1].end_ns, len(records), all_reached, cut)))
+            laps += not cut
             lap += 1
@@ -547,6 +610,6 @@
                 tally.failed = 0  # LEG237-D1 A: a reached stop starts the count again (the one place of the reset)
-                self._between_legs(lap, leg, record)
+                self._between_legs(lap, leg, record, tally)
                 return None
             if stop_after is None:  # the rule off: a timed-out leg goes on to the next stop, as before H153
-                self._between_legs(lap, leg, record)
+                self._between_legs(lap, leg, record, tally)
                 return None
@@ -562,3 +625,5 @@
                                    f"(try {tally.failed} of {stop_after}); trying the same stop again")
-                self._between_legs(lap, leg, record)  # C19: this failed leg is retried; end (c) returns before the hook
+                self._between_legs(lap, leg, record, tally)  # C19: this failed leg is retried; end (c) returns before the hook
+                if tally.restart:
+                    return None
                 continue
@@ -568,3 +633,3 @@
 
-    def _between_legs(self, lap: int, leg: int, record: LegRecord) -> None:
+    def _between_legs(self, lap: int, leg: int, record: LegRecord, tally: _Tally) -> None:
         """Call the config's `between_legs` hook (Feature C, C19, R10) for the leg just written, when it is set, the leg
@@ -573,3 +638,7 @@
         if hook is not None and record.outcome in _HOOKED and not self._stop.is_set():
-            hook(BetweenLegs(lap, leg, record))
+            ev = BetweenLegs(lap, leg, record)
+            hook(ev)
+            ask = self._config.next_rotation
+            if ask is not None and not self._stop.is_set():
+                tally.restart = ask(ev) is LapStep.RESTART
 
@@ -614,2 +683,3 @@
         timeout_ns = params.settle_timeout_s * _NS_PER_S
+        self._steady = False
         clock.sleep(params.min_settle_s)
@@ -625,2 +695,3 @@
                 if current == last:
+                    self._steady = True
                     return current, False
@@ -19,3 +19,3 @@
 import os
-from dataclasses import dataclass
+from dataclasses import dataclass, field
 from enum import StrEnum
@@ -73,2 +73,3 @@
     all_reached: bool
+    cut: bool = field(default=False, repr=False)
 
@@ -136,2 +137,3 @@
         "all_reached": rec.all_reached,
+        **({"cut": True} if rec.cut else {}),
     }
```

### 2.2 One decision point, step by step

`_look(where...)` is shared by both hooks, `idle` and `before_key`:
1. `stop.is_set()` → leave (between moves: `HELD`; the walker looks at its own flag next).
2. `safety.check()`; then step 1 again, because it may have ended the run.
3. `state = hud.latest()`, `now = clock.now_ns()`.
4. `ExpClock.tick(now, state, farming)` at every look, also with a state seen before (it brings no gain then); otherwise a rune visit right after `opened` would count as time without a proved move. Feed the others with `state` when its `t_ns` is new: `DrinkWatch.see`, `HudRecord` (the first one; then at a change of 5 % of HP, MP or EXP, at a new level, when a field becomes `None` or readable again, and 1 s after the last one; `t_ns` = the state's `t_ns`, not `now`), the level lines (§2.9). One a second is what M16 needs (B9); it costs 3,600 lines of 150 bytes an hour and 0.02 ms each.
   With or without a new state: `view = rune.view()` (without a rune object: nothing). When `view.present`, `view.rune` and `view.first_seen_ns` are not `None` and the number is not in `_runes_written`: add it and write `RuneSeenRecord(now, lap, leg, pos, view.rune, view.first_seen_ns)`. It stands before step 7, so a hold or a drink in the same look does not delay it. Not asked in `idle`: a rune that comes up during a visit is written at the first look after it. `_runes_written` is a set of the engine, one per run.
5. `NO_EXP` test (§2.7; off when `measuring` or without an ATTACK in the kit). 6. `on_status` when `STATUS_EVERY_S` = 0.5 s [first value] have passed.
7. `choose(state, book.due(now), rune, mode, where, rules)`.
8. A key (a potion, a cast, the loot key) goes out only on a picture stamped after this `_look` began: the newest one may be 2 s old, and another window may have come to the front since. When step 7 asks for a key and `state.t_ns` is not after that start, wait for the next picture in slices of `SLICE_S` and run steps 1 to 7 again, until the picture is newer, the answer is no longer a key, or the run ends. With no newer picture the state grows older than 2 s and row 1 holds. The reaction runs during the wait: a potion's counts from the first picture of this look that asked for it, a cast's from the walker's read. The `_look` right after a hold belongs to the same question (it keeps the start of the `_look` before the hold), so the picture that ended the hold counts.

A call that ends in `NOTHING` does no file write but step 4's, no wait and no draw but the one of §2.6: the walker's rhythm stays as measured.

### 2.3 `choose`

Changes against the sketch in §4.2: time and the drink timers are in `Where`, so the function stays pure and needs no clock. The code was run with Kanna's level-53 rows and a Hero (§2.10).

```python
"""src/farm/choose.py: what to do now. Pure: no clock, no random draw, no name of a class or skill."""
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum


class ActionKind(Enum):
    HOLD = "hold"; DRINK = "drink"; RUNE = "rune"; END_RUNE = "end_rune"
    CAST = "cast"; LOOT = "loot"


@dataclass(frozen=True)
class Action:
    kind: ActionKind
    skill: "ActiveSkill | None" = None                 # CAST
    what: str | None = None                            # DRINK: "hp" or "mp"
    why: str = ""                                      # CAST: CastRecord.why; HOLD: the text of unsure()


@dataclass(frozen=True)
class Where:
    now_ns: int
    at_stop: bool                                      # a between_legs turn; False = a between_moves call, idle or before_key
    stop: "StopPlan"                                   # the stop she stands at, or the one she walks to
    settled: bool                                      # BetweenMoves.settled; True at a stop
    opened: bool                                       # a move of this run had its expected effect (§3.1, The run, 1)
    attacks_left: int                                  # 0 = no attack now, whatever the reason
    casts: bool                                        # row 4 allowed: the stop's STOP_MAX_S is not used up
    loot: bool                                         # row 6 still to do at this stop
    drink_ok: tuple[bool, bool]                        # hp, mp: DrinkWatch.ready(...)
    before_interact: bool = False


@dataclass(frozen=True)
class FarmRules:
    hp_low: float; mp_low: float; hp_before_rune: float
    hp_drink: bool; mp_drink: bool                     # the profile has the key, and for mp the class has MP
    at_stop_only: frozenset[str]                       # ids in any StopPlan.place, and every skill with lives == "placed"


def _first(skills):
    return min(skills, key=lambda s: (s.order, -s.cooldown_s), default=None)


def choose(state, due: Sequence["ActiveSkill"], rune, mode, where: Where, rules: FarmRules) -> Action | None:
    reason = unsure(state, where.now_ns)                                                       # row 1
    if reason is not None:
        return Action(ActionKind.HOLD, why=reason)
    if not where.opened:
        return None
    hp_limit = rules.hp_before_rune if where.before_interact else rules.hp_low                 # row 2
    if rules.hp_drink and where.drink_ok[0] and state.hp < hp_limit:
        return Action(ActionKind.DRINK, what="hp")
    if rules.mp_drink and where.drink_ok[1] and state.mp is not None and state.mp < rules.mp_low:
        return Action(ActionKind.DRINK, what="mp")
    if mode is Mode.RUNE:
        return None
    if where.at_stop and rune is RuneStep.GO:                                                  # row 3
        return Action(ActionKind.RUNE)
    if where.at_stop and rune is RuneStep.END:
        return Action(ActionKind.END_RUNE)
    if where.settled and where.casts:                                                          # row 4
        s = _first(s for s in due if s.skill.kind is SkillKind.KEEP_UP
                   and (s.skill.id not in rules.at_stop_only or (where.at_stop and s.skill.id in where.stop.place)))
        if s is not None:
            return Action(ActionKind.CAST, s, why="place" if s.skill.id in rules.at_stop_only else "keep_up")
    if where.settled and where.attacks_left > 0:                                               # row 5
        ready = [s for s in due if s.skill.kind is SkillKind.ATTACK]
        s = _first(s for s in ready if s.skill.role is not Role.FILLER) or _first(ready)
        if s is not None:
            return Action(ActionKind.CAST, s, why="attack" if where.at_stop else "move_attack")
    if where.at_stop and where.loot:                                                           # row 6
        return Action(ActionKind.LOOT)
    return None                                                                                # row 7: the walker moves
```

(Imports left out: `Mode` from `status`, `RuneStep` from `src.rune_solver.policy`, `SkillKind`/`Role` from `src.classes.kit`, `unsure` from `safety`.)

- A FILLER is taken only when no other attack is ready. A kit without a ready attack gives `None`; the engine never waits at a stop for a cooldown.
- `mp is None` (class without MP, or unreadable) never drinks and never holds.
- After a leg that did not reach its stop: `attacks_left=0`, `loot=False`, `stop=replace(stop, place=())`, because she is not at the place.
- After a solve (walk to stop 1 and the wait): `attacks_left=0`, `loot=False`, `rune=FARM`, `stop=plan.stops[0]`.

### 2.4 `CooldownBook`

```python
"""src/farm/cooldowns.py: when each skill may be pressed again. route-run only."""
NEEDS_MARGIN_S = 1.0                     # a needed summon must last this long still: the longest reaction draw


class CooldownBook:
    def __init__(self, kit: "ActiveKit", model: "TimingModel") -> None:
        self._kit, self._model = kit, model
        self._ready_ns: dict[str, int] = {}      # id -> not before; no entry = never cast = ready
        self._active_ns: dict[str, int] = {}     # id -> its effect lasts until

    def due(self, now_ns: int) -> tuple["ActiveSkill", ...]:
        found = [s for s in self._kit.skills
                 if now_ns >= self._ready_ns.get(s.skill.id, now_ns)
                 and all(self.active(n, now_ns + round(NEEDS_MARGIN_S * 1e9)) for n in s.skill.needs)]
        return tuple(sorted(found, key=lambda s: -s.cooldown_s))

    def active(self, skill_id: str, at_ns: int) -> bool:
        return at_ns < self._active_ns.get(skill_id, 0)

    def cast(self, skill: "ActiveSkill", done_ns: int) -> None:
        lasts_s = skill.duration_s or 0.0
        wait_s = skill.cooldown_s if skill.skill.kind is SkillKind.ATTACK else max(skill.cooldown_s, lasts_s)
        late_ms = self._model.reaction() if wait_s > 0 else 0.0          # 110 to 1000 ms, mean 230; never early
        self._ready_ns[skill.skill.id] = done_ns + round(wait_s * 1e9 + late_ms * 1e6)
        if lasts_s:
            self._active_ns[skill.skill.id] = done_ns + round(lasts_s * 1e9)
```

- The rule for "due again" and "active" is B3's accepted change 2. `NEEDS_MARGIN_S` keeps an Order from going out in the last second of its summon and wasting its own cooldown.
- The random delay is `TimingModel.reaction()` of a second `TimingModel(p.rng)` that belongs to the engine; the `InputLayer`'s model is not touched. A skill without any wait (the filler) gets none; its reaction is in the send.
- A failed send does not call `cast`, so the skill stays due.
- P1 trusts the timer; `HudState.summons` is logged only when B1 fills it (P2 adds "gauge says gone → `ready` at the cooldown's end").

### 2.5 `Pace`

```python
"""src/farm/pace.py: extra attacks at the richest stop when a lap is shorter than one refill of the map."""
WAVE_S = 7.56                            # one refill (community figure, R1b §1b)


class Pace:
    def __init__(self, first_attack_s: float) -> None:
        self._attack_s = first_attack_s          # running mean of what one attack takes, from its stimulus to the end of its lock
        self._start_ns: int | None = None        # start of this lap's first leg; None = this lap is not counted
        self._extra_s = 0.0                      # time this lap has spent in extra attacks
        self._base_s: float | None = None        # length of the last counted lap without its extra attacks

    def lap_starts(self, start_ns: int) -> None:
        """At the first record of leg 0 of each lap from 1 on, with its start_ns: that also ends the lap before."""
        if self._start_ns is not None:
            self._base_s = (start_ns - self._start_ns) / 1e9 - self._extra_s
        self._start_ns, self._extra_s = start_ns, 0.0

    def spoil(self) -> None:
        """A rune visit, a hold or a lap cut short: this lap says nothing about the pace; the last counted one stays."""
        self._start_ns = None

    def attack_took(self, seconds: float, extra: bool) -> None:
        self._attack_s += (seconds - self._attack_s) / 8
        if extra:
            self._extra_s += seconds

    def extra(self) -> int:
        """How many attacks to add at the richest stop now. 0 before the first counted lap."""
        if self._base_s is None or self._base_s >= WAVE_S:
            return 0
        return int((WAVE_S - self._base_s) / self._attack_s)
```

- The lap is measured from start to start, so the casts at every stop are in it. The extra attacks are taken out again; otherwise a lap with extras is longer than a wave, the next gets none, and the bot swings between the two.
- Richest stop = most `spawn_points` among the stops with `attacks` above 0, the first in map order on a tie; none = no extras.
- `first_attack_s` = 0.23 (mean reaction) + 0.12 (hold) + 0.02 (link) + `lock_ms` of the FILLER.
- Run, 30 simulated minutes, 3 stops with 1 attack, 0.7 s a leg: base laps of 5.9 s become 7.1 to 7.2 s with one extra each and no swing (one of the eight laps printed took 8.4 s). Laps of 11 s get none. An extra that would pass 7.56 s is left out (rounded down).

### 2.6 `FarmEngine`

**State** (route-run only): `mode`, `opened`, `facing` (LEFT, RIGHT, or `None` = unknown, as at the start), `target: StopPlan | None` (stop 1 during the way after a solve), `move_key`, `attacked`, `attack_draw`, `restart`, `fails`, `slots_done`, `rune_no`, `visit_end_ns`, `_runes_written`, the counters of the parts above.

**First action.** `opened` starts False (True when measuring). `between_legs` sets it once a move of `ev.record.moves` with `input == "ok"` went the way it was sent, by at least `PROOF_PX` = 3 px [first value; a read jitters by 1]: LEFT/RIGHT on x, UP and DOWN on y, `drop` = down. Start = `MoveEntry.pos`, end = `settled`.
Until then only row 1 acts: no potion, no cast, no rune visit, so a wrong window can get movement keys only. If she already stands at stop 1, lap 0 has no move and the casts begin one leg later.

**`between_moves(ev)`** takes one action:
1. A new `(lap, leg, moves_sent)` → store it, `attacked=False`, draw `attack_draw = rng.random() < stop.move_attack` once. The draw is kept for the triple: a fresh draw at each call would raise the chance, because the hook is called again after every `ACTED` and `HELD`. If `moves_sent` grew by one, `facing` = the direction of the move seen in the call before, when that was LEFT or RIGHT. If `moves_sent` grew by more than one (a rope move went out without a call of this hook), and after every `_visit`, `facing = None` (unknown): the next attack holds an arrow.
2. `stop = target or plan.stop_for(lap, leg)`; `attacks_left = 1` if `attack_draw and not attacked and target is None and mode is FARM`, else 0.
3. `_look`. The run is ending → `HELD`. No action → `NOTHING`, or `HELD` when step 8 of §2.2 waited, so that the walker reads the position again. `HOLD` → `_hold`, then a potion if the picture that ended it asks for one, `HELD`; a cast waits for the walker's new read. Otherwise do it and answer `ACTED`, also when the send failed (she plans again; `fails` ends a series), with one exception: `LINK_LOST` or `NOT_CONNECTED` → `NOTHING`, so the walker's own send ends the leg as `LINK_DOWN` (exit 1, the path that exists).

**`between_legs(ev)`**:
1. Clear `move_key` (a retried leg has the same numbers). `restart=False`. `opened`, `facing` (last LEFT/RIGHT move of the record that is later than the last arrow the engine held), `slots_done += 1` when `REACHED`, `Pace.lap_starts` at the first record of leg 0 of a lap from 1 on (not again when that leg is tried again).
2. `attacks_left = stop.attacks + pace.extra()` (extra at the richest stop only), 0 after `TIMED_OUT`. `loot` = the profile says `"key"` and the stop was reached.
3. Rune step, asked at every look of the turn (a rune that comes up during the attacks is visited at once, on a fresh view): `view = rune.view()`; a new `view.rune` sets `slots_done = 0` and the visit counters to "none"; `policy.decide(view, FarmFacts(now, slots_done // n, exp.farmed_s, exp.came))`. `slots_done // n` counts a whole round of stops, so a visit in the middle of a lap is followed by a whole lap of farming.
4. Loop: `_look` → act → again, until `None`. Rows 4 to 6 add their time to the stop's sum: from the later of the leg's end and the end of the action before (`_free_ns`) to the end of the lock; at `STOP_MAX_S` = 10 s `casts=False`, `attacks_left=0`, `loot=False`, and the turn after that ends the loop unless rows 1 to 3 apply. With 1.3 s per attack that is at most 7 attacks.
5. `RUNE` → `_visit`, return. `END_RUNE` → `safety.report(RUNE_UNSOLVED, text)` with the sentence of §2.7, return.

**Sending one action**
- Check `stop` right before the send. `stimulus_ns` (None when `use_stimulus` is False): a potion the `t_ns` of the picture that first asked for it in this look (she reacts to the picture; §2.2 step 8); the first action of a call `ev.read_ns` or `ev.record.end_ns`; a later cast `free_ns`, the end of the lock before it. So no key goes out before the lock has ended, and every pause is a logged human reaction. It costs 0.23 s per attack; P4 may shorten it.
- `cast(key, hold_with=…)`: skill arrow `up`/`down` → that key. `side` → the stop's `face`, else `facing`, else RIGHT. `none` → an arrow to turn, when `facing` differs or is `None`: at a stop `face` with the first attack (nothing when the stop has no `face`); before a move the planned move's LEFT/RIGHT, because the monsters she walks into lie there. If the first attack at a stop needs `up`/`down` and she must turn, `tap(face)` is a step of its own (about 0.12 s, 1 to 2 px). Then comes a new look, and the attack goes out on it with its own reaction.
  Every schedule ends with all keys up, so Down is never held when a jump key follows.
- Success: `done = report.done_ns`; `book.cast`; record; `fails = 0`; a LEFT or RIGHT that was held or tapped is the new `facing`; then wait until `done + lock_ms` in slices of `SLICE_S` = 0.05 s of `clock.sleep`, looking at `stop` each time. The lock is waited out inside the hook too, because a move key during the lock is lost. Potion and loot keys have no lock.
- Failure: record with `error`; `fails += 1`. `ABORTED` with `stop` set: leave. At `fails == 3` → `link_failed("the board refused three key presses in a row (<error>)")` and leave. A skill stays due.

**`_hold(reason)`** (row 1). Loop: `hud.wait_newer(last_ns, SLICE_S)`, so that the stop flag is seen within one slice; then `stop`, `safety.check()`, `unsure(latest, now)`; ends when `unsure` gives `None`. When `wait_newer` came back at once without a state (watch stopped), sleep one slice, so the loop never spins. `WatchRules` ends the run after 10 s; if it has not after `HOLD_BACKSTOP_S` = 12 s, the engine reports `HUD_UNREADABLE` itself, because the walker leaves held time out of its limits completely. The sentence of that report (the `text` of `safety.report`; the app shows it, B7 §2.7) is `Helix waited 12 s and could not go on, because <reason>.`, with the reason of the last look (what `unsure` gives at that moment), one of B6a §2.4, and `HOLD_BACKSTOP_S` printed with `:g`. `HoldRecord.reason` stays the one the hold began with. A hold spoils the lap for `Pace`.
`t0 = clock.now_ns()` at its first line. When it ends, for whatever reason (`unsure` gives `None`, the stop flag, the backstop), `HoldRecord(t0, lap, leg, pos, reason, end_ns=clock.now_ns())` with the reason it began with. One record per hold, none while it lasts. After the backstop the report goes first, then the record, so no file write delays the end.

**`_visit(ev)`**. (1) Every due skill with `before_rune`, by `order`, also when the stop's `STOP_MAX_S` is used up, each after a `_look` that found neither row 1 nor row 2. Then a HUD line with level and EXP points (`_exp_line`). (2) `mode=RUNE`, `exp` paused, `pace.spoil()`, `result = rune.visit(ev, policy.limit())`, `mode=FARM`. (3) `RuneVisitRecord` with `rounds=result.attempts`, `tries=result.tries` (P5); its `first_seen_ns` is that of the view that `decide` saw, which is never `None` on `GO` (an `assert` says so to the type checker). `slots_done=0`, `exp.visit_ended()`, `facing=None`. Then a second HUD line with level and EXP points, from a picture taken after the visit's end: `measure/compare.py` leaves a visit out without the two lines.
(4) `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP`, `STOPPED`, from the visit or from the way to stop 1 → `_over` is set: the engine sends nothing more, even if the stop flag is not set, and `between_moves` answers `HELD`. `SOLVED` and `after_rune_wait_s > 0` → `target = stops[0]`, `walk_to_stop(ev, target.pos)` (its walker calls `between_moves`, which then does rows 1, 2, 4); `None` → loop of `_look` and slices until `after_rune_wait_s` are over, a cast that has begun is finished, then `restart=True`; any other value → no wait. At last `target=None`.

**`next_rotation`** gives `RESTART` once when `restart` is set, clears it and calls `pace.spoil()`; else `GO_ON`.

**`idle(before_interact)` / `before_key()`**: loop of `_look` with `mode=RUNE` semantics (rows 1 and 2 only) until neither applies; `before_key` returns `not stop.is_set()`.
With `before_interact` and an HP key, while HP is below `hp_before_rune` and a drink is only waiting for its second, `idle` waits in slices and looks again, for at most 5 drinks per call; then it returns and the try goes on. Without this it would end after one potion, because `choose` gives `None` between two drinks: at 55 % and 10 % a potion she would press the interact key at 65 %, not 80 %. Five drinks take at most 5 × 2.35 = 11.8 s, inside the visit's 120 s. Three drinks without a rise end the run as everywhere (§2.7).

### 2.7 Drinks and EXP

`DrinkWatch` (one for HP, one for MP), `DRINK_EVERY_S` = 1.0, `RISE` = 0.02, `EFFECT_S` = 0.5 [first values, M9]:
- `ready(now, state)` = the last drink ended at least 1 s ago **and** `state.t_ns` is at least `EFFECT_S` after its end. So neither a picture from before a drink (up to 2 s old during a burst) nor one from 0.1 s after it, which still shows the old HP, causes a second one.
- `see(value, t_ns)`: a value at least `RISE` above the one before the drink, in a picture taken after the drink's end → counter 0. `drank(before, done_ns)` → counter + 1.
- When row 2 applies and the counter is 3: no fourth drink, but `safety.report(SUPPLIES, "HP did not rise after 3 potions: none left, the wrong key, or the monsters hit harder than a potion heals")`. For MP: `"MP did not rise after 3 potions: none left, the wrong key, or the attacks use more than a potion gives"`.

`ExpClock.tick(now, state, farming)`: farming time = time between two ticks that both had `farming` True: `opened`, not `measuring`, an ATTACK in the kit, not in a visit, a hold or the way after a solve.
- Gain: `exp_gain(last readable, new)`. When that is `None` and both fractions are known: a higher one, or one lower by 0.2 (level-up), counts as "came", without points. The fraction is the printed percentage (B1a 2.4), which does not jitter, so its last digit counts. Unreadable = no gain.
- `quiet_s` = farming time since the last gain. At 120 s `NO_EXP`. While a rune is present and older than `rune_end_min`, `quiet_s` stays 0, so she has the whole 120 s again when that rune goes. `farmed_s` and `came` since the last visit go into `FarmFacts`. `gained` / hours since the first farm action = `exp_per_hour`, `None` in the first 60 s.
- Until the first tick with `farming` True, `quiet_s` counts all the time since the first decision point, holds too, so a run in which no move is ever proved ends after 120 s as well. That first tick sets it to 0: from then on only farming time counts, and she has the whole 120 s for her first EXP. `farmed_s` and `exp_per_hour` begin at that tick. `NO_EXP` is off when `measuring` is True and when the kit has no ATTACK (§4.6): a plan ends by itself or by the time limit.

**The sentences of two of these ends** (the `text` of `safety.report`; the app shows it, B7 §2.7):
- `NO_EXP`: `Helix saw no EXP come in for 120 s.` It is true also when no move was ever proved, so that farming never began.
- `RUNE_UNSOLVED`: `The rune on the map was not solved within 20 minutes, after 4 tries.` The 20 is `policy.rune_end_min`, printed with `:g`; the 4 is `view.tries` of the view that `decide` saw; with one try it reads `1 try`.

### 2.8 Longest delays (computed; the parts come from `timing.py`, `params.py`, `link.py`)

Parts: reaction 0.11 to 1.0 s, mean 0.23, counted from the read. Hold 0.06 to 0.25, chord with its offset and lag up to 0.41. Settle 0.15 to 2.0. Command to key 0.1 (the p99 bar of the input spec). A picture is up to 0.25 s old (`SCREEN_PERIOD_S` plus reading [M4]). A walk's drawn time is its planned time with SD √((0.04·T)² + 65²) ms.

**From "HP low" (she is hit right after a decision) to the potion's key-up.** Hard limit = every part at its maximum at once, plus 1.35 s for the potion's own reaction, hold and command.

| What is running | Usual | Hard limit |
|---|---|---|
| side, up or down teleport; drop | 0.9 s | 1.0 + 0.41 + 0.1 + 2.0 + 1.35 = 4.9 s |
| walk of Kanna (nodes under 17 px are walked to; 18 px = 1.44 s) | 1.5 s | 1.0 + 1.7 + 0.1 + 2.0 + 1.35 = 6.2 s |
| walk of a class without a side move (`max_walk_ms` 4000) | 4 s | 1.0 + 4.5 + 0.1 + 2.0 + 1.35 = 9.0 s |
| rope: two teleports and one jump off, no hook between them | 3 s | 3 × (0.1 + 3.5) + 1.35 = 12.2 s |
| attack or cast, lock 0.9 s (default until M6) | 1.3 s | 1.0 + 0.41 + 0.1 + 0.9 + 1.35 = 3.8 s |
| another potion or the loot key | 0.6 s | 1.0 (once per second) + 1.35 = 2.4 s |
| rune: end of `idle(True)` to the step away | 8.5 s | about 14 s = guard 1.0 + reaction 0.4 + panel wait 2.0 + 10.5, when the panel could not be read (B5a §2.5; §3.2 of the design) |
| after a rune visit: the wait for a picture with level and EXP points (at most 1 s); each picture without them is also looked at for rows 1 and 2 | 0.1 s | 2 pictures (0.5 s) + 1.35 |
| after a failed position read | poll 0.05 s each | 10 s, then the run ends (H152) |
| hold (row 1) | until readable + 0.4 s | 10 s, then the run ends |

The wait for a newer picture (§2.2 step 8) adds nothing to these limits, because the potion's reaction runs meanwhile and the next picture comes at most 0.25 s later. Only when that newer picture is the first to show the low HP (until then a cast was due) does the reaction begin there, up to 0.25 s later. Run, 2000 potions each, pictures every 0.2 s: from the first low picture to the key down 0.23 s on average, 0.31 s at p95; after a hold the same, counted from the picture that ended it. If M4 sets the period to 0.5 s, the wait is up to 0.55 s and is then the longer part.

In a rare rune try HP is not looked at for up to about 19 s: such a wait after arrows that were sent, then the step and the look (B5a, B5b §2.4). The 80 % HP before the interact key carries both; the largest fall measured on the first map is 5 % in 14 s (DES-B2R, answer 5). Judging a try and stepping away costs 1.7 s after a failed try, 3.1 s once after a solved one (B5a, S4).

§3.2 gives these limits (P7); the usual upper end for Kanna is about 3 s. The 50 % threshold carries the difference. Nothing shortens a move for a potion: that would need a second sender (option D, rejected).

**From "stop" (F12 or any cause) to the last key up.** `stop_now` releases at once and then every 50 ms until `run` returns.

| What is running | Last key up | New key down after the stop |
|---|---|---|
| a schedule (move, cast, potion) | one command: 0.1 s; 0.8 s when the write itself hangs (`WRITE_TIMEOUT_S` + `DONE_MARGIN_S`) | none |
| the reaction wait inside `InputLayer` | today: up to 1.0 s later one key goes down and is cut within 0.05 + 0.1 s | **with P1: none**, except when the stop falls in the instant between the check and the send; then cut by the next release, within 0.05 + 0.1 s |
| lock, settle, hold, wait after a solve | no key is down | none; the engine sees the flag within 0.05 s, the settle within 0.15 s |
| between the engine's check of `stop` and its send | as the reaction wait | with P1: none, except when the stop falls in the instant between the check and the send; then cut by the next release, within 0.05 + 0.1 s |

### 2.9 Missing, old or failed inputs, and every end

| Input | What the engine does |
|---|---|
| no `HudState`, older than 2 s, HP / death / title unknown, game covered, unknown window of 0.4 s | row 1: sends nothing, holds; the monitor ends the run |
| state up to 2 s old, but from at least 0.5 s after the last drink | used for the counters and the hold; a key waits for a picture newer than the question (§2.2 step 8) |
| `mp` `None` | no MP potion; without MP the attacks stop working and `NO_EXP` ends the run |
| `exp`, `exp_points`, `level` `None` | no gain counted; three facts follow: `NO_EXP` after 120 s (not in a measurement), `came=False`, `exp_per_hour` `None` |
| `lock_ms` not measured | `ActiveSkill.lock_ms` holds the 900 ms default; one line per skill at the start: "lock time of <name> not measured, using 900 ms" |
| level on the screen below the profile's | one line at the first state that shows a level (B3's change 3). A level above it: one line, the kit stays |
| `rune.view()` with `rune=None`, or the empty view of a rune watch that stopped working (B5b 2.8) | row 3 off; farming goes on |
| a farm-file `place` id that is not in the active kit | ignored: `choose` only looks at skills that are due. `validate_farm` has already refused ids the class does not have, and `farm_notes` has logged the ones left out |
| an active skill with `lives="placed"` in no stop's `place` | never cast. `farm_notes` (B8 §2.2) logs it; the engine writes no second line |
| a `KEEP_UP` with neither cooldown nor duration, or `needs` an id that is not in the kit | the first: `make` fails (it would be due for ever). The second: never due, one line |
| `FarmLog.write` fails | one line per run, the run goes on |
| an exception in the engine | leaves `RouteWalker.run` through its `finally`: keys released, exit of a crash |

Ends the engine causes: `NO_EXP` 25, `RUNE_UNSOLVED` 26, `SUPPLIES` 27, `HUD_UNREADABLE` 28 (backstop only), `link_failed` 1. After each it returns at once and sends nothing more.

### 2.10 Records and status

- **`src/farm/records.py`, the whole file.** Ten record types: the six of §4.11 and four accepted later. Each is a frozen dataclass without a base class and begins with the four common fields; in the file, one field per line.
  ```python
  # src/farm/records.py: the lines of farm.jsonl (§4.11). Imports nothing of ours.
  from collections.abc import Mapping
  from dataclasses import dataclass
  from typing import Literal

  # Every class below is @dataclass(frozen=True) and begins with these four fields, written out in each:
  #     t_ns: int; lap: int; leg: int; pos: tuple[int, int] | None
  class CastRecord:      skill: str; key: str; why: Literal["attack", "move_attack", "keep_up", "place"]; done_ns: int | None; error: str | None   # done_ns None when the send failed
  class DrinkRecord:     what: Literal["hp", "mp"]; before: float; done_ns: int | None; error: str | None
  class RuneVisitRecord: rune: int; first_seen_ns: int; end_ns: int; rounds: int; tries: int; outcome: str   # t_ns = the visit's start; outcome = AttemptOutcome.value
  class HudRecord:       hp: float | None; mp: float | None; exp: float | None; level: int | None; exp_points: int | None   # t_ns = the state's; when it is written: §2.2 step 4
  class SafetyRecord:    cause: str; detail: str; first: bool     # written by B6a's SafetyMonitor alone: lap = leg = -1, pos = None
  class MeasureRecord:   measurement: str; step: int; action: str; done_ns: int | None; error: str | None; data: Mapping[str, float | str]   # one per key or wait of a plan (B9); lap = leg = 0
  class RuneSeenRecord:  rune: int; first_seen_ns: int            # once per rune number, when the engine first sees it in the view; t_ns = that look
  class HoldRecord:      reason: str; end_ns: int                 # row 1 held; t_ns = its start, written when it ends; reason = the text of unsure() that started it
  class ReleaseRecord:   source: str; trigger_ns: int; done_ns: int; after_ms: float   # B6b, change 10. t_ns = done_ns, lap = leg = -1, pos = None; once per run, by B2b's FarmExtras, never by the engine
  class RuneWatchRecord: reason: str                              # B2b, S13: the rune watch stopped working or never started, and from t_ns on nobody looks for runes. t_ns = when FarmExtras noticed, lap = leg = -1, pos = None; at most once per run, by FarmExtras alone
  FarmRecord = (CastRecord | DrinkRecord | RuneVisitRecord | HudRecord | SafetyRecord | MeasureRecord
                | RuneSeenRecord | HoldRecord | ReleaseRecord | RuneWatchRecord)
  ```
  Clock of the stamps of `RuneSeenRecord` and `HoldRecord`: `EngineParts.clock.now_ns()`, as in every other record; `first_seen_ns` is `RuneView.first_seen_ns` unchanged, so it equals the one in `RuneVisitRecord`.
- `lap`, `leg`: those of `ev`; in `idle` those of the visit's `ev`; in `before_key` 0, 0. `pos`: `ev.pos` between moves; at a stop the last `settled` of the record, else its `dst`; `None` in `idle` and `before_key`. `CastRecord.key = key_name(key)`, without the arrow. `t_ns` of a `CastRecord` and a `DrinkRecord` = the moment the engine decided, the `now` of its `_look`, before the reaction wait. The loot key writes no record (§4.11 has none for it).
- `FarmStatus` counts casts (all rows 4 and 5), drinks, solved runes. Without a rune object `rune = RuneView(None, False, None, 0, 0, None, None)`.

### 2.11 Another class: the Hero of §4.12 (jumps in the air; numbers invented there)

Data only: kit rows `burning_soul_blade` (KEEP_UP, SETUP, order 10, 120 s, `arrow="down"`), `rising_rage` (ATTACK, AREA, order 30, 10 s), `raging_blow` (ATTACK, FILLER, order 100); profile keys; farm file `maps/<stem>.hero.farm.json`. Run through `choose`, `CooldownBook` and `Pace` for 10 simulated minutes without a change: 5 blades (shortest gap 120.9 s), 54 Rising Rage (10.57 s), 303 Raging Blow.
In the hook his air jump is `ev.next_move` with a kind the engine never looks at: it reads only `direction`. His proof of the first move works by direction as well. A class that only walks has the longer potion delay of §2.8 and nothing else. `src/farm/` names no class, skill or kind of move; a test greps for it (E4).
Kanna at 53, same run, 30 minutes: Oni 30 casts, out 91.7 % of the time (55 of 60 s is the ceiling); Spinning Strike at least 12.77 s apart and only with Oni out.

## 3. Traps in the code

| Where | Trap |
|---|---|
| `tests/route/test_walker_trace.py`, `_plain` | writes `repr` of `LapRecord`, `LegRecord` and `WalkerConfig` into the pinned digests: every new field there needs `repr=False` (proved, §2.1) |
| `tests/rune_solver/test_between_legs.py`, `test_1_…` | pins the field list of `WalkerConfig`: append the two names. This is a list, not a digest, so it may be edited |
| `RouteWalker._send` | appends a `MoveEntry` also for a refused send |
| `RouteWalker._settle` | returns `(last, False)` for "still moving at 2.0 s" as well as for "standing" |
| `RouteWalker._pass` | the time test uses `_Leg.start_ns`; the record uses the local `start_ns` of `walk_leg`. Move only the first |
| `RouteWalker._rope_rule` | raises `rope_tries` before the send: the hook must not run for such a move |
| `BadStretch.bad` | adds all time since the last read: call `restart` after every `ACTED` and `HELD` |
| `RouteWalker._walk_slot` | calls the hook from three places; the retry path goes on with `continue` and must return on `RESTART` |
| `RouteWalker._run_laps` | leg i leads to stop i + 1; lap 0 has one leg. Use `FarmPlan.stop_for` |
| `TripWalker` | a new walker per trip: `settled` is False for its first pass, so a keep-up waits one move after a solve |
| `InputLayer._act` | waits the reaction with the real clock (`_sleep`, `_clock`), also in the simulator: pass `None` there |
| `RunParts.rng` | one draw from it by the engine changes every pinned walk |
| `src/route/walker.py` docstring | says "walker runs once" and lists every rule; the two hooks need their paragraphs there and in `src/route/CLAUDE.md` |

## 4. Build plan

Order: `records.py` (ten frozen dataclasses, §2.10; imports nothing of ours) with an empty `src/farm/__init__.py` is the first commit of E1. Then E1 and B5b's V1 (`policy.py`, pure, buildable at any time: `RuneStep`, `RunePolicy`, `RuneView`, `VisitLimit`), then B2b's F1 (gives `StopReport`; its stubs need V1's types), B6a's units 1 to 3 (give `unsure`, `StopCause`, `SafetyMonitor`) and B8's U1 (`plan.py`: `StopPlan`), then E2, E3, E4. B3 before E2 (`SkillKind`, `Role`, `ActiveSkill`). B2b adds the import contracts (F2) right after E2; until then the units keep to the table of §2.5 by hand. **E4 comes before B2b's F3** (`FarmExtras` calls `engine.between_legs` and `engine.next_rotation`, which E4 builds; a method that does not exist is an error in basedpyright), and **B8's U2 before B6b's unit 3 and before F3** (`validate_farm`, `farm_notes`). B2b part 4 has the rest of the order.
B8's U1 comes before E2, not only before E3: an import of a module that does not exist is an error in basedpyright even under `TYPE_CHECKING` (run: `reportMissingImports`), so `tools/check.py` would be red.

| # | Unit | ~tokens | Waits for |
|---|---|---|---|
| 1 | E1, first commit `records.py` | 75k | nothing |
| 2 | B5b V1 `policy.py`, `rune_book.py` | 45k | nothing |
| 3 | B2b F1 | 100k | E1 (the hooks' types), B4 U1 and U4, B10 c1, B5b V1 (the types of its stubs) (B2b §4) |
| 4 | B6a unit 1 `needs_look.py` | 80k | nothing |
| 5 | B6a unit 2 `SafetyMonitor` | 90k | E1's first commit, B6a unit 1, F1, B1a U1 |
| 6 | B6a unit 3 `WatchRules`, `unsure` | 75k | B6a unit 2 (same file), B1a U3 |
| 7 | B8 U1 `plan.py` | 60k | nothing |
| 8 | E2 | 70k | E1's first commit, B6a unit 3, B5b V1, B8 U1, B3 U1 and U2, B1a U2 (`exp_gain`) |
| 9 | B2b F2 (contracts and `ReleaseGuard`) | 50k | E2 |
| 10 | E3 | 105k | E1, E2, B4 U4 (`cast`, `stopped`), B1a U3 |
| 11 | E4 | 95k | E3, B5a U4a (`TripResult.tries`) |

Rows 1, 2, 4 and 7 can run side by side; row 9 beside row 10. `farm_log.py`, which E3 needs for the type `FarmLog`, is B9's L1; when L1 is not built yet, B6a's unit 2 has made the file with the lines of §4.11 (its rule in B6a §1.4).

**E1. The two hooks (~75k tokens). Subtle: timing, frozen file.** First commit: `src/farm/__init__.py`, `records.py`, `tests/farm/test_records.py` (`test_every_record_is_frozen_and_begins_with_the_common_fields`; `test_farm_record_names_all_ten`; `test_import_loads_nothing_of_ours`); `check.py` green, then the units that wait for it may start. Then the hooks. Files: `walker.py`, `leg_log.py`, `src/route/CLAUDE.md`, new `tests/route/test_walker_hooks.py`, the list in `test_between_legs.py`. Tests first (each fails today: no such field):
- `test_hook_none_changes_nothing`: digests untouched, both simulator commands print the same lines.
- `test_nothing_sends_the_same_moves`; `test_acted_replans_and_sends_no_move`; `test_called_with_lap_leg_and_successful_sends` (a refused send does not raise `moves_sent`).
- `test_settled_is_false_before_the_first_move_and_after_a_settle_that_timed_out`.
- `test_not_called_on_a_rope_move_and_rope_tries_unchanged`; `test_not_called_after_a_failed_read_or_at_the_stop`.
- `test_acted_time_is_left_out_up_to_10_s` (11 s of acting + 19 s of walking = still running; + 21 s = `TIMED_OUT`); `test_held_time_is_left_out_whole`; `test_record_start_is_not_moved`.
- `test_one_bad_read_after_a_10_s_hold_does_not_end_the_run`.
- `test_stop_during_the_hook_sends_nothing_more`; `test_exception_in_the_hook_releases_the_keys`.
- `test_restart_begins_lap_plus_one_with_leg_0`; `…_in_lap_0_is_go_on`; `test_restart_in_lap_0_resets_the_count` (lap 0 `TIMED_OUT` + `RESTART`, then failed legs only: `unreached` after three, not two); `…_after_a_failed_leg_resets_the_count`; `…_after_the_last_leg_is_a_whole_lap`; `test_cut_laps_do_not_count_for_max_laps`; `test_cut_is_written_only_when_true`.
Done: these pass, `check.py --full` passes with no pinned value edited, both simulator commands of the root `CLAUDE.md` unchanged.

**E2. The parts without a thread (~70k).** Files: `status.py`, `choose.py`, `cooldowns.py`, `pace.py`, `drinks.py`, `exp_clock.py`, `tests/farm/test_*.py`. Everything `choose.py` and `status.py` import exists by then (Order), so there are no stand-ins for types: `tests/farm/fakes.py` holds factories that fill the real `HudState`, `ActiveSkill`, `ActiveKit` and `StopPlan`, and `choose` is tested with the real `unsure`. `choose.py` names `StopPlan` and `ActiveSkill` only as types, under `TYPE_CHECKING`. Tests first:
- `choose`: one test per row and per pair of neighbouring rows (the higher one wins); not opened → only row 1; row 3 only at a stop; placed skill only at its stop; FILLER last; mode RUNE → rows 1, 2; `mp` None; 80 % before the interact key.
- `CooldownBook`: never due before `done + wait` over 1,000 draws; KEEP_UP uses the longer of both; `needs` ends 1 s early; nothing cast = all due.
- `Pace`: steady with extras (no swing), none before the first counted lap, a spoiled lap keeps the last value.
- `DrinkWatch`: old picture gives no second drink, nor does one from 0.1 s after the drink when the second is over (`EFFECT_S`); third drink without a rise, a rise resets. `ExpClock`: level-up, unreadable, bar only, paused time.
Done: all pass, `import src.farm.choose` works in a fresh process, no import outside the table of §2.5.

**E3. Engine between moves (~105k). Subtle: timing, stop.** `engine.py` with `make`, `_look` (all seven steps; the exception of `NO_EXP` for a present rune comes in E4), `between_moves`, sending, `_hold`, `idle`, `before_key`, `status`. Stand-ins: `FakeHud` (scripted states on a `SimClock`; `wait_newer` advances it), `FakeSafety`, `tests/input/input_fakes.py` `FakeLink`, `InputLayer.cast` from B4 (built before), `FakeRune` with a scripted `view`. Tests first:
- `test_potion_goes_out_at_the_next_call_when_hp_is_low`; `test_no_cast_before_a_proved_move`; `test_one_attack_per_planned_move_and_one_draw` (chance 0.5 over 2,000 moves with a hold before each = 50 ± 3 %).
- `test_lock_is_waited_before_acted_returns`; `test_stop_ends_every_wait_within_one_slice` (lock, hold, `before_key`); `test_no_send_after_stop`.
- `test_hold_answers_held_and_ends_with_the_first_good_state`; `test_hold_backstop_reports_after_12_s` (the text of §2.6, with the reason of the last look, also when the reason changed during the hold; the `HoldRecord` keeps the first one); `test_hold_does_not_spin_when_the_watch_is_stopped`.
- `test_hud_record_each_second_and_when_a_field_goes_or_comes_back` (a state that does not change for 10 s: one line a second, `t_ns` of the state; HP `None`, then readable: a line for each); `test_t_ns_of_a_cast_and_a_drink_is_the_decision` (reaction wait 0.3 s: `t_ns` is the `now` of the look, not the send).
- `test_measuring_never_ends_as_no_exp` (10 minutes of `before_key` without a gain; the same with `measuring=False` ends after 120 s, so the test can fail); `test_no_attack_in_the_kit_never_ends_as_no_exp` (the same with an ATTACK ends).
- `test_a_rune_is_written_once_when_first_seen` (seen over 50 looks, then a second number: two lines); `test_a_rune_seen_and_never_visited_leaves_a_line`; `test_idle_does_not_ask_for_the_rune`; `test_a_hold_leaves_one_line_with_its_length`; `test_a_hold_cut_by_the_stop_leaves_a_line`.
- `test_idle_before_interact_drinks_until_80_percent` (55 %, 10 % a potion: three drinks); `test_idle_before_interact_goes_on_after_5_drinks` (4 % a potion).
- `test_place_of_a_skill_that_is_switched_off_is_ignored` (`make` succeeds, nothing is cast for it).
- `test_three_refused_sends_call_link_failed_once`; `test_lost_link_answers_nothing`; `test_turns_toward_the_planned_move`; `test_facing_is_unknown_after_a_rope_move` (`moves_sent` + 2: the next attack holds an arrow); `test_nothing_call_is_cheap` (under 1 ms on average, no send).
Done: all pass, plus one run of `RouteWalker` with the engine over the route simulator for 5 laps with no timed-out leg.

**E4. Engine at the stops and runes (~95k). Subtle: order of the end.** `between_legs`, `_visit`, the way after a solve, `next_rotation`, lap count, the exception of `NO_EXP` for a present rune, status counts. Stand-in: `Visits`, with scripted `visit` and `walk_to_stop`. Tests (`tests/farm/test_engine.py`):
- `test_attacks_of_the_stop_a_leg_leads_to` (leg 0 → stop 2); `test_every_attack_waits_for_the_lock_before_it_and_a_reaction_to_its_end`; `test_extra_attacks_only_at_the_richest_stop_and_not_after_a_slow_lap`; `test_stop_max_s_ends_the_loop_but_not_a_potion`; `test_failed_leg_no_attack_no_loot_no_placed_skill`; `test_she_turns_to_the_face_of_the_stop_once`.
- `test_before_rune_skills_then_visit_then_loop_ends`; `test_exp_is_in_the_log_right_before_and_right_after_a_visit`; `test_a_whole_round_between_two_visits`; `test_no_key_after_a_visit_or_a_way_that_ends_the_run` (a row per `AttemptOutcome` that ends the run); `test_first_attack_after_a_visit_holds_an_arrow`; `test_a_stop_in_a_visit_leaves_no_key_and_no_restart`.
- `test_solved_walks_waits_restarts_once_with_keep_ups_and_no_attack`; `test_goes_on_at_once_without_a_restart` (stop 1 not reached; a wait of 0).
- `test_no_exp_after_120_s_of_farming_only`; `test_a_rune_past_its_time_that_goes_away_leaves_the_whole_120_s_again`; `test_rune_end_reports_rune_unsolved` (the texts of both ends are §2.7's; with one try it reads `1 try`).
- `test_another_class_farms_simulated_laps_and_starts_the_rotation_anew_after_a_solved_rune` (a made-up kit like §2.11's, the real walker over the route simulator); `test_no_class_or_skill_name_in_src_farm` (`tests/farm/test_no_class_names.py`).
Done: all pass; `check.py --full` passes.

**What the farm simulator (B2b) must prove with these units, because it stands for EXP without the game.** From `farm.jsonl` of 30 simulated minutes, after the check that she farmed at all (row 0 of the table in B2b §2.8; without it an engine that casts nothing passes a to d):
(a) *casts landed:* every cast's `done_ns` lies at or after the end of the lock before it, and at a stop its attack box (from the kit's `reach`; 100 px ahead when `None`) meets at least one spawn point in 90 % of the casts of rows 5 at stops; (b) *summons kept up:* the time each KEEP_UP is out is at least 95 % of `duration / max(cooldown, duration)`; Oni 55 / 60 gives at least 0.87; (c) *no wasted Order:* none without its summon out; (d) *waves:* with the map's spawn points each refill is met by at least one lap when the lap is under 7.56 s; (e) every end of §2.9 reached once by a script.

**Only the game can show:** the real locks (M6), that a hold of 60 to 250 ms casts, that the arrow turns her before the attack (M7 pictures), the potion's effect and repeat time (M9), whether 3 px prove a move, EXP per hour (M12). The simulated checks above come before each.

## 5. Open facts

| Fact | Safe value until then | Settled by |
|---|---|---|
| Lock per skill | 900 ms default: a cast may be late, never lost | M6 |
| Arrow turns her within the 8 to 100 ms before the attack key | if pictures show the attack going the old way: `tap(face)` first for every skill (one line in the engine) | M7 |
| Potion effect visible after 0.5 s, `RISE` 2 % | as in §2.7 | M9 |
| Oni leaves early (R2b §3) | the timer is trusted; an Order may strike nothing | M10, gauge in P2 |
| Is `NOTHING` cheap enough beside the walker's 0.05 s polls | under 1 ms by test | E3's test, then M4's run |
| `HOOK_LEG_CAP_S`, `STOP_MAX_S`, `STATUS_EVERY_S` | 10 s, 10 s, 0.5 s | M12 logs |
| Potion delay of a class that only walks (9 s limit) | 50 % threshold | when such a class is used: a smaller `max_walk_ms` from `params_for` |

## Proposed shared changes

| Id | For | Exact change |
|---|---|---|
| P1 | B4, §4.11 `InputLayer.__init__` | add the last argument `stopped: Callable[[], bool] \| None = None`. After the reaction wait, right before `link.play`, a True answer gives `Failure(ABORTED)` and sends nothing. `None` = as today. B2b passes the run's stop flag in farm runs. Without it a key can go down up to 1.0 s after a stop, for up to 0.15 s |
| P2 | §4.11 table | `Mode` and `FarmStatus` are defined in `src/farm/status.py`; `extras.py` and `session.py` re-export them. Otherwise `engine.py` and `extras.py` import each other |
| P3 | B2b, §4.10 | the engine ends a run after three refused schedules with `RunSession.stop(source="link_down")`; `stop_report("link_down")` then gives `StopReport(1, "link_down", text)`. The sentence "answers only when `trigger_source` is one of `StopCause`'s reasons" gets this one addition; `restart_rule` treats it as exit 1 |
| P4 | §2.2 | `LapRecord.cut: bool = field(default=False, repr=False)`; `BetweenMoves.moves_sent` = sends that succeeded |
| P5 | B5b, `TripResult` | new last field `tries: int = 0`, tries of this visit as C6 counts them; `attempts` stays the number of rounds. `RuneVisitRecord` needs both, and `RuneView` cannot give them when a newer rune appears |
| P6 | B8, `validate_farm` | a rotation with fewer than two stops is a `Problem`: she never moves, so no move proves that the keys reach the game and nothing is ever cast |
| P7 | §3.2 table | "at worst about 3 s" → "at the limit 4.9 s after a teleport, 6.2 s after a walk (Kanna), 9 s for a class that only walks; on a rope 12 s" |
| P8 | B9, `FarmLog.write` | returns within 5 ms and does no `fsync` per line, because it runs between two moves; `fsync` at `close` |
| P9 | §3.1, The run, 1 and 2 | potions and rune visits wait for the first proved move as well; the opening casts come at the first stop after it |
| P10 | §4.11, records | `RuneSeenRecord`, `HoldRecord` (B9, S8, S9), `ReleaseRecord` (B6b, change 10) and `RuneWatchRecord` (B2b, S13) stand in `records.py` and join `FarmRecord`; text in §2.10. All four are accepted |
