# src/watch: notice another player on the map (Feature D)

Plan: `docs/superpowers/plans/2026-11-17-p1d-detect.md`; spec: `docs/superpowers/specs/2026-11-17-p1d-detect-design.md`. While a walk runs, the watcher reads the minimap frame Helix already captures, finds other players' dots by colour and size, and reports "joined" when a counted dot has been seen for 2 s and "left" when none has been seen for 2 s. A detection never stops the run and nothing here presses a key.

- `dots.py`: `find_dots(rgb)` (:121), the pure finder (HSV colour classes, 8-connected blobs, the bounds of one dot, the own-marker rule), and `counted(found)` (:143), the dots whose class counts.
- `presence.py`: `Presence.feed(t_ns, dots)` (:63), the pure 2-second rule.
- `watcher.py`: `Watcher`, the daemon thread `watch` that polls `SharedInfo.minimap_frame` `WATCH_FPS` (10) times a second, feeds each new frame through `find`, `counted` and `Presence`, and calls `on_event` / `on_error`.
- `harness/eval_dots.py`: the offline scorer, `python -m src.watch.harness.eval_dots --positives <folder> --negatives <list file>` (its docstring has the exit codes).

## Seams

- `dots.DOT_CLASSES` (:37): one `DotClass` row per colour (`stranger` red, `party` orange). A new colour (friend, guild) is a new row; the scorer then wants a folder of that name under `--positives`.
- `dots.COUNTED` (:63): which classes count as another player. Provisional `{"stranger"}` (PD194-D1 option A, Hong has not answered); `{"stranger", "party"}` under B. `counted()` reads it at call time, so the scorer and the watcher (both call `counted(found)` with no set) follow a patched value; `find_dots`' `classes` default is bound at definition, so code that tunes or scores passes `classes=` explicitly (PD198-R2 m1).
- `Presence(join_s=JOIN_S, leave_s=LEAVE_S, gap_s=GAP_S)`: 2.0 s (Hong, pd192-2), 2.0 s and 0.5 s (agent's values).
- `Watcher(shared, *, on_event, on_error, find=find_dots, presence=None, clock=time.perf_counter_ns, fps=WATCH_FPS)`; `start()`, `step()` (one poll; tests drive it with no thread), `close(join_s=2.0)` (idempotent, never raises). `shared` is duck-typed (`minimap_frame_lock`, `minimap_frame`). `on_error(reason, stopped)`: `stopped` is True when watching has ended (a holder without the two names: "no minimap picture"; the finder raising: "<ExceptionName>: <text>"), False when only a report failed (`on_event` raising; the first failure only) and watching goes on. Callbacks run on the `watch` thread.
- Contract "g watch is low" (`pyproject.toml:78`): `src.watch` imports none of `src.input`, `src.route`, `src.gui`, `src.vision`, `src.controller`, `src.route_view`, `src.main`.

## Constants and where they came from

The colour ranges and shape bounds in `dots.py` are the game's, not a map's (any-map standing fact). They start from Hong's two screenshots (spec "Dot colours measured from Hong's screenshots"); Task 1 had no Helix capture of another player, so they are the screenshots' values until Task 3 Step 6 re-tunes them on the real sets. What each data folder is, and the values measured on Helix's own frames (the own dot, the orange diamond), are in `data/watch/SOURCES.md` of the main checkout (gitignored, never committed).

## Anti-cheat (H56)

The watcher reads only `minimap_frame`, under `minimap_frame_lock`, and nothing in this package reads the game's memory, opens, queries or enumerates its process or window, or asks Windows which window is in front. `tests/test_anti_cheat_names.py` scans every `.py` under `src/` (comments and strings too) with no exemption for `src/watch/`; besides the process and window names it bans `imshow`, `namedWindow` and `waitKey`, so `harness/eval_dots.py` opens no OpenCV window: to look at a frame, write it (or an enlarged crop) to a PNG with `cv2.imwrite` and open the PNG.

## Traps

- A new frame is told by identity, not by copy: the capture thread assigns a new array to every frame it publishes, so the watcher keeps the last reference and skips a frame that `is` it (`watcher.py:93`). A copy under the lock would make every poll new, and an `id()` can be reused once a frame is freed.
- The friend and guild colours are unmeasured (no capture yet): such a dot is not a class and is never found.
- A finder error stops watching for the rest of the run (one `on_error(..., True)`; the walk goes on).
- A dot drawn over another can hide it (the game draws the top dot whole over the lower one), so a count is a lower bound.
- The orange diamond icon that moves near the own dot (an 8x8 party-range core inside a 1 px yellow rim; not part of the own dot) is a party-range blob. The own-marker rule drops it, through its own rim or the own dot, and only an own-dot-sized yellow blob may drop a party blob: a party dot's own shaded rim is a small yellow-range blob. The yellow bounds have a ceiling, `OWN_MIN_AREA` at most 20 and `OWN_MIN_SIDE` at most 6, above which the diamond's core comes back on the negatives (plan Task 2 "Own marker").

## Commands

`python -m pytest tests/watch -q` (synthetic frames only; the thread tests use a fake clock and never sleep).
