# Full Kanna farming bot: top-level system design (DES-A)

Status: top layer of a top-down design, written 2026-12-22 on branch `p2-design`, based on code commit `eb2df2a` (`p2-bot`).
Corrected the same day after the review `DES-A-R` and the adjudication `ADJ267`.
Readers: agents that write the subsystem designs (DES-B), the plans and the code. This file fixes what each subsystem
promises the others. It does not design the inside of any subsystem.

## 0. Index and reading rules

| § | Line | Title | Content |
|---|---|---|---|
| 1 | 48 | Feature list | every feature with phase, state today and mania.bot counterpart |
| 2 | 89 | Architecture | where the farming loop sits, diagrams, threads, camera ownership, packages: 2.1 L91, 2.2 L100, 2.3 L148, 2.4 L211, 2.5 L244 |
| 3 | 258 | The run loop | a run from start to end, order of priority, runes with time budget: 3.1 L260, 3.2 L305, 3.3 L354 |
| 4 | 399 | Contracts | types and promises per subsystem: 4.1 L405, 4.2 L438, 4.3 L458, 4.4 L489, 4.5 L517, 4.6 L542, 4.7 L617, 4.8 L633, 4.9 L647, 4.10 L654 |
| 5 | 678 | Keyboard focus with nobody at the PC | how the game gets the focus without asking Windows |
| 6 | 730 | In-game measurement plan | what must be measured in the game, how, for which phase |
| 7 | 758 | Phases | phases with gates |
| 8 | 774 | Decisions this design rests on or changes | decisions relied on and changed: 8.1 L776, 8.2 L798 |
| 9 | 816 | Subsystem designs to write next | DES-B1 to B9 with sizes and order |
| 10 | 836 | Risks and open facts | risks and open facts O1 to O19: 10.1 L838, 10.2 L855 |

**Source keys.** Every fact carries one of these. `R1a` to `R1g`, `R2a`, `R2b` and `INT1` are the research and
integration notes in `.superpowers/orchestrator/2026-12-22-full-bot/notes/` (`R1a-mania.md`, `R1b-farming.md`,
`R1c-kanna.md`, `R1d-anticheat.md`, `R1f-capabilities.md`, `R1g-screen.md`, `R2a-game.md`, `R2b-kanna-mania.md`, `INT1.md`); `DES-A-R` and `ADJ267` are the review and the adjudication of this file, in the same folder. R2a and R2b win where they differ from R1b and R1c (R1b §5e on the Lie Detector is wrong, R2b §7 corrects R1c); a section follows as `R1b §2.4`.
`H…` is a heading in `docs/decisions.md`; H168 to H179 are not in that file yet and stand in that run's
`ledger-run.md` and `ledger-R.md`. `file:line` is the code at `eb2df2a`. `[inference]` is this design's own deduction.
`[first value]` is a number nobody has measured or published: it is a named parameter and its measurement is in section 6.

**Words.** A *stop* (noun, in a route) is a blue node of the map's rotation (`src/controller/map_format.py`). To avoid a
clash, ending a run is always written *end the run* or *run end* here. A *leg* is the walk to the next stop, a *move* is one
planner move (one key schedule), a *cast* is one key schedule that uses a skill. A *wave* is the server's monster refill,
7.56 s (community figure, R1b §1b). The *game picture* is the 1366x768 area the game draws (R1g §3).

**Decisions this design is built on.** The orchestrator ruled all of them on 2026-12-22, after the review and the adjudication. They are settled: a subsystem design
follows them and does not open them again.

| Id | Ruled | Where |
|---|---|---|
| D1 | B: the farming loop acts between legs and, through a new optional walker hook, between moves | §2.2 |
| D2 | A: wire format v2, one key code per step | §4.4 |
| D3 | A: the capture thread publishes the picture of the game's monitor. It is on by default only after M4 has shown that the keys are no later | §2.4 |
| D4 | B, amended: the board presses Alt+Tab and the picture proves the result, with the watch for a person armed first. If M2 finds no visible difference between an active and an inactive title bar, D4 comes back for a new ruling | §5 |
| D5 | A: new files on disk | §4.7 |
| D6 | The board reports a truthful identity: not Apple's number and not the number of the chip's USB-JTAG unit | §4.4 |
| D7 | Split into C1 to C7, the changes to earlier decisions, each with its undo | §8.2 |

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
| F9 | Run end on a Lie Detector or any unknown window | The bot lets go of the keys within about 1.5 s, says why, makes a sound on the PC and refuses every unattended start until a person has looked at the game (H172, H5, §4.6) | P1, a gate item | Missing on every branch (R1f §2). The game does have a Lie Detector (R2a §0) | Lie detector: detect, alert, solve. Helix never solves |
| F10 | Other players | A player on the map ends the run after 2 s, in farm runs and plain walks (Hong, 2026-12-14; H164). This matters now: at level 53 the maps are mostly shared, and even a private copy takes up to 4 players (R2a §9) | P1 | Detection built on `p1d-detect` (unmerged); it never ends a run by design (R1f §3.8) | Max Others, CC Delay |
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
| **B. Between legs and between moves (chosen)** | A plus one new optional walker hook, `WalkerConfig.between_moves`, made in the same way as `between_legs` | Reaction within one move while she walks (usually about 0.7 s: 348 moves in 257.86 s of simulated time, root `CLAUDE.md`; the exceptions are in the table of §3.2). The walker plans again from the measured position after every move (`RouteWalker.walk_leg`), so a cast between two moves cannot spoil a plan. With the hook `None` nothing changes, so the pinned trace test holds. It also fires while she walks to a rune, because `TripWalker` uses the same `_pass` | One more exception in a frozen file (H76; ruled as C3, §8.2) |
| C. New engine that calls `walk_leg` itself | The farm loop owns the thread and picks each destination | Free choice of the next stop (skip chance, loops, routines) | Repeats the retry rule (H153), lap records, the 50 ms key-release guard and the end mapping that live in `run`, `_run_laps`, `_walk_slot` (`walker.py:470-567`) and in the session; the saved-run and route-view files depend on them |
| D. Second thread that sends casts | Engine beside the walker, sharing `InputLayer` | Casts during movement | The board plays one schedule at a time and nothing orders the two senders (R1f §3.2); a cast could land between a teleport and its settle |

B is chosen because it adds the one missing reaction point and keeps every tested rule. Its known limit is the fixed rotation:
skip chance and several routines need the walker to ask for the next lap's stops. That is a second small hook (`next_rotation`, called
at the start of each lap), planned for P2 and P3 and left to DES-B2. If P4 shows that settling after each move is the
bottleneck, option C is taken then, with P1 to P3 results as the baseline.

**Contract of the new hook** (types live in `src/route/walker.py`, next to `BetweenLegs`):

```python
class HookDid(Enum):
    NOTHING = "nothing"           # no key sent, no wait: the walker sends next_move
    ACTED = "acted"               # a key schedule was sent: the walker reads the position and plans again
    HELD = "held"                 # no key sent, but the hook waited for a readable HudState (rank 1 of §3.2): the walker reads and plans again
@dataclass(frozen=True)
class BetweenMoves:
    lap: int; leg: int            # as in BetweenLegs; a leg that is walked again after a failure keeps its numbers (H153)
    moves_sent: int               # moves this leg has sent so far; the same number as in the last call = no move went out since then
    pos: tuple[int, int]          # the placed read this pass planned from
    read_ns: int                  # its stamp (perf_counter_ns)
    next_move: Move               # what the walker will send if the hook does nothing
    settled: bool                 # the last move's settle ended with her standing still; False = it ran out of time, so drink but do not cast or attack
class WalkerConfig: ...           # new last field, repr=False, default None
    between_moves: Callable[[BetweenMoves], HookDid] | None
```

1. **Place.** `RouteWalker._pass` calls it after the stop check of its step 7 and before `_send`. After the hook the walker looks at the stop flag again before anything else.
2. **Not on a rope move.** The walker does not call the hook when the planned move leaves a rope. `_rope_rule` counts a try before the send, so a hook that acted there would use up the tries for moves that
   were never sent, and two or three drinks on a rope would end the run as `off_map`. The cost is no potion and no row 1 check (§3.2) during at most two teleports and one jump-off (`planner.rope_move`); the watches can still end the run at any time.
3. **At most one attack per planned move (C3).** The engine remembers `(lap, leg, moves_sent)` of its last attack and gives no second attack for the same three numbers; each `between_legs` call clears the memory. So a move
   always follows an attack, and a move-attack chance of 1 means "attack before every move", not "never move".
4. **The 20 s of a leg (H153, amended by C7).** The time inside a hook that `ACTED` is left out of the leg's 20 s, up to `HOOK_LEG_CAP_S` = 10 s per leg [first value]; what goes beyond counts. The time of a hook that `HELD` is
   left out completely and does not use up the cap, because row 1 of §3.2 ends the run by itself after 10 s. The 10 s stall rule is moved by the same amounts. So a leg ends after at most 30 s of walking and acting, and three
   failed legs after at most 90 s, plus the time held. `LegRecord.start_ns` is not moved.
