# Full Kanna farming bot: top-level system design (DES-A)

Status: top layer of a top-down design, written 2026-12-22 on branch `p2-design`, based on code commit `eb2df2a` (`p2-bot`).
Readers: agents that write the subsystem designs (DES-B), the plans and the code. This file fixes what each subsystem
promises the others. It does not design the inside of any subsystem.

## 0. Index and reading rules

INDEX_PLACEHOLDER

**Source keys.** Every fact carries one of these. `R1a`, `R1b`, `R1c`, `R1d`, `R1f`, `R1g`, `INT1` are the research and
integration notes in `.superpowers/orchestrator/2026-12-22-full-bot/notes/` (`R1a-mania.md`, `R1b-farming.md`,
`R1c-kanna.md`, `R1d-anticheat.md`, `R1f-capabilities.md`, `R1g-screen.md`, `INT1.md`); a section follows as `R1b §2.4`.
`H…` is a heading in `docs/decisions.md`; H168 to H179 are not in that file yet and stand in that run's
`ledger-run.md` and `ledger-R.md`. `file:line` is the code at `eb2df2a`. `[inference]` is this design's own deduction.
`[first value]` is a number nobody has measured or published: it is a named parameter and its measurement is in section 6.

**Words.** A *stop* (noun, in a route) is a blue node of the map's rotation (`src/controller/map_format.py`). To avoid a
clash, ending a run is always written *end the run* or *run end* here. A *leg* is the walk to the next stop, a *move* is one
planner move (one key schedule), a *cast* is one key schedule that uses a skill. A *wave* is the server's monster refill,
7.56 s (community figure, R1b §1b). The *game picture* is the 1366x768 area the game draws (R1g §3).

**Decisions made provisionally here** (each is returned to the orchestrator as a `DECISION NEEDED` block):
D1 farming loop placement (§2.2), D2 wire format v2 (§4.4), D3 the capture thread publishes the game picture (§2.4),
D4 focus by Alt+Tab from the board (§5), D5 new files on disk (§4.7), D6 the board's own device identity (§4.4),
D7 changes to Hong's earlier decisions (§8.2).

## 1. Feature list

Priorities: **P1** to **P4** are the phases of §7. "Not planned" has its reason. "State" is what the code has at `eb2df2a`
(or on a named unmerged branch). "mania" is the counterpart in mania.bot, the guide for scope (H168), from R1a §2.

