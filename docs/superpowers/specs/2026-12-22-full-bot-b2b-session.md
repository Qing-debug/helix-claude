# DES-B2b: the farm run (session seams, `FarmExtras`, start order, `make_farm_session`, farm simulator, import contracts)

Base: design 3c6aa6b (`p2-design`), code `p2-bot` f29d236. Sibling: DES-B2a (`FarmEngine`, hooks, records). Its §1.3 and P1 to P9 hold here and are not repeated.
"Run" = executed by this unit on an export of `p2-bot` (2026-12-22). "[first value]" = nobody measured it. `§` with a number above 2.9 means the design.

## 1. Scope, inputs, what it gives and takes

### 1.1 Files this unit owns

| File | Content |
|---|---|
| `src/route/session.py` | §4.10, except `CLASS_TABLE` in `_run` (B10 a), `check_legs`, `moves` and `no_way` (B10 c1), all built before |
| `src/rune_solver/run.py` | only the seven trivial members of `RuneRunExtras` (the protocol grows, so the class must too, in the same commit) and the stubs that B5b's V4 replaces (§4, F1); all else there is B5b's |
| `src/farm/extras.py` | `FarmExtras`, `ReleaseGuard` |
| `src/farm/session.py` | `FarmSettings`, `MeasureParts`, `FarmParts`, `make_farm_session`; re-exports `Mode`, `FarmStatus` |
| `src/farm/run.py` | the command `python -m src.farm.run` (§2.7; the design names it without an owner) |
| `src/farm/sim/` | `clock.py`, `world.py`, `link.py`, `watches.py`, `rune.py`, `script.py`, `run.py`, `judge.py` |
| `pyproject.toml` | import contracts (§2.9) |

### 1.2 Takes

`FarmEngine`, `EngineParts` (B2a §1.3) · `InputLayer(..., keys, stopped)` (B4, B2a P1), `SimLink(keys, on_other)`, `UnknownMove` (B4 §2.9) · `RunSession(moves=)` and `no_way` (B10 c1) · `HudWatch`, `load_layout(DEFAULT_LAYOUT).map(lambda l: l.for_class(key))`, `PictureRecorder`, holder fields `screen_period_s`, `screen*` (B1a) ·
`SafetyMonitor` with `use_clock`, `disarm`, `first`; `WatchRules`; `may_press(now_ns=)`; `mark_running`, `refuse_start` (B6a) · `HumanInputWatch` with `board_events` and `log`, `FocusKeeper(..., board_events=, clock=, log=)`, `.bring_to_front(mode)`, `run_start_checks`, `close_run(now_ns=)` (B6b) · `load_farm_file`, `farm_path_for`, `farm_notes` (B8) · `load_profile`, `kit_for` (B3) · `RuneRunExtras.farm_hooks/use_running_capture/view/visit/walk_to_stop`, `farm_rune_extras`, `RunePolicy` (B5b), `watch_fault` (S14) · `FarmLog` (B9).

### 1.3 Gives

- To B6: `StopReport`; the promise of §2.3 on order, source and codes. To B7: `RunEvent` kinds `farm`, `rune`, `ended` with `data`, and the rune watch's `warning` (§2.2). To B9: `make_farm_session(plan=..., measurement=...)`, `MeasureParts`, `src/farm/run.py`, the lines `release` and `runewatch` (§2.3). To everybody: the simulator (§2.8).
- `RunExtras`' seven members run on route-run. `on_stop` runs on any thread and returns in under 5 ms.

## 2. The design

### 2.1 `session.py`: what changes in `RunSession`

Two new keyword arguments beside B10's `moves`, both off by default, so plain walks and the rune run stay as they are:

| Name | Default | In a farm run | Why |
|---|---|---|---|
| `gate_sends: bool` | `False` | `True` | `InputLayer` gets `stopped=self._ending` (B2a P1). `_ending()` = `self._cancel is not None or (self._control is not None and self._control.trigger_source is not None)`: True from the moment of the trigger, so before the first `release_all`. Plain reads, without `_stop_lock` (so not `_flagged()`), because every release asks it too (below) and a release must not wait for a lock. **Never `_stop_asked`:** `_on_stop` sets it only after `extras.on_stop()` has returned, when the first release has already gone out (review of B4, `DES-B4R`) |
| `use_stimulus: bool` | `True` | `True`; `False` in the simulator | goes into `WalkerConfig`. `InputLayer._act` waits the reaction with the real clock, so virtual time needs `False`. It was a constant in `_run`. |

`_run`, in order; everything not named is untouched:
0. The class comes from `data = CLASS_TABLE[s.character]` (`CLASS_TABLE` from `src.classes.table`, looked up when `_run` runs), then `data.character()` and `data.name`. Never `CLASSES[...]`, which is a copy made at import, so a class that a test puts in with `monkeypatch.setitem(CLASS_TABLE, ...)` would be missing there. B10 builds it; the prototype's diff is older and must not bring `CLASSES` back.
1. `prepared_ok = True` after `extras.prepare()` gave `Success`. Only then is `ended()` called.
2. `InputLayer(first or link, TimingModel(rng_timing), extras.move_keys() or MoveKeys(), stopped=...)`; `first = _FirstRelease(link, self._ending)` with `gate_sends`, else `None` (below).
3. `WalkerConfig(use_stimulus=self._use_stimulus, between_moves=extras.between_moves, next_rotation=extras.next_rotation, ...)`.
4. After the countdown loop, when nothing has asked for a stop: `answer = extras.ready()`. Then read the source **first**, the answer second (B6a R6): `source = self._stop_stamp(stop)[1]`; a source or `_stop_asked_now()` → step 6; else a `Failure(report)` → `stop.json` with the report, `return report.code`.
5. `_may_walk` is asked here, after `ready()`, for every run. Without a farm nothing lies between the two places, so nothing changes.
6. The cancel test as today, but `extras.stop_report(source)` is asked first; `None` → `cancelled`, 0.
7. Recorder, watcher (none in a farm run), timer, `running`: as today.
8. `body = extras.body()`. `None` → `_hand_over(walker)`, `walker.run()`. A callable → it runs in the same `try` (crash = 7); the walker is **not** handed over, because `stop_now` would start a guard thread that ends only with `walker.run()`.
9. `extras.after_walk()` (here the monitor is disarmed), then the source is read once for the mapping, so a cause that comes later cannot change the code any more.
10. Mapping: `stop_report(source)` first. If it answers: its code and reason, `detail`, and `error` when the walk had crashed. Else a body that returned: `stopped` when there is a source, `plan_done` when not, 0. Else today's chain, unchanged.
11. Cleanup order: timer, `release_all`, extras `after_keys`, recorder, watch, `stop.json`, step log, leg log, extras `after_logs`, `link.close`, **`extras.ended`**, `stop.close`. `ended` stands before `stop.close` and not after it: until then Ctrl+C is still caught by the stop control; afterwards it would break the final look with a `KeyboardInterrupt` and leave "running" behind. The link is closed before, so no key can reach the game during the look.
    It gets `(code, reason, source)` = the pair `self._stopped` that `stop.json` shows; without a `stop.json` (early returns 2, 3, 4, 5, 9) reason `None` and the source of `_stop_stamp`; after an exception `(7, None, source)`, never the stale 0.

`stop.json` gets two optional keys (B7, accepted): `detail: str`, whenever a `StopReport` gives the end, also one from `ready()`; `stop: int`, counted from 1, with the reason `unreached`: the stop the last failed leg led to, `1` in lap 0, else `(leg + 1) % n + 1`. `_LostLegSink.write_leg` sees every record and keeps lap and leg of the last one. The console gets the `detail` as its own error line after `stopped: <reason> (<source>)`.
**When were all keys up after a stop (`_FirstRelease`; B9 S11, accepted).** `RouteWalker.stop_now`, its guard and `ReleaseGuard` all throw the answer of `release_all` away. So with `gate_sends` a small object stands between `InputLayer` and the link and remembers the first release that worked:

```python
class _FirstRelease:                                  # one per run; a Link for InputLayer; connect and close stay on the link itself
    def __init__(self, link: Link, ending: Callable[[], bool]) -> None:
        self._link, self._ending = link, ending
        self._lock = threading.Lock(); self._first: SendReport | None = None
    def play(self, steps: Sequence[Step]) -> Result[SendReport, InputError]: return self._link.play(steps)
    def release_all(self) -> Result[SendReport, InputError]:      # any thread
        counts = self._ending()                                   # asked before the call: one sent before the trigger does not count
        answer = self._link.release_all()                         # outside every lock of ours
        if counts:
            with contextlib.suppress(Exception): self._keep(answer)
        return answer                                             # always the link's own answer; its exception passes through
    def first(self) -> SendReport | None:
        with self._lock: return self._first
    def _keep(self, answer: Result[SendReport, InputError]) -> None:
        if not is_successful(answer): return
        report = answer.unwrap()
        with self._lock:
            if self._first is None or report.done_ns < self._first.done_ns: self._first = report
```

