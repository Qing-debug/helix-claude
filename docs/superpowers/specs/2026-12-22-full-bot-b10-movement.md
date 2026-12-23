# DES-B10: movement for every class (buildable design)

Base: design 3c6aa6b on `p2-design` (§4.12, §4.11 "Classes and their moves", §4.10 last two points, §8.2 C8); code read at `p2-bot` 95f18e6; corrected after review DES-B10R against 3be639d. Names of §4.11 are used as written there and not repeated here. **[run]** = I ran it, **[read]** = read in the code, **[inf]** = deduced.

## 1. Scope, inputs, gives and takes

In: `src/classes/{moves,kanna_moves,table}.py`; the split numbers; `params_for`; `SideRule`; `check_legs` with the refusal in `session.py`; the kinds in the planner; measuring tool, preview, viewer texts, sim report. Built kinds: side `none`, `teleport`; up `none`, `teleport`; down teleport, drop. Not in: keys and `SimLink` (B4), kit rows (B3), app pickers beyond the one existing list (B7), refusal `not_measured` (B6), farm validator (B8), any air jump or up jump (2.8, "later").
C8 opens the seven frozen route files once. **`walker.py` and `moves.py` need no change** (2.3, 2.6).

| Name | Direction | Module | Thread | Notes |
|---|---|---|---|---|
| all names of §4.11 "Classes and their moves" | gives | as in §4.11 | import time; route-run; Tk for the editor | pure, no clock; px = whole minimap px once inside `MovementParams` |
| `class_data_of(character: CharacterClass) -> ClassData \| None` | gives (own) | `src/classes/table.py` | any | by exact type, like `route_tab.classKey` |
| `unsourced(moves: MoveSet) -> tuple[str, ...]` | gives B6 (own) | `src/classes/moves.py` | any | names whose `source` is `None`, only of kinds that are not `none` |
| `numbers_used(rg, stops) -> frozenset[str]` | gives B6 (own) | `src/route/leg_check.py` | route-run | the number names the legs of the rotation rest on (2.5). B6's rule: `set(unsourced(moves)) & numbers_used(rg, stops)` not empty → `not_measured` |
| `params_of(character) -> Result[MovementParams, str]` | gives (own) | `src/route/params.py` | any | first row of the character's class; a type without an entry → `Success(MovementParams())` |
| `phases_for(moves, name, reps)`, `Phase`, `numbers_from(samples, took_s, measurement_id)` | gives B9 (own) | `src/route/harness/measure_moves.py` | any | phases of M5 (2.7) |
| `KANNA_KIT` | takes from B3 | | | until B3's U1, `ClassData.kit` is annotated `tuple[object, ...]` and Kanna's is `()`; U1 sets both |

## 2. The design

### 2.1 Class data (`src/classes/`, a leaf)

- `moves.py`: the types of §4.11, `NO_SIDE: SideMove` and `NO_UP: UpMove` (kind `none`, every number `MoveNumber(0, "none")`), `NUMBER_NAMES` = `side.usual_px`, `side.shortest_px`, `side.longest_px`, `side.time_s`, `side.land_dy_px`, `side.rise_px`, `up.reach_px`, `up.time_s`, `down_teleport_px`, `walk_px_per_s`; `unsourced`; `moves_for`.
- `moves_for(data, level, measured)`: `level None` → `data.moves[0]`; else the last row with `from_level <= level`; level below the first row → `Failure("<name> has no moves before level <n>")`. Then each entry of `measured` replaces its number (`dataclasses.replace`, nested for `side.`/`up.`). A name not in `NUMBER_NAMES` → `Failure("unknown move number '<x>'; known: ...")`. `side.rise_px` for a class whose `rise_px` is `None` → the same Failure. A number of a kind `none` is replaced and ignored (a profile keeps its numbers when the level is set lower).
- `kanna_moves.py`: `KANNA_MOVES = (MoveSet(from_level=10, ...),)`. One row: her teleport is a 1st job skill (level 10, R2b table) and Helix uses nothing she gets later (the up jump of level 60 is not built; adding it as a row now would make `params_for` refuse her from 60 on).

| Number | Value | `source` |
|---|---|---|
| `side`: teleport, `usual_px` / `shortest_px` / `longest_px` | 19 / 18 / 19 | `H3, H37` / `H103` / `H103` |
| `side.land_dy_px` | 4 | `H103` (QB282) |
| `side.time_s`, `up.time_s` | 0.55 | `params.py estimate` |
| `up`: teleport, `reach_px`; `down_teleport_px` | 23; 23 | `H3, H37` |
| `walk_px_per_s` | 12.5 | `H81` |

- `table.py`: `ClassData`, `CLASS_TABLE = {"kanna": ClassData("kanna", "Kanna", Kanna, KANNA_MOVES, ())}`, a plain dict (tests use `monkeypatch.setitem`), and `class_data_of`. Rule, tested for every entry: `character.max_horizontal_traversal_dist == first row side.usual_px` (0 for `none`), `character.max_vertical_traversal_dist == max(up.reach_px, down_teleport_px)` of the first row, rows sorted by `from_level`, key equals the dict's key.
- `CharacterClass.movement_type` is read by nothing (R3c, run); leave it.

### 2.2 `MovementParams`: new fields (`params.py`)

Added at the end; each default means "as before the split", so `MovementParams(**old_header)` gives the old graph.