5. **The bad-picture clock starts again (C3).** After `ACTED` and `HELD` the walker calls `restart` on the leg's `BadStretch`. `BadStretch.bad` adds all the time since the previous read, so without this one bad read after a
   hold of 10 s would end the run as `bad_minimap`.
6. **Hook `None` is today's walker.** The digests of `tests/route/test_walker_trace.py` do not change. An exception in the hook leaves `run` through its `finally` with all keys released, as for `between_legs`.

The hook does not run after a failed position read, while the still rule or the rope rule waits, during a settle, at the stop itself (the leg has ended there), or while the rune panel is open. §3.2 says how long a potion can wait in each case.
`next_rotation` is not covered by the ruling on D1; DES-B2 brings it as a decision of its own.

### 2.3 Diagrams

Key: `[object: name : Class]` is an instance; `method()` is a call; `{thread: name}` is a thread; arguments are written
`parameter=argument`; `returns X → stored as y`.

**Simple view: objects and the calls between them.**

```
{thread: Tk main}
  [object: tab : MainTab] ──1 start()──▶ [object: session : RunSession(settings=run_settings, extras=farm_extras)]

{thread: route-run}   the only thread that sends keys
  [object: session : RunSession]                                        (the full start order is in §3.1)
     ├─2  prepare()          ▶ [object: farm_extras : FarmExtras]       returns Result[None, str] → stored as prepared; Failure = exit 5
     ├─2a attach(parts=RunParts(...)) ▶ [object: farm_extras]           returns None; only keeps the parts
     ├─3  ready()            ▶ [object: farm_extras]                    returns Result[None, StopReport] → stored as ready; inside: files against the map, first HudState, arm the watches, FocusKeeper.bring_to_front()
     ├─4  run()              ▶ [object: walker : RouteWalker]           returns Success(RunSummary) → stored as summary
     │      ├─5 between_moves(ev=BetweenMoves(...)) ▶ [object: engine : FarmEngine]   returns HookDid → stored as did
     │      └─6 between_legs(ev=BetweenLegs(lap, leg, record)) ▶ [object: engine]     returns None
     │              [object: engine : FarmEngine]
     │                 ├─7 latest()                         ▶ [object: hud : HudWatch]      returns HudState → stored as state
     │                 ├─8 due(now_ns=now)                  ▶ [object: book : CooldownBook] returns tuple[ActiveSkill, ...] → stored as due
     │                 ├─9 cast(key=k, stimulus_ns=None)    ▶ [object: layer : InputLayer]  returns Result[ActionRecord, InputError] → stored as sent
     │                 └─10 visit(ev=ev, limit=limit)      ▶ [object: rune : RuneRunExtras] returns TripResult → stored as visit (one bounded rune visit)
     ├─4a stop_report(trigger_source=source) ▶ [object: farm_extras]    returns StopReport | None → stored as report (exit code and reason, §4.10)
     └─4b ended(code=code, reason=reason, trigger_source=source) ▶ [object: farm_extras]   returns None; inside: the final look and the needs-a-look file (§4.6)

{thread: capture}      [object: capture loop] ──11 publish(frame, frame_ns)──▶ [object: shared : SharedInfo]   returns None
{thread: hud-watch}    [object: hud : HudWatch] ──12 report(cause=StopCause.DIED, detail=text)──▶ [object: safety : SafetyMonitor]   returns None
{thread: watch}        [object: players : Watcher] ──13 report(cause=OTHER_PLAYER, detail=text)──▶ [object: safety]
{thread: human-input}  [object: human : HumanInputWatch] ──14 report(cause=HUMAN_INPUT, detail=device kind)──▶ [object: safety]
{thread: F12 hook}     [object: stop_control : StopControl] ──15 on_stop()──▶ [object: session]
                       [object: safety] ──16 stop(source=cause.reason)──▶ [object: session]   returns None; the session hands it to stop_control.trigger(source) (one way to end a run)
```

**Detailed view: what happens inside the same steps.**