| # | Feature | What the user sees | Priority | State today | mania counterpart |
|---|---|---|---|---|---|
| F1 | Know where the character is | Minimap with the route in the app | P1 | Exists: `src/vision/vision.py:30`, `src/route/position.py`; lost and restart handling H156 | Capture confirmations |
| F2 | Move along a hand-made route with Kanna's teleport | The character circles the map | P1 | Exists, proven on one map only (R1f §2): `src/route/walker.py:250` | Points, movement |
| F3 | Attack at stops and between moves | Monsters die along the route | P1 | Missing (R1f §2). No attack key on the wire: `src/input/protocol.py` `Key` has 7 keys | Skill command, Move Attack, Random Attack |
| F4 | Timed skills: summons, buffs, order attacks | Oni stays out, buffs do not run out | P1: Summon Oni and what the kit has at the current level. P2: the whole kit by level | Missing; `Kanna` holds reach only, `src/classes/classes.py:41` | Skill list with cooldown and cast time, Auto Buff |
| F5 | Runes solved as they spawn (H168) | A rune is solved within about a minute of appearing | P1: wired in and tried. P2: proven with a measured success rate | Partial: detection, trip and solver built and tested offline, never run in the game; the rune icon asset is missing, so `prepare` fails (R1f §2; `src/rune_solver/spawn.py:34`) | Solve Runes, Max Rune Fails |
| F6 | HP and MP potions | The character does not die for want of a potion | P1 | Missing (R1f §2) | Not documented by mania (R1a §2); parity does not cover it |
| F7 | Run end on F12 | F12 releases all keys at once | P1 | Exists: `src/route/runtime.py:82` | Start/Stop hotkey |
| F8 | Run end on human input | Touching the mouse or keyboard ends the run (H169) | P1 | Missing: no mouse hook, no input-device watch in `src/` (grep for the raw input, mouse hook and last-input names found only the F12 and harness keyboard hooks) | none |
| F9 | Run end on an unknown window or a Lie Detector | The bot lets go of the keys and says why (H172, H5) | P1 | Missing on every branch (R1f §2) | Lie detector: detect, alert, solve. Helix never solves |
| F10 | Other players | A player on the map ends an unattended farm run | P1 | Detection built on `p1d-detect` (unmerged); it never ends a run by design (R1f §3.8) | Max Others, CC Delay |
| F11 | Death | P1: the run ends with "died". P3: revive, return, go on, with a limit | P1 / P3 | Missing | Auto Revive, CC After Death |
| F12 | Run end when nothing is gained | Ends when no EXP comes for a set time | P1 | Missing | Stop on No Exp |
| F13 | Get the game window in front with nobody at the PC | The run starts by itself after the idle check | P1 | Missing; today the text "Focus the game window" asks a person (`src/route/session.py`, countdown) | Not applicable |
| F14 | Loot | Drops are picked up | P1 as one parameter (pet does it, or a pick-up key) | Missing; the game's pick-up key is `Z` (R1g §2) | Not documented |
| F15 | Farm settings and start in the app | One tab: profile, map, start, status, message history (H155) | P1: start, status, run end reason. P2: editors for keys, skills, farm points | Partial: Route tab `src/gui/route_tab.py:406`; no profiles, key bindings or skill settings | Keybinds, Routine Editor, Cooldowns tab |
| F16 | Profiles | Keys, skills and limits kept per character | P1 as a file, P2 with an editor | Missing | Profiles per character |
| F17 | Farm map setup | A new map is ready in minutes: nodes, ropes, attack points | P1: agent-made file, checked by a validator. P2: in the map editor. P4: drafted from the minimap | Partial: editor and rope finder exist (`src/gui/map_editor.py`), no attack points | Map Editor, automatic map link |
| F18 | Run log and results | Every run shows EXP gained, laps, casts, runes, why it ended | P1 | Partial: run folder, recorder, replay (`src/route/session.py`, R1f §2) | EXP per hour, hunting-stopped reason |
| F19 | Variety in the route and attacks | Laps differ from each other | P2: random order of casts, skip chance per point. P3: several routines per map, breaks | Partial: key timing already varies by distribution (`src/input/timing.py`) | Probability, Random routines, Breaks |
| F20 | Safe spot | A run that ends for a non-urgent reason first walks to a marked quiet place | P2 | Missing | none |
| F21 | Inventory full, supplies out | The run ends before the bag or potions run out | P3 | Missing | Out of Supplies stop (Classic only) |
| F22 | Faster clearing | More monsters per wave: chained teleports, teleport and attack in one schedule | P4 | Missing; every move is one schedule plus a settle (R1f §3.2) | "chained flash jumps and teleports" |
| F23 | Kanna grows (level 53 to 260+) | The skill set follows the level in the profile | P2 as data, P3 for map changes by level | Missing | Keybinds per character |
| F24 | Several PCs: game on one, Helix on another | Nothing now | Not planned now; the seams stay (§2.5). Ruling in `ledger-R.md` ("single-PC architecture stays") | Capture and link are already injectable (`src/route/session.py` `make_link`, `RunExtras`) | Required by mania for official servers (R1d finding 4) |

**Not planned, with the reason.** Lie Detector solving and phone alerts (H172). Channel change: a rune follows the character
to any map (R1b §2.1), and level 60+ maps are copies for at most 4 players (H178), so it cures neither problem; it needs menu
work and is reconsidered in P3 only if other players end many runs. Spawn boosters: none exist on a Heroic world (R1b §1c, H178).
Game-master chat replies: any whisper or unknown window ends the run instead. Daily quests, Monster Park, cubing, familiars,
Commerci, Threads of Fate, cloud sync, several game windows: not farming, or not needed for one PC (H168). Classes other than
Kanna (brief). Monster recognition in the picture: no source says mania.bot uses it for farming, and the fixed route timed to the wave
is how players farm (R1b §1d); reconsidered in P4 if measured clearing is poor.

## 2. Architecture