| Field | Default | Meaning |
|---|---|---|
| `side_kind: SideKind` | `TELEPORT` | picks the `SideRule` |
| `side_usual_px: int \| None` | `None` = the path graph's horizontal number (19) | becomes `rg.reach_h` |
| `side_s: float \| None` | `None` = `teleport_s` | read through the property `side_time_s` |
| `up_kind: UpKind` | `TELEPORT` | |
| `up_reach_px: int \| None` | `None` = the path graph's vertical number (23) | becomes `rg.reach_v` |
| `up_s: float \| None` | `None` = `teleport_s` | property `up_time_s` |
| `down_teleport_px: int \| None` | `None` = the path graph's vertical number | becomes `rg.down_px`; 0 = drops only |
| `cross_gaps: bool` | `True` | **settles DES-A-F4.** `False` = a number that decides where a side move lands has no source: no gap is crossed |

- **`cross_gaps` is enforced in `RouteGraph`, not in the rules** (2.4), so no present or later rule can forget it, and `SideRule` needs no notion of sources. `params_for` sets it to `all(n.source is not None for n in (usual, shortest, longest, land_dy, rise if not None))` for a side kind that is not `none`, else `True`. `time_s` does not count: a wrong time costs time only.
- `shortest_side_teleport_px` stays the name of the shortest length for every kind (old logs carry it).
- Properties are no fields, so `asdict` and the headers do not see them. `vertical_reach_px(p) -> int | None`: `None` when `up_reach_px` and `down_teleport_px` are both `None`, else their maximum (`validate` refuses one without the other; `params_for` always fills both).

`params_for(moves)`, in this order:
1. Kind not in `_BUILT_SIDE = {none, teleport}` / `_BUILT_UP = {none, teleport}` → `Failure("Helix cannot do an air jump yet")` / `"... an up jump yet"`. The caller that knows the class puts its name in front: `"Hero: Helix cannot do an air jump yet"` (`params_for` gets no name, see Proposed shared changes 1).
2. Fill the fields. `MoveNumber.value` is a float: **every px field becomes an `int`**: usual rounded half up, shortest, `up.reach_px`, `down_teleport_px`, `land_dy_px` rounded down (a small epsilon 1e-9 is added first). `longest_px` is checked and not carried (no built rule reads it; `AirJumpRule` adds its field).
   `walk_px_per_s` = its value. `teleport_s` = `side.time_s` for side `teleport`, else `up.time_s` for up `teleport`, else the default. `up_s` = `up.time_s` unless equal to `teleport_s`, then `None`. `side_usual_px`, `up_reach_px`, `down_teleport_px` always set.
   `walk_under_px` = `usual - arrive_px`: 19 - 2 = 17, which is what QB266 means (a hop that ends within `arrive_px` of the goal is allowed, a shorter goal is walked to). Side `none`: `side_usual_px` 0, `walk_under_px`, `shortest_side_teleport_px`, `side_teleport_land_dy_px` keep the defaults and nobody asks them.
   `rope_blink_tries` = 2 when `up.kind` is `teleport` and `down_teleport_px` is above 0, else 0 (a class that must drop over a marked rope would blink back up from it again and again).
3. `validate`.

`validate` additions. **The field loop must branch before its last `else`**, which asks every non-`int` field for a finite number above 0 and would refuse `None`, a `bool` and a kind [read].
- kinds: a member value of the enum (compare with `in`, see trap T1); `cross_gaps`: `bool`; `side_s`, `up_s`: `None` or finite > 0; `side_usual_px`, `up_reach_px`, `down_teleport_px`: `None` or int >= 0. `up_reach_px` and `down_teleport_px`: both `None` or both given, else `RouteGraph.build` and `__init__` would use different down reaches.
- `side_usual_px` given and side `teleport`: `arrive_px < shortest_side_teleport_px <= side_usual_px` (today a bad mix silently removes every gap link, comment in `params.py`). Up `teleport` with `up_reach_px` 0, or up `none` with one above 0 → `Failure`.
- `rope_blink_tries`: 0 is allowed only when `up_kind` is not `teleport` or `down_teleport_px` is 0. `tests/route/test_params.py` pins that `MovementParams(rope_blink_tries=0)` is refused, and it stays refused.
- `params_for` itself refuses `longest_px < usual_px`.

### 2.3 Split numbers in the graph

`WALK_LINK_PX = 19` in `src/controller/map_format.py`, comment: how maps are drawn, same for every class. `VERTICAL_LINK_PX = 23` beside it: the path graph looks at least this far up and down for every class, because a drop needs no reach. Whether the class can use a link is decided in `_edge_cost` and `down_options`.

| Place | Today | After |
|---|---|---|
| `MapleAgent.__init__` | | new last argument `vertical_reach_px: int \| None = None`, stored |
| `MapleAgent.buildPathGraphFor` | both class numbers | horizontal `WALK_LINK_PX`; vertical `max(VERTICAL_LINK_PX, self.vertical_reach_px, or the class's when None)`. `path_graph.py` itself does not change |
| `terrain.infer_terrain`, `_vertical_links` | `reach_v` for up and down | new last argument `reach_down: int \| None = None` (`None` = `reach_v`), used in the DOWN test. `_walk_links` keeps its parameter `reach_h` (tests pass 30); its docstring says "walk link" |
| `RouteGraph.build` | `reach_h`, `reach_v` from the path graph | `reach_h = params.side_usual_px`, `reach_v = params.up_reach_px`, `down = params.down_teleport_px`, each falling back to the path graph's number on `None`; `infer_terrain(nodes, align_px, WALK_LINK_PX, reach_v, params, down)`. `SIDE_RULES.get(params.side_kind)` is `None` → `Failure` (unit b, with `side_rule.py`) |
| `RouteGraph.__init__` | | same arguments; sets `self.down_px` from `params.down_teleport_px`, `None` → `reach_v`. So `planner._offered` and the tests that build one by hand carry it without a new argument |
| `RouteGraph._edge_cost`, UP | `teleport_s + dx/v` | `None` when `dy > reach_v`; else `up_time_s + dx/v` |
| `_edge_cost`, GAP | `teleport_s` | `side_time_s` |
| `_edge_cost`, DOWN; `planner._go_down` | `down_options(dy, can_fall, reach_v, p)` | same function and signature, the caller passes `rg.down_px` |
| `locate._beyond_end` | `rg.reach_h` | `WALK_LINK_PX` |

