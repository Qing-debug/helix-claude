# Full farming bot: top-level system design (DES-A)

Status: top layer of a top-down design, written 2026-12-22 on branch `p2-design`, based on code commit `eb2df2a` (`p2-bot`).
Corrected the same day after the reviews `DES-A-R`, `DES-A-R2` and `DES-A-R3` and the adjudications `ADJ267` and `ADJ268`. The names the subsystems share are in §4.11.
Readers: agents that write the subsystem designs (DES-B), the plans and the code. This file fixes what each subsystem
promises the others. It does not design the inside of any subsystem.

## 0. Index and reading rules

| § | Line | Title | Content |
|---|---|---|---|
| 1 | 48 | Feature list | every feature with phase, state today and mania.bot counterpart |
| 2 | 90 | Architecture | where the farming loop sits, diagrams, threads, camera ownership, packages: 2.1 L92, 2.2 L101, 2.3 L158, 2.4 L224, 2.5 L258 |
| 3 | 306 | The run loop | a run from start to end, order of priority, runes with time budget: 3.1 L308, 3.2 L353, 3.3 L402 |
| 4 | 454 | Contracts | types and promises per subsystem: 4.1 L462, 4.2 L498, 4.3 L522, 4.4 L552, 4.5 L598, 4.6 L629, 4.7 L699, 4.8 L726, 4.9 L738, 4.10 L751, 4.11 L796, 4.12 L1201 |
| 5 | 1282 | Keyboard focus with nobody at the PC | how the game gets the focus without asking Windows |
| 6 | 1346 | In-game measurement plan | what must be measured in the game, how, for which phase |
| 7 | 1376 | Phases | phases with gates |
| 8 | 1411 | Decisions this design rests on or changes | decisions relied on and changed: 8.1 L1413, 8.2 L1443 |
| 9 | 1464 | Subsystem designs to write next | DES-B1 to B10 with sizes and order |
| 10 | 1486 | Risks and open facts | risks and open facts O1 to O20: 10.1 L1488, 10.2 L1509 |

**Source keys.** Every fact carries one of these. `R1a` to `R1g`, `R2a`, `R2b` and `INT1` are the research and
integration notes in `.superpowers/orchestrator/2026-12-22-full-bot/notes/` (`R1a-mania.md`, `R1b-farming.md`,
`R1c-kanna.md`, `R1d-anticheat.md`, `R1f-capabilities.md`, `R1g-screen.md`, `R2a-game.md`, `R2b-kanna-mania.md`, `R3a-movement.md`, `R3b-skills.md`, `R3c-kanna-assumptions.md`, `INT1.md`); `DES-A-R`, `DES-A-R2`, `DES-A-R3`, `ADJ267` and `ADJ268` are the reviews and adjudications of this file and `R0` the weighing of Hong's open questions, in the same folder. R2a and R2b win where they differ from R1b and R1c (R1b §5e on the Lie Detector is wrong, R2b §7 corrects R1c); a section follows as `R1b §2.4`.
`H…` is a heading in `docs/decisions.md`; H160 to H198 are being written into it on branch `p2-docs`; until that is merged they stand in that run's
`ledger-run.md`, `ledger-R.md` and `ledger-DES.md`. `file:line` is the code at `eb2df2a`. `[inference]` is this design's own deduction.
`[first value]` is a number nobody has measured or published: it is a named parameter and its measurement is in section 6.

**Words.** A *stop* (noun, in a route) is a blue node of the map's rotation (`src/controller/map_format.py`). To avoid a
clash, ending a run is always written *end the run* or *run end* here. A *leg* is the walk to the next stop, a *move* is one
planner move (one key schedule), a *cast* is one key schedule that uses a skill. A *wave* is the server's monster refill,
7.56 s (community figure, R1b §1b). "She" and "her" mean the character, whatever its class (H198); facts about Kanna carry her name. The *game picture* is the 1366x768 area the game draws (R1g §3).

**Decisions this design is built on.** The orchestrator ruled all of them on 2026-12-22, after the review and the adjudication. They are settled: a subsystem design
follows them and does not open them again.

| Id | Ruled | Where |
|---|---|---|
| D1 | B: the farming loop acts between legs and, through a new optional walker hook, between moves | §2.2 |
| D2 | A: wire format v2, one key code per step | §4.4 |
| D3 | A: the capture thread publishes the picture of the game's monitor. It is on by default only after M4 has shown that the keys are no later | §2.4 |
| D4 | B, amended: the board presses Alt+Tab and the picture proves the result, with the watch for a person armed first. If M2 finds no visible difference between an active and an inactive title bar, D4 comes back for a new ruling | §5 |
| D5 | A: new files on disk | §4.7 |
| D6 | The board reports a truthful identity: neither Apple's number nor the number of the chip's USB unit. Worked out here: Espressif's company number at the Bluetooth SIG, 0x02E5, product 0 | §4.4 |
| D7 | Split into C1 to C7, the changes to earlier decisions, each with its undo | §8.2 |

## 1. Feature list

Priorities: **P1** to **P4** are the phases of §7. "Not planned" has its reason. "State" is what the code has at `eb2df2a`
(or on a named unmerged branch). "mania" is the counterpart in mania.bot, the guide for scope (H168), from R1a §2.

| # | Feature | What the user sees | Priority | State today | mania counterpart |
|---|---|---|---|---|---|
| F1 | Know where the character is | Minimap with the route in the app | P1 | Exists: `src/vision/vision.py:30`, `src/route/position.py`; lost and restart handling H156 | Capture confirmations |
| F2 | Move along a hand-made route with the moves the class has (§4.12; built: walk, teleport, drop) | The character circles the map | P1 | Exists, proven on one map only (R1f §2): `src/route/walker.py:250` | Points, movement |
| F3 | Attack at stops and between moves | Monsters die along the route | P1 | Missing (R1f §2). No attack key on the wire: `src/input/protocol.py` `Key` has 7 keys | Skill command, Move Attack, Random Attack |
| F4 | Timed skills: whatever the class keeps up (buffs, summons, placed objects) and attacks with a cooldown | Summons stay out, buffs do not run out | P1: the skills of the kit at the current level. P2: the whole kit by level | Missing; a class holds reach only, `src/classes/classes.py:41` | Skill list with cooldown and cast time, Auto Buff |
| F5 | Runes solved as they spawn (H168) | A rune is solved within about a minute of appearing | P1: wired in and tried. P2: proven with a measured success rate | Partial: detection, trip and solver built and tested offline, never run in the game; the rune icon asset is missing, so `prepare` fails (R1f §2; `src/rune_solver/spawn.py:34`) | Solve Runes, Max Rune Fails |
| F6 | HP and MP potions | The character does not die for want of a potion | P1 | Missing (R1f §2) | Not documented by mania (R1a §2); parity does not cover it |
| F7 | Run end on F12 | F12 releases all keys at once | P1 | Exists: `src/route/runtime.py:82` | Start/Stop hotkey |
| F8 | Run end on human input | Touching the mouse or keyboard ends the run (H169) | P1 | Missing: no mouse hook, no input-device watch in `src/` (grep for the raw input, mouse hook and last-input names found only the F12 and harness keyboard hooks) | none |
| F9 | Run end on a Lie Detector or any unknown window | The bot lets go of the keys within about 1.5 s, says why, makes a sound on the PC and refuses every unattended start until the end has been looked at and cleared (H172, H5, §4.6, point 3) | P1, a gate item | Missing on every branch (R1f §2). The game does have a Lie Detector (R2a §0) | Lie detector: detect, alert, solve. Helix never solves |
| F10 | Other players | A player on the map ends the run after 2 s, in farm runs and plain walks (Hong, 2026-12-14; H164). This matters now: at level 53 the maps are mostly shared, and even a private copy takes up to 4 players (R2a §9) | P1 | Detection built on `p1d-detect` (unmerged); it never ends a run by design (R1f §3.8) | Max Others, CC Delay |
| F11 | Death | P1: the run ends with "died". P3: revive by holding the interact key (R2a §4), get back from town, go on, with a limit | P1 / P3 | Missing | Auto Revive, CC After Death |
| F12 | Run end when nothing is gained | Ends when no EXP comes for a set time | P1 | Missing | Stop on No Exp |
| F13 | Get the game window in front with nobody at the PC | The run starts by itself after the idle check | P1 | Missing; today the text "Focus the game window" asks a person (`src/route/session.py`, countdown) | Not applicable |
| F14 | Loot | Drops are picked up | P1 as one parameter (pet does it, or a pick-up key) | Missing; the game's pick-up key is `Z` (R1g §2) | Not documented |
| F15 | Farm settings and start in the app | One tab: profile, map, start, status, message history (H155) | P1: start, status, run end reason. P2: editors for keys, skills, farm points | Partial: Route tab `src/gui/route_tab.py:406`; no profiles, key bindings or skill settings | Keybinds, Routine Editor, Cooldowns tab |
| F16 | Profiles | Keys, skills and limits kept per character | P1 as a file, P2 with an editor | Missing | Profiles per character |
| F17 | Farm map setup | A new map is ready in minutes: nodes, ropes, attack points | P1: agent-made file, checked by a validator. P2: nodes and ropes in the map editor, farm points in their own window (B7 E2). P4: drafted from the minimap | Partial: editor and rope finder exist (`src/gui/map_editor.py`), no attack points | Map Editor, automatic map link |
| F18 | Run log and results | Every run shows EXP gained, laps, casts, runes, why it ended | P1 | Partial: run folder, recorder, replay (`src/route/session.py`, R1f §2) | EXP per hour, hunting-stopped reason |
| F19 | Variety in the route and attacks | Laps differ from each other | P2: random order of casts, skip chance per point. P3: several routines per map, breaks | Partial: key timing already varies by distribution (`src/input/timing.py`) | Probability, Random routines, Breaks |
| F20 | Safe spot | A run that ends for a non-urgent reason first walks to a marked quiet place | P2 | Missing | none |
| F21 | Inventory full, supplies out | The run ends before the bag or potions run out | P3 | Missing | Out of Supplies stop (Classic only) |
| F25 | Treasure Hunter chests | Chests on the way are opened by normal attacks and their EXP jewel is picked up (at most 10 a day) | P2: noticed in recordings. P3: collected on purpose if no pet does it | Missing (R2a §6) | Not found (R1a §2) |
| F22 | Faster clearing | More monsters per wave: chained moves, a move and an attack in one schedule | P4 | Missing; every move is one schedule plus a settle (R1f §3.2) | "chained flash jumps and teleports" |
| F26 | Any class can be chosen (H198) | Pick a class, set its keys, skills and limits, start; one main flow runs by them | P1: the data formats and seams, Kanna's data. Other classes: their data and the moves they need, when one is played | Class is chosen in the app, but every class gets Kanna's numbers (R3c) | "works with any class" |
| F23 | The character grows (Kanna: level 53 to 260+) | The skill set follows the level in the profile | P2 as data, P3 for map changes by level | Missing | Keybinds per character |
| F24 | Several PCs: game on one, Helix on another | Nothing now | Not planned now; the seams stay (§2.5). Ruling in `ledger-R.md` ("single-PC architecture stays") | Capture and link are already injectable (`src/route/session.py` `make_link`, `RunExtras`) | Required by mania for official servers (R1d finding 4) |

**Not planned, with the reason.** Lie Detector solving and phone alerts (H172). Channel change: a rune follows the character
to any map (R1b §2.1), and level 60+ maps are copies for at most 4 players (H178); how it is done by keyboard is not published (R2a §8). It needs menu
work and is reconsidered in P3 only if other players end many runs. Spawn boosters: none exist on a Heroic world (R1b §1c, H178).
Game-master chat replies: an unknown window ends the run instead, and so does a whisper once its look is known (O20). Daily quests, Monster Park, cubing, familiars,
Commerci, Threads of Fate, cloud sync, several game windows: not farming, or not needed for one PC (H168). Data, moves and
tests for classes other than Kanna: the design carries them (H198, §4.12), this run does not build them. Monster recognition in the picture: no source says mania.bot uses it for farming, and the fixed route timed to the wave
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
| D. Second thread that sends casts | Engine beside the walker, sharing `InputLayer` | Casts during movement | The board plays one schedule at a time and nothing orders the two senders (R1f §3.2); a cast could land between a move and its settle |

B is chosen because it adds the one missing reaction point and keeps every tested rule. Its known limit is the fixed rotation:
skip chance and several routines need the walker to ask how the lap goes on. That is a second small hook, `next_rotation`: P1 uses it to start a lap
again after a solved rune (below), P2 and P3 add skip chance and routines to it. If P4 shows that settling after each move is the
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
    moves_sent: int               # sends of this leg that succeeded so far; the same number as in the last call = no move went out since then
    pos: tuple[int, int]          # the placed read this pass planned from
    read_ns: int                  # its stamp (perf_counter_ns)
    next_move: Move               # what the walker will send if the hook does nothing
    settled: bool                 # the last move's settle ended with her standing still; False = it ran out of time, so drink but do not cast or attack
class LapStep(Enum):
    GO_ON = "go_on"               # the rotation goes on as it would without the hook
    RESTART = "restart"           # this lap ends here; the next lap starts with its leg 0, from stop 1
class WalkerConfig: ...           # two new last fields, repr=False, default None
    between_moves: Callable[[BetweenMoves], HookDid] | None
    next_rotation: Callable[[BetweenLegs], LapStep] | None      # asked right after every between_legs call
```

1. **Place.** `RouteWalker._pass` calls it after the stop check of its step 7 and before `_send`. After the hook the walker looks at the stop flag again before anything else.
2. **Not on a rope move.** The walker does not call the hook when the planned move leaves a rope. `_rope_rule` counts a try before the send, so a hook that acted there would use up the tries for moves that
   were never sent, and two or three drinks on a rope would end the run as `off_map`. The cost is no potion and no row 1 check (§3.2) during at most `rope_blink_tries` teleports (Kanna: two, a class without a teleport: none) and one jump-off (`planner.rope_move`); the watches can still end the run at any time.
3. **At most one attack per planned move (C3).** The engine remembers `(lap, leg, moves_sent)` of its last attack and gives no second attack for the same three numbers; each `between_legs` call clears the memory. So a move
   always follows an attack, and a move-attack chance of 1 means "attack before every move", not "never move".
4. **The 20 s of a leg (H153, amended by C7).** The time inside a hook that `ACTED` is left out of the leg's 20 s, up to `HOOK_LEG_CAP_S` = 10 s per leg [first value]; what goes beyond counts. The time of a hook that `HELD` is
   left out completely and does not use up the cap, because row 1 of §3.2 ends the run by itself after 10 s. The 10 s stall rule is moved by the same amounts. So a leg ends after at most 30 s of walking and acting, and three
   failed legs after at most 90 s, plus the time held. `LegRecord.start_ns` is not moved.
5. **The bad-picture clock starts again (C3).** After `ACTED` and `HELD` the walker calls `restart` on the leg's `BadStretch`. `BadStretch.bad` adds all the time since the previous read, so without this one bad read after a
   hold of 10 s would end the run as `bad_minimap`.
6. **Hook `None` is today's walker.** The digests of `tests/route/test_walker_trace.py` do not change. An exception in the hook leaves `run` through its `finally` with all keys released, as for `between_legs`.

The hook does not run after a failed position read, while the still rule or the rope rule waits, during a settle, at the stop itself (the leg has ended there), or while the rune panel is open. §3.2 says how long a potion can wait in each case.

**`next_rotation`** (ruling DES-A-F3-D1 = B, 2026-12-22: after a solved rune the lap starts again at stop 1, H194).
- The engine answers `RESTART` only when a rune was solved in the `between_legs` call just before and `walk_to_stop` brought her to stop 1; in every other case `GO_ON`. So with `after_rune_wait_s` = 0, or a stop 1 that was not reached, the rotation goes on with its next leg.
- After `RESTART` the walker leaves the rest of the lap out, also a slot that would walk the same stop again (H153), and begins lap + 1 with leg 0, which leads from stop 1 to stop 2 (`RouteWalker._run_laps`). The count of failed legs starts again, because she reached a stop. In lap 0, whose only leg leads to stop 1, `RESTART` and `GO_ON` are the same.
- A lap cut short is written with a new last field `cut: bool = field(default=False, repr=False)` of `LapRecord` set to True. `lap_to_json` writes `cut` only when it is True, so today's lap lines stay as they are. It does not count for the lap time of the pace rule (§3.2) or for `max_laps`.
- Hook `None` is today's walker, as in rule 6.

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
     ├─3  ready()            ▶ [object: farm_extras]                    returns Result[None, StopReport] → stored as ready; inside: files against the map, first HudState, arm the watches, FocusKeeper.bring_to_front(mode=p.focus_mode)
     ├─4  run()              ▶ [object: walker : RouteWalker]           returns Success(RunSummary) → stored as summary; a measurement runs the callable from farm_extras.body() here instead (§4.10)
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
{thread: hud-watch}    [object: hud : HudWatch] ──12 on_state(state=state)──▶ [object: rules : WatchRules]   returns None
                          └─ inside: 12a report(cause=StopCause.DIED, detail=text) ▶ [object: safety : SafetyMonitor]   returns None (only when a rule of §4.6 fires)
{thread: watch}        [object: players : Watcher] ──13 on_presence(event=PresenceEvent(kind="joined", ...))──▶ [object: rules : WatchRules]   returns None   (the Watcher was built with on_event=rules.on_presence)
                          └─ inside: 13a report(cause=StopCause.OTHER_PLAYER, detail=text) ▶ [object: safety]   returns None
{thread: human-input}  [object: human : HumanInputWatch] ──14 report(cause=StopCause.HUMAN_INPUT, detail=device kind)──▶ [object: safety]   returns None
{thread: F12 hook}     [object: stop_control : StopControl] ──15 on_stop()──▶ [object: session]
                       [object: safety] ──16 stop(source=cause.reason)──▶ [object: session]   returns None; the session hands it to stop_control.trigger(source) (one way to end a run)
```

**Detailed view: what happens inside the same steps.**

```
5/6 [object: engine : FarmEngine]
      between_moves(ev=ev)
        ├─ 5a  state = hud.latest()                              returns HudState → stored as state
        ├─ 5b  choice = choose(state=state, due=book.due(now_ns=now), rune=step, mode=self.mode, where=where, rules=self.rules)
        │                                                        returns Action | None → stored as choice   (pure function, §3.2)
        ├─ 5c  None → return HookDid.NOTHING
        └─ 5d  sent = act(choice=choice)                         returns Result[ActionRecord, InputError] → stored as sent
                 ├─ layer.cast(key=choice.skill.key, stimulus_ns=choice.stimulus_ns)
                 ├─ book.cast(skill=choice.skill, done_ns=sent.report.done_ns)   returns None
                 ├─ farm_log.write(record=CastRecord(...))                  returns Result[None, str] (a Failure is one line, never an end)
                 └─ wait_lock(ms=choice.skill.lock_ms)                      returns False when the run ends meanwhile
2   [object: farm_extras : FarmExtras].prepare()
        │    (profile: loaded earlier by make_farm_session with load_profile(path=profile_path), which returns Result[Profile, str])
        ├─ kit_for(kit=CLASS_TABLE[profile.class_key].kit, profile=profile)  returns Result[ActiveKit, str] → stored as kit
        └─ rune.prepare()                           returns Result[None, str]
3   [object: farm_extras : FarmExtras].ready()
        └─ run_start_checks(p=StartParts(...))      returns Result[FarmPlan, StopReport] → stored as plan   (steps a to e of §3.1, src/farm/start.py)
             ├─ load_farm_file(path=farm_path, node_map=parts.node_map, class_key=p.class_key)   returns Result[FarmPlan, str] → stored as plan
             ├─ validate_farm(plan=plan, rg=parts.rg, ropes=parts.ropes, kit=kit)    returns list[Problem] → stored as problems
             └─ focus.bring_to_front(mode=p.focus_mode)                              returns Result[None, str] → stored as in_front
9   [object: layer : InputLayer].cast(key, stimulus_ns)
        └─ link.play(steps=plan.steps)              returns Result[SendReport, InputError] → stored as played   (src/input/input_layer.py:97)
11  [object: tracker : LostTracker].publish(frame, frame_ns)   exists;  new beside it: publish_screen(frame=ScreenFrame(bgr, t_ns, minimap_box))
16  StopControl.trigger → session._on_stop → extras.on_stop(), walker.stop_now() → layer.release_all(), guard thread every 50 ms (walker.py:487-503)
```

### 2.4 Threads and ownership

| Thread | State | Owns | May call | Must never |
|---|---|---|---|---|
| Tk main | exists | all widgets | session start and end | touch the camera or the link |
| capture (`capture_with_restarts`, `vision.py`) | exists, gains one duty | the one camera of the monitor (`src/vision/camera.py:144`) | `publish`, `publish_screen` | wait for a reader |
| `route-run` | exists | walker, engine, rune trip, `InputLayer`, all `play` calls | everything on this thread | call Tk; call `gc.collect()` (R1f §4) |
| `rune-watch` | exists (`src/rune_solver/watch.py:72`) | rune sightings on the minimap | read the shared minimap | press a key |
| `watch` (players) | on `p1d-detect` | presence events | its callbacks `on_event`, `on_error` and, new, `beat` | press a key |
| `hud-watch` | new | `HudState` | read `shared.screen`; its callbacks `on_state`, `beat`, `on_error` (§4.11), so also `SafetyMonitor.report` | grab from the camera; press a key |
| `game-recorder` | new | the game pictures of a run or a recording (`PictureRecorder`, §4.11) | file writes | write anything outside the game window to disk |
| `human-input` | new | the fact "a device that is not the board was used" | `SafetyMonitor.report` | record which key; press a key |
| F12 hook and stop worker | exists (`src/route/runtime.py:82`) | the one way to end a run | session `_on_stop` | anything slow |
| recorder | exists | minimap pictures of the run (H62) | file writes | |
| BLE loop | exists (`src/input/link.py`) | the Bluetooth link | board commands | |

**Camera ownership (decision D3).** Windows gives one desktop duplication per output per process (R1f §3.4), and every grab holds the
camera's lock for up to 100 ms, so a second grabbing thread would cost the walker about every other minimap picture (R1f §3.7).
Therefore the capture thread alone grabs in normal running. Every `screen_period_s` of its holder (`SCREEN_PERIOD_S` = 0.2 s [first value]; `None` = off, §4.11) it grabs the whole
monitor instead of the minimap box, cuts the minimap out of that same grab, does its usual checks on the cut, and publishes both, so no picture is lost (H104). The grab copies the whole screen
texture in any case and crops afterwards, so the extra cost is conversion and memory, not another wait (DES-A-R Q3). The alternative, letting `hud-watch` call
`CameraFrameSource.full_frame` five times a second, is rejected for the cost above.
- **Two publish points.** The search loop publishes too. When the minimap is covered, moved or gone, `follow.still_there` fails and `capture_and_process_minimap` goes back to searching the whole monitor; it then publishes
  each searched picture, at most one per `SCREEN_PERIOD_S`, after the search, and also before and between the parts of one (B1a P3): with `minimap_box` when the search found the minimap, and with `minimap_box=None`, which means "not at its last place and not found (yet)", when it did not. Without the pictures in the middle of a search a covered minimap ends the run after about 1.8 s and not within the 1.5 s of §7. The search uses a grab that keeps its stamp for this (today it
  uses `grab_frame`, which drops it). Without this second point nobody would see the picture of the very window that covers the minimap, and a Lie Detector would look like "no picture" (§4.6).
- **Who else uses the camera.** The rune solver, on `route-run`, during a rune visit only: `full_frame` while it waits for the panel and while it reads the outcome, and its burst of about 1.2 s (`RuneParams.burst_s`), during which nobody gets a picture.
  Readers must accept a screen picture that is up to 2 s old then.
- **Condition (C4).** The whole-monitor picture is on by default only when M4 shows the keys no later with it than without it. If they are later, `SCREEN_PERIOD_S` first goes to 0.5 s and M4 runs again; if they are still later, Hong is told the
  number. Undo: the period set to "off". A farm run cannot start then, because step 11b of §3.1 gets no `HudState`; walks and the rune run are as before.
- **Privacy.** The whole monitor can show Hong's other windows. It is kept in memory only. Only the game picture may be written to disk, in the gitignored `data/`.

**Run state.** `SharedInfo` keeps only capture output. The run's state (mode, cooldowns, rune policy, counters) belongs to `FarmEngine`
and is touched on `route-run` only. Other threads get immutable snapshots.