### 2.1 The shape in one paragraph

One run is still one `RunSession` (`src/route/session.py`). The frozen `RouteWalker` keeps the run thread and all movement. A new
package `src/farm/` supplies one object, `FarmExtras`, for the session's existing `extras` seam (`session.py:255`); it holds
the farming engine, the existing rune run, the safety monitor and the farm log. The walker calls the engine at two moments:
between legs (the hook exists, `walker.py:569`) and, new, between moves. The engine answers by casting, drinking, starting a rune
trip or doing nothing, always on the walker's thread, so there is only ever one sender of keys. Everything that looks at the screen
or at the PC runs on other threads, never presses a key, and can only publish facts or end the run.

### 2.2 Where the farming loop sits (decision D1)

| Option | What it is | For | Against |
|---|---|---|---|
| A. Between legs only | `RunExtras.between_legs` as it is | No change to a frozen file; the rune trip already works this way | Nothing can happen inside a leg, and a leg may last 20 s (`R1f §3.5`, H153). A potion cannot wait that long |
| **B. Between legs and between moves (chosen)** | A plus one new optional walker hook, `WalkerConfig.between_moves`, made in the same way as `between_legs` | Reaction within one move (about 0.7 s: 348 moves in 257.86 s of simulated time, root `CLAUDE.md`). The walker re-plans from the measured position after every move (`walker.py:286`), so a cast between two moves cannot spoil a plan. With the hook `None` nothing changes, so the pinned trace test holds. Also fires inside a rune trip, because `TripWalker` uses the same `_pass` | One more exception in a frozen file (H76) |
| C. New engine that calls `walk_leg` itself | The farm loop owns the thread and picks each destination | Free choice of the next stop (skip chance, loops, routines) | Repeats the retry rule (H153), lap records, the 50 ms key-release guard and the end mapping that live in `run`, `_run_laps`, `_walk_slot` (`walker.py:470-567`) and in the session; the saved-run and route-view files depend on them |
| D. Second thread that sends casts | Engine beside the walker, sharing `InputLayer` | Casts during movement | The board plays one schedule at a time and nothing orders the two senders (R1f §3.2); a cast could land between a teleport and its settle |

B is chosen because it adds the one missing reaction point and keeps every tested rule. Its known limit is the fixed rotation:
skip chance and several routines need the walker to ask for the next lap's stops. That is a second small hook (`next_rotation`, called
at the start of each lap), planned for P2 and P3 and left to DES-B2. If P4 shows that settling after each move is the
bottleneck, option C is taken then, with P1 to P3 results as the baseline.

**Contract of the new hook** (types live in `src/route/walker.py`, next to `BetweenLegs`):

```python
@dataclass(frozen=True)
class BetweenMoves:
    lap: int; leg: int
    pos: tuple[int, int]          # the placed read this pass planned from
    read_ns: int                  # its stamp (perf_counter_ns)
    next_move: Move               # what the walker will send if the hook does nothing
    on_rope: bool                 # True: the next move leaves a rope; the hook may drink but not cast
class WalkerConfig: ...           # new last field, repr=False, default None
    between_moves: Callable[[BetweenMoves], bool] | None
```

It is called in `_pass` after the stop check of step 7 and before `_send` (`walker.py:314-316`). It returns `True` when it sent any
key; the pass then ends without the planned move, and the next pass reads the position again. It returns `False` when
it did nothing, and the walker sends `next_move`. The time spent inside the hook is added to the leg's start and to its last progress,
so casting never uses up the 20 s of H153 or the 10 s stall rule. An exception leaves `run` through its `finally` with all keys released, as for `between_legs`.

### 2.3 Diagrams

Key: `[object: name : Class]` is an instance; `method()` is a call; `{thread: name}` is a thread; arguments are written
`parameter=argument`; `returns X → stored as y`.

**Simple view: objects and the calls between them.**

