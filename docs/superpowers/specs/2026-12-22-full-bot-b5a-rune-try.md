# DES-B5a: inside one rune try

Status: design for builders, 2026-12-22, code read at `p2-bot`, design at 3c6aa6b (`p2-design`). Sibling: DES-B5b (visits) starts from §1.3, §2.1 and §6. Fix round 1 after review DES-B5R and fix round 2 after DES-B5R2 are in the text.
Words as in the design: a *round* is one pass "get there, interact key, read, arrows, judge"; a *try* is a round whose four arrow keys the board accepted (C6, H154). "Interact key" is the key that opens the panel (Space today).
Marks: **[run]** measured by this unit with `scripts/des-b5a/{find,exp,vis}.py` (gitignored) on recordings on disk; **[rec]** `RUNEANA261.md` (Hong's recording of 2026-12-14); **[first value]** to be checked by M8.

## 1. Scope

### 1.1 In
H154; the icon asset and `MIN_SCORE`; the two guard questions; `panel_seen`; no walking while the panel is open; step away and look (H192); reach, height and exact spot (H165, H166, orch263-5); the waits (H193); the watch rule "hidden is not gone" (design §4.5; put here because it uses the same clear distance); saved pictures and blind labels (H191); M8.
Out (B5b): `RunePolicy`, `RuneView`, `visit` with its 120 s and 4 tries, when `idle` runs, failed answers across visits, `use_running_capture`, `walk_to_stop`, `RuneRunExtras.farm_hooks`.

### 1.2 Takes
| Name | From | Use |
|---|---|---|
| `RuneHooks` (§4.11) | filled by B2b, handed on by B5b | `interact_key`, `may_press(after_ns) -> bool`, `panel_seen(box, until_ns)`, `idle(before_interact)`; all on `route-run` |
| `HudWatch.expect` matching | B1b 2.8, only through `panel_seen` | which window counts as the rune panel; 2.4 |
| `InputLayer.tap/walk/sequence`, `InputError` | exists; B4 changes the wire, not these calls | keys |
| `TripWalker`, `Approach`, `back_node` | exist | walks |
| `CharacterLocator` | `src/route/character.py` | dot in the watch's picture |

### 1.3 Gives (to B5b; all on `route-run`, stamps `perf_counter_ns` through the run's `Clock`)
```python
# src/rune_solver/hooks.py (new in U5, or made already by B2b's F1, see U5; re-exported by run.py, which §4.11 names; see §6 S1)
@dataclass(frozen=True)
class RuneHooks: ...                      # exactly §4.11

# src/rune_solver/attempt_log.py: AttemptOutcome gains
ARROWS_IGNORED = "arrow_input_ignored"    # H154: the board refused the four arrow keys; nothing was pressed
GUARDED = "guarded"                       # may_press said no; that key was not sent

# src/rune_solver/trip.py
Answer = tuple[tuple[str, ...], tuple[str, ...]]        # (read, pressed), as today's `failed` pairs
@dataclass(frozen=True)
class RoundResult:
    outcome: AttemptOutcome
    is_try: bool                          # the arrows were accepted, or may have been (2.2); the same as `pressed is not None` in the round's record
    interact_sent: bool                   # the interact key went out, or may have: picks the wait (2.7)
    panel_opened: bool                    # the panel model gave a box
    answer: Answer | None                 # set for every try with a read, SOLVED too, but None after NOTIFY_FAILED (2.2); the caller adds it to the rune's failed list unless SOLVED
    end_ns: int                           # clock time when the round was over: the wait counts from here
    end_pos: tuple[int, int] | None       # minimap px, last read
    detail: str
    lost: str | None = None               # as TripResult.lost
class RuneTrip:
    def set_hooks(self, hooks: RuneHooks | None) -> None            # before the first round; None = as without a farm
    def _round(self, trip: _Trip, lap: int, leg: int) -> RoundResult       # one whole round with its record; never raises
    def _wait_s(self, last: RoundResult) -> float                   # 2.0 or 0.5 (2.7)
class TripResult: ...; tries: int = field(default=0, compare=False)     # P5 of DES-B2a: count of rounds with is_try; new LAST field; left out of ==, so today's tests stay
# src/rune_solver/solve.py: AttemptResult gains, all last and with a default
    arrows_cut: bool = False              # NOTIFY_FAILED on the arrows: played in part (2.2)
    t_panel_first_ns: int | None = None   # stamp of the first picture of this attempt with a panel box, also on WRONG_COUNT; t_panel_ns stays as it is
    panel_picture: np.ndarray | None = None   # 2.8
    t_picture_ns: int | None = None       # its stamp; t_panel_ns has none after a WRONG_COUNT (U7b)
```
`RuneTrip.run` becomes the loop `_round` → end? → `_retry_wait(_wait_s(last))`. B5b writes its bounded loop around the same `_round`; it must not copy its inside. `_Trip` carries `exact: bool` (2.6), `built` (today a local of `run`), `failed`, and `panel: int | None`: the stamp of the first picture in which this round's panel was seen (`AttemptResult.t_panel_first_ns`, so also on `WRONG_COUNT`). `_round` sets it as soon as the attempt returns with a panel box, and `_wait_panel_closed(trip)` (2.5) alone clears it, when the panel is closed. `None` = no panel is known to be open. B5b may move `failed` into `RuneTrip` per rune number: `_round` only reads `trip.failed` and never writes it.
**Ends for the caller:** `SOLVED`, `STOPPED`, `LINK_DOWN`, `BAD_MINIMAP`, `NO_ROUTE`, `RUNE_GONE`, and `UNREACHED` with `lost`, as `_TRIP_ENDS` and `lost` today. `FAILED`, `UNKNOWN`, `NO_PANEL`, `BAD_READ`, `UNREACHED`, `ARROWS_IGNORED`, `GUARDED` = another round may follow.
P9 needs nothing here: B5b does not call `_round` before the first proven move.

## 2. Design

### 2.1 One round
| Step | What | Ends the round with |
|---|---|---|
| 1 | stop | `STOPPED` |
| 2 | if a panel may still be open (`trip.panel` set): `_wait_panel_closed(trip)` (2.5). Then the gone check (`_sighting`) and the rune's latest place, then the trip graph if the ground point moved (as today). The gone check comes after the wait, because that can take 10 s: walked to, a rune that went meanwhile would be hidden from the watch by her own dot | `STOPPED`, `RUNE_GONE`, `NO_ROUTE` |
| 3 | fresh read; in reach (2.6) and not on a rope, else route check and `Approach.run`. A read within `reach_px` never ends the round `NO_ROUTE`: she presses from there, also when only the way to the exact spot is missing | `UNREACHED`, `NO_ROUTE`, `BAD_MINIMAP`, `STOPPED`, `LINK_DOWN` |
| 4 | with hooks: `hooks.idle(True)`, then a fresh read; not in reach any more → step 3 once more, second time → end | `UNREACHED` "moved while idle" |
| 5 | guard A: `may_press(t_read)`, `t_read` = the clock time of step 4's read (step 3's without hooks); then the stop event again, because the guard may take 1.0 s | `GUARDED` "before the interact key", `STOPPED` |
| 6 | interact key, `stimulus_ns=t_read` | refused: `NO_PANEL` at once (2.2) |
| 7 | panel wait, `panel_seen` (2.4), burst, reading, retry method (DC9): as today | `NO_PANEL`, `BAD_READ` |
| 8 | guard B: `may_press(t_read_ns)`; stop event again | `GUARDED` "before the arrow keys" |
| 9 | four arrows, one `sequence`, `stimulus_ns=t_read_ns` | refused: `ARROWS_IGNORED` |
| 10 | outcome: window, wait until the panel is closed, step away, look (2.5) | `SOLVED`, `FAILED`, `UNKNOWN` |
| 11 | rope exit after `NO_PANEL` (as today), then the second look (2.5, point 6), save, record | `RUNE_GONE` |

