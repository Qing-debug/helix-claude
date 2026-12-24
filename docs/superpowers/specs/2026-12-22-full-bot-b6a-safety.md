# DES-B6a: what ends a farm run and what keeps the next one from starting

Status: design, 2026-12-22, with fix rounds 1 (DES-B6R, ADJ270) and 2 (DES-B6R2, DES-B2R). Reader: the agents that build it, and DES-B6b, which starts from part 1. Code facts are p2-bot at `060b01d` and `p1d-detect` at `b7e8750`, by symbol name. "Design" = `docs/superpowers/specs/2026-12-22-full-bot-system-design.md`. `[own]` marks a name that is not in the design's §4.11 and belongs to this unit; siblings may use it only as written in 1.3. [first value] = nobody has measured it.

## 1. Scope, inputs, gives and takes

### 1.1 Scope
In: `StopCause` with exit codes 20 to 29, `SafetyMonitor`, `WatchRules`, `unsure`, `may_press`, `restart_rule`, the needs-a-look file with `show` and `clear`, the stop file, `FinalLook` and how it is taken, the end sound, `Watcher`'s `beat`, the command for the false-alarm budget (M15) with the picture part of the covered-window test.
Out (B6b): `HumanInputWatch`, `idle_seconds`, `FocusKeeper`, `refuse_start`, `run_start_checks`, `close_run` (its steps are fixed in 1.3), the checklist, M1, M2. Out (B2a): when the engine reports `NO_EXP`, `RUNE_UNSOLVED`, `SUPPLIES`. Out (B2b): everything in `src/route/session.py` and `FarmExtras`.

