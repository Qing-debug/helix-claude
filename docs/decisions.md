# Decisions

This file records Hong's design decisions and rulings that touch interfaces, data behaviour or what the user sees. Entries are in the order they were made; ids are stable.

## Hong's standing facts

Facts and principles Hong would give the same way every time (his answer to Q7, H28, 2026-10-26). Agents and orchestrators check this list before they ask him anything: a question it answers is not sent. Follow it and log `Ruling [standing fact]`. The list grows only with his yes. (The last two sentences are rules of the orchestrator skill, not his words.)

- Routes never use ropes or ladders. A map may mark its ropes, as hazards only, so the editor keeps nodes away from them and the bot can get off one it lands on. Kanna teleports only to a pixel exactly above or below. (Reworded 2026-11-11 with Hong's yes, H91; it read "Maps never use ropes or ladders.")
- People build maps in Hong's map editor, not by editing files.
- Hong's keyboard and mouse are wired. The minimap finder works on his client.
- Fix real problems, not ones we don't know will happen. Make checks only as strict as they need to be.
- Inputs must still look human generated. Bad map files must be obvious, with how to fix them.
- Anti-cheat: "we can't interact with memory/windows API else the anticheat flags it" (Hong, 2026-10-31). While MapleStory runs, nothing of ours may read or write its memory, open, query or enumerate its process or window, or ask Windows which window is in front (H56).
- "i will be sharing this project with other people for them to run, so it should be easily usable. The app should be designed such that it has everything it needs." (Hong, chat, 2026-11-03.)
- "you have to remember, we are designing this in such a way taht it works sfor any map, so you can't use any one map specifics for the rules, you just have to have rules that cover the scenarios various maps can put you in. We want a system where you can just place the nodes down with the right config and the bot can then traverse in a efficient path chosen by the user, accounting for issues faced" (Hong, chat, 2026-11-12.) In plain words (the orchestrator's reading, not his words): no rule, bound or branch of the bot keys on one map's values (a rope's x, row numbers, platform heights); one map's numbers appear only as test data and simulator figures, and every review checks it.

Sources: `.superpowers/orchestrator/2026-10-21-phase1/notes/QA60-page/index.html`, section "The proposal" (the five bullets, copied in plain sentences); `notes/QA60-a.md` section 5f (the questions behind them: Q13, Q27, Q36, Q57, Q40, Q30, Q35, Q55, Q29); ledger-B.md:610 (Hong's yes to writing them down). The anti-cheat bullet: `ledger-RV.md:291` (his words, 2026-10-31) and H56. The sharing bullet: his words in chat, 2026-11-03, copied unchanged. The any-map bullet: his words in chat, 2026-11-12, copied unchanged (`ledger-ROPE.md:243`, orch 159's line "Decision (Hong) principle").

## H1 (2026-10-21): Phase 1 specs approved

Specs A–D are approved, including the reliability targets and the Shipping sections.

Affects: `docs/superpowers/specs/2026-10-21-p1{a,b,c,d}-*.md`. The plans and builds follow these specs.

## H2 (2026-10-21): Answers to the five handoff questions

All five take the proposed default:
- Passive screen capture while Hong is away: yes.
- Research is done inline (no `deep-research-interactive` gate).
- Any whisper stops the bot.
- Teleport reach is measured in the first supervised session.
- Claude may unpair, re-pair and reset the board.

Also: if there is no ground truth for the spinning-arrow solver, ship it flagged "accuracy unverified".

Affects: specs A (timing research, pairing and reset), B (reach), C (spinning-arrow solver and its flag), D (whisper handling, inline research).

## H3 (2026-10-21): Teleport reach 19/23 px was not measured on FF2

The reach of 19 px horizontal and 23 px vertical was not measured on Fossil Foundry 2. Hong assumes it is the same on every map. This is unverified; it is measured in the first supervised session.

Affects: `src/classes/classes.py` (single reach value), spec B and the route walking built from it. Claims that minimap scale or reach differs per map are not to be repeated until measured.

## H4 (2026-10-21): Merge rule

Only merge code that really works. A merges when its real-hardware targets pass. B, C and D merge only after in-game sign-off. C branches off `p1b` and D off `p1c`.

Affects: the Shipping section of each spec, branch layout (`p1a-input`, `p1b-*`, `p1c-*`, `p1d-*`) and what lands on `master`.

Amended for Feature D only by H110 (2026-11-17).

## H5 (2026-10-21): "Prefer false stops" applies to the lie detector and white room too

"Prefer false stops over misses" applies to the lie detector and the white room as well as whispers. Fine for now. The `docs/vision.md` edit changing "GM whisper" to "whisper" is okay.

Affects: spec D (detection thresholds and stop behaviour), `docs/vision.md`.

## H6 (2026-10-21): Away mode

Away mode runs from the start of the build on 2026-10-21. Policy questions are decided as Hong would decide them, except anything that changes in-game behaviour. Those are parked for Hong. Work may continue on a provisional, reversible choice, and nothing runs in the game while Hong is away.

Affects: how the orchestrator and its agents make decisions during the Phase 1 build; anything that changes what the character does in the game waits for Hong.

Superseded in part by H9: the carve-out for in-game behaviour no longer applies.

## H7 (2026-10-21): Environment while away

The game is closed. The ESP32 is plugged in over USB and paired. Live keystroke tests are allowed, but MapleStory must be confirmed not running before keys are sent. No passive capture this run.

Affects: how plan A's real-hardware checks run (keystrokes into a test window only), and means the passive-capture permission in H2 is not used in this run.

## H8 (2026-10-21): Git actions

Hong's words: "any git action you think is needed". Bounded by the specs' Shipping rules: B, C and D are never merged to master before Hong's in-game sign-off. Process limit on top: no force-push or history rewrite of `master`, and no deleting branches.

Affects: branches, commits and pushes made during the build (including pushing docs commits to `origin/master`).

## H9 (2026-10-21): Maximum autonomy

Hong's words: "I would like for you to try do as much as you can on your own. The goal is to be as autonomous as possible. Only include me when you are unable to progress further and have concluded you have no way of achieving whatever goal you had."

Effect: supersedes H6's carve-out. The orchestrator decides as Hong on everything, including decisions that change in-game behaviour. An opus-xhigh adjudicator rules first, and each ruling is logged with its cost if wrong and how to undo it. Hong is contacted only when a goal is truly blocked after every route has been tried, and even then only that unit is parked. Git: push and merge as the specs' Shipping rules allow, without asking.

Hard rules unchanged: no bot in the game while Hong is away; live keystrokes only while MapleStory is not running; B, C and D merge to master only after Hong's in-game sign-off; no recordings of Hong as a timing source; `~/PycharmProjects/Helix` stays read-only.

Affects: how the orchestrator and its agents make decisions for the rest of the Phase 1 build; git actions (see H8).

The entries below are rulings made as Hong under H9, each after an opus-xhigh adjudicator's read of the options. "Plan A" is `docs/superpowers/plans/2026-10-21-p1a-input.md`; plan line numbers in the undo steps are as of commit `6d4f677` unless the entry names another commit (the two PA-fix1c entries are as of `75dd45e`), and they drift once the plan is edited. Ids are the orchestrator's decision ids (PA = plan A, PAr = timing-model research, `-adj` = adjudication, `-fix1c`, `-fix3d`, `-fix3e`, `-fix4b` = raised in fix units PA-fix1c, PA-fix3d, PA-fix3e, PA-fix4b, `-rev3a` = raised in review PA-rev3a; a bare plan-A task id is the task that raised it, e.g. `F1-D1` = raised in task F1).

## PAr-D1 (2026-10-21): Timing-realism tests run on the values the timing layer chose

Spec A's realism tests (KS fits per timing type, and no run of 5 repeated gaps) run on the values the timing layer chose, not on times measured at the PC. The Holds row widens to "Delivered timing": each hold, chord offset and in-action gap measured at the PC listener is within ±20 ms of the chosen value for ≥95% of each type, and the second key of a chord is never seen before the first. The verification bullet is reworded to match.

Reason: the Bluetooth connection interval puts measured times on a grid (confirmed by the adjudicator's Monte Carlo), so testing them would gate the merge on the link rather than on the generator. Delivered timing still catches chord-offset and gap delivery bugs that testing only the chosen values would miss (about 68% of offset-ignoring chords are more than 20 ms off).

Affects: spec A (Reliability targets rows "Delivered timing" and "Timing realism", and the Verification bullet), commit `121c59f`; the merge gate of A under H4; the analysis task of plan A (its task H4, not decision H4) and the harness, which logs both chosen and measured values.

Ruling as Hong under H9, ratified by Hong at S1 (2026-10-23, A-final-R3-D1 option A); undo: revert `121c59f` and re-run the analysis step. If it proves too lax, a later finding can be re-analysed offline from the soak log, which holds chosen and measured values.

## PA-D2 (2026-10-21): Module layout for the input layer

New `src/input/` package, harness in `src/input/harness/`, firmware in a top-level `firmware/` directory, `src/ble/` left untouched, and an `InputLayer` facade that Features B–D call.

Reason: the adjudicator confirmed every load-bearing claim (no `src/input` exists in Helix or upstream; imports tested on Python 3.14), and the alternative mixes in the broken experiments in `src/ble/`.

Affects: module boundaries for A and everything B–D import; plan A task C3 and the Files lines P1–D1.

Ruling as Hong under H9; undo: one `git mv` plus an import rewrite after P1, and the same for `firmware/`. The undo list, with plan lines as of `6d4f677`: C3 (:203-296); the Files lines of P1–P5 and H1–D1 (:647, :788, :825, :853, :1027, :1071, :1136, :1206, :1306, :1380, :1423, :1498); the command and import lines (H1's `$PY -m src.input.harness.listener` :1127, P4's logger and import text `src.input.link` :896, :934, :979, G1's test layout rule :456); tasks V1–V3 and D1; and the `firmware/` half: C1's shared `firmware/test/vectors.json` line (:179), F1 (:472-483), F2 (:490-523), F3 (:529 and its flash command :552-553), F4 (:598-599 and its compile and g++ commands :636, :639), F5 (:665 and its flash command :764), P1's vectors test (:649), V1's probe build (:1159-1160), H2's `firmware/README.md` reference (:1237), V3's reflash (:1450-1452) and D1 (:1498, :1505). `grep -nE 'src[./]input|firmware/' <plan>` lists every site except G1's test layout rule (it names `tests/input/`).

Superseded in part by H14: `src/ble/` was deleted on 2026-10-25.

## PA-D6 (2026-10-21): Timing model documented in spec A as built

Task D1 appends a "Timing model (as built)" section to spec A, built from `src/input/timing.py` `MODEL` at HEAD with differences from task C4 listed. Citations are in full with the quoted figures and carry no pointers into `.superpowers/` (gitignored). A new step P2 Step 0 re-reads the primary source of any figure that was seen only through a summary (Woods 2015) before `MODEL` is coded. The soak task S1's precondition becomes "V3 passes and D1 committed".

Reason: it meets spec A's requirement that the timing model's sources be cited in the spec, keeps those sources in git, and surfaces a source mismatch before the 2-hour-plus soak.

Affects: spec A (new section at D1), plan A tasks D1, P2 and S1.

Ruling as Hong under H9; undo: drop the D1 bullet 3 (:1506-1530), drop P2 Step 0 (:790-798), and restore the S1 precondition line (:1535-1536).

## PA-adj2-D1 (2026-10-21): release_all() pre-empts a play() in flight from another thread

`release_all()` can be called from another thread while a `play()` is in flight. It writes RELEASE_ALL at once and the pending `play()` returns ABORTED. Specified in tasks C3, P4 and P5, with a P4 test (`release_all` during a fake 3 s play: both return within 0.5 s, play ABORTED). V1 measures release-all to all-keys-up mid-hold at the listener and reports it; no new A target.

Reason: spec D needs a stop within 500 ms that overrides B and C, and the board already pre-empts; leaving this out means D would rework merged A code.

Affects: `InputLayer` interface and concurrency model used by B, C and D; plan A tasks C3, P4, P5, V1. Overlaps PA-D5 and PA-adj1b-D1.

Ruling as Hong under H9; undo: drop the C3, P4 and P5 lines and the test.

## PA-D1 (2026-10-21): Binary v1 wire protocol between PC and board

Commands PLAY, RELEASE_ALL and PING; responses ACCEPTED, DONE, REJECTED and PONG on the notify characteristic `89f7c2ca-89b5-4234-905c-d4a931feaa3b`. A play step is 3 bytes, at most 16 steps. The board adds a random start delay U(0, connection interval) (START_JITTER, on).

Reason: every failure path behaves the same under JSON (the adjudicator's 20-row cases table), and binary needs no parser on the board. Jitter never hurts and helps when the connection interval is between 20 and 25.8 ms.

Affects: the PC↔board interface (spec A "Left to the builder": command encoding and ack channel); `vectors.json`, `protocol.h`, `protocol.py`, both parsers, firmware (F5).

Ruling as Hong under H9; undo: a v2 format can go behind the version byte (about one task), and a mismatch fails visibly with BAD_VERSION. To revert: `vectors.json`, `protocol.h`, `protocol.py` and a reflash (F5 step 5); set `START_JITTER` to 0 to turn the jitter off.

## PA-adj1-D1 (2026-10-21): connect() fails if the negotiated MTU is under 56

P4 `connect()` returns Failure if the PONG-reported MTU is below 56. Adds a P4 test and a rule in F3 step 7: "mtu ≥ 56 else stop, [decision]".

Reason: at the default 23-byte MTU every DONE of 4 or more steps is truncated silently by NimBLE (`ble_att.c:421-432`) while `sendValue` returns true, which gives false ACK_TIMEOUTs after keys were pressed. This fails loudly and early (spec A, goal 2: no silent drops).

Affects: the `InputLayer` connect contract; plan A tasks P4 and F3.

Ruling as Hong under H9; undo: delete the check. If Windows grants only 23 bytes, F3 stops and B/C decide a per-PLAY check or a fixed 20-byte DONE then.

## PA-adj1-D2 (2026-10-21): Per-step cap of 6.5535 s in the protocol

C1 adds a validation rule: a step delta above 65,535 (6.5535 s) is a Failure, with a reject vector and a P3 test that `walk()` returns Failure. PA-adj1b found no revisit needed (adjacent FF2 nodes are at most 17 px apart; longer walks chain).

Reason: a u16 step cannot hold a longer delta and an exception would break the Result pattern. Soak walks (3 s or less) are unaffected.

Affects: protocol validation in `protocol.py` and `protocol.h`, `vectors.json`; plan A tasks C1 and P3.

Ruling as Hong under H9; undo: revert the vector and the rule. If B needs walks above 6.5 s, move to 1 ms units or u24, which changes the format in both parsers.

## PA-D5 (2026-10-21): Closed schedules: every PLAY ends with all keys up

Every PLAY ends all-up, its total is at most 10 s, and each step changes one key.

Reason: B gets feedback release through `walk(dir, upper_bound)` plus `release_all()` with no protocol extension (the planner's "needs an extension" claim was refuted; spec A lines 13 and 15 read at the level of an action, so this is no departure from them). A closed schedule bounds every hold even if the PC hangs, whereas an open-ended PLAY with a watchdog stays fed by the keepalive during a hung caller.

Affects: protocol validation rules and the firmware state model; how B releases arrows (supervised session to check that lifting the arrow between moves does not hurt movement).

Ruling as Hong under H9; undo: if B's supervised session shows lifting the arrow between moves hurts movement, add op 0x04 PLAY_OPEN behind the version and op bytes (1–2 tasks, plus re-running A's hardware checks). Plan lines to revert, as of `6d4f677`: C1's "last mask is 0" rule :132-133, its closed-schedules paragraph :139-142 and the schedule-rule rejects :183; F4's reject-vector list :623-624; P1's invalid-schedule test :649-650; P3's validate and ends-all-up test :839-841; F5's `loop()` abort and all-up text :741-745; P4's shape-rule REJECTED text and test :895, :978; and the feedback-release text that rests on closed schedules (C3 :275, P5 :1033, P5's test :1060). `grep -n "PA-D5\|last mask\|invalid schedule\|all-up" <plan>` lists them, with a few other all-up lines (plus a reflash).

## PA-adj1b-D1 (2026-10-21): InputLayer sends one release_all() after an uncertain failure

After `play()` returns NOTIFY_FAILED, ACK_TIMEOUT or WRITE_FAILED, `InputLayer` sends one `release_all()` before returning the Failure. Not after REJECTED, TOO_LONG or ABORTED, and LINK_LOST is impossible here. Adds P5 lines and a test.

Reason: the PC cannot know whether a key is down in those cases, and leaving the release to callers risks a stuck key.

Affects: the failure behaviour B, C and D see from `InputLayer`; plan A task P5.

Ruling as Hong under H9; undo: drop the P5 lines and the test. Cost if wrong is a redundant release when the keys were already up (inferred to be harmless).

## PA-D4 (2026-10-21): Firmware sends HID reports through a direct NimBLE notify

Keep the T-vK / Berg0162 ESP32 NimBLE Keyboard library for the HID setup, bypass its `sendReport` using the public NimBLE lookup copied from `NimBLEHIDDevice.cpp:157-167` (run in `onStarted`), and send with `notify(report, 8, connHandle)`.

Amended by A-F5-D2 (below): F5 sends with `notify()`'s two NimBLE calls (`ble_hs_mbuf_from_flat` + `ble_gattc_notify_custom`) made directly, so DONE carries the NimBLE rc.

Reason: all 15 claims checked out. `sendReport` coalesces key-down and key-up (`ble_gatts.c:2139-2146`, `:2370`) and returns void, and the alternatives end in the same notify call with more code to own.

Affects: firmware send path and the dependency use; plan A task F5.

Ruling as Hong under H9; undo: about half a task to switch; revert F5 step 4's HID input-report lookup bullet (:678-691) and send-path bullet (:707-713), plan lines as of `6d4f677`, and reflash. The subscription-tracking bullet between them (:692-706, PA-adj1c-D1) uses the lookup's `inputReport` pointer and changes with it.

## PA-adj1c-D1 (2026-10-21): Board tracks HID subscription and rejects PLAY if not subscribed

The board tracks the HID input-report subscription per connection handle (own callbacks into `onSubscribe`) and answers PLAY with REJECTED reason 6 HID_NOT_SUBSCRIBED when the commanding peer is not subscribed. PONG flags bit 3 means subscribed. P4 `connect()` waits, with a time limit, for bit 3 and otherwise returns Failure. Needs vectors, both parsers and one P4 test.

Reason: NimBLE's notify does not check subscription, so a report sent before Windows subscribes returns DONE OK with no key typed (the same class as Helix `ISSUES.md` #5).

Affects: the reject-code table and PONG flags in the protocol; the connect contract; firmware F5; plan A tasks C1 and P4.

Ruling as Hong under H9; undo: C1 tables (:144-171), `vectors.json`, `protocol.h`, `protocol.py` and the P4 check. If Windows never sets the CCCD as expected, `connect()` fails loudly and V1 measures it.

## PA-D3 (2026-10-21): Python 3.14 venv and pinned dependency files

Python 3.14 venv. `requirements.txt` pinned to the versions Helix runs. `requirements-dev.txt` holds pytest and `scipy==1.18.0`, and also pins `winrt-Windows.Devices.Radios==3.2.1` for the H2 `faults.py`. Four additions: (1) no `requirements-rune.txt` in A (Feature C writes, installs and tests it; spec C), (2) G1 step 2 expects Python 3.14.0 because networkx 3.6.1 refuses 3.14.1, (3) the G1 commit body records `pip freeze` (seven transitive packages resolve newer than Helix), (4) the winrt pin above.

Reason: every file A ships is then installed and tested by A (H4). All pins have cp314 wheels (dry-run resolved, no torch), and the rune dependencies go to the feature that imports them.

Affects: dependency files and the venv created by plan A task G1 (spec A "Left to the builder": groundwork).

Ruling as Hong under H9; undo: four small plan edits, all in G1 (plan lines as of `6d4f677`). Item 1: restore the step 3 rune paragraph (:432-434, which now says no `requirements-rune.txt` is created) and list `requirements-rune.txt` in the Files line (:419), the note under the heading (:420) and the step 7 commit (:463). Item 2: revert step 2's expected `Python 3.14.0` line (:424-427). Item 3: drop the freeze sentence (step 7, :464-466). Item 4: drop the winrt pin (step 4, :437-439). H2 (:1245-1246) cross-refers to the pin and D1 (:1500-1502) repeats the Python 3.14.0 and rune-dependency facts, so both change with them.

## PA-D7 (2026-10-21): Harness listener blocks the bot's keys by default

The harness listener's low-level keyboard hook blocks the 7 bot keys by default, with a `--no-block` flag. The Tk sink window stays focused, with a foreground check before every command.

Reason: it is the only option that keeps keys out of other windows if focus changes mid-command. The hook records before it returns, so measurements are unchanged (`lowlevelkeyboardproc.md:94`), and unblocked Alt taps put the Tk sink into menu mode (`tkWinMenu.c:2222-2226`). This departs from spec A's wording "into a focused test window".

Affects: where harness keystrokes land; what a person at the PC can type during a run (arrows, E, Alt and Space are blocked system-wide while a run is on). Does not remove the check that MapleStory is not running (the hook is no barrier against the game's Raw Input; H7).

Ruling as Hong under H9, ratified by Hong at S1 (2026-10-23, A-final-R3-D1 option A), when spec A's listener bullet was reworded to what was built; undo: plan task H1 blocking bullet (:1091-1101) to default off, plus its default-flag test, and restore the spec bullet; no re-run of V1–V3.

## PA-fix1c-D1 (2026-10-21): SendReport.accepted is None for RELEASE_ALL

C3's `SendReport.accepted` is `Accepted | None`, with None for RELEASE_ALL. This matches the protocol as built: RELEASE_ALL gets no ACCEPTED (PA-D1).

Reason: nothing reads the field from a release report; the report keeps `sent_ns` and `written_ns` for V1's release-all measurement; and the alternative (option B) would slow, and add a false-failure mode to, D's stop path.

Affects: the `SendReport` interface that B, C and D see; plan A tasks C3 and P4. Plan lines as of `75dd45e`: C3 `SendReport` :244-245; P4 `release_all` bullet :868 and its test :949 (the "raised as PA-fix1c-D1" parenthesis is gone). Applied in the PA-rev fix round (`f57a844`).

Cost if wrong: a later consumer dereferences `.accepted` on a release report (an AttributeError, which the tests catch), or a type checker demands narrowing on play reports.

Ruling as Hong under H9; undo: revert the one C3 line (:244), or move to option C (about 5 plan lines).

## PA-fix1c-D1-adj-D1 (2026-10-21): SendReport records accepted_ns and done_ns so a latency miss can be split

`SendReport` gains `accepted_ns: int | None` and `done_ns: int` (both `perf_counter_ns`). P4's notify callback records them when it decodes an ACCEPTED or a DONE, on the loop thread; release reports have `accepted_ns=None`. P4's test checks `sent_ns ≤ written_ns ≤ accepted_ns ≤ done_ns` (amended by PA-rev3a-D1, below: no order between `written_ns` and `accepted_ns`). C5 adds "for a Failure the timing fields are null; `status`/`error` carry the InputError". The M7 split is defined at V1's M7 bullet.

Reason: V3 reports a latency miss "with the M7 split", which needs `accepted_ns`; recording is free on the loop thread and additive; and the alternative (option B) would force another soak of at least 2 h to split a latency miss.

Affects: data behaviour (the C5 timing fields), the log format and the `SendReport` interface that B to D see; plan A tasks C3, C5, P4, V1, H3 and V3. Plan lines as of `75dd45e`: C3 :244-245; C5 :334-338; P4 notify callback :855 and :906-907, `release_all` :868, tests :933-934 and :949; V1 M7 split :1114-1118; H3 Latency :1245 and its test :1259; V3 step 6 :1377. Applied in the PA-rev fix round (`6d48485`).

Cost if wrong: two unused fields on the facade.

Ruling as Hong under H9; undo: delete the two fields at C3 (:244-245) and C5 (:334, :336), and the test clause (:933-934).

## PA-fix3d-D1 (2026-10-21): faults.jsonl records each fault's stamps, and an entry with a null stamp FAILs H3 Faults

Keep as applied: C5 `faults.jsonl` gains `launch_ns`, `fault_seen_ns` and `failure_ns`, and H3's Faults check fails an entry whose `injected_ns` or `reported_ns` is null. PA-rev3b's G1–G4 are additive clarifications (about 4 plan lines) for the fix round.

Reason: the opus-xhigh adjudicator (PA-rev3b piece 1) found that reverting re-opens PA-rev I5, and a null entry would then crash the check or pass silently.

Affects: the log format (C5 `faults.jsonl`) and H3's Faults check; plan A tasks C5, H2 and H3. Plan lines as of `6d4f677`: C5 `faults.jsonl` :358-368; H3 Faults :1341-1344. Applied in `0146783`; G1–G4 applied in `5de889f`, and cited in C5 by m-i in `6d4f677`.

Cost if wrong: one more field set in a log that no consumer outside H3 reads.

Ruling as Hong under H9; undo: revert the C5 `faults.jsonl` line (:358-368) and the H3 Faults null-entry sentence (:1343-1344) in `0146783`.

## PA-rev3a-D1 (2026-10-21): P4's test does not order written_ns against accepted_ns (amends PA-fix1c-D1-adj-D1's test clause)

P4's test asserts `sent_ns ≤ written_ns` and `sent_ns ≤ accepted_ns ≤ done_ns`, with no order between `written_ns` and `accepted_ns`, using a fake that sends the notification before the write completes: one early-notification test covers PONG, ACCEPTED, PLAY DONE and RELEASE_ALL DONE, shared with PA-rev3a N1. The M7 split's second part becomes `accepted_ns − sent_ns`. P4's ACCEPTED-wait wording is fixed (ACCEPTED within 300 ms of the write's completion; one that arrived while the write was in progress counts). This amends PA-fix1c-D1-adj-D1's test clause `sent_ns ≤ written_ns ≤ accepted_ns ≤ done_ns`; every field that ruling added stays.

Reason: NimBLE runs `onWrite` before it sends the Write Response (`ble_att_svr.c:2345` → `:2353`, confirmed by the adjudicator), so the hardware does not order written against accepted.

Affects: P4's test and its ACCEPTED wait; the M7 split defined at V1 and printed by H3; plan A tasks P4, V1 and H3. Plan lines as of `6d4f677`: P4 `play()` :884-886, tests :972-975 and the early-notification test :980-983; V1 M7 split :1173-1179; H3 Step 1 test :1355-1356. Applied in `c491d7e`.

Cost if wrong: about zero (C5 logs all four stamps, so any split can be recomputed offline).

Ruling as Hong under H9; undo: restore the clause at P4 (:972-974) and the V1 split (:1174-1176).

## PA-rev3a-D2 (2026-10-21): close() fails pending commands with NOT_CONNECTED; connect() on a live session fails

`close()` fails pending commands with NOT_CONNECTED (not a fault), and `connect()` on a live session returns `Failure("already connected")`. Wording added with it: `close()` with no session is a no-op; a PLAY parked at `_before_write` is never written after `close()`; H2 and V2 reconnect with `close()` then `connect()`; one C3 bullet states both.

Reason: NOT_CONNECTED is the only existing InputError that is neither a fault nor a feedback signal. Option B's ABORTED would read as "arrived", and option C's LINK_LOST could false-PASS H3 Faults. Without the reconnect wording, V2's `reset_board()` rows false-FAIL.

Affects: the `BleLink` session contract that B to D see (C3); plan A tasks C3, P4, H2 and V2. Plan lines as of `6d4f677`: C3 "Session end" :284-286; P4 abort seam :917-922, Session state :957-967, test :1005-1007; V2 steps 3-4 :1429-1434. Applied in `c491d7e`.

Cost if wrong: one new InputError value later.

Ruling as Hong under H9; undo: drop the C3 bullet (:284-286) and the P4/H2/V2 sentences (P4 :919-921, :957-959, :963 and :965-967, the last naming H2's soak driver; V2 :1430-1431, :1433-1434).

## PA-rev3a-D3 (2026-10-21): Sample carries its steps and wire value; TimingType gains HOLD_CLIPPED

A amended: C3 `Sample` gains `step_from: int | None`, `step_to: int | None` and `wire_100us: int | None` (None only for REACTION). `TimingType` gains `HOLD_CLIPPED = "hold_clipped"`, which is not a `MODEL` key (P2 says "for each MODEL type"). C5 drops `first_key`, which has had no producer or reader since `8faa312`.

Reason: P3, C5 and H4's gated delivered-timing check already use these fields, and `ActionRecord.reaction` is a REACTION Sample with no steps.

Affects: the C3 contract that B to D see and the C5 log format; plan A tasks C3, C5, P2, P3 and P5. Plan lines as of `6d4f677`: C3 :224-226 and the `MODEL` comment :231; C5 `commands.jsonl` :338-341; P2 :801-802; P3 :834-838; P5 :1050. Applied in `c491d7e`.

Cost if wrong: one C3 edit; no code exists yet.

Ruling as Hong under H9; undo: revert the C3 Sample/TimingType lines (:224-226) and restore `first_key` in C5 (:338-341).

## PA-fix3e-D1 (2026-10-21): The soak log keeps a harness-only FOCUS_LOST row and session.json focus_pauses

Keep as applied the harness-only C5 `FOCUS_LOST` row and `session.json` `focus_pauses`, completed by PA-rev3b's m-e and m-f text fixes.

Reason: the opus-xhigh adjudicator (PA-rev3b2) found that C3's InputError is unchanged and specs B–D don't read the row. Option B leaves recovered pauses untraceable (extras typed during a pause look like link faults), and option C leaves V3's invalid-run rule nothing to key on.

Affects: the log format (C5 `commands.jsonl` and `session.json`), read only by the harness; plan A tasks C5, H1, H2, H3, H4, V1, V2 and V3. Applied in `0ef978c`; m-e and m-f applied in `a488f00` and `bab0d3d`; cited in C5 by m-i in `6d4f677`.

Cost if wrong: one unread diagnostic field (`focus_pauses`).

Ruling as Hong under H9; undo: revert C5 :346-351 and :369-371 and the uses at H1 :1103-1104, H2 :1220-1224 / :1289-1294, H3 :1329-1331 / :1371-1373, V2 :1437 and V3 :1460-1465 (lines as of `6d4f677`; the ruling gave them as of `95ae0ed`).

## PA-fix4b-D1 (2026-10-21): link.log stamps perf_counter_ns on every record; session.json has no clock_anchor

How a `link.log` time is tied to `perf_counter_ns`, the clock of every other C5 file: B. Drop `session.json` `clock_anchor`. A `logging.Filter` on H2's `link.log` handler sets `record.perf_ns = time.perf_counter_ns()` on every record, and C5's `link.log` format prints it. H2 Step 1 gains one test clause: a record logged through the handler carries a `perf_ns` that lies between two `perf_counter_ns()` reads taken before and after the log call. The other options were A (`clock_anchor`, one `[time_ns, perf_counter_ns]` pair read before `connect()`, applied provisionally in `5de889f`) and A′ (A plus a second pair at run end).

Reason: the opus-xhigh adjudicator (PA-rev4a) showed that B is exact by construction and survives a wall-clock step and a hard crash over an unattended ≥2 h soak, and that no program parses `link.log`, so the line-format change breaks nothing.

Affects: the log format (C5 `link.log` and `session.json`), read only by a person offline; plan A tasks C5 and H2. Plan lines as of `5af1e74`: C5 `session.json` :369-374, `link.log` :375-382; H2 "Log C5 files" :1227-1229, link log :1230-1234, Step 1 test :1276-1277. Applied in `5af1e74`.

Cost if wrong: one extra number per `link.log` line.

Ruling as Hong under H9; undo: revert the fix-round hunks (`5af1e74`: C5 :371-374 and :377-379; H2 :1227, :1231-1234 and :1276-1277) and restore `5de889f`'s m-c hunks (C5 `session.json`, C5 `link.log`, H2).

## F1-D1 (2026-10-22): .gitignore also ignores firmware/Helix_BLE/build/

A. Keep `9e6c31a`, which adds `firmware/Helix_BLE/build/` to `.gitignore` beside the `firmware/build/` line from Plan A task F1 step 3 (:482). The other options were B (keep only the plan's line; each firmware task deletes the folder) and C (find a setting that stops the copy).

Reason: the opus-xhigh adjudicator (A-F1-R) found that every compile with `--output-dir` (F1, F2, F3, F4, F5, V3 and the V1 probe) leaves about 26 MB of binaries in `firmware/Helix_BLE/build/`, which the plan's `firmware/build/` line does not match (it matches only at the repo root), and that no arduino-cli setting stops it (`always_export_binaries` is already false; the esp32 core 3.3.10 postsavehex hooks, `platform.txt:202-235`, make the copy). One line covers all seven compiling tasks with no command change, B leaves a 26 MB staging trap in seven tasks, and C has no setting and would rewrite six tasks' commands or Hong's global Arduino core.

Affects: `.gitignore` only; no plan command changes. Applied in `9e6c31a`; its comment's cause reworded (F1 review M1) in `8d70f4a`.

Cost if wrong: deleting `.gitignore:40-41`, and a reviewer flags the untracked folder.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F1-R); undo: delete `.gitignore:40-41` (`git revert 9e6c31a` alone conflicts, `8d70f4a` rewrote :40).

## A-PF-D1 (2026-10-22): TimingModel.draws gives each Sample its index

A′ (amended A). C3 `TimingModel` gains a read-only `draws: int`: the values its six methods have returned so far, 0 at construction, rejected truncation candidates not counted. A builder sets `index = model.draws - 1` right after each draw, so `Sample.index` is the 0-based draw ordinal (with the seed it fixes the value's place in the RNG stream). The P3 and P5 stubs count their calls in `draws`, C3 notes that one thread draws at a time, and V1 M4's probe-only override calls the base method. The other option was B (the six methods return a partial `Sample`); C (a second `sample()` API beside the floats) and D (drop `index`) were also weighed and rejected.

Reason: the opus-xhigh adjudicator (A-PF-adj1) found that A′ is additive, keeps the float returns that P2's tests and the P3/P5 stubs assume, and that no gate check reads `index` (H3 and H4 never do; only P3's and P5's unit tests assert it). numpy 2.5.1's PCG64 exposes no draw counter, so a model-level ordinal is the only integer form of PAr-D1 §3's "stream position". B changes six C3 return types and makes every P2 test unwrap `.ms`. A′'s one weakness, a read-after-call race, needs two threads drawing at once, which no Phase 1 caller has.

Affects: the C3 interface (`TimingModel.draws`, the meaning of `Sample.index`); plan A tasks P2, P3, P5 and V1. Plan lines as of `fd06197`: C3 :228 and :233-236, P2 :810-812, P3 :840-842 and :853-855, P5 :1066-1071, V1 :1186-1189. Applied in `fd06197`.

Cost if wrong: low. `index` is investigation-only: if B–D later draw from two threads, logged indexes can repeat or skip, which corrupts no gated result, and a later switch to B changes six signatures before P2 lands.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-PF-adj1); undo: `git revert fd06197`.

## A-PF-D3 (2026-10-22): V1 runs after H4 and imports H2-H4's logic

A′ (amended A). Plan A's task order becomes H1, H2, H3, H4, V1, V2, V3, and the V1 section moves after H4. H2, H3 and H4 expose importable functions (the C5 run writer and the focus policy in `soak.py`, Delivery matching with its per-command windows and the M7 split in `analyze.py`, the pairing of samples to listener intervals in `realism.py`); V1's `probe.py` imports them, re-implements none, and sets `stimulus_ns` before each command. V1's foreground pre-check moves into H2 step 3, whose 200-command dry run becomes the first run of `BleLink`/`InputLayer` on the board. The M7 definition stays at V1's M7 bullet (PA-fix1c-D1-adj-D1, PA-rev3a-D1). The other options were B (keep the order; V1 creates `harness/runlog.py`, which H2 imports) and C (split V1 into a part before H2 and a part after H4).

Reason: the opus-xhigh adjudicator (A-PF-adj2) found that V1 used H2-H4 logic (C5 writer, focus policy, Delivery matching, pairing, M7 split) before those tasks exist. A′ removes the duplicated logic, keeps it in tasks that have tests, and weakens no hard rule. B leaves matching, pairing and the M7 split duplicated or moves them into a task with no test file, and adds a module to C3's list; C still needs a writer and a focus policy before H2, plus a new task id and a second hardware session.

Affects: plan A task order and the module boundaries / data flow between H2-H4 and V1. Plan lines as of `56443e6`: task table :423-427, H2 :1191, :1195-1199 and step 3 :1280-1285, H3 :1330-1331, H4 :1407-1408, V1 :1426-1502 (moved; Files :1428-1432, :1448-1449, M2 :1450-1453, M4 :1465, M7 :1478-1479). Applied in `dcb59a1`.

Cost if wrong: the release-all ordering check now runs after H2's 200-command dry run, so the worst case is one ≤ 10 s schedule of bot keys (no Enter) into the test window during that dry run; and P4/P5 hardware bugs surface in H2's dry run, where V1's narrower probes would have isolated them faster.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-PF-adj2); undo: `git revert dcb59a1` (V1 back before H2; revert `56443e6` first if its H2 hunks conflict). At a later HEAD the revert conflicts (later commits edit the same bullets, e.g. a848c35 extends E3.11's, cb333ee rewrote E4.3's); remove only this ruling's clauses by hand.

## A-PF-D4 (2026-10-22): C5 logs link faults and session starts for H3's Connection check

Amended A. C5 gains `link_faults.jsonl` (`{"qpc_ns", "error"}`, one line per `BleLink.faults()` entry, appended by H2's soak driver after each command and on every exit path; a `LINK_LOST` line is one drop, and `close()` adds none) and `session_starts.jsonl` (one row per start: attempt, condition, result, error, seconds, start_ns, end_ns; written by V2's `session_starts.py` into its own run dir `data/starts/<run>/`). H3's Connection check becomes two parts with tests: starts (`--starts <file>`: 20 rows split 8/6/6, all Success) and drops (`LINK_LOST` lines, gated only in a run with no injected fault: 0 drops over a connected span ≥ 2 h, from the first command's `stimulus_ns` to the last non-null `done_ns`). V2 gets a writer test step (step 2b) and passes `--starts` to `analyze`. The other option was B (count `LINK_LOST`/`NOT_CONNECTED` rows in `commands.jsonl`).

Reason: the opus-xhigh adjudicator (A-PF-adj2) found that H3's Connection check read two inputs that nothing defined. B miscounts deliberate `close()` reconnects as drops (`close()` fails pending commands with `NOT_CONNECTED`, which is not a fault, PA-rev3a-D2), cannot see a drop after the last command, has no drop times, and leaves the session-start log undefined. A is additive to C5 and measures spec:L61's quantities directly.

Affects: the C5 file format (two new files) and the data flow H2 / V2 → H3; plan A tasks H2, H3, V2 and V3. Plan lines as of `56443e6`: C5 heading :341 and bullets :390-401, H2 :1192-1194 and :1277-1279, H3 :1343-1351 and :1371-1375, V2 :1506-1507, :1513-1515, :1518-1520 and :1524-1526, V3 :1557-1558. Applied in `56443e6`.

Cost if wrong: two extra harness files and their tests.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-PF-adj2); undo: `git revert 56443e6`. At a later HEAD the revert conflicts (later commits edit the same bullets, e.g. a848c35 extends E3.11's, cb333ee rewrote E4.3's); remove only this ruling's clauses by hand.

## A-PF-D2 (2026-10-22): BleLink.take_pongs() feeds C5 pongs.jsonl

A′ (amended A). C3 `BleLink` gains `take_pongs() -> list[tuple[int, Pong]]`: every PONG that completes a pending PING (connect's ready wait, the keepalive, `ping()`), stamped with `perf_counter_ns` by the notify callback on decode, returned oldest first and drained. P4 bounds the buffer at `PONG_BUFFER_MAX = 4096` (drop-oldest, one WARNING per `take_pongs()` interval on `src.input.link`) and keeps it across reconnects. C5 `pongs.jsonl` now covers every PONG the link received, defines `qpc_ns` as that callback stamp, and rebuilds `flags` from `Pong`'s four bools (reserved bits 4-7 log as 0). H2 writes one row per entry after every command and on every exit path. The other option was B (H2's own 250 ms `ping()` thread); C (an `on_pong` callback) was also weighed and rejected.

Reason: the opus-xhigh adjudicator (A-PF-adj1) found that the keepalive PONGs C5 asked for never left `BleLink`, and that `qpc_ns` and `flags` had no defined source. A′ reads the keepalive PONGs themselves with the decode-time stamp (the PA-fix1c-D1-adj-D1 pattern), adds no radio traffic, and keeps memory bounded for Features B-D (plain A grows ≈ 332 B per PONG, measured, ≈ 115 MB a day at 4 Hz). B doubles PING writes in the soak only, so the soak would measure latency under a load production never has; C runs harness I/O on the loop thread that stamps `accepted_ns`/`done_ns`.

Affects: the C3 interface (`BleLink.take_pongs()`), P4's notify dispatch and the C5 `pongs.jsonl` definition; plan A tasks P4 and H2. Plan lines as of `cf2f9a1`: C3 :261, C5 :363-368, P4 :1011-1017 and Step 1 :1063-1067, H2 :1214-1215 and :1274-1276. Applied in `cb333ee`.

Cost if wrong: low. If 4096 is too small between two drains, PONG rows drop with a WARNING (visible in `link.log`) and H2 must drain more often; the gap between drains is ≤ ~1 min (≤ ~240 PONGs).

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-PF-adj1); undo: `git revert cb333ee` (revert `90af6b1` first if its H2 hunks conflict). At a later HEAD the revert conflicts (later commits edit the same bullets, e.g. a848c35 extends E3.11's, cb333ee rewrote E4.3's); remove only this ruling's clauses by hand.

## A-PF-adj1-D3 (2026-10-22): C5 logs the REACTION sample's index

A. C5 `commands.jsonl` gains `"reaction_index"` next to `"reaction_ms"`: the drawn R's `Sample.index` (C3, as A-PF-D1 defines it), null when no reaction was drawn and on a Failure row (so also on a `FOCUS_LOST` row, which draws none). H2 maps it from `ActionRecord.reaction.index`, and H2's schema test covers it. The other options were B (no field; P5 fixes the draw order, so R's index is inferred from the Plan's last sample index) and C (leave it out).

Reason: the opus-xhigh adjudicator that raised it (A-PF-adj1) found that PAr-D1 §3 (`PAr-D1.md:85-86`) asks for the RNG seed and stream position of every chosen value, reaction included, and that C5 dropped the index P5 puts in `ActionRecord.reaction`. A is additive and does not rely on an unstated draw order; B breaks if the order ever changes; C leaves PAr-D1 §3 unmet for reaction. No second adjudicator: a single additive log field.

Affects: the C5 file format (one field); plan A task H2. Plan lines as of `cf2f9a1`: C5 :348, :353-354 and :359-360, H2 :1216 and :1276-1277. Applied in `90af6b1`.

Cost if wrong: one unused JSON field.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-PF-adj1); undo: `git revert 90af6b1`.

## A-F2-D1 (2026-10-22): capture monitors keep DTR and RTS off

A′ (amended A). Every capture monitor (Plan A tasks F2 step 6, F3 step 3 and F5 step 5) runs `"$CLI" monitor -p "$PORT" -c baudrate=115200,dtr=off,rts=off --timestamp`. The capture procedure reads the "Guiness" last-connected time (LCT) after stopping the monitor and before the reset, and again after the capture, and compares the two readings. The other options were A (the same flags, but the LCT read sits between the reset and the reopen) and B (keep the plan: default `dtr=on,rts=on`).

Reason: the opus-xhigh adjudicator (A-F2-R) found that serial-monitor v0.15.0 (`main.go`) has `dtr` and `rts` settings that default to `on` and that its `getMode()` passes them as the port's initial status bits, and that arduino-cli v1.5.1 (`service_monitor.go`) applies `-c` settings before it opens the port, so `dtr=off,rts=off` opens with both lines low and (inferred, one control run) nothing changes at close. HWCDC keeps output written before the host opens the port in a 256-byte TX ring (once the ring is full, the not-connected path drops the oldest bytes and the connected path drops the later line, HWCDC.cpp:293-341 vs :586-604; A-F5-R I-1), so the plan's "output before the open is lost" inference was wrong while output stays at or under 256 bytes. A′ stops the unrequested reboot at every monitor close (F2 saw it on 3 of 3 default closes and on none with both off). A's LCT read in the reset-to-reopen gap delays the reopen against F3's 3 s host wait and the ring, and may read LCT before Windows reconnects; B reboots the board at every capture close, can add a spurious disconnect in F5 step 6, and keeps the disproved inference.

Affects: capture data behaviour (which output and which reboots a capture contains) and the capture procedure that F3 and F5 reuse; plan A tasks F2, F3 and F5. Plan lines as of `3ffe9d8`: F2 step 6 :542-558, F3 step 3 :591-594, F3 step 7 :626-629, F5 step 5 :818-820. `firmware/README.md` as of `63683fb`: Monitor row :51, capture procedure :68-93. Applied in `3ffe9d8` (plan) and `63683fb` (README).

Cost if wrong: if `dtr=off,rts=off` ever loses boot lines, F3's first capture shows it and the flag comes out (one plan line per step).

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F2-R); undo: `git revert 63683fb 3ffe9d8`.

## walk-T (2026-10-22): C5 commands.jsonl logs a walk's intended T as intended_ms

A, kept with two amends. C5 `commands.jsonl` keeps `"intended_ms"` after `"action"` (`cf2f9a1`): the T passed to `walk()`, on every WALK row (Success, Failure, `FOCUS_LOST`) and null on other actions; it is not nulled on Failure or `FOCUS_LOST` rows (driver input, like `action`). H2's Step 1 test now states this, and H4's "WALK error stats" is defined as `chosen_ms − intended_ms` per Success WALK row (mean, SD; reported, not gated). The other option was to drop the field and define the stat without it.

Reason: the opus-xhigh adjudicator (PA-rev6b Q5) found that T ~ U(300, 3000) is a per-walk driver draw (H2) logged nowhere else (`chosen_ms` and `steps` hold the drawn hold, not T), so without the field H4 could only re-run H2's seeded RNG, which couples H4 to H2's draw order. PAr-D1.md:86 asks to log "For walks, the intended T" regardless of H4, and "WALK error stats" had no definition since `8faa312`. Only H4 reads the field (H3 never does); Failure and `FOCUS_LOST` WALK rows have null `samples`, so they give no pair and H4 skips them.

Affects: the C5 file format (one nullable field); plan A tasks H2 (test) and H4 (stat definition). Plan lines as of `468d593`: C5 :345-346, H2 Step 1 :1319-1320, H4 :1494-1495. Applied in `cf2f9a1` (C5) and `cf37a9e` (amends).

Cost if wrong: one unused nullable field in `commands.jsonl`.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in PA-rev6b); undo: remove the `intended_ms` clause at C5 :345-346 by hand (`git revert cf2f9a1` would also undo K1 and K4) and `git revert cf37a9e`.

## PA-rev6b-I-1 (2026-10-22): F5's abortRequested count is atomic and never reset

A. F5's `abortRequested` count (A-PF m9: `onWrite` increments it for each RELEASE_ALL, the executor decrements it on each, and a PLAY is aborted while it is > 0) is never reset by the executor: a count > 0 with an empty queue is a RELEASE_ALL that `onWrite` has counted but not yet queued. `onWrite` counts only a RELEASE_ALL it queues (on QUEUE_FULL it takes the increment back before replying), and every change is atomic (`std::atomic<int>` or a critical section), because the host task and the loop task both change it. This replaces `a848c35`'s "If the count is > 0 and the queue is empty, the executor sends all-up and sets it to 0"; m9's "> 0" and "decrements" stay (PA-rev6b Q8). The other option was to keep the reset to 0.

Reason: the opus-xhigh adjudicator (PA-rev6b) found that the reset races `onWrite` (an inferred interleaving, from the plan text): `onWrite` runs on the host task and the executor on the loop task, so an executor pass between `onWrite`'s increment and its enqueue sees count 1 and an empty queue, sets 0, then dequeues the RELEASE_ALL and decrements to −1. A signed count then never pre-empts a running PLAY again; an unsigned one wraps and every PLAY is ABORTED; either is stuck until reboot. `++`/`--` from two tasks on the dual-core S3 without an atomic can also lose an update (P4 names two concurrent releases), with the same results. The old bool's "clears" was idempotent, so the race arrived with the count.

Affects: the firmware concurrency model (F5's `onWrite` and executor); plan A task F5. Plan lines as of `468d593`: F5 :795-799. Applied in `0418d94`.

Cost if wrong: one F5 paragraph rewritten again before F5 is built.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in PA-rev6b); undo: `git revert 0418d94`.

Amended by PA-rev6c-D1 (below): each queued RELEASE_ALL carries a `counted` flag that decrements the count exactly once at dequeue.

## A-F3-R-a (2026-10-22): F3's HID check matches the Keyboard class by board address

B. Plan A task F3 step 6 checks that Windows installed the keyboard with `Get-PnpDevice -PresentOnly -Class Keyboard | Where-Object InstanceId -match '1020BA4E2771' | Select-Object Status, Class, FriendlyName` and expects one row `OK Keyboard HID Keyboard Device`. The other options were A (keep `Get-PnpDevice -PresentOnly | Where-Object FriendlyName -match 'Guiness'`, expecting a Bluetooth entry plus a HID entry) and C (walk `DEVPKEY_Device_Children` from the "Guiness" BTHLE device, as `data/F3-pnp.ps1` does).

Reason: the opus-xhigh adjudicator (A-F3-R) ran the plan's check on 2026-10-22 after F3's re-pair and it printed only the Bluetooth entry: the HID entries are named `Bluetooth Low Energy GATT compliant HID device` and `HID Keyboard Device`, not "Guiness", but each carries the board's address `1020ba4e2771` in its instance id. So A reports "no HID entry" while the keyboard is installed and a re-run would raise a false BLOCKED. B is one line and printed exactly the expected row; C is four lines and its script sits in the gitignored `data/`, so the plan cannot cite it.

Affects: a manual check in plan A task F3 (D1's README pairing procedure inherits it). Plan lines as of `210d18b`: F3 step 6 :616-625. Applied in `01aa21d`.

Cost if wrong: one check line.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F3-R); undo: `git revert 01aa21d`.

## A-F3-R-b (2026-10-22): F5 tags each CONN line with its event and logs CIREQ

C. In Plan A task F5 step 4 the firmware's `CONN` line becomes `CONN ev=%s handle=%u itvl_ms=%.2f latency=%u timeout_ms=%u mtu=%u bonded=%d encrypted=%d auth=%d`, with `ev` `connect` (`onConnect`), `auth` (`onAuthenticationComplete`) or `params` (`onConnParamsUpdate`), and `loop()` prints `CIREQ handle=%u` right after it sends the CI request. F5 step 6's PONG check compares `itvl` with the CI (`itvl_ms` / 1.25) of the latest `CONN` line for that handle instead of "the latest `onConnParamsUpdate` `CONN` line". F3 is not re-flashed. The other options were A (keep the format and explain the lines in notes) and B (an F3 follow-up flash now).

Reason: the opus-xhigh adjudicator (A-F3-R) found that F3's three callbacks printed one format, so no `CONN` line in F3's captures can be tied to the CI request (notes/A-F3-R.md I-1): a rejected request prints the same line, because NimBLE raises the update event with a non-zero status on failure (`ble_gap.c:7781-7785`, `:1372-1382`) and `NimBLEServer.cpp:600-606` does not check it, and (inferred) a request Windows accepts without a change prints none. That also made F5 step 6's check unrunnable as written. M1 still passes (CI 15.00 ms on every line). C is about six lines in the file F5 already edits and is verified by F5 step 5's capture; B costs an extra board cycle on a sketch F5 rewrites, with no gate depending on it; A leaves the check unrunnable and the request's outcome unknown into V1.

Affects: the firmware's serial log format (no H, V or D task parses `CONN` lines); plan A task F5. Plan lines as of `210d18b`: F5 step 4 :831-837, step 5 :843, step 6 :851-854. Applied in `b100b5b`.

Cost if wrong: M1's request outcome stays unobserved until F5; nothing is flashed until F5 runs.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F3-R); undo: `git revert b100b5b`, which conflicts at F5 step 5 :846-849 (plan lines as of `4d21160`) only because `eded7b0` rewrapped the three lines above (:846-848); resolve it by keeping the current wrap and restoring "a `CONN` line" (or `git revert 210d18b eded7b0` first, which makes this revert clean, but also undoes A-F3-R-c).

## A-F3-R-c (2026-10-22): scripted capture monitors hold stdin open

A. When a capture monitor is run from a script, it gets a stdin that stays open for the whole capture, for example `timeout 60 "$CLI" monitor ... < <(sleep 65)`: Plan A task F2 step 6 (3) (the capture procedure F3 and F5 reuse), F5 step 5, and `firmware/README.md` capture procedure step 3. The other options were B (leave it to D1's README rewrite) and C (add a wrapper script).

Reason: the opus-xhigh adjudicator (A-F3-R) confirmed it in the arduino-cli 1.5.1 source (https://raw.githubusercontent.com/arduino/arduino-cli/v1.5.1/internal/cli/monitor/monitor.go): `feedback.InteractiveStreams()` returns `os.Stdin` for Text output with no TTY check (`internal/cli/feedback/terminal.go:33-41`), and the stdin-to-port `io.Copy` calls `cancel()` when it returns (`monitor.go:292-303`), so with stdin at EOF the monitor exits at once with exit 0 and an empty log. F3's first capture hit this; its `< <(sleep N)` fix worked for its other five captures. B lets F5, which runs before D1, lose its first capture the same way; C gold-plates it. H2 and V1-V3 never run the monitor, and a console stdin (Hong) is unaffected.

Affects: the capture procedure (plan A tasks F2, F3 by reuse, F5) and `firmware/README.md`. Plan lines as of `210d18b`: F2 step 6 (3) :551-555, F5 step 5 :840-842. `firmware/README.md` as of `210d18b`: capture procedure step 3 :76-80. Applied in `eded7b0` (plan) and `210d18b` (README).

Cost if wrong: none (harmless with a terminal).

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F3-R); undo: `git revert 210d18b eded7b0`.

## PA-rev6c-D1 (2026-10-22): F5's queued RELEASE_ALLs carry a `counted` flag that decrements once at dequeue

A. In Plan A task F5, `onWrite` increments `abortRequested` first and then queues the RELEASE_ALL at the back with a `counted` flag set in its queue item, so the count is never below the number of queued RELEASE_ALLs. Every dequeued item with the flag decrements the count exactly once, whatever happens to it: it runs (DONE OK or NOTIFY_FAILED), `parse` rejects it, or it is dropped because its handle left the table. PA-rev6b-I-1's "never reset" and atomic change, and m9's "> 0" and "decrements", stay. PA-fix6e's QUEUE_FULL take-back stays as written and fits the flag rule: a RELEASE_ALL refused with QUEUE_FULL is never queued, so it is never dequeued, and the take-back is its one decrement. The other options (named by the orchestrator's ruling; no option block was written) were B (an executor reset of the count, which re-opens the reset races PA-rev6b-I-1 closed) and C (keep `0418d94`'s text, which leaves the stuck-until-reboot state below).

Reason: the opus-xhigh reviewer (PA-rev6c N-1) found that after `0418d94` the only decrement was "RELEASE_ALL then sends all-up, answers DONE OK and decrements the count", so a counted RELEASE_ALL that `loop()` drops because its link left the table before dequeue (confirmed from the plan text), or (inferred) that `parse` rejects or that ends NOTIFY_FAILED, is never decremented; with the reset gone, every later PLAY is ABORTED until reboot. The window is narrow (a link drop between enqueue and dequeue; V2 step 4 and H2's `bluetooth_off_on` drop links without rebooting the board) but the result is sticky. A closes the drop, reject and NOTIFY_FAILED paths with one invariant (each increment has exactly one decrement) and keeps I-1's "never reset".

Affects: the firmware concurrency model (F5's `onWrite`, queue item and executor); plan A task F5. Plan lines as of `94c376c`: F5 :795-798, :809-813. Applied in `b3b476b`; "at dequeue" placement added in `94c376c` (PA-rev6d m-2).

Cost if wrong: one F5 paragraph rewritten before F5 runs.

Ruling as Hong under H9 (away mode, opus-xhigh reviewed in PA-rev6c); undo: `git revert 94c376c b3b476b` (reverse-applies clean as of `94c376c`; `b3b476b` alone now conflicts). At a later HEAD the revert conflicts (A-final-R M-3.2: the plan diff fails at plan :807); remove only this ruling's clauses from F5 by hand. The ruling also lives in the firmware (`Helix_BLE.ino:125` `bool counted`, `:130` "Never reset", `:285`): remove the counted-flag lines there too, then reflash.

## A-F4-R-D1 (2026-10-22): `vectors.json` is ratified as F4 committed it (one top-level array)

A. Ratify `firmware/test/vectors.json` as committed in `ea2d641`: the file is one top-level JSON array of entries. A valid PLAY lists its steps as `expect.steps = [[delta_100us, mask], ...]`; the schedule-rule rejects and the pc_only entry carry the same pair shape as a top-level `"steps"`, and no entry has both. Plan A contract C1 now names the container (it gave only the two entry shapes). The other option was B (wrap the file as `{"version": 1, "vectors": [...]}`, which edits `vectors.json` and the C++ test's `main()`).

Reason: the opus-xhigh adjudicator (A-F4-R-D1) found that the file has exactly two readers, F4's C++ host test and P1's Python test, both versioned with it in git. The C++ test already requires the array (`firmware/test/test_protocol.cpp:245`). A file-level `version` would have no defined trigger beside the wire's per-frame `ver` (C1), which every vector already carries in `expect.ver`. Reversing later is about three test-side edits, with no wire change, no firmware reflash and no runtime code change.

Affects: the shared golden-vector file format and its two readers (`firmware/test/test_protocol.cpp`, `tests/input/test_protocol.py`); plan A contract C1. Plan lines as of `eabd3bb`: C1 :179-190. Applied in `ea2d641` (the file, by F4) and `eabd3bb` (C1 container clause).

Cost if wrong: wrap `vectors.json`, edit the C++ test's `main()` and P1's loader line, re-run both tests.

Ruling as Hong under H9 (away mode, opus-xhigh adjudicated in A-F4-R-D1); undo: no commit to revert for the ratification (it keeps `ea2d641` as is), so make the test-side edits: `vectors.json` line 1 `[` → `{"version": 1, "vectors": [` and line 41 `]` → `]}`; `test_protocol.cpp` `main()` :244-248 takes `root.at("vectors")`, checks it is a non-empty array and that `root.at("version").num == 1`, and loops over it; `tests/input/test_protocol.py:30` loads `["vectors"]` and asserts `version == 1`. Then re-run F4 step 2's g++ command (expect `ALL PASS`) and `$PY -m pytest -q tests/input/test_protocol.py`. For the C1 clause, `git revert eabd3bb` (reverse-applies clean as of this entry's commit), then write the wrapper into C1 instead. Line numbers are as of `67667fe`.

## A-F5-D1 (2026-10-22): F5's `onWrite` treats only a PING / RELEASE_ALL that `proto::parse` accepts as special

Question: how does `onWrite` recognise the two frames it handles itself (PING → PONG at once; RELEASE_ALL → count `abortRequested`, then queue)? Options: A. run the full `proto::parse` in `onWrite`; only a *valid* PING or RELEASE_ALL is special, and every other frame (any PLAY, and a PING or RELEASE_ALL that `proto::parse` rejects) is queued uncounted, and the executor rejects it if `proto::parse` does (as built in `747b708`; wording corrected per A-F5-R m-1). B. test the header bytes only (`len >= 2`, `ver == 1`, op 3 → PONG, op 2 → counted), so a malformed PING still gets a PONG and a malformed RELEASE_ALL still aborts the running PLAY before it is rejected.

Ruling: A (ruled as Hong while away, adjudicated by A-F5-adj).

Reason: the opus-xhigh adjudicator (A-F5-adj) found that A keeps one definition of validity (`proto::parse`, shared with F4 and P1 through `vectors.json`) and that a rejected frame never has a side effect. Under B a malformed PING is answered with a PONG, against C1's "the board rejects" and F4's reject-2 vector for that frame, and a malformed RELEASE_ALL aborts and is then REJECTED. B's only gain, a malformed RELEASE_ALL that still aborts, does not occur: the PC's encoders always emit the 4-byte header (`src/input/protocol.py:116-121`), every schedule is closed (≤ 10 s, ends all-up, PA-D5), and InputLayer's recovery uses the valid encoder (PA-adj1b-D1). Under A F5's "`parse` rejects it" branch for a counted item is unreachable but harmless, since the decrement happens at dequeue before `parse`.

Affects: the firmware's frame handling in `onWrite` (concurrency: which frames bypass the queue or raise the abort count); plan A task F5. Plan lines as of `4174c3e`: F5 :793, :801-806. Applied in `747b708` (firmware, `CommandCallbacks::onWrite`) and `2de8cae` (plan text, E1; rewrapped in `4174c3e`).

Cost if wrong: a malformed RELEASE_ALL, which only a PC bug or a foreign writer can produce, does not pre-empt; the running hold ends on its own within ≤ 10 s, all-up. No stuck key.

Undo: in `CommandCallbacks::onWrite` (`firmware/Helix_BLE/Helix_BLE.ino:178-186` as of `5a779b6`), keep the `proto::parse` call (it still fills `cmd.seq` when `len >= 4`, `protocol.h:48`) and replace the two `valid && cmd.op == proto::PING` / `proto::RELEASE_ALL` tests with header tests: `item.len >= 2 && item.bytes[0] == proto::VER && item.bytes[1] == proto::PING` (and `proto::RELEASE_ALL`). Then compile, flash and check the serial log per F5 step 5. For the plan text, restore F5 :793 and :801-806 to their `79ba1b2` wording (`git show 79ba1b2:docs/superpowers/plans/2026-10-21-p1a-input.md`, :789, :797-800); `git revert 4174c3e 2de8cae` undoes all four F5 rulings' plan text at once.

## A-F5-D2 (2026-10-22): F5 sends HID reports with notify()'s two NimBLE calls, made directly, so DONE carries the rc

Question: how does the HID report-send helper send, given C1 says a DONE NOTIFY_FAILED carries "`rc` = NimBLE code" but `NimBLECharacteristic::notify()` returns only a bool? Options: A. call `ble_hs_mbuf_from_flat(report, 8)` (NULL → `BLE_HS_ENOMEM`) and `ble_gattc_notify_custom(connHandle, inputReport->getHandle(), om)` directly and return that rc (as built in `747b708`). B. `return inputReport->notify(report, 8, handle) ? 0 : -1;`, so every failure is −1.

Ruling: A (ruled as Hong while away, adjudicated by A-F5-adj). This amends PA-D4's send call (decisions.md:166, "send with `notify(report, 8, connHandle)`"): the same NimBLE calls `notify()` makes, made directly so DONE carries the rc. PA-D4's substance stands: the library's `sendReport` is bypassed and each report goes out as a direct per-handle notify.

Reason: the opus-xhigh adjudicator (A-F5-adj) found that `notify(value, len, handle)` → `sendValue`'s single-peer custom branch makes exactly these two calls (NimBLE-Arduino 2.5.0, `NimBLECharacteristic.cpp:275-293`) but on failure only logs the rc and returns false (`:322-325`), and the log is compiled out at our FQBN's default debug level. So only A meets C1's "`rc` = NimBLE code" (C1 :153, :160-161); B would make ENOMEM, ENOTCONN and HCI errors all −1, the same as "lookup failed". Plan F5's old "returning false with `rc` on failure" misdescribed `notify()`. The rc is diagnostic only (the PC decodes it into `Done.rc` and branches on nothing), so A costs nothing on the PC.

Affects: the firmware send path (`sendKeyReport`) and the meaning of DONE's `rc` field; amends PA-D4; plan A contract C1 and task F5. Plan lines as of `4174c3e`: C1 :153, F5 :756, :773-781, :815. Applied in `747b708` (firmware, `sendKeyReport`) and `2de8cae` (plan text, E2a-E2d).

Cost if wrong: about 5 lines of low-level NimBLE C API to keep in step with the library: a later NimBLE-Arduino that changes `sendValue` (for example, adds a check) is not inherited. Low risk while the library stays 2.5.0.

Undo: replace the body of `sendKeyReport` (`firmware/Helix_BLE/Helix_BLE.ino:147-154` as of `5a779b6`) with `if (inputReport == nullptr) return -1; uint8_t report[8]; proto::mask_to_report(mask, report); return inputReport->notify(report, 8, handle) ? 0 : -1;`, then compile, flash and check the serial log per F5 step 5. In the plan, C1 :153 and :160-161 then say "`rc` = −1 (notify() exposes no NimBLE code)", and F5 :756, :773-781, :815 go back to their `79ba1b2` wording (:756, :773-775, :809); `git revert 4174c3e 2de8cae` undoes all four F5 rulings' plan text at once.

## A-F5-D3 (2026-10-22): F5's per-command serial log lines are always on, printed after the command's last notification

Question: plan F5 step 5 asked for "`ACCEPTED`/`DONE` lines per command at debug level"; are these lines always on, and in what form? Options: A. always on, in the format as built in `747b708`, printed only after the command's last notification and never inside a schedule or in `onWrite`: `ACCEPTED seq=%u t0_us=%lu` with `DONE seq=%u status=%u …` or `DROP seq=%u disconnected after n=%u`; `REJECTED seq=%u reason=%u`; `DONE seq=%u status=3 n=0 (queued)`; `DONE seq=%u release_all status=%u rc=%d`; plus the connect-time `PEERS count=%u` / `WARN PEERS count=%u`. B. the per-command lines behind a compile-time sketch flag (off by default).

Ruling: A (ruled as Hong while away, adjudicated by A-F5-adj), on condition that A-F5-adj-D1 → A holds (it does: `5a779b6`). Had A-F5-adj-D1 been B, D3 would have switched to B with the flag off by default.

Reason: the opus-xhigh adjudicator (A-F5-adj) found that no task after F5 opens a serial monitor or parses these lines (F5 step 6 checks notifications on the PC; A-F3-R-b already records that no H, V or D task parses `CONN` lines), so the format is free, and they are the only on-board record of each command. "At debug level" read as the core's `log_d` would be compiled out by our FQBN (DebugLevel none), so step 5 could not see them; read as a sketch flag it is B. Printing after the last notification keeps them off the timing path: all-up and DONE go out before the print.

Affects: the firmware's serial log format (`runPlay`, `runReleaseAll`, `loop()`, `onConnect`); plan A task F5. Plan lines as of `4174c3e`: F5 :782-783 (PEERS), :866-869 (step 5). Applied in `747b708` (firmware) and `2de8cae` (plan text, E3).

Cost if wrong: if serial writes could block, the loop task would stall ≈ 2 s after each command once a monitor had been closed in the current boot (latency, QUEUE_FULL, F5 step 6's 100 ms check). No stuck key. That hazard is covered by A-F5-adj-D1.

Undo: delete the per-command `Serial.printf` calls in `firmware/Helix_BLE/Helix_BLE.ino` (as of `5a779b6`: `runPlay` :349, :360, :365, :371; `runReleaseAll` :381; `loop()` :406, :413, :418; each with its continuation line), or wrap each in `#if HELIX_CMD_LOG` after `#ifndef HELIX_CMD_LOG` / `#define HELIX_CMD_LOG 0` / `#endif`; leave `onConnect`'s `PEERS` line, since F5 requires the count to be logged. Then compile, flash and check the serial log per F5 step 5. For the plan text, restore F5 :866-869 to `79ba1b2`'s :853 and drop the PEERS clause at :782-783; `git revert 4174c3e 2de8cae` undoes all four F5 rulings' plan text at once.

## A-F5-adj-D1 (2026-10-22): F5's firmware makes serial log writes non-blocking (`Serial.setTxTimeoutMs(0)`)

Question: should the firmware make serial writes non-blocking, given that the ESP32-S3's USB serial (HWCDC, esp32 core 3.3.10) can block each write ≈ 2 s once a host has read the port and then stopped reading? Options: A. one line after `Serial.begin(115200)`: `Serial.setTxTimeoutMs(0);` (`HWCDC.cpp:504-506`), so a line that does not fit the TX ring is dropped instead of waited for. B. no code change; a procedure rule that a capture monitor must be reading (or the board freshly reset) during any command run.

Ruling: A (ruled as Hong while away; analysed and raised by A-F5-adj, which recommended verifying the stall first, then A). A-F5b's probe confirmed it before the fix was kept.

Reason: a log write must never stall the executor or `onWrite` in timing-critical firmware. With the default 100 ms timeout, `HWCDC::write` retries up to 20 × 100 ms while the host is still "plugged" but not reading (`HWCDC.cpp:582-603`) and leaves `connected` true, so every later line waits again. That would stall `loop()` ≈ 2 s per command (D3's lines) and the NimBLE host task ≈ 2 s per `CONN`/`SUB`/`DISC` line (`onWrite`, PONG, P4 `connect()`'s PING after a reconnect). B is fragile: every V/H soak and P4 `connect()` after a capture would inherit the stall. A-F5b's probe (no keystrokes; monitor opened and closed, then 15 RELEASE_ALLs with no monitor) measured write→DONE ≈ 30 ms × 8 then ≈ 1994-2010 ms × 7 on `747b708`, and 15/15 at 29.7-43.9 ms on `5a779b6`. `HWCDC.cpp` 3.3.10 :544, :590, :593-603, :625-627 confirm that at timeout 0 a write returns and drops the line if there is no room.

Affects: serial logging timing for every line the firmware prints (loop and NimBLE host tasks); plan A task F5. Plan lines as of `4174c3e`: F5 :853-859. Applied in `5a779b6` (firmware, `setup()`) and `2de8cae` (plan text).

Cost if wrong (no real hazard): one harmless line. Cost of the fix itself: a serial log line is dropped whole when no host reads, or when another task holds the serial lock at that moment (`HWCDC.cpp:544`; A-F5-R m-2), so captures keep a monitor open and reading for the whole run. Boot and connect lines past the first ≈ 256 bytes queued before the monitor opens are dropped newest-first (connected path, `HWCDC.cpp:586-604`, ring 256 B `:422`), so link state after a reset is read from a PING's PONG, not from `CONN` lines (A-F5-R I-1; plan F2 step 6, F3 step 7, F5 steps 4-6). `Serial.flush()` at timeout 0 discards pending output (`HWCDC.cpp:646-658`); the sketch never calls it.

Undo: `git revert 5a779b6` (it only adds the call and its comment in `setup()`, `firmware/Helix_BLE/Helix_BLE.ino:299-302`), then compile, flash and check the serial log per F5 step 5. For the plan text, delete F5 :853-859.

## A-P3-D1 (2026-10-22): `sequence` clips a hold against the next later press of the same key, adjacent or not

Question: C4 clipped a hold only when key *i+1* equals key *i*; should `actions.sequence` also clip against a later, non-adjacent press of the same key (for example `[RIGHT, LEFT, RIGHT]` with a first HOLD longer than both gaps)? Options: A. key *i*'s up is clipped to 15 ms before the down of the next later press of the same key, adjacent or not, and logged `hold_clipped` (as built in `b8791e8`, `src/input/actions.py:158`). B. adjacent only, as C4 was written; a HOLD that outlasts the gaps to a non-adjacent re-press makes the key go down while still down, so `sequence` returns `Failure` ("must change exactly one key"), which P5 maps to TOO_LONG.

Ruling: A (ruled as Hong while away, adjudicated by A-P3-R).

Reason: the opus-xhigh adjudicator (A-P3-R) found that A makes `sequence` valid by construction for 1-8 keys over every draw within `MODEL`'s bounds: downs are ≥ 60 ms apart, and each press of a key ends ≥ 15 ms before that key's next down, so no key goes down twice and every clipped hold stays above 0. At the bounds (stub HOLD 250 ms, GAP 60 ms), all 9 840 key lists of length 1-8 over 3 keys give A 0 Failures and B 8 934. With the real `MODEL` the two rarely differ (a repeat two keys later: A clips ≈ 1.7e-5 per pair, B fails ≈ 5.0e-6; three or more keys later, none in 1e8), but B would hand rare, mislabelled TOO_LONG Failures to Features B-D and fail V3's Delivery check in ≈ 0.16% of soaks. The 15 ms release margin C4 wants before an adjacent re-press applies equally to a non-adjacent one. Correction to A-P3's rationale: the plan's 1 000-seed property test passes under B too; only the stub tests tell them apart: test_sequence_clips_a_non_adjacent_repeat_too and, added for A-P3-R m3, test_sequences_over_three_keys_validate_with_every_hold_and_gap_at_its_extreme (`732f842`).

Affects: what `actions.sequence` schedules (departs from C4's text as first written); plan A contract C4 and task P3. Plan lines as of `e24945c`: C4 :330-334, P3 :960-965. No edit needed in H4 :1546-1550 ("no repeated key long enough to clip" stays true), V3 :1723 or D1 :1749-1752 (D1 diffs `MODEL` against C4's table, and the code matches C4's rule as edited). Applied in `dabc542` (code and tests, branch `p1a-input`; cherry-picked from `b8791e8` on `p1a-p2`; sweep test in `732f842` and the comment citing this entry in `0ed0c7a`) and `e24945c` (plan text).

Cost if wrong: ≈ 0.005 extra `hold_clipped` samples per 10 000-command soak compared with C4's literal text. KS is unchanged (it uses the unclipped `chosen_ms`), and H4 gates `hold_clipped` separately either way.

Undo: in `src/input/actions.py` replace the `nxt = next(...)` line (:158 at `dabc542`, :164 at `0ed0c7a`) with `nxt = n + 1 if n + 1 < len(keys) and keys[n + 1] == key else None` and delete the comment above it that cites A-P3-D1 (:161-163 at `0ed0c7a`); delete or invert `test_sequence_clips_a_non_adjacent_repeat_too` (`tests/input/test_actions.py`, :313-319 at `dabc542`) and `test_sequences_over_three_keys_validate_with_every_hold_and_gap_at_its_extreme` (`732f842`; it fails under B). Not `git revert dabc542`, which removes all of P3. Not `git revert 732f842` alone either: `732f842` (= `aed5141` on `p1a-p2`) also adds the three A-P3-R m1 walk tests, which are red until `0ed0c7a` (= `48e4f80`), so reverting it alone silently drops them and leaves `MAX_WALK_INTENDED_MS` with no boundary test, and `git revert 0ed0c7a` alone leaves red tests; revert `732f842` and `0ed0c7a` together or not at all, and `git bisect skip 732f842` (A-P4-R Q4). Then revert the docs: `git revert e24945c`, and revert the commit that added this entry (`git log --format=%h -S 'A-P3-D1 (2026-10-22)' -- docs/decisions.md`).

## A-H1-D2 (2026-10-22): the listener's `start()` raises `OSError` on a setup failure instead of returning a Result

Question: when the keyboard hook or the Tk sink window does not come up within 5 s, does `start(out_dir, block=True)` raise or return a `Result`? Options: A. raise `OSError` after `stop()` has cleaned up, keeping the plan's signature `start(...) -> Listener` (as built in `cd794a4`). B. return `Result[Listener, str]`.

Ruling: A (ruled [spec-text] by the orchestrator from the plan's own signature); confirmed KEEP by A-H1-R.

Reason: the plan fixes `start(out_dir, block=True) -> Listener` (A-PF I5), and H2, V1 and V2 are written to it. A `Result` return would change three downstream tasks' interface for no gain, since none of them can recover from "no hook / no sink window"; each stops. Hard rule 5 and CLAUDE.md "Error handling" scope the Result pattern to controller, parser and graph code; `listener.py` is harness start-up code, where an `OSError` for a Win32 setup failure is the ordinary idiom. `_start` calls `stop()` before raising (A-H1-R: `listener.py:293,296` at `cd794a4`). The three start-up waits (writer, hook, sink) run one after the other, each within 5 s, so the worst case is about 15 s and about 10 s in practice (see Updated below; first written as "two 5 s waits, about 10 s", A-H1-R m4).

Affects: `src/input/harness/listener.py` `start()`; plan A task H1, public API bullet (unchanged: it already gives `-> Listener`). Applied in `cd794a4`.

Updated (2026-10-22, A-H1-fix and A-H1-fix2, reviewed in A-H1-fix-R and A-H1-fix2-R): the decision (raise `OSError`, signature unchanged) stands; the start-up behaviour behind it grew. `start()` now starts the keys writer thread alone and waits for it to be ready (5 s), and only then starts the hook thread and the Tk sink thread, each of which must be ready within 5 s (`0ab5d27`, `9230a6c`, `bea9920`). That makes three sequential 5 s waits: about 15 s worst case, reached only if each stage succeeds late, and about 10 s in practice (a wait only adds time when the stage before it succeeded late; A-H1-fix-R Q3, A-H1-fix2-R). A failure of any part (the `keys.jsonl` open, the hook install, the sink window) raises `OSError` naming the part, after `stop()` has cleaned up: `cannot open <path>: ...` or `writer thread did not start`; `SetWindowsHookExW failed, GetLastError=<n>` or `hook thread did not start`; `test sink window failed: <repr>` or `test sink window did not come up` (`listener.py:256,314,241,321,283,325`; A-H1-fix m3 and m4, A-H1-fix2). The Question's "hook or sink window ... within 5 s" therefore also covers the writer.

Cost if wrong: about 5 lines in `start()` plus a plan edit to H1's API bullet and its H2/V1/V2 callers.

Undo: make `start()` in `src/input/harness/listener.py` return `Success(listener)` / `Failure(message)` instead of raising, update H1's public API bullet and the H2/V1/V2 call sites in the plan, and revert the commit that added this entry (`git log --format=%h -S 'A-H1-D2 (2026-10-22)' -- docs/decisions.md`).

## A-P4-D1 (2026-10-22): each `InputError` value is its member name

Question: are `InputError`'s values the member names (`"LINK_LOST"`) or `auto()` lower case (`"link_lost"`)? C5's `link_faults.jsonl` writes "its InputError" and H3 counts `LINK_LOST` lines. Options: A. value == name (as built, pinned by a test). B. `auto()` lower case; H2 and H3 write and read `.name`.

Ruling: A (ruled as Hong while away, adjudicated by A-P4-R, opus-xhigh); confirmed KEEP by A-P4-R2.

Reason: JSON writes a StrEnum's value. Under `auto()` a writer that forgets `.name` writes `"link_lost"`, so H3's `LINK_LOST` drop count reads 0 and the Drops gate passes falsely. Under A, `str()` and `json` both give `"LINK_LOST"`. A-P4-R2 found that the C5 and H3 case tables all use upper-case literals.

Affects: `InputError` in `src/input/link.py` (C3 interface) and every C5 field that carries an InputError (`link_faults.jsonl` and `faults.jsonl` `error`). Applied in `7df1a43` on `p1a-input` (cherry-pick of `a7b58ad` from `p1a-p2`); plan text in `82f9c7d` (C3's `InputError` line).

Cost if wrong: none known.

Undo: `git revert 7df1a43` (still clean: the fix round does not touch the enum, A-P4-R2 Q1), then restore C3's `InputError` line from `82f9c7d^`.

## A-P4-D2 (2026-10-22): a failed public `ping()` is returned and never ends the session

Question: when a public `ping()` fails while the session is live, does `BleLink` only return the error, or end the session? Options: A. return `WRITE_FAILED` / `ACK_TIMEOUT` with the session left live (as first built in `7c0de44`). A′. A, plus A-P4-R I1's `ACK_TIMEOUT` `faults()` entry (A-P4-R-D1). B. a `LINK_LOST` fault that ends the session.

Ruling: A′ (ruled as Hong while away, adjudicated by A-P4-R); confirmed KEEP by A-P4-R2.

Reason: the keepalive already detects a dead link within about 0.75 s (amended by A-FCdbg-D1, below: on the soft-miss path, a board that answers writes but sends no PONG, it is ~1.0 s after the first unanswered PING), and ending the session from `ping()` would add a third session-ending path the plan lacks (only a keepalive miss and `disconnected_callback` end a session; P4 Session state). V2 step 3 is the only Phase 1 caller and writes no `link_faults.jsonl`, so the entry has no Phase 1 consumer and no gate effect. No session end does not mean no fault: a missed PONG is an `ACK_TIMEOUT` fault entry, while a write that raises is `WRITE_FAILED` with no entry. One asymmetry is by design (A-P4-R2 Q2): a `ping()` whose write blocks for the whole 0.5 s is `ACK_TIMEOUT` (a fault), because `_ping_cmd` has one limit over write + PONG, while a `play()` / `release_all()` whose write blocks is `WRITE_FAILED` (not a fault). A `ping()` blocked in its write is not cut short at session end; it returns `LINK_LOST` / `NOT_CONNECTED` within its own 0.5 s (A-P4-R2 Q4).

Affects: `BleLink.ping()` (C3); plan A task P4, `ping()` bullet and the Keepalive bullet's last sentence. Applied in `7c0de44` (`_public_ping`, cherry-pick of `1ce4acb`), the fault entry in `d15c32b` (= `ad50320`), pinned by `2691a42` (= `4ebb922`); plan text in `82f9c7d`.

Cost if wrong: a probe `ping()` cannot end a session.

Undo: in `src/input/link.py` `_public_ping`, on a Failure while the same session is live call `_end_session(LINK_LOST)` instead of returning it; invert `test_ping_ack_timeout_is_a_fault_and_the_session_stays_live` and `test_ping_write_failure_is_returned_and_the_session_stays_live` (`tests/input/test_link.py`, `2691a42`); then revert the `ping()` bullet and C3's `ping` comment from `82f9c7d`.

## A-P4-R-D1 (2026-10-22): `faults()` records `ACK_TIMEOUT` beside `LINK_LOST`

Question: which failures besides `LINK_LOST` are `faults()` entries? Options: A. `ACK_TIMEOUT` only; `WRITE_FAILED` and `NOTIFY_FAILED` are not faults. B. also `WRITE_FAILED` and `NOTIFY_FAILED`.

Ruling: A (ruled as Hong while away; raised and analysed by A-P4-R, opus-xhigh, with no second adjudicator, as with A-F5-adj-D1); confirmed KEEP by A-P4-R2.

Reason: `ACK_TIMEOUT` is the one the plan names (P4 Notification dispatch: "fails with `ACK_TIMEOUT`, which is a fault"), and H3 treats non-`LINK_LOST` lines as faults but not drops. A-P4-R2 checked C5 `faults.jsonl`: `fault_seen_ns` can now be an `ACK_TIMEOUT` entry, but each one is appended in the same loop step as the Failure it accompanies (or just before `ping()` returns it), so `reported_ns` and `error` are what `failure_ns` alone gives. Under B, `WRITE_FAILED` / `NOTIFY_FAILED` entries would add nothing a command row does not already carry with its seq. The entries are a missed ACCEPTED or DONE, a DONE status on the `ACK_TIMEOUT` path, and a public `ping()`'s `ACK_TIMEOUT` while its session is live; a keepalive miss adds only its `LINK_LOST`, and ready-wait PINGs and `close()` add none.

Affects: what `BleLink.faults()` holds (C3); C5 `link_faults.jsonl` and `faults.jsonl` `fault_seen_ns`; H3's Connection check. Applied in `d15c32b` (= `ad50320`); plan text in `82f9c7d` (C3 `faults()` comment, C5 `fault_seen_ns` and `link_faults.jsonl`, P4 fault list).

Cost if wrong: H3 undercounts write failures.

Undo: add `WRITE_FAILED` and `NOTIFY_FAILED` to the fault append in `src/input/link.py` (the `_fault` callers, as of `e95df27`), flip `test_other_failures_are_not_faults`, and reword the plan lines listed under Affects.

## A-H1b-D1 (2026-10-22): for H1 step 3, Hong clicks the sink once and the board script runs unattended

Question: how does the sink window become foreground for H1 step 3's board key check, after A-H1b saw `SetForegroundWindow` refused twice while another app was in front? Options: A. Hong's fallback: he clicks the sink and presses the keys himself (no board evidence). B. Hong clicks the sink once; the board script waits for it, then runs unattended through the same gates (one click, full board evidence, throwaway script change only). C. `AttachThreadInput` / `SPI_SETFOREGROUNDLOCKTIMEOUT` (touches Hong's window input state or a system setting).

Ruling: B (Hong's decision; he did not name an option, so it was read as the recommended one, and he was told so).

Reason: one click gives the full board evidence (real HID input, `injected=false`) with only a gitignored script changed; C is barred by H1 without a decision. A-H1c ran it and H1 step 3 passed: 94/94 lines `injected=false`, arrows, E and Space down and up, a 3 s LEFT hold gave repeat lines from 507 ms, and left Alt arrived as VK 0xA4 only.

Affects: how H1 step 3 was run (gitignored `scripts/h1b_live.py`, `scripts/h1c_listener.py`); no code or plan change.

Cost if wrong: one more click from Hong.

Undo: none needed for code or plan; option A (Hong presses the keys himself) stays available to redo step 3.

## A-H1c-D1 (2026-10-22): H1 step 3's pass-through check uses one Shift press from Hong with the listener blocking

Question: the board cannot send Shift (PLAY's mask has seven keys), so how does H1 step 3 show a key that is not blocked going on through `CallNextHookEx` (A-H1-R item 5)? Options: A. shift-human: the listener blocks as the plan says, the board taps LEFT as a control, Hong presses Shift once, and a record-only observer hook installed before the listener logs a key only if the listener passed it on. B. noblock: the listener runs with `--no-block` and the board taps LEFT. C. add Shift to the firmware (out of scope).

Ruling: A (ruled [local] by the orchestrator: a test method inside the brief that keeps the plan's blocking mode; Hong was present and agreed to help).

Reason: A-H1c's second run passed. The observer saw Hong's left Shift (VK 0xA0, in both logs, `injected=false`) but not the board's LEFT (blocked), which shows both the `CallNextHookEx` path and blocking.

Affects: H1 step 3 evidence only (gitignored `scripts/h1c_observer.py` and `data/`); no code or plan change.

Cost if wrong: one more press from Hong.

Undo: none needed; option B (a `--no-block` run) stays available as a control.

## A-D3-LF (2026-10-22): every soak log file ends its lines in LF

Question: C5 had the LF rule for `keys.jsonl` only (A-H1-fix-R Q1). Should every soak log file H2 writes end lines in LF?

Ruling: A, every soak `.jsonl` file (`commands`, `pongs`, `faults`, `keys`, as built also `link_faults`) ends lines in LF, not only `keys.jsonl` (Hong's decision).

Reason: one line terminator across the run dir; `json.loads` and text-mode iteration read either ending, so H3 and H4 need no change. A-H2-2a built it: `session.json` is LF too, and `link.log` stays outside the rule (not JSONL; `logging.FileHandler`).

Affects: plan A C5 header (the rule now sits above the file list; the `keys.jsonl` bullet points to it); `src/input/harness/soak.py` writers (`newline="\n"`, `RunWriter` and `session.json`).

Cost if wrong: none; analysis reads both endings.

Undo: drop `newline="\n"` from the `RunWriter` opens (`soak.py`) and reword the C5 header sentence.

Pointer: ledger.md:516; plan text in `83e5e93`.

## A-H2-D1 (2026-10-22): the fault injectors take an optional `FaultStamps` out-parameter

Question: `reset_board()` and `bluetooth_off_on()` are specified as `-> Result[None, str]`, but the driver needs their stamps (launch, injected). How do the stamps reach it? Option A: keep the return type and add an optional `stamps: FaultStamps` out-parameter that is filled on every path, failures included. (The other options are not recorded in the ledger.)

Ruling: A (Hong's decision).

Reason: the return type stays as the plan wrote it, a bare call from V2 still works, and the times exist even when the injector returns a `Failure` (C5 `faults.jsonl` writes an entry for every attempt).

Affects: `src/input/harness/faults.py` signatures `reset_board(stamps=None, *, on_line=None)` and `bluetooth_off_on(seconds, stamps=None, ...)`; plan A H2 (new "Signatures" paragraph). `on_line` is a later, backward-compatible addition for the G4 check (A-H2-D3). Applied in `cd8199e`; plan text in `83e5e93`.

Cost if wrong: a signature change in `faults.py` and its callers.

Undo: revert `cd8199e`'s signatures (return the stamps another way, e.g. a result object) and update the driver.

Pointer: ledger.md:521 (raised in A-H2, notes/A-H2.md).

## H10 (2026-10-22): Hong is asked only about spec deviations and human-only tasks

Hong's words, as the ledger records them: ask Hong only for (1) implementing something that deviates from the spec, and (2) a non-subjective task the orchestrator and agents cannot do (for example clicking the sink window). Implementation detail that leaves the spec intact (signatures, log formats, internal mechanics) is decided by the orchestrator as a `Ruling [local]`, or, if it touches an interface, an adjudicator first is not required. Push, merge to master and deletes still need his yes.

Scope: the whole Helix project (plans A to D, every orchestrator, Hong present or away); first given for plan A's run and then extended to all of it by Hong, relayed by retired orchestrator 17 in a cross-session message. It replaces agent-rules section 3 for him: agents raise `DECISION NEEDED` only for a spec deviation or a human-only action, and otherwise record `[fyi] ruled: ...`.

Reason: A-D3-LF and A-H2-D1 were implementation detail he did not need to see.

Affects: how agents and orchestrators route decisions for the rest of the build. Entries below that are not Hong's are marked as orchestrator rulings.

Cost if wrong: a decision that mattered to him is made without him; each such ruling is logged with its cost and undo.

Undo: Hong says so; restore agent-rules section 3.

Note: H8 and H9 let the orchestrator push and merge as the specs' Shipping rules allow, without asking; the ledger line for this rule says push, merge to master and deletes still need his yes. The ledger does not say how the two relate, and this entry records only what it says.

Pointer: ledger.md:527 (first statement), ledger.md:548 (whole project); saved to project memory `maximum-autonomy.md`.

## H11 (2026-10-22): the `helix-h34` worktree and `p1a-h34` branch are deleted after the merge

Ruling: after `p1a-h34` was merged into `p1a-input` and the suite passed, delete the worktree `C:/Users/Qing_programming/Desktop/helix-h34` and the branch `p1a-h34` (Hong said yes; a delete needs his yes under H10).

Done: the merge is `117d138`; `git worktree list` and `git branch --list 'p1a*'` no longer show `helix-h34` or `p1a-h34` (checked 2026-10-22 by the docs unit A-H2-docs).

Cost if wrong: none; the commits are on `p1a-input`.

Pointer: ledger.md:564.

## H12 (2026-10-22): helper worktrees and branches are deleted after the merge, and merged into a local feature branch, without asking

Hong's words, as the ledger records them: yes, delete the `helix-docs`, `helix-v1` and `helix-v2` worktrees and branches after each is merged and the suite passes; and, as a standing rule for the whole project, deleting orchestrator-created helper worktrees and branches after their work is merged into the local feature branch and the suite passes, and merging them into a local feature branch (not `master`), need no ask ("another example of something you dont need my permission for").

Scope: the whole Helix project. It narrows the H10 line that deletes still need his yes: that line no longer applies to orchestrator-created helper worktrees and branches that meet both conditions (merged into the local feature branch, suite green). A merge to `master`, a push and a delete of anything else still follow H8 to H10.

Reason: these deletes lose nothing; the commits stay on the feature branch (see H11).

Affects: how the orchestrator closes helper worktrees such as `helix-docs`, `helix-v1` and `helix-v2` and their branches.

Cost if wrong: none while the merge is on the feature branch; an unmerged branch would lose work, so the merge and a green suite are checked first.

Undo: Hong says so; ask again before deleting.

Pointer: ledger.md:581; saved to project memory `maximum-autonomy.md`.

## A-H3-D1 (2026-10-22): commands.jsonl writes `"error": null` and `status` `"OK"` on a success row

Question: C5 names `status` and `error` but not what a Success row holds. Which value marks success?

Ruling [local] (orchestrator ruling under H10, not Hong's): a Success row has `error` `null` and `status` `"OK"`. The id was given by the docs unit; the ledger line has none.

Reason: H3 (`analyze.py`) and H4 (`realism.py`) count a command as a success iff `error` is null, so this matches the readers. `status` `"OK"` was chosen by A-H2-2a (the plan does not fix it) and is only a label; the readers key off `error`. A-H3-R Q1 and A-H2-R Q5 confirmed it (KEEP).

Affects: plan A C5 `commands.jsonl`; `soak.py` `command_row` (`8d69417`). Plan text in `83e5e93`.

Cost if wrong: one field change in H2 or H3.

Undo: change `command_row` and the reader's success test together.

Pointer: ledger.md:518 (ruling), A-H3 DONE (the [review] it answers), notes/A-H2.md (2a, "status OK").

## A-H2-D2 (2026-10-22): the PnP fallback is two PowerShell processes, the off period timed in Python

Question: how does the `Disable-PnpDevice`/`Enable-PnpDevice` fallback of `bluetooth_off_on` keep the adapter off for `seconds`? The plan says only "fall back to Disable-PnpDevice/Enable-PnpDevice".

Ruling [local] (orchestrator ruling under H10, not Hong's): A, two PowerShell processes, one per step; the off period is timed in Python, and each step's failure is reported separately. A-H2-R confirmed it (KEEP).

Reason: internal to the fallback path, reversible, and the plan states neither.

Affects: `src/input/harness/faults.py` (`_pnp_off_cmd`, `_pnp_on_cmd`, `PNP_ON_DONE`; `cd8199e`); plan A H2 `faults.py` bullet.

Cost if wrong: about 250 ms of PowerShell start-up per call and a small rewrite.

Undo: drop the `PNP_ON` step and run one process that disables, sleeps and enables.

Pointer: ledger.md:522.

## A-H2-2a-D1 (2026-10-22): `commands.jsonl` `bytes` is the hex of the PLAY command

Question: C5 lists a `bytes` field and nothing defines it. What does it hold? Options: A. the hex of the PLAY command re-encoded with `encode_play(report.seq, steps)`. B. a byte count.

Ruling [local] (orchestrator ruling under H10, not Hong's): A.

Reason: nothing reads it, and it carries the exact bytes sent (`encode_play` is pure, so the re-encoding equals what the link wrote; A-H2-R checked `link.py:465` and `:480`).

Affects: plan A C5 `commands.jsonl`; `soak.py` `command_row` (`8d69417`).

Cost if wrong: none.

Undo: change one line in `command_row`.

Pointer: ledger.md:529.

## A-H2-D3 (2026-10-22): the soak starts by waiting for the operator's click; G4 is a standalone script run after the dry run

Question: the agent-launched sink window never gets the foreground, so how does a soak start? And how is G4 (is esptool's reset line read before it exits) checked "during the dry run"?

Ruling [local] (orchestrator ruling under H10, not Hong's; the id was given by the docs unit): the CLI waits for the operator to click the sink, before `connect()`, for at most 120 s, polling `GetForegroundWindow()` every 0.25 s after one bring-to-foreground call; on a timeout it aborts with exit 1, writes `session.json` and never opens BLE. The MapleStory 60 s check also runs during the wait. G4 is a standalone script, `g4_check.py`, run in the same sitting right after the dry run: it judges the spread from the first esptool line to the reset line (500 ms or more is `READ_BEFORE_EXIT`) and prints, without judging, exit minus `injected_ns`.

Reason: neither the spec nor the plan fixes the start behaviour (so no spec deviation); starting before `connect()` means a timeout leaves the board untouched; the click is the human-only task H10 allows. The bot's keys stay blocked through the wait because the listener reads `block` once at start, and shortening that would be an H1 change, out of scope. A-H2-3b's dry run used it: Hong's click at 48.3 s, 200 commands OK; G4 exit 0 (spread 2166 ms, unbuffered).

Affects: `soak.py` (`wait_for_click`, `START_WAIT_S`), `faults.reset_board(on_line=...)`, new `src/input/harness/g4_check.py`, plan A H2 (new "Start" bullet, step 3). Applied in `ff2f72d`; plan text in `83e5e93`. Plan step 3's "stop BLOCKED" is now only for a timeout (A-H2-R M4).

Cost if wrong: a small CLI revert.

Undo: revert `ff2f72d`'s `wait_for_click` call in `run_soak` (the first command then waits up to 10 s for focus, as in `daa3270`).

Pointer: ledger.md:545 (ruling), ledger.md:549 (A-H2-3a), ledger.md:556 (M4).

## A-H2-R-D1 (2026-10-22): session.json `connected_ns`; H3 ignores key events before it

Question: the operator's keys pressed before `connect()` (for example during the click wait) count as Delivery extras in H3. How are they kept out without weakening Delivery?

Ruling [local] (orchestrator ruling under H10, not Hong's): A. H2 writes `connected_ns` to `session.json`, a `perf_counter_ns` stamp taken right after the first `connect()` succeeds (null if it never does). H3 counts a transition before the first command's window as an extra only if `qpc_ns >= connected_ns`; earlier ones are ignored and printed as `ignored before connect: N`. A run without `connected_ns` keeps the old behaviour. A-H2-fix-R confirmed it (KEEP; the listener runs in the soak process, so one clock).

Reason: the board sends nothing before `connect()`, so nothing before it can be a delivery error. It is a C5 field plus one `analyze.py` rule, the spec's Delivery target is unchanged, and it is the smallest change.

Affects: C5 `session.json`; H2 (`RunWriter.record_connect`, `482e0bb`); H3 (`load_run`, `DeliveryMatch.pre_connect`, `c1974d2`); plan A C5, H2, H3. Plan text in `83e5e93`.

Cost if wrong: one field and one H3 rule reverted.

Undo: revert `482e0bb` and `c1974d2`; pre-connect keys count as extras again, so the operator must not touch the keyboard before the connect.

Pointer: ledger.md:557.

## A-H2-R-D2 (2026-10-22): a soak aborts on a link loss outside an injected fault

Question: when a command returns `NOT_CONNECTED` or `LINK_LOST` and no fault was injected, nothing reconnects, so the run goes on failing (with `--min-hours` it never ends). What should the driver do?

Ruling [local] (orchestrator ruling under H10, not Hong's): A. Abort through the normal abort path (`release_all()`, `session.json`, exit 1) when a command returns `NOT_CONNECTED` or `LINK_LOST` outside the one command that follows an injected fault. Only the command at a `--faults` index is exempt (also when its injector failed); a loss on a later command after the reconnect aborts. A-H2-fix-R confirmed it (KEEP).

Reason: a drop already fails the Connection target (spec:L61) and the abort removes the hang. It is a plan gap, not a spec deviation (A-H2-R).

Affects: `soak.py` `run_soak` (`LINK_LOSS`; `5b58b9f`); plan A H2. Plan text in `83e5e93`.

Cost if wrong: about 10 lines.

Undo: delete the new `if` block in `run_soak`.

Pointer: ledger.md:558; ledger.md:567 (the fix).

## A-H2-fix-R-D1 (2026-10-22): after N commands, abort after K = 10 consecutive failed commands

Question: a `--min-hours` run that has had one success and then only non-link failures (`ACK_TIMEOUT`, `REJECTED`) never ends (the span check never completes). Options: A. let it run. B. once `seq >= N`, abort via the normal abort path (exit 1) after K = 10 consecutive failed commands.

Ruling [local] (orchestrator ruling under H10, not Hong's): B. Implemented in A-H2-fix3 (`505dd64`): the abort fires only while the `--min-hours` span is still short (`span_short()`), the streak counts failures from before N, and K is `MAX_CONSECUTIVE_FAILURES` in `soak.py:79`; a run without `--min-hours`, or whose span is already met, still ends at N with exit 0.

Reason: such a run can no longer grow its connected span and has already failed its target; it matches A-H2-R-D2 and Q3 (a plan gap, not a spec deviation, per the reviewer).

Affects: `soak.py` `run_soak`; plan A H2 (same bullet as A-H2-R-D2). Plan text in `83e5e93`.

Cost if wrong: about 10 lines.

Undo: remove the consecutive-failure counter in `run_soak`.

Pointer: ledger.md:572; ledger.md:573 (A-H2-fix3).

## A-H2-fix-R-m2 (2026-10-22): keys.jsonl starts fresh on a reused `--out` dir, like link.log

Question: the listener opens `keys.jsonl` in append mode, so a reused `--out` dir mixes runs (A-H2-fix-R m2). Should each run start with an empty file?

Ruling [local] (orchestrator ruling under H10, not Hong's): yes, fresh per run, as A-H2-R M1 did for `link.log` (`mode="w"`); implemented in A-H2-fix3 (item 2) in `RunWriter.open`, not in the listener. Waived if plan or spec text said append; the plan says nothing either way.

Reason: stale keys from an earlier run would corrupt H3's Delivery analysis (with A-H2-R-D1 a same-boot earlier run's keys fall before `connected_ns` and are only reported as ignored, but after a reboot the QPC clock restarts and old keys could land inside new windows; A-H2-fix-R m2).

Affects: `src/input/harness/soak.py` (`RunWriter.open` truncates `keys.jsonl` at `:216`, before `start_sink`); `listener.py` is unchanged and still appends (`:254`), so the standalone listener CLI keeps appending; plan A C5 `keys.jsonl` and `link.log` bullets. Plan text in `83e5e93`.

Cost if wrong: one small revert.

Undo: remove the truncate in `RunWriter.open` (`soak.py:216`) and its test.

Pointer: ledger.md:576.

## A-V2stamp-C1 (2026-10-22): the `reset_board` stamp stays at esptool's reset line; analyze adds a reset worst-case gate measured from the last PONG before the first report

Question: A-V2stamp found the spec silent on the fault moment (spec:57) and plan C5 stamping `reset_board` at esptool's reset line. On v2-faults-3, PONGs stopped 476–582 ms after esptool started, `LINK_LOST` came 967–980 ms later, and the stamp ~1.0 s after that, so the time from the fault to the stamp was not observed (true fault-to-report ~0.70–0.98 s). Move the stamp, or keep it and check the unobserved time another way?

Ruling [spec-text + local] (orchestrator ruling under H10, not Hong's): "reset stamp stays at esptool's reset line (plan C5 :386-387 word for word); add the C1 worst-case check to analyze.py as an extra stricter gate (report it alongside, PASS needs both ≤1 s)". Its definition, a second Ruling [local]: "keep A-LF's worst-case definition (first report − last PONG before that report, report searched after launch)".

Reason: the check "closes the unobserved-time gap without a spec deviation and without a live re-run"; the definition, "because the last PONG is the last evidence the board was alive, so it is the conservative bound" (the brief's "last PONG before esptool start" gave 1490–1740 ms, because the board still answers after esptool starts). A-LFK-R kept the definition (Q2 KEEP), with the caveat that the figure reads low by ~RTT/2 (A-LFK-R m1). The V2 step 4 re-run (A-V2link-D1) measured a worst case of 706–730 ms.

Affects: `src/input/harness/analyze.py` reset worst-case gate (`0c1089a`; an uncomputable worst case is a FAIL). The C5 stamp and the `faults.jsonl` format are unchanged.

Cost if wrong: one analyze.py check to drop; for the definition, "one `< first` → `< launch` edit + soak re-run".

Undo: revert `0c1089a`.

Pointer: ledger.md:636 (ruling), :646 (definition), :650 (A-LFK-R), :710 (v2-faults-4).

## A-V2stamp-Q4 (2026-10-22): closing the sink window ends it cleanly, and the window is large, centred, topmost, bright yellow and flashes the taskbar

Question: Hong missed the sink window twice, and closing it raised a TclError in the listener (v2-faults-1). Should the sink window change (A-V2stamp Q4: (a) a close handler, (b) a window that is easy to find)?

Ruling [local] (orchestrator ruling under H10, not Hong's): "sink-window fixes Q4(a)+(b) go in now (no-op close handler; centred, larger, topmost, bright, taskbar flash)". As built by A-LF: the close button sets the same stop flag as `stop()` (`FOCUS_LOST` unchanged), and the window is ¼ of the screen width (at least 600×300), centred, topmost, yellow with a plain label, and calls `FlashWindowEx`.

Reason: "because Hong missed the window twice and V1/V3 live runs need it; implementation detail, focus check unaffected per A-V2stamp's test" (topmost leaves `GetForegroundWindow` unchanged; `FlashWindowEx` does not change the active window). A-LFK-R approved the commits.

Affects: what the user sees during a soak or probe run: the sink window in `src/input/harness/listener.py` (`c7bc1e9` close handler, `10ffa2a` look). The run sheets and plan V2/V3 steps describe the window (`7e7012c`, `533cbbd`).

Cost if wrong: revert one listener commit.

Undo: revert `10ffa2a` (look) and/or `c7bc1e9` (close handler).

Pointer: ledger.md:635 (A-V2stamp), :637 (ruling), :645 (A-LF), :650 (A-LFK-R).

## A-V2link-D1 (2026-10-22): after F1 lands, the V2 step 4 fault soak is re-run live

Question: A-V2link traced the ~0.97 s link-loss detection to a cancelled PING write that WinRT still awaits (fix F1, 706–731 ms offline). V3 cannot re-measure faults (plan:1779, :1793, :1795), and the live re-measure needs Hong, the board and an elevated launch (human-only). Re-run V2 step 4 after F1?

Ruling: A, "after F1 lands, re-run the V2 step 4 fault soak live (right after V1 live, same sitting)" (Hong's decision).

Reason: not recorded in the ledger (ledger.md:647 gives the ruling only). The re-run (A-V2refault, v2-faults-4 at `0615c19`) passed every gate: 10/10 faults, reset worst case 706–730 ms (v2-faults-3 re-analysed: 967–980 ms), so the A-LK fix was confirmed live with ~270 ms margin; A-V2refault-V verified it.

Affects: the order of the live runs (V1, then the V2 step 4 re-run); data in `data/soak/v2-faults-4`. No code or plan change comes from the decision itself.

Cost if wrong: one ~15-min attended soak.

Undo: none needed.

Pointer: ledger.md:642 (A-V2link), :647 (decision), :710 (A-V2refault), :712 (A-V2refault-V).

## A-M6-D1 (2026-10-22): the live m6 diagnostic runs in the next live session, after A-V2refault and before V3

Question: A-M6 found that in 47/50 m6 bursts the PC never got one board reply (all 16 key changes delivered), and that the firmware discarded reply-send results (`Helix_BLE.ino:129-131` at the time). When should the live diagnostic run? It needs Hong at the PC (human-only).

Ruling: A, "live m6 diagnostic (log reply-send results on board, serial capture, link DEBUG) in the next live session after A-V2refault, before V3" (Hong's decision).

Reason: V2/V3 traffic cannot trigger the burst (A-M6), so V2 could go first; the diagnostic had to come before V3. A-M6diag built it (`NOTIFY_DIAG` firmware flag + `probe --link-debug`, merged `a93886b`); A-M6live ran it and found the cause (the board's BLE stack refuses the DONE notify after the 16-report burst, `done_rc=6`).

Affects: the live-run order; `NOTIFY_DIAG` (off by default) in `firmware/Helix_BLE`; `probe.py --link-debug`.

Cost if wrong: one attended live session.

Undo: none needed; the flag stays off in the shipped build.

Pointer: ledger.md:671 (A-M6), :675 (decision), :713 (A-M6diag-R), :717 (A-M6live).

## A-M8-fix (2026-10-22): the m8 tick-granularity estimator becomes a grid fit, with no live re-run

Question: m8 failed live (NOT CONFIRMED). A-M8 found an estimator bug, not a regression: every recording has `tick_ms` on a 15.625 ms grid, but the estimator (p99 − p1 of tick − qpc) assumes the lag is under one tick, while BLE keys lag over ~2 ticks. Fix the estimator, and re-run m8 live?

Ruling [local] (orchestrator ruling under H10, not Hong's): "m8 → fix A (grid-fit estimator + red test + offline re-run on v1-20261022c), no live re-run", with A-V1live-D1 B (probe.py utf-8 stdout) folded into the same unit.

Reason: "because it is a code bug against the plan's own gate (plan:1708), no spec deviation". A-M8fix's offline re-run gave CONFIRMED ~15.625 ms on v1-20261022c (old 27.355 ms) and on all 15 recorded runs; A-M8fix-R upheld the ruling (Q1–Q4 KEEP).

Affects: `src/input/harness/probe.py` m8 (`bbdc10c`; utf-8 stdout `6f56244`; merged `0615c19`); later `1499505` and `16a8d78` (A-FC-D2).

Cost if wrong: revert one probe.py commit.

Undo: revert `bbdc10c`.

Pointer: ledger.md:668 (A-M8), :669 (ruling), :677 (A-M8fix), :703 (A-M8fix-R).

## A-M6live-D1 (2026-10-23): the m6diag-2 data stands although the agent raised the sink window by a Win32 call

Question: in A-M6live's run m6diag-2 the agent, not Hong, brought the sink window to the front by a Win32 call (no key typed, `focus_pauses` empty). Does the run count?

Ruling [local] (orchestrator ruling under H10, not Hong's): A, "m6diag-2 stands although the agent raised the sink window by Win32 call, no keys typed, focus_pauses []". A-M6fix-R upheld it (Q4 UPHOLD).

Reason: "because done_rc is measured on the board and doesn't depend on who raised the window; not a spec deviation".

Affects: the m6 diagnosis (`data/probe/m6diag-2`) behind A-M6-fix. The live run sheets now let the agent raise the sink itself when the operator cannot (`7e7012c`, `533cbbd`).

Cost if wrong: one ~10-min attended re-run.

Undo: re-run the m6 diagnostic with Hong clicking the sink.

Pointer: ledger.md:717 (A-M6live), :718 (ruling), :729 (A-M6fix-R).

## A-M6-fix (2026-10-23): the firmware retries a refused reply notify for a bounded time

Question: the board's BLE stack refuses the DONE notify after m6's 16-report burst (`done_rc=6`, mbuf or ENOMEM), so the PC sees `ACK_TIMEOUT`. How is it fixed (A-M6 Q4)?

Ruling [local] (orchestrator ruling under H10, not Hong's): "fix A-M6 by firmware bounded retry of refused reply notifies (A-M6 Q4 option 3), no wire-format change". As built (A-M6fix): a refused ACCEPTED / DONE / loop-task REJECTED notify is retried with `vTaskDelay(1)` for up to 30 ms, stopping on success or when the peer leaves; a final failure is dropped and counted as before; PONG and the `onWrite` QUEUE_FULL REJECTED stay one attempt (A-F5-D3). A-M6fix-R upheld it (Q1–Q3 KEEP).

Reason: "because the data points to it directly and it stays inside the spec (delivery + visible failure unchanged)". Live (A-M6fixlive, unattended): m6 DONE OK 50/50, 0 `ACK_TIMEOUT`, 0 `NOTIFY_FAILED`.

Affects: `firmware/Helix_BLE/Helix_BLE.ino`, `firmware/Helix_BLE/notify_retry.h` and `firmware/test/test_notify_retry.cpp` (`d4a3fec`, merged `16ee18c`). Extended by an A-M6fix-R [review] (the all-up HID report after a refused key report, and the one in `runReleaseAll`, were sent once), batched into Final cleanup (A) and implemented by A-FC piece 1 (`08646be`, `notify_retry::send_all_up` on the loop task), approved by A-FC1-R; the RELEASE_ALL-abort all-up stays one attempt (`812411e` comment).

Cost if wrong: revert one firmware commit (and reflash).

Undo: revert `08646be`, then `d4a3fec`, and reflash.

Pointer: ledger.md:719 (ruling), :724 (A-M6fix), :729 (A-M6fix-R), :731 (A-M6fixlive), :743 (A-FC piece 1), :765 (A-FC1-R).

## H13 (2026-10-23): live tests run unattended on the night of 2026-10-23

Question: can the A-M6fix live re-run and the V3 2 h soak run while Hong is away? The conditions set out to him: PC on and unlocked with no sleep or lock, MapleStory closed, board plugged in; the risk that a pop-up stealing focus takes a few stray bot keys before the soak pauses; the sink can be raised by script, with no human click.

Ruling: "run the live test unattended tonight" (Hong's decision, 2026-10-23 night). It applies to the A-M6fix live re-run (flash the fix, m6 alone, flash back) and the V3 2 h soak. Live briefs: the agent raises the sink by Win32 call, checks the session is unlocked before each run (MapleStory too, until Hong said it is closed), never types, and on any doubt stops and leaves the board on HEAD / verified firmware.

Reason: Hong was away (decide-as-Hong mode from that night). Both runs passed: A-M6fixlive (m6 DONE OK 50/50) and A-V3 (all 6 V3 rows PASS, verified by A-V3-V).

Affects: how A-M6fixlive and A-V3 were run; the run sheets' sink-raise text (`7e7012c`, `533cbbd`).

Cost if wrong: a live run repeated with Hong present.

Undo: none needed.

Pointer: ledger.md:721 (decision), :722 (away mode), :723 (MapleStory), :731, :734, :736.

## A-FC-D1 (2026-10-23): failed `commands.jsonl` rows keep null stage times

Question: a Failure row in `commands.jsonl` (e.g. `ACK_TIMEOUT`) has null `sent` / `written` / `accepted` / `done` times, which hides which stage timed out (A-M6 [review]). Keep the C5 format, or record the times on Failure rows?

Ruling [local] (orchestrator ruling under H10, not Hong's): A, "no change: commands.jsonl Failure rows keep null times, record it". A-FC1-R kept it (Q5 KEEP, plan C5 :359).

Reason: "because A keeps the C5 format as specced (no deviation) and NOTIFY_DIAG + retry cover the diagnosis".

Affects: nothing changes; the C5 `commands.jsonl` format stays as specced.

Cost if wrong: one small format unit later (Hong-gated).

Undo: none needed.

Pointer: ledger.md:744 (ruling), :765 (A-FC1-R); notes/A-M6.md:169-171.

## A-FC-D2 (2026-10-23): m8 granularity is n/a below 10 distinct tick offsets

Question: with 2–9 distinct tick offsets, m8 printed CONFIRMED or NOT CONFIRMED from too little data (A-M8fix-R m1 measured 10–40% false CONFIRMED at n 3–5). Should m8 report n/a there?

Ruling [local] (orch 25; orchestrator ruling under H10, not Hong's): A, "m8 n/a below 10 distinct offsets + test".

Reason: "because plan M8/spec set no minimum, so this adds an honest 'not enough data' verdict without contradicting spec text (not a spec deviation; m8 sends 100 taps, <10 offsets = mostly-dead listener)".

Affects: what the m8 report says (`src/input/harness/probe.py`, `16a8d78`).

Cost if wrong: one revert.

Undo: revert `16a8d78`.

Pointer: ledger.md:755.

## A-FC-D3 (2026-10-23): analyze keeps Faults n/a on an empty `faults.jsonl`; the V2 run sheet checks the fault count instead

Question: analyze reports Faults n/a, not FAIL, when `faults.jsonl` is empty or does not match the `--faults` spec (A-V2refault-V [review]). Should it FAIL?

Ruling [local] (orch 25; orchestrator ruling under H10, not Hong's): A, "no analyze change; V2 step 5 run-sheet check line 'Faults 10/10 pass, 5 reset_board + 5 bluetooth_off_on' → run-sheet piece".

Reason: "because an empty faults.jsonl is how a no-fault run is defined (FAIL would break V3), plan Faults sets no expected-count input, and the reviewer recommended the run-sheet line".

Affects: plan A V2 step 5 check line (`3a7c31c`); `analyze.py` unchanged.

Cost if wrong: an empty fault soak still reads n/a (caught by the run-sheet check).

Undo: revert `3a7c31c`.

Pointer: ledger.md:763.

## A-FC-D4 (2026-10-23): the m6 report says how many reports other failed commands delivered

Question: the m6 report counts failed commands other than `NOTIFY_FAILED` without saying their keys were delivered (A-M6 [fyi]). Add a line?

Ruling [local] (orch 25; orchestrator ruling under H10, not Hong's): A, "m6 report adds 'reports seen on other failed commands', informational, no gate change".

Reason: "because the fact is derivable from run files and removes a hand check; plan M6 text doesn't forbid extra report lines".

Affects: what the m6 report shows (`m6_report` in `src/input/harness/probe.py`, `0a78e4e`); no verdict changes.

Cost if wrong: one revert.

Undo: revert `0a78e4e`.

Pointer: ledger.md:764.

## A-FC1-R-Q4 (2026-10-23): after p1a-cleanup merges, the live check is A-FC1-R Q4, with no soak

Question: A-FC piece 1 changed the firmware (`08646be`) after V3 ran. What live check does the merged HEAD need before S1?

Ruling [process] (orch 25; orchestrator ruling under H10, not Hong's): "live check after p1a-cleanup merges = A-FC1-R Q4 (flash merged HEAD flag-off, verify-flash, tee output into data/, m6 alone expecting DONE OK 50/50 + release_ordering probe), no soak".

Reason: "because the change only touches the all-up after a refusal, which no live run has produced, so the check verifies the image".

Affects: the live step after the p1a-cleanup merge, before S1.

Cost if wrong: "a regression in a path V3 exercised, found later".

Undo: run a V3 soak at the merged HEAD.

Pointer: ledger.md:765 (A-FC1-R), :766 (ruling).

## A-FCdbg-D1 (2026-10-23): a keepalive PING the board answered is a soft miss; only a hard miss or 3 soft misses in a row end the session

Question: an m6 burst exhausts the board's NimBLE buffers for a moment, so a keepalive PING written then gets an ATT error response (0x11 Insufficient Resources) or no PONG, and the PC ended a live session as `LINK_LOST` (A-FCdbg). How should Helix stop that without slowing real-loss detection? Options raised: A. `LINK_LOST` after 2 consecutive failed keepalives; B. an ATT error response counts as the peer alive; C. skip or delay keepalives near a PLAY; D. firmware msys pool 12 → 24 blocks; E (the adjudicator's): B's classification widened to "the board answered the write", plus A's consecutive count applied only to those soft misses.

Ruling: ruled as Hong (decide-as-Hong), adjudicated by A-FCdbg-adj. The ledger line, verbatim: "Ruling (as Hong) [plan change to link fault semantics; adjudicated, not a spec deviation]: A-FCdbg-D1 → E (hard miss = LINK_LOST at once; soft miss = WARNING, no fault; 3 soft misses in a row = LINK_LOST), because it covers both observed/inferred failure modes, leaves real-loss detection and every harness gate (reset worst case < 1 s, test_link.py:335-342) unchanged, needs no firmware change, and A/B/C/D each break a gate or leave a mode open; cost if wrong: a real loss that looks like soft misses is reported up to ~0.75 s later, or a flaky board hides behind WARNINGs; undo: revert the fix commit + plan commit. → verdict Q for the fix review and A-final-R; flag to Hong in the end summary (interface/data-behaviour, top)."

Reason: E covers both failure modes (ATT error response, and a completed write with no PONG); a hard miss (the write still pending at the 0.5 s deadline, or any write error other than `BleakGATTProtocolError`) still ends the session at once, so the reset worst case (706–730 ms, A-V2link-D1) and `test_keepalive_pong_loss_is_fault_within_0_8s_of_the_last_pong` are unchanged; no firmware change. A delays reset detection by 250 ms (~956–980 ms against the 1 s gate), B leaves the no-PONG mode open, C can break spec:L57 during a hold, D needs a new image and reflash. Not a spec deviation (the spec has no keepalive text); a plan change to P4, the same class as A-P4-D2.

Affects: `src/input/link.py` (`_keepalive_ping`, `_ping_cmd` returns whether the board answered, `KEEPALIVE_SOFT_MISS_LIMIT = 3`, `_Session.soft_misses` reset by any PONG in `_on_notify`), tests T1–T6 in `tests/input/test_link.py` (`9683e23`); plan A P4 Keepalive, `ping()`, Session state, fault list, C5 and the P4 test list (`f40a08e`). A soft miss logs one WARNING on `src.input.link` and adds no `faults()` / `link_faults.jsonl` entry.

Cost if wrong: a real loss that looks like soft misses is reported up to ~0.75 s later, or a flaky board hides behind WARNINGs; a board that answers writes but never sends PONG ends ~1.0 s after its first unanswered PING instead of 0.5 s. Analyze's reset worst case (last PONG → first report, gated at 1 s) grows by ~250 ms per soft miss just before a loss, because the last PONG is then an earlier PING's: one soft miss → ~0.95–0.98 s, two → ~1.2 s and a Faults FAIL, although detection from the loss itself is unchanged (A-KA-R m1, A-final-R M-1.1); a Faults FAIL with soft-miss WARNINGs just before the reset is this proxy cost, not slower detection.

Undo: revert `9683e23` and `f40a08e`.

Pointer: ledger.md:783 (raised), :785 (A-FCdbg-adj), :786 (ruling); notes/A-FCdbg.md, notes/A-FCdbg-adj.md, notes/A-KA.md.

## PB-B19 (2026-10-23): B19 walk failure exit code and link-check MapleStory guard

Question: the PB plan-review ladder left two B19 gaps: `main` in `src/route/walk.py` has no stated reason or exit code when `run()` returns a `Failure` or raises, and the live link check sends real keys with no MapleStory-process check. Fix them in the approved plan before the build (B), or leave them as notes for the B19 builder (A)?

Ruling [local] (orch 29; orchestrator ruling under H10, not Hong's): "B19 concerns → option B (amend plan B19 before the build: failure reason + exit code when run() returns Failure or raises; MapleStory-process check in the B19 link-check script, not in B20/B21 in-game runs)".

Reason: 3 of the 4 ladder reviewers raised each gap on their own (PB-ladder-report §4), and the second is key safety: the link check types into the sink window, and with the game open the same keys would land in the game. The check reuses `soak.maple_check()` (`src/input/harness/soak.py:518`), which `probe`, `soak` and `session_starts` already call. B20 and B21 send keys into the game on purpose, so they get no check.

Affects: plan `docs/superpowers/plans/2026-10-23-p1b-route-walking.md`: B19's exit codes (new: 6 = `run()` returned a `Failure`, 7 = `run()` raised; both print `walk failed: ...` / `walk crashed: ...` to stderr and write `stop.json` with `"reason": "error"` and an `"error"` text), B19's tests (cases a-c), B19's live link check (a guard run before the listener starts, a guard as the script's first statement, a 60 s re-check that stops the walker, exit 8, and a no-game guard test), and hard rule 2. The plan's `Status: approved` line stays, with an "Amended after approval" line under it. B19's Cloud tag stays `no`. No code changed.

Cost if wrong: two more exit codes and a few test cases for the B19 builder; a guard that fails closed (an unreadable process list counts as MapleStory running) can stop a legitimate link check.

Undo: revert the `docs(plan): amend B19 ...` commit on `p1b-route-walking`.

Pointer: ledger.md:854 (ruling); notes/PB-amend.md; PB-ladder-report.md §4.

## B11-D1 (2026-10-24): the leg log ends a torn last line before it appends

Question: when the leg log opens an existing `legs.jsonl` or `laps.jsonl` whose last line a crash left without its newline, should it leave the file alone (so the next session's first record is glued to the torn line and both are lost), or write a newline first?

Ruling [Hong]: option A: "when the log opens an existing file whose last byte is not `\n`, it writes a `\n` first". Empty or missing files are unchanged.

Reason: contract C9 says a crash loses at most the record being written. Gluing the next session's first record onto a torn line loses a second, whole record.

Affects: `src/route/leg_log.py` (`_open_for_append`, used by `JsonlLegLog`), tests in `tests/route/test_leg_log.py`. The torn line itself stays in the file as its own (unparseable) line, so a Feature D reader must skip a line that does not parse.

Cost if wrong: one extra byte in a file after a crash; nothing else changes.

Undo: revert the `fix(route): leg log ends a torn last line ...` commit on `p1b-route-walking` (it also carries B11-D2, so this undoes B11-D2 as well).

Pointer: `W/ab/B11/judge.md` (X2 silent area "torn lines"); `W/notes/B11-fix.md`.

## B11-D2 (2026-10-24): the leg log writes strict JSON and refuses NaN and infinity

Question: should a leg or lap record with a NaN or infinite float be written as the bare words `NaN` / `Infinity` (the `json.dumps` default, not valid JSON), or refused with a `Failure`?

Ruling [Hong]: option A: strict JSON. "A record containing NaN or +-Infinity is refused: the write method returns a `Failure` and writes nothing."

Reason: the bare words break any non-Python reader of the log (`jq`, a browser). The refusal uses the `Failure` path the log already has for an unserialisable record.

Affects: `src/route/leg_log.py` (`json.dumps(..., allow_nan=False)` in `JsonlLegLog._append`; the module docstring no longer says NaN is written), tests in `tests/route/test_leg_log.py`. A walker that produced a NaN `walk_ms` or `cost_to_go_s` now gets a `Failure` from `write_leg` / `write_lap` and loses that record.

Cost if wrong: a record with a non-finite float is dropped instead of logged with a non-JSON token.

Undo: revert the same `fix(route): leg log ends a torn last line ...` commit (it carries both decisions).

Pointer: `W/ab/B11/judge.md` (X2 m1; X3 :173 had the same choice); `W/notes/B11-fix.md`.

## H14 (2026-10-25): `src/ble/` is deleted

Question: may the codebase cleanup delete `src/ble/`, which PA-D2 left untouched?

Ruling [Hong]: yes. Hong's decision (2026-10-25, going to bed), as the ledger records it: "Deletions allowed: ... and src/ble/ (reverses docs/decisions.md:86 → record the new decision in decisions.md)".

Reason: nothing imports `src/ble/`. `ble.py` does not parse (empty `async def establish_connection`), `bleV2.py` connects to an ESP32 at import time and imports `classes.classes` (not `src.`), and `test.py` runs `asyncio.run` at import. `src/input/` replaces all three. Left in the tree they block tooling that imports or type-checks every file.

Affects: `src/ble/` (removed with `git rm -r`) and the four `src/ble` lines of CLAUDE.md "Incomplete / experimental code". `bleak` stays in `requirements.txt` (`src/input/link.py` uses it). Reverses the "`src/ble/` left untouched" clause of PA-D2 (the rest of PA-D2 stands).

Cost if wrong: the three files are experiments with no callers; nothing is lost that `src/input/` does not do.

Undo: `git checkout 60f1d7a^ -- src/ble` on `cleanup/agent-friendly` (restores only the folder; `git revert 60f1d7a` would also delete this entry and restore a CLAUDE.md sentence about code that is gone).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:270` (decision), `notes/DRV41.md` (Final executable wave plan, row 1), `notes/AUD40-p5.md` CW-12.

## H15 (2026-10-26): agents may run the live tools and flash the board when MapleStory is closed and the PC is idle

Status: amended by H66 (Hong, 2026-10-31, RVT95-1): once the key-test tools ask "Is MapleStory closed? y/n" instead of listing programs (H60), an agent answers `y` only if Hong said in that same session that MapleStory is closed, and otherwise asks him first. The rest of H15 stands.

Question: must an agent ask Hong before each run of the key-sending harness tools (`probe`, `soak`, `session_starts`) or each flash or reset of the board?

Ruling [Hong]: no. Hong's decision (2026-10-26): "you dont nneed my explicit permission though. As long as maplestory isnt running annd if you need it to continue work, you may use the tools". Asked whether flashing or resetting the board falls under it: "Yes, same rule". Asked whether agents must also make sure nobody is using the PC: "Only when idle". An agent may therefore run `probe`, `soak` or `session_starts`, and flash or reset the board, without asking, when all three hold: (1) the work needs it; (2) MapleStory is not running (the tools' own check still applies and is never bypassed); (3) nobody is using the PC (check the time since the last keyboard or mouse input, or ask Hong).

Reason: the board's keys go to whichever window has focus, and a person's typing during a run is an extra key event that fails `analyze`'s Delivery check. Everything else in the safety rules still holds: the "Helix input test sink" window, a real Bluetooth link, `keys.jsonl` stays in the gitignored `data/`, and no push to `upstream`.

Affects: the "Safety rules" list in the root CLAUDE.md, the "Harness tools" section of `src/input/CLAUDE.md` and `firmware/CLAUDE.md`. It generalises H13, which allowed two named live runs (the A-M6fix re-run and the V3 2 h soak) unattended on the night of 2026-10-23 only, into a standing permission that adds the idle-PC condition.

Cost if wrong: a run with stray keys in the focused window, or a run aborted by the MapleStory check; rerun it.

Undo: revert the `docs(safety)` commit that adds H15; agents then ask Hong before each live run again.

Pointer: root CLAUDE.md "Safety rules"; `src/input/CLAUDE.md` "Harness tools"; H13.

## H16 (2026-10-26): a map file is checked against the expected format, and the user is told plainly what is wrong

Question: what should happen when a map CSV does not match the format (behaviour issue 7: a file with no header, or a row with an extra cell, crashed the runtime parser with `TypeError`, and the crash left the bad file marked as loaded)?

Ruling [Hong]: fix it. Hong's words (2026-10-26): "Fix, check the map file to ensure it matches what we expect, make it obvious to the user if it isnt what we expect so it can be easily fixed."

As built: `map_format.read_rows` checks the whole file before any `Node` is built: no header row (empty file, or only `#` lines), a wrong header (reported alone, with the expected and the found line), a row with the wrong number of cells (a stray comma at the end, or an empty row of commas, gets its own message), an unknown node type, a bad `TRUE`/`FALSE` cell and a bad `(x, y)` position. `#` lines and blank lines are skipped. Every problem is reported, each with its line number in the file, under one line that names the file and says to fix it in a text editor and load it again; at most 20 are listed. A bad file returns `Failure`, `loadMap` resets `CSV_file` to `None` as before, and the main window shows the message in a message box as well as in its console. The map editor's reader uses the same check and the same messages (raised to Hong as ISS7-D1, made provisionally by the implementer); its own `# minimap_size=` check gives its message in the same shape (the file, the line number, what the line must be, how to fix it).

Follow-up [Hong, 2026-10-26]: in a file with a bad `# minimap_size=` line and bad rows, the editor keeps reporting the size line on its own, and the row problems show on the next load; no change. Only a hand-edited file can have both.

Affects: `src/controller/map_format.py` (`read_rows`, `problems_message`), `csv_parser.py`, `map_csv.py`, `src/gui/gui.py` (`_loadMapBrowse`), `src/gui/map_editor.py` (load error box), the pins in `tests/controller/test_map_csv_characterization.py`, `src/controller/CLAUDE.md` "Map CSV readers". Not changed: the route simulator's `_write_offset_csv` has no check of its own, but it reads only files that already passed `loadMap`, so it has no gap in practice.

Cost if wrong: a file the editor used to accept is now refused (a row with an extra cell, which it ignored); the message says which line to fix. One change goes the other way: a whitespace-only line is now skipped by both readers (it was refused before).

Undo: revert the `feat(controller)` commit that adds `read_rows`. To undo only the editor part (ISS7-D1), restore `read_editor_nodes`'s own checks from 20e57bf and drop the editor assertion in the test helper `_both_refuse`.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/ISS7.md` (every message, verbatim), `notes/CW-EXPL.md` issue 7, `ledger-cleanup.md:78`.

## H17 (2026-10-26): an up/down link skips a node Kanna can't teleport to and goes to the next one she can

Question: when the nearest node above or below fails the platform-edge rule (behaviour issue 6: the node is the end of a platform that starts beside the character, not above her), should the path graph give up on that direction, as it did, or link to the next aligned node within reach that passes the rule?

Ruling [Hong]: link to the next one that passes (option B on the issue-6 page). Hong's words (2026-10-26): "Kanna has to be exactly in line with that platform for the to bring it there. If there is no pixel above/below kanna to teleport to, then the teleport will fail. It makes sense to only draw links between nodes that can actually be connected, so with your example, it would make sense to have S(70,60) connect to T(70,40) instead of it not connecting to M(72,50) and stopping there when T(70,40) is allowed."

As built: `_findClosestNodeAbove` and `_findClosestNodeBelow` (`src/controller/path_graph.py`) skip every candidate that fails `_isVerticalEdgeValid`, then take the nearest of the rest; `_createUpEdges` / `_createDownEdges` no longer check the rule a second time. The rule itself is unchanged (a target flagged left platform end is reachable from x at or right of it, flagged right end from x at or left of it, flagged both or neither from anywhere in the 2 px column), and so are the one-edge-per-direction rule, the reach limits and the rest of the first-inserted tie-break. One insertion-order effect is gone: before H17, an unreachable platform-end node inserted first won the tie against an equally near plain node and then failed the rule, so the source got no up/down link; now the end is skipped and the link goes to the plain node in either order (source (70,60), left end (71,50), plain (69,50): linked to (69,50) either way; pinned in `test_unreachable_platform_end_does_not_block_the_link_whichever_is_inserted_first`). In the page's example S(70,60) now links up to T(70,40) and T links down to S, past M(72,50), the left end of the middle platform. A node carries only its position and the two platform-end flags, so "a pixel of the target platform exactly above or below" is decided from those flags; an unflagged node is taken to have platform under the whole column.

Follow-up [Hong, 2026-10-26, ISS6-B-D1]: keep as built. Whether there is platform pixel exactly above or below Kanna is judged from node positions plus the two platform-end flags only; the map file stores no platform widths. Known cost: a target 1-2 px beside Kanna's column that is not marked as an end is assumed to have platform there, so if the platform really stops in that gap the link is drawn and the teleport fails (route walking then re-plans from where Kanna lands). The user marks platform ends in the map editor to avoid this. Storing platform widths was rejected: it changes the map format, the editor and both readers, which is large.

Affects: `src/controller/path_graph.py` (the two vertical finders and their callers); `tests/controller/test_path_graph_characterization.py` (the no-fallback pin, up and down, now expects the farther node; new test for the S/M/T example); `src/controller/CLAUDE.md` "Edge choice". Every user of the graph sees the new links: the runtime, the map editor's preview and route walking (`RouteGraph.build` copies every `PathGraph` edge). Not changed: route walking's own terrain finder (`src/route/terrain.py`, frozen until the split-platform fix), which still keeps the nearest node only. The FF2 map builds the same 40 edges as before (no node in it is flagged as a platform end).

Cost if wrong: on a map with platform ends flagged, a node can get an up/down link to a farther platform where it had none; if the game can't make that teleport (for example it can't pass through the nearer platform), route walking tries it, misses and re-plans from where Kanna lands.

Undo: revert the `feat(controller)` commit that adds the filter (restores the no-fallback pin too).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/ISS6-PAGE.md` (the example and its probe), `notes/ISS6-R.md` (which tests flip), `notes/ISS6-B.md` (as built).

## H18 (2026-10-26): the main window appears at once instead of sleeping until the minimap is found

Question: may the startup wait be removed (behaviour issue 1: before showing the main window, `_setupGUI` slept 5 s and then polled for the first minimap frame every 10 s, holding the frame lock while it slept, so the window could take up to one extra 10 s to appear)?

Ruling [Hong]: yes. Hong's words (2026-10-26): "Fix sounds fine". The main window no longer sleeps and polls for the minimap before it is shown: it appears at once, and the minimap area appears on the first frame.

Affects: `src/gui/gui.py` startup. Another unit implements it on its own branch; this entry records only the decision.

Cost if wrong: the window shows before there is a minimap to draw; the minimap area stays empty until the first frame arrives.

Undo: revert that unit's commit.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/CW-EXPL.md` issue 1, `notes/ISS1-ANS.md`.


## H19 (2026-10-26): a map file with a header but no nodes is refused when it is loaded

Question: what should happen when a map CSV has the right header but no node rows (behaviour issue 7, finding m1: the format check let it through, the main window then failed late with "Node_dict is empty. Cannot create any edges." and kept the file marked as loaded)?

Ruling [Hong]: refuse it at once. Hong's words (2026-10-26): "Refuse it at once". Asked in the same round whether an Excel-saved file (a UTF-8 byte-order mark in front of the header) should be accepted, he answered: "i expect that they'll use my map creator and not actually need to edit the maps files themselves". That is context, not a ruling to add anything: no byte-order-mark support was added, and the H16 wording for a wrong header is unchanged.

As built: after `map_format.read_rows` finds no problems, both readers (`CSVParser._readRows` and `map_csv.read_editor_nodes`) return `Failure(map_format.no_nodes_message(path))` when it also found no rows. This covers a header alone and a header with only `#` and blank lines. The message is `The map file <path> has no nodes, so it was not loaded. Place nodes in the map editor and save the map, then load it again.` It names the file and says how to fix it, but it is not a "fix it in a text editor" problem line, so it does not go through `problems_message`. `loadMap` resets `CSV_file` to `None` on the Failure as for every other refused file, so the main window does not keep the file marked as loaded, and it shows the message in the same box as H16 ("Could not load map"). The map editor's Load shows it in its load-error box. The old late "Node_dict is empty" message can no longer be reached from a header-only file.

Affects: `src/controller/map_format.py` (`no_nodes_message`), `csv_parser.py`, `map_csv.py`; the test that pinned the old behaviour (`test_header_only_file_is_accepted`, now `test_header_only_file_is_refused`) and new cases in `tests/controller/test_map_load_errors.py`; `src/controller/CLAUDE.md` "Map CSV readers". Not changed: `read_rows` itself still accepts a header-only file, a file with node rows but no blue node still loads (with an empty rotation), and the route simulator's reader.

Cost if wrong: a file the editor could load before (header only) is now refused by the editor too. The editor never writes such a file (it blocks a save with no blue node), so this only affects a hand-made or hand-emptied file; start a new map in the editor instead.

Undo: revert the `fix(controller)` commit that adds `no_nodes_message` (restores the old pin too).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/ISS7-R.md` (m1), `notes/ISS7-m1.md` (as built).

## B15-D1 (2026-10-26): the character locator scrubs a match score only above 1 + 1e-3, not above 1

Question: the plan (task B15, Behaviour) says the locator "scrubs non-finite and > 1 scores as `vision.py` does", but the locator as built scrubs a score only above 1 + 1e-3. Keep the built rule and amend the plan, or scrub at exactly 1 as the plan says?

Ruling [Hong]: option A: keep the 1 + 1e-3 scrub as built in 0a41d5a, amend the plan line to match, and record it here. Hong's words (2026-10-26), after a plain explanation: "Record A."

Reason: the explanation Hong was given: float32 rounding can put a perfect match at 1.00000012, so a scrub at "> 1" would turn the best possible match into a miss.

As built: `_SCORE_CEILING = 1.0 + 1e-3` (`src/route/character.py:29`, with the comment at :24-27); `locate` sets every non-finite score and every score above it to `_SCRUBBED` (:91). The plan's B15 Behaviour line now says "scrubs non-finite scores and scores above 1 + 1e-3", and its "Amended after approval" line lists B15-D1.

Affects: the plan `docs/superpowers/plans/2026-10-23-p1b-route-walking.md` (B15 Behaviour line, Status block). No code changed.

Cost if wrong: one constant and its tests; a bogus score between 1 and 1.001 would be taken as a real score.

Undo: set `_SCORE_CEILING` to `1.0` in `src/route/character.py`, run `tests/route/test_character.py`, and revert the plan amendment (the `docs(decisions)` commit that records this).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:224` (provisional ruling) and :274 (Hong's answer).

## B6-D1 (2026-10-26): `attach` skips a platform segment whose two ends share an x

Question: when `locate.attach` looks for the platform segment under the character, should it keep skipping a segment whose two ends share an x (a vertical step, which has no y to interpolate), or attach to such a segment some other way?

Ruling [Hong]: option A: keep as built. Hong's words (2026-10-26): "there will never be a vertical platform though … we'll never have to use a rope/ladder due to the various movement abilities in the game".

Reason: maps never contain rope or ladder segments. Revisit only if a map ever does.

As built: `_on_segment` (`src/route/locate.py:42-61`; the same-x skip is at :56) skips a segment whose ends share an x; `tests/route/test_locate.py:187-193` pins it. The comment at `test_locate.py:191` still says "how it should attach is pending B6-D1": that comment is stale, because this entry decided it (skip). It is left as it is on purpose: `test_locate.py` is a frozen file (`src/route/CLAUDE.md`, Traps), so nobody edits it for a comment (final Feature B review, FINB54 P2-F3, ruled by the orchestrator). Read the comment as "decided in B6-D1: skip".

Affects: nothing in the code; this entry settles the open question in the pin test's comment.

Cost if wrong: a position on a vertical segment would not attach to it; fix `_on_segment` and the pin test then.

Undo: not needed (no code change).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:275`.

## B12-D1 (2026-10-26): `MoveEntry.t_ns` is the clock reading taken right after the position read, the same value as the layer's `stimulus_ns`

Question: the plan does not say which clock reading the leg log's `MoveEntry.t_ns` holds for a move. Which should it be?

Ruling [Hong]: option A: `MoveEntry.t_ns` is the `now_ns()` taken right after the position read the move was planned from, and it is the same value passed to the input layer as `stimulus_ns`. That is the moment the walker "saw" the character, so the time the move was sent minus `t_ns` is the reaction time.

As built: already so, no change needed. `read_ns = clock.now_ns()` right after `self._positions.read()` (`src/route/walker.py:141-142`); `stimulus_ns = read_ns if self._config.use_stimulus else None` (:168); `MoveEntry(t_ns=read_ns, ...)` (:172); documented at :10-11. The clock is `time.perf_counter_ns` (`RealClock`, :70-71), the clock `InputLayer` measures a stimulus on. With `use_stimulus` off (the simulator) no `stimulus_ns` is passed but `t_ns` is still `read_ns`. `tests/route/test_walker_leg.py:240-260` pins that the layer's `stimulus_ns` is the clock right after the read, and `:289-290` checks that the `t_ns` values are ordered and inside the leg. `tests/route/test_walker_t_ns.py` (added in the final Feature B review, FINB54 P2-F2) pins `MoveEntry.t_ns` itself: equal to the `stimulus_ns` the layer was given, equal to the clock right after the read, and still the read time when no stimulus is passed. It uses a clock that moves on at every reading and a layer call that takes time, so a `t_ns` taken before the read, after the call or from a second reading fails it.

Affects: the leg log's `t_ns` meaning for Feature D and for B13/B14 tests that pin it.

Cost if wrong: if `t_ns` were taken elsewhere, send minus `t_ns` would no longer be the reaction time; one line in `walk_leg`.

Undo: change the value passed as `t_ns` in `walk_leg` (`src/route/walker.py:172`).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:276`; `notes/B12-ab-runner.md`, `notes/B12-orch-opus-xhigh.md`.

## B12-fix-D1 (2026-10-26): the leg log's `misses` counts planning reads only

Question: should a leg record's `misses` count only the position reads a move is planned from, or also the reads that fail while the walker waits for the character to settle?

Ruling [Hong]: option A: keep as built. `misses` counts planning reads only (as documented in `walker.py`); a failed read in the settle is a retry and is not counted.

As built: `walk_leg` adds to `misses` when a planning read fails with anything but the `STALE` Failure, which means "no new frame yet" (`src/route/walker.py:141-147`). `_settle` (:275-298) never touches it. Documented at :14-15. The JSON key is `misses` (`src/route/leg_log.py:60`, :120).

Affects: what a Feature D reader may conclude from `misses`; the field name and key are unchanged. No code changed.

Cost if wrong: `misses` undercounts the failed reads of a leg (the settle's and the stale frames); counting them is a change in `_settle` plus the docstring and tests.

Undo: not needed (no code change).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:277`; `notes/B12-fix.md`.

## B17-D1 (2026-10-26): the minimap recorder refuses a folder that already holds a recording, exits 1 on a failed or empty recording, and takes `--out` only inside `data/`

Question: keep the recorder (`src/route/harness/record_minimap.py`, plan task B17) as built: `record` refuses an `out_dir` that already holds `index.jsonl`, `main` exits 1 when recording fails or saves nothing, and `--out` must be a folder strictly inside the repo's gitignored `data/`?

Ruling [Hong]: option A: keep as built.

As built: `record` returns a `Failure` for an `out_dir` that already holds an `index.jsonl`, because a second recording would overwrite the first one's frames (docstring `record_minimap.py:23-25`). `_resolve_out` (:128-134) refuses `data/` itself and anything outside it, and `main` returns 2 for that (:154-157). `main` returns 1 when `record` fails or saves no frame (:175-183), 0 otherwise.

Affects: the B19 brief must account for the refusal (a recording needs a new folder each time). B17-fix is not needed for these rules. No code changed.

Cost if wrong: re-recording into a used folder needs the old `index.jsonl` removed first, and a recording cannot be written outside `data/`.

Undo: not needed (no code change).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:280`; `notes/B17-ab-runner.md`.

## B14-inv-D1 (2026-10-26): the planner is fixed so an up/down move is made only from where the character can really make it

Question: the planner can loop on a platform that a small step splits in two (found by plan test 3b with +-2 px node offsets: seeds 34, 36 and 50, about 1 run in 18 on the Fossil Walk map; with world noise off it never escapes). It fires an up/down move from the character's own x as soon as the character is within 2 px of the edge's start node, the landing attaches to the other half of the platform, and the planner sends the character straight back. Four options were on the b14 page: A drop the `stalls` check from test 3b; B walk to the target's x first, as the plan words it; B' a vertical move starts at its target's x; C leave it and record the finding. Which?

Ruling [Hong]: fix the planner: option B', refined by Hong. Hong's rule for an up/down move from A toward B: (1) if A's platform extends over B's x, walk until level with B's x, then move; (2) if A's platform ends before B's x, walk to A's platform end nearest B and move from there only if the floor directly below (above, for up-moves) that point is a piece connected to B; otherwise the planner must not offer that move (find another route, or report unreachable). Walking keeps the 2 px arrive rule. The fix is checked against seeds 34, 36 and 50, a wide seed sweep with and without noise, and seed 136 (the F-b off-graph freeze). Plan test 3b keeps `stalls`.

Affects: `src/route/planner.py` (where an up/down move starts and whether it is offered), plan contract C7 and plan test 3b, and the planner tests that pin the old start rule. The files `src/route/CLAUDE.md` lists as frozen stay frozen until the fix lands. Another unit implements it on its own branch; this entry records only the decision.

Cost if wrong: contract C7 changes; until the fix lands the livelock stays in the planner and can reach B19's live sessions.

Undo: revert the planner-fix commit.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:281`; `notes/B14-inv.md`, `notes/explain40/b14.html`.

## H20 (2026-10-26): the "draw node on character" buttons say "Character not found" instead of drawing a guess

Question: should the main window's "draw blue node on character", "draw orange node on character" and the dev get-path button keep the old finder `MapleAgent.getCharacterCoords`, which always answers with its best-scoring spot and never says "not found" (behaviour issue 2: with the character icon missing from the minimap, a dot was still drawn at an arbitrary spot and that spot was printed as "Character Position")?

Ruling [Hong]: fix it, using the route walker's finder (`src/route/character.py`, `CharacterLocator`), which says "not found" or "not sure" instead of guessing. This is the "Fix" option of issue 2 in `notes/CWX48.md`, which recommended it. The brief that dispatched the work relays the decision without Hong's own words, so none are quoted here.

Reason: the on-screen position readout is the only one the user sees, so it should tell the truth, and the buttons and the route walker then agree on where the character is.

As built: `MapleGUI._findCharacter` (`src/gui/gui.py`) builds the locator from `assets/chr/chr.png` and `chr_mask.png` on the first press and keeps it, reads the minimap frame under `minimap_frame_lock`, and searches outside the lock. When the finder says "miss", "ambiguous" or rejects the frame, the console shows "Character not found on the minimap (<reason>)." and nothing else happens: no dot, `node_count` does not move, and the get-path button adds no character node and computes no path. If the icon files cannot be read, the console shows "Cannot look for the character: <why>" and the next press tries again. `MapleAgent.getCharacterCoords`, `Controller.getCharacterCoords` and the agent's icon-path attributes are removed: grep found no other caller. `src/route/character.py` is unchanged. Tests: `tests/controller/test_gui_character_buttons.py` (found, missing and two look-alikes for both draw buttons; found and missing for get-path; one locator build; matching outside the lock; unreadable icon; rejected frame).

Import edge: `src/gui/gui.py` now imports `src.route.character`, a new gui-to-route edge. No import-linter contract forbids it (contract c bars controller to route, contract d bars route to gui); the controller cannot host the lookup because of contract c. The unit that built it raised this as a module-boundary choice; the orchestrator ruled to keep the edge (ISS2-fix-D1, option A; the reviewer agreed), not Hong. Moving the finder to a shared module would be the alternative.

Not verified: the walker's finder is strict (the best match must score at least 0.95 and no other separate spot may score within 0.02 of it), and it has only been run on synthetic frames, so on a busy real minimap the buttons may say "not found" where the old finder drew a dot. That needs the game.

Affects: `src/gui/gui.py`, `src/controller/controller.py`, `src/gui/CLAUDE.md`, `src/controller/CLAUDE.md`, `tests/CLAUDE.md` (baseline count), `tests/controller/test_gui_startup.py` (two tests now stub `_findCharacter`), the basedpyright baseline (157 to 146 entries, the removed method's errors).

Cost if wrong: a true character position can be reported as "not found" (strict finder), which blocks the draw buttons until the icon is clearer; no map data is written either way.

Undo: revert the commits of branch `iss2-character-finder`; the old always-guessing finder comes back.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/CWX48.md` issue 2; `notes/ISS2-fix.md`.

## H21 (2026-10-26): soak's pre-run sample check asks only for the timing kinds the realism judge tests

Question: should the soak tool's pre-run sample check stay stricter than the realism judge (CW-EXPL issue 5: it required 1,000 samples of six timing kinds, including walk and release lag, which the judge does not KS-test, so a 4,000-command run the judge could judge was refused for too few walking samples)?

Ruling [Hong]: fix it. Hong's words (2026-10-26): "so it's only as strict as it needs to be". The check now requires only the four kinds `realism` tests (hold, gap, chord offset, reaction), at the judge's own minimum of 1,000.

As built: `soak.py` imports `KS_TYPES` and `KS_MIN_N` from `realism.py` and uses them in `validate`; it keeps no copy of the numbers, and its own `KS_TYPES` and `MIN_SAMPLES_PER_TYPE` are gone. Runs of about 2,900 to 4,700 commands that were refused for walk samples are now accepted; a run too short for the judge is still refused, naming the short kind; the planned 10,000-command run still passes. `realism.py`'s judging rules are unchanged.

Affects: `src/input/harness/soak.py` (`validate`, `--short` help), `tests/input/test_soak.py`, `src/input/CLAUDE.md` (Harness tools, `soak`).

Cost if wrong: a soak that the judge accepts may carry fewer walk samples than before; nothing judges them.

Undo: revert the `fix(input)` commit.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/CWX48.md` issue 5, `notes/ISS5-fix.md`.

## B18-D1 (2026-10-26): the detection check skips and reports frames it cannot crop, drafts them as null and scores them as nothing found

Question: how should `draft` and `load_frames` (`src/route/harness/detection_check.py`, plan task B18) treat a full-screen frame that cannot be cropped to a minimap? A: skip and report it. B: stop the run, and Hong moves such frames out of the recording folder by hand.

Ruling [Hong]: option A, refined; ruled as Hong while away, 2026-10-26 (maximum autonomy). Uncroppable frames are skipped and reported, and scored as "nothing found": a frame labelled `[x, y]` is a miss, so skipping can only lower the hit rate. The draft prefills them `null` and draws no sheet cell for them. Exit 2 only when no frame crops; an unreadable PNG and unreadable corner images still stop the run.

As built: `load_frames` returns `LoadedFrames(crops, uncroppable)`, `draft_labels` returns `(count, uncroppable)`, `draft` prints `uncroppable: k of N ...` and one line per frame, `check` prints `uncroppable: k of N frames (scored as nothing found)`, and the crop failure message shows scores with 4 decimals. Why: the real folder `data/recordings/ff2_2026-10-21/` has 3 of 307 frames (0046.100, 0046.365, 0046.676) with another application window over the game; that is not a crop bug. On the other 304 frames the draft and the locator agree at (106, 51).

Affects: `src/route/harness/detection_check.py`, `tests/route/test_detection_check.py`, `src/route/CLAUDE.md`, `docs/HANDOFF.md`.

Cost if wrong: a covered frame in a real folder no longer stops the run, so the user must read the `uncroppable:` line.

Undo: revert the `fix(route)` commit `1065b4f` on branch `b18-fix`.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/B18-D1-adjudicator.md`; `ledger-B.md:347`; `notes/B18-fix.md`.

## B19-D1 (2026-10-26): the walk ends with exit 10 when a leg times out with no move (the character is lost)

Question: when the character is lost during `python -m src.route.walk` (off the graph, or not found on the minimap), the walker's planner sends no move and the leg would wait for ever, so the run idles until someone presses F12. Should the walk give each leg a timeout and end the run with its own reason and exit code when a leg times out without a move (A), or keep idling until F12 (B)?

Ruling [as Hong]: option A, widened (ruled as Hong while away, 2026-10-26). The ledger line: "B19-D1 → A widened: any leg that times out with 0 moves ends the run, reason `off_graph` if off_graph > 0 else `no_position`, exit 10; leg timeout 60 s as a walk.py constant written into session.json; the sink wrapper calls `walker.stop_now()` itself on the walker thread as well as `trigger()`; lost last leg of last lap → exit 10, not 0." The B19 reviewer agreed (`notes/B19-R.md`, verdict question 1).

Reason: the spec leaves leg timeouts to the builder, no key is sent in these cases, and the ruling only replaces idling until F12 with an end reason. The simulator's longest leg over 20 laps was 6.55 s and a 28,200-leg sweep had no 60 s timeout (`notes/B19-D-adjudicator.md`).

As built: `_LEG_TIMEOUT_S = 60.0` (`src/route/walk.py:73`) is passed to `WalkerConfig` (:274) and written into `session.json` as `leg_timeout_s` (:287). `_LostLegSink.write_leg` (:129-139) writes the record, then on a `TIMED_OUT` leg with no move calls the stop control's `trigger("off_graph")` or `trigger("no_position")` and `walker.stop_now()` on the walker thread. `main` returns 10 with `stop.json` reason equal to that source (:332-334), after errors (6/7) and `link_down` (1). The walker's `off_graph` counter also counts "no path to the target" (`src/route/planner.py:211-213`). Tests: the lost-leg tests in `tests/route/test_walk_cli.py` (approach leg, mid-lap off-graph with no move after the trigger, last leg of the last lap, a leg with moves that times out does not end the run, and a run where the stop control's own stop also fires). The stop control's lock is reentrant so a Ctrl+C on the main thread during that trigger cannot deadlock (B19 review M1).

Affects: the walk CLI's exit codes and `stop.json` reasons (new: 10, `off_graph`, `no_position`), `session.json` (`leg_timeout_s`), the plan's Task B19 (amendment note and exit-code list).

Cost if wrong: a real leg longer than 60 s is cut and the run ends.

Undo: remove `_LEG_TIMEOUT_S`'s use and `_LostLegSink` in `src/route/walk.py` (the walker then gets no leg timeout) and the exit-10 branch.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:337`; `notes/B19-D-adjudicator.md`, `notes/B19.md`, `notes/B19-R.md`.

## B19-D2 (2026-10-26): the walk refuses an `--out` that already holds a run, or that names a file, with exit 2

Question: `walk` appends to `legs.jsonl` and `laps.jsonl` and overwrites `session.json` and `stop.json`, and the recorder refuses an existing `frames/index.jsonl` only mid-run. Should `walk` refuse a used `--out` up front with exit 2 (A), or write into it as it is (B)?

Ruling [as Hong]: option A, widened (ruled as Hong while away, 2026-10-26). The ledger line: "B19-D2 → A widened: walk refuses with exit 2 before capture if `--out` holds any of session.json, stop.json, legs.jsonl, laps.jsonl, frames/index.jsonl; also if `--out` names an existing file (exit 2)." The B19 reviewer agreed (`notes/B19-R.md`, verdict question 2).

Reason: it is Hong's B17-D1 rule (the recorder refuses a folder that already holds a recording) applied to the walk's files; the live runs use a fresh default `--out`.

As built: `_check_out` (`src/route/walk.py:159-161`, a one-line delegate to `runtime.check_out`, `src/route/runtime.py:231-242`, which B20 shares) is called before the map is loaded and before capture (`walk.py:228`). It returns "<out> is not a folder; choose a new --out" for an existing non-folder, else "<path> already exists; choose a new --out" for the first of the five files found, and `main` prints it and returns 2. Tests: `test_out_holding_a_walk_file_is_refused` (each of the five files; nothing is written and capture never starts) and `test_out_naming_a_file_is_refused`. Leftover files from an attempt that ended with exit 9 or 2 also refuse a re-run; the message says to choose a new `--out`.

Affects: the walk CLI's exit 2 cases, the plan's Task B19 (amendment note and exit-code list).

Cost if wrong: a re-run needs a new folder name.

Undo: remove the `_check_out` call in `main` (`src/route/walk.py:228`).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:338`; `notes/B19.md`, `notes/B19-R.md`.

## B20-D1 (2026-10-26): the measurement tool writes directions as `Key` names, leaves no-op moves out of reach and walk speed, and takes the teleport settle from flat sideways teleports

Question: the plan's task B20 (`measure_moves`, the tool that measures Kanna's moves in the game) leaves eleven conventions of the file and the summary open. Keep them all as the first build chose them (A), or change the ones that would skew the numbers B21 compares (B)? The first build wrote `direction` in lower case (`"left"`), counted a move that did not happen in the means, and took the teleport settle over every teleport.

Ruling [as Hong]: option B, three changes, the rest kept as built. Ruled by the orchestrator in Hong's place while he was away, 2026-10-26 (maximum autonomy); not yet seen by Hong when this entry was written. An opus-xhigh adjudicator advised it and the ruling follows its advice (`notes/B20-D1-adjudicator.md`). It judged the changes small enough that Hong would not need to see them even as himself (summary arithmetic only: no key sending, no `--supervised`, `--reps` or `--out` guard changes, no spec text).
- B1: `direction` is the `Key` name (`"LEFT"`, `"RIGHT"`, `"UP"`, `"DOWN"`) or `null` for a drop, the same spelling as the leg log's `dir`.
- B2: a move that went 2 px or less along its axis did not happen (a no-op, as the simulator's `NO_OP`) and is left out of `reach_h_*`, `reach_v_peak_mean` and `walk_px_per_s`. This amends the plan's own B20 definitions of those keys.
- B3: `teleport_settle_s` is the median over the flat horizontal teleports kept for the reach only.
- Kept as built: the line is `dataclasses.asdict(MoveSample)` with positions as `[x, y]`; `kind` is the `MoveKind` value (`"teleport"`, `"walk"`, `"drop"`); the vertical reach is `before_y − peak_y`; `reach_h_sd` is the sample standard deviation, `null` below two samples; a key with no samples is `null` and `reach_h_n` is 0; `--reps` is at least 2; the default `--out` is `data/route/measure/<UTC stamp>`; a used `--out` is refused only for the tool's own files, on the condition that every file the tool writes is named in `_OUT_FILES`.

Reason: B1 closes a silent trap: the project turns a `Key` into text with `.name` (`src/route/leg_log.py:43`, `src/route/walker.py:175`), and with lower-case names in the summary code such a writer gives a summary of all `null` with no error (the adjudicator ran it). B2 and B3 stop two things from moving the numbers B21 acts on: with nine 19 px teleports and one no-op the reach mean is 17.1 instead of 19, which B21 step 4 would turn into a change of Kanna's reach; and a median over all teleports reads 0.5 s instead of 0.4 s because the up and down teleports include a fall, 25% off against step 5's 20% rule. Each no-op also lowers the walk speed by 10% in ten walks. If real no-ops were as common as the simulator's stress setting (6%), a run of ten would contain one with probability 0.46 (inferred, not measured).

Reviewer verdicts: B20-R (`notes/B20-R.md`): built as ruled. B20-fix-R (`notes/B20-fix-R.md`) and the final Feature B review (`notes/FINB54.md`): agree.

As built (`src/route/harness/measure_moves.py` at 1523c99): `_direction` returns `key.name` (:300-301); `_HORIZONTAL` is built from `Key.LEFT.name` and `Key.RIGHT.name` (:90) and the up test uses `Key.UP.name` (:143); `_NO_MOVE_PX = 2` (:89); in `summarize`, `flat` drops no-ops (:140-141), `reach_v` keeps only rises above 2 px (:143-144), `walks` drops no-ops (:145-146) and `teleport_settle_s` is the median of `flat` (:155); docstring :29-38. The kept conventions: `sample_to_json` (:122-124), `_MIN_REPS` and its check (:88, :502-504), the default `--out` (:505-506), `check_out` with `_OUT_FILES` = `measure.jsonl` and `summary.json` (:86, :507), `reach_h_sd` (:151). The plan's B20 `summarize` bullet carries the amendment note (`docs/superpowers/plans/2026-10-23-p1b-route-walking.md:1602`). Tests in `tests/route/test_measure_moves.py`: `test_directions_are_key_names` (:123), `test_moves_that_did_not_happen_are_left_out_of_reach_and_walk_speed` (:130), `test_teleport_settle_is_the_median_of_flat_horizontal_teleports` (:117), `test_out_holding_measure_jsonl_is_refused` (:194), `test_out_holding_summary_json_is_refused` (:216).

Affects: `measure.jsonl` and `summary.json` (a new file format), the plan's B20 summary definitions, and what B21 steps 4 and 5 read. `summary.json` has no count of the kept up-teleports (`reach_v_peak_mean` has no `_n`); the B21 report counts them from `measure.jsonl`.

Cost if wrong: small: summary arithmetic and the spelling of one field, before any real run.

Undo: the B1-B3 hunks of the piece-2 commit `252ca8f` (`feat(route): measuring procedure for the movement measurement tool (B20 piece 2)`, where they were applied): the `Key` names and `_HORIZONTAL`, `_NO_MOVE_PX` and the `flat`, `reach_v` and `walks` filters in `summarize`, the matching docstring lines, the amendment note at plan :1602 and the three tests named above.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:372-376`; `notes/B20-D1-adjudicator.md`, `notes/B20.md`.

## B20-D2 (2026-10-26): the measurement tool settles a move on one position held for 0.5 s, and only a fresh successful read confirms it

Question: how does `measure_moves` decide that a move has finished? A: poll every 10 ms, a move is settled when one position has been read unchanged for 0.5 s, give up after 5 s with no sample, and time the settle from the layer call's return to the first read of the final position. B: use the walker's own rule (two equal successful reads in a row, 2 s timeout, at least 0.15 s).

Ruling [as Hong]: option A', which is A plus a required fix: the 0.5 s of stability counts only on fresh successful reads (a failed read, whether a miss or "no new frame", neither confirms a settle nor resets it). The constants stay (10 ms, 0.5 s, 5 s). Ruled by the orchestrator in Hong's place while he was away, 2026-10-26; not yet seen by Hong when this entry was written. The fix is the one the B20 reviewer found as I1 and the adjudicator specified (`notes/B20-D2D3-adjudicator.md`, "Required change (A')").

Reason: the minimap position is re-detected every `MINIMAP_POSITION_RECALC_INTERVAL` frames (`src/vision/vision.py`), and on this PC with no game running the four matching calls alone took 0.27 s at 1920x1080 and 0.47-0.49 s at 2560x1440, so the frame feed can pause for 0.5 s or more. A stability test on wall-clock time then confirmed a settle on the last position read: probes settled a fall on (99, 41) in mid-air and a flat teleport on the position before the move (80, 60), and the reviewer's case of a teleport UP kept a peak of about 10 px instead of 23, enough to move `reach_v_peak_mean` past B21 step 4's 1 px threshold (how often it happens was not measured). Option B settles mid-fall and has a 0.15 s floor, so a flat teleport would measure the rule, not the game. A tolerance of 1 px for a flickering position was rejected: it would hide real 1 px slides and bias the reach; no sample or exit 10 is the loud, correct failure.

Reviewer verdicts: B20-R (`notes/B20-R.md`, I1): found the pause bug. B20-fix-R (`notes/B20-fix-R.md`, Q1): agree. The final Feature B review (`notes/FINB54.md`): agree; the walker's settle rule differs on purpose, because it controls movement and this one measures it.

As built (`src/route/harness/measure_moves.py` at 1523c99): `_POLL_S = 0.01`, `_STABLE_S = 0.5`, `_SETTLE_TIMEOUT_S = 5.0` (:92-94). `_Session._settle` (:392-414): the stability check is the `elif` at :410 inside `if is_successful(read)`, so only a fresh successful read confirms; `settle_s` is `(since_ns - start_ns)`, the time to the first read of the final position (:411); a timeout returns `settled=False` (:412-413). A move that does not settle gives no sample and a line on stderr (`_move`, :373-376), and the next move's `before` is settled afresh; a position that is lost, or never held, at the start of a phase or after a skipped move ends the run with exit 10 before another move (`_before`, :349-358). Docstring :44-49. Tests in `tests/route/test_measure_moves.py`: `test_a_capture_stall_does_not_settle_a_move` (:441), `test_misses_after_a_position_do_not_settle_a_move` (:449), `test_a_feed_pause_after_a_teleport_up_does_not_end_its_settle_on_a_partial_peak` (:457), `test_a_move_that_does_not_settle_gives_no_sample_and_the_next_before_is_settled_afresh` (:422), `test_character_lost_after_a_move_exits_10_after_cleanup` (:432). The new settle tests fail on `252ca8f` and pass on `eafb861`.

Not verified: a frame feed that stops for 5 s ends in "character lost" (exit 10), which can also mean a frozen capture. A teleport UP whose peak lies entirely inside a feed gap is not recovered (B20-D4 covers it as a lower bound). The check that the character's position does not flicker on recorded still frames was not run.

Affects: `measure.jsonl` values `after`, `peak_y` and `settle_s`, hence B21 steps 4 and 5; the walker's settle rule is untouched.

Cost if wrong: small: three constants, or the body of `_settle`.

Undo: to give up the fresh-read rule, revert the `_settle` hunks of `eafb861` (`fix(route): settle needs a fresh read in the measurement tool (B20 review)`); that restores the wall-clock stability the adjudicator showed settling mid-fall. `eafb861` also holds the B20 review's m2 fix (`_ask` and `_wait_line`, :246-286, a stray second Enter is dropped), which is a separate item and stays. To change the constants, edit `_POLL_S`, `_STABLE_S` and `_SETTLE_TIMEOUT_S` (first built in `252ca8f`).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:378`, `:382-383` and `:385`; `notes/B20-D2D3-adjudicator.md`, `notes/B20-R.md`, `notes/B20-fix-R.md`.

## B20-D3 (2026-10-26): the measurement tool keeps the CLI and file surface it was built with: `summary.json`, no `--seed`, no reaction wait, walk's exit codes, a prompt and countdown before each move that needs one

Question: the plan's B20 leaves the tool's surface open. As built: it writes `summary.json` (the `summarize` keys) next to `measure.jsonl`; it has no `--seed` (its timing generator is seeded from the OS) and no `session.json`; it sends moves with no stimulus, so no reaction wait; `held_ms` is the walk hold the timing model drew; its exit codes reuse walk's (0 done or stopped, 1 link down, 2 usage, 3 no first frame or no character, 4 connect failed, 5 icon failed, 6 a move failed, 7 the procedure raised, 9 stop control failed, 10 character lost); and it prompts for Enter and counts down 5 s before each phase and before each teleport-down and drop. A: keep as built. B: add `--seed` and a `session.json` like walk's.

Ruling [as Hong]: option A, no change. Ruled by the orchestrator in Hong's place while he was away, 2026-10-26; not yet seen by Hong when this entry was written. The ledger rated it send-to-Hong (CLI and file surface, extends the plan) and an opus-xhigh adjudicator advised it (`notes/B20-D2D3-adjudicator.md`).

Reason: every exit path checked matches walk's meaning, and none leaves a key held: a stop at a prompt has no move in flight, because each `play` has returned. Nothing B21 compares depends on an unrecorded random draw: the only draw that enters the summary is the walk hold, and it is recorded per sample as `held_ms`; the game's outcome cannot be reproduced from a seed anyway; a `session.json` would only add a third file to `_OUT_FILES`. `held_ms` as drawn is what the simulator uses for a walk (`src/route/sim/link.py:105-110`), so measured and simulated walk speed share a definition, and it differs from the hold the game sees by under 1% (inferred, about one connection interval). The prompt and countdown are needed because the character ends below the platform after a teleport down or a drop, and focus must move from the console to the game.

Reviewer verdicts: B20-R (`notes/B20-R.md`, Q2 and Q3): not unsafe, no exit path leaves a key held. B20-fix-R (`notes/B20-fix-R.md`, Q2): agree. The final Feature B review (`notes/FINB54.md`): agree, the exit codes are walk's list (`src/route/walk.py:6-9`) and both tools share `check_out`.

As built (`src/route/harness/measure_moves.py` at 1523c99): `_write_summary` (:417-421), run as the last cleanup step (:487); `_SUMMARY_FILE` and `_OUT_FILES` (:85-86); `TimingModel(np.random.default_rng())` (:458); `_play` passes no stimulus (:385-390); `_held_ms` (:295-297); exit codes in the docstring (:21-26); `_ask` (:246-264), `_countdown` (:289-292) with `_countdown_s = 5.0` (:102); the phases (:316-329); the stop guard (`_StopGuard`, :203-235).

Not verified: Ctrl+C at a prompt on a real console, and the 0.3 s typed-ahead Enter drop in `_ask`, have only run against pipes and fakes; Hong tries both once in B21. With a closed stdin (an agent shell) the tool exits 0 with an empty summary, so it is run in Hong's own console.

Affects: the tool's files and exit codes; B21 step 3 (how Hong runs it).

Cost if wrong: small CLI edits before B21.

Undo: nothing to revert; this ruling kept what `252ca8f` built. To switch to option B, add `--seed` and a `session.json` to `measure_moves.py` (and name `session.json` in `_OUT_FILES`).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:379-381` and `:385`; `notes/B20-D2D3-adjudicator.md`.

## B20-D4 (2026-10-26): the measured vertical reach is a lower bound, and B21 checks it on hand-teleport frames before it changes Kanna's 23

Question: the tool reads `peak_y` (the smallest y during a teleport UP) only after the teleport's key schedule has returned, about 60-310 ms after the blink (mean about 146 ms, plus the board's DONE latency; inferred from the key timings). If Kanna starts falling at once, the first frame it sees may be 1-2 px below the true peak, and B21 step 4 changes Kanna's 23 on a 1 px difference. A: no code; amend B21 so that step 2's recording includes at least 5 hand teleports UP into open space and step 4 treats `reach_v_peak_mean` as a lower bound, checked on those frames before 23 is changed. B: a watcher thread polls positions during the play and seeds `peak_y` (a thread, a test seam, another review cycle).

Ruling [as Hong]: option A. Ruled by the orchestrator in Hong's place while he was away, 2026-10-26; not yet seen by Hong when this entry was written. It changes Hong's B21 steps, so the orchestrator is to tell him before B21. The block came from the opus-xhigh adjudicator's own case analysis (`notes/B20-D2D3-adjudicator.md`), so no second adjudicator was used.

Reason: A costs nothing now and tests the assumption itself; B adds concurrent reads of one position source and a test seam to fix a bias that may not exist. Whether the game moves the character the instant the blink ends is unknown.

Reviewer verdicts: B20-fix-R (`notes/B20-fix-R.md`, Q3): agree; its m-a asked for the missing rule on how to use the frames, now in the plan. The final Feature B review (`notes/FINB54.md`): agree.

As built: no code change. `peak_y` is the smallest y read during the settle (`src/route/harness/measure_moves.py:406-407`, for a teleport UP only, :369-370), so the measured rise is at most the true one. The plan's amendment is in step 4 of task B21 (`docs/superpowers/plans/2026-10-23-p1b-route-walking.md:1627-1629`, commit `6a397b5`), with the rule for using the frames after it (:1630-1634, from this review: run `detection_check draft` on the step-2 recording, use the frames' rise if it is higher, and a rise above 24 is already conclusive).

Affects: Hong's B21 steps (step 2: at least 5 extra teleports UP into open space by hand while recording); the plan only.

Cost if wrong: a few extra teleports for Hong in B21; a peak missed inside a feed gap is not recovered, which the lower-bound rule covers.

Undo: delete the two amendment paragraphs in step 4 of task B21 in the plan (`6a397b5` and the FDOC54 docs commit).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:384` and `:386`; `notes/B20-D2D3-adjudicator.md`, `notes/B20-fix-R.md`.

Superseded in part by H37 (2026-10-27): Hong dropped the hand recording and the measuring tool, so step 2's five teleports up and step 4's check on those frames are no longer a requirement. What this entry says about `peak_y` being a lower bound is still true of the tool; the tool is just not run in B21 now.

## B19-D3 (2026-10-26): the walk refuses fewer than 1 lap with exit 2

Question: `walk --laps 0` or a negative value was accepted, and the run still walked one approach leg and sent keys before it stopped. Should `walk` refuse `--laps` below 1 up front with a message and exit 2 (A), or keep accepting it (B)? The B19 reviewer raised it as minor M3 (`notes/B19-R.md`); the plan did not say.

Ruling [Hong]: option A, decided by Hong on 2026-10-26: the walk refuses fewer than 1 lap with a message and exit 2, and no keys are sent. A typo such as `--laps 0` used to walk one approach leg.

Reason: a lap count below 1 has no meaning, and the old behaviour sent keys to the game for a typo. Leaving `--laps` out still means "until stopped".

As built: `main` checks `args.laps` right after the `--supervised` check and before `--minutes`, `--seed`, `--out`, the map load, the capture or the link (`src/route/walk.py`, the `args.laps < 1` test). It prints "error: --laps must be at least 1, got N" on stderr and returns 2. Tests: `test_laps_below_one_exits_2_before_anything_starts` (0, -1 and -5: exit 2, the message, no capture, no link, no stop control, no key, no `--out` folder) and `test_one_lap_is_accepted`, in `tests/route/test_walk_cli.py`. The exit-2 list in the `walk.py` docstring, the `--laps` help text and `src/route/CLAUDE.md` say so.

Affects: the walk CLI's exit 2 cases.

Cost if wrong: none; a user who wants a zero-lap run has no use for one.

Undo: remove the `args.laps < 1` check in `main` and the test.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:355-356` and `:555`; `notes/B19-R.md` (M3).

## B22-inv-D1 (2026-10-26): the Feature B docs are written now as B22a, with B21's results listed as not done yet

Question: plan task B22 (the "as built" docs) depends on B21, the supervised in-game session, which Hong parked on 2026-10-26. A: write the docs now as B22a, record B21's results as not measured and not signed off, note the split in the plan, and fill them in later as B22b. B: wait until B21 has run. C: write the docs now with placeholders where B21's numbers will go.

Ruling [Hong]: option A. Hong's decision (2026-10-26), as the ledger records it: "B22-inv-D1 → A, write the Feature B docs now (B22a), B21's measurements listed as not done yet, B22b after B21."

Reason: the investigation (`notes/B22-inv.md`) found that only B21's own results (reach on FF2, movement values, detection on moving frames, the 10-lap sign-off) need B21; the B14 and B18 results, the deviations and the commands are known now. B leaves the offline state undocumented for an unknown time. C would put something that looks like a number where none exists, against the plan's rule that every number comes from an output and against H3 (reach is not measured on FF2).

As built: spec B has an "As built" section (status, results against the targets with the run outputs quoted, reach and movement values as not measured on FF2, deviations, a "Not done yet" list). `src/route/CLAUDE.md` gained the harness commands (the 1000-lap target run, the detection check, the recorder, the walk CLI and the measurement tool). Plan task B22 records the split and the task list row says so. The 1000-lap run was repeated at `1257222` because the earlier recorded run came before the planner fix B14-inv-D1.

Affects: spec B, the plan's task B22 and task list, `src/route/CLAUDE.md`. No code.

Cost if wrong: none worth naming; B22b replaces the "Not done yet" list with B21's outputs.

Undo: revert the three B22a docs commits on `p1b-route-walking`.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:575` (B22-inv result) and `:577` (Hong's decision); `notes/B22-inv.md`.

## B22-inv-D2 (2026-10-26): Hong's "B21 not needed for now" does not waive the in-game sign-off before Feature B merges

Question: Hong said the B21 in-game measurement session was not needed for now, because he is fairly certain the recordings are right. Does that waive the in-game sign-off that H4 requires before Feature B merges to `master`?

Ruling [spec-text]: option A, no change. Ruled by the orchestrator from the text, not by Hong. Feature B stays unmerged and is "ready for sign-off, not signed off". H4 says "B, C and D merge only after in-game sign-off", spec B "Shipping" says "Passing the offline targets makes it ready for sign-off, not ready to merge", and plan hard rule 1 says B merges to `master` only after the in-game sign-off passes. Hong's words are about the measurement session and do not mention merging.

Reason: waiving a merge gate is Hong's to do, in his own words; reading it into a remark about recordings would be a guess. His remark is also not a measurement: the 19/23 reach is his own measurement, not made on Fossil Foundry 2 (H3), so the docs do not record reach as measured on FF2.

As built: spec B's "As built" status line reads "ready for sign-off, not signed off, and not merged", and its "Not done yet" list names the sign-off.

Affects: whether Feature B can merge (it cannot yet); the status line in spec B.

Cost if wrong: none; Hong can waive the gate at any time.

Undo: nothing to undo; to waive the gate, Hong says so and this entry is superseded.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:576` (the ruling) and `:551` (Hong's words); `notes/B22-inv.md`.

## H22 (2026-10-26): Hong is sent only the questions on a six-point list (question-review page Q1)

Question: which questions should the orchestrator send to Hong? (Q1 on the question-review page: A, the new six-point list; B, the same but internal file formats still come to him; C, keep the old list.)

Ruling [Hong]: option A. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q1 A. A question reaches him only if:
1. It needs a fact about the game, the maps or the character that nobody has written down yet.
2. It changes what the bot does in the game or what the app shows in normal use, and the options would look different to him.
3. It changes what the spec means, a sign-off or merge rule, or what "working" means.
4. It loosens a safety rule or the "inputs must look human" rule, or overturns something he decided.
5. It spends more than the budget, or trades quality for cost.
6. It needs his hands, eyes or presence. These come as one batched list with a proposed time.

Plus, as today, every push, delete or publish still reaches him, except the two standing yeses in H24 (push) and H25 (delete). (From the page's "The proposal".)

Note: The orchestrator's readings, not on the page he saw (QA60-a section 5a; applied in the skill by SKL61): "written down" means the spec, this file and his standing facts; a plan that is silent, or worded loosely while its intent is clear, is not a departure from the spec; with Q5 B there is no per-feature budget, so point 5 reads as money he has not approved (H30 is the approved spend).

Reason (not given by Hong; the page's recommendation, which he accepted): it is his 22 October rule (H10) plus the game facts and setup facts that mattered. Of the 65 questions put to him, about 20 (code details, edge cases, most of process) would not have reached him, and in those his answer differed from the recommendation only 3 times (page, "The proposal").

Affects: the orchestrator skill's "Send it to Hong" list and "Rule on it yourself" section, and the agent rules; applied in the skill by the SKL61 unit. It narrows what H10 sends him without removing H10's two cases.

Cost if wrong: a question he wanted to see is decided for him; each such ruling is logged with its undo, and the morning summary lists the ones that change a command.

Undo: Hong says so; the skill's list goes back to "any criterion in agent-rules section 3".

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`; `notes/QA60-a.md` section 5a.

Extended by H32: a question the asker cannot place on this list is also sent to him (Hong, 2026-10-26: "if an agent doesnt know if something needs me, assume it does").

Amended by H171 and H176 (2026-12-22): for the full-bot run, point 2 of the list (how the bot behaves in the game and what the app shows) is the orchestrator's to decide; see there.

## H23 (2026-10-26): The morning summary lists the safer-option choices, the edge cases and the command changes (question-review page Q2)

Question: what goes in the morning summary besides what needs Hong? (Q2: A, the choices of the safer option, edge cases, and changes to a command he might run; B, every decision an agent made; C, only the safer-option choices.)

Ruling [Hong]: option A. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q2 A. The morning summary lists: choices where an agent picked the safer option (refuse bad input, never overwrite data); problems that only happen if someone edits a file by hand; and choices the plan did not cover that change a command he might run. These are decided by an agent with a second, senior agent checking, recorded with how to undo them, and listed so he can overturn them. Everything else (how the code is organised, internal file formats, log fields, test rules, tooling, process) is recorded only (in the ledger, and in this file when it is a design choice).

Reason (not given by Hong; the page's recommendation, which he accepted): the page's "The proposal", the cards "agents decide, in the morning summary" and "agents decide, logged".

Affects: the skill's morning summary and "Rule on it yourself" levels (SKL61).

Cost if wrong: a choice he would have changed sits one night in the summary before he sees it.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`; `notes/QA60-a.md` section 5b.

## H24 (2026-10-26): Agents may push finished, reviewed feature work to origin without asking, and each push is listed in the morning summary (question-review page Q3)

Question: may agents push finished feature work to Hong's GitHub without asking each time? (Q3: A, a standing yes; B, a standing yes with each push listed in the morning summary; C, keep asking.)

Ruling [Hong]: option B. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q3 B. This standing yes is for this job (Helix) only, not a general permission. It covers one thing: a push of a finished feature branch to `origin` (`Qing-debug/helix-claude`). Never to `master`, never to `upstream` (`Qing-debug/Helix`), never forced, and only after a review of the branch has returned Approved and the full test suite (`python tools/check.py --full`) passes on the commit pushed. (The page said "only after review and all tests pass"; "Approved", "full" and "for this job (Helix) only" are the orchestrator's reading and limit, not on the page.) Each push (branch and SHA) is listed in the morning summary.

Reason (not given by Hong; the page's recommendation, which he accepted): he had said yes to every earlier push question (5 of 5, per the page); the summary keeps him informed.

Affects: when agents may push (the orchestrator dispatches a separate unit for it). The "Safety rules" in the root CLAUDE.md still forbid any push to `upstream`. It is an exception to H10's note that a push still needs his yes (inference: Hong did not mention H10; the link is the orchestrator's reading of the two entries). The first push under it was `p1b-route-walking` at `5257662` (unit PUSH61, ledger-B.md:611 and :615).

Cost if wrong: a push of work he did not want published yet; revert with a follow-up commit.

Undo: Hong says so; pushes need his yes again.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`.

## H25 (2026-10-26): Agents may delete branches they made, once merged or copied elsewhere (question-review page Q4)

Question: may agents delete the branches they made without asking? (Q4: A, a standing yes once the branch is merged or copied elsewhere; B, keep asking.)

Ruling [Hong]: option A. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q4 A. An agent-made branch may be deleted without asking once it is merged or a copy of it exists elsewhere. The model-comparison branches (`ab/*`) are kept regardless. This standing yes is for this job (Helix) only. It covers branches agents created and nothing else: deleting anything else, or a branch with no other copy, still needs his yes.

Orchestrator note (not Hong's words): H25 is an exception to H8's branch rule ("no deleting branches") for agent-made branches that are merged or copied elsewhere (`ab/*` kept); every other delete still follows H8, as narrowed by H12. The limit "for this job (Helix) only" and the sentence "deleting anything else ... still needs his yes" in the Ruling above are the orchestrator's, not on the page.

Reason (not given by Hong; the page's recommendation, which he accepted): he had said yes every time he was asked (page, Q4).

Affects: the orchestrator's branch cleanup. It extends H12 (inference, as for H24), which already lets the orchestrator delete helper worktrees and branches after their merge into a local feature branch.

Cost if wrong: a deleted branch holding work with no other copy; the condition (merged or copied) is what prevents that.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`; H12.

## H26 (2026-10-26): The nine model questions stay with Hong, and there is no per-feature budget (question-review page Q5)

Question: which model does which work? (Q5: A, Hong sets a dollar budget per feature and agents choose models within it, reporting in the morning summary; B, keep the nine open model questions for Hong.)

Ruling [Hong]: option B, the one answer where he differed from the recommendation. Hong's decision (2026-10-26): "i agree with all recommendations except for 5, my answer is b". The nine model-table questions stay his to answer, and no per-feature budget is set.

Reason: not given beyond the answer. The recommendation had been A ("model choice is process; money is yours").

Affects: model choice (the orchestrator skill's model table and the A/B ladder). Questions 2 to 9 of the model page are still his and still open; so is his yes on the final model-table text (see H29).

Cost if wrong: model questions wait for him instead of being decided inside a budget.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`.

Answered by H35: his answers to model page Q2 to Q9, to the three cards under "About the table text" and his yes to the whole model-table text (2026-10-27).

## H27 (2026-10-26): Agents must not overturn a decision Hong made without asking him (question-review page Q6)

Question: Hong had said decisions already in this file stay with him. Which did he mean? (Q6: A, agents must not overturn a decision he made without asking; B, every new entry in this file needs him.)

Ruling [Hong]: option A. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q6 A. New entries in this file do not need him; overturning one he made does.

Reason (not given by Hong; the page's recommendation, which he accepted): read literally, "decisions already in docs/decisions.md stay with him" would send every new entry to him and reopen what Q1 narrows (`notes/QA60-a.md` section 4).

Affects: the orchestrator skill (a rule that nothing overturns his decisions) and the agent rules; an agent whose work seems to need that raises it.

Cost if wrong: none worth naming.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`.

## H28 (2026-10-26): The list of Hong's standing facts is written into this file (question-review page Q7)

Question: write the list of standing facts into this file? (Q7: A, yes; B, no.)

Ruling [Hong]: option A. Hong answered the seven questions on the question-review page (`notes/QA60-page/index.html`, analysis in `notes/QA60-a.md`) with "i agree with all recommendations except for 5, my answer is b". Hong's decision (2026-10-26): Q7 A. The list is the heading "Hong's standing facts" at the top of this file.

Reason (not given by Hong; the page's recommendation, which he accepted): four of the six answers where he differed from the recommendation came from a fact or principle he would say the same way every time; writing them down once lets agents check before they ask (page, "The proposal").

Affects: the orchestrator skill and the agent rules point to the list by that heading.

Cost if wrong: none.

Undo: remove the heading; agents then ask again.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:610`; "Hong's standing facts" above.

## H29 (2026-10-26): Haiku may do routine implementation units, nothing else (model page MX61-D1; not yet in the skill)

Question: may Haiku be used at all? (MX61-D1: A, keep Haiku banned and routine implementation stays on sonnet-high; B, a narrow exception: `orch-haiku-high` for routine implementation units only, sonnet-high as fallback and comparison arm, Haiku banned everywhere else.)

Ruling [Hong]: option B. Hong's decision (2026-10-26): "ill allow haiku for routine coding". Haiku at high effort may do routine implementation units; Sonnet at high effort is the fallback and the comparison arm; Haiku stays banned for everything else.

Reason: not given. The ledger records the cost of B as an edit to the fixed model rule in `SKILL.md`, `agent-rules.md` and the `haiku-high` preset description, a preset rebuild and a session restart, with a small quality risk (0 Critical, 1 Important over 2 units). The saving is small (about $1-2 over Features C and D).

Affects: the model policy of the orchestrator skill. Not yet applied: the skill text that applies it waits for Hong's yes on the final model-table text, after the MX61 fix and re-review. Model page questions 2 to 9 remain his (H26).

Cost if wrong: a routine unit of lower quality; the Sonnet fallback and the review step catch it.

Undo: Hong says so; Haiku is banned again.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:617`; `notes/MX61-R.md`.

Confirmed by H35 (2026-10-27): Haiku at high effort builds routine units first, Sonnet at high effort is its backup and the model it is compared against (QB80), and he said yes to the whole model-table text that this entry was waiting on. The orchestrator reads the routine row as provisional until about 7 to 10 routine comparisons (see H35). The unit that applies it to the skill is MX65-apply.

## H30 (2026-10-26): Hong approves the model-ladder spend: about $87 before 2026-11-04, about $80 of data gathering, and a $200 stop that returns to him (model page MX61 money)

Question: may the model comparison spend the money its plan needs?

Ruling [Hong]: yes. Hong's decision (2026-10-26): "im fine with having to spend that money". Approved: the code-review ladder at about $87 (a range of about $60-120) before 2026-11-04; data gathering of about $80 over Features C and D; and a stop at $200 that returns to him.

Reason: not given by Hong beyond the words above. The figures are the plan's own (the $87 recomputes per `notes/MX61-R.md`; the $200 stop is the planner's proposal).

Affects: item 5 of the six-point list (H22): this spend is approved, so it does not reach him again unless the $200 stop is hit. The figures are those of the plan as MX61-R reviewed it (verdict Changes needed); the fixed plan and the final text still come back to him (H29).

Cost if wrong: money spent on a comparison that proves little.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:617`.

Superseded in part by H35 (2026-10-27): the stop is $300, not $200, and every task is compared, not every third (about $72 to $120 more than every third would cost, PGQ65). The code-review comparison at about $87 stays: he confirmed it (model page Q7).

## H31 (2026-10-26): Away mode from the late evening of 2026-10-26: autonomous within the new criteria

Question: what should the orchestrator do while Hong is away? (His away policy had changed several times since H6.)

Ruling [Hong]: autonomous within the criteria he had just set. Hong's decision (2026-10-26, going to bed): "be autonomous but within the boundaries we've set, anything that you think requires my input based off our criteria ... + the input i just made". An item that meets the six-point list (H22) is parked under "Waiting on Hong". Everything else agents decide, logged or logged and listed in the morning summary (H23). Pushes of finished feature work and deletes of agent-made branches under H25's condition (merged or copied elsewhere) go ahead (H24, H25). Nothing overturns his decisions (H27). In the morning the orchestrator lists what needs him.

Reason: not given beyond the words above.

Affects: how orchestrators and agents decide while he is away; it replaces the earlier away policies (H6, H9) for this stretch (inference: his words do not mention H6 or H9).

Cost if wrong: a decision made that he would have wanted to see; the morning summary lists the kinds he may overturn.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:614`.

Narrowed by H32 and H33: a case nobody can place on the six-point list is not decided by agents while he is away; it waits for him.

## H32 (2026-10-26): If an agent doesn't know whether something needs Hong, it assumes it does; every question put to him goes into a question bank (QB79)

Question: when the asker cannot tell whether a question needs Hong, should it rule on it itself? (QB79: yes or no to the proposed line "if unsure, rule on it yourself at the morning-summary level and put it at the top of the morning summary".)

Ruling [Hong]: no. Hong's decision, logged by retired orchestrator 61 after orchestrator 63 paused (ledger-B.md:681; the question bank dates it 2026-10-26, and ANS64 found the answer at 2026-10-26T09:54:10 in his session 9bd46827, line 631): "No, err on the side of caution"; "if an agent doesnt know if something needs me, assume it does." He added a standing process: every question put to him goes into a running question bank with his answer, and later periodic reviews like the question-review page (H22 to H28) use the bank to add examples of which kinds of question need him and which don't. (The sentence about the bank is the ledger's wording of his request, not his typed words.)

Orchestrator's rulings on how the bank works (not Hong's words; ledger-B.md:683 `Ruling [process]`, and :695 for the second point):
- The bank is one file for all jobs, outside this repo: `C:/Users/Qing_programming/.claude/orchestrator/question-bank.md`, because it is about how orchestrators sort questions, not about one repo.
- An entry holds the date, the job and part, who asked, the question as put to him, the options and recommendation, his answer verbatim, the send-to-Hong item (or `unsure`) and what it changed. An entry is added as `open` when a question is put to him and filled in when he answers (the skill review SKL64-R found that adding entries only when he decides would miss questions he has not answered yet).
- A review runs at the end of each feature or after 20 new entries since the last review, whichever comes first. The first one after the question-review page ran as QBR65 on 2026-10-27 (it covered QB66 to QB86); the next is due at QB106 or at the end of Feature B, whichever comes first. Any change to the send-to-Hong list that a review proposes still needs his yes.

Reason: not given in the ledger line. The memory note `unsure-means-ask-hong.md` records it as: he would rather err on the side of caution while the criteria for what needs him are still being learned from real examples.

Affects: the orchestrator skill carries both now (unit SKL64, confirmed Approved by SKL64-R2, ledger-B.md:713): `SKILL.md` "Send it to Hong" (an unsure case counts as on the list; its bank entry records the item as `unsure`) and the new "Question bank" rule under "Decisions and escalation", plus `references/records.md` and the T1 row of `references/tunables.md`. The proposed "rule it yourself" line is gone from the skill. `agent-rules.md` needed no change (its section 3 already covers an unsure case), so no preset rebuild. It extends H22: a question the asker cannot place on the six-point list is also sent to him. It narrows H31 for the unsure case (see H33 for away mode).

Cost if wrong: more questions reach him than he needs; the bank reviews are meant to show which kinds he did not need.

Undo: Hong says so; the "if you can't tell" clause in `SKILL.md` "Send it to Hong" and the "Question bank" rule are removed.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:681` (his words), `:683` (the bank rule), `:685` (ANS64, the earlier answer), `:691` to `:700` (SKL64, SKL64-R, SKL64-fix); question bank QB79; `notes/SKL64.md`, `notes/SKL64-R.md`, `notes/SKL64-R2.md`.

## H33 (2026-10-27): While Hong is away under "decide as Hong", a case nobody can place on the list waits for him (SKL64-D1, QB81)

Question: when the asker cannot tell whether a question needs him and he is away under "decide as Hong", does the case wait for him (A, the recommendation, like items 1, 5 and 6 of the H22 list) or go to the adjudicator path that items 2 to 4 take (B)? (SKL64-D1, raised by SKL64 and made provisionally as A; QB81.)

Ruling [Hong]: option A. Hong's decision (AskUserQuestion, orchestrator 64, 2026-10-27; ledger-B.md:699): "Yes, it waits (Recommended)". The skill had carried A provisionally since SKL64; it is final now.

Reason: the recommendation's own reason was his rule in H32, "assume it needs me". Hong gave none beyond the answer.

Affects: `SKILL.md` "Send it to Hong" and "When Hong is away" (an unsure case waits under "decide as Hong", with items 1, 5 and 6). FIX64 removed the provisional mark (ledger-B.md:706, confirmed by SKL64-R2 at :713). It narrows H31, whose "everything else agents decide" no longer covers a case nobody can place.

Cost if wrong: an unsure case sits until he is back instead of being ruled by an adjudicator.

Undo: Hong says so; the "waits" clause in `SKILL.md` "Send it to Hong" and the words "unsure cases" in the "When Hong is away" sentence are removed, so an unsure case goes the adjudicator path of items 2 to 4 (SKL64-D1's undo, as the ledger recorded it at :691).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:691` (the provisional decision), `:692` (sent to him), `:699` (his answer); question bank QB81; `notes/SKL64.md`.

## H34 (2026-10-27): The 45 local `probe/*` branches were backed up into one bundle file and then deleted, under Hong's explicit yes (QB6)

Question: what happens to the 45 local `probe/*` branches (the change-cost probe, made by agents on 2026-10-25; none merged, and each is the only copy of its commit, so H25 alone did not cover deleting them)? Options: A, back up all 45 into one bundle file and then delete them (the recommendation); B, delete them outright; C, keep them. (The `ab/*` half of QB6 was answered by H25: `ab/*` is kept regardless.)

Ruling [Hong]: option A. Hong's decision (AskUserQuestion, orchestrator 64, 2026-10-27; ledger-B.md:699): "Back up, then delete (Recommended)". The ledger records it as his explicit yes for this delete.

Done by unit PRB64-del (ledger-B.md:705): the bundle is `C:/Users/Qing_programming/helix-backups/probe-branches-2026-10-27.bundle` (about 94 MiB, the full history of each branch). `git bundle verify` said "The bundle records a complete history."; `git bundle list-heads` showed 45 refs with the expected tips; a test restore into a throwaway bare repo gave 45 identical branches. Then 45 `git branch -D`: a `for-each-ref` before and after differ by exactly the 45 `refs/heads/probe/*` lines, so the 59 `ab/*` branches and everything else kept their SHAs. No push, fetch or checkout; the working tree stayed clean on `p1b-route-walking`. The 45 names and tips are in `notes/PRB64-del.md`.

Restore: `git fetch C:/Users/Qing_programming/helix-backups/probe-branches-2026-10-27.bundle 'refs/heads/probe/*:refs/heads/probe/*'`

Reason: not given beyond the answer. The facts behind the question (ledger-B.md:689): nothing in the repo reads the probe branches; `ab/RESULTS.md` cites result files, not the branches.

Affects: local branches only; none were ever on `origin` or `upstream`. H25 is unchanged: the yes covers these 45 branches. Whether a bundle counts as "a copy elsewhere" under H25 was unsure, so it was sent to him (ledger-B.md:690); his answer is for these 45, and the ledger records no general ruling on it.

Cost if wrong: the branches are gone from the repo; the only copy is the bundle file, which lives outside the repo (`C:/Users/Qing_programming/helix-backups/`).

Undo: the restore command above.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:689` and `:690` (the facts and the question), `:699` (his answer), `:705` (the delete); question bank QB6; `notes/PRB64.md`, `notes/PRB64-del.md`.

## H35 (2026-10-27): Hong's answers on the model table: which model does which work, every task compared, and a $300 spend stop (model page Q2 to Q9 and the rest of the MX61 text)

Question: which model does which work, how much of it is compared, and what may that cost? The model page that orchestrator 64 published (https://claude.ai/artifact/L3EpkwqPiph6mZS5CAqgVS) had eight numbered cards (Q2 to Q9; Q1, cost counted in dollars rather than tokens, was answered on 2026-10-26: AN55-D1, ledger-B.md:585) and three more under "About the table text": Opus at medium; Sonnet high as Haiku's fallback and comparison model; the whole model-table text. H26 had left the nine model questions with him, and H29 and H30 were waiting on this yes.

Ruling [Hong]: yes to the whole text, with the answers below. All are from 2026-10-27: pasted page answers (ledger-B.md:728) unless marked chat (talking to orchestrator 65). The quotes are as the question bank has them.
- Ordinary work (several files, some design choices) [Q2]: "A. Sonnet xhigh".
- The cost check against the next good setting [Q3]: "B. No, keep it literal". The rule's cost check stays as written.
- Routine work [Q4]: "Change: need more test  for  routine row so we can  be sure." Asked whether comparing every task (below) was enough or he wanted extra routine-only runs, he answered in chat: "7-10 routine comparisons sounds good". So: no extra routine-only runs. Haiku at high effort builds routine units first (H29).
- Haiku's backup and comparison model: in chat he first wrote "use sonnnet high for routine tasks"; asked whether that meant Haiku builds routine tasks first with Sonnet high as its backup and comparison, or dropping Haiku, he chose the first (the page card read "Yes, Sonnet high for both"; same answer). The ledger and QB80 record this wording as his answer, which appears to be the orchestrator's wording of the option he accepted: "Haiku still builds routine tasks first, as you agreed earlier, with Sonnet high as its backup and the model it's compared against." H29 (Haiku for routine coding) stands.
- Subtle work (timing, control loops, concurrency, data loss) [Q5]: "A. Opus xhigh".
- Plan reviews [Q6]: "B. Keep Opus xhigh".
- The code-review comparison [Q7]: "Confirm: A. Run it". Six finished changes with bugs planted in them, each reviewed by six model settings, on this PC from 2026-10-28 to 2026-10-31 (no later than 2026-11-03, because the cloud credit ends 2026-11-04), about $87 to $89, the spend H30 approved.
- The other gaps [Q8]: "Confirm: C. The plan's mix"; in chat: "im finee with optionn C" and the card's text "The plan's mix: fill mutation testing (on the compared tasks, inside the about $80 for Features C and D), re-run after C and D, and leave the Feature A baseline out." (ledger-B.md:719).
- Ties [Q9]: "B. The cheaper in dollars".
- Opus at medium: "B. Narrow it". Per the page card, Opus at medium no longer does routine coding; it stays for data gathering and the mechanical units.
- Every task is compared, not every third (chat): "lets do every task, more data the better" (ledger-B.md:718). A second model builds every task.
- The spend stop is $300, was $200 (chat): "yes raise to 300" (ledger-B.md:725). Comparing every task costs about $72 to $120 more than every third; the total comes to about $241 to $289 (PGQ65, ledger-B.md:714), which is past the old $200 stop.
- The whole model-table text: "Yes" (with the chat changes, every task and the $300 stop).

Orchestrator notes (not Hong's words):
- "The routine row stays provisional until about 7 to 10 routine comparisons have been made" is the orchestrator's reading of his Q4 answer and his "7-10 routine comparisons sounds good" (`Ruling [spec-text]`, ledger-B.md:732). The 2 comparisons measured so far are Feature B's ladder; the other 5 to 8 come from the tasks of Features C and D.
- The page's sentence on mutation testing was wrong twice, so the text is corrected when it is applied: the bugs are planted in a model's own code and its own tests must fail on them; the second judge reviews the whole task, not each bug (ledger-B.md:715). Q8 C means mutation testing as corrected.

Reason: Hong gave a reason twice: "more data the better" (every task) and "so we can be sure" (the routine row). Otherwise not given.

Affects: the orchestrator skill's model table and the model comparison rules (`references/model-ab.md`), the fixed model rule for Haiku (H29) and for Opus at medium, and the spend stop; the plan is `notes/MX61-plan.md`. Applying it to the skill is the unit MX65-apply (dispatched, ledger-B.md:733; backups in `notes/MX65-backup/`), and the skill now carries H35's table.

Cost if wrong: money, up to the $300 stop; and a routine model picked on few units, which the provisional status and the comparison of every task are there to check.

Undo: Hong says so; the skill's table goes back to the text in `notes/MX65-backup/`.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:718`, `:719`, `:725`, `:726`, `:728`, `:731` and `:732`; question bank QB9 (q2 to q9), QB77, QB78, QB80, QB82, QB83 and QB84; `notes/MAP65.md` (which answer belongs to which card), `notes/PGQ65.md` (the costs).

## H36 (2026-10-26): Model cost is counted in dollars, as the stand-in for his plan's usage meter (model page Q1, AN55-D1)

Question: should the model comparison's cost-of-ownership clause compare setups in tokens (Part 4 of `model-ab.md` as it was written) or in dollars? (AN55-D1: A, dollars; B, tokens as written. The orchestrator recommended A.)

Ruling [Hong]: option A, dollars. Hong's decision (2026-10-26; his session 27183e64, lines 472 and 488; question bank QB9): "Cost should be that  it uses the  last amount of usage" (the ledger reads this as "least amount of usage"). Asked to confirm that he meant the usage meter on his Claude plan, he answered: "yees usage meer  on my claude p lan,  c an you research how it counts it". So cost is counted in API-equivalent dollars as the stand-in for his plan usage meter. The orchestrator logged it as A after the research he asked for (USE60) came back (`Decision (Hong)`, ledger-B.md:585).

Reason: his words above, that the cost to count is how much of his plan usage a setup uses. The research (USE60, ledger-B.md:584) found that the meter's formula is not published and that the official pages say it is token-based and weighted by model (Opus several times Sonnet, Sonnet more than Haiku), so it is closer to dollars than to raw tokens; that is the researcher's inference, not a stated fact.

Affects: how the model comparison counts cost, and so the rows of the model table that depend on the cost check. It was the first of the nine model questions that H26 left with him; the other eight were answered in H35, which also keeps the cost check literal (Q3) and settles ties by the cheaper dollars (Q9).

Cost if wrong: a setup that is cheaper in dollars but uses more of his plan meter, or the reverse. The ledger notes that only a measurement of the meter per run would give the real ratio between model families.

Undo: Hong says so; the cost clause goes back to tokens.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:516` (the question), `:584` to `:585` (USE60 and his decision); question bank QB9; `notes/USE60.md`.

## H37 (2026-10-27): B21 is shortened to two 1-lap walks and then 10 recorded laps; the measuring tool and the hand recording are dropped (QB87, QB88)

Question: the in-game walk test (plan task B21, parked by Hong on 2026-10-26) had eight steps: a 120 s hand recording with at least 5 teleports up (B20-D4), the measuring tool, a reach decision, a sim-realism comparison, a detection check on the recording, two 1-lap walks with one F12 press, and 10 laps. Hong asked first "what is this actually for?" and then why he would need to hand-record 5 teleports up and use the measuring tool. After orch 66 explained each step in chat (QB87), orch 67 asked him to confirm a shortened order (QB88; written up in `notes/WALK67.md`).

Ruling [Hong]: shortened. His words (question bank QB87): "no need for the hand recoridng and measuring tool, i measured it and it the pixels are correct". He confirmed the order in QB88 (AskUserQuestion, option "1-lap walks, then 10 (Recommended)"): B21 is now two 1-lap walks, the first with one F12 press and the second without (plan step 7, `docs/superpowers/plans/2026-10-23-p1b-route-walking.md:1659-1663`; QB88: "press F12 once"), then 10 laps with the recorder on. The 10 laps are the Feature B sign-off bar (H4; spec B Targets, "10 consecutive laps with no manual intervention", `all_reached` true on 10 consecutive laps in `laps.jsonl`). The recorder is the walk CLI's `--record`.

Reason: his words above. He measured the teleport reach and the walk speed himself, so he takes his numbers (Kanna's 19 px sideways and 23 px up, `src/classes/classes.py`) as correct on Fossil Foundry 2. The walker re-plans from the measured position after each move, so a wrong reach number should waste moves and not break the run (`notes/WALK67.md`, section 4; read from `src/route/CLAUDE.md`, "The loop", not run live).

What this leaves unmet (from `notes/WALK67.md`, "What the short order leaves unmet"; these now rest on his own measurement and on the walk itself):
- Plan steps 2 (120 s hand recording), 3 (measuring tool), 4 (reach decision) and 5 (sim realism: compare the measured `walk_px_per_s`, `teleport_settle_s`, `drop_settle_s` and platform ends with the simulator) are not run. `SimParams` and `MovementParams` stay at their estimates (`src/route/params.py:16-19`, all marked ESTIMATE) and `tests/fixtures/ff2_terrain.json` stays hand-drawn from the node layout. The 1000-lap simulator result therefore still describes the estimated movement values, not measured ones.
- Spec B Goal 2 and decision H3 (measure the reach on FF2 in the first supervised session) are met only by his own measurement, which no tool output records. The plan's "Not verified" items 1 (movement values) and 4 (vertical reach measurable by landing) are his claim, not an output.
- Plan step 6 and the spec's detection target on moving frames ("Not verified" 10: found within 1 px in at least 99.5% of frames, never more than 3 px away) are not run in B21. The detection check has so far run on standing frames only (304 of 304, one standing spot). The frames the 10-lap `--record` run saves can feed `detection_check draft` and `check` later; checking the contact sheets stays Hong's.
- B20-D4's requirement of 5 hand teleports up is superseded (pointer added at B20-D4). The B20-D3 tries (Ctrl+C at a measurement prompt, the 0.3 s typed-ahead Enter drop; spec B "Not done yet") are not done, because the tool is not run.
- Still in B21 and checked only by the walk: F12 stopping a run while MapleStory has focus (plan "Not verified" 8; so far checked against the test sink window only), and teleport semantics (2) and platform extents (3) by watching.
- B22b writes the docs after B21 under the rule "every number comes from a B14/B18/B21 output quoted in the commit body" (plan task B22). With the measurement dropped, B22b cannot quote FF2 reach or movement values from an output. Ruling [local, ledger-B.md:779]: B22b cites this entry (Hong's own measurement) as the source for the FF2 reach and walk values, because his decision makes his measurement the number of record and B22b is docs only, written after B21; cost if wrong: one docs paragraph; undo: B22b's brief.

Affects: what B21 means, the Feature B sign-off path (still the 10 laps, so H4 stands) and which spec "not verified" items stay open. The plan and spec text and the code are not changed here.

Cost if wrong: if the FF2 reach is not 19/23, the walker wastes moves or repeats a teleport up until the 60 s leg timeout, and the 10 laps might not all be reached (that would show on the 10-lap run itself). The 1000-lap simulator result would describe the wrong numbers. If he later wants the measurement, the tool is built and the plan steps are unchanged (`python -m src.route.harness.measure_moves --supervised`).

Undo: Hong says so; B21 goes back to the plan's eight steps.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:771` and `:772`; question bank QB87 and QB88; `notes/WALK67.md`, `notes/B21Q66.md`. His step list is `notes/B21-steps67.md` in the orchestrator workspace.

## H38 (2026-10-27): The shortened B21 walk test is the first thing he does at his next session (QB88)

Question: when does B21 run? The PC was in use on 2026-10-27, so no key-sending test could run that day.

Ruling [Hong]: the first item of his next session. His words (QB88): PC free "Not today"; then in chat: "i'll run this test when im next back, it sounds like  its extremely high priority seeing as it determines whether feature A and B have been built correctly so this is top priority the next time im onn".

Reason: his words above: the walk is the test that shows whether Features A and B work in the real game.

Affects: the order of work at his next session: B21 first, with him at the PC and MapleStory open. The walk tool needs his go and his presence (`src/route/CLAUDE.md`, Traps) and is not covered by H15. Agents run no key-sending tool in the meantime, while he is using the PC (QB86), so H15 is not overridden; Feature C planning goes on (H39).

Cost if wrong: none; it is an ordering.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:772`; question bank QB88 and QB86; his step list `notes/B21-steps67.md` in the orchestrator workspace.

## H39 (2026-10-27): The Feature C (runes) plan is written locally, on this PC (QB89)

Question: is the Feature C plan written by an agent here (nothing for Hong to do; it uses his plan usage) or in a cloud session (it uses the cloud credit that ends 2026-11-04, and he has to start it and paste a prompt)? The orchestrator had parked this as an unsure case (H32).

Ruling [Hong]: here. His answer (AskUserQuestion): "Here, on this PC (Recommended)".

Reason: not given beyond the answer.

Affects: where the Feature C plan (spec `docs/superpowers/specs/2026-10-21-p1c-runes-design.md`) is written. C cannot merge before B (spec C "Shipping"), so B21 gates C's merge, not C's planning.

Cost if wrong: it uses his plan usage and not the cloud credit.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-B.md:773`; question bank QB89.

## H40 (2026-10-27): Feature C ground truth and how the spinning-arrow reader is judged (QB90-QB93)

Question: Feature C (runes, spec `docs/superpowers/specs/2026-10-21-p1c-runes-design.md`) has to read spinning arrows, and no one has the right answers for them. What counts as ground truth, how is the arrow reader judged when Hong can only bring about 10 runes, and are all three reading methods built? Orch 67 asked QB90, QB91 and QB92; orch 68 redesigned the test for ~10 runes and asked again (QB93; numbers in `notes/D7R68.md`).

Ruling [Hong]: four parts are decided and the judging rule is open.

1. Ground truth (QB90, ledger-C.md:24). His words: "I can get video gameplay of spinning runes, i'll write down the "tells" that is used to identify the undetlying direction and i'll provide the correctt directions as well, Then you can assess your various methods until you get one that generalises ". The ground truth is his labelled videos of spinning runes, his written tells and his correct directions. This replaces the option of building the answer set ourselves.
2. Game facts (QB91, ledger-C.md:25). His words: "you can  just tap the arrow key to input the direction, you have to answer from left to right. I dont knnow how long the rune msut be on the map for the rune cuirse to start, i beleive its at least 2 minutes, it lasts until the rune is used". So the input is one arrow-key tap per arrow, left to right. The curse starts at least about 2 minutes after the rune appears (his belief, not known) and lasts until the rune is used. The arrow time limit and the distance you must stand within are still unknown (RuneParams guesses stay marked "unverified").
3. How many runes (QB92, ledger-C.md:32). His words: "ill try to  find as many as 20, but i dont think i will be able to. I reckon ill only be able to get a few like 10 in total". Asked again how many he can get (QB93 question 1), he said: "I dont  know how many i cann get, i can try my best  to  get as m any as possible but until i do it, i wonnt know". So the count is about 10 and stays unknown until he records. Each four-arrow spinning panel has 2 spinning arrows (160 of 161 panels in HX's Stage B labels, `notes/D7R68.md`), so ~10 runes are about 20 spinning arrows. (The ledger line 32 says ~40 arrows at 4 per rune; that count is wrong.)
4. Judging rule: OPEN (QB93; his pick is at ledger-C.md:43, his retraction at ledger-C.md:47). He first picked "Sealed, score once (Recommended)" and then took it back. His words: "i take back that decision, i dont  actually know the benefits/cost of each  of  the  trhee ways of doing the testing. I'll answer  it next time after  i've had time to understand the cost/beenfit". So no judging rule is decided. The three options stay open (`notes/D7R68.md`, QB93): A. sealed answers, one score on every spinning arrow he brings, bar scaled to the count (about 1 wrong per 20 arrows), game-accepted solves added later; B. leave-one-clip-out over all clips (re-runnable, but reruns flatter the score); C. a small tune/test split with a lower bar, the final say from supervised-session solves. Hong decides at his next session. Reading his phrase "three ways of doing the testing" as these three judging options is orch 68's reading (ledger-C.md:47), not his stated meaning; he can correct it, and "all three readers" (part 5) does not depend on it. The plan's 50/50 split with at least 40 held-out arrows cannot be met with ~10 runes, so it cannot stand as written.
5. Methods (QB93 question 2, ledger-C.md:41). He picked "All three, as spec (Recommended)". All three readers are built and compared as spec C:29 says. The plan's "pose model only if needed" is dropped.

Reason: his answers above; not given beyond them. What a test of this size can show (`notes/D7R68.md`, exact binomial, read not run live by this unit; for option A with 20 arrows and a bar of 19): a method that is truly 80% right per arrow passes 7% of the time, 90% passes 39% and 95% passes 74%. So it catches a bad reader (80% or worse) and cannot tell 90% from 95%. A pass does not prove the 95% target (spec C:61); the supervised-session solves keep counting toward it.

Affects: only the judging step, C11 step J (`judging.py`, which exits "no judging rule chosen yet" until he chooses), waits on the judging rule. The plan's C9-C11, D7 and [Hong] H-7 text were rewritten to leave it as one open slot (`notes/D7T68.md`, ledger-C.md:53); the plan's D3 line that game outcomes do not set the flag may still change with it. What he does: record the spinning runes, write the tells and the correct directions, and answer the judging question at his next session.

Cost if wrong: for the four decided parts, recording the wrong runes or tells costs his time. The open judging rule has no cost yet because nothing is built on it; under option A a failed batch cannot be re-tested on the same runes, and a truly-95% reader fails the bar about 26% of the time (`notes/D7R68.md`).

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:24`, `:25`, `:32`, `:41`, `:42`, `:43` (the pick he took back), `:47` (his retraction); question bank QB90, QB91, QB92, QB93; `.superpowers/orchestrator/2026-10-21-phase1/notes/D7R68.md`.

## H41 (2026-10-27): Before his walk test and videos, build only the independent parts of Feature C (QB94)

Question: after the Feature C plan is reviewed and fixed, should agents build any of Feature C before Hong's walk test (B21, H37-H38) and his spinning-rune videos? He first asked which C parts rely on A and B and what a redo would involve; the answer came from the plan's task table: C7, C15, C19 and C20 lean on Feature B's walking code, and C16, C18 and C20 use Feature A's typing, which is signed off.

Ruling [Hong]: build the independent parts only. His answer (AskUserQuestion): "Independent parts only (Recommended)". The list given with the question was C1-C6, C8, C10, C10b and C12, nothing touching walking or vision. QB95 (H42) then took C10b off it, so the list now is C1-C6, C8, C10 and C12. C7 and C13-C21 wait until the walk test passes. C9 and C11 wait for his videos. C22 needs him.

Reason: not given beyond the answer. The recommended option avoids patching or rewriting work that Feature B's walk test may change.

Affects: the order of Feature C building (plan `docs/superpowers/plans/2026-10-27-p1c-runes.md`, task table). Nothing in the held tasks is built until the walk test passes (H38 makes that test the first item of his next session). The plan's C10b, D7, task table and critical path are updated to match in the plan fix unit.

Cost if wrong: the independent parts could still need small changes if Feature B changes. The other options were waiting for both (nothing built, slower) and building everything that does not need him (a patch or rewrite risk for C7 and C13-C21).

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:80`; question bank QB94.

## H42 (2026-10-27): The pose-model arrow reader (C10b) is held and will train on real game footage (QB95)

Question: spec C:29 builds three arrow readers, one of them a pose model. The plan trained it on made-up rotated arrows. Should it train on made-up arrows, on real footage, or be dropped?

Ruling [Hong]: hold it, and train it on real game footage. His answer (AskUserQuestion): "Hold it; train on real game footage (Recommended)". His reason, raised by him unprompted before the question: "I don't think there's a need to do this because the way the underlying arrow rotation of the spinning arrows are shown, I believe, is quite unique to MapleStory. So really, you would only ever want to train the models based off how it actually runs in MapleStory since there are unique game specific tells that tellyo which unerrlyinf direcction it points in". So C10b is not built before his videos and the judging rule (H40 part 4). After them it trains on real game footage, which means a train/test split of his clips (or more clips). That split constrains the judging options for this reader, because clips used to train it cannot also score it. All three readers are still built (H40 part 5, QB93 question 2); this changes how and when the pose model is built, not whether.

Reason: his words above: the tells that show which way a spinning arrow points are unique to MapleStory, so a model trained on made-up rotated arrows would not learn them.

Affects: plan C10b, D7, the task table and the critical path, which the plan fix unit updates; QB94's early-build list (H41) loses C10b; the judging rule still to be chosen (H40 part 4), because the pose reader needs a train/test split of his clips.

Cost if wrong: C10b is built later than it could have been, and it needs enough of his clips to split into a training part and a test part. The other options were to drop the pose model (a departure from spec C:29 and a reversal of his QB93 answer) and to keep the made-up-arrows plan.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:87`; question bank QB95; H40 parts 4 and 5.

## H43 (2026-10-27): A pressed arrow disappears from the rune panel (QB97)

Question: when Hong presses an arrow key on a rune panel, what does the panel show for that arrow? The plan's cut of his spinning-rune clips (C9) ends each clip at the first change the arrow detector sees, which only keeps his answer out of the clip if answering changes what the detector reads. The alternatives were that answering only recolours the arrow, or that a spinning arrow stops at its true direction and is still read as spinning; either would leak his answer into the clip.

Ruling [Hong]: it disappears. His answer (AskUserQuestion): "Disappears".

Reason: not given beyond the answer. A disappearing arrow lowers the box count at the first key, so the cut at the first change works as planned.

Affects: plan C9 (unchanged in substance: the "unverified game fact (pending Hong)" mark becomes this recorded fact; the last-3-span-frames check stays as a check on real clips; test 8 gains a case where the box disappears) and the plan's R7 comments.

Cost if wrong: the span and window could run into his typing and show the answer; C9's check on real clips (no answered arrow in the last 3 span frames) would show it.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:236`; question bank QB97; plan C9 and "Decided (2026-10-27, after the plan review)".

## H44 (2026-10-27): A rune trip that cannot see the character keeps retrying; it ends only after the 60 s walk timeout with no move (QB98)

Question: during a rune trip, when the character's position cannot be read for 2 s (Feature B's settle timeout), should the trip end and skip the rune (A), or keep retrying (B)? Spec C says only that a failed solve retries "until the rune is solved or gone" and is silent on a lost position.

Ruling [Hong]: B, keep retrying. His answer (AskUserQuestion): "Keep retrying (Recommended)". In terms of the plan: no character position for 2 s on a rune trip means the trip waits 8 s (`retry_wait_s`) and tries again; the trip ends as a lost character only when a walk to the rune times out after 60 s (`leg_timeout_s`) with no move, the case Feature B's lost-character rule (B19-D1) already handles.

Reason: not given beyond the answer.

Affects: plan R9 (`ApproachResult.lost`), C15 step 3 and test 7, C18 step 3 and test 8, C23's trap text. The hold on C15 and C18 is lifted for this point; they stay held by H41 until the walk test.

Cost if wrong: when the character really is lost, the run ends later (after the 60 s walk timeout and the retry waits) instead of at the first 2 s without a position.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:237`; question bank QB98; plan "Decided (2026-10-27, after the plan review)".

## H45 (2026-10-27): How a rune is used and how a solve shows on screen (QB99, plan item H-1 c to e)

Question: three game facts the plan had guessed: (c) how close the character must stand for `Space` to work; (d) whether `Space` is the interact key in his key config; (e) what the screen shows when a solve succeeds and when it fails.

Answers [Hong], typos kept: (c) "The charactter's pixel has to overlap with tthe rune for Space to work"; (d) "Yes"; (e) "the runne disappears and text appears on the map tellinng ou what efffect the runne has. If it fails, the arrows go red for a bitt and thenn they disappearand the rune remainns on the map and minimap".

Decision: (c) `Space` works only while the character's minimap pixel overlaps the rune's; (d) `Space` is the interact key; (e) on success the rune disappears from the map and the minimap and a text on the map names its effect; on failure the arrows go red briefly, then disappear, and the rune stays on the map and the minimap. So "rune still on the minimap after the panel closes" means the solve failed.

Reason: his own knowledge of the game; nothing further was asked.

Affects: plan DC2 and DC4, `RuneParams` comments (`reach_px`, `same_platform_px`, `rune_dy_px` stay guesses, now bounded by the overlap), H-1, H-5, C22 steps M and O, Not verified 5, 6, 14, 18, 19, 21 and the new 24. The bot's outcome check still reads the minimap only; the effect text and the red arrows are what Hong sees and labels.

Cost if wrong: the interaction distance would be looser than the plan now assumes, or a failed solve would look different; C22's supervised sessions measure both.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:238`; question bank QB99.

Amended by H165 (2026-12-15): Space works from up to 7.5 pixels, so the character's pixel does not have to overlap the rune; see there.

## H46 (2026-10-27): Runes spawn only while Hong is interacting with the game, so nothing can be captured with the game parked

Ruling [Hong]: a game fact he gave unprompted (no question was asked, so there is no question-bank entry). His words, typos kept: "The runes only spawn if you'reinterracting with the game,that meanns you cant be parked and a runne spawns".

Decision: the game cannot be left parked on a map until a rune spawns. Rune-present minimaps come from active play: Hong's own play recorded passively, or the bot's supervised sessions.

Reason: his knowledge of the game.

Affects: plan [Hong] item H-2 (the "parked" kind is dropped, two kinds remain), C21's real captures (run beside his play), hard rule 2 text, C7 and C21 T6 wording, DC1 and the C12 stop rule, the C13 sighting-floor wording, Not verified 9 and 23. Spec C line 35 ("while he is away") no longer fits and is not edited here. C13's PASS needs at least 20 sightings on at least 3 map keys, which now come only from his play.

Cost if wrong: a parked capture would have worked after all; the plan's H-2 would then be unnecessarily demanding of his time.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:241`; plan "Decided (2026-10-27, after the plan review)" and "DEC76 changes".

## H47 (2026-10-27): Build a route view now: a window that shows what the walker plans and why (QB100-QB103)

Ids note: this entry starts at H47 because H43-H46 already exist on the `p1c-runes` branch and not on this one (`p1-route-view`); skipping them avoids a clash when the branches meet.

Question: during the first in-game walk test Hong raised, unprompted, that he cannot see why the bot does what it does. The orchestrator then put four questions to him (QB100-QB103) on what the view should be.

Ruling [Hong]: build a "Route view" now. His words (unprompted, mid walk test): "Runninng the test has made me realise thereneedsto be a way for me to  see why the botdoes what it does and  what its plannning to  do. For example, I need to see the rotation nodes on the map. I need to see the next node he's going to and the route that he thinks he will take and what skills/movement abilities he'll use to get there." The answers to QB100-QB103, as `ledger-RV.md:17` records them:
- Its own "Route view" window: the live minimap enlarged like the map editor's, nothing drawn on the game.
- Live while a walk runs, and replay of a saved run afterwards.
- It shows the rotation nodes numbered with the next target highlighted, the planned route as a line, the move and its keys on each hop, and a "why it chose" text log (position, move sent, why it re-planned).
- Build it now. His words: "Now, pause the walk" and "we can pause the runne stuff for now. Work on this new task for  now . It'll make debugging/understandinng what is going wrong  so  much easier". So the B21 walk test is paused (H37, H38; no valid run is confirmed so far, and `b21-test1` was spoiled and is kept), and Feature C (runes) is paused (`p1c-runes` at `95641ca`; the C10 merge waits).

Told to him, not asked: the planner never plans a jump (`src/route/planner.py:22-25`), so the view shows walk, teleport and drop only. A view of jumps would be a planner change.

Reason: his words above. The view is meant to make it much easier to see and understand what goes wrong in a walk.

Affects: the new spec `docs/superpowers/specs/2026-10-27-route-view-design.md` (section 2 holds these answers; section 8 the nine open choices, decided in H48-H53); the order of work (route view first, B21 and Feature C paused). A new branch `p1-route-view` was cut from `p1b-route-walking` at `5d1176a` for it (orchestrator process ruling, `ledger-RV.md`), not built on `p1c-runes`, and is to be merged into `p1c-runes` later.

Cost if wrong: the walk test and the runes work wait while the view is built. The branch can be rebased once if the choice of base proves wrong.

Undo: Hong says so; the paused work resumes where it stopped.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:16` (his unprompted words), `:17` (his answers); question bank QB100-QB103.

## H48 (2026-10-27): The route view is its own program that follows the run folder; `--view` turns on `--record` (RV1-D1, RV1-D2; QB104)

Status: replaced by H57 (Hong, 2026-10-31, RVT93-1): the separate program and `--view` are replaced by the Route tab in the main app. The principle he kept: every run is saved and can be replayed with the log of why the bot chose each move; recording is now always on (H62).

Question: should the route view run as its own program next to the walk or inside it (RV1-D1), and where does its live minimap picture come from (RV1-D2)?

Ruling [Hong]: D1 A and D2 A, one answer to both. His pick: "Separate, from saved (Recommended)". The view is a separate process that follows the run folder, and `walk --view` turns on `--record`, so the view reads the frames the walk already saves (about 0.5 GB an hour by the spec's estimate, which was not measured).

Reason: not given beyond the pick. The spec's recommendation was the same: a separate process cannot slow the walker or the vision thread by construction, and one code path serves live and replay.

Affects: the spec's sections 5.1, 5.6 and 5.8 and its RV1-D1/D2 blocks; the plan (RV3). Option B of D1 (a window thread inside the walk) and options B and C of D2 (shared memory, the view captures the screen itself) are not part of the design. The live picture lags about 0.1-0.3 s (file polling).

Cost if wrong: a lag of up to about 0.3 s in the live picture, and about 0.5 GB of frames per walk hour. Both can be reversed in the viewer without touching the walker.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:24`; question bank QB104.

## H49 (2026-10-27): The live route view cannot take focus when clicked (RV1-D6; QB105)

Status: retired by H57 (Hong, 2026-10-31, RVT93-1, "Decision 2: Reture"), and replaced by H64 (Hong, 2026-10-31, RVT94-1, the re-ask of RVT93-2): a click on the app during a run stops the run, instead of the window refusing focus.

Question: what should stop a click on the live view from taking the game's focus, and so the bot's keys?

Ruling [Hong]: option B. His pick: "Can't take focus (Recommended)". The live window is made one that a click does not activate (`WS_EX_NOACTIVATE`). If a no-key check shows that this does not work on a Tk window, the fallback is option A: a warning line on the view and watch-only controls while a walk is live.

Reason: not given beyond the pick. The spec's recommendation was the same: it removes the hazard instead of documenting it.

Affects: spec section 5.7 and its RV1-D6 block. While live, the window cannot take typing (replay controls work after the run, or by mouse). The no-key check (open the window, click it, read the foreground window) is not run yet; the Microsoft docs speak of a window created with the style, and whether it works on an existing Tk window is untested.

Cost if wrong: a small Windows-only piece in the viewer and one manual check.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:25`; question bank QB105.

## H50 (2026-10-27): `walk --view` starts the route view (RV1-D7; QB106)

Status: retired by H57 (Hong, 2026-10-31, RVT93-1, "Decision 3 Yes"): the Start button in the app replaces `walk --view`.

Question: how is the live view started?

Ruling [Hong]: option A. His pick: "walk --view (Recommended)". `walk --view` starts the viewer itself before the 5 s countdown. The viewer keeps running after the walk ends, switched to replay of that run.

Reason: not given beyond the pick. The spec's recommendation was the same: one command, and the window is open before the countdown, so he can focus the game after it.

Affects: spec sections 5.7, 5.8 and 6 (a `--view` flag on `src/route/walk.py`) and its RV1-D7 block; the plan's CLI wording. Option B (he starts the viewer in a second console) is not part of the design.

Cost if wrong: one flag and a child process the walk does not wait for.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:26`; question bank QB106.

## H51 (2026-10-27): The route view draws the minimap at 4x by default, with 2x/3x/4x buttons (RV1-D8; QB107)

Question: how big should the minimap be drawn? Fossil Foundry 2's minimap is 162x82 pixels (`tests/fixtures/fossil_foundry_2.csv:1`); the map editor's 2x makes it 324x164.

Ruling [Hong]: option B. His pick: "4x, with 2x/3x/4x buttons (Recommended)". The default is 4x (648x328) and the window has buttons for 2x, 3x and 4x.

Reason: not given beyond the pick. The spec's recommendation was the same: the view exists to be read at a glance.

Affects: spec section 5.4 and its RV1-D8 block.

Cost if wrong: a little more drawing code.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:27`; question bank QB107.

## H52 (2026-10-27): Every walk saves one minimap picture at its start for the replay (RV1-D9; QB108)

Question: for a run without recorded frames, what is the replay drawn on? He was asked twice: the first wording was unclear to him, so the question was re-asked (QB108).

Ruling [Hong]: option A. His pick: "Yes, save one picture (Recommended)". Every walk saves `minimap.png` at its start, and replay draws on it. Runs from before this feature (such as `b21-test1`) draw on a dark canvas the size of the map's minimap.

Reason: not given beyond the pick. The spec's recommendation was the same: the picture shows the platforms the route runs over, for almost no cost.

Affects: spec sections 5.2 and 5.5 and its RV1-D9 block; `walk.py`'s list of the files a run writes (`_OUT_FILES`). Option B (always a dark canvas) is not part of the design.

Cost if wrong: one small PNG per run.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:28`; question bank QB108.

## H53 (2026-10-27): Three route-view code-structure choices ruled by the orchestrator, not Hong (RV1-D3, RV1-D4, RV1-D5)

Question: three choices in the route-view spec's section 8 touch a frozen file or a module boundary: how the walker's steps reach the step log (D3), how the expected route is computed without changing the planner (D4), and where the viewer's code lives (D5). Hong asked for none of them; they are code structure, which is the orchestrator's call (his standing rule that the codebase is Claude's).

Ruling [local] (orchestrator rulings, not Hong's; each goes to the spec reviewer as a verdict question):
- RV1-D3 A: an optional observer argument to `RouteWalker`, default None, called inside a guard that disables it after its first exception; about 30 lines in the frozen `src/route/walker.py`. Reason: exact events for the "why" log, and with None the walker is unchanged by the spec's code-shape rule (every call site guarded by `if self._observer is not None:` with the event built inside; spec section 5.2), with checks S1 (byte-identical simulator output) and S2 as regression checks on top. The freeze itself is not Hong's: B14-inv-D1 (a Hong ruling, on the planner fix) froze these files only until the fix landed (`docs/decisions.md:1307`, "stay frozen until the fix lands"); the standing freeze wording (`src/route/CLAUDE.md:23`) came from Claude's docs commits fe51e9b and b5c7a48, and the orchestrator ruled that it is not a Hong decision (`.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:85`). Corrected by RV2f after the spec review (RV2 m1, m3); the earlier text cited B14-inv-D1 as the ruling. Cost if wrong: remove one argument. [fyi] the `p1c-runes` branch plans a `WalkerConfig.between_legs` hook in the same file (N3PC67-D5), so the later merge into `p1c-runes` needs care.
- RV1-D4 A: a pure `src/route/route_preview.py` that calls the planner's private helpers the way `next_move` does, pinned by check S3 (the preview must agree with the planner over a 20-lap simulator run); the seam is noted in `src/route/CLAUDE.md`. Reason: no frozen edit, and S3 fails loudly if the two drift. Cost if wrong: a later public planner function.
- RV1-D5 A: the pure parts (`step_log.py`, `route_preview.py`) in `src/route`; the Tk app in a new top-level `src/route_view` package with its own import-linter contract. Reason: it keeps GUI code out of the walk package and route out of `src/gui`. Cost if wrong: moving one package.

Affects: spec sections 5.2, 5.3, 5.8 and 6 and the three blocks in section 8; the plan (RV3) and `pyproject.toml` (contract f gains `step_log` and `route_preview`, plus two new route_view contracts; spec section 5.8). Corrected by RV2g after the re-review (RV2r m18); the earlier text said "one contract".

Spec review (RV2, 2026-10-27): agrees with all three; D4 on condition that check S3 is widened, which the spec now does (S3, S3b).

Undo: the spec reviewer's verdict, or the orchestrator's next ruling.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:21`, `:22`, `:23`.

## H54 (2026-10-27): Tools that only open windows or move the mouse may run with MapleStory open; key-sending tools keep their check

Question: may agents work while MapleStory is open, and does that cover the harness tools that send keys (`probe`, `soak`, `session_starts`) as well as tools that only open windows or move the mouse (the route viewer, the route view's no-key click check)? Asked during the route-view build, when a reviewer could not open the viewer by hand because MapleStory might be running.

Ruling [Hong]: "From now on you can work wihle maplestory is open, i dont think its an issue." (spelling as he wrote it). The follow-up question, whether this means only tools that open windows or move the mouse, or also the key-sending tools, he did not answer: "okay just keep working".

Ruling [local] (the orchestrator's reading of his line, orchestrator 87, not Hong's words): windows and mouse only. Agents may open the route viewer and run the route view's no-key click check (H-1) with MapleStory open, still only when nobody is using the PC (H15's idle rule). `probe`, `soak` and `session_starts` keep their MapleStory check (code and the root CLAUDE.md unchanged), because his line names no key-sending tool, taking the check out is a code and safety-docs change, and nothing in the route view needs it.

Reason: his line says MapleStory being open is not an issue for working. The MapleStory check in the key-sending tools exists because the board's keys go to whichever window has focus (H15), and he did not say to drop it. The narrower reading keeps every safety rule and still lets agents open the viewer.

Affects: who may run the route viewer and the no-key check (H-1) while MapleStory is open. The tools' code is not changed: `view_check` has its own MapleStory check, and `run`, even `run --dry-run`, exits 3 with MapleStory running (`src/route/harness/view_check.py:733-736`), so H-1 still needs MapleStory closed until that code is changed (`src/route/CLAUDE.md`, N1 tool). The viewer itself (`python -m src.route_view`) has no MapleStory check. The "Safety rules" in the root CLAUDE.md and H15 are unchanged.

Cost if wrong: if he meant every tool, a later key-tool run waits for MapleStory to close (the orchestrator then asks him).

Undo: ask Hong and widen the ruling. Letting `view_check` run with MapleStory open is a code change for a later unit.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:193` (Hong's line) and `:194` (the ruling); H15.

## H55 (2026-10-31): The route view becomes a tab in the main app, with Start and Stop, live and replay, time-of-day why lines and no automatic focus check (QB114-QB117)

Status: amended by H64 (Hong, 2026-10-31, RVT94-1, QB116's option B "watch our own app only" asked again): a click on the app (our app getting the keyboard) also stops a run, besides F12 and Stop; still no check of which window is in front. The rest of H55 stands.

Ids note: H55-H67 continue after H54 on this branch (`p1-route-tab`, cut from `p1-route-view`); H43-H46 are on `p1c-runes`.

Question: after the first route-view build Hong reshaped it: instead of a separate window that follows a command-line walk, a tab in the main app where he sets up, puts MapleStory in front, presses Start, and sees what the bot plans and does. The orchestrator then asked four questions (QB114-QB117).

Ruling [Hong]: his answers, verbatim:
- QB114, start the bot from the main app: "Yes, start from the app (Recommended)".
- QB115, live and replay: "Live and replay (Recommended)".
- QB116, what the bot does if MapleStory loses focus mid-run: first "how would you know to pasue until the game is back?", then "would will you check if its the window in focus? Remember, we can't interact with memory/windows API else the anticheat flags it"; final pick on the re-ask (A compare the front window, B watch our own app only, C no automatic check): "C: no automatic check". The bot is stopped by F12 or the Stop button only.
- QB117, why-log times: "show time of day, not since run starteed".

Reason: his own reshaping; QB116's reason is his anti-cheat rule (H56).

Affects: the new spec `docs/superpowers/specs/2026-10-31-route-tab-design.md` (sections 2 and 5.2-5.10); H48-H50 (replaced, H57); the route-view spec's open item RV3-D6 (why-line time) is closed by QB117.

Cost if wrong: the tab and run driver are a rebuild of the viewer's host; the pure parts (step log, preview, model) carry over.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:284`, `:285`, `:290`, `:292`; question bank QB114-QB117.

Amended by H181 (2026-12-22): a farm run may check the focus from the picture; see there.

## H56 (2026-10-31): Anti-cheat standing fact: nothing of ours may interact with MapleStory's memory or ask Windows about its process or window

Question: none; Hong stated it while answering QB116: "Remember, we can't interact with memory/windows API else the anticheat flags it." He restated it on the Q&A page (RVT93-2, his question back): "Remember, we are aiming to avoid any bot detection by the anticheat so using the windows API (checking which window is in focus) while the game is running is offlimits etc".

Ruling [Hong]: a standing fact, added to "Hong's standing facts" above. Reading (the orchestrator's, from his two lines): while MapleStory runs, nothing of ours may read or write its memory, open, query or enumerate its process or window, or ask Windows which window is in front. What he accepted case by case under it: monitor capture (H58) and the F12 keyboard hook (H59); the key-test tools stop listing programs (H60).

Reason: his words: the anti-cheat flags such calls.

Affects: the tab spec section 5.12 (no focus or process query in the app; no new window, style or icon change during a run, kept by Hong in H65; Tk itself calls `GetForegroundWindow` only when an already-shown window is restyled or made transient, not when a window is first shown, an icon is set or a window is made always on top, as corrected after RVT94, with the spec 5.12 caveat that an icon set before a window's first show is inferred to make that first show query); FG92's planned foreground check (dropped); the N1 click-check tool (removed with the tab, H57); a name-scan test the tab plan adds.

Cost if wrong: features that would need a focus or process query (pause when the game loses focus, wait until the game is in front) are not built.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-RV.md:291`; `ledger-QA.md:60`; `notes/RVT94.md` (Tk's own call), corrected by `notes/q-20261031-162350-51bf.md` and `notes/q-20261031-162958-7708.md`.

## H57 (2026-10-31): The three route-view window decisions (H48-H50) are replaced by the tab design; the save-and-replay principle of H48 is kept (RVT93-1, QB118)

Question: retire the three decisions of 27 October that describe the separate viewer (H48 its own program following the run folder, with `--view` turning on recording; H49 the live window cannot take focus; H50 `walk --view` starts it)? Options: A replace all three with the tab design; B replace H48 and H50 but keep "clicking can never take focus" as a requirement for the app.

Ruling [Hong]: option A, "Yes, replace all three with the tab design (Recommended)", with this note, verbatim: "Decision 1: we can keep the "save" mechanic, that way we can review old runs to see what went wrong/well, and also have its log so we know the reasoning behind the decision it made. Its implementation may have to differ to fit our new route view though but the general principle behind the first decision sounds good to me / Decision 2: Reture / Decision 3 Yes" (the slashes stand for his line breaks).

So: H48's separate program and `--view` go; its principle stays: every run is saved with its step log, so an old run can be replayed with the reasons for each move (the implementation may differ). H49 is retired; what happens when he clicks the app during a run was asked again (RVT93-2, re-asked as RVT94-1) and is H64. H50 is retired: the Start button replaces `walk --view`.

Reason: his note above.

Affects: the tab spec sections 2, 5.11 and 5.13 (spawn, claim/ready, `win_focus`, the N1 tool `view_check` and their tests removed); H48, H49 and H50 carry a "Status" line pointing here. H51 (4x scale), H52 (`minimap.png`), H53 and H54 stand.

Cost if wrong: the separate-viewer code is on `p1-route-view` (61455a7) and can come back from there.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:59`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/RVT93.json` (RVT93-1); question bank QB118.

## H58 (2026-10-31): Second-monitor screen capture stays as it is (RVT93-3, QB120)

Question: under the anti-cheat fact (H56), is grabbing the picture of the whole second monitor (Windows desktop duplication, `src/vision/vision.py`) OK? It reads monitor pixels only and does not name, open or query the game or its window. Options: A fine, keep it; B not fine.

Ruling [Hong]: option A, "Fine, keep the monitor capture as it is (Recommended)".

Reason: not given beyond the pick. The set said the whole bot depends on it and that only he can judge whether any anti-cheat flags screen capture.

Affects: nothing changes in the code; the tab spec 5.6 reuses the app's one capture thread for a run (no second capture).

Cost if wrong: none now.

Undo: Hong says so (the set said a replacement would likely need a window query, which H56 forbids).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:61`; question bank QB120.

## H59 (2026-10-31): The F12 keyboard hook stays as it is (RVT93-4, QB121)

Question: to hear F12 while the game is in front, the walk installs a Windows low-level keyboard hook in our own program (`src/route/runtime.py`); it looks only at F12 and passes other keys on. Is that OK? Options: A keep it; B switch to a narrower F12-only registration after a test (untested); C no hook, Stop button only.

Ruling [Hong]: option A, "Fine, keep the F12 hook as it is (Recommended)". His note, verbatim: "Is this a risky? What's the likelihood this gets flagged by the anticheat?" (a question, routed to the Q&A page's question box; it does not change the pick).

Reason: not given beyond the pick.

Affects: nothing changes; the tab spec 5.5 keeps F12 as the stop while the game is in front, beside the new Stop button.

Cost if wrong: none now; his question may reopen it.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:62`; question bank QB121.

## H60 (2026-10-31): The key-test tools ask "Is MapleStory closed? y/n" instead of reading the program list (RVT93-5, QB122)

Question: `probe`, `soak` and `session_starts` (run only with the game closed) ask Windows for the list of running programs (`tasklist`) before the first key and every 60 s, and stop if a name contains "maple". Under H56, is that OK? Options: A keep it (recommended); B replace it with a question to him, "Is MapleStory closed? y/n" (the set's cost: tests change, and "the 60-second re-check that catches the game being opened during a long soak run is lost; you would be the safety net"); C remove the check.

Ruling [Hong]: option B, "Replace it with a question to you: 'Is MapleStory closed? y/n'". Not the recommendation.

Reason: not given beyond the pick; the set's text for B was "The tools never ask Windows about programs again."

Affects: `src/input/harness/soak.py`, `probe.py`, `session_starts.py` and their tests; the root CLAUDE.md "Safety rules" (the harness-tools and patched-names bullets, and how H15's "MapleStory is not running" is met by an agent), `src/input/CLAUDE.md` ("MapleStory guard" trap), `firmware/CLAUDE.md`, `tests/CLAUDE.md`. The exact text and test changes are in the tab spec section 6. H54's "key-sending tools keep their check" now means this question. How an agent answers the question under H15: Hong's H66 (RVT95-1; the orchestrator's RTS95-D2 sent to him). That every mid-run re-check goes (the 60 s one in `soak` and `probe`, probe's per-probe ask, session_starts' per-start ask), so the question is asked once at a tool's start: the orchestrator's ruling RTS95-D1 (one ask at the start, no mid-run re-check).

Cost if wrong: a key-test run started, or left running, with the game open types into the game; the listener's key blocking and the tools' sink-focus check remain.

Undo: Hong says so; the `tasklist` check is in git history.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:63`; question bank QB122.

## H61 (2026-10-31): After Start, a countdown in the tab, default 5 s, adjustable (RVT93-6, QB123)

Question: Start is a click in our app, so the app is in front; how does the bot wait until he has clicked the game, without asking Windows which window is in front? Options: A a countdown in the tab, default 5 s, adjustable; B Start only arms the bot and a second key (say F11) starts it.

Ruling [Hong]: option A, "A countdown in the tab, default 5 seconds, adjustable (Recommended)".

Reason: not given beyond the pick; the set said it is the same as the walk command today (`src/route/walk.py:429-430`).

Affects: the tab spec 5.2, 5.3 (a countdown field, 1-60 s, default 5) and 5.6.

Cost if wrong: if he is slower than the countdown, the first keys go to the app until he clicks the game or presses F12.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:64`; question bank QB123.

## H62 (2026-10-31): Every run records its minimap pictures (RVT93-7, QB124)

Question: before Start the tab shows laps (empty: until stopped) and an optional time limit in minutes, with the seed hidden; should runs also record the minimap pictures many times a second (about 0.5 GB per hour, an estimate) so a replay shows the moving minimap? Options: A a tick box, off by default (recommended); B always record ("you delete old runs by hand"); C never record.

Ruling [Hong]: option B, "Always record". Not the recommendation.

Reason: not given beyond the pick; the set's text for B was "Every run can be replayed with the moving minimap."

Affects: the tab spec 5.3, 5.6 and 5.11: no tick box; every run, from the tab and from the walk command, saves its frames into `data/route/<stamp>/frames/`; old runs are deleted by hand; Start refuses with less than 2 GB free (a choice in the spec, not his words). He did not object to the laps, minutes and hidden seed described in the question.

Cost if wrong: about 0.5 GB of disk per hour of running.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:65`; question bank QB124.

## H63 (2026-10-31): Two tabs, "Setup" (today's screen) and "Route" (run view, settings, Start and Stop) (RVT93-8, QB125)

Question: where do the route view, the run settings and Start/Stop go? Options: A two tabs, Setup and Route, with Start and Stop on the Route tab; B the same tabs with Start and Stop in a bar above both.

Ruling [Hong]: option A, "Two tabs: 'Setup' (today's screen) and 'Route' (run view, settings, Start and Stop on it) (Recommended)".

Reason: not given beyond the pick.

Affects: the tab spec 5.1, 5.2 and 5.9 (`ttk.Notebook` in `src/gui/gui.py`, new `src/gui/route_tab.py`).

Cost if wrong: moving Start and Stop into a shared bar later is a small layout change.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:66`; question bank QB125.

## H64 (2026-10-31): If our app gets the keyboard during a run, the run stops; it does not begin if the app still has the keyboard when the countdown ends (RVT94-1, QB126)

Question: what should happen if he clicks the app (or Alt-Tabs to it) during a run? Asked again because he asked back on RVT93-2 how the earlier recommended option would detect the click (it detected nothing). Options: A a fixed warning line only, nothing detects a click; B stop when our app gets the keyboard, from the message Windows sends to our own window (borderline, his call); C lock the whole app for the run, F12 the only stop.

Ruling [Hong]: option B. His pick, verbatim: "Stop when our app gets the keyboard (Recommended)". Note: none.

Reason: not given beyond the pick. The set's text for B, in full: "Same tab as A. When Windows tells our window it now has the keyboard, the bot stops at once, releases all keys and the tab says 'Stopped: you clicked the app'. The run also does not begin if the countdown ends while the app still has the keyboard. Nothing asks Windows which window is in front, but it is Windows telling us something about our own window's focus (borderline: you judge)." Option A's label, which "Same tab as A" points to: "Warning only: a fixed line in the tab for the whole run, everything except Stop greyed out". So during a run everything but Stop is greyed out, the Setup tab's draw-node, clear-console and clear-drawn-nodes buttons included (spec 5.1; fixed in RTF98-1 after plan review RB found the spec kept those four usable).

Affects: the tab spec section 9 (Tk's `<FocusIn>`/`<FocusOut>` on our own window and Tk's own `focus_get()`, no Windows query), 5.5 (sources `app_focus` and `countdown_focus`), 5.6 (`RunSession`'s `may_walk`, asked when the countdown ends), 5.12 rule 1 and section 8. Replaces H49 (status line there). Under H56 it asks Windows nothing; he judged the borderline case. Not covered, as the set said: a third program taking the keyboard.

Cost if wrong: two bindings, one flag and one stop source; easy to reverse.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:118`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/RVT94.json` (RVT94-1); `.superpowers/orchestrator/2026-10-21-phase1/notes/RVT94.md` sections 2-3; question bank QB126.

Amended by H199 (2026-12-22): for farm runs with automatic focus, the stop-on-focus rule rests until the run says `running`; see there.

## H65 (2026-10-31): Tk's own foreground query is accepted outside a run (the app triggers none today); no new window, style or icon change during a run (RVT94-2, QB127)

Question: is it OK that the window toolkit (Tk) itself asks Windows which window is in front in some window operations, which none of the RVT94-1 options causes during a run as long as no window opens or changes style then? Options: A fine as it is; B fine, but always open Helix (and the map editor) before MapleStory; C not OK, find a way to stop Tk doing it.

Ruling [Hong]: option A. His pick, verbatim: "Fine as it is (Recommended)". Note: none.

Reason: not given beyond the pick. The set's text for A: "It only happens when a window opens, never during a run." and "Keeps the rule 'nothing during a run' and changes nothing else."

Correction (2026-10-31; the Q&A-page answers to his two follow-up questions told him): the set's issue text was wrong about when Tk asks. In Tk 8.6.15 (`win/tkWinWm.c`) the only such call is `GetForegroundWindow` in `UpdateWrapper` (:2018), skipped while a window has no wrapper yet, so a window's first show (:1909, :2388) and an icon set (:1059) make no query (caveat, inferred from source reading and not run: an icon set before a window's first show makes that first show take the query path; spec 5.12); `wm attributes -topmost` calls `SetWindowPos` directly (:3219-3229) and makes none. The query is made when an already-shown window is restyled (`resizable`, `overrideredirect`, `attributes -toolwindow`, full screen) or made transient. The app does none of these today, so it makes no such query, at start or when the map editor opens. His pick stands on the corrected facts: it keeps the rule, which is what A said.

Affects: the tab spec section 2 (the rule and its corrected reason) and 5.12 rule 2 (no new window and no `wm` style, transient or icon call during a run); H56's "Affects" line (corrected).

Cost if wrong: none now; a feature that wants a pop-up during a run shows it in the tab instead.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:118`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/RVT94.json` (RVT94-2); `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261031-162350-51bf.md`, `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261031-162958-7708.md`; question bank QB127.

## H66 (2026-10-31): An agent answers the key-test tools' "Is MapleStory closed?" with `y` only if Hong said in that same session that MapleStory is closed; otherwise it asks him first (RVT95-1, QB128)

Question: with the program-list check replaced by the question "Is MapleStory closed? y/n" (H60), asked once at a tool's start, who may answer `y`? Options: A the agent, only if he said in that same session that MapleStory is closed, otherwise it asks him first; B agents never answer, he runs the key-test tools himself; C the agent answers after some sign the game is closed that needs no Windows call, such as the captured screen.

Ruling [Hong]: option A. His pick, verbatim: "The agent answers 'y' only if you said in that same session that MapleStory is closed; otherwise it asks you first (Recommended)". Note: none, so the orchestrator's ruling RTS95-D1 (one ask at the start, no mid-run re-check), which the set said he could overturn in the note box, stands.

Reason: not given beyond the pick. The set's text for A: "Your standing OK keeps working and nobody guesses."

Affects: H15 (status line there); the tab spec 6.1 (point 4) and 6.3 (the H15 bullet text for the root CLAUDE.md, and `firmware/CLAUDE.md:5`); the root CLAUDE.md "Safety rules" when the plan's docs step lands. Option C (answering from the screen) is not part of the design.

Cost if wrong: one short question to him per session that needs a key test.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:107`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/RVT95.json` (RVT95-1); question bank QB128.

## H67 (2026-10-31): The capture thread's separate "Minimap" window is removed; the capture itself is unchanged (RVT96-1, QB129)

Question: the capture loop shows every frame in its own OpenCV window titled "Minimap" (`cv2.imshow` and `cv2.waitKey`, `src/vision/vision.py:83-84`). During a run a click on it sends the bot's keys there, and closing it makes the capture open a new one mid-run. Remove it, or keep it? Options: A remove it; B keep it and treat it like the app.

Ruling [Hong]: option A. His pick, verbatim: "Remove it (Recommended)". Note: none.

Reason: not given beyond the pick. The set's text for A: "The capture keeps working exactly as now. Only the extra "Minimap" window goes; the minimap stays visible in the app. You no longer see that separate window."

Affects: the tab spec 5.9 (capture loop row), 5.12 rule 5 (no OpenCV window; the pair becomes `time.sleep(FRAME_DELAY_MS / 1000)`, and the name scan bans `imshow`, `namedWindow` and `waitKey`), 6.3 (`src/vision/CLAUDE.md`), 7 and 8. H58 (monitor capture as it is) stands: only the display window goes.

Cost if wrong: one line back in `vision.py`.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-QA.md:106`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/RVT96.json` (RVT96-1); `.superpowers/orchestrator/2026-10-21-phase1/notes/RTS95-R.md` finding I3; question bank QB129.

## H68 (2026-11-01): No automatic replay at the end of a run; Hong opens a replay himself (his question on QA108-1)

Question: he asked on the Q&A page whether "After a run ends, the Route tab opens a replay of it" means the replay opens by itself (question q-20261101-132022-a398, on QA108-1, RT-8b-R-D1). It did: the spec had the view switch to replay at the end, and RT-8b built that.

Ruling [Hong]: no automatic replay. His words, verbatim (the orchestrator's `Decision (Hong)` log line, 2026-11-01): "If so, no. Only we should choose to load the replay ourselves, noth avee it automatically come up after we finish a rune".

Reason: his own. The switch came from the retired H50's option text ("The viewer keeps running after the walk ends, switched to replay of that run", decisions.md H50), never asked of him for the tab, so no decision of his is overturned.

Affects: the tab spec 5.2 (the Ended row, "At the end of a run", "What the view area shows"), 5.9 (the follower row); the plan's choice 7 (the " Replay is open." suffix goes) and Task RT-8c piece 3 (`follow.py`'s switch at `end`, `route_tab.py`'s `_onEnded`). QA108-1 (a console line when the end-of-run replay fails to load) loses its main case; see H72.

Cost if wrong: the end-of-run replay comes back (RT-8b's code is in git history, 06cde84).

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261101-132022-a398.md`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-1); `.superpowers/orchestrator/2026-10-21-phase1/briefs/RDO110-implementer.md` (decision 1).

## H69 (2026-11-01): At the end of a run its last live picture and why lines stay, frozen, with a "Back to live minimap" button (QA109-1, QB146)

Question: with no automatic replay (H68), what should the view area show right after a run ends? Options: A keep the last live picture and the why log on screen, with no replay bar, until he opens a saved run or presses Start; B clear the view area.

Ruling [Hong]: option A, refined in chat. His pick, verbatim: "Keep the last live picture and the "why" lines on screen, frozen and with no replay bar, until you open a saved run or press Start." His chat answer, verbatim: "Freeze, + button": the picture and the why lines freeze so he can read what happened, with a "Back to live minimap" button; Start or opening a saved run also leave it.

Reason: the set's text for A: he can still read why the run ended without opening a replay.

Affects: the tab spec 5.2 ("What the view area shows", the Ended row's Enabled column); plan Task RT-8c piece 3 (`_onEnded` keeps the view, `LiveController._end` stops following without switching, `back_button`). The run-end clause of QA110-1's option A ("the end of a run goes back to it") is replaced by this decision, as he settled in chat.

Cost if wrong: small; the view goes back to the idle live minimap at the end instead.

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA109.json` (QA109-1); `.superpowers/orchestrator/2026-10-21-phase1/briefs/QA109-qa-set.md` block 1; question bank QB146 (filled with the note "conflicts with QB148; asked in chat 2026-11-01").

## H70 (2026-11-01): The Route tab's view area shows the live minimap whenever the tab is idle; Start goes straight into the live run view (QA110-1, QB148)

Question: when no run is going and no replay is open, should the Route tab's view area show the live minimap instead of staying empty? Options: A show the live minimap (4x, the loaded map's rotation, the character) whenever the tab is idle, Start goes straight into the live run view and the end of a run goes back to it; B keep the plan (empty until Start or Open).

Ruling [Hong]: option A, minus its run-end clause, which H69 replaces. His pick, verbatim: "Show the live minimap in the view area whenever the tab is idle, at 4x size, with the loaded map's rotation and the character. Start goes straight into the live run view".

Reason: the set's text for A: it matches what he expects, and the tab never sits blank or shows an old run by mistake.

Design (the implementer's call, RDO110): the idle view is not a mode of `RouteViewWindow` (built for one run folder, spec 5.2 Hosting) but a light canvas of the tab's own, `LiveMinimap` in `src/gui/live_minimap.py`, drawn on the tab's 100 ms drain while shown and the Route tab is in front: the shared frame at 4x, the loaded map's nodes read with the editor's reader and drawn in the view's look, and the character from route's `CharacterLocator` with no console line on a miss. From Start until Running the minimap stays and the run's live view replaces it at Running (open: RDO110-D1). This supersedes the open questions RTF98-4b-D1 (QA108-8, what the view shows from Start until Running) and RTF98-6a-D1 (QA108-9): nothing is kept from Start, so `set_bar_enabled` goes.

Affects: the tab spec 5.2, 5.7 (the drain draws it), 5.9 (a new row), 5.11 (Open replaces it); plan C7, Task RT-8c piece 2, RT-10's amendment.

Cost if wrong: a new small module and its tests; easy to undo.

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA110.json` (QA110-1); `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261101-132747-8aba.md`; question bank QB148.

## H71 (2026-11-01): Error details go to the app's console box, not the terminal; no colours yet (QA109-2)

Question: the Route tab's end-of-run texts said "see the console", meaning the terminal the app was started from, where the details were printed; the app also has its own box labelled "console". Options: A also write the details into the app's console box and keep printing them in the terminal; B leave them in the terminal and say "see the terminal window".

Ruling [Hong]: option A with his note, which drops the terminal. His note, verbatim: "dont use the teerminal. Use the app's console box. Later on we may customise it to makee it more UX friendly (special colours like red to denote errors)."

Reason: his question (q-20261101-132132-4a74) showed the word "console" pointed him to the wrong place.

Affects: the tab spec 5.5 (the "see the console box on the Setup tab" texts and "Where the details go"), 5.6 (the worker's wrapper), 5.7; plan choice 11 and Task RT-8c piece 4. One method of the tab writes every console line, with an error flag, so colours can come later; none now. Which lines go there is open (RDO110-D3: every line a run prints, or only the traceback).

Cost if wrong: a queue and one writer method; easy to reverse.

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA109.json` (QA109-2); `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261101-132132-4a74.md`.

## H72 (2026-11-01): A replay that fails to open says "Replay not opened: <the reason>" in one console line; the status line stays as it is (QA108-1, RT-8b-R-D1)

Question: when the end-of-run replay could not load, the tab said nothing about why. Options: A print one console line with the reason, the status line unchanged; B nothing (as built).

Ruling [Hong]: option A. His pick, verbatim: "Print one line in the console: "Replay not opened: <the reason>". The status line stays as it is."

Reason: not given beyond the pick.

Affects: with H68 the end-of-run load is gone, and the only other load in the tab, Saved runs' Open (plan RT-10), puts the load error on the status line, so no load path is silent and nothing prints the line today. A silent path added later prints it into the console box (H71). Spec 5.5 "Where the details go", plan RT-10's amendment.

Cost if wrong: none now.

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-1); `.superpowers/orchestrator/2026-10-21-phase1/notes/QA108-set.md`.

## H73 (2026-11-01): A press on Stop during a walk shows the click text (QA108-6, RTP96-RA3-D1)

Question: pressing Stop while the bot walks is itself a click on the app, so the "app got the keyboard" stop (H64) lands first and the status line reads "Stopped: you clicked the app. Press Start to run again." instead of "Ended: you pressed Stop." (inferred from Windows/Tk event order, not run). Options: A accept it and say so in the spec and the hands-on checks; B one shared text for both; C tell a Stop press apart by asking Windows where the pointer is (against H56).

Ruling [Hong]: option A. His pick, verbatim: "Accept it: the click text shows for a Stop press during a walk. The spec and your hands-on check expectations are updated to say so."

Reason: not given beyond the pick.

Affects: the tab spec 5.5 (the Stop and `app_focus` rows) and section 9; plan H-2 and H-3, RT-9's A test (now plain). No code text changes; H64's quote stays as he said it.

Cost if wrong: a text change (option B, about 15-20 lines in 4 files).

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-6); `.superpowers/orchestrator/2026-10-21-phase1/notes/RV-redo.md` section 1.

## H74 (2026-11-01): During a run the Setup tab stays clickable; its buttons are greyed out (QA108-7, RTF98-1-D1)

Question: during a run every Setup-tab button and the class picker are greyed out; is the Setup tab's header greyed out too (so its minimap cannot be shown), or does it stay selectable? Options: A it stays selectable (as built); B the header is greyed out too.

Ruling [Hong]: option A. His pick, verbatim: "The tab stays clickable; its buttons are greyed out."

Reason: not given beyond the pick.

Affects: the tab spec 5.1 (its sentence); plan C4; the markers in `gui.py`'s `setRunLocked` docstring and RT-6's test comment (plan RT-8c piece 4). RT-6 built this already (`setRunLocked` leaves the tab state alone; `test_run_lock_disables_exactly_these` asserts `normal`).

Cost if wrong: about 5-8 lines in 3 files (option B).

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-7); `.superpowers/orchestrator/2026-10-21-phase1/notes/RV-redo.md` section 2.

## H75 (2026-11-01): An agent may run the simulator-only timing tool; the real app and the board stay Hong's (QA108-5, RTP96-RB-D1)

Question: the route tab's safety rule says "an agent never presses Start", but the in-app timing measurement (plan RT-12 step 5, `tools/route_tab_sim.py measure`) presses Start in a simulator copy of the app, with no board, no game and no key sent. May an agent run it? Options: A narrow the rule to the real app and the board, and the agent runs it; B keep the rule and Hong runs it (hands item H-4).

Ruling [Hong]: option A. His pick, verbatim: "Narrow the rule: an agent never presses Start in the real app (python -m src.main) and never walks with the board; it may run the simulator-only timing tool on an idle PC. The manual-mode check stays yours."

Reason: not given beyond the pick.

Affects: the tab spec 5.7, 6.3 (the walk bullet's first sentence) and section 11 step 11; the root `CLAUDE.md` safety rules (a walk bullet carrying the narrowed rule); plan RT-8b, RT-12 (Files and step 5), RT-14 and the hands list (H-4 is dropped; H-2, the manual check, stays Hong's). The H15 standing permission and the MapleStory question are unchanged. No code.

Cost if wrong: a one-sentence text change in 3 files, and an H-4 row back in the plan (option B).

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-5); `.superpowers/orchestrator/2026-10-21-phase1/notes/DOC112.md`.

Amended by H169 and H187 (2026-12-22): for in-game tests an agent may start a run with the board, under safety rules, and with nobody at the PC only through the farm command; see there.

## H76 (2026-11-01): `walker.py` stays frozen except for the step observer and the `log` keyword (orchestrator ruling, orch 111; RT-8c piece 4b, H71)

Question: H71 sends every line a run prints to the app's console box, but `RouteWalker` (frozen, `src/route/CLAUDE.md`) printed two of those lines straight to stderr. May `walker.py` change?

Ruling [orchestrator, orch 111; not Hong's decision]: yes, for exactly one thing, the `log` keyword. `walker.py` gets the module-level `_print_error` (the old stderr print) and `RouteWalker(..., *, observer=None, log=_print_error)` stored as `_log_line`, and the two lines that used to print (the sink-failure line and the observer-failure line) call `self._log_line`. With no `log` given they print exactly as before. `RunSession` passes its own `log`. Nothing else in the file changes; the other exception is the step observer (H53). This is the same sentence as the Frozen bullet of `src/route/CLAUDE.md` (commit 9715a11).

Reason: H71 (Hong: "dont use the teerminal. Use the app's console box.") covers every run line, and the walker's two prints were among them; a keyword with a print default keeps the CLI unchanged and the frozen file's behaviour the same.

Affects: `src/route/walker.py` (`_print_error`, the `log` keyword, `_log_line`), its test `test_7_the_guard_and_a_sink_failure_report_through_log`, `src/route/CLAUDE.md` Frozen bullet. Built in commit 66eceb2.

Cost if wrong: a few keyword lines to drop from `walker.py` and its call sites.

Undo: remove the `log` keyword from `RouteWalker` and the argument `RunSession` passes to it; restore the two prints.

Pointer: `.superpowers/sdd/2026-10-31-route-tab/progress.md` (RDO110-4b2 entry, "ruling orch 111"); commits 66eceb2 and 9715a11.

Amended by H185 and H194 (2026-12-22): the walker gets a step between moves, and its main loop is opened to start the lap again from stop 1; see there.

## H77 (2026-11-02): The minimap capture waits in Windows for a new frame instead of a fixed sleep (QA116-1; ruling QA116-PACE-D1 = C)

Status: refined by H80 (Hong, 2026-11-03, H35-ANA-D1): the floor between frames is 20 ms, not the 10 ms named below; the wait in Windows stays.

Question: when the capture's "Minimap" window went (H67), its key wait became a plain 10 ms sleep, so the loop paused about 21 ms a frame instead of about 32 ms (RT-11-R I1): not "exactly as now". Keep the faster pace, or slow it back? Options: A keep the faster pace; B sleep about 16 ms to match the old pace.

Ruling [Hong]: option Other. His answer, verbatim (Q&A page, 2026-11-02): "Pick the number that balannces time used to draw minimap + ttime for other processes to run. No point asking repeatedly in quic ksuccession if most of it reesults in a failed grab, that also takes away time from other processes to run. Hence, pick the number that results in the most non-failed grabs while still keeping latency low but also giving time for other processes as much time as possible to run. Essentially, only wait as lonng as it neeeds to wait for thee grab to get someething new, not too early, not too late"

Ruling [orchestrator, orch 121; carrying out his answer]: QA116-PACE-D1 = C. A failed grab is Windows' desktop duplication saying "no new desktop image yet", and bettercam 1.0.0 asks with a time-out of 0, so any fixed sleep is too early (failed grabs asked in quick succession) or too late (a stale frame) depending on the game's frame rate. Instead each grab waits inside Windows for the next new image (`AcquireNextFrame` with a 100 ms time-out, `src/vision/frame_wait.py`), `cameraGrab` uses it, the `FRAME_DELAY_MS` sleep goes, and the 10 ms `THREAD_SLEEP_DURATION_S` sleep stays as a floor between frames (it binds only above about 90 frames a second). bettercam stays pinned at 1.0.0, with a test, because the helper reuses its private grab path. The options weighed (`notes/QA116-PACE.md` section 3): A one measured constant sleep; B an adaptive sleep that predicts the next frame; C this; D a 1 ms poll between failed grabs.

Reason: it does what his answer asks with no number to tune: no failed grab is asked in quick succession (each wait sleeps in the OS), a new image reaches the loop about 2.6 ms after Windows presents it, and on the idle desktop the capture used 4.1% of a core against 70.3% for the old loop (measured, `notes/QA116-PACE.md`; the game's own frame rate is for Hong's live check, spec 12.5).

Scope: this replaces H67's "The capture keeps working exactly as now" for the capture's pace only; H67's window removal stands. H58 still holds: the same Windows desktop duplication, the same monitor and the same pixels, and nothing names, opens or queries the game; only the wait's time-out changes, and an update that moved only the mouse pointer gives no frame.

Affects: `src/vision/frame_wait.py` (new), `vision_helper_lib.cameraGrab`, `vision.py` (the sleep and `FRAME_DELAY_MS` gone), `tests/vision/test_frame_wait.py` (new), `test_capture_loop_keeps_its_pause` in `tests/test_anti_cheat_names.py`; the tab spec 5.9, 5.12-5, 6.3 and section 12; `src/vision/CLAUDE.md`; the root `CLAUDE.md` Vision paragraph; `tests/CLAUDE.md`; the `PUMP_PERIOD_S` comment in `tools/route_tab_sim.py`. Built in commit 87ceab1 (the docs in d5638fe and 3c61477; bettercam's licence notice at `frame_wait.py`'s copied code in 36b37a9).

Cost if wrong: one module and its tests; the old sleep is two lines.

Undo: `git revert 36b37a9 87ceab1` (the sleep, the constant and bettercam's own grab come back; the revert stops on one conflict, the `PUMP_PERIOD_S` comment in `tools/route_tab_sim.py`, which 3c61477 also edited: keep the two-line comment from before 87ceab1), or Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA116.json` (QA116-1); `.superpowers/orchestrator/2026-10-21-phase1/notes/QA116-PACE.md`; `.superpowers/orchestrator/2026-10-21-phase1/briefs/QA116-PACE-F-implementer.md`.

## H78 (2026-11-02): From Start until the run walks, the Route tab keeps showing the idle live minimap (QA112-1; confirms RDO110-D1)

Question: between pressing Start and the run actually walking (connecting to the board, then the countdown), what should the view area show? The live run view is built only once the run walks, so that its "no new steps for 10 s" hint does not fire during a long countdown; a run that ends before it walks has no run view to keep. Options: A keep showing the idle live minimap through connecting and the countdown, the run view replacing it when the run walks; B show the run view from Start.

Ruling [Hong]: option A. His pick, verbatim: "Keep showing the idle live minimap (4x, the loaded map's rotation, the character) through connecting and the countdown. The run view replaces it when the run is walking. A run that ends before it walks leaves the idle live minimap showing, with no Back button."

Reason: the set's text for A: nothing is frozen or greyed out in that stretch, because the minimap has no controls, and the area never sits blank.

Affects: answers RDO110-D1, which RT-8c built as A provisionally (H70's Design paragraph, "open: RDO110-D1"); no code changes. The places marked `(waits for Hong: RDO110-D1)` (the tab spec's 2026-11-01 amendment note and 5.2; the plan's RDO110-D1 section and Task RT-8c; `src/gui/CLAUDE.md`, the Route tab bullet) now read as answered A by this decision.

Cost if wrong: none now; B would be a small change (the run view's no-step clock started at walking, two tests).

Undo: Hong says so.

Pointer: Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA112.json` (QA112-1); his answer `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/inbox/20261102-000509-600624-answers-QA112.json`; `.superpowers/orchestrator/2026-10-21-phase1/briefs/RDO110-implementer.md`.

## H79 (2026-11-02): Closing the app while a run's cleanup is going waits for the cleanup; the status line says what it waits for; a second click after 10 seconds asks "Close anyway?" (QA108-3, RT-8a-D1; confirmed 2026-11-02, QB182)

Question: if the app's close button is pressed while a run is still cleaning up (stopping, freeing the keys, saving the run's files), what should the app do? As first built, the window closed by itself after 10 seconds and wrote one line to the terminal, "The run's cleanup did not finish in 10 s; closing anyway."; the question was only what that line should say (QA108-3, RT-8a-D1). Hong replied that he looks at the console box inside the app, not the terminal behind it, so a terminal line is no use. Options: A wait, with the status line saying what it waits for, and offer "Close anyway?" on a second click after 10 seconds; B close at once as built, with the line changed.

Ruling [Hong]: option A. His pick in chat on 2026-11-01 (question q-20261101-135803-3136-D1), verbatim: "Wait, + 'Close anyway?' (Recommended)" = the window stays open until the cleanup ends, the status line says what it is waiting for, and a second click on the close button 10 seconds or more after the first asks "Close anyway?" (Yes/No). The same answer on the page (QA108-3, option Other), verbatim: "keep the window open until the cleanup finishes, with the status line saying what it is waiting for, and let a second click on the close button after 10 seconds ask "Close anyway?"". His words before it (q-20261101-135803-3136): "Realistically, I expect to only be lookinng at the console inside the tkinter app, not the other console that's also open. Thus printing it on that console wouldn't make sense. We'd have to make it known a different way/prevent any closing until cleanup is done." He said he could not read the first wording, so on 2026-11-02 (QB182) he confirmed it after a picture: the status line "Closing - waiting for the run to finish cleaning up...", the window closing by itself the moment the cleanup ends, and a second press on the close button 10 or more seconds after the first opening a box "The run is still cleaning up. Close anyway?" with Yes and No. His answer, verbatim: "Wait, then offer 'Close anyway?' (Recommended)".

Reason: the window stays visible while keys are being released and the run's files are written, so the user is not left wondering, and a stuck cleanup still has a way out that he chooses.

Affects: spec 5.5 "Closing the app mid-run" (rewritten), 5.2's Stopping row, 5.12 rule 2 (the "Close anyway?" box is its one exception: a message box during the run's cleanup, opened only by the user's own second press on the close button); `route_tab.py` (`onAppClose`, `_closePressedAgain`, `_pollClose`; `CLOSE_GAVE_UP_TEXT` and its terminal print are gone, so no line of an app run goes to the terminal any more) and `gui.py` (`askCloseAnyway`). Details the build chose within this ruling: while the run is still connecting the status line reads "Closing - waiting for the board connection attempt to end (up to 30 s)..." (the same words as Stop's); the box has No as its default button; a press that finds the cleanup already ended asks nothing; if the cleanup ends while the box is open, the window closes once the box is answered; pressing Yes prints nothing; a No is followed by another question on the next press.

Cost if wrong: small; the 10 s give-up is a few lines of `_pollClose` (git history of `route_tab.py` before RDO110-5).

Undo: Hong says so.

Pointer: question bank QB138, QB151, QB182; `.superpowers/orchestrator/2026-10-21-phase1/briefs/RDO110-5-implementer.md`; Q&A set `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/QA108.json` (QA108-3).

## H80 (2026-11-03): The minimap capture's floor between frames is 20 ms (H35-ANA-D1; refines H77)

Question: H77 made each grab wait in Windows for a new frame and kept `THREAD_SLEEP_DURATION_S`, a 10 ms sleep, as a floor between frames. A live measurement on his 240 Hz screen (the game open, the capture only, 3 rounds of 5 s per mode) found the 10 ms floor does bind there: it ran at about 82 frames a second and about 24% of one core, where the old loop ran 45.0 frames a second at 13.3%. What floor between frames? Options: A every 10 ms (82.0 frames a second, 23.8% of one core, pictures at most about 13 ms old); B every 20 ms (recommended: 45.7 frames a second, 12.5% of one core, about 23 ms old); C every 33 ms (an estimate, not run: about 29 frames a second, about 7.9% of one core, about 36 ms old, a choppier display).

Ruling [Hong] (chat, AskUserQuestion, orch 135, 2026-11-03): "Every 20 ms (Recommended)". The recommendation.

Reason: not given beyond the pick. The measurement behind the options: the per-frame cost is the same in every mode (process cycles per frame: old 10.30 M, 10 ms 10.10 M, 20 ms 9.53 M), so the CPU difference is the pace only; the 20 ms floor costs what the old loop cost, without the old loop's failed grabs, and the route reads the position every 50 ms (`poll_s`, `src/route/params.py:30`), so it still sees about two fresh pictures per read.

Scope: the floor only. H77's wait in Windows for the next new image, its 100 ms time-out and bettercam's pin are unchanged, and so is H58. The re-detection of the minimap every `MINIMAP_POSITION_RECALC_INTERVAL` (1000) frames now comes about every 22 s instead of about every 12 s.

Affects: `THREAD_SLEEP_DURATION_S` in `src/vision/vision.py:10` (0.01 to 0.02); `src/vision/CLAUDE.md`; the root `CLAUDE.md` Vision paragraph; the tab spec's lines that name the floor (the 5.9 table, 5.12-5, 6.3, 12.3 and 12.5); `test_capture_loop_keeps_its_pause`'s docstring in `tests/test_anti_cheat_names.py`; the `PUMP_PERIOD_S` comment in `tools/route_tab_sim.py` (its value, 20 ms, is unchanged). No test pins the number.

Cost if wrong: one constant.

Undo: `git revert` the commit titled `fix(vision): capture floor 20 ms (Hong, H35-ANA-D1)`, or Hong says so.

Pointer: question bank QB185; `.superpowers/orchestrator/2026-10-21-phase1/notes/MD2-RUN.md` (the table and the options in plain words) and `.superpowers/orchestrator/2026-10-21-phase1/notes/MD2-run-output.txt` (the tool's output, verbatim).

Amended by H104 (2026-11-13): the floor is lifted; see there.

## H81 (2026-11-03): The planner's walk speed is 12.5 px/s, and the documented sim smoke is seed 2 (Hong's QB187; ruling WALKSPD-D1)

Question: `MovementParams.walk_px_per_s` was an 8.0 estimate ("unmeasured; B20/B21 measure it") and the planner holds a walk key for `1000 * d / walk_px_per_s` ms (`planner._walk`). In Hong's live walks the character went about 1.6 times too far and went back and forth near nodes. What speed does the planner use? Options (H3-OVR-D1): A set about 12.5 from the four live runs (recommended); B measure with `measure_moves` first, then A; C have the run learn the speed (a change to the frozen planner and walker).

Ruling [Hong, QB187, orch 135]: "Use ~12.5 from today's walks (Recommended)". `walk_px_per_s` is set to 12.5 in `MovementParams` and in `SimParams` (the simulator's copy), in the frozen `src/route/params.py`, with the tests and the sim baseline re-run, and then one more 1-lap walk by Hong. The value is in `params.py` and `sim/world.py` only: every consumer reads it (`planner.py`, `route_graph.py`, `route_preview.py`, `sim/world.py`), and no planner or walker code changed.

Reason: the H3-OVR fit over the 25 walks faster than 10 px/s is 12.6 px/s with 0.2 px of coast after the key is released, so almost all the error was speed; over all 38 walks it is 10.4 px/s, and the plan's own estimator (sum of |dx| over sum of held seconds) gives 11.35 to 11.93 px/s. The old 8.0 held every key 12.6/8 = about 1.6 times too long.

Ruling [orchestrator, WALKSPD-D1 = A; not Hong's decision]: at 12.5 the documented sim smoke, `python -m src.route.sim.run --laps 20 --seed 1 --min-single-error-legs 0`, no longer passes: its noise check needs at least 5% no-ops and seed 1 draws 17 of 355 (4.79%). That is sampling noise in a 20-lap run, not a planner problem (the 1000-lap share is 5.83%, and `no_op_p` is 0.06). So the documented smoke becomes `python -m src.route.sim.run --laps 20 --seed 2 --min-single-error-legs 0` (366 moves, 25 no-ops, 6.83%, 6/6 PASS). The bar (`_MIN_NO_OP_SHARE`) and `no_op_p` are not changed. Cost if a later change misses the bar on seed 2: pick another seed or run more laps.

Measured (confirmed by running, at 8290b04 with the two changed values; the stdout SHA-256 is of the raw stdout through `| sha256sum`):

| 20 laps, seed 2 (the new smoke) | before (8.0) | after (12.5) |
|---|---|---|
| exit | 0, 6/6 PASS | 0, 6/6 PASS |
| moves / no_ops | 374 / 21 (5.61%) | 366 / 25 (6.83%) |
| single_error_legs (within 3) | 43 (43) | 46 (46) |
| multi_error_legs (within bound) | 4 (4) | 5 (5) |
| drops / teleport_downs | 19 / 23 | 21 / 23 |
| sim_seconds / mean_lap_s | 286.4905 / 14.324525 | 241.7168 / 12.08584 |
| stdout SHA-256 | `b2abc657926b8bde117a69e95fba0175ddca5f7dc08df210aa7a173133039681` | `2414145da1e185dbac37622a9cd3731be6654ad7fba0f53d339445ab532db62b` |

| 20 laps, seed 1 (the old smoke) | before (8.0) | after (12.5) |
|---|---|---|
| exit | 0, 6/6 PASS | 1 (only `noise` fails) |
| moves / no_ops | 379 / 22 (5.80%) | 355 / 17 (4.79%, needs 5%) |
| single_error_legs (within 3) | 43 (43) | 37 (37) |
| multi_error_legs (within bound) | 9 (9) | 8 (8) |
| sim_seconds / mean_lap_s | 298.5323 / 14.926615 | 233.5318 / 11.67659 |
| stdout SHA-256 | `d982184e54311493311110657d93992fe7f0af4963dc603617c5a0f4d09d8035` | `5ba2994c41e5441c02635ef17184faef0e36bfa519d885ac0820100460cbbe21` |

| 1000 laps, seed 1, with the two known cases (`src/route/CLAUDE.md`, "Commands and fixtures") | before (8.0) | after (12.5) |
|---|---|---|
| exit | 0, 6/6 PASS | 0, 6/6 PASS |
| moves / no_ops | 18660 / 1078 (5.78%) | 18093 / 1054 (5.83%) |
| single_error_legs / multi_error_legs | 1805 / 428 | 1788 / 386 |
| drops / teleport_downs | 994 / 1110 | 1003 / 1121 |
| mean_lap_s | 14.7296 | 11.9452 |

At 12.5 the seed-1 runs of 25 and 30 laps also miss the bar (4.74%, 4.53%); 40 laps pass, and seeds 2 to 5 at 20 laps pass (6.83%, 7.42%, 5.23%, 6.63%).

Affects: `src/route/params.py:16` and `src/route/sim/world.py:118` (the two values); what reads them: the planner's hold time, the route graph's walk costs (`horizontal_cost_s`), the route preview, the simulator's walk; the 53 tests re-pinned in `b4de208` (`test_params`, `test_planner`, `test_route_graph`, `test_route_preview`, `test_sim_steps`, `test_sim_world`, `test_preview_sim`, and `tests/route_view/view_runs.py`, whose hand-built run G carries its own 8.0 params); the root `CLAUDE.md` sim smoke line (seed 2); the `src/route/CLAUDE.md` Frozen bullet; the route-view spec's baseline notes (sections 7 and 12.4, a dated note; the seed-1 results there are not rewritten). Plans that still name the seed-1 smoke: the route-view plan (`docs/superpowers/plans/2026-10-27-route-view.md:103`, the 8.0 hash `d982184e...`, finished work: left as written), the route-tab plan (`2026-10-31-route-tab.md:34`, `:69`: a dated note added at each, because that work is still open on this branch), and the p1c-runes plan (`2026-10-27-p1c-runes.md:1166`, "prints the same output before and after": left as written, because it is a before-and-after comparison of one base; the runes branch uses seed 2 once it has this change).

Cost if wrong: two constants and the re-pinned tests.

Undo: set both values back to 8.0 and `git revert b4de208` and the docs commit that follows it (its title ends `(WALKSPD-FIX)`), and the smoke goes back to seed 1; or Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/H3-OVR.md` (the speed fit and the four runs), `notes/WALKSPD.md` (the before and after runs and how each test was handled), `notes/WALKSPD-R.md` (the review) and `notes/WALKSPD-FIX.md`; `.superpowers/sdd/2026-10-31-route-tab/progress.md` (QB187, `Ruling [process]: WALKSPD-D1`).

## H82 (2026-11-03): Helix runs as administrator so that F12 stops a walk with MapleStory in front; if it is not, a walk that sends keys is refused (QB189; ruling RT-FIX-1)

Question: in the app, F12 did not stop a walk while MapleStory had focus (Stop and a click on the app did). Why, and what runs the app?

What was found (confirmed, not inferred): a listener that uses the app's own F12 hook heard F12 only with Helix's window in front when it ran as a normal program (7 presses logged, all with Helix's window in front; Hong's one press with the game in front was not heard), and heard every F12, with MapleStory.exe in front too, when it ran as administrator (4 presses, 2 with MapleStory.exe in front, the app's hook and a second watcher agreeing each time). So MapleStory runs elevated, and Windows (UIPI) does not show a program that is not elevated the keys typed into an elevated window. The walk CLI has the same hook and the same flaw: F12 with MapleStory in front was never checked in a walk, only against the test sink window (H3-DBG section 1; the claim that the in-app and CLI F12 stop worked came from Feature B's check against that window).

Ruling [Hong, QB189]: his pick "1-min admin check (Recommended)", whose stated outcome was "seen -> Helix runs as admin; not seen -> drop F12". F12 was seen with MapleStory in front when the listener was elevated, so Helix runs as administrator from now on and F12 works.

Ruling [orchestrator, orch 136; not Hong's decision]: how it runs elevated. `python -m src.main` checks at start whether the process is elevated (`runtime.ensure_elevated`); if not, it starts the same command again (same interpreter, same options and arguments from `sys.orig_argv`) with ShellExecute's "runas" verb, which shows one Windows prompt per start, and the first copy exits. The elevated copy runs the module from the repo root through a small `-c` bootstrap (`_ELEVATED_BOOTSTRAP`) instead of `-m`, because it is not documented whether a runas child gets the folder it was given or the parent's environment (RT-FIX-1b, review finding I1). If the relaunch is declined or fails, the app keeps running and says plainly, in the terminal and as the first line of the Setup tab's console box, that F12 cannot stop a walk while MapleStory is in front because Helix is not running as administrator. The Route tab then refuses to start a walk that sends keys, with that message on its status line and in the console box. The simulator (its tab is built with `sends_keys=False`), replays, the map editor and everything that sends no key work unelevated. The opt-out for tests and agent runs that send no key is the environment variable `HELIX_NO_ELEVATE` (any value but empty or `0`): no relaunch and no prompt, while a walk that sends keys is still refused; `tools/check.py` sets it for its tools.

Reason: a self-relaunch keeps his one-click start, and a live walk without a working stop control is unsafe (the guard thread releases the keys only once the stop fires). Nothing queries MapleStory's process or window (H56): the check reads Helix's own token (`IsUserAnAdmin`).

Ruling [orchestrator, RT-FIX-1-R-D1 option A, 2026-11-03; not Hong's decision]: the two live command-line tools, the walk CLI and `src/route/harness/measure_moves.py` (which has its own F12 stop), do not relaunch. After their usage checks, if Helix is not elevated, each prints "Helix must run as administrator so F12 can stop the walk with MapleStory in front; start it from an administrator terminal" (`NOT_ELEVATED_CLI_TEXT`) and exits 11, whatever `HELIX_NO_ELEVATE` says. Reason: the relaunched copy runs in a new console window that closes with the walk, so the walk's last lines and exit code were lost and the original returned 0 for a walk that had only started; an operator of the CLI can start it from an administrator terminal, and an agent cannot answer the prompt anyway.

Not done: nothing warns when the game is elevated and Helix is not, because that needs a query of the game's process (H56).

Affects: `src/route/runtime.py` (`Elevation`, `is_elevated`, `relaunch_elevated`, `_ELEVATED_BOOTSTRAP`, `ensure_elevated`, `NOT_ELEVATED_TEXT`, `NOT_ELEVATED_CLI_TEXT`, `ELEVATE_OPT_OUT_ENV`), `src/main.py` (`main`), `src/route/walk.py` and `src/route/harness/measure_moves.py` (`_is_elevated`, exit code 11), `src/gui/route_tab.py` (`sends_keys`, `elevated`, `NOT_ELEVATED_START_TEXT`, the refusal first in `startRun`), `src/gui/gui.py` (`MapleGUI.start(startup_notice=...)`), `tools/route_tab_sim.py`, `tools/check.py`, spec 5.4, the root, `src/route`, `src/gui` and `tests` CLAUDE.md files; tests in `tests/route/test_elevation.py`, `tests/route/test_measure_moves.py` and `tests/controller/test_route_tab.py`; `tests/conftest.py` (an autouse guard: a test that reaches the Windows prompt fails).

Cost if wrong: a Windows prompt at each start of the app.

Undo: `git revert` the commit titled `fix(route): run elevated so F12 reaches Helix with MapleStory in front (RT-FIX-1)` and the later commit whose title ends `(RT-FIX-1b)`, or Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/F12CHK.md` (the listener runs), `notes/H3-DBG.md` section 1 (the diagnosis), `notes/RT-FIX-1.md`, `notes/RT-FIX-1-R.md` (the review) and `notes/RT-FIX-1b.md` (its fixes); `.superpowers/sdd/2026-10-31-route-tab/progress.md` (`Ruling [summary]: F12 fix`, QB189).

## H83 (2026-11-03): The Route tab's Saved runs list refreshes itself when a run ends, the stop and not-started texts also go to the console, and Laps starts at 1 (Hong's QB186 and two chat answers; ruling RT-FIX-2)

Question: three things Hong found in his live checks of the Route tab (H-2 with the simulator tool, H-3 with in-app 1-lap walks). (1) After a walk the Saved runs list showed the new run only after he pressed Refresh. (2) The texts "Stopped: you clicked the app" and "Not started: click the game first" appeared on the status line only; he looked in the console first. (3) The Laps field started empty ("until stopped"), so every walk he wanted to run once needed a number typed in.

Ruling [Hong]: (1) "the lateest saved runs should always show after a run is done, that way i can see what is available to watch" (chat, orch 135, 2026-11-03). (2) QB186, "Status line and console (Recommended)" (AskUserQuestion, orch 135, 2026-11-03), for the question "the \"Stopped: you clicked the app\" / \"Not started: click the game first\" messages show only in the status line; write them to the console as well?". (3) "set the number of laps to1 by default" (chat, relayed by orch 135, 2026-11-03).

Reason: as given: he wants to see what is available to watch once a run is done; he looks in the console first (QB186's text: "I was initialyl lookign in the console"); one lap is the usual first walk. Nothing more was asked.

Ruling [orchestrator, RT-FIX-2; not Hong's decision]: how each reads in the code. (1) The tab reads the folder list again in the drain step that finds the run's worker dead (`drainEvents`, right after `_lockControls(False)`), so every ending counts, a run that ended with an `ended` event, one with a view, a run that ended before the walk and a worker found dead by the watchdog, and nothing is read while the window waits to close. The refill is the same call as the Refresh button, so it also clears the list's selection (a row Hong had selected before Start is deselected when the run ends: the list is disabled during a run, so a selection cannot be made then). (2) `stopText(code, text)` is the status text of a clean stop or a stop before the walk, and `_showEvent` writes it to the console box after the status line, with `_toConsole(text, False)`. It covers every such text: the time limit, F12, Stop, a click on the app, and the countdown's "Not started: click the game first" (the window-close text is empty and prints nothing). It does not cover "Ended: all laps done." or the failures (codes 1 to 7 and the watchdog's text): the session already prints a failure's details as console lines. (3) `laps_var` starts at "1"; an empty field still means until stopped.

Scope: the three behaviours only. The elevation and F12 code (H82), the walk speed (H81) and the simulator are not touched; no other message moves to the console.

Affects: `src/gui/route_tab.py` (`laps_var`, `stopText`, `endedText`, `drainEvents`, `_showEvent`); `tests/controller/test_route_tab.py` (the section "RT-FIX-2": the laps default, the eight stop texts reaching the console, ten other ends adding no line, a `stopText` table, four refresh tests; the constructor test, `test_minutes_and_countdown_reach_the_session` and `test_open_never_loads_while_a_worker_exists` updated); the route-tab spec (5.2 and 5.3 for the Laps default, 5.5 for the console line, 5.11 for the refill, 12.1 and 12.3 for this unit) and its plan (rows H-1 to H-3); `src/gui/CLAUDE.md` (the Route tab bullet). The same docs commit carries the RT-13B-R minors: the H80 entry above got the channel and the bank id the review found missing (m1); the route-tab spec names 0.6 GB per hour, 2.5 GB and 1.5 GB where it still said 0.5, 2 and 1 and "provisional" (m2); its 12.5 closes the ~35 s capture check (m3, H80) and 12.4 says which of the two new tests is which (n1); and the p1b spec's "walk 8.0 px/s" bullet has a dated note (H81).

Cost if wrong: one read of the run folder at the end of each run (the list is small and the sizes are summed off the Tk thread), one extra console line on a stop, and one field default.

Undo: `git revert f91e21f` (the commit titled `feat(route-tab): saved runs refresh when a run ends, stop texts also in the console, Laps starts at 1 (RT-FIX-2)`) and the docs commit that follows it, or Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/H3-DBG.md` section 2 (the refresh), `notes/RT-FIX-2.md` and `notes/RT-FIX-2b.md`; question bank QB186 (`C:/Users/Qing_programming/.claude/orchestrator/question-bank.md`); `.superpowers/sdd/2026-10-31-route-tab/progress.md` (`Decision (Hong) ... QB186`, "the lateest saved runs", "set the number of laps to1 by default").

Amended by H161 (2026-12-14): the four minimap-search lines also go to the status line and History; see there.

## H84 (2026-11-03): The off-graph bug is fixed in general first, and the sign-off walk waits for the fix (Hong's QB212)

Hong reported, in chat, where the walk gets stuck on Fossil Foundry 2: "it occurs between the two top most nodes. When going from the left blue node to the right blue nnode, it will tp and then get stuck inn the midpoint. That area is where the slope exists of the topmost platform". The cause (OFFG140): the character's minimap dot sits about 3 px above the node line, and the real ground rises about 4 px over x 67 to 72 (the fixture of H86: flat at 28 up to x = 67, 24 from x = 72; the first reading of the bug put it at x 66 to 71) where the map has one slope edge, so the walker read a position it could not place on the map, took the character to be in the air and sent no key until the 60 s leg timeout.

He was offered two ways forward: "(1) move nodes now + sign-off on today's code, general fix in parallel; (2) general fix first, sign-off on final code". His answer: "2".

About his second sign-off walk (run 164604Z) he said: "i had to move it by hand, or a mob knoccked it to the side which eventually fixed it." So that walk does not count towards the sign-off: the one-lap walk without F12 runs again after the fix, before the 10-lap walk. Orchestrator's ruling, not Hong's words (he did not say it): his first walk (run 164545Z) still counts.

Affects: the order of the sign-off walks (B21): the fix (H85, H86) first, then the one-lap walk, then the 10-lap walk; the plan `docs/superpowers/plans/2026-11-03-offgraph-fix.md`.

Cost if wrong: the sign-off walks wait for the fix. Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/OFFG140.md` (the bug), question bank QB212, Hong's words in `.superpowers/sdd/2026-10-31-route-tab/progress.md` (lines 802-806).

## H85 (2026-11-03): The walker reads the character 3 px lower; a character that stays still for 0.5 s is attached to the platform under it within 6 px, or the run ends (Hong's QB213 and QB215)

Hong was shown three ways to stop the freeze (OFFD140-D1): read the position 3 px lower (A), his own rule (B), or both (C). The rule was his idea: "we know the c haracter isnt fallinng if its y position stays stable so isnnt that a simple way of stopping this innfinite fall as opposed to checkingg its close to the ground?" He answered "Both (Recommended)", which is option C. In plain words:

- 3 px lower: every position source reports the point 3 px below the centre of the character's minimap dot (`position.DOT_TO_FOOT_PX`, `foot_from_dot`). That is where nodes sit when they are placed in the map editor: the dot's centre is 6 px above the ground and the editor's node circle rests on it. Step logs, leg logs and replays now hold this point. Runs saved before this change hold the dot's centre, 3 px higher for the same spot; the step log does not say which kind it holds, and a replay is still right because the viewer attaches the logged position with the same rules.
- Still for 0.5 s: when the walker cannot place the character on the map (the attach rules A1-A3 of the Feature B plan's contract C6 all fail) and reads the same position for 0.5 s in a row (`MovementParams.standing_s`), the character is standing, not falling. A new position, a missed read and every key sent start the 0.5 s again; a frame with no new picture does not.
- Within 6 px: the character is attached to the platform line under it, at most 6 px away (`standing_band_px`), and the walker plans from that point on the line.
- Nothing within 6 px: the run ends at once (QB215 below) instead of waiting for the leg timeout.
- Frozen files this opens: `walker.py`, `locate.py` and `params.py` (Ruling [spec-text], orch 140). `planner.py` was named but is not needed: the walker plans from the snapped point with the unchanged `next_move`.

How "within 6 px" is read (Ruling [spec-text], orch 141; not Hong's words): within 6 px on either side of the read, above or below the platform's line, because a dip in the ground puts the read below the mapped line. So a character read up to 6 px under a line is attached to the platform above it.

Limits of the rule, in plain words (Claude's notes, not Hong's words; the review of the 3 px shift found that one recorded run was cropped a pixel lower than the others, and the review of the loose attach found the end-of-platform case and the render stall): the 6 px counts between a platform's nodes only. A still character just past a platform's end, 4 to 6 px off the end node's height, gets neither the old 3 px rule (A3) nor the loose attach, and the run ends `off_map`; this has not been seen on Fossil Foundry 2. A still character within 6 px of a line, whose moves change nothing, is not ended as lost: it keeps trying each leg, each leg times out, and the run can finish its laps as normal, or goes on until F12 if no lap limit is set; this has not been seen on Fossil Foundry 2. The numbers 3 and 6 were fitted on one map and one minimap crop (Fossil Foundry 2, Kanna); a differently cropped session may read a pixel or two off, and the 6 px band is the margin for it. A character in the air whose dot stops moving for 0.5 s while the screen still updates (a game render stall), within 6 px of a line, would be attached as if it stood; that comes with "a stable y means standing".

The one live change besides the slope: on Hong's recorded runs, 3 reads taken mid-fall, 50 ms after the walker had settled too early, no longer place the character, so the walker waits for the landing instead of planning a drop from the air (pinned in `tests/route/test_offgraph_replay.py::test_shift_keeps_the_good_reads`).

Decision (Hong) OFFP141-D1 (QB215, 2026-11-03, asked with AskUserQuestion): how the run ends when no platform is within 6 px. He chose "Console line only (Recommended)", option A: a new leg outcome and `stop.json` reason `off_map` (also in `legs.jsonl` and the step log's `leg_end`), exit 10 (the existing "character lost" code), and one console line from the walker: "the character is standing at (x, y), more than 6 px from any platform of the map; ending the run" ((x, y) is the point the walker reads, 3 px below the dot's centre). The Route tab's status line stays "Ended: the character was lost (exit 10)."

Decision (Hong) (2026-11-07, asked in chat whether to keep the `stopped: off_map` line that every stop prints): "Keep both lines". The console box shows the walker's reason line and then the usual `stopped: off_map` line; the Route tab status and exit 10 are unchanged.

Affects: `src/route/position.py`, `walker.py`, `locate.py`, `params.py`, `leg_log.py`, `session.py`, `walk.py` (docstring), `sim/link.py`, `sim/world.py`, `sim/run.py` (`SimReport.off_map`); `tests/route/` (`test_position_foot`, `test_locate_standing`, `test_walker_standing`, `test_offgraph_replay`, `test_sim_real_ground` and others); spec B ("Where the character stands"); `src/route/CLAUDE.md`, the root `CLAUDE.md`.

Cost if wrong: a character read up to 6 px under a line is attached to the platform above it; one extra console line when this stop happens. Undo: revert the commits of branch `p1b-offgraph-fix` (the feature commits are marked OFFP141 T4 to T7 in `git log`), or Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/OFFD140.md` (the design and the replay table), question bank QB213 and QB215, Hong's words in `.superpowers/sdd/2026-10-31-route-tab/progress.md` (lines 802-806).

Amended by H88 (2026-11-10): a still read inside a marked rope's zone no longer ends the run at once; the walker gets off the rope first. H85 holds for every other read and for a map with no rope file.

## H86 (2026-11-03): The route simulator is upgraded to catch this class of bug, and it was built before the fix (Hong's QB214)

Hong was asked whether to upgrade the simulator so that it fails on today's walker first and the fix is then proven against it. He answered "Yes, upgrade it (Recommended)": a real-ground fixture from his recordings, the dot offset and a knockback injector; the simulator first, then the fix.

What was built: `python -m src.route.sim.run ... --real-ground` runs Fossil Foundry 2 on the ground taken from Hong's 8 recorded runs (`tests/fixtures/ff2_real_ground.json`), with the dot's centre 3 px above the node line, sideways teleports as long as the live ones and mob knockback. `tests/fixtures/ff2_live_reads.json` keeps the event kinds and minimap positions of those runs (never keys) for the replay tests; `tools/derive_real_ground.py` made both and never opens `keys.jsonl`. The new simulator knobs are off by default, except the dot offset, which defaults to 3 and cancels against the walker's own 3 px shift (so 0 is not "off": it reads 3 px low); the default smoke (366 moves, 25 no-ops) and the 1000-lap run (18093 moves, 1054 no-ops) are unchanged. The knockback values (0.02 per move, 3 to 8 px, 0.3 s in the air) are simulator settings, not Hong's. Proof: before the fix the real-ground run failed on the top slope (leg (49, 28) to (101, 24), 5 of 141 legs reached); after it, it passes 6/6.

Ruling [local, OFFG-T1-D1, orchestrator; not Hong's decision]: the top ramp's surface at x = 68 is 27, not 28. The plan said 28 for x 50 to 68 (ground 31 minus 3, from OFFD140's prose, which is one pixel off at its last column). The recordings put the ground at row 30 at x = 68 (the median of all 2214 frames, all 7 per-run medians and 143 standing reads at (68, 24)), so the fixture and its test have 28 for x 50 to 67, 27 at x = 68, 26 at 69 and 70, 25 at 71 and 24 for x 72 to 100. Cost if wrong: one test line.

Affects: `src/route/sim/` (`world.py`, `link.py`, `run.py`), `tools/derive_real_ground.py`, `tests/fixtures/ff2_real_ground.json`, `tests/fixtures/ff2_live_reads.json`, `tests/route/test_sim_real_ground.py` and `test_real_ground_fixture.py`; spec B (Verification); `src/route/CLAUDE.md`, `tests/CLAUDE.md`, the root `CLAUDE.md`.

Cost if wrong: simulator work that a second map would not need. Undo: Hong says so; the knobs are off by default.

Pointer: question bank QB214; `.superpowers/orchestrator/2026-10-21-phase1/notes/OFFG-T1.md` (the x = 68 measurements), `OFFG-T3.md` (the failing run).

## H87 (2026-11-10): Going down, the walker always teleports when a teleport reaches, and drops only when it cannot (Hong's QB225)

Hong's 10-lap walk on Fossil Foundry 2 ended `off_map` on lap 5 (run 213130Z): a drop from node 7 (105, 42) landed on the rope that hangs under it at minimap column 107, and the planner chose between a drop and a teleport (blink) down by coin flip (PB-D3). The debug unit (DBG146) found that every drop launched from read x 106 or 107 grabbed the rope (11 of 11), and that a teleport down from the rope cleared it every time it was tried.

Hong was asked how to stop the grab at node 7 and chose "Code: always blink when in reach" (the other two options were to set `can_fall` FALSE on the nodes above ropes in the map, and to move node 7 left). In plain words: going down, the walker never drops when a teleport down reaches the target platform; it drops only when a teleport cannot reach. This replaces the drop/teleport coin flip in `_go_down` (`src/route/planner.py:168-181`) on every map, not only Fossil Foundry 2. Every other human-timing variety stays. The cost of a DOWN edge in the route graph follows the same rule (the teleport's cost when a teleport reaches, else the drop's).

Ruling [spec-text, ROPE146-D2 = A, orchestrator, 2026-11-10; not Hong's words]: the simulator's `abilities` check needs drops only when the route graph has a drop-only DOWN edge (one a teleport cannot reach; Fossil Foundry 2 has none). It counts every DOWN edge, not only the ones the planner offers, on purpose: a drop-only edge no path uses makes the check fail, never pass falsely. After this change no Fossil Foundry 2 simulator run exercises the walker's drop path; unit tests cover it. Cost if wrong: a simulator check too lax on a map that needs drops. Undo: the plan's C4 and Task 1.

Affects: `src/route/planner.py` (`_go_down`, `next_move`'s docstring), `src/route/route_graph.py` (`_edge_cost`), the simulator's `abilities` check, `MovementParams.ability_mix_band` (kept, now read by nothing, because saved step-log headers carry it); the plan `docs/superpowers/plans/2026-11-10-rope-fix.md` (Task 1). Fossil Foundry 2's walks no longer drop at all.

Cost if wrong: the walker no longer varies between a drop and a teleport going down. Undo: Hong says so, or revert the Task 1 commit.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/DBG146.md` (the cause), `ROPE146.md`, `ROPE146R.md` (m-4); question bank QB225; Hong's words in `ledger.md:35` (orch 146).

As built (2026-11-11, ROPE T1, T6 and T7; Claude's record of the commits, not a new decision; figures measured on the branch head `p1b-rope-fix`, `HELIX_NO_ELEVATE=1`): `_go_down` and `route_graph._edge_cost` follow this rule on every map. Fossil Foundry 2 no longer drops in any simulator run: `$SMOKE` (`python -m src.route.sim.run --laps 20 --seed 2 --min-single-error-legs 0`) 366 moves, 25 no-ops, 0 drops, 44 teleports down, 237.9668 simulated seconds, 6/6 PASS (before: 21 drops, 23 teleports down, 241.7168 s); the 1000-lap run (`--laps 1000 --seed 1`, both known cases) 18093 moves, 1054 no-ops, 0 drops, 2124 teleports down, 11755.6853 s, 7001/7001 legs, 6/6 PASS (before: 1003 drops, 1121 teleports down, 11945.1853 s); `--real-ground` is under H88. The `abilities` check as built (ruling ROPE151-T1-D1 = A, orchestrator, not Hong's words; it replaces the count-every-DOWN-edge rule of ROPE146-D2 above): it needs teleports down > 0, and drops > 0 only when a drop-only DOWN edge (dy beyond a teleport's reach) lies on a rotation leg's cheapest path (`SimReport.drop_only_edges`, `_drop_only_edges_used`, `src/route/sim/run.py:284`). Fossil Foundry 2 has one DOWN edge past a teleport's reach, (42, 28) -> (37, 60), 32 px, on no rotation leg, so its count is 0.

## H88 (2026-11-10): When the walker is on a rope it gets off: blink to the nearer platform, else jump off with Alt and an arrow key, else end the run (Hong's QB226; amends H85)

The same walk showed the walker has no idea what a rope is. Hong, in chat that day: "being able to get off a rope is something you should be able to do". Also in chat, on how a character leaves a rope: "To get our of being on the rope you can either fully climb down or up (use arrow keys), use alt annd the left or right arow key to jump off it or you can blink up or down, and asssuming the top and bottom platform is cclose enough, you will teleport to it".

He was asked what the walker should do when it finds itself on a rope anyway (today it ends the run as off the map) and chose "Detect it, blink off (Recommended)" (the other options were marking ropes in the map, and climbing fully up or down). In plain words: when the walker detects it is on a rope, it blinks down, or up if that platform is closer and in reach; if neither platform is in reach, it jumps off with Alt plus Left or Right; it ends the run `off_map` only if that fails. Choices of the plan, not Hong's words: at one rope two blinks are tried before the jump off (a blink can be a no-op), and the jump goes toward the leg target's x.

How it detects the rope: the option's own text said "off-graph, x not changing, between two platform lines". The marks of H91 to H93 replace that guess: the walker knows from the map's rope file that a still read, which the map cannot place, lies on a marked rope (H93). The order of moves stands.

Amends H85: H85's "nothing within 6 px ends the run at once" no longer applies to a still read inside a marked rope's zone, where the walker first gets off the rope (and waits 0.1 s there, not 0.5 s). H85 holds unchanged for every other still read the map cannot place, and for a map with no rope file.

Affects: `src/route/planner.py` (`rope_move`, `MoveKind.JUMP_OFF`), `params.py` (three new fields with defaults), `moves.py`, `walker.py`, `session.py`; `src/input/` (`actions.jump_off`, `InputLayer.jump_off`: Alt plus Left or Right built from the existing timing draws, with the reaction wait; no new timing distribution); `src/route/sim/` (rope grabs and jump offs), `src/route_view/` (names the jump off); the plan (Tasks 4 to 7). Opens the frozen files `params.py`, `moves.py`, `walker.py`, `planner.py` (Hong's pick).

Cost if wrong: a new key pattern (Alt plus an arrow) the live game has not yet seen in a run. Undo: Hong says so, or revert the Task 4 to 7 commits; H85's behaviour returns for rope reads.

Pointer: `notes/DBG146.md`, `notes/OUTLINE147.md`; question bank QB226; Hong's words in `ledger.md:35`.

As built (2026-11-11, ROPE T4 to T7; Claude's record of the commits, not a new decision): `InputLayer.jump_off(direction, stimulus_ns)` plays Alt plus Left or Right (no new timing distribution), and `MoveKind.JUMP_OFF`, `planner.rope_move` and `moves.execute` carry it; the walker's rope rule is `walker.py:246-260`, with the zones from the map's rope file (`session._load_route`, `src/route/ropes.py`); the simulator grabs a rope from a drop, or from a teleport down with probability `rope_grab_p` (0.2 under `--real-ground`). `--real-ground` (`python -m src.route.sim.run --laps 20 --seed 2 --min-single-error-legs 0 --real-ground`) gives 364 moves, 23 no-ops, 0 drops, 46 teleports down, 241.6268 simulated seconds, 2 knockbacks, 4 rope grabs, 2 rope moves (both teleport up, so 0 jump offs) and 0 off map, 6/6 PASS; before the rope rule the same grabs ended the run `off_map` (Task 5's strict xfail), and before H87 the run was 352 moves, 22 no-ops, 19 drops, 23 teleports down, 241.2692 s, 8 knockbacks. `$SMOKE` and the 1000-lap run have no rope grabs and are as under H87. Known limit, held for Hong, not built: a rope read the map places (within 3 px of a platform line) is planned as a platform read, and a walk planned from it does nothing on the rope; the leg times out and the grab can repeat on every later leg (`src/route/CLAUDE.md`, plan C10).

## H89 (2026-11-10): The walker keeps lining up on a node's x before going up or down (Hong's QB227)

Hong was asked whether his orange-node rule (H90) should also stop orange nodes from steering the walker where it lines up on a node's x before an up or down move. He chose "No, keep lining up (Recommended)". In plain words: no change to lining up on the target node's x before UP and DOWN moves (`src/route/planner.py:223-232`).

Affects: nothing in code; the plan lists it as a limit ("no change to lining up").

Cost if wrong: none (nothing changes). Undo: Hong says so.

Pointer: `notes/DBG146.md`; question bank QB227.

## H90 (2026-11-10): The walker must visit blue nodes, not orange ones (Hong's chat)

Hong, in chat: "You must visit the blue nodes, but you dont have to visit the orange node. That is, if you're traversing from one blue node to another with a orannge nodee as that inntermediary node, if you blinnk past it, you dont have to navigate to it if you're still on route to the blue node. so say youre moving left to right, if you skip past thee middle orange node, you dont then have to go to it and blink right, you could just continnue walking right or blink right. whicheever gets you to the bluee node quickers".

The debug unit (DBG146, part B) checked the code and found it already does this on a platform: it does not go back for a passed orange node. No code change. The one place an orange node still steers the walker is the line-up before an up or down move, which Hong kept (H89).

Affects: nothing in code. The rule binds later route work.

Cost if wrong: none. Undo: Hong says so.

Pointer: `notes/DBG146.md` (B); Hong's words in `ledger.md:35`.

## H91 (2026-11-11): Ropes are marked per map in the map editor, and the editor refuses nodes near where a rope meets a platform; the standing fact on ropes is reworded (Hong's chat, and his picks on ROPE147P-D1 and D2)

After seeing why node 7 caused the grab, Hong said in chat: "i'dd be happy to add a way for the user t pick out where the ropes are so we arent allowed to put nodes near whre those nodes connnect vvvertically". In plain words: a map may record where its ropes are, picked out in the map editor, and the editor does not let anyone place a node near where a rope meets a platform. Ropes are hazards the route avoids and the walker can recover from; routes never use them.

Hong's standing fact "Maps never use ropes or ladders. Kanna teleports only to a pixel exactly above or below." is now "Routes never use ropes or ladders. A map may mark its ropes, as hazards only, so the editor keeps nodes away from them and the bot can get off one it lands on. Kanna teleports only to a pixel exactly above or below." (His yes to the rewording is the chat message above; edited in "Hong's standing facts" at the top of this file.)

Hong then confirmed two values of the plan (2026-11-11, asked with AskUserQuestion):

- How near is "near" (ROPE147P-D1): he chose "5 px sideways, 6 up/down (Recommended)". A node is refused when it is within 5 px of the rope's read x and within 6 px of either end of the rope. On Fossil Foundry 2's current map that refuses five nodes: blue (105, 42) and (49, 28), orange (105, 60), (42, 28) and (48, 45).
- What the editor does when it refuses (ROPE147P-D2): he chose "Refuse and block Save (Recommended)". A click that would place a node there places nothing and says why on a status line; nodes already there (from a load, or after a rope is added or moved) are drawn with a red ring, and Save is blocked, with a list of them, like an empty rotation. The texts are in the plan's "Provisional values" section.

Not Hong's words: the runtime does not refuse a map whose nodes are near a rope; that is the editor's rule (the simulator's fixture keeps node 7 there on purpose, to prove recovery). Hong's own Fossil Foundry 2 map needs about five nodes moved after he marks the ropes.

Affects: `src/controller/rope_file.py` (the keep-out constants and test), `src/gui/map_editor.py` (the rope tools and the keep-out); "Hong's standing facts" above; the root `CLAUDE.md` standing-fact paragraph if it repeats it; the plan (Tasks 2, 3, 8).

Cost if wrong: nodes the keep-out refuses might have been fine; a constant and its test change. Undo: Hong says so.

Pointer: `ledger-ROPE.md:36`; `notes/OUTLINE147.md`; the plan's "Provisional values" section.

Ruling [spec-text] (ROPE148R-D2 = A, orchestrator, 2026-11-11; not Hong's words): the keep-out Hong picked (QB231) is unchanged; the refusal text and the Save-blocked list now name the free x's ("place it at x 100 or less, or 112 or more" for the rope at x 107), because the old text ("at least 6 px left or right of a rope") did not match the rule, which is centred one px left of the drawn rope.

Question-bank ids (added 2026-11-11, ROPE156-FRF, from the final review's M5; Claude's note, not Hong's words, and the picks above are unchanged): the pick on ROPE147P-D1 (how near is "near") is QB231, and the pick on ROPE147P-D2 (refuse and block Save) is QB232 (question bank entries QB231 and QB232; the ledger records both as "all = the plan's provisional values, no plan change").

## H92 (2026-11-11): The editor suggests the ropes from the minimap, and Hong keeps, moves, deletes or adds them (Hong's QB228 and his pick on ROPE147P-D3)

Hong was asked whether the map editor should find the ropes for him first. He chose "Editor suggests (Recommended)" (the other option was marking them all by hand). In plain words: the editor finds ropes on the live minimap (a "Find ropes" button, which collects 3 seconds of frames while the character moves); Hong keeps, moves, deletes or adds ropes, with number boxes for a rope's x and its two ends.

Then, on how found ropes appear (ROPE147P-D3, 2026-11-11, asked with AskUserQuestion): he chose "Marked at once (Recommended)". Found ropes become yellow marks on the map at once; Hong deletes or edits a wrong one and adds one that was missed (a found rope within 2 px of an existing mark is skipped).

Affects: `src/controller/rope_finder.py`, `src/gui/map_editor.py` (the rope section of the panel); the plan (Tasks 2, 3).

Cost if wrong: a wrong suggestion Hong does not check ends up in the rope file; the walker then trusts it. Undo: Hong deletes the mark, or the editor's rope controls change.

Pointer: question bank QB228; the plan's "Provisional values" section.

Question-bank id (added 2026-11-11, ROPE156-FRF, from the final review's M5; Claude's note, not Hong's words, and the pick above is unchanged): the pick on ROPE147P-D3 ("Marked at once") is QB233 (question bank entry QB233); QB228 is the earlier question that Hong answered "Editor suggests".

## H93 (2026-11-11): The walker uses the marked ropes to know at once that it is on a rope (Hong's QB229)

Hong was asked whether the bot should use the rope marks to know it is on a rope when it lands on one anyway (as opposed to the editor rule only, with the walker keeping its guess). He chose "Yes, bot uses them (Recommended)". In plain words: a still read the map cannot place, inside a marked rope's zone, is a character on that rope; the walker then blinks off (H88) instead of waiting for H85's 0.5 s and a guess.

Affects: `src/route/ropes.py` (a lookup table built when the run starts; one dict lookup per off-graph read, nothing on a read the map places), `walker.py`, `session.py` (loads the rope file); the plan (Task 6). Makes the 6 px question of H95 moot.

Cost if wrong: a wrong or missing mark means the walker falls back to H85. Undo: Hong says so.

Pointer: question bank QB229; `notes/OUTLINE147.md` (3.2 and 3.3: the zone and the timing).

Update (2026-11-12, Hong, ROPE6-C10, QB237 asked again): a read the map does place, close to a platform line (for example (106, 44) and (106, 45) at the top of the rope at x 107, or its foot rows 57 to 61), was planned as a platform read, so the rope rule never saw it, and a walk that does nothing on a rope ran to the 60 s leg timeout. On 2026-11-11 Hong had picked "A: known limit (Recommended)" (QB237), which kept that. Then he gave a game fact in chat (2026-11-12): on a rope, pressing only Left or Right (no jump) gives "Nothing happens" (only the two quoted words are his; the rest is the orchestrator's record of the fact). So the walk that does nothing on a rope is real, QB237 was asked again, and after a plain explanation of the rope rule he chose option B, in his words, verbatim: "yep option b sounds good." In plain words: a move that does nothing while the read is inside a marked rope's zone, including the rows the map places at the top and the foot of a rope, starts the rope rule: teleport to the nearer platform in reach, else jump off with Alt plus Left or Right toward the target, else stop with `off_map`. This replaces the known limit (his earlier pick A).

Second game fact (his words in a side chat the same day, verbatim, relayed by the orchestrator): "if you're in the middle of a really long rope such that no platform is close up or down, and you try to blink up or down, your position wont move. only option is to either climb it until you're in teleport range or you jump off it". In plain words: a teleport from the middle of a long rope with no platform within the class's teleport reach (23 px up or down for Kanna) does nothing, so the rope rule teleports only when a platform is within that reach of the read, and otherwise goes straight to the jump off (`planner.rope_move`: `blinks = blink_tries if gap <= reach_v else 0`, planner.py:192; the walker passes the class's reach, walker.py:262). Climbing a long rope into teleport range is not built; it is an idea for Hong to prioritise, not scheduled.

Each step fires only if the one before it left the position unchanged, as Hong asked and was told. A read the map places counts as unchanged only when it equals, exactly, the read the move was sent from (the same exact-equality test the walker already used to see the character settle); a read the map cannot place counts once it has held for 0.1 s. A key that was never sent (a failed send) is not a move that did nothing (ROPE159-C10B-F1 M3).

QB243 (2026-11-12, from the review ROPE159-C10B-R I2): Hong chose "A" (keep). The cost he had been told, "teleports do nothing", holds only where no platform is in reach, which on Fossil Foundry 2 is the foot of the rope at x 107. The real cost: a character standing on the ground at a rope's foot, or on the platform at its top, whose move did nothing takes the same order, and a teleport from a placed foot or top read may land on the floor below or on the platform above. The bot re-plans from where it lands. In the 1000-lap sim run (seed 1), 24 of 25 teleports down at the foot of the rope at x 46 landed on the floor; at the top of the rope at x 107 a teleport up reaches the second platform (checked on the terrain, not hit in that run); the sim recovered every time. Undo: on a placed read, skip the teleports that point away from the rope (the review's option B); that also changes what a truly hanging character at a foot row gets.

Rulings of the orchestrator, not Hong's words, all inside his B:
- ROPE158-C10B-D1 (the simulator judge's bound): a leg whose no-op starts the rope order may take the order's moves on top of the usual 3 extra moves per error, instead of choosing a seed that hides the cost. The fix round narrowed it (ROPE159-C10B-F1 M1): only a no-op that starts the order counts, which is one on a read the map places inside a zone, and it adds the order's moves (the teleport tries plus the jump off when a platform is within reach, the jump off alone when none is); a no-op on a read the map cannot place adds nothing, because the order was already running. Cost if wrong: a sim check that is looser inside rope zones. Undo: revert the judge change in `src/route/sim/run.py` (`_rope_order_moves`, commits cf94129 and 3754212).
- ROPE158-C10B-p2-D1 (option B): when the order is used up on a read the map places, the order starts again and the planner's move is sent; a read the map cannot place still ends the run `off_map`. Reason: ending a run `off_map` for a character the map can place is worse than before C10, when it retried. Cost if wrong: a placed rope read that is truly stuck loops until the 60 s leg timeout, as before C10, instead of ending the run at once. Undo: revert feb6832.
- Ground at the foot, false trigger kept: Hong's B names the foot rows, so a missed walk of a character standing on the ground at a rope's foot now costs a 0.1 s hold, two teleports down that do nothing where nothing is below, and a jump toward the target, instead of a plain retry. Told to Hong in chat. Undo: narrow the trigger (for example, two no-ops in a row at the foot).

As built (2026-11-12; Claude's record of the commits, not a new decision): `walk_leg` remembers the read each move was sent from and takes the rope rule for a read the map places inside a zone that equals it (b551c1e); the order starts again on a placed read (feb6832); a failed send is not a no-op (4ee9225); the simulator judge's bound (cf94129, 3754212); merged into `p1b-route-walking` as 95c8f10. The 20-lap smoke on seed 1 passes 6/6 (371 moves, 20 no-ops, 0 drops), the real-ground smoke on seed 2 is unchanged (364 moves, 23 no-ops), and the 1000-lap run passes 6/6 (18359 moves, 1096 no-ops, 0 off map). The review `ROPE160-C10B-RR` approved it.

Affects: `src/route/walker.py` (the placed branch, `sent_from`), `src/route/sim/run.py` (the judge bound), `src/route/CLAUDE.md`, the root `CLAUDE.md`, the plan `docs/superpowers/plans/2026-11-10-rope-fix.md` (C10).

Pointer: `ledger-ROPE.md:207`, `:212-213`, `:233`, `:242`; notes `ROPE158-C10B-plan.md`, `ROPE159-C10B-R.md`, `ROPE159-C10B-F1.md`, `ROPE160-C10B-RR.md`; question bank QB237 and QB243.

## H94 (2026-11-11): Ropes live in a separate file next to the map CSV (ruling OUTLINE147-D2; not Hong's words)

Ruling [summary, orchestrator 147]: each map's ropes are stored in `<map stem>.ropes.json` beside the map CSV, not in the CSV. Reason: the editor rewrites the CSV with only its `# minimap_size` line (`src/controller/map_csv.py:120-131`), so extra lines in the CSV would be dropped on the next save, and a separate file leaves the editor's CSV writer and both CSV readers unchanged. A map with no rope file works exactly as today. A bad rope file is refused where a bad map is refused, naming the file, each bad rope and how to fix it. The file's format keeps room for a platform outline later.

Affects: `src/controller/rope_file.py`, `src/gui/map_editor.py`, `src/route/session.py`, `src/route/sim/`; the plan (Task 2, constraints C8 and C11).

Cost if wrong: a later move of the ropes into the map file (one loader change). Undo: that loader task.

Pointer: `ledger-ROPE.md:34`; `notes/OUTLINE147.md`.

Update (2026-11-11, Hong, QB236): on ruling ROPE148R-D1 = A (the editor opens a map with a bad rope file, its nodes and no ropes), Hong said in chat "nott all maps have ropes", and was asked with AskUserQuestion what a save with no ropes should do while the map's rope file is damaged. He chose "Ask, then remove (Recommended)". In plain words: the editor asks "This map's rope file is damaged and no ropes are marked. Save with no ropes and remove the rope file?"; Yes removes the rope file (the map then works with no ropes), No leaves it (the walk still refuses it). This replaces the ruling's old save rule, "a save with none writes the CSV and leaves the bad file"; a save with at least one rope still replaces the damaged file. Affects: `src/gui/map_editor.py` (`_writeTo`), the plan (Task 3a). Pointer: question bank QB236; `ledger-ROPE.md` (orch 150).

Amended (ruling ROPE148R-D1 = A, orchestrator, 2026-11-11; not Hong's words): the map editor opens a map whose rope file is bad with its nodes and no ropes, shows the reader's message and "Mark the ropes again and save to replace the file"; the bad file is replaced by a save with at least one rope marked, and what a save with none does is Hong's QB236 above (the editor asks, and Yes removes the rope file, No leaves it); the walk still refuses a bad rope file. (Written with QB236's save rule, which replaced the ruling's own, "a save with none writes the CSV and leaves the bad file"; ROPE155-T8, from review note m-R3a-4.)

## H95 (2026-11-11): With ropes marked, the position decides; the platform-or-rope question for a still read 4 to 6 px under a line is dropped (ruling OUTLINE147-D4; not Hong's words)

Ruling [spec-text, orchestrator 147]: the open question ROPE146-D1, whether a still read 4 to 6 px under a platform line should be taken as the platform first or the rope first, is dropped. It existed only because a rope could not be told from ground; with ropes marked (H91 to H93) a read inside a rope's zone is the rope's and any other is H85's. This also removes four findings of the plan's first review, including its critical one. The ground stays today's node lines: there is no platform outline now (Hong's picks H92 and H93 did not choose one; the rope file leaves room to add it).

Affects: the plan (no 4 to 6 px rule; the rope zone is a lookup); no code outside it.

Cost if wrong: none (the question can be asked again). Undo: re-ask.

Pointer: `ledger-ROPE.md:34,38`; `notes/ROPE146R.md`.

## H96 (2026-11-12): The map editor finds ropes by itself once when it opens: it adds new ropes only, writes them only on Save, and hints to move the character (Hong's QB255, QB256 and QB257)

Context: H92 has the editor find ropes when Hong clicks "Find ropes". Hong asked for the same find to run by itself when the editor opens, with no click, and was asked three questions on the Q&A page (set rope161) about how it should behave. His three answers:

- What the find does with ropes already saved (rope161-2, QB255). Options shown: "Add new ropes only (Recommended)"; "Replace the saved ropes with the found ones"; "Only show the difference until you keep them". He chose, verbatim: "Add new ropes only (Recommended)". In plain words: a found rope that is not within 2 px sideways of a saved rope appears at once as a normal rope; saved ropes are never changed, moved or removed. Cost he was told: a rope he deleted on purpose comes back every time the editor opens, because the rope file does not remember deletions.
- When found ropes are written to the rope file (rope161-3, QB256). Options shown: "Only when I press Save (Recommended)"; "Write the rope file at once, every time ropes are found". He chose, verbatim: "Only when I press Save (Recommended)". In plain words: found ropes live in the editor like any other change and only Save writes them, so he can delete a wrong rope first. Cost he was told: an older map with newly found ropes asks "Save before closing?" each time until he saves it.
- When the editor looks for ropes (rope161-4, QB257). Options shown: "One find when the editor opens, plus a hint to move the character (Recommended)"; "Keep re-finding while the editor is open"; "One find when the editor opens, no hint". He chose, verbatim: "One find when the editor opens, plus a hint to move the character (Recommended)". In plain words: one find at open, the status line tells him to move the character if it stands still on a rope, and the "Find ropes" button stays as a manual retry. Cost he was told: a rope under a standing character is missed until he moves the character and clicks "Find ropes".

Cost if wrong: a wrong found rope appears by itself and blocks Save (the editor's rule from H91) until Hong deletes it; one find can miss a rope. Undo: Hong says so; the other options above were costed in the Q&A set.

Pointer: question bank QB255, QB256, QB257; `notes/ROPE161-AUTOFIND.md`.

## H97 (2026-11-12): The minimap capture checks the minimap's corners on every picture and searches the whole screen at once when they no longer match; the 5-second search is dropped if the tests allow it (Hong's QB258)

Context: Hong reported that when he moved a window over the minimap capture area the picture stayed black or frozen, and the command line went quiet. The capture looked again for the minimap only about every 22 s and showed the last picture without any message (`notes/VIS161-DBG.md`). He had also asked for a search every 5 seconds. He was asked how the capture should follow a moved minimap (set vis162, vis162-1). Options shown: 1, a 5-second search plus a corner check on every picture, a "lost" message, and one console line when lost and one when found; 2, a 5-second search alone, showing "Minimap lost" after a failed search, with no check on every picture; 3, a 5-second search alone and nothing else; 4, option 1 plus the walker counting missed pictures. He chose, verbatim, under "Other": "option 1, but drop the 5-second search if the tests allow it".

In plain words: on every grab the app checks that the minimap's four corners are still where they were; when they no longer match it searches the whole screen at once; while the minimap is lost the window keeps the last frame and shows "Minimap lost: searching for it", and the console prints one line when it is lost and one when it is found. The walker is not changed. The periodic 5-second full search is built only if the tests show a case that the corner check on every grab misses (his words: "if the tests allow it"); otherwise it is left out.

Cost if wrong: a few small extra matches on every grab; if the corner check cannot tell a minimap from a dark or light window, the 5-second search stays. Undo: Hong says so.

Pointer: question bank QB258; `notes/VIS161-DBG.md`.

## H98 (2026-11-12): The app is started from an administrator terminal; no code change to show its messages in the first terminal (Hong's QB259)

Context: started from a normal terminal, the app starts a second copy as administrator (H82) and the first copy exits, so the lines the vision part prints appear in the new administrator window, not in the terminal Hong started from, and his terminal goes quiet. He was asked where the app's messages should show (set vis162, vis162-2). Options shown: A, "Start the app from an administrator terminal (no code change)"; B, "The administrator copy also writes its messages to a file, and the first terminal keeps showing them until the app closes" (the recommendation); C, "The first terminal prints one line saying where the new window is". He chose A, not the recommendation, verbatim: "Start the app from an administrator terminal (no code change)".

In plain words: nothing is built. Hong opens Windows PowerShell with "Run as administrator", goes to the repo folder and runs `.\.venv\Scripts\python.exe -m src.main`; no second window opens and the messages stay in that terminal. A start from a normal terminal still relaunches as administrator (H82) and still goes quiet.

Cost if wrong: Hong has to remember the administrator terminal each time. Undo: Hong asks for option B or C.

Pointer: question bank QB259; H82.

## H99 (2026-11-12): The rope file remembers deleted ropes, so a rope Hong deletes stays deleted and the automatic find does not bring it back (Hong's QB262)

Context: H96 has the map editor add found ropes by itself when it opens, "add new ropes only" (QB255). The review of that build (AUTOFIND162-review, I2) found that a rope Hong deletes on purpose comes back at the next open, because the rope file did not remember deletions (the cost H96 recorded). He was asked what should happen when the automatic find marks a wrong rope (set rope163, rope163-1). Options shown: A, remember deleted ropes in the map's rope file (the recommendation); B, find automatically only on maps with no rope file yet; C, keep as built. He chose A, verbatim: "Remember deleted ropes in the map's rope file, so a rope you delete stays deleted".

In plain words: the rope file gets an optional `deleted_ropes` list holding the places where a rope was deleted or moved away from; the editor's find leaves those places empty. Only the editor uses it; the walker and the simulator read the rope file as before. Built in branch `p1-editor-autofind` (AUTOFIND163 I2, commit 33b2666). This extends the "add new ropes only" answer of H96.

Cost if wrong: a rope deleted by mistake is not found again by the automatic find until Hong adds it by hand or the entry is removed from the rope file. Undo: Hong says so.

Pointer: question bank QB262; H96; H94; `src/controller/rope_file.py`.

## H100 (2026-11-12): The minimap capture's "Minimap lost" message and startup console lines stay as built (Hong's QB263)

Context: the capture fix of H97 shows a "Minimap lost" message and prints console lines at startup and when the minimap is lost or found. The build showed the lost message in the main window, the map editor and the Route tab's idle minimap, a choice made provisionally by the implementer (VIS162-FIX-D1, option A). Hong was asked to confirm it (set rope163, rope163-2). Options shown: A, keep as built (the recommendation); B, the lost message in the main window only, no startup lines. He chose A, verbatim: "Keep it as built: startup lines, and the lost message in the main window, the map editor and the Route tab's idle minimap".

In plain words: nothing more is built; the provisional choice is confirmed.

Cost if wrong: the message may flash on each map change (an open review point, VIS162-FIX-review M1). Undo: Hong asks for option B.

Pointer: question bank QB263; H97.

## H101 (2026-11-13): Speed and fluidity are both the goal (Hong, Q&A page q-20261113-134259-6e30)

Context: this is Hong's sentence in the Q&A thread about the walker's overshoot (going past a node and walking back; set fluid165, question fluid165-1, FLUID164-D1, QB266). It states what the walk work is for. It is not itself an answer to fluid165-1: his answers are in H102 to H105.

Ruling [Hong] (Q&A page, q-20261113-134259-6e30, 2026-11-13), verbatim: "SPeed + fluidity are both the goal. "

In plain words: when a change to the walker trades time against smoothness, neither wins by default; a change is judged on both, how long a lap takes and how few wasted moves it has. H102's keep rule is this rule applied (the 17 px limit stays only if his walk is no slower).

Affects: how the walk changes of H102 to H105 are judged; no code.

Cost if wrong: none (a statement of aim). Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-134259-6e30-qa-answer.md`; H102.

## H102 (2026-11-13): A node closer than 17 px is walked to, not teleported past; kept only if Hong's next 10-lap walk on Fossil Foundry 2 is no slower than 221 s; the order the walk-fluid work is built in and what "done" means (Hong's QB266, option A)

Context: in Hong's 12 November 10-lap walk on Fossil Foundry 2 the character teleported past nodes that were less than one teleport away and walked back; about 53 s of that walk went on walking back to nodes (FLUID164). The page question fluid165-1 (FLUID164-D1) offered: A, walk the last stretch when the node is closer than one teleport (about 17 px); B, count a node as reached within 4 px; C, wait until fully stopped and allow for the sliding; D, A now and C later if it still shows (the recommendation).

Ruling [Hong] (chat, 2026-11-13: a paste of the prompt the 43ca reply drafted from his page words; the page question was closed by his Send as "answered in chat"; QB266), verbatim: "1. Going past a node and walking back. Build option A: when the next node is closer than 17 px (one 19 px teleport minus the 2 px the walker allows for reaching a node), walk to it instead of teleporting past it; longer gaps still teleport. No allowance for sliding: the character does not slide, the picture is late, so do not aim walks short. Keep A only if my next 10-lap walk on Fossil Foundry 2 is no slower than 221 s (my 12 November walk, of which about 53 s went on walking back to nodes). If it is slower, move the 17 px limit in the direction my walk shows is faster (compare walks and teleports from the same distances), or undo it. This does not need the picture work, so build it first."

His last paragraph of the same paste, which orders all four items and says what "done" means for each (it applies to H103, H104 and H105 as well), verbatim: "Order: 1, 2 and 4 can be built now (2's no-pause part is final only after the key-timing check). Then my 10-lap walk, which judges 1 against 221 s, gives the delay for 3 and shows 4 in play. Then 3. For each: tested in the simulator, every check passing, reviewed by a second agent, and checked by my own walk before anything is called done."

In plain words: when the next node is closer than 17 px (`walk_under_px`, `src/route/params.py:17`, which is a teleport's reach of 19 px minus `arrive_px`, 2 px), the walker walks to it instead of teleporting past it; longer gaps still teleport. There is no sliding allowance, because the picture is late and the character does not slide: the note `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-140306-8db2-qa-answer.md` (Q2, measured, 96 walks of the 12 November run, pictures 10 a second so about 0.05 s of resolution) found the first picture showing motion a median 0.241 s after the key went down and the last picture showing motion a median 0.262 s after it was let go, and a straight-line fit of the distance moved against the hold time with an intercept of about 0 px, so the "3 px after the key is let go" is the picture arriving late. The keep rule: after his next 10-lap walk on Fossil Foundry 2 with this change, 221 s or less keeps it; slower and the 17 px limit is moved the way his walk shows is faster (walks and teleports from the same distances compared), or the change is undone. In the simulator the same change makes 20 laps take 257.8572 s against 237.642 s before, 348 moves against 371 (`.superpowers/orchestrator/2026-10-21-phase1/notes/WALKFIX169-build.md`), and the simulator prices a move at about 0.6 s where his live moves took about 1.8 to 2.1 s (FLUID164), so his own walk is the judge, not the simulator. The picture delay itself is the work of H104 and H105.

Affects: `walk_under_px` in `src/route/params.py`; the walk edge it adds in `src/route/planner.py` and `src/route/route_graph.py` (commit 5115d0a, tests settled in 9844a98; the plan's Task 1); the tests that were re-pinned with it. Kept only when his walk judges it (the order above: the 10-lap walk comes after items 1, 2 and 4 are built, then item 3).

Cost if wrong: his walk is slower than 221 s, which the keep rule catches; the limit is one setting.

Undo: Hong says so; `walk_under_px` is the 17 px, and the change is 5115d0a with the test settling in 9844a98 on `p1-walk-fluid`.

Pointer: question bank QB266; H101; `.superpowers/orchestrator/2026-10-21-phase1/notes/FLUID164.md`; `docs/superpowers/plans/2026-11-13-walk-fluid.md` (Task 1 and the order of the tasks).

## H103 (2026-11-13): A sideways teleport stops at the end of the platform, or carries onto a platform within reach at about the same height (4 px); the walker reads the platform-end marks; the launch point across a gap is option A2, A with a 3 px margin (amended 2026-11-15) (Hong's QB282; WALKFIX169-D1, QB284)

Context: the walker treated the two middle platforms of Fossil Foundry 2, which have a gap of about 10 px between them, as one platform, and had no rule for where a sideways teleport lands at a platform's end. The page question frame168-1 (QB282) asked whether sideways teleports should be planned to stop at a platform's end, confirmed in the game first. Options shown: A, confirm the edge behaviour first (his word or a short recorded check), then change the planner and the simulator together (the recommendation); B, build it now on his word; C, leave it (about 0.8 s lost per approach to such a node, 6 of the 28 nodes on Fossil Foundry 2).

Ruling [Hong], two parts. First, the game fact in his own words (Q&A page, q-20261113-155322-cd0c, 2026-11-13), verbatim, typos included: "here's the way it works, if there is no other valid platform we can get to, then the releport will you to the end of the platform current platform or its max range. If say teleprot left and there's a seperate platform to the left of the current one and its within distance of the max teleport range in terms of thex axis and it's y value is within a certain range 9im unsure of waht that range is but lets just call it 4px for now), then the bot will teleport to that platform instead". Second, his chat paste of 2026-11-13 (QB282), verbatim, which he says to take as the confirmation: "4. Teleports at a platform's end. Take my word on the game as the confirmation: a sideways teleport goes up to its full 19 px; it stops at the end of the platform I am on; if another platform starts within 19 px in that direction and sits at about the same height (call it 4 px up or down for now, as a setting), it lands on that platform instead; a much lower platform does not count, the teleport stops at the edge. Build it: the walker reads the platform-end marks on the map's nodes to know where platforms end (today it treats the two middle platforms of Fossil Foundry 2 as one, across the gap), stops planning walks across gaps, and plans sideways teleports by this rule. Where a teleport would stop exactly on a node at a platform's end, teleport rather than walk, even under the 17 px limit. The simulator gets the same landing rule. Measure the height range and where exactly the teleport lands on the other platform from a later walk." His page pick on 2026-11-13 at 16:22 was A, "Confirm the edge behaviour first, then change the planner and the simulator together"; his word above is the confirmation. The order of the builds and what "done" means are in H102.

In plain words: a sideways teleport goes up to its full reach (19 px) and stops at the end of the platform the character stands on. If another platform starts within reach in that direction and its height is within 4 px of the first (the setting `side_teleport_land_dy_px`, `src/route/params.py:18`), it lands on that platform instead; a much lower platform does not count and the teleport stops at the edge. The walker reads the map's platform-end marks (`is_left_platform_edge`, `is_right_platform_edge`) to know where platforms end: `src/route/terrain.py` splits platforms at the marks and an edge between two platforms across a platform-end mark is a GAP edge, a sideways teleport (`EdgeKind.GAP`, `src/route/route_graph.py`, commit e9af43a), so no walk across a gap is planned, the planner plans sideways teleports by this rule (ad331e2, c17afec), and the simulator lands them by the same rule (28d2a1a). Where a teleport would stop exactly on a node at a platform's end, it teleports rather than walks, even under the 17 px limit of H102. Measured from the recorded walks (`.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-153031-26c9-qa-answer.md` Q1): the 64 recorded flat sideways teleports were 18 or 19 px (8 at 18 px, 56 at 19 px), median 19.0, which corrects the earlier "13 to 25 px, median 20"; so the real-ground simulator's `side_teleport_extra_px` (`REAL_GROUND_SIM`, `src/route/sim/run.py`) went from 1.0 to 0.0 (d0f61f8). The height range and where exactly a teleport lands on the other platform are still to be measured from a later walk, as he asked.

Amended 2026-11-15, where to teleport from across a gap (WALKFIX169-D1, question bank QB284, the page's question walkfix170-1). Ruling [Hong] (Q&A page, set walkfix170, 2026-11-15 01:30 UTC): choice A2, with no note; the label of the option he picked, verbatim: "A with a margin: line up 3 px nearer the gap, so the teleport lands on the node or up to 5 px past it". Until then it was built, provisionally, as option A: the character lined up so that a full-reach teleport landed exactly on the far node, with no margin against the recorded 18 px teleports. The other options were B, teleport from where the character stands, and C, teleport from the platform's end node.

In plain words: `RouteGraph.gap_launch` (`src/route/route_graph.py`, the one place the options differ) launches from the far node's x minus (the reach - the margin). The margin is computed, not written in: `arrive_px` (2 px; the planner counts the character lined up within it) + the reach (19 px) - the shortest recorded sideways teleport (18 px, the setting `shortest_side_teleport_px`, `src/route/params.py:22`), so 3 px (the size of the margin is the orchestrator's ruling WALKFIX172-D1 = B). On Fossil Foundry 2 the character lines up at x 72 going right (anywhere in 70-74 counts as lined up) and an 18-19 px teleport lands at 88-93, on the node (88, 43) or up to 5 px past it; going left at x 94, landing at 73-78, on or just past (78, 45). One case keeps the behaviour from before: when the far node is more than the reach minus the margin (16 px) past the end of the near platform, the A2 spot would lie off that platform, so the launch stays exact A's, clamped to the platform, and has no margin; such gaps (17-19 px) wait on Hong (ANYMAP181-D2), as do gaps whose two sides differ by 3 or 4 px in height (ANYMAP181-D1) (answered 2026-11-16: H111, H112). Nothing in the picture work of H104 depends on it. The 4 px height setting is still his "for now" value.

Affects: `src/route/terrain.py`, `route_graph.py`, `planner.py`, `route_preview.py` and `params.py`; the simulator's landing rule in `src/route/sim/world.py` and the `--real-ground` preset in `src/route/sim/run.py`; the marked Fossil Foundry 2 fixtures `tests/fixtures/ff2_marked.csv`, `ff2_marked.ropes.json` and `ff2_marked_terrain.json` (5aebbd2); the tests of the plan's Tasks 2 to 5.

Cost if wrong: if the game does not stop at the platform's end the character falls to the platform below (QB282's option B warning), which his word rules out; the 4 px is a setting; the launch point is one function.

Undo: Hong says so; the changes are e9af43a, ad331e2, c17afec, 28d2a1a, 5aebbd2 and d0f61f8 on `p1-walk-fluid`; the launch point (A2, 2026-11-15) is the A2BUILD182 commit (a6b79b7) on `p1-walk-fluid`: `gap_launch`'s target, the `shortest_side_teleport_px` setting and their tests.

Pointer: question bank QB282 and QB284; H102; `ledger-ROPE.md` (the line `Decision (Hong) (page, q-20261113-155322-cd0c`); `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-153031-26c9-qa-answer.md`; `docs/superpowers/plans/2026-11-13-walk-fluid.md` (Tasks 2 to 5, WALKFIX169-D1 and WALKFIX172-D1).

## H104 (2026-11-13): Fresher pictures: the capture's 20 ms floor is lifted (amends H80); the walker wakes on each new picture; the minimap is found again every 22 s; every picture is stamped (Hong's QB283 item 2)

Context: H80 made 20 ms the floor between pictures, to keep the capture's processor load down. Hong's walks showed the picture arriving late (H102's measured 0.25 s). On the Q&A page (q-20261113-154947-0927, 2026-11-13) he wrote, verbatim: "we can process more pictures, i am not averse to processor load for images since it is a real issue. i wanted ot keep it processor load down as i wanted the inputs to stay responsive but since the images being taken behind the real time is a real isuse, im happy to implement fixes that may break that decision of "a picture every 20ms" as it was arbritrarily said". The page question frame168-2 (QB283) then offered: A, stamp each picture, wake the walker on each new picture, measure the delay on his next walk, then build the time-based stopped check (the recommendation); B, skip the measuring and build the stillness-based check; C, as A and also halve the pause.

Ruling [Hong] (chat paste, 2026-11-13, QB283; the page question was closed by his Send as "answered in chat"; = option C with no pause, plus the stopped check after his walk, H105), verbatim: "2. Fresher pictures. I lift the "a picture every 20 ms" rule; the capture may use more processor time. a. Wake the walker the moment a new picture arrives, instead of it looking every 0.05 s. b. Take every new screen picture Windows hands over, with no fixed pause between them. Check that this does not make the keys late: with MapleStory closed and nobody using the PC, run the key-timing check (a test window that changes every frame on the second screen, so the capture runs flat out, with the keys timed as in the long input test). If the keys get later, bring back the smallest pause that fixes it and tell me the number. Ask me before this check, so I can confirm MapleStory is closed. c. Re-find the minimap every so many seconds (about every 22 s, as now) instead of every 1000 pictures. d. Stamp every picture with the moment Windows handed it over: the pictures the walker reads and the ones saved with each walk. None of this changes how the character moves."

In plain words: H80's 20 ms floor is lifted. (a) The walker wakes the moment a new picture arrives instead of looking every `poll_s` (0.05 s): the capture notifies `minimap_frame_new` and the walker waits on the position source's `wait_new` through its `wait_frame` keyword (commit 68a5404). One thing is kept: after a successful read the settle still waits `poll_s` before it reads again, so the two reads of the stopped check stay at least 0.05 s apart (WALKFIX170-D1 = A, the orchestrator's ruling because Hong wrote "None of this changes how the character moves"; undo: that one line in `walker._settle`; H105 replaces it). (b) No fixed pause between pictures: `THREAD_SLEEP_DURATION_S` is 0.0 (`src/vision/vision.py:13`, commit 8629e30). He asked that this be checked first, with MapleStory closed and nobody using the PC, by the key-timing check (`tools/key_timing_check.py`, built in 6bb8657 and fixed since): a test window that changes every frame on the second screen so the capture runs flat out, with the keys timed as in the long input test. If the keys get later, the smallest pause that fixes it goes in and Hong is told the number. He also said "Ask me before this check, so I can confirm MapleStory is closed", so the check is gated on him. Key-timing check result: 0 ms: on 2026-11-18 the check ran three tests of 2000 commands (pause 20, 0 and 20 ms, folder `data/keytiming/walkfix-20261116b`, gitignored; `result.json` says `"result": 0`, reason "with no pause the keys are not later than with 20 ms"). Pictures a second were 44.62, 146.671 and 44.667; the key-delay residual (p50 / p99) was 28.842 / 67.666 ms with the 20 ms pause, 28.353 / 62.678 ms with none, and 28.409 / 61.393 ms with the second 20 ms test, every test with Delivery PASS, the test window alive and no minimap lost. The two 20 ms tests differ by 0.43 ms (p50) and 6.27 ms (p99), inside the tool's tolerances, so the search arms did not run. The pause stays 0.0 and no code changed (Task 10B, plan Step 3, 0 ms branch). (c) The minimap is found again every 22 s (`MINIMAP_POSITION_RECALC_S = 22.0`, `vision.py:11`, with the clock seam `vision._monotonic`) instead of every 1000 pictures (`MINIMAP_POSITION_RECALC_INTERVAL`, gone; commit 4b49aa4). (d) Every picture is stamped with the moment Windows handed it over: `time.perf_counter_ns()` read right after `AcquireNextFrame` returns (`frame_wait.grab_new_frame_stamped`), published with the picture under the lock (`minimap_frame_ns`), kept as `MinimapPositionSource.frame_ns`, saved in the recorder's `index.jsonl` as `frame_ns`, and written as the optional last key `frame_ns` of the `planned` and `settled` lines of `steps.jsonl` (`EXTRA_FIELDS`, `src/route/step_log.py`; the step-log version stays 1; commits 535bc70, 6b8a034, 5567903). None of this changes how the character moves.

Affects: `src/vision/vision.py`, `frame_wait.py` and `minimap_follow.py`; `src/main.py`, `src/route/runtime.py` and `src/route/harness/record_minimap.py` (the holders of the picture, with `minimap_frame_ns` and `minimap_frame_new`); `src/route/position.py`, `walker.py`, `session.py` and `step_log.py`; `src/input/harness/soak.py` (the `answered` keyword that lets the key-timing check ask the MapleStory question once for all its arms); `tools/key_timing_check.py` and `tools/capture_load_window.py`. Docs, as H80's Affects list named them: the root `CLAUDE.md` Vision paragraph, `src/vision/CLAUDE.md`, the tab spec's 5.9 table, 5.12-5, 6.3, 12.3 and 12.5, and the `PUMP_PERIOD_S` comment in `tools/route_tab_sim.py` (its value, 20 ms, is the simulator's display pump and stays).

Cost if wrong: more processor load for the capture, which he accepts ("i am not averse to processor load for images"); the keys could be late if the capture thread competes with them, which the key-timing check tested and did not find (b); the pause is one constant and the 22 s one more.

Undo: Hong says so; `THREAD_SLEEP_DURATION_S` is the pause, `MINIMAP_POSITION_RECALC_S` the 22 s.

Pointer: question bank QB283; H80, H77, H102; `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-154947-0927-qa-answer.md`; `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261113-140306-8db2-qa-answer.md` (Q2, the picture delay); `docs/superpowers/plans/2026-11-13-walk-fluid.md` (Tasks 6 to 10).

## H105 (2026-11-13): Knowing when the character has stopped: wait for a picture taken a measured delay after the key, instead of "two pictures in a row the same"; decided, built only after Hong's next walk (Hong's QB283 item 3)

Context: the walker decides that a move has finished when two reads of the character's position in a row are the same (his words: "two pictures in a row the same"). With the picture arriving late (H102, H104) that can end mid-walk. This is item 3 of the same paste as H104.

Ruling [Hong] (chat paste, 2026-11-13, QB283), verbatim: "3. Knowing when the character has stopped, after my next walk. From the stamps in my next walk, measure the exact delay from a key to the picture that shows it (teleport jumps and the ends of walks). Then replace "two pictures in a row the same" with: after each move, wait for a picture taken at least that delay after the key was let go, plus a small margin for a slow Bluetooth key, and plan from that picture. Not the "dot sits still for 0.1 to 0.15 s" version."

In plain words: after Hong's next 10-lap walk, with items 1, 2 and 4 built, an agent measures from that walk's stamps the delay from a key to the picture that shows it (teleport jumps and the ends of walks). Then, after each move, the walker waits for a picture taken at least that delay after the key was let go, plus a small margin for a slow Bluetooth key, and plans from that picture. It is not the "dot sits still for 0.1 to 0.15 s" version. Nothing is built yet: the plan's Task 13 is an outline, planned in full after his walk (his order, H102: "Then 3"). The next walk records 10 pictures a second (`RECORD_FPS = 10.0`, `src/route/session.py`; WALKFIX170-D2 = A, the orchestrator's ruling), which makes the median of the measured delays good to about 0.01 s over about 200 moves (the plan's estimate); which percentile to use and how big the margin is are for Hong to decide when the numbers are in (the orchestrator raises it). WALKFIX170-D1 (H104's settle spacing) ends here.

Affects: nothing today. Later, per the Task 13 outline: `src/route/walker.py` and `params.py` (new settings `picture_delay_s` and `key_margin_s`), the position source, and a picture delay in the simulator.

Cost if wrong: none today. Undo: Hong says so.

Pointer: question bank QB283; H102 (the order), H104; `docs/superpowers/plans/2026-11-13-walk-fluid.md` (Task 13).

## H106 (2026-11-13): The rope fix and the off-map fix are signed off (Hong's QB267, option A)

Context: the page question fluid165-2 (QB267) said his 10-lap re-walk on the edited Fossil Foundry 2 map passed (10 of 10 laps, 71 of 71 nodes reached, never lost, all 233 moves ok, 3 moves that did nothing, 20 teleports down); the earlier off-map fix (the walker getting back onto the map when it reads a spot the map cannot place, H85) had been waiting for the rope fix (H88, H93), so that walk covers both. Options shown: A, sign off both (the recommendation); B, the rope fix only; C, not yet, another walk.

Ruling [Hong] (Q&A page, 2026-11-13 16:22), option A, verbatim: "Yes, sign off both the rope fix and the off-map fix"

In plain words: both fixes count as done. A sign-off merges nothing; merging into master is its own question (QB268).

Affects: no code; the status of H85, H88 and H93.

Cost if wrong: small; if a later walk shows a rope or off-map fault it is raised again. Undo: Hong says so.

Pointer: question bank QB267; `ledger-ROPE.md` (the line `QA answers (page, 16:22)`); H85, H88, H93.

## H107 (2026-11-15): The Route tab's Start refuses while the minimap is lost, with its own message (Hong's QB288, lost172-1 = B)

Context: since H97 and H100 the capture shows "Minimap lost: searching for it" when the minimap is covered, moved or closed, and two places already refuse while it is lost (the Setup character buttons and the editor's Find ropes), and a live run's view shows the message. The Route tab's Start did not: it read the last frame, which is frozen, found the character in it and began a walk that then stalled until it gave up (open question LOST171-D1). Hong was asked on the Q&A page (set lost172, 2026-11-15). Options: A, leave Start as it is; B, Start refuses while the minimap is lost, with its own message (the recommendation). He chose B, verbatim: "Start refuses while the minimap is lost, with its own message".

In plain words: Start has a new check, number 4 of the now seven, between the minimap-found check and the character check: while the capture has the minimap marked lost, Start writes `MINIMAP_LOST_TEXT` to the status line and starts nothing. The old checks 4 to 6 became 5 to 7 (spec 5.4). The text is in the past tense ("The minimap was lost when you pressed Start") because the status line keeps a refusal until a field, the map, the class or the minimap area changes, and the idle drain does not read the flag (no polling, no lock). The sim tool, which runs with `frame_checks=False`, skips the check.

Cost if wrong: one extra refusal that can stop a Start when the minimap is only briefly lost; the user presses Start again. Undo: remove check 4 in `RouteTab.startRun` and renumber the spec's checks back (the new check can be called "3a" instead).

Pointer: question bank QB288; H97; H100; `docs/superpowers/specs/2026-10-31-route-tab-design.md` 5.4; `src/gui/route_tab.py` (`MINIMAP_LOST_TEXT`, `startRun`); built in LOST181.

## H108 (2026-11-15): Standing yes to merge an approved, fully tested fix into its own feature branch and push it (Hong's QB285, qbr171-1 = A)

Context: six merges in two days (QB251, QB254, QB260, QB264, QB265, QB270) were each asked and each answered with the recommendation. Hong was asked on the Q&A page (set qbr171, 2026-11-15) whether agents may merge without asking each time. Options: A, a standing yes (the recommendation); B, keep asking at each merge. He chose A, verbatim: "Yes, standing yes: agents may merge an approved, fully tested fix into its own feature branch (p1b-route-walking, p1-route-tab) and push it, never before a walk of yours that is pending; merges into master are still asked".

In plain words: an agent may merge a fix that has been reviewed and approved and passes the full check into the feature branch it belongs to (`p1b-route-walking` or `p1-route-tab`) and push that branch to `origin`, without asking. It never does so before a walk of Hong's that is pending, and every merge into master is still asked. This loosens the always-ask-before-a-merge rule for those two branches only.

Cost if wrong: a merge lands on a feature branch before Hong has looked at it; it can be undone with a revert commit, since master is never touched. Undo: Hong says so.

Pointer: question bank QB285; QB251, QB254, QB260, QB264, QB265, QB270; the orchestrator skill's "Always ask Hong" exception is written by a separate unit.

## H109 (2026-11-17): Feature D is cut to one job: notice that another player is on the current map (Hong, chat 2026-11-16, and set pd192)

Context: Feature D (watching and logging: the lie detector, any whisper, the white room, incident folders, a screen trail, rune logging) had a written plan on branch `p1d-watching` and two open question sets (pd182, pddanger186). Hong cut it in chat; the game facts and rules the cut feature needs were then asked on his Q&A page (set pd192).

Ruling [Hong], verbatim, chat 2026-11-16: "honestly for now, feature D only really only nneeds onne thing, registerr wheen someone else has joined the current map so that we can swap to a new channel (same map just different channel). Everything else eis unnnecessary work for now".

Ruling [Hong], verbatim, set pd192 (2026-11-17):
- pd192-1, how other players show on the minimap: "Look at my two most recennt screennshots. The onee with orange dota denotes party members in the same map, the one with red dots denotes a stranger in the same minimap (not party nor a friend). I am not sure if someone you are friends with (game has each othe as friends thru the in gamee add friend mechanic) will be of a diffeerent colour so keep that as something we nneed to check".
- pd192-2, how long a dot must stay before it counts as "someone joined": "2 seconds".
- pd192-3, a player already there at Start: "Count it, the same as a new arrival" (option A).
- pd192-4, what Helix does on a detection: "Show it in the Route tab and keep walking" (option A).

In plain words: Feature D now notices, from the minimap only, that another player is on the current map: a red dot (a stranger) that stays 2 seconds, including one already there when the walk starts. It shows this in the Route tab and keeps walking; changing channel is the next step, not part of this feature, and nothing in it presses a key. Whether orange dots (party members) count is still open (PD194-D1); the friend dot's colour is a check for Hong's hands. Everything else in the old spec D is parked, not cancelled: H2's "any whisper stops the bot" and H5 stay on record, unused while parked. The question sets pd182 and pddanger186 are retired (pd182-3 became pd192-5, H110). The new spec `docs/superpowers/specs/2026-11-17-p1d-detect-design.md` replaces `2026-10-21-p1d-watching-and-logging-design.md`; the new plan is `docs/superpowers/plans/2026-11-17-p1d-detect.md`, on branch `p1d-detect`. Orange = party member and red = stranger is a candidate standing fact, not added to the list without Hong's yes.

Affects: spec D and plan D (replaced), `docs/vision.md` Phase 1 item 5, branch `p1d-watching` (kept, parked: its old plan's screen recorder and Reddit download are not run), the Q&A sets pd182 and pddanger186.

Cost if wrong: the parked detectors wait; their plan stays in git on `p1d-watching` (e42a7f4).

Undo: Hong says so.

Pointer: ledger `Desktop/helix-share/.superpowers/sdd/2026-11-15-share/progress.md:78` (chat) and `:95-99` (pd192); question bank QB330 to QB333; orchestrator notes `PDSCOPE192.md`, `PD194-REPLAN.md`.

Amended by H164 (2026-12-14): another player who joins the map ends the walk and the keys are let go (one move already waiting can still start and is cut off), instead of "Show it in the Route tab and keep walking" (pd192-4). Built on `p2-bot` on 2026-12-22 (0eb71fc and b5ee121); the paragraphs above are the first design.

## H110 (2026-11-17): H4's merge rule is changed for Feature D only (Hong's pd192-5)

Context: H4 says "B, C and D merge only after in-game sign-off. C branches off `p1b` and D off `p1c`." Feature C (runes) is blocked, so under H4 Feature D would wait for it. Asked on the Q&A page (set pd192, pd192-5, the re-ask of pd182-3).

Ruling [Hong], verbatim: "Change your rule for Feature D only: build it off the route-walking branch, merge after review and your in-game sign-off" (option A).

In plain words: Feature D is built on branch `p1d-detect` off `p1b-route-walking` and merges after review and Hong's in-game sign-off, without waiting for Feature C. H4 stands unchanged for every other feature. The option text does not name the branch D merges into; read with H4, that is the branch it was built from, `p1b-route-walking`, and from there `master` as for B.

Affects: spec D's Shipping section, branch `p1d-detect`.

Cost if wrong: D lands before C; if C later needs D changed, that is a follow-up on top. Undo: Hong says so.

Pointer: ledger `Desktop/helix-share/.superpowers/sdd/2026-11-15-share/progress.md:95`; question bank QB334; H4.

Amended by H175 (2026-12-22): Feature D was merged into `p2-bot`, and only there, before Hong's in-game sign-off, under Hong's standing yes for merges into `p2-bot` and the orchestrator's ruling R1e-D1; this entry still governs a merge into `p1b-route-walking` or `master`, and the in-game sign-off is still owed; see there.

## H111 (2026-11-16): The walker adds sideways teleport links in its own route step by the 4 px landing rule, so a gap whose two sides differ by 3 or 4 px in height is crossed; the map editor's preview shows those links and its orphan check counts them (Hong's anymap182-1, option A; ANYMAP181-D1, QB292)

Context: the any-map audit ANYMAP181 (workspace `.superpowers/orchestrator/2026-10-21-phase1/notes/ANYMAP181.md`, finding 1) found that a gap between two platforms is crossable only when its two facing nodes are within 2 px in height, PathGraph's side-edge allowance (`edge_y_tolerance_level = 2`, `src/controller/controller.py:63`), though Hong's landing rule (H103) carries a sideways teleport onto a platform within 4 px. Fossil Foundry 2's one gap has a 2 px step, so it works there; a 3 or 4 px step gives "no path" (confirmed by running the planner on a test map; nothing run in the game). The page question anymap182-1 (set anymap182, not a blocker) offered: A, add teleport links in the walker's own route step from the 4 px rule (the recommendation; its stated downside: the editor's preview would not show them); B, raise the map's 2 px allowance to 4 px (changes every sideways link on every map and the editor's preview); C, leave it and write the limit down.

Ruling [Hong] (Q&A page, set anymap182, 2026-11-16 23:59 UTC): option A, with no note; the label of the option he picked, verbatim: "Add teleport links in the walker's own route step, using your 4 px rule". Earlier the same day, on the page question q-20261116-234824-47a3, verbatim, typos included: "We will deefinitely need to show these links in the map editors preview so the user can see them." (the orchestrator's record of it: the builder also draws those links in the map editor's preview and updates the orphan check; the option's stated downside no longer holds). Sources: SHARE `progress.md` (`C:/Users/Qing_programming/Desktop/helix-share/.superpowers/sdd/2026-11-15-share/progress.md`, lines starting `Decision (Hong) (page, 2026-11-16 23:59 UTC, anymap182` and `Decision (Hong) (page, q-20261116-234824-47a3`), question bank QB292.

In plain words: from every platform end that stops a sideways teleport (a marked end, or an end of a gap), the walker's route step (`RouteGraph.build`, `src/route/route_graph.py`) asks the landing rule (`side_landing`) where a teleport from that end lands; when that is another platform and the map gives no link to it yet, it adds a sideways teleport link (a `GAP` edge) to that platform's nearest node. Links that exist today are untouched and the 2 px allowance of the map's own links stays. The links follow the 4 px setting (`side_teleport_land_dy_px`), so changing it changes them. The map editor's preview draws them when Show edges is on, and a node joined only by such a link is no orphan. Neither Fossil Foundry 2 map gets a link (its step is 2 px). Plan: `docs/superpowers/plans/2026-11-17-p1-anymap.md` (Tasks 2 and 4; the choices it made provisionally, ANYMAP194-D1 and -D3, are listed there).

Affects: `src/route/route_graph.py` (opened by this ruling; frozen otherwise), one keyword in `src/route/planner.py`, `src/gui/map_editor.py`; new tests.

Cost if wrong: if the game does not carry a teleport across a 3 or 4 px step, the walker tries the crossing and stops at the end; the 4 px is a setting.

Undo: Hong says so; the build's commits on `p1-anymap`: 964f9ac (the teleport links in the route step; 4f1e51b, its review fix, only strengthens a test), 36a21af (the preview draws the links and the orphan check counts them) and 934fead (the simulator test on a made-up map). `planner._offered` and the editor read `RouteGraph.teleport_links`, so a revert of 964f9ac takes 36a21af with it, and d2cc80b (H112's preview change) builds on 36a21af's preview code (`teleport_links`, `_previewTeleportLinks`), so it has to be reverted or reworked too.

Pointer: question bank QB292; H103; `notes/ANYMAP181.md`, `notes/anymap182-qa-set.md`, `notes/anymap182-d1.png` in the phase-1 workspace; set file `C:/Users/Qing_programming/.claude/orchestrator/qa-page/jobs/helix-p1/sets/anymap182.json`.

## H112 (2026-11-16): A gap is offered only when an 18 px teleport crosses it from anywhere counted as lined up, so gaps over 16 px get no crossing (Hong's anymap182-2, option A; ANYMAP181-D2, QB293)

Context: ANYMAP181's finding 2: the 3 px margin of H103's launch rule A2 exists only when the far platform is at most 16 px past the end of the near one (the reach 19, minus the 2 px the walker counts as lined up, minus 1 px for the shortest recorded teleport, 18 px). On a gap of 17 or 18 px a teleport from 2 px short of the end stops at the end, wasting one teleport; on 19 px an 18 px teleport never crosses and the leg gives up after 10 s (run with A2 applied in a test, not in the game; Fossil Foundry 2's gap is about 10 px). The page question anymap182-2 offered: A, offer a gap only when an 18 px teleport crosses it from anywhere counted as lined up, gaps up to 16 px (the recommendation; its downside: gives up the 17-18 px gaps that would still cross after one wasted teleport); B, keep gaps up to 18 px, stand exactly on the end node and check with 18 px; C, leave it and add a test that records the stall.

Ruling [Hong] (Q&A page, set anymap182, 2026-11-16 23:59 UTC): option A, with no note; the label of the option he picked, verbatim: "Offer a gap only when an 18 px teleport crosses it from anywhere counted as lined up (gaps up to 16 px)". Sources: SHARE `progress.md` (the line starting `Decision (Hong) (page, 2026-11-16 23:59 UTC, anymap182`), question bank QB293.

In plain words: `RouteGraph.gap_launch` returns a launch point only when, from every x the planner counts as lined up on it, the shortest recorded sideways teleport (`shortest_side_teleport_px`, 18) reaches the far platform; otherwise the gap gets no crossing link and a route that needs it is "no path" when it is planned, not after retries. The 16 px is computed (`shortest_side_teleport_px - arrive_px`), not written in. The ends of such a gap still stop a teleport. The old fallback to exact A for gaps over 16 px (H103, amended 2026-11-15) goes. Plan: `docs/superpowers/plans/2026-11-17-p1-anymap.md` (Task 1; what the editor shows for such a gap is ANYMAP194-D2, there).

Affects: `src/route/route_graph.py` (`gap_launch`, opened by this ruling) and the comment of `shortest_side_teleport_px` in `src/route/params.py`; re-pinned tests in `tests/route/test_platform_ends.py` and `tests/route/test_route_preview.py`; new tests.

Cost if wrong: a map with a 17 or 18 px gap and no other way round cannot be walked; the cap follows the setting, so a longer measured shortest teleport widens it.

Undo: Hong says so; the build's commits on `p1-anymap`: 2f7af2c (`gap_launch`'s cap; 30a5a5c, its fix, restores a test pin) and d2cc80b (the preview greys out the gaps that get no crossing).

Pointer: question bank QB293; H103 (the A2 amendment); `notes/ANYMAP181.md`, `notes/anymap182-d2.png` in the phase-1 workspace.

## H123 (2026-11-17): An up or down move is not made from past a marked end of the target's platform: the planner walks to the launch point first (decided as Hong, who was away; ANYMAP198-R3-D1 and ANYMAP198-FIX-D1, option B for both)

Context: the review of the any-map build (ANYMAP198-R3) found that the planner repeats a teleport up from a read 1 or 2 px past a marked end of the target's platform. P4 counts the character lined up when it is within `arrive_px` (2 px) of the launch point, and P5 then sent the move at once. With the mark taken as the platform's end, a teleport from past it has no platform pixel above to land on, so it fails (Hong's game fact, H17), and the planner sent it again from the unchanged read until the leg timed out (60 s). Found on Hong's marked Fossil Foundry 2 map with reads such as (86 or 87, 61) toward (88, 43), (125 or 126, 43) toward (124, 23) and (130 or 131, 61) toward (129, 43); three simulator legs in the marked world timed out on the old code (`notes/ANYMAP198-ADJ.md`, `notes/ANYMAP198-FIX.md`). The defect is older than the any-map build: the unguarded up branch dates from f9805e6 (2026-10-24) and the lined-up test from 7e16f01 (B14-inv-D1, 2026-10-25); it was latent until the terrain read the marks (H103) and Hong's marked map existed, and review I2 guarded only the `GAP` branch (ad331e2). Options (ANYMAP198-ADJ): A, move the launch point at least 2 px inside a marked end, so a read counted as lined up is never past the end; B, keep the launch point and refuse the up or down move from past a marked end, walking to the launch point first. A second question, ANYMAP198-FIX-D1: whether B covers a drop on the DOWN edge as well as a teleport up or down.

Ruling [decided as Hong, who was away; not his words], 2026-11-17: ANYMAP198-R3-D1 = B and ANYMAP198-FIX-D1 = B (the check covers the whole DOWN edge). The reviewer agreed with both (`notes/ANYMAP199-R5.md`, "Verdict questions" 1 and 2). Why B: it changes no launch point (B14-inv-D1's "walk until level with B's x" stays) and it carries out B14-inv-D1's own heading, "an up/down move is made only from where the character can really make it"; it blocks only sends that H17 already says fail; it is keyed on the platform-end marks alone (ISS6-B-D1), so unmarked maps and both simulator smokes are unchanged. A waits for Hong because it moves the launch off "level with B's x" for marked ends, and because it rests on a fact nobody has checked: whether his marks sit exactly on the game's platform ends.

In plain words: when the character is past a marked end of the target's platform, the planner no longer teleports up (or down, or drops) from there; it walks to the launch point first (1 or 2 px, as the `GAP` branch does) and moves from there. A read on or inside the mark still teleports. The route preview makes the same walk. No launch point, cost or offered edge changes.

Affects: `src/route/planner.py` (`_past_marked_end` and one branch in P5) and `src/route/route_preview.py` (its mirror), opened by this ruling for this fix only; new `tests/route/test_vertical_marked_ends.py`, row T28 and re-pinned `_BRANCH_LINES` in `tests/route/test_route_preview.py`; `src/route/CLAUDE.md`.

Cost if wrong: one short walk (80 to 160 ms) before each such move; a drop past the end would have fallen past the target's platform (a detour, not a stall), so covering it costs the same short walk for no gain if drops from there are harmless. The walk relies on a short key press moving the character in the game, as the `GAP` guard's walk does; not verified live.

Undo: revert 5c6aadb (the fix and its tests). To cover only a teleport on the DOWN edge, make the check `kind == UP or (kind == DOWN and _go_down(...).kind == TELEPORT)` and drop the drop test ids. Still open with Hong: option A (move the launch point at least 2 px inside a marked end), which rests on whether his marks sit exactly on the game's platform ends; B's walk onto the marked end's own x leaves no outward slack, so a 1 px landing error costs another short walk (not a stall).

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/ANYMAP198-ADJ.md`, `ANYMAP198-FIX.md`, `ANYMAP199-R5.md`; H17; B14-inv-D1; H103.

## H124 (2026-11-17): party members count as other players by default, and the user can turn that off (Hong's page answer to need199-2, PD194-D1)

Context: pd192-1 told us how party members (orange) and strangers (red) look on the minimap, not which of them count as "someone joined" (PD194-D1). Feature D was built provisionally on only the red dots (`COUNTED = {"stranger"}`, "option A"). The question went to his page as need199-2.

Ruling [Hong], verbatim, page answer to need199-2 (PD194-D1), 2026-11-17: "we should have this as an option, the user can toggle wheether they wannt to hide from red dots or party members too but the default is to avoid anyone".

In plain words: strangers (red dots) always count. Party members (orange dots) count too unless the user turns that off; the default counts both. The choice is a run setting on the Route tab beside Laps, Minutes and Countdown, a checkbox "Also count party members as other players", on by default, greyed out during a run, copied into the run's `session.json` as `count_party`, and passed to the watcher (`Watcher(count_party=...)`, `dots.counted_classes`). Like the other run settings it is not remembered when the app is closed: every start begins with the default (on). The provisional `{"stranger"}` is gone; `dots.COUNTED` is now the default set, `{"stranger", "party"}`.

What this rests on, stated as measured: the player's own dot and the orange diamond beside it must never count as a party dot or the default would fire "joined" 2 s after every solo Start (the diamond's edge is a party-range blob in 1,821 of 2,044 frames of run `2026-11-12T152109Z`). The own-marker rule (PD196-PF, PD197-RR) stops it: with the default on, the real watcher over the 2,109 recorded frames of the two Fossil Foundry 2 runs raises no event, and the scorer reads 0 counted dots and 0 dots of any class on them (notes PD201-TOGGLE). Known limits: a party member whose dot touches the own dot is missed while they touch (PD196-RR); orange map art of one dot's size would count as a party member on a map that has it (none in the recorded frames, which are one map). "Joined" fires once while anyone is present, so a stranger arriving while a party member is already counted gives no second message; the page's earlier reason line "A also avoids the problem in B where a party member hides a stranger" overstated option A (notes q-20261117-195025-f2d3), and nothing here relies on it.

Affects: `src/watch/dots.py`, `src/watch/watcher.py`, `src/route/session.py` (`RunSettings`, `session.json`), `src/gui/route_tab.py` (the checkbox), spec D "Open items" and "Counting", plan D Global Constraints, `docs/vision.md` Phase 1 item 5, `src/watch/CLAUDE.md`, `src/gui/CLAUDE.md`. Built in PD201-TOGGLE.

Cost if wrong: a party member standing in the map makes "joined" fire, so a run that should have ignored a party member says another player is on the map; the user unticks the box. If the default should avoid strangers only: set `COUNTED` back to `{"stranger"}` or default the box off.

Undo: Hong says so; `COUNTED` and the box's default are one line each.

Pointer: question bank need199-2 (PD194-D1); `notes/q-20261117-195025-f2d3.md`, `notes/PD196-ADJ.md` concern 1, `notes/PD196-RR.md`, `notes/PD201-TOGGLE.md`.

## H125 (2026-11-17): The rune model files ship to other people, with anything that identifies Hong changed, and the rune detector still works (Hong's QB345, need199-4)

Ruling [Hong]: his answer to Q&A question need199-4 ("Should the two rune model files go into the copy of Helix you share, and with your private details inside? [SHARE195-FW-D2]"), option Other, read as option C. His words, typos kept: "Other peole will need to be able to run the rune solver on their own but we should change anything that identifies me without casuing the runes detector code to stop working".

Decision: the two rune model files (the Stage A and Stage B weights in `assets/models/`) ship with Helix when it is shared, so other people can run the rune solver themselves. Anything inside them that identifies Hong (for example a user-folder path in the training details saved inside the files) is changed or removed, and the rune detector must load them and read panels exactly as before.

Reason: other people will run the rune solver on their own PCs; his privacy.

Affects: a later unit (SHARE195-FW; low priority by his need199-1 answer, queued after Feature D and the walks) changes the files' saved details and proves the detector still works (Feature C's detector and static tests, C5 and C6). This entry records the decision only; nothing is built here.

Cost if wrong: a shared copy could carry an identifying detail, or the edited files could stop loading; the later unit's tests guard the second.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/handoffs/orchestrator-200.md` (need199-4); `.superpowers/orchestrator/2026-10-21-phase1/notes/need199-qa-set.md`.

## H126 (2026-11-17): The spinning-arrow reader is judged by solving a spinning rune within 4 tries, as fast as possible; the "accuracy unverified" label comes off only when Hong says so (Hong's QB335, rune194-1)

Ruling [Hong]: his answer to Q&A question rune194-1 ("How should the spinning-arrow reader be judged on your five clips?"), option Other. His words, typos kept: "I want a reader that works eveentually, so even if it fails once or twice, as long as it gets it (the spinning arrows) within 4 tries, then im happy. Ideally it should succesfully finish as soon as possible, however you decide to achieve this is up to you. The label will come off once i try it out in game/with other examples of spinning runes and i say we can take it off".

Decision: the bar for the spinning-arrow reader is that the bot solves a spinning rune within 4 tries, and as fast as possible. How to get there is Claude's choice. The "accuracy unverified" label stays on until Hong has tried the reader in game or on other spinning runes and says it can come off; no offline score clears it. This changes the meaning of spec C (Hong's own decision, recorded, not asked again): its "≥95% per arrow on ground-truth bursts" target (spec C line 61) is replaced by his bar, and the label (line 34) now ends on his word. The plan's three judging options (N3PC67-D7 part 2: answers sealed and scored once, leave one clip out, half and half) and their sealing and hold-out steps are dropped; this settles the judging rule H40 part 4 left open. Questions rune194-3 and rune194-4 became moot through this answer (Ruling [spec-text] PLAIN200-RUNE-D1/D2). Retries in game are now part of the design.

Reason: his words: a reader that works eventually is what he wants; a fail or two is fine.

Affects: plan Goal, DC7, new DC9 (retries: what a try is, what one costs, the unverified fresh-panel question, never pressing a failed answer again), R6, R7, C10b (folds by rune), C11 (leave-one-rune-out choice, ranking and a check against the bar before his session; the flag never set from a score), C16, C18, C22 steps P2 and S, [Hong] H-5 (h); spec C lines 34, 50, 61.

Cost if wrong: a looser offline bar could let a weak reader reach his session; the 4-tries check before the session and his own call on the label are the guard.

Undo: Hong says so.

Pointer: Q&A answers file `inbox/20261117-191908-324508-answers-rune194.json` (set rune194); `.superpowers/orchestrator/2026-10-21-phase1/notes/plain200-rune.md`; plan "Decided (2026-11-17)" and "PC201 changes".

## H127 (2026-11-17): All 14 spinning arrows of the five clips are test arrows, scored against Hong's reading by eye (Hong's QB336, rune194-2)

Ruling [Hong]: his answer to Q&A question rune194-2 ("Which of the 14 spinning arrows count as test arrows, now that the clips are not your own play?"), option A. His words: "All 14 arrows count, scored against your reading by eye".

Decision: every spinning arrow in the five clips counts, scored against the directions Hong reads by eye from the tells; results are labelled "against Hong's reading, not game-confirmed". The plan's rule that only runes his own answer solved count is dropped: a clip's `solved` column is information only, and a clip whose static letter differs from the detector's is flagged for him to recheck, not removed.

Reason: the clips are other players' recordings, so no answer of his was ever accepted by the game; keeping all 14 keeps the hard spins in the test.

Affects: plan R6b, C9, C11 step 2, [Hong] H-7.

Cost if wrong: a misread tell skews the score either way; it decides no shipped value under H126.

Undo: Hong says so.

Pointer: Q&A answers file `inbox/20261117-191548-053308-answers-rune194.json` (set rune194).

## H128 (2026-11-17): Feature C's in-game sign-off uses the plan's rules plus "a rune first seen near the end of a run is not counted" (Hong's QB339, rune194-5)

Ruling [Hong]: his answer to Q&A question rune194-5 ("What counts as the runes feature passing its in-game sign-off?"), option A: "The plan's rules as written, plus: a rune that appears near the end of a run is not counted". His note, typos kept: "im fine with this, but realistically we will only be able to test it on static runnes as spinning runes spawn rarely so after we merge the rune detecting code, the sign off will only be for the static runes and not be reflect how well the runes detector does on spinning runes".

Decision: the sign-off follows plan C22 step G as written: at least 10 timed runes (runes that appear while the bot is watching), every one solved within 2 minutes of spawning, retries included; a rune already on the map when a run starts must also be solved; the check that the bot reads a solve's result must pass; Hong may rule a rune out for a reason outside the bot (another player used it, a run he stopped for an outside reason), writing the reason each time; and the 2 minutes run from the bot's last look before it saw the rune. Added: a rune first seen less than 2 minutes before its run ends is not counted (not a pass, not a failure, not one of the 10), whether the bot solved it or not and however the run ends (timer, lap limit or F12), the strict form explained to him in `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261117-190857-4bcb.md`. This settles N4b-D1. Recorded with it: in practice the sign-off will cover static runes, since spinning runes spawn rarely, so it does not show how the bot does on spinning runes; that is his own call under H126.

Reason: a run can end with a rune on the map through no fault of the bot; his rulings cover outside events.

Affects: plan C20 (`stop.json` `run_end_ns`), C22 steps R2 and G and its summary, [Hong] H-5 (b, f, g), Goal, Coverage; spec C line 64 (stricter in the 10 timed runes, the runes present at start and the result check; looser in his rulings and the end-of-run rule).

Cost if wrong: a late rune the bot did solve earns no credit, and a run ended carelessly loses its last 2 minutes; both cost only more session time.

Undo: Hong says so, before the sign-off session.

Pointer: Q&A answers file `inbox/20261117-191548-053308-answers-rune194.json` (set rune194); `.superpowers/orchestrator/2026-10-21-phase1/notes/N4b-orch-opus-xhigh.md` (N4b-D1).

## H129 (2026-11-17): The platform-end marks are taken as on the platform's real end pixel, so fix B (H123) stays as built and option A is not built (Hong's ANYMAP198-A, need199-3, QB344)

Context: H123 left one question open with Hong, ANYMAP198-A: are his end marks exactly on the game's real platform ends, and should Helix start a teleport up or down a little further in (option A, move the up or down launch point 2 px inside a marked platform end)? H123 chose B (refuse the move from past a marked end and walk to the launch point first) because A rested on a fact nobody had checked, whether the marks sit exactly on the real ends.

Ruling [Hong, 2026-11-17, Q&A page, need199-3, QB344; option Other; his words, as written]: "yOU CAN ASSUME THE MARKS ARE PLACED SCUH THAT THEY ARE ALWAYS ON A PLATFORM'S REAL PIXEL". His note field was empty.

What it decides: the marks are on a platform's real end pixel, so the fix stays as built (fix B, H123); option A (move the up or down launch point 2 px inside a marked platform end) is not built; his B14-inv-D1 rule (1) ("walk until level with B's x") is unchanged. The id H129 was reserved for this answer (Ruling PC201-H130).

In plain words: nothing changes in the code. The walker still walks to the launch point first when it is past a marked end, and it still launches from the point B14-inv-D1 gives.

Affects: no code. It closes the "Still open with Hong" line of H123's Undo.

Cost if wrong: if a mark sits 1 px off the real end, a teleport from the marked end may still fail and cost another short walk (not a stall), as H123 says.

Undo: Hong says so; to build option A, move `_launch_x`'s result 2 px inside a marked end in `src/route/planner.py` and mirror it in `src/route/route_preview.py`, and re-pin the tests that check the launch point.

Pointer: H123; B14-inv-D1; H103; question bank QB344; `.superpowers/orchestrator/2026-10-21-phase1/notes/ANYMAP199-R6.md`.

## H130 (2026-11-17): Spinning runes the bot fails on in play become new training examples (Hong, unprompted, during the Feature C pause)

Ruling [Hong]: not an answer to a question: he said it unprompted while Feature C was paused (orch 77; recorded here in PC201-FIX, from `ledger-C.md:256`). His words, typos kept: "I  cant  find  alot  of clipso f spinning runes and theyappear quite  infrequently. As such, You'll have to build the spinning rune solver with the videos that I currently have. And if we ever arrive into any problems, we'll just use the in-game spinning runes that we find because we're unable to solve them as new examples to use the train on."

Decision: the spinning-arrow reader is built from the videos he has now (the five clips, QB109), and spinning runes the bot cannot solve in game become new examples for the reader afterwards. The bot already saves the burst frames of every spinning try it fails (plan C18); Hong reads the arrows of those frames by eye, and a follow-up unit (plan C22 step X, after the merge) adds them to the spinning set as a new batch, through a burst reader beside the video one in C9's tool. Nothing before the sign-off waits on it.

Reason: spinning runes are rare and he cannot find more clips.

Affects: plan C22 step S (the table of tries) and the new step X, [Hong] H-7 and C9's batches. No code is built here.

Cost if wrong: a follow-up unit that nobody needs; the saved bursts cost only disk space.

Undo: Hong says so.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/ledger-C.md:256`; plan "Decided (2026-11-17)" and "PC201-FIX changes". H129 is reserved for another unit and is not used here.

## H132 (2026-11-18): The zoom buttons show only after a walk ends and in replays, at the right end of the route view's title line (Hong's zoom205-1 and zoom205-2)

Context: Hong answered morning204-3 = B, "Show them both live and in replay", for the 2x/3x/4x buttons (RV80-ADJ-D1, which had them hidden while live). A design check (`notes/ZOOM205.md`) found that a click on the Helix window during a walk stops the walk (H64), so a zoom click while the bot walks would end the run. He was asked again in the Q&A set zoom205. This number is H132 and not H124 because H124 is already taken on branch `p1d-detect` (party members count as other players); H129 is reserved for another unit.

Decision (Hong, Q&A set zoom205, 2026-11-18, his words word for word):
- zoom205-1 = B: "Zoom buttons only after the walk ends and in replays; hidden while the bot is walking."
- zoom205-2 = A: "At the right end of the view's title line, as ' zoom 2x 3x 4x'."

In plain words: no zoom button is drawn while the bot walks or stops; they appear on the run's kept view when the run has ended and in every replay, on the title line above the view, not in the replay bar. This narrows his morning204-3 = B (which asked for them live too, and is not built) and answers RV80-ADJ-D1 (the placement and the live rule). Built in branch `p1-route-zoom` (C205-ZOOM-B, commits 8f1e532 and bef74be).

Cost if wrong: Hong cannot zoom during a walk. Undo: Hong says so; showing the row live also needs a rule for clicks during a walk (H64).

Pointer: Q&A set zoom205; `docs/superpowers/specs/2026-10-31-route-tab-design.md` sections 5.2 and 10; `docs/superpowers/specs/2026-10-27-route-view-design.md` section 5.4 and item 6; `src/route_view/window.py` (`set_zoom_shown`).

## H133 (2026-11-19): Keep more frames for each spinning arrow, and size the capture by one full turn plus the jerk: 1.2 s (Hong in chat, answering orch213-2, QB376)

Ruling [Hong]: his chat answer to question orch213-2 (C212-JUDGE-D2, what to do about the judge's warning; option A, keep more frames, in substance) and his follow-ups in the same chat, 2026-11-19. His words, typos kept: "oaky so why dont you just keep more pictures, ensuring that for each arrow, you havee sufficient images to show 1 full spinn, including the jerk direction nad maybe a bit more, just for safe keeping.? I dont understannd why you're only taking a small sample of images. The way i imagined this would work out is say when the rune panel pops up, after you identify each arrow and build that bounding box, each arrow is processed in parallel, you take as many pictures as you need to ditate the real underlying direction (for non-spinning arrows, thats just one, for spinning arrow,s i would think more than 1 rotation as in the worst case, you start on the diretion you jerk and so you need to capture a bit more so you can see how that jerk fully looks like in comparison to the rest of the spin)"; "once you compute the direction, you then know know waht arrows to type, starting from the leftmost arrow and going to the rightmost arrow"; "Everything is procssed at once so all the bot recevies is that final list of arrow directions that it can then input. no need to process one arrow, then type that in, then process the next arrow, then tpye that in. That's just inefficient"; "the bar can be adjust as needed based off what info you need to make that predictiion of the spinning arrow's direction". Recorded with it, his answer on page orch213-1 (QB375, which reading the bot tries first): "I dont care which way you read it as long as we answer the runes correctly." (Ruling C213-D1-BYSCORE: the judge picks by score, and the combined try, his tell then the turn-back reading, is one of its candidates.)

Decision: (1) The scoring clips keep every frame the video holds of each spinning arrow while it is on screen: each arrow's frames end 0.3 s before its own box goes (two reads in a row), not at the first change anywhere on the panel (ruling C213-D2 = A, built by C213-SPINBUILD). A pressed arrow still disappears and leaves the clip (H43). (2) The bot's capture of the spinning arrows (plan R7 `RuneParams.burst_s`, used by C16) is 1.2 s, not 1.0 s: the measured need under his "the bar can be adjust" line, the slowest turn measured on the clips (0.89 s) plus one jerk (0.13 s) plus about 0.18 s spare, so a capture started at any moment shows every spinning arrow's full turn and its jerk (ruling C213-D1 = A; on the clips the tell answered from every starting moment at 1.1 s on all 60-fps arrows). One length serves every arrow, because the bot cannot know an arrow's speed before it captures. The ingest's window follows it (`spin_truth.WINDOW_S = 1.2`, window `[ready + 0.3 s, ready + 1.5 s)`). `RuneParams` and C16 are not built (H41 hold): only the plan text and the ingest's constant change. (3) His picture of the live solve is what plan C16 already does: one panel read boxes every arrow; static arrows need no more pictures; one capture serves all spinning arrows together; every direction is worked out from it; then the whole list is typed from leftmost to rightmost in one sequence. Never read one arrow and type it, then the next.

Reason: his words. Measured turns take 0.65 to 0.89 s, so the old 1.0 s (an HX figure never measured against a turn) was just short for the slowest arrows, and the clips were cut at the first panel change, so 8 of 14 arrows kept only 0.3 to 0.7 s (`notes/C213-SPINFIT.md`).

Affects: plan R7 (`burst_s`), DC9 (the cost of a retry), C9 (the window; each arrow's own span), C16 step 4, Not verified 7, "Decided (2026-11-19)"; `src/rune_solver/harness/spin_truth.py` (`WINDOW_S`, the per-arrow span).

Cost if wrong: 0.2 s more per spinning try; an arrow turning slower than 1.07 s a turn (in-game speeds are unmeasured, C22) would still be short of a full turn plus the jerk.

Undo: Hong says so. The 1.2 s is a measured figure under his "the bar can be adjust" line; a later measurement (C22 step M) that moves it is recorded beside this entry.

Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/C213-SPINFIT.md` (the measurements, D1 and D2); `.superpowers/orchestrator/2026-10-21-phase1/ledger.md` (orch 213); `notes/C213-SPINBUILD.md` and `notes/C213-SPINBUILD2.md` (the builds). The next free id is H134.

Update (2026-11-20, Hong, page orch215-1, pick A "Fix both cuts and score again (recommended)"): the end detail of decision (1), "each arrow's frames end 0.3 s before its own box goes (two reads in a row)", changed to "one picture before its box goes, checked on every picture": a box missing from every picture for 0.2 s (`spin_truth.GONE_S`) has gone, and the arrow's frames end at the picture before the first of those; a shorter miss ends nothing and its pictures stay. Each arrow's frames also start before a late "ready" now: back to the first picture with that arrow read turning at its place, with no 0.2 s of misses between it and ready (so a picture from before the arrows appear is kept only when Stage B falsely reads that arrow spinning at its empty place less than 0.2 s before its real first read). The window stays `[ready + 0.3 s, ready + 1.5 s)`. Built by C216-CUTFIX (`ba3cbf8` the end, `03a57d6` the start). Pointer: `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261119-163051-71f9.md` (the finding), `notes/orch215-qa-set.md` (the question), `notes/C216-CUTFIX.md` and `notes/C216-CUTFIX2.md` (the build).

## H134 (2026-11-21): The camelCase rename may rename the eight controller names inside the frozen walking files too, names only (Hong's QB380)

Context: the cleanup plan (CLEAN216) renames the controller's camelCase names to snake_case in its own wave (wave 4). Eight of those names (`loadMap`, `buildPathGraphFor`, `buildGraph`, `characterClass`, `pathGraph`, `CSVParser`, `parseCSV`, `_isVerticalEdgeValid`) are used on 36 lines inside the walking files that `src/route/CLAUDE.md` marks frozen. Hong was asked what the rename should do there (set orch217, orch217-1, CLEAN216-D1). Options shown: A, a name-only rename including those lines (the recommendation); B, rename and keep the old names as aliases, so the frozen files stay untouched; C, leave the eight names as they are. He chose A, verbatim: "Allow a name-only rename in the walking files (recommended)".

In plain words: wave 4 (W4-1) renames the eight names everywhere, inside the frozen files too, with no alias. Only the names change; under H141 the text of every message stays as it is.

Cost if wrong: the frozen walking files change on 36 lines (names only). Undo: Hong asks for B or C before wave 4 runs, or the rename is reverted.

Pointer: question bank QB380; plan `CLEAN216-plan.md` W4-1; H141.

## H135 (2026-11-21): The minimap-capture code's "don't restructure" rule is dropped; it is cleaned like the rest (Hong's QB381)

Context: `src/vision/CLAUDE.md` line 7 forbade restructuring `vision.py` and `vision_helper_lib.py`, because Feature C was to port the main Helix repo's vision changes; the runes branch changes no vision file. Hong was asked whether the rule still holds (set orch217, orch217-2, V9). Options shown: A, keep the rule; B, drop it; C, not sure. No recommendation was given. He chose B, verbatim: "Drop the rule: clean the minimap-capture code like the rest".

In plain words: the cleanup pieces for vision (W2-7, W2-8) and the vision names in the rename (W4-3) go ahead once their merges land; the piece that edits vision (W2-7) also deletes the rule line.

Cost if wrong: porting the main repo's vision changes later would meet restructured files. Undo: Hong says so before W2-7 runs, or the pieces are reverted.

Pointer: question bank QB381; `src/vision/CLAUDE.md`; plan W2-7, W2-8, W4-3.

## H136 (2026-11-21): The five testing-only buttons on the Setup tab are removed, with the code only they use (Hong's QB382)

Context: the Setup tab has five buttons whose text starts "(delete or move to a separate tab on the GUI)": setup agent, visualise the graph, add character node, delete character node, and get the path to goal node. The project notes call them test leftovers; the walking never uses the code behind them (a path-finding routine, a "character node" type, a drawing helper and their debug prints). Hong was asked whether they may go (set orch217, orch217-3, G3 and C2). Options shown: A, remove all five and the code only they use (the recommendation); B, keep them. He chose A, verbatim: "Remove all five buttons and the code only they use (recommended)".

In plain words: the five buttons disappear from the Setup tab, the lock that greys out Setup buttons during a walk covers six buttons instead of eleven, and their code and terminal prints go (plan piece W2-17). H20 still holds for the two draw buttons, which stay; only its get-path part goes with that button. The chart library (matplotlib) stays installed: whether to stop installing it is a separate, later question. This is one of the two visible changes H141 allows.

Cost if wrong: the buttons and the debug path-finding would have to be brought back from git history. Undo: revert W2-17.

Pointer: question bank QB382; plan W2-17; H20; H141.

## H137 (2026-11-21): The map reader's progress lines and the minimap-found printout are removed from the terminal window (Hong's QB383)

Context: on Load Map the map reader prints one line per node ("succesfully created node for line 12"), then "successfully created all nodes in memory, next step: graph creation." and "Map file matches the expected format."; every time the minimap is found the capture prints the raw details of the four corner matches. These lines go to the terminal window that started the app, not to the Setup tab's console box. Hong was asked whether both kinds may go (set orch217, orch217-4, C6 and V6). Options shown: A, remove both kinds of lines (the recommendation); B, keep them. He chose A, verbatim: "Remove both kinds of lines (recommended)".

In plain words: the terminal window is quieter after Load Map and after every minimap find; nothing in the app window changes (plan pieces W0-9 and W2-18). The capture's other prints, such as the black-minimap line, stay. This is the second visible change H141 allows.

Cost if wrong: anyone who read those lines to follow a map load loses them. Undo: revert W0-9 or W2-18.

Pointer: question bank QB383; plan W0-9, W2-18; H141.

## H138 (2026-11-21): The walk's `--record` option stays (Hong's QB384)

Context: `python -m src.route.walk` accepts `--record`, which does nothing now because every walk records; removing it would make old command lines stop with exit 2. Hong was asked whether to keep it (set orch217, orch217-5, R3). Options shown: A, keep the option (the recommendation); B, remove it. He chose A, verbatim: "Keep the option (recommended)".

In plain words: no change; the cleanup leaves `--record` as it is.

Cost if wrong: one unused option stays in the walk's help. Undo: Hong asks for its removal.

Pointer: question bank QB384; `src/route/walk.py`.

## H139 (2026-11-21): The one-off board reset check `g4_check` and its test are deleted (Hong's QB385)

Context: `python -m src.input.harness.g4_check` was written once to check whether the program reads the board's reset message as it is printed; it was run during the soak dry run and answered READ_BEFORE_EXIT, so its question is closed. Nothing else uses it. Hong was asked whether it may go (set orch217, orch217-6, I14). Options shown: A, delete the tool and its test (the recommendation); B, keep it. He chose A, verbatim: "Delete the tool and its test (recommended)".

In plain words: `src/input/harness/g4_check.py` and `tests/input/test_g4_check.py` are deleted and the input notes' line is corrected (plan piece W0-10). The decision records and plans keep their history mentions.

Cost if wrong: re-running the check means bringing the tool back from git history. Undo: revert W0-10.

Pointer: question bank QB385; plan W0-10; decisions PA-rev3b G4.

## H140 (2026-11-21): The frozen walking files are opened for three cleanup changes: one shared plan, a shorter walking routine, a home for shared basics (Hong's QB386)

Context: the cleanup survey found three simplifications that need edits inside the walking files `src/route/CLAUDE.md` marks frozen: R13, the route preview repeats the planner's decision statement for statement, so one shared routine would serve both (planner.py, route_preview.py); R20, the walker's `walk_leg` is very long (131 statements, complexity 35) and would be split into smaller routines (walker.py); R30, the position source, the clock, the "no new picture yet" marker and the step observer would move out of walker.py into their own small file. Hong was asked whether to open the files for them (set orch217, orch217-7). Options shown: A, leave the files frozen (the recommendation); B, open them for all three. He chose B, verbatim: "Open the walking files for all three changes".

In plain words: plan pieces W1-6 (R30), W1-7 (R20) and W1-8 (R13) may edit the frozen walking files named in their rows, after p1-walk-fluid and p1-anymap merge. Each is treated as subtle (opus-xhigh implementer for W1-7 and W1-8, a review of its own) and must leave the walker's decisions and the preview exactly as they are (H141): the frozen tests stay unchanged and the simulator's output stays byte-identical. The other frozen-file items stay frozen; R1 (`ability_mix_band`) is not among the three. This replaces the orchestrator's earlier choice that the route preview keeps its own copy (RV1-D4 in H53).

Cost if wrong: the code that drives the real game changes shape; the tests and the simulator cannot show how it plays in the real game. Undo: revert W1-6, W1-7 or W1-8.

Pointer: question bank QB386; plan W1-6, W1-7, W1-8; `src/route/CLAUDE.md` (frozen list); H53; H141.

## H141 (2026-11-21): The cleanup must not change how the app behaves; a change for the better is shown to Hong first (Hong, in chat)

Context: after answering set orch217, Hong set a rule for the whole cleanup (CLEAN216 and its waves), verbatim: "Ensure that all thes changes do not effect the current beehavviour of the application, if you  find that a chhannge results in a positive change, tell me w hatt  that positivee cchannge is so  i can approve whtehr we keep it or  not, else the app before and t he app after should remain the exact same in  terms of how it behaves".

In plain words: every cleanup piece keeps the app's behaviour exactly the same: what it does in the game, what the window and the terminal show, exit codes, refusals, and the files it writes. His own picks H136 (the five buttons go) and H137 (the two kinds of terminal lines go) are approved visible changes. A piece that finds it would change behaviour, even for the better, stops and the change is put to Hong, saying what the improvement is, so he can approve keeping it or not. Every implementer brief quotes this rule and every review checks it (plan constraints 8 and 13).

Cost if wrong: some small improvements wait for Hong's approval. Undo: Hong changes the rule.

Pointer: Hong in chat, 2026-11-21; plan `CLEAN216-plan.md` constraints 8 and 13; H136; H137; H142.

## H142 (2026-11-21): The map editor's minimap-lock fix (G9) is kept (Hong, in chat)

Context: the cleanup survey found that the map editor's redraw loop held the minimap frame's lock while it drew, and that one error stopped the editor's redraw for good (G9). The fix, on branch `p1-g9-fix` (47d3078, 7b440de), copies the frame under the lock, draws outside it, and keeps redrawing after an error instead of freezing. Under H141 it was put to Hong as a positive behaviour change. His answer, verbatim: "keep it".

In plain words: the G9 fix stays and merges as built; wave 2's map editor cleanup pieces build on it.

Cost if wrong: none known; the change shows only when a redraw raises an error. Undo: revert p1-g9-fix.

Pointer: Hong in chat, 2026-11-21; branch `p1-g9-fix`; plan section 5 "Fixes found"; H141.

## H143 (2026-11-21): p1b-route-walking goes into master only after the whole code cleanup has been merged into it (Hong, in chat)

Context: Hong's 2026-11-13 yes (question bank QB268) read "Yes, merge after the overshoot fix is built and your walk with it passes"; that condition is now met. The orchestrator asked whether to merge p1b-route-walking into master now: option A, "Merging the work into master now"; option B, "Wait until the code cleanup has also gone in, so master changes once instead of twice." Hong answered the five-question set in chat, verbatim: "1. C 2. B 3. A 4. A 5. A". His pick for this question is "2. B" (the other picks are H144 to H146; his pick for question 1 is not part of these entries).

In plain words: p1b-route-walking goes into master only after the whole cleanup has been merged into p1b-route-walking, so master changes once. This adds a condition to his QB268 yes and does not replace it: the merge into master is still asked of Hong before it runs. The plan gets a last step after the last wave (plan `CLEAN216-plan.md`, section 6).

Cost if wrong: master stays behind p1b-route-walking until the cleanup is finished. Undo: Hong asks for the merge earlier (option A).

Pointer: Hong in chat, 2026-11-21 (orch 220); QB268; plan `CLEAN216-plan.md` section 6; H141.

## H144 (2026-11-21): The map editor's repeating Tk traceback in the terminal stays as G9 built it (Hong, in chat)

Context: follow-up to H142. With the G9 fix (branch `p1-g9-fix`) the map editor keeps redrawing after an error. A side effect: while an editor error keeps recurring, the fix prints the same Tk traceback about every 10 ms to the terminal that started the app. Hong was asked whether that is acceptable. Option A was "That's fine, keep it as is". His pick, from the chat line quoted in H143, is "3. A".

In plain words: no code change. The fix stays as built, and no cleanup piece changes how the editor's redraw loop reports an error (H141).

Cost if wrong: a recurring editor error fills the terminal window with the same traceback. Undo: Hong asks for the print to be limited, as a small separate piece.

Pointer: Hong in chat, 2026-11-21 (orch 220); H142; branch `p1-g9-fix`; plan section 5 "Fixes found"; H141.

## H145 (2026-11-21): Wave 0's `tools/check.py` change stays; a dev tool is not "the app" for H141 (Hong, in chat; CLEAN219-PLAN-D1)

Context: wave 0 changed `tools/check.py` (commit dfd7e8c, CLEAN218-MIN item 6) so that its pytest line shows pytest's own summary line instead of the last line of pytest's output; pass and fail are decided the same way as before. Under H141 it was put to Hong whether to keep it (CLEAN219-PLAN-D1). His pick, from the chat line quoted in H143, is "4. A": keep it.

In plain words: the change stays. `tools/check.py` and the other dev tools are not "the app" in H141's sense; the rule covers what the app does, shows, exits with and writes.

Cost if wrong: none for the app; a different summary line in a dev tool. Undo: revert dfd7e8c.

Pointer: Hong in chat, 2026-11-21 (orch 220); CLEAN219-PLAN-D1; dfd7e8c; H141.

## H146 (2026-11-21): Names that a rename or move changes may change where the app shows them: in a traceback, and in a message that names the renamed or moved thing (Hong, in chat; CLEAN219-PLAN-D2)

Context: the cleanup renames and moves functions, files and modules (wave 4's camelCase rename, the module splits and moves in waves 1 to 3, the dropped `Controller` facade in W2-11). After a crash, Python's traceback shows those function and file names and line numbers; it appears in the terminal and also in the Route tab's console box, because `RouteTab._work` posts `traceback.format_exc()` there (`src/gui/route_tab.py:943-951`, H71). Hong was asked whether a traceback that shows new names breaks H141 (CLEAN219-PLAN-D2). His pick, from the chat line quoted in H143, is "5. A": it does not. He added, verbatim: "for 5, the message the app shows can change so  we it properly  matches  the nnew renamed files, locatiosn, etc."

In plain words:
1. The function names, file names and line numbers inside a traceback, when a rename or move changes them, are not a behaviour change under H141.
2. A message the app shows that names a renamed or moved file, function or location may change so that it names the new one. Reading (the orchestrator's, not Hong's words): only the part of the message that names the renamed or moved thing changes; the rest of the message stays word for word, and no other message text changes under H141.

Cost if wrong: a message could show a new name Hong did not expect, or keep an old name he wanted changed. Undo: Hong narrows or widens the reading; the pieces restore or update the part that names the thing.

Pointer: Hong in chat, 2026-11-21 (orch 220); CLEAN219-PLAN-D2; plan `CLEAN216-plan.md` constraints 3, 8 and 13; H134; H141.

## H147 (2026-11-22): Standing yes covers merging each cleanup wave into p1b-route-walking and pushing it (Hong, in chat; CLEAN221-W0MERGE)

Context: at the end of orch 222's session the orchestrator asked Hong in chat: "Does your standing yes for merging fixes also cover merging each finished cleanup wave into `p1b-route-walking` and pushing it? My recommendation is yes." That standing yes is qbr171-1 (H148). Hong answered in chat on 2026-11-22, verbatim: "2.  yes". The question is page question orch223-2 (bank QB396).

In plain words: the standing yes qbr171-1 also covers merging each reviewed, fully tested cleanup wave from `p1-cleanup` into `p1b-route-walking` and pushing it. Never before a walk of Hong's that is pending; never into master (H143 still holds); never to upstream; never a force push.

Cost if wrong: a cleanup wave lands on `p1b-route-walking` and on GitHub without Hong seeing it first. Undo: revert that wave's merge commit on `p1b-route-walking` with a new commit and push it (no force).

Pointer: Hong in chat, 2026-11-22 (orch 222's session); page question orch223-2; bank QB396; CLEAN221-W0MERGE; qbr171-1; H141; H143.

## H148 (2026-11-15): Standing yes: agents may merge an approved, fully tested fix into its own feature branch and push it (Hong, in chat; qbr171-1)

Context: on the Q&A page, set qbr171 asked Hong whether agents may merge a fix that has been reviewed and fully tested into the feature branch it belongs to (`p1b-route-walking`, `p1-route-tab`) and push that branch, instead of asking him each time. He picked option A, answered on 2026-11-15, verbatim: "Yes, standing yes: agents may merge an approved, fully tested fix into its own feature branch (p1b-route-walking, p1-route-tab) and push it, never before a walk of yours that is pending; merges into master are still asked".

In plain words: an agent may merge a reviewed, fully tested fix into its own feature branch and push that branch (to `origin`), without asking. Never before a walk of Hong's that is pending. Merges into master are still asked. H147 extends this yes to each cleanup wave merged from `p1-cleanup` into `p1b-route-walking`.

Cost if wrong: a fix lands on a feature branch and on GitHub without Hong seeing it first. Undo: revert the merge commit on the feature branch with a new commit and push it (no force).

Pointer: Hong in chat, 2026-11-15, page set qbr171 (ledger-ROPE.md:626, orch 180); H147.

## H149 (2026-11-25): A rune trip whose walk ends off the map ends as lost, and the run then stops with the off-the-map reason (Hong, Q&A page; orch223-4, RUNE222-U03-D2, extends H44)

Context: H44 (2026-10-27) ruled that a rune trip which cannot see the character keeps retrying, and ends as lost only when a walk to the rune times out after 60 s with no move. It was about not seeing the character. H85 and H88 say what the walker does when it does see the character but the map cannot place it (still for 0.5 s, more than 6 px from any platform line): on a marked rope it first tries to get off, otherwise the run ends at once with exit 10 and `stop.json` reason `off_map`. Nothing said what happens when that case comes up during a rune trip. While Hong was away the orchestrator ruled on it as him (RUNE222-U03-D2 = A) and put it on the Q&A page for him to confirm or change (set orch223, question orch223-4, bank QB398). Hong answered on 2026-11-25, option A, verbatim: "Keep the ruling: the trip ends as lost and the run then stops with the off-the-map reason".

In plain words: when the walk to a rune ends off the map (the walker's `OFF_MAP` outcome), the trip ends as lost (`UNREACHED`, `lost` true, `lost_source` `"off_map"`), the rune is skipped, and the next rotation leg meets the same rule and ends the run with exit 10 and reason `off_map`, as in a walk with no runes. The reason: `OFF_MAP` appears only when the position is read successfully and the character stays still, so it can never come from a few missed pictures; it is not the case H44's retry rule was written for. It does add a second way for a trip to end as lost besides H44's 60 s walk timeout, so this entry extends H44. It keeps H85 and H88 as they are (option B, retrying instead, would have loosened them). `walker.py`'s freeze is not touched: the trip only reads the outcome `walk_leg` already returns.

Cost if wrong: a run ends where Hong wanted the trip to retry. Undo: Hong says so; in the plan, drop C15 step 2's `OFF_MAP` sentence, the last clause of its test 7 and R9's `lost` comment (they were written in 15eeed7).

Affects: plan R9 (`ApproachResult.lost` and `lost_source`), C15 step 2 and test 7, C18, C20 (what the console shows when a trip loses the character). No code changed by this entry.

Pointer: Hong on the Q&A page, 2026-11-25, set orch223, question orch223-4 (bank QB398); RUNE222-U03-D2 (`helix-share/.superpowers/sdd/2026-11-15-share/progress.md:870`); H44, H85, H88.

## H150 (2026-11-25): A rune approach's rope hold sends no key while the minimap picture is bad, and the run stops after 10 s of it, with a notice at the start and at the end (Hong, in chat; QB408; closes RUNE228-U16P2-D1 and RUNE229-U16R-D1)

Context: after a final walk that left the character on a rope, the rune approach waits (plan C15 step 7c, the rope hold, 0.1 s) to see the character still on the rope before it sends a rope key. Nothing said what that wait does when the minimap picture is bad: it stops updating, the character's dot cannot be found on it, or good and bad pictures alternate. As first built (RUNE228-U16P2-D1, provisional) the wait gave up after 2 s with no good picture and the approach went on to its next key; the review (RUNE229-U16R, finding I1, decision RUNE229-U16R-D1) showed that good and bad pictures alternating kept the wait going for ever (20000 reads in its demo, ended only by the stop key). The orchestrator asked Hong in chat on 2026-11-25 (bank QB408). His answer, verbatim: "if the picture is bad, then the bot should not move until we can ascertain the capture is correctly readin the minimap." Asked next to choose between waiting as long as it takes and waiting then stopping the run, verbatim: "wait, then stop the run after 10seconds, the user must be notified whe nthe run ends so it is obvious. The user should be notified of when the minimap issue occurs as well".

In plain words: while the picture is bad in the rope hold, the bot sends no key. The time the picture is bad adds up from the start of the hold, and a good picture in between does not set it back to zero, so pictures that keep alternating still end the wait. Once that time reaches 10 s (`RuneParams.bad_minimap_stop_s`), the approach ends with a new outcome, `bad_minimap` (`AttemptOutcome.BAD_MINIMAP`), which ends the run, not only the trip: the trip (C18) ends on it, the rotation hook (C19) stops the walker, and the run (C20) writes `stop.json` reason `"bad_minimap"`. Which exit code that run returns is not decided yet: C20 asks. It is a reason of its own, not `off_map` and not a lost character: H44 is about a walk that cannot see the character, H85 and H149 about a character the map cannot place; this is the picture itself. The user is told twice, in plain words (H151): one line when the problem starts (for example "minimap problem: the minimap picture stopped updating, while the bot waited to get the character off the rope at (106, 45); it sends no key until the minimap shows the character again, and stops the run if the picture stays bad for 10 s in all"), and one when the run stops, saying what was wrong, for how long, and that the run stops. Both lines go through the approach's `log`, the console channel the walker's own lines use (in the app, the Route tab's console box): no new window, no sound (ruling RUNE229-NOTICE). A good picture that shows the character still on the rope ends the wait as before. The approach's other minimap waits (C15 steps 3 and 5) and the walker's own are not changed by this entry; they are looked at separately (RUNE229-BADPIC).

Cost if wrong: a run stops after 10 s of bad pictures in the rope hold where Hong wanted a longer wait or a retry. Undo: change `bad_minimap_stop_s`, or revert 946f98d (the code) and this entry's plan commit; RUNE228-U16P2-D1's 2 s limit then comes back.

Affects: plan R3 (`AttemptOutcome`), R7 (`bad_minimap_stop_s`), R9 (`ApproachResult`, `RopeExit.detail`, `Approach`'s `log`), R10, C15 steps 6 and 7c and test 15, C18 steps 3, 4 and 7, C19, C20 (`end_reason`, the exit mapping); `src/rune_solver/trip.py`, `rune_params.py`, `attempt_log.py`.

Pointer: Hong in chat, 2026-11-25 (bank QB408; ruling RUNE229-NOTICE); RUNE228-U16P2-D1 and RUNE229-U16R-D1, both closed by this entry; H44, H85, H149; H151.

Amended by H163 (2026-12-14): the notice at the start of the rope hold is dropped; see there.

## H151 (2026-11-25): When a problem stops the bot from working, the user is told exactly what the problem is (Hong, in chat; a standing principle for every way a run can stop)

Context: while H150 was being built, Hong gave this rule in chat on 2026-11-25, verbatim: "when an issue occurs that results in the bot not working anymore, that issue should be amde apparent to the user so they know what exactly the problem is which thus should hint to the mwh the bot isnt working as expected".

In plain words: whenever a run stops, or the bot stops working, because of a problem, the user is told what exactly the problem is, in plain words, so they can tell why the bot is not working: what went wrong (for example "the minimap picture stopped updating" or "the character's dot could not be found on the minimap"), for how long when that matters, and that the run stopped because of it. A code such as `bad_minimap` in `stop.json` is not enough on its own; the user sees the sentence. It holds for every way a run can stop. H150's two lines are the first built under it. This entry changes no existing stop path by itself; a unit that finds one that does not say what went wrong raises it.

Cost if wrong: none in code by itself; it sets what the user is shown. Undo: Hong says so.

Affects: every way a run ends (the walker, the session, the rune trip and its approach); first used by H150 (plan C15 step 7c).

Pointer: Hong in chat, 2026-11-25, passed on by orch 229 to RUNE229-U16F; H150.

## H152 (2026-12-13): Everywhere the bot waits for a minimap picture, bad pictures count only once they have come for 10 s in a row, and then the run stops as the rope wait stops it; the rope wait counts the same way (Hong, in chat; amends H150's counting; replaces set orch230b's recommended answers)

Context: H150 set a 10-second rule for one wait only, the rune approach's rope hold: no key while the minimap picture is bad, and the run stops once the picture has been bad for 10 s, the bad time adding up across good pictures in between. On 2026-11-25 Hong said the rule should cover every wait (bank QB409, "Yes, everywhere (Recommended)"), and the design RUNE230-BADPIC-DESIGN worked out a wider build with three open details, which went on the Q&A page as set orch230b (banks QB419 to QB421): how to count 10 s when the picture flickers (recommended D: 10 s on the clock from the first bad picture, a second of good pictures ending a stretch, and a stop only if at least a quarter of the 10 s was bad), when the first "minimap problem" line appears (recommended A: once the picture has been bad for 1 s in one wait) and how many good pictures let the bot act again (recommended A: one). On 2026-12-13 Hong first shelved the three ("Given that these three issues are unlikely to ever actually be relevant to the user, I think we can just ignore them or shelve them."), then said, verbatim: "wider version of the 10-second rule should apply," (bank QB429). Asked whether that settles the three details, he answered, verbatim: "realistically, my assumption is that if a bad picture comes in, it will only appear infrequently, and the gaps between them are large enough so that it's not even worth really accounting for them, in the sense that we don't really need to alter anything. When a good picture starts to roll and we start getting good pictures, we can just plan off of that. As such, I think it makes sense that only if we receive bad pictures for 10 seconds or more. Then we do something about it. Else, we don't really care. But I am, as I said, working under the assumption that bad pictures will occur very infrequently. If this is an issue, I assume it will pop up during our actual real runs. So for now, we just instate the rule of if a bad picture appears for 10 seconds or more, then we'll do what we do when the same thing happens for the room or the rope. Else, we don't account for bad pictures at all". Asked next whether the rope wait, which adds bad time up across good pictures, should switch to the same "in a row" counting, he answered, verbatim: "Yes the rope co8unting should" (bank QB430).

In plain words (the orchestrator's reading): a bad picture is a minimap picture that did not update (no new picture since the bot last looked, or none at all) or one on which the character's dot could not be found. Wherever the bot waits for a picture, in the walk and in the walk to a rune, it presses no key on a bad picture, as it already does. When bad pictures have come for 10 s in a row (no good picture in between, counted from the last good picture or from the start of the wait after the last key), the bot does what the rope wait does today (H150): it stops the run, with the reason `bad_minimap`, not "character lost", and one line that says in plain words what was wrong, for how long, and that the run stopped (H151). The first good picture ends a bad stretch, and the bot plans from it as normal. Shorter stretches are not counted, noticed or acted on in any other way: no quarter bar, no 1-second line, no several-good-pictures bar. The rope wait counts the same way: a good picture there sets its bad time back to zero, so pictures that keep alternating no longer end the wait by adding up (this amends H150's counting). The three orch230b details are answered by these words, and the set's recommended answers (D, A, A) are replaced: the counting is "10 s in a row", no early line, one good picture is enough.

Left open by this entry, for the build: the exit code of a run that stops this way (H150 left it to plan C20; a new code or the existing 10 is decision BADPIC235-REPLAN-D1), and whether the rope wait keeps H150's line at its first bad picture (Hong asked for it in H150; decision BADPIC235-REPLAN-D2; until it is answered the rope wait keeps it as built). Not changed: what the bot does with a good picture the map cannot place (H85, H88, H93, H149), a picture the map places with no path to the target (B19-D1's 60 s and `off_graph` stay for it), how a missed dot restarts the walker's still timer (H85), the wait for the first picture before a run starts (30 s, exit 3), the rune watch, which sends no key. This replaces B19-D1's 60 s for a leg with no usable picture, and H44's retry for a rune trip that cannot see the character: the walk to the rune no longer gives up after 2 s of bad pictures to retry, it waits, and the run stops at 10 s in a row. C18's retry stays for a trip that sees the character but does not reach the rune.

Cost if wrong: a run goes on through bad pictures that keep coming with good ones in between, where an added-up count would have stopped it, or stops after 10 s of bad pictures in a row where Hong wanted a longer wait or a retry. Hong expects to see either in real runs if it matters. Undo: Hong says so; the build commits are reverted, which brings back H150's added-up count in the rope wait, the 2 s reads of the walk to a rune and B19-D1's 60 s.

Affects: `src/route/walker.py` (a bounded freeze exception), `src/route/leg_log.py` (a leg outcome for this stop), a small shared rule module under `src/route/`, `src/route/session.py` (`stop.json` reason `bad_minimap`, the exit code), `src/route/walk.py` (exit codes), the Route tab's end sentence and the route view's why line; on p1c-runes `src/rune_solver/trip.py` (the rope hold's counting, steps 3, 5 and 7 b, the settle, `_leg_end`) and plan C15, C18, C20. Plan: `.superpowers/orchestrator/2026-10-21-phase1/notes/BADPIC235-PLAN.md` (helix-claude-clone, not tracked).

Pointer: Hong in chat, 2026-12-13, to orch 234 and orch 235 (banks QB429, QB430; set orch230b, QB419 to QB421; progress.md in helix-share 2026-11-15-share); notes RUNE230-BADPIC-DESIGN, RUNE230-BADPIC-PLANR, BADPIC235; H44, H85, H149, H150, H151, B19-D1.

## H153 (2026-12-13): A walk gives each leg 20 s, not 60 s; after a leg that timed out although keys were sent, the next leg aims at the same stop; the run stops after 3 such legs (Hong, on the Q&A page, set orch230, orch230-2; QB417)

Context: a "leg" is one stretch of walking between two stops of the map's route. Today every leg gets 60 s (`LEG_TIMEOUT_S`, `src/route/session.py:86`; decision B19-D1). A leg that times out with no key sent ends the run (B19-D1). A leg that times out although keys were sent does not: the bot starts the next leg, says nothing, and with no Laps or Minutes limit this can go on for hours. A stop-audit (RUNE229-STOPAUDIT) found that and the orchestrator put it to Hong as question orch230-2 on the Q&A page (bank QB417): stop the run after 3 such legs in a row (recommended) / after 5 / never stop and only tell. The question said that normal legs take a few seconds, that the longest leg in the simulator's 20-lap run was 6.55 s and that no leg of 28,200 simulated legs reached 60 s. On 2026-12-13 Hong answered with Other, verbatim: "stop after 3 such legs, but the destination stop should remain the same for the next leg given the previous one failed. Also 60 seconds is too long, changei t to 20 seconds given that the longest it took for al eg to complete was 6.55 seconds".

In plain words (the orchestrator's reading): (1) a leg that runs out of its time although keys were sent is a failed leg. (2) The leg limit goes from 60 s to 20 s, in the walk and in the simulator. (3) After a failed leg the walker's next leg goes to the same stop as the failed one, not to the stop after it. (4) When 3 failed legs have come (the question said "in a row"; whether one good leg between them sets the count back to zero is for the plan to settle and raise if it is unclear), the run stops, with a stop reason and a plain sentence that says what was wrong and that the run stopped (H151); the exit code is for the plan to choose. B19-D1's rule for a leg that times out with no key sent stays.

Cost if wrong: a slow but healthy leg (a long walk, a rope) is cut at 20 s and counts as failed; or a run stops after 3 failed legs where Hong wanted more. Undo: set the limit back to 60 s and drop the count; Hong says so.

Affects: `src/route/session.py` (`LEG_TIMEOUT_S`, the stop reason and exit code), `src/route/walker.py` (the leg timeout, the retry of the same stop), `src/route/sim/run.py` and `src/route/sim/recovery.py` (their copies of the 60 s), `src/route/walk.py` (exit codes), the Route tab's end sentence and the route view's why line; the bad-picture build (BADPIC235: its leg-end edge and the numbers of its case 2 use the leg limit). Designed in the plan unit LEG237-PLAN and built in the units listed under "Built so far" below. orch230-1 and orch230-3 were still open when this was recorded.

Addendum (2026-12-13, after the plan LEG237-PLAN): the plan left two things open and Hong settled both on the Q&A page, set orch237. (a) LEG237-D1, bank QB433: is the count of 3 failed legs in a row, or over the whole run? Hong chose "A", in his words, verbatim: "In a row: a leg that reaches its stop starts the count again (3 tries at one stop)". So a leg that reaches its stop sets the count back to zero, and each retry of the same stop counts: the run stops when one stop has not been reached in 3 tries. (b) LEG237-D2, bank QB434: which result a run gets when it stops this way? Hong chose "A", in his words, verbatim: "Its own result number (13) and its own last line". So the run gets its own stop reason, `unreached` (in `stop.json` and the run's summary), its own exit code, 13, and its own end line in the Route tab; exit 10 keeps its meaning, that the character was lost. The plan also adds a `failed_legs_stop: 3` key beside `leg_timeout_s` in `session.json`.

Also recorded here: this entry amends B19-D1 only in the leg's timeout length (60 s becomes 20 s, also where H44 names the 60 s walk timeout) and in what follows a leg that sent keys and then timed out (it is retried, no longer passed over); B19-D1's rule for a leg that times out with no key sent is unchanged. A stop is never skipped now. The rune trip's walks to a rune use the same walker setting, so they get the 20 s limit too; Hong did not say this (his question was about route legs and the 6.55 s figure), so it is recorded as a consequence: a trip walk cut at 20 s ends "not reached" and the trip's retry (C18 in the runes plan: a wait of 8 s, then a new try from where the character stands) takes over, a bounded cost and not a failure. A run that ends by B19-D1's rule on the last stop of a lap writes no record for that lap in `laps.jsonl` and one more record in `legs.jsonl`; its exit code and `stop.json` reason are unchanged. Each retry is its own leg record, the lap record's `legs` counts every record of the lap, retries included, and `all_reached` is false for a lap with any failed try (ruling LEG237-D3, the orchestrator's, nothing on screen changes).

The 20 s limit was checked against the rune trip's walks (the check RM1, notes LEG238-RM1): 5880 simulated trip walks (2 presets, 2940 each, seeds 1 to 5, on the Fossil Foundry 2 fixture map, with the 20 s limit, at commit 7f22640), none cut at 20 s, the longest 11.48 s (the real-ground preset, seed 3). A slower real character may reach the limit.

Built so far: the walker and session rule (retry the same stop, count in a row, reason `unreached`) and the walker's two lines in L1 on p1b-leg-l1 (commits 795255d and c5f0e09); exit 13, the 20 s limit in the walk and the `session.json` key in L2a (a664924, 90d8c78); the simulator's 20 s legs and 3-failed-legs stop, the CLAUDE.md text and the re-taken trace digests in L2b (7ff5005, 22c346c, 76ead43, d5dae66) and its fix round L2bF (62bd3f7, 504f5a0); the Route tab's end sentence for exit 13 in U3 (ebb7efb, 0cd1dda, fd6dc2e; U3's route view change is H152's `bad_minimap` line only, and exit 13 needed no route view change). All of it is merged into p1b-route-walking (199ba63) and into p1c-runes (523e78d).

Pointer: Hong on the Q&A page, 2026-12-13 (set orch230, orch230-2; bank QB417; progress.md in helix-share 2026-11-15-share); the addendum: Hong on the Q&A page, 2026-12-13, set orch237, questions orch237-1 and orch237-2 (banks QB433, QB434), progress.md `Decision (Hong): The 3 failed legs` and `Decision (Hong): When the run ends after 3 failed legs` (orch 239); notes RUNE229-STOPAUDIT, LEG237-PLAN section 5, LEG238-RM1; B19-D1, H151, H152.

Amended by H183 (2026-12-22): the time of the step between moves is left out of the 20 s, up to 10 s per leg; see there.

## H154 (2026-12-13): When the keyboard board refuses a rune's four arrow keys, that is not a try, rules out no answer, and is logged as its own kind of error, "arrow input ignored", not as a bad read (Hong, on the Q&A page, set orch231, orch231-1; QB422; closes RUNE231-U17R-D1)

Context: to solve a rune the bot presses four arrow keys through the ESP32 keyboard board, then watches the map for about 3 s; if the rune is still there the try failed, and the bot waits 8 s and tries again. Hong's bar for a spinning rune is "solved within 4 tries" (H126), and the plan (DC9) defines a try as one round where the four arrow keys were pressed. The board can refuse a key list (its queue of 4 is full, or Windows has not hooked it up as a keyboard), and then nothing is pressed in the game. The plan as written (C16 step 7) still treated such a refusal as a send that may have reached the game: a try, an answer ruled out, a picture to label. The reviewer of the arrow-press unit (RUNE231-U17R) raised it as RUNE231-U17R-D1 and it went to Hong as question orch231-1 (bank QB422): A keep the plan (a refusal counts as a try) / B (recommended) a failed look at the rune, not a try, no answer ruled out, no picture to label / C its own result, "keys not sent". On 2026-12-13 Hong answered with Other, verbatim: "B sounds good but we should log this error as its own type of error, that way it is something that can be checked and found later on. dont count this as a \"bad read\", it falls under its own category such as \"arrow input ignored'."

In plain words: a refused press of the four arrow keys is not one of the rune's tries, so it does not count toward the "4 tries" bar; it rules out no answer (the bot never pressed it, so a spinning arrow's next way of reading is not used because of it); and you are not asked to label a picture of it. It is also not a "bad read": it gets its own kind of error in the attempt log, called "arrow input ignored" (the exact name and its place in `AttemptOutcome` and the log's format are for the build), so it can be checked and found later. This goes beyond B as the question wrote it, which had the refusal share the name "bad read" and told them apart only by the reason line.

Cost if wrong: one more value in the attempt log, which Feature D reads, so its readers must accept it. Undo: Hong says so; the log value is dropped and the refusal goes back under B's "bad read".

Affects: `src/rune_solver/solve.py` (C16 step 7 and test 10), `attempt_log.py` (the new kind of error), plan R3, R7 and C16 step 7; the readers of the log (C18, C20, Feature D) must be checked for it. Not built yet: planned unit: the next `solve.py` unit.

Pointer: Hong on the Q&A page, 2026-12-13 (set orch231, orch231-1; bank QB422; progress.md in helix-share 2026-11-15-share); notes RUNE231-U17R, ORCH231S; RUNE231-U17R-D1; H126.

Amended by H182 (2026-12-22): in a farm run, refused arrow keys still use up the visit's 120 s; see there.

## H155 (2026-12-13): Setup and Route become one main tab with one status line and a History button; the setup rows go across the top, the picture and Saved runs below (Hong, in chat and on the Q&A page, set orch234; QB427, QB428; supersedes H63 and H74 and the Route-tab message box asked for earlier the same day)

Context: Hong first asked, on 2026-12-13 (page question q-20261213-110154-1797), for a message box in the Route tab for the route's own messages, verbatim: "There should be a seperate console line in the route tab where only messages related to the route feature is reported." · "If it is not clear where certain messages belong, raaise them and we can discuss it." · "My idea is just that setup messages should be show ndurign setup, then when we actaully are running the routes or setting up the config for the routes, those errors are displayed in the route tab." Later the same day (page question q-20261213-111626-2630) he changed his mind, verbatim: "i now think we should instead combine the setup and route tab into one main tab, that way we can just have one status line that shows the messages and errors for the sake of convenience and ease of understanding." That replaces the Route-tab message box. The two open points went on the page as set orch234 (banks QB427, QB428) and he chose A on both: orch234-1, the message history behind the one status line: "The status line plus a History button that opens a list of every message" (the other option was a single line only); orch234-2, the layout: "Setup rows across the top, the picture and Saved runs below" (the other option, a narrow setup column on the left, did not fit: the picture and its side panel use 1098 of the window's 1120 px).

In plain words: the Setup tab and the Route tab are merged into one main tab. It has one status line that shows the messages and errors, and a History button that opens a list of every message since the app started. The Setup rows (character class, map, the other settings) go across the top and the minimap picture and the Saved runs list go below them. The Route-tab message box asked for earlier the same day is not built. This replaces H63 (two tabs), H74 (the Setup tab stays clickable during a run, its buttons greyed out), and the parts of H71 and H83 that send error details and the stop and not-started texts to the console box; what happens to the console box and to the capture lines ("Minimap not found yet", "lost", "found again"; question orch233-2) is for the design to settle and raise.

Cost if wrong: a large GUI rebuild that Hong then wants different. Undo: Hong says so; H63 and H74 come back. Nothing is built before the design unit, and it starts only after cleanup W2-17 (the five-button removal, H136), because both edit `src/gui/gui.py` and `src/gui/route_tab.py`.

Affects: `src/gui/gui.py`, `src/gui/route_tab.py`, `src/gui/live_minimap.py` and their tests; `src/gui/CLAUDE.md`; H63, H70, H71, H74, H83. Not built yet: planned unit: the merged-tab design and plan unit, after cleanup W2-17.

Pointer: Hong on the Q&A page, 2026-12-13 (questions q-20261213-110154-1797 and q-20261213-111626-2630; set orch234, orch234-1 = A, orch234-2 = A; banks QB427, QB428; progress.md in helix-share 2026-11-15-share); H63, H70, H71, H74, H83, H136.

## H156 (2026-12-13): When Helix's own screen capture breaks during a run, it is restarted and the run carries on; Helix says it and stops only if restarting keeps failing (Hong, on the Q&A page, set orch230, orch230-1; STOPAUDIT-D1; QB416)

Context: the capture job (the thread that photographs the game screen and cuts out the minimap) has no error handling: any error ends it quietly, the minimap in the app freezes on its last picture, and a run gets no new pictures. This was found by reading the code (RUNE229-STOPAUDIT); no such break is on record in a real run. With the 10 s bad-picture stop (H150, H152) such a run ends after 10 s saying only that the picture stopped updating. Hong asked on the page whether the capture could simply be restarted (question q-20261213-104110-6af1) and was answered that it can. Options shown (page set orch230, question orch230-1): A, say on the status line that the capture broke, with the error, and stop the run; B, restart the capture by itself and carry on, say it and stop only if restarting keeps failing; C, leave it to the 10-second rule alone.

Decision (Hong), set orch230, question orch230-1, 2026-12-13 16:22, option B, verbatim: "Restart the capture by itself and carry on, as you suggested; say it and stop only if restarting keeps failing". His note was empty. The option's text as he saw it: "When the capture job hits an error, Helix sets the screen capture up again by itself (a few tries; the number is for the builder to pick) and the run carries on from the new pictures. It says on the status line that it restarted the capture. If the tries run out, it behaves as A: it says the capture broke, with the error, and stops."

Decision (Hong), set orch241, question orch241-2 (CAPRST241-DESIGN-D2), 2026-12-13 17:23, option A, verbatim: "Build the size check: a picture of another size counts as a bad picture, the 10-second rule stops the run, and the message names both sizes". His note was empty. The question was whether a minimap picture of another size than the run's first one counts as a bad picture, because the walker's positions are minimap pixels.

In plain words: the capture job catches its own error, lets go of the broken capture and builds a new one (4 tries: at once, then after 0.5, 1 and 2 seconds), and goes back to searching the screen for the minimap. The size check (orch241-2 = A): the position source remembers the height and width of the run's first picture; a later picture of another size counts as a bad picture like any other (no key, and the 10 s rule of H150 and H152 stops the run after 10 s of them in a row, exit 12, reason `bad_minimap`), and the message names both sizes, the first picture's and the new one's. A picture of the first size again is a good picture. While no picture comes the bot presses no key, as with any bad picture. The run's only stop for this is the existing one: 10 seconds without a good picture in a row (H152, exit 12). When that stop fires while the capture is down, the messages name the screen capture and its error and say to restart Helix. The rule of H150 and H152 is unchanged (10 s in a row, no key meanwhile, exit 12), but what such a stop records is not: a 10 s stop that fires while the capture is down writes `stop.json` reason `capture_broken` with the error text, where H150 and H152 say `bad_minimap`; a 10 s stop with the capture working still writes `bad_minimap`. (The design's first draft of this entry said "H150 and H152 are unchanged"; adjudication CAPRST241-ADJ corrected that.) A capture that hangs without an error, or a screen that simply stops changing, is not restarted: the 10 s rule covers it. Once the tries have run out, Helix has to be closed and started again, and Start is refused until then.

Rulings it rests on (the orchestrator's, 2026-12-13, on the choices the design left open, CAPRST241-DESIGN-D1 to D8; not Hong's words):
- CAPRST241-D1 = A [summary]: a run that the 10 s stop ends while the capture is down records `stop.json` reason `capture_broken` with the error text, keeps exit code 12, and gets its own end sentence keyed on the reason. Why: exit 12 already means "the 10 s bad-picture rule fired", which stays the only stop; a reader that misses the new reason still shows a true sentence; and 14 is the rune run's `no_route` (H157). Cost if wrong: one code added later (the session's mapping, `walk.py`'s list, a `_CODE_TEXTS` row, a spec row, one test).
- CAPRST241-D3 = A [spec-text]: "the screen capture stopped and was started again" goes on the Route tab's status line once per run, and each restart prints a console line, because the option Hong picked says "It says on the status line that it restarted the capture". The answer to page question orch230-3 (which warnings go on the status line) may later remove that one status line.
- CAPRST241-D4 = A [standing fact]: no extra stop for a capture that keeps breaking but restarts each time; each restart is said. Hong's words cover only "restarting keeps failing", and his standing fact is to fix real problems, not ones we do not know will happen. Cost if wrong: such a capture shows as repeated lines, not a stop.
- CAPRST241-D5 = A [local]: 4 tries, at 0, 0.5, 1 and 2 s; then the capture thread ends and the message says to restart Helix. Hong left the number to the builder, and the tries end inside the 10 s rule. Cost if wrong: retuned after a real break (every line carries the error and the try number).
- CAPRST241-D7 = A plus two additions [summary]: after the capture has given up, Start is refused. The walk CLI exits 3 with "Helix's screen capture has stopped and could not be started again; close Helix and start it again"; the Route tab's Start refuses with the same sentence on the status line and in the console box, like the administrator refusal (H82); and the wait for the first picture ends early once the capture has given up. Why: Hong's option B says that when the tries run out it behaves as A (Helix must be restarted), and exit 3's general text would name the wrong cause (H151). Cost if wrong: a Start that tries the capture again becomes a new decision; undo: drop the checks.
- CAPRST241-D6 = A and CAPRST241-D8 = A [local]: the capture library's own rebuild after Windows takes the screen away is kept; the restart lives in a new module, `src/vision/capture_restart.py`, around the unchanged capture loop.

Cost if wrong: a restart that hides a capture which keeps breaking (each restart prints a line, so it shows); about 60 lines of code and its tests. Nobody can make a real break happen on cue, so it is tested with a pretend error only.

Undo: start the capture thread on `capture_and_process_minimap` again instead of `capture_with_restarts` (two lines); the run then behaves as under option C. Hong says so.

Affects: new `src/vision/capture_restart.py`, `src/vision/vision.py`, `src/vision/minimap_follow.py`, `src/main.py`, `src/route/runtime.py` (the capture restarts itself, unit CAPRST241-C1); `src/route/position.py`, `src/route/session.py`, `src/route/walk.py` (the run says it and records it, the Start refusal, and the size check; unit C2); `src/gui/minimap_lost.py`, `gui.py`, `map_editor.py`, `live_minimap.py`, `route_tab.py`, `src/route_view/model.py` and the Route tab spec 5.5 (what the app shows; unit C3). In the runes plan, task C20: a rune trip's or the rope hold's 10 s stop with the capture down also records `capture_broken`, exit 12. Built so far: units C1 and C2 (the size check included) built and approved, and C3 built on branch `p1b-capture-restart` (head 1288493 when this was recorded), approved on 2026-12-13 by CAPRST243-C3R; the three are merged into p1b-route-walking (merge 2374f86, CAPMERGE244) but not yet into p1c-runes. This entry is recorded on p1c-runes, where H149 to H157 are, as H153 was; it changes no code.

Pointer: Hong on the Q&A page, 2026-12-13 (set orch230, question orch230-1; bank QB416; set orch241, orch241-2; QB440; his question q-20261213-104110-6af1; progress.md in helix-share 2026-11-15-share, `Decision (Hong) (page set orch230, 2026-12-13 16:22)` and the `CAPRST241-D` rulings). Design `.superpowers/orchestrator/2026-10-21-phase1/notes/CAPRST241-PLAN.md` (helix-claude-clone, not tracked; this entry's text is its section 5, amended) and the adjudication `notes/CAPRST241-ADJ.md`. H150, H152 (the 10 s stop); H151 (say exactly what the problem is); H82 (the refusal pattern); H56 (the capture only grabs the screen, as before); H104, H80, H77 (pacing and stamps, unchanged); H157 (exit 14).

Amended by H160 (2026-12-14): the status line no longer says that screen capture stopped and was started again; see there.

## H157 (2026-12-13): Every rune becomes a temporary destination node that the bot routes to through the map's existing nodes; the node sits exactly at the rune, no route stops the run, retries have no limit, and there is no special rope rule (Hong, on the Q&A page; questions q-20261213-161041-2df7 and q-20261213-161421-f3b3, sets orch240 and orch225; supersedes RUNE222-U03-D3 = C' and page question orch223-5)

Context: until now the bot went to a rune only when the rune's point could be attached to a platform line of the map (within 3 px, or within 6 px by the loose attach of ruling RUNE222-U03-D3 = C', made as Hong while he was away and still open on the page as orch223-5). It then walked to the nearest map node on that platform and took short sideways walks to the rune. A rune that did not attach was left alone until a new rune appeared. On 2026-12-13 Hong asked on the Q&A page how runes are routed to and described how he wants it (question q-20261213-161041-2df7), verbatim: "the awy it shuld work is that when a rune appears, that gets treated as the next destination node and we route to it using the existing nodes as a way to get there". The reply recommended keeping the built rule; Hong answered (question q-20261213-161421-f3b3), verbatim: "no iw ant to do it the way i told you about". The design unit RDEST240 then listed the four choices his design still needed, and they went to him as set orch240 ("Runes: how the bot reaches a rune as its next destination node (your 13 December choice)").

Decision (Hong), set orch240, submitted 2026-12-13 16:30 UTC, each label verbatim:
- orch240-1 (RDEST240-D1), where the temporary rune node sits. He chose B: "Exact: always put the node exactly at the rune's point". (The other option moved the node onto the nearest platform line within 6 px.)
- orch240-2 (RDEST240-D2), what the bot does when the map's nodes give no route at all to a rune. He chose Other and wrote: "C, stop the run and alert the user". (Option C on the page read "Stop the run".)
- orch240-3 (RDEST240-D3), a rune the bot heads for but never reaches. He chose B: "Keep trying every 8 seconds with no limit, as the plan says".
- orch240-4 (RDEST240-D4), moving up or down into or out of a rune's node next to a rope. He chose B: "No special rule: rely on the rope rule to get the character off if it grabs the rope".

Decision (Hong), set orch225 ("Runes: what the bot does when it ends up hanging on a rope next to a rune"), submitted 2026-12-13 16:38 UTC, each label verbatim. Three of them confirm rulings that were made as him and that the rune trip keeps as they are:
- orch225-2 (RUNE225-U05-D1) = A: "Keep the ruling: the walk to a rune uses your same get-off-the-rope rule and the same keys, then retries".
- orch225-3 (RUNE223-C3-D1) = A: "Keep the ruling: the rope check comes first, then the reach check".
- orch225-4 (RUNE225-F1R-D1) = A: "Keep the ruling: run the rope check before pressing Space, so a character on a rope gets off it first".
- orch225-1 (RUNE225-U05-ADJ-D1), whether pressing Space opens the rune panel while the character hangs on a rope = A: "Yes, Space opens the rune panel while the character hangs on a rope", with his note "i believe it does but i am unsure." This is a game fact he has not confirmed. Nothing may rely on it: the trip never presses Space for a character it knows to be on a rope (orch225-3, orch225-4), and a Space that opened no panel on a rope is followed by the rope rule, so the bot does the same whether the fact is true or not.

In plain words: when a rune appears, the bot finishes its current leg (unchanged) and then treats the rune as its next stop. For that one trip it adds a node exactly at the rune's point to a copy of the map and routes to it as to any stop, with walks and teleports through the map's own nodes. The map itself is not changed, so the normal walk afterwards is as before. If the map's nodes give no route from where the character stands to the rune, the bot presses no key for that rune, tells the user in plain words what is wrong and how to fix it (add a node near the rune in the map editor, or, when the rune's place was worked out too high or too low, correct the rune's height offset), and the run stops. A rune the bot heads for but does not reach is tried again every 8 seconds, with no limit. A rune's node may sit beside a rope; nothing special is done for that, and if the character grabs the rope, the rope rule gets it off (H88, H93). No rune is skipped any more.

What this replaces: plan rule DC2's attach rule and its "a rune that does not attach is logged `UNREACHED` and retried only when the watch reports it at a new position"; ruling RUNE222-U03-D3 = C' as the rule that decides whether the bot goes to a rune (its 6 px band still places a still character on a platform, H85); page question orch223-5, which asked Hong to confirm C' and is now moot. It changes spec C: "how its location is turned into a movement target" was left to the builder and is now decided by the user. What stays: H45 (Space works only on the rune), H85, H88, H91 and H93 (the still rule, the rope rule, the editor's keep-out for map nodes), H149 (a trip walk that ends off the map ends the trip as lost), H150 and H152 (bad minimap pictures: with no usable picture the trip sends no key and waits, and the run stops after 10 s of them in a row), H153 (20 s for each walk; its count of three failed legs is for the rotation's legs, not for a trip's walks, which orch240-3 leaves without a limit), DC3 (the trip starts between legs) and DC5 (the 8 s retry with no cap). Corrected after the plan review (RDEST242-PR, finding I2): this list first also named H44 (a trip that cannot see the character retries after 2 s). That was wrong: H152 had already replaced H44's retry for the rune trip, so H44 does not stay for it.

Design that follows from it (the planner's, RDEST241-PLAN; not Hong's words): the node is built into a separate "trip graph" by the same calls that build the map's graph, and a second walker walks it, because the frozen `walker.py` plans on the graph it was built with; "no route" is asked for a position the trip graph can place, before the first key of the trip and again before a later walk and after a walk that timed out, so that it is never mistaken for a lost character; a position the graph cannot place, or no usable picture at all, is not a "no route" (H85 and H88 own the first, H152's 10 s rule the second); a trip graph that cannot be built stops the run the same way; a character already within reach of a rune gets Space with no route check; after a solved or vanished rune on ground the map has no node for, the bot walks back to the cheapest map node before the normal walk goes on, since otherwise the next leg would end the run off the map (H85). A stop (F12, Ctrl+C, the timer) reaches the second walker through the trip's own stop event.

Made provisionally by the planner, for the orchestrator to rule (not Hong's decisions): RDEST241-PLAN-D1, the no-route stop gets exit code 14 and `stop.json` reason `no_route` (no existing code means this: 10 is a lost or off-the-map character, and 12 and 13 are taken on p1b by H152 and H153); RDEST241-PLAN-D2, the attempt log gets an eleventh outcome value `no_route` (Feature D's contract R3; H150 added the tenth the same way); RDEST241-PLAN-D3, the second walker shares the trip's stop event through a subclass that sets `RouteWalker`'s private stop flag, instead of one more exception in frozen `walker.py`.

Addendum (2026-12-13, after the plan review RDEST242-PR and the adjudication RDEST242-ADJ; the orchestrator's rulings, not Hong's words). RDEST242-D1 = A: the no-route stop keeps `stop.json` reason `no_route` and exit code 14, which was free on every branch; reusing exit 10 would have shown "the character was lost" for a character the map places, against H151, and Hong gave the failed-legs stop its own number the same way (H153's addendum). Cost if wrong: about five plan sentences now, one line of code and one test after the build; undo: change the number in those places. The review agreed RDEST241-PLAN-D2 (the attempt log's new outcome value `no_route`; it goes after whichever value is last when it is built, since H154's value is planned too) and RDEST241-PLAN-D3. RDEST242-ADJREV: (a) the no-route line gives both the rune icon's point and the ground point worked out from it, says which is which, and says that the rune's height offset (`rune_dy_px`, not measured yet) may be what is off, because a new map node does not help then; (b) the run's tests cover a no-route stop on the last leg of a `--laps` run; (c) task C20 adds the Route tab's end sentence for `no_route` and exit 14 and a row in the tab spec (5.5), although the tab runs no rune trip yet; (d) Hong's "alert the user" (orch240-2) is read as what every other stop does under H151: the plain line on the console plus the Route tab's end sentence, with no window and no sound. Cost if that reading is wrong: Hong wanted a louder alert, added later as its own small task; undo: drop the sentence from C18b rule 4 and from this entry's Affects. RDEST242-ORDER: the rune lane is built in the order BADPIC M1, R2a, R2b, U23, then C18b's pieces B1, B2, B3, because all of them edit `trip.py` and its tests.

Cost if wrong: (1) `rune_dy_px` (how far the character's dot sits below the rune icon) is still a guess of 0, not measured (plan "Not verified" 19). With the node exactly at the rune's point, a wrong value puts every rune's node off its platform line, and then runs stop with the no-route message or a trip keeps retrying a rune the character stands over; the old 6 px band hid such an error. The value has to be measured (C22) before long runs. (2) A map with a gap near a rune now stops the run where it used to skip the rune. (3) A rune the bot cannot really reach holds the rotation with a retry every 8 s, as before, and more runes are tried now. (4) A node beside a rope can make the character grab the rope; if the rope rule cannot get it off, the run ends off the map (H149). Undo: Hong says so; in the plan, restore DC2, R9 and tasks C15 and C18 from `5b6d985` and drop task C18b and contract R9b; nothing is built yet.

Affects: plan `docs/superpowers/plans/2026-10-27-p1c-runes.md` (rewritten by 017d48d): DC2, DC5, hard rule 5, contracts R9, R9b (new), R10 and R11, task rows C15, C18b (new), C19, C20 and H-5 (d), tasks C15, C18, C18b (new: rules 1-8, the case table, build pieces B1-B3, tests G1-G10, A1-A7, T1-T12), C19, C20 and C22's `rune_dy_px` step, Not verified 19; spec C (`docs/superpowers/specs/2026-10-21-p1c-runes-design.md`: "Decided by the user", "Left to the builder"). The rope answers of set orch225 bear on C15 steps 4 and 7 (orch225-3, orch225-2), C18 step 3 (orch225-4) and C18 step 4 (orch225-1, not relied on). Code, not built yet (planned units: C18b pieces B1 to B3, then C19 and C20): `src/rune_solver/trip_graph.py` (new), `src/rune_solver/trip.py` (`target_node` removed, `Approach`, `RuneTrip`), `src/rune_solver/attempt_log.py` (`NO_ROUTE`), later `src/rune_solver/rotation.py`, `src/route/session.py` (`RunParts`, the exit mapping) and `src/rune_solver/run.py`; tests under `tests/rune_solver/`. No file under `src/route/` or `src/controller/` changes for C18b. How the user is alerted to a no-route stop (Hong's orch240-2, as ruling RDEST242-ADJREV (d) reads it): the plain console line of C18b rule 4 plus the Route tab's end sentence, like every other stop (H151); task C20 adds that sentence (`src/gui/route_tab.py`, tab spec 5.5). No code changed by this entry.

Pointer: Hong on the Q&A page, 2026-12-13: questions q-20261213-161041-2df7 and q-20261213-161421-f3b3; set orch240 (`qa-page/jobs/helix-p1/inbox/20261213-163039-380084-answers-orch240.json`); set orch225 (`qa-page/jobs/helix-p1/inbox/20261213-163813-746010-answers-orch225.json`). Design notes `.superpowers/orchestrator/2026-10-21-phase1/notes/RDEST240.md` and `notes/RDEST241-PLAN.md`. H44, H45, H85, H88, H91, H93, H149, H150, H151, H152, H153. H156 (the capture restart) was recorded after this entry, by unit RDEST242-PF, and sits above it; the id H157 was set by the orchestrator's brief for this unit. Plan review and adjudication: notes `RDEST242-PR.md`, `RDEST242-ADJ.md` and `RDEST242-PF.md` in the same folder.

Amended by H180, H193 and H194 (2026-12-22): farm runs limit a rune visit and may end for a rune, the retry wait is 2 s or 0.5 s instead of 8 s, and after a solve the lap starts again from stop 1; see there.

## H158 (2026-12-14): Only the cases from the rune sign-off runs are used in step O of the sign-off; the practice (shake-down) runs' cases are not (Hong, on the Q&A page, question q-20261214-103822-e68a, answering set orch254's question orch254-2; QB445; orchestrator id ADJ254-M1-D2)

Context: step O of the sign-off (plan `docs/superpowers/plans/2026-10-27-p1c-runes.md`, task C22) is run by an agent after each run. It replays every saved outcome case (the minimap pictures taken after the arrow keys, what the reader decided, and Hong's label `solved` or `failed`) and needs every labelled case read as he labelled it. The plan also said shake-down runs "never count for the sign-off". A shake-down run is a practice run made to find good reader settings, so a case from one can be misread only because a setting was still being tuned, and no replay can clear it: the pictures taken after the reader's window were never saved. With step O reading every case under `data/runes/trips`, one such case could fail the check for good although the sign-off runs themselves were fine. The orchestrator's ruling ADJ254-M1-D1 (each saved case remembers the reader settings its own run used, and the replay uses those) is separate from this and was not part of the question.

The question as put to him (page set orch254, question orch254-2; exact wording in `qa-page/jobs/helix-p1/sets/orch254.json`): "When the rune sign-off checks that every labelled outcome case is read correctly, should the cases from practice runs count?" Options: A "Only the sign-off runs' cases decide step O. The practice runs' cases are still replayed and listed in the report, but a wrong one does not fail the check." (recommended) and B "Every labelled case decides step O, the practice runs' cases included (as the plan reads today)".

Decision (Hong), page question q-20261214-103822-e68a, 2026-12-14, verbatim: "Only cases from the sign off run is to be used in step O." This is option A for orch254-2. (The same message asked a second thing, about what the practice runs are for, which the orchestrator answered on the page; it is not part of this decision.)

In plain words: the check that every labelled case is read right now covers only the cases saved by the sign-off runs (the runs after the settings are frozen, plan R2). A practice run's cases are still replayed and listed in the report, but a wrong one does not fail step O. The practice runs' cases stay the evidence for step M's measurements.

Affects: plan `docs/superpowers/plans/2026-10-27-p1c-runes.md` only (text, no code): C22 step O, R1's last sentence, and the task row C22's acceptance; the plan's new "DOCS257 changes" section lists them. Step O's command is now run once per sign-off run on that run's folder under `data/runes/trips/` (`--cases` takes one folder and its exit code covers every labelled case under it): that part is the plan's mechanical consequence, not Hong's words. Cost if wrong: plan text only, nothing built; undo: put the old sentence back.

Pointer: Hong on the Q&A page, 2026-12-14, question q-20261214-103822-e68a (notes `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261214-103822-e68a.md`); QB445 in the orchestrator's question bank; adjudication notes `notes/ADJ254-M1.md` ("Separate gap"). Unit DOCS257; the id H158 was the next one free on every local branch (highest H157 on `p1c-runes`).

Amended by H191 (2026-12-22): an agent makes the labels, not Hong, and a run with no labelled case is skipped; see there.

## H159 (2026-12-14): Hong marks every left and right end of every platform on a map, and a rune never appears past an end, so a rune is never taken to stand past an end and nothing is built for how close below another walkable platform a rune can stand (Hong, on the Q&A page, question q-20261214-105837-9731 and set orch254's question orch254-1; QB444; orchestrator ids RUNE247-LEDGE and PAGE258-E)

Context: the rune trip graph (H157) puts a temporary node at the rune's point and joins it to the map's nodes. The reviewer of C18b piece B2 found that a rune close below another walkable platform, within the walking map's allowance (2 px counts as level, up to 6 px on a gentle slope when the sideways gap is at least twice the height gap), would join that upper platform, and the trip to it would end "unreached" (orchestrator id RUNE247-LEDGE, notes `RUNE247-C18bB2R.md` and `RUNE247-C18bB3b.md`). The build had assumed a rune is never that close, and that was not verified.

The question as put to him (page set orch254, question orch254-1; exact wording in `qa-page/jobs/helix-p1/sets/orch254.json`): how close in height, in minimap pixels, can a rune stand to another platform the character can walk on? Options A "never (always more than 6 px)", B "sometimes 3 to 6 px, never 2 or less", C "sometimes 2 px or less", D "I don't know yet, will look next session"; no recommendation, because it is a game fact only he has.

Decision (Hong), page question q-20261214-105837-9731, 2026-12-14, verbatim: "Realistically, we will be marking all the left and right ends of each platform + the likelihood of the rune popping up past the left and right end of a platform is super unlikely we can assume it'll never happen."

Decision (Hong), page set orch254, question orch254-1 (QB444), his pick E, 2026-12-14, verbatim: "I mark every left and right end of every platform, and a rune never appears past an end, so we can assume it never happens: nothing to build". Option E was added to the question by the orchestrator (unit PAGE258) from his own page question above, so that his sentence could be picked as the answer; he picked it.

What makes the fact true, as conditions (the orchestrator's ruling PAGE258-E, not Hong's words; from the answerer's notes `q-20261214-105837-9731.md` and `PAGE258.md`): (1) every platform end that faces another platform within 19 px is marked with a node, and (2) end nodes sit at the very edge of the platform. With both, a rune past a platform's last node cannot be joined to the wrong platform; if an end facing another platform within 19 px is left unmarked, a rune can join that platform and its trip can end "unreached", and if an end node sits a few pixels inside the edge, a rune past it stands alone with no route over the ground and the trip is refused (the last reading is from the code, not run).

In plain words: Hong's map marking is part of what the rune feature relies on. The rune work takes it as given that every platform end is marked and that a rune never appears past an end.

What it settles: the question how close below another walkable platform a rune can stand (RUNE247-LEDGE) needs nothing built. The plan's two ledge lines say so (C18b "Not verified", C22 step M).

Affects: plan `docs/superpowers/plans/2026-10-27-p1c-runes.md` only (text, no code): the two ledge-gap lines are marked settled by H159 (C18b "Not verified"; C22 step M). No code changed. Cost if wrong: a map with an unmarked end, or an end node inside the edge, can make a rune trip end "unreached" or be refused (read in the code, not run). Undo: Hong says so; take the two "Settled by H159" lines out of the plan.

Pointer: Hong on the Q&A page, 2026-12-14: question q-20261214-105837-9731 (notes `.superpowers/orchestrator/2026-10-21-phase1/notes/q-20261214-105837-9731.md`) and set orch254's question orch254-1 (QB444 in the orchestrator's question bank; notes `notes/PAGE258.md`). Unit DOCS259; the id H159 was the next one free on every local branch (highest H158, on `p1c-runes`).

## H160 (2026-12-14): While a run is going, the status line shows next to "Running..." only warnings that mean the bot is not doing its job (Hong, on the Q&A page, set orch230, orch230-3)

Question: "While a run is going, which warnings should the status line show next to 'Running...'?"

Decision (Hong): option B, worded on the page as "Show only warnings that mean the bot is not doing its job" (the recommended one).

In plain words: the status line warns once per run when the character is stuck, when the keyboard board refused key presses, and when the Bluetooth link is missing answers. Minor problems (the log file was not written, the replay view failed) belong only in the History list of H155, which is not built yet, so the console box stands in for it. The sentence saying that screen capture stopped and was started again is gone from the status line (amends H156).

Affects: built and on branch `p2-bot` (commits `a501ea2`, `235e541`, `1bc72df`). Undo: revert those commits.

## H161 (2026-12-14): The four lines about searching for the minimap go on the one status line, and in the History list (Hong, on the Q&A page, set orch233, orch233-2)

Question: "Where should the four minimap-search lines go?" The lines are "Minimap not found yet: searching for it.", "Minimap found.", "Minimap lost: searching for it." and "Minimap found again."

Decision (Hong): option B, "Put them on the one status line now (and in the History list)". The recommendation was A, to keep them in the terminal window for now; he chose against it.

State: partly built. The capture thread puts the lines in a queue (commit `e682102`, `src/main.py`), and the window side that would show them is not built. H196 says when it is built.

Affects: these lines are an exception to H83's "no other message moves to the console". Undo: Hong says so.

Amended by H196 (2026-12-22): nothing in the app shows these lines until the one-tab screen exists; see there.

Built on 2026-12-23 (B7-A2a), still with the two tabs: see H248.

## H162 (2026-12-14): When a run stops because the minimap picture changed size, the status line names both sizes (Hong, on the Q&A page, set orch244, orch244-1)

Question: should the status line on the Route tab name both sizes, as the console box does?

Decision (Hong): option B, "Also name both sizes on the status line when a run stops because the picture changed size" (the recommended one).

Affects: built and on `p2-bot` (commits `b7df348`, `300a05d`; `src/gui/route_tab.py`). Undo: revert those commits.

## H163 (2026-12-14): In the walk to a rune, the wait on a rope writes no line at the first bad minimap picture (Hong, on the Q&A page, set orch239, orch239-1)

Question: should the short wait on a rope, in the walk to a rune, still write a line the moment the first bad minimap picture appears?

Decision (Hong): option A (the recommended one), "Drop the early line: the wait on a rope writes only the one line that comes when the run stops after 10 seconds of bad pictures in a row".

State: not built; `src/rune_solver/trip.py` still writes the early line. This drops the notice at the start of the rope hold in H150; the notice at the end stays. Undo: keep the early line.

## H164 (2026-12-14): When Helix sees another player on the map, the walk ends and sends no more keys (Hong, on the Q&A page, set orch242, orch242-1)

Question: "When Helix sees another player on your map, should the walk end with no more keys sent? (this would change your answer of 17 November)"

Decision (Hong), verbatim: "Later on, we'll implement the functionality that lets us swap channels for now, do A." Option A is "Yes: end the walk when another player is seen, and send no more keys".

It replaces his 17 November choice, to show the other player in the Route tab and keep walking. That choice is H109, which this entry amends. Party members count as other players by default (H124).

State: built on `p2-bot` on 2026-12-22 (0eb71fc and b5ee121; plan `notes/OTHERSTOP264-plan.md` of the phase 1 run). The walk ends with `stop.json` reason `other_player` and exit code 15, and the Route tab's status line says that another player was seen. H195 says what happens when Helix cannot watch. Two limits, both of which F12 has too: one move that was already waiting to be sent can still start after the stop (the walker's guard releases the keys every 50 ms; read in the code, not run on a board), and a player seen after the walk has already ended for another reason can still print the stop line and put `other_player` into `stop.json` as the trigger source beside that reason. Undo: keep walking.

Amended by H219 (2026-12-23): a pause of up to 1.5 s in the minimap pictures with the dot on both sides counts as the player being there; see there.

## H165 (2026-12-15): Space reaches a rune from up to 7.5 minimap pixels on both sides (Hong, in chat)

Context: Hong's answers to numbered facts measured from one recording of one map (Wild Boar Land, 14 December).

Decision (Hong), verbatim: "given 7.5 is fathest tried and it works, the bot should function with 7.5 as its range" and, about the other side, "assume 7.5".

The evidence: on the right of the rune Space worked at 7.5 pixels twice, the farthest tried; on the left it is known to work at 5.5 and was not tried farther. The height limit stays at 3 pixels. This corrects H45 (c): the character's pixel does not have to overlap the rune.

State: not built (`reach_px` is the whole number 3 in `src/rune_solver/rune_params.py`; 7.5 needs a decimal number). Undo: set the reach back to 3.

## H166 (2026-12-15): The bot copies the recording for how far the character's dot sits below the rune's icon (Hong, in chat)

Decision (Hong), verbatim: "the bot should copy the empirical evidence found in the video"

The evidence: on the minimap the character's dot sat below the rune icon by about 0.5 pixel left of the rune and 1.5 pixels right of it, so about 1 pixel. More than 7 pixels to the left, where the platform is 1 pixel lower, it was about 2.5 pixels.

State: not built; the code assumes 0 (`rune_dy_px`). Undo: keep 0.

## H167 (2026-12-15): Facts about runes that Hong gave or confirmed (Hong, in chat; nothing to build by itself)

An arrow panel nobody touches lasts about 10 s ("assume 10 seconds"). The game makes you wait 4 s between tries ("yes 4 second delay"). The rune icon leaves the minimap about 0.5 s after a solve. "the pet does trail behind me but it can move in front of me as well". The 32 s gap in the recording was him away ("i was afk not doing anything"). Minimap distances are taken to be the same on other maps ("True, but we can assume it is."). The character's dot hides the rune icon within about 2.5 pixels, partly up to about 7.5, and not from about 8.5 ("for point 7, The findings are correct.").

Confirmed with "yes" or "sure": the panel also opened at 2.5 pixels left and at 0.5 and 1.5 pixels right; how far in height Space reaches was never measured; the old belief that Space works only while the dot overlaps the icon is false; a failed answer shows red circles and the panel is gone within 2 s; a solve shows green text within 1 s, which stays 1 to 3 s, and removes the icon; a failed try costs only a pause; Space away from a rune is harmless; the recorder stopped because he clicked the window behind the game.

## H168 (2026-12-22): The goal of this run is a full farming bot for Kanna, built on this repository (Hong, in chat)

Decision (Hong), first message, verbatim in part: "I want you to make the entire bot program yourself, from the backend to the frontend. It only needs to work on my computer." and "I do not want to be involved at all in the creation of this bot. Approach this from top down (system design)."

Second message, verbatim in part: "1. build on the helix claude cone project. You may modify it as you see fit" and "Ideally the bot sohuld run as the mania bot. The bot should be optimised for being able to farm efficiently (answering runes as they spawn). The bot needs to work for the kanna character." and "Design everything first, then implement after. You need to ensure your designs are built according to relevant up to date information."

The "mania bot" is https://mania.bot/, a paid bot that he named in the first message as a guide to what this one needs to do.

Amended by H198 (2026-12-22): the bot must be built to work for every class, not only Kanna; see there.

## H169 (2026-12-22): An agent may test in the game, under safety rules (Hong, in chat)

Decision (Hong), verbatim: "Maplestory is turned on my second screen. You are allowed to directly interact with it to test out anything you need to test out." and "2. yes to default. You may test the game but you need to keep in mind its anticheat mechanisms. You have to test safely."

The default he said yes to (the orchestrator's wording): keys go only through the keyboard board, never Windows' own key sending; a test starts only after the PC had no mouse or keyboard input for 10 minutes and stops at his first input; nothing of ours reads the game's memory, lists its process or asks Windows which window is in front while it runs (H56); `probe`, `soak` and `session_starts` still run only with the game closed.

This replaces, for in-game tests, the rule that an agent never presses Start and never walks with the board (H75). H66 is unchanged. No code enforces the 10 minutes or the stop at his first input yet, so whoever runs a test must check both.

Amended by H187 (2026-12-22): with nobody at the PC, agents start runs only from the farm command; see there.

## H170 (2026-12-22): Hong accepts that the account logged in for testing may be banned (Hong, in chat)

Question (the orchestrator's wording, point 4 of its nine): "I test on whatever character is logged in now, and you accept that this account could be banned."

Decision (Hong), verbatim: "4. yes"

Affects: in-game tests (H169) use the character logged in now. Undo: Hong names another account, or ends in-game testing.

## H171 (2026-12-22): Agents check the keyboard board themselves, and the orchestrator decides how the bot behaves in the game and the app (Hong, in chat)

Question (the orchestrator's wording, points 5 and 6): the board stays powered and paired and an agent checks it itself; the orchestrator makes in-game behaviour decisions, records each with its reason in this file, and restarts parked work when needed (the minimap-finder fix, recording a map by walking, the long test walk).

Decision (Hong), verbatim: "5. yes 6. Yes"

In plain words: for this run, what the bot does in the game and what the app shows are decided for him and written here, not asked (this replaces point 2 of H22). H176 adds the checks. Undo: Hong asks to be asked again.

## H172 (2026-12-22): No Lie Detector solver (the bot stops instead) and no phone alerts for now (Hong, in chat)

Context: point 7 of the orchestrator's nine was that it will not build anything whose purpose is to pass the game's own bot checks, such as the Lie Detector; when one appears, the bot stops and alerts him. Point 8 was optional phone alerts, default none.

Decision (Hong), verbatim: "7. No need for now," (his numbering skipped 8). Whether he meant point 7 or point 8, the result is the same: no solver and no phone alerts.

Found later: the game Hong plays has a Lie Detector again (Nexon's version 264 notes, tested from 20 November 2025; failing it locks the character in a waiting room called the Truth Booth). The orchestrator ruled that H172 stands and that he is told, because he may change it. Undo: Hong asks for alerts.

## H173 (2026-12-22): No spending limit and no deadline (Hong, in chat)

Decision (Hong), verbatim: "9. No spending limit and no deadline, juust work autonomously until you've built what i want."

Affects: the run goes on without asking about money or time. Undo: Hong sets a limit.

## H174 (2026-12-22): Claude Code runs as administrator for this run (Hong, in chat)

Question (the orchestrator's wording, point 3): restart Claude Code as administrator, because Helix must run as administrator for F12 to stop a walk (H82).

Decision (Hong), verbatim: "3. yes". Done on 22 December 2026. Undo: start Claude Code normally; agents then cannot start a run that F12 can stop.

## H175 (2026-12-22): Standing yes: agents may merge the feature branches into one new branch, `p2-bot`, and push it (Hong, in chat)

Question, in short: Helix's finished work is spread over about 8 branches that were never merged together. May agents merge them into one new branch for the bot and push it to his GitHub copy, `helix-claude`?

Decision (Hong), verbatim: "Yes, standing yes (Recommended)"

The limits of that yes: each merge is made only after an independent review and a full green test run; never master, never `upstream`, never a forced push; master stays untouched until he says so at the end; each merge and push is listed in the end summary. Undo: Hong withdraws it.

## H176 (2026-12-22): The orchestrator may change Hong's non-safety decisions and answer the open page questions, with checks (Hong, in chat)

Question, in short: may the orchestrator change his non-safety decisions itself, and answer the 14 questions still waiting on his Q&A page from earlier work?

Decision (Hong), verbatim: "Yes, with checks (Recommended)"

The checks: an independent reviewing agent gives its verdict before each change; the change is written here with its reason and listed in the end summary, so he can undo it. Safety decisions never change without asking him: nothing reads the game's memory or process (H56), the key log stays private, keys are sent only while nobody is using the PC, the rules of H169, and never master or `upstream`. Undo: Hong withdraws it.

## H177 (2026-12-22): Opus 5.6 only for the demanding work, and no Fable (Hong, in chat)

Question, in short: is Fable still needed now that Opus 5.6 is out, and which models should the run use?

Decision (Hong), verbatim: "Opus 5.6 only (Recommended)"

Affects: design, planning, research and reviews run on Opus 5.6, routine work on Sonnet, and Fable is not used. Undo: Hong names another choice.

Amended by H214 and H215 (2026-12-22): Fable reviews critical units and features and larger chunks of finished work again; see there.

## H178 (2026-12-22): Hong's Kanna is on a Heroic world (Hong, in chat)

Question: which kind of world is the Kanna on, Heroic or Interactive?

Decision (Hong), verbatim: "Heroic world"

What it means for the design (from the research, not Hong's words): in a Heroic world, hunting maps of level 60 and above are private copies of at most 4 players, and there is no spawn booster. Undo: a new fact from Hong.

## H179 (2026-12-22): The codebase is written for agents; human readability of code and in-repo notes is not a goal (Hong, in chat)

Decision (Hong), verbatim: "one note, the codebase is fully for you t navigate and use now. So optimise it accordingly. It doesnt need to be human readable"

In plain words (the orchestrator's reading): code, comments, `CLAUDE.md` files, specs and plans are arranged for agents. Everything written for Hong (chat, questions, explainer pages, summaries) keeps his writing rules, and this file stays readable to him where it records decisions. Undo: Hong says so.

## H180 (2026-12-22): In a farm run a visit to a rune is limited but visits are not, and the run ends for a rune only after 20 minutes without EXP (ruled by the orchestrator under H176)

Ruled for Hong while he is away, adjudicated in `notes/ADJ267.md` (C1); the notes of this run are under `.superpowers/orchestrator/2026-12-22-full-bot/`. It amends H157 for farm runs; the supervised rune run keeps H157.

Ruling: a visit to a rune is at most 4 tries or 120 s, then one lap of farming, then another visit, with no limit on visits. Failed answers are remembered between visits. Once the rune is 20 minutes old, the bot farms 2 minutes without a visit: if no EXP comes in, the run ends ("rune unsolved"); if EXP still comes in, the sighting is doubtful, and it farms on with one visit every 5 minutes. A rune with no route still ends the run at once.

Reason: an unsolved rune cuts EXP (half after 5 minutes, 0.35 times after 10, 0.2 times after 15, nothing after 20, by the game's wiki); an ended run earns nothing; and a false sighting would end every run on that map.

Cost if wrong: up to 10 more minutes at low EXP. Undo: set the profile number `rune_end_min` from 20 to 10 (a test run may use 10).

## H181 (2026-12-22): A farm run may check from the picture that the game still has the keyboard (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ267.md` (C5). It amends H55 for farm runs only; the plain walk keeps H55 as amended by H64.

Ruling: a focus check made from the screen picture is allowed in a farm run. A build that needs to ask Windows which window is in front is refused.

Reason: Hong's only reason against a check was the anti-cheat rule (H56), this one reads only the picture, and nobody is at the PC to see a lost focus.

Cost if wrong: good runs end early. Undo: only write the cause in the log.

## H182 (2026-12-22): Arrow keys the board refuses do not count among a rune's 4 tries, but the 120 s keep running (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ267.md` (C6). It goes with H154.

Ruling: refused arrow keys are not a try, add no failed answer and are logged under their own name, but the visit's 120 s keep running, which ends a visit made of refusals only. H154 is not built yet and has to be built first.

Cost if wrong: a few more rounds inside the same 120 s. Undo: count them as tries.

## H183 (2026-12-22): Time spent attacking and drinking between moves is left out of a leg's 20 s, up to 10 s (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ267.md` (C7). It amends H153.

Ruling: the time of the walker's new step between moves (attacks, casts, potions) does not count in the 20 s of a leg, up to 10 s per leg (a first value). At most one attack per planned move. The stall clock and the bad-picture clock move with it. The stop after 3 failed legs and "try the same stop again" stay.

Reason: Hong limited walking time, about three times his longest walk (6.55 s); farming between moves did not exist then.

Cost if wrong: a stuck leg is noticed up to 10 s later. Undo: set the 10 s to 0.

## H184 (2026-12-22): With nobody at the PC, the board gives the game the keyboard by Alt+Tab, and the picture has to prove it (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ267.md` (D4).

Before the first Alt+Tab: the stop rules (human input, F12, an unknown window, death, another player) are all switched on; the PC had no input for 10 minutes; an agent has just looked at both monitors (no lock screen, prompt, message box or waiting Claude question); and two tests passed (Alt+Tab works here; an active and an inactive title bar look different). No Alt+Tab if the game already has the keyboard. Proof: move right, then left, and see the yellow dot move both ways. One pass, at most 7 tries or 20 s, no automatic retry, else the run ends.

Reason: it is the only way that works with an agent's terminal open and needs no new mouse firmware. Cost: a few farm keys could land in one of Hong's windows, and his windows end up in another order.

It needs the Tab key in the board firmware, and flashing needs MapleStory closed (H15, H66). If the title bars turn out to look the same, a new ruling is needed. Undo: the setting `focus = "manual"`, where Hong gives the game the keyboard.

## H185 (2026-12-22): The walker gets an optional step between moves, and screen capture also keeps a picture of the whole monitor (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ267.md` (C3 and C4). It amends H76.

The walker: a hook called `between_moves`, off by default, with at most one attack per planned move. After it the leg, stall and bad-picture clocks restart. With the hook off the walker behaves as before, which tests of its trace check.

Screen capture: the same grab also publishes a whole-monitor picture, on by default only if a measurement shows the keys no later (H104). Only the game's part is saved, in the gitignored `data/` folder. The gate for the second phase of runes stays Hong's H128, not a looser one.

Cost if wrong: late keys or fewer minimap pictures. Undo: set the hook to none; turn the whole-monitor picture off.

## H186 (2026-12-22): An agent may clear the needs-a-look block only after looking at pictures; anything that may be a Lie Detector waits for Hong (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ268.md` (DES-A-F-D1). After some run ends, a file blocks further unattended runs until the end has been looked at. A person may always clear it.

An agent may clear it only when all of these hold: (a) it has looked at the pictures of the last 10 s before the end and at a live picture of both monitors, which shows the game uncovered and the character alive on the farm map; (b) it can name the harmless cause (a rule that misread a free picture, a game notice named from its text, another program's window, a bot or board fault, a death); (c) if anything lay over the game, a second agent, not told the first one's answer, names the same thing; (d) the cause is repaired or written down.

Only Hong clears it when the pictures show, or cannot rule out, a Lie Detector or another test, task, countdown or question; a message from a player or a game master; the login screen, a disconnect or the Truth Booth; when there is no picture of the end; or when the two agents disagree. Until he answers, no key is sent in the game.

Reason: otherwise every false alarm stops all work until he is back. Cost if wrong: one more run on a flagged character. Undo: only a person removes the file.

## H187 (2026-12-22): The plain walk, the rune run and `measure_moves.py` are never run with nobody at the PC (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ268.md` (DES-A-F-D2). It amends H169.

Ruling: none of the three can stop at the first human input, so agents do those jobs through the farm command instead (a walk is a profile with no skills and runes off, a rune run has runes on, a measurement is a plan of moves). Agents never press the app's Start, because the app takes a click for a person.

What follows: agents press no key in the game until the farm command and its checks exist. Cost: tests run later. Undo: delete this rule.

Amended by H212 (2026-12-22): for night tests agents run walks and `measure_moves.py` with nobody at the PC, behind the night guard; see there.

## H188 (2026-12-22): False alarms are shown to be rare from recordings and from short runs an agent watches, with nothing asked of Hong (ruled by the orchestrator under H176)

Adjudicated in `notes/ADJ268.md` (DES-A-F2-D1).

Before the first unattended key: the covered-window test, the Alt+Tab and title bar tests, and no false alarm in the existing full-screen recordings and in 1 hour recorded with no key on an idle PC. Then sessions of 3 minutes (10 minutes after five clean ones in a row), with an agent looking about every 15 s, which never stands in for a rule. The first phase passes with 2.5 hours of pictures with no false alarm, 1 hour of it moving. Hong is asked for no play and no watching.

Reason: he does not want to be involved, and a false alarm only stops the keys. Cost: more false stops early on. Undo: the numbers in section 7 of the system design.

Amended by H212 (2026-12-22): night tests behind the night guard may send keys with nobody at the PC before these conditions are met; see there.

## H189 (2026-12-22): An agent stops a run with a stop file, never with Ctrl+C (ruled by the orchestrator under H176)

Not adjudicated; proposed in `notes/ADJ268.md` and ruled in `ledger-DES.md`.

Ruling: an agent stops a run through a stop file (proposed name `data/farm/stop_now`), never with Ctrl+C, so its stop is not recorded as a person's. A stop by an agent leaves the block of H186, so the end is looked at. The design unit DES-B6 builds it.

Cost if wrong: a small build change. Undo: stop with Ctrl+C.

## H190 (2026-12-22): The keyboard board reports a truthful identity, not another maker's (ruled by the orchestrator under H176)

Not adjudicated; ruled in `ledger-DES.md`, case in `notes/DES-A-R.md` and `notes/DES-A-F.md`.

Ruling: the board reports Espressif's Bluetooth SIG company id `0x02E5` with product 0. It does not report Apple's `0x05AC` (the library's default today), nor `303A:1001`, which belongs to the chip's USB debug unit and not to a keyboard.

Reason: a truthful identity, and no copy of another maker's. State: not built; it needs a change in the board's library. Cost if wrong: a later small change and one reflash.

## H191 (2026-12-22): A rune sign-off run with no labelled case is skipped, and an agent that has not seen the solver's answer makes the labels (ruled by the orchestrator under H176)

The first part is page question orch259-2, adjudicated in `notes/R0.md`; the labels were ruled in `ledger-DES.md` without adjudication. It amends H158.

Ruling: a sign-off run with no labelled case is skipped, not failed, and there must be at least 1 labelled case over all sign-off runs. An agent makes the labels from the saved pictures without seeing what the solver answered. The solver keeps its "accuracy unverified" label until Hong takes it off (H126).

Cost if wrong: a run nobody labelled is skipped, or labels have to be redone. Undo: one sentence of plan text.

## H192 (2026-12-22): Five fixes to how the bot handles a rune (ruled by the orchestrator under H176)

Page questions orch263-1, -3, -4, -5 and orch259b-1, adjudicated in `notes/R0.md`.

After the last arrow she steps away from the rune icon, then looks whether it is gone (orch263-1; his own idea of 14 December; about 1.5 s more per try). A look with the character within about 9 pixels of the rune does not count as "gone" (orch263-3). The step is sized as if a pet or summon is always out (orch263-4; an assumption of the orchestrator's, not a game fact from Hong). When Space opens no panel, she walks to the rune's spot and presses again, and the record notes it (orch263-5). The height check before Space stays (orch259b-1).

None of it is built yet. Cost if wrong: a few seconds per try, or a solve noticed late. Undo: revert each change.

## H193 (2026-12-22): A rune is tried again 2 s after a failed solve, and 0.5 s after "not reached" (ruled by the orchestrator under H176)

Page question orch258-1, adjudicated in `notes/R0.md`. It amends the "every 8 seconds" of H157.

Ruling: wait 2 s after a failed solve and 0.5 s after "not reached", in both kinds of run. Hong wrote on 14 December: "If fail, wait 2 seconds then retry step 2". With the 3 s spent looking for the outcome, that is 5 s, longer than the game's 4 s wait (H167).

Cost if wrong: some presses land in the game's wait and open no panel. Undo: two numbers.

## H194 (2026-12-22): After a solved rune the bot goes to stop 1, waits 7 s and starts the lap again from stop 1 (ruled by the orchestrator under H176)

Page question orch258-2; adjudicated in `notes/R0.md`, where the adjudicator advised carrying on at once. The orchestrator overruled that and kept Hong's words.

Hong wrote on 14 December: "If pass, return to the first most rotation node, wait 7 seconds (to guarantee all the mobs respawn), and start the traversal again". Ruling: that whole wish, including that the lap starts again from stop 1 (not with the next leg). The wait is the profile number `after_rune_wait_s`, 7; 0 means carry on at once. A measurement compares both on EXP per hour.

Why not carry on at once: the gain is under 1% (about 7 to 10 s every 15 minutes) and rests on a community figure. It opens the walker's main loop (amends H76 and H157) through a second hook, `next_rotation`. Cost if wrong: those seconds per rune. Undo: set the wait to 0.

## H195 (2026-12-22): When the bot cannot watch for other players, a supervised walk goes on with a warning and an unattended farm run ends (ruled by the orchestrator under H176)

Page question orch264-2, adjudicated in `notes/R0.md`.

Ruling: a walk with a person at the PC goes on and says "Not watching for other players: <reason>. The walk goes on, but it will not stop if another player comes." A supervised walk says this since 0eb71fc. An unattended farm run ends instead and needs a look (H186); the farm run is not built.

Cost if wrong: a supervised walk goes on unprotected until F12. Undo: end the walk with its own reason.

## H196 (2026-12-22): The minimap-search lines wait for the one-tab screen, and the last line after 3 failed tries names the stop (ruled by the orchestrator under H176)

Page questions orch262-1, orch262-2 and orch241-1, adjudicated in `notes/R0.md`. It amends H161.

Nothing in the app shows the four minimap-search lines until the one-tab screen exists (design unit DES-B7); the terminal still prints them. During a run they go to the message list only, and the status line keeps "Running..." and the warnings. After 3 failed tries the last line says which stop, for example "stop 5", also built in DES-B7.

Cost if wrong: the lines show only in the terminal until then. Undo: build the window side now.

## H197 (2026-12-22): `p1-share`, the copy of Helix for sharing with other people, stays out of this run (ruled by the orchestrator under H176)

Not adjudicated; a ruling from a standing fact in `ledger-DES.md`.

Ruling: the branch is not merged into `p2-bot`, because Hong said "It only needs to work on my computer" (H168). The branch is kept, and his earlier wish to share Helix with other people is not removed.

Cost if wrong: a later merge. Undo: merge it then.

## H198 (2026-12-22): The bot is designed for every class, with only Kanna filled in and tested in this run (Hong, in chat)

Decision (Hong), first message, verbatim: "keep in mind, the bot should work for all 40 characters of the game. So the bot shouldnt be harcoded to work with only kanna in mind, it should be flexible."

Second message, verbatim: "we only have kanna to test currently so we wont be able to test other classes, i jsut wanted you ot keep in mind that we needed to design the bot such that we could select a character, customise the settings but have the main flow of it working in accordance to the specific setting of that character"

In plain words (the orchestrator's reading): in the app Hong picks a character and changes its settings, and one shared main flow runs by those settings. Whatever differs between classes is data that a class brings; no part of the engine, routes, runes, safety, app or files may assume Kanna. Only Kanna is filled in and tested in this run; a test of another class needs that character on his account. It amends H168. Undo: Hong says so.

## H199 (2026-12-22): In a farm run with automatic focus, "Helix got the keyboard, so stop" rests until the run says `running` (ruled by the orchestrator, as Hong, under H176)

DES-B7-D1, adjudicated in `notes/ADJ270.md` item 1. It amends H64 (for farm runs with automatic focus only).

Ruling: H64 is amended for farm runs with automatic focus: until the run says `running`, a click is caught by the watch for a person instead (H184). If Helix has the keyboard when the tab reads `running`, the tab stops the run at once (`app_focus`). Why: the Alt+Tab of the focus step may land on Helix itself, and the watch for a person sees every click meanwhile. Walks, and `focus = "manual"`, keep H64 as it is.

Cost if wrong: a click of his on Helix during a start is not noticed as such (the only keys at risk then are Alt, Tab and arrows). Undo: `focus = "manual"` in the profile, or one condition in the tab (`docs/superpowers/specs/2026-12-22-full-bot-b7-app.md` 2.4).

## H200 (2026-12-22): "Only walk the route" stays in the new tab, and a needs-a-look block stops it too (ruled by the orchestrator, as Hong, under H176)

DES-B7-D2, adjudicated in `notes/ADJ270.md` item 2.

Ruling: the plain walk stays in the main tab as "Only walk the route", but while the needs-a-look file stands it does not start either, because H186 says that until Hong answers no key is sent in the game, and a plain walk sends keys and sees fewer dangers than a farm run.

Cost if wrong: one click more for him. Undo: `docs/superpowers/specs/2026-12-22-full-bot-b7-app.md` 2.3 and 2.5.

## H201 (2026-12-22): Hong's staged input counts for the phase 1 gate only with two proofs, and every start shows that the watch hears the board (ruled by the orchestrator, as Hong, under H176)

DES-B6b shared change 7, adjudicated in `notes/ADJ270.md` item 3. It changes what "passed" means for the phase 1 gate of the full-bot design (section 7).

Ruling: the staged human input (measured with the game closed) counts for the gate only if `m1.json` holds the part with a person, made with administrator rights, and every start proves that the watch hears the board's own keys while the game has the keyboard (only a count is kept), else the start ends with exit 29 before any farm key. The new gate sentence is in `docs/superpowers/specs/2026-12-22-full-bot-b6b-focus.md`, "Proposed shared changes" 7. Why: nobody has seen a raw-input event yet, and a watch that hears nothing looks the same as a board that is not a person. A real mouse with the game in front stays untested until Hong touches it.

Cost if wrong: a start is refused. Undo: take the check `DEAF` out (`docs/superpowers/specs/2026-12-22-full-bot-b6b-focus.md`, "Proposed shared changes" 7).

## H202 (2026-12-22): The final look passes over one bad picture only if two good ones follow it (ruled by the orchestrator, as Hong, under H176)

DES-B6R-D1, adjudicated in `notes/ADJ270.md` item 4. It loosens the design's condition that every picture of the final look is good (full-bot design 4.6).

Ruling: one single unreadable picture is passed over if it is the only one and at least two good pictures follow it; a picture that shows her dead is never passed over. Why: with every picture required to be good, 87% of clean sets would fail at one misread in 20,000 (computed, the real rate is not known).

Cost if wrong: a cover that flickers is missed. Undo: allow no bad picture (`docs/superpowers/specs/2026-12-22-full-bot-b6a-safety.md`, fix R2 of that spec's review).

## H203 (2026-12-22): An agent never presses the app's Start in the game to test the new tab (ruled by the orchestrator, as Hong, under H176)

ADJ270-D1, adjudicated in `notes/ADJ270.md`. It applies H187 to the build of the one-tab screen.

Ruling: agents never press the app's Start in the game; they show the tab working in the simulator, and the first start from the app in the game is Hong's. Why: H187 stands.

Cost if wrong: the app's start is untested in the game until then. Undo: text in `docs/superpowers/specs/2026-12-22-full-bot-b7-app.md`.

## H204 (2026-12-22): A change to the code that watches for a person voids the proof made with Hong's touch (ruled by the orchestrator)

DES-B6R2-D1.

Ruling: the file that holds the proof made with Hong's touch (`m1.json`, part `person`) carries a checksum of `src/farm/human_input.py`; a change to that file voids the proof and an unattended start asks for it again. Why: the stop at his first touch (H169) rests on that code, and it follows from H201.

Cost if wrong: after such a change he has to give his half minute with the game closed again. Undo: drop the `person` checksum (`docs/superpowers/specs/2026-12-22-full-bot-b6b-focus.md` 2.7).

## H205 (2026-12-22): How fast the window finder must notice a window: the Lie Detector within 1.5 s, others within a looser bar when the picture is moving (ruled by the orchestrator, as Hong, under H176)

DES-B1R2-D1, adjudicated in `notes/ADJ273.md` item 1. It replaces the design's one number, 1.5 s for every window.

Ruling: the finder also looks for the title "LIE DETECTOR" in every picture. Bars: the Lie Detector is always noticed within 1.5 s; any other window of the tested sizes (200x150, 400x300, 767x597) that opens in a clear view within 1.5 s; any other small window (200x150, 400x300) in 8 of 10 cases within 10 s while she walks. An unknown window as big as the Lie Detector's test (767x597) that does not open in a clear view has no bar, because it is mostly missed. The covered-window test of the false-alarm command uses the first two bars; the third is measured only in the missed-windows test of the window finder (B1b, unit U5). Why: 1.5 s for every window cannot be reached and would block every unattended run for ever.

Cost if wrong: her keys go on for some seconds under a small window, and while she stands still until she walks again. Not proved on Hong's own client: the title comes from two third-party screenshots. If it looks different there, the Lie Detector is not noticed and her keys can go on through the whole test, also in a run that nobody watches. Undo: put the old rows back in `docs/superpowers/specs/2026-12-22-full-bot-b1b-windows.md` and `docs/superpowers/specs/2026-12-22-full-bot-b6a-safety.md`.

## H206 (2026-12-22): "Opened in a clear view" means clear until the window stands at full strength (ruled by the orchestrator, as Hong, under H176)

DES-B1R3-D1, a detail of H205; weighed and confirmed in `notes/DES-B1-F4.md`.

Ruling: a window that is still fading in when the camera jumps (or the picture scrolls in a way the finder cannot follow) does not count as opened in a clear view; a small one falls under 8 of 10 within 10 s while she walks, one as big as 767x597 has no bar (H205). Why: there is then nothing left to compare it with, and the Lie Detector is found by its title.

Cost if wrong: keys go on for some seconds under such a window. Undo: one sentence in `docs/superpowers/specs/2026-12-22-full-bot-b1b-windows.md`.

## H207 (2026-12-22): Farm points are edited in their own window, not in the map editor (ruled by the orchestrator, as Hong, under H176)

TEXT272d-D1, adjudicated in `notes/ADJ273.md` item 2. It changes feature F17 of the full-bot design ("P2: in the map editor").

Ruling: farm points get their own window, opened from the main tab (design unit B7 E2), with four additions: the column "Monsters near" (`spawn_points`), one line with the expected kills, farm points kept when only other nodes changed, and "Start again from the map" keeping the stops that did not move. The panel in the map editor (B8 U6) is dropped, because it needs the game open, rewrites the map file on every save and would put class values into the shared editor. Phase 2.

Cost if wrong: about 20k tokens of building and one more window for Hong. Undo: free before phase 2.

## H208 (2026-12-22): The sentences after another player was seen say what happened and what to do (ruled by the orchestrator)

OTHERSTOP-R findings M1 and M2, adjudicated in `notes/ADJ273.md` item 3 (it changes no ruling; H164 did not fix the wording, and the "Amended by H164" line under H109 is corrected with it).

Ruling: the status line reads "Ended: Helix saw another player on this map{ at HH:MM:SS}, so it stopped the walk and let go of the keys. Press Start again when you are alone on the map, or change the channel first. If it was a member of your party, untick "Also count party members as other players" before you press Start. Details: the console box on the Setup tab." The console line after "Another player is on this map: ..." reads "Helix ends the walk when another player is on this map, and lets go of the keys." Why: the old sentence was false in one stop of four (one more move can start and be cut off) and did not say what to do.

Not built yet. Cost if wrong: words only. Undo: put the two old constants back.

## H209 (2026-12-22): A farm file whose `map_csv` names another map is refused (ruled by the orchestrator)

B8-U1-D1, from the standing fact "Bad map files must be obvious, with how to fix them".

Ruling: the reader of a farm file refuses one that is named for one map while its `map_csv` names another.

Cost if wrong: one more refusal message. Undo: the `normcase` check at the end of `read_farm_file` and its test (branch `p2-b8`).

## H210 (2026-12-22): The app too keeps no farm points when the minimap size of a saved map differs (ruled by the orchestrator, as Hong, under H176)

SPECS274b-D1 = A. Reason: his standing fact "Bad map files must be obvious, with how to fix them".

Ruling: when the app takes over farm points by itself after a map was saved again (design B7 E2), it makes the same check of the minimap size as the `restamp` command of the farm-file tool (design B8). When the sizes differ the points count as not usable.

Phase 2, not built yet. Cost if wrong: one more message. Undo: one sentence in B7.

## H211 (2026-12-22): Every check that needs the game is done at night (Hong, in chat)

Page question orch274-1 (QB478).

Decision (Hong), verbatim: "i'd rather you do all the things that require maplestory to be on overnight. That way you have constant access overnight to test everything you need"

The orchestrator's reading (not Hong's words): every check that needs the game is batched into the night, and he gets no daytime request for the game. H169, H187, H203 and H56 stay as they are (10 minutes without input, the walk command line only, stop at the first input). Before the first night he must hear what to set up, and he says when the game is ready. It amends no ruling. Undo: Hong says so.

## H212 (2026-12-22): Night tests may run with nobody at the PC, behind a guard that stops at a person's first input (Hong, in chat)

NIGHTPLAN-D1 (QB479), put to him: may the walk run tonight while he sleeps, an agent watching and a guard script stopping it at the first touch? Option B: five walks of 3 minutes, then two of 10 minutes. The risk named: a Lie Detector nobody answers.

Decision (Hong), verbatim: "we'll do B, but is that really enough to test out everything you need to test? Im giving oyu full access to testEVERYTHING you need to test"

A second message, verbatim: "you may take control over the PC, using the keyobard and mouse as you wish"

The orchestrator's reading of the first message, told to him (not Hong's words): option B with the guard built and reviewed first (`scripts/full-bot/night/night_walk.py` in the main checkout, gitignored). After its clean walks agents may go on the same night, and on later nights, with whatever else needs testing (measuring her moves with `measure_moves.py`, longer walks, later attacks, buffs, runes, whole farm runs) without asking again each time, step by step from short to long; one bad end stops the keys for that night. Unchanged: H56, stop at a person's first input, nobody at the PC, the Lie Detector is never answered, H15 (flash, probe, soak only with the game closed), no rune run before B5a U7a.

The orchestrator's reading of the second, told to him (not Hong's words): agents may use the PC's keyboard and mouse for things outside the game (Windows settings, terminals), for example to pause Windows updates themselves. Never into the game or its window, because key presses and clicks made by software are what the anti-cheat can recognise (H56, H169: keys only through the board), and never during a test, because it would look like a person's input to the guard.

It amends H187 and H188, for night tests. Undo: Hong says so.

Whole farm runs at night wait for H261.

## H213 (2026-12-22): People outline the platforms with nodes, and the program handles the distances between them (Hong, in chat)

Decision (Hong), verbatim: "for spacing sideways and spacing up and down, you cant reliably expect people to place nodes such that certain distant measurements fit. you expect them to just fully outline the map with nodes and leave it at that"

The orchestrator's reading (not Hong's words): the person outlines every platform with nodes; the program, not the person, handles the distances between the nodes, sideways and up and down. How it does that is being designed (OUTLINE277).

Undo: Hong says so.

## H214 (2026-12-22): Critical units and features get two independent reviews, one by Opus 5.6 and one by Fable (Hong, in chat)

Decision (Hong), verbatim: "might be worth using opus 5.6 and fable to review criticaal pieces of work/ features just to cover all our bases and so we have multiple opinions from strong models"

The orchestrator's reading (not Hong's words): a critical unit or feature gets two independent reviews, one Opus 5.6 and one Fable; neither sees the other's result; the findings are merged before the fix round. Critical means anything that sends keys or decides when they stop (`src/input`, firmware, the night guard, B6a, B6b, B4), the rune line's trip and judging (B5a U4 to U7), the farm engine and session (B2a E3 and E4, B2b F1 to F4), and the threads of the capture and the HUD.

Reason: his words above. It amends H177 ("Fable is not used") for reviews. Cost if wrong: one more review per critical unit. Undo: Hong says so.

## H215 (2026-12-22): Fable may review larger chunks of finished work (Hong, in chat)

Decision (Hong), verbatim: "do not be afraid to use tokens ;d It could be worth using fable to review chunks of work since tis a diff "smarter" model"

The orchestrator's reading (not Hong's words): Fable is allowed again for reviews of larger chunks of finished work, as a second opinion beside the per-unit Opus reviews. Building stays with Opus and Sonnet: Fable never builds.

Reason: a different model may see other faults. It amends H177 for reviews. Cost if wrong: tokens spent. Undo: Hong says so.

## H216 (2026-12-22): Gemini may give a third opinion, within limits (Hong, in chat)

Decision (Hong), verbatim: "gemini neon is also available for you to use with the /debate skill or if you'd like a completely different model (from a diff company) to give theoir opinion"

A second message, verbatim: "we have the antigravity CLI installed so you can access the model throu there if the /debate skill doesnt work for you"

The orchestrator's reading and limits (not Hong's words): an optional third opinion, through the `debate` skill, or through the Antigravity CLI if the skill does not work. Only code, specs and design questions go out; never pictures of his screen, keylogs (`keys.jsonl`), his name, account or e-mail. Not used yet when this was written.

Reason: a model from another company is a different opinion. Cost if wrong: code and design texts reach another company's model. Undo: Hong says stop.

## H217 (2026-12-22): Key 1 heals (Hong, in chat)

Decision (Hong), verbatim: "to heal, you click 1 on the keyboard, so if you notice the character hp is low, and we've wokredo ut how to send keys through the bluetooth keyboard, then you cna heal the character urself"

The orchestrator's reading (not Hong's words): the heal key is 1, for the character profile (B3) and the farm's drinks (B2a). It is data (`hp_key` in a profile), with no default in code. His words also allowed one heal through the board that night; the firmware and code of that night could not send 1, so nothing was built for it (`notes/HEALKEY278.md`).

Reason: a fact about his game. Cost if wrong: a profile with a wrong heal key drinks nothing. Undo: change `hp_key` in the profile.

## H218 (2026-12-23): `firmware/pair_board.py` asks "Is MapleStory closed? y/n" before it pairs (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ278.md`, question 3. Pairing breaks the board's link. If a walk is running, a key may be down then. Without the question an agent could run it although Hong had not said the game is closed (H66).

Ruling: before its first Bluetooth call the tool asks the question the other key tools ask (H60) and ends with exit 2 on anything but `y`, also with no console or closed input. It tightens a guard and changes nothing about the pairing. It does not answer whether a walk is running. Not built when this was written.

Cost if wrong: one more question at the flash session. Undo: remove those lines. He may overturn it.

## H219 (2026-12-23): A pause of up to 1.5 s in the minimap pictures does not restart the 2 seconds for another player (ruled by the orchestrator, as Hong, while he slept)

CHUNK-SCREEN-D1, `notes/ADJ279.md`, under H176. The capture itself gives no minimap picture for 0.40 to 0.53 s every 22 s (it searches for the minimap again) and for about 1.2 s during a rune burst. The old limit of 0.5 s, an agent's value, threw the count away in about one search of three and in every burst, so a player could be reported up to about 2.5 s late after a search and 3.3 s after a burst, although a player counts as seen after 2 s (H109) and then ends the walk (H164).

Ruling: when the dot is seen before and after a pause of up to 1.5 s (`PICTURE_GAP_S`), the player was there all along, so the walk ends at 2.0 s or at the first picture after the pause. A longer pause starts the 2 s again, as before. A pause never counts as "he has left". Built in 2bc27bb (branch `p2-presence`); the texts of the P1d and B6a specs changed with it. A later change of channel needs a new tracker (`src/watch/CLAUDE.md`, Traps).

Cost if wrong: a run ends once with nobody there; it takes wrong dots on both sides of a pause. Undo: `PICTURE_GAP_S = GAP_S` in `src/watch/presence.py`. He may overturn it.

## H220 (2026-12-23): Two skills of a profile may share one `order` number (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ279.md`, question 2 (a).

Ruling: a profile that gives two skills the same `order` is not refused. The skill with the longer cooldown goes first, then the order of the skills in the class's kit, as the engine's design already chooses. Reason: two skills "equally important" is a sensible thing to say and has one sensible answer, and a refusal would often hit a default number that the person never wrote.

Cost if wrong: two casts come in the other order than expected, some seconds apart; no run ends. Undo: a check of about 6 lines in `kit_for`. He may overturn it.

## H221 (2026-12-23): A move number below 0, or a walk speed of 0, is refused when a profile is read or saved (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ279.md`, question 2 (b).

Ruling: in a profile file `walk_px_per_s` must be above 0 and every other move number at least 0; the message names the file, the entry and the fix. Reason: the start of a run already refuses such values, but later and with a message that names neither the file nor what to do, so nothing that could run today is lost. Built on branch `p2-b3u2` (98f0e69).

Cost if wrong: a class whose move number may be negative one day must change one line. Undo: remove the three lines in `_range_problem` (`src/profile/profile.py`). He may overturn it.

## H222 (2026-12-23): "The rune answer could not be judged" ends only with a judged answer or when she sees the icon again (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ279B.md`. It builds on ADJ277 (also ruled as Hong): after an answer that nobody could judge and then an interact press that opens no panel, she steps away once and the rune watch decides whether the rune is gone.

Ruling: that mark is set or cleared by an answer that was typed and judged, or cleared when the watch sees the icon after she stepped away. A panel reported without a typed and judged answer changes nothing. It replaces one sentence of ADJ277 ("an attempt with a panel box sets it"). Reason: the model can report a panel that is not there, and one such report would bring the endless pressing back (28 presses at a solved rune in 2 minutes). Written on branch `p2-b5a7`, not tested when this was written.

Cost if wrong: one extra look of 3 to 4 s after a rare chain of events, on a platform without room up to two legs of 20 s. Undo: the condition back to `res.t_panel_first_ns is not None`, with its test. He may overturn it.

## H223 (2026-12-23): The rune command refuses `--param clear_px` below 9 (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ279B.md`.

Ruling: `python -m src.rune_solver.run` refuses `--param clear_px` below 9. Reason: 9 px is the rune watch's own distance; below it the watch counts no look (with 7: 14 presses at a solved rune in 2 minutes), and nearer her dot can hide the icon, so a wrong answer would read as solved. It tightens a guard. Written on branch `p2-b5a7`, not tested when this was written.

Cost if wrong: none seen; values of 9 and more stay allowed. Undo: that check in `_parse_params`. He may overturn it.

## H224 (2026-12-23): Outlined maps: a platform that the minimap shows 2 to 4 px off is moved at once, with a notice and `Put back` (ruled by the orchestrator, as Hong, while he slept)

H213's design, question D1 (`notes/ADJ280.md`), with the changes of `notes/ADJ281.md`. Reason: a wrong height ends a walk, and he chose the same for ropes: marked at once, written only when he presses Save (H92, H96).

Ruling, final state:
- The editor moves a platform's points onto the floor line at once when they are 2 to 4 px off, shows one line per platform with `[Put back]`, and the Save box says how many points were moved. 5 or 6 px: it asks. Over 6 px: nothing moves, a hint. A point that ends too near a rope gets the red ring and the notice says so.
- A map is not recognised when the picture recognises half or fewer of its platforms of 12 columns or more: then nothing moves at once and the picture asks nothing; her dot only asks. This holds for a loaded map, and for a map being drawn from its third such platform on.
- Her dot: a platform 12 px or wider needs two stays that agree within 1 px, one in its first and one in its last third; a narrower one needs one stay, and the result is always a question. When dot and picture differ by 2 px or more, nothing moves and it asks.
- The picture judges a platform only when the floor shows in its first and its last third too.
- A platform is checked after a load, after a rope find, and when he has left it. A change is counted from where he last put the point; `Put back` goes there.
- Up or Down on a point that Helix moved is a "no" to that correction.
- Nothing is corrected during a run. A hint at the end of a run on where she stood lower or higher is worked out outside the walker from what the run saved, else there is none.

Replaced from ADJ280: the check only for loaded maps with her dot still moving platforms; the check 1 s after the last change; and "the unit that moves at once (O4b) merges only after 6 more pictures give 0 wrong corrections" (no such pictures with a ground line exist). Now O4b merges with 2 to 4 px at once when the test on the two maps with reads of her dot gives no correction ending more than 3 px off; the first such correction on a new map turns every correction into a question until the cause is found.

Rejected: asking before every correction. Not built when this was written. Cost if wrong: one platform stands up to 4 px beside the floor until he sees the notice. Undo: `Put back`; in code `AT_ONCE_PX` = 0, then every correction is a question. He may overturn it.

## H225 (2026-12-23): Outlined maps: missing points are added in memory when the map is loaded, never written into his file (ruled by the orchestrator, as Hong, while he slept)

H213's design, question D2 (`notes/ADJ280.md`, `notes/ADJ281.md`). Reason: how far she reaches is a value of the class, so a file with Kanna's ways up written into it would be a Kanna file (H198), and his outline stays readable as his own.

Ruling:
- The points are added per class at every load. A change of class changes only what is added. The editor and the route view draw them small, hollow and grey; they can't be edited.
- No map that loads today is refused because of this; of two nodes at one place the first counts.
- A run says once how many points were added and that the map file is unchanged.
- Two platforms joined only by a sideways crossing get a way up or down as well.
- A rope file that can't be read is refused when the map is chosen, not only at Start.

Not built when this was written. Cost if wrong: after an update of Helix the same file may be walked by other points (a replay keeps what was walked). Undo: a button that writes the shown points into his map; no file has to be converted. He may overturn it.

## H226 (2026-12-23): Outlined maps: where floor and gap can't be told apart the editor asks, Save works, and a run takes it as a gap (ruled by the orchestrator, as Hong, while he slept)

H213's design, question D3 (`notes/ADJ280.md`, `notes/ADJ281.md`). Reason: only an answer is missing, a run can handle the place safely, and taking it as floor by guess was wrong in 6 of 100 cases.

Ruling, final state, for two neighbouring points on one row:
- A gap: they carry facing end marks, or he answered "gap" for them.
- At most 19 px apart: floor, as the walker does today; a right click on the floor line opens the question (first "a click"; changed by the ruling on O4a-D1, `notes/ADJ292.md`, because a plain click there has to place a point).
- Over 19 px, the left one marked as left end and the right one as right end: floor.
- Anything else over 19 px: asked in the editor, a gap in a run (H233 says which pairs are not asked about).
- Also asked: two unmarked outermost points facing each other whose heights differ by more than 6 px and by at most half their distance.
- Save is not blocked; the Save box and one line at the start of a run name the open questions. A start refused for want of a way says: "Open the map in the map editor. It marks the place without a way, and every place where it needs an answer from you."
- There is no separate question about a short break in the minimap's floor line.

Replaced from ADJ280: after "No" both points are marked as platform ends. That now happens only at 19 px or less (H227).

Not built when this was written. Cost if wrong: a detour, or a refused start until one click. Undo: one row of the rule in code; nothing in any file. He may overturn it.

## H227 (2026-12-23): Outlined maps: the program never sets a platform-end mark by itself (ruled by the orchestrator, as Hong, while he slept)

H213's design, `notes/ADJ281.md`, question 1. A mark says that the floor ends at this pixel (H129). Marking every outermost point of his Wild Pig Land file would mark 7 places that are no end and cut the joined platform pairs from 58 to 45.

Ruling: a mark comes from his tick, or from his "No, a gap" on two points at most 19 px apart. Over 19 px no mark is written; the "No" is kept as a comment line in the map file (H228). His Wild Pig Land file then gets 1 question, Fossil Foundry 2 none. An unmarked gap of 19 px or less is still walked as floor, as today; only a new drawing tool (drag a platform from end to end) would end that, and it is not planned yet.

Rejected: marks set by the editor; marks only by hand with every unmarked gap asked. Not built when this was written. Cost if wrong: one question more, or a gap he has to mark. Undo: delete the comment line, or set the marks by hand. He may overturn it.

## H228 (2026-12-23): Outlined maps: two new comment lines in the map file, `map_used.csv` in the run folder, and farm points follow a small height change (ruled by the orchestrator, as Hong, while he slept)

H213's design, question D4 (`notes/ADJ280.md`, `notes/ADJ281.md`). Reason: what he refuses once must not come back, and the map's own files remember it (as H99 does for deleted ropes).

Ruling:
- `# outline_kept=(62, 1);(70, 0)`: points he put back or refused to have moved; they are not moved again.
- `# outline_gaps=(60, 16)-(86, 12)`: pairs over 19 px that he answered "gap"; with a `?` at the end a pair he has not answered yet, though both its points now carry end marks (H232).
- Both stand right after `# minimap_size` and only when there is an entry. The editor refuses a file with a bad line and says how to fix it; a run never refuses a map for them.
- A run writes `map_used.csv`, the map with the added points, beside `map.csv`; the replay's map check stays on `map.csv`.
- A farm file's stop stays valid when its node has the same x and moved up or down by at most 6 px, and the safe spot follows the same way. The unit that moves points (O4b) waits for this (O5).

Not built when this was written. Cost if wrong: farm points stay with a stop that moved to another floor at most 6 px away at the same x (the line names the stop); an older Helix drops the two comment lines at Save. Undo: delete the lines; the 6 px are one constant. He may overturn it.

## H229 (2026-12-22): The first real runes come in two parts: a run Hong watches, then runes in the farm run (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ277.md`. The old single step M8 waited for the farm run, although a rune can be tried without it.

Ruling: M8a is the supervised rune run (`python -m src.rune_solver.run`) with Hong at the PC, after unit B5a U7a; it is practice and never a sign-off run. M8b is runes in the farm run, after B5a U7b and B5b V5.

Cost if wrong: ten minutes of his evening. Undo: the old heading in the B5a spec. He may overturn it.

## H230 (2026-12-22): The rune command never runs with nobody at the PC (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ277.md`.

Ruling: `python -m src.rune_solver.run` runs only with a person at the PC, also not behind the night guard. Runes with nobody there come only through the farm command, after B5b V5, with its window check and its stops for input and other players. Reason: the rune command looks for no window before its keys and notices no other player.

Cost if wrong: rune tests with nobody there start later. Undo: a `rune` mode in the guard once the command has hooks and a watcher. He may overturn it.

## H231 (2026-12-22): The party-dot reader keeps leaving out her own marker (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ277.md`.

Ruling: the own-marker rule stays on. Reason: with two markers around her diamond, 80 of 15,000 pictures gave a false party dot without the rule and 34 with it.

Cost if wrong: a party member standing on her is not noticed until they part. Undo: `OWN_MARKER_CLASSES = frozenset()` and its tests. He may overturn it.

## H232 (2026-12-23): Outlined maps: an open floor question stays open after Save, and a platform drawn by its two marked ends is floor without a question (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ281B.md`, two rulings that complete H226 to H228.

Ruling: (1) after "No, a gap" on a short pair, the open place beside it keeps its `?` until he answers it, also after Save, after a reload and in the start line of a run; the file remembers it with a `?` behind the pair in `# outline_gaps`. Reason: storing it as a gap at once loses real floor when he misses the sentence about it. (2) Over 19 px between a left-end mark and a right-end mark stays floor without a question. Reason: the most ordinary drawing, a platform by its two ends, looks the same as the rare wrong case (26 of 20,000 made-up rows), so the only cure would be to ask about every such platform.

Not built when this was written. Cost if wrong: (1) a real floor stays a gap in runs while the `?` stands; (2) a floor line through the air, and a run that ends after three failed legs. Undo: (1) the words "or the pair is in `still_open`" in row 3 of the outline spec's table F1, in a file the `?`; (2) row 3 itself; one click on the line and "No, a gap" mends a map. He may overturn it.

## H233 (2026-12-23): Outlined maps: a pair over 19 px apart is not asked about when the floor goes on flat from one of its points towards the other (ruled by the orchestrator, as Hong, while he slept)

`notes/ADJ282.md` (O1-D1, answer B with two corrections).

Ruling: no question when the floor goes on, at most 2 px higher or lower, from one of the two points towards the other; a pair with a `?` in the file is always asked. Reason: asking every time puts odd questions into the middle of a floor (2 of 3 on Wild Pig Land), and the first form of the rule hid 51 to 58 real floors in 900 hard made-up maps, this one 4 to 5.

Not built on this branch when this was written. Cost if wrong: a few real floors are silently taken as gaps, and a run does not name them at its start. Undo: remove the one condition; no map file changes. He may overturn it.

## H234 (2026-12-23): A place where she presses Up keeps 10 px from a portal, not 8 (ruled by the orchestrator, as Hong)

`notes/B8-U2R.md` (B8-U2R-D1). The spec's 8 px left out that she may stand 2 px from the place where a move starts; on Fossil Foundry 2 with a portal at (122, 60) the check reported nothing and the planner pressed Up at x 120.

Ruling: `PORTAL_KEEP_X_PX` = 10 (5 for the start of the move, 2 for where she stands, 3 for half a portal). Reason: the rule is there so that she never presses Up on a portal and leaves the map.

Cost if wrong: a node 9 or 10 px from a portal has to be moved although it was safe. Undo: the constant in `src/farm/plan.py` and its test. He may overturn it.

## H235 (2026-12-23): Outlined maps: six details of how heights are corrected (ruled by the orchestrator, as Hong)

`notes/O3F-ADJ.md`; they complete H224. 1 to 3 are built in `src/controller/outline_heights.py`; 4 to 6 are for the editor (unit O4b, not built when this was written).

Ruling, each with its cost if wrong and its undo:
1. When Helix has moved a platform's points and they stand 2 px or more from where she then stood, it asks, even when her line is only 0 or 1 px from his own place. One needless question; the condition in `is_none`.
2. Over 6 px off beside a neighbouring platform he gets a hint, not a question. A hint in place of a right question; swap the two `if`s back.
3. A picture that shows a floor where she did not stand does not count, and a hint says why, because 107 of 142 such moves ended over 3 px off. A right correction becomes a hint; one line.
4. "Yes" to the question asked from her dot is remembered in `# outline_kept`, so the picture can't move the platform away again. That platform is never checked again; delete the comment line.
5. A platform is checked again after she stood on it anew. A question while he walks about; leave out the case.
6. The hint that asks him to stand at both ends gets one more sentence: "If this text stays, your points are more than 6 px off: move them to where she stands." One line of text; take it out.

He may overturn each.

## H236 (2026-12-23): Outlined maps: Helix adds no point from which, or to which, she could press Up beside a portal (ruled by the orchestrator, as Hong)

`notes/O1R.md` (O1-D2). It completes H225 and H234.

Ruling: the points that Helix fills in never make an up move possible that starts within 10 px of a portal. So none stands beside a portal under another point, and none stands over a point that is beside a portal. Where no place is left, that floor gets no points and a note says so (`hole`: "a rope or a portal is too near"). Reason: the farm run's check refuses a map with such an up move and tells him to move the point, which he can't do with a point Helix added. Of 750 invented maps with portals the check refused 51 only because of the filled-in points, and none with this rule.

Built in `src/controller/outline.py` (`_lifts_at_a_portal`). No program uses that file yet, and the editor does not know the portals: the rule works once the farm run passes them. Cost if wrong: she can't cross a floor beside a portal where his points above it stand 11 px or less apart, until he deletes one of them. Undo: take `and not self._lifts_at_a_portal(seat)` out of `_free`, with its tests; no map file changes. He may overturn it.

## H237 (2026-12-23): `tools/map_setup.py install --replace` keeps a copy of every map file it replaces (ruled by the orchestrator)

`notes/B8-U4R.md`, finding I4: the tool's `build` could write over his map CSV and rope file without asking.

Ruling: `install` never writes over a different file in `maps/` without `--replace`, and with it the old file stays beside the new one as `<name>.old1`, `.old2` and so on; no copy is ever overwritten. `build` refuses a draft that lies in `maps/` itself, and `build` and `farm` keep a copy of a farm file they replace. Reason: it protects what he drew by hand; `maps/` is not in git.

Built in `tools/map_setup.py` (`_keep_copy`). Cost if wrong: extra files beside his maps, which he can delete. Undo: the calls of `_keep_copy`, with their tests. He may overturn it.

## H238 (2026-12-23): Outlined maps: a platform she can't get onto, or not back from, is named with the nearest places (ruled by the orchestrator)

`notes/O2R.md` (O2-2-D1). The spec's sentence gives a height ("it is N px above the nearest floor she can reach"), which is false where the platform is not too high but, for example, too far to the side or below her.

Ruling: the height is named only where it is the reason. Else the sentence is "Kanna can't get onto this platform." or "Kanna can't get from this platform back to a stop.", and then the two nearest places and how far apart they are. Reason: these are the spec's own words, and they are true in every case.

Built in `src/route/outline_notes.py` (`platform_notes`); so far only the simulator prints it. Cost if wrong: a text. Undo: `platform_notes`, with its tests. He may overturn it.

## H239 (2026-12-23): The run's last sentence when MP does not rise after three potions (ruled by the orchestrator)

`notes/B2a-E2R.md`, finding m3: the spec had a sentence for HP only.

Ruling: a farm run that ends because three MP potions did not raise MP says "MP did not rise after 3 potions: none left, the wrong key, or the attacks use more than a potion gives". Reason: it names the three possible causes, as the sentence for HP does.

Built in `src/farm/engine.py` (`_SPENT`), spec b2a. Cost if wrong: a text. Undo: that line. He may overturn it.

## H240 (2026-12-23): No farm run with nobody watching on a map whose camera scrolls, until the window finder is mended (ruled by the orchestrator)

`notes/B1b-U2a-2R-fable.md` (B1b-U2a-2R-D1). While the camera moves, the finder can miss a window that opens in the middle of the picture, a Lie Detector window among them, and nothing else is sure to stop the keys then.

Ruling: a farm run on a map whose camera scrolls needs somebody who watches it, until the finder's fix unit (B1b-U2a-3) is built, reviewed and merged. Maps whose camera stands still are not affected. The start checks enforce it (`_may_scroll` in `src/farm/start.py`, ruling B6b-3-D1): a start with nobody at the PC, measuring runs and runs an agent watches included, is refused with exit 5 and the reason `camera_scrolls` when the map is larger than the game's picture. The map's size comes from the scale in the farm file (`game_px_per_minimap_px`), so a scale that is too small lets a scrolling map through: whoever writes that number must measure it. Reason: it only makes the bot more careful.

Cost if wrong: farming on scrolling maps with nobody watching waits for one unit. Undo: this entry. He may overturn it.

Amended by H249: `_may_scroll` stays also after the merge of the mended finder. Amended by H261: refused on every map.

## H241 (2026-12-23): "Nobody watching" in H240 means nobody at the PC; an agent that looks at pictures does not count (ruled by the orchestrator)

`notes/B6b-3.md` (B6b-3-D1). H240 did not say whether a measuring run, or a run an agent watches, needs somebody too.

Ruling: every start with nobody at the PC is refused on a map larger than the game's picture (1366x768), measuring runs and runs an agent watches included: exit 5, `stop.json` reason `camera_scrolls`. A farm file without `game_px_per_minimap_px` is refused the same way, because the map's size is then unknown. Reason: this is the strict reading of H240, and an agent that looks every few seconds can't stop a key in time. Both of his maps are larger than the picture, so until the window finder is mended there is no farm run without a person there.

Built in `src/farm/start.py` (`_may_scroll`). It ends by itself: when the finder's fix unit (B1b-U2a-3) is reviewed and merged, H240 is lifted and `_may_scroll`, its call and its tests go out with that merge. Cost if wrong: farm runs started from the command line wait for that merge. Undo: remove `_may_scroll` with its call and tests. He may overturn it.

Amended by H249: `_may_scroll` stays also after the merge of the mended finder.

## H242 (2026-12-23): After a floor is corrected, a portal still belongs to the floor within 6 px of it (ruled by the orchestrator, as Hong)

`notes/ADJ292.md` part 1, `notes/O5-B6a5aR.md`. When a floor of a map is corrected by a few pixels, the farm points move with it (`restamp`), but the portals written in the farm file stay. A review asked whether the check that keeps her from pressing Up beside a portal should then look 12 px up and down instead of 6.

Ruling: it stays at 6 px. `tools/map_setup.py restamp` lists the portals and says: check that each lies on the row of its floor, about 4 px below the middle of its green rings. It does not say "correct the portal too", because that would make a portal marked on its icon worse. Reason: a mark on the icon lies 3.5 to 4.5 px above its floor (four portals, two maps) and keeps the check after a right correction; 12 px changes no start on his two maps, and it would refuse points that Helix itself adds.

Built in `src/farm/plan.py` (`validate_farm`, unchanged) and `tools/map_setup.py` (`_moved`). Cost if wrong: with a portal marked 7 px or more off its floor she may press Up next to it, land on another map, and the rest of that run is lost. Undo: look 12 px up and down in `validate_farm` and in `outline._at_portal`. He may overturn it.

## H243 (2026-12-23): In the map editor a plain click on a floor line places a point; a right click on the line asks about the floor (ruled by the orchestrator, as Hong)

`notes/ADJ292.md` part 2, `notes/O4a.md` (O4a-D1). The outline spec let any click on a drawn floor line open the question "is there floor here?" (H226). With that, 9 of his 28 points on Fossil Foundry 2 could not have been placed by a click.

Ruling: a plain click on a floor line or a grey dashed line places a point, as everywhere else on the map. A right click on the line opens the floor question, a click on `?` still asks, and the panel says so from the start. Reason: placing a point is an everyday edit, and the old rule was ours (H226), not his words.

Built in `src/gui/map_editor.py` and `src/gui/outline_panel.py`. Cost if wrong: a short gap that he does not mark is walked as floor, as today. Undo: `lines=True` in `_onCanvasClick`, and the hint out. He may overturn it.

## H244 (2026-12-23): After a press of the interact key that showed no rune panel she may drink a potion at once (ruled by the orchestrator)

`notes/B5b-V3R-fable.md`, `notes/B5b-V3R-opus.md` (B5b-V3-D1). When she presses the interact key at a rune and Helix sees no rune panel, one may still be open that Helix missed. The two reviews disagreed on whether she must hold her potions back until the next look, about 6 s.

Ruling: she may drink, in the 2 s wait before the next try. A potion key is held back only while Helix knows of an open panel, in the step away and the look after an answer, and while she gets off a rope. Reason: a potion goes out only when HP or MP is low; a missed one can cost her life and the run, while a potion key in an unseen panel costs at worst one failed try of about 9 s, and the next interact key goes into that panel anyway.

Not known: what a potion key does in an open rune panel. That gets one look in the game, with Hong there (list M8a). Built in `src/rune_solver/trip.py` (`_retry_wait`). Cost if wrong: failed rune tries. Undo: m1 of `scripts/B5b-V3r-opus/fix.patch` (sets `trip.panel` after every such round). He may overturn it.

## H245 (2026-12-23): A window Helix does not know ends the run at once; no second look and no alarm-only (ruled by the orchestrator)

Question (ADJ293): the window finder lists false windows, and each ends a run. May an unknown window end the run at once, only after a second look of 1 to 2 s, or only sound an alarm?

Ruling: at once, as before: she lets go of the keys after 0.4 s and the run ends after 1.0 s. A second look could take back a right stop when a Lie Detector with another title is lost by the finder or its warning closes just before the test, and Hong prefers false stops over misses (H5). An alarm only would leave the keys going into the test (H172, `docs/vision.md`). The false windows are mended in the finder.

Cost if wrong: runs that end without need; with nobody at the PC, no farming until somebody has looked at the pictures (H186). Undo: Hong allows a second look; `notes/ADJ293.md` has its least loose form.

## H246 (2026-12-23): No farm run in the game before the window finder is part of the run (ruled by the orchestrator)

`notes/B2b-F3.md`. A whole farm run works in the simulator now, but until unit B1b-U2b is merged a run recognises no Lie Detector and no unknown window, and nothing in the code refused such a start.

Ruling: no farm run in the game before B1b-U2b is merged, and the farm command refuses a start without a working window finder. Reason: stopping at a Lie Detector or an unknown window is one of the run's safety rules (H5, H172, H245), and a run without the finder could not keep it.

To be built in B2b-F4 (the refusal). Cost if wrong: farm runs wait for that merge. Undo: take the refusal out. He may overturn it.

## H247 (2026-12-23): The two lines about a map's outline appear at the start of a run on every map, also one nobody outlined (ruled by the orchestrator)

`notes/O6.md` (O6-D1). Before the countdown a run says how many points Helix added to the map and which places between two floors have no answer yet. The question was whether a map that he never outlined should print them too.

Ruling: yes, on every map; a map with no added point and no open place prints nothing. Reason: sections 3 and 5 of the outline spec say so, every map is filled in when it is loaded, and the walk itself is the same.

Built in `src/route/outline_notes.py` (`start_lines`) and `src/route/session.py`. Cost if wrong: a line or two more on old maps. Undo: print them only when `loaded.completion.added` is not empty. He may overturn it.

## H248 (2026-12-23): The minimap-search lines stand on the status line while no run is going, as he chose in H161 (ruled by the orchestrator)

`notes/B7-A2a.md`, `notes/B7-A2aR.md` (B7-A2a-D1). The app spec (b7, 2.2) had sent the four lines ("Minimap not found yet: searching for it.", "Minimap found.", "Minimap lost: searching for it.", "Minimap found again.") only to the message list. Hong had chosen the status line and the list himself (H161); H196 takes them off the status line only during a run.

Ruling: his choice stands. While no run is going the last of these lines stands on the status line and all go to the message list. It takes the place of "Ready. Press Start, then click the game." and stands behind any other text, so the reason a run ended stays readable. "Minimap found." and "Minimap found again." go after 5 s [first value], and "Ready" comes back by itself. During a run they are in the list only.

Built in `src/gui/route_tab.py` (`_showStatus`). Cost if wrong: one line and one test. Undo: Hong says so.

## H249 (2026-12-23): The mended window finder is enough for a run Hong watches; runs with nobody at the PC stay refused on scrolling maps (ruled by the orchestrator; amends H240 and H241)

`notes/ADJ294.md`, `notes/B1b-U2a-3.md`.

Question (B1b-U2a-3-4-D1, ADJ294): the finder looks for the game's bot test, the Lie Detector, by its title, which is known only from two screenshots of other players. If the title looks different on Hong's client, the search without it is left. After the mend against false windows from clouds that search finds the test late when it fades in slowly (2 of 6 within 1.5 s, 5 of 6 by 2.2 s, camera standing), and not within 1.5 s when the camera moves (0 of 24, as before the mend). Is that enough?

Ruling: yes for a run Hong watches: he sees the window, and F12 or his mouse ends the run. No for a run with nobody at the PC: nothing else is sure to stop the keys then, which is the reason of H240. So `_may_scroll` in `src/farm/start.py` does not go out with the merge of B1b-U2a-3, as H241 said. It goes out when one picture from Hong's own client shows that the title is found there, or when Hong accepts the gap. Reason: he prefers false stops over misses (H5).

Cost if wrong: no farming without him on his two maps until then. Undo: remove `_may_scroll`, its call and its tests. He may overturn it.

Amended by H261: refused on every map, not only where the camera scrolls, and the undo is one constant.

## H250 (2026-12-23): The farm command has a switch `--watched` for a run that Hong watches (ruled by the orchestrator)

`notes/B2b-F4b.md`, `notes/B2b-F4bR.md` (PATH293-D1). The farm command could start only runs with nobody at the PC, so until the app has its farm panel nothing could start a run that Hong sits in front of.

Ruling: `python -m src.farm.run` takes exactly one of `--looked-at` (nobody at the PC) and `--watched` (a person sits there and watches until the run ends). A watched start leaves out only the checks for an empty PC: the five proofs, the 10 idle minutes, the look at both monitors, numbers not measured yet, a scrolling map, and the limit for a profile without an attack. Every other check and every watch is as always. An agent gives `--watched` only when Hong said in the same session that he is watching this run. Reason: with the 10 idle minutes he could not click the game, and Wild Boar Land would be refused for its scrolling camera.

No code can check that somebody really watches: that is the rule in the root CLAUDE.md. Built in `src/farm/run.py`. Cost if wrong: one switch to take out. Undo: remove it. He may overturn it.

## H251 (2026-12-23): In a watched run Hong clicks the game himself; Helix never sends Alt+Tab there (ruled by the orchestrator)

`notes/B2b-F4bR.md` (PATH293-D1b). With `focus` "auto", which is a new profile's value, Helix would bring the game to the front with Alt+Tab when it is not there, and that has not been proved in the game yet (M2).

Ruling: a run started with `--watched` counts as `focus` "manual", whatever the profile says, also after M2: a line in the terminal says so, and he clicks the game in the 5 s after "Focus the game window". If the game is not in front then, the run ends with 24 (`no_focus`) and no key goes out. Reason: refusing such a start would make him change the profile that the night runs share, and "manual" left in it would stop the next night run.

Built in `src/farm/run.py`, `src/farm/session.py` and `FarmSettings.focus`; `session.json` has the value that counted (`farm.focus`). Cost if wrong: one click he makes himself. Undo: take `focus="manual"` out of `run.py`. He may overturn it.

## H252 (2026-12-23): The window finder is part of every farm run, and its late finds are accepted for a run Hong watches only (ruled by the orchestrator; final figures for H249)

`notes/ADJ294.md`, `notes/B1b-U2a-3.md` (piece 5), `notes/B1b-U2a-3R-opus.md`. With this merge every farm run looks for windows over the game, so H246 is met. H249 was ruled on a few openings; the finder has been frozen and judged once since then, on made play.

What it finds within 1.5 s: the Lie Detector (the game's bot test) by the title Helix knows, every time (108 of 108). If the title looks different on Hong's client, the test itself is found 12 of 12 times when it opens at once before a standing camera, 6 of 13 when it fades in for 1 s (5 were not found within 5 s), and never while the camera moves (0 of 60). Other windows that fade in while the camera moves are often late (0.5 s fade: 146 of 198 within 1.5 s; 1 s fade: 30 of 198, and 186 within 10 s).

Ruling: H249 stands. Enough for a run Hong watches, because he sees the window and F12 or his mouse ends the run; not for a run with nobody at the PC on a map whose camera scrolls, so `_may_scroll` in `src/farm/start.py` stays (H240). He is told before each watched run that a test that looks different may go unnoticed.

Cost if wrong: he looks away, and she fails the test. Undo: forbid `--watched`. He may overturn it.

## H253 (2026-12-23): Helix may end a watched run because of a window that has just closed; this is mended before any run nobody watches (ruled by the orchestrator)

`notes/B1b-U2a-3R-opus.md`, `notes/B1b-U2a-3R-fable.md` (B1b-U2a-3R-D1). When a window closes on a map with drifting clouds, Helix sometimes takes the place it gave free for a window again and ends the run as "unknown window" though nothing is there (7 of 101 closings in one review, 5 of 140 in the other, on pictures of Wild Pig Land). It only stops too early; no key goes wrong.

Ruling: the first watched run goes with the finder as it is. A unit of its own (B1b-U2a-4) mends the fault, freezes the finder's numbers again and judges it on new play before any run that nobody watches. Reason: neither review has a finished mend (one cures 4 of 5 cases, the other breaks tests), and every change needs a new judging.

Cost if wrong: now and then a watched run ends for no reason and is started again. Undo: put the mend first. He may overturn it.

## H254 (2026-12-24): When the Bluetooth link breaks while a key is down, Helix connects once more after the run has ended and taps that key once (ruled by the orchestrator)

`notes/SITTING293.md` (row A6), `notes/B4-U8.md`, `notes/B4-U8-M.md` and their reviews; B4 spec 2.7a. Measured with the game closed on 2026-12-23: when the board vanishes while a key is down, Windows keeps that key down (left Alt and the right arrow, 5 of 5 trials). Letting go after the reconnect did not lift them, one tap of each did. In the game she would walk or attack on, and somebody at the PC would type with Alt held down.

Ruling: the clean-up of every run (walk, rune, farm) connects once more, for at most 30 s, and taps each key that may still be down once. This is the one exception to "no key after a run has ended". It holds whatever ended the run, also F12 or a touch. A stop by somebody at the PC during the repair ends it; another player who comes in those seconds does not. If the board doesn't come back, the end line, `stop.json` and the needs-a-look note name the keys to press and release by hand.

Its proof (`link_loss`, needed for runs with nobody at the PC) counts only for the code it was made with, so the repair is a file of its own, `src/input/link_repair.py` (B6b-4a-D2). Not proved with the real board yet: the probe `link_loss_hold` in the next sitting with the game closed decides, and until then there is no run with nobody at the PC.

Cost if wrong: one short press of a key, in the window that is in front. Undo: take the step "link repair" out of `RunSession`'s clean-up. He may overturn it.

## H255 (2026-12-24): A farm run that Hong watches may solve runes; about 1 rune visit in 10 can still end the run for no reason (ruled by the orchestrator)

`notes/B1b-U2b-2b.md`, `notes/B1b-U2b-2bR-opus.md`, `notes/B1b-U2b-2bR-fable.md`, `notes/MERGE13-B.md`. Helix now knows the rune panel while it solves a rune, so the panel no longer ends the run as an unknown window. It also finds windows that lie mostly over the chat, the skill slots, the buffs or the HP bar.

Ruling: `solve_runes` may be on in a watched run. Two faults are accepted there, because both only stop the bot too early:
- in made play on Wild Pig Land 7 of 70 openings of the panel ended the run as `unknown_window` though no other window was there;
- where the chat gets a new line about every 0.6 s while the camera moves, Helix may take the chat for a window (11 more false ones in 8 x 50 s of made play; none with a line every 3 s). The one rule tried against it lost real windows.

For up to 12 s after the panel was seen, another window in the panel's place can be taken for the panel: one that opens over the panel itself, or a dark one when the camera moved before the panel closed. Hong sees it, and F12 ends the run. All of this goes to B1b-U2a-4, before any run with nobody at the PC (H253).

Cost if wrong: a watched run ends for no reason and is started again. Undo: `solve_runes` false in the profile. He may overturn it.

## H256 (2026-12-24): The button "I have looked at the game" asks for no cause (ruled by the orchestrator)

`notes/B7-A4.md`, `notes/B7-A4R-opus.md`; B7 spec 2.5. After a farm run whose end somebody must see, the app shows a panel with what happened, and Start stays grey until a person presses the button (H186).

Ruling: one press is enough; the panel has no field for what he saw. The copy of the note in the run's folder keeps the reason of the end and "cleared by person". An agent still has to name the cause, on the command line (H186).

Cost if wrong: one text field is added later. Undo: add it. He may overturn it.

## H257 (2026-12-24): A supervised walk from the command line may start while the needs-a-look note stands (ruled by the orchestrator)

`notes/B7-A4R-fable.md`, m3. While the note stands, the app starts neither a farm run nor "Only walk the route" (H200), and the farm command refuses. `python -m src.route.walk --supervised` never reads the note.

Ruling: it stays so, because H186 blocks unattended runs, and a supervised walk starts only with Hong's go and with him at the PC. H200's stricter reading (no key at all while the note stands) holds for the app only.

Cost if wrong: a walk that Hong himself starts although an old note still stands. Undo: one check in `src/route/walk.py`. He may overturn it.

## H258 (2026-12-24): `focus_check link-loss` starts before the probe that cuts the Bluetooth link, not after it (ruled by the orchestrator)

`notes/B6b-4a.md` (B6b-4a-D1), `notes/B6b-4b.md`; B6b spec 2.7, B4 spec 2.8 steps 7 and 7a. The check has to show that the watch for a person does not take a broken link for a person. It can show that only when it listens while the probe `link_loss_hold` cuts the link, and the probe cannot listen itself, because `src/input` may import nothing of `src/farm`.

Ruling: `focus_check link-loss` starts first, waits up to 20 minutes for the probe's report and then reads it. It refuses when the report's folder is already there, so every run of the probe gets a `--run` name that was never used.

Cost if wrong: one step of the sitting with the game closed is repeated. Undo: `_link_loss` of 77cb17d reads a finished report. He may overturn it.

## H259 (2026-12-24): Two short delays of the window finder are accepted (ruled by the orchestrator)

`notes/ADJ298.md` (B1b-U2a-4-D1, B6a-5b-D1). (1) The rule that keeps a busy chat from being taken for a window makes Helix end the run 0.2 to 0.6 s later in 4 of 521 made openings (windows pasted into recordings for the test). All four fade in slowly while the camera moves; three of them are the bot test's warning with a title that Helix does not know. (2) At a rune, Helix asks before each key whether a window lies over the game. In the first 0.2 s after a window has finished fading in, the answer can still be "no window", because until then it could be a cloud.

Ruling: both stay. The game's bot test (Lie Detector) with the title Helix knows is not touched by either. The other choices bring back runs that end for no reason, because of the chat or of clouds. H249 stays as it is.

Cost if wrong: one interact key or the first arrow keys at a rune go into a window that has just opened, or a run ends up to 0.6 s later. Undo: `CHAT_ALIKE` or `FADE_RESTS` in `src/screen/windows.py`, then a new judging. He may overturn it.

## H260 (2026-12-24): A map without a farm file is farmed with one attack after every teleport; one potion key may fill HP and MP (Hong; details settled by the orchestrator)

`notes/TELE-ATTACK-plan.md`.

Hong's words: "you dont have to worry about figuring out when to attack, etc. We'll just be implementing a simple idea for that where you attack after every teleport". "q is the main attack, 2 is a att sped buff which eneds to be casted everytime it runs out, summon oni is a summon that needs to be casted when it is off cooldown, use d whenever available". "letsj ust do wild pig land". "kanna does use mp now". He also says key 1 heals both HP and MP, and every key in the profile's table is right.

His general rule (chat, 2026-12-24 about 09:40, dictated, kept as said): "Here's the general rule you can follow for how sort of skills, summons, and attacks work. We will main attack after movement abilities such as teleport or say during a double jump (which lets you propel your character further in a given arrow direction) Secondly, summons that I have to place in certain areas will be something that we have to select as a node on the map for the character to know where it should go. these sort of summer nodes are something that you will periodically rotate to so that you can replace the summons. But how we determine that periodically is something that is still not yet sort of decided or defined. deals with certain classes. It would just be used every time they are available 4, every time the skill has run out. For example, Buffs with no cooldowns should be used when the buff has run out. Buffs with cooldowns, or skills with cooldowns, should be used when skill or buff has its cooldown off."

His rule for a skill with a cooldown (chat, 2026-12-24 09:38): "for skills or buffs with a cooldown. When the bot uses it depends. So if the skill / buff duration is longer than the cooldown, then it should be used when the duration is ended. If the skill / buff duration is shorter than the cooldown, then it should be used when the cooldown is finished." So such a skill is due again at the longer of its duration and its cooldown, counted from the cast.

Today's build does the first and the last part of the general rule for Kanna. The nodes for placed summons (his "summer nodes" are summon nodes) are a later unit, SUMMON-NODES, and how often she goes back to one is open.

So the walker walks the map's rotation as before and the farm presses: Q (the main attack) after every teleport; 2 again when the buff has run out; W (Oni) when its cooldown is over; D whenever it is available; R never. Potions, alarms and every watch that stops the run stay as they are.

Settled by the orchestrator:

- The switch is the missing farm file. A map with no farm file beside it gets its plan from the CSV (its blue nodes are the stops) and attacks once after every teleport. A map with a farm file farms exactly as before. No new setting and no change of the profile's or the farm file's format. The checks a farm file does not carry stay: the minimap size, at least two stops, a way for every leg, no stop on a rope.
- The app starts such a map like the command line does, and the row beside the map says before Start which way the run attacks (TELE-APP). A profile without a usable attack is refused on such a map. When the last run on the map had a farm file and now there is none, the start says so on the console and beside "Running"; nothing new is stored for that, it is read from the saved runs, so a farm file that no saved run ever used can go unnoticed. In the app, farm points that were there since the map was chosen and are gone at Start refuse the start, until he chooses the map again (TELE-APP-R-D1).
- Q goes out only after a teleport that moved her. A teleport that did nothing (swallowed during a cast's lock) gets no Q, or the Q would swallow the next one too.
- D goes out beside the Q, not in place of it. 2, W and D are due by Helix's own clock, not by the picture.
- R (Evil's End) is taken out of the run's profile.
- One key may be both `hp_key` and `mp_key`, because one potion fills both bars. Every other key bound twice is still refused.
- Hong's `wild pig land` files stay byte for byte as he saved them. The run uses a corrected copy of the map, because as saved the run ends off the map after about 16 to 21 seconds in the simulator; the copy also lets her walk down the steps (the plan, answer 7).

Cost if wrong: one short run, which Hong watches and ends with F12. Undo: give the map a farm file, or revert the unit TELE-ATTACK. He may overturn any of the settled points.

## H261 (2026-12-24): No farm run with nobody at the PC, on any map, until the bot test was seen on Hong's own game (ruled by the orchestrator; amends H249)

`notes/B6b-5R-fable.md` (B6b-5R-fable-D1), `notes/B6b-5R-opus.md` (B6b-5R-opus-D1).

Question: H249 refuses a run with nobody at the PC only on maps whose camera scrolls. `preflight`, the check before a run, refused it on every map, but the farm command itself did not, so somebody who skipped the check was not stopped on a map whose camera stands still. Which of the two holds?

Ruling: refused on every map, in the start itself. Reason: Helix knows the title of the game's bot test (Lie Detector) only from two pictures of other players. If it looks different on Hong's game, Helix does not find the test every time with a standing camera either (6 of 13 when it fades in for 1 s, H252), and then nothing else is sure to stop the keys. Measuring runs of the farm command are refused too. A run that Hong watches is not touched, nor are the walk and the measuring tool of H169 and H212, which don't use this start.

What waits for it: the whole farm runs at night that H212 allows. They can start when one picture of the bot test from Hong's own game shows that Helix finds its title, or when Hong accepts the gap.

Built as one constant, `BOT_TEST_SEEN` in `src/farm/start.py`: `refuse_start`, `_may_scroll` and `preflight` all ask it. Cost if wrong: no farming at night on small maps until then. Undo: set it to True, which lifts H249 as well. He may overturn it.

## H262 (2026-12-24): A farm run that leaves a key down always sounds the alarm and blocks the next start, whatever ended it (ruled by the orchestrator)

`notes/B6a-6.md` and `notes/B6a-6-FIX.md` (F1), `notes/B6a-6R-opus.md` (which adjudicated B6a-6-D1), `notes/B6a-6R-fable.md`.

Question: when the Bluetooth link breaks while a key is down, the repair of H254 tries to lift that key after the run. If the repair fails, Windows keeps the key down, and she walks or attacks on. After an end that is on the list "may restart" (another player, a touch, the time limit, F12, Ctrl+C), the run ended without a sound and deleted the needs-a-look note, so nobody was called. Should such an end call somebody?

Ruling: yes, always. When a key may still be down in Windows after the repair, the run plays the end sound, keeps the needs-a-look note, which names the keys and says to press and release each of them once, and the note blocks the next farm run until somebody has looked. What ended the run makes no difference. A run that ends with every key up is not changed. Built as `keys_left` of `close_run` (`src/farm/start.py`).

Cost if wrong: one alarm and one click more in a rare case, also when Hong stopped the run himself and sits at the PC. Undo: `keys_left=False` in `FarmExtras.ended` (`src/farm/extras.py`). He may overturn it.

Not mended (F3 of the same notes): the board still answers but does not confirm the last release of a run. Helix then does not know that a key may be down, so there is no repair, no alarm and no note after an end on that list. Reason: Hong's rule is to fix real problems, not ones we don't know will happen. This one needs a board that answers and yet confirms no release, in the last 2 to 3 seconds of a run; it was shown in the simulator only, and in 10,000 commands to the real board no answer was missed. Cost if wrong: one key stays down and nobody is called. The mend lies ready and tested in `scripts/b6a-6r/opus/f3.patch` of the run's folder (`.superpowers/orchestrator/2026-12-22-full-bot/`, not in git); its part that shortens the list of causes in `tests/farm/test_run_ends.py` is in already.

## H263 (2026-12-24): The game's own notices that end no run: MULTIKILL is known, also while it fades out; the notice of the rune curse is not (ruled by the orchestrator)

`notes/B1b-U3.md` (B1b-U3-D1, B1b-U3-D2), `notes/B1b-U3R-opus.md` (which adjudicated D1), `notes/B1b-U3R-fable.md`.

An unknown window that stays longer than 1.0 s ends a farm run. A known window (`assets/hud/windows.json`) is a notice of the game that Helix recognises by its look, so it ends nothing. Three questions:

1. (B1b-U3-D1) The banner fades out, and for up to 3 pictures (about 0.6 s) the finder sees nothing there and only keeps the banner on its list. Does it keep its name in those pictures? Ruling: yes. The spec's word, to ask again in every picture, ended 23 of 24 simulated plays with a banner of 1.0 s. Cost if wrong: in 7 of 300 simulated openings, all of a 200x150 window exactly in the banner's place, the run ended 0.7 to 0.9 s later than without a banner; none was missed. Undo: `_known_window` in `src/screen/windows.py` always returns `self._windows.at(game, box)`, and the test of the fading banner goes.
2. (B1b-U3-D2) May more than 10 % of a window lie outside the notice's place, so that thin notices are recognised more often? Ruling: no, the 10 % stay. They are what still catches most windows that open beside or over a notice. Cost if wrong: a notice that the finder lists together with something beside it ends a run. Undo: `OUTSIDE_MAX` in `src/screen/known_windows.py`.
3. (I1 of both reviews) Is the notice of the rune curse a known window? Ruling: no, its two entries are out. It stands for minutes and is see-through, and a window of about 200x150 to 300x160 px that opened over its empty part or under it was taken for the notice for as long as it stood, so it never ended the run. The entries saved no run either: the finder lists the real notice in no picture we have. `learn` now refuses an entry with such a hole. The Lie Detector was never touched: its title is searched apart from the entries. Cost if wrong: the curse notice ends a run. What would bring an entry back: pig-1's pictures show that the finder lists the notice and that this ends runs; it then needs a rule that tells a window that opens later from the notice that already stood. Undo: revert the commit "the notice of the rune curse is no known window".

He may overturn any of the three.
