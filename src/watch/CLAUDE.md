# src/watch: notice another player on the map (Feature D)

Plan: `docs/superpowers/plans/2026-11-17-p1d-detect.md`; spec: `docs/superpowers/specs/2026-11-17-p1d-detect-design.md`. While a walk runs, the watcher reads the minimap frame Helix already captures, finds other players' dots by colour and size, and reports "joined" when a counted dot has been seen for 2 s and "left" when none has been seen for 2 s. Nothing here stops the run or presses a key: `RunSession` ends the walk when the watcher reports "joined" (H164; how, in `src/route/CLAUDE.md`).

- `dots.py`: `find_dots(rgb)`, the pure finder (HSV colour classes, 8-connected blobs, the bounds of one dot, the marker frame rule, the own-marker rule), `counted_classes(count_party)`, which classes count, and `counted(found, only=None)`, the dots whose class counts.
- `presence.py`: `Presence.feed(t_ns, dots)`, the pure 2-second rule.
- `watcher.py`: `Watcher`, the daemon thread `watch` that polls `SharedInfo.minimap_frame` `WATCH_FPS` (10) times a second, feeds each new frame through `find`, `counted` and `Presence`, and calls `on_event` / `on_error`.
- `harness/eval_dots.py`: the offline scorer, `python -m src.watch.harness.eval_dots --positives <folder> --negatives <list file>` (its docstring has the exit codes).

## Seams