```
5/6 [object: engine : FarmEngine]
      between_moves(ev=ev)
        ├─ 5a  state = hud.latest()                              returns HudState → stored as state
        ├─ 5b  choice = choose(state=state, due=book.due(now_ns=now), rune=rune_view, mode=self.mode, where=ev)
        │                                                        returns Action | None → stored as choice   (pure function, §3.2)
        ├─ 5c  None → return HookDid.NOTHING
        └─ 5d  sent = act(choice=choice)                         returns Result[ActionRecord, InputError] → stored as sent
                 ├─ layer.cast(key=choice.skill.key, stimulus_ns=choice.stimulus_ns)
                 ├─ book.cast(skill=choice.skill, sent_ns=sent.report...)   returns None
                 ├─ farm_log.write(record=CastRecord(...))                  returns Result[None, str] (a Failure is one line, never an end)
                 └─ wait_lock(ms=choice.skill.lock_ms)                      returns False when the run ends meanwhile
2   [object: farm_extras : FarmExtras].prepare()
        ├─ load_profile(path=profile_path)          returns Result[Profile, str] → stored as profile
        ├─ kit_for(kit=KANNA_KIT, level=profile.level, keys=profile.keys)   returns Result[ActiveKit, str] → stored as kit
        └─ rune.prepare()                           returns Result[None, str]
3   [object: farm_extras : FarmExtras].ready()      the steps and their failures are in §3.1
        ├─ load_farm_file(path=farm_path, node_map=parts.node_map)              returns Result[FarmPlan, str] → stored as plan
        ├─ validate_farm(plan=plan, rg=parts.rg, ropes=parts.ropes, kit=kit)    returns list[Problem] → stored as problems
        └─ focus.bring_to_front()                                               returns Result[None, str] → stored as in_front
9   [object: layer : InputLayer].cast(key, stimulus_ns)
        └─ link.play(steps=plan.steps)              returns Result[SendReport, InputError] → stored as played   (src/input/input_layer.py:97)
11  [object: tracker : LostTracker].publish(frame, frame_ns)   exists;  new beside it: publish_screen(bgr=frame, frame_ns=ns, minimap_box=box or None)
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
monitor instead of the minimap box, cuts the minimap out of that same grab, does its usual checks on the cut, and publishes both, so no picture is lost (H104). The grab copies the whole screen
texture in any case and crops afterwards, so the extra cost is conversion and memory, not another wait (DES-A-R Q3). The alternative, letting `hud-watch` call
`CameraFrameSource.full_frame` five times a second, is rejected for the cost above.
- **Two publish points.** The search loop publishes too. When the minimap is covered, moved or gone, `follow.still_there` fails and `capture_and_process_minimap` goes back to searching the whole monitor; it then publishes
  each searched picture, at most one per `SCREEN_PERIOD_S`, after the search: with `minimap_box` when the search found the minimap, with `minimap_box=None` when it did not. The search uses a grab that keeps its stamp for this (today it
  uses `grab_frame`, which drops it). Without this second point nobody would see the picture of the very window that covers the minimap, and a Lie Detector would look like "no picture" (§4.6).
- **Who else uses the camera.** The rune solver, on `route-run`, during a rune visit only: `full_frame` while it waits for the panel and while it reads the outcome, and its burst of about 1.2 s (`RuneParams.burst_s`), during which nobody gets a picture.
  Readers must accept a screen picture that is up to 2 s old then.
- **Condition (C4).** The whole-monitor picture is on by default only when M4 shows the keys no later with it than without it. If they are later, `SCREEN_PERIOD_S` first goes to 0.5 s and M4 runs again; if they are still later, Hong is told the
  number. Undo: the period set to "off". A farm run cannot start then, because step 11b of §3.1 gets no `HudState`; walks and the rune run are as before.
- **Privacy.** The whole monitor can show Hong's other windows. It is kept in memory only. Only the game picture may be written to disk, in the gitignored `data/`.

**Run state.** `SharedInfo` keeps only capture output. The run's state (mode, cooldowns, rune policy, counters) belongs to `FarmEngine`
and is touched on `route-run` only. Other threads get immutable snapshots.

### 2.5 Packages and import rules

| Package | New | May import | May not import |
|---|---|---|---|
| `src/screen/` | yes: anchor, HUD readers, overlay finder, `HudWatch` | numpy, cv2, `returns` | any other `src` package (a leaf, like `src/watch`) |
| `src/farm/` | yes: engine, farm plan, cooldown book, safety, focus, human input, `FarmExtras`, farm log, `python -m src.farm.run` | `src.route`, `src.rune_solver`, `src.screen`, `src.watch`, `src.classes`, `src.input`, `src.profile` | `src.gui`, `src.main` |
| `src/classes/` | gains `kit.py` (types) and `kanna_kit.py` (data) | nothing of ours (contract b, R1f §4) | |
| `src/profile/` | yes: profile types, reader, writer | `src.classes`, `returns` | everything else |
| `src/route/` | one hook in `walker.py` (§2.2), five members and `StopReport` in `session.py` (§4.10) | as today | `src.farm`, `src.rune_solver` |
| `src/gui/` | main tab, editors | `src.farm.session` (the factory), `src.profile` | `src.input` directly (exists) |

Swappable ends: the capture is reached only through `SharedInfo` and the `Camera` protocol, the board only through the `Link` protocol
(`src/input/input_layer.py`). A second PC later replaces those two and nothing else.

## 3. The run loop

### 3.1 A run from start to end

**Start order.** This is the order in which `RunSession._run` works (`src/route/session.py`); the steps that are new for a farm run are marked. No key goes out before step 11e.

| # | Step | Method | A failure ends the start with |
|---|---|---|---|
| 1 | Command line or app checks: arguments, Helix runs as administrator (H82) | before `RunSession` | 2, 11 |
| 2 | Map CSV, route graph, ropes, position source | `_run` | 5 |
| 3 | **New.** An unattended start is refused while the needs-a-look file exists (§4.6) or while the PC has been idle for less than 10 minutes. Then the profile, the kit and the rune icon and models load. Last, the needs-a-look file is written with the state "running" | `FarmExtras.prepare()` | 5 |
| 4 | Capture starts, the first minimap picture arrives, the character's dot is found on it | `_run` | 3 |
| 5 | The board connects. `BleLink.connect` returns only after the board has answered a ping, so no other ping is needed. `InputLayer` is built with the profile's teleport and jump keys | `_run`, `move_keys()` | 4 |
| 6 | Run folder, leg log, farm log | `open(out)` | 2 |
| 7 | The walker is built with both hooks and handed over with the other parts. `attach` only keeps the parts: it has no way to fail | `attach(parts)` | |
| 8 | F12 and the one way to end a run start. Every later end goes through it | `StopControl.start` | 9 |
| 9 | Run files; the rune watch and `HudWatch` start. This method has no way to fail, so a watch that did not start is found in step 11c | `before_countdown()` | |
| 10 | Countdown: 0 s with `focus = "auto"`; with `focus = "manual"` the person clicks the game during it | `_run` | 0, `cancelled` |
| 11 | **New.** `ready()`, in the order a to e below | `FarmExtras.ready()` | its `StopReport` |
| 12 | The app is asked whether it still has the keyboard (H64, `_may_walk`; in a farm run this moves from the end of the countdown to here, because the click on Start gives the app the keyboard and step 11e takes it away). The recorder and the time limit start, then `walker.run()` | `_run` | 0, `cancelled` |

**Inside `ready()`:**

| Step | What | A failure ends the start with |
|---|---|---|
| a. Files against the map | `load_farm_file` with `parts.node_map`, `validate_farm` with `parts.rg` and `parts.ropes`, and the map size against the live minimap. It cannot run earlier, because `prepare()` has neither map nor picture | 5, `farm_file` |
| b. See | Within 5 s [first value] a fresh `HudState` with HP, MP and EXP readable, minimap and HUD uncovered, `dead == False`, no unknown window | 28, 20 or 21 |
| c. Arm | The watch for a person, the player watch and the HUD safety rules are on, and each has reported at least once (`SafetyMonitor.beat`). The player watch has looked for 2 s; a player who is already there means no start | 29, 15 |
| d. Idle, again | Unattended starts only: the PC has been idle for 10 minutes, measured right before the first key. After the first key only the watch counts, because the board's own keys reset the idle time | 23 |
| e. Focus | The game is brought to the front and proven to be there (§5). **The first key of the run goes out here** | 24, `no_focus` |

Arming comes before focus because H169 allows keys only while a watch for a person is running, and the focus step already sends keys (ADJ267, D4). While `ready()` runs, the walker is not yet handed to the session's stop, so
`FarmExtras.on_stop()` itself calls `InputLayer.release_all()`, and every wait inside `ready()` looks at the stop flag.

**An unattended start also needs a look by the agent that starts it.** In the 5 minutes [first value] before the start the agent looks at one picture of both monitors: no lock screen, administrator prompt, message box or full-screen remote window, no Claude Code
question waiting for an answer, and no window over the game. The start command takes the time of that look and refuses an older one; the picture of both monitors is not kept, because it can show Hong's windows. This look also covers what the
unknown-window rule cannot: a window that was already open when the run started (§4.1).

**The run.**
1. **First action.** The first farm action is a walker move, never a cast. Casts start after the first move whose measured effect was the expected one, so a wrong window can at most get movement keys (ADJ267, D4).
2. **Opening casts:** Summon Oni, then the other timed skills that are due.
3. **Loop** (§3.2) until a time limit, F12 or a safety event.
4. **End.** The keys are released (existing guard, `RouteWalker.stop_now` and the `finally` of `run`), then the logs are closed and the reason is written and shown. `HudWatch` goes on for the final look (§4.6), then the watches stop.
   Nothing is pressed after a safety event: the bot does not close windows, answer dialogs or move the character. From P2 a
   *planned* end (time limit, rune not solvable, supplies low) first walks to the farm file's safe spot, if one is set.
5. **No restart by itself.** Nothing in P1 or P2 starts a run again on its own. Whether an agent may start the next one is the rule in §4.6.

### 3.2 Order of priority at every decision point

A decision point is a `between_moves` call or one turn of the loop inside `between_legs`. `choose()` is a pure function that looks from the top and returns the first
thing that applies; after acting, the next decision point starts again from the top. Rows 0 and 1 do not wait for a decision point.

**Between moves** the engine takes at most one action per call and answers with `HookDid` (§2.2).

**Between legs** the engine loops, because the walker calls `between_legs` only once per finished leg. Each turn checks the stop flag, reads the newest `HudState`, calls `choose()` and acts. The loop ends when `choose()` returns `None`.
- *Budget of a stop.* `choose()` returns `None` when the stop's budget is used: the number of attacks in the stop's entry in the farm file, plus, at the stop with the most spawn points only, the attacks that fill up the wave (Pace, below). Rows 4 to 6 together
  take at most `STOP_MAX_S` = 10 s per stop [first value]; time spent in rows 1 to 3 does not count.
- *Rows 0 to 2* are looked at in every turn. *Row 6* comes once, after the last attack.
- *After a rune visit* the loop ends at once, because she no longer stands at the stop.
- *After a leg that did not reach its stop* (`ev.record.outcome` is `TIMED_OUT`; the walker calls the hook then too) rows 5 and 6 are left out.

| Rank | What | Condition | Action | Where |
|---|---|---|---|---|
| 0 | Run end | F12, human input, any `SafetyMonitor` cause | Keys released at once from another thread, also in the middle of a schedule (`InputLayer.release_all`) | any time |
| 1 | Unsure state | `HudState` older than 2 s, HP unreadable, `dead` not known to be false, `anchor_ok` or `title_active` false, or an unknown overlay in the newest `HudState`. So she stops sending at the first sign, before the 0.6 s or 1.0 s of §4.6 have passed | Send nothing, wait for a good reading; after 10 s end the run (`hud_unreadable`). Same 10 s as H152 | the hook waits and answers `HELD` |
| 2 | HP potion, then MP potion | HP below 50 %, MP below 20 % [first values] and the last drink at least 1 s ago | Tap the potion key. Three drinks without a rise end the run (`supplies`). Right before the interact key of a rune try the HP limit is 80 % [first value], because no potion can follow until the try is over | both hooks, and the `idle` callback in a rune visit (§4.5) |
| 3 | Rune | A rune is present and the policy in §3.3 says "go" | One bounded rune visit | between legs only |
| 4 | Summons and buffs due | Off cooldown, `settled`, not in a rune visit | One cast, longest cooldown first; Oni before all | both hooks |
| 5 | Attack | At a stop: while the stop's budget lasts. Between moves: `settled`, with the farm file's move-attack chance, and at most once per planned move (§2.2) | Best ready attack of the kit, else the filler Soul-Shatter Talisman | both hooks |
| 6 | Pick up | Only when `loot = "key"` | Tap the pick-up key once per stop after the attacks | between legs |
| 7 | Move | nothing above applied | Return `HookDid.NOTHING`; the walker sends its move | between moves |

Reasons for the order. A potion comes before a rune because a dead character solves nothing, and a drink takes one key press. A rune comes
before buffs because its value is higher (§3.3) and because rows 1 and 2 go on during the visit. Buffs come before attacks because Oni alone is the
steady damage and gives back 3 % HP and MP every 3 s while she is out (R1c §3, §7).
The death check stands before everything else because one key, Interact, starts a rune and also revives: held by a dead character it sends her to the nearest town (R2a §4). So the interact key is only ever sent when
the newest `HudState` says `dead == False` and shows no unknown window, also inside the rune trip (§4.5). Loot comes after attacks because drops lie there after a kill.

**How long a potion can wait.** Numbers from DES-A-R Q1 and I-1, partly inferred; M6 and M8 measure them.

| Situation | Longest wait | Why |
|---|---|---|
| Walking, attacking, casting | usually 0.7 s, at worst about 3 s | one move: reaction wait, schedule, settle of 0.15 to 2.0 s |
| Leaving a rope | up to three moves | the hook is not called on a rope move (§2.2) |
| Rune visit: walking, waiting, just before the interact key | as while walking | `between_moves` in the trip's walker, and the `idle` callback (§4.5) |
| Rune visit: from the interact key to the outcome | about 7 s | 2.0 s panel, 1.2 s burst, about 1 s of arrow keys, 3.0 s outcome. No other key may go out while the panel is open. This is why row 2 drinks at 80 % before a try |
| Bad minimap picture or unreadable HUD | up to 10 s, then the run ends | the bot is blind and sends no key at all (row 1, H152) |

**Pace.** The game refills monsters every 7.56 s and killing faster than one full clear per wave gains nothing (R1b §1b). The engine therefore
measures its lap time. When the last lap was shorter than one wave, the stop with the most spawn points gets as many extra attacks as fit in the missing time (at most 7.56 s), instead of standing still.
Today a lap of Fossil Foundry 2 takes 257.86 s / 20 = 12.9 s in the simulator without any attack, so P1 laps will take two to three waves; P4 works on that.

**Cooldowns.** `CooldownBook` counts from the moment the board reports the key, adds the skill's cooldown and a small random delay from the timing model,
and never presses earlier. A summon has a fixed rhythm (Oni 55 s out, 60 s cooldown). At level 53 every cooldown is fixed; early resets
start at level 100 (Resonance, Strongarm; R2b §2, §3). Taiwanese players report that Oni sometimes vanishes or stands idle (R2b §3), so P2 reads her gauge and recasts; P1 trusts the timer and logs the gauge.

### 3.3 Runes as they spawn

**What a rune is worth.** Solving gives +100 % EXP for 180 s, and the next rune can appear 15 minutes after the solve (R1b §2.1, §2.3). So a visit pays for itself as long
as it costs under 180 s of farming, and every minute of waiting pushes all later runes back. An unsolved rune cuts EXP and drops to 0.5x after 5 minutes, 0.35x after 10,
0.2x after 15 and 0x after 20, on every map, and only solving lifts it (R1b §2.4, one wiki page).

**Words.** A *try* is one round in which the four arrow keys were pressed (DC9, H154). A *visit* is one stay at the rune with a limited number of tries. Between two visits she farms.

**Time budget, from the moment the rune appears.**

| Step | Budget | Basis |
|---|---|---|
| Seen on the minimap | 2 s | `RuneWatch` looks every 1.0 s (`src/rune_solver/watch.py`) |
| Current leg finishes | 3 s usual, 30 s worst | One leg is a few moves; H153 with C7 caps it |
| Walk to the rune | 15 s | About one lap of the only measured map (12.9 s) |
| One try: panel, burst, reading, four keys, outcome | 8 s | `panel_wait_s` 2.0, `burst_s` 1.2, `outcome_window_s` 3.0 (`rune_params.py`), keys about 1 s [inference]; the game gives 10 s for the arrows (R1b §2.2) |
| Pause after a failed try | 8 s | `retry_wait_s`, as built. It is a parameter: Hong's later words say 2 s, and question QB454 on this is open. 2 s is enough, because the 3 s outcome window already covers the game's block of about 3 s (R1b §2.2) |
| **First try finished** | **about 30 s** | sum |
| **Four tries finished** | **about 80 s** | H126 judges the reader on 4 tries |

**Policy** (`RunePolicy`, a pure function over the sighting's `first_seen_ns`, the visits so far and the EXP clock; all numbers are parameters). It amends H157 for farm runs (C1, §8.2).
1. **Go** at the next `between_legs` call after the rune is seen.
2. **One visit is at most 4 tries or 120 s**, whichever comes first. The 120 s start with the visit and include the walk; a round that has begun is finished.
3. **One lap of farming between two visits,** the same at every age of the rune. Visits do not get rarer with age, because the farming a visit costs is worth less the older the rune is (ADJ267, C1).
4. **No limit on the number of visits,** and no end after a fixed time.
5. **From `rune_end_min` = 20 minutes after the first sighting** (a number in the profile) the engine first farms 2 minutes without a visit. If no EXP came in them, the run ends with `rune_unsolved`: farming earns nothing any more and the tries did not help.
   If EXP did come, the sighting is doubtful, since a real rune leaves 0x by then: farming goes on, with one visit every 5 minutes. A test run may set `rune_end_min` to 10 to look at the saved tries sooner.
6. **Failed answers carry over.** An answer that failed for this rune is not pressed again in a later visit to the same rune (DC9). Today the list lives in one trip (`_Trip.failed` in `trip.py`); it moves to `RuneTrip`, kept per rune number like `_keyed`.
7. **No route to the rune ends the run at once** with exit 14 (H157, kept: Hong's words are "stop the run and alert the user").
8. The supervised rune run (`python -m src.rune_solver.run`) keeps H157 as it is: no limit on tries, no farming between them.

| Case | What happens |
|---|---|
| Solved in some visit | The engine logs the time from sighting to solve and goes back to the rotation; the walker plans again from where she stands |
| The board refuses the arrow keys | Not a try and rules out no answer, but the 120 s run on (C6, H154). Logged as its own kind, "arrow input ignored" |
| The panel never opens (wrong spot or wrong key) | Not a try; the 120 s end the visit. A visit without any panel is one line of its own in the log, because the reader is not at fault |
| A false sighting: purple map art or a purple player dot (R2a §3) | The visits end by their limits, EXP keeps coming at minute 20, so farming goes on (point 5) |
| The rune was already there at the start | Its real age is unknown; the clock starts at the first sighting and the EXP test decides |
| The rune is gone (another player used it) | The visit ends as `RUNE_GONE`; farming goes on |
| Low HP, death, unknown window, F12 or a person at the PC during a visit | Rows 0 to 2 of §3.2 come first, without change |
| The time limit comes while a rune is there | The time limit is the reason |

**During a visit** the engine is in mode `RUNE`: only rows 0, 1 and 2 act. Oni is cast just before the visit when she is off cooldown, because she protects and heals on the way; this is the one place where row 4 goes before row 3.
The rune panel is an expected window during a try. The overlay finder (§4.1) accepts it for that time only, and only when the panel detector itself has recognised it: a Lie Detector that appears during a rune try must still end the run, before any arrow is pressed.

## 4. Contracts

Common rules for every subsystem. A function that can fail returns `returns.result` `Success`/`Failure`, never raises to its caller (root `CLAUDE.md`, error handling).
"Unknown" is always `None` and never means "fine". Every time stamp is `time.perf_counter_ns()` (one clock, R1f §4). New code is snake_case. No name banned by
`tests/test_anti_cheat_names.py` may appear in `src/` or `tools/`. No heavy import (`ultralytics`, `torch`, `bettercam`) at module level.

### 4.1 Screen readers (`src/screen/`, thread `hud-watch`)

Responsibility: turn the published monitor picture into facts about the game's own display.

```python
@dataclass(frozen=True)
class ScreenFrame: bgr: np.ndarray; t_ns: int; minimap_box: tuple[int, int, int, int] | None   # whole monitor, BGR; SharedInfo.screen; None = the search did not find the minimap
@dataclass(frozen=True)
class Overlay: box: tuple[int, int, int, int]; first_seen_ns: int; kind: Literal["unknown", "death", "rune_panel"]
@dataclass(frozen=True)
class HudState:
    t_ns: int
    anchor_ok: bool                 # minimap found and the HUD where the minimap says it must be: game visible and uncovered
    title_active: bool | None       # the title bar looks active (O4)
    hp: float | None; mp: float | None; exp: float | None      # fractions 0..1
    dead: bool | None
    overlays: tuple[Overlay, ...]   # windows over the game (see "Unknown windows")
    summons: Mapping[str, float | None]     # gauge of Oni, Tengu, Orochi, 0..1; used from P2
