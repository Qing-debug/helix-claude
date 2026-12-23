# OUTLINE: a person outlines the platforms, the program handles the distances (H213)

Basis: p2-bot d1deef2 (every `file:line` is there), with the review OUTLINE280R and the rulings ADJ280 and ADJ281 applied; nothing here is open. `[ran]` = measured, scripts in `W/scripts/{outline280,OUTLINE280R,adj280,adj281}` (W = `.superpowers/orchestrator/2026-12-22-full-bot`). `[277]` = the one-off script of OUTLINE277. `[first value]` = a number without a measurement behind it.

## 0. In short
| Part | Where | Written to the CSV? |
|---|---|---|
| **Fill**: missing floor points and ways up and down | in memory, every time a map is loaded for a class; the editor shows the same points | never |
| **Heights**: points drawn 2 to 4 px off are put on the floor line | in the editor, at once, with a notice and `Put back` | yes, as his own points, on Save |
| **Questions**: floor or gap? | in the editor, at the place itself | "floor" as normal points, "gap" as one comment line (over 19 px) or two end marks (up to 19 px); a question still open beside such marks as an entry with `?` in that line |
| **A run** | uses the file's heights as they are, treats every unanswered place as a gap, names both at its start | never |

Reach is a fact of the class (H198), so what depends on it stays out of the file. A height and a gap are facts of the map, so they belong in it.

### What Hong sees
- **While he draws**, each platform is one line with a cap at each end, filled where he ticked the end box. Small hollow grey dots and thin grey lines are what Helix adds for the chosen class.
- **A question about floor**: where two neighbouring points of one height are more than 19 px apart (and he has not ticked them as the left and the right end of one platform), a dashed orange line with `?` appears and the panel asks once whether there is floor between them. Wild Pig Land gets 1 such question, Fossil Foundry 2 none.
- **A height that is off**: after opening a map, or when he has left a platform, points 2 to 4 px off move onto the floor line. A line says how many, grey crosses mark the old places, `Put back` undoes it until he opens another map or closes the editor. Where Helix is less sure it asks first; where it can't tell, it asks him to stand on the platform.
- **Save** is never blocked by a question; the box after it says what was moved and how many questions are open.
- **Start of a run**: one line says how many points were added for this run only, one names the places without an answer, which the run takes as gaps. If a stop can't be reached, the start is refused with the nearest places named. After a run one line may say that a floor is drawn too high or too low.
- **Untouched in his files**: opening a map, starting a run or changing the class writes nothing. A file changes only when he presses Save, and then holds his own points (corrected heights and points from a "Yes, floor" among them) and at most two new comment lines. Helix ticks an end box only for his own "No, a gap" on two points 19 px or less apart, and it invents no platform. Such a "No" answers only its own place: a `?` beside it stays, also after Save, until he answers that one too.

## 1. Where the filling happens
**Seam: `MapleAgent.setupAgent` (`controller.py:113`).** Every load goes through `loadMap`: `gui.py:415`, `session.py:497`, `sim/run.py:106`, `route_view/model.py:289`, `tools/route_tab_sim.py:228`. `setupAgent` runs when both map and class are there, and again when the class changes, so the points of the old class must go first. A change of class changes only what is added: it never marks the map as changed, moves no point of his and repeats no height check.

