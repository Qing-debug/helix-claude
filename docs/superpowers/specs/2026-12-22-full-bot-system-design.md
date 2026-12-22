# Full Kanna farming bot: top-level system design (DES-A)

Status: top layer of a top-down design, written 2026-12-22 on branch `p2-design`, based on code commit `eb2df2a` (`p2-bot`).
Readers: agents that write the subsystem designs (DES-B), the plans and the code. This file fixes what each subsystem
promises the others. It does not design the inside of any subsystem.

## 0. Index and reading rules

| § | Line | Title | Content |
|---|---|---|---|
| 1 | 39 | Feature list | every feature with phase, state today and mania.bot counterpart |
| 2 | 80 | Architecture | where the farming loop sits, diagrams, threads, camera ownership, packages: 2.1 L82, 2.2 L91, 2.3 L124, 2.4 L181, 2.5 L208 |
| 3 | 222 | The run loop | a run from start to end, order of priority, runes with time budget: 3.1 L224, 3.2 L237, 3.3 L267 |
| 4 | 296 | Contracts | types and promises per subsystem: 4.1 L302, 4.2 L333, 4.3 L352, 4.4 L383, 4.5 L411, 4.6 L430, 4.7 L469, 4.8 L484, 4.9 L498 |
| 5 | 505 | Keyboard focus with nobody at the PC | how the game gets the focus without asking Windows |
| 6 | 530 | In-game measurement plan | what must be measured in the game, how, for which phase |
| 7 | 555 | Phases | phases with gates |
| 8 | 571 | Decisions this design rests on or changes | decisions relied on and changed: 8.1 L573, 8.2 L591 |
| 9 | 602 | Subsystem designs to write next | DES-B1 to B9 with sizes and order |
| 10 | 622 | Risks and open facts | risks and open facts O1 to O19: 10.1 L624, 10.2 L639 |

**Source keys.** Every fact carries one of these. `R1a` to `R1g`, `R2a`, `R2b` and `INT1` are the research and
integration notes in `.superpowers/orchestrator/2026-12-22-full-bot/notes/` (`R1a-mania.md`, `R1b-farming.md`,
`R1c-kanna.md`, `R1d-anticheat.md`, `R1f-capabilities.md`, `R1g-screen.md`, `R2a-game.md`, `R2b-kanna-mania.md`, `INT1.md`); R2a and R2b win where they differ from R1b and R1c (R1b §5e on the Lie Detector is wrong, R2b §7 corrects R1c); a section follows as `R1b §2.4`.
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
| F9 | Run end on a Lie Detector or any unknown window | The bot lets go of the keys within about 1.5 s, says why, makes a sound on the PC and refuses to start again until the game has been looked at (H172, H5, §4.6) | P1, a gate item | Missing on every branch (R1f §2). The game does have a Lie Detector (R2a §0) | Lie detector: detect, alert, solve. Helix never solves |
| F10 | Other players | A player on the map ends an unattended farm run. This matters now: at level 53 the maps are mostly shared, and even a private copy takes up to 4 players (R2a §9) | P1 | Detection built on `p1d-detect` (unmerged); it never ends a run by design (R1f §3.8) | Max Others, CC Delay |
| F11 | Death | P1: the run ends with "died". P3: revive by holding the interact key (R2a §4), get back from town, go on, with a limit | P1 / P3 | Missing | Auto Revive, CC After Death |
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
| F25 | Treasure Hunter chests | Chests on the way are opened by normal attacks and their EXP jewel is picked up (at most 10 a day) | P2: noticed in recordings. P3: collected on purpose if no pet does it | Missing (R2a §6) | Not found (R1a §2) |
| F22 | Faster clearing | More monsters per wave: chained teleports, teleport and attack in one schedule | P4 | Missing; every move is one schedule plus a settle (R1f §3.2) | "chained flash jumps and teleports" |
| F23 | Kanna grows (level 53 to 260+) | The skill set follows the level in the profile | P2 as data, P3 for map changes by level | Missing | Keybinds per character |
| F24 | Several PCs: game on one, Helix on another | Nothing now | Not planned now; the seams stay (§2.5). Ruling in `ledger-R.md` ("single-PC architecture stays") | Capture and link are already injectable (`src/route/session.py` `make_link`, `RunExtras`) | Required by mania for official servers (R1d finding 4) |

**Not planned, with the reason.** Lie Detector solving and phone alerts (H172). Channel change: a rune follows the character
to any map (R1b §2.1), and level 60+ maps are copies for at most 4 players (H178); how it is done by keyboard is not published (R2a §8). It needs menu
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

It is called in `_pass` after the stop check of step 7 and before `_send` (`walker.py:313-315`). It returns `True` when it sent any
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
| F12 hook and stop worker | exists (`src/route/runtime.py:82`) | the one way to end a run | session `_on_stop` | anything slow |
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
| 1 | Unsure state | `HudState` older than 2 s, HP unreadable, or `dead` not known to be false | Send nothing, wait for a good reading; after 10 s end the run (`hud_unreadable`). Same 10 s as H152 | hook blocks |
| 2 | HP potion, then MP potion | HP below 50 %, MP below 20 % [first values] and the last drink at least 1 s ago | Tap the potion key. Three drinks without a rise end the run (`supplies`) | both hooks, also in a rune trip |
| 3 | Rune | A rune is present and the policy in §3.3 says "go" | The rune trip | between legs only |
| 4 | Summons and buffs due | Off cooldown, character on the ground, not in a rune trip | One cast, longest cooldown first; Oni before all | both hooks |
| 5 | Attack | At a stop: the stop's attack entry. Between moves: with the farm file's move-attack chance | Best ready attack of the kit, else the filler Soul-Shatter Talisman | both hooks |
| 6 | Pick up | Only when `loot = "key"` | Tap the pick-up key once per stop after the attacks | between legs |
| 7 | Move | nothing above applied | Return `False`; the walker sends its move | between moves |

