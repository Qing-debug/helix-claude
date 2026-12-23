# src/farm: the farm run

Design: `docs/superpowers/specs/2026-12-22-full-bot-system-design.md` (§4.6 for this file). So far built: the needs-a-look file, the farm file and its checks, the record types of `farm.jsonl`, its writer, a run's summary and report, a map's draft, a plan's score, and the monitor that ends a run with the rules that watch the screen (`safety.py`).

- `needs_look.py`: the note that blocks the next start after a run whose end somebody must see (H186, H189), the agent's stop file, and the command `python -m src.farm.needs_look show | clear --cause "..." [--second "..."]` (exit 0 done, 1 refused with the reason, 2 usage). It imports nothing else of Helix, because the app imports it.
- `map_draft.py` (DES-B8 §2.4): the hand-written `draft.json` of a map (`load_draft`; format in the module docstring; a key written twice is refused), `nodes_for` (stops first, then each surface left to right; the order decides `PathGraph` ties), `coverage_gaps` (surfaces with no node), `open_gaps` (neighbours further apart than the spacing or than `WALK_RISE_PX` rows: listed, not refused), `spawn_points_for`. Pure; ropes come in as `blocked(x, y)` and the spacing as a number, because `src/farm` may import only `src.controller.node`. `points` are the node line (ground - 3). An edge mark goes on a surface's outermost node, stop or not: a mark on an inner node cuts the walk link to the stop beyond it.
- `plan_score.py` (§2.6 B): `score_plan` ranks plans for one map and class. Move attacks cost time and count no kill. `moves_to` = mean moves on the way to each stop; None = one each.
- `plan.py`: the farm file `maps/<stem>.<class_key>.farm.json` (DES-B8 §2.1; format in its docstring): `FarmPlan`, `StopPlan`, `Problem`, read, load, save, `restamp`, `default_plan`, `farm_path_for`, `csv_sha256`. Also a plan's checks before a run (§2.2): `validate_farm(plan, rg, ropes, kit)` = every `Problem` that blocks a start; `farm_notes(plan, rg, kit)` = the log lines that block nothing (the engine adds none). `rg` and `ropes` are the map's, built for the plan's class.
- `records.py`: one frozen dataclass per kind of line of `farm.jsonl` (DES-B2a 2.10); the field order is part of the contract.
- `measure/record_game.py` (`python -m src.farm.measure.record_game --minutes M --label L [--out DIR]`, or `list`): records the game picture with a `HudWatch` and a `PictureRecorder` into `<main checkout>/data/farm/pictures/<UTC>-<label>/pictures/`; no link, hook or `StopControl`. Exit 0 saved, 1 none saved or failed or 10 s without a picture, 2 refused (`--out` must be new or empty inside that `data/`), 3 no minimap. `HudRecording` is the load that `tools/screen_cost.py` and `tools/key_timing_check.py --screen` reuse. `PictureRecorder` has no failed flag: a failure is known by its log line "pictures: the recording ended".
- `safety.py` (DES-B6a 2.1 to 2.4, 2.6): `StopCause` (exit code, reason; `cause.report(detail)` makes the `StopReport`), `SafetyMonitor`, `WatchRules` (pictures and players → causes), `unsure` / `blind` / `can_start` (one picture; None = fine, else why not), `may_press` (two fresh pictures, before a single key), `restart_rule`. Only here may a number from 20 to 29 be written.
- `human_input.py` (DES-B6b 2.1): `HumanInputWatch` (thread `human-input`; Windows' raw input names the device of each event, so every input that is not the board's and not F12 is reported as `HUMAN_INPUT`), `idle_seconds` (only before a run: the board's keys reset it), `is_board` (Bluetooth keyboard service plus `BOARD_PNP`; a board paired under its old numbers is refused at `start`). One watch, one `start`: a second is refused. `board_events()` counts the board's key events and shows that the watch is not deaf.
- `run_end.py` (DES-B6a 2.7): `FinalLook`, `HOLD_AFTER_S`, `take_final_look` (2 to 3 s on route-run, `HudWatch` must still run; saves `end.png`), `judge_look` and `look_open` (pure, picture stamps; also for the false-alarm budget), `play_end_sound` (at most 3 s). `safety.py` imports it, so it must not import `safety`. `needs_look` reads the words `not clear: window`, `not clear: covered` and `something lay over the game` in `FinalLook.text`: change them only together.
- `farm_log.py` (DES-B9 2.1): `FarmLog.open/write/close`, `lost_lines`. `open` creates `farm.jsonl` and refuses a folder that has one; `write` never raises; `close` fsyncs once and writes `farm_summary.json` (never for a log it did not open).
- `summary.py` (DES-B9 2.2 to 2.5): `read_run`, `summarize_run`, `checks_for`, `exp_curve`, `gained`. Pure reading of a run folder; `write_summary` is its one file.
- `measure/report.py`: `python -m src.farm.measure.report <run folder> [--all]` (exit 0 no bad check, 1 a bad one, 2 unreadable; at most 60 lines). It builds and writes a missing or unreadable summary with no end report, so such a run always has `ended_as_planned` bad.

## Seams

- `STATE_DIR` = `data/farm` of the **main checkout**, whatever worktree or folder the code runs from (`_main_checkout` reads the worktree's `.git` file; one that cannot be read stops the import, because a guess could name a folder without the block). Every function takes `state_dir` last; the simulator and every test must pass their own.
- The run: `mark_running` (last step before a run; a Failure = no start) → `complete_needs_look` (the end needs a look) or `remove_needs_look` (only when the end may restart). Both give `Failure(OTHER_RUN)` and change nothing when the note names another run folder.
- After the look: `clear_after_person_looked` only from a person's click; `clear_after_agent_look` for agents, through the command. Both leave a copy `needs_look_cleared.json` in the run folder; a later copy, or one for a note without a run folder (then in `state_dir`), has a time stamp in its name. No copy is ever overwritten.
- `stop_asked`, `remove_stop_file`: the file `stop_now`. An agent makes it only while the note says "running": `mark_running` removes an older one.
- `SafetyMonitor`, in this order: `bind(RunSession.stop)`, `use_clock`, `WatchRules`' `add_tick`, start the three watches (each `beat`s at least once a second; 3 s of silence ends the run with 29), `arm()` in the start checks (a `StopReport` = do not start), `check()` from the engine, `disarm()` right after the walk and again in `ended()`. `report` = it happened (before `arm()` forgotten), `hold`/`clear` = a state (what still holds at `arm()` refuses the start).
- The agent's stop file is obeyed from the first beat on, before `arm()` too: `stop("agent")`, a line `agent_stop`, and `first()` stays None.
- `WatchRules(safety)` goes by the pictures' stamps; only `tick` and `focus_pass` read the run's clock, `SafetyMonitor.now_ns()`. `focus_pass(True)` before the first Alt+Tab, `focus_pass(False)` once the game is in front, also without Alt+Tab, on every path that reaches the proof: without it `FOCUS_LOST` stays off for the whole run. The names handed to `on_watch_error` are exactly `"watch"` and `"hud-watch"`.
- `tools/map_setup.py` (DES-B8 2.5) makes a map's files from a draft and proves them in the simulator; every write of a CSV or rope file is there, not in `src/farm`. `prove_pass.json` beside the draft holds the hashes of the draft and of the files, and `install` takes nothing else: change the draft and you `build` and `prove` again. A draft must not lie in `maps/` (`build` refuses). `install --replace` and `farm` keep the file they replace as `<name>.old<n>`. `check` exits 0 with lines that begin with `note:`; read them, they name surfaces the picture does not show and places where she stood without a surface. The simulator takes ropes from the file beside the CSV and walks without them in silence when it is missing.

## Log and summary

- One `write` call per line and no `fsync` per line (`leg_log` does one; this log is written between two moves). After a failed or short write the next line starts with a line end, so half a line spoils nothing else.
- What the summary reads that others write: `session.json` `map`, `map_sha256`, `git_head` and `farm` (`class_key`, `profile`, `solve_runes`, `after_rune_wait_s`, `measurement`, `kit`: per id `kind` = the `SkillKind` name, `lock_ms`, `cooldown_s`, `duration_s`); `stop.json` `reason`, `trigger_ns`, `trigger_source`, `watch_started_ns`. Until B2b writes these, the checks that need them are `unknown`.
- Only `ok` is a proof: a missing input gives `unknown`, a field that cannot be known is null, never 0.
- `close` runs after `stop.json` is written and the leg log closed (B2b's `ended()`); earlier it would read half-written files.
- The `pictures` check reads the header of every picture under `<run>/pictures`.

## Farm file

- A run calls `load_farm_file` (file, map hash, stops). `read_farm_file` skips the map and is only for `restamp`'s callers.
- `csv_sha256` reads CRLF as LF; comments count. `restamp` keeps the plan's `minimap_size`: its caller compares it with the CSV's `# minimap_size`.
- `save_farm_file` runs the reader's value checks, refuses a path whose name is not the plan's own, and writes nothing on a problem. It fsyncs before the replace.
- `BLUE_NODE` and `MAX_LISTED_PROBLEMS` are copies of `map_format`'s (`src/farm` imports only `src.controller.node`); `tests/farm/test_plan.py` compares them.

## Checks of a plan

- The cut-off nodes of `farm_notes` come from `route.leg_check.check_legs` (the planner's answer, from stop 1 to the node and back), never from `rg.path`: `rg` holds up and down links that the planner never takes (the platform they start from ends short of the other node, and nothing of that node's platform lies straight above or below that end).
- Stops on ropes use the walker's zone (`RopeZones.at`, 2 px), not the editor's larger keep-out; the repair in the message names the x outside the keep-out (`ROPE_FREE_DX`, a copy of `rope_file.free_x`'s distances), because the editor blocks Save inside it. The portal check looks at every UP link of `rg`, not only the rotation's: a rune visit or a knock-back may use any; its 10 px are the 5 an up move may start from its node, `arrive_px` 2 and half a portal.
- A kit without skills skips the attack and `place` checks, so one farm file serves a range of levels. A placed skill that is not active is a note; an id that is unknown or not of a placed skill is a `Problem`.
- `plan.py`, `map_draft.py` and `plan_score.py` hold no class's or move's name, comments included (`test_map_draft` searches them).

## The rule behind every branch

Doubt blocks. `read_needs_look` gives `None` only when there is no file; one that is damaged or cannot be opened comes back as "running" with `run_folder == ""` and the error in `detail` (`run_folder == ""` is how the other functions tell a damaged note).

## Traps

- Windows refuses to replace or remove a file that anybody has open (WinError 5, 32), and the app reads this one: 10 tries, 50 ms apart (`_tries`), and 40 for an end (`_END_TRIES`, 2 s), because the one who has the lock may be removing this run's note: an end that gave up first would be lost and the next start allowed. So never read the note in a fast loop.
- Between a run's look at the note and its writing, a person may clear it and start the next run, in another process. So whoever starts a run or changes the note holds `_locked(state_dir)` from the look to the change: Windows' own lock on the empty file `needs_look.lock`, which is free again when its holder dies (never delete the file to "free" it). A new function that changes the note needs it too. Taken anew for each try, so a later try must read the note again. Without it four processes lost 20 of 454 ends, with it 0 of 474.
- After a Failure of `complete_needs_look` caused by a reader, `needs_look.json.tmp` holds the end. When the lock was busy or the note could not be opened nothing is written, and the end is only in the log and `stop.json`.
- `_seems_live` asks each file with `os.stat`. `DirEntry.stat()` is wrong here: Windows brings a folder's list up to date only when the file is closed, so a log that is being written looks old (3 s behind after 3 s, measured).
- `Path("")` is the current folder: a note with an empty `run_folder` counts as damaged.
- `SafetyMonitor` never calls `stop`, `FarmLog.write` or a tick while it holds `_lock`: `RunSession` asks `first()` under the lock that `stop` needs, and the two would wait for each other with the keys down. And stop comes before the log line.
- A tick that raises is caught (it runs inside another watch's beat) and held as `WATCH_DEAD`, because nobody checks the age of the pictures any more.
- `take_final_look` ends by its clock: a simulated `now_ns` must move in `hud.wait_newer` also after the watch was stopped, or the look never ends (B2b F5, `SimHud`).
- One clock per overlay (`first_seen_ns`), never one for "some unknown overlay": a fight shows another monster or skill in every picture.
- Never keep, log, return or show which key was pressed. `WindowsRawSource._is_f12` is the only place that reads a key code, and only its yes or no leaves it.
- No other code of the program may call `RegisterRawInputDevices`: Windows gives all raw input to the last one, and the watch goes deaf without an error (a test searches `src/`).
- `WindowsRawSource.next` returns at the first input on purpose: a loop until the queue is empty never ends while a mouse moves and another thread keeps Python busy.
- While the board is off Windows' list, a key or media event without a device name is nobody's: Windows says "removed" before it hands over the board's last keys, and a broken link must end as `link_down`, not as `human_input`, which may start again by itself. A named device and any mouse still count as a person.
- `wake` posts only while the source is open: the number of an ended thread may belong to another program's thread, the game's too.
- A change of `human_input.py`, a comment too, takes away the proof `person` (B6b 1.3, "The sum"): `focus_check windows --person` must run again before an unattended start.

## Tests

`python -m pytest tests/farm -q`. `tests/farm/conftest.py` fails a test that opens, writes, lists or removes anything in the real `STATE_DIR` (an audit hook, so in any module and on any thread; a bare `exists()` is not seen). Never call `play_end_sound` in a test without replacing `winsound.PlaySound`. A test of `human_input.py` never opens the real `WindowsRawSource`: somebody may be typing. `Windows` in `test_human_input.py` stands in for raw input; the message queue is the real one.