### 2.5 Packages and import rules

"May import" names packages of ours only; each package keeps the libraries it uses today, and `src/screen/` needs numpy and cv2.

| Package | What is new | May import of ours | Must not import |
|---|---|---|---|
| `src/screen/` | the whole package: types, HUD readers, overlay finder, `HudWatch`, picture recorder | nothing (a leaf) | everything else |
| `src/watch/` | comes with `p1d-detect`; gains the `beat` callback | nothing (a leaf) | everything else |
| `src/classes/` | `moves.py`, `kit.py` (types), `kanna_moves.py`, `kanna_kit.py` (one data file each per class) and `table.py` (`CLASS_TABLE`) | nothing (contract b) | everything else |
| `src/input/` | §4.4 | nothing (contract a) | everything else |
| `src/profile/` | the whole package: `Profile`, reader and writer, `ActiveKit` | `src.classes`, and of `src.input` only the module `protocol` (for `Key`) | everything else |
| `src/rune_solver/` | `policy.py`, the bounded visit, `RuneHooks` (§4.5) | as today | `src.farm`, `src.screen`, `src.watch`, `src.profile`, `src.gui`, `src.main` |
| `src/route/` | one hook in `walker.py` (§2.2), the changes to `session.py` (§4.10), other keys in `sim/link.py` | as today, and `src.watch` in `session.py` and `walk.py` (already so on `p1d-detect`, ruling orch 182) | `src.farm`, `src.rune_solver`, `src.screen`, `src.profile` |
| `src/vision/` | publishes `ScreenFrame` | as today, and the module `src.screen.types` | `src.farm`, `src.profile`, the rest of `src.screen` |
| `src/farm/` | the whole package: engine, farm plan, safety, start checks, focus, human input, records, log, `src/farm/sim/`, `src/farm/measure/`, `python -m src.farm.run` | `src.route`, `src.rune_solver`, `src.screen`, `src.watch`, `src.classes`, `src.input`, `src.profile`; and `src.controller.node` in `plan.py` only, for `Node` | `src.gui`, `src.main`, `src.vision`, `src.route_view`, the rest of `src.controller` |
| `src/gui/` | main tab, editors | as today, and `src.profile`, `src.classes`, `src.farm.session`, `src.farm.plan`, `src.farm.plan_score`, `src.farm.needs_look` | `src.input` directly (exists), every other module of `src.farm` |

Three rules follow, and they settle where a type may live.
1. **A leaf reports through a plain callback.** `HudWatch` and `Watcher` know neither `StopCause` nor `SafetyMonitor`. `WatchRules` in `src/farm/safety.py` receives what they saw and decides whether it is a cause (§4.6).
2. **The rune solver gets the farm's wishes as `RuneHooks`,** a set of callables that `FarmExtras` hands it. It imports nothing of the farm, and without hooks it behaves as today.
3. **The kit holds no key.** `KitSkill` lives in `src/classes/`, which may not import `src.input`. The pair of skill and key, `ActiveSkill`, lives in `src/profile/`.

**What "must not import" means.** A `forbidden` contract of import-linter follows chains: `src.route` reaches `src.screen` through `src.route.harness.record_minimap` → `src.vision.vision` → `src.screen.types` although it imports nothing of it. Three rules of the table can therefore hold for direct imports only. They get contracts of their own with `allow_indirect_imports = true`, as "gui reaches input only through the run driver" has today, so the strict contracts g and h are not loosened.

Import-linter contracts in `pyproject.toml` (owner DES-B2, in the first build unit of `src/farm/`; a contract that names a module is added with that module):

| Contract | Source | Forbidden | Chains |
|---|---|---|---|
| a, b, c (exist) | as today | plus `src.farm`, `src.screen`, `src.watch`, `src.profile` | forbidden too |
| g route, h rune_solver (exist) | as today | plus `src.farm`, `src.profile` | forbidden too |
| "route_view is a leaf" (exists) | plus the four new packages | as today | forbidden too |
| i watch is a leaf ("g watch is low" on `p1d-detect`; the letter g is taken) | `src.watch` | every other package of ours | forbidden too |
| j screen is a leaf | `src.screen` | every other package of ours | forbidden too |
| k profile is low | `src.profile` | every other package but `src.classes`; of `src.input` every module but `protocol` | forbidden too |
| l farm not gui/main/vision | `src.farm` | `src.gui`, `src.main`, `src.vision`, `src.route_view`, `src.controller`, with `ignore_imports` for `src.farm.plan -> src.controller.node` | allowed |
| m vision reaches only `src.screen.types` | `src.vision` | `src.farm`, `src.profile`, every other module of `src.screen` | forbidden too |
| n route not screen | `src.route` | `src.screen` | allowed |
| o rune_solver not screen/watch | `src.rune_solver` | `src.screen`, `src.watch` | allowed |
| p gui reaches farm only through four modules | `src.gui` | every module of `src.farm` but `session`, `plan`, `plan_score`, `needs_look` | allowed |

For contract p, DES-B7 imports `FarmStatus`, `FarmSettings` and `Mode` from `src.farm.session`, which re-exports them.

Checked on 2026-12-22 with `lint-imports` on a copy of 9e08d7d that has small stand-ins for the new modules and the imports of the table: 19 contracts kept, 0 broken.
The farm simulator lives in `src/farm/sim/`, because `src/route/sim/` may not import the kit's profile or the farm. Of `src/route/sim/` only `link.py` changes: it takes the run's `MoveKeys` instead of the fixed `Key.E` and `Key.ALT`, and hands every other key to a callback instead of treating it as "nothing".

Swappable ends: the capture is reached only through `SharedInfo` and the `Camera` protocol, the board only through the `Link` protocol
(`src/input/input_layer.py`). A second PC later replaces those two and nothing else.

## 3. The run loop

### 3.1 A run from start to end

**Start order.** This is the order in which `RunSession._run` works (`src/route/session.py`); the steps that are new for a farm run are marked. No key goes out before step 11e.