class HudWatch:
    def start(self) -> Result[None, str]; def stop(self) -> None
    def latest(self) -> HudState | None
    def expect(self, kind: str, until_ns: int) -> None      # e.g. the rune panel during a try
def read_hud(frame: ScreenFrame, layout: HudLayout) -> HudState     # pure; every reader is tested on saved crops
```

- **Anchor.** The game picture's top left is the minimap picture's top left minus (12, 33) (one frame, R1g §2; O3). All positions are offsets from it in `HudLayout`, a data file, because the window moves (R1g §3). A second landmark (the frame of the HP bar) must agree, otherwise `anchor_ok` is false.
- **A covered minimap or HUD.** When `minimap_box` is `None`, `HudWatch` goes on with the last known anchor: it still looks for overlays there, and `anchor_ok` is false. When the minimap is found at another place (the game window was moved), the anchor is computed again before any verdict.
  Covered for 1.0 s counts as an unknown window, not as a lost focus (§4.6). "No new picture" is neither: it only makes `HudState` old.
- First layout values, from one frame, about 5 px exact (R1g §2): HP bar x 589 to 786, y 712 to 729; MP bar y 734 to 751; EXP bar x 0 to 1366, y 758 to 767; quickslots x 806 to 1363, y 688 to 755; Kanna's summon gauges x 63 to 208, y 310 to 535.
- **Unknown windows.** The rule to design: a region of the game picture that stays still while the world scrolls and was not there when the run started is a new window. What was there at the start was looked at by the agent or the person who started the run (§3.1). It needs no template, which matters because the look of the Lie Detector mini-game in this game version is not published (R2a §0, O18). The rule must also work while she stands still, when the world does not scroll: then a large region that changed at once and stays counts. A false alarm is preferred over a miss (H5).
- Failure results: a reader that cannot read gives `None`; the watch itself failing is a `SafetyMonitor` cause (`watch_dead`).
- Must never: grab from the camera, keep or save the whole monitor picture (other windows may be on it; only the game picture may be written to disk), press a key.

### 4.2 Farming engine (`src/farm/engine.py`, thread `route-run`)

Responsibility: at each decision point choose and carry out actions by §3.2: one per `between_moves` call, a loop in `between_legs`.

```python
class FarmEngine:
    def between_moves(self, ev: BetweenMoves) -> HookDid
    def between_legs(self, ev: BetweenLegs) -> None