```
{thread: Tk main}
  [object: tab : MainTab] ──1 start()──▶ [object: session : RunSession(settings=run_settings, extras=farm_extras)]

{thread: route-run}   the only thread that sends keys
  [object: session : RunSession]
     ├─2 prepare()         ▶ [object: farm_extras : FarmExtras]      returns Success(None) → stored as nothing; Failure = exit 5
     ├─3 before_countdown()▶ [object: farm_extras]                   returns None; inside: FocusKeeper.bring_to_front()
     └─4 run()             ▶ [object: walker : RouteWalker]          returns Success(RunSummary) → stored as summary
            ├─5 between_moves(ev=BetweenMoves(...)) ▶ [object: engine : FarmEngine]   returns bool → stored as acted
            └─6 between_legs(ev=BetweenLegs(lap, leg, record)) ▶ [object: engine]     returns None
                    [object: engine : FarmEngine]
                       ├─7 latest()                         ▶ [object: hud : HudWatch]      returns HudState → stored as state
                       ├─8 due(now_ns=now)                  ▶ [object: book : CooldownBook] returns tuple[KitSkill, ...] → stored as due
                       ├─9 tap(key=k, stimulus_ns=None)     ▶ [object: layer : InputLayer]  returns Result[ActionRecord, InputError] → stored as sent
                       └─10 between_legs(ev=ev)             ▶ [object: rune : RuneRunExtras] returns None (runs the whole rune trip)

{thread: capture}      [object: capture loop] ──11 publish(frame, frame_ns)──▶ [object: shared : SharedInfo]   returns None
{thread: hud-watch}    [object: hud : HudWatch] ──12 report(cause=StopCause.DIED, detail=text)──▶ [object: safety : SafetyMonitor]   returns None
{thread: watch}        [object: players : Watcher] ──13 report(cause=OTHER_PLAYER, detail=text)──▶ [object: safety]
{thread: human-input}  [object: human : HumanInputWatch] ──14 report(cause=HUMAN_INPUT, detail=device kind)──▶ [object: safety]
{thread: F12 hook}     [object: stop_control : StopControl] ──15 on_stop()──▶ [object: session]
                       [object: safety] ──16 trigger(source=cause.name)──▶ [object: stop_control]   returns None (one way to end a run)
```

**Detailed view: what happens inside the same steps.**

```
5/6 [object: engine : FarmEngine]
      between_moves(ev=ev)
        ├─ 5a  state = hud.latest()                              returns HudState → stored as state
        ├─ 5b  choice = choose(state=state, due=book.due(now_ns=now), rune=rune_view, mode=self.mode, where=ev)
        │                                                        returns Action | None → stored as choice   (pure function, §3.2)
        ├─ 5c  None → return False
        └─ 5d  sent = act(choice=choice)                         returns Result[ActionRecord, InputError] → stored as sent
                 ├─ layer.tap(key=keys[choice.skill], stimulus_ns=choice.stimulus_ns)
                 ├─ book.cast(skill=choice.skill, sent_ns=sent.report...)   returns None
                 ├─ farm_log.write(record=CastRecord(...))                  returns Result[None, str] (a Failure is one line, never an end)
                 └─ wait_lock(ms=choice.skill.lock_ms)                      returns False when the run ends meanwhile
2   [object: farm_extras : FarmExtras].prepare()
        ├─ load_profile(path=profile_path)          returns Result[Profile, str] → stored as profile
        ├─ load_farm_file(path=farm_path, node_map)  returns Result[FarmPlan, str] → stored as plan
        ├─ kit_for(kit=KANNA_KIT, level=profile.level, keys=profile.keys)   returns Result[ActiveKit, str] → stored as kit
        └─ rune.prepare()                           returns Result[None, str]
9   [object: layer : InputLayer].tap(key, stimulus_ns)
        └─ link.play(steps=plan.steps)              returns Result[SendReport, InputError] → stored as played   (src/input/input_layer.py:97)
11  [object: tracker : LostTracker].publish(frame, frame_ns)   exists;  new beside it: publish_screen(bgr=frame, frame_ns=ns, box=lock.crop box)
16  StopControl.trigger → session._on_stop → extras.on_stop(), walker.stop_now() → layer.release_all(), guard thread every 50 ms (walker.py:487-503)
```

### 2.4 Threads and ownership