**Why the path graph gets the larger of up and down and never less than 23, and `_edge_cost` filters.** `PathGraph._findClosestNode` takes the nearest valid node, so for UP links a larger reach with the too long ones dropped afterwards gives the links of the smaller reach. For DOWN links it gives more: the drops from nodes with `can_fall`, which any class can make and which terrain does not all find. With a path graph of reach 0 a class without a teleport would lose the drop (100,42) to (99,60) of `ff2_marked.csv` and walk round by (88,43), 3.59 s for 1.85 s **[run, DES-B10R]**; on a map where that is the only way down `check_legs` would refuse a map the class can walk. On `ff2_marked.csv` 3 of 32 up/down links come from the path graph alone: (100,42)-(99,60) both ways and (95,43) to (93,24); on `fossil_foundry_2.csv` none of 17 **[run]**; a class whose first row has no way up would lose them if the path graph were built with the class's number and the run's numbers were higher.
Session, simulator and viewer all pass `vertical_reach_px(params)`, so a replay rebuilds the run's graph from the header alone (the lower limit of 23 is applied in one place, `buildPathGraphFor`), whatever level or measured numbers the run had. The trip graph follows by itself: `RunParts.build_path_graph` is the same agent's method and `build_trip_graph` passes `trip_map.rg.params` [read].

Result with the split, prototype by monkeypatch on the fixtures `fossil_foundry_2.csv` and `ff2_marked.csv`, the same on both but for the row with up 14 **[run, corrected by DES-B10R]**; use it as expected values:

| Class | Platforms (before the split, R3c) | Legs of 7 without a path |
|---|---|---|
| Kanna 19 / 23 / 23 | 4 | none |
| teleport 15 (shortest 14), up and down 20 | 4 (10 and 8) | none |
| teleport 30 (shortest 28), 23 / 23 | 4 (3 and 4) | none |
| side `none`, up `none`, down 0 | 4 | 3→4, 4→5 (counted from 1) |
| side `none`, up 14, down 0 | 4 | `ff2_marked`: 4→5; `fossil_foundry_2`: 3→4, 4→5 |
| side `none`, up 23, down 0 | 4 | none |

### 2.4 `SideRule` (`src/route/side_rule.py`)

`SIDE_RULES: Mapping[SideKind, SideRule] = {NONE: NoSideRule(), TELEPORT: TeleportRule()}`. Stateless objects.

`RouteGraph` keeps its names and hands over:

| Method | Body |
|---|---|
| `side_landing(platform, px, sign) -> tuple[int, int] \| None` | `rule.landing(self, platform, px, sign)` |
| `gap_launch(u, v) -> int \| None` | `None` when not `params.cross_gaps`; else `rule.launch(self, u, v)` |
| module function `horizontal_cost_s(dx_px, reach_h, p, *, to_end=False)` | `SIDE_RULES[p.side_kind].cost_s(...)`; name and default stay, tests and `planner` import it |
| `_teleport_links(typed)` | now an instance method: `[]` when not `cross_gaps`, else `rule.links(self, typed)` |
| `is_stop_end` | unchanged, stays here |
| `with_split_ends(ends) -> RouteGraph` (new) | the same graph object, terrain and numbers with other split ends |

`build`: type the path graph's edges as today → `first = cls(graph, ..., frozenset(split))` → `links = first._teleport_links(typed)` → for each `(u, v)` with `sign` from their x add `(platform(u), sign)` and `(platform(v), -sign)` to `split` → final `rg` → price as today, same order (typed edges, links as GAP, then terrain links).

- `TeleportRule` = the bodies of today's `side_landing`, `gap_launch`, `horizontal_cost_s` and `_teleport_links`, moved without a change but for `self`/`cls` → `rg`; the pass loop of `links` uses `rg.with_split_ends(frozenset(ends))` for its growing copy. `links` returns the links only; the ends that `build` adds are the same pairs the loop collected, because a link always runs from an end node outward to the near node (`sign * (near_x - end_x) > 0`) [read].
- `NoSideRule`: `landing` → `None`, `launch` → `None`, `cost_s` → `abs(dx_px) / walk_px_per_s`, `links` → `[]`.
- **Import cycle.** `route_graph` imports `side_rule`; `side_rule` imports `RouteGraph` and `EdgeKind` only under `TYPE_CHECKING`, and `Terrain`, `params` for real. `_sign` moves to `side_rule` and is imported back. The layer line of contract f becomes `"src.route.route_graph : src.route.side_rule"`: import-linter 2.15 (installed) uses `:` for siblings that may import each other (`importlinter/contracts/layers.py`, `_NON_INDEPENDENT_LAYER_DELIMITER`), and it counts `TYPE_CHECKING` imports. **[run]** with a stand-in module: this line keeps all 11 contracts, side_rule on its own lower layer breaks f.

**`None` landings: every reader** (settles n3 of DES-A-R4; basedpyright finds them all, because the return type becomes optional and `src` is in its scope, `tests` are not):

| Reader | With `None` |
|---|---|
| `_edge_cost` GAP (`side_landing(...)[0]`) | return `None` (cannot happen when `launch` keeps its promise "a launch's landing is on v's platform") |
| `_edge_cost` WALK (`to_end`) | `to_end = False`: `landing is not None and landing[1] == platform` |
| `planner._starts` (`to_end`) | the same test |
| `planner._run` | `return _walk(rg, px, goal_x)` before rule 1 |
| `planner.plan_move`, GAP branch | falls to the walk to the launch x |
| `route_preview._landing_horizontal` | cannot happen for a side move the planner chose; treat it as the walk's landing at `aim.x` |
| `TeleportRule.launch`, `.links` | call `self.landing`, typed without `None` |

