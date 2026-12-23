# DES-B1a: screen readers, first piece (publish points, HUD readers, recorder)

Status: 2026-12-22, for agents to build from. Corrected the same day after the review DES-B1R. Design = `2026-12-22-full-bot-system-design.md` (p2-design). Code checked at `p2-bot`. Sibling: B1b (windows, title bar) starts from this file.
Marks: **[M]** measured here on saved pictures (scripts and output: `scripts/full-bot/des-b1a/`, gitignored), **[D]** the design, **[C]** the code, **[F]** first value, nobody measured it, **[I]** inferred.

## Part 1. Scope, inputs, gives and takes

**In scope:** the publish points in `src/vision/`, `ScreenFrame`, the holders' new fields, `HudState`, `HudWatch` (thread, anchor, bars, numbers, level, EXP, gauges), `exp_gain`, `HudLayout` with its data file, `PictureRecorder`, `load_pictures`, the command `record_game`, M4.
**In B1b:** overlay finder and ages, known windows, masks, `expect`, death window, title bar (`title_active`), M2, M3's look at windows. B1a gives B1b one seam, `WindowFinder` (2.6).

**Test pictures [M].** "Usable" = the minimap finder finds the minimap and the HUD is uncovered.

| Set | Pictures | Pace | Minimap style | Holds |
|---|---|---|---|---|
| `data/runes/capture/wild_boar_land_2026-12-14/NNNNN.png` + `stamps.csv` | 1200, 1920x1080 | 1 per s | full until about 00570, small after it | HP from 20 % to 100 %, EXP over a level-up, no or covered minimap near 00258 to 00282, 00570 and from 01182 on |
| `data/recordings/ff2_2026-10-21/SSSS.mmm.png` (name = seconds) | 307 | 3.4 per s | full | HP changes, MP 92 % to 100 % |
| `data/full-bot/screens/full-20261222-*.png` | 6 | single | small | level 53, HP and MP full |

Of 477 pictures sampled from the first two sets, 458 were usable; the numbers below are from those 458 unless said otherwise. All were taken **before** the game patch of 2026-12-22.

**Gives** (names, types, units exactly as in design §4.11)

