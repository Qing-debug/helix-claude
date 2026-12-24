# DES-B8: farm file, validator, map setup, first map

Basis: design 3c6aa6b (§ numbers are its), code p2-bot. `[ran]` = run by this unit on 2026-12-22, scripts in `scripts/des-b8/` (gitignored); `[first value]` as in the design.

**Results the other units need**
1. **The character already stands on the first map: Wild Boar Land** (Perion, Burnt Land; Wild Boar, level 55, 8,000 HP, 187 EXP). No travel. How it was identified and why it is chosen: §2.7.
2. A 7-stop route for it is written out in §2.8 and walks 8 x 125 laps in the simulator without one `off_map` or timed-out leg, mean lap 13.7 to 14.0 s without attacks `[ran]`. It also holds with every node and every surface 1 px off (§2.8). The simulator's ground is derived from recordings; nothing of it has been walked by the bot in the game.
3. The rope finder finds **no** rope on this map `[ran]`: its brightness limits come from Fossil Foundry 2. An agent marks the ropes (§2.5).
4. A map draft is judged by a long simulator run, not 20 laps, and by runs with every surface and every node 1 px off. Drafts with surfaces that had no node ended as `off_map`, some only after 8 to 11 laps, and correcting one rope mark by 1 px (with the one node this pushed out of its keep-out) turned 3 of 3 passes into 3 of 3 failures (§2.6).

## 1. Scope, inputs, gives and takes

| Name (§4.11) | Module | Made or run on | Units |
|---|---|---|---|
| gives `FarmPlan`, `StopPlan`, `Problem`, `load_farm_file`, `save_farm_file`, `validate_farm` | `src/farm/plan.py` | route-run (start check a); Tk (picker, B7 E2); command line | `pos` and `portals` in minimap px; no clock |
| gives (own names) `farm_path_for`, `csv_sha256`, `default_plan`, `farm_notes`, `read_farm_file`, `restamp` | `src/farm/plan.py` | the same | |
| gives (own names) `Surface`, `MapDraft`, `load_draft`, `nodes_for`, `coverage_gaps`, `spawn_points_for` | `src/farm/map_draft.py` | command line, tests | minimap px |
| gives (own names) `PlanScore`, `score_plan` | `src/farm/plan_score.py` | command line, B7 E2 | s, kills per hour |
| gives commands | `tools/map_setup.py` | an agent or Hong | |
| takes `check_legs`, `params_for`, `moves_for`, `CLASS_TABLE` | B10 | | |
| takes `ActiveKit`, `KitSkill` with `lives` | B3 | | |
| takes `RouteGraph`, `RopeZones` | `src/route/` | | |
| takes `read_ropes`, `near_rope_end` | `src/controller/rope_file.py` | tool only: `src/farm` may import only `src.controller.node` | |

Import consequences (§2.5): `plan.py`, `map_draft.py` and `plan_score.py` never import `rope_file`, `map_csv` or `map_format`. `tools/map_setup.py` is outside `src` and may import all of them, so every write of a CSV or rope file is in the tool.

## 2. The design

### 2.1 The farm file `maps/<stem>.<class_key>.farm.json`

```json
{"format": "helix-farm", "version": 1,
 "map_csv": "wild_boar_land.csv", "map_sha256": "<64 hex>", "minimap_size": [162, 61], "class_key": "kanna",
 "stops": [{"index": 0, "pos": [45, 5], "attacks": 2, "face": "right", "place": [], "spawn_points": 3, "move_attack": 0.0}],
 "safe_spot": null, "portals": [[5, 19], [157, 46]], "game_px_per_minimap_px": 16.0}
```

- `map_csv` is a file name without a folder; the CSV is looked for beside the farm file. `farm_path_for(map_csv, class_key)` builds the path. A farm file whose name is made for one map while its `map_csv` names another is refused (H209, step 3b).
- `csv_sha256(path)`: SHA-256 of the bytes with `\r\n` replaced by `\n`, so a line-ending change by an editor or git is no change of the map. Comments count: `# minimap_size` is one.
- The rope file is not in the hash. Ropes only matter to checks that run at every start (`validate_farm` with the ropes of that run).
- Every key is required except `safe_spot`, `game_px_per_minimap_px` and `face`, which may be absent and then mean `null`. An unknown key is a `Failure` that names it (a typing error such as `atacks` must not be ignored).
- Written as D5 says: temporary file in the same folder, `os.replace`. Same pattern as `write_ropes`.

`load_farm_file(path, node_map, class_key)`, first failure wins except that all bad entries of step 3 are listed together (at most 20, as `MAX_LISTED_PROBLEMS`):

| Step | Check | Sentence (path in front) |
|---|---|---|
| 1 | readable, JSON object, format, version | "no farm file for this map and class; make one with python tools/map_setup.py farm ..." when missing; "version N is newer than this Helix" |
| 2 | `class_key` equals the argument, and the file name's middle part | "made for hero, but the profile is a kanna" |
| 3 | types and ranges: `attacks` 0 to 20 [first value], `move_attack` 0 to 1, `spawn_points` >= 0, `face` left/right/null, `place` strings without a repeat, scale > 0 or null; `bool` is not an `int` | "stop 3 at (81, 40): attacks must be a whole number from 0 to 20, not -1" |
| 3b | the stem of `map_csv` equals the map part of the farm file's own name, compared with `os.path.normcase` (H209) | "it says it belongs to wild_boar_land.csv, but its name says fossil_foundry_2.csv" |
| 4 | CSV readable, hash equal | "the map file has changed since this farm file was made; run python tools/map_setup.py restamp ..." |
| 5 | blue nodes of `node_map`, in its order, equal `stops` in number, `index` 0..n-1 and `pos` | "stop 3 is (81, 40) here and (82, 40) in the map" |

Blue nodes in the order of `node_map` are the rotation: `CSVParser.parseCSV` adds them in file order. Stops are counted from 1 in every sentence and from 0 in the file.

`src/farm` may import only `src.controller.node`, so the string `"blue_node"` stands in `plan.py` as a constant of its own with a comment that names `map_format.BLUE_NODE`; a test compares the two.

`read_farm_file(path: Path, class_key: str) -> Result[FarmPlan, str]`: steps 1 to 3b only. `load_farm_file` is this plus steps 4 and 5. Only `restamp`'s callers (the tool, and in P2 the main tab, B7 E2) use it directly; a run never does.