`RunParts` gets two last fields with defaults, so the rune run's and the tests' `RunParts(...)` stay as they are: `trigger: Callable[[], tuple[int | None, str | None]]` (default `(None, None)`; the session gives `lambda: self._stop_stamp(self._control)`, so the stop control as it is at the moment of the call) and `released: Callable[[], SendReport | None]` (default `None`; the session gives `first.first`). `FarmExtras` writes the record from both (§2.3).
Run with a made-up link: a release before the trigger, a failed one and an odd answer are not kept; an exception passes through; a second release beside one that hangs for 0.8 s is back after 1.6 ms.
**Nothing of it can delay or lose a release:**

| New | Called on | Why the release is safe |
|---|---|---|
| `_FirstRelease.release_all` | every thread that releases: `stop-control` (`stop_now`), `route-stop-guard`, `farm-release`, route-run (after an uncertain send, at the walk's end, in the cleanup) | before the link's call stand only two attribute reads, which wait for nothing and cannot raise. After it, the answer goes back unchanged whatever `_keep` does |
| `_FirstRelease._lock` | the same, only after the link has answered | held for one comparison; never while the link is called, so a release that hangs holds up no other one |
| `_FirstRelease.play` | route-run | hands on; nothing added |
| `RunParts.trigger`, `RunParts.released` | route-run, in the cleanup, after the session's own `release_all` | too late to matter to a release |
| the step that writes the record (§2.3) | route-run, in the cleanup, right after the session's own `release_all` | the keys are up; `run_cleanup` logs an exception and goes on |

The line "Focus the game window. Starting in 0 s." is left out when `gate_sends` is set and the countdown is 0 s, because the bot brings the game to the front itself; "Bringing the game to the front. F12 stops." takes its place.

### 2.2 Events

| Kind | Posted by, when | `text` | `data` |
|---|---|---|---|
| `farm` | the engine's `on_status`, at most every 0.5 s, and once after `ready()` | `""` | `FarmStatus` |
| `rune` | `FarmExtras`, when a `FarmStatus` shows a new `rune.rune` or more `rune.visits` than the one before | "Rune 3 is on the map." / "Rune 3 solved." / "Rune 3 not solved yet, 2 tries so far." ("1 try"); never the outcome's code word, which stays in `data` (B7) | `RuneView` |
| `ended` | the session, as today | `reason/source` as today | the `StopReport` that ended the run, else `None` (change S3) |
| `status` | `FarmExtras`, first thing in `ready()` | "Starting: Helix checks the game picture and brings the game to the front. Leave the mouse and the keyboard alone." With `focus = "manual"`, where Helix brings nothing to the front: "Starting: Helix checks the game picture. Leave the mouse and the keyboard alone." (B7; the tab goes by the word `Starting`) | |
| `warning` | `FarmExtras`, once, when the rune watch has stopped working (§2.3) | "Helix cannot look for runes in this run, so it will not solve any." (B7 §2.7) | |

`ended` is posted by `RunSession.run()` after `_run()` has finished its cleanup, so after `RunExtras.ended()` has returned: the needs-a-look file and `farm_summary.json` are final when the app reads them (B7, accepted; true today by the place of the `finally`, F1 pins it with a test).

All on route-run. A receiver that raises there would stop the run, so `FarmExtras` wraps its own four in `suppress(Exception)` with one log line.

### 2.3 `FarmExtras`: state and what each method does

```python
class Phase(Enum): NEW; READY; WALK; BODY; OVER       # written on route-run only
class FarmExtras:                                     # one per run; implements RunExtras
    def __init__(self, cfg: FarmConfig) -> None       # FarmConfig: frozen; settings, profile, kit, data: ClassData, moves, shared, layout, rune | None, safety, log: FarmLog, plan | None, measurement | None, parts: FarmParts, on_event, say, seed; as built it, FarmSettings, FarmParts and MeasureParts live in extras.py and there is no Phase
    def bind(self, stop: Callable[[str], None]) -> None    # RunSession.stop; make_farm_session calls it beside SafetyMonitor.bind
```

| Method (caller's order) | Does | Failure |
|---|---|---|
| `prepare()` | 1. `refuse_start(unattended=, looked_at=, state_dir=, idle=parts.idle_seconds or the real one)`; it also refuses an unattended start until all five parts of the proofs are in `state_dir` and those of `title` and `person` were made with the code that is starting (B6b 2.3). 2. `RunePolicy(**profile.rune)`: a wrong name (`TypeError`) and a wrong number (`ValueError`) → `Failure` with the text of the exception (B5b W2). 3. `rune.prepare()`. 4. `mark_running(str(out.resolve()), state_dir)`, last, so an earlier refusal leaves no file. | exit 5 |
| `move_keys()` | `profile.move_keys` | |
| `open(out)` | `log.open(out)`, `rune.open(out)` | exit 2 |
| `between_moves`, `next_rotation` (properties) | give `FarmExtras`' own bound methods: engine there → hand over; none → `NOTHING` / `GO_ON`. `between_moves` first looks at the rune watch (below) | |
| `attach(parts)` | keep the parts; `safety.use_clock(parts.clock.now_ns)`; build `WatchRules`, `HudWatch`, `PictureRecorder(hud, out / "pictures", say)`, `HumanInputWatch(safety, log=parts.log)`, the player `Watcher`, `FocusKeeper(layer, hud, rules, positions, stop.is_set, board_events=human.board_events, clock=parts.clock, log=parts.log)` (so `human` is made before it), `ReleaseGuard(layer.release_all, lambda text: parts.log(text, True))`; `rune.attach(parts)`. Starts nothing | a raise is a wiring fault and leaves the run as a crash, before F12 is on and before any key |
| `session_keys()` | the rune's keys and one key `farm` (B9 S2, accepted): `class_key`, `profile` (the file as read), `farm_file`, `farm_file_sha256`, `solve_runes` (as it counts in this run), `after_rune_wait_s`, `unattended`, `focus` (as it counts in this run), `watched` (the opposite of `unattended`), `measurement` (S8; `null` without a plan), `kit`: per id `kind`, `key`, `lock_ms`, `lock_measured` (= `skill.skill.lock_ms is not None`), `cooldown_s`, `duration_s`, `needs`, with the final values of `ActiveSkill` | never raises |
| `before_countdown()` | `rune.before_countdown()`, then `hud.start()`, `recorder.start()`, `human.start()`, `players.start()`, each in its own `try`. A `Failure` of `human.start()` needs nothing from us (it holds `WATCH_DEAD` itself, B6b). A `Failure` or exception of hud or players, or an exception of human → `rules.on_watch_error(<watch>, text)`, so `arm()` refuses in step 11c with 29. A recorder that does not start is one log line. A `rune.before_countdown()` that raises is kept as the rune watch's fault (below) | none |
| `ready()` | §2.4 | its `StopReport` |
| `body()` | `None`, or with a plan a function that runs `plan(MeasureParts(parts, kit, hud, log, engine.before_key, self.link_failed))` inside the release guard. Last field of `MeasureParts`: `link_failed: Callable[[str], None]   # the board refused three keys in a row or the link is gone: ends the run with 1, link_down; then return at once` (B9 S10) | |
| `between_legs(ev)` | the look at the rune watch (below), then `engine.between_legs(ev)` | |
| `on_stop()` | `_stop.set()`; `guard.stop()`; `rune.on_stop()` (last: when it raises, the keys are being let go already). Nothing else: it must not stop `HudWatch`, which the final look needs | |
| `after_walk()` | `safety.disarm()`; the last look at the rune watch, without the event; `rune.after_walk()`; phase `OVER` | never raises |
| `end_reason(summary)` | `rune.end_reason(summary)` or `None` without a rune object | |
| `stop_report(source)` | `None` source → `None`. `"link_down"` with `_link_text` set → `StopReport(1, "link_down", text)`. `safety.first()` when its reason equals the source. Else `None`. Keeps the `detail` it gave for `ended` | never raises |
| `stop_keys()` | the rune's | |
| `cleanup(phase)` | `after_keys`: `("release record", self._write_release)` first, then the rune's steps; `after_logs`: the rune's. A raise of the rune's `cleanup` is one log line, so our own step is never lost with it | |
| `ended(code, reason, source)` | §2.6 | never raises an `Exception` |

`link_failed(text)` (for the engine and for a measurement plan; route-run) = `self._link_text = text; self._stop_run("link_down")`. If F12 came first, the source is `hotkey` and the text is not used: right, because the first trigger wins.

**The release record** (`ReleaseRecord`, B6b's change 10, with B9 S11). `_write_release` runs on route-run as the first step after the session's own `release_all`, so when all keys are up, and never in `on_stop` (after a lost link that is the last tap of the repair, B4 2.7a, which runs between the two; no record while a key may still be down):

```python
def _write_release(self) -> None:
    if not self._reached_ready or self._parts is None: return     # before ready() no key can be down
    (trigger_ns, source), report = self._parts.trigger(), self._parts.released()
    if trigger_ns is None or source is None or report is None: return     # no stop, or the board never confirmed
    self._write(ReleaseRecord(report.done_ns, -1, -1, None, source, trigger_ns, report.done_ns, (report.done_ns - trigger_ns) / 1e6))
```

Fields: `t_ns = done_ns`, `lap = leg = -1`, `pos = None`, then `source`, `trigger_ns`, `done_ns`, `after_ms`. `_write` = `log.write` with one console line for the first `Failure` of the run. No record after a stop is what B9's check `keys_released` reads as "the board never confirmed".

**The look at the rune watch.** Today's `RuneWatch` can stop working in two ways without a word in any file: its thread ends when its own error line cannot be printed, or its thread lives and every look fails (both seen in a run: the one line is printed once, `latest()` stays as it was). Then nobody looks for runes, and the log would call "no rune seen" good. So `RuneRunExtras.watch_fault() -> str | None` (S14) answers with a sentence once the watch has stopped working, and stays with it for the run; it costs a few attribute reads. `FarmExtras` asks it on route-run in `between_moves`, `between_legs` and `after_walk`. The first sentence, or the text kept in `before_countdown`, gives, once per run and in this order: `RuneWatchRecord(now, -1, -1, None, reason=<sentence>)` in `farm.jsonl` (kind `runewatch`); the console line "the rune watch stopped working: <sentence>; farming goes on without runes"; the `warning` event. From then on `view()` is empty (S14), so the engine starts no visit; a visit that is under way ends by its own limits. None of it is on the stop path. Without a rune object nothing is asked.

**`ReleaseGuard`** covers the two phases in which route-run sends keys while the session has not handed a walker over: `ready()` and `body()`. All releases run on its own thread, so `on_stop` never waits for a BLE answer (up to 0.8 s) and `walker.stop_now` comes at once.

```python
class ReleaseGuard:
    def __init__(self, release: Callable[[], object], log: Callable[[str], None], period_s: float = 0.05) -> None:
        self._release, self._log, self._period_s = release, log, period_s
        self._lock = threading.Lock(); self._stopped = False
        self._done: threading.Event | None = None; self._thread: threading.Thread | None = None    # _done is set = a phase is open
    def __enter__(self) -> None:                     # route-run
        with self._lock:
            done = threading.Event()                 # a new one per phase: a cleared old one could wake a thread of the phase before
            if self._stopped: self._begin(done)
            self._done = done                        # last: a start that raised leaves no open phase behind
    def stop(self) -> None:                          # any thread, returns at once, may be called often
        with self._lock:
            self._stopped = True
            if self._done is not None: self._begin(self._done)
    def __exit__(self, *exc: object) -> None:        # route-run
        with self._lock:
            done, thread = self._done, self._thread; self._done = self._thread = None
        if done is not None: done.set()
        if thread is not None: thread.join(1.0)      # 0.8 s is the longest release; the cleanup's release_all follows in any case
    def _begin(self, done: threading.Event) -> None: # under the lock
        if self._thread is None:
            thread = threading.Thread(target=self._loop, args=(done,), name="farm-release", daemon=True); thread.start()
            self._thread = thread                    # only a thread that runs: a start that raised is tried again at the next stop
    def _loop(self, done: threading.Event) -> None:
        said = ""
        while True:
            try: self._release()
            except Exception as exc:
                text = f"releasing the keys failed: {type(exc).__name__}: {exc}"
                if text != said:                     # an equal text once, not 20 lines a second
                    said = text
                    with contextlib.suppress(Exception): self._log(text)    # a log that raises must not end the releases
            if done.wait(self._period_s): return
```

Both `gate_sends` and the guard are needed (the review of B4 confirms the guard). The gate alone leaves a window of microseconds between its question and `play`; the guard alone lets a key go down for up to 0.05 + 0.1 s after the reaction wait.
Between the end of `ready()` and `_hand_over` nobody sends, so no guard runs there; `_hand_over` stops a walker whose stop came in that gap (exists).

### 2.4 `ready()`

```
self._phase = READY
with guard:
    checked = run_start_checks(StartParts(run=parts, farm_file, kit, hud, safety, focus, focus_mode=profile.focus, class_key, moves,
                                          measuring=plan is not None, unattended, stopped=_stop.is_set,
                                          idle_seconds=FarmParts' or the real one, needs_mp=data.mp and profile.mp_key is not None))      # steps a to e; the first key goes out in e
    Failure -> remember its detail, return it
    for line in farm_notes(plan, rg, kit): say(line)
    engine = FarmEngine.make(EngineParts(..., measuring=plan is not None))      # measuring: forgotten, no potion is ever drunk in a plan
    Failure(text) -> StopReport(5, "farm_file", text)
    rune.farm_hooks(RuneHooks(...B2a §1.3 point 3, may_press with now_ns=clock.now_ns))
    self._engine = engine;  on_status(engine.status())
```
- `self._reached_ready = True` is the first statement, before anything can fail: from here on the final look counts (§4.6, condition 2). The `status` event of §2.2 is the second.
- The engine is made after the first key, because only `run_start_checks` gives the plan. What went out by then is Alt+Tab and the focus proof; a `Failure` ends with 5, `farm_file`.
- Start lines, before the checks: one per `kit.left_out`; "Helix does not drink HP potions: no key in the profile" (the same for MP when the class has MP); each `moves.game_settings`. The lock-time lines come from `FarmEngine.make`.
- `EngineParts.rng` = `np.random.default_rng([seed, 0xFA12])`; the seed is `RunParts.config`'s run seed when it was given in the settings, else drawn by `make_farm_session` and passed to both. So the walker's two streams do not move.
- `rune = None` when `profile.solve_runes` is False or the run has a plan (B9 S7, accepted: `solve_runes` counts as False there): no icon, models, watch, visits; the engine's row 3 is off.

### 2.5 `make_farm_session`

In this order; every step may answer `Failure[str]`, nothing is started and no file written:
1. `load_profile(settings.profile)`; `data = CLASS_TABLE[profile.class_key]`; `moves_for(data, profile.level, profile.move_numbers)`; `kit_for(data.kit, profile)`.
2. `settings.farm_file.resolve() == farm_path_for(settings.map_csv, profile.class_key).resolve()`, else "the farm file of this map and class is <path>". Reason: `load_farm_file` finds its CSV beside itself (B8), so another folder or stem would check another map than the one she walks. Then `read_farm_file` for the plan's portals, which go into `RunSession(portals=)` (outline spec, "Portals"); a farm file that is missing or unreadable is refused here already.
3. `runtime.check_out(settings.out, session.OUT_FILES + (ATTEMPTS_FILE, "farm.jsonl", "farm_summary.json"))`.
4. Layout. 5. `capture_running=False` → `shared.screen_period_s = SCREEN_PERIOD_S`. Then, in both cases, `shared.screen_period_s is None` → "the picture of the whole game is switched off, so a farm run cannot start" (C4). In the simulator the holder sets 0.2.
6. `FarmLog()`, `SafetyMonitor(log, state_dir)`, the rune object: `None` without runes and with a plan; else `(parts.rune or farm_rune_extras)(trips)` with `trips = settings.out / "runes"`. `farm_rune_extras` is imported from `src.rune_solver.run` inside the function, and only when runes are on and `parts.rune` is `None`, because the import loads the solver (B5b W3). Until B5b's V4 it is F1's stub, which raises `NotImplementedError`; that becomes `Failure("this version cannot solve runes yet; set solve_runes to false in the profile")`, exit 5 before anything starts. So farming without runes can be built and tried first, and a run with runes switched on never farms on silently without them. V4 takes this catch out with the stub. The pictures of a run lie with the run, and step 3 has already refused a folder that holds an earlier one. A plan's `out` may lie anywhere `check_out` allows, so also in `data/farm/measure/`. `capture_running=True` → `rune.use_running_capture()`.
7. `RunSettings(map_csv, character=class_key, laps, minutes = settings.minutes or profile.minutes, countdown_s = 0 when profile.focus == "auto" else settings.countdown_s, seed, out)`.
   `FarmSettings` gets the last field `count_party: bool = True` (B7, accepted; H124); it goes into `RunSettings.count_party` (so into `session.json`) and into the player `Watcher`.
8. `RunSession(run_settings, shared, on_event=, log=, extras=extras, moves=moves, gate_sends=True, start_capture=<below>, make_watcher=None, **session_args)`. An unattended run with neither a limit nor an attack is refused before this: the engine's `NO_EXP` is off without an attack, so nothing would end it. So are minutes that are not above 0 or above what a `Timer` can count (49 days), NaN too: with them there would be no time limit.
9. `safety.bind(session.stop)`, `extras.bind(session.stop)`.

`start_capture`: `None` when the capture runs; else `rune.start_capture`, or `runtime.start_capture` without a rune object. `session_args` is open for every other keyword of `RunSession`: the app passes `may_walk` and `sigint=False` (B7, accepted), the command line `sigint=True`, the simulator the seams of §2.8. One that names `start_capture`, `extras`, `moves`, `gate_sends` or `make_watcher` is a `TypeError` of Python's own (given twice): no check of ours.

### 2.6 `ended()` and what is stopped when

`runtime.run_cleanup` with these steps, so one that fails does not stop the next, and a `KeyboardInterrupt` is held to the end:

| Step | Note |
|---|---|
| `safety.disarm()` | again; a run that ended in `ready()` never reached `after_walk` |
| `close_run(code, reason, source, detail=self._detail, reached_ready=, hud=, run_folder=out, state_dir=, now_ns=now_ns)` | `now_ns` = the run's clock after `attach`, else `time.perf_counter_ns` (B6b's default): a run that ends before `attach` (3 no picture, 4 no board) has no clock yet, and an `AttributeError` here would leave the file "running" and refuse the next unattended start, although code 4 may restart. Before `attach` there is no `hud` either: `reached_ready` is False then and `close_run` must not touch it (S2) |
| `recorder.stop()` | after the look, so its 2 s are on disk; it completes `pictures/session.json` |
| `log.close(StopReport(code, reason or "", detail))` | B9 S3, accepted: after `close_run`, before the watches stop. After an exception it gets `StopReport(7, "", detail)`; `None` is never needed here, because `ended` always knows a code. A `SafetyRecord` that a watch writes later is refused by `FarmLog`, and `SafetyMonitor` ignores that; the monitor is disarmed, so nothing is lost that ended the run |
| `human.stop()`, `players.close()`, `hud.stop()` | only what was started |

The `ended` event comes after all of it (§2.2), so the app finds both files final.
`rune-watch` has ended before, in `after_keys`. Total: 2 s look, up to 3 s sound, up to 1 s per join.

### 2.7 Threads, stop paths, missing inputs

Which thread may touch what: `_stop`, `ReleaseGuard`, `SafetyMonitor` any; everything else in `FarmExtras` route-run, the two new records too; `_FirstRelease` any (§2.1). `on_error` of `HudWatch` and `Watcher` come from their threads and only call `rules.on_watch_error` or `say`. `Watcher.on_error(reason, stopped=False)` is one log line.
No lock is held while calling `session.stop`: `ReleaseGuard._lock` is taken inside `on_stop`, which may run under `RunSession._stop_lock`; the guard calls nothing of the session, so the order is always session → guard.

| A stop comes | Path | Last key up | Exit |
|---|---|---|---|
| before `StopControl.start` | cancel flag, next check of `_run`; no key was sent | | 0 `cancelled`; an agent's or person's source |
| in the countdown | loop leaves | | 0 `cancelled` or the cause |
| in `ready()` (Alt+Tab, proof) | gate + guard; every wait looks at `_stop` | 0.1 s, 0.8 s when the write hangs | the trigger's, not the check's |
| between `ready()` and the walk | `_hand_over` | none was down | as the walk |
| in the walk, a cast, a rune visit | gate, `walker.stop_now` and its guard, `rune.on_stop` | B2a §2.8 | cause or 0 `stopped` |
| in a measurement plan | gate + guard; `before_key` gives False | as `ready()` | cause or 0 `stopped` |
| during cleanup | only logged (disarmed) | none was down | unchanged; an earlier mapping stays |

| Missing | Effect |
|---|---|
| no `HudState` ever | step 11b ends the start with 28 after 5 s; no key |
| a watch that never beats | `arm()` → 29; no key |
| rune icon or models do not load; a wrong name or number under `rune` in the profile | exit 5 before capture (as the rune run) |
| the rune watch stops working in the run, or does not start | farming goes on without runes; one `runewatch` line, one console line, one `warning` (§2.3); B9 calls both rune checks unknown |
| the board confirms no release after a stop | no `release` line; B9's `keys_released` is `bad` |
| the link is lost while keys may be down | the cleanup step `link repair` (B4 2.7a) connects once more and taps each once: `release` line with the last tap's time, `link_repair` in `stop.json`. Board gone for good or a further stop: no `release` line, and `detail` and the note tell Hong which keys to press once |
| `farm.jsonl` cannot be written | one line, the run goes on; `open` failing at the start is exit 2 |
| `needs_look.json` cannot be written | `mark_running` fails: exit 5. At the end: the file stays "running" and blocks |

**Command line.** `python -m src.farm.run --map <csv> --profile <file> [--laps N] [--minutes M] [--seed S] [--out DIR] (--looked-at <time.time() value> | --watched)`: exactly one of the two. `--looked-at` → `unattended=True`; `--watched` (PATH293-D1: a person sits at the PC and watches the run until it ends) → `unattended=False`, `looked_at=None`, so exactly the start checks of an attended run (B6b 2.3, 2.4) and every watch as always, and `focus="manual"` whatever the profile says: the person clicks the game during the countdown, no Alt+Tab goes out, one printed line says so. The help text of `--watched` ends with (ADJ294, H249): "You watch this run from the PC. Helix knows the game's bot test (Lie Detector) only from two pictures of other players. If yours looks different, Helix may not notice it and goes on pressing keys. If you see such a window, press F12." `SharedFrame()`, `capture_running=False`, `sigint=True`, `log` = the session's print. Usage 2, not elevated 11 (as `walk.py`), `Failure` of `make_farm_session` 5 with one `error:` line, an exception that leaves the run 7. Default `out`: `data/farm/runs/<UTC stamp>` in the main checkout (`STATE_DIR / "runs"`).

### 2.8 The farm simulator (`src/farm/sim/`)

A whole `RunSession` from `make_farm_session` on virtual time, no board, no key, no window. It proves logic, not farming speed. Everything happens on route-run, so a run with one seed gives the same `farm.jsonl` every time.

| Part | What it is |
|---|---|
| `FarmClock(SimClock)` | `every(period_ns, fn)`, `at(t_ns, fn)`, `cancel(fn)`. `advance(ns)` walks through the due events in order of time: sets the clock to the event's time, calls it, goes on to the target. An event may not advance the clock (`RuntimeError`), else it would nest |
| `FarmLink(SimLink)` | adds `connect`, `close`; built with `keys=profile.move_keys, on_other=world.on_keys`. A schedule sent before `lock_until` is lost: `world.nothing`, counted in `lost`. A `release_all` during its `advance` gives `Failure(ABORTED)`, as the board does. Keeps `(t_ns, keys)` of each schedule, for "no key after the stop" (one exception, by name: the taps that stop.json's `link_repair` lists, B4 2.7a; `connect` after a lost link brings the board back), and counts the steps it played, for `SimHuman` |
| `FarmWorld` | wraps `SimWorld`; keeps the time of the first move of 3 px or more and the refills. **Monsters:** `spawn_points` of every stop spread evenly over the box ahead of its `face` (RIGHT when `None`), all alive again at each multiple of 7.56 s (R1b §1b). **Cast:** key → `ActiveKit` row; box = its `reach`, when `None` 100 game px ahead (B2a), divided by the plan's `game_px_per_minimap_px`, 16 when `None` [first value, simulator only]; every living monster in it dies and gives `exp_per_kill`. A cast during its cooldown, or without its `needs`, is `wasted`. `lock_until = done + lock_ms`. **Facing:** last LEFT or RIGHT of any schedule. **HP and MP:** script gives hits per second and cost per cast; a potion adds 0.4 after 0.5 s. **Level-up** when `exp` passes 1 |
| `SimHud` | stands for `HudWatch` (same arguments). `start()` keeps the thread's id and registers `every(0.2 s)`: build a `HudState` from world and script, `on_state`, `beat` |
| `SimPlayers`, `SimHuman` | beat every 0.5 s; a script line makes "joined" or `report(HUMAN_INPUT)`. `SimHuman.board_events()` = the steps `FarmLink` has played so far; without it the real `FocusKeeper` ends every start as `DEAF` (29) |
| focus | By default the **real** `FocusKeeper`: `SimHud` shows an active title bar from the start, so it sends no Alt+Tab, only its proof (walks Right and Left), which `SimLink` plays. `SimFocus` is only for scripts that need an Alt+Tab pass or a refusal: `bring_to_front(mode)`; `auto`: `focus_pass(True)`, 1 s, title bar active, `focus_pass(False)`, `Success`; `manual`: title bar not active → `Failure`, else `focus_pass(False)`, `Success`. Without that last call `FOCUS_LOST` would stay off for the whole run |
| `SimRune` | stands for `RuneRunExtras`: `view()` from the script (appears at t), `visit()` takes `trip_s`, calls `hooks.idle(False)` once a second and `hooks.idle(True)` before the key, asks `hooks.may_press`, answers the scripted `TripResult`; `walk_to_stop` puts her at the stop after 2 s; `watch_fault()` gives the script's sentence from its time on, and `view()` is empty from then |
| `SyncStop(runtime.StopControl)` | no hotkey hook; the first `trigger` calls `on_stop` on the caller's thread. With the real worker thread, virtual seconds pass before it wakes, and keys after a stop would be counted that no real run sends. The first `trigger` also replaces `trigger_ns` by the simulated clock's time before it calls `on_stop`: `StopControl.trigger` always takes the real clock, so the release record would mix two clocks and one seed would not give one log |

**`wait_newer` is the trap.** On route-run it must advance the clock to the next picture or to the time-out, else a hold never ends. From any other thread (`PictureRecorder` waits on it in its loop) it must **never** touch the clock: it waits 0.05 s of real time and answers `None`. So it compares `threading.get_ident()` with the id kept in `start()`. Without that the recorder's thread moves virtual time under the walker.

**Handed in:** `FarmParts(hud, players, human, focus, rune, idle_seconds, state_dir=<tmp>)`, and as `session_args` `make_link`, `make_clock`, `make_stop`, `make_positions` (`SimPositionSource`), `wait_first_frame` (`Success`), `sleep=clock.sleep`, `use_stimulus=False`. The holder is a `SharedFrame` with a blank minimap picture and `screen_period_s = 0.2`; `capture_running=True`.
**Unattended runs in a test:** the fixture in `tests/farm/` calls B6b's `write_proof(name, part, {}, state_dir, made_with=proof_sum(part))` once for each of `("m1", "windows")`, `("m1", "person")`, `("m2", "pass")`, `("m2", "title")`, `("link_loss", "link_loss")`, else every one of them ends with exit 5. `src/farm/sim/` itself never calls it (a test of B6b scans for that).
**Time limit:** the session's timer is a `threading.Timer` in real time, so `FarmSettings.minutes` stays `None` and the script says `at(minutes, session.stop("timer"))`.

**Command:** `python -m src.farm.sim.run --map <csv> --profile <file> --minutes 30 --seed 1 [--script <name>]`; prints one line per check (PASS, FAIL, or "not asked" for d), exit 0 or 1; `unattended=False`.

`judge.py`, pure, over `farm.jsonl`, `legs.jsonl`, `stop.json`, the farm plan and the world's counters, checks what B2a §4 asks. 0 to d judge the ordinary run (no script), e and f their own scripts. **A check that finds nothing to count is FAIL, never PASS**, because an engine that casts nothing meets "0 casts too early" as well:

| Check | Bar |
|---|---|
| 0. she farmed | the run lasted its full minutes and ended with exit 0, `stopped`, source `timer`; attacks at stops ≥ 90 % of the sum of `attacks` over all reached stops whose turn had no rune visit; every KEEP_UP of the kit that is not `placed` without a place was cast for the first time within 30 s after the first proved move; every ATTACK with a cooldown whose `needs` can be met was cast at least once per 2 × its cooldown on average; `exp` rose |
| a. casts landed | 0 casts start before the lock before them ended; at least 90 % of the row 5 casts at stops meet a spawn point |
| b. summons kept up | each KEEP_UP is out at least 95 % of `duration / max(cooldown, duration)` of the time after the first cast (Oni at least 0.87) |
| c. nothing wasted | 0 casts during a cooldown or without `needs` |
| d. waves | only on a map whose laps take less than 7.56 s: every refill but one, in a long run but 1 in 100, is met by an attack at one stop or more before the next one (the one: a turn that is an arrow key of its own walks her 1 to 2 px, past the only simulated spawn point of a stop, B2b-F7R). On a longer lap (13.6 s on the first map, B8) the line says "not asked: laps of 13.6 s" and is neither PASS nor FAIL; F6 has a small map of two near stops for which it is asked |
| e. ends | one script per cause and per other end of B2a §2.9: exit code, `stop.json`, needs-a-look file; 0 schedules that start after the stop; one `release` line with the right source and `after_ms` of 0 or more when a trigger ended the run after `ready()` began, else none |
| f. order | potion before rune before cast at one decision point where all three are due; a rune at least one whole round after the last visit |

As built (F5, F6): a picture's state reaches the farm 60 ms after the picture; `SimPlayers` says "joined" only after the player was seen for 2 s, so that stop comes 2 to 2.5 s after `other_player = True`. Check a leaves out the stops whose `face` is `None`; check e counts a schedule with `sent_ns >= trigger_ns`. `SimLink` cannot play Alt+Tab, so the script `no_focus` uses `focus="manual"`. The command has `--terrain` and `--out` too. Check 0 also fails when more than 60 s [first value] lie between two reached stops, before the first or after the last one (`LONGEST_LEG_S`; the longest in 72 runs of 30 minutes on three maps, knockbacks included, was 12.8 s [M, MERGE11]): a leg that never ends shows in nothing else when the class only walks. Check e also asks when the stop came, in seconds after the event at 60 s (`End.between_s`): `died` and `human_input` 0 to 1, `focus_lost` 0 to 1.5, `unknown_window` 0 to 2, `other_player` 0 to 3, `watch_dead` 0 to 4, `supplies` 0 to 10, `hud_unreadable` and `no_picture` 9 to 11 (at 12 the engine's own limit gives the same exit code), `no_exp` 100 to 125; the other scripts have no such window. Check a is "not asked" when no stop of the farm file has a `face`. In `link_down` the engine or the walker finds the dead board first, and only the engine writes a `release` line, so check e takes the line or none (`End.or_no_line`); without a stop it asks that no key goes out after the last leg. `order` strikes when she has arrived at the stop as the walker counts it (`arrive_px`), and the simulated HUD shows the low HP at once (`SimHud.show_now`): 3 px beside the stop she has a step to go and rightly drinks before it. Green on seeds 1 to 60 (`order`) and 1 to 10 (`link_down`) [M, MERGE12].

It cannot show: real locks, reaches, EXP, picture reading, Alt+Tab. Those are M1, M2, M6, M7, M9 to M12.

### 2.9 Import contracts

The table of §2.5 is the text. How it is built:
- `forbidden` contracts, one block each, names as in the table: `j screen is a leaf`, `k profile is low`, `l farm not gui/main/vision`, `m vision reaches only screen.types`, `n route not screen`, `o rune_solver not screen/watch`, `p gui reaches farm only through four modules`. `l`, `n`, `o`, `p` have `allow_indirect_imports = true`; `l` has `ignore_imports = ["src.farm.plan -> src.controller.node"]`. `l` has no `unmatched_ignore_imports_alerting`: B8's `plan.py` with the ignored import is in, and if that import ever goes, `lint-imports` ends with an error.
- `a`, `b`, `c` get the four new packages, `g` and `h` get `src.farm` and `src.profile`, "route_view boundaries" gets all four, and "route_view is a leaf" gets all four as sources. `i watch is low` exists on `p2-bot` and gets `src.classes`, `src.farm`, `src.screen`, `src.profile`.
- `lint-imports` fails on a contract that names a module that does not exist. So each entry comes with its module: B1a adds `j` and `m`, B3 `k`, F2 the rest. Contracts `k` (`src.input`) and `p` list modules one by one: a new module in `src/input/` or `src/farm/` must be added there, and `tests/test_farm_import_lists.py` compares both lists with the folders. `m` forbids `src.screen` whole with two exceptions, so it needs no list.

### 2.10 Another class

The Hero of §4.12: a row in `CLASS_TABLE`, a kit, a profile, a farm file. `FarmExtras` reads `data.mp`, `moves.game_settings`, `profile.move_keys` and `class_key`, and nothing that is Kanna's. In the simulator his air jump raises `UnknownMove` until B10 builds the kind, so F6 runs a class that only walks and drops, with an invented kit, through 10 simulated minutes. The grep test of B2a (E4) covers `extras.py`, `session.py`, `run.py` and `sim/`.

### 2.11 Prototype of the session's control flow (run)

The diff below holds `ready`, `body`, `stop_report`, `ended`, `detail`, `ended`'s data and the place of `_may_walk`. **Not in it**, because their parts are not on `p2-bot` yet: `move_keys`, `between_moves`, `next_rotation`, `gate_sends`, `use_stimulus`, `_FirstRelease` with `RunParts.trigger` and `.released`, `CLASS_TABLE` in `_run`, the `stop` key. The build unit adds docstrings and those.

| Run | Result (pytest's own last line) |
|---|---|
| `test_session.py`, `test_session_watch.py`, `test_rune_run.py`, `test_walk_cli.py` with the diff and four trivial members in `RuneRunExtras` and `FakeExtras`, `-m "not slow"` | 1 failed, 400 passed, 2 deselected in 26.98s. The one failure is `test_extras_calls_come_in_order_on_a_full_run`, which pins the list of calls and cleanup steps: `AssertionError: assert [['release_al...eg_log', ...]] == [['release_al...eg_log', ...]]`. F1 looks at it first |
| new tests of the prototype: refused start, trigger or F12 during `ready()`, cause over a crash, four ends of `body()`, early return, exception, refused `prepare()`, and `ReleaseGuard` taken from §2.3 | 12 passed, 150 deselected in 4.38s |

```diff
--- a/src/route/session.py
+++ b/src/route/session.py
@@ -284,2 +284,11 @@
 
+@dataclass(frozen=True)
+class StopReport:
+    """Why extras ended the run: `reason` goes into stop.json, `detail` is the sentence for the user (H151)."""
+
+    code: int
+    reason: str
+    detail: str
+
+
 class RunExtras(Protocol):
@@ -326,2 +335,10 @@
 
+    def ready(self) -> Result[None, StopReport]: ...
+
+    def body(self) -> Callable[[], None] | None: ...
+
+    def stop_report(self, trigger_source: str | None) -> StopReport | None: ...
+
+    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None: ...
+
     def stop_keys(self) -> dict:
@@ -354,2 +371,3 @@
     code: int | None = None
+    data: object | None = None
 
@@ -637,2 +655,3 @@
         self._warned: set[str] = set()
+        self._report: StopReport | None = None
 
@@ -804,3 +823,3 @@
         finally:
-            self._on_event(RunEvent("ended", text, code=code))
+            self._on_event(RunEvent("ended", text, code=code, data=self._report))
 
@@ -818,2 +837,6 @@
 
+    @staticmethod
+    def _report_payload(report: StopReport, error: str | None = None) -> dict:
+        return {"reason": report.reason, "detail": report.detail, **({} if error is None else {"error": error})}
+
     def _run(self) -> int:
@@ -830,2 +853,4 @@
         run_log: tuple[StepLog, Clock] | None = None  # the step log and its clock, once step 1 started it
+        prepared_ok = False
+        result = 0  # the code of an early return, for `extras.ended`
         raised = False  # an exception is leaving run() (not one its caller is handling: sys.exc_info() would see that)
@@ -855,2 +880,3 @@
                     return 5
+                prepared_ok = True
             if self._flagged():
@@ -864,2 +890,3 @@
                 self._log(f"error: {runtime.CAPTURE_GAVE_UP_TEXT}", True)
+                result = 3
                 return 3
@@ -867,2 +894,3 @@
                 self._log(f"error: no first frame: {first.failure()}", True)
+                result = 3
                 return 3
@@ -876,2 +904,3 @@
                 self._log(f"error: character not found on the minimap: {found.failure()}", True)
+                result = 3
                 return 3
@@ -888,2 +917,3 @@
                 self._log(f"error: connect failed: {connect.failure()}", True)
+                result = 4
                 return 4
@@ -897,2 +927,3 @@
                 self._log(f"error: {opened.failure()}", True)
+                result = 2
                 return 2
@@ -903,2 +934,3 @@
                     self._log(f"error: {ready.failure()}", True)
+                    result = 2
                     return 2
@@ -940,2 +972,3 @@
                 self._log(f"stop control failed: {started.failure()}", True)
+                result = 9
                 return 9
@@ -988,2 +1021,10 @@
                     break
+            if extras is not None and stop.trigger_source is None and not self._stop_asked_now():
+                answer = extras.ready()
+                # the source first, the answer second: a trigger wins over a refused check (B6a R6)
+                if self._stop_stamp(stop)[1] is None and not self._stop_asked_now() and not is_successful(answer):
+                    self._report = answer.failure()
+                    stop_payload = self._report_payload(self._report)
+                    code = self._report.code
+                    return code
             if stop.trigger_source is None and self._may_walk is not None and not self._may_walk():
@@ -993,2 +1034,7 @@
             if stop.trigger_source is not None or self._stop_asked_now():
+                self._report = None if extras is None else extras.stop_report(self._stop_stamp(stop)[1])
+                if self._report is not None:
+                    stop_payload = self._report_payload(self._report)
+                    code = self._report.code
+                    return code
                 stop_payload = {"reason": "cancelled"}  # stopped before the walk: no recorder, timer or walk
@@ -1017,5 +1063,11 @@
             summary: RunSummary | None = None
-            self._hand_over(walker)  # last, so an exception before walker.run() leaves no stop guard behind
+            body = None if extras is None else extras.body()
+            if body is None:
+                self._hand_over(walker)  # last, so an exception before walker.run() leaves no stop guard behind
             try:
-                ran = walker.run()
+                if body is not None:
+                    body()  # a measurement plan; the walker is not handed over: its guard ends only with walker.run()
+                    ran = None
+                else:
+                    ran = walker.run()
             except Exception as exc:
@@ -1025,3 +1077,5 @@
             else:
-                if is_successful(ran):
+                if ran is None:
+                    pass
+                elif is_successful(ran):
                     summary = ran.unwrap()
@@ -1036,4 +1090,11 @@
             end = extras.end_reason(summary) if extras is not None and summary is not None else None
-            if error is not None:
+            source = self._stop_stamp(stop)[1]  # read once: a cause that comes later changes nothing
+            self._report = None if extras is None else extras.stop_report(source)
+            if self._report is not None:
+                stop_payload = self._report_payload(self._report, error)
+                code = self._report.code
+            elif error is not None:
                 stop_payload = {"reason": "error", "error": error}
+            elif body is not None:
+                stop_payload = {"reason": "plan_done" if source is None else "stopped"}
             elif summary is not None and (summary.reason == "link_down" or end == "link_down"):
@@ -1110,2 +1171,4 @@
                     self._log(f"stopped: {payload['reason']}" + (f" ({source})" if source is not None else ""), False)
+                    if payload.get("detail"):
+                        self._log(payload["detail"], True)
                 steps.append(("stop.json", write_stop))
@@ -1124,2 +1187,11 @@
                 steps.append(("link.close", link.close))
+            if self._extras is not None and prepared_ok:
+                def end_extras(ex: RunExtras = self._extras, sc: runtime.StopControl | None = stop) -> None:
+                    if raised:
+                        ex.ended(7, None, self._stop_stamp(sc)[1])
+                    elif self._stopped is not None:
+                        ex.ended(code, *self._stopped)
+                    else:  # an early return with no stop.json: `result` is what it returned
+                        ex.ended(result, None, self._stop_stamp(sc)[1])
+                steps.append(("extras.ended", end_extras))
             if stop_started and stop is not None:
```

## 3. Traps in the code

| Where | Trap |
|---|---|
| `RunSession._run`, early `return`s | `code` stays 0 while 2, 3, 4, 5, 9 are returned. `ended()` needs the returned number: keep it in its own variable; do not set `code`, the step log's end line uses it |
| `RunSession._run`, `finally` | runs with an exception in flight: `ended(7, None, source)` |
| `RunSession._stop_stamp` | the cancel flag wins over the control's source; use it everywhere, never `stop.trigger_source`, for `stop_report` and `ended` |
| `_user_stopped` | takes every source that is not a lost one for a person. `stop_report` is asked before it |
| `RunSession._on_stop` | may run under `_stop_lock` (the tests' stop control, `SyncStop`): `FarmExtras.on_stop` takes only the guard's lock |
| `RunSession._stop_lock` | the simulator's `SyncStop` runs the first `stop_now` while it is held: `_ending()` must not take it, or another thread's release would wait for that one |
| `RuneWatch._run` | catches every `Exception` of a look and prints a text only once: a watch that finds nothing any more looks alive. Its thread ends when the print itself raises. Ask `watch_fault()`, not `is_alive` alone |
| `RouteWalker.stop_now` | starts a guard thread that ends only when `run` has finished: never hand the walker over when `body()` runs |
| `InputLayer._act` | sleeps the reaction with the real clock, then sends without looking: `gate_sends`, and `use_stimulus=False` in the simulator |
| `RuneRunExtras.attach` | raises when `prepare`, `open` or the camera is missing: call `use_running_capture` before `run()` |
| `RuneRunExtras.between_legs` | runs a trip by itself through its slot: never call it in a farm run |
| `RuneRunExtras.end_reason` | reads `_rotation.ended_by`, which only the slot path sets today: S4 |
| `FakeExtras` in `tests/route/test_session.py` | needs the new members, although §4.10 says the tests pass unchanged. Its log of calls gets new entries; keep them out of the old order lists or extend those |
| `_load_route` | redirects stdout; the first event must come after it (DBG115): no event from `make_farm_session` or `prepare()` |
| `threading.Timer` in `_run` | real time: no time limit in the simulator |
| `tests/test_anti_cheat_names.py` | reads comments and strings of `src/farm/` too |

## 4. Build plan

Order, one list with B2a's units (B2a §4 has their waits): B1a's U1 to U4, B3's U1 and U2, B4's U1 to U6 (none of the code waits for the flash session, U7), B10 a and c1; E1, whose first commit is `records.py`; B5b's V1 (`policy.py`); **F1 before B6a's unit 2 and before E2** (it gives `StopReport`); B6a's units 1 to 3; **B8's U1 (`plan.py`) before E2** (a missing module is an error in basedpyright even under `TYPE_CHECKING`); E2; F2 right after E2; E3; **E4 before F3** (`FarmExtras` calls `engine.between_legs` and `engine.next_rotation`, which E4 builds; a method that does not exist is an error in basedpyright); **B8's U2 before B6b's unit 3 and before F3** (`validate_farm`, `farm_notes`); F3 and F5 side by side; F4; F6 last, after B8's U4 (the first map's fixture).
Farming without runes needs of B5a only U4a (E4's `TripResult.tries`) and of B5b only V1. B5b's V4 comes after F4 and may come after F6.

| Unit | Size | Waits for |
|---|---|---|
| F1 | ~100k | E1, B4 U1 and U4, B10 c1, B5b V1 (types of the stubs) |
| F2 | ~50k | E2 |
| F3 | ~95k | F1, F2, E4, B1a U1 to U4, B5b V1, B6a units 1 to 4, B6b units 1 to 3, B8 U1 and U2; B9 L1 or a stand-in |
| F4 | ~75k | F3, B3, B8 U1 and U2. Not B5b's V4: F1's stub is there |
| F5 | ~95k | E1, B1a U1 to U4, B3 U1 and U2, B4 U1, U4 and U5, B6a units 1 to 3, B8 U1 |
| F6 | ~105k | E4, F4, F5, B8 U4, B9 L1 |

**F1. The session (~100k). Subtle: threads, run end.** `session.py`, seven members in `RuneRunExtras`, `FakeExtras`, the stubs. Start from the prototype (§2.11). Not at the same time as a B5a unit that changes `run.py` or `hooks.py` (U3, U4b, U5, U6a, U6b, U7a, U7b). `p2-bot` has moved since f29d236 (OTHERSTOP, H164): `_run` now reads `source = stop.trigger_source` once after `end_reason` and has a branch `other_player`, 15. That line becomes `source = self._stop_stamp(stop)[1]`; the branch `other_player` stays in today's chain. In a farm run `stop_report` answers first. The prototype's diff does not apply there as it stands.
*Stubs in `src/rune_solver/run.py`, replaced by B5b's V4.* basedpyright reports a missing name also in an import inside a function, so `tools/check.py` would be red in F3 and F4 without them. In `RuneRunExtras` the three methods of B2a's `RuneSide`, `view() -> RuneView`, `visit(ev, limit) -> TripResult`, `walk_to_stop(ev, pos) -> AttemptOutcome | None`, and what `FarmExtras` and `make_farm_session` call beside them: `farm_hooks(hooks)`, `use_running_capture()`, `watch_fault() -> str | None` (S14); and the function `farm_rune_extras` (S1). Each has its final signature and the one body `raise NotImplementedError("rune visits are built in B5b V4")`. `RuneView` and `VisitLimit` come from V1's `policy.py`; when B5a's U5 is not built yet, F1 makes `src/rune_solver/hooks.py` with exactly the lines of `RuneHooks` in §4.11, and U5 goes on from there. The supervised rune run calls none of them. Tests first, each fails today:
- `test_ready_runs_after_the_countdown_and_before_may_walk`; `test_ready_refused_gives_its_code_reason_and_detail`; `test_a_trigger_during_ready_wins_over_its_failure`; `test_not_called_when_cancelled_in_the_countdown`.
- `test_stop_report_wins_over_each_end` (`link_down`, `no_route`, `bad_minimap`, `off_map`, `unreached`, `other_player`, `stopped`, `cancelled`, crash with its text in `error`); `test_hotkey_first_keeps_exit_0`; `test_none_keeps_todays_mapping`.
- `test_body_runs_in_place_of_the_walker` (`plan_done`; a stop; a crash 7); `test_walker_is_not_handed_over_with_a_body`.
- `test_ended_once_after_link_close_and_before_stop_close`; `test_ended_gets_the_code_of_each_early_return` (3, 4, 2, 9); `test_ended_gets_7_and_none_after_an_exception`; `test_not_called_when_prepare_refused`; `test_ended_event_comes_after_extras_ended`.
- `test_gate_sends_blocks_a_key_after_trigger`; `test_defaults_leave_walk_and_rune_run_as_they_are`; `test_stop_json_names_the_stop_that_failed` (lap 0, lap 1, last leg back to stop 1).
- `test_run_takes_the_class_from_the_table_when_it_runs` (a class put in with `monkeypatch.setitem(CLASS_TABLE, ...)`; stays green from B10).
- `_FirstRelease`: `test_first_release_that_fails_is_not_the_one_kept`; `test_a_release_sent_before_the_trigger_does_not_count`; `test_the_links_answer_and_its_exception_pass_through`; `test_a_hanging_release_does_not_hold_up_the_next`; `test_ending_takes_no_lock` (another thread holds `_stop_lock`: `release_all` is back at once); `test_no_object_between_without_gate_sends`; `test_run_parts_trigger_reads_the_control_that_came_later`.
- `test_rune_stubs_say_that_they_are_not_built` (each raises; V4 deletes the test).
Done: these and every old session, rune-run and walk test pass; both simulator commands print the same numbers.

**F2. Contracts and `ReleaseGuard` (~50k). Subtle: threads.** `pyproject.toml`, `tests/test_farm_import_lists.py`, `src/farm/extras.py` with only `ReleaseGuard`. Fails before: an import of `src.gui` from `src/farm/` is not caught. Tests of the guard:
- `test_first_release_within_20_ms_of_stop`; `test_repeats_until_the_phase_ends`; `test_stop_before_the_phase_releases_at_its_start`; `test_stop_returns_at_once_while_a_release_hangs`; `test_second_phase_does_not_wake_the_first_thread`; `test_release_that_raises_goes_on`.
Done: `lint-imports` 0 broken; one planted wrong import per new contract breaks it.

**F3. `FarmExtras` (~95k). Subtle: threads, stop, evidence of the end.** `extras.py`; `ReleaseRecord` and `RuneWatchRecord` in `records.py` when E1 has not put them there. Stand-ins: fakes with the §4.11 signatures in `tests/farm/fakes.py`. Tests first:
- `test_prepare_marks_running_last`; `test_a_refused_prepare_leaves_no_file`; `test_unattended_without_all_five_proof_parts_is_refused`; `test_needs_mp_follows_the_mp_key`; `test_wrong_rune_number_is_refused` and `test_wrong_rune_name_is_refused` (exit 5 with the field's name, not a crash).
- `test_hooks_answer_nothing_before_ready`; `test_a_watch_that_does_not_start_refuses_in_arm`; `test_on_stop_does_not_stop_the_hud_watch`; `test_reached_ready_is_set_before_the_first_check`.
- `test_stop_report_only_for_its_own_source`; `test_link_failed_gives_1_link_down`; `test_link_failed_after_f12_is_stopped`; `test_a_plan_that_calls_link_failed_ends_with_1_link_down`; `test_the_engine_of_a_plan_is_measuring`.
- `test_release_record_after_a_cause_the_timer_and_f12` (one line each, the right source); `test_no_release_record_without_a_trigger_or_before_ready`; `test_release_record_is_written_after_the_keys_are_up`; `test_nothing_is_written_when_the_board_never_confirms`; `test_release_step_stays_when_the_runes_cleanup_raises`.
- `test_a_rune_watch_that_stops_writes_one_line_and_one_warning`; `test_a_rune_watch_that_never_started_does_too`; `test_a_rune_watch_that_stops_in_the_last_leg_is_still_written`; `test_rune_event_has_no_code_word`; `test_starting_text_with_manual_focus`; `test_focus_keeper_gets_the_human_watchs_board_events`; `test_the_human_watch_and_the_focus_keeper_get_the_sessions_log`.
- `test_ended_order` (look, recorder, log, watches); `test_session_keys_hold_the_final_kit_values`; `test_ended_goes_on_after_a_failing_step`; `test_ended_without_attach` (codes 3 and 4: `close_run` gets the real clock; after code 4 the needs-a-look file is gone); `test_disarm_before_the_source_is_read`; `test_events_rune_once_per_change`; `test_without_runes_nothing_of_the_solver_loads`.
Done: all pass; 200 stops at random moments of `ready()` and `body()`: no key-down later than 60 ms after the stop.

**F4. `make_farm_session` and the command (~75k).** `session.py`, `run.py`. `farm_rune_extras` is F1's stub until B5b's V4; it is imported inside `make_farm_session` only when runes are on and `parts.rune` is `None` (W3), so runs without runes work; the tests with runes give `parts.rune`. Tests first: `test_runes_on_before_v4_are_refused_with_a_sentence` (V4 deletes it with the catch); `test_runes_off_never_touches_the_stub`; one per `Failure` of §2.5; `test_nothing_is_started_or_written`; `test_farm_file_of_another_map_is_refused`; `test_capture_source_per_case` (three cases); `test_period_off_is_refused`; `test_a_plan_loads_no_rune_models`; `test_the_solver_is_imported_only_with_runes_and_no_part_given` (a fresh interpreter, `src.rune_solver.run` in `sys.modules` or not); `test_trips_lie_in_the_run_folder`; `test_count_party_reaches_the_watcher`; `test_sigint_and_may_walk_pass_through`; `test_minutes_of_settings_win`; `test_countdown_0_with_auto`; `test_cli_exit_codes` (2, 5, 11) and `test_cli_is_always_unattended`.

**F5. Simulator parts (~95k). Subtle: virtual time and threads.** `clock.py`, `link.py`, `world.py`, `watches.py`. Tests first: `test_events_fire_in_order_at_their_time`; `test_an_event_may_not_advance`; `test_wait_newer_advances_only_on_the_run_thread`; `test_recorder_thread_does_not_move_the_clock`; `test_schedule_in_the_lock_is_lost`; `test_release_all_aborts_the_running_schedule`; `test_refill_at_multiples_of_7_56_s`; `test_wrong_facing_kills_nothing`; `test_same_script_same_world` (one scripted list of schedules, played twice with one seed: the same states, kills, lost schedules and link journal); `test_sync_stop_stamps_with_the_simulated_clock`; `test_board_events_count_the_played_steps`.

**F6. Simulator runs (~105k). Subtle: order of the end.** `rune.py`, `script.py`, `run.py`, `judge.py`, one test per row of the table in §2.8; `test_judge_fails_an_engine_that_casts_nothing`, `test_judge_fails_an_engine_that_only_casts_keep_ups` (`choose` patched to skip rows 4 and 5, then row 5), `test_judge_fails_an_empty_log`; `test_waves_are_asked_on_the_small_map_and_not_on_the_first`; `test_same_seed_same_log` (a whole run with a stop, so with a release record, twice: `farm.jsonl` is equal byte for byte); `test_rune_watch_dies_and_farming_goes_on` (script). Done: 30 simulated minutes with Kanna's level-53 kit pass 0 to f (d on the small map) with seeds 1, 2, 3; the class that only walks passes; its real time is measured, and above 60 s the test is marked `slow`. Then B6a's unit 6 starts.
If the builder's own estimate goes over 110k: F6a = `rune.py`, `run.py`, `judge.py`, the ordinary run with checks 0 to d, the three judge tests and `test_same_seed_same_log`; F6b = `script.py`, checks e and f, the rune watch's script, the class that only walks. After F6a the command works without `--script`.

**Only in the game or on the board:** Alt+Tab under the gate and the guard (M1, M2; before it F2's guard tests, F3's 200 stops and B6a's unit 6); the 2 s look and the sound (M15); that the click on Start in the app does not end the run in `may_walk` (first run from the app, with Hong; before it F1's first test).

## 5. Open facts

| Fact | Until then | Settled by |
|---|---|---|
| Real length of `on_stop` with a hanging BLE write | releases run on the guard's thread, so it does not matter | F2's test |
| How long 30 simulated minutes take | unknown | F6 |
| `SCREEN_PERIOD_S` is `None` until M4 | farm runs are refused with a sentence; the simulator sets its own | M4 |
| How long the start takes (models, connect, checks) | no limit on it; the 10 idle minutes are asked again in step d | first run's `session.json` and log |

## Proposed shared changes

The ids S9 to S12 are B9's and are not used here for anything else.

| Id | For | Exact change |
|---|---|---|
| S1 | B5b, `run.py` | new function `farm_rune_extras(trips: Path, params: RuneParams = RuneParams()) -> RuneRunExtras`, which fills in the module's own seams; `FarmParts.rune` is called in the same way, with `trips` alone (`RuneParams` would bring in the solver). Reason: the constructor takes nine seams that are private names of `run.py` |
| S2 | B6b, `close_run` | only the type: `hud: HudWatch \| None`; its code already leaves `hud` alone when `reached_ready` is False, and a run that ends before `attach` has no watch |
| S3 | §4.10, `RunEvent.data` | "a `FarmStatus` for `farm`" → also a `RuneView` for `rune`, and the `StopReport` for `ended` when one ended the run |
| S4 | B5b | after a `visit` or `walk_to_stop` with `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP`: `RuneRunExtras.end_reason` gives the same words as today and the walker has been stopped, though `between_legs` was never called |
| S5 | | settled by B6b's own accepted changes 1 and 2 (`idle`, `StartParts.idle_seconds`, `clock`); nothing left to rule |
| S6 | §4.11, `make_farm_session` | `session_args`: also `sigint` (app and command line), and from the simulator `make_positions`, `wait_first_frame`, `sleep`, `use_stimulus`; `RunSession` gets `gate_sends` and `use_stimulus` |
| S8 | B9, §4.11 `make_farm_session` | new keyword `measurement: str \| None = None` ("M6"), given together with `plan`. Reason: B9's `farm.measurement` needs the name when `session.json` is written, before the plan's first record, and a plain callable does not carry it |
| S7 | §4.10, `ended()` | "the last cleanup step" → "after `link.close`, before `stop.close`" (§2.1, 11) |
| S13 | §4.11, `records.py` (B2a E1, else F3) | after `ReleaseRecord` (B6b, change 10): `class RuneWatchRecord: reason: str   # the rune watch stopped working or never started; from t_ns on nobody looks for runes; at most once per run`, behind the common fields (`t_ns` = when `FarmExtras` noticed, `lap = leg = -1`, `pos = None`); it joins `FarmRecord`. Written by `FarmExtras` only |
| S17 | B5b, V4 and B5a, U5 | V4 replaces F1's stubs in `run.py` (the six methods, `farm_rune_extras`), and takes out the catch of `NotImplementedError` in `make_farm_session` and the two tests that pin the stubs. U5: `hooks.py` may exist already with the class of §4.11 |
| S14 | B5b, V4 (`run.py`, and `src/rune_solver/watch.py`, which B5a's U3 has changed before) | text below |
| S15 | B9 §2.1, §2.4, §2.5, §4 L1 | text below |
| S16 | §4.10, `RunParts` | two last fields with defaults, `trigger` and `released` (§2.1) |
| B4-U8 | §4.10, `RunParts` | one more last field with a default, `keys_left: Callable[[], str]`: the sentence about keys a person has to press once, "" for none; `FarmExtras.ended` adds it to the note's words |

**S14. Exact text, for B5b.** "`RuneWatch.fault() -> str | None`, any thread: a sentence once the watch has stopped working, and the same one for the rest of the run. (a) `BROKEN_LOOKS = 5` [first value] looks in a row have failed, by an exception or by a `Failure` of `locate_all`: `every look failed: <last text>`. A look without a new picture neither counts nor resets; one that worked resets. (b) `start()` was called, `stop()` was not, and the thread is not alive: `its thread has ended`. `RuneRunExtras.watch_fault()` gives it, `None` before the watch started. `view()` gives the empty view from the first fault on: `latest()` keeps its last sighting with `present=True`, so without this the engine would go to the same place after every round." Tests for V4: `test_five_failed_looks_are_a_fault_and_a_good_one_resets`; `test_a_thread_that_ended_is_a_fault_and_a_stopped_one_is_not`; `test_a_frozen_picture_is_no_fault`; `test_view_is_empty_after_a_fault`. With about one look a second the fault is known after 5 s.

**S15. Exact text, for B9.** §2.1, kinds: add "`runewatch` (`RuneWatchRecord`: B2b S13)"; the test of the kinds counts ten: `test_all_ten_kinds_round_trip`. §2.5, at the end of the paragraph on the two rune checks: "A `runewatch` line in the file: a rune check that would be `ok` is `unknown`, whatever was seen before, with the value "the rune watch stopped working at 12:41: <reason>", because later runes were seen by nobody. A check that is `bad` stays `bad`: a rune that was seen and left is a fault with or without the watch." §2.5, `timeline`: the `runewatch` line is always in it. §4, L1: `test_a_rune_watch_that_died_makes_both_rune_checks_unknown` (one solved rune, then the line); `test_a_bad_rune_check_stays_bad_when_the_watch_died`.


The five changes of DES-B7 (`detail` and `stop`, `count_party`, the `Starting:` event, `ended` after `RunExtras.ended()`, `sigint` from the app) all fit and are built in: §2.1, §2.2, §2.5.
DES-B9's S2, S3, S7, S10 and S11 are built in: §2.3 (`session_keys`), §2.6, §2.4 and §2.5, §2.3 (`body`), §2.1 with §2.3 and §2.8; S2 needs S8 for one of its values. DES-B5b's W1 to W3 are built in: `RuneView` keeps its name and is imported from `src.rune_solver.policy` in `extras.py`, so no solver comes with it; §2.3 (`prepare`), §2.5. DES-B4's review asks for no change: `_ending()` is its second option.
DES-B6b's names are used as in its §1.3 (`refuse_start`, `StartParts`, `FocusKeeper` with `board_events` and `log`, `write_proof` with its five parts).