Reasons for the order. A potion comes before a rune because a dead character solves nothing, and a drink takes one key press. A rune comes
before buffs because its value is higher (§3.3) and because the trip itself runs row 2. Buffs come before attacks because Oni alone is the
steady damage and gives back 3 % HP and MP every 3 s while she is out (R1c §3, §7).
The death check stands before everything else because one key, Interact, starts a rune and also revives: held by a dead character it sends her to the nearest town (R2a §4). So the interact key is only ever sent when
the newest `HudState` says `dead == False` and shows no unknown window, also inside the rune trip (§4.5). Loot comes after attacks because drops lie there after a kill.

**Pace.** The game refills monsters every 7.56 s and killing faster than one full clear per wave gains nothing (R1b §1b). The engine therefore
measures its lap time. When a lap is shorter than one wave it spends the rest attacking at the stop with the most spawn points, not standing still.
Today a lap of Fossil Foundry 2 takes 257.86 s / 20 = 12.9 s in the simulator without any attack, so P1 laps will take two to three waves; P4 works on that.

**Cooldowns.** `CooldownBook` counts from the moment the board reports the key, adds the skill's cooldown and a small random delay from the timing model,
and never presses earlier. A summon has a fixed rhythm (Oni 55 s out, 60 s cooldown). At level 53 every cooldown is fixed; early resets
start at level 100 (Resonance, Strongarm; R2b §2, §3). Taiwanese players report that Oni sometimes vanishes or stands idle (R2b §3), so P2 reads her gauge and recasts; P1 trusts the timer and logs the gauge.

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
The rune panel is an expected window during a try. The overlay finder (§4.1) accepts it for that time only, and only when the panel detector itself has recognised it: a Lie Detector that appears during a rune try must still end the run, before any arrow is pressed.
**After a solve** the engine logs the time from sighting to solve and goes back to the rotation; the walker re-plans from where the character stands.

## 4. Contracts

Common rules for every subsystem. A function that can fail returns `returns.result` `Success`/`Failure`, never raises to its caller (root `CLAUDE.md`, error handling).
"Unknown" is always `None` and never means "fine". Every time stamp is `time.perf_counter_ns()` (one clock, R1f §4). New code is snake_case. No name banned by
`tests/test_anti_cheat_names.py` may appear in `src/` or `tools/`. No heavy import (`ultralytics`, `torch`, `bettercam`) at module level.

### 4.1 Screen readers (`src/screen/`, thread `hud-watch`)

Responsibility: turn the published monitor picture into facts about the game's own display.

```python
@dataclass(frozen=True)
class ScreenFrame: bgr: np.ndarray; t_ns: int; minimap_box: tuple[int, int, int, int]   # whole monitor, BGR; SharedInfo.screen
@dataclass(frozen=True)
class Overlay: box: tuple[int, int, int, int]; first_seen_ns: int; kind: Literal["unknown", "death", "rune_panel"]
@dataclass(frozen=True)
class HudState:
    t_ns: int
    anchor_ok: bool                 # the HUD is where the minimap says it must be: game visible and uncovered
    title_active: bool | None       # the title bar looks active (O4)
    hp: float | None; mp: float | None; exp: float | None      # fractions 0..1
    dead: bool | None
    overlays: tuple[Overlay, ...]   # windows over the game that were not there at the start
    summons: Mapping[str, float | None]     # gauge of Oni, Tengu, Orochi, 0..1; used from P2
class HudWatch:
    def start(self) -> Result[None, str]; def stop(self) -> None
    def latest(self) -> HudState | None
    def expect(self, kind: str, until_ns: int) -> None      # e.g. the rune panel during a try
def read_hud(frame: ScreenFrame, layout: HudLayout) -> HudState     # pure; every reader is tested on saved crops
```

- **Anchor.** The game picture's top left is the minimap picture's top left minus (12, 33) (one frame, R1g §2; O3). All positions are offsets from it in `HudLayout`, a data file, because the window moves (R1g §3). A second landmark (the frame of the HP bar) must agree, otherwise `anchor_ok` is false.
- First layout values, from one frame, about 5 px exact (R1g §2): HP bar x 589 to 786, y 712 to 729; MP bar y 734 to 751; EXP bar x 0 to 1366, y 758 to 767; quickslots x 806 to 1363, y 688 to 755; Kanna's summon gauges x 63 to 208, y 310 to 535.
- **Unknown windows.** The rule to design: a region of the game picture that stays still while the world scrolls and was not there when the run started is a new window. It needs no template, which matters because the look of the Lie Detector mini-game in this game version is not published (R2a §0, O18). The rule must also work while she stands still, when the world does not scroll: then a large region that changed at once and stays counts. A false alarm is preferred over a miss (H5).
- Failure results: a reader that cannot read gives `None`; the watch itself failing is a `SafetyMonitor` cause (`watch_dead`).
- Must never: grab from the camera, keep or save the whole monitor picture (other windows may be on it; only the game picture may be written to disk), press a key.

### 4.2 Farming engine (`src/farm/engine.py`, thread `route-run`)

Responsibility: at each decision point choose and carry out one action by §3.2.