- `loadMap` keeps the parsed nodes as `outlined_nodes` (dict, file order), reads the `# outline_gaps` line (§4; kept as `agent.outline_gaps`, the pairs answered "gap", None = the line can't be read, and `agent.outline_still_open`, the pairs with `?`) and the rope file beside the CSV (`read_ropes(rope_file_for(path))`; unreadable = `Failure` with that reader's text). This is new for the person: today only Start refuses a bad rope file.
- `setupAgent`: `node_map` = a new dict of `outlined_nodes` + one `Node(ORANGE_NODE, pos, can_fall=...)` per point of `complete(...)`; `agent.completion` keeps the report. `Node` gets `added: bool = False`. Added nodes are orange, carry no end mark and are never a stop.
- **Order**: his nodes in file order, unchanged, then the added ones by (platform's first outlined node, x). `PathGraph`, `terrain` and `locate` break ties for the first inserted (all strict comparisons `[read]`), so his nodes win every tie.
- `MapleAgent(..., reach: Reach | None = None, row_rule=RowRule(), portals=(), complete_outline: bool = True)`. `reach` None = the class's `max_vertical_traversal_dist` both ways. Whoever builds a graph for walking passes the run's own numbers, from one helper `fill_numbers(params, character) -> (Reach, RowRule)` in `route/outline_notes.py`: `up_reach_px`, `down_teleport_px` (None = the class's number), `slope_max_dy_px`, `slope_max_grade`. `RowRule.level_px` is not among them: it is the agent's own `edge_y_tolerance_level` (`controller.py:62`; the walker's "level" comes from it, `route_graph.py:123`), set inside `setupAgent`; the editor's preview takes it from the same agent. `complete_outline=False` only for replaying a run folder.
- **Portals.** Only the farm run passes them; the plain walk, the simulator and the editor pass none. The farm run reads the plan first with `read_farm_file(path, class_key)`, which needs no map, makes the agent with its portals, loads the map, and then checks the plan with `load_farm_file`. O2 adds `RunSession(..., portals=())` down to the agent; `_load_route` keeps being called with two arguments when nothing extra is given (tests replace it).
- The shifted copy of `sim/run.py` (`_load_shifted_agent`, a temporary folder without rope file) gets the rope file's marks shifted by the same offset, or `complete_outline=False` (each node has its own offset, so `False` is simpler).
- The editor's preview (`map_editor.py _buildPreviewGraph`) calls the same `complete` on its unsaved nodes in `ordered_local_ids` order, with `fill_numbers` of the class; `id_to_node` keeps only his nodes, so orphan checks, selection and Save never see an added one. Between O2 and O4a the run fills and the preview does not, and open pairs have no place to be answered; O2 notes that in `controller/CLAUDE.md`, O4a takes it out.

**Farm file.** Filling changes neither the CSV's bytes nor the blue nodes, so `map_sha256` and `stops` hold (B8 §2.1 steps 4, 5). `safe_spot` must be an outlined node (`not node.added`): an added one can vanish with another class or version. `restamp` (B8 §2.1, replaced with O5): a new plan with the new hash. A stop fits when the blue node at its place in the order has the same x and a y at most 6 px away; it takes that y. When no outlined node stands at the safe spot any more and exactly one outlined node with the same x lies at most 6 px above or below, the safe spot goes there; else it stays and `validate_farm` names it. The rest of the plan is unchanged. A stop that does not fit: `Failure` naming the stops that differ.

**Run folder.** `map.csv` stays the byte copy. New: `map_used.csv`, all nodes of `node_map` in order (same header; `# helix_added=N`: the last N rows are added). Order of writing: `map.csv`, `map_used.csv`, then the step log. The viewer takes the nodes from `map_used.csv` with `complete_outline=False`; missing or unreadable: `map.csv` without filling (runs from before). Its hash check (`WARN_MAP`) stays on `map.csv`. The route view draws the last N nodes as the editor does: small, hollow, grey, no label (`NodeMark` gets `added`; `window.py _draw_nodes`). The step log does not change.

## 2. Fill: `src/controller/outline.py`
Pure, no Tk, imports only `map_format` and `rope_file`. The controller may not import `src.route`, so the numbers come in; a test compares `RowRule`'s defaults with `MovementParams`, `terrain` and `edge_y_tolerance_level`.

```python
@dataclass(frozen=True)
class OutlineNode: pos: tuple[int, int]; can_fall: bool; left_end: bool; right_end: bool; stop: bool
@dataclass(frozen=True)
class Reach: up_px: int; down_px: int            # of the class; 0 = none
@dataclass(frozen=True)
class RowRule: level_px: int = 2; slope_px: int = 6; slope_grade: float = 0.5
def complete(nodes, ropes, reach, rule=RowRule(), gaps=(), portals=(), still_open=()) -> Completion
def mark_gap(nodes, pair, gaps, rule=RowRule(), still_open=()) -> GapAnswer     # what a "No, a gap" and the change at Save write
Completion: added: tuple[Added, ...]; platforms: tuple[tuple[int, ...], ...]; open_pairs: tuple[Pair, ...]; notes: tuple[Note, ...]
GapAnswer: right_end: int | None; left_end: int | None; gaps: tuple[Pair, ...]; still_open: tuple[Pair, ...]   # nodes to tick; all pairs answered "gap" after it; all pairs that stay open in spite of their marks
```
`gaps` = the pairs answered "gap" (§4), as pairs of positions; None = the line could not be read. `still_open` = the pairs row 3 must not close (§4, the entries with `?`). `open_pairs` leaves the answered ones out. `Note(kind, place, text, args)`: `place` is where the editor draws it. `complete` never refuses a map that loads today. Of two nodes at one place the first counts for the fill; both stay in `node_map`. A **platform** is a chain of nodes joined by F1's "floor"; an open pair separates two platforms.

**F1. Which neighbours share a floor.** Pair = a node and its nearest node on a side that is level with it: dy <= 2, or dy <= 6 and dy <= dx / 2 (`terrain._walk_links`), at any distance. First row that applies:

| # | Case | Taken as |
|---|---|---|
| 1 | the left one is a right end, or the right one is a left end, or the person answered "gap" for this pair (`gaps`, §4) | gap |
| 2 | a pair with dx <= 19 | floor: the walker links it anyway (`terrain.py:62`). A short gap nobody marked is walked as floor, as today. The editor shows it: the floor line runs across it, and a click on the line opens Q1 |
| 3 | the left one is marked as left end **and** the right one as right end | floor; open when `gaps` is None or the pair is in `still_open` |
| 4 | anything else over 19 px, also "one of them is alone on its row", "only one of the two is marked", "between two marked ends", "lowest floor" | **open**: asked in the editor (Q1), a gap in a run |
| 5 | two outermost nodes facing each other, neither with a mark on the facing side (that is row 1; a mark on the other side changes nothing), dy over 6 and <= dx / 2, so no pair by the test above and never linked by the walker (a long slope drawn only at its ends) | open, same question |

The program never sets an end mark by itself: a mark says "the floor ends at this pixel" (H129). **An answer closes only its own pair.** After a `No` every other open pair is still open, apart from one that leaves a newly marked end on the marked side (row 1). When the two marks of a `No` on a short pair (§5), or of the change at Save (§4), would bring under row 3 a pair that is open now, `mark_gap` puts that pair into `still_open` in the same step ("open now" is looked at before the marks are set; the pairs on both sides are looked at). It is then an open pair like any other: the `?` stays, the panel asks, a run takes the place as a gap and names it, no way goes through it (F3), until he answers this pair. Two marks he ticked himself are taken at his word (row 3, see §8). The picture changes none of these rows: true floor shows holes up to 8 px, FF2's real 10 px gap shows as 2 px `[ran]`.

**F2. Floor points.** On each floor stretch over 19 px, or one the walker does not link: the fewest, most even points at most 18 px apart (19 if 18 does not work out), each step level by F1's test. y = the straight line between the two nodes, rounded half up. None in a rope's keep-out (`near_rope_end`). `can_fall` = both neighbours have it. No way to do it = note `hole`, the stretch stays unlinked.

**F0 and F3. Ways up and down.** What works already stays as it is. Ways are added pair by pair. A platform A over a platform B gets added ways only when the ways that stand between his own nodes do not lead from A to B, directly or over other platforms, in a direction F3 gives for that pair. This is judged on his nodes alone, never on added ones. A way that stands = two of his nodes within 5 px of one x, height as below, `_isVerticalEdgeValid`; "over other platforms" walks along F1's floors. Sideways crossings do not count: such a pair gets a way as well. None of his nodes or ways goes away by it. FF2 and `ff2_marked.csv` need nothing `[ran]`, so the simulator figures of the root CLAUDE.md must not change.

For each x the next platform below another; a height difference h is
- *both ways* when 0 < h <= up_px (down by teleport when h <= down_px, else only where the upper floor `can_fall`);
- *down only* when up_px < h and the upper floor `can_fall`;
- none otherwise.

A way = a node on each floor at the same x (an existing one counts). Allowed x: outside both keep-outs, not within 5 px of the read column of a rope that spans the rows between, no open pair between the two heights (a pair answered "gap" does not count: no floor is there), not within 8 px of a portal on the lower floor (Up would enter it) `[first value]`. Preferred: at least 3 px inside both floors (`arrive_px` 2 + 1); without such an x the middle of what is left, with note `tight`. One way at least every 38 px of the overlap `[first value]`. Among the x with the full margin prefer the x of one of his points on the upper floor, then of one on the lower floor, then any other: a point he set is floor for certain, the middle of a short pair may be a gap nobody marked. Ties go to the smaller x.

**F4. Never join two floors.** A point is not added where the walker would take a node of another platform as its floor neighbour (nearest level node within 19 px, no end mark between, seen from either side).

**F5. What the class can't reach** (`route/outline_notes.py`; used by session, simulator and editor). After building the route graph: for each stop without a way to the next one, and each platform without a way in or out, one note at the place: the nearest pair of points between what is reached and what is not. A run is refused only by today's rule, a stop without a way (`check_legs`); other platforms are only named.

**F6. Small and narrow places.**

| Fact | Rule |
|---|---|
| ledge of about 17 px | its two ends are enough: F2 adds nothing, F3 needs 7 px of overlap for a way with full margin |
| ledge under 7 px of overlap | way in the middle, note `tight` |
| platform with a single node | note: "This platform has only one point. Put one on each end." It is used as a point |
| steps of 1 or 2 px | level: one floor (F1) |
| steps of 3 to 6 px over at least twice the distance | slope: one floor |
| steep step of 3 to 8 px | two platforms. Up to 4 px and 16 px apart the walker crosses at marked ends (H111, H112); else F5 names it |
| an end drawn too far out | not corrected: on Wild Pig Land the picture gave no end or one over 10 px off for 4 of 22 ends `[ran]`. Made harmless by the 3 px margin of F3; a side teleport may still land beside it (T9) |
| an end drawn too short, or pushed in by a keep-out | nothing: she counts as on the floor up to 19 px beyond the last node (`locate._beyond_end`) |

## 3. Heights: `src/controller/outline_heights.py`
Two sources, her dot and the picture. **A platform (F1) is judged and corrected as a whole**, never one point alone, by whole px. An open pair separates platforms, so no line is judged across one. Pure: in go platforms, picture, stays, ropes, `kept`, "loaded from a file"; out come "is it this map" and, per platform, its row of H3 and the new y of each point.

**Is it this map?** For a map loaded from a file always, for a map being drawn from its third platform of 12 columns or more on: when the picture recognises half or fewer of the platforms with 12 columns or more (recognised = accepted by H2, whatever the change), the picture moves nothing and asks nothing, and her dot asks (Q2-dot) and never moves at once. A map without such a platform is not judged. Hint H-m, once per load (§5).

**When a platform is checked:** after a load, after a rope find, after a new stay of hers on it (H1), and when the person has left it: 1 s after its last change, once the selected point is not one of its points or nothing in the editor was clicked or typed for 3 s `[first value]`. A new stay waits in the same way while he is at work on that platform. The picture is taken anew for it, one collection at a time. It never brings back a question he answered with `No`. When a check finds that the minimap no longer shows this map, or shows it again, the stays from before are dropped. Pressing Save starts no check.

**What a change is counted from:** the place where the person last put the point (for a loaded point: the file's), not where Helix moved it. Crosses and `Put back` go to that place.

**H1. Her dot.** A stay = the dot unmoved for 0.5 s (`standing_s`), at x within the platform's points +- 3, y within 6 px, outside every rope's read column +- 2, and no second platform of the outline within 6 px of the read. Node row = the walker's read (dot centre + 3). A platform 12 px or wider needs two stays that agree within 1 px, one in the first and one in the last third of its x range; stays in the middle must agree with them too. A narrower one needs one stay, and its result is always a question. The offset is read y minus line y, median.

**H2. The minimap picture (needs width).** Median of the frames the rope finder already collects (`median_frame`). For every column between the first and last point, without the rope columns +- 1:
1. rise(r) = grey(r) - grey(r-1), mean of 3 columns, cut to 0..60, divided by 60;
2. for d = -7..+7: score(d) = mean of rise at the line's row + 3 + d (`NODE_ABOVE_GROUND_PX`); share(d) = part of the columns with rise >= 0.25;
3. two shapes are tried: his line, and a flat line at the median height when his points differ by 1 to 6 px;
4. accepted when at least 12 columns, score >= 0.25, share >= 0.6 at d or beside it, and score >= 1.4 x every score 2 or more rows away, and the share of columns with floor at the new line (that row or one beside it) is at least 0.6 in the first third and in the last third of the columns as well: a line drawn over two floors with a step between them is not judged. The accepted shape with the higher score wins.

**H3. What follows.** The first row that applies:

| # | Case | Action |
|---|---|---|
| 1 | a point of the platform is in `kept` (§4) | nothing |
| 2 | the map is not recognised | picture: nothing. Dot: Q2-dot from 2 px on |
| 3 | the dot and an accepted picture differ by 2 px or more | nothing moved, Q2-dot |
| 4 | the new line, at most 6 px from his place, comes within 3 px of another platform of the outline at the same x (where it stands, or where it is moved or asked to go) | Q2, or Q2-dot when the dot gave it |
| 5 | platform under 12 px (dot only), change 2 to 6 px | Q2-dot |
| 6 | largest change of one of its points 0 or 1 px | nothing: the walker allows 3 px, the picture itself is 1 px uncertain |
| 7 | 2 to 4 px (`AT_ONCE_PX` = 4) | corrected at once, notice, `Put back` |
| 8 | 5 or 6 px | Q2, or Q2-dot |
| 9 | over 6 px, or neither an accepted picture nor the stays | nothing moved, hint H-a, or H-s when she stood at both ends at different heights |

`AT_ONCE_PX` = 0 turns every correction into a question.

Points that already stand within 1 px of the new line (moved there by Helix or by a `Yes`) get nothing, whatever the change from his place is. When the dot and the picture differ, the new line is the dot's.

Rows 2, 3 and 6 have one exception; a change that row 7 makes at once stays without a question. When Helix has moved the points and they stand 2 px or more from where she then stood, that is a question even when her line is only 0 or 1 px from his own place: Q2 when an accepted picture agrees with her dot (under 2 px apart), else Q2-dot. No question when the points stand within 1 px of a picture's line that agrees with her dot. A question counts N from where the points stand now; the limits count from his place. Over 6 px is row 9, also beside another platform.

When she stood in the first and in the last third but the stays do not agree, and in one of the thirds (or in the middle) she stood 2 px or more from the picture's line, the picture does not count for this platform: row 9. It still counts for `Is it this map`. This is one line over two floors.

Evidence `[ran]`: Wild Pig Land as saved: lower floor (y 46, 46, 46, 46, 45) -> 49 on all five, as her dot reads, and (13,2), (29,4), (46,3) -> 4; nothing else moved. FF2: nothing moved. Platforms shifted by up to 5 px: about 3,500 corrections, 0 more than 3 px off, about 1 in 20 ends 2 to 3 px off; a limit of 5 px gave 2 wrong, 6 px 26. One line over two real floors, 4,200 outlines: 798 moved without the thirds of H2, 297 with them. Pictures of 32 other maps: "half or fewer" stops all but 1 for each outline. Only two maps, both bright; a dark one should end as "not recognised" `[inferred]`.

**In a run** nothing is corrected. A standing character is placed within 6 px anyway (`locate.attach_standing`).

**The hint at the end of a run** is worked out after the run, outside the walker, from the reads the run already saved; `src/route/walker.py` is not opened. `legs.jsonl` has enough: `settled` of every move is her read after it, before any snapping to a line (`walker._settle`); not `pos`, which is the snapped point after a standing attach. `standing_hints(legs_path, platforms, ropes, band_px)` in `outline_notes.py` runs as the last step of the session's cleanup, after the link is closed, and reads line by line; no readable file = no hint, no error. Per platform of the route graph: the `settled` reads with x between its first and last point, outside every rope's read column +- 2, within 6 px of its line and of no second platform's, a read equal to the one before it counted once (stuck, she gave 42 equal reads at one place in the night's walk `k0` `[ran]`); at least 5 with a median offset of 3 px or more `[first value]` give one line, in the list and the console like the start lines (§5). Not 2 px: on the two saved FF2 walks (444 moves, a right map) the bottom floor has a median of 1 `[ran]`, and the walk places a read up to 3 px off anyway (`attach_y_px`):
`On the floor from (18, 46) to (67, 45) she stood 3 px lower than the map says. Open the map in the editor and stand near both ends of that floor: Helix checks it there. If she stood on a floor that is not on the map, outline it.`

## 4. What is stored
- **Gap of 19 px or less**: `is_right_platform_edge` on the left point and `is_left_platform_edge` on the right one, because the walker would link the two otherwise; and an entry with `?` (next bullet) for the pair beside it where F1 keeps it open.
- **Gap over 19 px**: no mark, because the points need not stand at the ends (marks would cost Wild Pig Land 7 of its 58 joined platform pairs `[ran]`). One comment line, right after `# minimap_size` (and `# outline_kept`), only when there is an entry: `# outline_gaps=(60, 16)-(86, 12);(100, 30)-(130, 31)`, left point first. An entry with `?` at its end, `(55, 50)-(100, 50)?`, is a question he has not answered yet: its two points carry marks that look like row 3, at least one of them written by a `No`. It is read into `still_open`, never into `gaps`, and goes when he answers that pair ("No" leaves the entry without `?`). What follows about points that move or go holds for both kinds. In the editor an entry belongs to its two points and moves with them; it is dropped at Save when a point is gone or another point stands between them on the row. An entry without `?` whose two points are still level by F1's test and stand 19 px or less apart at Save becomes the two end marks of the first bullet (the walker does not read this line and would walk across; two points no longer level it does not link, so their entry stays), and the box after the save says so: `The gap (60, 16) to (78, 12) is now marked with platform ends. If one of them is not at the very end, move it there.` Until Save the preview treats such an entry as the two marks; the pair beside it stays open there. A run passes both kinds to `complete`: an answered pair is a gap, is no obstacle for a way and is not in the start line; a pair with `?` is an open pair like any other. A line it can't read: no entry, and row 3 of F1 counts as open, so nothing is filled across a gap he may have named. An entry that names a point the map does not have counts like a line that can't be read. In the editor a bad line refuses the file: `line 3: the "# outline_gaps=" line is '...'; it must be pairs of points like "# outline_gaps=(60, 16)-(86, 12)". Fix it, or delete the line; then Helix asks about these places again (not between a left-end and a right-end mark: it takes that as floor).` For a point that is not there: `line 3: the "# outline_gaps=" line names (86, 12), but this map has no point there. Fix it, ...` with the same end. An older Helix drops the line at Save and the question comes back; for a stretch between a left-end and a right-end mark the answer, or the open question, is lost and it is floor.
- **Floor**: ordinary orange points every 18 px or less between the two (F2's placing). For a pair under row 3 nothing is stored: his marks say it already.
- **Kept heights**: `# outline_kept=(62, 1);(70, 0)`, for the editor only. `Put back`, a `no` to Q2 and a `Yes` to Q2-dot write every point of the platform, at the height where it then stands; Up or Down on a point Helix moved writes that point with the height he gives it. In the editor an entry belongs to the point, in the file to its place; it is gone at Save when the point was deleted or moved sideways. Bad line: `line 2: the "# outline_kept=" line is '...'; it must be points like "# outline_kept=(62, 1);(70, 0)". Fix it, or delete the line; then Helix may move these points onto the floor line again.`

Both lines are written by hand like `# minimap_size` (a comma must not be quoted). Their format and readers are in `map_format.py`; the app and a run skip `# outline_kept`. Older Helix versions skip both (`map_csv.py` reads only keys it knows).

## 5. The editor
**Shown all the time**, for the chosen class: each platform as one line with a cap at both ends. The cap is filled where the point carries the end mark and open where it does not. Added points as small hollow grey dots (no selection, no label), ways up and down as thin grey lines; open pairs as a dashed orange line with `?`; a pair answered "gap" as a thin grey dashed line without `?`; platforms nothing reaches in red. A click on a floor line, a `?` or a grey dashed line opens Q1 for that stretch. Updates 200 ms after the last edit (8 to 19 ms without the placing `[ran]`; O4a times the whole).

**Panel `Check of the outline`** under the ropes: one question at a time, `Question 1 of 3`, its place ringed on the map.

| | When | Text and buttons |
|---|---|---|
| Q1 | open pair (F1 rows 3 to 5), or a click | `Is there floor all the way between these two points?` `[Yes, floor]` `[No, a gap]` |
| Q2 | H3 rows 4, 6 (its exception), 8, from the picture | `The minimap shows a floor N px lower than your points here. Is it this platform?` (or `higher`, here and below) `[Yes, move the points]` `[No, leave them]` |
| Q2-dot | H3 rows 2, 3, 4, 5, 6 (its exception), 8, from her dot | `She stands N px lower than your points here. Is she standing on this platform?` `[Yes, move the points]` `[No, on another floor]`. "No" ends this question until the next load and writes nothing into `outline_kept`; the panel adds: `If that floor is not on your map yet, outline it.` `Yes` writes the platform into `# outline_kept` (§4), so the picture can't move it away again. |
| notice | corrected | one line and one button per platform: `Moved 5 points down by 3 to 4 px, onto the floor the minimap shows.` `[Put back]` (both directions: `Moved 3 points up or down by at most 2 px, ...`; from her dot: `..., onto the floor she stands on.`). When it applies: `1 point is now too near a rope: move it sideways.` |
| H-a | no height could be read | `Helix could not check the height of this platform. Stand near each end of it for a second and Helix reads it from your character.` (under 12 px: `Stand on it for a second and Helix reads it from your character.`) Both texts end with `If this text stays, your points are more than 6 px off: move them to where she stands.` |
| H-s | she stood at both ends at different heights | `She stood at different heights along this platform, so Helix can't tell its height. If the floor has a step, put a point on each side of it, each on its own floor. If she stood on a ledge that is not on your map yet, outline it.` |
| H-m | not this map | `Helix does not recognise this map on the minimap, so it moved no points. If the game shows another map, go to this map and press Find ropes. If this is the right map, stand near both ends of a platform for a second each: Helix then asks before it moves anything.` |
| F5 | no way | `No way from stop 2 to stop 3 for Kanna. The nearest places are (67, 49) and (82, 41): 15 px apart, 8 px different in height. If there is a step or a ledge between them, outline it.` |
| F5 | other platform | `Kanna can't get onto this platform: it is 39 px above the nearest floor below, and she teleports 23 px up.` |

**After an answer to Q1:**
- `Yes`: `Floor: Helix put 1 point between them. Delete it to be asked again.` (Nothing to add, on a short pair or a pair under row 3, also one that was open only because of its `?`: `Floor.`) An entry of the pair goes, with or without `?`. Where no point can be placed (F2's `hole`): `Helix can't put points there (a rope is too near, or the slope is too steep for single steps), so this place stays a gap. Answer "No, a gap" to end the question.` and the pair stays open.
- `No`, over 19 px: `Gap: Helix remembers it. If one of the two floors goes on past its last point, put a point at its real end.`
- `No`, 19 px or less: `Gap: both points are now marked as platform ends. If one of them is not at the very end, move it there.` A `?` beside it stays, and the panel goes on asking.

**Notice.** Lines, crosses and buttons stay until the next load or until the editor closes, also after Save. `Put back` moves back only points that still stand where Helix put them. Up or Down on a point that Helix has moved is a `no` to that correction: the point goes to `outline_kept` with the height he gives it. An arrow key on any other point is an edit like every other. Deleting a kept point and placing it again lifts this. A moved point inside a rope's keep-out gets today's red ring and Save message; no new rule.

**Heights need** a live minimap of the map's size (same rule as `_ropeFindSkipReason`); without one the panel says `Heights are checked when the game shows this map.` Fill and Q1 work without. **No class chosen**: floors and Q1 only.

**Save** is never blocked by a question. The box after it reads `Saved to <path>` and, when points were moved since the last save, `Helix moved 7 points onto the floor the minimap shows (at most 4 px). Put back works until you load another map or close the editor.` With open questions it adds: `2 questions are still open (marked ? on the map). Until you answer them, a run takes these places as gaps.`

**Start of a run**, in the list and the console, never beside `Running...` (H160):
- `Helix added 17 points to the map for Kanna, for this run only. Your map file is unchanged.` No line when nothing was added.
- `Helix does not know whether there is floor between (60, 16) and (86, 12), so this run takes it as a gap. Open the map in the map editor to answer.`; with several, one line for all: `... whether there is floor at 3 places: (48, 61) to (82, 60), ... , so this run takes them as gaps. ...`
- When the `# outline_gaps=` line can't be read (§4), in place of the list of places: `Helix can't read the "# outline_gaps=" line of this map, so this run takes every stretch without points as a gap. Open the map in the map editor: it says what is wrong with the line.`

**Refusal** (`no_way`): the text = the sentence of `check_legs`, then F5's nearest places, then the line above if a question is open. It never says that the answer opens the way. Next step in B7's table of ends, row 5 `no_way`: `Open the map in the map editor. It marks the place without a way, and every place where it needs an answer from you.` (instead of "Move the two stops ..."), and the same sentence for the entry of B10 §2.6, which B7-A1 takes into `run_texts.py`.

## 6. Tests
Data: `maps/fossil_foundry_2.csv` (fixture there), "Wild Pig Land as saved" (fixtures `wild_pig_land_outline.csv` + ropes: md5 4ebcab21 and e4e3cb77; `wild_pig_land_ground.json` = `ground5.json`, md5 fa62a18c), pictures `ff2_minimap.png` and `wpl_minimap.png` (median of 29 frames), her reads `ff2_live_reads.json` (there) and `wild_pig_land_reads.json` (from `data/full-bot/night1/map/v2/work/stood.json`; at (50,36) 32 reads are 2 px under the ground file: look at the picture there), invented maps in the test. No test or rule names a map's number except as an expected result.

| # | Input | Expected |
|---|---|---|
| T1 | FF2, `ff2_marked`, Kanna; FF2 plus a ledge nothing reaches, orange (140,30), (155,30); FF2 plus one doubled row | 0 added, 0 questions, 0 notes, edge list identical, both simulator lines of the root CLAUDE.md unchanged; the edges among the 28 old nodes identical and one F5 note for the ledge; loads and gives the graph it gives today |
| T2 | FF2 with only stops and marked ends (15 of 28 nodes) | 5 open pairs, the same five as in T3, because only pairs with both outer ends marked are floor without a question. Answered "floor": every stop reaches the next, 4 of 4 platforms. Unanswered: legs named by F5, start refused by `check_legs` with the text of §5 |
| T3 | the same without marks | 5 open pairs: (32,46)-(59,46), (48,61)-(82,60), (82,60)-(113,60), (100,42)-(129,43), (51,28)-(112,24); no point is added in a gap. The 10 px gap (78,45)-(88,43) is taken as floor by row 2: expected, see §8 |
| T4 | Wild Pig Land as saved, its picture; the same on FF2's picture | 8 points on y 49 or 4 (7 of them moved), no other moved, notice for two platforms; 0 points moved, hint H-m |
| T5 | T4's result | 1 open pair (60,16)-(86,12); F5 names stop 2 to stop 3 at (67,49), (82,41) and nothing bridges them |
| T6 | T5 + a step (79,45) marked at both ends, pair answered "gap" | one entry in `# outline_gaps`, no mark changed, every way up and down of the unanswered map still there. Builder records which stops are joined |
| T7 | 1,500 random maps with known ground (`fuzz.py`), with and without marks, also with a random half of the marks removed, with platforms drawn with one point, with the questions answered in random order, and "No" clicked on short gaps | 0 added points in the air, 0 joined platforms, 0 pairs over 19 px across a gap taken as floor, apart from two known cases. (1) Row 3 on two marks the drawing itself carries: a ledge drawn with one point that has only its left mark, facing one that has only its right mark (he ticked both, and F1 takes his word; about 1 in 800 maps with half the marks). (2) A gap of 19 px or less that nobody marked, floor by row 2. Both are counted and printed; no pair over 19 px may be floor because of a mark written by an answer. After every "No" the open pairs are the same as before without the answered one, apart from pairs that leave a newly marked end on the marked side. Same output for the same input twice, his nodes first and unchanged |
| T8 | each platform with a ground line, shifted -5..5 px and its points -1..1, 300 rounds, on both pictures; FF2's platforms cut to the x range of the ground file. A ground line counts only where at least 5 reads of her dot agree with it within 1 px. Also one outline over two floors 3 to 8 px apart | 0 corrections that end more than 3 px off. Printed besides: how many end 2 or 3 px off, how many end further off than they began, how many accepted lines are 2 or 3 px off, how many outlines over two floors are moved. The limits of H2 are fixed before the run: a wrong answer on a new map is reported, never tuned away |
| T9 | invented: two floors, 17 px ledge between; end marked 2 px too far; steps of 1, 2, 3 px side by side; a floor nothing reaches; a portal (passed in) under the only way; a rope in the only overlap; one of his points on the upper floor inside the overlap | per F3, F6: way in the ledge's middle third; run finishes 20 laps; 1 and 2 px one floor, 3 px over 4 px two platforms; note, no refusal; no way at the portal; no way, note; the way stands at his point's x |
| T10 | reach 23/23, then 10/0 (jump only, `can_fall`) and 0/0 on one outline | same file bytes; ways differ; class changed twice gives the first `node_map` again |
| T11 | dot stays | two in the first and last third that agree: corrected. Two in one third: hint. Two that disagree: nothing. One on 40 px: nothing. One on 8 px: question. On a rope: nothing. Between two floors 5 px apart: nothing. Dot and picture 2 px apart: question. Two that disagree while the picture shows one of the two floors: nothing moved, H-s. After a correction, two at his old place: question, with the picture at the old or the new height, or none |
| T12 | restamp: stop 3 px lower; 1 px sideways; 7 px lower; safe spot 3 px lower; two nodes in its range; safe spot on an added node | kept with the new y; refused; refused; follows; stays; `validate_farm` names it |
| T13 | replay of an old run folder, of one with `map_used.csv`, of one with a damaged `map_used.csv` | same graph as the run had, no hash warning, added nodes hollow; `map.csv` without filling |
| T14 | `kept` point and `outline_gaps` entry: Save, load, check | kept: not corrected again; line gone when the point is deleted. Gap: move a point: stays; delete it: gone; put a point between: gone, the new pair is asked; bring the two to 19 px: two marks, entry gone; bad line, and an entry naming a point that is not there: editor refuses, run loads with row 3 open and the start line names the line, not the places; two points 9 px apart and 5 px apart in height at Save: no mark, the entry stays. Entry with `?`: after Save and load open again, moves with its points, gone when a point is deleted, in the start line of a run. O4b: `Yes` to a Q2-dot, Save, load with a picture that says otherwise: nothing moved, nothing asked; a stay at both ends after H-a: checked without a click or an edit |
| T15 | A: points 10, 40R, 70L, 110, 140 on y 50. B: platforms 10-40, 70-100, 130-160, 190-220, "gap" answered for 40\|70 and 160\|190. C: one-point ledges at 70 and 110 between platforms 10-40 and 140-170, "gap" answered for 40\|70 and 110\|140. D: 70L, 110R answered "gap". E: points 25, 40, 55, 100R; "No" for 40\|55. F: points 10, 40, 62, 110R; "No" for 40\|62, 62 moved to 58, Save. G: points 10, 40, 55, 100, 115, 150; "No" for 40\|55 and 100\|115. H: points 10L, 40, 55, 100R; "No" for 40\|55. I: points 25, 40, 55 on y 50 and (100, 60); "No" for 40\|55 | A: pair 70-110 open. B: pair 100-130 open. C: pair 70-110 open. D: gap, no point between, also after Save and load. E: 40R, 55L, pair 55-100 open, entry `(55, 50)-(100, 50)?`, no point between, the same after Save and load; then "Yes": no entry, floor, 70 and 85 in `added` and not in the file; or "No": the entry without `?`. F: 40R, 58L, pair 58-110 open, entry `(58, 50)-(110, 50)?`. G: 10-40, 55-100 and 115-150 open as before, one entry, `(55, 50)-(100, 50)?`. H: 10-40 and 55-100 open, two entries with `?`. I: (55,50)-(100,60) still open, no entry |
| T16 | `legs.jsonl` made in the test: 5 different reads 3 px lower; 4 reads; 40 equal reads 3 px lower; 5 different reads 2 px lower; 5 different reads 3 px lower past the last point; the same in a rope's read column; median 0 with three reads 2 px off; reads between two floors 5 px apart; no file | one line; none; none; none; none; none; none; none; none, no error |

Simulator runs the build must make through `turn.py`: the two lines of the root CLAUDE.md (O2); T2 answered, 20 laps, seeds 0 to 3, on `ff2_terrain` and `ff2_real_ground` (O2); T6 on `wild_pig_land_ground.json`, 20 laps, seeds 0 to 7 (O2); T9's end 2 px too far (O2); the file saved by the editor from T4 (O4b).
Mutations worth a test each: row 4 taken as floor; row 3 with "or"; a "gap" over 19 px stored as marks (T15 C and T6 fail); `gaps` looked at after row 3 (T15 D); a "No" on a short pair leaves the open pair beside it to row 3, or stores it as answered (T15 E to H); only one side of the short pair looked at (T15 H); the `?` lost at Save or load (T14, T15 E); F4 left out; ways judged on added nodes; limit 4 to 6; thirds left out; "half" passes; change counted from the moved place; added nodes inserted before his; `added` offered as safe spot.

## 7. Build units
Prefix O. Their rows in `docs/superpowers/plans/2026-12-22-full-bot-units.md` are 85 to 91. No merged row is reopened.

| Unit | Size | Preset | Waits for | Files | Tests | Not beside |
|---|---|---|---|---|---|---|
| O1 fill (§2 without F5) | ~100k | opus-high | nothing | controller/outline.py fixtures/wild_pig_land_{outline.csv,outline.ropes.json,ground.json} | controller/test_outline.py: T3, T5, T7, T9, T10, T15 as far as they need no graph (E to I through `mark_gap`, without Save and load); T1 without the simulator | - |
| O2 seam (§1, F5, refusal text, reader of `# outline_gaps`, entries with and without `?`) | ~115k | opus-high, subtle: order, class change, replay | O1, B10-c1, B2b-F1 | controller/{controller,node,map_format}.py route/{session,outline_notes}.py route/sim/run.py route_view/{model,window}.py pyproject.toml (layer, beside `leg_check`) controller/, route/, route_view/CLAUDE.md | controller/{test_outline_load,test_map_format}.py route/{test_outline_notes,test_session_outline,test_sim_run}.py route_view/{test_view_model,test_view_window}.py: T1, T2, T6, T10, T13, T14's run line | B3-U2 (`pyproject`), B7-A1, B10-c2; notes only: B4-U5 |
| O3 heights (§3 without the end-of-run hint) | ~85k | opus-high | nothing | controller/outline_heights.py fixtures/{ff2,wpl}_minimap.png fixtures/wild_pig_land_reads.json, and O1's three fixtures (identical files, whichever is first) | controller/test_outline_heights.py: T4 without the editor, T8, T11 | - |
| O4a editor shows and asks (§5 without heights) | ~110k | opus-high | O2, B10-c2 | gui/{map_editor,outline_panel}.py controller/{map_csv,map_format}.py (writes `# outline_gaps`) gui/CLAUDE.md controller/CLAUDE.md CLAUDE.md | controller/{test_map_editor_outline,test_map_csv_characterization,test_map_format}.py: T5, T6, T14 gaps, T15 D to I | notes only: B7-A2b, B3-U3, B6b-5 |
| O4b editor corrects heights | ~90k | opus-high | O4a, O3, O5 | gui/{map_editor,outline_panel}.py controller/{map_csv,map_format}.py (`# outline_kept`) gui/CLAUDE.md | controller/{test_map_editor_heights,test_map_format}.py: T4, T11, T14 kept | notes only: B7-A2b |
| O5 farm file | ~40k | sonnet-high | O2, B8-U2 | farm/plan.py (`restamp`, safe spot not `added`); the B7 and B8 spec files (below) | farm/{test_plan,test_validate_farm}.py: T12 | - |
| O6 what a run says (start lines, end hint, `no_way` next step) | ~40k | sonnet-high | O2, B7-A1 | route/{session,outline_notes}.py gui/run_texts.py; `route/walker.py` is not opened | route/{test_outline_notes,test_session_outline}.py and B7-A1's test of `run_texts`: T16, the start lines (also with a `# outline_gaps` line that can't be read) | B2b-F1, B7-A2b, B7-A3, B7-A4, B8-U5 |

Order: O1 and O3 at once; O2 after B2b-F1 (both edit `session.py`); O4a after O2 and B10-c2; O5 after O2 and B8-U2; O4b last (without O5 the first corrected map with a farm file would lose its farm points); O6 after B7-A1. About 580k. First map a person outlines: O1, O2, O4a; heights: O3, O5, O4b.

**O4b merges** with `AT_ONCE_PX` = 4 when T8 gives 0 wrong corrections on the two maps with reads of her dot. Every map she walks later adds its reads to T8; the first correction there that ends more than 3 px off sets `AT_ONCE_PX` to 0 until the cause is found.

| Row that changes | Change |
|---|---|
| 29 B2b-F1 | none: it is built before O2, so O2 passes the plan's `portals` (§1) |
| 30 B8-U2 | none: it can be built before or after O2. "Safe spot not `added`" and `Node.added`, which O2 makes, are O5's |
| 36 B8-U4 | `check` runs `complete` and prints its open pairs as failures: an agent answers them in `node_xs`; `prove` part 3 moves only outlined nodes; `coverage_gaps` stays |
| 78 B7-E2 | safe spot snaps to the nearest outlined node; the two texts below |

Texts in other specs, all changed with O5: B8 §2.1 `restamp` (§1 above); the rows B8-U4 and B7-E2 above into their units' sections; B7's `no_way` row (§5). B7 E2: *"`Start again from the map` keeps the values of every stop with an old stop at the same x and at most 6 px above or below (the nearest one)."* And the line after a silent `restamp`: *"`The map was saved again. Its farm points still fit, so Helix kept them.`, and when heights changed ` Stops 3, 4 and 5 moved up or down with the floor.`"* With O4a: root CLAUDE.md "Map editor" and "Map CSVs"; every tip about 18 or 23 px goes.

## 8. What stays manual
- Outlining every platform, the steps and small ledges included. The program names a missing one only when a stop or a marked rope ends there.
- Answering floor or gap once for a stretch over 19 px, unless he has ticked its left point as left end and its right point as right end.
- A gap of 19 px or less between two platforms of about one height: tick the end boxes of its two points, or click the line and answer. Without that the program takes it as floor, and the minimap picture can't show it (FF2's 10 px gap shows as 2 px).
- A ledge drawn with one point: tick both end boxes or neither. With one box ticked it can look like the end of a wide platform, and Helix fills floor from it to the next point that carries the other mark.
- An added point can't be edited. To have a way elsewhere, place a point of your own on both floors at one x; the fill uses it.
- A bend inside a platform by 3 px or more needs a point at the bend: heights between two points are a straight line.
- Heights of platforms under 12 px and of those the picture does not decide: stand there (H-a).
- In a plain walk Helix does not know the portals: a way it adds can stand on one.
- Ends drawn too far out, ropes the finder misses, portals, which places are stops. Heights can't be checked with the game closed.