### 2.5 Planner and `check_legs`

- `_SIDE_MOVES: Mapping[SideKind, MoveKind] = {TELEPORT: MoveKind.TELEPORT}`, `_UP_MOVES: Mapping[UpKind, MoveKind] = {TELEPORT: MoveKind.TELEPORT}`. `_run` rules 1 and 3 and the GAP branch use `_SIDE_MOVES[rg.params.side_kind]`; the UP branch `_UP_MOVES[rg.params.up_kind]`. Kind `none` never gets there: no landing, no launch, no UP edge.
- `_run`, `platform is None`: full reach only when `side_kind == TELEPORT`, else walk. Rule 3 reads `p.side_time_s`.
- `_go_down`: `rg.down_px`. A down teleport is always `MoveKind.TELEPORT`.
- `rope_move` and its callers (`walker._rope_rule`, `trip.Approach.leave_rope`, `sim/recovery._extra_allowed`) stay as they are: with `rope_blink_tries` 0 the first move is `JUMP_OFF` whatever the reach [read], so an up jump's reach cannot become a blink, and neither can the way up of a class that teleports up but not down. For a teleporter whose up and down reach differ, `reach_v` is the up reach; a blink down that is too short costs the two tries and then she jumps off.

`src/route/leg_check.py`, layer `"src.route.moves | src.route.route_preview | src.route.leg_check"`:
- `check_legs(rg, stops, class_name)`: for `i` in order, `a = stops[i]`, `b = stops[(i + 1) % n]`: `next_move(rg, a.minimap_position, b, np.random.default_rng(0))`; a `Failure` → `NoPath(i, (i + 1) % n, f"{class_name} cannot get from stop {i+1} at {a} to stop {j+1} at {b} on this map")`; when `rg.params.cross_gaps` is `False` the sentence ends with " (gaps are not crossed until its side move is measured)". One stop, or two stops at one place: "arrived", no entry. The generator is never drawn from (H87). Ropes never enter (`rg` knows none).
- `numbers_used(rg, stops)`: over `planner._offered(rg).path(a, b)` of every leg: always `walk_px_per_s`; an UP edge adds `up.reach_px`, `up.time_s`; a DOWN edge whose `down_options` has a teleport adds `down_teleport_px`; a WALK or GAP edge, or an UP or DOWN edge between two different x (she lines up, or goes on from the landing, with a side move that a marked end stops; B10-c1R-3), when `side_kind` is not `none`, adds `side.usual_px`, `side.shortest_px`, `side.longest_px`, `side.time_s`, `side.land_dy_px`, `side.rise_px`. A leg without a path adds nothing (it is refused before).

### 2.6 `session.py` (the part that is B10's)

- `CLASSES = {key: data.character for key, data in CLASS_TABLE.items()}`: `test_walk_cli` pins `session.CLASSES == {"kanna": Kanna}`. It is a copy made at import, so a test's `monkeypatch.setitem(CLASS_TABLE, ...)` does not reach it. Therefore `_run` takes `data = CLASS_TABLE[s.character]` (name imported from `src.classes.table`, looked up at the call) and uses `data.character()` and `data.name`; `CLASSES` stays for the callers that list the keys (`walk.py`, `rune_solver/run.py`, `route_tab.classKey`) and for the test that pins it.
- `RunSession(..., moves: MoveSet | None = None)`, last keyword argument.
- `_load_route(map_csv, character, moves=None)`: `params = params_of(character)` when `moves is None`, else `params_for(moves)`; a `Failure` → `Failure(f"{name}: {text}")`; the agent is made with `vertical_reach_px(params)`; `RouteGraph.build(agent.pathGraph, params)`.
- **`_run` calls `_load_route(s.map_csv, character)` with two arguments when `self._moves is None`** and with three otherwise: tests replace `_load_route` by two-argument functions (`test_session.py`).
- Refusal right after `rg, rotation, ropes = loaded`: `bad = check_legs(rg, rotation, data.name)`; when not empty: one `error: <text>` line per entry, `stop_payload = {"reason": "no_way", "error": bad[0].text}`, `return 5`. The cleanup then writes `stop.json` and `ended` carries `"no_way/"`. No event, capture, link or key came before. `RuneRunExtras.stop_keys` is safe before `prepare()` (reads fields that are `None`) [read]. A route that does not load stays as today (exit 5, no `stop.json`).
- `src/gui/route_tab.py`: one entry `"no_way"` in the table of end texts by reason (where `"unreached"` is): "Could not start: this class cannot walk every leg of the map. The console box names the two stops." Check that the reason is looked up before the exit code (5 has a text of its own there).
- `src/gui/gui.py` `_character_class_options` = `{d.name: d.character for d in CLASS_TABLE.values()}`; the "same selection" guard compares, in place of `type(current).__name__`, the name from `class_data_of(current)`, or `""` when there is no character (the start state) or no entry.

### 2.7 Simulator, tool, preview, viewer, editor