def choose(state: HudState | None, due: Sequence[ActiveSkill], rune: RuneView, mode: Mode, where: Where, rules: FarmRules) -> Action | None   # pure
class CooldownBook:                      # one per run, route-run only
    def due(self, now_ns: int) -> tuple[ActiveSkill, ...]
    def cast(self, skill: ActiveSkill, sent_ns: int) -> None
class FarmExtras:                        # implements session.RunExtras; holds the RuneRunExtras and forwards every call to it
```

- `RunSession` accepts one extras object (R1f §3.6), so `FarmExtras` contains the rune run's object and calls each of its methods at the same moment; its own additions run before the rune's in `prepare` and after the rune's in `cleanup`.
  The one exception is the rune's `between_legs`: a farm run does not call it and calls `visit` instead (§4.5). The members the session gains are in §4.10, the start order in §3.1.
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
- **Identity (decision D6).** Ruled: a truthful identity, neither Apple's 0x05AC nor 0x303A with product 0x1001, which is the chip's built-in USB-JTAG unit and not a keyboard. The pair named below is therefore withdrawn; the right one is being taken from Espressif's and the Bluetooth SIG's documents. The Bluetooth identity the board reports today is vendor 0x05AC, product 0x820A (seen by Windows, R1g §4). It is the keyboard library's default (`ESP32_NIMBLE_Keyboard/NimBleKeyboard.h:128`), not a choice of ours; 0x05AC is registered to Apple [from general knowledge; DES-B4 confirms in the USB vendor list]. The board shall report what it is: Espressif's own number, 0x303A with product 0x1001, the same pair it already reports on USB (`firmware/README.md:22`), set with the library's `set_vendor_id`. The name "Guiness" stays, because `src/input/link.py:39` finds the board by it. DES-B4 reads every other identity text the library sends and makes each one true. This is about not carrying another maker's number, not about being less visible (`ledger-DES.md`, ruling of 2026-12-22).
- Flashing and re-pairing follow H15 and `firmware/README.md` "Pairing" (an agent has re-paired the board by script before, `firmware/README.md:164`). In-game keys only under H169.
- Must never: queue a second schedule; repeat a failed release; send a key the profile or a protocol rule does not name.

### 4.5 Rune solver in the farm (`src/rune_solver/`, thread `route-run`; sightings on `rune-watch`)

Responsibility: from a sighting to `SOLVED` or a counted failure, within the limits the farm gives.

```python
@dataclass(frozen=True)
class VisitLimit: max_tries: int = 4; max_s: float = 120.0     # a try = a round whose four arrow keys were pressed; the seconds run on for every round
class RuneRunExtras: ...                                   # exists (src/rune_solver/run.py)
    def view(self) -> RuneView                             # present, number, first_seen_ns, visits, tries, last outcome
    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult      # new way in for a farm run: one bounded visit, instead of the endless retry
    def guard(self, may_interact: Callable[[], bool]) -> None              # asked right before the interact key and before the arrows (sent in src/rune_solver/solve.py)
    def idle(self, call: Callable[[bool], None]) -> None                   # the engine's rows 1 and 2 while the trip waits; the argument is before_interact
```

- **The visit's end.** `visit` returns the outcome of its last round when the limit is used up. Whether the rune is still there is in `view()`. The farm's policy (§3.3) decides about the next visit.
- **Potions during a visit (I-1 of the review).** `RuneTrip.run` goes from one try to the next without a `walk_leg`, so the walker's hook does not run there. The trip therefore calls `idle` in every slice of `_retry_wait`, in the approach's own waits, and
  with `before_interact=True` right before the interact key. The call may drink or wait, never cast, attack or move her. After it the trip takes a fresh position read as it does today. It is never called between the interact key and the outcome.
- **What counts as a try (C6).** `max_tries` counts only rounds whose four arrow keys the board accepted. Refused arrow keys (H154), a refused interact key, no panel and arrows that could not be read are not tries; all of them use the 120 s.
  H154 is decided but **not built**: today `solve.py` and step 4 of `RuneTrip.run` treat a refused send like a sent one and add its answer to `failed`. DES-B5 makes it its **first build unit** (`solve.py`, `attempt_log.py` with the value "arrow input ignored", the readers of the log), before the bounded visit, because the visit counts by it.
- Exists and stays: the watch, the temporary node at the rune (H157), the trip, the readers, the attempt log and its pinned keys (R1f §4).
- To add: the icon asset (cut offline from the repo's marked rune frames, `data/runes/spawn/base/icon_boxes.json`, R1g §1), measured `RuneParams`, H154, bounded visits, failed answers kept per rune number across visits (§3.3, point 6), the `idle` callback, the farm's policy in place of `RuneRotation`'s "one trip per rune".
- Failure results: `TripResult.outcome`; `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP` and `STOPPED` end the run as today (`rotation.py:71`).
- Purple alone does not make a rune: one source gives purple as a colour of some other players too, so shape and exact colour decide (R2a §3).
- Must never: press the interact key while `may_interact()` is false (dead, unknown death state, unknown window), or while the character is known to hang on a rope (H157, orch225-3, orch225-4); press arrows it has not read.

### 4.6 Safety, focus and run end (`src/farm/safety.py`, `focus.py`, `human_input.py`)

Responsibility: one place where "the run must end now" is decided, first cause wins, and the reason reaches the user.

```python
class StopCause(Enum): DIED; UNKNOWN_WINDOW; OTHER_PLAYER; HUMAN_INPUT; FOCUS_LOST; NO_FOCUS; NO_EXP; RUNE_UNSOLVED; SUPPLIES; HUD_UNREADABLE; WATCH_DEAD
    # each member carries its exit code and its stop.json reason, the table below
class SafetyMonitor:
    def report(self, cause: StopCause, detail: str) -> None     # any thread; the first call ends the run through RunSession.stop(source=cause.reason), later ones are only logged
    def first(self) -> StopReport | None                        # StopReport is defined in §4.10
    def beat(self, watch: str) -> None                          # each watch thread at least once per second, also while it waits for a picture
class HumanInputWatch:
    def start(self) -> Result[None, str]; def stop(self) -> None
class FocusKeeper:
    def bring_to_front(self) -> Result[None, str]               # §5: one pass, at most 7 tries or 20 s
