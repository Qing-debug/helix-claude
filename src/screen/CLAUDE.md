# src/screen: what the whole-monitor picture says

Design: `docs/superpowers/specs/2026-12-22-full-bot-b1a-screen.md` (HUD, recorder, the measurement M4) and `…-b1b-windows.md` (windows over the game). The picture comes from the capture (`shared.screen`, `src/vision/CLAUDE.md`, "The whole-monitor picture"). It is on: `SCREEN_PERIOD_S = 0.2` (`types.py`) since M4 passed (run `m4-d`, 2026-12-24), so the app takes it from its start, farm run or not. A farm run reads it; walks don't.

Files: `types.py` (values shared with the capture), `layout.py`, `glyphs.py`, `bars.py`, `exp.py` (the HUD of one picture), `watch.py` (`HudWatch`), `windows.py` (the window finder's seam, `OverlayFinder`), `record.py` (the recorder and its reader). `__init__.py` stays empty, `src.vision` may import only `types.py` (import-linter contract m), and this package imports no other package of ours (contract j). Nothing here sends a key, grabs the screen or asks Windows anything.

## HUD numbers and bars (`read_hud`)

- Places and glyph shapes are data (`assets/hud/gms_hud.json` and its PNGs); no class is named. `read_hud` is pure and takes pictures in order through `ReadMemory`.
- None never means fine, and a bar alone never says 0.
- Text is read pixel for pixel: a changed font or a patch shows as None, not as a wrong number.
- A level counts when two pictures in a row read it. Its digits 0, 7, 8 and 9 have no stored shape yet: `python -m src.screen.layout learn <png> --level N --crop-dir <dir>`, look at the crop, then run it again with `--write`.
- Test pictures in `tests/screen/data/` hold only the layout's `exact_boxes`; a new one needs `git add -f`.

## HudWatch (`watch.py`, thread `hud-watch`)

- `step` is the whole reader; the thread waits, calls it and hands the state on. It never holds `screen_lock` while it works (the capture drops a picture rather than wait) and never both locks. The captured array is not kept: `cut()` holds a copy of the game part.
- Times are picture stamps, so `step` on saved pictures gives the live states. Waiters get None at once after `stop` or a failure.
- What a window hides reads too low, so a window other than the death window over a bar's place (layout `scale`, `bar_rows`) or the level box makes that value None (`hp` and `dead`, `mp`, `exp` and `exp_points`, `level`). `hud_seen` uses the HP reading from before that guard.
- The game's origin stays while the minimap is covered.
- The window finder is `OverlayFinder` with the layout's masks, so give `HudWatch` a layout made by `for_class`. When the title picture is missing the watch gets `NoWindows` (sees nothing, `title_active` None, so no key) and `start` fails with the file's name. A test that is not about windows passes `windows=NoWindows()`: the real finder takes 30 to 90 ms a picture.
- A window reaches `on_state` in the picture that lists it: keys held at 0.4 s of age, run ended at 1.0 s (`src/farm/safety.py`). The finder hands `first_seen_ns` on as it is; no wait and no "seen again" filter belongs here (H245).

## Windows (`windows.py`)

`OverlayFinder` looks for two things that know nothing of each other, so one window can be listed twice: the Lie Detector by its title, and any window of at least 200 x 150 px by the way it comes (`_Search`, spec b1b 2.2 to 2.5). `anchored` has two uses. `_Search` starts with the first picture that is anchored (a window over the minimap at the start would leave its look behind as "the HUD", and the minimap it gives free would be a window for as long as it stands). Until then only the title is looked for and `undecided` is True. And when the anchor goes, the finder keeps a copy of the search and the ring, looks on, and goes back to the copy when the anchor returns (`_keep_or_go_back`), at the same place or another one, but only if a picture between did not show the game as it stood (under `STANDS` of the blocks as in the picture right before it). A reading that failed over a visible game must not go back: the dropped pictures made monsters into windows (51 false ones in one run of pictures). The list and the title do not go back, so a window that covered the minimap itself keeps its age. Without it every window that opens within about 1.2 s after something covered the whole game is missed.

The search starts again once, at the first picture with an active title bar (`_start_again`): what lay over the game before the click is gone, and the game it gives free would be a window. None counts as "not in front yet", because a program over the title bar gives None. Never do it a second time: a listed window would be forgotten.

A block under a mask (chat, quickslots, buff icons, gauges) is weak, not blind (spec 2.6): it is evidence for a window, but a region needs `OUTSIDE_MASKS` evidence blocks outside all masks. The HUD does not move with the world, so in `_Search` the memory under a mask is neither moved nor forgotten (`_memory_moved`, `_forget`), rule 2 (`_fixed`) leaves it out, and it counts in no share of the camera (`free`, `free_count`, `_scroll`, `_window_boxes`). Keep it so: what the free blocks say is then the same as without the masks' evidence. Known: a chat that gets a new line every 0.6 s, beside a sky that never moves while the camera does, is listed as a window over the chat box (5 or 6 more false ones in 50 s of made play; with a line every 3 s none, B1b-U2b-2b). Asking that the part of a box outside the masks is 80 % full too halves them and loses real windows over the chat (21 of 26 found instead of 26): not the way.

`expect` (spec 2.8): the first picture after the call takes it up, and until `until_ns` an unnamed overlay that lies in the panel's area is `rune_panel`, which holds no key and ends no run, when it was first seen at most 0.3 s after the call, or in the first picture after a hole that belongs to the call (a rune burst), or when the picture of the call already shows it (`_is_panel`). Everything else stays `unknown`, the Lie Detector's title always. An overlay that has counted as the panel stays it while it keeps its `first_seen_ns`. The likeness to the call's picture counts only until the panel has closed (`_Call.closed`: half of its blocks show the world of then again), because any dark window is like the dark panel; when the camera moves before it closes, that is not seen and a dark window in the area is passed over until `until_ns`. `_Call` holds its own copies (picture, difference to the memory), because `_search` and `_ring` can go back or start again. After `until_ns` a panel that is still listed is `unknown` with its old age and ends the run. What a closing panel gives free can still be listed as a window of its own (B1b-U2a-4).

`python -m src.screen.windows play <recording> --class-key kanna` lists the overlays of a recording with their lives and the shares of `title_active`; without the class key its gauges are not masked. The pictures go through `HudWatch`, about 50 ms each.

The title (LIE DETECTOR, `assets/hud/lie_detector_title.png`, cut from a third-party screenshot; replace it when Hong's client shows a real one):

- Never skip pictures, mask the title or wait for the anchor: a miss means keys go on during the test. `_Search` mostly misses that window (it is big and its inside moves), so nothing stands behind the title.
- `TITLE_FOUND` 0.7: at most 0.65 in 3,376 saved pictures without the title (B1b-U2a-1R). Known misses: 12 px of something light over the title's left end, a 36 px pointer resting on its middle, a title 5 % larger or smaller, another font. Before a run with nobody watching, the mouse pointer must not rest on the title's place (game px 310 to 396 x 92 to 108 for the test, 907 to 993 x 359 to 375 for the warning, by the screenshots).
- The four crops are cut 0 or 1 px further right and down because halving mixes pixels in pairs. The next picture writes over the oldest array of `_ring`: keep no reference to it.

The search by movement compares each block (16 x 16 game px) with a memory of what was calmly there before, and moves that memory with the camera:

- It cannot see a window that is open when the finder starts (one that leaves the minimap free; when it closes while the camera stands, the world it gives free is listed as a window), nor one that opens where it has no memory: for about 1.2 s after the picture jumped (a portal, a hole in the pictures), and at the places a scroll could not explain. Such a window is found only when the camera moves again: 16 px in each of two pictures, or 32 px in all since it opened (`_way`). After a jump an empty window of one colour takes longer, about its own width. `undecided(box)` says so, but no reader of a run asks it: keys go on there. Tests ask it, on a second finder that gets the pictures without the window.
- Shifts are game px, never half-size px: the camera moves by odd px as often as by even ones, and a half-size picture moved by whole px of its own explains about a third of an odd step. So the picture before and the memory are kept at full size and moved before they are halved (`_Before`, `_memory_grey`).
- A window that fades in while the camera moves is often found late: `_note_fades` asks for a standing camera, so its age counts from the end of the fade.
- A sky that never moves is what the search takes for a window most easily: when an effect or a jump gives a large piece of it free at once, it stands while the world moves, as a window does. Long steps are therefore not asked twice (`_count_fixed`).
- A window of which fewer than 80 % of the blocks differ from what it covers is missed (a patch of the same snow on snow).
- A listed window stays for up to 3 pictures after it closed (`MISSES`), longer when the camera scrolled meanwhile: its box is then still taken for the window until the camera moves again. So a notice of under 1.0 s can end a run.
- Where clouds drift, what a closing window gives free, and every place after a hole between two pictures, changes at once and differs from the memory. It is no window: `_given_free` asks whether the world before the overlay is seen again (`_Listed.behind`), and `step` asks the same of every block after a hole (spec 2.5, rule 5; B1b-U2a-4). A window that opens in a hole and shows more than 0.6 of the world's contrast may be missed.
- Never give the finder the same picture twice: a cloud then seems to rest and is listed.
- The order inside `_Search.step` matters: classes, jump or poor scroll, memory moved, `_note_changes`, `_forget`, evidence, list, and only then new memory. Under a listed window the memory is frozen and its blocks stay evidence when a jump takes the memory.
- An overlay is reported (`_Listed.sure`, `_Search.listed`) only when blocks that have held their look for `FADE_RESTS` pictures, or that did not fade in, make a window. Until then it is tracked: a jump during the fade takes neither its memory nor its age, but it does not freeze the memory either (when it did, one cloud came back). Drifting clouds are the reason: over a dark rock they brighten block by block as fast as a window fades in (19 false windows in 180 s of standing on Wild Pig Land, 7 more in 2 x 62 s, now 0; the fullest smallest box has 58 of the 71 blocks a window needs). They never rest, a window does. A window that fades in is therefore listed about 0.4 s after it stands.
- Fades (`_note_fades`) need three pictures within 1.0 s. A recording at 1 picture per second (`wild_boar_land`) therefore says nothing about them, neither found nor false.
- The constants are frozen (B1b-U2a-3-5, the code of 9380421): this commit stands before the judging run, and none changes after it without new play to judge on. They were set on the tuning pictures, the made play of the reviews and the three recordings of Wild Pig Land (`data/farm/pictures/20261223-134625-patch-check`, `data/farm/screen_cost/20261223-134948/run-3` and `run-6`). The held-out pictures (spec b1b, "Pictures") and that play are used up: whoever changes one needs new recordings to show that it holds. The camera of ff2 never moves, so its figures hold for a standing camera only; no saved recording shows a moving one at the run's pace.
- A scroll carries the world's memory under the HUD, so a part of the HUD without a mask (the minimap) differs from its memory; an effect that covers it for a moment made it "new" and it was listed (`wild_boar_land` 00399). `_hud` marks the blocks whose first look has stood while the world moved; while they show that look they are no evidence. The first look alone is not enough: a light window over what was a pale sky at the start would be lost.
- Real windows in the saved pictures, for a new check (`wild_boar_land`, file numbers): inventory 00251 (one picture, so never listed), equipment 00253 to 00255, inventory 00258 to 00286 (see-through from 00266), rune panel 00266 to 00275, 00280 to 00286 and 00344 to 00354. Each of the last five is listed in its second picture.
- Time per look on the dev PC: 30 to 50 ms (median up to 87 with other work on the PC), of which the title takes about 20; the search alone 10 ms while the camera stands. With a moving camera nearly all of the search's time is `_frame`: it looks at pairs of columns, so keep the cut to the columns that are full enough between the two rows (69 ms median and 242 ms at 95 % before it, 18 and 56 with it, with the title 36 and 72, B1b-U2b-2b). OpenCV with one thread is as fast and takes a third of the processor time (34 against 94 ms per look).

## Recorder (`record.py`, thread `game-recorder`)

- `PictureRecorder(hud, out, log)` writes into `out` itself (callers pass `<folder>/pictures`) and takes `hud.wait_newer`, `hud.cut()` and `hud.take_expects()`, nothing else. `PictureWriter` is the same without the thread.
- A record is `HXP1`, the header's length, a JSON header and blobs: the cut as JPEG 70, then PNGs of `exact_boxes`, the minimap with 10 px around it and the title rows. Never read a number from the JPEG alone.
- It has no "failed" flag: a write error is one log line that begins `pictures: the recording ended` (`record_game.HudRecording` reads that prefix).
- Under 6 GB free at the start, or 4 GB later, it keeps only the newest 60 s. The only files ever deleted are those short-mode segments of its own.
- `full_pace_hours` counts neighbours at most 0.5 s apart (`FULL_PACE_GAP_NS`): with a 0.5 s period it counts almost nothing, so raise it if M4 ends at 0.5 s.
- `session.json`'s `screen_period_s` is the constant (0.2 today), also when a tool sets a period of its own.
- Replay: before `step` of a picture at t, give `hud.expect` every `load_expects` call with `t_ns` < t not yet given.

## Recordings and measurements

Run from the root of a checkout that has this code, with the venv's `python`. A recording shows names and other windows: it stays under `data/` (gitignored). "`<main>`" is the main checkout, also when the command runs in a worktree. The recording and M4 part a need the game visible on the captured monitor (`output_idx = 1`). Only M4 part b sends a key.

| What | Command | Takes | Writes |
|---|---|---|---|
| A recording; also the check after a game patch (pass: at least 95 % of its pictures `anchor_ok` with HP, MP and EXP, 20 of them checked by eye) | `python -m src.farm.measure.record_game --minutes 3 --label patch-check` | 3 min | `<main>/data/farm/pictures/<UTC time>-patch-check/pictures/`, about 0.2 GB (4.3 GB an hour) |
| PNGs of that recording, to look at | `python -m src.screen.record export <that folder> --last-s 180 --every-s 9 --out <new folder under data/>` | seconds | about 20 PNG files |
| All recordings, hours and size | `python -m src.farm.measure.record_game list` | seconds | nothing |
| M4 part a: what the picture costs the capture of the minimap | `python tools/screen_cost.py --seconds 60` | about 8 min 20 s, PC otherwise idle | `<main>/data/farm/screen_cost/<UTC time>/run-3` and `run-6`, about 0.16 GB; 8 result lines on the console only, so keep them |
| M4 part b: does the picture make the keys late | `python tools/key_timing_check.py --screen`, after a "fail" again with `--period 0.5` | 3 arms of about 27 min each, a 4th if the keys are later | `data/keytiming/<time>/` of the checkout it runs in: each arm's soak files (`keys.jsonl` is a keylog) and `arm.json`, about 2 GB of made pictures in the HUD arm, and `result.json` |

M4 part b sends keys: it is HONG-GATED, with MapleStory closed (root CLAUDE.md, Safety rules; the tool's docstring). M4's rule (spec 2.10): a "pass" makes `SCREEN_PERIOD_S = 0.2`, with the run's id beside it; a "fail" is tried again at 0.5 s; a second "fail" goes to Hong. It passed at 0.2 s (run `m4-d`, 2026-12-24); undo: `None`.

The three tools that carry `HudWatch` and the recorder as a load share `HudRecording` (`src/farm/measure/record_game.py`). `key_timing_check.py --screen` shows no game, so its watch reads made pictures (`MadeHudWatch`): a change of the layout's places or fonts must keep `tests/input/test_key_timing_check.py` green, or M4 measures a watch that reads nothing.

## Tests

`python -m pytest tests/screen -q`. What needs the recordings in `data/` skips without them. All 1,507 saved pictures through the title search, about 4 min: `HELIX_ALL_PICTURES=1 python -m pytest tests/screen/test_windows.py -s -k saved_recordings`.