| Thread | State | Owns | May call | Must never |
|---|---|---|---|---|
| Tk main | exists | all widgets | session start and end | touch the camera or the link |
| capture (`capture_with_restarts`, `vision.py`) | exists, gains one duty | the one camera of the monitor (`src/vision/camera.py:144`) | `publish`, `publish_screen` | wait for a reader |
| `route-run` | exists | walker, engine, rune trip, `InputLayer`, all `play` calls | everything on this thread | call Tk; call `gc.collect()` (R1f §4) |
| `rune-watch` | exists (`src/rune_solver/watch.py:72`) | rune sightings on the minimap | read the shared minimap | press a key |
| `watch` (players) | on `p1d-detect` | presence events | `SafetyMonitor.report` | press a key |
| `hud-watch` | new | `HudState` | read `shared.screen`, `SafetyMonitor.report` | grab from the camera; press a key |
| `human-input` | new | the fact "a device that is not the board was used" | `SafetyMonitor.report` | record which key; press a key |
| F12 hook and stop worker | exists (`runtime.py:82`) | the one way to end a run | session `_on_stop` | anything slow |
| recorder | exists | minimap pictures of the run (H62) | file writes | |
| BLE loop | exists (`src/input/link.py`) | the Bluetooth link | board commands | |

**Camera ownership (decision D3).** Windows gives one desktop duplication per output per process (R1f §3.4), and every grab holds the
camera's lock for up to 100 ms, so a second grabbing thread would cost the walker about every other minimap picture (R1f §3.7).
Therefore the capture thread alone grabs in normal running. Every `SCREEN_PERIOD_S` = 0.2 s [first value] it grabs the whole
monitor instead of the minimap box, cuts the minimap out of that same picture, does its usual checks on the cut, and publishes both.
The minimap rhythm stays the same and no extra wait is added. The alternative, letting `hud-watch` call
`CameraFrameSource.full_frame` five times a second, is rejected for the cost above. The one exception stays as built: while a rune
is being solved, the rune solver uses the camera directly for its burst of about 1.2 s (`rune_params.py`, `burst_s`), and
readers must accept a screen picture that is up to 2 s old then.

**Run state.** `SharedInfo` keeps only capture output. The run's state (mode, cooldowns, rune policy, counters) belongs to `FarmEngine`
and is touched on `route-run` only. Other threads get immutable snapshots.

### 2.5 Packages and import rules

| Package | New | May import | May not import |
|---|---|---|---|
| `src/screen/` | yes: anchor, HUD readers, overlay finder, `HudWatch` | numpy, cv2, `returns` | any other `src` package (a leaf, like `src/watch`) |
| `src/farm/` | yes: engine, farm plan, cooldown book, safety, focus, human input, `FarmExtras`, farm log, `python -m src.farm.run` | `src.route`, `src.rune_solver`, `src.screen`, `src.watch`, `src.classes`, `src.input`, `src.profile` | `src.gui`, `src.main` |
| `src/classes/` | gains `kit.py` (types) and `kanna_kit.py` (data) | nothing of ours (contract b, R1f §4) | |
| `src/profile/` | yes: profile types, reader, writer | `src.classes`, `returns` | everything else |
| `src/route/` | one hook, one stop-reason table entry point | as today | `src.farm`, `src.rune_solver` |
| `src/gui/` | main tab, editors | `src.farm.session` (the factory), `src.profile` | `src.input` directly (exists) |

Swappable ends: the capture is reached only through `SharedInfo` and the `Camera` protocol, the board only through the `Link` protocol
(`src/input/input_layer.py`). A second PC later replaces those two and nothing else.

## 3. The run loop

### 3.1 A run from start to end

1. **Preflight** (`FarmExtras.prepare`, no key sent). Profile, farm file, kit and rune assets load; the validator passes; the board
   answers a ping; for an unattended run the PC has been idle for 10 minutes (H169). Any failure ends with a named reason.
2. **See.** The first minimap picture and the first readable `HudState` arrive. HP, MP and EXP must all be readable, otherwise the run does not start.
3. **Focus** (`before_countdown`, §5). The game is brought to the front and proven to be there.
4. **Arm** the human-input watch, the player watch and the HUD safety rules. Only now may a key reach the game.
5. **Opening casts:** Summon Oni, then the other timed skills that are due.
6. **Loop** (§3.2) until a time limit, F12 or a safety event.
7. **End.** Keys are released (existing guard, `walker.py:487`), the watches stop, the logs are closed, the reason is written and shown.
   Nothing is pressed after a safety event: the bot does not close windows, answer dialogs or move the character. From P2 a
   *planned* end (time limit, rune not solvable, supplies low) first walks to the farm file's safe spot, if one is set.