### 1.2 Files
| File | Content | May import of ours |
|---|---|---|
| `src/farm/needs_look.py` | `STATE_DIR`, `NeedsLook`, `mark_running`, `read_needs_look`, both clear functions, `[own]` `complete_needs_look`, `remove_needs_look`, `stop_asked`, `remove_stop_file`, `main` | nothing. The app imports this module (contract p), so it stays light |
| `src/farm/run_end.py` | `FinalLook`, `HOLD_AFTER_S` (`judge_look` needs it, and `safety` already imports this file), `[own]` `judge_look`, `look_open`, `take_final_look`, `play_end_sound` | `src.screen` types only |
| `src/farm/safety.py` | `StopCause`, `SafetyMonitor`, `WatchRules`, `unsure`, `may_press`, `restart_rule`, `[own]` `blind`, `can_start`, the five constants (`HOLD_AFTER_S` re-exported from `run_end`, so the design's import path stays valid) | `needs_look`, `run_end`, `records`, `farm_log` (the type `FarmLog`), `src.route.session` (`StopReport`), `src.screen`, `src.watch` types |
| `src/farm/start.py` (B6b's file) | re-exports `FinalLook`: `from src.farm.run_end import FinalLook`. The design puts the class in `start.py`, but `safety.restart_rule` needs it and `start.py` needs `safety`: defined there it is an import circle. The import path of the design stays valid | |
| `src/watch/watcher.py` | parameter `beat` | nothing (leaf) |
| `src/farm/measure/false_alarms.py`, `covered_window.py` | the budget command; `[own]` `load_old(folder, minimap_box) -> Iterator[ScreenFrame]` in the first, also for B6b's `focus_check title` | `src.farm.safety`, `run_end`, `needs_look` (2.9, point 6), `src.screen` |

### 1.3 Gives (hand-over to B6b, B2a, B2b, B5, B7)
All names of §4.11's block "Safety, start and end" keep their signature. Additions and exact behaviour:

```python
# safety.py
WatchName = Literal["hud-watch", "watch", "human-input"]
class SafetyMonitor:                                    # every method: any thread, returns in under 1 ms (plus one log line), never raises
    def use_clock(self, now_ns: Callable[[], int]) -> None      # [own] FarmExtras.attach() passes RunParts.clock.now_ns; before any watch starts. Default time.perf_counter_ns
    def hold(self, cause: StopCause, detail: str) -> None       # [own] the cause is true NOW and stays true until clear(). Not armed: remembered, arm() returns it. Armed: the same as report()
    def clear(self, cause: StopCause) -> None                   # [own] the cause no longer holds. Takes back nothing that has already ended the run
    def disarm(self) -> None                                    # [own] the run is over: from here on everything is only logged, the monitor no longer looks at the stop file (close_run does, once), stop is never called. May be called twice
    def first_beat_ns(self, watch: WatchName) -> int | None     # [own] for "the player watch has looked for 2 s" (§3.1 c)
    def add_tick(self, tick: Callable[[int], None]) -> None     # [own] WatchRules registers its look at the clock; nobody else
def blind(state: HudState | None, now_ns: int, *, overlay_age_s: float = HOLD_AFTER_S) -> str | None     # [own] unsure() without its question about the title bar
def can_start(state: HudState | None, now_ns: int, needs_mp: bool) -> str | None      # [own] step b's question about one state (2.4); None = good
# run_end.py
FINAL_LOOK_S = 2.0; LOOK_MORE_S = 1.0
def take_final_look(hud: HudWatch, run_folder: Path, *, now_ns: Callable[[], int] = time.perf_counter_ns) -> FinalLook   # [own] route-run, blocks FINAL_LOOK_S, at most LOOK_MORE_S longer (2.7); saves <run_folder>/end.png; never raises
def play_end_sound() -> None                            # [own] at most 3 s; never raises
# needs_look.py
OTHER_RUN = "the note belongs to another run"
def complete_needs_look(run_folder: Path, code: int, reason: str | None, detail: str, look: str, picture: Path | None, state_dir: Path = STATE_DIR) -> Result[None, str]   # [own] state "ended"
def remove_needs_look(run_folder: Path, state_dir: Path = STATE_DIR) -> Result[None, str]     # [own] only after the answer "may_restart". Both change nothing and give Failure(OTHER_RUN) when the file names another run folder (2.5)
def stop_asked(state_dir: Path = STATE_DIR) -> bool; def remove_stop_file(state_dir: Path = STATE_DIR) -> Result[None, str]    # [own]
```

**`report` or `hold`.** `report` is for a thing that happened (a key press by a person, three drinks without a rise): before `arm()` it is one log line and forgotten, so the click on Start ends nothing. `hold` is for a state (a player is there, a window lies there, a watch is dead): what still holds when `arm()` is called keeps the run from starting.

**B6b's `HumanInputWatch`** calls `safety.beat("human-input")` at least once a second from its own thread; `safety.report(StopCause.HUMAN_INPUT, detail)` for every input that counts (the monitor thins the log, 2.2; no need to thin it); `safety.hold(StopCause.WATCH_DEAD, "...")` when its own thread fails after the start. It never calls `stop`.

**B6b's `run_start_checks`.** Step b asks `[own] can_start(state, now, needs_mp)` from `safety.py` (2.4) and nothing else, so the budget (2.9) judges a start by the same rule. It leaves out the title bar, which is inactive before the focus pass. Which cause a refusal of step b gets:
`dead is True` → `DIED`; an unknown overlay or not `anchor_ok` in the newest state → `UNKNOWN_WINDOW`; everything else, also no state at all → `HUD_UNREADABLE`. Step c: wait until `all_reported()` and `now - first_beat_ns("watch") >= 2 s`, at most 5 s [first value]; then `arm()`: a `StopReport` is the `Failure` of `ready()`. `arm()` also returns `WATCH_DEAD` when a watch never reported, so nothing starts without all three.
Steps d and e return their own `StopReport` made with `StopCause.HUMAN_INPUT.report(detail)` and `StopCause.NO_FOCUS.report(detail)`; they do not call `report()`, so there is no trigger. `FocusKeeper` calls `rules.focus_pass(True)` directly before the first Alt+Tab and `rules.focus_pass(False)` before the first tap of the proof; with no Alt+Tab, and with `focus = "manual"`, only `focus_pass(False)`. **Without that call `FOCUS_LOST` stays off for the whole run**, so `FocusKeeper` calls it on every path that reaches the proof, also `manual`; not after a failure, where the run is ending.
Step e gives `WATCH_DEAD` instead of `NO_FOCUS` when the focus pass finds that the watch for a person is deaf (B6b 2.4).
When `stopped()` is true a step returns any `Failure` at once; the session then uses the trigger, not that `Failure` (2.6, R6).

**B6b's `close_run`** is these steps in this order, all inside one `try` that catches `Exception`: (1) `look = take_final_look(...)` if `reached_ready` else `None`; (2) after the look `asked = stop_asked(state_dir)`; `answer = "needs_look" if asked else restart_rule(code, reason, trigger_source, look)`. The file is there only when an agent asked during this run (`mark_running` removed an older one), whatever ended the run first. With `asked` and no `detail`, the detail is `An agent asked for the stop.`; (3) `may_restart` → `remove_needs_look(run_folder, ...)`; else `complete_needs_look(run_folder, ...)` with `look.text` and `look.picture` (`""` and `None` without a look); a `Failure` of either is one log line; (4) `remove_stop_file`, except after `Failure(OTHER_RUN)`: then the stop file may be meant for that other run; (5) `play_end_sound()` when step 3 completed the note: it goes last, because it takes up to 3 s, in which a person could clear and another run start and be asked to stop; (6) return `look`. An exception leaves the file as it is, state "running", which blocks. Nothing in it removes the file on an error path.

**B2b's `FarmExtras`:** `prepare()` calls `mark_running(run_folder)` last; it also removes an old stop file, so nothing else has to. `attach()` calls `use_clock`. `before_countdown()` starts the three watches after `StopControl.start` (so it is today: `extras.before_countdown` runs after the control is stored). `after_walk()` calls `disarm()` first; `ended()` calls `disarm()` again (it does not pass `after_walk` when `ready()` failed), then `close_run`, then stops the watches: `HudWatch` must not be stopped by `on_stop()`, the final look needs it.
`stop_report(trigger_source)` = `first()` when `trigger_source == first().reason`, else `None`. The engine calls `check()` at every decision point and in every turn of a wait, also in `RuneHooks.idle` and `MeasureParts.before_key`. When an exception leaves the session, `ended()` gets code 7 and reason `None`, never a stale 0.

**B7:** `read_needs_look()` before Start, `clear_after_person_looked()` after the click; `detail` is a finished sentence, `look` is the second line, `picture` a path or `None`.

### 1.4 Takes
`HudState`, `HudWatch` (`wait_newer`, `picture`, `step`), `load_pictures` from B1; `SafetyRecord` (B2a, `records.py`), `StopReport` (B2b, `session.py`), `FarmLog.write` (B9), `Watcher`, `PresenceEvent` (`p1d-detect`). Code under `src/` cannot import the stand-ins of `tests/`, and basedpyright reports a module that does not exist, so a unit is built when the modules it imports exist (order in part 4). Where one is still missing, the unit makes that file with exactly the lines of §4.11 and says so; the file's owner fills it later.

## 2. Design

### 2.1 Causes
```python
class StopCause(Enum):                                  # value = (code, reason): the tuples differ, so FOCUS_LOST and NO_FOCUS do not become one member although both have 24
    DIED = (20, "died"); UNKNOWN_WINDOW = (21, "unknown_window"); OTHER_PLAYER = (15, "other_player"); HUMAN_INPUT = (23, "human_input")
    FOCUS_LOST = (24, "focus_lost"); NO_FOCUS = (24, "no_focus"); NO_EXP = (25, "no_exp"); RUNE_UNSOLVED = (26, "rune_unsolved")
    SUPPLIES = (27, "supplies"); HUD_UNREADABLE = (28, "hud_unreadable"); WATCH_DEAD = (29, "watch_dead")
    code / reason: properties · def report(self, detail: str) -> StopReport
```
22 is unused. No other module writes a number from 20 to 29 (test: scan `src/farm/`, `src/route/` for `return 2[0-9]` and `code = 2[0-9]`).

`detail` is the sentence for the user (H151). It names what happened and nothing else; what to do next is the app's text (B7).

| Cause | Sentence (values in <>) |
|---|---|
| `DIED` | `The character died.` |
| `UNKNOWN_WINDOW`, overlay | `Something Helix does not know lay over the game for <1.0> s, <w>x<h> pixels at (<x>, <y>). It may be the game's bot test.` |
| the same, one covered | `The minimap was covered or gone for <1.0> s.` / `The HP and MP bars were covered or gone for <1.0> s.` |
| the same, both gone | `The game's display is gone: a disconnect, a notice, the login screen or a window over everything.` |
| `OTHER_PLAYER` | `Another player is on the map.` |
| `HUMAN_INPUT`, `NO_FOCUS` | B6b words them |
| `FOCUS_LOST` | `The game is no longer the window that gets the keys.` |
| `NO_EXP`, `RUNE_UNSOLVED`, `SUPPLIES` | B2a words them |
| `HUD_UNREADABLE` | `Helix could not read <the HP bar, whether the character is alive, the title bar> for <10> s.` / `No new picture of the game came for <10> s.` (the engine's backstop words its own, B2a §2.6) |
| `WATCH_DEAD` | `The watch for <other players, windows and HP, a person at the PC> stopped working: <text>.` / `... has not answered for <3> s.` (B6b's watch for a person writes the first without `: <text>`: the error goes to its log) |

### 2.2 `SafetyMonitor`
State, all under one `threading.Lock` `_lock`: `_phase` (`"idle"` → `arm()` → `"armed"` → `disarm()` → `"over"`; `disarm()` also from idle; there is no way back, one monitor per run), `_first: StopReport | None`, `_holding: dict[StopCause, str]`, `_last_beat`, `_first_beat: dict[WatchName, int]`, `_last_logged: dict[str, int]`, `_agent_asked: bool`, `_stop_looked_ns`.

**Rule 1: `stop`, `FarmLog.write` and the ticks are never called while `_lock` is held.** `stop` takes `RunSession._stop_lock`, and `RunSession.run` holds that lock while a stop control may call back into the extras (`run()` triggers under it; the tests' stop control calls `on_stop` at once). With `_lock` held around `stop`, thread A (monitor lock, wants session lock) and route-run (session lock, asks `first()`) block each other for ever.
**Rule 2: stop first, log second.** The keys must not wait for a disk.
**Rule 3: exactly one caller stops.** Who sets `_first` under the lock calls `stop(cause.reason)` afterwards; everybody else only logs.

```
_event(cause, detail):                      # behind report() and a new hold()
    t_ns = now_ns()                         # first of all: before _lock and before _stop. log.write comes after the stop, and a stamp taken there would hide how long the stop took
    with _lock: mine = _phase == "armed" and _first is None;  if mine: _first = cause.report(detail)
                write = mine or this cause was not logged in the last 1.0 s [first value]       # a moving mouse gives about 1000 events a second
    if mine: _stop(cause.reason)
    if write: log.write(SafetyRecord(t_ns, lap=-1, leg=-1, pos=None, cause=reason, detail, first=mine))
hold(cause, detail):  with _lock: new = cause not in _holding; _holding[cause] = detail
                      if new: _event(cause, detail)
clear(cause):         with _lock: _holding.pop(cause, None)
arm():   run the ticks; with _lock:
             not bound → WATCH_DEAD "the safety monitor cannot stop the run" (a programming error; it must not start)
             a watch that never beat, or is silent for WATCH_SILENT_S → WATCH_DEAD with the text of _holding[WATCH_DEAD] when it is there (a watch whose start failed is silent too, and its text says what to do), else the sentence that names the watch
             _holding not empty → the first of DIED, UNKNOWN_WINDOW, OTHER_PLAYER, HUD_UNREADABLE, WATCH_DEAD, then the rest in enum order
             else _phase = "armed", return None
         a returned report is logged with first=True; _first stays None, because no trigger was given
         second call when armed: returns first()
beat(watch): with _lock: _last_beat[watch] = now, _first_beat.setdefault;  then _look(now)
check():     _look(now)
_look(now):  phase over → return.  ticks(now).  armed: each watch with now - _last_beat > WATCH_SILENT_S → hold(WATCH_DEAD, ...)
             stop file: at most every STOP_LOOK_S: stop_asked(state_dir) → once: _agent_asked = True, _stop("agent"), one record with cause "agent_stop", t_ns = now (stamped before the stop, as in _event), first = (_first is None)
```
- The stop file is looked at in the phases idle and armed. `RunSession.stop` works before and after `StopControl.start`, so there is no gap. An agent's stop is no `StopCause`, `_first` stays `None`, and the exit is 0 `stopped`/`cancelled` with the source `agent`. After `disarm()` nothing is left to stop, but the file still counts: `close_run` asks for it after the final look (1.3, 2.6).
- A stop file written between `mark_running` and the first beat (models load, board connects: several seconds) waits and is obeyed at the first beat of step 9.
- One look costs one `os.path.exists`, 12 µs measured here.
- `log.write` returning `Failure` is ignored: `FarmLog` prints its one line. An exception in it or in a tick is caught in the monitor: a beat that raises would kill the watch that called it (§4.11: "an exception in one of them is a failure of the watch").

### 2.3 `WatchRules`
All times are picture stamps (`HudState.t_ns`), so the rules give the same answer on recorded pictures. Only the age of the newest picture uses the clock, through `tick(now)`. State under its own lock; results are handed to `hold`/`clear` after it is released. A state with `t_ns` not above the last one is ignored.

Phases: `before` (from the start) → `focus_pass(True)` → `passing` → `focus_pass(False)` → `on`; `before` → `on` directly when no Alt+Tab was needed. `focus_pass(False)` sets `_from_ns = now` and forgets every running time; `focus_pass(True)` clears the three resting causes.

| Rule | Runs in | Condition in one state | Holds when | A state that does not know |
|---|---|---|---|---|
| `DIED` | all | `dead is True` | the 2nd such state (0.2 to 0.4 s) | `None` neither counts nor resets; `False` resets |
| `UNKNOWN_WINDOW` a | before, on | an overlay with kind `unknown` | `t_ns - max(first_seen_ns, _from_ns) >= UNKNOWN_WINDOW_S` for one and the same overlay | |
| `UNKNOWN_WINDOW` b | before, on | `not anchor_ok` | since the first such state without a good one between, `>= UNKNOWN_WINDOW_S` | |
| `FOCUS_LOST` | on | `anchor_ok and title_active is False` | since the first such state, `>= FOCUS_LOST_S` | `title_active is None`: neither starts, fires nor resets. `not anchor_ok` resets (rule b runs then) |
| `HUD_UNREADABLE` | before, on | `hp`, `dead` or `title_active` is `None`, or no newer state | `now - max(last good state, _from_ns, first tick) >= UNREADABLE_S`; `now` = the state's `t_ns` in `on_state`, the clock in `tick` | |

- *Several at once in one state:* they are handed over in the order of the table. *No longer true:* `clear(cause)`; after the end that changes nothing.
- *Overlays:* one clock per overlay, never one for "some unknown overlay is there": during a fight every picture may list a different monster or skill effect for a picture or two (§4.1), and a common clock would add them up to 1.0 s.
- *No second look* (ruled, ADJ293; H245, H5, H172): an unknown window ends the run at its cause, and nothing takes the cause back. She has let go of the keys before that when the window was listed early enough (`HOLD_AFTER_S`), so one that is gone before 1.0 s costs a pause and not the run. An overlay that has left the list does not prove that the window has closed: the finder also drops one it can't follow for 3 pictures (B1b 2.5, point 5), and the Lie Detector's warning closes by itself just before its test opens. False windows are mended in the finder or learned as known (B1b 2.7), never by a longer wait here. Only Hong can change this.
- *A gap in the pictures* (rune burst up to 2 s, capture restart H156) starts and resets nothing. A window seen before and after the gap has been there all the time. An end needs at least two pictures, because an age above 0 does.
- *HUD_UNREADABLE is one clock from the last good state,* not one per field, and the 2 s of `STATE_MAX_AGE_S` are inside the 10 s: she sends nothing after 2 s and the run ends after 10 s without a good picture, as H152 counts for the minimap. MP is not looked at: it is `None` for a class without MP (H198) and only row 2 needs it.
- `on_presence`: "joined" → `hold(OTHER_PLAYER)`, "left" → `clear`. A player already there is a "joined" 2 s after the watch started (`Presence`), so `arm()` finds him.
- `on_watch_error(watch, text)` → `hold(WATCH_DEAD)`. Never cleared: a watch that has ended does not come back.

### 2.4 `unsure`, `blind`, `can_start`, `may_press`
Pure but for the wait. `unsure` checks in this order and returns the first reason: no state; `now_ns - t_ns > STATE_MAX_AGE_S`; not `anchor_ok`; `title_active is not True`; `hp is None`; `dead is not False`; an overlay with kind `unknown` and `t_ns - first_seen_ns >= overlay_age_s`. `blind` leaves out the title bar. **The strings returned** are these, in the order of the checks, without a capital and without a full stop, because B6b puts one into a sentence for Hong (`..., because <why>.`): `there is no picture of the game` · `the last picture of the game is too old` · `the minimap or the HP and MP bars are covered` · `the game is not the active window` · `the HP bar cannot be read` · `Helix cannot see whether the character is alive` · `something Helix does not know lies over the game`. `can_start(state, now_ns, needs_mp)` = the first reason of: `blind(state, now_ns, overlay_age_s=UNKNOWN_WINDOW_S)`; `exp is None` → `the EXP number`; `needs_mp and mp is None` → `the MP bar`. Step b of a start calls it and so does the budget: a number reader that fails for 5 s refuses every start, and the budget has to see that.
```
may_press(hud, after_ns, timeout_s=GUARD_WAIT_S, *, now_ns=time.perf_counter_ns):
    a = hud.wait_newer(after_ns, timeout_s); None → False
    b = hud.wait_newer(a.t_ns, what is left of timeout_s); None → False
    return unsure(b, now_ns(), overlay_age_s=min((b.t_ns - a.t_ns) / 1e9, HOLD_AFTER_S)) is None
```
An overlay in both pictures has `first_seen_ns <= a.t_ns`, so its age reaches the gap and it counts; one that is new in `b` has age 0 and does not. `min(..., HOLD_AFTER_S)`: when this thread was late and pictures were skipped, an overlay that came in a skipped picture still counts at the age at which she would hold anyway.

"Two states in a row" means two answers of `wait_newer`, the second asked with the first one's `t_ns`; the window finder, not `may_press`, knows whether an overlay was in two pictures in a row.

### 2.5 The two files
**Where.** `STATE_DIR` = `data/farm` **of the main checkout**, not of the folder the code runs from. A worktree has no `data/` of its own (checked: `.worktrees/p2-bot` has none), and in-game runs start from worktrees as well as from the main folder: with a relative path, a Lie Detector that ended a run in `.worktrees/p2-bot` would not block a start in the main folder, and a command run from another folder would find "no file". `_main_checkout(root)`: root = `parents[2]` of the module; `.git` there is a folder → root; it is a file `gitdir: <main>/.git/worktrees/<name>` → `<main>`; anything else → root.

**`needs_look.json`**: the fields of `NeedsLook`, UTF-8, `run_folder` and `picture` absolute.
- `mark_running(run_folder)`: makes the folder, removes `stop_now` (cannot be removed → `Failure`, because the run would end at its first beat), then creates the file with `open(path, "x")`, writes, flushes, `os.fsync`. `"x"` fails when the file exists (checked: `FileExistsError`) → `Failure("an earlier run's end has not been looked at")`, so an earlier end is never overwritten, not even by a caller who forgot `refuse_start`. A power cut in the middle leaves a damaged file, and a damaged file counts as present.
- **Whose file it is.** `complete_needs_look` and `remove_needs_look` read the file first. Reason: while run A takes its final look, Hong may click "I have looked at the game" and start run B, and A must not delete or overwrite B's file.

| The file | `complete_needs_look(run_folder, ...)` | `remove_needs_look(run_folder, ...)` |
|---|---|---|
| names `run_folder` | writes state "ended", keeps `written_at` | `unlink` → `Success` |
| names another run folder | changes nothing, `Failure(OTHER_RUN)` | the same |
| is damaged | counts as this run's: written anew with `run_folder` and the present time | `Failure`, the file stays |
| is not there | a new one with `run_folder` and the present time, so what this run saw is not lost | `Success` |

  Folders are compared as absolute, resolved paths.
- `complete_needs_look` writes `needs_look.json.tmp`, flush, fsync, `os.replace`. `os.replace` and `unlink` fail on Windows while another process or thread has the file open for reading (measured: `PermissionError`, WinError 5 and 32), and the app reads it: 10 tries, 50 ms apart; then `Failure`, and the old content "running" stays, which also blocks.
- `read_needs_look`: no file → `None`. Everything else that goes wrong, also a permission error, a missing field or an unknown `state` → `NeedsLook(state="running", run_folder="", written_at="", code=None, reason=None, detail="the file cannot be read: ...", look="", picture=None)`. It never returns `None` for a file it could not open.
- `remove_needs_look`: the `unlink` has the same retries; `Failure` → the file stays, the next start is refused. Acceptable: rare and on the safe side.

**`stop_now`**: its content does not matter. An agent creates it only while `needs_look.json` says "running"; before that `mark_running` would remove it.

**`clear_after_person_looked()`**: copies the content to `needs_look_cleared.json` in the run folder with `cleared_by = "person"`, `cleared_at` (without a run folder the copy goes into `STATE_DIR` with a time stamp in its name; an empty path would mean the current folder); a failure of the copy is ignored, a person can always clear; then `unlink`.

**`clear_after_agent_look(cause, second)`** gives `Failure` and changes nothing when: there is no file; `cause` is empty; the run seems to be going on (state "running" and `written_at` is less than 120 s ago, where with no readable `written_at` the file's own time of change counts, or anything in the run folder was written in the last 30 s [first values]: `farm.jsonl` gets a `HudRecord` at least every 10 s), because an agent that sees "running" could otherwise clear its own live run; `second` is missing although the record itself says that something lay over the game (`reason == "unknown_window"` or `look` starts with `not clear: window` or `not clear: covered`, or contains `something lay over the game`), H186 (c).
Otherwise: write `needs_look_cleared.json` into the run folder (made if missing; into `STATE_DIR` with a time stamp in the name when the file has no run folder) with the old fields, `cleared_by = "agent"`, `cause`, `second`, `cleared_at`; only when that is on disk, `unlink`. What the code cannot check (points a, b, d of H186 and "only Hong clears") is printed by the command before it acts.

**Command:** `python -m src.farm.needs_look show` prints the fields or `nothing to look at`; `clear --cause "..." [--second "..."]`. Exit 0 done, 1 refused with the reason, 2 usage. `show` with no file also gives 0.

### 2.6 `restart_rule` and the pairs of alarms
```python
PERSON_OR_TIMER = {"timer", "hotkey", "sigint", "button", "window_close", "app_focus", "countdown_focus"}
def restart_rule(code, reason, trigger_source, look):
    listed = ((code == 0 and reason in ("max_laps", "plan_done") and (trigger_source is None or trigger_source in PERSON_OR_TIMER))
              or (code == 0 and reason in ("stopped", "cancelled") and trigger_source in PERSON_OR_TIMER)
              or (code, reason) in ((23, "human_input"), (15, "other_player"))
              or code in (2, 4, 5, 9, 11))
    return "may_restart" if listed and (look is None or look.clear) else "needs_look"
```
The source is asked for `max_laps` and `plan_done` too: an agent's stop, or a cause, that arrived in the same moment as the last lap is written as the source although the reason is `max_laps`, and it must not be lost. `agent`, a source nobody knows, reason `None` with code 0, and every code not named fall through to `needs_look`. An agent's stop that comes *second* is not in the source at all, because only the first trigger is kept (*run*, DES-B6R: `restart_rule` alone then says `may_restart` after `timer`, `hotkey`, `human_input` and `other_player`). H189 wants the block after every stop by an agent, so `close_run` asks for the stop file itself, before `restart_rule` (1.3, step 2). Codes 2, 4, 5, 9, 11 come without a reason in `stop.json` today (early `return`s), so only the code is asked.

**One defined end for every pair.** There are three kinds of alarm: **S** a `StopCause` through the monitor; **U** another trigger of the stop control (`hotkey`, `sigint`, `button`, `window_close`, `app_focus`, `countdown_focus`, `timer`, `agent`, and the lost-leg sink's `off_graph`, `no_position`); **W** an end the walker gives by itself (`max_laps`, `link_down`, `no_route`, `bad_minimap`, `off_map`, `unreached`, a crash, `plan_done`).

| Rule | Pair | Who wins | Settled by |
|---|---|---|---|
| R1 | S, S | the one that sets `_first`; the other is a log line | `SafetyMonitor._lock` |
| R2 | S, S in one picture | order `DIED`, `UNKNOWN_WINDOW`, `FOCUS_LOST`, `HUD_UNREADABLE` | table of 2.3 |
| R3 | S, U | the first `StopControl.trigger`. U first: its exit; the cause is in the log with `first=true`, but `stop.json` names U, because `stop_report` compares the source with the reason | `StopControl._lock` |
| R4 | S, W | S when its trigger came before the exit mapping read the source, also over a crash (its error text is added). Later: W; if S still got into `stop.json` as the source, `restart_rule` answers "needs a look" | order on route-run; `disarm()` ends the overlap |
| R5 | U, U and U, W | as today | `StopControl._lock`; `RunSession`'s mapping |
| R6 | S or U during `ready()`, and a `Failure` of a start check | the trigger, when there is one at the moment `ready()` returns; else the `Failure` | B2b: read the source first, then the result |

In all six the keys are released at once, by the first trigger, and the second alarm can neither press nor delay anything.
Checked with a prototype of 2.2 and 2.3 on the real `runtime.StopControl` of p2-bot (`scripts/des-b6a/proto.py`, gitignored, main checkout; `python proto.py tree`): every ordered pair of the 11 causes, and of each cause with 7 other sources, reported by two threads behind a barrier, 4675 races, 0 without exactly one end, one `first=true` record and a `stop_report` that agrees with the source. The same file plays the rules of 2.3 on made-up states: window 1.0 s, dead 0.2 s, title bar 0.6 s, no picture 10.0 s, a silent watch 3.1 s, a new effect in every picture never, a window left over from the focus pass 1.0 s after it. Units 2 and 3 may start from it.

**What the block does when the winner is on the closed list** (`max_laps`, `plan_done`, `timer`, a person, `other_player`) and a second alarm came in the same second. If the winner is not on the list the answer is "needs a look" whatever came second.

| Second alarm | The final look | Answer | Why that is right |
|---|---|---|---|
| `DIED` | `dead` is true | needs a look | |
| agent (stop file), also written after `disarm()` | any | needs a look | H189: the agent saw something |
| `UNKNOWN_WINDOW` | the window is still there, or it covered the minimap or the bars in two pictures; or it closed by itself before that | needs a look; or may restart | A Lie Detector does not close within 2 s [inference]; a notice does |
| `HUD_UNREADABLE` | `dead` or the bars unknown in more than one picture, or in one with fewer than two good ones after it → not clear; only the title bar unknown → clear | needs a look; or may restart | The next start cannot pass the focus proof without a title bar |
| `WATCH_DEAD` | windows watch: no fresh picture → not clear; another watch: clear | needs a look; or may restart | The next start makes new watches and refuses (29) if one does not report |
| `FOCUS_LOST` | does not look at the title bar | may restart | Every start proves the focus anew (§5) |
| `NO_EXP`, `RUNE_UNSOLVED`, `SUPPLIES` | clear | may restart | The next run meets the same thing and ends for it, first in line this time |
| `OTHER_PLAYER`, `HUMAN_INPUT` | clear | may restart | Both are on the list; the next start looks for both again (steps c, d) |
| `bad_minimap`, `off_map`, `unreached`, `no_route`, `link_down`, crash | the minimap covered → not clear; else clear | by the look | W is only second when a trigger came first, so the run ended for a listed reason |

### 2.7 The final look
Runs on route-run after `release_all` and `stop.json`. `start = now_ns()`; while `look_open(states, start, now_ns())`: `s = hud.wait_newer(after, rest)`, collect, `after = s.t_ns`. `rest` ends at `start + FINAL_LOOK_S`, and once that has passed at `start + FINAL_LOOK_S + LOOK_MORE_S`. `None` with time left → `time.sleep(0.05)`, because `wait_newer` answers `None` at once when the watch has stopped, and the loop would burn a core. `end_ns` for `judge_look` is the real end.
A state is **bad** when it is not `anchor_ok` or its `dead` is `None`. One misread picture must not block (ADJ270 item 4), and a window that is really there must:
- `[own] look_open(states, start_ns, now_ns) -> bool`, pure, used here and by the budget: before `start_ns + FINAL_LOOK_S` True; from `start_ns + FINAL_LOOK_S + LOOK_MORE_S` on False; between them True only while exactly one state is bad, fewer than two good ones came after it, and none has `dead is True`. So a bad picture at the very end is either confirmed or excused by the pictures after it.
`judge_look(states, start_ns, end_ns) -> tuple[bool, str]`, pure, also used by the budget. Not clear, first match wins: no state newer than `start_ns` → `not clear: no fresh picture`; the newest older than `end_ns - 1.0 s` → `not clear: the pictures stopped` (one good picture followed by a dead capture says nothing about a window that opens 1 s later); any `dead is True` → `not clear: the character is dead` (one picture is enough); more than one bad state, or a bad one with fewer than two good ones after it → `not clear: covered: the minimap | the HP and MP bars | the whole display` after the first state that is not `anchor_ok` or has `hp is None` (then `the HP and MP bars`), and when there is none `not clear: cannot tell whether the character is alive` (test: two states with `anchor_ok`, `hp=None` and a `known` overlay over the bar give `not clear: covered: the HP and MP bars`); the last state lists an unknown overlay of at least `HOLD_AFTER_S` → `not clear: window <w>x<h> at (<x>, <y>)`. Else `clear`, or `clear (one picture could not be read)` when a bad one was passed over, so the log shows how often that happens.
An error inside the look gives `not clear: the look broke off: <type>: <text>` (with the ending of the next paragraph when a cover was seen), so `close_run` still writes why the run ended. A clear look does not free the next start when the run leaves a key down in Windows: `close_run` (`keys_left`) then always keeps the note and plays the sound, whatever ended the run (H262).
"Covered" goes before "cannot tell", whichever came first, because an agent's `clear` asks for a second agent's answer only when the text says that something was covered (2.5). The other reasons can hide a cover too: a window lies there, she dies behind it, and the text would only say that she is dead. So: when the look is not clear for any reason whose text does not itself begin with `covered` or `window`, and a state was not `anchor_ok` or had `hp is None`, or the last state lists an unknown overlay of at least `HOLD_AFTER_S`, the text ends with `; something lay over the game`.
Picture: `hud.picture()` → `cv2.imencode(".png")` → `write_bytes` to `<run_folder>/end.png` (`cv2.imwrite` on a path with a non-ASCII letter returned True and wrote nothing under that name, checked). No picture or a write error → `picture = None`; the look counts all the same. The last 60 s of the run are in the recorder's folder.
The run's end reaches the app 2 to 3 s later than today, up to 6 s with the sound; B7's `CLOSE_WAIT_S` of 10 s still covers it. B7 shows "Stopping" meanwhile.
**Sound:** `winsound.PlaySound("SystemHand", winsound.SND_ALIAS)` on a daemon thread, joined for at most 3 s; `RuntimeError` is ignored. Not `SND_ASYNC`: it returns at once and the command line's process would end before the sound (python docs, `winsound`: an alias missing in the registry plays the default sound, no default raises `RuntimeError`).

### 2.8 `Watcher.beat`
`beat: Callable[[], None] | None = None`, last parameter. `_run` calls it once per poll after `step()`, so 10 times a second, also when no new minimap picture came, and not after watching has ended. An exception in it ends watching like an error in a poll (`_stop_watching`). `step()` itself does not call it: tests drive `step`. `FarmExtras` passes `lambda: safety.beat("watch")`.

### 2.9 The false-alarm budget: `python -m src.farm.measure.false_alarms --set <set.json> --class-key kanna --hours 2.5 [--moving-hours 1.0] [--jobs N]`
`set.json` (in the gitignored `data/`), one entry per recording: `folder`; `form`: `recorder` (read by `load_pictures`) or `old`; `kind`: `idle`, `play`, `run`; `class_key`; `front`: was the game the active window (true, false, or `null` when it changed or nobody knows); `pictures`: `"<first>-<last>"`, picture names, both included, only for `old`: only this stretch is played, and one folder may stand in several entries; `needs_mp`: false for a class without MP or a player without an MP potion key, else true (as `StartParts.needs_mp`); `true_events`: `[{from_s, to_s, what}]`, stretches an agent looked at and judged right (a real window, a real death, the player's own menus); `found_here`: a false alarm was found in it, so it stays as a test and gives no hours; `minimap_box` for `old`.
1. *Play back.* Per recording: `HudWatch.step(frame)` without a thread → `WatchRules.on_state` on a monitor that is armed, whose clock is the picture's stamp, with a log that collects, `state_dir` a temporary folder. A gap above 2 s between pictures starts a new stretch with new rules: a hole in a recording is not a dead capture. `front: false` leaves the rules in the phase `before`, and a `title_active is True` that lasts 0.6 s is counted as a misread; `front: null` does the same without that count. Rune panels: the calls of `expect` saved with the pictures are repeated at their time (proposed change 3); until then a panel is a `true_events` entry.
2. *Count.* An alarm = a cause, and also (i) each 2 s window, longer by `look_open` with the pictures that follow it in the recording, whose `judge_look` is not clear; one that the recording cuts off while `look_open` is still True is not judged; (ii) each 5 s window in which step b would refuse: no state, 1.0 s or more after the window's first one, for which `can_start(state, now_ns, needs_mp)` is `None`. After an alarm the rules start again at the first state with nothing wrong, so one window is one alarm. Alarms inside `true_events` are right ends. `died`, `unknown_window`, `focus_lost`, `hud_unreadable` count; `other_player` and `human_input` have no pictures here.
3. *Hours* = the sum of picture distances of at most 0.5 s, without `true_events` and without `found_here`. *Moving hours* = those of `kind` `play` and `run` with the class of `--class-key`: another class's skill effects say nothing about this one's (H198). *Front hours* = those with `front: true`; the others do not test `FOCUS_LOST`. The phase report names them; they have no limit of their own.
4. *Covered-window test,* 2.10, with the same reader files. Both must pass. **Gap: a Lie Detector that looks different is not noticed.** A passed verdict and `covered_passed` true, which let runs go on with nobody watching, do not cover this: 2.10, "Gap".
5. *Result:* `result.json` beside `set.json`: `alarms` (a list: recording, second, cause, detail), `covered_passed`, `covered` (every case), `see_through` (cases and which were missed, 2.10), `hours`, `moving_hours`, `front_hours`, `passed_over` (how many single bad pictures `judge_look` passed over), `misreads`, `sha256`, `verdict`. The verdict belongs to the hours asked for on the command line; B6b's `preflight` reads the numbers, not the verdict. Exit 0 passed, 1 not, 2 usage. Per recording the result is kept with a sha256 over `src/screen/**`, its data files `assets/hud/**`, `safety.py` and `run_end.py`, taken as `proof_sum` in B6b 1.3 (path and content, `\r\n` read as `\n`, without `__pycache__` and `*.md`), so another checkout with the same code gives the same sum; a recording whose sum is unchanged is not played again. `--jobs` plays recordings in parallel processes: 10 hours are 180,000 pictures.
6. *What may be thinned out* (B1b 2.10, W3): after the verdict, passed or not, one file `keep-<name of the recording's folder>.json` per recording of the form `recorder`, beside `result.json`: a JSON object `{"sha256", "hours", "windows": [{from_ns, to_ns, why}]}` (`sha256`: the sum of point 5 for this recording; `hours`: its hours as judged), which `python -m src.screen.record keep <folder> --windows <file>` takes; it copies `sha256` and `hours` into `thinned`. One file per recording, because that command works on one folder and the stamps of two recordings may overlap; two entries of the form `recorder` whose folders have the same name are wrong use (2). `why`: `alarm`: every alarm, the right ones too, from 10 s before to 5 s after; `stop`: the last 60 s of a recording of `kind` `run`; `event`: every `true_events` stretch, from 10 s before to 5 s after; `overlay`: every unknown overlay of 0.4 s or older, from 2 s before to 2 s after its life; `rune`: from 5 s before each call in `expects.jsonl` to its `until_ns`; `unread`: `hp`, `exp`, `exp_points` or `level` `None` for 1.0 s or more while `anchor_ok`, from 2 s before to 8 s after its beginning. Only `unread` and `overlay` are limited, to 40 clips per hour each, spread evenly. This command writes no keep file for a recording whose run the needs-a-look file in `STATE_DIR` names (the recording lies in its `run_folder`), and none at all while that file cannot be read (`run_folder` is empty then); `keep` does not check it. This command deletes nothing.
   *A thinned recording* (`thinned` in its `session.json`): the hours it had when it was judged count only while the sum in `thinned` is the present `sha256`. After a change of the readers its clips are still played as tests, and its hours are 0 until they are recorded anew.

The two old recordings are whole-monitor PNGs of 1920x1080: `wild_boar_land_2026-12-14` 1200 pictures, one per second (`stamps.csv`); `ff2_2026-10-21` 307 pictures, 0.29 s apart (time in the name). Their pace means step 1 of §7 can run them, but the first gives no hours. `old` reads them with one fixed `minimap_box` per recording, because `src.farm` may not import the minimap search; so they can show false alarms, not missed covers. Another program lies over the game in the last 22 pictures of the first (ADJ268): a `true_events` entry. Its title bar is active in 414 pictures, inactive in 761 and unreadable in 25 (*counted*, DES-B6R2), so it stands in `set.json` twice: `00000-00260` with `front: true`, `00290-01199` with `front: null` (the pictures between show his open inventory, and an entry must not begin while a window is open). With `front: true` for the whole, every inactive stretch would be a false `focus_lost`.

### 2.10 Covered-window test, picture part
`paste(frames, spec) -> Iterator[ScreenFrame]` draws on copies. 20 start points [first value] spread over the `play` and `run` recordings with `front: true`; a point counts only when the pictures without the window give `unsure(...) is None` from `t0` to the end of the case, else an inactive title bar would pass the test in the window's place, and when `OverlayFinder.undecided(box)` (B1b 2.5) is False for the picture before `t0`, for `t0` and for every picture until the window stands at full strength, **asked in that same run without the window** (ADJ273, DES-B1R3; the other moments are counted in B1b's U5). When a point does not count, another one is taken; fewer than 20 → not passed. One printed line says how many points `undecided` ruled out. `undecided` is **not** asked in two kinds of cases, which must hold at any moment: the Lie Detector's windows; and a window that covers the HP bar or the whole picture, or a case with `minimap_box=None`, because `anchor_ok` finds these without the finder's memory (in a fade from a strength of about 0.4 on, when the HP can no longer be read). Times: *place* over the minimap, the HP bar, both, neither (middle), and over each mask of B1; *size* 200x150, 400x300, 767x597 in the middle (light and dark, still inside), the whole game picture; *look* a light dialog with a border and text, a dark one, a copy of another part of the same picture (hardest: nothing in its colours is new; only 200x150 and 400x300), a see-through one (60 % of the window, 40 % of the picture under it), and the two Lie Detector windows at their real size and place, started at any moment, `undecided` or not: the warning, 448x395, and the test, 767x597, its field moving (crops and places: B1b part 4, U2a-1); *coming* at once, fading in over 0.5 s, over 1.0 s, during a hole of 1.2 s (rune burst). Where it touches the minimap's border each case runs twice, with `minimap_box=None` and with the box kept, because live either can happen. Measured from `t0`, the first picture with a changed pixel, or the first after the hole:
- `unsure` gives a reason in every state from at most `t0 + 1.5 s` on (§7: "the keys end within 1.5 s", with the exception of B1b W6), and a cause holds by then. These are the bars (a) and (b) of B1b 2.5. Bar (c), for small windows that open just after a camera jump or a poor scroll or are still fading in when one comes, is slower and is not tested here. Expected: hold at about 0.6 s, cause at about 1.2 s with pictures every 0.2 s.
- `judge_look` on the look after it (2 s, longer by `look_open`) is not clear, and `restart_rule` gives `needs_look` for the cause, for `(0, "stopped", "timer")`, `(0, "stopped", "hotkey")` and `(15, "other_player")`.
- `may_press` on two pictures that both show the window at full strength is False. For a window that fades in, this holds from the third such picture on: until its look has held for two pictures (`FADE_RESTS`) the finder cannot tell it from a drifting cloud. Windows that need no finder's memory are asked from the first such pair on, also when they fade in: the Lie Detector's with the known title, and those that hide the HP bar or the minimap (`_any_moment`). For the others the interact key or the first arrow keys can still go out up to 0.2 s after it stands, as they can during the fade; the end of the run cuts them, at most 0.8 s after the window stands (ADJ298; fades of 0.2 to 1.0 s played in B6b-5R-opus).

The two screenshots with the Lie Detector's windows lie under `data/web_minimaps/2026-10-26/` of the main checkout (2.5). When one is missing, `covered_passed` is false and a printed line names the file; these cases are never left out. They show that the finder knows the title in the screenshots. That a real Lie Detector on this client looks the same is not proved (B1b 2.7).
**Gap: a Lie Detector that looks different is not noticed.** When its title on Hong's client is not the one of the screenshots, `covered_passed` is true all the same, the finder mostly does not list the window when it opens just after a camera jump or its field moves, and the keys go on, also in a run that nobody watches. Worst case: through the whole test; she fails it, is moved to another map, and the run ends there [inference]. No test here can close this; only the first real one can (B1b 2.7, F10, and U5, "What it decides"). Until that gap is closed or accepted by Hong (B1b, U5), every start with nobody at the PC stays refused (`BOT_TEST_SEEN` in `src/farm/start.py`, H261), whatever `covered_passed` says. No other watch is sure to stop the keys during such a test: `NO_EXP` takes 120 s, and the window leaves the minimap and the bars free (ADJ294).

**The see-through cases do not decide** (B1b W5): the overlay finder misses such windows today (B1b 2.1; the rune panel is one). They run like the others, `see_through` in `result.json` and one printed line name the cases that were missed, and `covered_passed` leaves them out until a change of this file says that the finder passes them.
The rest of the phase 0 test (keys on the link, during a rune try, a killed process, the refused next start) runs in the farm simulator: unit 6.

### 2.11 Numbers
| Name | Value | Where from |
|---|---|---|
| `HOLD_AFTER_S`, `STATE_MAX_AGE_S`, `GUARD_WAIT_S`, `UNKNOWN_WINDOW_S`, `FOCUS_LOST_S` | 0.4, 2.0, 1.0, 1.0, 0.6 s | §4.11 [first values]; checked by M15, not measured singly |
| `UNREADABLE_S` | 10 s | §4.6, same as H152 |
| `WATCH_SILENT_S` | 3.0 s | §4.6: three missed beats |
| dead states in a row | 2 | §4.6 |
| `STOP_LOOK_S` | 0.2 s | same as the picture pace; the stop is a manual act, faster gains nothing |
| `FINAL_LOOK_S`, newest picture at most 1.0 s old at its end | 2.0, 1.0 s | §4.6; the second [first value]: with it at least `UNKNOWN_WINDOW_S` of looking is certain |
| `LOOK_MORE_S`; bad pictures passed over; good ones needed after it | 1.0 s; 1; 2 | ADJ270 item 4 [first values]: at one misread in 5,000 pictures 99 of 100 sets of 2.5 hours pass, against 0 when every bad picture blocks (*computed*); the true rate is counted by `passed_over` |
| log line per cause | one per 1.0 s | [first value] |
| retries on the file | 10 x 50 ms | [first value]; a reader holds it for under 1 ms |

### 2.12 Every error and stop path
| What fails | What happens |
|---|---|
| A watch cannot start | It never beats → `arm()` returns 29, or it calls `hold(WATCH_DEAD)` |
| A watch hangs or dies | 29 after 3 s, seen by the others' beats, or by the engine's `check()` if all three died |
| All watches and the engine hang | Nothing of ours acts; F12 and the time limit do. After a kill the file still says "running" |
| No picture comes | She holds after 2 s; 28 after 10 s, or the walker's `bad_minimap` (12), whichever is first; both need a look |
| `needs_look.json` cannot be written at the start | `mark_running` gives `Failure`: no start (5) |
| It cannot be completed or removed at the end | It stays "running"; the next unattended start is refused |
| Another run's file lies there when this one ends | Nothing in it changes, one log line, that run's stop file stays too (2.5) |
| A stop file written after `close_run` has asked for it, a few ms before the end of a run that may restart | Removed unread. Accepted: the agent looks at every end anyway (checklist, 14) |
| Exception in the final look or `close_run` | Caught; the file stays |
| Ctrl+C or F12 during the final look | The stop control is still open and has already fired or fires without effect: the walker is finished, `disarm()` was called. The look goes on |
| The computer goes to sleep during a run | On waking the beats are old: 29 or 28. Right: nobody knows what happened meanwhile |

### 2.13 Every class (H198)
No line of this unit knows a class, a skill or a map. To add Night Lord (moves by flash jump): nothing in `safety.py`, `run_end.py`, `needs_look.py`. Only data: recordings with `class_key = "night_lord"` for the budget, because its star and flash-jump effects are what the overlay finder has not seen yet, and its own `true_events`. A class without MP needs nothing: `mp` is never asked for.

## 3. Traps in the code this touches

| Where | Trap |
|---|---|
| `InputLayer._act` (`src/input/input_layer.py`) | It sleeps the reaction time and then calls `play` without looking again. A `release_all` during that sleep cuts nothing, and the key goes out afterwards. In the walk `RouteWalker._guard_loop` catches this (release every 50 ms until `run` has finished). During `ready()` no walker is handed over, so nothing does: proposed change 2 |
| `RunSession._run` | `code` starts at 0, so an exception that leaves it would hand a 0 to `ended()`. B2b passes 7 and reason `None` then |
| `RunSession._run` | The early returns (2, 3, 4, 5, 9) leave `stop_payload = None`: no `stop.json`, reason `None`. `restart_rule` therefore asks those codes without a reason |
| `RunSession._stop_stamp` | The cancel flag (a stop before `StopControl.start`) wins over the control's own source. `stop_report` must get the source from `_stop_stamp(stop)[1]`, the same value `stop.json` shows, not `stop.trigger_source` |
| `RunSession._on_stop` | Calls `extras.on_stop()` first, every time, then the walker. It runs on the thread `stop-control`; the tests' stop control calls it on the thread that triggered, some of them under `_stop_lock` |
| `StopControl.trigger` | Only the first call counts, and nobody hears that a later one was ignored. That is why the monitor keeps its own `_first` and `stop_report` compares |
| `_LostLegSink` | Triggers the stop control with `off_graph` or `no_position`; `_user_stopped` treats every other source, so also ours, as a person's stop. `stop_report` is asked before that function matters |
| `runtime.run_cleanup` | Holds a `KeyboardInterrupt` and goes on; `ended()` runs as one of its steps, so `close_run` must not swallow `BaseException` |
| `Watcher.start` (`p1d-detect`) | Returns `None` also when it started nothing (no minimap holder): it calls `on_error(NO_PICTURE, True)` on the caller's thread. Its missing beat is the only other sign |
| `Watcher.on_error` | Has `stopped`. Only `True` goes to `on_watch_error`; `False` (one failing `on_event`) means it goes on. `WatchRules.on_presence` never raises, so `False` should not happen |
| `RunSession.make_watcher` (`p1d-detect`) | A second watcher of the session's own. A farm run passes none (§4.11) |
| `Presence` | A pause above 1.5 s between pictures restarts the 2 s of a player not yet "joined". A shorter one does not, but when it lies over the 2 s mark "joined" comes only with the first picture after it. So the 2 s of step c are looking time, not proof |
| `tests/test_anti_cheat_names.py` | Bans 15 names in `src/` and `tools/`, comments and strings included. Do not write the Windows call that opens a process, nor OpenCV's window functions, not even to say they are not used |
| `StopCause` | Members with equal values are one member in Python's `Enum`; (24, "focus_lost") and (24, "no_focus") differ only because the reason is in the value |

## 4. Build plan

**Order across the subsystems** (DES-B2R, B2a-R2): `records.py` (frozen dataclasses, imports nothing of ours) is the first commit of B2a's E1 and makes the package `src/farm/`. Then E1 and B5b's V1 (`policy.py`, pure, buildable at any time), then B2b's F1 (gives `StopReport`; its stubs need V1's types, so V1 comes first), units 1 to 3 of this file (give `unsure`, `StopCause`, `SafetyMonitor`) and B8's U1, then B2a's E2, E3, E4 (the whole list: B2a, part 4). E2 imports `unsure`, so units 1 to 3 stand before it, not after B2 as in the design's §9.

| Unit | Waits for |
|---|---|
| 1 | nothing. When it is built before E1's first commit, it makes `src/farm/__init__.py` |
| 2 | 1, B2a's `records.py` (`SafetyRecord`), B2b's F1 (`StopReport`), B1a's U1 (types). `farm_log.py` is B9's L1; when it is not there yet, this unit makes it by the rule of 1.4. `Watcher.beat`: `p1d-detect` is merged into `p2-bot` (INT3) |
| 3 | 2, B1a's U3 (`HudState`, `HudWatch`) |
| 4 | 2, B1a's U3. May run beside 3 |
| 5a | 3, 4, B1a's U1 to U4 (`step`, `load_pictures`, `load_expects`) |
| 5b | 5a; its cases pass only with B1b's U2b (the finder, `HudWatch.windows`) |
| 6 | 4, B2b with `src/farm/sim/` (F6), B6b's units 1 to 3 |

B2b adds the import contracts right after E2; until then units 1 to 3 keep to the table of 1.2 by hand. Each unit: tests first, `tools/check.py` before the end, basedpyright baseline unchanged. Every test uses `tmp_path` as `state_dir`; a session-wide fixture in `tests/farm/conftest.py` fails a test that touches the real `STATE_DIR`.

### Unit 1: the needs-a-look file (`src/farm/needs_look.py`). Estimate ~80k. Subtle: evidence can be lost
Interfaces: 1.3, 2.5. Stand-ins: none, it imports nothing of ours. Tests in `tests/farm/test_needs_look.py`, all red before the code:
1. `test_mark_running_never_overwrites`: an ended file stays byte for byte, answer `Failure`.
2. `test_mark_running_removes_an_old_stop_file`; `test_a_stop_file_that_cannot_be_removed_refuses_the_start` (a folder named `stop_now`).
3. `test_damaged_files_count_as_present`: empty, half JSON, wrong types, missing field, unknown state: never `None`, state "running".
4. `test_complete_keeps_folder_and_time`; `test_replace_waits_for_a_reader` (a thread holds the file open for 200 ms); `test_replace_gives_up_and_leaves_running` (held for 1 s). For the table "Whose file it is" one test per cell: `test_another_runs_file_is_never_touched` (both functions, byte for byte, `Failure(OTHER_RUN)`), `test_complete_on_a_damaged_file`, `test_complete_without_a_file_writes_a_new_one`, `test_remove_on_a_damaged_file_fails`, `test_remove_without_a_file_succeeds`; the same folder written relative and absolute is one folder.
5. `test_agent_clear_refuses`: no file; empty cause; running and 60 s old; running with a file written 5 s ago in the run folder; `unknown_window` without `second`; look `not clear: covered...` without `second`; look `not clear: the character is dead; something lay over the game` without `second`; a damaged file changed 60 s ago. The file is unchanged after each. A damaged file changed 200 s ago can be cleared.
6. `test_agent_clear_writes_the_copy_first`: the copy cannot be written → the file stays.
7. `test_person_can_always_clear`, also with the run folder gone, and with a damaged file (the copy lies in `state_dir`, nothing in the current folder).
8. `test_state_dir_is_the_main_checkouts`: a made-up tree with a `.git` file as a worktree has it; the same answer from another working folder.
9. `test_command`: exits 0, 1, 2 and the printed rule.
Done: these green, and a run of `python -m src.farm.needs_look show` in a worktree and in the main folder names the same path.

### Unit 2: `StopCause`, `SafetyMonitor`, `restart_rule` (`src/farm/safety.py`), `Watcher.beat`. ~95k. Subtle: threads, key release
It also makes `src/farm/run_end.py` with only the class `FinalLook` (§4.11) and `HOLD_AFTER_S`, because `safety.py` imports both; unit 4 adds the rest. Stand-in: a list as `FarmLog`. Tests in `tests/farm/test_safety_monitor.py`, `tests/watch/test_watcher.py`:
1. `test_codes_and_reasons` (the table, 11 members), `test_no_other_module_uses_20_to_29`.
2. `test_first_cause_stops_once`; `test_before_arm_only_logged`; `test_after_disarm_only_logged`.
3. `test_stop_and_log_are_called_without_the_lock`: `stop` and `log.write` call `first()` from a second thread and wait for it 1 s. **Red with the lock held: this is the deadlock of rule 1.** `test_a_record_is_stamped_before_the_stop`: a `stop` that moves the clock on by 0.5 s does not change `t_ns`; for a cause and for the agent's stop file.
4. `test_arm_returns_what_holds`: player there, window there, watch never beat, watch silent, not bound; `test_arm_gives_the_text_of_a_failed_start` (held `WATCH_DEAD`, never beat: the held sentence comes back); `test_a_click_before_arm_does_not_count`; `test_cleared_before_arm_starts`.
5. `test_every_pair_has_one_end`: all pairs as in the prototype, on the real `StopControl` with `_install_hook` replaced.
6. `test_silent_watch`, `test_all_watches_dead_found_by_check`, `test_stop_file` (before arm, after arm, after disarm, twice), `test_agent_stop_then_cause_needs_a_look`.
7. `test_a_moving_mouse_writes_one_line`: 1000 reports.
8. `test_a_raising_log_or_tick_never_leaves_the_monitor`.
9. `test_restart_rule`: every code 0 to 40 with every reason and source against the closed list written out by hand in the test; `(0, "max_laps", "agent")` and `(0, "max_laps", "unknown_window")` need a look.
10. `test_beat_without_new_pictures`, `test_beat_that_raises_ends_watching`, `test_no_beat_after_the_end`.
Done: green, 20 runs of file 5 in a row without a failure, and from `report()` to `layer.release_all()` on a fake link under 50 ms (the whole 0.2 s of the phase 1 gate is measured in the game).

### Unit 3: `WatchRules`, `unsure`, `blind`, `can_start`, `may_press`. ~75k. Subtle: timing
Tests in `tests/farm/test_watch_rules.py` from lists of made-up `HudState`s, no thread, no sleep: `test_unsure_and_blind_return_the_sentences_of_2_4`; each row of 2.3 just below and at its limit; `None` states between; a new effect in every picture for 60 s never ends the run; one overlay that changes its look keeps its age; a window over a 1.4 s hole; `focus_pass` as in the table of §5 of the design, with two wrong windows of 0.8 s each (N-6) and one that stays; states out of order; a class without MP (`mp=None` throughout) is never "unsure". `may_press`: overlay in both, only in the second, in a skipped picture, no second picture, the time limit shared between the two waits. `can_start`: each reason alone, EXP `None`, MP `None` with and without `needs_mp`, an inactive title bar is no reason.
Done: green, and the same tests give the same results when each list is sent through `load_pictures`' stamps shifted by an hour (no hidden use of the clock).

### Unit 4: the final look (`src/farm/run_end.py`). ~70k
Stand-in: a `HudWatch` with a script. Tests: each "not clear" of 2.7; one flash of an unknown overlay in the middle is clear; one bad state in the middle is clear and the text says so; a bad last state, then two good ones → clear, and the look was longer than 2 s; a bad last state, then a bad one → not clear; bad, good, bad, good, good → not clear; one bad and one good with nothing after → not clear; one `dead is True` among good ones → not clear, and the look is not made longer; `dead` unknown first and covered second → the text says covered; dead with a window over the game, and pictures that stop after a cover → the text ends with `; something lay over the game`; dead with nothing over it → it does not; no look is longer than 3.0 s; a stopped watch ends after 2 s with under 100 calls of `wait_newer`; picture path with a non-ASCII letter; no picture; the sound function replaced, raising, hanging for 10 s (returns within 3.5 s).
Done: green. Only at the PC: hearing the sound once.

### Unit 5a: the budget command (`src/farm/measure/false_alarms.py`). ~80k
Everything of 2.9 without point 4. Until 5b is in, `covered_passed` is false, `covered` and `see_through` are empty and the verdict is "not passed" (exit 1), so nothing can be allowed by half a budget. Stand-in until B1b: a reader that lists a changed rectangle. Tests: a recording of 60 made pictures with one pasted window gives one alarm, not one per picture; `true_events`, `found_here`, holes, `front` false and null; a stretch of an old folder takes both ends, an unknown name is wrong use (2); hours and moving hours by class; a changed reader file (`src/screen` or `assets/hud`) plays again, an unchanged one or one with other line endings does not; every field of `result.json`; one bad picture in the middle is no alarm and counts in `passed_over`, two in a row are one; a window cut off by the end of the recording is not judged; EXP unread for 6 s is an alarm; `test_the_keep_file_has_the_sum_the_hours_and_six_reasons` (each `why`, one file per recording; 41 unread stretches in an hour give 40 clips, 41 alarms give 41; equal folder names of two `recorder` entries are refused); `test_an_old_folder_may_stand_twice`; `test_a_changed_note_changes_nothing`; `test_no_keep_file_for_a_run_that_needs_a_look` (also none while the needs-a-look file cannot be read); a thinned recording counts its old hours with the same sum and 0 with another; without the covered-window test the verdict is never "passed".
Done: green; a run over the two old recordings, with its output in the notes: how many pictures per second it plays, every alarm looked at and either written into `true_events` or handed to B1b as a fault.

### Unit 5b: the covered-window test (`src/farm/measure/covered_window.py`). ~50k
2.10, and its call in `false_alarms.main`, imported inside that function, because `covered_window` itself uses 5a's playing back. The cases pass only with B1b; stand-in until then as in 5a, with an `undecided` that a test can set for each picture. It asks `undecided` on the finder of the run without the window (`HudWatch.windows` of that run's own `HudWatch`, B1b U2b), never on the one that sees the window. Tests: both verdicts are needed; a missed see-through case is reported and `covered_passed` stays true; a missed case of another look makes it false; a start point that is unsure without a window is not used, and fewer than 20 good ones is "not passed"; `test_undecided_point_is_not_used` (nor when only the picture before `t0`, or only one during the fade, is undecided); `test_window_that_makes_itself_undecided_is_a_miss` (a stand-in that calls every pair with a window a jump: `covered_passed` false); `test_undecided_is_not_asked` for the Lie Detector's windows, for a covered HP bar, for the whole picture and with `minimap_box=None`; `test_missing_screenshot_is_not_passed`; `paste` never writes into the frame it got.
Done: green; with B1b in, one run of all cases, its output in the notes.

### Unit 6: the ends in a whole run (`tests/farm/test_run_ends.py`). ~95k. Subtle
Runs `make_farm_session` in the simulator with `FarmParts`: each cause ends the run with its code, `stop.json` and `needs_look.json`; every pair of the second table in 2.6 (winner on the list, second alarm within the same picture) gives the answer of the table; the next unattended start is refused; no key on the link later than 60 ms after a stop, also when the stop comes in the reaction wait of an Alt+Tab in `ready()`; a run in a child process that is killed leaves "running"; an agent's stop file ends a run in `ready()`, in a leg and in a rune visit; `test_stop_file_after_a_listed_end_needs_a_look` for `timer`, `hotkey`, `human_input`, `other_player`, `max_laps`, and for a file written after `disarm()`; the covered-window cases of 2.10 through the engine.
Done: green, 0 keys after a run end over 200 runs with random alarms at random times (seeds printed).

**In the game or on the board only:** the 0.2 s from a person's input to keys up; the sound; M15 steps 1 to 3. The simulated check that comes before each is unit 6 for the first and units 5a and 5b for the last.

## 5. Open facts

| Fact | Settled by | Until then |
|---|---|---|
| How often each window, HUD and focus rule misfires | M15, unit 5a, on recordings | first values |
| How often a single picture is misread | `passed_over` in `result.json`, unit 5a | one per look is passed over |
| Time to play one picture through `HudWatch.step` | unit 5a | `--jobs`, results kept per recording |
| Whether the title bar shows "active" (O4) | M2 | `FOCUS_LOST` and row 1 cannot work without it; then D4 comes back (design §0) |
| Whether a Lie Detector can close within the 2 s of the final look | not published (O18) | inferred "no": the player gets time to play it. If it can, the cause was still `unknown_window` unless it came in the same second as a listed end |
| Whether a Lie Detector on Hong's client carries the title of the two screenshots | the first real one (B1b F10) | when it does not, it is not noticed and the keys go on, also in a run that nobody watches (2.10, "Gap") |
| The death window's look | M11 | HP 0 alone sets `dead` (B1a) |
| Whether 3 s of silence happens to a healthy watch while the rune models load or run | unit 6 with real models once; the farm log | models load in `prepare()`, before the watches start |

## Proposed shared changes

1. **`STATE_DIR` (§4.11, §4.6):** `Path("data/farm")` → `data/farm` of the main checkout (2.5). Reason: worktrees have no shared `data/`, so an end in one would not block a start in another. Undo: one line.
2. **A release guard during `ready()` (§4.10, "Instead of the walker"; B2b):** `FarmExtras` repeats `InputLayer.release_all()` every 50 ms from `on_stop()` until `ready()` has returned, the same guard it brings for `body()`. Reason: first trap of part 3; one call of `release_all` does not cut an Alt+Tab or tap that is still in its reaction wait.
3. **`PictureRecorder` also saves each call of `HudWatch.expect`** (`t_ns`, `kind`, `box` in the cut's coordinates, `until_ns`), and `[new]` `load_expects(folder) -> list[...]` in `src/screen/record.py` (B1a). Reason: played back without them, every rune panel is a false `unknown_window`.
4. **`may_press` gets the keyword `now_ns: Callable[[], int] = time.perf_counter_ns`** (§4.11), and B2b passes the run's clock. Reason: the simulator's stamps are simulated time; with the real clock every state there is "older than 2 s". `SafetyMonitor.use_clock` and `take_final_look(now_ns=...)` are the same thing in names of this unit; `close_run` needs the same keyword to pass it on.
5. **`restart_rule` is stricter than the closed list's words in one point:** `max_laps` and `plan_done` need a look when `stop.json` names an agent's stop or a cause as the source (2.6).
6. **`FinalLook` is defined in `src/farm/run_end.py`** and re-exported by `start.py`, because of the import circle (1.2). No reader notices.
7. **§4.6, condition 2** (ADJ270 item 4, ruled): "all of them show the minimap and the HUD uncovered and `dead == False`, and the last one lists ..." → "The look is clear when fresh pictures came, they show the minimap and the HUD uncovered and `dead == False` (one single unreadable picture is passed over when at least two good ones follow it; one picture that shows her dead is never passed over), and the last one lists no unknown overlay that is 0.4 s old (`HOLD_AFTER_S`), so one flash of a skill does not block the next run." And "goes on for 2 s" → "for 2 s, up to 3 s when one picture could not be read". Undo: allow no bad picture.
8. **§4.6, point 1, and §4.11:** the answer is also "needs a look" when the stop file is there at the end, whatever ended the run (H189; 2.6). `close_run` in §4.11 gets `hud: HudWatch | None` (B2b S2) and `now_ns` (change 4).
9. **B7 2.4:** "at most 5 s" after the keys are released becomes "2 to 3 s, up to 6 s with the sound".