`attempt` gets the keywords `interact_key: Key = Key.SPACE`, `may_press: Callable[[int], bool] | None = None`, `panel_seen: ... | None = None`. Steps 5 and 6 are its beginning, so the guard sits directly before the key. Without hooks steps 4, 5 and 8 fall away and the key is Space: the supervised run and its tests see no guard.
Time after guard B: at most 1.0 s plus the burst 1.2 s plus reading, inside the game's 10 s. The reaction wait is `max(0, R - elapsed)`, so the guard's time is not added to it.

### 2.2 H154: refused is not sent
`_REFUSED = {InputError.REJECTED, InputError.TOO_LONG}`: the key list surely did not play (REJECTED: the board answered so; TOO_LONG: the PC never sent it).
| Error of | in `_REFUSED` | `NOTIFY_FAILED` (played in part) | `WRITE_FAILED`, `ACK_TIMEOUT` (not known whether it played) | `ABORTED`; `NOT_CONNECTED`, `LINK_LOST` |
|---|---|---|---|---|
| arrows | `ARROWS_IGNORED`; `pressed=None`, `is_try=False`, `answer=None`; no outcome read, no case to label; detail `arrow keys: <error>` | a try, the outcome is read, but `arrows_cut=True` and so `answer=None`: an answer that was never fully typed is not ruled out | as today: outcome is read, a try | as today |
| interact key | `NO_PANEL` at once with detail "interact key refused", no panel wait, no rope order, `interact_sent=False` | as today: `space_failed`, panel wait; `interact_sent=True` | as today: the same | as today |

`NOTIFY_FAILED` means: the board played the steps until one failed, then sent all keys up and reported it (`Helix_BLE.ino`, `runPlay`). So the list played in part, usually with fewer than four arrows.
`pressed=None` keeps the meaning "nothing was sent" of `RuneAttempt.pressed`; the answer that was chosen goes into `detail` as `chose UP LEFT ...`.
Readers of the log and what each needs: `rotation._ENDS_THE_RUN` (no: farms on), `run.py` summary and `TripLog` (count by value, so no change but a test), `saved_frames._OUTCOMES` (built from the enum: accepts by itself), `RuneVisitRecord.outcome` (a string), `src/rune_solver/CLAUDE.md` list of outcomes.

### 2.3 Icon asset
Facts **[run]**, on `data/runes/spawn/base` (324 crops) and `data/recordings/wild_boar_land_rune_2026-12-14` (162x61, scale 1):
- The icon is a flat picture: a purple diamond of 25 px, BGR (255, 102, 221) = RGB (221, 102, 255), a black outline of 16 px, a light edge. It is the same on both maps where it stands uncovered.
- Of the three boxes in `icon_boxes.json` only `00004` is uncovered; `00000` is covered by the pet, `00001` by the dot. `cut` with them **refuses**: "the cuts do not agree (the mask keeps 8 of 121 px)". A search of all 324 crops for the exact diamond finds no other uncovered one.
- `cut` wants 5 boxes on 3 maps (`MIN_BOXES`, `MIN_MAPS`). There are uncovered icons on **2** maps only. With `MIN_MAPS = 2`, box `[54, 4, 65, 15]` of `00004` and four frames of the recording (box `[99, 9, 110, 20]`), `cut_icon` gives an 11 x 11 icon with a mask of 55 px, and `RuneLocator` reads it.

| Case, best score at the rune's place | Score |
|---|---|
| icon uncovered (most pictures with the dot 8 px or more away; the pet covers it in some) | median 0.97 to 1.00 |
| dot 7.5 px right of the icon (909 frames) | median 0.897: **below today's `MIN_SCORE` 0.9** |
| dot 6 to 8 px left | median 0.84 |
| dot within 5 px | median 0 to 0.51 |
| after the solve, anywhere on the minimap (376 frames) | at most 0.563 |
| 322 crops of other maps, no rune | at most 0.601 (0.681 is `00000`, a half covered real rune) |