def idle_seconds() -> float | None                              # time since the last input on this PC; used only before a run, the board's own keys reset it
def restart_rule(code: int, reason: str | None, trigger_source: str | None, look: FinalLook | None) -> Literal["may_restart", "needs_look"]   # pure; the rule below
```

**Causes and exit codes.** `StopCause` is the only place that gives out the exit codes 20 to 29, and its owner is DES-B6. No other unit defines or reuses one. Codes 0 to 14 are in use (`src/route/walk.py`, `src/rune_solver/run.py`) and keep their meaning.

| Cause | Trigger [first values] | Exit code | `stop.json` reason |
|---|---|---|---|
| `DIED` | HP 0 or the death window, 2 readings in a row | 20 | `died` |
| `UNKNOWN_WINDOW` (Lie Detector included) | On fresh pictures for 1.0 s: an unknown overlay, or the minimap or the HUD covered or gone (`anchor_ok == False`) | 21 | `unknown_window` |
| `OTHER_PLAYER` | "joined" from the presence tracker, that is after its 2 s (pd192-2), with no extra time | 15 | `other_player` |
| `HUMAN_INPUT` | any input from a device that is not the board, except the F12 key, which has its own path | 23 | `human_input` |
| `FOCUS_LOST` | the HUD is uncovered but the title bar looks inactive for 0.6 s (§5) | 24 | `focus_lost` |
| `NO_FOCUS` | §5 | 24 | `no_focus` |
| `NO_EXP` | EXP unchanged for 120 s of farming; the clock stands still during a rune visit | 25 | `no_exp` |
| `RUNE_UNSOLVED` | the 2 minutes of §3.3 point 5 brought no EXP | 26 | `rune_unsolved` |
| `SUPPLIES` | three drinks without a rise | 27 | `supplies` |
| `HUD_UNREADABLE` | HP unreadable or picture older than 2 s, for 10 s | 28 | `hud_unreadable` |
| `WATCH_DEAD` | a watch thread silent for 3 s | 29 | `watch_dead` |

- `OTHER_PLAYER` has code 15 and not 22, because plain walks end for the same event (Hong's decision of 2026-12-14, orch242-1 "for now, do A"; H164 is to be written) and their approved plan (`OTHERSTOP264`) uses 15 with this reason. One event has one code; 22 stays unused.
- **One owner of "first".** `StopControl` records the first trigger and its source. A safety cause counts as the end of the run only when that first source is its own reason; when F12 came first, the run ended by F12, and the cause is only logged.
- **No new picture is not a cause.** While the rune solver takes its burst, or the capture restarts (H156), no picture arrives. That is neither a covered window, nor a lost focus, nor a dead watch; only the 10 s of `HUD_UNREADABLE` run.

**The needs-a-look rule.** It is stated only here; every other section points to it. After each end of a farm run there is one question: may the next run start with nobody at the PC? There are two answers, *may restart unattended* and *needs a look*.
The answer is **needs a look**, unless both conditions hold. This is also the answer for a reason nobody has listed, for an exception, for a killed process and for a power cut.

*Condition 1: the reason is on this closed list.*

| End | Exit code | Reason in `stop.json` (trigger source) |
|---|---|---|
| Planned | 0 | `max_laps`; `stopped` (`timer`) |
| By a person | 0, 23 | `stopped` or `cancelled` (`hotkey`, `sigint`, `button`, `window_close`, `app_focus`, `countdown_focus`); `human_input` |
| Another player | 15 | `other_player`. The next unattended start waits until the dot has been gone for 5 minutes [first value] |
| Refused before the first key for a reason that is not the game's picture | 2, 4, 5, 9, 11 | |

Everything else needs a look: today 1, 3, 6, 7, 10, 12, 13, 14, 20, 21, 24 to 29. A new code or reason needs a look until a decision puts it on the list.

*Condition 2: the final look is clear.* It applies to every run that reached `ready()`, whatever its reason. After the keys are released, `HudWatch` goes on for 2 s [first value], which is longer than the 1.0 s an unknown window needs. The look is clear when fresh pictures came and all of them show the minimap and the HUD
uncovered, no unknown overlay and `dead == False`. No fresh picture means not clear. This catches a window that opened in the same second as another end, for example a Lie Detector right after the time limit.

*How it works.*
1. `prepare()` writes `data/farm/needs_look.json` with the state "running", the run folder and the time, before the capture starts and so before the first key. Only `ended()` (§4.10) removes it, and only when `restart_rule` says `may_restart`. In every other case `ended()` completes it with the
   exit code, the reason, what the final look showed and the path of the last game picture. A crash, a killed process or a power cut leaves the file as it was, so an agent ends its test runs by the time limit and never by killing the process. So "needs a look" is what happens when nothing else happens.
2. While the file exists, `prepare()` refuses every unattended start (exit 5; the text names the earlier reason and the picture) and leaves the file as it is. A start from the command line always counts as unattended. A start in the app shows the reason and the picture and goes on only after the person has clicked
   "I have looked at the game", which removes the file.
3. Only a person removes the file. An agent never deletes or changes it, however harmless the picture looks to it.
   No program without this check may run unattended in the game: the plain walk (`src/route/walk.py`), the rune run (`src/rune_solver/run.py`) and `src/route/harness/measure_moves.py`, as they are today, need a person at the PC.
   Unattended measurements go through `FarmExtras` (§4.9).
4. An end that needs a look plays a sound on the PC and shows the reason in the app.

Consequence for a covered window: whichever reader notices it first, `unknown_window` after 1.0 s, `focus_lost`, `hud_unreadable`, the walker's own `bad_minimap`, `off_map` or `unreached`, or a time limit in the same second, the run ends in this one state. The name of the cause may differ, the block does not.

- **Lie Detector: what the bot does, and what happens to the character with nobody at the PC.** Nexon's system (v.264 notes, tested from 2025-11-20, live by 2026-03-17) shows a mini-game to a character flagged for unusual behaviour. Who fails it is sent to the Truth Booth, where moving, skills, chat, items and all game content are blocked, and must stay logged in there for a set time (R2a §0).
  The bot has no solver and sends no phone alert (H172). It sees a window it does not know, or finds the minimap or the HUD covered, releases every key, ends the run with `unknown_window`, saves the game picture, plays a sound on the PC, and does nothing more. The mini-game stays open and uncovered, so a person in the room can still answer it. The needs-a-look rule above then blocks every unattended start.
  **With nobody there the mini-game will most likely run out and count as failed, and the character then sits in the Truth Booth [inference, R2a §0]. Repeated or unanswered tests are also the best-sourced cause of bans (R1d finding 5).** No part of the bot can prevent that; it can only not make it worse. A run in the Truth Booth cannot start either, because the map check of §3.1 fails there.
- **Telling the board from a person.** Windows' raw input names the device each event came from, so the watch compares it with the board's own device entry and needs no guess about timing [inference; DES-B6 checks Microsoft's documentation and proves it with the game closed, M1]. The watch stores only the kind of device and the time, never which key: anything more would be a key log (root `CLAUDE.md`, safety rules). F12 is left to the stop control: the watch compares the key with F12 in memory and drops it.
- It fails closed: if a watch cannot start, the run does not start.
- Must never: look at the game's process or window (H56); do anything after ending the run except release keys, take the final look and write the reason; try to answer or close a window.

### 4.7 Profiles, farm files, GUI (`src/profile/`, `src/gui/`)

**New files on disk (decision D5).** JSON with a `version` number, written whole to a temporary file and then renamed; an unknown version is a `Failure` that names the file.

| File | Holds | Why there |
|---|---|---|
| `profiles/<name>.json` (gitignored, like `maps/`) | class, level, key per skill id, teleport, jump, interact, pick-up and potion keys, HP and MP limits, `loot`, `focus`, time limit, rune numbers that differ from the defaults | Belongs to a character, not to a map |
| `maps/<stem>.farm.json` beside the map, like the rope file (H94) | per stop: attacks, facing, casts to place there; move-attack chance per link; safe spot; portal marks; the size and a hash of the map CSV it belongs to | The map CSV has three readers and a fixed header (root `CLAUDE.md`, Map CSVs); it stays untouched, and a map without a farm file still walks |
| `farm.jsonl`, `farm_summary.json` in the run folder | §4.9 | Beside the existing run files |
| `data/farm/needs_look.json` (gitignored) | state, run folder, time, exit code, reason, final look, picture path (§4.6) | One per PC, because it says something about the game on this PC and not about a run |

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

### 4.10 Changes to `src/route/session.py`

Responsibility: the session gives a farm run the places it needs and turns its end into an exit code. Owner: DES-B2; no other unit edits this file for the farm. `src/route` still imports nothing from `src/farm`, so the type that crosses the border lives here.

```python
@dataclass(frozen=True)
class StopReport: code: int; reason: str; detail: str          # reason goes into stop.json, detail is the sentence for the user (H151)
class RunExtras(Protocol):                                     # five new members. On the right: what RuneRunExtras answers, so the rune run stays as it is
    def move_keys(self) -> MoveKeys                                                          # asked when InputLayer is built           | MoveKeys()
    @property
    def between_moves(self) -> Callable[[BetweenMoves], HookDid] | None                      # goes into WalkerConfig                    | None
    def ready(self) -> Result[None, StopReport]                                              # after the countdown, before walker.run()  | Success(None)
    def stop_report(self, trigger_source: str | None) -> StopReport | None                   # asked by the exit mapping                 | None
    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None       # the last cleanup step                     | does nothing