- `sim/run.py`: `_CLASSES` goes; its three readers look up in `CLASS_TABLE` at the call (`class_data_of(character)` for the key, `sorted(CLASS_TABLE)` for the choices, `CLASS_TABLE[args.character].character()`); `run_sim(params: MovementParams | None = None)`, `None` → `params_of(character)`; a type without an entry gives the defaults and so the same refusal as today (`test_a_character_class_without_a_registry_key...`). Its two `_load_*agent` helpers pass `vertical_reach_px(params)`. `run_sim` does not call `check_legs`: tests walk maps on purpose that the walker fails on; the farm simulator is a `RunSession` and has the refusal.
- `SimWorld(..., reach_down: int | None = None)` (`None` = `reach_v`), used in `teleport` for `Key.DOWN` only; `run_sim`, `recovery.py` and `tools/route_tab_sim.py` pass `rg.down_px`.
- `report.py`: `_drop_only_edges_used` compares with `rg.down_px`. `SimReport` gets `teleport_down_needed: bool = field(default=True, repr=False)` and `moves_missing: tuple[str, ...] = field(default=(), repr=False)`. Needed = a DOWN edge of `dy <= rg.down_px` lies on the cheapest path of a leg of the rotation; missing = "way up" / "side move" when a leg's path has an UP / GAP edge and no such move was played. Check `abilities`: `(r.teleport_downs > 0 or not r.teleport_down_needed) and (r.drops > 0 or r.drop_only_edges == 0) and not r.moves_missing`; the text stays word for word, with `"; never used: ..."` appended only when something is missing.
- `measure_moves.py`: `--class` (default `kanna`, choices of `CLASS_TABLE`), `--level`. `Phase(prompt: str, moves: tuple[Move, ...])`; `phases_for` gives, in today's order and with today's prompts where `Kanna` becomes `name`: side moves alternating (kind ≠ `none`) then walks; way up (kind ≠ `none`); teleport down one by one (`down_teleport_px > 0`); drops. For Kanna the list equals today's. `_play` = `moves.execute(layer, move, None)`. `numbers_from` is described below. Time from send is kept in `_Session` beside the samples, because the samples' JSON and the keys of `summarize` are pinned by tests; both stay as they are.
- **`numbers_from`** works per phase and leaves out no-ops (2 px or less, by the length named here). It returns the profile lines and sentences to print, for example `"side.usual_px": {"value": 19, "source": "M5 2026-12-23"}`. A phase with no sample left gives no line.

| Phase | Length of a sample | Lines |
|---|---|---|
| Side move | abs(x after - x before) of moves that stayed level (`_FLAT_DY_PX`) | `side.shortest_px` = min, `side.usual_px` = median, `side.longest_px` = max, `side.time_s` = median from send to settled |
| Walk | as `summarize` computes it | `walk_px_per_s` |
| Way up | `before[1] - peak_y`, only of moves that came back down to the start height (`_FLAT_DY_PX`): one that landed on a platform shows the height of that platform, not the reach | `up.reach_px` = the shortest, because a platform must be reached every time. None for `up.time_s`: the time holds the way back down |
| Teleport down | y after - y before. She lands on the next platform, so it is the distance between two platforms and only proves "at least" | no profile line, but the sentence "Teleports down of <max> px worked, so down_teleport_px is at least <max>" |
| Drop | | none |

`side.land_dy_px` and `side.rise_px` are not measured by this tool and get no line.

- `route_preview._landing_horizontal`: `if move.kind == WALK: <walk landing> else: <side_landing>`; today an unknown side kind is drawn as a walk.
- `route_view/model.py`: `_CLASSES` goes; `_build_graph` looks up `CLASS_TABLE.get(header.character)` at the call (`None` → the same warning as today) and passes `vertical_reach_px(params)`; `_move_text` gets an explicit `DROP` branch and ends in `f"{move.kind.value.replace('_', ' ')} {_dir(move.direction)}"`, `_move_keys` ends in the arrow's name for a kind it does not know.
- `map_editor._buildPreviewRoute`: `params_of(self.controller.agent.characterClass)`; a `Failure` → `None` as for a failed build. `_droppedPreviewEdges` also takes every up and down link of the path graph that has no edge in `route.graph` (a class that cannot make it); such links are drawn grey and do not connect. For Kanna there are none (a test on both fixtures). Today its loop skips every up and down link, with the comment "the walker has this one"; that comment goes. A new small label beside "Show edges": "for Kanna" (name from `class_data_of`), empty without a character; the checkbox text stays.

### 2.8 Later: air jump and up jump (designed, NOT built in this run; no class in use needs them)

Adding them touches: `side_rule.py`, `params.py` (built sets, fields `side_longest_px: int | None = None`, `side_rise_px: int | None = None`), `planner.py` (two enum values, two table entries), `moves.py` (two branches; `assert_never` makes a missing one a type error), `actions.py`, `input_layer.py`, `timing.py`, `sim/link.py`, `sim/world.py`. Not: `walker.py`, `route_graph.py`, `locate.py`, `terrain.py`, `leg_check.py`, `session.py`, `src/farm/`, `src/rune_solver/`.