**Decision: `MIN_SCORE = 0.75`**, the middle between 0.60 (best wrong) and 0.90. With 0.9 an unsolved rune reads as gone while she stands at 7.5 px.
The score is made on grey pictures, so it judges the shape only: the same diamond in green scores 0.989, in red 0.851. **Decision: a match also needs `MIN_COLOUR_PX = 12` pixels within `COLOUR_TOL = 40` levels per channel of `ICON_RGB = (221, 102, 255)` in the icon-sized window at the match.** Measured (DES-B5R): real icon with score >= 0.75 at least 18 of its 25 purple pixels, over 982 pictures; best wrong matches 0.
`RuneLocator.__init__` gets `colour: tuple[int, int, int] | None = None` as last argument (`None` = shape only, for the tests with a made-up icon and for `eval_spawn`'s low-threshold probe). `from_files` gets `colour=ICON_RGB` as last argument and passes it on; `eval_spawn`'s `Kit` loader passes `colour=spawn.ICON_RGB`, read when called, so its tests can set it to `None`. In `_find` a place that fails the colour test is scrubbed like a match but not returned, and does not count against `limit`. The frame is RGB there, so no channel order is turned.
A round purple dot of the size of her own dot scores 0.44; M8 checks other players' dots on a map with players.
**Decision: `MIN_MAPS = 2`** in `rune_icon.py`: the third map guards against background in the mask, and two backgrounds that differ by more than `SPREAD_MAX` everywhere around the icon do that already (55 px mask, diamond only).
`assets/rune/{rune.png, rune_mask.png, SOURCE.json}` are committed; the set used lives in `data/runes/spawn/icon2/` with its boxes written into `SOURCE.json`.
**Limit: a dimmed minimap.** Below about 0.85 of its normal brightness the icon fails the colour test, while the dot is still found. Windows' screenshot overlay gives 0.40, and the capture finds the dimmed minimap again and publishes it (B5a-U12R). Such a picture reads as "icon not there". Nothing is built for it.

### 2.4 Guard and panel place
- `panel_seen(box, until_ns)`: in `_wait_for_panel`, through `read_panel`'s `on_panel` callback: directly after Stage A gave a box and before Stage B reads the arrows, so also when the read ends as `WRONG_COUNT`. `until_ns = t_ns of that frame + 12 s` (`PANEL_EXPECT_S`, design). A panel that is still opening can give a small first box; so it is called again whenever the new box has `_iou` < 0.9 with the last reported one ("replaces the call before", §4.11). `box` is `(x1, y1, x2, y2)` screen px, the full frame's own coordinates; plain ints.
- **Needed of B1b:** `expect` returns at once (it only hands over), may be called several times in one round, and holds for an overlay listed already. The match rule is B1b 2.8: at least 90 % of the window lies in the panel area around the box, and it was first seen at most 0.3 s after the call, or in the first picture after a hole that began at most 0.6 s after the call. The hole is the burst: it holds the camera for 1.2 s, and a panel that `HudWatch` had not listed before gets its first picture only afterwards. After `until_ns`, or for a window elsewhere, "unknown" again. The panel area is B1b's; no factor is applied here.
- **Order that this rule needs:** `panel_seen` is called before the burst, and once a read has four arrows nothing lies between it and the burst: no wait, no guard, no saving of files. When the good read comes only after `WRONG_COUNT` reads with the same box, the call is older than 0.6 s; then `HudWatch` has had its two pictures and has listed the panel before the hole.
- **Speed.** The run ends when the panel was an unknown overlay for 1.0 s; the call must come under 0.7 s after the panel's first picture. At worst the call comes after one look just before the panel, `panel_poll_s` 0.05 s and one look with it. A look costs the panel model's time (Stage A) and the grab; the arrow model (Stage B) runs only after the call. The first call of a YOLO model is slower than later ones (lazy set-up). So `prepare` runs each model twice on a black 1920x1080 picture, and the times go into the console. More than 0.3 s for the panel model's second run (2 x 0.3 + 0.05 = 0.65 s): print one warning line. Measured on this PC: 0.23 s, so about 0.5 s. `read_panel` makes the call through its `on_panel` callback, after Stage A and before Stage B.
- `may_press` False ends the round as `GUARDED`. It is not a try and rules out no answer. After guard B the panel is still open: 2.5's rule applies to the next round.
- A hook that raises is a bug in the farm: nothing catches it here; `RunSession` ends the run with its error path and `release_all`.

### 2.5 Judging: window, panel closed, step away, look
**Trap that sets the order: Left and Right are walking keys and panel answers.** While a panel is open a step would type an arrow. So nothing walks before the panel is known to be closed.

`read_outcome` becomes two functions in `solve.py`, both free of walking, so that a saved case can be replayed:
```python
def wait_outcome(shared, frames, t_keys_done_ns, clock, stop, params) -> WindowRead        # collects minimap pictures for outcome_window_s = 3.0 s from t_keys_done_ns; then one full_frame, kept for the case
@dataclass(frozen=True)
class WindowRead: minimaps: tuple[tuple[np.ndarray, int], ...]; panel_frame: tuple[np.ndarray, int] | None; stopped: bool
def judge_look(looks: Sequence[Look], rune_pos, params) -> tuple[AttemptOutcome, str]     # pure; rune_pos = the icon's centre, for "nearer than 9 px"
@dataclass(frozen=True)
class Look: t_ns: int; dot: tuple[int, int] | None; icon: bool      # one new minimap picture; dot = the dot's centre, as `CharacterLocator` gives it; icon = a match within outcome_spot_px (4) of the rune
```
and the walking part in `trip.py`. Steps 1 to 5 sit in one method, `RuneTrip._judge(trip, res, ...)`, so that the tests' scripted outcomes replace one name.
1. **Window** of 3.0 s from `t_keys_done_ns`. It judges nothing any more: she stands on the icon (hidden 100 % within 5 px **[run]**), so today's "absent on 5 frames = SOLVED" is true after every answer. It lets the game's reaction and the 3 to 4 s block run. Pictures are kept for the case.
2. **Panel closed?** Always `_wait_panel_closed(trip)`; only after it anything walks.
   `_wait_panel_closed(trip) -> AttemptOutcome | None` (`STOPPED` or `None` = closed): every 0.2 s one `full_frame` and `find`, until **two pictures in a row** have no box, or until `trip.panel + panel_life_s` = 10.5 s (the game's 10 s, R1b §2.2, and spare); then it counts as closed, because the game has closed it. It clears `trip.panel`. One picture without a box is not enough: an effect can hide the panel for a moment, and then Left or Right would go into it. Any box counts as open, wherever it lies, because a panel first caught while it opened has another box (`PANEL_SAME_IOU` is not used here). A failed grab or `find` counts as "still open". The stop event is checked before each poll.
   It holds also before a round's first walk or interact key when the round before ended with a panel open: `BAD_READ` (a wrong count too), `GUARDED` at guard B, `ARROWS_IGNORED`. And it holds when the trip ends `RUNE_GONE` or `SOLVED` with `trip.panel` set: `RuneTrip.run` waits before the walk back onto the map, because that walk and the rotation's next leg press Left and Right (B5b 2.2 does the same for a visit).
   *Longest time from the end of `idle(True)` to the step away or the end of the round:* guard 1.0 + reaction 0.4 + panel wait 2.0 + 10.5 = **about 14 s** when the panel could not be read. This is the number for B2a's table; the 80 % HP before the interact key carries it. After arrows that were sent, the step and the look can follow such a wait: about 19 s until HP is looked at again.
3. **Step away** (`_step_clear`). First a fresh read: already clear (knocked back, or off a rope) → no walk (ADJ277). Target: `step_px` = 14 px sideways from the icon's x, one `InputLayer.walk`, `intended_ms = distance * 1000 / walk_px_per_s` with the run's `MoveSet` numbers, `stimulus_ns` = stamp of a fresh read. Then `Approach._settle` and a read. Clear means `|dot x - icon x| >= clear_px` = 9. `--param clear_px` below 9 is refused: the watch has the same 9 of its own and would count no look, and nearer, her dot can hide the icon, so a wrong answer would read `SOLVED`.
   - *14*: clear distance 9 plus 1.5 times the 3 px spread of short walks (FLUID164). At 12.5 px/s that is 1.1 s from the middle.
   - *Side:* of the platform line she stands on, the sides that reach at least 14 + 2 px from the icon; both → the side of the icon she is on already; at the exact x → right; none → the longer side if it reaches 9 + 2 px, target = its end minus 2 px.
   - *Neither side is long enough* → `walker.walk_leg` to a map node: of those at least 9 px away on x or on y, plus the 2 px (`arrive_px`) within which a leg ends, and with a way back to the rune (`walker.no_route` is None; without one a wrong answer would end the run `NO_ROUTE`, ADJ277), the one the trip graph reaches most cheaply from the rune's node, as `back_node`. No such node → `UNKNOWN` "could not step clear of the rune". Works for every class, since the walker makes the moves. A leg that timed out or ended off the map ends nothing by itself: the read after it tells whether she is clear. Then the step takes as long as that leg, at most 20 s (H153), and the times of points 2 and 6 grow by it.
   - `trip.end_pos` is the last read of the step, because `_back_onto_the_map` goes by it; the record's `char_pos` stays where she pressed.
   - Not clear after the walk: one more walk for the rest; then the other side is not tried: `UNKNOWN` "could not step clear of the rune".
   - Walk errors: `ABORTED` → `STOPPED`; link → `LINK_DOWN`; others → `UNKNOWN` with the error.
   - Reads: the step reads her position as the approach does, so minimap pictures that are bad for 10 s in a row end the round `BAD_MINIMAP`, which ends the run (H152); so does a `walk_leg` of the long way that ends that way. In the second look (point 6) too.
   - She was knocked back or fell: only the distance counts, on x or on y; the next round's approach brings her back.
4. **Look** (`RuneTrip._look`: `judge_look` over the pictures from the moment she is clear; the one that is there at that moment is not counted). `RuneTrip` gets the dot by its last keyword `dot`, which `attach` fills with the watch's `CharacterLocator`; without it nothing is ever `SOLVED`. Each new minimap picture: icon seen (a match of 2.3, shape and colour) → `FAILED` at once ("rune still shown"). This is safe on one picture: after a solve no place scores above 0.563, and the icon goes 0.5 s after a solve **[rec]**, over 2.5 s before.
   Not seen on all pictures for `clear_look_s` = 1.5 s, and at least `gone_frames` = 5 of them → `SOLVED`. *1.5 s:* with the dot 9 px or more away the icon was still hidden in 139 of 3,980 pictures, by the pet; the longest stretch was 0.95 s **[run]**.
   A picture without the icon in which the dot is missing or nearer than 9 px (on x and on y, the watch's rule) is no look and starts the 1.5 s again. One with the icon counts wherever the dot is. No decision `look_limit_s` = 4.0 s after she was clear → `UNKNOWN` "no clear look at the rune"; `judge_look` counts the 4.0 s from the first picture and gives the same `UNKNOWN` for "not decided yet", so the caller goes on taking pictures until its own clock says 4.0 s.
   A minimap that is dimmed for the whole 1.5 s (2.3) gives a wrong `SOLVED`. Accepted: it needs somebody at the PC, and the rune is seen again afterwards, so its answer becomes a failed one and the next visit follows (B5b 2.2).
5. The window's full frame and all looks go into the case (2.8).
6. **An answer nobody could judge** (ADJ277). An answer that ended `UNKNOWN` may have solved the rune. Then the interact key opens nothing, she stands on the rune's place, where her dot keeps the watch from seeing that the rune is gone (2.6), and she would press until a stop: a minimap that stood still for 3.5 s was enough **[run]**. So `_Trip` has `unjudged: bool = False`. In `_round`, after the rope exit and before `end_ns`: an attempt whose answer was typed and judged (`res.outcome is None`) sets it to `outcome is UNKNOWN`. A panel box without a judged answer changes nothing (ADJ279B): the model can see a panel that is not there, and one such box would bring the endless pressing back (28 presses in 2 minutes **[run]**). Else, when `outcome is NO_PANEL`, the interact key went out or may have (`t_space_ns`) and `unjudged` is set, the round calls `RuneTrip._look_again`:
   - `trip.panel` = now, then `_wait_panel_closed`: a panel that opened late would take the step as an answer. `STOPPED` ends the round.
   - `_step_clear`; its `UNKNOWN` (not clear, or the key refused) becomes `NO_PANEL`, its other ends stay as they are.
   - Then every `poll_s` for at most `look_limit_s`: the rune is gone for the watch (`_sighting` is None) → `RUNE_GONE` "an answer before was not judged, and the rune is gone"; the watch saw the icon after she was clear → `unjudged = False` and `NO_PANEL` "looked again: rune still shown"; time over → `NO_PANEL` "looked again: no clear look at the rune", and the next `NO_PANEL` round looks again.
   **The watch decides, not `_look` or `judge_look`:** the rotation never starts a second trip for a rune number that ended `RUNE_GONE`, so that may only be said when the watch has given the number up. After 1.5 s with the pet on the icon it has not, and the rune would be left alone for the rest of the run. Not `SOLVED`: nobody knows who solved it, and the sign-off must not count it. No look without such an answer (ruling B5a-U3-D1 = A).
   Cost: 3 to 4 s with the way back, once per unjudged answer, because the icon she then sees clears the mark; also when a real panel opened in between and was not answered. Where the platform has no room for the step it is a leg of at most 20 s each way. Not covered: a wrong box in every round, because such a round ends `BAD_READ` and no look follows; the visit's 120 s or F12 ends it. From the interact key's guard to the end of the round at most 1.0 + 0.4 + 2.0 + 0.3 + 1.1 + 0.2 + 4.0 = 9 s, inside the 19 s of point 2.

Cost after the window: a failed try about 0.3 s for the two pictures without a panel + 1.1 s walk + 0.2 s settle + one picture = 1.7 s (design: 1.5 s); a solved one 3.1 s, once per rune.
**A pet that rests on the icon for longer than 1.5 s** gives a wrong `SOLVED`. What follows: the watch sees the same rune again, under the same number if it comes back before 3 absent looks (2.6), so B5b starts another visit; `answer` is set on `SOLVED` too, so B5b can put it on the failed list when a rune is seen again within `outcome_spot_px` of the place of a `SOLVED` round.

### 2.6 Reach, height, exact spot
| `RuneParams` field | Old | New | Source |
|---|---|---|---|
| `rune_dy_px` | 0 | 1 | dot minus icon +0.5 to +1.5 at every place where the key worked **[rec]**, H166 |
| `reach_px` | 3 (int) | 7.5 (float) | H165; worked from 5.5 px left to 7.5 px right **[rec]**. Reads are whole px, so it acts as 7 |
| `same_platform_px` | 3 | 3 | the height check stays (orch259b-1); the platform's own step of 1 px is inside |
| `exact_px` | - | 2 | walks end within 2 px of their target 64 % of the time (FLUID164), five walks are allowed |
| `retry_wait_s` | 8.0 | 2.0 | H193 |
| `unreached_wait_s` | - | 0.5 | H193 |
| `clear_px`, `step_px`, `clear_look_s`, `look_limit_s`, `panel_life_s` | - | 9, 14, 1.5, 4.0, 10.5 | 2.5 |

- `in_reach(char, rune, params, reach=None)`: `reach` replaces `reach_px`. The y half does not change.
- After a round with `outcome NO_PANEL` and `interact_sent`: `trip.exact = True`. The next round calls it in reach only within `exact_px`, so she walks to the rune's own x and presses there; `Approach.run(..., reach=exact_px)`. If the approach ends `UNREACHED` "not in reach after 5 walks" but the last read is within `reach_px`, she presses from there. The same when the map has no route to the exact spot, at the round's start or at a route check inside the approach (ruling B5a-U4b-D1 = A): `NO_ROUTE` ends the run, and a press from within reach needs no route. `exact` goes back to False after any round that opened a panel.
- `Approach.run` step 6 compares `abs(dx) <= reach` (the same argument), or the final walk is never made in exact mode.
- "In reach on x, out on y" stays `UNREACHED` with its text; the console adds the measured dy once per rune, so a wrong `rune_dy_px` is seen.

**Watch rule (hidden is not gone).** `RuneWatch(..., dot: Callable[[np.ndarray], tuple[int, int] | None] | None = None, clear_px: int = 9)`. `dot` runs on the same copied picture as the matcher (`CharacterLocator`, dot centre in minimap px). A look without a match while the current rune is present or recent is an *absent look* only if the dot was found and is at least `clear_px` from `current.pos` on x or on y. Otherwise it is no look: `present`, `looks_absent`, `last_seen_ns` keep their values and `prev_look_ns` is not moved. `dot=None` = as today.
A match keeps its rule. 3 absent looks at 1 Hz are longer than the pet's 0.95 s. If the dot is not found for long, `BAD_MINIMAP` ends the run, so a stale `present` cannot live on.
A dimmed picture (2.3) with the dot 9 px or more away is an absent look like any other: after 3 of them the rune gets a new number, and B5b's `RuneBook` joins it to the old one.
`_sighting` and B5b's `view().present` inherit the rule, so the rune keeps its number, `first_seen_ns` and failed answers while she stands on it.

### 2.7 Waits
`_wait_s(last)` = `retry_wait_s` when `last.interact_sent`, else `unreached_wait_s`; counted from `last.end_ns`, in slices of `poll_s` as today, stop and gone checks before each. `_wait_panel_closed` of the next round comes on top only while a panel is open. Both run kinds use them. `run.py` keeps refusing `--param retry_wait_s` (`_FIXED`) and refuses `unreached_wait_s` too: both are Hong's numbers.
Retry after a failed try, from the arrows on: 3.0 window + 1.7 panel, step and look + 2.0 wait + about 1 s walk back = 7.7 s, past the 3 to 4 s block.

### 2.8 Saved pictures, labels, sign-off
Per round with a panel, in the trip's folder (`rune<NNN>_trip<NN>_attempt<NNN>/`, under `data/`):
| File | Content |
|---|---|
| `panel.png` + `panel.json` | the picture the read used (`AttemptResult` gains `panel_picture: np.ndarray | None`, already cut), cut to the panel box plus 40 px; box, `t_ns`, and `read` and `pressed` (U7b: `score` has the solver's arrows from there; `case.json` has none). New: without it a round with four still arrows has no picture of its arrows |
| `burst/` | as today |
| `outcome/` | the case: window pictures, look pictures with `t_ns` and dot, `case.json` |
| `outcome/panel_frame.png` | now cut to the panel box plus 40 px, no longer the whole monitor (design §2.4, privacy: only the game picture may be written) |

`case.json`: `read_params` holds the fields `judge_look` uses (`OUTCOME_READ_FIELDS` = `outcome_window_s, gone_frames, outcome_poll_s, outcome_spot_px, clear_px, clear_look_s, look_limit_s`), new keys `first_clear` (index of the first look picture; the number of pictures when she never got to look) and `dots` (one entry per look picture, null = her dot was not found; so the two together give the number of pictures, and a case where they do not is refused). The window's pictures and the look's are one frames folder, `outcome/minimap/`, in time order. A case is saved for every judged answer, `STOPPED` and "not clear" included. No old case exists (without the icon asset `run` ends at `prepare`), so the reader accepts the new form only and names a missing key. `eval_outcome` replays through `judge_look` and stops calling a camera stand-in.

**Labels (H191), tool `python -m src.rune_solver.harness.blind_labels`** (no key, no camera):
- `export --trips DIR --out DIR`: one folder per case with a random name `c<4 digits>`, in it only pictures: `panel.png`, `burst_00..NN.png`, `minimap_before.png` (first window picture), `look_00..NN.png`. The link from random name to case goes to `<out>/../<out name>_key.json`, outside the folder. It copies no `case.json`, no log, nothing with `read`, `pressed`, `read_as`.
- The labelling agent gets only the export folder and writes `labels.json`: `{"c0412": {"arrows": ["UP","LEFT","RIGHT","DOWN"] | null, "solved": true | false | null, "note": ""}}`; null = the pictures do not show it. Its brief must not name the run folder, and it opens nothing else. The brief does not say how the solver judges, nor that the number of pictures means anything: the solver stops at the first sighting of the icon, or after 1.5 s without one, so the count would give its judgement away.
- `score --labels F [--second F2] --key F`: checks the format, writes `expected.txt` (`solved`/`failed`) and `arrows.txt` into the cases, prints arrows right out of read, solves judged right, and lists each case where label and solver differ. Each of those goes to a second agent under the same rules, whose file is `F2`; two against one decides, all three different = not labelled. `expected.txt` is written only for a settled case: label and solver agree, or the second label decides (`arrows.txt` follows the same rule for the arrows). While a differing case has no second label `score` lists it, writes no label at all (a sign-off run too early would else pass on the cases that agree) and exits 1; the sign-off is run after a `score` that exits 0.
- **Sign-off (H128 as in design §7, phase 2; H191), `blind_labels signoff --runs DIR [DIR ...]`**: one line per rune and one verdict (exit 0 = pass, 1 = not passed, 2 = a file is missing or not readable). `DIR` is a run folder: `stop.json` (`rune_sightings`: `rune`, `pos`, `prev_look_ns`, `first_seen_ns`, `last_seen_ns`; `trigger_ns`, or `run_end_ns` when it is null), `rune_attempts.jsonl`, and the cases under `trips_dir` of `session.json`. A case belongs to the record of the same `rune` whose `start_ns` to `end_ns` holds the case's `t_keys_done_ns`; attempt numbers start again at 1 in every visit, so they do not decide it.
  Inside one run, watch numbers are grouped into runes as `RuneBook` does (B5b 2.2; its `SAME_RUNE_PX` and `SAME_RUNE_S`): same place within 4 px, and less than 600 s between the last time the rune is on record (`first_seen_ns` and `last_seen_ns` of its numbers, `end_ns` of its rounds; `RuneBook` goes by the last sight too) and the next number's `first_seen_ns`. The rune's `prev_look_ns` and `first_seen_ns` are those of its first number.
  - *timed* = `prev_look_ns` is not null; the 2 minutes run from `prev_look_ns` to `end_ns` of the first `SOLVED` round that no label calls wrong and after which the same rune has no further round (`RUNE_GONE` aside) and no further number (a rune that comes back was not solved), and whose `end_ns` is not earlier than the `last_seen_ns` of any of the rune's numbers (else the watch still saw the rune after it). `RuneRunExtras.stop_keys` writes `last_seen_ns` (it is in `RuneSighting`) as a new last key of each entry of `rune_sightings`. For that, `RuneWatch.sightings()` must carry the stamp of each number's latest present look: today it gives each number as it was at its first look, so `last_seen_ns` would always equal `first_seen_ns`;
  - *there at the start* (`prev_look_ns` null): must be solved in the same sense, has no time, is not one of the 10;
  - *not counted*: first seen less than 120 s before the run's end, solved or not;
  - *ruled out*: only from a file `ruled_out.json` in the run folder with Hong's words, `[{"rune": 3, "words": "..."}]`; empty words are an error;
  - labels: this check alone skips a run without a labelled case. The runes of such a run are timed and judged like all others, so an unsolved one still means "not passed". At least one labelled case over all runs; every labelled case must agree with the solver's judgement (solved or not) after the second agent. `UNKNOWN` is no judgement: it neither agrees nor disagrees, and it solves nothing.
  Pass = at least 10 timed runes and every counted one solved, the timed ones within 120 s. Beside it, without deciding: median time from sighting to solve, tries per rune (rounds with `pressed`, H126's 4), `arrow_input_ignored` count. Nothing here touches `ACCURACY_UNVERIFIED` (H126): it stays True until Hong takes it off.

### 2.9 Stops and missing inputs
| Event | Effect |
|---|---|
| F12, `SafetyMonitor`, any stop | event seen before each key, each poll, and after each guard; `release_all` by `stop_now` cuts a running `sequence` or `walk` (`ABORTED` → `STOPPED`) |
| death or unknown window in the round | guards say no; the monitor ends the run by its own rule |
| camera busy or no picture | panel wait polls on; `NO_PANEL` with the last failure text; guard: no newer `HudState` in 1.0 s → `GUARDED` |
| minimap frozen in the look | no new picture = no look → `UNKNOWN` after 4.0 s; then the next fresh read ends with `BAD_MINIMAP` after 10 s |
| model error | `BAD_READ`, as today |
| rune gone while walking to it | gone check at the next round, `RUNE_GONE` |

### 2.10 Every class (H198)
Nothing here names a class. The step is a walk, which every class has; its time comes from the `MoveSet`'s walking speed; the long way out is the walker's. Example Night Lord (`flash_jump`): its data row in `CLASS_TABLE` and a profile with another interact key are enough; the round is the same calls. A test runs one round with a made-up class that has no teleport and an interact key other than Space.

## 3. Traps in the code
| Where | Trap |
|---|---|
| `solve.read_outcome` | "absent on 5 frames" is true whenever she stands within 5 px: every wrong answer reads as `SOLVED` today |
| `solve._wait_for_panel` | sets `t_panel_ns` only when `read_panel` succeeds; on `WRONG_COUNT` only `panel_xyxy`. So the wait for a closed panel takes `t_panel_first_ns`, set in the `on_panel` callback at the first Stage A box |
| `spawn.RuneLocator.from_files` | asks for the purple of the real icon from U2 on: `test_spawn` tests 5b and 12 and `test_eval_spawn` use made-up icons, so they pass or set `colour=None` |
| `rune_fakes.ScriptedAttempts` | stands in for `attempt` and `read_outcome` by name in `trip`, with a fixed list of parameters: new keywords of `attempt` (U5) and the switch to `_judge` (U6b) must be made there too |
| `solve.attempt` step 7 | sets `progress.pressed` **before** the send; for `ARROWS_IGNORED` it must be taken back to `None` |
| `trip.RuneTrip.run` step 4 | adds to `trip.failed` whenever `res.outcome is None`; with `RoundResult` only the caller adds, or an answer is counted twice |
| `trip.RuneTrip.run` step 3 | a read in reach skips the approach, so "walk to the exact spot" needs both this test and `Approach.run` steps 4 and 6 to use the same `reach` |
| `trip.ground_point` | adds `rune_dy_px`; the trip graph's node is built there, so changing 0 to 1 moves the rune's node by 1 px: pinned numbers in `test_trip*.py` and `test_trip_graph.py` change for this reason only |
| `Approach._settle` | returns `(None, False)` when nothing settled: read again before measuring the clear distance |
| `Approach.restart_wait` | must be called after the step's walk and before its reads, else old bad-picture time counts |
| `RuneWatch.look` | has two exits before matching (no frame, same frame); the dot is looked for only on a copied new frame, outside the lock |
| `run.py` `_ZERO_OK`, `_ANY_VALUE`, `_FIXED` | parse `--param` by the type of the default: `reach_px` becomes a float, new fields need a range (above 0) |
| `rune_params.OUTCOME_READ_FIELDS` | drives `saved_frames`' checks and `eval_outcome`: extending it is the format change |
| `rune_icon.cut_icon` | the first box is the reference and must be an uncovered icon: `00004` first |
| `rune_icon` CLI `cut` | `--out` may only be `assets/rune`, sets only under `data/`; a worktree has no `data/`: run it with the set of the main checkout |
| `CameraFrameSource.full_frame` | holds the camera lock: while the panel is polled at 0.2 s in `_wait_panel_closed`, minimap pictures come slower, not never |
| `_LINK_DOWN` | exists in `solve.py` and `trip.py`; `_REFUSED` goes into `solve.py` once and is imported |
| import contract o | `rune_solver` may not import `src.screen`: `RuneHooks.panel_seen` writes the box type out as `tuple[int, int, int, int]` |

## 4. Build plan
Order: U1, U2, U3, U4a, U4b, U5, U6a, U6b, U7a, U7b; no unit needs a later one. All in `src/rune_solver/`, tests in `tests/rune_solver/`. Every unit ends with `python tools/check.py --full` green, and the package's `CLAUDE.md` corrected for what it changed.
Reading, for every unit: read the test files by test name, not whole; `trip.py`, `run.py` and the package's `CLAUDE.md` by the functions and sections the unit touches; of this spec parts 1 and 3 and the sections the unit names.

| Unit | Content | Size, all reading included | Waits for | Subtle |
|---|---|---|---|---|
| U1 | H154: refused is not sent | ~65k | nothing | no |
| U2 | icon asset, `MIN_SCORE`, colour | ~70k | nothing | no |
| U3 | watch rule "hidden is not gone" | ~60k | U2 | threads |
| U4a | `_round`, `RoundResult`, `TripResult.tries` | ~85k | U1 | no |
| U4b | waits, reach, height, exact spot | ~90k | U4a; not beside U3 (both change `run.py`) | timing |
| U5 | hooks inside the round | ~95k | U4b, U3 | timing |
| U6a | `judge_look`, `wait_outcome`, `_wait_panel_closed`, `trip.panel` | ~80k | U5 | keys into an open panel |
| U6b | step away, and the new judging joined into the trip | ~95k | U6a, U2 | timing, keys into an open panel |
| U7a | the case's new form, `eval_outcome`, old names out | ~95k | U6b | data on disk |
| U7b | `panel.png`, `blind_labels` with `export`, `score`, `signoff` | ~95k | U7a, B5b V1; not beside B5b V2, V3, V4 | data on disk |

About 830k over 10 units. U1 and U2 may be built side by side (only the package's `CLAUDE.md` overlaps). B5b's V1 can be built at any time, V2 after **U7a**; U7b not beside V2, V3 or V4 (`trip.py`, `run.py`).

**U1. H154.** Files `solve.py`, `attempt_log.py`, `trip.py` (step 4), `CLAUDE.md`. Sections 2.2.
Tests first, in `test_solve_attempt.py`: `test_refused_arrow_keys_are_arrows_ignored` for REJECTED and TOO_LONG (today `outcome is None`, `pressed` set); `test_uncertain_arrow_errors_still_read_the_outcome`; `test_arrows_played_in_part_are_marked` (`arrows_cut` only for `NOTIFY_FAILED`); `test_refused_interact_key_ends_at_once` (today it waits 2 s); in `test_trip.py`: `test_refused_arrows_rule_out_no_answer_and_save_no_case`; `test_arrows_played_in_part_rule_out_no_answer` (today the pair goes into `failed`); `test_attempt_log.py`: the value goes through the JSON file; `test_rotation.py`: the run goes on after it.
Done: a refused send appears as `arrow_input_ignored` in `rune_attempts.jsonl` and in the run's end lines.

**U2. Icon asset, `MIN_SCORE`, colour.** Files `assets/rune/*`, `spawn.py` (`MIN_SCORE`, `ICON_RGB`, `COLOUR_TOL`, `MIN_COLOUR_PX`, `colour`), `harness/rune_icon.py` (`MIN_MAPS`), `harness/eval_spawn.py` (passes the colour), small fixtures `tests/fixtures/runes/icon/` (minimap crops only: `00004`, dot at +7.5, dot at 0, pet over the icon, after the solve). Section 2.3.
Method: as in 2.3 (`scripts/des-b5a/exp.py` holds the steps, `scripts/des-b5r/c.py` the repainted icons). Tests first: `test_real_icon_found_uncovered`, `test_real_icon_found_with_the_dot_at_7_5` (fails with 0.9), `test_hidden_and_solved_pictures_have_none`; `test_same_shape_in_another_colour_is_no_rune` (green: 0.989 today); `test_wrong_colour_does_not_hide_the_real_icon` (both in one picture, `limit` 1); existing `cut` test for too few maps moves to 2; the made-up icons of `test_spawn` and `test_eval_spawn` get `colour=None` (part 3).
Done: `RuneLocator.from_files()` succeeds in a fresh clone; rerun over the recording gives the table of 2.3, colour test on.

**U3. Watch rule.** Files `watch.py`, `run.py` (`attach` passes the locator as `dot`). Section 2.6, "Watch rule". Tests first in `test_watch.py`: `test_hidden_under_the_dot_keeps_number_and_present` (30 looks; today it is a new rune after 3), `test_absent_counts_from_9_px`, `test_no_dot_is_no_look`, `test_without_dot_as_before`. The character locator must be safe to call from two threads (the walker uses its own): give the watch its own instance.
Simulated check: the recording played through the watch keeps rune number 1 from its first picture to the solve.

**U4a. Refactor to `_round`.** Files `trip.py`, `runtime.py` only if it copies `TripResult` field by field. Section 1.3. No change of behaviour: `run` becomes the loop around `_round`, the one wait of today stays, `run` adds to `trip.failed` from `RoundResult.answer`. **`test_trip.py`, `test_trip_approach.py` and `test_rotation.py` stay green unedited**; new tests go beside them: `test_tries_counts_only_accepted_arrows`, `test_round_result_fields` (one case each for a solve, a failed try, `NO_PANEL`, `ARROWS_IGNORED`, arrows cut, `UNREACHED`).

**U4b. Waits, reach, height, exact spot.** Files `trip.py` (`_wait_s`, `in_reach`, `Approach.run`), `rune_params.py`, `run.py` (`--param`). Sections 2.6 (table and first list) and 2.7. Each number and rule with its test: `test_wait_is_2_s_after_the_interact_key`, `test_wait_is_half_a_second_when_not_reached`, `test_no_panel_walks_to_the_exact_spot_then_presses`, `test_exact_not_reached_presses_from_reach`, `test_presses_at_7_px_without_walking`, `test_height_2_px_off_passes_and_5_does_not`, `test_params_refuse_unreached_wait_s`. Old tests change only where they pin 8.0 s, reach 3 or the rune's node (part 3, `ground_point`).

**U5. Hooks inside the round.** Files `attempt_log.py` (`AttemptOutcome.GUARDED = "guarded"`, after `ARROWS_IGNORED`, with a comment: H154/C6, `may_press` said no, that key was not sent; no try), `hooks.py`, `solve.py`, `detector.py` (`read_panel(..., on_panel=None)`), `trip.py` (`_round`, `set_hooks`), `run.py` (re-export, model warm-up in `prepare`), `rune_fakes.py` (`ScriptedAttempts.attempt` takes the new keywords). Sections 2.1 and 2.4. Stand-in for the farm: a recorder with a list of answers. `hooks.py` may exist already: B2b's F1, when it is built before this unit, makes it with exactly the lines of `RuneHooks` in §4.11, and `run.py` then imports the class for F1's stub `farm_hooks` (B2b, S17). Go on from that file; do not define the class a second time. Tests first: `test_guard_no_before_interact_sends_nothing`; `test_guard_no_before_arrows_sends_no_arrow_and_is_no_try`; `test_guard_gets_the_last_burst_stamp` and `..._panel_stamp_without_a_burst`; `test_stop_during_the_guard_sends_nothing`; `test_panel_seen_on_wrong_count`, `..._before_stage_b`, `..._again_when_the_box_grew`; `test_panel_seen_comes_before_the_burst` (order of calls: `panel_seen`, reading, burst, nothing between); `test_idle_then_fresh_read_then_guard`; `test_interact_key_from_hooks`; `test_without_hooks_same_calls_as_before` (compares the call list of the old round). `test_attempt_log.py`: `"guarded"` at the end of the pinned list in `test_attempt_outcome_values_are_the_r3_strings`; `test_rotation.py`: `O.GUARDED` in the list of `test_11b_any_other_trip_end_leaves_the_walker_going`.
Until U6a a farm must not use the hooks: after a guard's no the next round could still walk with the panel open. Nothing calls `set_hooks` before B5b V4, so this is only a note.

**U6a. The parts of the judging, and the wait for a closed panel.** Files `solve.py` (`Look`, `judge_look`, `WindowRead`, `wait_outcome`, `t_panel_first_ns`), `trip.py` (`trip.panel`, `_wait_panel_closed`, step 2 of the round), `rune_params.py` (`clear_px`, `clear_look_s`, `look_limit_s`, `panel_life_s`), `run.py` (`--param` ranges). Section 2.5, points 1, 2 and 4.
The trip still judges with `read_outcome` in this unit: it calls `_wait_panel_closed` only at step 2 and in `run` at the end of a trip that is `SOLVED` or `RUNE_GONE` (2.5), and a round whose `read_outcome` says `panel_gone` does not set `trip.panel`.
Tests first. `judge_look`: one sighting = failed, 1.4 s and 1.5 s, five looks, dot too near restarts, no dot, 4.0 s limit. `wait_outcome`: pictures of the whole window, one full frame at its end, a stop. The wait: `test_one_missed_picture_is_not_closed`; `test_wrong_count_panel_is_waited_for`; `test_wait_ends_10_5_s_after_the_first_picture`; `test_failed_grab_is_still_open`; `test_stop_in_the_wait`; `test_next_round_does_not_walk_or_press_while_the_panel_is_open` for `BAD_READ`, `GUARDED`, `ARROWS_IGNORED`; `test_rune_gone_with_the_panel_open_waits_before_the_walk_back`.
`read_outcome`, `OutcomeRead` and `OUTCOME_READ_FIELDS` stay unchanged.

**U6b. Step away, and the joined order in the trip.** Files `trip.py` (`_step_clear`, `_judge`, and as its own commit `_look_again`), `rune_params.py` (`step_px`), `run.py` (its `--param` range, and the switch-off at its end), `rune_fakes.py`. Section 2.5, whole.
`_round` calls `_judge` in place of `read_outcome`, and `trip.panel` is set after every attempt with a panel box. `ScriptedAttempts` puts its scripted outcome in place of `RuneTrip._judge`, so the scripts of the old tests stay as they are; the end-to-end test of `test_trip.py` with the real attempt is written anew.
`read_outcome`, `OutcomeRead` and `OUTCOME_READ_FIELDS` stay in U6b, used only by `eval_outcome`, `saved_frames` and their tests; the trip no longer calls them. Between U6b and U7a the trip saves no outcome case (one line `save: outcome case not saved before U7a` in the detail); the tests of `test_trip.py` that look at a saved case (search `save_outcome_case`, `load_outcome_cases`) get `pytest.mark.skip(reason="B5a U7a")`. **No real rune run is possible between U6b and U7a:** U6b replaces the last two lines of `run.py` by
```python
if __name__ == "__main__":
    print("error: rune runs are switched off until B5a U7a, because a trip would save no outcome case", file=sys.stderr)
    sys.exit(2)
```
`main` itself stays, so the tests that call it stay green. Test `test_rune_run_is_switched_off` in `test_rune_run.py` (a subprocess with `HELIX_NO_ELEVATE=1`, marked `slow`: exit 2 and the line). A farm run cannot take runes before B5b V4, which comes after U7a.
Tests first: `test_wrong_answer_at_the_icon_is_failed` (**today `SOLVED`: the reason for the unit**); `test_no_walk_while_the_panel_is_open` (still shown when the window ends; hidden in one picture); `test_side_with_room`, `test_short_platform_walks_to_a_node`, `test_not_clear_is_unknown`, `test_stop_and_link_down_in_the_step`, `test_answer_set_on_solved`; `test_class_without_teleport`; for point 6, with the real `RuneWatch`: `test_solved_but_unjudged_rune_ends_gone`, `test_pet_on_the_icon_for_2_s_does_not_end_the_trip`, `test_late_panel_is_waited_for_before_the_second_step`.
Simulated check: the dot and icon positions of the recording fed to `judge_look`: no stretch before the solve gives `SOLVED`, the stretch after it does.

**U7a. The case's new form.** Files `saved_frames.py`, `trip._save`, `harness/eval_outcome.py`, `rune_params.py` (`OUTCOME_READ_FIELDS` as in 2.8), `solve.py` (`read_outcome`, `OutcomeRead`, `_Window`, `PANEL_SAME_IOU` and `test_solve_outcome.py`'s tests of them go), `run.py` (its last two lines) with `test_rune_run.py`. Section 2.8, table and `case.json`. Tests first: `test_case_replays_to_the_same_outcome`, `test_old_case_names_the_missing_key`, `test_no_saved_picture_is_larger_than_the_panel_cut` (the case's `panel_frame.png`); the skipped tests of U6b are rewritten for the new form and the marks removed.
Done: no `skip` with "B5a U7a" is left, and `git grep read_outcome` finds nothing under `src/` and `tests/`. `sys.exit(main())` is back, `test_rune_run_is_switched_off` is gone, and `git grep "switched off until B5a U7a" -- src tests` finds nothing.

**U7b. `panel.png` and blind labels.** Files `solve.py` (`panel_picture`), `trip._save` (`panel.png`, `panel.json`), `harness/blind_labels.py`, `run.py` (`stop_keys` and the key list in its docstring), `watch.py` (`sightings()`); imports `SAME_RUNE_PX` and `SAME_RUNE_S` from B5b V1's `rune_book.py`. Section 2.8, whole. For `last_seen_ns`: in `look`'s branch that updates the current rune, also `self._sightings[-1] = replace(self._sightings[-1], last_seen_ns=t_ns)` (the other fields of the entry stay as at the first look), and `rune_fakes.FakeWatch.sightings()` does the same. Four old tests change, in their expected values only (tried on a copy of `p2-bot`): `test_14_sightings_keep_each_rune_as_first_seen` (rune 1's `last_seen_ns` is the stamp of its second sighting), and in `test_rune_run.py` the tests 8b, 10 and `test_stop_keys_read_the_watchs_sightings_only_once_it_started` get the new key. Tests first: `test_panel_picture_is_cut_and_saved_without_a_burst`; `test_export_holds_no_answer` (searches every exported file and name for `read_as`, arrow names, the rune number and the folder name); `test_score_writes_expected_and_lists_differences`. For `signoff`: `test_ten_timed_runes_pass_and_nine_do_not`; `test_timed_rune_after_121_s_fails`; `test_rune_there_at_the_start_must_be_solved_and_is_not_one_of_the_10`; `test_rune_first_seen_119_s_before_the_end_is_not_counted` (with `trigger_ns`, and with `run_end_ns` when it is null); `test_ruled_out_needs_words`; `test_unlabelled_run_does_not_fail_the_label_check`; `test_unsolved_rune_in_an_unlabelled_run_does_not_pass`; `test_no_label_at_all_does_not_pass`; `test_a_label_against_the_solver_does_not_pass`; `test_solved_round_a_label_calls_wrong_does_not_count`; `test_solved_rune_that_comes_back_was_not_solved`; `test_rune_still_seen_after_the_solved_round_was_not_solved`; `test_differing_case_without_a_second_label_is_open`; `test_two_watch_numbers_at_one_place_are_one_rune`; `test_case_finds_its_round_in_the_second_visit`; `test_the_side_numbers_do_not_decide`.

### M8: first real runes, in two parts
**M8a, the supervised rune run (`python -m src.rune_solver.run`), after U7a.** Hong starts it and stays at the PC; U7b, B5b and the farm are not needed. Before it: U6b's simulated check and the end-to-end test of `test_trip.py`; a map on which a short walk went well; a rune already on the map, because this run kills nothing. It notices no other player and reads no HP: the person does. It is practice, never a sign-off run (H128, H158).
**M8b, runes in the farm run, after U7b and B5b V5** (H169 and H187 rules). Before it: the whole trip once in the farm simulator with a made-up panel (B5b V5).
Rows for M8b only: "panel's first picture to `panel_seen`", "model box against drawn window" (the comparison with B1b's area; the box and the recording come from M8a), "other players' dots", "first grab after the burst; oldest `HudState`". All other rows: M8a first, M8b again. "Does walking right after a wrong answer hurt her" is read from the recording's HP bar in M8a. Without M8a, M8b measures every row.
| Fact | Read from | Good when | If not |
|---|---|---|---|
| the key opens the panel; from where | `rune_attempts.jsonl`: `char_pos`, `NO_PANEL` | opens within 7 px | `reach_px` down to the largest distance that worked; exact spot repairs it meanwhile |
| panel's first picture to `panel_seen` | game recording stamps against `ExpectCall.t_ns` | < 0.7 s | poll faster or a smaller model input; else B1b/B6a hear the number |
| time from the key to the panel | `t_space_ns`, `t_panel_ns` | under `panel_wait_s` 2.0 | twice the largest seen |
| model box against drawn window | recording and `ExpectCall.box` | the drawn panel lies at least 90 % inside B1b's panel area | B1b's panel area (its 2.8) |
| does the model miss an open panel | `NO_PANEL` rounds against the recording, and pictures without a box while the panel is seen | no `NO_PANEL` with the panel open; never two pictures in a row without a box | more pictures in a row in 2.5 |
| other players' dots | `rune_sightings` on a map with players | none | higher `MIN_COLOUR_PX` |
| place and look of the panel, of success and failure | recording | written down with pictures | - |
| height | dy per round | +1 or +2 | new `rune_dy_px` |
| icon score near 7 px and clear, on this map; stretch hidden by the pet | look pictures | >= 0.75; < 1.5 s | new number from the pictures |
| panel gone after the last arrow; how long it stays unanswered | recording, `_wait_panel_closed` | within the 3 s window; <= 10.5 s | longer number |
| first grab after the burst; oldest `HudState` (O16) | `HudState.t_ns` | <= 2 s | tell B6a |
| does walking right after a wrong answer hurt her | HP in `HudState` during the step | no loss | wait out the block first (+1 s) |
An agent never fails a rune on purpose to see the failure look.

## 5. Open facts
| Fact | Until then | Settled by | Blocks |
|---|---|---|---|
| the pet standing on the icon longer than 0.95 s | 1.5 s, and B5b visits again | M8 pictures | nothing |
| what the interact key does while a panel is open | never pressed then (2.5) | not needed | nothing |
| whether the interact key works from 5.5 to 7.5 px left | allowed; exact spot after a miss | M8 | nothing |
| look of the icon on maps with a scaled minimap | `RuneLocator` fits scale 1 only; not found = no visits | M8 on each farm map, M2 (O3) | only runes on such a map |
| summons on the minimap covering the icon | treated like the pet | M13 | nothing |
| a panel that is open but that the model never saw (`NO_PANEL`, camera busy, or `BAD_READ` "Stage A: ..." because the panel model failed): `trip.panel` stays empty, and the walk to the exact spot, or the step of the second look (2.5, point 6), can type into it | accepted: costs one wrong answer and the game's 3 s | M8 compares `NO_PANEL` rounds with the recording | nothing |

## 6. Proposed shared changes
| Id | Name | Change | Why |
|---|---|---|---|
| S1 | `RuneHooks` (§4.11) | defined in `src/rune_solver/hooks.py`, re-exported by `src/rune_solver/run.py`; users keep the import from `run` | `solve.py` and `trip.py` need it and `run.py` imports them: a circle otherwise |
| S2 | `RuneHooks.panel_seen` (§4.11) | "on the first box, **and again when the box changes** (overlap with the last one under 0.9)" | a first box from an opening panel may not match the full window |
| S3 | `AttemptOutcome` | two new values, `ARROWS_IGNORED = "arrow_input_ignored"`, `GUARDED = "guarded"`; the engine farms on after both (§4.11's rule covers it) | H154; C6 |
| S4 | §3.3 time table, step away | with the wait for a closed panel a solved rune costs 3.1 s and a failed try about 1.7 s, not 1.5 s; the time from the interact key to the step away can reach about 14 s when the panel could not be read, not 9.5 s (2.5) | the pet hides the icon for up to 0.95 s; two pictures without a panel; nothing walks into an open panel |
B2a's P5 (`TripResult.tries`) is built in U4a, as proposed there.