```

- **`ready()`** runs on the session's thread after the countdown's cancel check and before the recorder, the time limit and `walker.run()`. A `Failure` ends the run with the report's code and reason, and the walker never starts.
- **How a safety cause becomes an exit code.** A cause calls `RunSession.stop(source=cause.reason)`, from any thread, which works before and after `StopControl.start`. The walker then ends as `stopped`, which today gives exit 0. So the mapping asks `stop_report(trigger_source)` first, and
  so do the two places that give `cancelled` (the end of the countdown and a stop during `ready()`).
- **Precedence of the exit mapping.** First `stop_report`, when it is not `None`: its code and reason win over `link_down`, `no_route`, `bad_minimap`, `off_map`, `unreached`, `stopped` and `cancelled`, and also over a crash (6, 7), whose error text is then added to `stop.json`. After it the order of today, unchanged.
  `stop_report` answers only when `trigger_source` is one of `StopCause`'s reasons, so F12, the Stop button and the time limit keep exit 0.
- **`ended()`** is called once, for every run whose `prepare()` was called and did not refuse, after `release_all` and after `stop.json` is written, also when the walker crashed. It does the final look, applies `restart_rule` and then stops the watches.
- With no extras, and with `RuneRunExtras`, every run behaves as today; the existing session tests pass unchanged.

## 5. Keyboard focus with nobody at the PC

**The problem.** The board's keys go to the window that has focus. The game must be in front, but H56 forbids asking Windows which window is in front, or finding or opening the game's window. During
the live observation another program's window lay over the game for minutes (R1g §5), so "it is probably in front" is not good enough.

| Option | How | Cost | Verdict |
|---|---|---|---|
| A. Hong leaves the game focused | He clicks the game last | Free, but every test starts with an agent working in a terminal, which takes the focus back | Stays as the setting `focus = "manual"` (someone at the PC); not enough alone |
| **B. The board presses Alt+Tab, and the picture proves the result (chosen; ruled with the conditions below)** | See below | One more key on the wire (Tab), which the wire change of §4.4 brings anyway | Chosen |
| C. The board as an ordinary mouse that clicks an empty spot of the game window | The minimap's place on the screen gives the game's place | A second HID report in the firmware, a new pairing, pointer movement to design and test | In reserve. Reviving needs no click (R2a §4), so nothing in P1 or P2 needs it; P3 takes it only if the way back from town does (O19). It cannot help when the game is covered, and a wrong click presses something at once |
| D. Windows calls that activate a window, or key and mouse events made by software | | | Excluded: H56 for the first, H169 for the second |

**How B works.** Alt+Tab with n presses of Tab brings forward the n-th most recently used window. Trying n = 1, then 2, then 3 reaches every window once, because each window
visited moves to the front of the list [inference: nothing in Microsoft's documentation states the order, ADJ267; proved by M1 with the game closed]. One schedule holds Alt, n times Tab and the release: 2 + 2n steps, so n is at most 7 with 16 steps.

**Conditions before the first Alt+Tab.** All of them hold, otherwise no key goes out and the run does not start.
1. The watch for a person, F12, the unknown-window, death and other-player rules are on, and each watch has reported (§3.1, step 11c). This keeps H169, which allows keys only while a person at the PC would end the run.
2. The PC has been idle for 10 minutes, measured right before the first key (step 11d).
3. The agent has looked at both monitors in the last minutes (§3.1).
4. M1 has passed on this PC, and M2 has shown that an active and an inactive title bar of the game differ.

**Two checks by picture.**
- *Check 1, uncovered:* the minimap is found and the HUD anchor (§4.1) fits: HP, MP and EXP bars are where they belong. This says nothing about the focus: the game can lie open on the second monitor while a window on the first has the keyboard.
- *Check 2, active look:* the game's title bar has the look of an active window (`HudState.title_active`). The title bar lies directly above the game picture (R1g §3). Windows highlights the title bar of the active window (Microsoft, "About Keyboard Input", quoted in ADJ267); that it shows on this game's title bar is open fact O4.

**The pass.**
1. **Look first, with no key.** If checks 1 and 2 already hold, no Alt+Tab is pressed and the proof below follows. This matters twice: Alt is the jump key, and Alt+Tab from the game takes the focus away from it.
2. Otherwise n = 1, 2, ... 7, each once: one Alt+Tab schedule, the board confirms that all keys are up, 0.5 s pause, then checks 1 and 2. When both hold, the proof follows. When not, the next n; no other key goes to that window.
3. The pass ends with `no_focus` after n = 7 or after 20 s in all, whichever comes first, and earlier at the first human input or safety cause, or when two tries in a row changed nothing on either monitor (this needs one picture of the main
   monitor per try, taken by ordinary screen capture; if DES-B6 cannot get it, this early end is left out, because the seven tries bound the pass anyway).
4. **One pass only.** No second pass and no automatic retry. `no_focus` needs a look like every end that is not on the list in §4.6.

**The proof that the game obeys.** It must fail towards "not in front": a false "in front" sends farm keys into one of Hong's windows, where Space presses a marked button and 1 can answer an open question in a terminal; a false "not in front" costs one start.
1. She has stood still for 1 s.
2. A short tap of Right moves the dot to the right within 0.5 s, and then a short tap of Left moves it to the left within 0.5 s. Right comes first, because Alt with Left means "go back" in a browser. One movement is not enough, since a monster's knock-back also moves her.
3. If both taps do nothing while checks 1 and 2 hold, she may hang on a rope: tap Down, and only if that moved her, Up. If she still does not obey, the pass ends with `no_focus`. It does not go on to the next window, because that would take the focus away from the game.
4. Each tap is a schedule of its own, sent only after the board has confirmed that all keys are up.

**Keys allowed before the proof is complete: Alt, Tab and short arrow taps, nothing else.** Enter, Space, Esc, letters, digits and Ctrl are never sent. So nothing in a wrong window can be confirmed, sent or closed. What each of these keys can do in each kind of window is the table in ADJ267, D4.
After the proof the first farm action is a walker move (§3.1), and Ctrl is never held while another letter goes out.

**During the run** `HudWatch` looks at both checks five times a second, starting with the proof (C5, §8.2: this is a check of our own picture and asks Windows nothing).
- Check 2 fails while check 1 holds, for 0.6 s [first value]: the run ends with `focus_lost`. Something took the focus, and keys would go to it.
- Check 1 fails for 1.0 s: the run ends with `unknown_window`, because something covers the game (§4.6).
P1 never tries to take the focus back in the middle of a run.

**If M2 finds no visible difference** between active and inactive, check 2 is not silently dropped. Without it every window tried would get arrow taps, and a lost focus would be seen only after about two moves. D4 then goes back to the orchestrator for a new ruling, and no unattended run happens before it.

**What stays true for Hong.** After an unattended start his windows are in another order than he left them, and minimised ones may be open. No data is touched. Undo of the whole method: `focus = "manual"`.

**Our own windows** must not take the focus either: the rule that the app opens no window during a run stays (root `CLAUDE.md`, safety rules).

## 6. In-game measurement plan

**Safe conduct for every in-game step** (H169, and R1d §5 for caution). Before: PC idle for 10 minutes, no human input since, game on the second monitor, board answering, both monitors looked at (§3.1). During: all of §4.6 armed, keys only through the board, a time limit on each
session (3 minutes at first), the game picture recorded. End at the first human input. After an end that needs a look (§4.6) no further session starts before a person has looked. After: write down what was seen, whatever the result. Nothing that inspects processes or windows runs while the game is open. A missing ban the next day proves nothing (R1d §5).
Everything marked "closed" needs no game and runs first, under H15 and H66.

**This waits for Hong's word.** Flashing the board, M1, the first part of M2 and M4 may run only while MapleStory is closed, and an agent may rely on that only when Hong has said so in the same session (H15, H66). No design works around it: not by judging from the picture that the game is closed, and not by running these steps with the game open.
The wording of the request is in ADJ267 ("The one request to Hong"). Until he answers, work that needs no board goes on: the screen readers on saved pictures, the farm engine with the simulator, the firmware's own tests on the PC.

| Id | Fact to measure | How | Game | Needed by |
|---|---|---|---|---|
| M1 | Alt+Tab: the order of the windows, where minimised ones stand, whether browser tabs are listed (Windows setting), the time one switch takes, every window reached in at most n tries. Raw input names the board; a mouse or key press by another device is told apart | Test windows and the board's keys into the harness sink | closed | P1 |
| M2 | First part: the pass and the proof of §5 work from start to end against a test window, and the reader tells an active from an inactive title bar there. Second part: the same difference on the game's own title bar (O4); does `anchor_ok` hold after the window moves; how often the title bar is misread on recorded pictures | First part with the board. Second part pictures only, then one full pass | first part closed, second part open | P1 |
| M3 | HP, MP and EXP bar edges and colours; what the bar looks like at 20 %, 50 % and when a number covers it | Pictures while she takes damage and drinks | open | P1 |
| M4 | Cost of the whole-monitor picture every 0.2 s: minimap pictures per second and key lateness with and without it; time of one search when the minimap is covered. This is the condition of D3 (§2.4) | Capture alone, then a `soak` with it running (H15) | closed | P1 |
| M5 | Teleport length left, right, up, down in minimap px on the farm map, landing spread, what happens with no platform in reach, teleport while on a rope. The 23 px upward reach needs it most: two players report shorter vertical teleports since the February 2026 rebuild (R2b §4), Hong's own figure has no recorded method (H3, H37), while the sideways length was recorded in November 2026 (H103) | `src/route/harness/measure_moves.py`: as it is with a person at the PC, or its plan of moves run through `FarmExtras` when unattended (§4.6) | open | P1 |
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
| **0 Groundwork** | No farming yet. Wire v2 and the identity on the board, screen readers, `src/farm/` with the simulator, `p1d-detect` merged, the farm map file, M1 to M7 done | Focus sequence works 5 times out of 5; HUD readings right on 200 checked pictures; 0 keys after a run end. **Covered-window test**, offline on recorded pictures: a window pasted over the minimap, over the HP bar, over both, and over neither, each while farming and during a rune try. In every case the keys end within 1.5 s (during a rune burst within 1.5 s after it, with no arrow pressed), the needs-a-look file stays, and the next unattended start is refused. The same for a window that appears in the second in which the time limit, F12 or another player ends the run, and for a killed process | all of §4.6 |
| **1 Farm one map for 30 minutes, unattended and safe** | F1 to F15 as marked P1: route, filler attack, Oni and the other skills of her level, potions, runes tried within the budget, every run-end rule, log and summary, start from the app or the command line | One 30-minute run that ends by its time limit. EXP rises in every 2-minute window outside rune visits. No death. Every rune seen gets a visit within 30 s. A staged human input ends the run within 0.2 s. The covered-window test of phase 0 still passes | as phase 0, plus time limit, no EXP, rune unsolved (§3.3, point 5) |
| **2 Runes proven, full kit, real app** | Whole kit by level, measured locks and reaches, skip chance and mixed order, safe spot, one main tab with profile, skill and farm-point editors | Two runs of 2 hours. Runes by Hong's bar H128: at least 10 timed runes, every one solved within 2 minutes of spawning, retries included; a rune that was there at the start must be solved too; a rune first seen less than 2 minutes before the run's end is not counted; only Hong may rule a rune out, for a reason outside the bot. The median time from sighting to solve is reported beside it. EXP per hour above phase 1 on the same map (M12) | the same |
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
| H15, H60, H66 | Tools with the game closed; who may answer "Is MapleStory closed?": the flash, M1, first part of M2, M4 (§6) |
| H172, H5 | No solver, no phone alerts, prefer a false run end: F9, §4.1, §4.6. The game's Lie Detector is confirmed since that decision (R2a §0); it stays as it is |
| H62 | Every run records its minimap pictures |
| H82 | Helix runs as administrator so F12 works |
| H94 | Extra map data in a file beside the CSV: §4.7 |
| H85, H88, H91 to H93 | Position, rope and node rules of the walker |
| H152, H156 | 10 s bad picture, capture restart. H153 (20 s leg, 3 failed legs) is amended by C7 |
| H154 | Refused arrow keys are not a try and rule out no answer: §3.3, §4.5. Decided, not built; DES-B5's first build unit |
| H64 | The run does not begin, and ends, when our own app has the keyboard. In a farm run the question comes after the focus step (§3.1, step 12), and the app's stop on focus is armed only from then on, because Alt+Tab may pass our own window |
| H164 (to be written) | Another player on the map ends the walk: Hong's decision of 2026-12-14 (orch242-1, "for now, do A"), which replaced pd192-4. It holds for farm runs and plain walks alike; `OTHER_PLAYER` in §4.6 |
| H128 | The bar for the rune feature: the gate of phase 2 (§7) |
| H155 | One main tab with one status line and a History button; §4.7 builds it |
| H126 | The rune reader is judged on 4 tries; the "accuracy unverified" label stays until it is lifted by decision |
| H178 | Heroic world: maps of level 60+ monsters are copies, no spawn booster |
| H104 (b) | The key-timing check stays gated on Hong; M4 uses `soak` instead |

### 8.2 Earlier decisions this design changes (decision D7, ruled)

The orchestrator ruled these under H176 after the adjudication ADJ267. None is a safety decision. Each is written into `docs/decisions.md` (from H180) before it is built, and Hong sees each in the end summary.

| # | Decision before | Ruled | Reason | Cost if wrong | Undo |
|---|---|---|---|---|---|
| C1 | H157 (orch240-3, Hong): a rune not reached is retried every 8 s "with no limit" | Amended for farm runs: a visit is at most 4 tries or 120 s, one lap of farming between visits, no limit on the number of visits. The run ends after minute 20 only once 2 minutes of farming bring no EXP. Failed answers carry over between visits (§3.3). The supervised rune run keeps H157 | His wish is persistence, and it stays. Unattended, standing at a rune for hours earns nothing; ending at 10 minutes would throw away the rest of the run and would end every run on a map with a false sighting | Up to 10 more minutes at 0.35x and 0.2x | `rune_end_min` = 10 |
| C2 | None: not a change. pd192-4 ("show other players and keep walking") was replaced by Hong himself on 2026-12-14 (orch242-1 = A: end the walk, no more keys) | Farm runs and plain walks end when the detector says "joined" (2 s). H164 is to be written | His own word | Farming time lost to passers-by | The cause is only logged |
| C3 | H76 (an orchestrator ruling, not Hong's): `walker.py` is frozen except for named items | One more optional hook, `between_moves`, off by default, with the rules of §2.2 | Reaction within a move | One field and one call | Hook `None`; potions then wait up to 20 s |
| C4 | None: Hong dropped the "do not restructure `vision.py`" rule himself (H135). H104 still binds: no picture lost, keys not later | Two publish points in the capture loop (§2.4), on by default only if M4 shows the keys no later | One camera, one grabbing thread | Late keys or fewer minimap pictures; M4 shows both | The period constant set to "off" |
| C5 | H55 (QB116, Hong: "C: no automatic check" of the focus) | Amended for farm runs only: the check by picture of §5 is allowed. Plain walks keep H55, as amended by H64 | His only reason against a check was H56, and this one asks Windows nothing. A build that needs a Windows call for it is refused | Good runs end early | `focus_lost` is only logged |
| C6 | None: H154 is kept, and this design names it | Refused arrow keys do not count to the 4 tries but use the 120 s (§4.5) | H154 rules the try; the 120 s limit time, not tries | A few more rounds inside the same 120 s | Count them |
| C7 | H153 (Hong): a leg has 20 s | Amended: the time of the walker's hook is left out, up to 10 s per leg; 3 failed legs and "the same stop again" stay (§2.2) | He limited walking time, about three times his longest walk; farming between moves did not exist | A stuck leg is noticed up to 10 s later | The cap set to 0 s |

D2 also replaces the wire format of PA-D1 (binary v1) by v2 (§4.4); the command and answer set stays.

The root `CLAUDE.md` safety bullets that say an agent never presses Start and never runs the walk or the rune run against the board are already replaced for in-game tests by H169; the docs unit DOCS-H168 rewrites them. Nothing here changes a safety decision.

## 9. Subsystem designs to write next

Estimates are the total context of the agent that writes the design. "Wave" says what can be written at the same time.

| Unit | Scope | Inputs | Contracts with siblings | Estimate | Wave |
|---|---|---|---|---|---|
| **DES-B1** Screen readers | §4.1, the capture publish step, M2, M3, M4 | R1g and its pictures, R2a §0, §3, §4, M13, `src/vision/` | gives `HudState` to B2, B6; `expect()` to B5 | ~110k | 1 |
| **DES-B2** Farming engine | §4.2, the hook (§2.2), `choose`, `CooldownBook`, `FarmExtras`, the start order (§3.1), all changes to `session.py` (§4.10), pace, simulator additions of §4.9 | `walker.py`, `session.py`, `rune_solver/run.py` | takes B1, B3, B4 types as fixed here; gives modes to B5, `StopReport` and `ended()` to B6 | ~150k | 1 |
| **DES-B3** Kit and profile | §4.3, profile part of §4.7, the kit table by level | R1c, R2b | types to B2, B7, B8 | ~80k | 1 |
| **DES-B4** Board | §4.4: wire v2, firmware, identity, `cast`, `switch_window` | `src/input/`, `firmware/` | method names to B2, B6 | ~110k | 1 |
| **DES-B5** Runes in the farm | §3.3, §4.5: H154 as the first build unit, icon asset, bounded visits, failed answers across visits, `idle`, M8 | `src/rune_solver/`, R2a (panel, colours), `data/runes/` | `RuneView`, `visit` to B2 | ~130k | 2, after B2 |
| **DES-B6** Safety, focus, human input | §4.6 with the exit codes 20 to 29, `restart_rule` and the needs-a-look file, §5, the checks inside `ready()` (§3.1), the in-game test protocol of §6 as a runnable checklist, M1, M2 | B1's `HudState`, `runtime.py`, `p1d-detect` | `SafetyMonitor` to all | ~110k | 1 (types here are enough) |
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
| A Lie Detector appears and nobody answers (R2a §0; best-sourced cause of a ban, R1d finding 5) | Truth Booth, a flagged account, possibly a ban | The bot lets go of the keys, leaves the window open and blocks every unattended start until a person has looked (§4.6); it cannot pass the test (H172). This risk stays open by decision |
| Oni's icon on the minimap covers or imitates Kanna's dot (R2b §3) | Wrong position, wrong moves | M13 before anything else in the game; if true, DES-B1 gets the fix in `src/route/character.py` |
| The unknown-window rule gives false alarms (level-up, quest and event notices; she passes level 60 soon) | Runs end early | Record every case; harmless ones become known windows in P3 |
| Her damage is low, she does not kill in one or two hits (R1c §8) | Low EXP, monsters in the way | Map choice by level (§4.8); measured in M12 |
| Her skill set changes at each job level and by patches | Wrong casts | Kit is data with a source per row |
| Another program covers the game (seen, R1g §5) | Blind bot, and nobody can tell it from a Lie Detector | The run ends as `unknown_window` after 1.0 s and needs a look (§4.6) |
| Alt+Tab puts farm keys into one of Hong's windows | A few seconds of keys there; the table in ADJ267 D4 says what each could do | Checks 1 and 2, the proof in two directions, the first action a move (§5) |
| A false alarm blocks the unattended runs until a person has looked | Hours without tests | Accepted for now: a missed Lie Detector costs more. Every false alarm is recorded |
| At level 53, maps below level 60 are shared with other players | More run ends by `other_player` | Prefer maps with level 60+ monsters |
| The new pairing after the identity change fails | No board until re-paired | Done with the game closed, by the documented script steps; undo is flashing the old sketch |

### 10.2 Open facts

| Id | Open fact | Where it plugs in | Settled by |
|---|---|---|---|
| O1 | Look of a solved and a failed rune; colours of party, guild and friend dots. Known: rune marker about (221, 102, 255), stranger's dot (221, 0, 0), own dot (255, 221, 68), four arrows in a row (R2a §1, §3) | `RuneParams`, detector; `src/watch` colour classes | M8, M14 |
| O2 | How many kills bring the first rune. Settled: 15 minutes between runes, only a 3 s block after a wrong answer (R2a §2) | `RunePolicy` numbers | M12 logs |
| O3 | Offset of the minimap to the game picture on maps with other minimap sizes and styles | `HudLayout.anchor` | M2 |
| O4 | Active and inactive title bar can be told apart | `HudState.title_active` | M2; if not, D4 comes back for a ruling (§5) |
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