### 3.2 Order of priority at every decision point

A decision point is a `between_moves` or `between_legs` call. `choose()` is a pure function that looks from the top and returns the first
thing that applies; after acting, the next decision point starts again from the top. Rows 0 and 1 do not wait for a decision point.

| Rank | What | Condition | Action | Where |
|---|---|---|---|---|
| 0 | Run end | F12, human input, any `SafetyMonitor` cause | Keys released at once from another thread, also in the middle of a schedule (`InputLayer.release_all`) | any time |
| 1 | Unsure state | `HudState` older than 2 s, or HP unreadable | Send nothing, wait for a good reading; after 10 s end the run (`hud_unreadable`). Same 10 s as H152 | hook blocks |
| 2 | HP potion, then MP potion | HP below 50 %, MP below 20 % [first values] and the last drink at least 1 s ago | Tap the potion key. Three drinks without a rise end the run (`supplies`) | both hooks, also in a rune trip |
| 3 | Rune | A rune is present and the policy in §3.3 says "go" | The rune trip | between legs only |
| 4 | Summons and buffs due | Off cooldown, character on the ground, not in a rune trip | One cast, longest cooldown first; Oni before all | both hooks |
| 5 | Attack | At a stop: the stop's attack entry. Between moves: with the farm file's move-attack chance | Best ready attack of the kit, else the filler Soul-Shatter Talisman | both hooks |
| 6 | Pick up | Only when `loot = "key"` | Tap the pick-up key once per stop after the attacks | between legs |
| 7 | Move | nothing above applied | Return `False`; the walker sends its move | between moves |

Reasons for the order. A potion comes before a rune because a dead character solves nothing, and a drink takes one key press. A rune comes
before buffs because its value is higher (§3.3) and because the trip itself runs row 2. Buffs come before attacks because Oni alone is the
steady damage and gives back 3 % HP and MP every 3 s while she is out (R1c §3, §7). Loot comes after attacks because drops lie there after a kill.

**Pace.** The game refills monsters every 7.56 s and killing faster than one full clear per wave gains nothing (R1b §1b). The engine therefore
measures its lap time. When a lap is shorter than one wave it spends the rest attacking at the stop with the most spawn points, not standing still.
Today a lap of Fossil Foundry 2 takes 257.86 s / 20 = 12.9 s in the simulator without any attack, so P1 laps will take two to three waves; P4 works on that.

**Cooldowns.** `CooldownBook` counts from the moment the board reports the key, adds the skill's cooldown and a small random delay from the timing model,
and never presses earlier. A summon has a fixed rhythm (Oni 55 s out, 60 s cooldown, R1c §3). Order skills can come back early through
Resonance (R1c §3); P1 ignores that and uses the timer, P2 may read the quickslot icon.

### 3.3 Runes as they spawn

**What a rune is worth.** Solving gives +100 % EXP for 180 s, and the next rune can appear 15 minutes after the solve (R1b §2.1, §2.3). So a trip pays for itself as long
as it costs under 180 s of farming, and every minute of waiting pushes all later runes back. An unsolved rune cuts EXP and drops to 0.5x after 5 minutes, 0.35x after 10,
0.2x after 15 and 0x after 20, on every map, and only solving lifts it (R1b §2.4).

**Time budget, from the moment the rune appears.**

| Step | Budget | Basis |
|---|---|---|
| Seen on the minimap | 2 s | `RuneWatch` looks every 1.0 s (`watch.py:73`) |
| Current leg finishes | 3 s usual, 20 s worst | One leg is a few moves; H153 caps it |
| Walk to the rune | 15 s | About one lap of the only measured map (12.9 s) |
| One try: panel, burst, reading, four keys, outcome | 8 s | `panel_wait_s` 2.0, `burst_s` 1.2, `outcome_window_s` 3.0 (`rune_params.py`), keys about 1 s [inference]; the game gives 10 s for the arrows (R1b §2.2) |
| Pause after a failed try | 8 s | `retry_wait_s`; the game blocks for about 3 s (R1b §2.2) |
| **First try finished** | **about 30 s** | sum |
| **Four tries finished** | **about 80 s** | H126 judges the reader on 4 tries |