| # | Step | Method | A failure ends the start with |
|---|---|---|---|
| 1 | Command line or app checks: arguments, Helix runs as administrator (H82) | before `RunSession` | 2, 11 |
| 2 | Map CSV, route graph for the class's moves, ropes, position source. **New.** Refused when the class cannot walk a leg, with the two stops named (§4.10) | `_run` | 5 |
| 3 | **New.** An unattended start is refused while the needs-a-look file exists (§4.6) or while the PC has been idle for less than 10 minutes. Then the kit and the rune icon and models load (`make_farm_session` has read the profile, because step 2 needs the class's moves). Last, the needs-a-look file is written with the state "running" | `FarmExtras.prepare()` | 5 |
| 4 | Capture starts, the first minimap picture arrives, the character's dot is found on it | `_run` | 3 |
| 5 | The board connects. `BleLink.connect` returns only after the board has answered a ping, so no other ping is needed. `InputLayer` is built with the profile's keys for the class's moves | `_run`, `move_keys()` | 4 |
| 6 | Run folder, leg log, farm log | `open(out)` | 2 |
| 7 | The walker is built with its three hooks (`between_legs`, `between_moves`, `next_rotation`; §2.2, §4.10) and handed over with the other parts. `attach` only keeps the parts: it has no way to fail | `attach(parts)` | |
| 8 | F12 and the one way to end a run start. Every later end goes through it | `StopControl.start` | 9 |
| 9 | Run files; the rune watch, `HudWatch`, the player watch and the watch for a person start. They only look until step 11c arms them, so the click on Start and the click into the game do not end the run. This method has no way to fail, so a watch that did not start is found in step 11c | `before_countdown()` | |
| 10 | Countdown: 0 s with `focus = "auto"`; with `focus = "manual"` the person clicks the game during it | `_run` | 0, `cancelled` |
| 11 | **New.** `ready()`, in the order a to e below | `FarmExtras.ready()` | its `StopReport` |
| 12 | The app is asked whether it still has the keyboard (H64, `_may_walk`; this moves from the end of the countdown to here for every run, because in a farm run the click on Start gives the app the keyboard and step 11e takes it away; without a farm nothing lies between the two places (B2b 2.1)). The recorder and the time limit start, then `walker.run()` | `_run` | 0, `cancelled` |

**Inside `ready()`:**

| Step | What | A failure ends the start with |
|---|---|---|
| a. Files against the map | `load_farm_file` with `parts.node_map` and the profile's `class_key`, `validate_farm` with `parts.rg` and `parts.ropes`, and the map size against the live minimap. An unattended run that is not a measurement is also refused here, with the reason `not_measured`, when a movement number that its route uses has no source in `StartParts.moves` (§4.12). It cannot run earlier, because `prepare()` has neither map nor picture | 5, `farm_file` |
| b. See | Within 5 s [first value] a fresh `HudState` with HP and EXP readable, MP too when the profile has an MP potion key, minimap and HUD uncovered, `dead == False`, and no unknown overlay that is `UNKNOWN_WINDOW_S` = 1.0 s old; `HudWatch` must have looked for at least that long. A level on the screen that differs from the profile's is one log line, not a refusal | 28, 20 or 21 |
| c. Arm | The watch for a person, the player watch and the HUD safety rules are on (`FOCUS_LOST` only from the proof of step e on, §5), and each has reported at least once (`SafetyMonitor.beat`). The player watch has looked for 2 s; a player who is already there means no start | 29, 15 |
| d. Idle, again | Unattended starts only: the PC has been idle for 10 minutes, measured right before the first key. After the first key only the watch counts, because the board's own keys reset the idle time | 23 |
| e. Focus | The game is brought to the front and proven to be there (§5). **The first key of the run goes out here** | 24, `no_focus`; 29, `watch_dead`, when the watch did not hear the board's keys (H201, B6b 2.2) |

Arming comes before focus because H169 allows keys only while a watch for a person is running, and the focus step already sends keys (ADJ267, D4). While `ready()` runs, the walker is not yet handed to the session's stop, so
`FarmExtras.on_stop()` itself calls `InputLayer.release_all()`, and every wait inside `ready()` looks at the stop flag.

**An unattended start also needs a look by the agent that starts it.** In the 5 minutes [first value] before the start the agent looks at one picture of both monitors: no lock screen, administrator prompt, message box or full-screen remote window, no Claude Code
question waiting for an answer, no window over the game, and the pet is out. The start command takes the time of that look and refuses an older one; the picture of both monitors is not kept, because it can show Hong's windows. This look also covers what the
unknown-window rule cannot: a window that was already open when the run started (§4.1).

**The run.**
1. **First action.** The first farm action is a walker move, never a cast. Casts start after the first move whose measured effect was the expected one, so a wrong window can at most get movement keys (ADJ267, D4). Potions and rune visits wait for that proved move as well (B2a P9).
2. **Opening casts:** every keep-up skill that is due, in the order of row 4 (§3.2), at the first stop after that move (B2a P9). For Kanna that is Summon Oni first.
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
- *After a rune visit* the loop ends, because she no longer stands at the stop: at once, or after a solve once the walk to stop 1 and the wait there are over (§3.3, point 9).
- *After a leg that did not reach its stop* (`ev.record.outcome` is `TIMED_OUT`; the walker calls the hook then too) rows 5 and 6 are left out.

| Rank | What | Condition | Action | Where |
|---|---|---|---|---|
| 0 | Run end | F12, human input, any `SafetyMonitor` cause | Keys released at once from another thread, also in the middle of a schedule (`InputLayer.release_all`) | any time |
| 1 | Unsure state | `unsure(state, now_ns)` (§4.11, the one test everybody uses) gives a reason: `HudState` older than 2 s, HP unreadable, `dead` not known to be false, `anchor_ok` false, `title_active` not known to be true, or an unknown overlay that has been there for 0.4 s. So she stops sending before the 0.6 s or 1.0 s of §4.6 have passed | Send nothing, wait for a good reading. The hook only waits; the run is ended by `WatchRules` after 10 s (`hud_unreadable`). Same 10 s as H152 | the hook waits and answers `HELD` |
| 2 | HP potion, then MP potion | HP below 50 %, MP below 20 % [first values] and the last drink at least 1 s ago | Tap the potion key; without one in the profile (a pet drinks) the row is off. Three drinks without a rise end the run (`supplies`). Right before the interact key of a rune try the HP limit is 80 % [first value], because no potion can follow until the try is over | both hooks, and the `idle` callback in a rune visit (§4.5) |
| 3 | Rune | A rune is present and the policy in §3.3 says "go" | One bounded rune visit | between legs only |
| 4 | Keep-up skills due (buffs, summons, placed objects) | Off cooldown, `settled`, not in a rune visit; a placed one only at its stop | One cast: lowest `ActiveSkill.order` first, then the longest cooldown, then the kit's order. In Kanna's kit Summon Oni has the lowest number | both hooks |
| 5 | Attack | At a stop: while the stop's budget lasts. Between moves: `settled`, with the farm file's move-attack chance, and at most once per planned move (§2.2) | The ready attack with the lowest `order` (a tie as in row 4), else the attack with the role `FILLER` | both hooks |
| 6 | Pick up | Only when `loot = "key"` | Tap the pick-up key once per stop after the attacks | between legs |
| 7 | Move | nothing above applied | Return `HookDid.NOTHING`; the walker sends its move | between moves |

Reasons for the order. A potion comes before a rune because a dead character solves nothing, and a drink takes one key press. A rune comes
before buffs because its value is higher (§3.3) and because rows 1 and 2 go on during the visit. Keep-up skills come before attacks because they work while she does something else; Kanna's Oni also gives back
3 % HP and MP every 3 s while she is out (R1c §3, §7).
The death check stands before everything else because one key, Interact, starts a rune and also revives: held by a dead character it sends her to the nearest town (R2a §4). So the interact key is only ever sent when
the newest `HudState` says `dead == False` and shows no unknown window, also inside the rune trip (§4.5). Loot comes after attacks because drops lie there after a kill.

**How long a potion can wait.** Numbers from DES-A-R Q1 and I-1, partly inferred; M6 and M8 measure them.

| Situation | Longest wait | Why |
|---|---|---|
| Walking, attacking, casting | usually 0.7 s; at the limit 4.9 s after a teleport, 6.2 s after a walk (Kanna), 9 s for a class that only walks; on a rope 12 s (B2a 2.9) | one move: reaction wait, schedule, settle of 0.15 to 2.0 s |
| Leaving a rope | up to three moves | the hook is not called on a rope move (§2.2) |
| Rune visit: walking, waiting, just before the interact key | as while walking | `between_moves` in the trip's walker, and the `idle` callback (§4.5) |
| Rune visit: from the last look at HP before the interact key to the look after the step away | usually 8.5 to 9 s; at the limit about 16 s; about 14 s when the panel could not be read; about 19 s when the wait for the closed panel also runs to its end after arrows that were sent (B5b 2.4) | guard 1.0 s, reaction 0.4 s, panel up to 2.0 s, burst 1.2 s, up to 1 s until the guard has two pictures newer than the burst (§4.5), about 1 s of arrow keys, 3.0 s outcome, then the step away and the look: usually 1.7 s after a failed try and 3.1 s after a solve, the look alone at most 4.0 s. No other key may go out while the panel is open. This is why row 2 drinks at 80 % before a try |
| Bad minimap picture or unreadable HUD | up to 10 s, then the run ends | the bot is blind and sends no key at all (row 1, H152) |

**Pace.** The game refills monsters every 7.56 s and killing faster than one full clear per wave gains nothing (R1b §1b). The engine therefore
measures its lap time. When the last lap was shorter than one wave, the stop with the most spawn points gets as many extra attacks as fit in the missing time (at most 7.56 s), instead of standing still.
Today a lap of Fossil Foundry 2 takes 257.86 s / 20 = 12.9 s in the simulator without any attack, so P1 laps will take two to three waves; P4 works on that.

**Cooldowns.** `CooldownBook` counts from the moment the board reports the key, adds the skill's cooldown and a small random delay from the timing model,
and never presses earlier. Gear and other skills only shorten cooldowns, so a timer is at worst late, never early (R3b §2). For Kanna at level 53 every cooldown is fixed (Oni 55 s out, 60 s cooldown); early resets
start at level 100 (R2b §2, §3). A summon can vanish early (reported for Oni, R2b §3), so P2 reads the gauge of a skill that has one and casts again; P1 trusts the timer and logs the gauge.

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
| Step away and look whether the rune is gone | 1.7 s after a failed try, 3.1 s after a solve | H192, §4.5; the solve costs more because it waits until the panel is closed (B5a 2.5, S4) [estimate] |
| Pause after a failed solve | 2 s | H193: `retry_wait_s` = 2.0 in place of H157's 8 s. With the 3 s outcome window that is past the game's block of 3 to 4 s |
| Walk back to the rune's spot | 0.7 s | [estimate, R0] |
| Pause after "not reached" | 0.5 s | H193, a number of its own (`unreached_wait_s`); no key was pressed at the rune, so there is no block to wait for |
| **First try finished** | **about 30 s** (31 s when it solves) | 2 + 3 + 15 + 8 + 1.7 |
| **Four tries finished** | **about 67 s** | 20 + 4 x 9.7 + 3 x 2.7. H126 judges the reader on 4 tries |
| **The same, as the visit counts it** | **about 62 s of 120 s** | The visit starts with the walk to the rune. So four tries fit, with about 58 s to spare for a longer walk and for rounds that are not tries |

**Policy** (`RunePolicy.decide`, a pure function over `RuneView` and `FarmFacts`, §4.11; owner DES-B5, called by the engine; all numbers are parameters). It amends H157 for farm runs (C1, §8.2).
1. **Go** at the next `between_legs` call after the rune is seen.
2. **One visit is at most 4 tries or 120 s**, whichever comes first. The 120 s start with the visit and include the walk; a round that has begun is finished.
3. **One lap of farming between two visits,** the same at every age of the rune. Visits do not get rarer with age, because the farming a visit costs is worth less the older the rune is (ADJ267, C1).
4. **No limit on the number of visits,** and no end after a fixed time.
5. **From `rune_end_min` = 20 minutes after the first sighting** (a number in the profile) the engine first farms 2 minutes without a visit. If no EXP came in them, the run ends with `rune_unsolved`: farming earns nothing any more and the tries did not help. EXP that could not be read counts as no EXP.
   If EXP did come, the sighting is doubtful, since a real rune leaves 0x by then: farming goes on, with one visit every 5 minutes. A test run may set `rune_end_min` to 10 to look at the saved tries sooner.
6. **Failed answers carry over.** An answer that failed for this rune is not pressed again in a later visit to the same rune (DC9). Today the list lives in one trip (`_Trip.failed` in `trip.py`); it moves to `RuneTrip`, kept per rune number like `_keyed`.
7. **No route to the rune ends the run at once** with exit 14 (H157, kept: Hong's words are "stop the run and alert the user"), when she is out of reach of the rune. Within reach she presses from where she stands (B5a 2.6).
8. The supervised rune run (`python -m src.rune_solver.run`) keeps H157: no limit on tries, no farming between them. Only the waits change there too, 2 s and 0.5 s instead of 8 s (H193).
9. **After a solved rune she goes to stop 1 and waits** (H194, Hong's words of 2026-12-14). The engine calls `RuneRunExtras.walk_to_stop` for the first stop of the map CSV and then waits `after_rune_wait_s` = 7 s there, so that the monsters are back. During the walk and the wait rows 0, 1, 2 and 4 of §3.2 act, but no attack. Then the `between_legs` loop ends, the engine answers `next_rotation` with `RESTART`, and a new lap starts there with the leg to stop 2 (§2.2).
   0 means "carry on at once" with the next leg of the old lap, without the walk to stop 1. A stop 1 that was not reached skips the wait and the new lap. The number is a field of `RunePolicy`, so a profile sets it under `rune`. M16 compares both on EXP per hour.

| Case | What happens |
|---|---|
| Solved in some visit | The engine logs the time from sighting to solve, she goes to stop 1 and waits 7 s, and a new lap starts there (point 9) |
| The board refuses the arrow keys | Not a try and rules out no answer, but the 120 s run on (C6, H154). Logged as its own kind, "arrow input ignored" |
| The panel never opens (wrong spot or wrong key) | Not a try. Before the next press she walks to the rune's own spot (§4.5); the 120 s end the visit. A visit without any panel is one line of its own in the log, because the reader is not at fault |
| A false sighting: purple map art or a purple player dot (R2a §3) | The visits end by their limits, EXP keeps coming at minute 20, so farming goes on (point 5) |
| The rune was already there at the start | Its real age is unknown; the clock starts at the first sighting and the EXP test decides |
| The rune is gone (another player used it) | The visit ends as `RUNE_GONE`; farming goes on |
| Low HP, death, unknown window, F12 or a person at the PC during a visit | Rows 0 to 2 of §3.2 come first, without change |
| The time limit comes while a rune is there | The time limit is the reason |

**During a visit** the engine is in mode `RUNE`: only rows 0, 1 and 2 act. Skills whose kit row says `before_rune` are cast just before the visit when they are off cooldown (Kanna: Oni, who protects and heals on the way); this is the one place where row 4 goes before row 3.
The rune panel is an expected window during a try. The solver reports the place of the panel only after its own detector has recognised it, and the overlay finder accepts a window at that place and for that time only (§4.1). Before the arrows the guard needs two pictures newer than the burst (§4.5). So a window that is in both of these pictures, for example one that opened during the burst, stops the arrows.
A window that opens later, or is still too faint in them, does not: the four arrows are one schedule and go out. It ends the run by the 1.0 s rule (§4.6), which cuts the schedule if it is still playing, and the needs-a-look file stays. The same holds for the one press of the interact key. No design can close this gap fully.

## 4. Contracts

§4.1 to §4.9 say what each subsystem promises. **Every type and function that two or more subsystems use is defined once, in §4.11**; the hook (§2.2) and the session (§4.10) are the only exceptions, and §4.11 lists them too.

Common rules for every subsystem. A function that can fail returns `returns.result` `Success`/`Failure`, never raises to its caller (root `CLAUDE.md`, error handling).
"Unknown" is always `None` and never means "fine". Every time stamp is `time.perf_counter_ns()` (one clock, R1f §4). New code is snake_case. No name banned by
`tests/test_anti_cheat_names.py` may appear in `src/` or `tools/`. No heavy import (`ultralytics`, `torch`, `bettercam`) at module level.

### 4.1 Screen readers (`src/screen/`, thread `hud-watch`)

Responsibility: turn the published monitor picture into facts about the game's own display.

Shared names (§4.11): `ScreenFrame`, `Overlay`, `HudState`, `HudWatch`, `exp_gain`, `PictureRecorder`, `load_pictures`. Only DES-B1 knows the fields of `HudLayout`, a data file loaded by `load_layout`.

- **Anchor.** The game picture's top left is the minimap picture's top left minus (12, 33) with the small minimap or (12, 73) with the full one; the landmark decides which (measured in 457 pictures, B1a 2.2; O3). All positions are offsets from it in `HudLayout`, a data file, because the window moves (R1g §3). A second landmark (the menu icon row, not the frame of the HP bar; B1a 2.2) must agree, otherwise `hud_seen` and with it `anchor_ok` is false.
- **A covered minimap or HUD.** When `minimap_box` is `None`, `HudWatch` goes on with the last known anchor: it still looks for overlays there, and `anchor_ok` is false. When the minimap is found at another place (the game window was moved), the anchor is computed again before any verdict.
  Covered for 1.0 s counts as an unknown window, not as a lost focus (§4.6). "No new picture" is neither: it only makes `HudState` old.
  When both are gone the whole display is gone: a disconnect, a maintenance notice, the login screen or a window over everything. The cause is the same `unknown_window`, which needs a look; only its text for the user differs ("the game's display is gone"), because the picture cannot tell these cases apart.
- First layout values, from one frame, about 5 px exact (R1g §2, M3): HP bar x 589 to 786, y 712 to 729; MP bar y 734 to 751; EXP bar x 0 to 1366, y 758 to 767; quickslots x 806 to 1363, y 688 to 755; gauges of skills, by class and `KitSkill.id` (Kanna's three summons: x 63 to 208, y 310 to 535). Only the gauges differ by class; a class without MP has no MP reading, and `mp` is then `None` without being "unsure". `HudLayout` also holds the `masks` and the four title fields (B1b); only DES-B1 reads them.
- **Unknown windows.** The rule to design: a region of the game picture that stays still while the world scrolls and was not there when the run started is a new window. What was there at the start was looked at by the agent or the person who started the run (§3.1). It needs no template, which matters because the look of the Lie Detector mini-game in this game version is not published (R2a §0, O18). The Lie Detector is also looked up by its title, which needs no memory (B1b 2.7). The rule must also work while she stands still, when the world does not scroll: then a large region that changed and stays counts, whether it changed at once or in steps. A false alarm is preferred over a miss (H5).
  - *Listed from the second picture.* A window-sized region (200 x 150 px or more [first value], the size the covered-window test uses) is a candidate, kind `unknown`, from the second picture on that shows it changed against the last picture before it in a way the scrolling does not explain, with `first_seen_ns` of the first (B1b 2.5, rule 2). The last picture before it may be up to 2 s old, as after a rune burst. So monsters and skill effects are listed too, but only for a picture or two: a candidate leaves the list when it moves or when its place looks again as it did before the change.
  - *One window stays one overlay.* The place decides, not the look: a change that overlaps an overlay of the picture before belongs to that overlay. `first_seen_ns` is the first change at that place and is kept while a window fades in or changes its look.
  - *How old an overlay must be before something happens* is the reader's rule, and no reader may act on one that is in a single picture only. Ages are counted in picture time, `HudState.t_ns` minus `first_seen_ns`:

    | Reader | An unknown overlay counts when |
    |---|---|
    | Row 1 of §3.2 (she waits) | it is 0.4 s old, `HOLD_AFTER_S` |
    | The guard of a rune try (§4.5) | it is in both of two pictures in a row, at any age |
    | End of the run, step b of §3.1 and `arm()` | it is 1.0 s old, `UNKNOWN_WINDOW_S` (§4.6) |
    | The final look (§4.6) | it is in the last picture and is 0.4 s old |
- **Expected and harmless windows, already in P1.** Without them false alarms would end most runs: at 87,259 EXP of about 139,700 (R1g §1) a level-up during the 30-minute gate is likely [inference].
  - *The rune panel.* `expect(kind="rune_panel", box, until_ns)` makes the overlay of the panel count as `rune_panel` until that time, also one that is already listed as unknown. `box` is the panel box of the solver's own model, in screen px, and need not be equal to the window the overlay finder sees. The drawn panel is about three times that box, so an overlap of 0.5 cannot be met (B1b 2.8). An overlay counts as the panel when at least 90 % of it lies in the *panel area* around `box` and it first appeared at most 0.3 s after the call, or is the first thing seen after a gap in the pictures that began at most 0.6 s after the call (the rune burst). The exact area, and the rule for a panel that is listed again or late, are in B1b 2.8. A window that lies elsewhere, came later, or is still there after `until_ns` is unknown.
  - *Known windows:* a data file with one entry per harmless window or notice, learned from recordings (its place, its look, the recording it came from). A match gets the kind `known`. An entry matches by look, never by place alone. No entry may match either of the two third-party Lie Detector pictures (O18).
  - *Masks:* fixed small areas where things come and go all the time, such as the buff icons, chat lines, quickslots with their cooldown shading and summon gauges. The masks together cover at most 15 % of the game picture [first value], and the covered-window test (§7) also pastes its windows over them: a window of 200 x 150 px or more must be found wherever it lies, because part of it always lies outside every mask.
  - The false-alarm budget in §7 says how good this must be before the first unattended key and before each gate.
- **EXP.** The EXP bar prints a number and a percentage (87,259 and 62.48 %, R1g §1). `exp_points` and `level` are given only when the printed number, the printed percentage and the length of the bar agree to within half a percentage point; otherwise they are `None`, because one misread digit would look like a gain; `level` must also read the same in two pictures in a row, because a misread level would look like a level-up. `exp` is the fraction, from the printed percentage when it is readable, else from the bar, where one pixel is 0.073 %.
- **Picture format and what is kept: DES-B1 chooses both.** C: has 47 GB free (2026-12-22). At 5 per second, one hour of whole game pictures is about 16 GB as PNG or 7 GB as JPEG at quality 95 (one frame measured, ADJ268), so the 2.5 hours of phase 1 as PNG take about 40 GB and the 10 hours of phase 2 fit in neither form. What the choice must keep:
  - The readers and the finder give the same answers on the saved form as on the live picture; their tests and the budget of §7 run on that form.
  - The last 60 s [first value] before every end are always there, because clearing an end needs the last 10 s (§4.6, point 3).
  - Free space is checked at the start and during the recording, with limits like `START_FREE_BYTES` and `RECORD_FLOOR_BYTES` of `session.py`. Below the lower one only the newest 60 s are kept, one log line says so, and the run goes on.
  - Only stretches kept at the full pace count towards the hours of §7.
- Failure results: a reader that cannot read gives `None`. When the watch itself fails it calls `on_error` once and ends; `WatchRules` makes that `watch_dead`.
- Must never: grab from the camera, keep or save the whole monitor picture (other windows may be on it; only the game picture may be written to disk), press a key.

### 4.2 Farming engine (`src/farm/engine.py`, thread `route-run`)

Responsibility: at each decision point choose and carry out actions by §3.2: one per `between_moves` call, a loop in `between_legs`.

Shared names (§4.11): `FarmExtras`, `Mode`, `FarmStatus`, the records, `FarmSettings`, `make_farm_session`; the hook types are in §2.2. The rest belongs to this unit alone, so DES-B2 decides its fields:

```python
class FarmEngine:
    def between_moves(self, ev: BetweenMoves) -> HookDid
    def between_legs(self, ev: BetweenLegs) -> None
    def next_rotation(self, ev: BetweenLegs) -> LapStep                    # RESTART only after a solved rune and a reached stop 1 (§2.2)
def choose(state: HudState | None, due: Sequence[ActiveSkill], rune: RuneStep, mode: Mode, where: Where, rules: FarmRules) -> Action | None   # pure
class CooldownBook:                      # one per run, route-run only
    def due(self, now_ns: int) -> tuple[ActiveSkill, ...]                  # what may be pressed now, longest cooldown first
    def cast(self, skill: ActiveSkill, done_ns: int) -> None               # done_ns = SendReport.done_ns, the latest stamp of the schedule, so never early
# Where: at a stop or before a move, lap, leg, StopPlan, attacks left, settled · FarmRules: the limits from Profile and FarmPlan · Action: what to press and why
```

- The engine knows a stop only through `FarmPlan.stop_for(lap, leg)`. Leg i of a lap ends at stop i+1, not at stop i (`RouteWalker._run_laps`), so a unit that uses `leg` as the number of a stop is wrong by one.
- `RunSession` accepts one extras object (R1f §3.6), so `FarmExtras` contains the rune run's object and calls each of its methods at the same moment; its own additions run before the rune's in `prepare` and after the rune's in `cleanup`.
  The one exception is the rune's `between_legs`: a farm run does not call it and calls `visit` instead (§4.5). The members the session gains are in §4.10, the start order in §3.1.
- Failure results: a refused or timed-out key schedule (`InputError`) is logged and the cast stays due; three in a row or a lost link end the run through the paths that exist (exit 1).
- Must never: call `play` from another thread; block longer than the skill's lock time plus 0.5 s without checking the stop flag; move the character except by a turn on the spot; hold a key across two decision points.
- At the start it logs one line when `HudState.level` is below `Profile.level`, and one for each skill whose `skill.lock_ms` is `None` (B3 3).

### 4.3 A class's kit as data (`src/classes/kit.py`, one data file per class)

Responsibility: everything the bot knows about skills, in one table. No `if` on a skill's name anywhere else.

Shared names (§4.11): `SkillKind`, `Role`, `Reach`, `KitSkill` in `src/classes/`; `ActiveSkill`, `ActiveKit`, `kit_for` in `src/profile/`. Potions and moves are not kit rows: potions are keys in the profile, moves belong to the walker (§4.12).

**Five kinds of skill cover the kits of all 54 classes** (R3b §2); what differs is the values in the fields.

| Kind | What the engine does | Kanna | In this run |
|---|---|---|---|
| `ATTACK` | row 5: press when it is ready | Soul-Shatter Talisman (`FILLER`), [Order] Spinning Strike (needs `oni`, arrow Down), Evil's End Talisman | built |
| `KEEP_UP` | row 4: press again when it runs out; `lives` says whether it is on her, follows her or stands at a place | Summon Oni, Peacock's Plumage | built |
| `HOLD` | like an attack, held for `hold_s` in one schedule (at most 10 s) | none | format only |
| `TOGGLE` | press once at the start, again only when it is off | none | format only |
| `SEQUENCE` | the skills of `steps` in order | none | format only |

- **What is not built is refused, never guessed.** `kit_for` gives a `Failure` that names the skill when a skill that is switched on has a kind, or a field set, that the engine cannot do yet (the list is the constant `NOT_BUILT` in `src/profile/active_kit.py`: the three kinds above, `presses` above 1, `second_press_s`, `arrow_timing = "after"`, `max_active` above 1, `charges` above 1, `cooldown_group`, `ground = "air"`, `moves_character`). The user can switch the skill off and start. The same holds for a class with `hp_is_cost`.
- The farming style of a class (many stops with few attacks, or few stops with many) is in the farm file, not in the class: the same class changes it with its gear (R3b §3).

**Kanna's data.**

- **Level 53** (R2b §2): Leap Talisman (teleport, no cooldown listed, always with an arrow key), Soul-Shatter Talisman: Icon (filler, strikes only in front, so facing matters), Summon Oni (55 s out, 60 s cooldown), [Order] Spinning Strike (12 s, only while Oni is out), Peacock's Plumage (attack speed, 200 s at skill level 10 but 20 s at level 1), and Evil's End Talisman, which sits on R (around her, 8 s; probably 0 to 1 skill points at this level).
- **From 60:** Tengu, Shikigami Charm (up-jump, allows one teleport in mid-air), Standby. **From 100:** Orochi, Heart-Wreck, Spirit Chains, Execute, Shade-Fletched Arrow. **140, 160, 200, 260:** later rows, R2b §2 and R1c §3. So the active kit is always chosen by level, and passing level 60 needs a new profile, not new code.
- For Peacock's Plumage and Curse Ward, alone among Kanna's rows, durations also depend on the points in the skill (B3 4), so a profile may set `duration_s` and `cooldown_s` per skill, read once from the skill window. `kit_for` applies the overrides, so everybody else reads the final values from `ActiveSkill`.
- An Order skill pressed alone strikes where Oni stands, and Oni runs to monsters (R2b §7). With Down held it strikes in front of Kanna. Down must never overlap the jump key, or she drops through the platform (R2b §3).
- The kit changed completely on 2026-02-04 (R1c, finding 1), so no pre-2026 source may fill a row.
- No patch from v.267 to v.273 breaks a rotation below level 200 (R2b §1).
- *For every class:* a skill without a key in the profile, or switched off there, is left out, with one log line. A key given to a skill she cannot have at her level is a `Failure`, so a wrong profile shows at start.
- Must never: contain code with side effects; hold key bindings (they belong to the profile).

### 4.4 Board: protocol, firmware, input layer (`src/input/`, `firmware/`)

Responsibility: press any key of an ordinary keyboard on a schedule, let go of everything on demand.

**Wire format v2 (decision D2).** A step stays 3 bytes: `delta_100us: u16`, then one byte that says which key changes: bit 7 = down or up, bits 0 to 6 = key code. The code is the HID
usage number (0x04 to 0x65 cover letters, digits, function keys, arrows, Space, Tab, Enter, Esc), and 0x78 to 0x7F stand for the eight modifiers. This works because every step already changes exactly
one key (R1f §3.2). The command length, 16 steps, 10 s and "ends with all keys up" stay. `VER` becomes 2, so an old board refuses a new command (`BAD_VERSION`) instead of pressing wrong keys.

Rules both parsers check (`protocol.py`, `protocol.h`), each with at least one accepted and one refused line in `vectors.json`; a schedule that breaks one is refused as a whole (`BAD_SCHEDULE`) and presses nothing:
- Only the codes 0x04 to 0x65 and 0x78 to 0x7F exist.
- No "down" for a key that is down, no "up" for a key that is up. The parser therefore keeps the set of keys that are down, and at the end the set must be empty.
- At most 6 keys that are not modifiers are down at once, because the keyboard report has 6 places for them.

The version byte is in all three commands, so play, release-all and ping change to 2 together. **An old board must be named as the problem (H151).** It answers `REJECTED` with version byte 1, which `decode_notification` drops today, so the user would only read "no PONG" after 5 s.
From v2 on `decode_notification` accepts a `REJECTED` answer with any version byte, and `BleLink.connect` fails at once with a sentence that names both versions and says to flash the board.

| Option | Cost |
|---|---|
| **Key code per step (chosen)** | New parser and report builder in `protocol.h`, new `vectors.json`; afterwards no key ever needs a firmware change again |
| Wider mask with a fixed table | The step grows to 6 bytes or more, the command length and buffers change, and a key outside the table needs a new flash |
| Key table sent with each command | Two formats to check; more ways to be wrong |

On the PC `Key` stays an `IntFlag` with more bits and `Step.mask` stays, and only `encode_play` turns the difference between two masks into the key code. **The seven existing keys keep their bit values 1 to 64, and new keys start at 128:** `steps.jsonl` stores the mask as a number and the viewer builds `Key(mask)` from it (`src/route_view/model.py`), so old runs would otherwise show wrong keys.
`actions.py` and `SimLink` take the keys of the moves from `MoveKeys` instead of the fixed `Key.E` and `Key.ALT`; with the defaults they behave as today. `MoveKeys` holds an optional key per kind of move, because a class may have no teleport or a key of its own for its way up (§4.12).
  `SimLink` tells moves apart by every press of a schedule, not only by the first press of each key as today: the keys of an air jump (arrow held, jump key twice) are played as a 4 px `jump_off` today (R3c §1.6, run). A schedule that uses a key of `MoveKeys` and matches no known move ends the simulated run with an error that lists the keys (`SimLink` raises `UnknownMove`, B4); it is never taken for another move or for a cast. The harness listener knows only the seven keys (`src/input/harness/vk_codes.py`); DES-B4 extends its table, because M1 needs Tab.

Shared names (§4.11): `Key`, `key_from_name`, `key_name`, `BOARD_PNP`, `MoveKeys`, `InputLayer.cast`, `InputLayer.switch_window`. The existing methods of `InputLayer` stay.

- `release_all` keeps its promise: callable from any thread, cuts a schedule in flight. New actions draw their times from `TimingModel`, so the `realism` check still covers them (R1f §3.2).
- **Identity (decision D6).** The board names itself by the PnP ID of its Bluetooth Device Information service. It must have one: the HID over GATT profile says the service "shall include the PnP ID characteristic" (https://www.bluetooth.com/wp-content/uploads/Files/Specification/HTML/HOGP_v1.0/out/en/index-en.html). So leaving it out is not an honest way out.
  The characteristic has four fields, and the first says whose number the second is: 1 = "Assigned Company Identifier value from the Bluetooth SIG", 2 = "USB Implementer's Forum assigned Vendor ID value"; the product number is a "Manufacturer managed identifier for this product" (https://bitbucket.org/bluetooth-SIG/public/src/main/gss/org.bluetooth.characteristic.pnp_id.yaml).

  | Field | Today (library default, `NimBleKeyboard.h`) | From v2 on | Why it is true |
  |---|---|---|---|
  | Vendor ID source | 2, USB | **1, Bluetooth SIG** | This is a Bluetooth keyboard; its USB socket is a different interface |
  | Vendor ID | 0x05AC, Apple (http://www.linux-usb.org/usb.ids) | **0x02E5**, "Espressif Systems (Shanghai) Co., Ltd." (https://bitbucket.org/bluetooth-SIG/public/src/main/assigned_numbers/company_identifiers/company_identifiers.yaml) | Espressif made the chip and the Bluetooth radio |
  | Product ID | 0x820A, an Apple keyboard | **0x0000** | Espressif publishes no product number for a Bluetooth keyboard, and 0 claims none. The product is named by its text instead |
  | Version | 0x0210 | the version of our sketch | ours to choose |

  The other honest-looking way is Espressif's USB vendor number with a product number of our own. It needs a request to Espressif, and their rule allows such a number only for "an Espressif chip with a USB interface and the requested PID is used for that interface" (https://github.com/espressif/usb-pids, README). So it would be neither free of registration nor true for Bluetooth. A company number of our own needs a registration with the Bluetooth SIG.
  *What it takes:* the library writes the source as a fixed 2 (`hid->setPnp(0x02, vid, pid, version)` in `NimBleKeyboard.cpp`), and `hid` is private, so its setters for vendor and product are not enough. DES-B4 chooses between a small patch kept in `firmware/` and setting the characteristic from the sketch. The name "Guiness" stays, because `src/input/link.py` finds the board by it. DES-B4 reads every other identity text the library sends (the manufacturer text is "Espressif") and makes each one true.
  *What else sees it:* Windows builds the device's ids from these numbers, so after the flash the board must be paired again and its entry reads differently; the human-input watch (§4.6) must find the board by the new numbers, or by its Bluetooth address, never by the old ones [inference; M1]. The number of the board's USB port, by which the harness tools find it for flashing, belongs to the chip's own USB unit and does not change.
  This is about not carrying another maker's number, not about being less visible (`ledger-DES.md`, ruling of 2026-12-22).
- Flashing and re-pairing follow H15 and `firmware/README.md` "Pairing" (an agent has re-paired the board by script before, `firmware/README.md:164`). In-game keys only under H169.
- Must never: queue a second schedule; repeat a failed release; send a key the profile or a protocol rule does not name.

### 4.5 Rune solver in the farm (`src/rune_solver/`, thread `route-run`; sightings on `rune-watch`)

Responsibility: from a sighting to `SOLVED` or a counted failure, within the limits the farm gives.

Shared names (§4.11): `RunePolicy`, `RuneStep`, `FarmFacts`, `RuneView`, `VisitLimit`, `RuneHooks`, and the new methods `farm_hooks`, `use_running_capture`, `view`, `visit`, `walk_to_stop` and `watch_fault` of `RuneRunExtras`. Existing and used as they are: `TripResult`, `AttemptOutcome`, `RuneSighting`.

- **The visit's end.** `visit` returns the outcome of its last round when the limit is used up. Whether the rune is still there is in `view()`. The farm's policy (§3.3) decides about the next visit.
- **Potions during a visit (I-1 of the review).** `RuneTrip.run` goes from one try to the next without a `walk_leg`, so the walker's hook does not run there. The trip therefore calls `idle` in every slice of `_retry_wait`, in the approach's own waits, and
  with `before_interact=True` right before the interact key. The call may drink or wait, never cast, attack or move her. After it the trip takes a fresh position read as it does today. It is never called between the interact key and the outcome.
- **The guard, and how fresh its picture must be.** `RuneHooks.may_press(after_ns)` waits for **two** `HudState`s in a row whose pictures were both taken *after* `after_ns` (0.2 s apart), for up to `GUARD_WAIT_S` = 1.0 s [first value]. It answers True when `unsure` finds nothing in the second, where an unknown overlay counts as soon as it is in both. Two pictures, because one alone cannot tell a window from a monster or a skill effect that moved (§4.1).
  It answers False when an overlay is in both, when the second is unsure for another reason, or when two such pictures did not come in time. If DES-B1 shows on recordings that a window in the picture is always listed at once, one newer picture with no unknown overlay at all is enough.
  The solver asks twice: right before the interact key, with the stamp of the position read that ended the approach; and right before the arrows, with the stamp `AttemptResult.t_read_ns`: the last burst frame's, or the panel frame's when no arrow spins and there was no burst. The burst holds the camera for 1.2 s, so without this rule the newest `HudState` would be from before the burst, and a window that opened meanwhile would get arrow keys. The game gives 10 s for the arrows, so waiting costs nothing.
  When the answer is False the round ends without that key. It is not a try and rules out no answer; the 120 s run on.
- **The panel's place.** The solver calls `RuneHooks.panel_seen(box, until_ns)`, which reaches `HudWatch.expect`, on the **first** box its panel model gives in `_wait_for_panel`, also when that read ends as `WRONG_COUNT`, and not only after the arrows were read. `box` is that model box in screen px; how it is matched with the drawn window is in §4.1. Until the call the panel is an ordinary unknown overlay, which ends the run when it is 1.0 s old, so M8 measures the time from the panel's first picture to the call; `until_ns` is at most 12 s later [first value]: the game's 10 s and the outcome.
- **The interact key** comes from the profile through `RuneHooks.interact_key`; today `solve.py` has `Key.SPACE` fixed, which stays the default without hooks.
- **What counts as a try (C6).** `max_tries` counts only rounds whose four arrow keys the board accepted. Refused arrow keys (H154), a refused interact key, no panel and arrows that could not be read are not tries; all of them use the 120 s.
  H154 is decided but **not built**: today `solve.py` and step 4 of `RuneTrip.run` treat a refused send like a sent one and add its answer to `failed`. DES-B5 makes it its **first build unit** (`solve.py`, `attempt_log.py` with the value "arrow input ignored", the readers of the log), before the bounded visit, because the visit counts by it.
- Exists and stays: the watch, the temporary node at the rune (H157), the trip, the readers, the attempt log and its pinned keys (R1f §4).
- **Builds that Hong's answers and the rulings of 2026-12-22 need (H192, H193).** All of them belong to DES-B5:
  - *Step away, then look.* The character's dot hides the rune icon fully within 2.5 px and she stands within 2 px of it, so "the icon is gone" says nothing while she stands there (R0, orch263-1), and a wrong answer would count as solved. After the outcome window she steps off the icon, far enough that neither her dot nor the pet covers it, and only then the look decides between `SOLVED` and a failed try.
  - *Reach up to 7.5 px* to the side (H165) in place of `reach_px` = 3. When the interact key opened no panel, the next round first walks to the rune's own spot and presses there.
  - *A rune hidden for a moment is not gone.* A look of `RuneWatch` counts as "not there" only when she is more than about 9 px [first value] from the rune's place. Otherwise the rune gets a new number, and with it the four tries of a visit, the failed answers and `first_seen_ns` start again.
  - *The height check before the interact key stays,* with its number set: `rune_dy_px` about 1 px (H166, measured on Hong's recording) instead of 0. A wrong number shows in the log as "not reached".
  - *The waits:* `retry_wait_s` = 2.0 after every round in which the interact key went out, `unreached_wait_s` = 0.5 (new) after a round in which it did not.
- **The pet is always out during runs** (H192), so it can cover the icon too: the step away is sized with it, and the agent's look before a start checks that it is there (§3.1).
- **Sign-off labels (H191).** For the gate of phase 2 an agent says of each saved case which four arrows the pictures show and whether the rune was solved. It works from the saved pictures alone and never sees the solver's answer first. A run without a labelled case is skipped, not failed; all sign-off runs together need at least one. The flag "accuracy unverified" (`spinning.ACCURACY_UNVERIFIED`) stays until Hong himself takes it off (H126).
- To add: the icon asset (cut offline from the repo's marked rune frames, `data/runes/spawn/base/icon_boxes.json`, R1g §1), measured `RuneParams`, H154, bounded visits, failed answers kept per rune number across visits (§3.3, point 6), the `idle` callback, the farm's policy in place of `RuneRotation`'s "one trip per rune".
- Failure results: `TripResult.outcome`; `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP` and `STOPPED` end the run as today (`rotation.py:71`).
- Purple alone does not make a rune: one source gives purple as a colour of some other players too, so shape and exact colour decide (R2a §3).
- Must never: press the interact key or an arrow after `may_press` has answered False (dead, unknown death state, unknown window, no fresh picture), or while the character is known to hang on a rope (H157, orch225-3, orch225-4); press arrows it has not read.

### 4.6 Safety, focus and run end (`src/farm/safety.py`, `focus.py`, `human_input.py`)

Responsibility: one place where "the run must end now" is decided, first cause wins, and the reason reaches the user.

Shared names (§4.11): `StopCause`, `SafetyMonitor`, `WatchRules`, `unsure`, `may_press`, `restart_rule`, `FinalLook`, `NeedsLook`, `HumanInputWatch`, `FocusKeeper`, `idle_seconds`, `refuse_start`, `run_start_checks`, `close_run`.

**Who decides what is a cause.** The watches only say what they see. `WatchRules` turns it into causes: from each `HudState` it judges `DIED`, `UNKNOWN_WINDOW`, `FOCUS_LOST` and `HUD_UNREADABLE`, from each presence event `OTHER_PLAYER`, from a watch's error `WATCH_DEAD`. It measures time by the stamps in what it gets, so the same rules can run over recorded pictures.
Each `beat` also checks that the other watches and the pictures are not too old, and the engine calls `SafetyMonitor.check` at every decision point, so a watch that died, or all of them at once, is noticed without another thread. The engine reports `NO_EXP`, `RUNE_UNSOLVED` and `SUPPLIES`, because only it knows when she farms. `HumanInputWatch` and `FocusKeeper` report their own cause.
The rune watch is not a safety watch: when it fails, the run goes on without runes and says so.

**Causes and exit codes.** `StopCause` is the only place that gives out the exit codes 20 to 29, and its owner is DES-B6. No other unit defines or reuses one. Codes 0 to 14 are in use (`src/route/walk.py`, `src/rune_solver/run.py`) and keep their meaning.

| Cause | Trigger [first values] | Exit code | `stop.json` reason |
|---|---|---|---|
| `DIED` | HP 0 or the death window, 2 readings in a row | 20 | `died` |
| `UNKNOWN_WINDOW` (Lie Detector included) | On fresh pictures for 1.0 s: an unknown overlay, or the minimap or the HUD covered or gone (`anchor_ok == False`). Nothing takes it back once it has stood for 1.0 s (ADJ293). | 21 | `unknown_window` |
| `OTHER_PLAYER` | "joined" from the presence tracker, that is after its 2 s (pd192-2), with no extra time | 15 | `other_player` |
| `HUMAN_INPUT` | any input from a device that is not the board, except the F12 key, which has its own path | 23 | `human_input` |
| `FOCUS_LOST` | the HUD is uncovered but the title bar looks inactive for 0.6 s (§5) | 24 | `focus_lost` |
| `NO_FOCUS` | §5 | 24 | `no_focus` |
| `NO_EXP` | No gain (`exp_gain`, or the bar when the number is unreadable) for 120 s of farming; EXP that cannot be read counts as no gain. The clock stands still during a rune visit and the wait after a solve (§3.3). Without an attack in the kit there is no farming time, so this rule never fires. It is off while a rune is present and older than `rune_end_min`, because then `RUNE_UNSOLVED` asks the same question | 25 | `no_exp` |
| `RUNE_UNSOLVED` | the 2 minutes of §3.3 point 5 brought no EXP | 26 | `rune_unsolved` |
| `SUPPLIES` | three drinks without a rise | 27 | `supplies` |
| `HUD_UNREADABLE` | HP, death state or title bar unreadable, or picture older than 2 s, for 10 s | 28 | `hud_unreadable` |
| `WATCH_DEAD` | a watch thread silent for 3 s | 29 | `watch_dead` |

- `OTHER_PLAYER` has code 15 and not 22, because plain walks end for the same event (Hong's decision of 2026-12-14, orch242-1 "for now, do A"; H164 is to be written) and their approved plan (`OTHERSTOP264`) uses 15 with this reason. One event has one code; 22 stays unused.
- **One owner of "first".** `StopControl` records the first trigger and its source. A safety cause counts as the end of the run only when that first source is its own reason; when F12 came first, the run ended by F12, and the cause is only logged.
- **An agent's stop (H189, owner DES-B6).** While a run lasts, `SafetyMonitor.beat` (at least once a second, also when no picture comes) and `check` look for the file `data/farm/stop_now` and call `RunSession.stop(source="agent")`, before and after `arm()`. The run ends as `stopped` with exit 0; the source is not on the closed list below, so the end needs a look. `prepare()` removes a stop file left from an earlier run, and `ended()` removes the one it obeyed.
  An agent never uses Ctrl+C, which counts as a person's stop, and never kills the process, which leaves no final look.
- **No new picture is not a cause.** While the rune solver takes its burst, or the capture restarts (H156), no picture arrives. That is neither a covered window, nor a lost focus, nor a dead watch; only the 10 s of `HUD_UNREADABLE` run.

**The needs-a-look rule.** It is stated only here; every other section points to it. After each end of a farm run there is one question: may the next run start with nobody at the PC? There are two answers, *may restart unattended* and *needs a look*.
The answer is **needs a look**, unless both conditions hold. This is also the answer for a reason nobody has listed, for an exception, for a killed process, for a power cut, and whenever the stop file of H189 is there at the end, whatever ended the run (B6a 2.6). The answer is also "needs a look", with the end sound, whenever the run leaves a key down in Windows after a lost Bluetooth link, whatever ended it (H262). The `data/farm` of this section is the one of the main checkout, also for a run in a worktree (B6a 2.5): worktrees share no `data/`, so an end in one would otherwise not block a start in another.

*Condition 1: the reason is on this closed list.*

| End | Exit code | Reason in `stop.json` (trigger source) |
|---|---|---|
| Planned | 0 | `max_laps`; `plan_done`; `stopped` (`timer`) |
| By a person | 0, 23 | `stopped` or `cancelled` (`hotkey`, `sigint`, `button`, `window_close`, `app_focus`, `countdown_focus`); `human_input` |
| Another player | 15 | `other_player`. The next unattended start waits until the dot has been gone for 5 minutes [first value]. No code keeps that time: it is a line in the agent's checklist (DES-B6), two looks at the minimap at least 5 minutes apart with no other player's dot in either; step c of §3.1 looks once more |
| Refused before the first key for a reason that is not the game's picture | 2, 4, 5, 9, 11 | |

`max_laps` and `plan_done` also need a look when `stop.json` names an agent's stop or a safety cause as the source (B6a 2.6).

Everything else needs a look: today 1, 3, 6, 7, 10, 12, 13, 14, 20, 21, 24 to 29. A new code or reason needs a look until a decision puts it on the list.

*Condition 2: the final look is clear.* It applies to every run in which `ready()` was called, whatever its reason. A run that ended before that, for example because the board did not connect (exit 4), has sent no key and gets no final look: condition 1 alone decides. `FarmExtras` notes that `ready()` was called and tells `close_run` (`reached_ready`); nobody guesses it from a missing `HudState`, because a watch that died early looks the same. After the keys are released, `HudWatch` goes on for 2 s [first value], up to 3 s when one picture could not be read, which is longer than the 1.0 s an unknown window needs. The look is clear when fresh pictures came, they show the minimap and the HUD uncovered and `dead == False`
(one single unreadable picture is passed over when at least two good ones follow it; one picture that shows her dead is never passed over), and the last one lists no unknown overlay that is 0.4 s old (`HOLD_AFTER_S`), so one flash of a skill does not block the next run. No fresh picture means not clear. This catches a window that opened in the same second as another end, for example a Lie Detector right after the time limit.

*How it works.*
1. `prepare()` writes `data/farm/needs_look.json` with the state "running", the run folder and the time, before the capture starts and so before the first key. Of the run itself only `ended()` (§4.10) removes it, and only when `restart_rule` says `may_restart`. In every other case `ended()` completes it with the
   exit code, the reason, what the final look showed and the path of the last game picture. A crash, a killed process or a power cut leaves the file as it was, so an agent ends its test runs by the time limit or the stop file (above) and never by killing the process. So "needs a look" is what happens when nothing else happens.
2. While the file exists, `prepare()` refuses every unattended start (exit 5; the text names the earlier reason and the picture) and leaves the file as it is. A start from the command line counts as unattended, unless it was given `--watched` (PATH293-D1: a person sits at the PC and watches; an agent gives it only when Hong said so in the same session); the file refuses such a start too. A start in the app shows the reason and the picture and goes on only after the person has clicked
   "I have looked at the game", which removes the file. The app's plain walk ("Only walk the route") is held back by the file in the same way (H200, B7 2.5).
3. **Who clears the file (H186).** A person may always clear it. An agent may clear it only when all of these hold. (a) It has looked at the recorded pictures of the last 10 s [first value] before the end and at a live picture of both monitors, and the live one shows the game uncovered and the character alive on the farm map. (b) It can name what ended the run, and it is one of: a rule that misread a free game picture, a game notice named from its text, another program's window, a fault of the bot or the board, a death. (c) If anything lay over the game, a second agent that got only the pictures and this rule, not the first one's answer, names the same thing. (d) The cause is repaired or written down (§7).
   **Only Hong clears it** when the pictures show, or cannot rule out, a Lie Detector or any other test, task, countdown or question; a message to her from a player or a GM; the login screen, a disconnect or the Truth Booth; when no picture of the end exists; or when the two agents disagree. The exit code does not decide this, because a covered window can end under several codes.
   An agent clears with `python -m src.farm.needs_look clear --cause "<what it saw>" [--second "<what the second agent saw>"]`, which moves the file with both texts into the run folder. It never deletes or edits the file by hand.

   **What may run with nobody at the PC (H187).** The plain walk (`src/route/walk.py` and the app's Start), the rune run (`src/rune_solver/run.py`) and `src/route/harness/measure_moves.py` need a person at the PC: they cannot stop at the first human input, which H169 demands, and they do not get these checks. With nobody at the PC the same jobs run through `FarmExtras`: a walk is a farm run with a profile without skills and with `solve_runes = False`, a rune run the same with `solve_runes = True`, a measurement a plan of moves (§4.9). An agent starts only from the farm command line (`python -m src.farm.run` or a tool of `src/farm/measure/`), never with the app's Start button, because the app takes a click for a person.
4. An end that needs a look plays a sound on the PC and shows the reason in the app.

Consequence for a covered window: whichever reader notices it first, `unknown_window` after 1.0 s, `focus_lost`, `hud_unreadable`, the walker's own `bad_minimap`, `off_map` or `unreached`, or a time limit in the same second, the run ends in this one state. The name of the cause may differ, the block does not.

- **Lie Detector: what the bot does, and what happens to the character with nobody at the PC.** Nexon's system (v.264 notes, tested from 2025-11-20, live by 2026-03-17) shows a mini-game to a character flagged for unusual behaviour. Who fails it is sent to the Truth Booth, where moving, skills, chat, items and all game content are blocked, and must stay logged in there for a set time (R2a §0).
  The bot has no solver and sends no phone alert (H172). It sees a window it does not know, or finds the minimap or the HUD covered, releases every key, ends the run with `unknown_window`, saves the game picture, plays a sound on the PC, and does nothing more. The mini-game stays open and uncovered, so a person in the room can still answer it. The needs-a-look rule above then blocks every unattended start.
  **With nobody there the mini-game will most likely run out and count as failed, and the character then sits in the Truth Booth [inference, R2a §0]. Repeated or unanswered tests are also the best-sourced cause of bans (R1d finding 5).** No part of the bot can prevent that; it can only not make it worse. A run in the Truth Booth cannot start either, because the map check of §3.1 fails there.
- **Telling the board from a person.** Windows' raw input names the device each event came from, so the watch compares it with the board's own device entry and needs no guess about timing [inference; DES-B6 checks Microsoft's documentation and proves it with the game closed, M1]. The watch stores only the kind of device and the time, never which key: anything more would be a key log (root `CLAUDE.md`, safety rules). F12 is left to the stop control: the watch compares the key with F12 in memory and drops it.
- It fails closed: if a watch cannot start, the run does not start.
- Must never: look at the game's process or window (H56); do anything after ending the run except release keys, take the final look and write the reason; try to answer or close a window.

### 4.7 Profiles, farm files, GUI (`src/profile/`, `src/gui/`)

Shared names (§4.11): `Profile`, `SkillSetting`, `new_profile`, `load_profile`, `save_profile`, `FarmSettings`, `make_farm_session`, `FarmStatus`.

**From a class to a run (H198).** The class data says what is possible, the profile what the user chose, and the farm file what is done where on one map.
1. The user picks a class from `CLASS_TABLE`, then one of its profiles or "new". `new_profile` makes one from the class data: every skill of the level, no keys yet, all limits at their defaults.
2. He sets the level, a key per skill and per move the class has, each skill on or off, the order of the skills, durations and cooldowns that differ, and the limits for potions and runes. The editor is built from the class data alone, so it needs no page per class. It also shows the class's `game_settings`. In P1 this is the file, from P2 the editor.
3. He picks the map; it shows whether a farm file for this class exists.
4. Start. `make_farm_session` reads the profile, takes `moves_for(CLASS_TABLE[class_key], level, move_numbers)` for the route graph and the kit for the engine. From there on every class runs the loop of §3. Whatever does not fit is refused with one sentence before the first key: a missing key, a kind that is not built, a map the class cannot walk, a farm file for another class.

**How a farm file names a stop.** By two facts that must agree: `index`, the place of the blue node in the rotation, counted from 0 in the order of the map CSV, and `pos`, its minimap position. The keys of `node_map` are made anew at every load (`src/controller/node.py`), so they never go into a file. When the map CSV has changed, its hash differs and the farm file is refused with a line that says so.

**New files on disk (decision D5).** JSON with a `version` number, written whole to a temporary file and then renamed; an unknown version is a `Failure` that names the file.

| File | Holds | Why there |
|---|---|---|
| `profiles/<name>.json` (gitignored, like `maps/`) | class, level, per skill id its key, on or off, order and own times, the keys of the moves (`MoveKeys`), interact, pick-up and potion keys, measured `move_numbers`, HP and MP limits, `loot`, `focus`, time limit, `solve_runes`, rune numbers that differ from the defaults (among them `after_rune_wait_s`) | Belongs to a character, not to a map |
| `maps/<stem>.<class_key>.farm.json` beside the map, like the rope file (H94) | `FarmPlan` (§4.11), one per map and class, because attacks and what is in reach differ: per stop its number in the rotation **and** its position, attacks, facing, casts to place there, move-attack chance on the way to it; safe spot; portal marks; the minimap size and a hash of the map CSV it belongs to | The map CSV has three readers and a fixed header (root `CLAUDE.md`, Map CSVs); it stays untouched, and a map without a farm file still walks |
| `farm.jsonl`, `farm_summary.json` in the run folder | §4.9 | Beside the existing run files |
| `data/farm/needs_look.json` of the main checkout (gitignored) | state, run folder, time, exit code, reason, final look, picture path (§4.6) | One per PC, because it says something about the game on this PC and not about a run |

GUI: one main tab as H155 decided (not built yet): settings rows across the top (class, profile, map, time limit), one status line with a History button, the picture and the saved runs below. Start builds the session through
`src.farm.session.make_farm_session(settings, shared, capture_running=True, on_event=..., log=...)`, which also serves the command line `python -m src.farm.run`, so app and agent runs are the same run. New `RunEvent` kinds (§4.10): `farm`, at most one every 0.5 s and one after `ready()`, with a `FarmStatus` in `data`, and `rune`, one line per finished visit.
**Two rules for its lines (H196, DES-B7).** The four lines about the minimap search (queue `SharedInfo.minimap_lines`, built and not read by anything yet) go only to the message list behind the History button of the new main tab; the status line keeps "Running..." and the warnings, and the old tabs get nothing. When a run ends after 3 failed tries at one stop (exit 13), the last line names it by its number, "stop 5", counted as the app shows the stops, instead of "its next stop".
Editors for keys, skills and farm points follow in P2.
Must never: a dialog, focus or window-style call during a run; a Tk call from another thread (R1f §4).

### 4.8 Map setup (`src/farm/plan.py`, `src/gui/farm_editor.py`, `tools/`)

Responsibility: a validated pair of map CSV and farm file for the map the character stands on.

Shared names (§4.11): `FarmPlan`, `StopPlan`, `Problem`, `load_farm_file`, `validate_farm`, `save_farm_file`.

- The validator refuses: a farm file for another class (`load_farm_file` compares its `class_key`); a leg without a path for this class (`check_legs`, with the two stops named); an upward move that starts on a portal (pressing Up on a portal leaves the map [general game knowledge, O12]); a stop inside a rope zone (H91 to H93); a rotation with fewer than two stops (B2a P6: she never moves, so no move proves that the keys reach the game and nothing is ever cast); an attack the kit does not have (unknown to the class, or no active attack while attacks are asked for; a placed skill that is only not active at this level is a log line, B8 3); a map size that differs from the live minimap; a list of stops that is not exactly the map's blue nodes in their order. A profile without skills is allowed (§4.6, point 3): the farm file's attacks and casts are then left out, with one log line.
- P1 maps are drafted by an agent from a saved minimap picture, with the existing rope finder, then checked by the validator and by a simulator run on that map. No map file exists for the map the character is on now (R1g §5).
- Nodes whose platform the class cannot reach, or cannot leave again, are no reason to refuse: one line at the start names them, because a rune there would end the run (§3.3, point 7).
- Choosing a map. Only maps with monsters of level 60 or more are private copies, and up to 4 players can still share one; below that anybody can walk in (R2a §9). For the character of this run (Kanna, level 53), monsters of level 58 to 62 give 1.05x EXP (R1b §1f). So the rule is: a compact map with level 60+ monsters if she kills them fast enough, else the map she stands on, accepting more run ends by other players.
- First candidates from one guide, layouts mostly unpublished (R2a §9): Silent Swamp (50 to 70, stacked platforms with a hidden portal; the guide calls it hard below about 60), Ice Valley II (65 to 80), The Desert Of Serenity (75 to 90, small and flat). The bot cannot travel between maps before P3, so in P1 and P2 the character is on the chosen map before a run starts.

### 4.9 Run log, measurement, simulator (`src/farm/farm_log.py`, `src/farm/measure/`, `src/farm/sim/`)

- `farm.jsonl`: one line per cast, drink, rune visit, HUD change of at least 5 % and safety event, each with `t_ns`, lap, leg and position (the record types are in §4.11; DES-B2, the engine, writes them through `FarmLog`, whose file format and summary belong to DES-B9). `farm_summary.json`: level and EXP points at start and end, the yardstick below, laps, seconds spent moving, settling after moves, casting, on runes and waiting, per rune the time from sighting to solve, the end reason. A write failure is one log line and never ends the run.
- **The yardstick, defined once: EXP per hour** = the sum of `exp_gain` over all neighbouring readings of a run, in EXP points, divided by the hours from the first farm action to the run's end. Rune visits, waits and potions are inside that time.
  `exp_gain` (§4.11) handles a level-up: the points still missing on the old level plus the points on the new one, where the size of the old level is its points divided by its percentage. So the fall of the bar at a level-up is a gain, and a percentage never enters a comparison, because one percent is worth more EXP at a higher level.
  Kills are not on the screen as a number. Compare only runs of 30 minutes or more (short ones can catch an extra wave, R1b §1d), on the same map and at most one level apart, because EXP per monster depends on the level (R1b §1f). A run in which `exp_points` was unreadable for more than 5 % of its time has no yardstick.
- `FarmLog.write` returns within 5 ms and does no `fsync` per line, because it runs between two moves; `close` does the `fsync` (B2a P8).
- `PictureRecorder` (§4.11, DES-B1) records the game picture during every in-game session at the pace of `SCREEN_PERIOD_S`, and with no key and no run on an idle PC. Its files feed the reader tests, the false-alarm budget (§7), M7, and M6, which is read from the live minimap positions with the recorded pictures as its check (B9 S5).
  For the second case DES-B1 builds the command `python -m src.farm.measure.record_game`: it starts the capture through `runtime.start_capture` on a `SharedFrame`, then `HudWatch` and `PictureRecorder`, builds no link and presses nothing. It lives in `src/farm/`, because `src/screen/` may not reach the capture.
- **Measurement tools** (`src/farm/measure/`, DES-B9) are farm runs whose rotation is replaced: the tool hands `make_farm_session` a `plan`, a function that gets `MeasureParts` and sends its own list of casts, moves and waits. Everything else is the farm run: start checks, watches, time limit, run end, final look, needs-a-look file, pictures. There is no side door.
  The plan calls `before_key()` before every key and returns when it gives False. It writes one `MeasureRecord` per step through `FarmLog`. `NO_EXP` and `RUNE_UNSOLVED` do not run, because a plan has no farming time. A finished plan ends with exit 0 and `plan_done`, which is a planned end (§4.6).
- **The movement tool works for every kind of move** (`src/route/harness/measure_moves.py`, DES-B10). It takes its phases from the class's `MoveSet`: walking speed both ways, the side move left and right when the class has one, the way up, a teleport down when `down_teleport_px` is above 0, a drop. Per phase it prints the shortest, usual and longest length, the time, and the line for the profile's `move_numbers`. Today it plays every kind it does not know as a drop; it then uses `moves.execute`, where an unknown kind is a type error.
- The farm simulator (`src/farm/sim/`, DES-B2, built on `src/route/sim/`, §2.5) has: any key accepted, monsters that refill every 7.56 s at given points, attack boxes from the kit, HP that falls and rises, a rune that appears, scripted `HudState` and scripted watches, handed in through `FarmParts`, because `session_args` reach only `RunSession`. That is enough to test the order in §3.2, pace, rune policy and every end cause without the game. It proves logic, not farming speed.

### 4.10 Changes to `src/route/session.py`

Responsibility: the session gives a farm run the places it needs and turns its end into an exit code. Owner: DES-B2; no other unit edits this file for the farm, except DES-B10 for `moves` and the refusal at the end of this section. `src/route` still imports nothing from `src/farm`, so the type that crosses the border lives here.

```python
@dataclass(frozen=True)
class StopReport: code: int; reason: str; detail: str          # reason goes into stop.json, detail is the sentence for the user (H151)
class RunExtras(Protocol):                                     # seven new members. On the right: what RuneRunExtras answers, so the rune run stays as it is
    def move_keys(self) -> MoveKeys                                                          # asked when InputLayer is built           | MoveKeys()
    @property
    def between_moves(self) -> Callable[[BetweenMoves], HookDid] | None                      # goes into WalkerConfig                    | None
    @property
    def next_rotation(self) -> Callable[[BetweenLegs], LapStep] | None                       # goes into WalkerConfig                    | None
    def ready(self) -> Result[None, StopReport]                                              # after the countdown, before walker.run()  | Success(None)
    def body(self) -> Callable[[], None] | None                                              # what runs in place of walker.run()             | None
    def stop_report(self, trigger_source: str | None) -> StopReport | None                   # asked by the exit mapping                 | None
    def ended(self, code: int, reason: str | None, trigger_source: str | None) -> None       # after link.close, before stop.close     | does nothing
@dataclass(frozen=True)
class RunEvent: ...                                            # exists; two more kinds, "farm" and "rune", and one new last field
    data: object | None = None                                 # a FarmStatus for "farm", a RuneView for "rune", the StopReport for "ended" when one ended the run (B2b S3); the session itself never reads it
```

- **`ready()`** runs on the session's thread after the countdown's cancel check and before the recorder, the time limit and `walker.run()`. A `Failure` ends the run with the report's code and reason, and the walker never starts. At its start `FarmExtras` posts `RunEvent("status", "Starting: ...")` (B7 3; the word `Starting` stays at the beginning of the text, the tab goes by it). `FarmExtras` repeats `InputLayer.release_all()` every 50 ms from `on_stop()` until `ready()` has returned, the guard it also brings for `body()`, because one call does not cut an Alt+Tab or tap that is still in its reaction wait (B6a 2).
- **How a safety cause becomes an exit code.** A cause calls `RunSession.stop(source=cause.reason)`, from any thread, which works before and after `StopControl.start`. The walker then ends as `stopped`, which today gives exit 0. So the mapping asks `stop_report(trigger_source)` first, and
  so do the two places that give `cancelled` (the end of the countdown and a stop during `ready()`).
- **Precedence of the exit mapping.** First `stop_report`, when it is not `None`: its code and reason win over `link_down`, `no_route`, `bad_minimap`, `off_map`, `unreached`, `stopped` and `cancelled`, and also over a crash (6, 7), whose error text is then added to `stop.json`. After it the order of today, unchanged.
  `stop_report` answers only when `trigger_source` is one of `StopCause`'s reasons, so F12, the Stop button and the time limit keep exit 0. One addition (B2a P3): after three refused schedules the engine ends the run with `RunSession.stop(source="link_down")`, and `stop_report("link_down")` answers `StopReport(1, "link_down", text)`; `restart_rule` treats it as exit 1.
- **`ended()`** is called once, for every run whose `prepare()` was called and did not refuse, after `release_all` and after `stop.json` is written, also when the walker crashed. In the clean-up it comes after `link.close` and before `stop.close` (B2b S7), and `RunEvent("ended")` is posted only after it has returned (B7 4), so that the needs-a-look file is final when the app reads it. It does the final look, applies `restart_rule` and then stops the watches.
- **`RunParts` gets two last fields with defaults** (B2b S16), `trigger: Callable[[], tuple[int | None, str | None]]` and `released: Callable[[], SendReport | None]`, from which `FarmExtras` writes the one `ReleaseRecord` (§4.11). With `gate_sends` the session puts a small object between `InputLayer` and the link: its `release_all` keeps the successful report with the smallest `done_ns` sent after the trigger, and the record is written first in the clean-up after the keys are up, never in `on_stop` (B9 S11, B2b §2.1).
- **What a farm run writes** (B9 S2, S3, S7): `FarmExtras.session_keys()` gives one key `farm` for `session.json` (class key, profile, farm file and its SHA-256, the rune and unattended settings, the measurement name, the kit values used). `ended()` calls `close_run`, then `FarmLog.close(StopReport(code, reason or "", detail))` (`end` is `None` only when no code is known), then stops the watches. With a `plan`, `out` may lie in `data/farm/measure/`, the summary carries `measurement`, and `solve_runes` counts as False, so a plan loads no rune models.
- **`stop.json` gets two optional keys**, written by `session.py` (B7 1): `detail`, the `StopReport.detail` whenever a report gives the end (also from `ready()`), and `stop`, counted from 1, with reason `unreached`.
- **Instead of the walker (measurements).** When `body()` gives a callable, the session runs it on route-run in the place of `walker.run()`, after the recorder and the time limit have started. When it returns by itself the run ends with exit 0 and the reason `plan_done`; a stop, a safety cause and an exception in it map as they do for the walker.
  The walker's release guard lives in `RouteWalker.run`, so `FarmExtras` brings its own for this case: after a stop it calls `InputLayer.release_all()` every 50 ms until the callable has returned.
- **Who starts the capture and who gives the rune solver its camera.** There is one camera and one capture thread per process (§2.4), and the two ways to start differ:

| | App | Command line, measurement tools |
|---|---|---|
| Holder `shared` | `SharedInfo` (`src/main.py`) | `runtime.SharedFrame` (`src/route/runtime.py`) |
| Capture thread | runs since the app started | started in step 4 of §3.1 |
| `make_farm_session(..., capture_running=...)` | `True`: the session gets no `start_capture`, and `make_farm_session` calls `RuneRunExtras.use_running_capture()` | `False`: the session gets `RuneRunExtras.start_capture`, which makes the camera and starts the thread; with `solve_runes = False` it gets `runtime.start_capture` |

  `use_running_capture()` (new, DES-B5) keeps the shared camera wrapper, `get_camera(0, 1, make=False)` (`src/vision/camera.py`), and starts nothing. Without it `RuneRunExtras.attach` raises, because its `_camera` is set only by `start_capture` today, and every farm start from the app would crash.
  Both holders need the fields `screen`, `screen_lock` and `screen_new` (DES-B1). In `SharedFrame` they carry no type, because `src.route` may not import `src.screen`; without them `HudWatch` would never see a picture in a run from the command line, and all unattended runs are such runs.
- **The class reaches the route graph through `RunSession`.** It takes a new optional argument `moves: MoveSet | None = None` beside the class key; `None` = the class's first row, which has the fewest moves. `_load_route` builds the graph with `params_for(moves)` (§4.11) in place of `MovementParams()`, so the app, the walk command line, the editor's preview, the simulator and the measuring tool all use one function.
- **A map the class cannot walk is refused** in step 2 of §3.1, in farm runs and plain walks, with exit 5 and the reason `no_way`: `check_legs` finds every leg of the rotation without a path, the last stop back to the first included, and the sentence names the class and the two stops, for example "Kanna cannot get from stop 3 at (81, 40) to stop 4 at (81, 12) on this map". Today such a run walks until the first such leg, stands still there for 20 s and ends with exit 10, `off_graph` and the line "character lost" (`_LostLegSink`).
  A leg has a path when the planner's `next_move` from the stop's own position to the next stop gives a decision, so the check and the run cannot disagree: the planner leaves out up and down links with no launch point (`planner._offered`), which `rg` still has.
- With no extras, and with `RuneRunExtras`, every run behaves as today apart from that refusal; the existing session tests pass unchanged.

### 4.11 Shared types and functions

**This section is the contract between the ten subsystem designs.** A design may add names of its own; it may not rename, move, retype or reinterpret one of these. If one does not work, the unit reports it and nobody changes it alone. "Owner" is the unit that designs and builds the name; everybody else only uses it.

**Rules for all of them.**
- Every dataclass is frozen, and its tuples and mappings are never changed after it was made. So an instance may go from one thread to another without a lock.
- *Units by name:* `_ns` = `time.perf_counter_ns()` stamps, `_s` seconds, `_ms` milliseconds. Fractions run from 0 to 1. EXP is in points.
- *Three pixel systems.* **Screen px:** the captured monitor, origin at its top left; every `Box` is (x1, y1, x2, y2) in it, x2 and y2 exclusive. **Game px:** offsets inside the 1366x768 game picture; only `Reach` uses them. **Minimap px:** map nodes, positions of the character and of runes; every `pos` is in it.
- `None` means "not known" and never "fine". The last column of the table says what a reader gets when a thing fails.

**Who owns, makes and reads what.**

| Name | Module | Owner | Made or run on | Used by, on | When it fails or is not known |
|---|---|---|---|---|---|
| `ScreenFrame`, `SharedInfo.screen`, `SharedFrame.screen` | `src/screen/types.py`; fields in `src/main.py` and `src/route/runtime.py` | B1 | capture | `HudWatch`, `PictureRecorder` | `screen` is `None` before the first picture and when the period is off |
| `Overlay`, `ExpReading`, `HudState` | `src/screen/types.py` | B1 | hud-watch | B2 and B5 on route-run; B6 on hud-watch and route-run; B9 from files | single fields are `None`; `HudWatch.latest()` is `None` before the first |
| `HudWatch`, `load_layout` | `src/screen/watch.py`, `layout.py` | B1 | started and stopped on route-run, runs on hud-watch | B2, B6; B5 through `RuneHooks` | `Failure` from `start` and `load_layout`; later `on_error` once, then the thread ends |
| `exp_gain` | `src/screen/exp.py` | B1 | any | B2, B9 | `None` |
| `PictureRecorder`, `load_pictures` | `src/screen/record.py` | B1 | game-recorder | B2 (runs it in every farm run), B6 (false alarms), B9 (M6, M7) | a write error is one log line and ends the recording, never the run |
| `Watcher`, `PresenceEvent` | `src/watch/` (on `p1d-detect`) | B6 for the new `beat` parameter | watch | B6 | `on_error` once, then the thread ends |
| `SideKind`, `UpKind`, `MoveNumber`, `SideMove`, `UpMove`, `MoveSet`, `moves_for`; B10's own names `unsourced`, `numbers_used` (for B6b's `not_measured`), `phases_for`, `numbers_from` (for B9) (B10 4) | `src/classes/moves.py`; one data file per class, `kanna_moves.py` | B10 | import time | `src/route`, the editor's preview, B3, B7, B9 | `MoveNumber.source` is `None`; `Failure` for a level below the first row or an unknown number name |
| `ClassData`, `CLASS_TABLE` | `src/classes/table.py` | B10 (B3 fills `kit`) | import time | everybody who needs a class | |
| `params_for`, `check_legs`, `NoPath`, `SideRule`, `SIDE_RULES` | `src/route/params.py`, `leg_check.py`, `side_rule.py` | B10 | route-run; Tk for the editor | `session.py`, the editor, the simulator, B8 | `Failure` naming the class's kind or number; an empty list = every leg has a path |
| `SkillKind`, `Role`, `Reach`, `KitSkill` | `src/classes/kit.py`; one data file per class, `kanna_kit.py` | B3 | import time | B2, B7, B8, B9 | unmeasured fields are `None` |
| `Profile`, `SkillSetting`, `new_profile`, `load_profile`, `save_profile` | `src/profile/profile.py` | B3 | route-run; Tk for the editor | B2, B5 (numbers), B6 (`focus`), B7 | `Failure` naming the file and the entry |
| `ActiveSkill`, `ActiveKit`, `kit_for` | `src/profile/active_kit.py` | B3 | route-run; Tk for the editor | B2, B7, B8 | `Failure` naming the skill and the key |
| `Key`, `key_from_name`, `key_name`, `BOARD_PNP`, `MoveKeys` | `src/input/protocol.py` | B4 | any | B2, B3, B5, B6; B7 through `src.profile` | `Failure` for an unknown name |
| `InputLayer.cast`, `.switch_window` | `src/input/input_layer.py` | B4 | route-run only | B2 (`cast`), B6 (`switch_window`, `tap`), B5 (`tap`, `sequence`), simulator | `Failure(InputError)`; `ABORTED` when the run ended meanwhile |
| `RunePolicy`, `RuneStep`, `FarmFacts`, and the definitions of `RuneView` and `VisitLimit` | `src/rune_solver/policy.py` | B5 | route-run | B2 | pure; unknown EXP counts as no EXP |
| `RuneView`, `VisitLimit`, `RuneHooks`, `RuneRunExtras.farm_hooks`, `.use_running_capture`, `.view`, `.visit`, `.walk_to_stop`, `.watch_fault` | `src/rune_solver/run.py` | B5 | route-run | B2; `RuneView` also B7 through `FarmStatus` | `TripResult.outcome` |
| `HookDid`, `BetweenMoves`, `LapStep` | `src/route/walker.py`, defined in §2.2 | B2 | route-run | B2 | |
| `StopReport`, new `RunExtras` members, `RunEvent.data` | `src/route/session.py`, defined in §4.10 | B2 | route-run | B6, B7 | |
| `FarmPlan`, `StopPlan`, `Problem`, `load_farm_file`, `save_farm_file`, `validate_farm`, `farm_notes` | `src/farm/plan.py` | B8 | route-run; Tk for the editor | B2, B6, B7 | `Failure` naming the file and the entry; `Problem` list |
| `StopCause`, `SafetyMonitor`, `WatchRules`, `unsure`, `may_press`, `restart_rule` | `src/farm/safety.py` | B6 | any | B2, and B5 through `RuneHooks` | see each |
| `refuse_start`, `StartParts`, `run_start_checks`, `close_run`, `FinalLook` | `src/farm/start.py` | B6 | route-run | B2 | `Failure`; `close_run` never raises |
| `NeedsLook`, `mark_running`, `read_needs_look`, `clear_after_person_looked`, `clear_after_agent_look` | `src/farm/needs_look.py` | B6 | route-run writes, Tk reads and clears; the agent's command clears too | B2, B7 | a damaged file counts as present |
| `HumanInputWatch`, `idle_seconds`, `FocusKeeper` | `src/farm/human_input.py`, `focus.py` | B6 | human-input; route-run | B2 (starts and stops them) | `Failure`; `idle_seconds` gives `None`, which counts as "not idle" |
| `Mode`, `FarmStatus`, `FarmExtras`, `FarmSettings`, `MeasureParts`, `FarmParts`, `make_farm_session` | `src/farm/status.py` (`Mode`, `FarmStatus`), `extras.py`, `session.py` | B2 | route-run; `make_farm_session` on Tk or the command line | B7, B9 | `Failure[str]` from `make_farm_session` |
| `CastRecord`, `DrinkRecord`, `RuneVisitRecord`, `HudRecord`, `SafetyRecord`, `MeasureRecord`, `RuneSeenRecord`, `HoldRecord`, `ReleaseRecord`, `RuneWatchRecord` | `src/farm/records.py` | B2 | route-run, and the reporting thread for `SafetyRecord` | B6, B9 (writes `MeasureRecord`) | |
| `FarmLog` | `src/farm/farm_log.py` | B9 | any thread (it has its own lock) | B2, B6 | `Failure[str]`; the run goes on, one log line |

**Screen (`src/screen/`, DES-B1).**

```python
Box = tuple[int, int, int, int]
@dataclass(frozen=True)
class ScreenFrame:
    bgr: np.ndarray                   # BGR, the whole captured monitor; nobody writes into it after it was published
    t_ns: int                         # the stamp Windows gave the picture
    minimap_box: Box | None           # where the minimap lies in bgr; None = not at its last place and not found (yet)
@dataclass(frozen=True)
class Overlay:
    box: Box
    first_seen_ns: int                # t_ns of the first picture that shows it; it is listed from the second one on, and a fade-in does not start it again (§4.1)
    kind: Literal["unknown", "death", "rune_panel", "known"]
    name: str                         # "known": the entry of the known-windows file; "unknown": "lie_detector" when its title was found, "whisper" for a whisper line (O20); else ""
@dataclass(frozen=True)
class ExpReading: level: int | None; points: int | None; fraction: float | None      # what exp_gain compares; made from a HudState or from a HudRecord
@dataclass(frozen=True)
class HudState:
    t_ns: int                         # t_ns of the ScreenFrame it was read from
    minimap_seen: bool                # the minimap was found in this picture
    hud_seen: bool                    # the bars are where the minimap (or its last known place) says they must be
    game_box: Box | None              # the game picture; the last known one while the minimap is covered; None = never found yet
    title_active: bool | None         # the title bar looks active (O4)
    hp: float | None; mp: float | None; exp: float | None
    level: int | None; exp_points: int | None           # only when number, percentage and bar agree (§4.1)
    dead: bool | None                 # HP 0 or the death window
    overlays: tuple[Overlay, ...]
    summons: Mapping[str, float | None]                 # KitSkill.id of a kit row with gauge = True → time left on it; empty in P1
    @property
    def anchor_ok(self) -> bool       # minimap_seen and hud_seen: the game is visible and uncovered
    @property
    def exp_reading(self) -> ExpReading
class HudWatch:
    def __init__(self, shared: object, layout: HudLayout, *, on_state: Callable[[HudState], None], beat: Callable[[], None], on_error: Callable[[str], None], windows: WindowFinder | None = None) -> None
    def start(self) -> Result[None, str]
    def stop(self) -> None                                              # may be called twice; wakes everybody who waits
    def step(self, frame: ScreenFrame) -> HudState                      # one picture, without the thread; tests and recorded pictures use the same path
    def latest(self) -> HudState | None                                 # any thread
    def wait_newer(self, after_ns: int, timeout_s: float) -> HudState | None    # the newest state, once there is one with t_ns > after_ns (a state in between can be skipped); None = none in time, or stopped. Any thread but hud-watch
    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None   # any thread; box = the model's panel box, screen px; matched as §4.1 says; holds from the next state on, for an overlay already listed too; replaces the call before
    def picture(self) -> np.ndarray | None                              # copy of the newest game picture with its title bar, the only cut that may go to disk; None = game_box unknown
def load_layout(path: Path) -> Result[HudLayout, str]
def exp_gain(before: ExpReading, after: ExpReading) -> int | None       # points gained. Same level: the difference, 0 when it is negative. One level up: rest of the old level + points on the new one. None: any other change of level, or a level or number not readable
class PictureRecorder:
    def __init__(self, hud: HudWatch, out: Path, log: Callable[[str], None]) -> None
    def start(self) -> Result[None, str]; def stop(self) -> None        # writes HudWatch.picture(), its t_ns and the minimap's place in it
def load_pictures(folder: Path) -> Iterator[ScreenFrame]                # in the order of time; bgr is the cut and minimap_box is in its coordinates, so HudWatch.step reads it like a live one
@dataclass(frozen=True)
class ExpectCall: t_ns: int; kind: Literal["rune_panel"]; box: Box; until_ns: int      # one HudWatch.expect call; box in the cut's px (B1a P5)
def load_expects(folder: Path) -> list[ExpectCall]      # by t_ns, from expects.jsonl of the recording; empty when there is no file
```

`PictureRecorder` also saves every `HudWatch.expect` call as a line of `expects.jsonl`, and whoever replays a recording gives `hud.expect` each loaded call with `t_ns` before a picture's stamp ahead of that picture's `step` (B1a §2.8): without them every rune panel is a false `unknown_window`.
`on_state` is called once per new picture. `beat` is called at least once per second, also while no picture comes. All three callbacks run on hud-watch, must return at once, and an exception in one of them is a failure of the watch. `SharedInfo` and `runtime.SharedFrame` get `screen: ScreenFrame | None` (without the type in `SharedFrame`, §4.10), `screen_lock` and `screen_new`, a `threading.Condition` on that lock;
only the capture thread writes them, through `LostTracker.publish_screen(frame: ScreenFrame) -> None`. Both holders also get `screen_period_s: float | None`, `None` = off (B1a P1): `SharedInfo` sets it to `SCREEN_PERIOD_S` of `src/screen/types.py`, `SharedFrame` starts with `None` because `src.route` may not import `src.screen`, and `make_farm_session` and `record_game` set it before the capture starts. The new parameter of `Watcher` is `beat: Callable[[], None] | None = None`, with the same promise.
`Watcher.on_error` gives `(reason, stopped)`. `FarmExtras` passes it on to `WatchRules.on_watch_error("watch", reason)` only when `stopped` is True; with False the watch goes on, so that is one log line and no `WATCH_DEAD`. `RunSession` on `p1d-detect` has a `make_watcher` of its own, started after the countdown: `make_farm_session` passes none, and the `Watcher` of `FarmExtras` is the only one in a farm run.

**Classes and their moves (`src/classes/`, `src/route/`), DES-B10.** What the kinds mean and what is built now is in §4.12.

```python
class SideKind(StrEnum): NONE = "none"; TELEPORT = "teleport"; AIR_JUMP = "air_jump"
class UpKind(StrEnum): NONE = "none"; TELEPORT = "teleport"; UP_JUMP = "up_jump"
UpTrigger = Literal["jump_up_jump", "jump_up_up", "own_key", "jump_up_key", "up_jump_ground"]      # R3a §3a, a to e
@dataclass(frozen=True)
class MoveNumber: value: float; source: str | None      # source: a decision or measurement id; None = a safe start value that nobody has measured or ruled
@dataclass(frozen=True)
class SideMove:
    kind: SideKind
    usual_px: MoveNumber; shortest_px: MoveNumber; longest_px: MoveNumber      # length of one move on level ground, minimap px
    time_s: MoveNumber
    land_dy_px: MoveNumber                  # largest height difference at which it still lands on the next platform
    rise_px: MoveNumber | None = None       # AIR_JUMP: height of the arc, which must be free above her
    presses: Literal[1, 2] = 1; second_press: Literal["jump", "arrow"] = "jump"      # AIR_JUMP: presses in the air, and what is pressed
@dataclass(frozen=True)
class UpMove: kind: UpKind; reach_px: MoveNumber; time_s: MoveNumber; trigger: UpTrigger | None = None      # trigger only for UP_JUMP
@dataclass(frozen=True)
class MoveSet:                              # what a class can do from one level on
    from_level: int
    side: SideMove; up: UpMove
    down_teleport_px: MoveNumber            # 0 = it goes down only by a drop
    walk_px_per_s: MoveNumber
    game_settings: tuple[str, ...] = ()     # sentences for the user: skill commands to lock once in the game (R3a §3c)
@dataclass(frozen=True)
class ClassData:
    key: str; name: str                     # "kanna", "Kanna"; the name is what every sentence for the user shows
    character: type[CharacterClass]         # the class the controller takes today; of the first row of moves its horizontal reach = side.usual_px and its vertical reach = the larger of up.reach_px and down_teleport_px (a test, B10 3)
    moves: tuple[MoveSet, ...]              # by from_level
    kit: tuple[KitSkill, ...]
    mp: bool = True                         # False = no MP bar to refill: row 2 has no MP potion
    hp_is_cost: bool = False                # True = its attacks are paid with HP (Demon Avenger); needs its own potion rule, not built
CLASS_TABLE: Mapping[str, ClassData]        # the one list of classes: session, simulator, viewer, app picker, profile
def moves_for(data: ClassData, level: int | None, measured: Mapping[str, MoveNumber]) -> Result[MoveSet, str]      # the row for the level (None = the first), with this character's numbers in it; keys as "side.usual_px"

def params_for(moves: MoveSet) -> Result[MovementParams, str]      # Failure: a kind that is not built yet, or numbers that do not fit together (MovementParams.validate); it names no class ("Helix cannot do an air jump yet"), the caller puts "Hero: " in front (B10 1)
@dataclass(frozen=True)
class NoPath: from_stop: int; to_stop: int; text: str              # stops from 0, in the order of the map CSV; text for the user counts from 1, as the app does
def check_legs(rg: RouteGraph, stops: Sequence[Node], class_name: str) -> list[NoPath]     # pure; ropes are never a way (H91). Asks planner.next_move from each stop's position, not rg (§4.10)
class SideRule(Protocol):                   # everything that depends on how a side move flies; one implementation per SideKind, in SIDE_RULES
    def landing(self, rg: RouteGraph, platform: int, px: int, sign: int) -> tuple[int, int] | None      # (x, platform); None = no safe move from here, so the caller walks
    def launch(self, rg: RouteGraph, u: Node, v: Node) -> int | None
    def cost_s(self, dx_px: float, reach_h: int, params: MovementParams, *, to_end: bool) -> float     # the arguments of today's horizontal_cost_s; reach_h = length of one side move, which params with their defaults do not hold
    def links(self, rg: RouteGraph, typed: Sequence[tuple[Node, Node, EdgeKind]]) -> list[tuple[Node, Node]]     # side links that the map's own links do not have, in the order found
        # called before pricing: rg has terrain, params and the split ends so far, its graph has no edges yet; typed = the map's own links with their kinds. build() adds both ends of every link to the split ends
```

**Kit (`src/classes/`) and profile (`src/profile/`), DES-B3.**

```python
class SkillKind(Enum): ATTACK; KEEP_UP; HOLD; TOGGLE; SEQUENCE        # §4.3
class Role(Enum): FILLER; AREA; SETUP; BUFF; BURST                      # one FILLER per kit and level: the attack for "nothing better is ready"
@dataclass(frozen=True)
class Reach: ahead_px: int; behind_px: int; up_px: int; down_px: int   # game px from the character's point (the position the walker uses: 3 minimap px below the middle of the dot); "ahead" is the side she faces
@dataclass(frozen=True)
class KitSkill:                             # due again after cooldown_s (ATTACK) or max(cooldown_s, duration_s) (KEEP_UP) from done_ns; a `needs` target
                                            # counts as active for its duration_s (B3 2; B2 and B9 both compute it)
    id: str; name: str; kind: SkillKind     # id: snake_case, never changed later, because profiles, farm files and logs use it
    role: Role; order: int                  # order: who goes first in rows 4 and 5, lowest first; a profile may change it
    from_level: int                         # first character level that can have it
    until_level: int | None                 # last level that uses it, when a later version replaces it
    cooldown_s: float; duration_s: float | None         # duration None = it has none (an attack)
    lock_ms: int | None                     # time she cannot act after the key; None = not measured (O6)
    reach: Reach | None                     # None = not measured (O5)
    source: str                             # note and section, or measurement id
    # from here on the defaults describe an ordinary tap, so a row names only what is special (R3b §2)
    needs: tuple[str, ...] = ()             # ids that must be active: a summon that is out, a toggle that is on
    arrow: Literal["none", "up", "down", "side"] = "none"; arrow_timing: Literal["held", "after"] = "held"      # Kanna's Order skills: "down", held, so the summon strikes at her
    presses: int = 1; second_press_s: tuple[float, float] | None = None      # at least and at most that long after the first; a second press never happens by accident
    lives: Literal["self", "follows", "placed"] = "self"; max_active: int = 1      # KEEP_UP
    gauge: bool = False                     # the HUD shows its time left (HudState.summons)
    before_rune: bool = False               # cast just before a rune visit (§3.3)
    hold_s: float | None = None; moves_while_held: bool = False      # HOLD
    steps: tuple[str, ...] = (); step_wait_ms: int = 0               # SEQUENCE: ids in order
    charges: int = 1; charge_refill_s: float | None = None; cooldown_group: str | None = None
    ground: Literal["stand", "any", "air"] = "stand"; moves_character: bool = False

@dataclass(frozen=True)
class SkillSetting: on: bool = True; order: int | None = None; cooldown_s: float | None = None; duration_s: float | None = None      # None = the kit's value
@dataclass(frozen=True)
class Profile:
    name: str; class_key: str               # class_key: a key of CLASS_TABLE ("kanna"); load_profile refuses any other
    level: int                              # the level whose kit is used; it may be lower than hers, never higher (B3 1)
    keys: Mapping[str, Key]                 # KitSkill.id → key
    move_keys: MoveKeys; interact_key: Key  # load_profile refuses a missing key of a move the class has, and a key for one it has not
    pickup_key: Key | None                  # must be set when loot = "key"
    skills: Mapping[str, SkillSetting]      # by KitSkill.id; empty = the kit's values, all on
    move_numbers: Mapping[str, MoveNumber]  # measured for this character, "side.usual_px" → value and measurement id; empty = the class's values
    rune: Mapping[str, float]               # field names of RunePolicy that differ from its defaults; empty = none
    hp_key: Key | None; mp_key: Key | None  # None = Helix does not drink, a pet does; the log says so at the start
    hp_low: float = 0.50; mp_low: float = 0.20; hp_before_rune: float = 0.80
    loot: Literal["pet", "key"] = "pet"; focus: Literal["auto", "manual"] = "auto"
    minutes: float | None = None            # time limit; FarmSettings.minutes wins
    solve_runes: bool = True                # False = no rune icon, models, watch or visits
def new_profile(class_key: str, name: str, level: int) -> Result[Profile, str]      # pure; for the editor: skills of the level, no keys, so it cannot start yet
def load_profile(path: Path) -> Result[Profile, str]; def save_profile(profile: Profile, path: Path) -> Result[None, str]
@dataclass(frozen=True)
class ActiveSkill:
    skill: KitSkill; key: Key
    lock_ms: int                            # the measured value, else the default, which the log names
    order: int; cooldown_s: float; duration_s: float | None         # the profile's settings applied: read these, not the ones in skill
@dataclass(frozen=True)
class ActiveKit:
    level: int; skills: tuple[ActiveSkill, ...]         # kit order; only skills with a key that are switched on
    left_out: tuple[str, ...]               # one line per other skill of her level
    def by_id(self, skill_id: str) -> ActiveSkill | None
def kit_for(kit: Sequence[KitSkill], profile: Profile) -> Result[ActiveKit, str]     # Failure: a key for a skill she cannot have, an unknown id, one key given twice, a kind or field in NOT_BUILT
```

A profile file holds key names, and `load_profile` turns them into `Key`. `src.profile` also offers `KEY_NAMES: tuple[str, ...]`, so the editor needs no import from `src.input`. A wrong name in `rune` is a `Failure` in `FarmExtras.prepare()`, which builds `RunePolicy(**profile.rune)`.

**Input (`src/input/`, DES-B4).**

```python
class Key(IntFlag): ...                     # LEFT, RIGHT, UP, DOWN, E, ALT, SPACE keep 1 to 64; from 128 on: the other letters A to Z, N0 to N9 (digits), F1 to F11, CTRL, SHIFT, TAB, ENTER, ESC and the rest of an ordinary keyboard (the 75 members of B4 §2.3: without F12, which ends the run, Windows, Menu, the lock keys, Print Screen, Pause, Backspace, the number pad and the right-hand modifiers; B4)
def key_from_name(name: str) -> Result[Key, str]        # "Q", "1", "CTRL"; a digit is written as the digit
def key_name(key: Key) -> str                           # the reverse, for one key
BOARD_PNP: tuple[int, int, int] = (1, 0x02E5, 0x0000)   # source, vendor and product the board reports (§4.4); the human-input watch finds the board by it or by SessionInfo.address
@dataclass(frozen=True)
class MoveKeys:                                         # which keys a class needs follows from its MoveSet; load_profile refuses a profile without one of them
    jump: Key = Key.ALT
    teleport: Key | None = Key.E                        # None = the class has no teleport
    up: Key | None = None                               # the key of an up jump that has one of its own, or of the skill in "jump_up_key"
class InputLayer:
    def __init__(self, link: Link, model: TimingModel, keys: MoveKeys = MoveKeys(), stopped: Callable[[], bool] | None = None) -> None
        # stopped: asked after the reaction wait, right before link.play; True = Failure(ABORTED) and nothing is sent (B2a P1). Farm runs pass the run's stop flag:
        # without it a key can go down up to 1.0 s after a stop, for up to 0.15 s
    def cast(self, key: Key, *, hold_with: Key | None = None, hold_ms: float | None = None, stimulus_ns: int | None = None) -> Result[ActionRecord, InputError]
        # one press of key; hold_with goes down before it and up after it (the skill's arrow, or an arrow to turn): an arrow or None, anything else is a Failure; a given hold_ms is kept exactly, hold_ms None = drawn from TimingModel (B4)
    def switch_window(self, n: int) -> Result[ActionRecord, InputError]      # Alt held, Tab n times, 1 <= n <= 7
```

Every method returns after the board has reported the end of the schedule, so `Success` means "all keys are up". The stamp to count from is `ActionRecord.report.done_ns`. `release_all` may be called from any thread. The simulator's `SimLink` takes two new optional arguments, `keys: MoveKeys = MoveKeys()` and `on_other: Callable[[tuple[Key, ...], int], None] | None = None`; the second gets the keys of every schedule that is no move, and the stamp of its end (B4 changes the file, B2's farm simulator uses it).

**Runes (`src/rune_solver/`, DES-B5).**

```python
@dataclass(frozen=True)
class VisitLimit: max_tries: int = 4; max_s: float = 120.0       # VisitLimit and RuneView are defined in src/rune_solver/policy.py and re-exported by run.py (B5b W1)
@dataclass(frozen=True)
class RuneView:                             # about the newest rune number only
    rune: int | None                        # the number under which this rune was first seen (RuneEntry.rune; a later watch number at the same place within 10 minutes is the
                                            # same rune; TripResult.rune out of visit is the same number); None = none seen in this run
    present: bool                           # seen now (the newest look that counts found its icon; a look while she may hide it does not count, §4.5) and at least twice at this place (B5b §2.2)
    first_seen_ns: int | None
    visits: int; tries: int                 # of this rune number; tries as C6 counts them
    last_visit_end_ns: int | None
    last_outcome: AttemptOutcome | None
@dataclass(frozen=True)
class FarmFacts:                            # filled by the engine
    now_ns: int
    laps_since_visit: int                   # laps finished since the last visit ended; without a visit: since the rune was seen
    farmed_s: float                         # seconds of farming since the last visit ended
    exp_came: bool                          # exp_gain was above 0 in those seconds; not readable = False
class RuneStep(Enum): FARM = "farm"; GO = "go"; END = "end"             # END: the engine reports RUNE_UNSOLVED
@dataclass(frozen=True)
class RunePolicy:                           # the numbers of §3.3; field names are the names a profile may use
    max_tries: int = 4; visit_s: float = 120.0; laps_between: int = 1
    rune_end_min: float = 20.0; quiet_s: float = 120.0; late_every_s: float = 300.0
    after_rune_wait_s: float = 7.0          # the wait at stop 1 after a solve (§3.3, point 9); 0 = carry on at once, without the walk
    def decide(self, view: RuneView, farm: FarmFacts) -> RuneStep       # pure
    def limit(self) -> VisitLimit
@dataclass(frozen=True)
class RuneHooks:                            # filled by FarmExtras; every call comes from route-run; defined in src/rune_solver/hooks.py, re-exported by run.py (B5a S1)
    interact_key: Key
    may_press: Callable[[int], bool]        # after_ns → True = the key may go out now (§4.5)
    panel_seen: Callable[[Box, int], None]  # box (the panel model's, screen px), until_ns; on the first box, and again when the box changes (overlap with the last one under 0.9; B5a S2), also of a WRONG_COUNT read
    idle: Callable[[bool], None]            # before_interact; the engine's rows 1 and 2 while the trip waits; returns early when the run ends
def farm_rune_extras(trips: Path, params: RuneParams = RuneParams()) -> RuneRunExtras      # in run.py: fills in the module's own seams; FarmParts.rune is called the same way, with trips alone (B2b S1)
class RuneRunExtras: ...                    # exists
    def farm_hooks(self, hooks: RuneHooks) -> None                      # once, before the first visit; without it everything is as today
    def use_running_capture(self) -> None                               # the app's case, before run(): keep the shared camera, start nothing (§4.10)
    def view(self) -> RuneView
    def visit(self, ev: BetweenLegs, limit: VisitLimit) -> TripResult   # blocks route-run; call it only while view().present
    def walk_to_stop(self, ev: BetweenLegs, pos: tuple[int, int]) -> AttemptOutcome | None      # after a solve: walks to the blue node at pos with the trip's walker. None = she is there; UNREACHED = farm on without the wait; else the run is ending, as after visit
    def watch_fault(self) -> str | None      # None, or a sentence once the rune watch has stopped working, the same for the rest of the run (B2b S14)
```

`src/rune_solver` writes the type of `Box` out, because it may not import `src.screen`. `TripResult` gets the new last field `tries: int = 0`, the tries of this visit as C6 counts them; `attempts` stays the number of rounds (B2a P5). `TripResult.outcome` tells the engine how to go on: `NO_ROUTE`, `LINK_DOWN`, `BAD_MINIMAP` and `STOPPED` mean that the run is ending and the engine returns at once; after every other value it farms on. `AttemptOutcome` gets two new values (B5a S3), `ARROWS_IGNORED = "arrow_input_ignored"` and `GUARDED = "guarded"`; the engine farms on after both.

**Farm maps (`src/farm/plan.py`, DES-B8).**

```python
@dataclass(frozen=True)
class StopPlan:
    index: int                              # place in the rotation, from 0, in the order of the map CSV
    pos: tuple[int, int]                    # must equal the blue node there
    attacks: int                            # attacks of row 5 at this stop, 0 = none
    face: Literal["left", "right"] | None   # turn there before the first attack; None = as she arrives
    place: tuple[str, ...]                  # KitSkill.ids that are cast only at this stop
    spawn_points: int                       # monsters' spawn points in reach; the stop with the most gets the extra attacks of the pace rule; when two are equal, the first in the order of the map CSV
    move_attack: float                      # 0 to 1: chance of an attack before each move on the way TO this stop
@dataclass(frozen=True)
class FarmPlan:
    map_csv: str; map_sha256: str; minimap_size: tuple[int, int]        # the map file this plan belongs to
    class_key: str                          # the class it was made for; another class's plan is a Failure
    stops: tuple[StopPlan, ...]             # one per blue node
    safe_spot: tuple[int, int] | None       # P2; a node of the map
    portals: tuple[tuple[int, int], ...]
    game_px_per_minimap_px: float | None    # M7; None = not measured, then reaches are not checked against positions
    def stop_for(self, lap: int, leg: int) -> StopPlan                  # the stop a leg walks TO: lap 0 → stop 0, else (leg + 1) % len(stops)
@dataclass(frozen=True)
class Problem: where: str; text: str        # "stop 3 at (81, 40)", and one sentence for the user; every problem blocks the start
def load_farm_file(path: Path, node_map: Mapping[Hashable, Node], class_key: str) -> Result[FarmPlan, str]      # also checks hash, index, pos, class_key and that the file's name and map_csv name the same map (H209); finds the CSV at path.parent / plan.map_csv, so a farm file lies in the CSV's folder (B8 2)
def save_farm_file(plan: FarmPlan, path: Path) -> Result[None, str]
def validate_farm(plan: FarmPlan, rg: RouteGraph, ropes: RopeZones, kit: ActiveKit) -> list[Problem]     # pure; an empty list = may run. The class name for check_legs is CLASS_TABLE[plan.class_key].name
def farm_notes(plan: FarmPlan, rg: RouteGraph, kit: ActiveKit) -> list[str]      # pure; lines to log after an empty validate_farm; FarmExtras.ready() logs them right after run_start_checks returned the plan (B8 1)
```

**Safety, start and end (`src/farm/safety.py`, `start.py`, `needs_look.py`, `human_input.py`, `focus.py`; DES-B6).**

```python
class StopCause(Enum): DIED; UNKNOWN_WINDOW; OTHER_PLAYER; HUMAN_INPUT; FOCUS_LOST; NO_FOCUS; NO_EXP; RUNE_UNSOLVED; SUPPLIES; HUD_UNREADABLE; WATCH_DEAD
    # .code: int and .reason: str, from the table in §4.6
class SafetyMonitor:
    def __init__(self, log: FarmLog, state_dir: Path = STATE_DIR) -> None
    def bind(self, stop: Callable[[str], None]) -> None         # make_farm_session, before run(): stop = RunSession.stop
    def report(self, cause: StopCause, detail: str) -> None     # any thread; once armed, the first call ends the run and later ones are only logged; before arm() it is only logged
    def arm(self) -> StopReport | None                          # step c of run_start_checks. A cause whose full time has passed and that still holds (a player who is there, an unknown window for 1.0 s) comes back and nothing starts; None = armed
    def first(self) -> StopReport | None
    def beat(self, watch: Literal["hud-watch", "watch", "human-input"]) -> None  # each watch at least once per second; also checks the other watches
    def check(self) -> None                                     # the engine, at every decision point: the same check from route-run
    def all_reported(self) -> bool                              # every watch has beaten at least once (§3.1, step 11c)
class WatchRules:                                               # between the leaf watches and the monitor (§4.6)
    def __init__(self, safety: SafetyMonitor) -> None
    def on_state(self, state: HudState) -> None                 # on hud-watch
    def on_presence(self, event: PresenceEvent) -> None         # on watch
    def on_watch_error(self, watch: str, text: str) -> None     # only for a watch that has ended
    def focus_pass(self, active: bool) -> None                  # any thread; which rules rest while Alt+Tab is tried: table in §5
HOLD_AFTER_S = 0.4; STATE_MAX_AGE_S = 2.0; GUARD_WAIT_S = 1.0; UNKNOWN_WINDOW_S = 1.0; FOCUS_LOST_S = 0.6      # [first values]
def unsure(state: HudState | None, now_ns: int, *, overlay_age_s: float = HOLD_AFTER_S) -> str | None
    # None = keys may go out; else the reason in words: no state or older than STATE_MAX_AGE_S, not anchor_ok, title_active is not True, hp is None, dead is not False, an "unknown" overlay with state.t_ns - first_seen_ns of at least overlay_age_s
def may_press(hud: HudWatch, after_ns: int, timeout_s: float = GUARD_WAIT_S, *, now_ns: Callable[[], int] = time.perf_counter_ns) -> bool   # now_ns: B2b passes the run's clock (B6a 4)     # §4.5: waits for two states in a row newer than after_ns; True when unsure of the second is None, with overlay_age_s = the time between the two
def restart_rule(code: int, reason: str | None, trigger_source: str | None, look: FinalLook | None) -> Literal["may_restart", "needs_look"]   # pure; look None = ready() was not called, so condition 1 of §4.6 decides alone

@dataclass(frozen=True)
class FinalLook: clear: bool; pictures: int; text: str; picture: Path | None     # pictures = fresh ones seen; text = what was in the way; defined in src/farm/run_end.py, re-exported by start.py (B6a 6)
STATE_DIR = <main checkout>/data/farm   # needs_look.json and stop_now (§4.6; B6a 2.5); another folder only in the simulator and in tests, through FarmParts.state_dir
def refuse_start(*, unattended: bool, looked_at: float | None, state_dir: Path = STATE_DIR, idle: Callable[[], float | None] = idle_seconds) -> Result[None, str]      # §3.1, step 3: needs-a-look file, 10 minutes idle, age of the agent's look (looked_at: time.time())
@dataclass(frozen=True)
class StartParts: run: RunParts; farm_file: Path; kit: ActiveKit; hud: HudWatch; safety: SafetyMonitor; focus: FocusKeeper; focus_mode: Literal["auto", "manual"]; class_key: str; moves: MoveSet; measuring: bool; unattended: bool; stopped: Callable[[], bool]; idle_seconds: Callable[[], float | None] = idle_seconds; needs_mp: bool = True
    # idle_seconds and needs_mp are filled by B2b (B6b 1). needs_mp = the profile has a key for an MP potion; False for a class without MP and when a pet drinks (B6b 2.4)
    # class_key and moves: the profile's class and the MoveSet the route graph was built with. measuring = make_farm_session got a plan; not_measured is then not asked
def run_start_checks(p: StartParts) -> Result[FarmPlan, StopReport]              # §3.1, step 11, a to e in that order; the first key goes out in e
def close_run(code: int, reason: str | None, trigger_source: str | None, *, detail: str, reached_ready: bool, hud: HudWatch | None, run_folder: Path, state_dir: Path = STATE_DIR, now_ns: Callable[[], int] = time.perf_counter_ns) -> FinalLook | None
    # called by FarmExtras.ended(): final look (None when reached_ready is False), restart_rule, needs-a-look file, sound. The caller stops the watches afterwards
    # detail = the sentence of the StopReport that FarmExtras gave for this end; "" when the session named the end by itself. It becomes NeedsLook.detail

@dataclass(frozen=True)
class NeedsLook:                                                # data/farm/needs_look.json
    state: Literal["running", "ended"]; run_folder: str; written_at: str         # UTC, ISO 8601
    code: int | None; reason: str | None; detail: str; look: str; picture: str | None
# mark_running, read_needs_look and both clear functions also take state_dir: Path = STATE_DIR as their last argument
def mark_running(run_folder: str) -> Result[None, str]          # §3.1, step 3; Failure = no start
def read_needs_look() -> NeedsLook | None                       # None = no file; a file that cannot be read comes back as state "running" with the error in detail
def clear_after_person_looked() -> Result[None, str]            # who may call it: §4.6, point 3
def clear_after_agent_look(cause: str, second: str | None) -> Result[None, str]   # §4.6, point 3; keeps the file, with both texts, as needs_look_cleared.json in the run folder

class HumanInputWatch:
    def __init__(self, safety: SafetyMonitor, *, log: Callable[[str, bool], None] | None = None) -> None
    def start(self) -> Result[None, str]; def stop(self) -> None
    def board_events(self) -> int                             # what the watch has heard from the board; step e of §3.1 ends with watch_dead when it did not hear the board's keys (B6b 7)
def idle_seconds() -> float | None                              # only before a run: the board's own keys reset it
class FocusKeeper:
    def __init__(self, layer: InputLayer, hud: HudWatch, rules: WatchRules, positions: PositionSource, stopped: Callable[[], bool], *, board_events: Callable[[], int], clock: Clock | None = None, log: Callable[[str, bool], None] | None = None) -> None
        # board_events = HumanInputWatch.board_events (B6b 7), clock = RunParts.clock, log = RunParts.log (B6b 2): no sentence for the user carries a board error name or a Windows error number (H151)
    def bring_to_front(self, mode: Literal["auto", "manual"]) -> Result[None, str]      # §5: one pass, at most 7 tries or 20 s; "manual" = no Alt+Tab, only the two checks and the proof
```

**Engine, session and records (`src/farm/`, DES-B2; `FarmLog`: DES-B9).**

```python
class Mode(Enum): FARM = "farm"; RUNE = "rune"        # Mode and FarmStatus are defined in src/farm/status.py; extras.py and session.py re-export them (B2a P2: else engine.py and extras.py import each other)
@dataclass(frozen=True)
class FarmStatus:                                               # a snapshot for the status line, made on route-run
    t_ns: int; mode: Mode; lap: int
    hp: float | None; mp: float | None; level: int | None
    exp_gained: int | None; exp_per_hour: float | None          # the yardstick of §4.9 so far
    casts: int; drinks: int; runes_solved: int; rune: RuneView
@dataclass(frozen=True)
class FarmSettings:
    profile: Path; map_csv: Path; farm_file: Path; out: Path
    laps: int | None; minutes: float | None; countdown_s: float; seed: int | None
    unattended: bool                                            # which start counts as unattended: §4.6, point 2
    looked_at: float | None                                     # time.time() of the agent's look at both monitors; needed when unattended
    count_party: bool = True                                    # handed to Watcher like RunSettings.count_party (H124, B7 2)
    focus: Literal["auto", "manual"] | None = None              # last field; None = the profile's; `--watched` gives "manual"
@dataclass(frozen=True)
class MeasureParts:                                             # what a measurement tool gets instead of the rotation
    run: RunParts                                               # layer, positions, clock, map, log (src/route/session.py)
    kit: ActiveKit; hud: HudWatch; log: FarmLog
    before_key: Callable[[], bool]                              # call it before every key: rows 0 to 2 of §3.2, so it waits while unsure() gives a reason and drinks when due; False = the run is ending, return at once
    link_failed: Callable[[str], None]                          # last field: the board refused three keys in a row or the link is gone; ends the run with 1, link_down; then return at once (B9 S10)
@dataclass(frozen=True)
class FarmParts:                                                # for the simulator and tests only; None = the real one. Each field is called with the arguments of the class it stands for
    hud: Callable[..., HudWatch] | None = None; players: Callable[..., Watcher] | None = None
    human: Callable[..., HumanInputWatch] | None = None; focus: Callable[..., FocusKeeper] | None = None
    rune: Callable[..., RuneRunExtras] | None = None; idle_seconds: Callable[[], float | None] | None = None
    state_dir: Path | None = None                               # must be set in the simulator and in tests: a simulated run that ends well would otherwise remove the real needs-a-look file
def make_farm_session(settings: FarmSettings, shared: FrameHolder, *, capture_running: bool, on_event: Callable[[RunEvent], None], log: Callable[[str, bool], None],
                      plan: Callable[[MeasureParts], None] | None = None, measurement: str | None = None, parts: FarmParts = FarmParts(), **session_args) -> Result[RunSession, str]
    # capture_running: True in the app and in the simulator (its pictures come from the simulator, its rune object from parts.rune), False on the command line; who then starts the capture and gives the rune solver its camera: §4.10
    # plan: a measurement. It runs on route-run after ready() in place of walker.run() (RunExtras.body); when it returns, the run ends with exit 0, plan_done
    # session_args go to RunSession unchanged: the app passes may_walk (H64) and sigint (as the command line does), the simulator make_link, make_clock, make_stop,
    # make_positions, wait_first_frame, sleep and use_stimulus; RunSession gets gate_sends and use_stimulus (B2b S6). start_capture is not among them
    # measurement: its name ("M6"), given together with plan, because session.json is written before the plan's first record (B2b S8)
    # builds FarmExtras, then the session with it, then calls SafetyMonitor.bind(stop=session.stop). Presses nothing; run() starts the run
class FarmExtras: ...                                           # implements RunExtras (§4.10); holds the RuneRunExtras; made only by make_farm_session

# records: every one begins with t_ns: int, lap: int, leg: int, pos: tuple[int, int] | None
# CastRecord and DrinkRecord: t_ns = the moment the engine decided (the now of its look), before the reaction wait (B9 S4)
# SafetyRecord: t_ns = now_ns() taken first in SafetyMonitor's _event, before its lock and before the stop (B9 S12)
class CastRecord:      skill: str; key: str; why: Literal["attack", "move_attack", "keep_up", "place"]; done_ns: int | None; error: str | None       # done_ns None when the send failed
class DrinkRecord:     what: Literal["hp", "mp"]; before: float; done_ns: int | None; error: str | None
class RuneVisitRecord: rune: int; first_seen_ns: int; end_ns: int; rounds: int; tries: int; outcome: str            # t_ns = the visit's start; outcome = AttemptOutcome.value
class HudRecord:       hp: float | None; mp: float | None; exp: float | None; level: int | None; exp_points: int | None      # at a change of 5 %, at a new level, when a field becomes None or readable again, and 1 s after the last one (B9 S1), so the yardstick can be computed from the file
class SafetyRecord:    cause: str; detail: str; first: bool     # lap, leg = -1 when it comes from a watch
class MeasureRecord:   measurement: str; step: int; action: str; done_ns: int | None; error: str | None; data: Mapping[str, float | str]     # one per key or wait of a plan; measurement = "M5"; lap = 0, leg = 0
class RuneSeenRecord:  rune: int; first_seen_ns: int        # once per rune number, when the engine first sees it in the view; t_ns = that look (B9 S8)
class HoldRecord:      reason: str; end_ns: int             # row 1 held; t_ns = its start, written when it ends; reason = the text of unsure() that started it (B9 S9)
class ReleaseRecord:   source: str; trigger_ns: int; done_ns: int; after_ms: float     # once per run, after the keys are up: t_ns = done_ns, lap = leg = -1, pos = None; source = the trigger's;
                       # no confirmed release = no record, and that end does not count for the gate (B6b 10, B9 S11)
class RuneWatchRecord: reason: str                          # the rune watch stopped working or never started; from t_ns on nobody looks for runes; at most once per run; lap = leg = -1, pos = None; written by FarmExtras (B2b S13)
FarmRecord = (CastRecord | DrinkRecord | RuneVisitRecord | HudRecord | SafetyRecord | MeasureRecord
              | RuneSeenRecord | HoldRecord | ReleaseRecord | RuneWatchRecord)
class FarmLog:                                                  # farm.jsonl: one line per record, with "kind" = the class name without "Record", in lower case
    def open(self, out: Path) -> Result[None, str]; def write(self, record: FarmRecord) -> Result[None, str]
    def close(self, end: StopReport | None) -> Result[None, str]                # writes farm_summary.json; the app reads from it: exp_gained, exp_per_hour, minutes, laps, runes_solved, code, reason
```

**Names that belong to one unit.** `HudLayout`'s fields and the known-windows file (B1); `Action`, `Where`, `FarmRules`, `CooldownBook`, `choose` (B2); the key-code table (B4); everything inside a rune trip (B5). Other units do not use them.

### 4.12 Every class: kinds of movement, numbers, and what is built now (H198)

**The rule.** A class is one entry of `CLASS_TABLE`: its moves, its kit and three facts. Outside the class's own data files nothing names a class or one of its skills, and nothing assumes a kind of move. The user picks a class, a profile holds his keys and choices for it (§4.7), and one main flow (§3) runs by both. Only Kanna's entry is filled in, built and tested in this run.
Three places keep Kanna because recorded results rest on them: the simulator's default class, test data and recordings, and the attributes 19 and 23 of the class `Kanna`.

**Kinds of movement.** 54 classes need these (R3a §3). A kind that is not built is refused at the start by `params_for` ("Hero: Helix cannot do an air jump yet": `params_for` names no class, the caller puts it in front, B10 1); it is never replaced by a similar move.

| Part | Kind | What the planner relies on | Who (R3a) | In this run |
|---|---|---|---|---|
| side | `none` | only walks | any class before its first movement skill | built: small |
| side | `teleport` | a fixed length, or a stop at the platform's end; no arc | 10 classes | built: today's rule |
| side | `air_jump` | an arc with a spread of lengths that does not stop at an end and needs free height | 44 classes | data format only |
| up | `none` | no upward links | low levels | built: small |
| up | `teleport` | straight up to a platform within reach | teleport classes | built: today's rule |
| up | `up_jump` | straight up; a jump that is too short comes down where it began. Five ways to press it (`UpTrigger`) | 53 classes stated, most teleport classes too | data format only |
| down | teleport | within `down_teleport_px`, when that is above 0 (H87) | teleport classes | built: today's rule |
| down | drop | Down + Jump where the map says `can_fall` | all | exists |

Routes never use the map's ropes, for any class (H91; ruling R3c-D1). Rope Lift, a 5th job skill that pulls a character to the platform above, needs no rope of the map; it is left out until a class needs it. For a class without a teleport `rope_blink_tries` is 0, so it leaves a rope by `jump_off` alone and never by its up jump. `rope_blink_tries` is also 0 for a class that teleports up but not down (B10 2).

**One number is split into four.** `max_horizontal_traversal_dist` decides today how long a hop is, but also which nodes are one floor. With a reach of 15 in its place the same map has 10 platforms instead of 4 and 3 of 7 legs have no path (R3c, run).

| Question | Today | From DES-B10 on | Kanna |
|---|---|---|---|
| Which neighbours are one floor (`terrain._walk_links`), how far left and right `PathGraph` links, how far past an end still counts as on it (`locate._beyond_end`) | side reach | `WALK_LINK_PX` in `src/controller/map_format.py`, **the same for every class**, because it says how maps are drawn | 19 |
| How far one side move goes | side reach | `side.usual_px`, `shortest_px`, `longest_px` | 19, 18, 19 |
| How far up | vertical reach | `up.reach_px` | 23 |
| How far down without a drop | vertical reach | `down_teleport_px` | 23 |

`MovementParams` carries the new numbers and the two kinds as new fields whose default means "as before the split", so old step logs load and give the same graph. Links over gaps longer than 19 px come from `SideRule.links`.

**Where a number comes from.** The class data holds a value for every number; the profile's `move_numbers` replace it with what was measured for this character, because speed and jump depend on gear. Only `source` tells a measured number from a start value.
- *Safe start values* [first values]. "Safe" means that a wrong value costs time or a refused route, never a fall. Teleport: the published length divided by 16 and rounded down (R3a §2a; 16 game units per minimap px is an inference). Walking: 7.8 px/s, the speed without any bonus. Up jump: 8 px; if it is too short in truth she comes down where she stood. Air jump: usual 20, shortest 8, longest 60, so she jumps only with 60 px of free floor ahead.
- *A gap is never crossed on a start value.* With `source` `None`, `launch` and `links` offer nothing.
- *An unattended farm run is refused* (step a of `ready()`, §3.1, exit 5, `not_measured`; owner DES-B6, with the list of unsourced numbers from `MoveSet`) while a number that its route uses has no source; the sentence names the number and the measuring command. Supervised walks and measurement runs (`StartParts.measuring`, also unattended) may use start values. Every number of Kanna has a source (H3, H37, H81, H103, H112, and for the 0.55 s of a teleport the estimate in `params.py`), so nothing changes for her.

**Places where the kind decides** (R3c §1.3 to §1.7). All others work from the graph and stay as they are, the walker's loop among them.
1. `RouteGraph.side_landing`, `gap_launch`, `horizontal_cost_s` and `_teleport_links` hand over to the class's `SideRule`. `TeleportRule` is today's code, moved without a change; the names and the attribute `teleport_links` stay, because tests and the editor read them. A `None` landing makes `planner._run` walk. Its branch for `platform is None`, which takes the full reach without asking the rule, walks for every kind but `TELEPORT`; the same branch in the preview (`route_preview._landing_horizontal`) is reached only for a side move the planner chose, so it needs no change.
2. `plan_move` takes the kind of its UP and GAP moves from the params; `down_options` takes `down_teleport_px`. `MoveKind` only ever gains values, because step logs store them.
3. `rope_move` and `Approach.leave_rope`: see ropes above.
4. The preview asks the landing function for every kind but `WALK`; the viewer shows a kind it does not know by its own name and not as "drop".
5. The simulator's report asks for one use of each move the class has and the map needs, where today it always asks for a teleport down. The editor's preview says for which class it was drawn.

**Not built until a class in use needs it.** Each has its place, so none changes the walker's loop, the engine or a shared name:
- `AirJumpRule` in `SIDE_RULES`. It jumps only when every landing from `shortest_px` to `longest_px` lies on the one wanted platform and `rise_px` is free above; otherwise it answers `None`. It treats every last node of a platform as an end, marked or not.
- `MoveKind.AIR_JUMP` and `UP_JUMP` with their branches in `moves.execute`; `InputLayer.air_jump` and `up_jump`, with the time between the presses as a new drawn interval in `TimingModel`; decoding in `SimLink`; the arcs in `SimWorld`, written apart from the planner's rule.
- A longer shortest settle after an up jump: at its top she hardly moves, and two equal reads would count as "standing" (R3c §1.5, inference).
- A rune's node takes `can_fall` from its neighbours, so a class without a teleport down can leave a platform with no other node (R3c §1.8).
- Gliding, dashes, free flight, walking off an edge on purpose, a reach that changes during a run (R3a §3b, §5).

**How each build unit of DES-B10 proves that Kanna stays the same.** Every unit runs all five; no pinned value may be edited.

| Proof | What it shows |
|---|---|
| `python tools/check.py --full` passes with no expected value edited; among its tests are the digests of `tests/route/test_walker_trace.py`, `test_sim_steps`, `test_sim_rope`, `test_preview_sim` and `test_path_graph_characterization` | the same reads, plans, keys, moves and links, step by step |
| Both simulator commands of the root `CLAUDE.md` print the same lines (348 moves and 257.8572 s; 351 moves and 262.2129 s) | the same laps, and the same number and order of random draws: a new branch draws nothing on her path |
| A dump of every map in `maps/` and the test fixtures, made before and after the unit: platforms, links with kind and cost, first move of every leg, and the planner's decision from every x of every platform to every stop | the same graph also on maps without a pinned test. Maps that `check_legs` refuses are listed for Hong |
| A saved run's `steps.jsonl` replays with the same routes in `route_view` | old logs still load |
| A made-up class in the tests with side `none`, up `none`, down 0 walks a flat map in the simulator, and one with reach 15 keeps the 4 platforms | the seams carry another class |

**Worked example on paper: a Hero, who jumps in the air.** The skills are from R3a §2b and R3b §1; every length, time and place here is **invented** for the example.

*His data.* `side` = air_jump, usual 30, shortest 26, longest 34, time 0.9 s, rise 6, one press in the air with the jump key (War Leap). `up` = up_jump, reach 14, trigger `jump_up_jump`. `down_teleport_px` 0, walking 10 px/s. Profile: `MoveKeys(jump=ALT, teleport=None)`. Kit: Raging Blow (attack, filler, in front), Rising Rage (attack, area, 10 s), Burning Soul Blade (keep-up, held arrow Down so that it stays in place). `mp` True.

*The map.* Floor A at y 60 from x 20 to 90 with stop 1 at (25, 60), stop 2 at (85, 60) and an orange node at (80, 60); platform B at y 48 from x 60 to 100 with stop 3 at (80, 48), `can_fall`.

| Leg | She stands at | What the planner asks | Move |
|---|---|---|---|
| 1 to 2 | 25 | landings 51 to 59, all on A; one jump and a short walk beat walking 60 px | air jump right, lands at 55 |
| | 55 | landings 81 to 89, floor ends at 90: all on A | air jump right, lands at 87, which is at the stop. From 58 the landings would be 84 to 92, past the end: `None`, so he walks 27 px |
| 2 to 3 | 87 | UP link of 12 px, within 14; start from x 80 | walk 7 px left, then up jump. If it is too short he is back at (80, 60) and the walker plans again |
| 3 to 1 | 80 on B | `down_options`: no teleport, `can_fall` | drop to (80, 60) |
| | 80 on A | landings 46 to 54: all on A | air jump left, lands at 50 |
| | 50 | landings 16 to 24, floor begins at 20: `None` | walk 25 px |

*The lap.* At each stop the engine asks `choose` as for Kanna: Burning Soul Blade when it is due (row 4), then up to `StopPlan.attacks` times Rising Rage when it is ready, else Raging Blow, after a turn to `face` (row 5). It reads fields only. Between moves the same hook drinks and attacks.

*A rune at (40, 60)* while he stands at stop 2: the trip builds its graph from the same `rg`, so it uses the same rule: from 85 the landings 51 to 59 are on A, then he walks 15 px. Interact key, reading, arrows and step away are the same for every class. After the solve: walk to stop 1, 7 s, new lap. A rune on a platform he cannot reach ends the run with exit 14 (H157), as for Kanna.

*What has to be written for him:* his two data files, one line in `CLASS_TABLE`, a profile, and once for all 44 air-jump classes the first two points of "Not built". Nothing in `src/farm/`, `walker.py` or `src/rune_solver/` changes.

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

**Conditions before the first Alt+Tab.** Condition 1 holds for every start. Conditions 2 to 5 are for unattended starts; an attended start does not ask for them. If one that applies does not hold, no key goes out and the run does not start.
1. The watch for a person, F12, the unknown-window, death and other-player rules are on, and each watch has reported (§3.1, step 11c). This keeps H169, which allows keys only while a person at the PC would end the run. The last picture before the first Alt+Tab passes step b of §3.1 (uncovered, alive, no unknown window). Which rules rest during the pass is below.
2. The PC has been idle for 10 minutes, measured right before the first key (step 11d).
3. The agent has looked at both monitors in the last minutes (§3.1).
4. M1 has passed on this PC, and M2 has shown that an active and an inactive title bar of the game differ.
5. The probe `link_loss_hold` has passed.

The files have five parts (B6b 1.3), and `write_proof` takes the part and has no default folder and no default for `made_with` (B6b 6). In code, `refuse_start` refuses an unattended start without `m1.json`, `m2.json` and `link_loss.json` in `STATE_DIR` (B6b 1.3, 2.3; a proof of the parts `title` or `person` made with other code counts as missing).

**Two checks by picture.**
- *Check 1, uncovered:* the minimap is found and the HUD anchor (§4.1) fits: HP, MP and EXP bars are where they belong. This says nothing about the focus: the game can lie open on the second monitor while a window on the first has the keyboard.
- *Check 2, active look:* the game's title bar has the look of an active window (`HudState.title_active`). The title bar lies directly above the game picture (R1g §3). Windows highlights the title bar of the active window (Microsoft, "About Keyboard Input", quoted in ADJ267); that it shows on this game's title bar is open fact O4. A title bar that cannot be read (`None`) does not pass this check.

**The pass.**
1. **Look first, with no key.** If checks 1 and 2 already hold, no Alt+Tab is pressed and the proof below follows. This matters twice: Alt is the jump key, and Alt+Tab from the game takes the focus away from it.
2. Otherwise n = 1, 2, ... 7, each once: one Alt+Tab schedule, the board confirms that all keys are up, 0.5 s pause, then checks 1 and 2. When both hold, the resting rules come back and the proof follows. When not, the next n; no other key goes to that window.
3. The pass ends with `no_focus` after n = 7 or after 20 s in all, whichever comes first, and earlier at the first human input or at a cause whose rule is on during the pass (table below). There is no earlier end when tries change nothing, because the seven tries bound the pass (B6b 2.2).
4. **One pass only.** No second pass and no automatic retry. `no_focus` needs a look like every end that is not on the list in §4.6.

**Which rules rest during the pass.** The pass itself makes the game inactive and may bring a wrong window over it for more than 1.0 s, so the rules for that must not end it. `WatchRules.focus_pass(active)` is the switch, called by `FocusKeeper`:

| Rule | From `arm()` to the first Alt+Tab | From the first Alt+Tab, `focus_pass(True)`, until checks 1 and 2 hold | From then on, `focus_pass(False)`, before the first tap of the proof |
|---|---|---|---|
| `DIED`, `OTHER_PLAYER`, `HUMAN_INPUT`, `WATCH_DEAD`, F12, an agent's stop | on | on | on |
| `UNKNOWN_WINDOW` (overlay or covered), `HUD_UNREADABLE` | on | off | on; the times count from here |
| `FOCUS_LOST` | off: the title bar is inactive before the pass | off | on |

**With `focus = "manual"`** no Alt+Tab is sent: when checks 1 and 2 do not hold, the start ends with `no_focus`; when they hold, `focus_pass(False)` is called and the proof follows as in `auto`. `run_start_checks` hands the setting over as `bring_to_front(mode=p.focus_mode)`.

When no Alt+Tab was needed, only `focus_pass(False)` is called. A window that came up during the pass and still lies over the game when the rules come back ends the start as `unknown_window` after 1.0 s. No tap of the proof goes out while `unsure` (§4.11) gives a reason.

**The proof that the game obeys.** It must fail towards "not in front": a false "in front" sends farm keys into one of Hong's windows, where Space presses a marked button and 1 can answer an open question in a terminal; a false "not in front" costs one start.
1. She has stood still for 1 s.
2. Short taps alternate Right and Left, up to six, each `InputLayer.walk(key, 240 ms)`. Two in a row that both moved the dot the right way are the proof. Right comes first, because Alt with Left means "go back" in a browser. One movement is not enough, since a monster's knock-back also moves her.
3. When the first two taps both did nothing while checks 1 and 2 hold, she may hang on a rope: tap Down, and only if that moved her, Up. A failed rope test is not the end; the taps go on. If she still does not obey after the six, the pass ends with `no_focus`. It does not go on to the next window, because that would take the focus away from the game.
4. Each tap is a schedule of its own, sent only after the board has confirmed that all keys are up.

**Keys allowed before the proof is complete: Alt, Tab and short arrow taps, nothing else.** Enter, Space, Esc, letters, digits and Ctrl are never sent. So nothing in a wrong window can be confirmed, sent or closed. What each of these keys can do in each kind of window is the table in ADJ267, D4.
After the proof the first farm action is a walker move (§3.1), and Ctrl is never held while another letter goes out.

**During the run** `HudWatch` looks at both checks five times a second, and their rules are on from the start of the proof (C5, §8.2: this is a check of our own picture and asks Windows nothing).
- Check 2 fails while check 1 holds, for 0.6 s [first value]: the run ends with `focus_lost`. Something took the focus, and keys would go to it.
- Check 1 fails for 1.0 s: the run ends with `unknown_window`, because something covers the game (§4.6).
P1 never tries to take the focus back in the middle of a run.

**If M2 finds no visible difference** between active and inactive, check 2 is not silently dropped. Without it every window tried would get arrow taps, and a lost focus would be seen only after about two moves. D4 then goes back to the orchestrator for a new ruling, and no unattended run happens before it.

**What stays true for Hong.** After an unattended start his windows are in another order than he left them, and minimised ones may be open. No data is touched. Undo of the whole method: `focus = "manual"`.

**Our own windows** must not take the focus either: the rule that the app opens no window during a run stays (root `CLAUDE.md`, safety rules).

## 6. In-game measurement plan

**Safe conduct for every in-game step** (H169, and R1d §5 for caution). Before: PC idle for 10 minutes, no human input since, game on the second monitor, board answering, both monitors looked at (§3.1), the PC's display and sleep time-outs at "never" (so today, DES-A-R M-9; a locked screen gives no picture). During: all of §4.6 armed, keys only through the board, a time limit on each
session (3 minutes at first), the game picture recorded. End at the first human input. After an end that needs a look (§4.6) no further session starts before the end has been cleared (§4.6, point 3). After: write down what was seen, whatever the result. Nothing that inspects processes or windows runs while the game is open. A missing ban the next day proves nothing (R1d §5).
Everything marked "closed" needs no game and runs first, under H15 and H66.

**This waits for Hong's word.** Flashing the board, M1, the first part of M2 and M4 may run only while MapleStory is closed, and an agent may rely on that only when Hong has said so in the same session (H15, H66). No design works around it: not by judging from the picture that the game is closed, and not by running these steps with the game open.
The wording of the request is in ADJ267 ("The one request to Hong"). Until he answers, work that needs no board goes on: the screen readers on saved pictures, the farm engine with the simulator, the firmware's own tests on the PC.

| Id | Fact to measure | How | Game | Needed by |
|---|---|---|---|---|
| M1 | Alt+Tab: the order of the windows, where minimised ones stand, whether browser tabs are listed (Windows setting), the time one switch takes, every window reached in at most n tries. Raw input names the board; a mouse or key press by another device is told apart. The person's part needs about 30 s of Hong, in the same sitting as B4's new pairing: one mouse movement, one letter, one volume key, F12 (B6b) | Test windows and the board's keys into the harness sink | closed | P1 |
| M2 | First part: the pass and the proof of §5 work from start to end against a test window, and the reader tells an active from an inactive title bar there. Second part: the same difference on the game's own title bar (O4); does `anchor_ok` hold after the window moves; how often the title bar is misread on recorded pictures | First part with the board. Second part pictures only, then one full pass | first part closed, second part open | P1 |
| M3 | HP, MP and EXP bar edges and colours; what the bar looks like at 20 %, 50 % and when a number covers it; the printed EXP number, its percentage and the level are read right | Pictures while she takes damage and drinks, and over one level-up | open | P1 |
| M4 | Cost of the whole-monitor picture every 0.2 s: minimap pictures per second and key lateness with and without it; time of one search when the minimap is covered. This is the condition of D3 (§2.4) | Capture alone, then a `soak` with it running (H15) | closed | P1 |
| M5 | The numbers of the class's `MoveSet` (§4.12), in this run Kanna's: walking speed; teleport left, right, **up and down each for itself**; landing spread; what happens with no platform in reach, and on a rope. Up and down need it most: the published 400 units are about 25 minimap px at 16 units each (R3a §4, inference), Helix uses 23, two players report shorter vertical teleports since the February 2026 rebuild (R2b §4), and Hong's own figure has no recorded method (H3, H37). The sideways length was recorded in November 2026 (H103). A result other than 23 is a change of its own with new pinned results, not part of DES-B10 | `src/route/harness/measure_moves.py` with the phases of §4.9: as it is with a person at the PC, or its plan of moves run through `FarmExtras` when unattended (§4.6) | open | P1 |
| M6 | Lock time per skill | Cast, then the class's side move (a short walk if it has none) after a growing delay; the shortest delay at which the dot moves is the lock. Read from the live minimap positions, with the recorded pictures as the check (B9 S5); 10 repeats per skill | open | P1 filler, Oni, Evil's End; P2 rest |
| M7 | Reach of each attack in game px, and game px per minimap px | From pictures: where the effect and the damage numbers appear relative to her; the scale from one measured walk seen in both pictures | open | P1 rough, P2 exact |
| M8 | The interact key opens the rune panel; time to panel; time from the panel's first picture to the `panel_seen` call, which must stay below 0.7 s [first value] because the run ends at 1.0 s; the model's panel box against the drawn window (§4.1); panel place; look of success and failure; `rune_dy_px`, `reach_px` | M8a: the supervised rune run after B5a U7a; M8b: runes in the farm run after B5b V5 (B5a, M8). The first real runes, everything saved (the attempt log exists). Known before: four arrows in one row, 10 s, a block of about 3 s after a wrong answer (R2a §1, §2) | open | P1 |
| M9 | A potion's effect and its shortest repeat; does a pet drink or loot already | Pictures during M3 | open | P1 |
| M13 | Do Oni (and from level 60 Tengu) show as icons on the minimap, and does the dot finder still find her? On the Taiwanese version they do show (R2b §3) | One picture with Oni out, fed to `CharacterLocator` (`src/route/character.py`) | open, **first of all** | P1 |
| M14 | Colours of party, guild and friend dots; colour of a whisper line (O20); look of a chest and its jewel and whether a pet collects it; the channel menu | Pictures when they happen to appear in recordings; nothing is staged | open | P2, P3 |
| M10 | Summon and buff durations on her level, whether Oni vanishes or idles; does the cooldown show on the quickslot | Pictures over 3 minutes | open | P2 |
| M11 | The death window, how long the interact key must be held, the place of revival | Only when a death happens by itself; never caused on purpose | open | P3 |
| M12 | EXP per hour (the yardstick of §4.9) for each version of the bot on the same map | 30-minute runs, two per version | open | from P1 |
| M16 | EXP per hour with `after_rune_wait_s` = 7 against 0 (§3.3, point 9). The gain or loss is expected to be under 1 % (R0), so "no difference seen" is a possible result and leaves the 7 s | The 60 s after each solved rune, 2 x 26 runes, pooled over the long runs of phases 2 and 3; whole runs cannot show 1 % (B9 S6) | open | P2 |
| M15 | False ends per hour of the window, focus and HUD rules: the false-alarm budget of §7 | Recorded pictures played through `HudWatch.step` and `WatchRules`; the recordings come from `PictureRecorder` with no key on an idle PC (`python -m src.farm.measure.record_game`, §4.9), and from every session | open for recording, any for playing back | P1: step 1 before any unattended key, step 3 before the gate |

Each measured number lands in its data file (`HudLayout`, `KitSkill`, `RuneParams`, the profile) with the measurement id as its source. A number still missing keeps its default, and the run log says so.

## 7. Phases

Every phase ends with a full green `tools/check.py --full`, both simulator runs, an independent review, and its in-game gate. The ladder inside each gate is 3 minutes, 10 minutes, then the full length; a run that ends for a wrong reason sends the ladder back to the start.
"Wrong reason" means anything but the time limit, human input, or a true event (a real player, a real death). One exception: after a false alarm of a window, focus or HUD rule that has been repaired and passes the budget below, the ladder goes on at the step it was on.

**The false-alarm budget (M15).** A false alarm is an end by `unknown_window`, `focus_lost`, `died` or `hud_unreadable`, a final look that is not clear, or a start refused by step b or c of §3.1, with nothing over the game and nothing wrong. Every one of them blocks the unattended runs until it is cleared (§4.6, point 3) and repaired, so a gate must not be tried before it can be passed.
- *Rule.* Before a gate with an unattended run of length L is tried, the current version of the readers and rules must have gone through at least **5 x L** of recorded game pictures, at least two fifths of it with a character that moves and fights, **with no false alarm**: 2.5 hours for phase 1, 10 hours for phase 2, 20 hours for phase 3 [first values].
  No alarm in T hours means, with 95 % confidence, a true rate below 3 / T per hour (the statistical "rule of three"). So a run of length L then ends without a false alarm in at least 55 of 100 cases, and probably in many more. It is a limit that makes the gate reachable, not a proof that it will pass.
- *Step 1, no key.* Before the first unattended key in the game: the covered-window test of phase 0 passes; M1 (a person's input is told from the board's), the first part of M2 and the title-bar difference of its second part are shown; and the current rules go without a false alarm through all full-screen recordings there are (`data/runes/capture/wild_boar_land_2026-12-14`, 20 minutes of real play, and `data/recordings/ff2_2026-10-21`) and through 1 hour [first value] recorded with no key on an idle PC while she stands. No person is needed.
- *Step 2, short sessions, watched by an agent.* Unattended runs and measurement sessions of 3 minutes, and of 10 minutes after five clean ones in a row, with every rule of §4.6 armed. An agent looks at the newest recorded picture all the time, may end the run with the stop file (§4.6), and says of each end whether it was right. It looks about every 15 s, so it never stands in for a rule. Every session's pictures join the set.
- *Step 3, the gate.* It is tried when the set holds 5 x L with no false alarm, at least two fifths of it with a character that moves and fights. For phase 1 that is 2.5 hours, 1 hour of it moving. Nothing waits for Hong to play or to sit at the PC; pictures of his own play count when he starts the recorder himself.
- *Contents.* Wanted in the set: a level-up, a quest or event notice, a rune notice, busy chat, buff icons that come and go, a summon, another player, HP below 50 %. What has not been seen yet is listed in the phase report and does not hold up a gate.
- *A false alarm in any step or later:* its pictures go into the set, the cause is repaired (a known window, a mask, a reader), and the whole set runs again; the covered-window test runs again too, because each new mask or known window can hide something. The recording it was found in stays as a test but no longer counts towards the hours.
- *It cannot be met by a blind rule:* the covered-window test of phase 0 runs with the same settings and in the same command, and both must pass.

| Phase | What the bot can do afterwards | Gate in the game | Ends a run |
|---|---|---|---|
| **0 Groundwork** | No farming yet. Wire v2 and the identity on the board, screen readers with the known windows and masks, `src/farm/` with the simulator, `p1d-detect` merged, the farm map file, M1 to M7 done | Focus sequence works 5 times out of 5; HUD readings right on 200 checked pictures; step 1 of the false-alarm budget passed; 0 keys after a run end. **Covered-window test**, offline on recorded pictures: a window pasted over the minimap, over the HP bar, over both, and over neither, each while farming and during a rune try. Also windows that fade in over 0.5 s and over 1 s, one that starts during a rune burst, and one that opens between the guard's answer and the arrows. In every case the keys end within 1.5 s after the first picture that shows a change (after a rune burst: after the first picture that follows it), the needs-a-look file stays, and the next unattended start is refused. Exception (ADJ273): a window other than the Lie Detector that opens while the finder has no memory of the place (just after a camera jump or a badly explained scroll, or still fading in when one comes, H206) is found later: a small one usually within 10 s while she walks and not before the camera moves; one about as big as the Lie Detector's test mostly not at all. No arrow goes out when the window is in both of the guard's pictures; when it opens later or is still too faint in them, arrows may go out, and the rest holds. The same for a window that appears in the second in which the time limit, F12 or another player ends the run, and for a killed process | all of §4.6 |
| **1 Farm one map for 30 minutes, unattended and safe** | F1 to F15 as marked P1: route, filler attack, the kit at the character's level, potions, runes tried within the budget, every run-end rule, log and summary, start from the app or the command line | The false-alarm budget is met (step 3). One 30-minute run that ends by its time limit. `exp_gain` is above 0 in every 2-minute window outside rune visits. No death. Every rune seen gets a visit within 30 s. A person's input ends the run within 0.2 s: staged with the game closed in M1 (mouse, letter, volume key; same code, same board, elevated). No input is made by software while the game is open (H169). In the game three things stand in for it: every start shows that the watch hears the board's keys while the game has the keyboard (§3.1, step e); at every end of a watched session, the time limit included, the time from the trigger to all keys up is under 0.2 s (every cause and the time limit stop the keys by the same way); no `watch_dead`. The first real touch by Hong in any run is then checked in `farm.jsonl`. Over 0.2 s, or a touch he says did not stop the run, takes the gate back (H201). The covered-window test of phase 0 still passes | as phase 0, plus time limit, no EXP, rune unsolved (§3.3, point 5) |
| **2 Runes proven, full kit, real app** | Whole kit by level, measured locks and reaches, skip chance and mixed order, safe spot, one main tab with profile, skill and farm-point editors | Two runs of 2 hours. Runes by Hong's bar H128: at least 10 timed runes, every one solved within 2 minutes of spawning, retries included; a rune that was there at the start must be solved too; a rune first seen less than 2 minutes before the run's end is not counted; only Hong may rule a rune out, for a reason outside the bot. The median time from sighting to solve is reported beside it. EXP per hour above phase 1 on the same map (M12) | the same |
| **3 Goes on after interruptions** | Revive by the interact key and get back to the map, chests, inventory and supplies, breaks, several routines and maps by level | A 4-hour run that survives one natural interruption, or the same proven in the simulator if none happens. At most 2 deaths per hour, then the run ends: each death costs 80 % of EXP and drops for 5 to 15 minutes at this level (R2a §4) | plus repeated deaths, bag full |
| **4 Faster** | Chained moves, a move and an attack in one schedule, shorter settling, route tuned to the wave, map drafted from the minimap | EXP per hour at least 20 % above phase 2 on the same map, with no more run ends | the same |

**H198 in the phases.** All in-game gates are run with Kanna, the only character there is to test with.

| Phase | Built for every class |
|---|---|
| 0 | The split numbers, `CLASS_TABLE`, `params_for`, `SideRule` with today's teleport rule, `check_legs`, optional move keys, strict decoding in `SimLink`, the kit and profile formats with `NOT_BUILT`, the measuring tool by `MoveSet` |
| 1 | The engine by kinds, roles and order. Nothing else is added to phase 1 for other classes |
| 2 | Editors made from the class data |
| When a class is played | Its data files, and once for all the kind it needs (§4.12, "Not built"; §4.3, `NOT_BUILT`), then M5, M6 and M7 with that character. Without the character a class is not called supported |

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
| H64 | The run does not begin, and ends, when our own app has the keyboard. The question is asked after `ready()` in every run (§3.1, step 12; without a farm nothing lies between the two places). In a farm run with `focus = "auto"` the app's stop on focus rests until the run says `running`, because Alt+Tab may pass our own window; if Helix has the keyboard at that moment, the tab stops the run at once (`app_focus`). Walks and `focus = "manual"` keep H64 as it is (H199, B7 2.4) |
| H164 (to be written) | Another player on the map ends the walk: Hong's decision of 2026-12-14 (orch242-1, "for now, do A"), which replaced pd192-4. It holds for farm runs and plain walks alike; `OTHER_PLAYER` in §4.6 |
| H128 | The bar for the rune feature: the gate of phase 2 (§7) |
| H109 (comes into `docs/decisions.md` with the merge of `p1d-detect`) | Hong cut Feature D to one job, noticing another player, and parked the rest: the Lie Detector, whispers, the white room, the screen trail. H168 (the full bot) and H172 (what it does on a Lie Detector) bring back what F9 and F18 need: unknown windows with the Lie Detector, whispers (O20) and a log. The detector for other players is used as built; its rule to keep walking (pd192-4) was replaced by H164 |
| H155 | One main tab with one status line and a History button; §4.7 builds it |
| H126 | The rune reader is judged on 4 tries; the "accuracy unverified" flag stays until Hong takes it off (§4.5) |
| H165, H166 | Hong, 2026-12-15: the interact key works up to 7.5 px from the rune; the height number is about 1 px, from his recording: §4.5 |
| H186 to H189 | Rulings of 2026-12-22 (ADJ268): who clears a needs-a-look end, and which programs never run unattended (§4.6); the false-alarm evidence without a person (§7); an agent's stop file (§4.6) |
| H191, H192 | Rune sign-off labels by an agent that does not see the solver's answer; the rune builds of §4.5 |
| H194 | After a solved rune: stop 1, 7 s, as Hong wrote: §3.3, point 9 |
| H198 | Every class by data; only Kanna filled in, built and tested in this run (§4.3, §4.7, §4.12) |
| H91; ruling R3c-D1 | Routes never use ropes, for any class (§4.12) |
| H196, H197 | The lines of the main tab (§4.7); `p1-share` stays out (§9) |
| H178 | Heroic world: maps of level 60+ monsters are copies, no spawn booster |
| H104 (b) | The key-timing check stays gated on Hong; M4 uses `soak` instead |

### 8.2 Earlier decisions this design changes (decision D7, ruled)

The orchestrator ruled these under H176 after the adjudication ADJ267. None is a safety decision. C8 follows from H198 and is entered in `src/route/CLAUDE.md` before the first unit of DES-B10. Each is written into `docs/decisions.md` (from H180) before it is built, and Hong sees each in the end summary.

| # | Decision before | Ruled | Reason | Cost if wrong | Undo |
|---|---|---|---|---|---|
| C1 | H157 (orch240-3, Hong): a rune not reached is retried every 8 s "with no limit" | Amended for farm runs: a visit is at most 4 tries or 120 s, one lap of farming between visits, no limit on the number of visits. The run ends after minute 20 only once 2 minutes of farming bring no EXP. Failed answers carry over between visits (§3.3). The supervised rune run keeps H157 but for the waits (H193) | His wish is persistence, and it stays. Unattended, standing at a rune for hours earns nothing; ending at 10 minutes would throw away the rest of the run and would end every run on a map with a false sighting | Up to 10 more minutes at 0.35x and 0.2x | `rune_end_min` = 10 |
| C2 | None: not a change. pd192-4 ("show other players and keep walking") was replaced by Hong himself on 2026-12-14 (orch242-1 = A: end the walk, no more keys) | Farm runs and plain walks end when the detector says "joined" (2 s). H164 is to be written | His own word | Farming time lost to passers-by | The cause is only logged |
| C3 | H76 (an orchestrator ruling, not Hong's): `walker.py` is frozen except for named items | Two more optional hooks, `between_moves` and `next_rotation` (ruling DES-A-F3-D1), off by default, with the rules of §2.2 | Reaction within a move; a new lap after a solved rune | Two fields and two calls | Hooks `None`; potions then wait up to 20 s |
| C8 (ruled as DES-A-C-D1 = A) | H76, as in C3: `params`, `terrain`, `route_graph`, `locate`, `planner` and `moves` are frozen | Opened once for DES-B10 (H198, §4.12), with no change for Kanna | The numbers and the kind of move sit in these files | A changed route for Kanna; the five proofs of §4.12 show it | Revert the unit |
| C4 | None: Hong dropped the "do not restructure `vision.py`" rule himself (H135). H104 still binds: no picture lost, keys not later | Two publish points in the capture loop (§2.4), on by default only if M4 shows the keys no later | One camera, one grabbing thread | Late keys or fewer minimap pictures; M4 shows both | The period constant set to "off" |
| C5 | H55 (QB116, Hong: "C: no automatic check" of the focus) | Amended for farm runs only: the check by picture of §5 is allowed. Plain walks keep H55, as amended by H64 | His only reason against a check was H56, and this one asks Windows nothing. A build that needs a Windows call for it is refused | Good runs end early | `focus_lost` is only logged |
| C6 | None: H154 is kept, and this design names it | Refused arrow keys do not count to the 4 tries but use the 120 s (§4.5) | H154 rules the try; the 120 s limit time, not tries | A few more rounds inside the same 120 s | Count them |
| C7 | H153 (Hong): a leg has 20 s | Amended: the time of the walker's hook is left out, up to 10 s per leg; 3 failed legs and "the same stop again" stay (§2.2) | He limited walking time, about three times his longest walk; farming between moves did not exist | A stuck leg is noticed up to 10 s later | The cap set to 0 s |

One more change came with the rulings on Hong's open questions: **H193** amends the 8 s of H157 in both kinds of rune run to 2 s after a failed solve and 0.5 s after "not reached" (§3.3). Reason: his words of 2026-12-14. Cost if wrong: some presses fall into the game's block and open no panel. Undo: two numbers.

D6 replaces no decision: the identity of today was the library's default. D2 also replaces the wire format of PA-D1 (binary v1) by v2 (§4.4); the command and answer set stays.

The root `CLAUDE.md` safety bullets that say an agent never presses Start and never runs the walk or the rune run against the board are already replaced for in-game tests by H169; the docs unit DOCS-H168 rewrites them. Nothing here changes a safety decision.

## 9. Subsystem designs to write next

Estimates are the total context of the agent that writes the design. They were raised after DES-A-F3 and H198: units on this file needed 220k to 270k tokens where 150k was planned, and the scopes of B1, B5 and B6 grew.
A unit above about 155k is split here already, with its pieces and what one hands the other. Every unit reads only the sections of this file that its row names, and the blocks of §4.11 with its own names.

| Unit | Scope | Inputs | Gives to / takes from (names in §4.11) | Estimate | Built |
|---|---|---|---|---|---|
| **DES-B1** Screen readers | §4.1, the two publish points (§2.4) with `SharedInfo.screen`, the same fields in `runtime.SharedFrame`, known windows and masks, `exp_gain`, `PictureRecorder` with its picture format and the rule for what is kept, the command `record_game` (§4.9); M2, M3, M4 | R1g and its pictures, R2a §0, §3, §4, M13, `src/vision/`, `src/rune_solver/harness/record_screen.py` | gives `HudState`, `HudWatch` to B2, B6; the recorder to B6, B9 | ~190k, so two pieces: **B1a** publish points, `HudState` and the bar, number and gauge readers, `PictureRecorder`, `record_game` (~110k); **B1b** overlay finder with its ages, known windows, masks, title bar (~110k). B1a hands over `ScreenFrame`, the layout file and the recordings | 2 |
| **DES-B2** Farming engine | §4.2, both hooks (§2.2), `choose` by kind, role and order (§3.2, §4.3), `CooldownBook`, `FarmExtras`, the start order (§3.1), all changes to `session.py` (§4.10), pace, records, `make_farm_session` with `plan` and `FarmParts`, `src/farm/sim/`, the import contracts of §2.5 | `walker.py`, `session.py`, `rune_solver/run.py` | takes from all; gives `FarmStatus` and `make_farm_session` to B7, records to B9, `RuneHooks` to B5, `StopReport` to B6 | ~210k, so two pieces: **B2a** hooks, engine, `CooldownBook`, pace, records (~110k); **B2b** `FarmExtras`, `session.py`, start order, `make_farm_session`, `src/farm/sim/`, import contracts (~130k). B2a hands over `FarmEngine` with its three hook methods and `status()` | 3 |
| **DES-B3** Kit and profile | §4.3 with the five kinds and `NOT_BUILT`, profile part of §4.7, `new_profile`, `kit_for`, Kanna's kit by level; a second, made-up kit in the tests | R1c, R2b, R3b §2 | gives `Profile`, `ActiveKit` to B2, B7, B8; takes `MoveSet`, `ClassData` from B10 | ~110k | 3 |
| **DES-B4** Board | §4.4: wire v2, firmware, identity, `Key`, `MoveKeys`, `cast`, `switch_window`, the listener's key table, `SimLink`'s keys and its strict decoding | `src/input/`, `firmware/`, the library `ESP32_NIMBLE_Keyboard` | gives `Key`, `MoveKeys` to B3, `cast` to B2, `switch_window` to B6 | ~130k | 1 |
| **DES-B5** Runes in the farm | §3.3 with `RunePolicy`, §4.5: H154 as the first build unit, icon asset, bounded visits, failed answers across visits, the guard's two questions, `panel_seen` on the first box, `idle`, `use_running_capture`, `walk_to_stop`, the builds of H192 and H193, the sign-off labels (H191), M8 | `src/rune_solver/`, R2a (panel, colours), `data/runes/` | gives `RuneView`, `visit`, `RunePolicy` to B2; takes `RuneHooks` | ~190k, so two pieces: **B5a** inside a try: H154, icon asset, guard, `panel_seen`, step away and look (H192), waits (H193), labels, M8 (~120k); **B5b** visits: `RunePolicy`, `view`, `visit`, `idle`, failed answers across visits, `use_running_capture`, `walk_to_stop` (~100k). B5a hands over the outcomes of a round | 5 |
| **DES-B6** Safety, focus, human input | §4.6 with the exit codes 20 to 29, `WatchRules`, `restart_rule` and the needs-a-look file with the agent's `clear` command, the stop file, `focus_pass`, §5, `run_start_checks`, `close_run`, `Watcher`'s `beat`, the command that measures the false-alarm budget (M15), the in-game test protocol of §6 as a runnable checklist, M1, M2 | B1's names, `runtime.py`, `p1d-detect` | gives `SafetyMonitor`, `unsure`, `may_press`, the start and end functions to B2, `NeedsLook` to B7 | ~200k, so two pieces: **B6a** causes, exit codes, `SafetyMonitor`, `WatchRules`, `unsure`, `may_press`, needs-a-look file, final look, budget command (~120k); **B6b** human input, `FocusKeeper` with §5, `run_start_checks`, checklist of §6, M1, M2 (~110k). B6a hands over `arm`, `beat`, `focus_pass` | 4 |
| **DES-B7** App | GUI part of §4.7: class and profile pickers from `CLASS_TABLE`, the main tab of H155 with the two rules of H196, start and status in P1, editors in P2 | `src/gui/`, H155 | takes `make_farm_session`, `FarmStatus`, `NeedsLook`, `Profile`, `FarmPlan` | ~140k; the editors of P2 are a later unit | 6 |
| **DES-B8** Farm maps | §4.8, the farm file per map and class, validator with `check_legs`, the first map, map choice | R2a (maps), map editor, rope finder | gives `FarmPlan` to B2, B6, B7; takes `check_legs` from B10 | ~100k | 3 |
| **DES-B9** Log and measurement | §4.9: `FarmLog`, the summary with the yardstick, tools for M5 to M7, M10, M12, M16 as plans (`MeasureParts`) or farm runs | `measure_moves.py` | takes the records, `exp_gain`, `load_pictures`; the phases of M5 from B10 | ~90k | 5 |
| **DES-B10** Movement for every class | §4.12 and its names in §4.11: `moves.py`, `kanna_moves.py`, `table.py` in place of the three copies of the class list, the split numbers, `params_for`, `SideRule` with `TeleportRule`, `check_legs` and the refusal in `session.py` with `moves` (the one part of that file that is not B2's; it goes in before B2b), `measure_moves.py`, preview, viewer texts, report check | R3c in full, R3a §3, `src/route/` (the seven frozen files), `path_graph.py`, `src/classes/` | gives `ClassData`, `MoveSet` to B3, B7; `check_legs` to B8 | ~150k. Three build units: (a) split numbers, table, `params_for`; (b) `SideRule` and the kinds in planner and `down_options`; (c), built as c1 (`check_legs` and the refusal; before B2b) and c2 (tool, report, preview, viewer, editor) (B10 5). Each runs the five proofs of §4.12 | 1, beside B4 |

**All ten designs can be written at the same time,** because every name they share is fixed in §4.11, §2.2 and §4.10 and no design waits for the text of another. A unit that must change a shared name reports it instead of changing it alone.
"Built" is the order of building: B4 and B10 first (they share no file but `src/route/sim/link.py`, which is B4's), then B1, then B2 with B3 and B8, then B6, then B5 and B9, and the P1 part of B7 last. A unit that is built before a sibling uses a small stand-in for it in its tests.
Merges needed first: `p1d-detect` into `p2-bot` (rename its import contract "g", INT1 notes), `p1-minimap-lost`, `p1-cleanup`. `p1-share` stays out of this run and is not merged (H197).

## 10. Risks and open facts

### 10.1 Risks

| Risk | Effect | What the design does |
|---|---|---|
| The account is banned (R1d: botting is against the rules by any method, including a board) | The project loses its test character | Accepted by Hong (H170). Passive means only, short sessions first |
| Running on the game's own PC: the one seller that documents its setup requires a second PC for official servers, reason unknown (R1d finding 4) | Unknown | Swappable ends (§2.5); decided by the ruling in `ledger-R.md` |
| A Lie Detector appears and nobody answers (R2a §0; best-sourced cause of a ban, R1d finding 5) | Truth Booth, a flagged account, possibly a ban | The bot lets go of the keys, leaves the window open and blocks every unattended start until a person has looked (§4.6); it cannot pass the test (H172). This risk stays open by decision |
| Oni's icon on the minimap covers or imitates Kanna's dot (R2b §3) | Wrong position, wrong moves | M13 before anything else in the game; if true, DES-B1 gets the fix in `src/route/character.py` |
| The unknown-window rule gives false alarms (level-up, quest and event notices; she passes level 60 soon) | Runs end early and block the next one | Known windows and masks from phase 1 on (§4.1); the false-alarm budget: step 1 before the first unattended key, step 3 before each gate (§7) |
| The masks or a known window hide a real Lie Detector | Keys go on during a test | Masks at most 15 % of the picture, entries match by look, the covered-window test runs with the same settings (§4.1, §7) |
| Her damage is low, she does not kill in one or two hits (R1c §8) | Low EXP, monsters in the way | Map choice by level (§4.8); measured in M12 |
| Her skill set changes at each job level and by patches | Wrong casts | Kit is data with a source per row |
| The parts for other classes are proven only with made-up classes; no other class can be played now | A second class shows gaps in the data format | The worked example of §4.12; kinds and fields that are not built are refused; a class counts as supported only after its own measurements (§7) |
| A class with a weaker way up meets runes it cannot reach, and that ends the run (H157, Hong's words) | Many short runs for such a class | The start names those platforms (§4.8). Whether such a class should farm on instead is a question for Hong when one is played |
| Another program covers the game (seen, R1g §5) | Blind bot, and nobody can tell it from a Lie Detector | The run ends as `unknown_window` after 1.0 s and needs a look (§4.6) |
| Alt+Tab puts farm keys into one of Hong's windows | A few seconds of keys there; the table in ADJ267 D4 says what each could do | Checks 1 and 2, the proof in two directions, the first action a move (§5) |
| A false alarm blocks the unattended runs until it is cleared | Minutes to an hour of agent work | An agent may clear it when the pictures rule out a test (§4.6, point 3) |
| An agent takes a Lie Detector for something harmless | One more run on a flagged character | It must name the thing, a second agent must agree without knowing the first answer, and doubt goes to Hong |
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
| O7 | Which skill sits on Q, W, R, 2 and D: settled for the keys (RUN-1). The points in each are no longer needed, and nobody has to open the skill window (B3 5) | profile `keys`, kit rows | closed; M6 as before. Nothing of ours spends skill points |
| O8 | Does a pet drink and loot already | profile `loot`, potion limits | R2a, M9 |
| O9 | Does MP hold at level 53. The numbers say yes while Oni is out (R2a §5) | MP limit in the profile | M3 |
| O10 | Look of the death window, hold time of the interact key. Settled: the key revives, normally in the nearest town (R2a §4) | `Overlay.kind = "death"`, P3 | M11 |
| O11 | Which candidate map she can farm at level 53, and its layout | `maps/<stem>.csv` and its farm file | DES-B8, M12 |
| O12 | Up on a portal leaves the map; how near counts | validator distance | M5, by keeping away and widening only if needed |
| O13 | Teleport landing rule with no platform in reach, teleport on a rope: not published (R2b §4) | walker parameters | M5 |
| O14 | Does the game's Buff Sequence (one key for many buffs, R2a §8) accept Kanna's buffs | kit rows, profile `keys` | P2, in the skill window |
| O15 | Does a bag that is full show a window | F21 | seen in recordings from P1 and P2 |
| O16 | How long the first grab after a rune burst takes, and how old `HudState` gets then | the 2 s limit in §3.2 row 1 | M8 |
| O17 | Look of a Treasure Hunter chest and its jewel, and whether a pet collects it | F25 | M14 |
| O18 | Look of the Lie Detector mini-game, how long it waits, how long the Truth Booth lasts | known windows, §4.6 | not published by Nexon. Unconfirmed player facts are in the question bank (QB312: a task "Find the Transparent Shape", a warning at the lower right 10 to 15 s before), and two third-party pictures lie under `data/web_minimaps/2026-10-26/` (DES-A-R M-8): test pictures for the finder, no proof of its look here. Else only a recording of a real one, never provoked |
| O20 | Look of a whisper line in the chat box. The mask over the chat lines hides it until its colour is known, so P1 may start without noticing whispers | `Overlay` of kind "unknown" with the name "whisper", which ends the run as `unknown_window` | M14 |
| O19 | How to get back from town to the farm map with keys only | F11, P3 | P3 design |