`restamp(plan, node_map, sha)` (as replaced by OUTLINE, H213): a new plan with the new hash. A stop fits when the blue node at its place in the order has the same x and a y at most 6 px away; it takes that y. When no outlined node (`not node.added`) stands at the safe spot any more and exactly one outlined node with the same x lies at most 6 px above or below, the safe spot goes there; else it stays and `validate_farm` names it. The rest of the plan is unchanged. A stop that does not fit: a `Failure` naming the stops that differ. So moving an orange node or correcting a height does not cost the farm points, and moving a stop elsewhere does not silently keep them. Step 5 of `load_farm_file` stays exact.

The tool's `restamp` command also compares the CSV's `# minimap_size` with the farm file's `minimap_size` and refuses when they differ: `restamp(plan, node_map, sha)` cannot see it and keeps the plan's size, so the run would then be refused at step a for the size (B8-U1).

A refusal as built reads `<path> cannot be used:`, then one line `  - <problem>` for each problem, then `How to fix it: ...` with the command; the texts in the table below name the problem (B7 §2.3 `farmSentence` reads this form).

`default_plan(map_csv: str, sha: str, size: tuple[int, int], class_key: str, stops: Sequence[tuple[int, int]], spawn_points: Sequence[int] | None = None, portals: Sequence[tuple[int, int]] = ()) -> FarmPlan`: attacks 2, face None, place (), move_attack 0.0, safe_spot None, game_px_per_minimap_px None [first values]. `spawn_points` has one number per stop; `None` means 1 each. The numbers from a draft come from `spawn_points_for(draft, reach_px) -> tuple[int, ...]` in `map_draft.py` (U3). It lets Hong start from a map made only in the editor.

### 2.2 `validate_farm(plan, rg, ropes, kit)`: every problem blocks the start

| Rule | How |
|---|---|
| stops are the map's blue nodes | again against `rg` (a caller may hand another graph) |
| at least two stops | `len(plan.stops) < 2`. `where` = "the route" |
| every leg has a path | `check_legs(rg, stops, CLASS_TABLE[plan.class_key].name)`; its `text` with a repair behind it becomes the `Problem` |
| no stop on a rope | `ropes.at(pos) is not None`. This is the walker's zone (`rope_zone_half_px`), not the editor's larger keep-out: a stop in the zone would start the rope rule at every arrival. The keep-out stays the editor's and the tool's rule |
| no upward start on a portal | below |
| portals and `safe_spot` on the map | inside `minimap_size`; `safe_spot` is the position of a node of `rg` that is not `added` (an added one can vanish with another class or version; H213) |
| `place` | id unknown in `CLASS_TABLE[plan.class_key].kit`, or a skill whose `lives` is not "placed": a problem |
| attacks without an attack | some stop has `attacks` > 0 or `move_attack` > 0, `kit.skills` is not empty, and no `ActiveSkill` has kind `ATTACK` |

Texts of the `Problem`s. `where` is "stop 3 at (81, 40)" for a rule about one stop, "the route" for the number of stops and for a leg without a path, else "the farm file". `{farm command}` = `python tools/map_setup.py farm --map maps/<map_csv> --class <class_key>`. `{save}` = "in the map editor and save the map. If the farm file has to change too, the next start says how." (`load_farm_file` then refuses the changed map and gives the command, and `restamp` keeps the farm points when no stop moved sideways or more than 6 px up or down).