**Policy** (`RunePolicy`, a pure function over the sighting's `first_seen_ns` and the attempts so far; all numbers are parameters).
- Age 0 to 5 minutes: go at the next leg end. One visit is at most 4 tries or 120 s. If it fails, farm for one lap, then visit again.
- Age 5 to 10 minutes (half EXP): the same, with 2 laps between visits, so the run still earns something and the saved tries can be compared.
- Age 10 minutes: end the run with `rune_unsolved`. From here at most 0.35x is earned, and four or more failed visits mean the reader or the map is wrong. Changing channel or map does not help (R1b §2.1).
- No route to the rune ends the run at once (H157, kept).
- H157 also says retries every 8 s have no limit. The rows above change that; see §8.2.

**While on a trip** the engine is in mode `RUNE`: only rows 0, 1 and 2 act. Oni is cast just before the trip when her cooldown is due within 20 s, because she protects and heals on the way.
The rune panel is an expected window during a try, so the overlay finder (§4.1) is told to accept it for that time only.
**After a solve** the engine logs the time from sighting to solve and goes back to the rotation; the walker re-plans from where the character stands.

## 5. Keyboard focus with nobody at the PC

**The problem.** The board's keys go to the window that has focus. The game must be in front, but H56 forbids asking Windows which window is in front, or finding or opening the game's window. During
the live observation another program's window lay over the game for minutes (R1g §5), so "it is probably in front" is not good enough.

| Option | How | Cost | Verdict |
|---|---|---|---|
| A. Hong leaves the game focused | He clicks the game last | Free, but every test starts with an agent working in a terminal, which takes the focus back | Allowed as the `focus = "manual"` setting (someone at the PC); not enough alone |
| **B. The board presses Alt+Tab, and the picture proves the result (chosen for P1)** | See below | One more key on the wire (Tab), which the wire change of §4.4 brings anyway | Chosen |
| C. The board as an ordinary mouse that clicks an empty spot of the game window | The minimap's place on the screen gives the game's place | A second HID report in the firmware, a new pairing, pointer movement to design and test. It is the only way to press buttons in game dialogs | Planned for P3, where reviving may need a click; then it becomes the better focus method too |
| D. Windows calls that activate a window, or key and mouse events made by software | | | Excluded: H56 for the first, H169 for the second |

**How B works.** Alt+Tab with n presses of Tab brings forward the n-th most recently used window. Trying n = 1, then 2, then 3 reaches every window once, because each window
visited moves to the front of the list [inference; proved by M1 with the game closed]. One schedule holds Alt, n times Tab and the release: 2 + 2n steps, so n is at most 7 with 16 steps.
Alt+Tab is handled by Windows itself, so none of the wrong windows receives a character. After each try the bot waits 0.5 s and asks the picture, in this order:
1. **Uncovered:** the minimap is found and the HUD anchor (§4.1) fits: HP, MP and EXP bars are where they belong.
2. **Active look:** the game's title bar has the look of an active window. The title bar lies directly above the game picture (R1g §3). That active and inactive differ enough is open fact O4, measured in M2.
3. **It obeys:** one short tap of an arrow key moves the character's dot on the minimap. An arrow key is harmless if 1 and 2 were both wrong.
All three must hold, otherwise the next n is tried; after 7 the run ends with `no_focus` and no other key was ever sent.

**During the run** `HudWatch` checks 1 and 2 five times a second. When either fails for 0.6 s [first value], the run ends with `focus_lost`: something took the focus, and keys would go to it.
P1 never tries to take the focus back in the middle of a run. If M2 finds no visible difference between active and inactive, check 2 is dropped and "two moves in a row changed nothing" takes its place, which the walker already sees.

**Our own windows** must not take the focus either: the rule that the app opens no window during a run stays (root `CLAUDE.md`, safety rules).