```python
class FarmEngine:
    def between_moves(self, ev: BetweenMoves) -> bool
    def between_legs(self, ev: BetweenLegs) -> None
def choose(state: HudState | None, due: Sequence[ActiveSkill], rune: RuneView, mode: Mode, where: Where, rules: FarmRules) -> Action | None   # pure
class CooldownBook:                      # one per run, route-run only
    def due(self, now_ns: int) -> tuple[ActiveSkill, ...]
    def cast(self, skill: ActiveSkill, sent_ns: int) -> None
class FarmExtras:                        # implements session.RunExtras; holds the RuneRunExtras and forwards every call to it
```

- `RunSession` accepts one extras object (R1f §3.6), so `FarmExtras` contains the rune run's object and calls each of its methods at the same moment; its own additions run before the rune's in `prepare` and after the rune's in `cleanup`.
- Failure results: a refused or timed-out key schedule (`InputError`) is logged and the cast stays due; three in a row or a lost link end the run through the paths that exist (exit 1).
- Must never: call `play` from another thread; block longer than the skill's lock time plus 0.5 s without checking the stop flag; move the character except by a turn on the spot; hold a key across two decision points.

### 4.3 Kanna's kit as data (`src/classes/kit.py`, `src/classes/kanna_kit.py`)

Responsibility: everything the bot knows about skills, in one table. No `if` on a skill's name anywhere else.

```python
class SkillKind(Enum): ATTACK; SUMMON; BUFF; ORDER; INSTALL; POTION
@dataclass(frozen=True)
class KitSkill:
    id: str; name: str; kind: SkillKind
    from_level: int                       # first character level that can have it
    until_level: int | None               # replaced by a later version (Soul-Shatter: Icon, Spirit, Dance)
    cooldown_s: float; duration_s: float | None
    lock_ms: int | None                   # time the character cannot act; None = not measured (O6)
    reach: Reach | None                   # box in game pixels in front of / around the character; None = not measured (O5)
    needs: str | None                     # id of the summon that must be out
    at_character: bool                    # press with Down so the summon strikes at Kanna (R1c §3)
    source: str                           # note and section, or measurement id
@dataclass(frozen=True)
class ActiveSkill: skill: KitSkill; key: Key; lock_ms: int      # a default lock is used, and logged, while lock_ms is None
def kit_for(kit: Sequence[KitSkill], level: int, keys: Mapping[str, str]) -> Result[ActiveKit, str]
```

- **Level 53** (R2b §2): Leap Talisman (teleport, no cooldown listed, always with an arrow key), Soul-Shatter Talisman: Icon (filler, strikes only in front, so facing matters), Summon Oni (55 s out, 60 s cooldown), [Order] Spinning Strike (12 s, only while Oni is out), Peacock's Plumage (attack speed, 200 s at skill level 10 but 20 s at level 1), and perhaps Evil's End Talisman (around her, 8 s; probably 0 to 1 skill points at this level).
- **From 60:** Tengu, Shikigami Charm (up-jump, allows one teleport in mid-air), Standby. **From 100:** Orochi, Heart-Wreck, Spirit Chains, Execute, Shade-Fletched Arrow. **140, 160, 200, 260:** later rows, R2b §2 and R1c §3. So the active kit is always chosen by level, and passing level 60 needs a new profile, not new code.
- Durations also depend on the points in the skill, so a profile may override `duration_s` and `cooldown_s` per skill, read once from the skill window.
- An Order skill pressed alone strikes where Oni stands, and Oni runs to monsters (R2b §7). With Down held it strikes in front of Kanna. Down must never overlap the jump key, or she drops through the platform (R2b §3).
- The kit changed completely on 2026-02-04 (R1c, finding 1), so no pre-2026 source may fill a row.
- No patch from v.267 to v.273 breaks a rotation below level 200 (R2b §1).
- A skill without a key in the profile is left out, with one log line. A key given to a skill she cannot have at her level is a `Failure`, so a wrong profile shows at start.
- Must never: contain code with side effects; hold key bindings (they belong to the profile).

### 4.4 Board: protocol, firmware, input layer (`src/input/`, `firmware/`)

Responsibility: press any key of an ordinary keyboard on a schedule, let go of everything on demand.

**Wire format v2 (decision D2).** A step stays 3 bytes: `delta_100us: u16`, then one byte that says which key changes: bit 7 = down or up, bits 0 to 6 = key code. The code is the HID
usage number (0x04 to 0x65 cover letters, digits, function keys, arrows, Space, Tab, Enter, Esc), and 0x78 to 0x7F stand for the eight modifiers. This works because every step already changes exactly
one key (R1f §3.2). The command length, 16 steps, 10 s and "ends with all keys up" stay. `VER` becomes 2, so an old board refuses a new command (`BAD_VERSION`) instead of pressing wrong keys.

| Option | Cost |
|---|---|
| **Key code per step (chosen)** | New parser and report builder in `protocol.h`, new `vectors.json`; afterwards no key ever needs a firmware change again |
| Wider mask with a fixed table | The step grows to 6 bytes or more, the command length and buffers change, and a key outside the table needs a new flash |
| Key table sent with each command | Two formats to check; more ways to be wrong |

On the PC `Key` stays an `IntFlag` with more bits and `Step.mask` stays, and only `encode_play` turns the difference between two masks into the key code. So `actions.py`, the walker and `SimLink` keep working unchanged.

```python
class InputLayer:                                                   # existing methods stay (src/input/input_layer.py)
    def __init__(self, link: Link, model: TimingModel, keys: MoveKeys = MoveKeys())       # teleport and jump key from the profile, default E and ALT
    def cast(self, key: Key, *, hold_with: Key | None = None, hold_ms: float | None = None, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]
    def switch_window(self, n: int) -> Result[ActionRecord, InputError]      # Alt held, Tab n times, 1 <= n <= 7
```