| Name | Module | Thread that makes it | Clock, units | Error value |
|---|---|---|---|---|
| `Box`, `ScreenFrame(bgr, t_ns, minimap_box)` | `src/screen/types.py` | capture | `t_ns` = `perf_counter_ns` when Windows handed the picture over; boxes in screen px, x2 and y2 exclusive | `minimap_box=None` |
| `SCREEN_PERIOD_S: float \| None` | `src/screen/types.py` | constant | s; `None` = off, the value until M4 has passed, then 0.2 [D] | |
| holder fields `screen`, `screen_lock`, `screen_new`, and new `screen_period_s` (proposed change P1) | `SharedInfo`, `runtime.SharedFrame` | written by capture only; `screen_period_s` by whoever starts the capture | | `screen=None` before the first picture |
| `LostTracker.publish_screen(frame)` | `src/vision/minimap_follow.py` | capture | | does nothing when the holder has no `screen_new` |
| `Overlay`, `ExpReading`, `HudState` | `src/screen/types.py` | hud-watch | as §4.11 | `None` per field |
| `HudLayout`, `load_layout(path)`, `HudLayout.for_class(class_key)`, `DEFAULT_LAYOUT` (path) | `src/screen/layout.py` | any | game px | `Failure[str]` |
| `HudWatch` | `src/screen/watch.py` | hud-watch | as §4.11 | as §4.11 |
| `GameCut`; `HudWatch.cut()` | `src/screen/windows.py` (made by B1b's U2a); `src/screen/watch.py` | hud-watch makes, any reads | cut px | `None` = no `game_box` yet |
| `WindowFinder`, `WindowLook`, `NoWindows` | `src/screen/windows.py`; the first two are made by B1b's U2a, `NoWindows` by U3 | hud-watch | | see 2.6 |
| `exp_gain(before, after)` | `src/screen/exp.py` | any, pure | EXP points | `None` |
| `PictureRecorder`, `load_pictures`, `ExpectCall`, `load_expects(folder)`, `full_pace_hours(folder)`, `python -m src.screen.record export` | `src/screen/record.py` | game-recorder | | write error = one log line and the end of the recording |
| `python -m src.farm.measure.record_game` | `src/farm/measure/record_game.py` | main thread | | exit codes in 2.9 |

**Takes:** `CameraWrapper.grab_stamped(None)` (whole monitor, exists), `runtime.start_capture(shared)`, `runtime.wait_first_frame(shared, timeout_s)`, `session.free_bytes(path)` (only in `src/farm`; `src/screen` is a leaf and calls `shutil.disk_usage` itself).

## Part 2. The design

### 2.1 Publishing the whole-monitor picture (`src/vision/vision.py`, capture thread)

The period is `getattr(shared, "screen_period_s", None)`, read once per loop turn, so it can be switched on and off while the capture runs. `None` = every line below is skipped and the loop behaves as today.
"Due" = `_monotonic()` minus the time of the last published screen picture is at least the period (use the seam `_monotonic`, not `time.monotonic`).

**Point 1, minimap loop.** When due: `full, ns = _grab_stamped(camera, None)`; `box_frame = full[y1:y2, x1:x2]` with `lock.box`; then today's checks on `box_frame`.
- `still_there` true and not black: `tracker.publish(minimap, ns)` as today, then `publish_screen(ScreenFrame(full, ns, box))`, where `box` = `lock.crop` moved by `lock.box`'s top left (= the corner centres, the same box `make_lock` got as `region`).
- `still_there` false, or black: `publish_screen(ScreenFrame(full, ns, None))` **before** the `break`. This is the first picture that shows a cover, so it must not be thrown away.
- When it is not due and `still_there` fails on the small grab, nothing is published (as today); the search's first grab follows at once.

**Point 2, search loop.** `camera.grab_frame()` becomes `_grab_stamped(camera, None)`. The search is four masked `matchTemplate` calls of about 100 ms each, 433 to 500 ms per search [M, with other work running on the PC].
One picture per finished search, as §2.4 words it, would give pictures about 0.45 s apart, each published 0.45 s late: an overlay's age would pass 1.0 s in the fourth picture (t0 + 1.35 s), published at about t0 + 1.8 s, and the 1.5 s of the covered-window test (§7) could not be met. So:
- *Between the corners* (before the second, third and fourth `matchTemplate`), when due: grab a fresh whole picture and publish it. This grab is one try, `camera.grab_stamped(None)`; `None` = go on with the search. (`_grab_stamped` repeats until a picture comes; on a still monitor a search that has all it needs would wait there.) `minimap_box` = the old place when the old lock's `still_there` is true on that picture, else `None`. Without an old lock: `None`.
- *After the search:* the searched picture is published only if it is newer than the last published one, with the found box, or with `None` when nothing was found. `t_ns` never goes backwards.
- A picture published between corners is not used for the search and does not touch `minimap_frame`, `minimap_lost` or the lines.

Result: covered, a picture comes every 0.2 to 0.3 s (one corner more than the period) [I from M], so "1.0 s old" is reached at most about 1.3 s after the first changed picture.
The re-find every 22 s (`MINIMAP_POSITION_RECALC_S`) uses the same path and keeps sending `minimap_box`, so it makes no gap for `HudWatch`. The walker's own gap during it stays as it is today.

**`publish_screen(frame)`:** `with shared.screen_new:` set `screen`, `notify_all()`. `screen_new = threading.Condition(screen_lock)`. Never take it while holding `minimap_frame_lock`, nor the other way round. No copy: a grab without a region is an array of its own (`src/vision/camera.py`, docstring "Copies"), and nobody writes into it.

**Costs [M]:** BGRA to BGR of the whole monitor 1.3 ms (max 1.7) against 0.01 ms for the minimap box; 6.2 MB per picture, freed when `HudWatch` has moved on. At 5 per second that is under 1 % of the capture thread's time. The desktop copy itself is made for every grab anyway [D].

**Missing pictures.** Windows gives a picture only when something on the monitor changed. Behind a window that does not move and covers everything, pictures stop: an overlay then never gets older in picture time. `unsure` holds the keys after 2 s and `HUD_UNREADABLE` ends the run after 10 s. That is the design's rule; B6a must not expect `UNKNOWN_WINDOW` there.

### 2.2 `HudLayout` (`src/screen/layout.py`, data file `assets/hud/gms_hud.json` with PNG files beside it)

`load_layout` checks everything (files, sizes, glyph tables, boxes inside 1366x768) and answers `Failure` with the file and the entry. Fields; positions in game px:

| Field | Value | Source |
|---|---|---|
| `size` | (1366, 768) | R1g §3 |
| `title_h` | 31: the title bar is the 31 rows above the game picture (screen rows 69 to 99 with the game at y 100) | [M] one window |
| `minimap_dx` | 12: game left = minimap left - 12 | [M] all sets |
| `minimap_dy` | (33, 73): 33 with the small minimap, **73 with the full one, whose header shows the map's name** | [M] 457 of 458 pictures fit exactly one of the two; the design knows only 33 (proposed change P2) |
| `landmark_box`, `landmark.png`, `landmark_mask.png` | the menu icon row, box (325, 730, 579, 752), 1,393 pixels that are the same in every picture | [M] |
| `landmark_tol`, `landmark_min` | 24 grey levels in every channel; 0.90 of the pixels | [M]: score 1.0 in 457 of 458 pictures (the other, 00327, has a minimap but no HUD at either place: `hud_seen` false is right), at most 0.68 when shifted by 1 px |
| `hp`: `number_box`, `bar_x`, `bar_rows`, `fill` | (604, 717, 766, 725); 589 to 786; rows 716 and 727; max - min of the channels at least 60 (B1a-U2R I2: at 100 the pale flash of a hit reads as an empty bar) | [M] |
| `mp`: the same | (604, 738, 766, 746); 589 to 786; rows 737 and 747; at least 100 | [M] |
| `exp`: the same | (600, 759, 766, 766); 8 to 1358, as part of 1366; rows 758 and 766; at least 100 | [M] |
| `level_box` | (28, 731, 60, 746); a two-digit level fills it, three digits need a wider box | [M]; three digits: open |
| `white_min` | 245 for HP, MP, EXP (B1a-U2R I2: the digits are 255, the fill's bright end and the pale flash 200 to 244); 170 for the level (smooth edges) | [M] |
| `fonts` | `hpmp`, `exp`, `level`: glyph name to bit rows | [M], below |
| `exact_boxes` | what the recorder saves without loss (2.8) | [M] |
| `gauges` | class key to (`KitSkill.id` to `GaugeSpec(box, axis, fill)`); empty in P1 | [D] |

**Why this landmark and not the frame of the HP bar [D]:** the lines around the bars are translucent, so the world shows through (match error 31 to 56 grey levels at the right place, no better than at wrong places [M]). The menu icons are opaque, the same for every class and key layout, and independent of HP. The key labels of the quickslots are not used, because every player's keys differ.

`for_class(class_key)` returns the layout with only that class's gauges; an unknown key gives none. Callers: `load_layout(DEFAULT_LAYOUT).map(lambda l: l.for_class(key))`.
**Another class [H198]:** nothing here names a class. For a Night Lord (flash jump) nothing is added; if its HUD shows a gauge of a skill, one entry `gauges["night_lord"]["<skill id>"]` in the JSON file is all. A class without MP shows something else or nothing in the MP place: `mp` is then `None` or that other number, and readers go by `ClassData.mp`.

### 2.3 Anchor and `hud_seen` (inside `HudWatch.step`)

State kept between pictures: `origin` (game top left in screen px) or `None`, `dy_used`, `last_scan_ns`.
1. `minimap_box` given: candidates are origins `(x1 - 12, y1 - dy)`, `dy_used` first, then the other values of `minimap_dy`. The first whose landmark score is at least 0.90 is the origin. Cost 0.12 ms per candidate [M].
2. None fits, and the last scan is at least 1.0 s [F] old: score every dy from 0 to 140 (about 17 ms). The best one counts when it is at least 0.98. So a minimap style nobody has seen still anchors (this settles O3 for the height).
3. Nothing fits: the origin stays the last one, or, if there is none, `(x1 - 12, y1 - 33)` is **not** guessed: `game_box=None`.
4. `minimap_box` is `None`: origin stays; the landmark is scored there.
5. An origin whose 1366x768 does not lie fully inside the picture (window half off the screen) counts as "nothing fits". A kept origin is dropped (`game_box=None`) when the monitor has become smaller than it (B1a U3).

`minimap_seen = minimap_box is not None`. `hud_seen` = landmark score at the origin is at least 0.90 **and** `hp is not None` (as read, before the guard against overlays: a box that only reaches the bar's place does not cover the game). The second half makes a window that covers only the bars count as covering the HUD. `game_box` = origin + size.
Switching the minimap's style moves the minimap but not the game window (wild boar: minimap y 301 to 261, game top 228 before and after [M]); rule 1 follows it in the same picture.
The user can drag the minimap away from the corner; then no dy fits, `hud_seen` stays false and the start is refused by step 11b. Not handled further.

### 2.4 Reading numbers and bars (`src/screen/glyphs.py`, `bars.py`; pure functions on the game picture)

**Glyph reader.** The digits of HP, MP and EXP are drawn pixel for pixel the same every time: over 458 pictures each digit had one shape per font [M]. So no OCR and no matching score is needed.
1. `on = min over the channels >= white_min` in the number box.
2. Take out every column that is on in all rows and whose two neighbour columns are empty. This is the bright right end of the fill (and one fixed bright column at x 769). Without this step 117 of 458 HP numbers were unreadable [M]. The digit 1 is safe, because its serif touches its stem.
3. From the leftmost column that is still on: try each glyph of the font there. Cost = glyph pixels that are off + pixels that are on but not in the glyph, the last two columns of the glyph's box left out (neighbours overlap them, for example "4/"). Accept at cost 1 or less and at most 20 % of the glyph's pixels; lowest cost wins, then the glyph with more pixels. Remove its pixels, go on.
4. No glyph fits: the text is unreadable, `None`. Never skip a character.
5. The text must match the whole pattern: HP and MP `\d+/\d+` with 0 <= current <= maximum and maximum > 0; EXP `[\d,]+\[\d+\.\d\d%\]`.
Glyphs known [M]: `hpmp` 0 to 9 and `/`; `exp` 0 to 9 and `, . [ ] %`. Copy them from `scripts/full-bot/des-b1a/read.py` (`HP`, `EX`). A test re-derives them from the pictures.
Speed: 6.6 ms for all three texts and bars in plain Python [M]. `HudWatch` skips a text whose `on` array equals the one of the picture before and takes that result again.

**Bar.** Per column: filled when max - min of the channels is at least `fill` in **both** rows (the rows lie above and below the digits). The fraction is the cut k that needs the fewest changes for "k filled columns, then empty ones"; `misfit` is that number of changes. Printed number minus bar [M]: HP 0.001 to 0.011 in 98 % of the pictures (the bar reads about 0.006 low), MP 0 to 0.0102, EXP 0.0001 to 0.0007 in 98 %.

| Field | Rule, first that fits | Else |
|---|---|---|
| `hp` | a) number read and at most 0.03 from the bar: the number. b) number read, up to 0.15 [F] from the bar, and its maximum is the maximum of the last picture that passed a): the number, because the bar runs after the number for a moment (0.473 against 0.381 in picture 00864 [M]). c) number not read, but it reads when **one** glyph is left out whose columns lie within 9 px of the bar's end (the only known cause of an unreadable number is the bright end of the fill touching a digit), what is left still has the slash and the maximum of the last picture that passed a) (when the left-out glyph belongs to the maximum: its other digits), the bar's `misfit` is at most 4 and its fraction from 0.05 to 1: the bar | `None` |
| `mp` | the same three | `None` |
| `exp` | the printed percentage when the text reads | `None` |
| `exp_points` | text read and centred on the bar (first plus last lit column within 2 of the two ends of `scale` added up: a hidden first digit moves it by 6 or more, B1a-U2R I1), percentage below 100.00, and percentage and bar at most 0.005 apart, **and** number / percentage is at most 2 % from the same quotient of the last accepted reading, or the level changed, or there is none yet. For percentages under 1 % the quotient test is left out (rounding) | `None` |
| `level` | see below | `None` |
| `dead` | `True`: HP number read as `0/max` while the bar's fraction is under 0.02 and its `misfit` is at most 4 (a window that leaves only `0/2268` of `100/2268` would else read as death), or `WindowLook.death_window`. `False`: `hp` above 0 and no death window. | `None` |