- `dots.DOT_CLASSES`: one `DotClass` row per colour (`stranger` red, `party` orange). A new colour (friend, guild) is a new row; the scorer then wants a folder of that name under `--positives`.
- `dots.COUNTED`: which classes count as another player. The default is `{"stranger", "party"}`: Hong's decision (H124, PD194-D1) is to avoid anyone, with a setting to leave party members out. A stranger always counts; `PARTY` is the one class the user can turn off, through `counted_classes(count_party)`, which reads `COUNTED` at call time and drops `PARTY` from it when `count_party` is False. The watcher calls `counted(found, counted_classes(self._count_party))`, so it follows a patched `COUNTED`; the scorer calls `counted(found)` with no set and so scores the default (both classes), whatever the setting; `find_dots`' `classes` default is bound at definition, so code that tunes or scores passes `classes=` explicitly (PD198-R2 m1).
- `Presence(join_s=JOIN_S, leave_s=LEAVE_S, gap_s=GAP_S)`: 2.0 s (Hong, pd192-2), 2.0 s and 0.5 s (agent's values).
- `Watcher(shared, *, on_event, on_error, find=find_dots, presence=None, clock=time.perf_counter_ns, fps=WATCH_FPS, count_party=True)` (`count_party` False: party dots do not count; `RunSession` passes the user's choice); `start()`, `step()` (one poll; tests drive it with no thread), `close(join_s=2.0)` (idempotent, never raises). `shared` is duck-typed (`minimap_frame_lock`, `minimap_frame`). `on_error(reason, stopped)`: `stopped` is True when watching has ended (a holder without the two names: "no minimap picture"; the finder raising: "<ExceptionName>: <text>"), False when only a report failed (`on_event` raising; the first failure only) and watching goes on. Callbacks run on the `watch` thread.
- Contract "i watch is low" (`pyproject.toml`): `src.watch` imports none of `src.input`, `src.route`, `src.gui`, `src.vision`, `src.controller`, `src.route_view`, `src.rune_solver`, `src.main`.

## Constants and where they came from

The colour ranges and shape bounds in `dots.py` are the game's, not a map's (any-map standing fact). They start from Hong's two screenshots (spec "Dot colours measured from Hong's screenshots"); Task 1 had no Helix capture of another player, so they are the screenshots' values until Task 3 Step 6 re-tunes them on the real sets. What each data folder is, and the values measured on Helix's own frames (the own dot, the orange diamond), are in `data/watch/SOURCES.md` of the main checkout (gitignored, never committed).

**The marker frame rule (DOTS275)** tells a dot from the map's own drawing, for every class: the game draws each marker as a colour core, a 1 px dark outline and a light grey ring, and map art in a dot's colour has none. `_is_framed` looks out from the blob's centre in 32 directions, up to 5 px past the blob; a direction is framed when it meets ring grey before a bright saturated pixel, and a direction that leaves the picture first is not counted. It judges one frame alone and learns no map, so a dot that stands still from the start is found like any other. `MIN_FRAMED` 0.56 lies between map art and pieces of the diamond (highest 0.47) and real dots, partly covered ones included (lowest 0.69); `MIN_OUTLINED` 0.12 (real dots 0.22 and up) rejects red or orange art on pale ground. Measured over 28,006 minimap pictures (22,212 of one Wild Boar Land recording, 4,251 of Fossil Foundry 2, the rest of many other maps): on Wild Boar Land's orange rock 103,905 false party blobs in 22,187 of 22,212 pictures became 0, and no known dot was lost. Tests hold real crops in `tests/fixtures/watch/`. A test that draws a dot must draw its outline and ring too: a bare coloured box is map art.

## Anti-cheat (H56)

The watcher reads only `minimap_frame`, under `minimap_frame_lock`, and nothing in this package reads the game's memory, opens, queries or enumerates its process or window, or asks Windows which window is in front. `tests/test_anti_cheat_names.py` scans every `.py` under `src/` (comments and strings too) with no exemption for `src/watch/`; besides the process and window names it bans `imshow`, `namedWindow` and `waitKey`, so `harness/eval_dots.py` opens no OpenCV window: to look at a frame, write it (or an enlarged crop) to a PNG with `cv2.imwrite` and open the PNG.

## Traps

- A new frame is told by identity, not by copy: the capture thread assigns a new array to every frame it publishes, so the watcher keeps the last reference and skips a frame that `is` it (`Watcher`'s loop in `watcher.py`). A copy under the lock would make every poll new, and an `id()` can be reused once a frame is freed.
- Another game marker in a dot's colour, with its own outline and ring, passes the marker frame rule: an orange-yellow triangle icon in one web screenshot is found as a party dot. The rule says "a marker of the game", not "round".
- The friend and guild colours are unmeasured (no capture yet): such a dot is not a class and is never found.
- A finder error stops watching for the rest of the run (one `on_error(..., True)`; the walk goes on).
- A dot drawn over another can hide it (the game draws the top dot whole over the lower one), so a count is a lower bound.
- Known limit (PD196-RR): a party member whose dot touches or lies within 2 px of the own dot is dropped by the own-marker rule for as long as they stand there, so with party counted a party member standing on or beside Hong is missed while they touch (the 0.5 s gap bridges only a brief touch). A stranger beside the own dot is never dropped.
- With party counted (the default), the own dot and the orange diamond beside it must never raise "joined": the own-marker rule and the marker frame rule each stop it (the diamond's edge is a party-range blob in 1,821 of the 2,044 frames of run `2026-11-12T152109Z`); measured with the default on, the real `Watcher` over the 2,109 recorded negatives raises no event and the scorer's `negatives (all classes)` line reads 0 dots (PD201-TOGGLE). Orange map art of one dot's size is dropped by the marker frame rule.
- The orange diamond icon that moves near the own dot (an 8x8 party-range core inside a 1 px yellow rim; not part of the own dot) is a party-range blob. The own-marker rule drops it, through its own rim or the own dot, and only an own-dot-sized yellow blob may drop a party blob: a party dot's own shaded rim is a small yellow-range blob. The yellow bounds have a ceiling, `OWN_MIN_AREA` at most 20 and `OWN_MIN_SIDE` at most 6, above which the diamond's core comes back on the negatives (plan Task 2 "Own marker").
- A detection ends the walk and the keys are let go (one move already waiting can still start and is cut off) (H164, which amends H109; `RunSession._on_players`, exit 15). Not built: the end of an unattended farm run that cannot watch (H195).

## Commands

`python -m pytest tests/watch -q` (synthetic frames only; the thread tests use a fake clock and never sleep).