- `release_all` keeps its promise: callable from any thread, cuts a schedule in flight. New actions draw their times from `TimingModel`, so the `realism` check still covers them (R1f §3.2).
- **Identity (decision D6).** The Bluetooth identity the board reports today is vendor 0x05AC, product 0x820A (seen by Windows, R1g §4). It is the keyboard library's default (`ESP32_NIMBLE_Keyboard/NimBleKeyboard.h:128`), not a choice of ours; 0x05AC is registered to Apple [from general knowledge; DES-B4 confirms in the USB vendor list]. The board shall report what it is: Espressif's own number, 0x303A with product 0x1001, the same pair it already reports on USB (`firmware/README.md:22`), set with the library's `set_vendor_id`. The name "Guiness" stays, because `src/input/link.py:39` finds the board by it. DES-B4 reads every other identity text the library sends and makes each one true. This is about not carrying another maker's number, not about being less visible (`ledger-DES.md`, ruling of 2026-12-22).
- Flashing and re-pairing follow H15 and `firmware/README.md` "Pairing" (an agent has re-paired the board by script before, `firmware/README.md:164`). In-game keys only under H169.
- Must never: queue a second schedule; repeat a failed release; send a key the profile or a protocol rule does not name.

### 4.5 Rune solver in the farm (`src/rune_solver/`, thread `route-run`; sightings on `rune-watch`)

Responsibility: from a sighting to `SOLVED` or a counted failure, within the limits the farm gives.

```python
@dataclass(frozen=True)
class VisitLimit: max_tries: int = 4; max_s: float = 120.0
class RuneRunExtras: ...                                   # exists (src/rune_solver/run.py:198)
    def view(self) -> RuneView                             # present, number, first_seen_ns, visits, tries, last outcome
    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult      # new way in: one bounded visit, instead of the endless retry
    def guard(self, may_interact: Callable[[], bool]) -> None              # asked right before the interact key and before the arrows (today sent at src/rune_solver/solve.py:137)
```