`AirJumpRule`, lengths `short <= usual <= long` (`shortest_side_teleport_px`, `rg.reach_h`, `side_longest_px`), `y0` = surface of the platform at `px`:
- `landing(rg, platform, px, sign)`: for every whole length L in `short..long`, `x = px + sign * L`: the platform under it is the start platform if it spans x (first node to last node, **marked or not**), else the nearest one spanning x with `|surface_y - y0| <= land_dy_px`. All L must give the same platform q, and no other platform may have a surface `0 < y0 - y <= rise` anywhere between px and `px + sign * long`. Then `(px + sign * usual, q)`, else `None`.
- `launch(rg, u, v)`: the x on u's platform for which every lined-up position (`x - arrive_px .. x + arrive_px`, clamped to the platform) lands on v's platform by `landing`; of several the one with the least walking `|u.x - x| + |x + sign * usual - v.x|`, a tie to the one nearest u. None → `None`. The planner's GAP branch asks `landing` again from the real x, so both must agree.
- `cost_s(dx, reach_h, p, to_end)`: today's loop with `side_time_s` and without the `to_end` branch (a jump never stops at an end).
- `links(rg, typed)`: for every platform p, sign, and platform q != p with no typed edge from p's end node: `(end node, q's near node)` when `launch` gives an x. One pass; no split ends feed back.
- `params_for`: `walk_under_px = usual - arrive_px`, `side_s`, and `min_settle_s = max(0.15, time to the top)` for an up-jump class. That applies to all her moves (about 0.2 s each) and so needs no change in `walker._settle` (R3c §1.5: two equal reads at the top of the jump would count as standing).
- Rune node: `build_trip_graph` gives it `can_fall` of the two nodes of its segment (both true → true).

Tests to write with it (Hero of §4.12: 26/30/34, rise 6, A = x 20..90 at y 60, B = x 60..100 at y 48): `landing(A, 25, +1) == (55, A)`; `landing(A, 55, +1) == (85, A)`; `landing(A, 58, +1) is None` (92 > 90); `landing(A, 85, -1) == (55, A)`; `landing(A, 50, -1) is None` (16 < 20); B 5 px above A → `None` (head room). Gap: A ends at 90, C = x 100..150 at y 60: `launch(end of A, C's near node) == 90`, `landing(A, 88, +1) == (118, C)`; C = 100..115 → 79 (every x of 76..79 fits, the nearest to the end wins); C = 100..110 → `None` (needs x >= 76 and x <= 74). The simulator's arc is written apart from this rule.

**Adding one flash-jump class** once the above exists: `src/classes/hero_moves.py` (one `MoveSet` per level step, start values of §4.12 with `source=None`: usual 20, shortest 8, longest 60, up 8, walk 7.8), `hero_kit.py` (B3), a `Hero(CharacterClass)` with the numbers of its first row, one line in `CLASS_TABLE`, a profile. Until measured: `cross_gaps` is `False`, supervised walks and measuring runs work on maps whose rotation needs no gap, unattended runs are refused by B6. Today the same data already gives, in one line at the start, "Hero: Helix cannot do an air jump yet" and exit 5.

### 2.9 Every way it can stop or refuse

| Case | Result |
|---|---|
| kind not built, numbers that do not fit | `Failure` from `params_for`; session exit 5, tool exit 2, simulator `Failure` |
| level below the first row, unknown number name | `Failure` from `moves_for`; the caller is `make_farm_session` (B2), `load_profile` (B3), the tool (exit 2) |
| leg without a path | exit 5, `no_way`, one line per leg |
| at Start she stands where no path leads to stop 1 | not checked: `check_legs` knows the stops, not her place. As today: 20 s without a move, then exit 10, `off_graph`, "character lost" |
| number without a source | walks and measuring go on without crossing gaps; a map whose rotation needs a gap is refused with that reason (`no_way`, sentence of 2.5); unattended farm run refused by B6 |
| `params.side_kind` unknown in a header | `RouteGraph.build` → `Failure`; the viewer shows its usual warning |
| a planned move whose landing is `None` | walk, never an exception |

## 3. Traps in the code

- **T1 Kinds from a log are plain strings.** `json` gives `"teleport"`, and `value is SideKind.TELEPORT` is then `False`, while `==` and dict lookup work **[run]**. In `params`, `route_graph`, `side_rule`, `planner` compare kinds with `==` or by table, never `is`. (`MoveKind` made by the planner may keep `is`.)
- **T2 int against float.** `repr(23) != repr(23.0)`; `rope_move`'s arguments and the planned moves are in the digests of `test_walker_trace`. Hence the conversion in `params_for`.
- **T3 `SimReport`'s repr closes the trace** (`trace.add("sim", "report", ...)`): new fields need `repr=False`.
- **T4 The frozen files' tests are frozen too** (`src/route/CLAUDE.md`, "Frozen"): new tests go into new files.
- **T5 Random draws.** Nothing here may draw from `rng_planner`, `rng_timing` or `rng_world`; `check_legs` uses its own generator.
- **T6 `redirect_stdout`** in `_load_route` must end before the first event (DBG115): `check_legs` prints nothing and runs before the first event.
- **T7 Side effect of `MapleAgent`:** loading a map raises `Node.node_id_counter`; do not load twice to compare graphs inside the app.
- **T8 Order decides ties.** `build` must add nodes, typed edges, links, terrain links in today's order, and `links` must scan platforms in index order, `+1` before `-1`, in repeated passes.
- **T9** `test_sim_steps` rebuilds the graph from the header and compares edges with `MovementParams()`: Kanna's explicit numbers must give the same edges as `None`. That is the point of the `None` defaults, do not "simplify" them to 19 and 23.
- **T10** `RouteGraph` is also built by hand in `test_walker_standing` with positional arguments up to `params`: keep the constructor's order.

## 4. Build plan

Order: a → b → c1 → c2, one agent each, on a branch from `p2-bot`; c1 before B2b. Beside B4 (B4 owns `sim/link.py`, `input/`; B10 touches neither). No key, no board, no window; `HELIX_NO_ELEVATE=1`. None is subtle in the sense of threads, timing or data loss; the risk is a changed route for Kanna.

**The five proofs, at the end of every unit** (output in the notes): (1) `python tools/check.py --full`, `git diff --stat` shows no existing test file changed; (2) both simulator commands of the root `CLAUDE.md`, lines equal; (3) `tools/route_dump.py` before and after, files equal; (4) `python -m pytest tests/route_view -q` and a finished `steps.jsonl` recorded before the unit loaded through `RunModel.open` with the same edges (a `run_sim(..., out_dir=...)` folder made on the base commit, no window); (5) the made-up classes.

### Unit B10a: split numbers, class table, `params_for` (~100k)
1. First commit: `src/route/CLAUDE.md` gets C8 under "Frozen" (opened for DES-B10, places: this file 2.2 to 2.5), and `tools/route_dump.py <csv>... --out <json>`: per map platforms as positions, every edge (u, v, kind, `repr(cost_s)`), `teleport_links`, `split_ends`, the first move of every leg, and `next_move` from every x from 22 px left of the first node to 22 px right of the last node of every platform (y = each `planner._surface_ys` value rounded; past an end the end node's y) to every stop as (kind, direction, `repr(walk_ms)`, `repr(cost)`, toward position) or the failure text; a sha-256 per map on stdout. Nodes, edges and links are written in the graph's own order, not sorted, because order decides ties. It uses only `session._load_route(csv, Kanna())` and `next_move`, so the same file runs before and after. Run it on `tests/fixtures/fossil_foundry_2.csv`, `ff2_marked.csv`, a new made-up `tests/fixtures/limits.csv` and every map CSV of the main checkout's `maps/` (gitignored, so give the path), keep the output as the base for all units.
   `limits.csv` holds the limit cases, each in a corner of its own: platforms 22, 23 and 24 px apart in height, each once with and once without `can_fall`; level nodes 19 and 20 px apart; marked gaps of 16, 17 and 19 px; two platforms at the same distance from one marked end (3 px higher and 3 px lower), their facing ends marked too (so that all three links are found in the first pass), so that the order of the scan decides. The facing nodes of the height cases stand 4 px apart in x: more than the path graph allows (2), within `near_x_px` (5), so that terrain alone makes the link; straight above each other the path graph would find it too and hide an error in the UP test **[run]**.
   Before the base dump, check that each of these one-line changes alters the sha of `limits.csv`: `<=` to `<` in both vertical tests of `_vertical_links`, 18 for 19 in `_beyond_end`, the platforms of `_teleport_links` scanned in reverse. A map of this shape showed all four on a prototype, and neither fixture showed the first two or the last **[run]**.
2. Places: `src/classes/moves.py`, `kanna_moves.py`, `table.py` (new); `controller/map_format.py`, `controller/controller.py`; `route/params.py`, `terrain.py`, `route_graph.py` (`build`, `__init__`, `_edge_cost` UP, DOWN and the price of GAP), `locate.py`, `planner.py` (`_go_down` only); `route/session.py` (`CLASSES`, `data` in `_run`, `_load_route` with `moves`), `route/sim/run.py`, `route/sim/recovery.py` and `sim/world.py` (`reach_down`), `route/sim/report.py` (`down_px`), `route_view/model.py` (`_CLASSES` out, `_build_graph`), `gui/gui.py`, `gui/map_editor.py` (`params_of`), `tools/route_tab_sim.py` (`down_px`). In this unit `params_for` accepts side `teleport` only (`_BUILT_SIDE`), so that `none` cannot reach a graph without its rule.
3. Tests first. `tests/classes/test_class_table.py`: `test_every_entry_matches_its_character`, `test_moves_for_takes_the_row_of_the_level`, `test_a_measured_number_replaces_the_class_value`, `test_an_unknown_number_name_is_refused`, `test_unsourced_lists_only_kinds_in_use` (all fail: no module). `tests/route/test_params_for.py`: `test_kanna_equals_the_defaults` (every old field equal, px fields are `int`), `test_kanna_gives_the_default_graph` (edges, costs, links on both fixtures), `test_an_air_jump_is_refused_by_name_of_the_kind`, `test_one_number_without_a_source_closes_the_gaps`, `test_an_old_header_loads`, `test_a_header_round_trip_through_json`, `test_blinks_only_with_a_teleport_up_and_down` (up 23 with down 0 gives 0; `validate` takes 0 there and refuses it for Kanna), `test_one_vertical_number_without_the_other_is_refused`. `tests/route/test_split_numbers.py`: `test_reach_15_keeps_the_4_platforms`, `test_reach_15_has_every_leg` (both fail today: 10 or 8 platforms), `test_an_up_reach_of_14_drops_longer_up_links_and_keeps_the_nearest`, `test_down_0_leaves_only_drops`, `test_a_class_without_reach_keeps_the_drops_of_the_map` (`ff2_marked.csv`, parameters by hand: up `none`, up 0, down 0, no blinks, the side move left at its default because side `none` has no rule before unit b; the edge (100,42) to (99,60) exists; unit b runs it again with side `none`), `test_beyond_an_end_is_19_for_every_reach`, `test_a_replay_with_other_numbers_gives_the_run_s_edges` (header with up 21).
   Made-up classes live in `tests/route/made_classes.py` (`Walker`, `Teleport15`), used by all units.
4. Done: five proofs (5 = `Teleport15` walks 2 laps of FF2 in `run_sim`), contracts kept.

### Unit B10b: `SideRule` and the kinds in the planner (~105k)
1. Places: `route/side_rule.py` (new), `route_graph.py` (2.4), `planner.py` (`_starts`, `_run`, `plan_move` UP and GAP branches, `_SIDE_MOVES`, `_UP_MOVES`), `params.py` (`_BUILT_SIDE` gains `none`), `route_preview.py` (`_landing_horizontal`: the optional type only), `pyproject.toml` (layer line). `down_options` keeps its body; its callers pass `down_px` since a.
2. Do the move of the four bodies as one commit with no other change and run proofs 1 to 3 on it; then the kinds.
3. Tests first, `tests/route/test_side_rule.py`: `test_teleport_rule_is_the_graph_s_answer` (every x, both signs, both fixtures: `rg.side_landing` equals a table recorded in the unit's base commit by `route_dump`), `test_no_side_move_walks_everywhere` (planner from every x: only WALK, UP, DROP kinds; today `TypeError` or teleports), `test_starts_and_walk_price_accept_no_landing`, `test_gaps_closed_without_sources` (no GAP edge, `teleport_links` empty, `side_landing` unchanged), `test_a_walker_keeps_the_drops_of_the_map` (the test of unit a with side `none`), `test_built_kinds_match_the_tables` (`params._BUILT_SIDE == set(SIDE_RULES)`, `_BUILT_UP == set(_UP_MOVES) | {none}`), `test_unknown_kind_is_a_failure_of_build`, `test_walker_without_moves_walks_a_flat_map` (`run_sim`, `Walker`, a flat map and terrain in `tmp_path`, 2 laps, only `walk` moves), `test_rope_exit_without_a_teleport_is_a_jump_off`.
4. Done: five proofs.

### Unit B10c1: `check_legs` and the refusal (~60k), before B2b
1. Places: `route/leg_check.py` (new), `pyproject.toml` (layer), `route/session.py` (2.6: `moves` argument of `RunSession`, refusal), `gui/route_tab.py` (one text), root and package `CLAUDE.md` (exit 5 `no_way`, class table).
2. Tests first. `tests/route/test_leg_check.py`: `test_kanna_can_walk_both_fixtures`, `test_a_walker_cannot_do_3_to_4_and_4_to_5` (both fixtures, table in 2.3), `test_the_sentence_names_class_and_stops`, `test_the_sentence_names_the_unmeasured_side_move` (`cross_gaps` off on a map that needs a gap), `test_last_stop_back_to_the_first_is_checked`, `test_one_stop_has_no_leg`, `test_agrees_with_the_planner_when_a_launch_is_missing` (a link in `rg` that `_offered` drops is still "no way"), `test_nothing_is_changed_or_drawn`, `test_numbers_used_*` (Kanna on FF2: way up and down in the set). `tests/route/test_session_no_way.py`: `test_a_map_with_no_way_is_refused_before_capture_and_link` (exit 5, `stop.json` reason `no_way`, no `status` event, `make_link` not called; today: runs), `test_moves_reach_the_route_graph`, `test_a_class_put_into_the_table_reaches_the_run` (`monkeypatch.setitem(CLASS_TABLE, ...)`; with `CLASSES[...]` a `KeyError`), `test_without_moves_load_route_gets_two_arguments`, `test_a_kind_not_built_is_refused_with_the_class_name`, `test_extras_are_not_prepared`. `tests/controller/test_route_tab_no_way.py`: the end sentence.
3. Hands over: `check_legs` to B8, `moves` and the refusal to B2b, `numbers_used` and `unsourced` to B6b.

### Unit B10c2: tool, report, preview, viewer, editor (~95k)
1. Places: `route/harness/measure_moves.py`, `route/sim/report.py` with `sim/run.py` (`abilities`), `route/route_preview.py`, `route_view/model.py` (texts), `gui/map_editor.py` (`_droppedPreviewEdges`, label), their `CLAUDE.md` notes.
2. Tests first: `test_measure_phases.py` (`test_kanna_s_phases_are_today_s`, `test_a_walker_measures_walks_and_drops_only`, `test_number_lines_load_as_move_numbers`, `test_the_way_up_is_read_from_the_peak` (with one sample that landed on a platform: not counted), `test_a_teleport_down_gives_no_profile_line`, `test_an_unbuilt_kind_exits_2`); `test_report_abilities.py` (`test_a_class_without_a_teleport_down_can_pass`, `test_a_missing_way_up_is_named`, `test_kanna_s_line_is_unchanged`, `test_repr_is_unchanged`); viewer: `test_a_kind_it_does_not_know_keeps_its_name` (call `_move_text` with a stand-in kind); editor: `test_the_preview_names_its_class`, `test_kanna_drops_no_up_or_down_link` (both fixtures), `test_an_up_link_the_class_cannot_make_is_grey_and_does_not_connect`.
3. Only in the game: M5 (Kanna's numbers), by a person at the PC or by B9's plan with `phases_for`. Before it: the tool run against `SimLink` in its existing tests. A result other than 23 is a separate change with new pinned results.

Stand-ins: B3 (`kit=()`), B4 none (default keys), B6 none.

## 5. Open facts

| Fact | Settled by | Until then |
|---|---|---|
| Kanna's up and down reach (23 used, 25 published by conversion) | up: M5. Down: M5 on platform pairs of different height; the highest pair that works is the known reach | 23; not changed by these units |
| 0.55 s per teleport is an estimate | side: M5, `numbers_from`. Up: no tool line (the time holds the way back down) | as today, cost only |
| Lengths, heights and times of any air or up jump; whether an air jump can be shortened | M5 per class | start values, `cross_gaps` off |
| Numbers `numbers_from` gives no line for: `side.land_dy_px`, `side.rise_px`, `up.time_s`, `down_teleport_px` | written into the profile by hand with their source; the samples of M5 show the lengths | a new class has them without a source, so gaps stay closed and B6 refuses an unattended run that uses them |
| Whether a map other than FF2 has a leg Kanna cannot walk: the main checkout's `maps/` holds only `fossil_foundry_2.csv`, which passes **[run]** | `check_legs` at each start; list refused maps for Hong | |

## Proposed shared changes

1. §4.12/§4.11 `params_for(moves)` gets no class name, so its `Failure` cannot say "of a Hero". Text becomes "Helix cannot do an air jump yet"; the caller puts "Hero: " in front.
2. §4.12 "`rope_blink_tries` is 0 and `rope_move` gets reach 0": the second half is not needed (0 tries already give the jump-off first) and would open `walker.py`. Drop it. `rope_blink_tries` is also 0 for a class that teleports up but not down.
3. §4.11, `ClassData.character` comment: "its two reach numbers must equal the first row of moves" → "horizontal = `side.usual_px`, vertical = the larger of `up.reach_px` and `down_teleport_px`".
4. §4.11, table row of B10: add the own names `unsourced`, `numbers_used` for B6b's `not_measured`, and `phases_for`, `numbers_from` for B9.
5. §9: unit (c) is built as c1 (`check_legs`, refusal; before B2b) and c2 (tool, report, preview, viewer, editor).