**A bar alone never says 0.** A window over the bar has no coloured columns and would read as fraction 0 with misfit 0, which would end the run as `died`. So rule c) starts at 0.05 and death needs the printed 0 with an empty bar beside it.
**A window that covers the right part of the bars looks like a shorter bar:** in picture 00255 HP and MP both read 0.381 with misfit 0 and only one digit is left of each number [M]. Rule c) refuses that picture, because more than one glyph is missing. A light window has `on` pixels of its own, so counting them does not help: with an earlier rule c) that did so, 139 of 1,488 random covers gave an HP wrong by more than 0.05; a rough version of the present rule, without the check of the maximum, left 17 [M, DES-B1R]. (Looking for the bright end of the fill instead does not work: it was found in only 139 of 228 good pictures [M].)
Results [M]: HP number 423 of the 456 pictures in which the HUD was uncovered (in the rest the fill's end touches a digit, and the bar is used), MP 456, EXP 456. The two others are 00255 (covered from x 660 on) and 00327 (no HUD). With the limits 245 and 60 the HP number is not readable in 2 of 1,441 anchored pictures (00255 and 00322, both covered or dimmed; B1a-U2R).

**Level.** Same box method, but this font has smooth edges, so a digit has a few stored variants, and a shape counts only when it differs from one of them by at most 3 pixels (variants of one digit differ by 1 to 3, different digits of the same width by 36 to 38 [M, DES-B1R]). When it is that near to two different digits: `None`. A wider tolerance would read an 8 as a 6 (about 6 pixels apart). Known from pictures: 1, 2, 4, 5, 6 (sampled sets) and 3 (2026-12-22 screens). **0, 7, 8 and 9 have never been seen**: a shape that matches nothing gives `None`. `level` is given only when two pictures in a row read the same.
The recorder's pictures bring the missing digits; `python -m src.screen.layout learn <recording> --level N` adds a shape, a new digit or one more variant of a known one, after an agent has looked at the crop it writes. With `level` unknown, `exp_gain` gives `None`, so this must be finished for her levels before the gate (part 5, F2).

### 2.5 `exp_gain`

Both levels known. Same level: `max(0, after.points - before.points)`. `after.level == before.level + 1`: `round(before.points / before.fraction) - before.points + after.points`; `None` when `before.fraction` is 0 or `None`. Anything else: `None`. Pure. The size of a level from points and a two-decimal percentage is right to about 0.01 % above 50 % and to 1 % at 0.5 %.

### 2.6 The seam to B1b (`src/screen/windows.py`)

```python
@dataclass(frozen=True)
class WindowLook:
    overlays: tuple[Overlay, ...]        # boxes in screen px, as HudState wants them
    title_active: bool | None
    death_window: bool                   # True makes HudState.dead True
class WindowFinder(Protocol):            # one per HudWatch; called on hud-watch only, except expect
    def look(self, cut: GameCut | None, *, anchored: bool) -> WindowLook      # once per picture, in order of t_ns; anchored = HudState.anchor_ok of this picture
    def expect(self, kind: Literal["rune_panel"], box: Box, until_ns: int) -> None      # any thread; screen px
class NoWindows: ...                     # the stand-in: overlays=(), title_active=None, death_window=False
@dataclass(frozen=True)
class GameCut:                           # the game picture with its title bar; nobody writes into bgr
    bgr: np.ndarray                      # a copy, at most 1366 x 799 (768 + title_h; fewer title rows when the window touches the top of the monitor)
    t_ns: int
    origin: tuple[int, int]              # screen px of bgr's top left; screen = origin + cut px
    game_y: int                          # row of bgr where the game picture begins (31, or fewer)
    minimap_box: Box | None              # in cut px
    anchored: bool
```

`look` runs after the reading and before the guard of U3; `anchored` is `HudState.anchor_ok` of the picture, because `hud_seen` is judged before the guard too (2.3). `GameCut.minimap_box` is `None` also when the minimap does not lie inside the cut (the game moved and its HUD is covered at the new place, so the old origin stays) (B1a U3).

`HudWatch.__init__` keeps the signature of §4.11 and gets one more keyword at the end, `windows: WindowFinder | None = None`. `None` = `NoWindows` until B1b is built; B1b changes that default to its own finder.
With `NoWindows` every state has `title_active=None`, so `unsure` always gives a reason and no key can go out by mistake.
B1b gets: every picture's `GameCut`, also while the minimap is covered (cut at the last known place); picture times 0.2 to 0.3 s apart, with gaps up to 2 s at a rune burst; the layout; the recordings of part 1 and the format of 2.8. Budget for `look`: at most 60 ms per picture [F], so that hud-watch stays under half of the period.
The saved form is not exact outside `exact_boxes` (JPEG, 2.8), so B1b's thresholds must hold on JPEG quality 70. It proves that by running each of its tests on the live picture and on the saved form.

### 2.7 `HudWatch` (thread `hud-watch`)

- **`start()`** gives `Failure` when: already started once; the holder has no `screen_new`; `screen_period_s` is `None` ("the whole-monitor picture is switched off"). Else it starts a daemon thread. Whoever wants pictures sets `shared.screen_period_s` before that (`record_game`, `make_farm_session`).
- **Loop:** wait on `screen_new` for a picture with another `t_ns` than the last, at most 0.5 s; leave the lock; if there is one, `state = step(frame)`, store state and cut under the watch's own condition, `notify_all()`, then `on_state(state)`; then `beat()`. So `beat` comes at least every 0.5 s plus one step. Pictures that came while a step ran are skipped, the newest is taken. No lock is held during `step` or a callback.
- **`step(frame)`** = anchor (2.3), readings (2.4), cut, `windows.look`, `HudState`. The places the guard of U3 looks at come from the layout (`scale` across, 7 rows above the upper and 5 below the lower of `bar_rows`: HP (589, 709, 786, 732), MP (589, 730, 786, 752), EXP (0, 751, 1366, 771)), and the level is guarded the same way (`level_box`: `level=None` under a window, because a hidden second digit reads 51 as 5) (B1a U3). It keeps state (origin, last level, quotient, last text arrays), so pictures must come in order of time. A test or a replay uses `step` on an object that was never started; `latest`, `cut` and `wait_newer` are fed by it too.
- **Failure:** any exception in `step` or a callback: `on_error("<Type>: <text>")` once, traceback on the terminal, the thread ends. `latest()` keeps the last state, which gets old. An exception from `on_error` itself is printed and dropped.
- **`stop()`:** sets the stop flag, wakes the holder's condition and its own, joins for at most 1 s, not when called on hud-watch itself. A second call does nothing.
- **`wait_newer(after_ns, timeout_s)`** waits on the watch's own condition and measures its time-out with `time.monotonic`. `None` at once after `stop()` or a failure.
- **`expect(kind, box, until_ns)`** hands the call to the `WindowFinder` and appends `ExpectCall(t_ns=perf_counter_ns(), kind, box, until_ns)` with the box moved into cut px (by the newest cut's `origin`) to a queue that only the recorder empties (`take_expects()`, own name). Without a cut there is nothing to move it by: the finder still gets the call, the queue does not.
- **`picture()`** = `cut().bgr.copy()` or `None`.
- **Cost per picture [M, I]:** landmark 0.1 to 0.2 ms, texts and bars at most 6.6 ms, cut 0.9 ms, so about 8 ms without B1b's part.

**Worst delay from the screen to a reader:** the period 200 ms + waiting for the next picture up to about 17 ms at 60 Hz + 2 ms conversion + about 8 ms reading + B1b's part (at most 60 ms) = **about 0.29 s**; while the minimap is covered 0.3 s in place of 0.2 s, so about 0.39 s; after a rune burst up to 1.2 s more. B2a and B6a take these numbers.

### 2.8 `PictureRecorder` and what is kept (`src/screen/record.py`, thread `game-recorder`)

**Format chosen: JPEG quality 70 for the picture, PNG for the parts that are read exactly.** Measured on 10 to 13 pictures of the two recordings (1366 x 799, cv2):

| Form | kB per picture | GB per hour at 5 per s | Time to write | Same numbers read as on the live picture |
|---|---|---|---|---|
| PNG, level 1 | 1,322 | 23.8 | 81 ms | yes |
| JPEG 95 | 611 | 11.0 | 5.6 ms | **no, in none of 10** |
| JPEG 80 | 240 to 272 | 4.3 to 4.9 | 3.7 ms | no |
| **JPEG 70** | 188 to 208 | 3.4 to 3.7 | 3.6 ms | no |
| WebP 80 | 243 | 4.4 | 140 ms | no |
| `exact_boxes` as PNG, without the minimap and the landmark | 21 | 0.4 | about 2 ms [I] | **yes, in 50 of 50, pasted over JPEG 70** |
| the minimap as PNG | 17 to 21 | 0.3 to 0.4 | about 1 ms [I] | |

JPEG alone cannot be used at any quality, because the digits are compared pixel by pixel. `exact_boxes` in game px: level (24, 729, 64, 748), HP and MP bars (589, 709, 786, 756), EXP row (0, 757, 1366, 768), landmark (325, 729, 579, 752) (its score on JPEG 70 alone falls to 0.91, too near the limit [M]); plus the minimap box with 10 px around it, so that the dot finder works on recordings (M5, M13); plus the title bar rows (4 kB [M]) for B1b's reader. **Total about 4.6 GB per hour** [I from M], 2.3 GB for a 30-minute run.
Fighting pictures are bigger than the single one of ADJ268 (7 GB per hour at JPEG 95): 11 GB.

**Files.** `<out>/pictures/seg-000001.hxp`, a new file every 60 s of picture time. A record = the 4 bytes `HXP1`, the length of a JSON header (4 bytes, little endian), the header, the blobs. Header: `t_ns`, `origin`, `size`, `game_y`, `minimap_box` (cut px or null), `anchored`, `blobs` as a list of `{box, codec, bytes}`, the whole picture first, the exact parts after it. One `write` and one `flush` per record.
A crash or a power cut costs at most the last record; the reader stops at a record that is cut off and says so once. One file per minute and not one per picture, because an hour would be 18,000 files, and because whole files can be dropped in the short mode.
`<out>/pictures/session.json`: format version, layout file and its hash, start time, `SCREEN_PERIOD_S`; at the end the counts and the times at which the short mode began and ended.
`<out>/pictures/expects.jsonl` (accepted change of B6a): one line per `HudWatch.expect` call, `{"t_ns", "kind", "box" in cut px, "until_ns"}`, flushed, never dropped in the short mode.

**Loop:** `state = hud.wait_newer(last_ns, 0.5)`, `cut = hud.cut()`, skip when it has the `t_ns` of the last one, write; then write what `take_expects()` gives, also when no picture came. No queue of pictures: a slow disk loses pictures and never holds up hud-watch.

**What is kept:**
- *Full pace* as long as the drive has at least `PICTURES_FLOOR_BYTES` = 4 GB free [F], checked at the start and every 50 pictures (10 s). The value lies above `START_FREE_BYTES` (2.5 GB) and `RECORD_FLOOR_BYTES` (1.5 GB) of `session.py`, so the pictures never take the space a walk needs to start or to record.
- *At the start* at least `PICTURES_START_FREE_BYTES` = 6 GB [F] (a 30-minute run and the floor). Below it the recorder starts in the short mode. That is a log line and no refusal.
- *Short mode:* only the newest 60 s. New segments are 30 s long, and after each new one the oldest segment **of the short mode** is deleted when three newer ones exist. What was written before at the full pace stays. One log line when it begins. It ends when 6 GB are free again.
- *The recorder never deletes another session's files.* `record_game list` prints every session under `STATE_DIR / "pictures"` with its hours and size; deleting is a decision of the agent that owns the recording.
- *Covered or moved game.* With `anchored` false the cut may show whatever lies at that place, so also Hong's windows. It is evidence for the needs-a-look rule, so it is saved for the first 10 s [F] of each such stretch and then no more until the game is back. An end comes after about 1 s and the final look takes 2 s, so nothing of an end is lost.
- *Hours of §7:* `full_pace_hours(folder)` adds up the time between neighbouring pictures of the full pace that are at most 0.5 s apart and both anchored. So a rune burst, a cover and the short mode do not count.

**Room for the gates.** Phase 1 needs 2.5 hours, about 12 GB: fits on C: (45 GB free on 2026-12-22). Phase 2 needs 10 hours, about 46 GB: **does not fit on C: as a whole**. Ruled: recordings stay in the project's `data/`, never on D:; once an hour has been judged, only its clips are kept (keep rule, B1b 2.10).

**`stop()`** writes what is there, closes the files, completes `session.json`, joins for at most 5 s. **A write error**: one log line, the recording ends, the run goes on.

**Reading back.**
```python
def load_pictures(folder: Path) -> Iterator[ScreenFrame]      # §4.11; bgr = the JPEG with the exact parts pasted in, minimap_box in cut px. folder = the run folder or its pictures/
@dataclass(frozen=True)
class ExpectCall: t_ns: int; kind: Literal["rune_panel"]; box: Box; until_ns: int      # box: cut px when loaded or queued
def load_expects(folder: Path) -> list[ExpectCall]            # by t_ns; empty when there is no file
def full_pace_hours(folder: Path) -> float
```
**Replay rule for every user of recordings (B1b, B6a, B9):** before `step` of a picture with stamp t, call `hud.expect(e.kind, e.box, e.until_ns)` for every loaded call with `e.t_ns < t` that has not been given yet. The cut's top left is the origin of a replayed picture, so box and picture are in the same coordinates, also when the window moved between two pictures.
`minimap_box` None in a replayed first picture: no anchor until the first picture with a minimap, as live.
`python -m src.screen.record export <folder> --last-s 10 --every-s 1 --out <dir>` writes PNG files for an agent to look at (§4.6, point 3).

### 2.9 `python -m src.farm.measure.record_game`

`--minutes M` (0 < M <= 240), `--label <text>` (letters, digits, `-`, `_`), `--out` (default `STATE_DIR / "pictures" / "<UTC time>-<label>"`; `STATE_DIR` is `data/farm` of the main checkout, B6a 2.5; until B6a's unit exists `record_game` finds the main checkout the same way), and the word `list`. A worktree has no `data/` of its own, and what lies in one goes with it. Steps: refuse with exit 2 when `--out` does not resolve inside the main checkout's `data/` or holds anything, or a number is wrong; `shared = runtime.SharedFrame()`, `shared.screen_period_s = SCREEN_PERIOD_S or 0.2`; `runtime.start_capture(shared)`; `wait_first_frame(shared, 10)`, else exit 3; `HudWatch.start()`, `PictureRecorder.start()`; wait until the time is over, Ctrl+C or `on_error`.
It builds no link, no hook and no `StopControl`, sends no key, asks Windows nothing and needs no administrator rights. It may run before M4, because without keys there is nothing that could be late.
At the end it prints: pictures, full-pace hours, the share of pictures with `anchor_ok`, HP, MP, EXP and level readable, GB written. Exit codes: 0 pictures saved; 1 none saved or the watch or the writing failed; 2 refused; 3 no minimap. These are the tool's own codes and have nothing to do with `StopCause`.

### 2.10 M4: does the whole-monitor picture make the keys late?

*Part a, no key, can run now with the game closed or open:* `python tools/screen_cost.py --seconds 60`: arms `off`, `0.2`, `0.2 with HudWatch and recorder`, `0.5`, twice each in the order given and then reversed; prints minimap pictures per second, the longest gap between two, and the CPU time of the process. It needs a visible minimap; without one it says so and ends with exit 3. Also printed: the time of one search and the longest gap between two screen pictures while searching.
*Part b, with keys:* `tools/key_timing_check.py` gets a second mode, `--screen`, with the arms `off`, `0.2 with HudWatch and recorder`, `off`, all at the capture pause of today (0). That is its own pattern B1, N, B2 with the same rule for "later" and for a usable baseline, about 27 minutes per arm. Only if the middle arm is later, one more arm `0.2 without HudWatch and recorder` tells which part costs the time. All its safety rules stay: it is Hong-gated (H104) and runs only with his word that MapleStory is closed. **Pass:** by the tool's own decision rule, the middle arm is not "later" than the two arms `off`.
*Result:* pass: `SCREEN_PERIOD_S = 0.2` in `types.py`, with the run's id beside it. Fail: 0.5 s, part b again; fail again: the number goes to Hong [D]. Undo: `None`.

### 2.11 When an input is missing or late

| What | Result |
|---|---|
| No first picture | `latest()` None, `beat` comes; step 11b refuses after 5 s |
| Pictures stop (still screen, capture restart, rune burst) | no new state, `beat` comes, the state gets old; readers judge by `t_ns` |
| Capture gave up | the same, for ever; `RunSession` ends the run by its own rule, `record_game` ends after 10 s without a picture, exit 1 |
| Game window moved | one or two states with `minimap_seen` false (during the search), then the new origin |
| HUD covered, minimap free | `hud_seen` false, `hp` may be None, origin stays |
| Layout wrong after a patch | the landmark never fits: `hud_seen` false in every state, no start. Never a wrong number, because the text pattern and the bar must agree |
| Disk full | short mode, then a write error: recording ends, run goes on |

## Part 3. Traps in the code

1. `capture_and_process_minimap`: `lock.box` is larger than the minimap (it holds the corner templates); `lock.crop` is relative to it. `minimap_box` must be the crop in screen px.
2. The search uses `camera.grab_frame`, which drops the stamp. The stand-in cameras in `tests/vision/test_minimap_follow.py`, `tests/vision/test_frame_stamps.py` and `tests/input/test_key_timing_check.py` use `grab_frame` as the whole-screen search; they must answer `grab_stamped(None)` instead. That is a change of the stand-in, not of what the tests check.
3. `src/route/harness/record_minimap.py` runs the bare loop with a holder of its own: read the new holder fields with `getattr`.
4. `LostTracker.publish` and `publish_screen` use two locks. Never one inside the other.
5. `isMinimapBlack` is followed by a sleep of 1 s (`MINIMAP_DETECTION_RETRY_DELAY_S`): publish the picture with `None` before it.
6. `GameCut.bgr` must be a copy. A slice would keep 6.2 MB alive and tie the recorder to the capture's array.
7. The run thread must not run a garbage collection (R1f §4); `HudWatch` creates many small arrays, so keep them free of reference cycles.
8. The comment at the loop's sleep and `THREAD_SLEEP_DURATION_S` = 0.0 are pinned by H104: do not touch them.
9. `tests/test_anti_cheat_names.py` reads comments and strings too. Import contract m: `src.vision` may import only `src.screen.types`, so `src/screen/__init__.py` stays empty.
10. The two recordings show Hong's other windows and players' names. Test files made from them hold only the `exact_boxes` and hand-made pictures. The level box ends before the character's name, which begins at x 67.
11. `src/route/runtime.py` must import on Linux and may not import `src.screen`: `SharedFrame` gets the fields without types.

## Part 4. Build plan

Order: U1, U2, then U3 and U4 one after the other, then U5. **B1b's U2a is built before U1.** It creates `src/screen/__init__.py` (empty), `types.py` with `Box`, `Overlay` and `ScreenFrame` exactly as in §4.11, and `windows.py` with `WindowLook`, `GameCut`, `WindowFinder` exactly as in 2.6. U1 and U3 add to these files and change nothing in them. These three files depend on none of the findings of the B1b re-check (`notes/DES-B1R2.md`), so U2a may commit them first, and U1 starts once they are committed. The rest of B1b starts after U3 (its part 4).

| Unit | Waits for | Size [I] |
|---|---|---|
| U1 | B1b's U2a (its three files) | ~100k |
| U2 | U1 (`src/screen/types.py`) | ~85k |
| U3 | U1, U2 | ~85k |
| U4 | U3 | ~80k |
| U5 | U4; for M4 part a the PC with the game visible, for part b Hong's word | ~100k |

Tests in `tests/screen/`, `tests/vision/`, `tests/farm/`; each test is written first and fails because the name does not exist, unless something else is said.

**U1. Types and publish points. Subtle: threads and timing.** Files: `src/screen/types.py` (adds `ExpReading`, `HudState` and `SCREEN_PERIOD_S = None`), `src/vision/vision.py`, `minimap_follow.py`, `src/main.py`, `runtime.py` (`SharedFrame`), import contracts j and m if B2 has not added them.
Tests: `test_period_none_loop_is_unchanged` (the calls to a fake camera are the same list as before; written against today's loop and green before the change); `test_due_turn_publishes_minimap_and_screen_from_one_grab`; `test_box_is_the_crop_in_screen_px`; `test_cover_is_published_before_the_search`; `test_between_corners_a_fresh_picture_every_period` (faked `_monotonic`, slow `matchTemplate`); `test_still_monitor_does_not_hold_up_the_search` (`grab_stamped` answers `None` between the corners); `test_refind_keeps_the_box`; `test_stamps_never_go_back`; `test_holder_without_screen_fields`; `test_publish_screen_wakes_a_waiter`.
Done: those tests, all of `tests/vision` and `tests/route` green, both simulator commands with the same output as before. Only on the PC: the real camera, `tools/screen_cost.py` in U5; before it the fake camera.

**U2. Layout, glyphs, bars, EXP.** Files: `layout.py`, `glyphs.py`, `bars.py`, `exp.py`, `assets/hud/`, `tests/screen/data/` (exact boxes of about 25 pictures as PNG, with a hand-checked `truth.json`).
Tests: `test_every_known_number_reads` (HP 2294/2294, 1074/2268, 846/2268; EXP 87,259 [62.48%], 98,602 [82.35%], 20,900 [16.16%], 726 [0.56%]); `test_fill_end_column_is_ignored`; `test_slash_touching_a_four`; `test_unknown_shape_gives_none`; `test_one_changed_pixel_still_reads`, `test_covered_bar_is_none_not_zero`; `test_half_covered_bars_are_none` (picture 00255, and 200 random covers of HP alone, light, dark and copied: no HP off by more than 0.05); `test_printed_zero_with_a_filled_bar_is_not_dead`; `test_bar_lags_behind_number`; `test_exp_needs_all_three`; `test_level_needs_two_pictures`; `test_unseen_level_digit_is_none` (8, 0, 9, 7 drawn by hand from the strokes of the 6 and the 2); `test_jpeg_with_exact_parts_reads_the_same`; `test_exp_gain_*` (same level, fall, level-up, two levels, unknown); `test_load_layout_names_file_and_entry`; `test_unknown_class_has_no_gauges`.
Done: green, and a script run over all pictures of the two recordings (local, `slow`, skipped when the folder is missing) reads EXP and MP in every anchored picture and HP in every one by number or bar; if the new rule c) loses some, they are listed. If `read.py` from the scratch folder is used, its numbers must come out again.

**U3. `HudWatch`. Subtle: threads.** Files: `watch.py`, `windows.py` (adds `NoWindows`). Uses U1, U2; stand-in for the capture: a holder and a thread that publishes pasted pictures.
Tests: `test_both_minimap_styles_anchor`; `test_unknown_style_found_by_scan`; `test_window_moved_new_origin_same_picture`; `test_covered_minimap_keeps_origin`; `test_covered_hp_bar_makes_hud_unseen`; `test_expect_without_a_cut_is_not_queued`; `test_half_off_screen_is_not_anchored`; `test_beat_without_pictures`; `test_wait_newer_*` (in time, time-out, stop, failure); `test_exception_in_callback_reports_once_and_ends`; `test_stop_twice_and_from_callback`; `test_start_refused_when_period_is_off`; `test_expect_reaches_finder_and_queue_in_cut_px`; `test_live_and_step_give_equal_states`.
Done: green 20 times in a row; a run over the two recordings (local, slow) has `anchor_ok` in every picture that part 1 calls usable.
Guard against a window over a bar's left part (B1a-U2R; U3 holds it, `HudWatch.step`): when an overlay of any kind but `death` overlaps the HP bar's place (game px 589, 709, 786, 732), the state has `hp=None`, and `dead=None` unless `death_window`. The same for `mp` and its place, and for `exp`, `exp_points` and theirs. Test with a scripted finder: picture 1 `0/2268` and no overlay, picture 2 the same with an overlay over the bar: `dead` True, then None, so `DIED` (two states) never holds.

**U4. Recorder. Subtle: data on disk.** File: `record.py`. Stand-in: a `HudWatch` fed through `step`.
Tests: `test_round_trip_states_equal`; `test_cut_off_last_record_is_skipped`; `test_low_space_keeps_60_s_and_all_older_full_pace`; `test_start_below_limit_is_short_mode`; `test_write_error_one_line_and_end`; `test_covered_only_10_s`; `test_full_pace_hours_leaves_gaps_out`; `test_expects_round_trip`; `test_replayed_expect_box_lies_on_the_panel_after_a_move`; `test_never_deletes_outside_its_folder`; `test_export_writes_png`.
Done: green; 1 minute of the ff2 recording written and read back, size and time beside the table of 2.8.

**U5. `record_game`, `tools/screen_cost.py`, the new arms of `key_timing_check.py`, notes in `src/vision/CLAUDE.md` and a new `src/screen/CLAUDE.md`.** Tests: refusals and exit codes with fake capture; `test_out_from_a_worktree_lands_in_the_main_checkout`; `test_out_in_a_worktrees_data_is_refused`; `test_record_game_builds_no_link` (no import of `src.input.link` after a run); the arms' order and the unchanged question in `key_timing_check`.
Done: green, then on the PC with the game visible and no key: 3 minutes of `record_game`, at least 95 % of its pictures `anchor_ok` with HP, MP and EXP readable, checked by eye on 20 of them. This is also the check after the patch (part 5, F1). M4 part a after it; part b waits for Hong.

## Part 5. Open facts (none holds up another unit)

| Id | Fact | Settled by | Until then |
|---|---|---|---|
| F1 | **After the patch of 2026-12-22 look again at:** the minimap's four corner templates; `minimap_dx` and both `minimap_dy`; the landmark; places and colours of the three bars; the three fonts, the level's most of all; EXP needed per level; the character's dot; for the siblings the rune icon and panel, the player dots, the skill gauges and quickslots, the title bar | U5's first recording, before any key in the game | everything here is from before the patch |
| F2 | Level digits 0, 7, 8, 9, and the box for a three-digit level | recordings of her level 57 or 60, or any earlier picture of another character's HUD; `layout learn` | `level=None`, so `exp_gain=None`. **She is level 53; 54 to 56 read today.** Needed before the run in which she reaches 57 |
| F3 | HP below 20 %, and whether the bar blinks or changes its colour there (M3) | recordings | the printed number still reads; the bar rule may give None, then row 1 of §3.2 holds the keys |
| F4 | Numbers with 5 and more digits for HP | first character that has them | box is wide enough for 7 digits on each side [I] |
| F5 | Where 10 hours of pictures go in phase 2 | **settled by the ruling:** `data/` on C:, judged hours thinned by the keep rule (B1b 2.10) | - |
| F6 | M4 | 2.10 | the period is off; `record_game` works, a farm run does not start |
| F7 | Look and scale of the gauges (M10) | recordings with Oni out | `gauges` empty |
| F8 | Real cost of a whole-monitor grab on the running camera | M4 part a | 1.3 ms measured for the conversion alone |
| F9 | Oni's icon on the minimap against the dot finder (M13) | B1b's U5, from the recordings of 2.8: they hold the minimap without loss | Oni stays switched off in the profile |

## Proposed shared changes

- **P1 (§2.4, §4.11).** Both holders get one more field, `screen_period_s: float | None`, `None` = off. `SharedInfo` sets it to `SCREEN_PERIOD_S` of `src/screen/types.py`; `SharedFrame` starts with `None`, because `src.route` may not import `src.screen`. `make_farm_session` (B2b) and `record_game` set it before the capture starts. Reason: the design has a period but no place where a run switches it on, and C4 needs one.
- **P2 (§4.1, "Anchor").** "The game picture's top left is the minimap picture's top left minus (12, 33)" becomes "minus (12, 33) with the small minimap or (12, 73) with the full one; the landmark decides which". Reason: measured in 457 pictures; with 33 alone every reader fails on the full minimap. The second landmark is the menu icon row and not the frame of the HP bar (2.2).
- **P3 (§2.4, second publish point; §4.11, `minimap_box`).** Pictures are published before and between the parts of a search too, and `minimap_box=None` means "not at its last place and not found (yet)". Reason: 2.1, otherwise a covered minimap ends the run after about 1.8 s and not within the 1.5 s of §7.
- **P4 (§4.11).** `HudWatch.__init__` gets a last keyword `windows: WindowFinder | None = None`. Callers change nothing.
- **P5 (§4.11), accepted from B6a.** `ExpectCall`, `load_expects`, `expects.jsonl` (2.8) and the replay rule.
- **For B2b and B6a, no change of a name:** pass `load_layout(DEFAULT_LAYOUT)` through `for_class(class_key)`; behind a still window that covers the whole monitor no pictures come, so `HUD_UNREADABLE` and not `UNKNOWN_WINDOW` ends the run (2.1).