- Exists and stays: the watch, the temporary node at the rune (H157), the trip, the readers, the attempt log and its pinned keys (R1f §4).
- To add: the icon asset (cut offline from the repo's marked rune frames, `data/runes/spawn/base/icon_boxes.json`, R1g §1), measured `RuneParams`, bounded visits, the farm's policy in place of `RuneRotation`'s "one trip per rune".
- Failure results: `TripResult.outcome`; `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP` and `STOPPED` end the run as today (`rotation.py:71`).
- Purple alone does not make a rune: one source gives purple as a colour of some other players too, so shape and exact colour decide (R2a §3).
- Must never: press the interact key while `may_interact()` is false (dead, unknown death state, unknown window), or while the character is known to hang on a rope (H157, orch225-3, orch225-4); press arrows it has not read.

### 4.6 Safety, focus and run end (`src/farm/safety.py`, `focus.py`, `human_input.py`)

Responsibility: one place where "the run must end now" is decided, first cause wins, and the reason reaches the user.

```python
class SafetyMonitor:
    def report(self, cause: StopCause, detail: str) -> None     # any thread; the first call ends the run, later ones are only logged
    def first(self) -> StopReport | None
    def beat(self, watch: str) -> None                          # each watch thread at least once per second
class HumanInputWatch:
    def start(self) -> Result[None, str]; def stop(self) -> None
class FocusKeeper:
    def bring_to_front(self, tries: int = 7) -> Result[None, str]      # §5
def idle_seconds() -> float | None                              # time since the last input on this PC; used only before a run, the board's own keys reset it
```

| Cause | Trigger [first values] | Exit code | `stop.json` reason |
|---|---|---|---|
| `DIED` | HP 0 or the death window, 2 readings in a row | 20 | `died` |
| `UNKNOWN_WINDOW` (Lie Detector included) | an unknown overlay for 1 s | 21 | `unknown_window` |
| `OTHER_PLAYER` | "joined" from the presence tracker (2 s, pd192-2) and still there 3 s later | 22 | `other_player` |
| `HUMAN_INPUT` | any input from a device that is not the board | 23 | `human_input` |
| `FOCUS_LOST`, `NO_FOCUS` | §5 | 24 | `focus_lost`, `no_focus` |
| `NO_EXP` | EXP unchanged for 120 s outside a rune trip | 25 | `no_exp` |
| `RUNE_UNSOLVED` | §3.3 | 26 | `rune_unsolved` |
| `SUPPLIES` | three drinks without a rise | 27 | `supplies` |
| `HUD_UNREADABLE` | HP unreadable or picture older than 2 s, for 10 s | 28 | `hud_unreadable` |
| `WATCH_DEAD` | a watch thread silent for 3 s | 29 | `watch_dead` |

Codes 0 to 14 are in use (`src/route/session.py`, exit mapping) and keep their meaning.

- **Lie Detector: what the bot does, and what happens to the character with nobody at the PC.** Nexon's system (v.264 notes, tested from 2025-11-20, live by 2026-03-17) shows a mini-game to a character flagged for unusual behaviour. Who fails it is sent to the Truth Booth, where moving, skills, chat, items and all game content are blocked, and must stay logged in there for a set time (R2a §0).
  The bot has no solver and sends no phone alert (H172). It sees a window it does not know, releases every key, ends the run with `unknown_window`, saves the game picture, plays a sound on the PC, and does nothing more. The mini-game stays open and uncovered, so a person in the room can still answer it.
  **With nobody there the mini-game will most likely run out and count as failed, and the character then sits in the Truth Booth [inference, R2a §0]. Repeated or unanswered tests are also the best-sourced cause of bans (R1d finding 5).** No part of the bot can prevent that; it can only not make it worse. A run in the Truth Booth cannot start either, because the map check of §3.1 fails there.
- **Lock after such an end.** `unknown_window` and `died` write `data/farm/needs_look.json`. While it exists every unattended start is refused. Hong clears it in the app; an agent may clear it only after looking at the saved picture and the live one and writing down that neither shows a Lie Detector, the Truth Booth or a dead character.
- **Telling the board from a person.** Windows' raw input names the device each event came from, so the watch compares it with the board's own device entry and needs no guess about timing [inference; DES-B6 checks Microsoft's documentation and proves it with the game closed, M1]. The watch stores only the kind of device and the time, never which key: anything more would be a key log (root `CLAUDE.md`, safety rules).
- It fails closed: if a watch cannot start, the run does not start.
- Must never: look at the game's process or window (H56); do anything after ending the run except release keys and write the reason; try to answer or close a window.

### 4.7 Profiles, farm files, GUI (`src/profile/`, `src/gui/`)

**New files on disk (decision D5).** JSON with a `version` number, written whole to a temporary file and then renamed; an unknown version is a `Failure` that names the file.

| File | Holds | Why there |
|---|---|---|
| `profiles/<name>.json` (gitignored, like `maps/`) | class, level, key per skill id, teleport, jump, interact, pick-up and potion keys, HP and MP limits, `loot`, `focus`, time limit, rune numbers that differ from the defaults | Belongs to a character, not to a map |
| `maps/<stem>.farm.json` beside the map, like the rope file (H94) | per stop: attacks, facing, casts to place there; move-attack chance per link; safe spot; portal marks; the size and a hash of the map CSV it belongs to | The map CSV has three readers and a fixed header (root `CLAUDE.md`, Map CSVs); it stays untouched, and a map without a farm file still walks |
| `farm.jsonl`, `farm_summary.json` in the run folder | §4.9 | Beside the existing run files |

GUI: one main tab as H155 decided (not built yet): settings rows across the top (profile, map, time limit), one status line with a History button, the picture and the saved runs below. Start builds the session through
`src.farm.session.make_farm_session(settings, shared, on_event, log)`, which also serves the command line `python -m src.farm.run`, so app and agent runs are the same run. New `RunEvent` kinds: `farm` (counters for the status line) and `rune`.
Editors for keys, skills and farm points follow in P2.
Must never: a dialog, focus or window-style call during a run; a Tk call from another thread (R1f §4).

### 4.8 Map setup (`src/farm/plan.py`, `src/gui/map_editor.py`, `tools/`)

Responsibility: a validated pair of map CSV and farm file for the map the character stands on.

```python
def load_farm_file(path: Path, node_map: Mapping[Hashable, Node]) -> Result[FarmPlan, str]
def validate_farm(plan: FarmPlan, rg: RouteGraph, ropes: RopeZones, kit: ActiveKit) -> list[Problem]     # an empty list = may run
```

- The validator refuses: a stop no route reaches; an upward move that starts on a portal (pressing Up on a portal leaves the map [general game knowledge, O12]); a stop inside a rope zone (H91 to H93); an attack the kit does not have; a map size that differs from the live minimap.
- P1 maps are drafted by an agent from a saved minimap picture, with the existing rope finder, then checked by the validator and by a simulator run on that map. No map file exists for the map the character is on now (R1g §5).
- Choosing a map. Only maps with monsters of level 60 or more are private copies, and up to 4 players can still share one; below that anybody can walk in (R2a §9). At level 53, monsters of level 58 to 62 give 1.05x EXP (R1b §1f). So the rule is: a compact map with level 60+ monsters if she kills them fast enough, else the map she stands on, accepting more run ends by other players.
- First candidates from one guide, layouts mostly unpublished (R2a §9): Silent Swamp (50 to 70, stacked platforms with a hidden portal; the guide calls it hard below about 60), Ice Valley II (65 to 80), The Desert Of Serenity (75 to 90, small and flat). The bot cannot travel between maps before P3, so in P1 and P2 the character is on the chosen map before a run starts.

### 4.9 Run log, measurement, simulator (`src/farm/farm_log.py`, `src/farm/measure/`, `src/route/sim/`)

- `farm.jsonl`: one line per cast, drink, rune visit, HUD change of at least 5 % and safety event, each with `t_ns`, lap, leg and position. `farm_summary.json`: EXP at start and end, EXP per hour, laps, seconds spent moving, casting, on runes and waiting, per rune the time from sighting to solve, the end reason. A write failure is one log line and never ends the run.
- Kills are not on the screen as a number, so EXP per hour is the yardstick; compare long runs only, because short ones can catch an extra wave (R1b §1d).
- Measurement tools send single planned schedules through the same `FarmExtras` safety set, never through a side door.
- The simulator gains: any key accepted, monsters that refill every 7.56 s at given points, attack boxes from the kit, HP that falls and rises, a rune that appears, scripted `HudState`. That is enough to test the order in §3.2, pace, rune policy and every end cause without the game. It proves logic, not farming speed.

## 5. Keyboard focus with nobody at the PC

**The problem.** The board's keys go to the window that has focus. The game must be in front, but H56 forbids asking Windows which window is in front, or finding or opening the game's window. During
the live observation another program's window lay over the game for minutes (R1g §5), so "it is probably in front" is not good enough.

| Option | How | Cost | Verdict |
|---|---|---|---|
| A. Hong leaves the game focused | He clicks the game last | Free, but every test starts with an agent working in a terminal, which takes the focus back | Allowed as the `focus = "manual"` setting (someone at the PC); not enough alone |
| **B. The board presses Alt+Tab, and the picture proves the result (chosen for P1)** | See below | One more key on the wire (Tab), which the wire change of §4.4 brings anyway | Chosen |
| C. The board as an ordinary mouse that clicks an empty spot of the game window | The minimap's place on the screen gives the game's place | A second HID report in the firmware, a new pairing, pointer movement to design and test | In reserve. Reviving needs no click (R2a §4), so nothing in P1 or P2 needs it; P3 takes it only if the way back from town does (O19) |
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

## 6. In-game measurement plan

**Safe conduct for every in-game step** (H169, and R1d §5 for caution). Before: PC idle for 10 minutes, no human input since, game on the second monitor, board answering. During: all of §4.6 armed, keys only through the board, a time limit on each
session (3 minutes at first), the game picture recorded. End at the first human input. After: write down what was seen, whatever the result. Nothing that inspects processes or windows runs while the game is open. A missing ban the next day proves nothing (R1d §5).
Everything marked "closed" needs no game and runs first, under H15 and H66.

| Id | Fact to measure | How | Game | Needed by |
|---|---|---|---|---|
| M1 | Alt+Tab reaches every window in at most n tries; raw input names the board; a mouse or key press by another device is told apart | Test windows and the board's keys into the harness sink | closed | P1 |
| M2 | Look of the title bar, active and inactive; does `anchor_ok` hold after the window moves | Pictures only, then the focus sequence with one arrow tap | open | P1 |
| M3 | HP, MP and EXP bar edges and colours; what the bar looks like at 20 %, 50 % and when a number covers it | Pictures while she takes damage and drinks | open | P1 |
| M4 | Cost of the whole-monitor picture every 0.2 s: minimap pictures per second and key lateness with and without it | Capture alone, then a `soak` with it running (H15) | closed | P1 |
| M5 | Teleport length left, right, up, down in minimap px on the farm map, landing spread, what happens with no platform in reach, teleport while on a rope. The 23 px upward reach needs it most: two players report shorter vertical teleports since the February 2026 rebuild (R2b §4), Hong's own figure has no recorded method (H3, H37), while the sideways length was recorded in November 2026 (H103) | Existing `src/route/harness/measure_moves.py` | open | P1 |
| M6 | Lock time per skill | Cast, then teleport after a growing delay; the shortest delay at which the dot moves is the lock. Read from the recorded pictures; 10 repeats per skill | open | P1 filler, Oni, Evil's End; P2 rest |
| M7 | Reach of each attack in game px, and game px per minimap px | From pictures: where the effect and the damage numbers appear relative to her; the scale from one measured walk seen in both pictures | open | P1 rough, P2 exact |
| M8 | The interact key opens the rune panel; time to panel; panel place; look of success and failure; `rune_dy_px`, `reach_px` | The first real runes, everything saved (the attempt log exists). Known before: four arrows in one row, 10 s, a block of about 3 s after a wrong answer (R2a §1, §2) | open | P1 |
| M9 | A potion's effect and its shortest repeat; does a pet drink or loot already | Pictures during M3 | open | P1 |
| M13 | Do Oni (and from level 60 Tengu) show as icons on the minimap, and does the dot finder still find her? On the Taiwanese version they do show (R2b §3) | One picture with Oni out, fed to `CharacterLocator` (`src/route/character.py`) | open, **first of all** | P1 |
| M14 | Colours of party, guild and friend dots; look of a chest and its jewel and whether a pet collects it; the channel menu | Pictures when they happen to appear in recordings; nothing is staged | open | P2, P3 |
| M10 | Summon and buff durations on her level, whether Oni vanishes or idles; does the cooldown show on the quickslot | Pictures over 3 minutes | open | P2 |
| M11 | The death window, how long the interact key must be held, the place of revival | Only when a death happens by itself; never caused on purpose | open | P3 |
| M12 | EXP per hour for each version of the bot on the same map | 30-minute runs, two per version | open | from P1 |

Each measured number lands in its data file (`HudLayout`, `KitSkill`, `RuneParams`, the profile) with the measurement id as its source. A number still missing keeps its default, and the run log says so.

## 7. Phases

Every phase ends with a full green `tools/check.py --full`, both simulator runs, an independent review, and its in-game gate. The ladder inside each gate is 3 minutes, 10 minutes, then the full length; a run that ends for a wrong reason sends the ladder back to the start.
"Wrong reason" means anything but the time limit, human input, or a true event (a real player, a real death).

| Phase | What the bot can do afterwards | Gate in the game | Ends a run |
|---|---|---|---|
| **0 Groundwork** | No farming yet. Wire v2 and the identity on the board, screen readers, `src/farm/` with the simulator, `p1d-detect` merged, the farm map file, M1 to M7 done | Focus sequence works 5 times out of 5; HUD readings right on 200 checked pictures; 0 keys after a run end | all of §4.6 |
| **1 Farm one map for 30 minutes, unattended and safe** | F1 to F15 as marked P1: route, filler attack, Oni and the other skills of her level, potions, runes tried within the budget, every run-end rule, log and summary, start from the app or the command line | One 30-minute run that ends by its time limit. EXP rises in every 2-minute window outside rune visits. No death. Every rune seen gets a visit within 30 s. A staged human input ends the run within 0.2 s. A strange window ends it within 1.5 s with no key afterwards, proved on recorded pictures with windows pasted in, during farming and during a rune try | as phase 0, plus time limit, no EXP, rune unsolved after 10 minutes |
| **2 Runes proven, full kit, real app** | Whole kit by level, measured locks and reaches, skip chance and mixed order, safe spot, one main tab with profile, skill and farm-point editors | Two runs of 2 hours. Over at least 10 runes: 9 of 10 solved within 5 minutes, median from sighting to solve at most 60 s. EXP per hour above phase 1 on the same map (M12) | the same |
| **3 Goes on after interruptions** | Revive by the interact key and get back to the map, chests, inventory and supplies, breaks, several routines and maps by level, unknown but harmless windows learned from phases 1 and 2 | A 4-hour run that survives one natural interruption, or the same proven in the simulator if none happens. At most 2 deaths per hour, then the run ends: each death costs 80 % of EXP and drops for 5 to 15 minutes at this level (R2a §4) | plus repeated deaths, bag full |
| **4 Faster** | Chained teleports, teleport and attack in one schedule, shorter settling, route tuned to the wave, map drafted from the minimap | EXP per hour at least 20 % above phase 2 on the same map, with no more run ends | the same |

Why runes are in phase 1 although unproven: a rune left alone halves EXP after 5 minutes (R1b §2.4). The first one comes after an unpublished number of kills and the next at least 15 minutes after a solve (R2a §2), so 30 minutes bring about one or two [inference], too few to prove a rate. So phase 1 tries and records, and phase 2 proves.
Run lengths beyond 30 minutes start only after the shorter gate has passed; R1d §5 advises short sessions, and nobody publishes a safe length.

## 8. Decisions this design rests on or changes

### 8.1 Relied on, unchanged

| Id | What it says, and where the design uses it |
|---|---|
| H56 | Nothing touches the game's process, memory or window: §5, §4.6. `tests/test_anti_cheat_names.py` keeps scanning `src/farm/`, `src/screen/`, `src/profile/` |
| H169 | In-game testing rules: §6, F8 |
| H15, H60, H66 | Tools with the game closed; who may answer "Is MapleStory closed?": M1, M4 |
| H172, H5 | No solver, no phone alerts, prefer a false run end: F9, §4.1, §4.6. The game's Lie Detector is confirmed since that decision (R2a §0); it stays as it is |
| H62 | Every run records its minimap pictures |
| H82 | Helix runs as administrator so F12 works |
| H94 | Extra map data in a file beside the CSV: §4.7 |
| H85, H88, H91 to H93 | Position, rope and node rules of the walker |
| H152, H153, H156 | 10 s bad picture, 20 s leg and 3 failed legs, capture restart |
| H155 | One main tab with one status line and a History button; §4.7 builds it |
| H126 | The rune reader is judged on 4 tries; the "accuracy unverified" label stays until it is lifted by decision |
| H178 | Heroic world: maps of level 60+ monsters are copies, no spawn booster |
| H104 (b) | The key-timing check stays gated on Hong; M4 uses `soak` instead |

### 8.2 Changed: each needs an adjudicator under H176 before it is built (decision D7)

| # | Decision today | Proposed change | Reason | If refused |
|---|---|---|---|---|
| C1 | H157 (orch240-3): a rune not reached is retried every 8 s "with no limit" | In a farm run, visits of at most 4 tries or 120 s with farming between them, and the run ends 10 minutes after the rune appeared (§3.3) | The rule was made for a rune test run. Unattended, endless tries earn nothing and repeat the same failure for hours | `VisitLimit` set to no limit; nothing else changes |
| C2 | pd192-4 (on `p1d-detect`): show other players and keep walking | In a farm run another player ends the run after 5 s. Plain walks keep pd192-4 | R1d §5 practice 2; the run is unattended | The cause is logged only |
| C3 | H76: `walker.py` frozen except named items | One more optional hook, `between_moves` (§2.2); `next_rotation` later | Reaction within a move | Option A: potions wait up to 20 s |
| C4 | H104 / vision rule "do not restructure `vision.py`" (R1f §4) | One added publish step in the capture loop (§2.4) | Its reason, the pending rune port, is gone since `eb2df2a` | `hud-watch` grabs itself, at the cost named in §2.4 |

The root `CLAUDE.md` safety bullets that say an agent never presses Start and never runs the walk or the rune run against the board are already replaced for in-game tests by H169; the docs unit DOCS-H168 rewrites them. Nothing here changes a safety decision.

## 9. Subsystem designs to write next

Estimates are the total context of the agent that writes the design. "Wave" says what can be written at the same time.

| Unit | Scope | Inputs | Contracts with siblings | Estimate | Wave |
|---|---|---|---|---|---|
| **DES-B1** Screen readers | §4.1, the capture publish step, M2, M3, M4 | R1g and its pictures, R2a §0, §3, §4, M13, `src/vision/` | gives `HudState` to B2, B6; `expect()` to B5 | ~110k | 1 |
| **DES-B2** Farming engine | §4.2, the hook, `choose`, `CooldownBook`, `FarmExtras`, pace, simulator additions of §4.9 | `walker.py`, `session.py`, `rune_solver/run.py` | takes B1, B3, B4 types as fixed here; gives modes to B5 | ~130k | 1 |
| **DES-B3** Kit and profile | §4.3, profile part of §4.7, the kit table by level | R1c, R2b | types to B2, B7, B8 | ~80k | 1 |
| **DES-B4** Board | §4.4: wire v2, firmware, identity, `cast`, `switch_window` | `src/input/`, `firmware/` | method names to B2, B6 | ~110k | 1 |
| **DES-B5** Runes in the farm | §3.3, §4.5, icon asset, bounded visits, M8 | `src/rune_solver/`, R2a (panel, colours), `data/runes/` | `RuneView`, `visit` to B2 | ~130k | 2, after B2 |
| **DES-B6** Safety, focus, human input | §4.6, §5, preflight, the in-game test protocol of §6 as a runnable checklist, M1 | B1's `HudState`, `runtime.py`, `p1d-detect` | `SafetyMonitor` to all | ~110k | 1 (types here are enough) |
| **DES-B7** App | GUI part of §4.7: the main tab of H155, start and status in P1, editors in P2 | `src/gui/`, H155, B3, B8 | uses `make_farm_session` | ~130k | 2, after B3 and B8 |
| **DES-B8** Farm maps | §4.8, the farm file, validator, the first map, map choice | R2a (maps), map editor, rope finder | `FarmPlan` to B2, B7 | ~90k | 1 |
| **DES-B9** Log and measurement | §4.9 log, summary, tools for M5 to M7, M10, M12 | B2's records, `measure_moves.py` | reads B2, B5 records | ~80k | 2, after B2 |

Wave 1 (B1, B2, B3, B4, B6, B8) can be written in parallel, because the types they share are fixed in §2.2 and §4. A unit that must change a shared type reports it instead of changing it alone.
Build order for phase 0: B4, B1, then B2 with B3 and B8, then B6; B5 and B9 follow, and the P1 part of B7 comes last.
Merges needed first: `p1d-detect` into `p2-bot` (rename its import contract "g", INT1 notes), `p1-minimap-lost`, `p1-cleanup`.

## 10. Risks and open facts

### 10.1 Risks

| Risk | Effect | What the design does |
|---|---|---|
| The account is banned (R1d: botting is against the rules by any method, including a board) | The project loses its test character | Accepted by Hong (H170). Passive means only, short sessions first |
| Running on the game's own PC: the one seller that documents its setup requires a second PC for official servers, reason unknown (R1d finding 4) | Unknown | Swappable ends (§2.5); decided by the ruling in `ledger-R.md` |
| A Lie Detector appears and nobody answers (R2a §0; best-sourced cause of a ban, R1d finding 5) | Truth Booth, a flagged account, possibly a ban | The bot lets go of the keys, leaves the window open and locks itself (§4.6); it cannot pass the test (H172). This risk stays open by decision |
| Oni's icon on the minimap covers or imitates Kanna's dot (R2b §3) | Wrong position, wrong moves | M13 before anything else in the game; if true, DES-B1 gets the fix in `src/route/character.py` |
| The unknown-window rule gives false alarms (level-up, quest and event notices; she passes level 60 soon) | Runs end early | Record every case; harmless ones become known windows in P3 |
| Her damage is low, she does not kill in one or two hits (R1c §8) | Low EXP, monsters in the way | Map choice by level (§4.8); measured in M12 |
| Her skill set changes at each job level and by patches | Wrong casts | Kit is data with a source per row |
| Another program covers the game (seen, R1g §5) | Blind bot | `anchor_ok` ends the run in 0.6 s |
| At level 53, maps below level 60 are shared with other players | More run ends by C2 | Prefer maps with level 60+ monsters |
| The new pairing after the identity change fails | No board until re-paired | Done with the game closed, by the documented script steps; undo is flashing the old sketch |

### 10.2 Open facts

| Id | Open fact | Where it plugs in | Settled by |
|---|---|---|---|
| O1 | Look of a solved and a failed rune; colours of party, guild and friend dots. Known: rune marker about (221, 102, 255), stranger's dot (221, 0, 0), own dot (255, 221, 68), four arrows in a row (R2a §1, §3) | `RuneParams`, detector; `src/watch` colour classes | M8, M14 |
| O2 | How many kills bring the first rune. Settled: 15 minutes between runes, only a 3 s block after a wrong answer (R2a §2) | `RunePolicy` numbers | M12 logs |
| O3 | Offset of the minimap to the game picture on maps with other minimap sizes and styles | `HudLayout.anchor` | M2 |
| O4 | Active and inactive title bar can be told apart | `HudState.title_active` | M2; fallback in §5 |
| O5 | Reach of each attack | `KitSkill.reach`, farm points | M7 |
| O6 | Lock time of each skill | `KitSkill.lock_ms` | M6 |
| O7 | Which skill sits on Q, W, R, 2 and D, and the points in each. Known: E the teleport, Ctrl basic attack, 1 a potion (R1g §2) | profile `keys`, kit rows | the skill window seen once, M6 |
| O8 | Does a pet drink and loot already | profile `loot`, potion limits | R2a, M9 |
| O9 | Does MP hold at level 53. The numbers say yes while Oni is out (R2a §5) | MP limit in the profile | M3 |
| O10 | Look of the death window, hold time of the interact key. Settled: the key revives, normally in the nearest town (R2a §4) | `Overlay.kind = "death"`, P3 | M11 |
| O11 | Which candidate map she can farm at level 53, and its layout | `maps/<stem>.csv` and `.farm.json` | DES-B8, M12 |
| O12 | Up on a portal leaves the map; how near counts | validator distance | M5, by keeping away and widening only if needed |
| O13 | Teleport landing rule with no platform in reach, teleport on a rope: not published (R2b §4) | walker parameters | M5 |
| O14 | Does the game's Buff Sequence (one key for many buffs, R2a §8) accept Kanna's buffs | kit rows, profile `keys` | P2, in the skill window |
| O15 | Does a bag that is full show a window | F21 | seen in recordings from P1 and P2 |
| O16 | How long the first grab after a rune burst takes, and how old `HudState` gets then | the 2 s limit in §3.2 row 1 | M8 |
| O17 | Look of a Treasure Hunter chest and its jewel, and whether a pet collects it | F25 | M14 |
| O18 | Look of the Lie Detector mini-game, how long it waits, how long the Truth Booth lasts | `Overlay.kind`, §4.6 | not published; only a recording of a real one, never provoked |
| O19 | How to get back from town to the farm map with keys only | F11, P3 | P3 design |