| Rule | Text |
|---|---|
| fewer than two stops | "The map has only {n} stop(s). Helix needs at least two, because it casts nothing until a move has shown that its keys reach the game, and with one stop she never moves. Add a second stop (a blue node) in the map editor and save the map. Then make the farm file again with {farm command}." |
| stops are not the map's | "This stop is not the same as in the map file. Make the farm file again with {farm command}." |
| a leg without a path | "{text of `check_legs`}. Move one of the two stops, or add a node on the way, {save}" |
| stop on a rope | "This stop lies on the rope at x {x}, so she would hang on the rope there. Move the stop to x {lo} or less, or to x {hi} or more, {save}" ({x} = the drawn column; {lo}, {hi} = `rope_file.free_x`: nearer to a rope's end the editor blocks Save) |
| up move at a portal | "She would press Up at the node {node}, right next to the portal at {portal}, and could leave the map. Move this node more than 10 pixels away from the portal, or delete it, {save}" |
| portal outside | "The portal at {pos} is outside the minimap ({w} x {h}). Correct it in the farm file." |
| `safe_spot` is no node of the map file | "The safe spot {pos} is not a point of the map file. Use the position of a point that is in the file, or leave it out." |
| `place`: unknown | "The skill '{id}' is not a skill of {class name}. Correct the name in the farm file, or remove it." |
| `place`: not a placed skill | "{skill name} does not stay where it is cast, so it cannot belong to one stop. Remove it from this stop; Helix casts it by itself when it is due." |
| attacks without an attack | "The farm file asks for attacks, but the profile has no attack with a key. Give an attack a key in the profile, or set attacks and move_attack of every stop to 0." |

With fewer than two stops that one `Problem` is the whole answer: `check_legs` and the rules for single stops are skipped.

A kit with no skills skips the last two rules (§4.6 point 3). A placed skill that is in the class's kit but not active (level, switched off, no key) is no problem but a note, so one farm file serves a level range.

*Portal rule.* Constant `PORTAL_KEEP_X_PX` = 10 = `near_x_px` 5 (how far from the node an up move may start) + `arrive_px` 2 (how far from that place she may stand when she makes it) + 3 for half a portal [first value, O12]. For every link of `rg` that goes up (typed `UP`, for a teleport and for an up jump alike): refuse when a portal lies on the source's platform line (|dy| <= `standing_band_px` 6) and |source.x - portal.x| <= 10. All links are checked, not only those of the rotation, because a rune trip or a knock-back may use any. One `Problem` per node, not per link: its text names the node, the portal and the repair.

`farm_notes(plan, rg, kit) -> list[str]`, one log line each, never blocking:
- nodes whose platform cannot be reached from stop 1 or cannot be left towards it (`rg.path` both ways), one line for all: "a rune there cannot be solved";
- placed skills active but listed at no stop: never cast; listed but not active: left out. These lines are written here only; the engine adds none (B2a §2.9);
- `kit.skills` empty: attacks and casts left out;
- scale None or a `reach` None: "reach not measured, spawn points not checked".

With `StopPlan` holding a count and no positions, `validate_farm` cannot compare a reach with monsters. That comparison is `score_plan`'s, from the draft.

### 2.3 A stop's meaning for the engine (B2)

`stop_for(lap, leg)`: lap 0 gives stop 0 for its only leg; else `(leg + 1) % len(stops)`. `face` is turned to only before the first attack and only when `attacks` > 0. `place` is empty for Kanna below 200: Oni has `lives="follows"` (B3 §2.2), so she is a row 4 skill cast wherever it falls due.

### 2.4 The draft: what an agent writes by hand

`data/farm/drafts/<stem>/draft.json` (gitignored), all in minimap px, y = ground row - 3 (`NODE_ABOVE_GROUND_PX`):

```python
@dataclass(frozen=True)
class Surface: name: str; points: tuple[tuple[int, int], ...]; droppable: bool; spawns: int | None; seen: str; node_xs: tuple[int, ...] | None = None   # seen: "trace", "picture" or "both"; node_xs: None = by the rule of nodes_for
@dataclass(frozen=True)
class MapDraft: stem: str; minimap_size: tuple[int, int]; surfaces: tuple[Surface, ...]; ropes: tuple[tuple[int, int, int], ...]; portals: tuple[tuple[int, int], ...]; stops: tuple[tuple[int, int], ...]
```

`points` and `droppable` are the simulator's terrain format (`sim.world.load_terrain`), so the ground file is written from the draft without another reading.

`data/farm/drafts/` and `maps/` are those of the main checkout: `STATE_DIR / "drafts"` and the `maps` folder beside `data` (`STATE_DIR`, B6a §2.5). Tests hand in a folder.

`nodes_for(draft, spacing_px, blocked) -> Result[list[DraftNode], str]`, pure; `blocked(x, y)` is `near_rope_end` handed in by the tool:
1. each stop is a blue node, in order; it must lie on a surface and not be blocked, else `Failure`;
2. each surface gets a node 2 px inside each end, marked as left or right edge; moved inwards to the first free x when blocked; a surface under 5 px wide gets the free x's it has;
3. a surface with `node_xs` gets its nodes exactly there (and its stops), instead of step 2 and of the next step; the first and the last are marked as its edges. An x off the surface or blocked is a `Failure`. An empty `node_xs` means no node for now: the surface is only in the ground file and counts as a coverage gap. This is how the agent repairs a draft that `prove` refuses;
4. between neighbours more than `spacing_px` apart, or more than 6 rows apart (a walk link's rise), a node at the largest free x within both limits of the left one, repeated. None free: that stretch stays a gap and is listed, and placing goes on from the first free x beyond it; the simulator decides (a 24 px gap between two ropes at y 35 walked fine, a 50 px gap stalled `[ran]`);
5. `can_fall` = `droppable`.

Nodes come out surface by surface in the draft's order, from left to right, stops first in their own order. The order matters: `PathGraph` breaks a tie by it (§3).

`spacing_px` = `WALK_LINK_PX` - 1 = 18 for every class, because `PathGraph` links nodes on one floor only up to `WALK_LINK_PX` apart (B10 §2, `src/controller/map_format.py`), whatever the class's own move is. The tool hands the number in, so `map_draft.py` needs no import.

`coverage_gaps(draft, nodes)`: every surface without a node, by name. **Every surface she can land on needs a node.** A gap is allowed only when the whole surface is in a rope's keep-out (H91 forbids a node there); it is then listed in the draft's report.

*Spawn points.* `spawns` = the largest number of monsters seen standing on that surface at once, over at least 20 pictures that show all of it, counted by the agent's eye. A surface wider than the view is counted in parts. Not counted yet: one per 11 minimap px, rounded (five boars on the 57 px top surface in R1g's picture) [first value]. The n spawns of a surface from x a to x b are taken as evenly spread: a + (i + 0.5) x (b - a) / n. A stop's `spawn_points` = its surface's spawns within its reach either side (`Reach.ahead_px` / scale; not measured: 19 px), each spawn given to the nearest stop only.

### 2.5 How an agent makes a map with nobody at the PC: `tools/map_setup.py`

No subcommand sends a key or opens a window, so none needs the idle rule. Each prints what it wrote and exits 0, 1 (a check failed) or 2 (usage). The draft folder and `maps/` are those of the main checkout (§2.4).

| Command | Does |
|---|---|
| `look --pictures <folder or file> [--trace <recording>] --out <draft folder>` | Median minimap from recorded pictures (`load_pictures`, a `record_minimap` folder or one PNG); writes `minimap.png`, an 8x picture with a pixel grid, `find_ropes`' result and, with a trace, `trace.json`: the rows on which the character stood, with x ranges and counts |
| (the agent writes `draft.json`) | reads the 8x picture and the trace |
| `check <draft>` | redraws surfaces, ropes, portals and nodes over the 8x picture; lists `coverage_gaps`, nodes near rope ends, and each surface row that the trace contradicts by 1 px or more, or the picture by more than 1 px. The trace contradicts a row when at least two separate stays (§2.5, "Reading them from a trace") lie 1 to 3 px above or below it on one and the same other row, at x within 3 px of each other. A stay does not count when it is at a rope's read column (1 px either side, between its ends), or when any surface of the draft has that row within 1 px sideways of it (another surface, or the step of a surface that changes its row). A single stay is printed as "seen once" and not judged. It also notes (exit code unchanged) each surface the picture shows at fewer than a third of its x, and each stay with no surface within 3 px; a picture of another size fails. |
| `build <draft> --class <key> [--level N]` | writes CSV, rope file, ground file and farm file into the draft folder, then runs `prove` |
| `prove <draft> [--seeds 8] [--laps 125] [--jobs 12]` | the three parts of §2.6 A, the time of each leg, and `score_plan` |
| `install <draft>` | copies CSV, rope and farm file to `maps/` when `prove` passed for exactly these bytes; refuses when the draft changed since `prove`; refuses to overwrite a file that differs unless `--replace`, which keeps a copy of it |
| `farm --map <csv> --class <key>` | `default_plan` for a map made in the editor |
| `restamp --map <csv> --class <key>` | §2.1 |

`build` keeps the farm file in the draft folder when `restamp` accepts it (same stops); else it writes a new `default_plan`. Facings, attacks and the scale are edited in that file by hand, then `prove` runs again, because `install` wants a pass for exactly these bytes.

*Reading surfaces from the picture.* A surface's ground row is the first bright row of its band; the node line is 3 above. The minimap is translucent: the game shows through it, so use a median over pictures in which the character moves, never one frame.

*Reading them from a trace.* Locate the dot in each picture (`CharacterLocator`: 22,110 of 22,212 pictures here `[ran]`), foot = dot + 3. Runs of at least 6 pictures at one y with at most 3 px sideways per picture are standing or walking. A long stay at one x in the middle of a rope's rows is a rope, not a surface: it reads 1 px left of the column (`ON_ROPE_DX`), so rope x = read x + 1.

*Without any trace.* A map nobody has recorded has only pictures. Then `seen` is "picture" everywhere, and the first in-game run on it is a supervised or agent-watched 3-minute run (§7 ladder); each `off_map` end gives the missing surface.

*Ropes.* `look` prints what `find_ropes` found. When that is fewer than the lines visible in the 8x picture, the agent marks them by hand. The finder is not changed here: its limits are pinned to Fossil Foundry 2 by tests, one more map is too little to fit new ones, and the editor lets Hong add ropes by two clicks.

*How Hong does it.* Map editor as today (nodes, ropes, Save), then `farm`. In P2 he uses the window `Edit farm points` on the main tab (B7 E2).

### 2.6 Judging a plan before playing it

**A. It must pass (yes or no).** `prove` first asks for an empty `validate_farm`; a problem there ends it. A coverage gap that no rope explains (§2.4) makes `prove` fail too, but it still walks, so that the agent sees both. The walk is the simulator on the draft's own ground and ropes, in three parts. A run "ends" when not every lap is finished or one `off_map` occurs. The simulator's "noise" line (at least 5 % no-op moves) is not part of it: it depends on the seed (H81).

1. *The long run.* 8 seeds x 125 laps, each with every lap finished, 0 `off_map` and at most one timed-out leg; stalls are printed, not judged. (Seeds 4 to 39 of the first draft: no run ended, one had a stall and one a timed-out leg that worked on the second try, so asking for none would refuse a sound draft about one time in five `[ran, review]`.) 125 laps of 13.9 s are 29 minutes of walking, the length of the phase 1 gate. It also prints mean and longest time of each leg.
2. *Every surface 1 px off.* The simulator walks on the draft's own ground, so a row read wrongly is wrong in the map and in the ground alike, and part 1 cannot see it. So: 20 laps with seeds 0, 1 and 2 for each surface, once with its ground 1 px higher and once 1 px lower, the map unchanged. A surface that ends a run this way is listed with the leg: "The leg from stop 6 to stop 7 only works if the surface middle left is exactly at y 31." When `seen` of that surface is "trace" or "both", this is a line in the report. When it is "picture", `prove` fails: read the row again, or change the route.
3. *Every node 1 px off.* 20 laps with seeds 0, 1 and 2 for each node, moved 1 px left, right, up and down, the ground unchanged. A shift that ends a run fails `prove`: "With the node (88, 24) moved 1 px up the run ends on the leg to stop 7." A route that hangs on one pixel of one mark will not survive the game.

Repairs for 2 and 3, in this order: another order of the stops, so that no leg needs the weak place; a surface's end nodes moved further inwards or one more node on it (`node_xs`, §2.4); another stop. After each repair the whole `prove` runs again, because a change that mends one place can break another.

The parts run in several processes at once (`--jobs`). Here part 1 takes about 25 s of computing per seed, and parts 2 and 3 together 642 runs, about 4 minutes with 12 processes.

Why 125 laps and why three seeds: drafts of this map without nodes on some surfaces passed 20 laps with one seed and ended `off_map` after 8 to 11 laps with another; and one node shift of an earlier draft passed with seed 0 and ended the run with seeds 1 and 2 `[ran]`.

**B. Better or worse (a number).** `score_plan(plan, draft, walk_s, lock_s, targets, hits_to_kill, *, moves_to=None) -> PlanScore`:

- `lap_s` = mean lap of `prove` (`walk_s`) + sum of `attacks` x `lock_s` + expected move attacks x `lock_s`. Expected move attacks = the sum over stops of move_attack x moves_to[i], the mean number of moves on the way to stop i; moves_to None counts 1 for every stop, a lower bound.
- `coverage` = spawns within reach of a stop with attacks / all spawns.
- `kills_per_lap` = sum over stops of min(`spawn_points`, `attacks` x `targets` / `hits_to_kill`) x min(1, `lap_s` / 7.56).
- `kills_per_hour` = 3600 / `lap_s` x `kills_per_lap`; `ceiling` = 3600 / 7.56 x all spawns (R1b §1b); `score` = their quotient, 0 to 1.

The rule follows from it: a spawn point holds at most one monster, so a lap of three waves collects one wave, not three. Therefore *a stop or an attack is worth adding only when its kills divided by its seconds exceed the plan's present kills per second*. Full coverage is not a goal in itself. Laps under 7.56 s gain nothing.
Use the score to rank plans for one map and class. It is not an EXP forecast; M12 (EXP per hour of real runs) settles between plans, and measured lap and lock times replace the estimates.

### 2.7 Choice of the first map

*Identification* `[ran]`. R1g could not name the live map. Its minimap (162 x 61) and the median of `data/recordings/wild_boar_land_rune_2026-12-14` have the same size, and at zero shift 9 % of pixels differ by more than 25 grey levels, against 37 % or more at every 1 px shift. Platforms, both portals and the NPC mark coincide. The monsters in the live picture are boars. The character's name plate is the same in the full-screen pictures of that day.

*Facts.* Wild Boar: level 55, 8,000 HP, 187 EXP (https://maplestorywiki.net/w/Wild_Boar, no date for the server version; StrategyWiki agrees, search summary). Map: Perion, monsters "Wild Boar" and "Terrified Wild Boar", portals to Dusty Wind Hill and Wild Pig Land (https://maplestorywiki.net/w/Wild_Boar_Land). Terrified Wild Boar's level: not looked up.

| Map | For | Against |
|---|---|---|
| **Wild Boar Land (chosen)** | She stands on it; level gap 2 gives 1.1x EXP (R1b §1f), at least 1x up to level 65; every surface teleport-reachable; 20 minutes of recorded play there, also the only rune recordings, so readers, runes and route are tested on the same map | Below level 60, so not a private copy: more ends by `other_player`. Lap about two waves |
| Silent Swamp | nearest level | guide calls it hard below 60; hidden portal; travel |
| Ice Valley II, Desert Of Serenity | private copy; the second is flat | gap 12 to 27 levels; travel; no picture |

*When to leave it:* at level 66 the gap passes 10. The Desert Of Serenity is the next candidate from about 75 to 80; what lies between is open (O-3).
*If other players end too many runs,* that is a report for Hong, not a reason to weaken the rule.

### 2.8 The first map's files

Scale: 16.0 game px per minimap px both ways, from R1g's picture: the stairs are 90 px apart sideways and 60 px in height, and 5.63 and 3.75 px on the minimap. Cross-check: a sideways teleport of 19 minimap px, 63 of 105 recorded side jumps here `[ran]`, is 304 game px, and the wiki says 300. This is a first M7 value from pictures; B9 confirms it.

| Surface (node line) | x | Seen | `node_xs` (empty = by the rule) |
|---|---|---|---|
| top, y 5 | 19 to 75 | picture only: nobody stood there in the recording | |
| left plateau, y 19 | 1 to 75 | both | 3, 16, 34, 48, 69 |
| middle left, y 31 | 36 to 75 | both | 38, 63, 69 |
| floor, y 50 | 1 to 135 | both | |
| middle right, y 35 | 86 to 130 | both | 88, 124, 128 |
| right plateau, y 18 to 19 | 99 to 117 | both | 102, 115 |
| step, y 16 | 86 to 92 | both | |
| step, y 13 | 80 to 87 | both | 82, 86 |
| step, y 9 | 75 to 81 | picture | 77, 80 |
| rock, y 15 | 118 to 133 | both | 119, 124, 132 |
| step, y 24 | 87 to 92 | picture | 88, 89 |
| step, y 28 | 81 to 88 | picture | 87, 88 |
| step, y 20 | 92 to 98 | both | none possible: all of it is in a rope's keep-out |
| right floor, y 46 | 137 to 160 | both | |
| ledge, y 31 | 8 to 19 | both | |
| right-hand steps, y 16, 20, 24, 28 | 132 to 137, 137 to 143, 143 to 149, 149 to 154 | 24: both, the others: picture | y 28 none possible: all of it is in a rope's keep-out |

`src/route/sim` ground used for the first draft: all rows above but the last; U4b added that one. Rope columns from the picture, x 23, 56, 96 and 106 confirmed by reads on the rope (read x 22, 55, 95, 105).

U4b corrected three rows from the recording: left plateau (1, 19) (30, 19) (32, 18) (41, 18) (46, 19) (75, 19); rock (118, 15) (124, 15) (125, 14) (133, 14); right plateau (99, 18) (104, 18) (105, 19) (117, 19). The nodes at x 34, 132 and 102 move with them. No stop moves (the runs with these rows: `notes/DES-B8R2.md`, part 3, question 3).

**`wild_boar_land.csv`** (56 nodes, 6 stops; the measured draft of U4b with the stops of its review, `notes/B8-U4bR.md`; = the fixture and `maps/`):

```
# minimap_size=162,61
nodetype,pos_in_minimap,can_fall,fall_dist_exceeds_vertical_tp,is_left_platform_edge,is_right_platform_edge
blue_node,"(64, 5)",TRUE,FALSE,FALSE,FALSE
blue_node,"(64, 19)",TRUE,FALSE,FALSE,FALSE
blue_node,"(114, 35)",TRUE,FALSE,FALSE,FALSE
blue_node,"(114, 50)",FALSE,FALSE,FALSE,FALSE
blue_node,"(64, 50)",FALSE,FALSE,FALSE,FALSE
blue_node,"(64, 31)",TRUE,FALSE,FALSE,FALSE
orange_node,"(21, 5)",TRUE,FALSE,TRUE,FALSE
orange_node,"(39, 5)",TRUE,FALSE,FALSE,FALSE
orange_node,"(48, 5)",TRUE,FALSE,FALSE,FALSE
orange_node,"(73, 5)",TRUE,FALSE,FALSE,TRUE
orange_node,"(3, 19)",TRUE,FALSE,TRUE,FALSE
orange_node,"(16, 19)",TRUE,FALSE,FALSE,FALSE
orange_node,"(34, 18)",TRUE,FALSE,FALSE,FALSE
orange_node,"(48, 19)",TRUE,FALSE,FALSE,FALSE
orange_node,"(69, 19)",TRUE,FALSE,FALSE,TRUE
orange_node,"(38, 31)",TRUE,FALSE,TRUE,FALSE
orange_node,"(63, 31)",TRUE,FALSE,FALSE,FALSE
orange_node,"(69, 31)",TRUE,FALSE,FALSE,TRUE
orange_node,"(3, 50)",FALSE,FALSE,TRUE,FALSE
orange_node,"(16, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(34, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(49, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(75, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(93, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(111, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(132, 50)",FALSE,FALSE,FALSE,FALSE
orange_node,"(133, 50)",FALSE,FALSE,FALSE,TRUE
orange_node,"(88, 35)",TRUE,FALSE,TRUE,FALSE
orange_node,"(124, 35)",TRUE,FALSE,FALSE,FALSE
orange_node,"(128, 35)",TRUE,FALSE,FALSE,TRUE
orange_node,"(102, 18)",TRUE,FALSE,TRUE,FALSE
orange_node,"(115, 19)",TRUE,FALSE,FALSE,TRUE
orange_node,"(88, 16)",TRUE,FALSE,TRUE,FALSE
orange_node,"(89, 16)",TRUE,FALSE,FALSE,TRUE
orange_node,"(82, 13)",TRUE,FALSE,TRUE,FALSE
orange_node,"(86, 13)",TRUE,FALSE,FALSE,TRUE
orange_node,"(77, 9)",TRUE,FALSE,TRUE,FALSE
orange_node,"(80, 9)",TRUE,FALSE,FALSE,TRUE
orange_node,"(119, 15)",TRUE,FALSE,TRUE,FALSE
orange_node,"(124, 15)",TRUE,FALSE,FALSE,FALSE
orange_node,"(132, 14)",TRUE,FALSE,FALSE,TRUE
orange_node,"(88, 24)",TRUE,FALSE,TRUE,FALSE
orange_node,"(89, 24)",TRUE,FALSE,FALSE,TRUE
orange_node,"(87, 28)",TRUE,FALSE,TRUE,FALSE
orange_node,"(88, 28)",TRUE,FALSE,FALSE,TRUE
orange_node,"(139, 46)",FALSE,FALSE,TRUE,FALSE
orange_node,"(146, 46)",FALSE,FALSE,FALSE,FALSE
orange_node,"(158, 46)",FALSE,FALSE,FALSE,TRUE
orange_node,"(10, 31)",TRUE,FALSE,TRUE,FALSE
orange_node,"(17, 31)",TRUE,FALSE,FALSE,TRUE
orange_node,"(134, 16)",TRUE,FALSE,TRUE,FALSE
orange_node,"(135, 16)",TRUE,FALSE,FALSE,TRUE
orange_node,"(139, 20)",TRUE,FALSE,TRUE,FALSE
orange_node,"(141, 20)",TRUE,FALSE,FALSE,TRUE
orange_node,"(145, 24)",TRUE,FALSE,TRUE,FALSE
orange_node,"(146, 24)",TRUE,FALSE,FALSE,TRUE
```

*Why six stops.* With the spawns counted from the pictures (39 in all) two of the seven stops of the first plan, (110, 19) and (45, 31), held one spawn each and cost more time than they brought (§2.6). One column at x 64 (y 5, 19, 31, 50) and one at x 114 (y 35, 50) reaches the same 21 spawns in a lap of 17.9 s instead of 23.7 s.

The next three paragraphs are about the first draft (46 nodes, 7 stops); its reasons for the order and the end nodes hold for the six stops too. `prove` made the same 1 px shifts for the final files, 3 seeds of 20 laps each: no run ended.

*Why this order of the stops and these nodes.* The first draft went (45, 5), (45, 31), (64, 50), (114, 50), (114, 35), (110, 19), (64, 19), with nodes at (73, 19), (73, 31) and (89, 35). Its last leg crossed the stairs in the middle by a sideways teleport from y 35 to y 31, exactly the 4 px that `side_teleport_land_dy_px` allows. So one surface or one node 1 px off could end the run on the leg to stop 7. This draft reaches (64, 19) from the top surface instead, and the end nodes at x 69 and 88 leave the route graph no crossing between the middle surfaces and the stairs. Every node can still be reached from stop 1 and left towards it `[ran]`, so no node is cut off from a rune trip. It also avoids the one place where simulator and game are known to differ: the simulator lands the first teleport of that crossing on (92, 20), a player in the recording landed on (81, 13). The first draft is the **weak draft** of U4's tests.

*Everything 1 px off* `[ran]`. Each of the 46 nodes moved 1 px left, right, up and down with the ground unchanged, and each of the 15 surfaces with its ground 1 px higher and 1 px lower with the map unchanged; 20 laps each, seeds 0 to 7. "0 of 8" = none of 8 runs ended.

| Surface | Nodes | Node shifts: runs that ended | Ground 1 px higher | Ground 1 px lower | Timed-out legs, stalls |
|---|---|---|---|---|---|
| top, y 5 | 5 | 0 of 160 | 0 of 8 | 0 of 8 | 0, 0 |
| left plateau, y 19 | 6 | 0 of 192 | 0 of 8 | 0 of 8 | 0, 0 |
| middle left, y 31 | 4 | 0 of 128 | 0 of 8 | 0 of 8 | 0, 0 |
| floor, y 50 | 11 | 0 of 352 | 0 of 8 | 0 of 8 | 0, 0 |
| middle right, y 35 | 4 | 0 of 128 | 0 of 8 | 0 of 8 | 0, 0 |
| right plateau, y 18 to 19 | 3 | 0 of 96 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 16 | 2 | 0 of 64 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 13 | 2 | 0 of 64 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 9 | 2 | 0 of 64 | 0 of 8 | 0 of 8 | 0, 0 |
| rock, y 15 | 3 | 0 of 96 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 24 | 2 | 0 of 64 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 28 | 2 | 0 of 64 | 0 of 8 | 0 of 8 | 0, 0 |
| step, y 20 | none | - | 0 of 8 | 0 of 8 | 0, 0 |
| right floor, y 46 | none | - | 0 of 8 | 0 of 8 | 0, 0 |
| ledge, y 31 | none | - | 0 of 8 | 0 of 8 | 0, 0 |

*Time of the legs* of the first draft (seeds 0 and 5, 125 laps each): to stop 2 1.1 s on average, to stop 3 4.4 s (longest 8.7 s), to stop 4 1.3 s, to stop 5 1.9 s, to stop 6 2.1 s, to stop 7 1.1 s, to stop 1 2.0 s. The leg to stop 3 is the slowest because it goes down to the floor and up again. Final files (8 seeds of 125 laps, 0 timed-out legs, 0 stalls), to stop 1 to 6 on average: 1.3, 0.6, 4.1, 0.6, 2.1, 0.6 s; the longest leg 7.4 s.

**`wild_boar_land.ropes.json`**

```json
{"format":"helix-ropes","version":1,"minimap_size":[162,61],"ropes":[{"x":55,"top_y":5,"bottom_y":19},{"x":23,"top_y":19,"bottom_y":50},{"x":56,"top_y":31,"bottom_y":50},{"x":82,"top_y":28,"bottom_y":50},{"x":96,"top_y":20,"bottom_y":35},{"x":106,"top_y":35,"bottom_y":50},{"x":153,"top_y":27,"bottom_y":46}]}
```

**`wild_boar_land.kanna.farm.json`**, stops in the order of the CSV. All numbers but the positions are first values.

| Stop (from 1) | pos | attacks | face | spawn_points | Why this face |
|---|---|---|---|---|---|
| 1 | (64, 5) | 2 | left | 3 | spawns at x 47 and 58 to the left, 69 to the right |
| 2 | (64, 19) | 2 | left | 3 | the plateau goes on to x 1 |
| 3 | (114, 35) | 2 | left | 6 | the longer side |
| 4 | (114, 50) | 2 | left | 4 | the longer side, and the next leg goes left |
| 5 | (64, 50) | 2 | null | 3 | arrives from the right, so she faces left already |
| 6 | (64, 31) | 2 | left | 2 | the surface goes on 28 px to the left, 11 to the right |

`spawn_points` follow from the counted spawns (U4b: 39 in all) and the even spread of §2.4. `place` [], `move_attack` 0.0, `portals` [[5, 19], [157, 46]], `safe_spot` null, scale 16.0.
- *Two attacks:* hits of about 600 to 800 can be read in the pictures of 2026-12-14, when she was level 51 (read by eye, rough), so one six-hit cast does about 4,000 of 8,000 HP. Oni's damage comes on top.
- *`move_attack` 0.0 first,* so the first runs show the plain loop; the second plan to compare by M12 is 0.5.
- *Score with guesses* (lock 0.7 s, the 39 counted spawns, 6 targets, 2 casts to kill): lap 17.9 s, 21 kills a lap, 4,234 an hour of a ceiling of 18,571, score 0.23, coverage 0.54. Arithmetic, not a forecast. It says that walking (9.5 s) and killing (8.4 s) take about half of the lap each.

She hangs on the rope at x 96 now. The rope rule (H88) takes her off it at the start of the first leg; nothing special is needed.

### 2.9 Another class: a Hero (one flash jump), no engine change

1. Same CSV, own farm file: `python tools/map_setup.py farm --map maps/wild_boar_land.csv --class hero` writes `wild_boar_land.hero.farm.json`. Attack counts, `face` and reach differ; `place` could name a skill of its kit with `lives="placed"`.
2. The validator calls `check_legs` with the graph of Hero's `MoveSet`. Today `params_for` answers `Failure` for `AIR_JUMP` and `UP_JUMP` ("not built"), so `build --class hero` stops with that sentence.
3. Once B10's kinds are built and Hero's up jump does not reach the 14 to 19 px between these surfaces, `check_legs` names the legs. Then the map gets a second CSV with a route Hero can walk, `wild_boar_land_hero.csv`: a rotation belongs to a CSV, and a farm file cannot change it.

Nothing in `plan.py`, `map_draft.py`, `plan_score.py` or `map_setup.py` names Kanna, a teleport or a skill; class facts come from `CLASS_TABLE`, `MoveSet` and `ActiveKit`. A test (U3; U4 adds the tool) greps the four files for "kanna" and "teleport"; the tool's help text therefore says `--class <key>`.

### 2.10 Error and stop paths

| What | Result |
|---|---|
| Farm file missing, damaged, other class, other map version | `Failure`; the run ends before the first key, exit 5, `farm_file` (B6, step a) |
| Problems from `validate_farm` | the same, all listed, at most 20 |
| Live minimap size differs from `plan.minimap_size` | step a, B6: "this farm file is for a 162x61 minimap, the game shows 162x82" |
| `minimap_size` of the farm file and of the CSV comment differ | impossible after `build` (the hash covers the comment); `farm` refuses a CSV without the comment |
| Rope file damaged | the session refuses already, before step a |
| Another map of the same size | not noticed: the map has no name in this minimap style (R1g). She would be `off_map` or `no_way` soon. Open fact O-4 |
| Disk full while saving | `Failure`; temporary file removed; the old file is untouched |

## 3. Traps in the code it touches

- `PathGraph._findClosestNode`: order of the CSV rows can change edges. `build` writes `ordered_local_ids` order through `write_editor_nodes`, so the editor's load and save keeps the graph.
- `Node.uuid` and `node_id_counter`: new at every load, never in a file. `read_editor_nodes` does not count them up; use it in the tool, and `CSVParser` only through `MapleAgent.loadMap`.
- `rope_finder.find_ropes`: `GROUND_GREY_MIN` 180 and `BACKGROUND_GREY_MAX` 120 fit bright platforms on dark ground. On Wild Boar Land it returns `[]` for the live picture and for the median of 61 frames `[ran]`. An empty answer is not "no ropes".
- `RopeMark.x` is the drawn column; the character on it reads x - 1. The keep-out (`KEEP_OUT_X_PX` 5) is counted from the read x and is larger than the walker's zone (2).
- `src/route/sim/run.py` takes the rope file beside the `--map` CSV by its stem, and runs **without ropes and without a word** when it is absent. `prove` checks first that the rope file exists when the draft has ropes. This unit fell into it once.
- `sim.run --map` without `--terrain` runs on another ground without a refusal (its default is Fossil Foundry 2's) and prints meaningless results `[ran]`; `prove` always passes both.
- The step y 20, x 92 to 98 lies wholly in the keep-out of the rope at x 96, so it can have no node. The steps at y 13, 16, 24 and 28 beside it must have nodes, else a fall from it ends the run.
- `MapEditor._writeTo` changes the CSV's bytes on any save, so the hash changes: `restamp` (P1), the main tab does it itself in P2 (B7 E2).
- `maps/` and `data/` are gitignored. The first map also goes to `tests/fixtures/`, as Fossil Foundry 2 does, or no test can use it.
- `# minimap_size=` is written "162,61", not as a tuple.
- `data/recordings/*` pictures are the minimap only; `data/runes/capture/*` pictures are the whole monitor with Hong's other windows. Never copy the second into a fixture or a report.

## 4. Build plan

Order: U1; then U2 and U3, side by side; U4; U4b; U5. A unit starts when everything it waits for is merged; there are no stand-ins for modules of other subsystems, because `src/` cannot import a module that does not exist.

| Unit | Waits for |
|---|---|
| U1 | nothing |
| U2 | U1, B3 U2 (`ActiveKit`), B10 c1 (`check_legs`) |
| U3 | U1, B10 a (`WALK_LINK_PX`, the class table) |
| U4 | U2, U3, B3 U2 (`kit_for`), B1a U4 (`load_pictures`), B6a 1 (`STATE_DIR`) |
| U4b | U4 |
| U5 | U2, B6b 3, B2b F6 |

| Unit | Files | Interfaces | Tests first (each fails before the code) | Done | Stand-ins | Subtle | ~tokens |
|---|---|---|---|---|---|---|---|
| **U1** farm file | `src/farm/plan.py`, `tests/farm/test_plan.py` | §4.11 names, `farm_path_for`, `csv_sha256`, `default_plan`, `read_farm_file`, `restamp` | `test_round_trip`; `test_hash_ignores_line_endings`; `test_changed_map_is_refused`; `test_other_class_is_refused`; `test_unknown_key_names_it`; `test_bad_entries_are_listed_together` (bool as int, attacks -1, move_attack 1.5, place twice); `test_stops_must_match_index_and_pos`; `test_stop_for_lap_0_and_wrap`; `test_restamp_keeps_or_refuses`; `test_a_file_with_an_old_hash_can_be_read_and_restamped` (write a plan, change a comment in the CSV: `load_farm_file` fails, `read_farm_file` succeeds, `restamp` and save, `load_farm_file` succeeds); `test_failed_write_keeps_the_old_file`; a test compares `plan.py`'s own `"blue_node"` constant with `map_format.BLUE_NODE` | tests green, `check.py --full` | none | yes: a write that must not lose data | 60k |
| **U2** validator | `src/farm/plan.py`, `tests/farm/test_validate_farm.py` | `validate_farm`, `farm_notes` | one test per row of the table in §2.2, on Fossil Foundry 2, each of which checks that the text names the place and the repair; `test_fewer_than_two_stops_is_a_problem` (0 and 1 stop: exactly one `Problem`, its text contains "at least two"; 2 stops: none); `test_up_from_portal` with distance 10 refused and 11 allowed; `test_down_link_at_portal_is_fine`; `test_empty_kit_skips_attack_rules`; `test_placed_skill_not_active_is_a_note`; `test_island_is_a_note`; `test_made_up_class` | the same | none: the tests fill the real `ActiveKit` of B3 | no | 80k |
| **U3** draft and score | `src/farm/map_draft.py`, `plan_score.py`, tests | §2.4, §2.6, `spawn_points_for` | `test_nodes_end_marks_and_spacing`; `test_blocked_node_moves_to_free_x`; `test_gap_without_free_x_is_reported`; `test_node_xs_are_used_as_given` (and `()` gives no node and a gap); `test_node_xs_off_the_surface_or_blocked_fails`; `test_stop_off_surface_fails`; `test_surface_without_node_is_a_gap`; `test_score_never_above_one_monster_per_point`; `test_extra_stop_that_costs_more_lowers_score`; `test_spacing_is_the_same_for_a_class_with_a_longer_move` (a made-up class with a usual jump of 30: nodes at most 18 px apart, one floor stays one platform); `test_no_class_names_in_these_files` (`plan.py`, `map_draft.py`, `plan_score.py`; U4 adds `tools/map_setup.py` to the list) | the same | none | no | 75k |
| **U4** tool | `tools/map_setup.py`, `tests/tools/test_map_setup.py`, `tests/fixtures/wild_boar_land.{draft.json,csv,ropes.json,ground.json,kanna.farm.json}` (the present draft; U4b replaces these five) and `tests/fixtures/drafts/{two_gaps,weak}.draft.json` (test data, never changed: the draft of §2.8 as it stands, and the first draft) | §2.5, §2.6 A. With OUTLINE (H213): `check` runs `complete` and prints its open pairs as failures (an agent answers them in `node_xs`); `prove` part 3 moves only outlined nodes; `coverage_gaps` stays | `test_restamp_refuses_a_changed_minimap_size` (the CSV's `# minimap_size` differs from the farm file's: exit not 0, the farm file unchanged); `test_build_then_load_has_no_problem`; `test_build_gives_the_csv_of_the_fixture`; `test_check_lists_a_row_the_trace_contradicts_by_1_px`; `test_check_ignores_rope_reads_single_stays_and_the_step_of_a_surface`; `test_prove_fails_without_nodes_on_a_surface` (`node_xs` of the rock at y 15 set to `()`: the gap is named and the long run ends `off_map`, seed 3, after 1 lap; every seed from 0 to 7 ends within 43 laps); `test_prove_lists_a_surface_that_must_be_exact` (the weak draft of §2.8, middle left 1 px higher, seed 0: a line that names stop 7 and "middle left"; with `seen` "picture" instead `prove` fails); `test_prove_fails_when_a_node_shift_ends_the_run` (the weak draft, node (88, 24) 1 px up, seed 0); `test_prove_accepts_one_timed_out_leg_and_refuses_two` (made-up run results); `test_prove_names_open_gaps_and_still_walks` (the draft as it stands: right floor and ledge are named, `prove` fails, the walk passes); `test_prove_refuses_missing_rope_file`; `test_install_needs_a_pass_for_these_bytes`; `test_install_does_not_overwrite`; `test_wild_boar_land_walks_125_laps` (slow, seed 0). The data: `test_prove_fails_without_nodes_on_a_surface` and `test_prove_names_open_gaps_and_still_walks` use `two_gaps`; the two weak-draft tests use `weak`; only `test_build_then_load_has_no_problem`, `test_build_gives_the_csv_of_the_fixture` and `test_wild_boar_land_walks_125_laps` use `wild_boar_land`, and they hold no number of this map (no node count, no lap time) | tests green, `check.py --full` | none | no | 90k |
| **U4b** first map | the draft in `data/farm/drafts/`, the five `wild_boar_land.*` fixtures, `maps/` through `install` | none | No new code. (1) Count the spawns first and by itself, from `data/runes/capture/wild_boar_land_2026-12-14/` of the main checkout (1,200 pictures, one a second): at least 20 pictures per surface that show all of it, spread over the folder. These pictures show the whole monitor: cut the game window out in your scratch folder, never copy one into a fixture, a note or a report. (2) Correct the three rows of §2.8 and add the open surfaces: right floor and ledge by the rule (`node_xs` null), the four right-hand steps from `look` on `data/recordings/wild_boar_land_rune_2026-12-14`. (3) `check` until it lists no row, `prove` until all three parts pass, `install`. Every `prove` takes the suite lock of `_build-rules.md`. | no open surface but the ones wholly in a rope's keep-out; `check` lists no row; `prove` passes; report with the time of each leg and the counted spawns; the five fixtures replaced, `tests/tools/test_map_setup.py` green without a change; the three files in `maps/` of the main checkout | none | no | 60k |
| **U5** wiring | `run_start_checks` call site (B6), sentence texts | `farm_notes` into the log | `test_farm_file_problems_end_before_the_first_key` in the farm simulator | needs B2b and B6b; done by whichever lands last | `StartParts` by hand | no | 30k |

**U6** dropped (ruling on TEXT272d-D1): the farm points are edited in B7's window, unit E2; its score line, spawn points and restamping went there.

**Only in the game** (each has the simulator check before it): that every surface carries her at the row given; that a teleport up passes through the left plateau's rock from y 31 (one such move, y 31 to 19 at x 47, is in the recording); that a teleport down works from the plateaus (`can_fall` TRUE is assumed, no clear case recorded); the portal distance (kept away from, not tested); the lap time with attacks. First, without a key: `check` of the draft against the trace lists no row. Then one watched lap (`python -m src.route.walk --map maps/wild_boar_land.csv --supervised --laps 1`): its first leg shows whether the top surface is at y 5, where nobody stood in the recording. A still read that differs from the draft's row by 1 px stops the test and corrects the draft. Then the first run: 3 minutes, agent-watched, as §7 step 2. An `off_map` end there is a map fault: the place it names gets a surface, then `prove` again.

## 5. Open facts

| Id | Open | Safe value now | Settled by |
|---|---|---|---|
| O-1 | Can she teleport down from the two plateaus? | TRUE in the CSV; when a teleport down does nothing the walker plans again, and the leg times out (exit 13 after three) | first watched run; else `can_fall` FALSE and a route that goes over the ends |
| O-2 | Spawns per surface | 11 px rule | U4b, by counting |
| O-3 | Map between level 66 and about 75 | none | later unit; not needed in P1 or P2 |
| O-4 | Two maps with one minimap size | not noticed | P3, several maps: compare the live median with the draft's `minimap.png` |
| O-5 | How near a portal Up acts | 10 px | O12, not tested on purpose |
| O-6 | Attack reach and lock | 19 px, 0.7 s, in the score only | M6, M7 |
| O-7 | Do other players come to this map often? | accept | `other_player` ends in the phase 1 log |

None blocks another unit.

## Proposed shared changes

1. **New function, no rename:** `farm_notes(plan: FarmPlan, rg: RouteGraph, kit: ActiveKit) -> list[str]` in `src/farm/plan.py`, owner B8, pure. Somebody must log its lines after `validate_farm` returned an empty list; §4.8 asks for one of them ("one line at the start names them") but no name carries it. Proposed caller: B2, in `FarmExtras.ready()`, right after `run_start_checks` returned the plan.
2. **`load_farm_file` finds the CSV itself:** it is `path.parent / plan.map_csv`. The signature stays. B2 and the GUI must not keep farm files in another folder than the CSV.
3. **§4.8's "attack the kit does not have"** is read as: unknown to the class, or no active attack while attacks are asked for. A placed skill that is only not active at this level is a log line. The text of §4.8 could say so.
